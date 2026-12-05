"""Following a quick tunnel (app/tunnel.py) and keeping Meta's webhook on a backend that answers
(whatsapp.follow_webhook), and --check (whatsapp.check).

Everything outside is faked in one httpx MockTransport: cloudflared's metrics server
(tunnel.test), Meta's Graph API (graph.test) and the backends behind webhook addresses, up
or down by host."""
import json
import logging
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app import notify, tunnel, whatsapp

OLD = "https://old-name.trycloudflare.com"
NEW = "https://new-name.trycloudflare.com"


class World:
    def __init__(self):
        self.hostname = "new-name.trycloudflare.com"
        self.up = {"new-name.trycloudflare.com"}
        self.config = {"application": f"{OLD}/whatsapp/webhook"}
        self.posted: list[str] = []
        self.meta_calls = 0
        self.token = {"is_valid": True, "app_id": "777", "expires_at": 0,
                      "scopes": ["whatsapp_business_management", "whatsapp_business_messaging"]}
        self.apps = [{"whatsapp_business_api_data": {"id": "777", "name": "yardbird"}}]
        self.templates = [{"name": "event_reminder", "status": "APPROVED"}]

    def handler(self, request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        if host == "tunnel.test":
            assert path == "/quicktunnel"
            return httpx.Response(200, json={"hostname": self.hostname})
        if host == "graph.test":
            self.meta_calls += 1
            return self.graph(request, path.removeprefix("/v23.0"))
        if host in self.up and path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        raise httpx.ConnectError("no such tunnel", request=request)

    def graph(self, request: httpx.Request, path: str) -> httpx.Response:
        if path == "/123456" and request.method == "GET":
            fields = request.url.params["fields"]
            if fields == "webhook_configuration":
                return httpx.Response(200, json={"webhook_configuration": self.config})
            return httpx.Response(200, json={"display_phone_number": "+1 555-000-1111", "status": "CONNECTED"})
        if path == "/123456":
            target = json.loads(request.content)["webhook_configuration"]["override_callback_uri"]
            if httpx.URL(target).host not in self.up:  # Meta's handshake cannot reach it
                return httpx.Response(400, json={"error": {"code": 2200, "message": "Callback verification failed"}})
            self.posted.append(target)
            self.config = {**self.config, "phone_number": target}
            return httpx.Response(200, json={"success": True})
        if path == "/debug_token":
            return httpx.Response(200, json={"data": self.token})
        if path == "/waba1/subscribed_apps":
            return httpx.Response(200, json={"data": self.apps})
        if path == "/waba1/message_templates":
            return httpx.Response(200, json={"data": self.templates})
        raise AssertionError(f"unexpected Graph call {request.method} {path}")

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler))


@pytest.fixture
def world(monkeypatch):
    w = World()
    for name, value in (("WHATSAPP_TOKEN", "test-token"), ("WHATSAPP_APP_SECRET", "s"),
                        ("WHATSAPP_VERIFY_TOKEN", "verify-me"), ("WHATSAPP_PHONE_NUMBER_ID", "123456"),
                        ("WHATSAPP_BUSINESS_NUMBER", "15550001111"), ("WHATSAPP_BUSINESS_ACCOUNT_ID", ""),
                        ("WHATSAPP_API_BASE", "https://graph.test/v23.0")):
        monkeypatch.setattr(whatsapp, name, value)
    monkeypatch.setattr(whatsapp, "graph_client", w.client)
    monkeypatch.setattr(whatsapp, "_misses", {})
    monkeypatch.setattr(whatsapp, "_warned", set())
    monkeypatch.setattr(tunnel, "TUNNEL_METRICS_URL", "http://tunnel.test:2000")
    monkeypatch.setattr(tunnel, "TUNNEL_IS_PUBLIC_URL", False)
    monkeypatch.setattr(notify, "APP_URL", "http://localhost:5173")
    monkeypatch.setattr(notify, "PUBLIC_API_URL", "http://localhost:8000")
    return w


# -- the tunnel's address -----------------------------------------------------------------------

def test_the_address_comes_from_cloudflared(world, monkeypatch):
    with world.client() as client:
        assert tunnel.current_address(client) == NEW
        world.hostname = ""  # cloudflared before Cloudflare has given it a name
        assert tunnel.current_address(client) is None
        monkeypatch.setattr(tunnel, "TUNNEL_METRICS_URL", "http://nowhere.test:2000")
        assert tunnel.current_address(client) is None
        monkeypatch.setattr(tunnel, "TUNNEL_METRICS_URL", "")
        assert tunnel.current_address(client) is None


def test_links_follow_the_tunnel_only_where_it_fronts_the_whole_app(world, monkeypatch):
    tunnel.use_public_url(NEW)
    assert notify.APP_URL == "http://localhost:5173", "compose: the tunnel fronts the backend alone"
    monkeypatch.setattr(tunnel, "TUNNEL_IS_PUBLIC_URL", True)
    tunnel.use_public_url(NEW)
    assert notify.APP_URL == notify.PUBLIC_API_URL == NEW
    assert notify.event_url(5) == f"{NEW}/?event=5"


