"""Microphone recording to WAV."""

import logging
import wave
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)
RATE = 16000
TARGET = 0.9 * 32767  # loud parts end up near full scale
MAX_GAIN = 30.0  # about +30 dB; more would turn room hiss into noise


def louder(samples: np.ndarray) -> np.ndarray:
    """Laptop mics record quietly: drop the DC offset and lift the level so speech is audible."""
    x = samples.astype(np.float32).ravel()
    if not x.size:
        return x.astype(np.int16)
    x -= x.mean()
    peak = float(np.percentile(np.abs(x), 99.9))  # a single click shouldn't hold the gain down
    if peak > 0:
        x *= min(MAX_GAIN, TARGET / peak)
    return np.clip(x, -32768, 32767).astype(np.int16)


def has_mic() -> bool:
    try:
        import sounddevice as sd

        return sd.query_devices(kind="input") is not None
    except Exception:  # noqa: BLE001
        return False


def record(seconds: float, path: Path) -> Path | None:
    try:
        import sounddevice as sd

        data = sd.rec(int(seconds * RATE), samplerate=RATE, channels=1, dtype="int16")
        sd.wait()
        path = Path(path)
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(louder(data).tobytes())
        return path
    except Exception:
        log.exception("audio recording failed")
        return None
