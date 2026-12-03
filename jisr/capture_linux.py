"""Main-computer capture on Linux (evdev).

While at least one extra computer is connected, all pointer devices (mice and
touchpads) are grabbed and the local cursor is driven through a virtual
absolute pointer, so Jisr always knows exactly where the cursor is. This works
the same on Xorg and on Wayland. Keyboards are grabbed only while controlling
a remote computer.
"""
import logging
import math
import select
import threading
import time

from evdev import InputDevice, list_devices
from evdev import ecodes as e

from .inject_linux import UInputInjector

log = logging.getLogger("jisr.linux")

REL_WHEEL_HI_RES = getattr(e, "REL_WHEEL_HI_RES", 11)
REL_HWHEEL_HI_RES = getattr(e, "REL_HWHEEL_HI_RES", 12)
TOOL_FINGERS = {e.BTN_TOOL_FINGER: 1, e.BTN_TOOL_DOUBLETAP: 2,
                e.BTN_TOOL_TRIPLETAP: 3, e.BTN_TOOL_QUADTAP: 4}


class Dev:
    def __init__(self, d):
        self.d = d
        self.path = d.path
        caps = d.capabilities(absinfo=False)
        keys = set(caps.get(e.EV_KEY, []))
        rel = set(caps.get(e.EV_REL, []))
        ab = set(caps.get(e.EV_ABS, []))
        try:
            props = set(d.input_props())
        except Exception:
            props = set()
        self.is_kbd = {e.KEY_A, e.KEY_Z, e.KEY_SPACE} <= keys
        self.is_mouse = {e.REL_X, e.REL_Y} <= rel and e.BTN_LEFT in keys
        self.is_touchpad = ({e.ABS_X, e.ABS_Y} <= ab and e.BTN_TOOL_FINGER in keys
                            and e.BTN_TOUCH in keys and e.INPUT_PROP_DIRECT not in props)
        self.is_pointer = self.is_mouse or self.is_touchpad
        self.hires_v = REL_WHEEL_HI_RES in rel
        self.hires_h = REL_HWHEEL_HI_RES in rel
        self.grabbed = False
        self.dx = self.dy = 0
        # touchpad state
        if self.is_touchpad:
            ax, ay = d.absinfo(e.ABS_X), d.absinfo(e.ABS_Y)
            self.res_x = ax.resolution or max(ax.max - ax.min, 1) / 100.0
            self.res_y = ay.resolution or max(ay.max - ay.min, 1) / 65.0
        self.tools = {}
        self.fingers = 0
        self.touching = False
        self.tx = self.ty = None
        self.lastx = self.lasty = None
        self.t0 = 0.0
        self.moved = 0.0
        self.maxf = 0
        self.clicked = False
        self.click_btn = e.BTN_LEFT
        self.sv = self.sh = 0.0