def test_nothing_starts_without_a_tunnel_or_anything_to_follow(world, monkeypatch):
    monkeypatch.setattr(tunnel, "TUNNEL_METRICS_URL", "")
    assert tunnel.start_watch() is None
    monkeypatch.setattr(tunnel, "TUNNEL_METRICS_URL", "http://tunnel.test:2000")
    monkeypatch.setattr(whatsapp, "WHATSAPP_TOKEN", "")
    assert tunnel.start_watch() is None, "no WhatsApp and the links stay local"


# -- Meta's webhook -----------------------------------------------------------------------------

def test_a_dead_address_is_taken_after_two_checks(world):
    assert whatsapp.follow_webhook(NEW) == "waiting", "one failed look could be a blip"
    assert world.posted == []
    assert whatsapp.follow_webhook(NEW) == "moved"
    assert world.posted == [f"{NEW}/whatsapp/webhook"]
    assert whatsapp.follow_webhook(NEW) == "ok"


def test_no_webhook_at_all_is_taken_at_once(world):
    world.config = {}
    assert whatsapp.follow_webhook(NEW) == "moved"


def test_a_backend_that_answers_keeps_the_webhook(world, caplog):
    world.up.add("old-name.trycloudflare.com")  # a teammate's stack, or the cluster
    with caplog.at_level(logging.WARNING, logger="yardbird.whatsapp"):
        for _ in range(3):
            assert whatsapp.follow_webhook(NEW) == "elsewhere"
    assert world.posted == []
    assert sum("stays at" in r.message for r in caplog.records) == 1, "said once, not every minute"


def test_the_watch_follows_a_restarted_tunnel(world, monkeypatch):
    monkeypatch.setattr(tunnel, "TUNNEL_IS_PUBLIC_URL", True)
    watch = tunnel.Watch()
    with world.client() as client:
        assert watch.check(client, now=0) == "waiting"
        assert watch.check(client, now=60) == "moved"
        calls = world.meta_calls
        assert watch.check(client, now=120) == "ok"
        assert world.meta_calls == calls, "an address Meta already has is not asked about every minute"
        # Cloudflare drops it; the pod restarts with a new name, and the old one stops answering.
        world.hostname, world.up = "newer-name.trycloudflare.com", {"newer-name.trycloudflare.com"}
        assert watch.check(client, now=180) == "waiting"
        assert watch.check(client, now=240) == "moved"
    assert world.posted[-1] == "https://newer-name.trycloudflare.com/whatsapp/webhook"
    assert notify.APP_URL == "https://newer-name.trycloudflare.com"


def test_the_watch_says_when_its_own_tunnel_is_dead(world, caplog):
    world.up = set()
    watch = tunnel.Watch()
    with caplog.at_level(logging.WARNING, logger="yardbird.tunnel"), world.client() as client:
        for second in (0, 60, 120):
            assert watch.check(client, now=second) == "unreachable"
    assert world.posted == []
    assert sum("restart the tunnel" in r.message for r in caplog.records) == 1


def test_the_watch_retries_when_meta_cannot_reach_the_new_address_yet(world, monkeypatch):
    watch = tunnel.Watch()
    monkeypatch.setattr(whatsapp, "answers", lambda client, url: url.startswith(NEW))  # we answer, Meta can't yet
    world.up = set()
    with world.client() as client:
        watch.check(client, now=0)
        assert watch.check(client, now=60) == "failed"
        world.up = {"new-name.trycloudflare.com"}
        assert watch.check(client, now=120) == "moved"


# -- --check --------------------------------------------------------------------------------------

def run_check(world, **kwargs):
    with world.client() as client:
        return whatsapp.check(client, **kwargs)


def test_check_passes_when_everything_is_in_place(world, monkeypatch):
    monkeypatch.setattr(whatsapp, "WHATSAPP_BUSINESS_ACCOUNT_ID", "waba1")
    world.config = {"application": f"{NEW}/whatsapp/webhook"}
    lines = run_check(world, tunnel_address=NEW)
    assert all(fine for fine, _ in lines), lines
    assert any("this backend's tunnel" in what for _, what in lines)


def test_check_names_what_is_wrong(world, monkeypatch):
    monkeypatch.setattr(whatsapp, "WHATSAPP_BUSINESS_ACCOUNT_ID", "waba1")
    now = datetime(2027, 1, 30, tzinfo=timezone.utc)
    world.token = {**world.token, "expires_at": int((now + timedelta(days=4)).timestamp())}
    world.apps = [{"whatsapp_business_api_data": {"id": "999", "name": "WA DevX Webhook Events 1P App"}}]
    world.templates = []
    problems = [what for fine, what in run_check(world, now=now) if not fine]
    assert any("expires" in p and "(4 days)" in p for p in problems)
    assert any("DOES NOT ANSWER" in p for p in problems), "the old tunnel is gone"
    assert any("NOT subscribed" in p for p in problems)
    assert any("event_reminder: missing" in p for p in problems)


def test_check_stops_at_missing_settings_and_a_dead_token(world, monkeypatch):
    world.token = {"is_valid": False}
    assert [fine for fine, _ in run_check(world)] == [True, False]
    monkeypatch.setattr(whatsapp, "WHATSAPP_APP_SECRET", "")
    lines = run_check(world)
    assert len(lines) == 1 and "WHATSAPP_APP_SECRET" in lines[0][1]
