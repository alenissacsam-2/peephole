"""Fires when AC power is lost."""

import logging
import threading
from collections.abc import Callable

from peephole.system import winapi

log = logging.getLogger(__name__)


class PowerWatch:
    def __init__(self, on_unplug: Callable[[str], None], interval: float = 2.0):
        self.on_unplug = on_unplug
        self.interval = interval
        self.health = "ok"

    def run(self, stop: threading.Event) -> None:
        last = winapi.on_ac_power()
        while not stop.wait(self.interval):
            try:
                ac = winapi.on_ac_power()
                self.health = "ok"
            except Exception as e:  # noqa: BLE001
                self.health = f"error: {e}"
                continue
            if last is True and ac is False:
                try:
                    self.on_unplug("charger unplugged")
                except Exception:
                    log.exception("on_unplug callback failed")
            if ac is not None:
                last = ac
