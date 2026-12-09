"""State, Trigger, Status."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class State(StrEnum):
    DISARMED = "disarmed"
    ARMING = "arming"
    ARMED = "armed"


@dataclass(frozen=True)
class Trigger:
    kind: str  # input|motion|power|pin|test|manual
    detail: str
    at: datetime  # local, tz-aware


@dataclass
class Status:
    state: State
    mode: str
    armed_since: datetime | None
    arming_left_s: int | None
    active_incident: int | None
    sensors: dict[str, str]  # camera|input|power|mic|telegram|drive -> "ok"|"off"|"error: …"
    last_incident: dict | None
    incidents_today: int
    outbox_pending: int
    on_ac: bool | None
    battery: int | None
