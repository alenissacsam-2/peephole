"""Caption bar under a captured image."""

import cv2
import numpy as np

LINE_H, PAD = 22, 10
BAR_BGR = (31, 23, 20)  # #14171F
FONT = cv2.FONT_HERSHEY_SIMPLEX


def _fit(text: str, width: int) -> str:
    avail = width - 2 * PAD
    if cv2.getTextSize(text, FONT, 0.5, 1)[0][0] <= avail:
        return text
    while text and cv2.getTextSize(text + "...", FONT, 0.5, 1)[0][0] > avail:
        text = text[:-1]
    return text + "..."


def stamp(bgr: np.ndarray, lines: list[str]) -> np.ndarray:
    lines = lines[:3]
    w = bgr.shape[1]
    bar = np.empty((LINE_H * len(lines) + PAD, w, 3), np.uint8)
    bar[:] = BAR_BGR
    for i, line in enumerate(lines):
        y = PAD // 2 + LINE_H * i + 16
        cv2.putText(bar, _fit(line, w), (PAD, y), FONT, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
    return np.vstack([bgr, bar])
