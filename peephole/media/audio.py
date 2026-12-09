"""Microphone recording to WAV."""

import logging
import wave
from pathlib import Path

log = logging.getLogger(__name__)
RATE = 16000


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
            w.writeframes(data.tobytes())
        return path
    except Exception:
        log.exception("audio recording failed")
        return None
