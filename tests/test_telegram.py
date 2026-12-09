import threading
import time

import pytest
import requests

from peephole.remote.telegram import (
    TelegramClient,
    TelegramError,
    TelegramPoller,
    discover_chat,
)

TOKEN = "123456:SECRET-TOKEN"


class Resp:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self._body = body if body is not None else {"ok": True, "result": []}

    def json(self):
        return self._body


class FakeSession:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, data=None, files=None, timeout=None):
        self.calls.append({"url": url, "data": data, "files": files, "timeout": timeout})
        r = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(r, Exception):
            raise r
        return r


def client(*responses):
    s = FakeSession(*responses)
    return TelegramClient(TOKEN, "42", s), s


def test_send_message_truncates_and_url_has_token_only_in_request():
    c, s = client(Resp())
    c.send_message("x" * 5000)
    assert len(s.calls[0]["data"]["text"]) == 4096
    assert s.calls[0]["url"] == f"https://api.telegram.org/bot{TOKEN}/sendMessage"


@pytest.mark.parametrize(
    "status,retry", [(400, False), (401, False), (403, False), (404, False), (500, True), (502, True)]
)
def test_status_mapping(status, retry):
    c, _ = client(Resp(status, {"ok": False, "description": "nope"}))
    with pytest.raises(TelegramError) as e:
        c.send_message("hi")
    assert e.value.retryable is retry


def test_429_retry_after():
    c, _ = client(Resp(429, {"ok": False, "parameters": {"retry_after": 7}}))
    with pytest.raises(TelegramError) as e:
        c.send_message("hi")
    assert e.value.retryable and e.value.retry_after == 7


@pytest.mark.parametrize("exc", [requests.ConnectionError, requests.Timeout])
def test_network_errors_retryable_and_token_redacted(exc):
    c, _ = client(exc(f"https://api.telegram.org/bot{TOKEN}/getMe failed"))
    with pytest.raises(TelegramError) as e:
        c.get_me()
    assert e.value.retryable
    assert TOKEN not in str(e.value) and "SECRET" not in str(e.value)


def test_description_token_redacted():
    c, _ = client(Resp(400, {"ok": False, "description": f"bad {TOKEN}"}))
    with pytest.raises(TelegramError) as e:
        c.send_message("x")
    assert TOKEN not in str(e.value)


def test_photo_caption_truncated(tmp_path):
    p = tmp_path / "a.jpg"
    p.write_bytes(b"x")
    c, s = client(Resp())
    c.send_photo(p, "c" * 2000)
    assert len(s.calls[0]["data"]["caption"]) == 1024
    assert s.calls[0]["timeout"] == (10, 60)


def test_media_group(tmp_path):
    ps = []
    for i in range(3):
        p = tmp_path / f"{i}.jpg"
        p.write_bytes(b"x")
        ps.append(p)
    c, s = client(Resp())
    c.send_media_group(ps, "cap")
    d = s.calls[0]
    assert set(d["files"]) == {"photo0", "photo1", "photo2"}
    assert "attach://photo2" in d["data"]["media"] and '"caption": "cap"' in d["data"]["media"]
    with pytest.raises(AssertionError):
        c.send_media_group(ps * 4)


def test_get_updates_timeouts():
    c, s = client(Resp(200, {"ok": True, "result": [{"update_id": 1}]}))
    assert c.get_updates(5, timeout=25) == [{"update_id": 1}]
    assert s.calls[0]["timeout"] == (10, 35)
    assert s.calls[0]["data"]["offset"] == 5


class KV:
    def __init__(self, **d):
        self.d = dict(d)

    def get(self, k, default=None):
        return self.d.get(k, default)

    def set(self, k, v):
        self.d[k] = v


class FakeClient:
    chat_id = "42"

    def __init__(self, batches, stop):
        self.batches, self.stop = list(batches), stop
        self.sent, self.offsets = [], []

    def get_updates(self, offset, timeout=25):
        self.offsets.append(offset)
        b = self.batches.pop(0)
        if not self.batches:
            self.stop.set()
        if isinstance(b, Exception):
            raise b
        return b

    def send_message(self, text):
        self.sent.append(text)


