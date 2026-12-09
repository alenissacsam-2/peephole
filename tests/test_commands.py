from datetime import datetime
from types import SimpleNamespace as NS

import pytest

from peephole.remote.commands import handle


class FakeGuard:
    def __init__(self, status=None, incidents=()):
        self.calls, self._status, self._inc = [], status, list(incidents)

    def __getattr__(self, name):
        def f(*a, **k):
            self.calls.append((name, a, k))
            return f"{name} ok"

        return f

    def status(self):
        return self._status

    def recent_incidents(self, n):
        self.calls.append(("recent_incidents", (n,), {}))
        return self._inc


def status(**kw):
    d = dict(  # noqa: C408
        state="armed",
        mode="deter",
        armed_since=datetime(2026, 12, 9, 9, 14),
        arming_left_s=None,
        active_incident=None,
        sensors={"camera": "ok", "input": "ok", "power": "ok", "mic": "ok"},
        last_incident={"id": 12, "started_at": "2026-12-09T11:02:00", "reasons": ["keyboard or mouse used"]},
        incidents_today=1,
        outbox_pending=0,
        on_ac=True,
        battery=74,
    )
    d.update(kw)
    return NS(**d)


def test_status_armed():
    out = handle(FakeGuard(status()), "/status")
    assert out.splitlines() == [
        "Guarding · deter",
        "Since 09:14",
        "Camera ok · Input ok · Charger ok · Mic ok",
        "Battery 74 % · on charger",
        "Last incident #12 · 11:02 · keyboard or mouse used",
        "Queued messages: 0",
    ]


def test_status_variants():
    out = handle(
        FakeGuard(
            status(
                state="arming",
                arming_left_s=23,
                on_ac=False,
                last_incident=None,
                sensors={"camera": "error: busy"},
                battery=None,
            )
        ),
        "/status",
    )
    assert "Arming · 23 s left" in out and "on battery" in out and "No incidents yet" in out
    assert "Camera error" in out and "busy" not in out
    assert handle(FakeGuard(status(state="disarmed")), "/status").startswith("Not guarding")


@pytest.mark.parametrize(
    "text,call",
    [
        ("/arm", ("arm", ("telegram",), {"immediate": True})),
        ("/ARM@peepbot", ("arm", ("telegram",), {"immediate": True})),
        ("/disarm", ("disarm", ("telegram",), {})),
        ("/mode LOCKDOWN", ("set_mode", ("lockdown", "telegram"), {})),
        ("/snap", ("snap", ("telegram",), {})),
        ("/listen", ("listen", (10, "telegram"), {})),
        ("/listen 60", ("listen", (60, "telegram"), {})),
        ("/warn", ("warn", (None, "telegram"), {})),
        ("/warn Hands off", ("warn", ("Hands off", "telegram"), {})),
        ("/say hello there", ("say", ("hello there", "telegram"), {})),
        ("/lock", ("lock", ("telegram",), {})),
    ],
)
def test_guard_calls(text, call):
    g = FakeGuard()
    assert handle(g, text) == f"{call[0]} ok"
    assert g.calls == [call]


@pytest.mark.parametrize(
    "text,usage",
    [
        ("/mode", "/mode"),
        ("/mode loud", "/mode"),
        ("/listen 0", "/listen"),
        ("/listen 61", "/listen"),
        ("/listen abc", "/listen"),
        ("/say", "/say"),
        ("/log 11", "/log"),
        ("/log x", "/log"),
    ],
)
def test_bad_args(text, usage):
    g = FakeGuard()
    out = handle(g, text)
    assert out.startswith("Usage: " + usage) and "\n" not in out and g.calls == []


def test_log():
    inc = [
        {
            "id": 12,
            "started_at": "2026-12-09T11:02:00",
            "reasons": ["motion"],
            "face": "unknown",
            "actions": ["alerted", "warned"],
        }
    ]
    g = FakeGuard(incidents=inc)
    assert handle(g, "/log") == "#12 · 09 Dec 11:02 · motion · face unknown · alerted, warned"
    assert g.calls == [("recent_incidents", (5,), {})]
    handle(g, "/log 10")
    assert g.calls[-1][1] == (10,)
    assert handle(FakeGuard(), "/log") == "No incidents recorded."


def test_help_and_unknown():
    g = FakeGuard()
    for t in ("/help", "/start", "/start@bot"):
        assert "/status" in handle(g, t)
    assert "/help" in handle(g, "/nope") and "/help" in handle(g, "hello") and "/help" in handle(g, "")
    assert g.calls == []


def test_live_parsing():
    g = FakeGuard()
    assert handle(g, "/live") == "live ok" and g.calls[-1][1] == (300, "telegram")
    handle(g, "/live 2")
    assert g.calls[-1][1] == (120, "telegram")
    handle(g, "/live stop")
    assert g.calls[-1][1] == (0, "telegram")
    assert handle(g, "/live 99").startswith("Usage: /live")


def test_help_and_menu_share_one_list():
    from peephole.remote.commands import HELP, MENU

    assert "/live [min]|stop - Live camera video (link) or photo view" in HELP.splitlines()
    assert ("status", "Current state") in MENU
    assert all(c.islower() and len(d) <= 256 for c, d in MENU)
