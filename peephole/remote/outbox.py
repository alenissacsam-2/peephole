"""Persistent outbound queue for Telegram and Drive."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)


class Outbox:
    def __init__(self, store, telegram, drive):
        self.store = store
        self._telegram = telegram
        self._drive = drive
        self._lock = threading.Lock()

    def set_clients(self, telegram, drive) -> None:
        with self._lock:
            self._telegram, self._drive = telegram, drive

    def message(self, text: str) -> None:
        self.store.outbox_add("telegram", "message", {"text": text})

    def photos(self, paths, caption: str = "") -> None:
        self.store.outbox_add("telegram", "photos", {"paths": [str(p) for p in paths], "caption": caption})

    def file(self, path, caption: str = "") -> None:
        self.store.outbox_add("telegram", "file", {"path": str(path), "caption": caption})

    def drive(self, path) -> None:
        with self._lock:
            if self._drive is None:
                return
        self.store.outbox_add("drive", "drive", {"path": str(path)})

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
        with self._lock:
            tg, drv = self._telegram, self._drive
        client = tg if row["channel"] == "telegram" else drv
        if client is None:
            return False
        try:
            if row["channel"] == "telegram":
                self._send_telegram(client, row["kind"], row["payload"])
            else:
                _check_files([row["payload"]["path"]])
                client.upload(row["payload"]["path"])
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
        with self._lock:
            channels = tuple(c for c, cl in (("telegram", self._telegram), ("drive", self._drive)) if cl)
        if not channels:  # rows for a missing client stay queued without blocking others
            return 0
        return sum(self._process(r) for r in self.store.outbox_due(time.time(), channels=channels))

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
