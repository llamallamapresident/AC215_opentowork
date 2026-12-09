"""k8s/load/loadtest.py against a stand-in app on localhost: it only ever sends GETs,
sends the token to the routes that need one and never to /health, and reports what
it saw. No cluster and no real backend."""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "load"))

import loadtest  # noqa: E402


class App(BaseHTTPRequestHandler):
    seen: list[tuple[str, str, str | None]] = []

    def do_GET(self):
        App.seen.append(("GET", self.path, self.headers.get("Authorization")))
        if self.path == "/feed" and self.headers.get("Authorization") != "Bearer good":
            self.send_response(401)
            self.end_headers()
            return
        body = b'{"ok": true}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        App.seen.append(("POST", self.path, None))
        length = int(self.headers.get("Content-Length") or 0)
        credentials = json.loads(self.rfile.read(length))
        ok = credentials == {"email": "me@example.edu", "password": "pw"}
        body = json.dumps({"token": "good"} if ok else {"detail": "no"}).encode()
        self.send_response(200 if ok else 401)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def app(monkeypatch):
    for key in ("YARDBIRD_TOKEN", "YARDBIRD_EMAIL", "YARDBIRD_PASSWORD"):
        monkeypatch.delenv(key, raising=False)
    App.seen = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), App)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def run(url, tmp_path, *extra):
    out = tmp_path / "summary.json"
    code = loadtest.main(["--url", url, "--concurrency", "2", "--duration", "1", "--every", "0.5",
                          "--json-out", str(out), *extra])
    return code, json.loads(out.read_text()) if out.exists() else None


def test_without_a_login_only_health_is_requested(app, tmp_path):
    code, summary = run(app, tmp_path)
    assert code == 0 and summary["paths"] == ["/health"]
    assert summary["ok"] > 0 and summary["errors"] == 0 and set(summary["statuses"]) == {"200"}
    assert {method for method, _, _ in App.seen} == {"GET"}
    assert all(auth is None for _, _, auth in App.seen)


def test_a_token_goes_to_the_feed_and_never_to_health(app, tmp_path, monkeypatch):
    monkeypatch.setenv("YARDBIRD_TOKEN", "good")
    code, summary = run(app, tmp_path, "--path", "/feed", "--path", "/health")
    assert code == 0 and summary["errors"] == 0
    feed = [auth for _, path, auth in App.seen if path == "/feed"]
    health = [auth for _, path, auth in App.seen if path == "/health"]
    assert feed and set(feed) == {"Bearer good"}
    assert health and set(health) == {None}
    assert summary["p50_ms"] is not None and summary["windows"]


def test_it_signs_in_once_and_never_creates_an_account(app, tmp_path, monkeypatch):
    monkeypatch.setenv("YARDBIRD_EMAIL", "me@example.edu")
    monkeypatch.setenv("YARDBIRD_PASSWORD", "pw")
    code, summary = run(app, tmp_path, "--path", "/feed")
    assert code == 0 and summary["errors"] == 0
    posts = [path for method, path, _ in App.seen if method == "POST"]
    assert posts == ["/auth/login"]  # one sign-in, no /auth/register


def test_errors_are_counted_not_fatal(app, tmp_path, monkeypatch):
    monkeypatch.setenv("YARDBIRD_TOKEN", "expired")
    code, summary = run(app, tmp_path, "--path", "/feed")
    assert code == 0 and summary["ok"] == 0 and summary["errors"] > 0
    assert set(summary["statuses"]) == {"401"}
