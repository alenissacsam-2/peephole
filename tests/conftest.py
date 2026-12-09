import keyring
import pytest


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("PEEPHOLE_HOME", str(tmp_path))
    return tmp_path


@pytest.fixture(autouse=True)
def _isolated_keyring(monkeypatch):
    """Never read or write the real Windows Credential Manager from tests."""
    d: dict = {}
    monkeypatch.setattr(keyring, "get_password", lambda s, n: d.get((s, n)))
    monkeypatch.setattr(keyring, "set_password", lambda s, n, v: d.__setitem__((s, n), v))
    monkeypatch.setattr(keyring, "delete_password", lambda s, n: d.pop((s, n)))
    monkeypatch.delenv("PEEPHOLE_TELEGRAM_TOKEN", raising=False)
    monkeypatch.delenv("PEEPHOLE_TELEGRAM_CHAT_ID", raising=False)
    return d
