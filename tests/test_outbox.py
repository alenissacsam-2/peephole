import threading

from peephole.remote.outbox import Outbox
from peephole.remote.telegram import TelegramError


class FakeStore:
    def __init__(self):
        self.rows, self.done, self.retries, self.n = [], [], {}, 0

    def outbox_add(self, channel, kind, payload):
        self.n += 1
        self.rows.append({"id": self.n, "channel": channel, "kind": kind, "payload": payload, "attempts": 0})
        return self.n

    def outbox_due(self, now, limit=10, channels=("telegram", "drive")):
        return [
            r
            for r in self.rows
            if r["id"] not in self.done and r["id"] not in self.retries and r["channel"] in channels
        ]

    def outbox_done(self, id):
        self.done.append(id)

    def outbox_retry(self, id, next_try_at, error):
        self.retries[id] = (next_try_at, error)

    def outbox_pending(self):
        return len([r for r in self.rows if r["id"] not in self.done])


class FakeTG:
    def __init__(self, exc=None):
        self.calls, self.exc = [], exc

    def _do(self, *a):
        self.calls.append(a)
        if self.exc:
            raise self.exc

    def send_message(self, *a):
        self._do("message", *a)

    def send_photo(self, *a):
        self._do("photo", *a)

    def send_media_group(self, *a):
        self._do("group", *a)

    def send_document(self, *a):
        self._do("doc", *a)


class FakeDrive:
    def __init__(self):
        self.up = []

    def upload(self, p):
        self.up.append(p)
        return "id"


def jpg(tmp_path, n):
    out = []
    for i in range(n):
        p = tmp_path / f"{i}.jpg"
        p.write_bytes(b"x")
        out.append(str(p))
    return out


def test_success_paths(tmp_path):
    st, tg, dr = FakeStore(), FakeTG(), FakeDrive()
    ob = Outbox(st, tg, dr)
    one, many = jpg(tmp_path, 1), jpg(tmp_path, 23)
    ob.message("hi")
    ob.photos(one, "c1")
    ob.photos(many, "c2")
    ob.file(one[0], "f")
    ob.drive(one[0])
    assert ob.pending() == 5
    ob.flush(5)
    assert ob.pending() == 0
    kinds = [c[0] for c in tg.calls]
    assert kinds == ["message", "photo", "group", "group", "group", "doc"]
    assert [len(c[1]) for c in tg.calls[2:5]] == [10, 10, 3]
    assert [c[2] for c in tg.calls[2:5]] == ["c2", "", ""]
    assert dr.up == [one[0]]


def test_drive_noop_without_drive(tmp_path):
    st = FakeStore()
    Outbox(st, FakeTG(), None).drive("x")
    assert st.rows == []


def test_retryable_backoff_and_retry_after():
    st = FakeStore()
    ob = Outbox(st, FakeTG(TelegramError("x", True)), None)
    ob.message("a")
    ob.flush(1)
    assert 1 in st.retries and 1 not in st.done
    st2 = FakeStore()
    ob2 = Outbox(st2, FakeTG(TelegramError("x", True, retry_after=99)), None)
    ob2.message("a")
    ob2.flush(1)
    import time

    assert 90 < st2.retries[1][0] - time.time() <= 99


def test_non_retryable_dropped(caplog):
    st = FakeStore()
    ob = Outbox(st, FakeTG(TelegramError("bad", False)), None)
    ob.message("a")
    ob.flush(1)
    assert st.done == [1]
    assert "dropped" in caplog.text


def test_missing_file_dropped(tmp_path, caplog):
    st, tg = FakeStore(), FakeTG()
    ob = Outbox(st, tg, FakeDrive())
    ob.photos([str(tmp_path / "gone.jpg")], "")
    ob.drive(str(tmp_path / "gone.jpg"))
    ob.flush(1)
    assert st.done == [1, 2] and tg.calls == []
    assert "dropped" in caplog.text


def test_none_client_keeps_rows_and_set_clients():
    st = FakeStore()
    ob = Outbox(st, None, None)
    ob.message("a")
    ob.flush(1)
    assert ob.pending() == 1
    tg = FakeTG()
    ob.set_clients(tg, None)
    ob.flush(1)
    assert ob.pending() == 0 and tg.calls == [("message", "a")]


def test_queued_drive_rows_do_not_block_telegram(tmp_path):
    st, tg = FakeStore(), FakeTG()
    ob = Outbox(st, tg, FakeDrive())
    ob.drive(jpg(tmp_path, 1)[0])
    ob.set_clients(tg, None)  # Drive disconnected after the row was queued
    ob.message("a")
    ob.flush(1)
    assert tg.calls == [("message", "a")] and ob.pending() == 1


def test_run_loop_stops():
    st, tg = FakeStore(), FakeTG()
    ob = Outbox(st, tg, None)
    ob.message("a")
    stop = threading.Event()
    stop.wait = lambda t: stop.set() or True
    ob.run(stop)
    assert st.done == [1]
