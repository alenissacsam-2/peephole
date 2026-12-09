"""Live video: a local MJPEG server reached through a Cloudflare quick tunnel.

The server listens on 127.0.0.1 only; cloudflared makes it reachable at a random
https://<words>.trycloudflare.com address. Every page sits under a random secret path,
so the bare tunnel address shows nothing.
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2

from peephole import paths

log = logging.getLogger(__name__)

FPS = 8
MAX_VIEWERS = 3
JPEG_QUALITY = 70
_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
_READY = "Registered tunnel connection"
_DOH = "https://cloudflare-dns.com/dns-query"

PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<title>Peephole live</title><style>
html,body{margin:0;height:100%;background:#14171F;color:#F3F4F6;font:14px system-ui,sans-serif}
body{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px}
img{max-width:100%;max-height:90vh;background:#000}p{margin:0;opacity:.7}
</style></head><body><img src="stream" alt="Live camera"><p>Peephole · live from the laptop</p></body></html>"""


def find_cloudflared() -> str | None:
    """cloudflared on PATH, next to a packaged Peephole, in Peephole's bin folder or its installer's folder."""
    if found := shutil.which("cloudflared"):
        return found
    candidates = [
        Path(sys.executable).parent / "cloudflared.exe",
        paths.home() / "bin" / "cloudflared.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "cloudflared"
        / "cloudflared.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "cloudflared" / "cloudflared.exe",
    ]
    return next((str(p) for p in candidates if p.is_file()), None)


class LiveVideo:
    def __init__(self, grab: Callable[[], object], cloudflared: str):
        self.grab = grab
        self.cloudflared = cloudflared
        self.token = secrets.token_urlsafe(18)
        self.viewers = 0
        self._jpeg: bytes | None = None
        self._seq = 0
        self._cond = threading.Condition()
        self._stop = threading.Event()
        self._server: ThreadingHTTPServer | None = None
        self._proc: subprocess.Popen | None = None
        self._job = None

    # frames
    def _grab_loop(self) -> None:
        while not self._stop.is_set():
            if not self.viewers:  # no one watching: leave the camera to the guard
                self._stop.wait(0.2)
                continue
            t0 = time.monotonic()
            img = self.grab()
            if img is not None:
                ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
                if ok:
                    with self._cond:
                        self._jpeg, self._seq = buf.tobytes(), self._seq + 1
                        self._cond.notify_all()
            self._stop.wait(max(0.0, 1 / FPS - (time.monotonic() - t0)))

    def _next_frame(self, seen: int) -> tuple[bytes | None, int]:
        with self._cond:
            self._cond.wait_for(lambda: self._seq != seen or self._stop.is_set(), timeout=5)
            return self._jpeg, self._seq

    # server
    def serve_local(self) -> int:
        """Start the local server; returns its port."""
        live = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):  # the path holds the secret; never log it
                pass

            def do_GET(self):
                base = f"/{live.token}/"
                if self.path == base:
                    body = PAGE.encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(body)
                elif self.path == base + "stream":
                    live._stream_to(self)
                else:
                    self.send_error(404)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, name="live-http", daemon=True).start()
        threading.Thread(target=self._grab_loop, name="live-grab", daemon=True).start()
        return self._server.server_address[1]

    def _stream_to(self, h: BaseHTTPRequestHandler) -> None:
        with self._cond:
            if self.viewers >= MAX_VIEWERS:
                h.send_error(503, "Too many viewers")
                return
            self.viewers += 1
        try:
            h.send_response(200)
            h.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            h.send_header("Cache-Control", "no-store")
            h.send_header("X-Accel-Buffering", "no")
            h.end_headers()
            seen = 0
            while not self._stop.is_set():
                jpeg, seen = self._next_frame(seen)
                if jpeg is None:
                    continue
                h.wfile.write(
                    b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(jpeg)
                )
                h.wfile.write(jpeg + b"\r\n")
                h.wfile.flush()
        except (ConnectionError, OSError):
            pass  # viewer left
        finally:
            with self._cond:
                self.viewers -= 1

    # tunnel
    def start(self, timeout_s: float = 45) -> str:
        """Start server and tunnel; returns the secret https link."""
        port = self.serve_local()
        try:
            self._proc = subprocess.Popen(
                [self.cloudflared, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError:
            self.stop()
            raise
        self._job = _kill_with_us(self._proc)
        found: dict = {}
        ready = threading.Event()

        def read() -> None:  # keep draining so cloudflared never blocks on a full pipe
            for line in self._proc.stdout:
                if "url" not in found and (m := _URL.search(line)):
                    found["url"] = m.group(0)
                if "url" in found and _READY in line:
                    ready.set()
            ready.set()

        threading.Thread(target=read, name="cloudflared-out", daemon=True).start()
        ready.wait(timeout_s)
        if "url" not in found or self._proc.poll() is not None:
            self.stop()
            raise RuntimeError("cloudflared did not open a tunnel")
        wait_until_resolvable(found["url"].split("/")[2])
        return f"{found['url']}/{self.token}/"

    def stop(self) -> None:
        self._stop.set()
        with self._cond:
            self._cond.notify_all()
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                self._proc.wait(5)
            if self._proc.poll() is None:
                self._proc.kill()


def wait_until_resolvable(host: str, timeout_s: float = 90, every_s: float = 5) -> bool:
    """A new quick-tunnel name takes up to a minute to appear in DNS. A phone that opens the
    link sooner gets "site can't be reached" and caches that, so hold the link until it resolves."""
    import requests

    deadline = time.monotonic() + timeout_s
    while True:
        try:
            r = requests.get(
                _DOH,
                params={"name": host, "type": "A"},
                headers={"accept": "application/dns-json"},
                timeout=10,
            )
            if any(a.get("type") == 1 for a in r.json().get("Answer", [])):
                return True
        except Exception as e:  # noqa: BLE001
            log.info("dns check failed: %s", type(e).__name__)
        if time.monotonic() + every_s > deadline:
            log.warning("tunnel name still not in DNS; sending the link anyway")
            return False
        time.sleep(every_s)


def _kill_with_us(proc: subprocess.Popen):
    """Tie cloudflared to this process, so a crash or Task Manager kill doesn't leave a tunnel up."""
    try:
        import win32api
        import win32con
        import win32job

        job = win32job.CreateJobObject(None, "")
        info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
        info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
        handle = win32api.OpenProcess(
            win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, proc.pid
        )
        win32job.AssignProcessToJobObject(job, handle)
        return job  # keep a reference: closing the job kills cloudflared
    except Exception as e:  # noqa: BLE001
        log.info("could not tie cloudflared to Peephole: %s", type(e).__name__)
        return None
