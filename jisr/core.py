"""Edge-switching logic shared by the Windows and Linux capture backends."""
import threading

from .protocol import T_BUTTON, T_KEY, T_MOVE, T_RELEASE_ALL, T_WHEEL

SIDES = ("right", "left", "top", "bottom")
KEY_SCROLLLOCK = 70
KEY_J = 36
CTRLS = {29, 97}
ALTS = {56, 100}


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


class HostController:
    """Knows which guests sit on which side and where the remote cursor is.

    Backends call:  try_enter(side, frac) when the local cursor hits an edge,
    motion(dx, dy) while remote (returns (side, frac) when leaving),
    send_key/send_button/send_wheel, hotkey()/toggle().
    """

    def __init__(self, on_change=None):
        self.lock = threading.RLock()
        self.guests = {}          # side -> GuestConn
        self.active = None        # side currently controlled, or None (local)
        self.gx = self.gy = 0
        self.on_change = on_change or (lambda: None)
        self.pressed = set()
        self._hk_j = False

    # ---------------------------------------------------------- guests
    def has_guests(self):
        return bool(self.guests)

    def add_guest(self, g):
        with self.lock:
            old = self.guests.get(g.side)
            self.guests[g.side] = g
        if old is not None and old is not g:
            old.close()
        self.on_change()

    def remove_guest(self, g):
        with self.lock:
            if self.guests.get(g.side) is g:
                del self.guests[g.side]
                if self.active == g.side:
                    self.active = None
            else:
                return
        self.on_change()

    def active_guest(self):
        return self.guests.get(self.active) if self.active else None

    # ---------------------------------------------------------- switching
    def try_enter(self, side, frac):
        with self.lock:
            g = self.guests.get(side)
            if g is None:
                return False
            frac = _clamp(frac, 0.0, 1.0)
            if side == "right":
                gx, gy = 0, frac * (g.h - 1)
            elif side == "left":
                gx, gy = g.w - 1, frac * (g.h - 1)
            elif side == "top":
                gx, gy = frac * (g.w - 1), g.h - 1
            else:
                gx, gy = frac * (g.w - 1), 0
            self.gx, self.gy = int(gx), int(gy)
            self.active = side
            g.send(T_MOVE, self.gx, self.gy)
        self.on_change()
        return True

    def motion(self, dx, dy):
        """Move the remote cursor. Returns None while staying remote,
        or (side, frac) when the cursor came back (side None = no guest)."""
        with self.lock:
            g = self.active_guest()
            if g is None:
                self.active = None
                return (None, 0.5)
            s = self.active
            gx, gy = self.gx + dx, self.gy + dy
            out = ((s == "right" and gx < 0) or (s == "left" and gx > g.w - 1) or
                   (s == "top" and gy > g.h - 1) or (s == "bottom" and gy < 0))
            self.gx = gx = _clamp(gx, 0, g.w - 1)
            self.gy = gy = _clamp(gy, 0, g.h - 1)
            if not out:
                g.send(T_MOVE, gx, gy)
                return None
            frac = gy / max(g.h - 1, 1) if s in ("right", "left") else gx / max(g.w - 1, 1)
            self._leave_locked()
        self.on_change()
        return (s, frac)

    def leave(self):
        with self.lock:
            self._leave_locked()
        self.on_change()

    def _leave_locked(self):
        g = self.active_guest()
        if g is not None:
            g.send(T_RELEASE_ALL)
        self.active = None

    def toggle(self):
        """Hotkey: local -> first guest -> next guest ... -> local."""
        with self.lock:
            order = [s for s in SIDES if s in self.guests]
            if not order:
                return
            if self.active is None:
                nxt = order[0]
            else:
                i = order.index(self.active) if self.active in order else len(order)
                nxt = order[i + 1] if i + 1 < len(order) else None
                self._leave_locked()
            if nxt:
                g = self.guests[nxt]
                self.active = nxt
                self.gx, self.gy = g.w // 2, g.h // 2
                g.send(T_MOVE, self.gx, self.gy)
        self.on_change()

    # ---------------------------------------------------------- forwarding
    def send_key(self, code, down):
        g = self.active_guest()
        if g is not None:
            g.send(T_KEY, code, 1 if down else 0)

    def send_button(self, code, down):
        g = self.active_guest()
        if g is not None:
            g.send(T_BUTTON, code, 1 if down else 0)

    def send_wheel(self, v, h):
        g = self.active_guest()
        if g is not None and (v or h):
            g.send(T_WHEEL, int(v), int(h))

    def hotkey(self, code, down):
        """Returns 'toggle', 'consume' or None. Hotkeys: Scroll Lock, Ctrl+Alt+J."""
        was = code in self.pressed
        if down:
            self.pressed.add(code)
        else:
            self.pressed.discard(code)
        if code == KEY_SCROLLLOCK:
            return "toggle" if (down and not was) else "consume"
        if code == KEY_J:
            if self._hk_j:
                if not down:
                    self._hk_j = False
                return "consume"
            if down and not was and (self.pressed & CTRLS) and (self.pressed & ALTS):
                self._hk_j = True
                return "toggle"
        return None
