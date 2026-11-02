"""Tests for what /health reports and when it refuses.

These exist because of a real incident: the gateway was configured with an
upstream URL but no API key, reported "mode": "proxy" and "status": "ok", and
then failed every single request with a 403. The endpoint that was supposed to
answer "is this thing working" said yes for an hour while it wasn't.

In docker-compose that cost some debugging. In a cluster it would be worse: a
readiness probe would pass, the pod would receive traffic, and every request
would fail -- with the pod showing as healthy the whole time.
"""
import importlib
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

GEMINI = "https://generativelanguage.googleapis.com/v1beta"
VLLM = "http://10.128.0.2:8000/v1"
VERTEX = (
    "https://aiplatform.googleapis.com/v1/projects/p/locations/global"
    "/publishers/google"
)

ENV_KEYS = (
    "UPSTREAM_BASE_URL", "UPSTREAM_API_KEY",
    "CHAT_UPSTREAM_BASE_URL", "CHAT_UPSTREAM_API_KEY",
    "EMBEDDING_UPSTREAM_BASE_URL", "EMBEDDING_UPSTREAM_API_KEY",
    "GATEWAY_API_KEY", "REQUIRE_UPSTREAM",
)


def client(monkeypatch, **env):
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, str(value))
    import config
    import main
    importlib.reload(config)
    importlib.reload(main)
    return TestClient(main.app)


# --------------------------------------------------------------------------
# Reporting: the gap that made the incident hard to see
# --------------------------------------------------------------------------

def test_health_says_whether_a_key_is_set(monkeypatch):
    """The field that would have ended the incident in ten seconds."""
    body = client(monkeypatch, UPSTREAM_BASE_URL=GEMINI).get("/health").json()

    assert body["mode"] == "proxy", "a base URL alone still counts as proxy mode"
    assert body["chat_key_set"] is False, "and now you can see the key is missing"


def test_health_reports_a_key_when_there_is_one(monkeypatch):
    body = client(
        monkeypatch, UPSTREAM_BASE_URL=GEMINI, UPSTREAM_API_KEY="k"
    ).get("/health").json()

    assert body["chat_key_set"] is True
    assert body["embedding_key_set"] is True


def test_stub_mode_reports_no_keys(monkeypatch):
    body = client(monkeypatch).get("/health").json()

    assert body["mode"] == "stub"
    assert body["chat_key_set"] is False


# --------------------------------------------------------------------------
# Refusing: off by default, strict where it matters
# --------------------------------------------------------------------------

def test_by_default_a_missing_key_is_still_healthy(monkeypatch):
    """Local compose and CI run with no credentials on purpose. Turning this
    into a failure everywhere would break both."""
    response = client(monkeypatch, UPSTREAM_BASE_URL=GEMINI).get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_require_upstream_turns_a_missing_key_into_a_failure(monkeypatch):
    """What the Kubernetes manifest sets, so a missing Secret produces a pod
    that never becomes ready instead of one that lies."""
    response = client(
        monkeypatch, UPSTREAM_BASE_URL=GEMINI, REQUIRE_UPSTREAM="true"
    ).get("/health")

    assert response.status_code == 503
    assert response.json()["status"] == "misconfigured"
    assert "api key" in response.json()["detail"].lower()


def test_require_upstream_rejects_stub_mode(monkeypatch):
    """Nobody deploys the gateway intending it to invent data."""
    response = client(monkeypatch, REQUIRE_UPSTREAM="true").get("/health")

    assert response.status_code == 503
    assert "no chat upstream" in response.json()["detail"]


def test_require_upstream_is_satisfied_by_a_real_configuration(monkeypatch):
    response = client(
        monkeypatch, UPSTREAM_BASE_URL=GEMINI, UPSTREAM_API_KEY="k",
        REQUIRE_UPSTREAM="true",
    ).get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_a_self_hosted_upstream_needs_no_key(monkeypatch):
    """The check is not "is there a key" -- a vLLM server behind a firewall
    legitimately has none. It asks whether *this* upstream demands one."""
    response = client(
        monkeypatch, CHAT_UPSTREAM_BASE_URL=VLLM,
        EMBEDDING_UPSTREAM_BASE_URL=VLLM, REQUIRE_UPSTREAM="true",
    ).get("/health")

    assert response.status_code == 200, "no key is correct for a self-hosted model"


def test_mixed_upstreams_still_check_the_keyed_one(monkeypatch):
    """The Phase 2 arrangement: chat self-hosted, embeddings still on Gemini.
    The Gemini half still needs its key."""
    response = client(
        monkeypatch, CHAT_UPSTREAM_BASE_URL=VLLM,
        EMBEDDING_UPSTREAM_BASE_URL=GEMINI, REQUIRE_UPSTREAM="true",
    ).get("/health")

    assert response.status_code == 503
    assert "embedding" in response.json()["detail"]


@pytest.mark.parametrize("value,strict", [
    ("true", True), ("TRUE", True), ("1", True), ("yes", True),
    ("false", False), ("", False), ("no", False),
])
def test_require_upstream_accepts_the_usual_spellings(monkeypatch, value, strict):
    response = client(
        monkeypatch, UPSTREAM_BASE_URL=GEMINI, REQUIRE_UPSTREAM=value
    ).get("/health")

    assert (response.status_code == 503) is strict


# --------------------------------------------------------------------------
# Vertex: Google credentials instead of a key
# --------------------------------------------------------------------------

def test_vertex_with_google_credentials_is_healthy(monkeypatch):
    import upstream
    monkeypatch.setattr(upstream, "google_credentials_problem", lambda: None)

    response = client(
        monkeypatch, UPSTREAM_BASE_URL=VERTEX, REQUIRE_UPSTREAM="true"
    ).get("/health")

    assert response.status_code == 200
    assert response.json()["chat_auth"] == "google_credentials"
    assert response.json()["chat_key_set"] is False


def test_vertex_without_google_credentials_fails_when_required(monkeypatch):
    import upstream
    monkeypatch.setattr(
        upstream, "google_credentials_problem", lambda: "no Google credentials"
    )

    response = client(
        monkeypatch, UPSTREAM_BASE_URL=VERTEX, REQUIRE_UPSTREAM="true"
    ).get("/health")

    assert response.status_code == 503
    assert response.json()["detail"] == "no Google credentials"


def test_a_key_on_vertex_skips_the_credentials_check(monkeypatch):
    import upstream
    monkeypatch.setattr(upstream, "google_credentials_problem", lambda: 1 / 0)

    body = client(
        monkeypatch, UPSTREAM_BASE_URL=VERTEX, UPSTREAM_API_KEY="k",
        REQUIRE_UPSTREAM="true",
    ).get("/health").json()

    assert body["status"] == "ok"
    assert body["chat_auth"] == "api_key"
