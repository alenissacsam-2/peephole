import json
from typing import ClassVar

import pytest
import requests

from peephole.remote import drive
from peephole.remote.drive import DriveError, DriveUploader


class Resp:
    def __init__(self, status=200, body=None):
        self.status_code, self._b = status, body or {}

    def json(self):
        return self._b


class FakeAuthSession:
    script: ClassVar[list] = []
    calls: ClassVar[list] = []

    def __init__(self, creds):
        pass

    def request(self, method, url, **kw):
        FakeAuthSession.calls.append((method, url, kw))
        r = FakeAuthSession.script.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


class FakeCreds:
    valid = False

    def refresh(self, req):
        FakeCreds.valid = True

    def to_json(self):
        return '{"refreshed": true}'


class KV:
    def __init__(self, **d):
        self.d = d

    def get(self, k, default=None):
        return self.d.get(k, default)

    def set(self, k, v):
        self.d[k] = v


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    FakeAuthSession.script, FakeAuthSession.calls = [], []
    FakeCreds.valid = False
    monkeypatch.setattr(drive, "AuthorizedSession", FakeAuthSession)
    monkeypatch.setattr(drive.Credentials, "from_authorized_user_info", lambda info, scopes: FakeCreds())


def f(tmp_path):
    p = tmp_path / "a.jpg"
    p.write_bytes(b"img")
    return p


def test_upload_creates_folder_caches_and_refreshes(tmp_path):
    kv = KV()
    u = DriveUploader("c.json", json.dumps({"t": 1}), kv)
    FakeAuthSession.script = [Resp(200, {"files": []}), Resp(200, {"id": "F1"}), Resp(200, {"id": "FILE"})]
    assert u.upload(f(tmp_path)) == "FILE"
    assert kv.d["drive_folder"] == "F1"
    assert u.token_json == '{"refreshed": true}'
    q = FakeAuthSession.calls[0][2]["params"]["q"]
    assert q == "mimeType='application/vnd.google-apps.folder' and name='Peephole' and trashed=false"
    _, url, kw = FakeAuthSession.calls[2]
    assert "uploadType=multipart" in url
    assert json.loads(kw["files"]["metadata"][1]) == {"name": "a.jpg", "parents": ["F1"]}


def test_upload_uses_cached_folder_or_existing(tmp_path):
    u = DriveUploader("c.json", "{}", KV(drive_folder="CACHED"))
    FakeAuthSession.script = [Resp(200, {"id": "X"})]
    assert u.upload(f(tmp_path)) == "X"
    assert len(FakeAuthSession.calls) == 1
    kv = KV()
    u = DriveUploader("c.json", "{}", kv)
    FakeAuthSession.script = [Resp(200, {"files": [{"id": "OLD"}]}), Resp(200, {"id": "Y"})]
    assert u.upload(f(tmp_path)) == "Y" and kv.d["drive_folder"] == "OLD"


@pytest.mark.parametrize("status,retry", [(500, True), (429, True), (403, False), (404, False)])
def test_http_errors(tmp_path, status, retry):
    u = DriveUploader("c.json", "{}", KV(drive_folder="F"))
    FakeAuthSession.script = [Resp(status)]
    with pytest.raises(DriveError) as e:
        u.upload(f(tmp_path))
    assert e.value.retryable is retry


def test_network_error_retryable(tmp_path):
    u = DriveUploader("c.json", "{}", KV(drive_folder="F"))
    FakeAuthSession.script = [requests.ConnectionError("boom")]
    with pytest.raises(DriveError) as e:
        u.upload(f(tmp_path))
    assert e.value.retryable


def test_not_connected(tmp_path):
    with pytest.raises(DriveError) as e:
        DriveUploader("c.json", None).upload(f(tmp_path))
    assert not e.value.retryable


def test_connect_interactive(monkeypatch):
    seen = {}

    class Flow:
        def run_local_server(self, **kw):
            seen.update(kw)
            return FakeCreds()

    monkeypatch.setattr(
        drive.InstalledAppFlow,
        "from_client_secrets_file",
        lambda path, scopes: seen.update(scopes=scopes) or Flow(),
    )
    u = DriveUploader("c.json", None)
    assert u.connect_interactive() == '{"refreshed": true}' == u.token_json
    assert seen == {"scopes": ["https://www.googleapis.com/auth/drive.file"], "port": 0, "open_browser": True}
