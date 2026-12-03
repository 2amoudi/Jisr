"""Screen capture + H.264 encoding (host) and decoding (viewer)."""
import fractions
import logging
import os
import sys
import time

import av
import numpy as np

log = logging.getLogger("jisr.rd.media")
IS_WIN = sys.platform == "win32"

QUALITY = {   # name -> (max width, crf, fps)
    "speed": (1280, 30, 30),
    "balanced": (1920, 26, 30),
    "best": (3840, 21, 60),
}


class CaptureError(Exception):
    pass


# ================================================================ capture
class ScreenCapture:
    """grab() -> BGRA numpy array (H, W, 4) or None when nothing changed."""

    def __init__(self):
        self.backend = None
        self._dx = None
        self._mss = None
        self._prev_probe = None
        self.left = self.top = 0
        if IS_WIN:
            try:
                import dxcam
                self._dx = dxcam.create(output_color="BGRA")
                if self._dx is None:
                    raise RuntimeError("no DXGI output")
                frame = None
                for _ in range(20):
                    frame = self._dx.grab()
                    if frame is not None:
                        break
                    time.sleep(0.02)
                self.width, self.height = self._dx.width, self._dx.height
                self._last = frame
                self.backend = "dxgi"
            except Exception as ex:
                log.info("DXGI capture unavailable (%s), using GDI", ex)
                self._dx = None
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
        if self._dx is not None:
            frame = self._dx.grab()
            if frame is None:
                return self._last if force else None
            self._last = frame
            return frame
        shot = self._mss.grab(self._mon)
        arr = np.frombuffer(shot.bgra, dtype=np.uint8).reshape(shot.height, shot.width, 4)
        probe = arr[::7, ::5, :3]
        if not force and self._prev_probe is not None and np.array_equal(probe, self._prev_probe):
            return None
        self._prev_probe = probe.copy()
        return arr

    def close(self):
        try:
            if self._dx is not None:
                self._dx.release()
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
        self.set_quality(quality)

    def set_quality(self, quality):
        self.quality = quality if quality in QUALITY else "balanced"
        max_w, self.crf, self.fps = QUALITY[self.quality]
        scale = min(1.0, max_w / self.src_w)
        self.w = max(2, int(self.src_w * scale) // 2 * 2)
        self.h = max(2, int(self.src_h * scale) // 2 * 2)
        self._open()

    def _open(self):
        cc = av.CodecContext.create("libx264", "w")
        cc.width, cc.height = self.w, self.h
        cc.pix_fmt = "yuv420p"
        cc.time_base = fractions.Fraction(1, 1000)
        cc.options = {"preset": "ultrafast", "tune": "zerolatency", "crf": str(self.crf),
                      "g": "600", "bf": "0", "threads": str(min(4, os.cpu_count() or 2)),
                      "x264-params": "repeat-headers=1:sliced-threads=1"}
        self.cc = cc
        self.t0 = time.monotonic()
        self.force_key = True

    def encode(self, bgra):
        frame = av.VideoFrame.from_ndarray(bgra, format="bgra")
        frame = frame.reformat(width=self.w, height=self.h, format="yuv420p")
        frame.pts = int((time.monotonic() - self.t0) * 1000)
        if self.force_key:
            frame.pict_type = av.video.frame.PictureType.I
            self.force_key = False
        out = []
        for p in self.cc.encode(frame):
            out.append((bool(p.is_keyframe), bytes(p)))
        return out


# ================================================================ decoder
class Decoder:
    def __init__(self):
        self.cc = av.CodecContext.create("h264", "r")
        self.cc.thread_type = "SLICE"

    def decode(self, data):
        """Returns (bgra ndarray, w, h) for the newest decoded frame, or None."""
        last = None
        for frame in self.cc.decode(av.Packet(data)):
            last = frame
        if last is None:
            return None
        return last.to_ndarray(format="bgra"), last.width, last.height
