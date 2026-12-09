"""Haar face detection and LBPH owner recognition."""

import logging
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger(__name__)
_cascade: cv2.CascadeClassifier | None = None
OWNER_DISTANCE = 70


def _detector() -> cv2.CascadeClassifier:
    global _cascade
    if _cascade is None:
        _cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    return _cascade


def _gray(bgr: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr


def detect(bgr: np.ndarray) -> list[tuple[int, int, int, int]]:
    gray = cv2.equalizeHist(_gray(bgr))
    found = _detector().detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(60, 60))
    return [(int(x), int(y), int(w), int(h)) for x, y, w, h in found]


def _crop(bgr: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    x, y, w, h = box
    return cv2.resize(cv2.equalizeHist(_gray(bgr))[y : y + h, x : x + w], (200, 200))


class FaceBook:
    def __init__(self, refs_dir: Path):
        self.refs_dir = Path(refs_dir)
        self.model_path = self.refs_dir / "lbph.yml"
        self._rec = None

    def train(self) -> int:
        crops = []
        for p in sorted(self.refs_dir.glob("ref-*.jpg")):
            img = cv2.imread(str(p))
            if img is None:
                continue
            boxes = detect(img)
            if boxes:
                crops.append(_crop(img, max(boxes, key=lambda b: b[2] * b[3])))
        if not crops:
            return 0
        rec = cv2.face.LBPHFaceRecognizer_create()
        rec.train(crops, np.zeros(len(crops), dtype=np.int32))
        rec.write(str(self.model_path))
        self._rec = rec
        return len(crops)

    def load(self) -> bool:
        if not self.model_path.exists():
            return False
        try:
            rec = cv2.face.LBPHFaceRecognizer_create()
            rec.read(str(self.model_path))
        except cv2.error:
            log.exception("could not load face model")
            return False
        self._rec = rec
        return True

    def tag(self, bgr: np.ndarray) -> str:
        boxes = detect(bgr)
        if not boxes:
            return "no face"
        if self._rec is None and not self.load():
            return "unknown"
        for box in boxes:
            _, dist = self._rec.predict(_crop(bgr, box))
            if dist < OWNER_DISTANCE:
                return "owner"
        return "unknown"
