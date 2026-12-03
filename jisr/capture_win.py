"""Main-computer capture on Windows using low-level hooks (own thread)."""
import ctypes
import ctypes.wintypes as wt
import logging
import threading

from .protocol import BTN_EXTRA, BTN_LEFT, BTN_MIDDLE, BTN_RIGHT, BTN_SIDE
from .winapi import (HOOKPROC, KBDLLHOOKSTRUCT, MSLLHOOKSTRUCT, kernel32, primary_center,
                     user32, virtual_screen, win_to_linux)

log = logging.getLogger("jisr.win")

WH_KEYBOARD_LL, WH_MOUSE_LL = 13, 14
WM_QUIT = 0x0012
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0201, 0x0202
WM_RBUTTONDOWN, WM_RBUTTONUP = 0x0204, 0x0205
WM_MBUTTONDOWN, WM_MBUTTONUP = 0x0207, 0x0208
WM_MOUSEWHEEL = 0x020A
WM_XBUTTONDOWN, WM_XBUTTONUP = 0x020B, 0x020C
WM_MOUSEHWHEEL = 0x020E
WM_KEYDOWN, WM_SYSKEYDOWN = 0x0100, 0x0104
LLMHF_INJECTED = 0x01
LLKHF_EXTENDED, LLKHF_INJECTED = 0x01, 0x10

BUTTONS = {
    WM_LBUTTONDOWN: (BTN_LEFT, 1), WM_LBUTTONUP: (BTN_LEFT, 0),
    WM_RBUTTONDOWN: (BTN_RIGHT, 1), WM_RBUTTONUP: (BTN_RIGHT, 0),
    WM_MBUTTONDOWN: (BTN_MIDDLE, 1), WM_MBUTTONUP: (BTN_MIDDLE, 0),
}


class WinCapture:
    def __init__(self, ctrl):
        self.ctrl = ctrl
        self.tid = None
        self.thread = None
        self.cx = self.cy = 0
        self.local_btns = set()
        self.held_local = set()     # VKs held on Windows when we switched away
        self._parked = False
        self._mouse_proc = HOOKPROC(self._mouse_hook)
        self._kbd_proc = HOOKPROC(self._kbd_hook)
        self._ready = threading.Event()
        self.error = None

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        self._ready.wait(3)
        if self.error:
            raise OSError(self.error)

    def stop(self):
        if self.tid:
            user32.PostThreadMessageW(self.tid, WM_QUIT, 0, 0)
        if self.thread:
            self.thread.join(timeout=2)

    def _run(self):
        self.tid = kernel32.GetCurrentThreadId()
        hmod = kernel32.GetModuleHandleW(None)
        hm = user32.SetWindowsHookExW(WH_MOUSE_LL, self._mouse_proc, hmod, 0)
        hk = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kbd_proc, hmod, 0)
        if not hm or not hk:
            self.error = f"SetWindowsHookEx failed ({ctypes.get_last_error()})"
            self._ready.set()
            return
        self._ready.set()
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        user32.UnhookWindowsHookEx(hm)
        user32.UnhookWindowsHookEx(hk)

    # ---------------------------------------------------------- helpers
    def _park(self):
        """Called right after switching to a remote computer."""
        self.held_local = {vk for vk in self.held_local if user32.GetAsyncKeyState(vk) & 0x8000}
        self.cx, self.cy = primary_center()
        user32.SetCursorPos(self.cx, self.cy)
        self._parked = True

    def _return_to(self, side, frac):
        vx, vy, vw, vh = virtual_screen()
        if side == "right":
            x, y = vx + vw - 3, vy + frac * (vh - 1)
        elif side == "left":
            x, y = vx + 2, vy + frac * (vh - 1)
        elif side == "top":
            x, y = vx + frac * (vw - 1), vy + 2
        elif side == "bottom":
            x, y = vx + frac * (vw - 1), vy + vh - 3
        else:
            x, y = primary_center()
        self._parked = False
        user32.SetCursorPos(int(x), int(y))

    # ---------------------------------------------------------- mouse
    def _mouse_hook(self, n_code, w_param, l_param):
        if n_code == 0:
            ms = ctypes.cast(l_param, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            if not (ms.flags & LLMHF_INJECTED):
                try:
                    if self._on_mouse(w_param, ms):
                        return 1
                except Exception:
                    log.exception("mouse hook")
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    def _on_mouse(self, msg, ms):
        c = self.ctrl
        if c.active is None:
            if self._parked:                 # guest vanished while remote
                self._return_to(None, 0)
            if msg in BUTTONS:
                code, down = BUTTONS[msg]
                (self.local_btns.add if down else self.local_btns.discard)(code)
                return False
            if msg != WM_MOUSEMOVE or self.local_btns or not c.guests:
                return False
            x, y = ms.pt.x, ms.pt.y
            vx, vy, vw, vh = virtual_screen()
            side = frac = None
            if x >= vx + vw - 1:
                side, frac = "right", (y - vy) / (vh - 1)
            elif x <= vx:
                side, frac = "left", (y - vy) / (vh - 1)
            elif y <= vy:
                side, frac = "top", (x - vx) / (vw - 1)
            elif y >= vy + vh - 1:
                side, frac = "bottom", (x - vx) / (vw - 1)
            if side and c.try_enter(side, frac):
                self._park()
                return True
            return False

        if not self._parked:
            self._park()
        if msg == WM_MOUSEMOVE:
            dx, dy = ms.pt.x - self.cx, ms.pt.y - self.cy
            if dx or dy:
                res = c.motion(dx, dy)
                if res:
                    self._return_to(*res)
            return True
        if msg in BUTTONS:
            code, down = BUTTONS[msg]
            c.send_button(code, down)
        elif msg in (WM_XBUTTONDOWN, WM_XBUTTONUP):
            which = (ms.mouseData >> 16) & 0xFFFF
            c.send_button(BTN_SIDE if which == 1 else BTN_EXTRA, msg == WM_XBUTTONDOWN)
        elif msg in (WM_MOUSEWHEEL, WM_MOUSEHWHEEL):
            delta = (ms.mouseData >> 16) & 0xFFFF
            if delta >= 0x8000:
                delta -= 0x10000
            if msg == WM_MOUSEWHEEL:
                c.send_wheel(delta, 0)
            else:
                c.send_wheel(0, delta)
        return True

    # ---------------------------------------------------------- keyboard
    def _kbd_hook(self, n_code, w_param, l_param):
        if n_code == 0:
            kb = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            if not (kb.flags & LLKHF_INJECTED):
                try:
                    if self._on_key(w_param, kb):
                        return 1
                except Exception:
                    log.exception("keyboard hook")
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    def _on_key(self, msg, kb):
        c = self.ctrl
        down = msg in (WM_KEYDOWN, WM_SYSKEYDOWN)
        vk = kb.vkCode
        code = win_to_linux(vk, kb.scanCode, kb.flags & LLKHF_EXTENDED)
        if c.guests and code:
            act = c.hotkey(code, down)
            if act == "toggle":
                c.toggle()
                if c.active is None:
                    self._return_to(None, 0)
                else:
                    self._park()
                return True
            if act == "consume":
                return True
        if c.active is None:
            if self._parked:
                self._return_to(None, 0)
            if down:
                self.held_local.add(vk)
            else:
                self.held_local.discard(vk)
            return False
        if vk in self.held_local:           # was already held before switching
            if not down:
                self.held_local.discard(vk)
                return False                # let Windows see the release
            return True                     # swallow its auto-repeat
        if code:
            c.send_key(code, down)
        return True
