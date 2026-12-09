"""Data directory layout under %LOCALAPPDATA%/Peephole (or PEEPHOLE_HOME)."""

import os
from datetime import date
from pathlib import Path


def _mkdir(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    return p


def home() -> Path:
    env = os.environ.get("PEEPHOLE_HOME")
    base = (
        Path(env)
        if env
        else Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Peephole"
    )
    return _mkdir(base)


def config_path() -> Path:
    return home() / "config.json"


def db_path() -> Path:
    return home() / "peephole.db"


def log_dir() -> Path:
    return _mkdir(home() / "logs")


def captures_dir(day: date) -> Path:
    return _mkdir(home() / "captures" / day.isoformat())


def snaps_dir() -> Path:
    return _mkdir(home() / "snaps")


def refs_dir() -> Path:
    return _mkdir(home() / "refs")


def drive_client_path() -> Path:
    return home() / "drive_client.json"
