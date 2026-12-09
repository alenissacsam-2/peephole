import pytest

from peephole import secretstore


@pytest.fixture
def fake_keyring(monkeypatch):
    d = {}
    monkeypatch.setattr(secretstore.keyring, "get_password", lambda s, n: d.get((s, n)))
    monkeypatch.setattr(secretstore.keyring, "set_password", lambda s, n, v: d.__setitem__((s, n), v))
    monkeypatch.setattr(secretstore.keyring, "delete_password", lambda s, n: d.pop((s, n)))
    monkeypatch.delenv("PEEPHOLE_TELEGRAM_TOKEN", raising=False)
    monkeypatch.delenv("PEEPHOLE_TELEGRAM_CHAT_ID", raising=False)
    return d


def test_set_get_delete(fake_keyring):
    secretstore.set("other_key", "v")
    assert fake_keyring == {("Peephole", "other_key"): "v"}
    assert secretstore.get("other_key") == "v"
    secretstore.delete("other_key")
    assert secretstore.get("other_key") is None


def test_env_override(fake_keyring, monkeypatch):
    secretstore.set("telegram_token", "kr")
    monkeypatch.setenv("PEEPHOLE_TELEGRAM_TOKEN", "env")
    assert secretstore.get("telegram_token") == "env"
    monkeypatch.setenv("PEEPHOLE_TELEGRAM_CHAT_ID", "42")
    assert secretstore.get("telegram_chat_id") == "42"


def test_keyring_errors_swallowed(fake_keyring, monkeypatch, caplog):
    def boom(*a):
        raise RuntimeError("secret-value")

    monkeypatch.setattr(secretstore.keyring, "get_password", boom)
    monkeypatch.setattr(secretstore.keyring, "delete_password", boom)
    assert secretstore.get("telegram_token") is None
    secretstore.delete("telegram_token")  # must not raise
    assert "secret-value" not in caplog.text
