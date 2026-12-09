"""Spoken warning (SAPI) and chime."""

import logging
import winsound

log = logging.getLogger(__name__)


def speak(text: str) -> None:
    try:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        try:
            voice = win32com.client.Dispatch("SAPI.SpVoice")
            voice.Volume = 100
            voice.Speak(text)
        finally:
            pythoncom.CoUninitialize()
    except Exception:
        log.exception("speech failed")


def chime() -> None:
    try:
        winsound.PlaySound("SystemExclamation", winsound.SND_ALIAS | winsound.SND_ASYNC)
    except Exception:
        log.exception("chime failed")
