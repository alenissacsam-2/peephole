"""Keyring and env secrets."""

import logging
import os

import keyring

log = logging.getLogger("peephole")

SERVICE = "Peephole"
_ENV = {"telegram_token": "PEEPHOLE_TELEGRAM_TOKEN", "telegram_chat_id": "PEEPHOLE_TELEGRAM_CHAT_ID"}


def get(name: str) -> str | None:
    env = os.environ.get(_ENV.get(name, ""))
    if env:
        return env
    try:
        return keyring.get_password(SERVICE, name)
    except Exception as e:  # noqa: BLE001
        log.warning("keyring get failed for %s: %s", name, type(e).__name__)
        return None


def set(name: str, value: str) -> None:
    keyring.set_password(SERVICE, name, value)


def delete(name: str) -> None:
    try:
        keyring.delete_password(SERVICE, name)
    except Exception as e:  # noqa: BLE001
        log.info("keyring delete failed for %s: %s", name, type(e).__name__)
