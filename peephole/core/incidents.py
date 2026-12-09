"""Cooldown/merge/rate-limit logic. Pure: the caller passes a monotonic clock."""

from collections import deque
from typing import Literal

Decision = Literal["new", "merge", "suppressed"]


class IncidentTracker:
    def __init__(self, cooldown_s: float, max_per_hour: int):
        self.cooldown_s = cooldown_s
        self.max_per_hour = max_per_hour
        self.reset()

    def reset(self) -> None:
        self._open = False
        self._last = 0.0
        self._starts: deque[float] = deque()  # start times of new incidents in the last hour
        self.merged = 0  # merges into the open (or just closed) incident
        self.suppressed = 0  # caller reads and zeroes it when reporting

    def feed(self, now: float) -> Decision:
        """Call close_due(now) first, or an expired incident's merge count is lost."""
        if self._open and now - self._last <= self.cooldown_s:
            self._last = now
            self.merged += 1
            return "merge"
        while self._starts and now - self._starts[0] >= 3600:
            self._starts.popleft()
        if len(self._starts) >= self.max_per_hour:
            self.suppressed += 1
            return "suppressed"
        self._starts.append(now)
        self._open, self._last, self.merged = True, now, 0
        return "new"

    def close_due(self, now: float) -> bool:
        if self._open and now - self._last > self.cooldown_s:
            self._open = False
            return True
        return False