class LinuxCapture:
    def __init__(self, ctrl, size, speed_fn):
        self.ctrl = ctrl
        self.W, self.H = max(int(size[0]), 2), max(int(size[1]), 2)
        self.speed_fn = speed_fn
        self.devs = {}            # fd -> Dev
        self.skip = set()         # paths that are neither keyboards nor pointers
        self.running = False
        self.local = None
        self.lx, self.ly = self.W / 2, self.H / 2
        self.fx = self.fy = 0.0
        self.btns = set()
        self._had_guests = False
        self._was_active = False
        self.thread = None

    # ---------------------------------------------------------------- life
    def start(self):
        self.local = UInputInjector(self.W, self.H, prefix="Jisr local")
        self.running = True
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def stop(self):
        self.running = False
        if self.thread:
            self.thread.join(timeout=2)
        for dv in list(self.devs.values()):
            self._set_grab(dv, False)
            try:
                dv.d.close()
            except OSError:
                pass
        self.devs.clear()
        if self.local:
            self.local.close()

    def _scan(self):
        known = {dv.path for dv in self.devs.values()}
        for path in list_devices():
            if path in known or path in self.skip:
                continue
            try:
                d = InputDevice(path)
            except OSError:
                continue
            if d.name.startswith("Jisr"):
                self.skip.add(path)
                d.close()
                continue
            dv = Dev(d)
            if not (dv.is_kbd or dv.is_pointer):
                self.skip.add(path)
                d.close()
                continue
            self.devs[d.fd] = dv
            log.info("input device: %s (kbd=%s mouse=%s touchpad=%s)",
                     d.name, dv.is_kbd, dv.is_mouse, dv.is_touchpad)

    def _drop(self, fd):
        dv = self.devs.pop(fd, None)
        if dv:
            try:
                dv.d.close()
            except OSError:
                pass

    def _set_grab(self, dv, want):
        if dv.grabbed == want:
            return
        try:
            if want:
                dv.d.grab()
            else:
                dv.d.ungrab()
            dv.grabbed = want
        except OSError as ex:
            log.debug("grab(%s, %s): %s", dv.d.name, want, ex)
            if not want:
                dv.grabbed = False

    def _keys_held_on_free_keyboards(self):
        for dv in self.devs.values():
            if dv.is_kbd and not dv.is_pointer and not dv.grabbed:
                try:
                    if dv.d.active_keys():
                        return True
                except OSError:
                    pass
        return False

    def _sync(self):
        has = self.ctrl.has_guests()
        act = self.ctrl.active is not None
        if has and not self._had_guests:
            self.lx, self.ly = self.W / 2, self.H / 2
            self.local.move(self.lx, self.ly)
        if act and not self._was_active:
            self.local.release_all()
        self._had_guests, self._was_active = has, act
        want_kb = act and not self._keys_held_on_free_keyboards()
        for dv in self.devs.values():
            if dv.is_pointer:
                want = has
            else:
                want = want_kb
            self._set_grab(dv, want)

    def _run(self):
        last_scan = 0.0
        while self.running:
            now = time.monotonic()
            if now - last_scan > 2.0:
                self._scan()
                last_scan = now
            self._sync()
            fds = list(self.devs.keys())
            if not fds:
                time.sleep(0.25)
                continue
            try:
                ready, _, _ = select.select(fds, [], [], 0.25)
            except (OSError, ValueError):
                ready = []
            for fd in ready:
                dv = self.devs.get(fd)
                if dv is None:
                    continue
                try:
                    events = list(dv.d.read())
                except (OSError, BlockingIOError) as ex:
                    if isinstance(ex, BlockingIOError):
                        continue
                    self._drop(fd)
                    continue
                for ev in events:
                    try:
                        self._event(dv, ev)
                    except OSError as ex:
                        log.warning("event error: %s", ex)

    # ---------------------------------------------------------- events
    def _event(self, dv, ev):
        t, c, v = ev.type, ev.code, ev.value
        if t == e.EV_KEY:
            if dv.is_touchpad and (c in TOOL_FINGERS or c == e.BTN_TOUCH):
                self._tp_key(dv, c, v)
            elif 0x110 <= c <= 0x117:                     # mouse buttons
                if v == 2:
                    return
                if dv.is_touchpad and c == e.BTN_LEFT:   # clickpad
                    if v:
                        dv.click_btn = e.BTN_RIGHT if dv.fingers >= 2 else e.BTN_LEFT
                        dv.clicked = True
                    c = dv.click_btn
                self._flush(dv)
                self._button(c, v)
            elif c < 0x100 or c >= 0x160:
                self._key(dv, c, v)
        elif t == e.EV_REL:
            if c == e.REL_X:
                dv.dx += v
            elif c == e.REL_Y:
                dv.dy += v
            elif c == REL_WHEEL_HI_RES:
                self._wheel(v, 0)
            elif c == e.REL_WHEEL and not dv.hires_v:
                self._wheel(v * 120, 0)
            elif c == REL_HWHEEL_HI_RES:
                self._wheel(0, v)
            elif c == e.REL_HWHEEL and not dv.hires_h:
                self._wheel(0, v * 120)
        elif t == e.EV_ABS and dv.is_touchpad:
            if c == e.ABS_X:
                dv.tx = v
            elif c == e.ABS_Y:
                dv.ty = v
        elif t == e.EV_SYN and c == e.SYN_REPORT:
            self._flush(dv)

    def _tp_key(self, dv, c, v):
        now = time.monotonic()
        if c == e.BTN_TOUCH:
            if v:
                dv.touching, dv.t0, dv.moved = True, now, 0.0
                dv.maxf, dv.clicked, dv.lastx = max(dv.fingers, 1), False, None
            else:
                dv.touching = False
                if now - dv.t0 < 0.20 and dv.moved < 1.5 and not dv.clicked:
                    b = {2: e.BTN_RIGHT, 3: e.BTN_MIDDLE}.get(dv.maxf, e.BTN_LEFT)
                    self._button(b, 1)
                    self._button(b, 0)
        else:
            dv.tools[c] = v
            dv.fingers = max([n for code, n in TOOL_FINGERS.items() if dv.tools.get(code)] or [0])
            dv.maxf = max(dv.maxf, dv.fingers)
            dv.lastx = None

    def _flush(self, dv):
        if dv.dx or dv.dy:
            dx, dy = dv.dx, dv.dy
            dv.dx = dv.dy = 0
            speed = math.hypot(dx, dy)
            g = self.speed_fn() * (1.0 + 0.05 * min(speed, 40))
            self._motion(dx * g, dy * g)
        if dv.is_touchpad and dv.touching and dv.tx is not None and dv.ty is not None:
            if dv.lastx is None:
                dv.lastx, dv.lasty = dv.tx, dv.ty
                return
            mx = (dv.tx - dv.lastx) / dv.res_x
            my = (dv.ty - dv.lasty) / dv.res_y
            dv.lastx, dv.lasty = dv.tx, dv.ty
            dist = math.hypot(mx, my)
            dv.moved += dist
            if dv.fingers <= 1:
                g = self.speed_fn() * (3.0 + 4.0 * min(dist, 2.5))
                self._motion(mx * g, my * g)
            elif dv.fingers == 2:               # two-finger (natural) scrolling
                dv.sv += my * 40
                dv.sh += -mx * 40
                iv, ih = int(dv.sv), int(dv.sh)
                dv.sv -= iv
                dv.sh -= ih
                self._wheel(iv, ih)

    # ---------------------------------------------------------- routing
    def _motion(self, fx, fy):
        self.fx += fx
        self.fy += fy
        ix, iy = int(self.fx), int(self.fy)
        self.fx -= ix
        self.fy -= iy
        if not ix and not iy:
            return
        c = self.ctrl
        if c.active is not None:
            res = c.motion(ix, iy)
            if res:
                self._place(*res)
            return
        W, H = self.W, self.H
        nx, ny = self.lx + ix, self.ly + iy
        if not self.btns:
            side = frac = None
            if nx > W - 1:
                side, frac = "right", self.ly / (H - 1)
            elif nx < 0:
                side, frac = "left", self.ly / (H - 1)
            elif ny < 0:
                side, frac = "top", self.lx / (W - 1)
            elif ny > H - 1:
                side, frac = "bottom", self.lx / (W - 1)
            if side and c.try_enter(side, frac):
                return
        self.lx = min(max(nx, 0), W - 1)
        self.ly = min(max(ny, 0), H - 1)
        self.local.move(self.lx, self.ly)

    def _place(self, side, frac):
        W, H = self.W, self.H
        if side == "right":
            self.lx, self.ly = W - 3, frac * (H - 1)
        elif side == "left":
            self.lx, self.ly = 2, frac * (H - 1)
        elif side == "top":
            self.lx, self.ly = frac * (W - 1), 2
        elif side == "bottom":
            self.lx, self.ly = frac * (W - 1), H - 3
        else:
            self.lx, self.ly = W / 2, H / 2
        self.local.move(self.lx, self.ly)

    def _button(self, code, v):
        if self.ctrl.active is not None:
            self.ctrl.send_button(code, v)
        else:
            if v:
                self.btns.add(code)
            else:
                self.btns.discard(code)
            self.local.button(code, v)

    def _wheel(self, v, h):
        if not v and not h:
            return
        if self.ctrl.active is not None:
            self.ctrl.send_wheel(v, h)
        else:
            self.local.wheel(v, h)

    def _key(self, dv, c, v):
        down = v != 0
        act = self.ctrl.hotkey(c, down)
        if act == "toggle":
            self.ctrl.toggle()
            if self.ctrl.active is None:
                self._place(None, 0)
            return
        if act == "consume":
            return
        if not dv.grabbed:
            return                       # the system receives it normally
        if self.ctrl.active is not None:
            self.ctrl.send_key(c, down)  # repeats (v=2) are re-sent as presses
        elif v != 2:
            self.local.key(c, down)