def msg(uid, text, chat=42, date=None):
    return {"update_id": uid, "message": {"chat": {"id": chat}, "text": text, "date": date or time.time()}}


def test_poller_filters_replies_and_persists_offset():
    stop, store = threading.Event(), KV(tg_offset="10")
    now = time.time()
    batch = [
        msg(10, "/status"),
        msg(11, "/arm", chat=99),  # wrong chat
        msg(12, "/old", date=now - 3600),  # stale
        {"update_id": 13, "message": {"chat": {"id": 42}, "date": now}},  # no text
        {"update_id": 14, "edited_message": {}},
        msg(15, "/boom"),
        msg(16, "/silent"),
    ]
    c = FakeClient([batch], stop)

    def handle(t):
        if t == "/boom":
            raise RuntimeError("x")
        return None if t == "/silent" else "re:" + t

    p = TelegramPoller(c, store, handle, now)
    p.run(stop)
    assert c.offsets == [10]
    assert c.sent == ["re:/status", "That command failed. Check the laptop log."]
    assert store.get("tg_offset") == "17"
    assert p.health == "ok"


def test_poller_error_sets_health_and_backs_off():
    stop = threading.Event()
    c = FakeClient([TelegramError("getUpdates: HTTP 500", True)], stop)
    waits = []
    stop.wait = lambda t: waits.append(t) or True
    p = TelegramPoller(c, KV(), lambda t: None, time.time())
    p.run(stop)
    assert p.health.startswith("error:") and TOKEN not in p.health
    assert waits == [5.0]


def test_discover_chat_returns_first_start_and_confirms_offset():
    upd = lambda: {
        "ok": True,
        "result": [
            msg(5, "hello", chat=1),
            {"update_id": 6, "message": {"chat": {"id": 77, "first_name": "Ann"}, "text": "/start now"}},
        ],
    }
    s = FakeSession(Resp(200, upd()), Resp(200, {"ok": True, "result": []}))
    assert discover_chat(TOKEN, 5, session=s) == ("77", "Ann")
    assert s.calls[-1]["data"]["offset"] == 7


def test_discover_chat_name_fallback_and_timeout():
    s = FakeSession(
        Resp(
            200,
            {
                "ok": True,
                "result": [
                    {"update_id": 1, "message": {"chat": {"id": 3, "title": "Grp"}, "text": "/start"}}
                ],
            },
        )
    )
    assert discover_chat(TOKEN, 5, session=s) == ("3", "Grp")
    assert discover_chat(TOKEN, 0, session=FakeSession(Resp())) is None
    stop = threading.Event()
    stop.set()
    assert discover_chat(TOKEN, 5, stop, FakeSession(Resp())) is None


def test_set_commands_and_edit_photo(tmp_path):
    p = tmp_path / "a.jpg"
    p.write_bytes(b"x")
    c, s = client(Resp(200, {"ok": True, "result": {"message_id": 9}}))
    c.set_commands([("status", "Current state")])
    assert s.calls[0]["url"].endswith("/setMyCommands")
    assert '"command": "status"' in s.calls[0]["data"]["commands"]
    assert c.send_photo(p, "c") == {"message_id": 9}
    c.edit_photo(9, p, "cap")
    d = s.calls[2]
    assert d["url"].endswith("/editMessageMedia") and d["data"]["message_id"] == 9
    assert "attach://photo" in d["data"]["media"] and set(d["files"]) == {"photo"}


def test_poller_sets_menu_once_and_survives_failure():
    stop = threading.Event()
    c = FakeClient([[], []], stop)
    menus = []
    c.set_commands = lambda m: menus.append(m)
    TelegramPoller(c, KV(), lambda t: None, time.time(), menu=[("help", "List")]).run(stop)
    assert menus == [[("help", "List")]]

    stop2 = threading.Event()
    c2 = FakeClient([[]], stop2)

    def bad(m):
        raise TelegramError("setMyCommands: HTTP 400", False)

    c2.set_commands = bad
    p = TelegramPoller(c2, KV(), lambda t: None, time.time(), menu=[("help", "List")])
    p.run(stop2)
    assert p.menu is None and c2.offsets == [None]  # polling went on
