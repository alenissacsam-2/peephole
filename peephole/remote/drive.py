"""Google Drive uploader (drive.file scope)."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import requests
from google.auth.transport.requests import AuthorizedSession, Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

log = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/drive.file"]
FILES_URL = "https://www.googleapis.com/drive/v3/files"
UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart"
FOLDER = "Peephole"
FOLDER_MIME = "application/vnd.google-apps.folder"
_TIMEOUT = (10, 60)


class DriveError(Exception):
    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class DriveUploader:
    def __init__(self, client_path, token_json: str | None, kv=None):
        self.client_path = str(client_path)
        self.token_json = token_json
        self.kv = kv

    def connect_interactive(self) -> str:
        flow = InstalledAppFlow.from_client_secrets_file(self.client_path, SCOPES)
        creds = flow.run_local_server(port=0, open_browser=True)
        self.token_json = creds.to_json()
        return self.token_json

    def _session(self) -> AuthorizedSession:
        if not self.token_json:
            raise DriveError("Drive is not connected")
        try:
            creds = Credentials.from_authorized_user_info(json.loads(self.token_json), SCOPES)
            if not creds.valid:
                creds.refresh(Request())
                self.token_json = creds.to_json()
        except requests.RequestException as e:
            raise DriveError(f"token refresh failed ({type(e).__name__})", True) from None
        except Exception as e:  # google RefreshError: revoked/expired grant  # noqa: BLE001
            raise DriveError(f"token refresh failed ({type(e).__name__})") from None
        return AuthorizedSession(creds)

    @staticmethod
    def _check(r, what: str) -> dict:
        if r.status_code == 200:
            return r.json()
        raise DriveError(f"{what}: HTTP {r.status_code}", r.status_code == 429 or r.status_code >= 500)

    def _request(self, s, method: str, url: str, what: str, **kw) -> dict:
        try:
            return self._check(s.request(method, url, timeout=_TIMEOUT, **kw), what)
        except requests.RequestException as e:
            raise DriveError(f"{what}: network error ({type(e).__name__})", True) from None

    def _folder_id(self, s) -> str:
        cached = self.kv.get("drive_folder") if self.kv else None
        if cached:
            return cached
        q = f"mimeType='{FOLDER_MIME}' and name='{FOLDER}' and trashed=false"
        found = self._request(s, "GET", FILES_URL, "find folder", params={"q": q, "fields": "files(id)"})
        files = found.get("files") or []
        if files:
            fid = files[0]["id"]
        else:
            body = {"name": FOLDER, "mimeType": FOLDER_MIME}
            fid = self._request(s, "POST", FILES_URL, "create folder", json=body)["id"]
        if self.kv:
            self.kv.set("drive_folder", fid)
        return fid

    def upload(self, path) -> str:
        path = Path(path)
        s = self._session()
        meta = {"name": path.name, "parents": [self._folder_id(s)]}
        files = {
            "metadata": (None, json.dumps(meta), "application/json; charset=UTF-8"),
            "file": (path.name, path.read_bytes()),
        }
        return self._request(s, "POST", UPLOAD_URL, "upload", files=files)["id"]
