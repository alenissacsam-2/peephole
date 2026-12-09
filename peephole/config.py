"""Settings load/validate/save."""

import json
import logging
import os
import shutil
from dataclasses import asdict, dataclass

from peephole import paths

log = logging.getLogger("peephole")

MODES = ("silent", "deter", "lockdown")
DEFAULT_WARNING = "This laptop is protected. The owner has been alerted and is watching."


@dataclass
class Settings:
    mode: str = "deter"
    arm_delay_s: int = 30
    cooldown_s: int = 60
    max_incidents_per_hour: int = 6
    photos_per_incident: int = 3
    photo_interval_s: float = 1.0
    audio_seconds: int = 10
    camera_watch: bool = True
    camera_index: int = 0
    camera_fps: float = 2.0
    motion_sensitivity: int = 5
    input_watch: bool = True
    power_watch: bool = True
    warning_text: str = DEFAULT_WARNING
    speak_warning: bool = True
    overlay_seconds: int = 120
    drive_enabled: bool = False
    heartbeat_hours: int = 24
    retention_days: int = 30
    start_with_windows: bool = False
    pin_hash: str = ""
    setup_done: bool = False


# numeric field -> (min, max)
_RANGES = {
    "arm_delay_s": (0, 600),
    "cooldown_s": (10, 3600),
    "max_incidents_per_hour": (1, 60),
    "photos_per_incident": (1, 10),
    "photo_interval_s": (0.2, 10),
    "audio_seconds": (0, 60),
    "camera_index": (0, 9),
    "camera_fps": (0.5, 10),
    "motion_sensitivity": (1, 10),
    "overlay_seconds": (10, 3600),
    "heartbeat_hours": (0, 168),
    "retention_days": (1, 365),
}


def _coerce(name: str, default, value):
    """Return a valid value for the field, or the default."""
    if isinstance(default, bool):
        return value if isinstance(value, bool) else default
    if name in _RANGES:
        if isinstance(value, bool) or not isinstance(value, int | float):
            return default
        lo, hi = _RANGES[name]
        v = min(max(value, lo), hi)
        return float(v) if isinstance(default, float) else int(v)
    if not isinstance(value, str):
        return default
    if name == "mode":
        return value if value in MODES else default
    if name == "warning_text":
        return value.strip()[:200].strip() or default
    return value


def load() -> Settings:
    path = paths.config_path()
    d = Settings()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise TypeError("config root is not an object")
    except FileNotFoundError:
        return d
    except (OSError, ValueError, TypeError) as e:
        log.warning("config unreadable (%s); using defaults", e)
        try:
            shutil.copyfile(path, path.with_name("config.json.bad"))
        except OSError:
            pass
        return d
    return Settings(**{k: _coerce(k, v, data[k]) for k, v in asdict(d).items() if k in data})


def save(s: Settings) -> None:
    path = paths.config_path()
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(asdict(s), indent=2), encoding="utf-8")
    os.replace(tmp, path)
