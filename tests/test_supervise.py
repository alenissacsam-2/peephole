import sys
import threading
import time

from peephole.core import supervise as sv


def test_restarts_after_crash(monkeypatch):
    stop = threading.Event()
    calls = []
    waits = []
    monkeypatch.setattr(stop, "wait", lambda t: waits.append(t) or False)

    def fn(s):
        calls.append(1)
        if len(calls) < 4:
            raise RuntimeError("x")
        stop.set()  # then returns normally

    sv.supervise("t", fn, stop).join(2)
    assert len(calls) == 4 and waits == [1.0, 2.0, 4.0]


def test_backoff_capped(monkeypatch):
    stop = threading.Event()
    waits = []

    def wait(t):
        waits.append(t)
        return len(waits) >= 8

    monkeypatch.setattr(stop, "wait", wait)

    def fn(s):
        raise RuntimeError("x")

    sv.supervise("t", fn, stop).join(2)
    assert waits == [1, 2, 4, 8, 16, 30, 30, 30]


def test_stop_interrupts_backoff():
    stop = threading.Event()

    def fn(s):
        raise RuntimeError("x")

    t = sv.supervise("t", fn, stop)
    assert t.daemon
    time.sleep(0.1)
    stop.set()
    t.join(1)
    assert not t.is_alive()


def test_install_excepthooks():
    old = sys.excepthook, threading.excepthook
    try:
        sv.install_excepthooks()
        assert sys.excepthook is not old[0] and threading.excepthook is not old[1]
    finally:
        sys.excepthook, threading.excepthook = old
