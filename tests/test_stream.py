import urllib.error
import urllib.request

import numpy as np
import pytest

from peephole.remote import stream


def test_local_server_serves_page_and_mjpeg_only_under_the_secret_path():
    lv = stream.LiveVideo(lambda: np.full((48, 64, 3), 90, np.uint8), "unused")
    port = lv.serve_local()
    base = f"http://127.0.0.1:{port}"
    try:
        page = urllib.request.urlopen(f"{base}/{lv.token}/", timeout=5).read().decode()
        assert '<img src="stream"' in page
        for bad in ("/", "/stream", "/wrong/stream"):
            with pytest.raises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(base + bad, timeout=5)
            assert e.value.code == 404
        r = urllib.request.urlopen(f"{base}/{lv.token}/stream", timeout=5)
        assert r.headers["Content-Type"].startswith("multipart/x-mixed-replace")
        head = r.read(200)
        assert head.startswith(b"--frame\r\nContent-Type: image/jpeg") and b"\xff\xd8" in head
        r.close()
    finally:
        lv.stop()


def test_start_fails_cleanly_without_a_working_cloudflared(tmp_path):
    lv = stream.LiveVideo(lambda: None, str(tmp_path / "missing.exe"))
    with pytest.raises(OSError):
        lv.start(timeout_s=2)
    assert lv._server is None  # local server shut down again
