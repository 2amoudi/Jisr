"""US-layout character -> (Linux keycode, needs shift). Used to type text sent from phones."""
_ROWS = {
    "1234567890": 2, "qwertyuiop": 16, "asdfghjkl": 30, "zxcvbnm": 44,
}
_SHIFTED = {"!": "1", "@": "2", "#": "3", "$": "4", "%": "5", "^": "6", "&": "7", "*": "8",
            "(": "9", ")": "0", "_": "-", "+": "=", "{": "[", "}": "]", "|": "\\", ":": ";",
            '"': "'", "<": ",", ">": ".", "?": "/", "~": "`"}
_SINGLE = {"-": 12, "=": 13, "[": 26, "]": 27, "\\": 43, ";": 39, "'": 40, "`": 41, ",": 51,
           ".": 52, "/": 53, " ": 57, "\n": 28, "\t": 15}
KEYS = {}
for row, first in _ROWS.items():
    for i, ch in enumerate(row):
        KEYS[ch] = first + i
KEYS.update(_SINGLE)


def char_to_keys(ch):
    if ch in KEYS:
        return KEYS[ch], False
    if ch.isalpha() and ch.lower() in KEYS and ch.isascii():
        return KEYS[ch.lower()], True
    if ch in _SHIFTED:
        return KEYS[_SHIFTED[ch]], True
    return None
