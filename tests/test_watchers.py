import threading

from peephole.sensors.input_watch import InputWatch
from peephole.sensors.power_watch import PowerWatch
from peephole.system import winapi


def _run(watch, stop, pump):
    t = threading.Thread(target=watch.run, args=(stop,))
    t.start()
    pump()
    stop.set()
    t.join(2)
    assert not t.is_alive()


def test_input_watch_fires_once_on_change(monkeypatch):
    tick, got, stop = [1], [], threading.Event()
    monkeypatch.setattr(winapi, "last_input_tick", lambda: tick[0])
    w = InputWatch(got.append, interval=0.01)

    def pump():
        stop.wait(0.1)
        tick[0] = 2
        stop.wait(0.15)

    _run(w, stop, pump)
    assert got == ["keyboard or mouse used"]


def test_power_watch_only_on_true_to_false(monkeypatch):
    state, got, stop = [None], [], threading.Event()
    monkeypatch.setattr(winapi, "on_ac_power", lambda: state[0])
    w = PowerWatch(got.append, interval=0.01)

    def pump():
        for s in (False, True, True, False, False):
            state[0] = s
            stop.wait(0.08)

    _run(w, stop, pump)
    assert got == ["charger unplugged"]
