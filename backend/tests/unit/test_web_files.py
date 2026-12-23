"""The web app's files: text gzipped once and cached, fonts and images sent as they are."""
import gzip
import os
import threading

from starlette.testclient import TestClient

import app.main as main
from app.auth import _lower_priority


def _site(tmp_path):
    (tmp_path / "assets").mkdir()
    js = ("console.log('ball');\n" * 200).encode()
    (tmp_path / "assets" / "index-abc.js").write_bytes(js)
    (tmp_path / "assets" / "font.woff2").write_bytes(os.urandom(4000))
    (tmp_path / "sw.js").write_bytes(b"self.x=1;")  # under 1000 bytes: not worth compressing
    (tmp_path / "index.html").write_text("<html><head></head><body></body></html>")
    return js


def test_text_files_are_sent_gzipped_and_fonts_are_not(tmp_path, monkeypatch):
    js = _site(tmp_path)
    monkeypatch.setattr(main, "STATIC", tmp_path.resolve())
    c = TestClient(main.app)
    r = c.get("/assets/index-abc.js", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200
    assert r.headers["content-encoding"] == "gzip"
    assert r.headers["cache-control"].startswith("public, max-age=31536000")
    assert "javascript" in r.headers["content-type"]
    assert r.content == js  # the client undoes the gzip
    assert int(r.headers["content-length"]) < len(js) / 5

    plain = c.get("/assets/index-abc.js", headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in plain.headers and plain.content == js

    font = c.get("/assets/font.woff2", headers={"Accept-Encoding": "gzip"})
    assert font.status_code == 200 and "content-encoding" not in font.headers

    small = c.get("/sw.js", headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in small.headers and small.headers["cache-control"] == "no-cache"


def test_the_gzipped_copy_is_made_once(tmp_path, monkeypatch):
    _site(tmp_path)
    monkeypatch.setattr(main, "STATIC", tmp_path.resolve())
    calls = []
    real = gzip.compress
    monkeypatch.setattr(main.gzip, "compress", lambda *a, **k: calls.append(1) or real(*a, **k))
    c = TestClient(main.app)
    for _ in range(5):
        c.get("/assets/index-abc.js", headers={"Accept-Encoding": "gzip"})
    assert len(calls) == 1


def test_hashing_threads_give_way_to_everything_else():
    seen = {}

    def run():
        tid = threading.get_native_id()
        before = os.getpriority(os.PRIO_PROCESS, tid)
        _lower_priority()
        seen["before"], seen["after"] = before, os.getpriority(os.PRIO_PROCESS, tid)

    t = threading.Thread(target=run)
    t.start(); t.join()
    assert seen["after"] == min(19, max(seen["before"], 10))
    assert os.getpriority(os.PRIO_PROCESS, threading.get_native_id()) == seen["before"], "only that thread"
