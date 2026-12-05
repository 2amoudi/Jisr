"""Screen capture + H.264 (OpenH264) through the tiny native jisrcodec library."""
import ctypes
import logging
import os
import sys

log = logging.getLogger("jisr.rd.media")
IS_WIN = sys.platform == "win32"

QUALITY = {   # name -> (max width, fps, bitrate kbps at 1080p, max QP)
    "speed": (1280, 30, 2500, 38),
    "balanced": (2560, 60, 6000, 32),
    "best": (7680, 60, 12000, 26),
}

_u8p = ctypes.POINTER(ctypes.c_uint8)
_lib = None


class CaptureError(Exception):
    pass


def native():
    global _lib
    if _lib is not None:
        return _lib
    base = getattr(sys, "_MEIPASS", None)
    base = os.path.join(base, "jisr", "native") if base else \
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "native")
    if IS_WIN:
        d = os.path.join(base, "win64")
        os.add_dll_directory(d)
        L = ctypes.CDLL(os.path.join(d, "jisrcodec.dll"))
    else:
        L = ctypes.CDLL(os.path.join(base, "linux", "libjisrcodec.so"))
    vp, ci = ctypes.c_void_p, ctypes.c_int
    L.jc_enc_new.argtypes = [ci, ci, ctypes.c_float, ci, ci, ci]
    L.jc_enc_new.restype = vp
    L.jc_enc_frame.argtypes = [vp, vp, ci, ci, ci, ci, ctypes.POINTER(_u8p), ctypes.POINTER(ci)]
    L.jc_enc_frame.restype = ci
    L.jc_enc_free.argtypes = [vp]
    L.jc_dec_new.argtypes = []
    L.jc_dec_new.restype = vp
    L.jc_dec_frame.argtypes = [vp, ctypes.c_char_p, ci, ctypes.POINTER(_u8p),
                               ctypes.POINTER(ci), ctypes.POINTER(ci)]
    L.jc_dec_frame.restype = ci
    L.jc_dec_free.argtypes = [vp]
    if IS_WIN:
        L.jc_cap_new.argtypes = [ctypes.POINTER(ci)] * 4
        L.jc_cap_new.restype = vp
        L.jc_cap_grab.argtypes = [vp, ci, ci, ctypes.POINTER(_u8p)]
        L.jc_cap_grab.restype = ci
        L.jc_cap_free.argtypes = [vp]
    _lib = L
    return L


class Frame:
    """A captured BGRA image: address + stride (+ the object keeping the memory alive)."""
    __slots__ = ("addr", "stride", "w", "h", "keep")

    def __init__(self, addr, stride, w, h, keep=None):
        self.addr, self.stride, self.w, self.h, self.keep = addr, stride, w, h, keep


# ================================================================ capture
class ScreenCapture:
    """grab(force) -> Frame, or None when the screen did not change."""

    def __init__(self):
        self.backend = None
        self._cap = None
        self._mss = None
        self._prev = None
        self.left = self.top = 0
        if IS_WIN:
            try:
                L = native()
                w, h, left, top = (ctypes.c_int() for _ in range(4))
                cap = L.jc_cap_new(ctypes.byref(w), ctypes.byref(h), ctypes.byref(left),
                                   ctypes.byref(top))
                if cap:
                    self._cap = cap
                    self.width, self.height = w.value, h.value
                    self.left, self.top = left.value, top.value
                    self.backend = "dxgi"
            except Exception as ex:
                log.info("DXGI capture unavailable: %s", ex)
        if self.backend is None:
            if not IS_WIN and os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
                raise CaptureError("wayland")
            import mss
            self._mss = mss.mss()
            mon = self._mss.monitors[1] if IS_WIN else self._mss.monitors[0]
            self._mon = mon
            self.left, self.top = mon["left"], mon["top"]
            self.width, self.height = mon["width"], mon["height"]
            self.backend = "gdi" if IS_WIN else "x11"
        log.info("capture backend %s %dx%d", self.backend, self.width, self.height)

    def grab(self, force=False):
        if self._cap is not None:
            ptr = _u8p()
            r = native().jc_cap_grab(self._cap, 16, 1 if force else 0, ctypes.byref(ptr))
            if r == 1:
                return Frame(ctypes.addressof(ptr.contents), self.width * 4, self.width, self.height)
            if r < 0:
                raise CaptureError("capture lost")
            return None
        shot = self._mss.grab(self._mon)
        raw = shot.raw                         # a fresh bytearray (BGRA) for every grab
        if not force and self._prev is not None and raw == self._prev:
            return None
        self._prev = raw
        buf = (ctypes.c_char * len(raw)).from_buffer(raw)
        return Frame(ctypes.addressof(buf), shot.width * 4, shot.width, shot.height, keep=(raw, buf))

    def close(self):
        try:
            if self._cap is not None:
                native().jc_cap_free(self._cap)
                self._cap = None
        except Exception:
            pass
        try:
            if self._mss is not None:
                self._mss.close()
        except Exception:
            pass


# ================================================================ encoder
class Encoder:
    def __init__(self, src_w, src_h, quality="balanced"):
        self.src_w, self.src_h = src_w, src_h
        self.h264 = None
        self.set_quality(quality)

    def set_quality(self, quality):
        self.quality = quality if quality in QUALITY else "balanced"
        max_w, self.fps, kbps, max_qp = QUALITY[self.quality]
        scale = min(1.0, max_w / self.src_w)
        self.w = max(16, int(self.src_w * scale) // 2 * 2)
        self.h = max(16, int(self.src_h * scale) // 2 * 2)
        pixels_ratio = (self.w * self.h) / (1920 * 1080)
        kbps = int(kbps * max(0.5, min(2.0, pixels_ratio)))
        self.close()
        self.h264 = native().jc_enc_new(self.w, self.h, float(self.fps), kbps,
                                         min(4, os.cpu_count() or 2), max_qp)
        if not self.h264:
            raise RuntimeError("H.264 encoder failed to start")
        self.force_key = True

    def encode(self, frame):
        """Returns a list of (is_key, bytes)."""
        out = _u8p()
        key = ctypes.c_int(0)
        n = native().jc_enc_frame(self.h264, frame.addr, frame.stride, frame.w, frame.h,
                                  1 if self.force_key else 0, ctypes.byref(out), ctypes.byref(key))
        self.force_key = False
        if n <= 0:
            return []
        return [(bool(key.value), ctypes.string_at(out, n))]

    def close(self):
        if self.h264:
            native().jc_enc_free(self.h264)
            self.h264 = None

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


# ================================================================ decoder
class Decoder:
    def __init__(self):
        self.h264 = native().jc_dec_new()
        if not self.h264:
            raise RuntimeError("H.264 decoder failed to start")

    def decode(self, data):
        """Returns (bgra_bytes, w, h) or None. Raises ValueError on a broken stream."""
        out = _u8p()
        w, h = ctypes.c_int(), ctypes.c_int()
        r = native().jc_dec_frame(self.h264, data, len(data), ctypes.byref(out),
                                  ctypes.byref(w), ctypes.byref(h))
        if r < 0:
            raise ValueError("decode error")
        if r == 0:
            return None
        if r == 2:
            self.damaged = True
        return ctypes.string_at(out, w.value * h.value * 4), w.value, h.value

    def __del__(self):
        try:
            native().jc_dec_free(self.h264)
        except Exception:
            pass
