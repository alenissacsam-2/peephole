import threading
from datetime import datetime, timedelta

import pytest

from peephole import paths
from peephole.core.store import Store


@pytest.fixture
def st():
    s = Store(paths.db_path())
    yield s
    s.close()


T0 = datetime(2026, 1, 1, 12, 0, 0)


def test_wal(st):
    assert st._db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_incident_roundtrip(st):
    i = st.create_incident(T0, "deter", "motion")
    st.update_incident(
        i,
        ended_at=T0 + timedelta(seconds=5),
        reasons=["motion", "input"],
        face="unknown",
        photos=["a.jpg", "b.jpg"],
        audio="x.wav",
        merged=2,
        actions=["photo", "speak"],
    )
    d = st.get_incident(i)
    assert d["reasons"] == ["motion", "input"] and d["photos"] == ["a.jpg", "b.jpg"]
    assert d["actions"] == ["photo", "speak"] and d["audio"] == "x.wav" and d["merged"] == 2
    assert d["mode"] == "deter" and d["reason"] == "motion" and d["face"] == "unknown"
    assert d["started_at"] == T0.isoformat() and d["ended_at"] == (T0 + timedelta(seconds=5)).isoformat()
    assert st.get_incident(999) is None
    with pytest.raises(ValueError):
        st.update_incident(i, nope=1)


def test_recent_count_purge(st):
    old = st.create_incident(T0 - timedelta(days=40), "silent", "power")
    st.update_incident(old, photos=["o1.jpg"], audio="o.wav")
    new = st.create_incident(T0, "silent", "input")
    st.update_incident(new, photos=["n.jpg"])
    assert [d["id"] for d in st.recent_incidents(10)] == [new, old]
    assert len(st.recent_incidents(1)) == 1
    assert st.count_since(T0 - timedelta(days=1)) == 1
    assert sorted(st.purge_before(T0 - timedelta(days=30))) == ["o.wav", "o1.jpg"]
    assert st.get_incident(old) is None and st.get_incident(new) is not None
    assert st.purge_before(T0 - timedelta(days=30)) == []


def test_outbox(st):
    a = st.outbox_add("telegram", "text", {"t": "hi"})
    b = st.outbox_add("telegram", "file", {"p": "x"})
    assert st.outbox_pending() == 2
    due = st.outbox_due(0)
    assert [r["id"] for r in due] == [a, b]
    assert due[0]["payload"] == {"t": "hi"} and due[0]["attempts"] == 0 and due[0]["channel"] == "telegram"
    st.outbox_retry(a, 100.0, "err")
    assert [r["id"] for r in st.outbox_due(50.0)] == [b]
    due = st.outbox_due(100.0)
    assert [r["id"] for r in due] == [a, b] and due[0]["attempts"] == 1
    st.outbox_done(a)
    assert st.outbox_pending() == 1 and [r["id"] for r in st.outbox_due(1e9)] == [b]
    assert len(st.outbox_due(1e9, limit=0)) == 0


def test_kv(st):
    assert st.get("k") is None and st.get("k", "d") == "d"
    st.set("k", "1")
    st.set("k", "2")
    assert st.get("k") == "2"


def test_threads(st):
    def work():
        for _ in range(20):
            st.set("k", "v")
            st.outbox_add("c", "k", {})

    ts = [threading.Thread(target=work) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert st.outbox_pending() == 80
