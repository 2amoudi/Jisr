"""Input injection on Windows with SendInput."""
import ctypes

from .protocol import (BTN_EXTRA, BTN_LEFT, BTN_MIDDLE, BTN_RIGHT, BTN_SIDE, T_BUTTON, T_KEY,
                       T_MOVE, T_RELEASE_ALL, T_WHEEL)
from .winapi import INPUT, LINUX_TO_EXTENDED_SCAN, LINUX_TO_VK, user32, virtual_screen

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_WHEEL, MOUSEEVENTF_HWHEEL = 0x0800, 0x1000
MOUSEEVENTF_VIRTUALDESK, MOUSEEVENTF_ABSOLUTE = 0x4000, 0x8000
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_SCANCODE = 0x0001, 0x0002, 0x0008

BUTTON_FLAGS = {  # code -> (down flag, up flag, mouseData)
    BTN_LEFT: (0x0002, 0x0004, 0),
    BTN_RIGHT: (0x0008, 0x0010, 0),
    BTN_MIDDLE: (0x0020, 0x0040, 0),
    BTN_SIDE: (0x0080, 0x0100, 1),
    BTN_EXTRA: (0x0080, 0x0100, 2),
}


def _send(inp):
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


class WinInjector:
    def __init__(self):
        self.keys, self.buttons = set(), set()

    def size(self):
        _, _, w, h = virtual_screen()
        return w, h

    def move(self, x, y):
        _, _, w, h = virtual_screen()
        inp = INPUT(type=INPUT_MOUSE)
        inp.mi.dx = int(min(max(x, 0), w - 1) * 65535 / (w - 1))
        inp.mi.dy = int(min(max(y, 0), h - 1) * 65535 / (h - 1))
        inp.mi.dwFlags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK
        _send(inp)

    def button(self, code, down):
        if code not in BUTTON_FLAGS:
            return
        fd, fu, data = BUTTON_FLAGS[code]
        (self.buttons.add if down else self.buttons.discard)(code)
        inp = INPUT(type=INPUT_MOUSE)
        inp.mi.dwFlags = fd if down else fu
        inp.mi.mouseData = data
        _send(inp)

    def wheel(self, v, h):
        for amount, flag in ((v, MOUSEEVENTF_WHEEL), (h, MOUSEEVENTF_HWHEEL)):
            if amount:
                inp = INPUT(type=INPUT_MOUSE)
                inp.mi.dwFlags = flag
                inp.mi.mouseData = int(amount) & 0xFFFFFFFF
                _send(inp)

    def key(self, code, down):
        inp = INPUT(type=INPUT_KEYBOARD)
        if code in LINUX_TO_VK:
            inp.ki.wVk = LINUX_TO_VK[code]
            flags = 0
        elif code in LINUX_TO_EXTENDED_SCAN:
            inp.ki.wScan = LINUX_TO_EXTENDED_SCAN[code]
            flags = KEYEVENTF_SCANCODE | KEYEVENTF_EXTENDEDKEY
        elif 0 < code <= 0x58:
            inp.ki.wScan = code
            flags = KEYEVENTF_SCANCODE
        else:
            return
        if not down:
            flags |= KEYEVENTF_KEYUP
        inp.ki.dwFlags = flags
        (self.keys.add if down else self.keys.discard)(code)
        _send(inp)

    def release_all(self):
        for k in list(self.keys):
            self.key(k, False)
        for b in list(self.buttons):
            self.button(b, False)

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
        self.release_all()


KEYEVENTF_UNICODE = 0x0004


def type_unicode(text):
    """Types any text (Arabic, Urdu, emoji...) independent of the keyboard layout."""
    for ch in text:
        if ch == "\n":
            ch = "\r"
        units = ch.encode("utf-16-le")
        for i in range(0, len(units), 2):
            code = int.from_bytes(units[i:i + 2], "little")
            for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
                inp = INPUT(type=INPUT_KEYBOARD)
                inp.ki.wScan = code
                inp.ki.dwFlags = flags
                _send(inp)
