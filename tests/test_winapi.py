import pytest

from peephole.system import winapi


def test_last_input_tick():
    assert isinstance(winapi.last_input_tick(), int)


def test_power():
    assert winapi.on_ac_power() in (True, False, None)
    b = winapi.battery_percent()
    assert b is None or 0 <= b <= 100


def test_keep_awake():
    winapi.keep_awake(True)
    winapi.keep_awake(False)


def test_single_instance():
    name = "Local\\PeepholeTest-single"
    first = winapi.single_instance(name)
    assert first is not None
    try:
        assert winapi.single_instance(name) is None
    finally:
        winapi._k32.CloseHandle(first)
    again = winapi.single_instance(name)
    assert again is not None
    winapi._k32.CloseHandle(again)


class _FakeKey:
    def __init__(self, store):
        self.store = store

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def fake_reg(monkeypatch):
    store = {}
    key = _FakeKey(store)
    monkeypatch.setattr(winapi.winreg, "CreateKey", lambda root, sub: key)
    monkeypatch.setattr(winapi.winreg, "OpenKey", lambda root, sub: key)
    monkeypatch.setattr(winapi.winreg, "SetValueEx", lambda k, n, r, t, v: k.store.__setitem__(n, v))

    def delete(k, n):
        if n not in k.store:
            raise FileNotFoundError
        del k.store[n]

    def query(k, n):
        if n not in k.store:
            raise FileNotFoundError
        return k.store[n], 1

    monkeypatch.setattr(winapi.winreg, "DeleteValue", delete)
    monkeypatch.setattr(winapi.winreg, "QueryValueEx", query)
    return store


def test_autostart(fake_reg):
    assert not winapi.autostart_enabled()
    winapi.set_autostart(True, "cmd.exe /c x")
    assert fake_reg == {"Peephole": "cmd.exe /c x"} and winapi.autostart_enabled()
    winapi.set_autostart(False, "")
    winapi.set_autostart(False, "")  # idempotent
    assert not winapi.autostart_enabled()
