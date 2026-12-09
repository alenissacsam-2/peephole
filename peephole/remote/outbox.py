"""Persistent outbound queue for Telegram."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)


class Outbox:
    def __init__(self, store, telegram):
        self.store = store
        self._telegram = telegram
        self._lock = threading.Lock()

    def set_clients(self, telegram) -> None:
        with self._lock:
            self._telegram = telegram

    def message(self, text: str) -> None:
        self.store.outbox_add("telegram", "message", {"text": text})

    def photos(self, paths, caption: str = "") -> None:
        self.store.outbox_add("telegram", "photos", {"paths": [str(p) for p in paths], "caption": caption})

    def file(self, path, caption: str = "") -> None:
        self.store.outbox_add("telegram", "file", {"path": str(path), "caption": caption})

    def live_photo(self, path, caption: str, message_id: int | None) -> int:
        """Sent now, never queued: the first frame is a new photo, later frames replace it."""
        with self._lock:
            tg = self._telegram
        if tg is None:
            raise RuntimeError("Telegram isn't connected")
        if message_id is None:
            return tg.send_photo(path, caption)["message_id"]
        tg.edit_photo(message_id, path, caption)
        return message_id

    def pending(self) -> int:
        return self.store.outbox_pending()

    def _send_telegram(self, tg, kind: str, p: dict) -> None:
        if kind == "message":
            tg.send_message(p["text"])
        elif kind == "photos":
            paths, caption = p["paths"], p.get("caption", "")
            _check_files(paths)
            if len(paths) == 1:
                tg.send_photo(paths[0], caption)
            else:
                for i in range(0, len(paths), 10):
                    tg.send_media_group(paths[i : i + 10], caption if i == 0 else "")
        elif kind == "file":
            _check_files([p["path"]])
            tg.send_document(p["path"], p.get("caption", ""))
        else:
            raise ValueError(f"unknown kind {kind}")

    def _process(self, row: dict) -> bool:
        """Try one row; False if it was left untouched (no client)."""
        if row["channel"] != "telegram":  # rows queued for a channel that no longer exists
            log.warning("dropped outbox item %s: unsupported channel %s", row["id"], row["channel"])
            self.store.outbox_done(row["id"])
            return True
        with self._lock:
            tg = self._telegram
        if tg is None:
            return False
        try:
            self._send_telegram(tg, row["kind"], row["payload"])
        except (FileNotFoundError, ValueError, KeyError) as e:
            log.warning("dropped outbox item %s: %s", row["id"], e)
            self.store.outbox_done(row["id"])
        except Exception as e:  # noqa: BLE001
            if not getattr(e, "retryable", False):
                log.warning("dropped outbox item %s: %s", row["id"], e)
                self.store.outbox_done(row["id"])
            else:
                wait = getattr(e, "retry_after", None) or min(600, 5 * 2 ** row.get("attempts", 0))
                self.store.outbox_retry(row["id"], time.time() + wait, str(e)[:200])
        else:
            self.store.outbox_done(row["id"])
        return True

    def _drain_once(self) -> int:
        return sum(self._process(r) for r in self.store.outbox_due(time.time()))

    def run(self, stop: threading.Event) -> None:
        while not stop.is_set():
            self._drain_once()
            stop.wait(1.0)

    def flush(self, timeout_s: float) -> None:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline and self._drain_once():
            pass


def _check_files(paths) -> None:
    for p in paths:
        if not Path(p).is_file():
            raise FileNotFoundError(f"missing file {Path(p).name}")
