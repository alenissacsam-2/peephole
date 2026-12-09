"""Fires when keyboard/mouse input is detected (GetLastInputInfo tick changes)."""

import logging
import threading
from collections.abc import Callable

from peephole.system import winapi

log = logging.getLogger(__name__)


class InputWatch:
    def __init__(self, on_input: Callable[[str], None], interval: float = 0.5):
        self.on_input = on_input
        self.interval = interval
        self.health = "ok"

    def run(self, stop: threading.Event) -> None:
        last = winapi.last_input_tick()
        while not stop.wait(self.interval):
            try:
                tick = winapi.last_input_tick()
                self.health = "ok"
            except Exception as e:  # noqa: BLE001
                self.health = f"error: {e}"
                continue
            if tick != last:
                last = tick
                try:
                    self.on_input("keyboard or mouse used")
                except Exception:
                    log.exception("on_input callback failed")
