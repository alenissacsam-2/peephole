"""Telegram Bot API client, command poller and chat discovery."""

from __future__ import annotations

import contextlib
import json
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

import requests

log = logging.getLogger(__name__)

MAX_TEXT = 4096
MAX_CAPTION = 1024
FAILED_REPLY = "That command failed. Check the laptop log."


class TelegramError(Exception):
    def __init__(self, message: str, retryable: bool = False, retry_after: float | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.retry_after = retry_after


class TelegramClient:
    def __init__(self, token: str, chat_id: str, session: requests.Session | None = None):
        self._token = token
        self.chat_id = str(chat_id)
        self._session = session or requests.Session()

    def _call(self, method: str, data=None, files=None, timeout=(10, 60)):
        url = f"https://api.telegram.org/bot{self._token}/{method}"
        try:
            r = self._session.post(url, data=data, files=files, timeout=timeout)
        except (requests.ConnectionError, requests.Timeout) as e:
            # Exception text can embed the URL (and so the token); report only the type.
            raise TelegramError(f"{method}: network error ({type(e).__name__})", True) from None
        try:
            body = r.json()
        except ValueError:
            body = {}
        if r.status_code == 200 and body.get("ok", True):
            return body.get("result")
        desc = str(body.get("description", "")).replace(self._token, "***")
        retry_after = (body.get("parameters") or {}).get("retry_after")
        retryable = r.status_code == 429 or r.status_code >= 500
        raise TelegramError(
            f"{method}: HTTP {r.status_code} {desc}".strip(),
            retryable,
            float(retry_after) if retry_after is not None else None,
        )

    def get_me(self) -> dict:
        return self._call("getMe", timeout=(10, 30))

    def send_message(self, text: str) -> None:
        self._call(
            "sendMessage",
            data={"chat_id": self.chat_id, "text": text[:MAX_TEXT]},
            timeout=(10, 30),
        )

    def set_commands(self, commands: list[tuple[str, str]]) -> None:
        """Fill the menu Telegram shows when you type "/"."""
        menu = [{"command": c, "description": d[:256]} for c, d in commands]
        self._call("setMyCommands", data={"commands": json.dumps(menu)}, timeout=(10, 30))

    def edit_photo(self, message_id: int, path, caption: str = "") -> None:
        """Swap the photo of a message already sent (live view)."""
        media = {"type": "photo", "media": "attach://photo", "caption": caption[:MAX_CAPTION]}
        with open(path, "rb") as f:
            self._call(
                "editMessageMedia",
                data={"chat_id": self.chat_id, "message_id": message_id, "media": json.dumps(media)},
                files={"photo": (Path(path).name, f)},
            )

    def _upload(self, method: str, field: str, path, caption: str):
        with open(path, "rb") as f:
            return self._call(
                method,
                data={"chat_id": self.chat_id, "caption": caption[:MAX_CAPTION]},
                files={field: (Path(path).name, f)},
            )

    def send_photo(self, path, caption: str = "") -> dict:
        return self._upload("sendPhoto", "photo", path, caption) or {}

    def send_document(self, path, caption: str = "") -> None:
        self._upload("sendDocument", "document", path, caption)

    def send_media_group(self, paths, caption: str = "") -> None:
        assert 1 <= len(paths) <= 10, "media group takes 1-10 photos"
        media, files = [], {}
        with contextlib.ExitStack() as stack:
            for i, p in enumerate(paths):
                item = {"type": "photo", "media": f"attach://photo{i}"}
                if i == 0 and caption:
                    item["caption"] = caption[:MAX_CAPTION]
                media.append(item)
                files[f"photo{i}"] = (Path(p).name, stack.enter_context(open(p, "rb")))
            self._call(
                "sendMediaGroup",
                data={"chat_id": self.chat_id, "media": json.dumps(media)},
                files=files,
            )

    def get_updates(self, offset: int | None, timeout: int = 25) -> list[dict]:
        data = {"timeout": timeout, "allowed_updates": '["message"]'}
        if offset is not None:
            data["offset"] = offset
        return self._call("getUpdates", data=data, timeout=(10, timeout + 10)) or []


class TelegramPoller:
    def __init__(
        self,
        client,
        store,
        handle: Callable[[str], str | None],
        started_at: float,
        menu: list[tuple[str, str]] | None = None,
    ):
        self.client = client
        self.store = store
        self.handle = handle
        self.started_at = started_at
        self.menu = menu
        self.health = "ok"

    def _set_menu(self) -> None:
        try:
            self.client.set_commands(self.menu)
            self.menu = None
        except TelegramError as e:
            log.warning("could not set the command menu: %s", e)
            if not e.retryable:
                self.menu = None  # a bad menu must not be retried forever

    def _offset(self) -> int | None:
        v = self.store.get("tg_offset")
        return int(v) if v and v.lstrip("-").isdigit() else None

    def _process(self, update: dict) -> None:
        msg = update.get("message")
        if not msg or str((msg.get("chat") or {}).get("id")) != str(self.client.chat_id):
            return
        text = msg.get("text")
        if not text or msg.get("date", 0) < self.started_at - 60:
            return
        try:
            reply = self.handle(text)
        except Exception:
            log.exception("command failed")
            reply = FAILED_REPLY
        if reply is not None:
            self.client.send_message(reply)

    def run(self, stop: threading.Event) -> None:
        delay = 5.0
        while not stop.is_set():
            if self.menu:
                self._set_menu()
            try:
                updates = self.client.get_updates(self._offset(), timeout=25)
                for u in updates:
                    try:
                        self._process(u)
                    except TelegramError as e:  # reply lost; don't re-read the update
                        log.warning("reply failed: %s", e)
                if updates:
                    self.store.set("tg_offset", str(max(u["update_id"] for u in updates) + 1))
                self.health = "ok"
                delay = 5.0
            except Exception as e:  # noqa: BLE001
                self.health = f"error: {e}"
                log.warning("telegram poll failed: %s", e)
                stop.wait(delay)
                delay = min(60.0, delay * 2)


def discover_chat(
    token: str,
    timeout_s: float = 120,
    stop: threading.Event | None = None,
    session: requests.Session | None = None,
) -> tuple[str, str] | None:
    """Wait for a /start message; return (chat_id, display name) or None."""
    client = TelegramClient(token, "", session)
    stop = stop or threading.Event()
    deadline = time.monotonic() + timeout_s
    offset = None
    while not stop.is_set() and time.monotonic() < deadline:
        try:
            updates = client.get_updates(offset, timeout=10)
        except TelegramError as e:
            if not e.retryable:
                raise
            stop.wait(2)
            continue
        for u in updates:
            offset = u["update_id"] + 1
            msg = u.get("message") or {}
            if str(msg.get("text", "")).startswith("/start"):
                chat = msg.get("chat") or {}
                name = chat.get("first_name") or chat.get("title") or chat.get("username") or ""
                with contextlib.suppress(TelegramError):
                    client.get_updates(offset, timeout=0)  # confirm so it isn't re-read
                return str(chat["id"]), name
    return None
