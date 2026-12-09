"""Webcam access (shared lock), pure motion detector, and the motion-watch loop."""

import logging
import threading
from collections.abc import Callable

import cv2
import numpy as np

cv2.setNumThreads(1)
log = logging.getLogger(__name__)


class Camera:
    def __init__(self, index: int = 0):
        self.index = index
        self._cap: cv2.VideoCapture | None = None
        self._lock = threading.Lock()

    @property
    def is_open(self) -> bool:
        return self._cap is not None

    def open(self) -> bool:
        with self._lock:
            if self._cap is not None:
                return True
            cap = cv2.VideoCapture(self.index, cv2.CAP_DSHOW)
            if not cap.isOpened():
                cap.release()
                return False
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            for _ in range(5):  # auto-exposure warm-up
                cap.read()
            self._cap = cap
            return True

    def close(self) -> None:
        with self._lock:
            if self._cap is not None:
                self._cap.release()
                self._cap = None

    def frame(self) -> np.ndarray | None:
        with self._lock:
            if self._cap is None:
                return None
            try:
                ok, img = self._cap.read()
            except cv2.error:
                return None
            return img if ok and img is not None else None


class MotionDetector:
    LEARN_FRAMES = 6

    def __init__(self, sensitivity: int = 3):
        self.ratio = 0.10 * 0.7 ** (sensitivity - 1)
        self.reset()

    def reset(self) -> None:
        self._bg: np.ndarray | None = None
        self._n = 0
        self._streak = 0

    def feed(self, gray: np.ndarray) -> bool:
        g = cv2.GaussianBlur(gray, (5, 5), 0)
        if self._bg is None:
            self._bg = g.astype(np.float32)
        self._n += 1
        diff = cv2.absdiff(g, cv2.convertScaleAbs(self._bg))
        ratio = float(np.count_nonzero(diff > 25)) / diff.size
        if self._n <= self.LEARN_FRAMES:
            cv2.accumulateWeighted(g, self._bg, 0.1)
            return False
        if ratio > 0.6 and _corners_changed(diff):  # lighting change; a person up close leaves corners intact
            self._bg = g.astype(np.float32)
            self._streak = 0
            return False
        cv2.accumulateWeighted(g, self._bg, 0.1)
        self._streak = self._streak + 1 if ratio > self.ratio else 0
        return self._streak >= 2


def _corners_changed(diff: np.ndarray) -> bool:
    h, w = diff.shape[0] // 5, diff.shape[1] // 5
    corners = (diff[:h, :w], diff[:h, -w:], diff[-h:, :w], diff[-h:, -w:])
    return all(np.count_nonzero(c > 25) > 0.6 * c.size for c in corners)


class CameraWatch:
    def __init__(
        self,
        camera: Camera,
        fps: float,
        sensitivity: int,
        on_motion: Callable[[str], None],
    ):
        self.camera = camera
        self.fps = fps
        self.detector = MotionDetector(sensitivity)
        self.on_motion = on_motion
        self.health = "ok"

    def run(self, stop: threading.Event) -> None:
        try:
            while not stop.is_set():
                if not self.camera.is_open and not self.camera.open():
                    self.health = "error: camera unavailable"
                    if stop.wait(10):
                        return
                    continue
                self.health = "ok"
                self.detector.reset()
                if not self._loop(stop):
                    self.camera.close()
                    self.health = "error: camera read failed"
                    if stop.wait(10):
                        return
        finally:
            self.camera.close()

    def _loop(self, stop: threading.Event) -> bool:
        """Returns False on read failure, True when stopped."""
        period = 1.0 / max(self.fps, 0.1)
        while not stop.is_set():
            img = self.camera.frame()
            if img is None:
                return False
            gray = cv2.cvtColor(cv2.resize(img, (160, 120)), cv2.COLOR_BGR2GRAY)
            if self.detector.feed(gray):
                try:
                    self.on_motion("motion near the laptop")
                except Exception:
                    log.exception("on_motion callback failed")
            stop.wait(period)
        return True
