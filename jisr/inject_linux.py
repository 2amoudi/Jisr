"""Input injection on Linux through /dev/uinput (works on Xorg and Wayland)."""
from evdev import AbsInfo, UInput
from evdev import ecodes as e

from .protocol import T_BUTTON, T_KEY, T_MOVE, T_RELEASE_ALL, T_WHEEL

REL_WHEEL_HI_RES = getattr(e, "REL_WHEEL_HI_RES", 11)
REL_HWHEEL_HI_RES = getattr(e, "REL_HWHEEL_HI_RES", 12)
MOUSE_BUTTONS = [e.BTN_LEFT, e.BTN_RIGHT, e.BTN_MIDDLE, e.BTN_SIDE, e.BTN_EXTRA]


class UInputInjector:
    def __init__(self, w, h, prefix="Jisr"):
        self.w, self.h = max(int(w), 2), max(int(h), 2)
        self.kbd = UInput({e.EV_KEY: list(range(1, 249))}, name=f"{prefix} virtual keyboard")
        # Absolute pointer (like a VM tablet): exact positions, no double acceleration
        self.mouse = UInput({
            e.EV_KEY: MOUSE_BUTTONS,
            e.EV_ABS: [(e.ABS_X, AbsInfo(0, 0, self.w - 1, 0, 0, 0)),
                       (e.ABS_Y, AbsInfo(0, 0, self.h - 1, 0, 0, 0))],
            e.EV_REL: [e.REL_WHEEL, e.REL_HWHEEL, REL_WHEEL_HI_RES, REL_HWHEEL_HI_RES],
        }, name=f"{prefix} virtual pointer")
        self.keys, self.buttons = set(), set()
        self.acc_v = self.acc_h = 0

    def size(self):
        return self.w, self.h

    def move(self, x, y):
        m = self.mouse
        m.write(e.EV_ABS, e.ABS_X, min(max(int(x), 0), self.w - 1))
        m.write(e.EV_ABS, e.ABS_Y, min(max(int(y), 0), self.h - 1))
        m.syn()

    def button(self, code, down):
        if code not in MOUSE_BUTTONS:
            return
        if down:
            self.buttons.add(code)
        else:
            self.buttons.discard(code)
        self.mouse.write(e.EV_KEY, code, 1 if down else 0)
        self.mouse.syn()

    def wheel(self, v, h):
        """v/h in Windows units: 120 = one notch. Sends hi-res + classic events."""
        m = self.mouse
        if v:
            m.write(e.EV_REL, REL_WHEEL_HI_RES, int(v))
            self.acc_v += v
            n = int(self.acc_v / 120)
            if n:
                m.write(e.EV_REL, e.REL_WHEEL, n)
                self.acc_v -= n * 120
        if h:
            m.write(e.EV_REL, REL_HWHEEL_HI_RES, int(h))
            self.acc_h += h
            n = int(self.acc_h / 120)
            if n:
                m.write(e.EV_REL, e.REL_HWHEEL, n)
                self.acc_h -= n * 120
        if v or h:
            m.syn()

    def key(self, code, down):
        if not 0 < code < 249:
            return
        if down:
            self.keys.add(code)
        else:
            self.keys.discard(code)
        self.kbd.write(e.EV_KEY, code, 1 if down else 0)
        self.kbd.syn()

    def release_all(self):
        for k in list(self.keys):
            self.key(k, 0)
        for b in list(self.buttons):
            self.button(b, 0)
        self.acc_v = self.acc_h = 0

    def handle(self, t, a, b):
        if t == T_MOVE:
            self.move(a, b)
        elif t == T_KEY:
            self.key(a, b)
        elif t == T_BUTTON:
            self.button(a, b)
        elif t == T_WHEEL:
            self.wheel(a, b)
        elif t == T_RELEASE_ALL:
            self.release_all()

    def close(self):
        try:
            self.release_all()
        except OSError:
            pass
        for dev in (self.kbd, self.mouse):
            try:
                dev.close()
            except OSError:
                pass
