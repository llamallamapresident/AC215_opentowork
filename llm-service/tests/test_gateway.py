"""Tests for the gateway routes.

These run with no API key and no network: stub mode is exercised directly, and
proxy mode is exercised with the upstream module monkeypatched. That is
deliberate -- CI must never need a secret, and a test suite that calls a real
model is neither fast nor deterministic.
"""
import asyncio
import importlib
import json
import logging
import math
import sys
import threading
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TICKET_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "SupportTicket",
    "type": "object",
    "properties": {
        "ticket_id": {"type": "string", "minLength": 3},
        "severity": {"type": "string", "enum": ["low", "high"]},
        "opened_at": {"type": "string", "format": "date-time"},
        "assignee_url": {"type": ["string", "null"], "format": "uri"},
    },
    "required": ["ticket_id", "severity", "opened_at"],
    "additionalProperties": False,
}

JSON_REQUEST = {
    "model": "test-model",
    "messages": [{"role": "user", "content": "Open a ticket"}],
    "response_format": {
        "type": "json_schema",
        "json_schema": {"name": "SupportTicket", "schema": TICKET_SCHEMA},
    },
}


def build_client(monkeypatch, **env):
    """Reload the modules so Config picks up this test's environment."""
    for key in (
        "UPSTREAM_BASE_URL", "UPSTREAM_API_KEY",
        "CHAT_UPSTREAM_BASE_URL", "CHAT_UPSTREAM_API_KEY",
        "EMBEDDING_UPSTREAM_BASE_URL", "EMBEDDING_UPSTREAM_API_KEY",
        "GATEWAY_API_KEY", "RATE_LIMIT_PER_MIN", "EMBEDDING_DIM", "THINKING_LEVEL",
        "LLM_CACHE_DIR",
    ):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, str(value))

    import config
    import main
    importlib.reload(config)
    importlib.reload(main)
    return TestClient(main.app), main


@pytest.fixture
def stub_client(monkeypatch):
    client, _ = build_client(monkeypatch)
    return client


# --------------------------------------------------------------------------
# Health
# --------------------------------------------------------------------------

def test_health_reports_stub_mode_without_an_upstream(stub_client):
    body = stub_client.get("/health").json()
    assert body["status"] == "ok"
    assert body["mode"] == "stub"
    assert body["embedding_dim"] == 768
    assert body["auth_required"] is False


def test_health_reports_proxy_mode_with_an_upstream(monkeypatch):
    client, _ = build_client(
        monkeypatch, UPSTREAM_BASE_URL="https://example.com/v1beta", UPSTREAM_API_KEY="k"
    )
    assert client.get("/health").json()["mode"] == "proxy"


# --------------------------------------------------------------------------
# Stub mode
# --------------------------------------------------------------------------

def test_stub_returns_an_instance_of_the_callers_schema(stub_client):
    """The whole point of stub mode: a caller gets a usable, schema-valid
    record without any credentials."""
    from jsonschema import Draft202012Validator

    response = stub_client.post("/v1/chat/completions", json=JSON_REQUEST)
    assert response.status_code == 200

    content = response.json()["choices"][0]["message"]["content"]
    instance = json.loads(content)

    validator = Draft202012Validator(
        TICKET_SCHEMA, format_checker=Draft202012Validator.FORMAT_CHECKER
    )
    assert list(validator.iter_errors(instance)) == []


def test_stub_is_generic_across_unrelated_schemas(stub_client):
    """Asserts there is no hardcoded knowledge of any particular schema."""
    from jsonschema import Draft202012Validator

    weather_schema = {
        "type": "object",
        "properties": {
            "station": {"type": "string"},
            "celsius": {"type": "number", "minimum": -90, "maximum": 60},
            "readings": {"type": "array", "items": {"type": "number"}},
        },
        "required": ["station", "celsius"],
    }
    response = stub_client.post(
        "/v1/chat/completions",
        json={
            "messages": [{"role": "user", "content": "weather"}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "Weather", "schema": weather_schema},
            },
        },
    )
    instance = json.loads(response.json()["choices"][0]["message"]["content"])
    assert list(Draft202012Validator(weather_schema).iter_errors(instance)) == []
    assert "station" in instance


def test_stub_returns_prose_when_no_schema_is_requested(stub_client):
    response = stub_client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "hello"}]},
    )
    content = response.json()["choices"][0]["message"]["content"]
    assert "stub mode" in content


def test_stub_response_has_openai_shape(stub_client):
    body = stub_client.post("/v1/chat/completions", json=JSON_REQUEST).json()
    assert body["object"] == "chat.completion"
    assert body["choices"][0]["message"]["role"] == "assistant"
    assert body["choices"][0]["finish_reason"] == "stop"
    assert set(body["usage"]) == {"prompt_tokens", "completion_tokens", "total_tokens"}


# --------------------------------------------------------------------------
# Embeddings
# --------------------------------------------------------------------------

def test_stub_embeddings_are_768_dimensional_and_unit_norm(stub_client):
    body = stub_client.post("/v1/embeddings", json={"input": "hello"}).json()
    vector = body["data"][0]["embedding"]

    assert len(vector) == 768
    assert math.isclose(math.sqrt(sum(x * x for x in vector)), 1.0, abs_tol=1e-6)


def test_stub_embeddings_differ_between_inputs(stub_client):
    """Identical vectors for every input would make similarity ordering
    meaningless for anyone building retrieval against stub mode."""
    body = stub_client.post(
        "/v1/embeddings", json={"input": ["alpha", "beta", "gamma"]}
    ).json()
    vectors = [row["embedding"] for row in body["data"]]

    assert len(vectors) == 3
    assert vectors[0] != vectors[1] != vectors[2]


def test_stub_embeddings_are_deterministic(stub_client):
    first = stub_client.post("/v1/embeddings", json={"input": "same"}).json()
    second = stub_client.post("/v1/embeddings", json={"input": "same"}).json()
    assert first["data"][0]["embedding"] == second["data"][0]["embedding"]


def test_embedding_dimension_is_configurable(monkeypatch):
    client, _ = build_client(monkeypatch, EMBEDDING_DIM=256)
    body = client.post("/v1/embeddings", json={"input": "x"}).json()
    assert len(body["data"][0]["embedding"]) == 256


def test_embeddings_reject_bad_input(stub_client):
    assert stub_client.post("/v1/embeddings", json={"input": 42}).status_code == 400
    assert stub_client.post("/v1/embeddings", json={"input": []}).status_code == 400


# --------------------------------------------------------------------------
# Dimension enforcement -- the pgvector guarantee
# --------------------------------------------------------------------------

def test_oversized_vectors_are_truncated_and_renormalised(monkeypatch):
    """A truncated prefix of a unit vector is not itself a unit vector, so
    renormalising is required, not cosmetic."""
    client, main = build_client(
        monkeypatch, UPSTREAM_BASE_URL="https://example.com/v1beta", UPSTREAM_API_KEY="k"
    )
    oversized = [0.05] * 3072
    monkeypatch.setattr(
        main.upstream, "embed", lambda *a, **k: ([oversized], {"prompt_tokens": 0, "total_tokens": 0})
    )

    vector = client.post("/v1/embeddings", json={"input": "x"}).json()["data"][0]["embedding"]
    assert len(vector) == 768
    assert math.isclose(math.sqrt(sum(x * x for x in vector)), 1.0, abs_tol=1e-6)


def test_undersized_vectors_fail_loudly(monkeypatch):
    """Silently accepting the wrong dimension would break pgvector indexing
    only much later, in someone else's code."""
    client, main = build_client(
        monkeypatch, UPSTREAM_BASE_URL="https://example.com/v1beta", UPSTREAM_API_KEY="k"
    )
    monkeypatch.setattr(
        main.upstream, "embed", lambda *a, **k: ([[0.1] * 384], {"prompt_tokens": 0, "total_tokens": 0})
    )

    response = client.post("/v1/embeddings", json={"input": "x"})
    assert response.status_code == 502
    assert "384" in json.dumps(response.json())


# --------------------------------------------------------------------------
# JSON enforcement and retries
# --------------------------------------------------------------------------

def test_valid_model_output_passes_through(monkeypatch):
    client, main = build_client(
        monkeypatch, UPSTREAM_BASE_URL="https://example.com/v1beta", UPSTREAM_API_KEY="k"
    )
    good = json.dumps(
        {"ticket_id": "abc", "severity": "low", "opened_at": "2026-10-12T09:00:00+00:00"}
    )
    monkeypatch.setattr(main.upstream, "chat", lambda *a, **k: (good, _usage()))

    response = client.post("/v1/chat/completions", json=JSON_REQUEST)
    assert response.status_code == 200
    assert response.headers["X-Yardbird-Retries"] == "0"


def test_invalid_output_is_retried_once_then_accepted(monkeypatch):
    client, main = build_client(
        monkeypatch, UPSTREAM_BASE_URL="https://example.com/v1beta", UPSTREAM_API_KEY="k"
    )
    good = json.dumps(
        {"ticket_id": "abc", "severity": "low", "opened_at": "2026-10-12T09:00:00+00:00"}
    )
    calls = {"n": 0}

    def flaky(messages, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return "not json at all", _usage()
        return good, _usage()

    monkeypatch.setattr(main.upstream, "chat", flaky)

    response = client.post("/v1/chat/completions", json=JSON_REQUEST)
    assert response.status_code == 200
    assert calls["n"] == 2
    assert response.headers["X-Yardbird-Retries"] == "1"


def test_retry_tells_the_model_what_was_wrong(monkeypatch):
    client, main = build_client(
        monkeypatch, UPSTREAM_BASE_URL="https://example.com/v1beta", UPSTREAM_API_KEY="k"
    )
    seen = []

    def capture(messages, **kwargs):
        seen.append(messages)
        return "{}", _usage()

    monkeypatch.setattr(main.upstream, "chat", capture)
    client.post("/v1/chat/completions", json=JSON_REQUEST)

    assert len(seen) == 2
    correction = seen[1][-1]["content"]
    assert "ticket_id" in correction, "the retry should name the failing field"


def test_persistent_failure_returns_502_and_says_not_to_retry(monkeypatch):
    """Callers must not add their own retries, so the error has to say so."""
    client, main = build_client(
        monkeypatch, UPSTREAM_BASE_URL="https://example.com/v1beta", UPSTREAM_API_KEY="k"
    )
    monkeypatch.setattr(main.upstream, "chat", lambda *a, **k: ("{}", _usage()))

    response = client.post("/v1/chat/completions", json=JSON_REQUEST)
    assert response.status_code == 502
    detail = response.json()["detail"]
    assert "do not retry" in detail["message"]
    assert detail["errors"]


def test_validation_uses_the_original_schema_not_the_simplified_one(monkeypatch):
    """The sanitizer drops `format: uri` because Gemini rejects it. If we
    validated against the sanitized copy, a bad URL would pass here and fail
    later in the backend's ingest instead."""
    client, main = build_client(
        monkeypatch, UPSTREAM_BASE_URL="https://example.com/v1beta", UPSTREAM_API_KEY="k"
    )
    bad_url = json.dumps(
        {
            "ticket_id": "abc",
            "severity": "low",
            "opened_at": "2026-10-12T09:00:00+00:00",
            "assignee_url": "not a url",
        }
    )
    monkeypatch.setattr(main.upstream, "chat", lambda *a, **k: (bad_url, _usage()))

    response = client.post("/v1/chat/completions", json=JSON_REQUEST)
    assert response.status_code == 502, "format: uri must still be enforced here"


def test_minlength_is_enforced_although_it_is_dropped_upstream(monkeypatch):
    client, main = build_client(
        monkeypatch, UPSTREAM_BASE_URL="https://example.com/v1beta", UPSTREAM_API_KEY="k"
    )
    too_short = json.dumps(
        {"ticket_id": "a", "severity": "low", "opened_at": "2026-10-12T09:00:00+00:00"}
    )
    monkeypatch.setattr(main.upstream, "chat", lambda *a, **k: (too_short, _usage()))

    assert client.post("/v1/chat/completions", json=JSON_REQUEST).status_code == 502


def test_code_fenced_json_is_accepted(monkeypatch):
    """Models wrap JSON in fences despite instructions; that is a formatting
    quirk, not a schema failure, and should not burn the retry."""
    client, main = build_client(
        monkeypatch, UPSTREAM_BASE_URL="https://example.com/v1beta", UPSTREAM_API_KEY="k"
    )
    fenced = (
        "```json\n"
        + json.dumps(
            {"ticket_id": "abc", "severity": "low", "opened_at": "2026-10-12T09:00:00+00:00"}
        )
        + "\n```"
    )
    monkeypatch.setattr(main.upstream, "chat", lambda *a, **k: (fenced, _usage()))

    response = client.post("/v1/chat/completions", json=JSON_REQUEST)
    assert response.status_code == 200
    assert response.headers["X-Yardbird-Retries"] == "0"


def test_upstream_receives_the_sanitized_schema(monkeypatch):
    client, main = build_client(
        monkeypatch, UPSTREAM_BASE_URL="https://example.com/v1beta", UPSTREAM_API_KEY="k"
    )
    captured = {}

    def capture(messages, **kwargs):
        captured.update(kwargs)
        return json.dumps(
            {"ticket_id": "abc", "severity": "low", "opened_at": "2026-10-12T09:00:00+00:00"}
        ), _usage()

    monkeypatch.setattr(main.upstream, "chat", capture)
    client.post("/v1/chat/completions", json=JSON_REQUEST)

    sent = captured["response_schema"]
    assert "$schema" not in sent
    assert "format" not in sent["properties"]["assignee_url"]
    assert sent["properties"]["assignee_url"]["nullable"] is True


def test_thinking_level_is_sent_and_never_a_zero_budget(monkeypatch):
    """gemini-3.5-flash-lite rejects thinkingBudget: 0 with a 400. Thinking
    cannot be disabled on Gemini 3.x; MINIMAL is the closest available."""
    client, main = build_client(
        monkeypatch, UPSTREAM_BASE_URL="https://example.com/v1beta", UPSTREAM_API_KEY="k"
    )
    captured = {}

    def capture(messages, **kwargs):
        captured.update(kwargs)
        return "hello", _usage()

    monkeypatch.setattr(main.upstream, "chat", capture)
    client.post(
        "/v1/chat/completions", json={"messages": [{"role": "user", "content": "hi"}]}
    )

    assert captured["thinking_level"] == "MINIMAL"
    assert captured["thinking_level"] != 0


# --------------------------------------------------------------------------
# Incoming auth
# --------------------------------------------------------------------------

def test_no_auth_required_when_gateway_key_is_unset(stub_client):
    """Local compose and CI depend on this."""
    assert stub_client.post("/v1/embeddings", json={"input": "x"}).status_code == 200


def test_requests_without_a_key_are_rejected_when_one_is_set(monkeypatch):
    client, _ = build_client(monkeypatch, GATEWAY_API_KEY="s3cret")
    assert client.post("/v1/embeddings", json={"input": "x"}).status_code == 401


def test_wrong_key_is_rejected(monkeypatch):
    client, _ = build_client(monkeypatch, GATEWAY_API_KEY="s3cret")
    response = client.post(
        "/v1/embeddings",
        json={"input": "x"},
        headers={"Authorization": "Bearer wrong"},
    )
    assert response.status_code == 401


def test_correct_key_is_accepted(monkeypatch):
    client, _ = build_client(monkeypatch, GATEWAY_API_KEY="s3cret")
    response = client.post(
        "/v1/embeddings",
        json={"input": "x"},
        headers={"Authorization": "Bearer s3cret"},
    )
    assert response.status_code == 200


def test_health_is_reachable_without_a_key(monkeypatch):
    """Cloud Run's health checks cannot present a bearer token."""
    client, _ = build_client(monkeypatch, GATEWAY_API_KEY="s3cret")
    assert client.get("/health").status_code == 200


# --------------------------------------------------------------------------
# Rate limiting
# --------------------------------------------------------------------------

def test_rate_limit_trips_after_the_configured_number_of_requests(monkeypatch):
    client, _ = build_client(monkeypatch, RATE_LIMIT_PER_MIN=3)
    for _ in range(3):
        assert client.post("/v1/embeddings", json={"input": "x"}).status_code == 200
    assert client.post("/v1/embeddings", json={"input": "x"}).status_code == 429


def test_rate_limit_can_be_disabled(monkeypatch):
    client, _ = build_client(monkeypatch, RATE_LIMIT_PER_MIN=0)
    for _ in range(10):
        assert client.post("/v1/embeddings", json={"input": "x"}).status_code == 200


def test_concurrent_requests_never_share_the_last_slot(monkeypatch):
    """Requests run at the same time now (the model calls are in the threadpool), so
    the window's check and append happen under a lock: exactly `limit` get through."""
    _, main = build_client(monkeypatch, RATE_LIMIT_PER_MIN=5)
    start = threading.Barrier(20)
    outcomes = []

    def caller():
        start.wait()
        try:
            main._check_rate_limit("shared")
            outcomes.append("ok")
        except main.HTTPException as exc:
            outcomes.append(exc.status_code)

    threads = [threading.Thread(target=caller) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert outcomes.count("ok") == 5 and outcomes.count(429) == 15


# --------------------------------------------------------------------------
# The event loop stays free during a model call
# --------------------------------------------------------------------------

def test_a_slow_model_call_does_not_block_health_or_other_calls(monkeypatch):
    """The upstream call is blocking httpx. Run on the event loop it froze every other
    request, /health included, for as long as the model took; in the threadpool the
    loop keeps answering."""
    _, main = build_client(
        monkeypatch, UPSTREAM_BASE_URL="https://example.com/v1beta", UPSTREAM_API_KEY="k"
    )
    release = threading.Event()

    def slow_chat(messages, **kwargs):
        release.wait(10)
        return "hello", _usage()

    def quick_embed(inputs, **kwargs):
        return [[1.0] + [0.0] * 767 for _ in inputs], {"prompt_tokens": 0, "total_tokens": 0}

    monkeypatch.setattr(main.upstream, "chat", slow_chat)
    monkeypatch.setattr(main.upstream, "embed", quick_embed)

    async def scenario():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gateway") as gateway:
            chat = asyncio.create_task(gateway.post(
                "/v1/chat/completions", json={"messages": [{"role": "user", "content": "hi"}]}))
            await asyncio.sleep(0.1)  # the chat call is now waiting in its thread
            health = await asyncio.wait_for(gateway.get("/health"), timeout=3)
            embedded = await asyncio.wait_for(
                gateway.post("/v1/embeddings", json={"input": "x"}), timeout=3)
            assert health.status_code == 200 and embedded.status_code == 200
            assert not chat.done(), "the slow call is still running"
            release.set()
            assert (await chat).status_code == 200

    asyncio.run(scenario())


# --------------------------------------------------------------------------
# Logs: where a reply failed, never what it said
# --------------------------------------------------------------------------

def test_the_retry_log_names_paths_and_keywords_not_values(monkeypatch, caplog):
    client, main = build_client(
        monkeypatch, UPSTREAM_BASE_URL="https://example.com/v1beta", UPSTREAM_API_KEY="k"
    )
    secret = "my-private-question-text"
    bad = json.dumps({"ticket_id": secret, "severity": secret, "opened_at": "2026-10-12T09:00:00+00:00"})
    good = json.dumps({"ticket_id": "abc", "severity": "low", "opened_at": "2026-10-12T09:00:00+00:00"})
    replies = iter([bad, good])
    sent = []

    def chat(messages, **kwargs):
        sent.append(messages)
        return next(replies), _usage()

    monkeypatch.setattr(main.upstream, "chat", chat)
    caplog.set_level(logging.INFO, logger="llm-service")
    assert client.post("/v1/chat/completions", json=JSON_REQUEST).status_code == 200

    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "severity (enum)" in logged
    assert secret not in logged
    # The model itself is still told what was wrong, value and all.
    assert secret in sent[1][-1]["content"] and "severity" in sent[1][-1]["content"]


def test_only_notable_schema_drops_are_logged(monkeypatch, caplog):
    client, main = build_client(
        monkeypatch, UPSTREAM_BASE_URL="https://example.com/v1beta", UPSTREAM_API_KEY="k"
    )
    good = json.dumps({"ticket_id": "abc", "severity": "low", "opened_at": "2026-10-12T09:00:00+00:00"})
    monkeypatch.setattr(main.upstream, "chat", lambda *a, **k: (good, _usage()))
    caplog.set_level(logging.INFO, logger="llm-service")
    client.post("/v1/chat/completions", json=JSON_REQUEST)

    (line,) = [r.getMessage() for r in caplog.records if "schema simplified" in r.getMessage()]
    assert "minLength" in line and "format=uri" in line
    assert "additionalProperties" not in line


# --------------------------------------------------------------------------
# Request validation
# --------------------------------------------------------------------------

def test_chat_requires_messages(stub_client):
    assert stub_client.post("/v1/chat/completions", json={}).status_code == 400


def test_non_object_body_is_rejected(stub_client):
    assert stub_client.post("/v1/embeddings", json=[1, 2]).status_code == 400


def _usage():
    return {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}


# --------------------------------------------------------------------------
# Web search (Google Search grounding)
# --------------------------------------------------------------------------

def _searching_client(monkeypatch, tmp_path=None):
    """A proxy-mode client whose upstream.chat records the kwargs it was given."""
    env = {"UPSTREAM_BASE_URL": "https://example.com/v1beta", "UPSTREAM_API_KEY": "k"}
    if tmp_path is not None:
        env["LLM_CACHE_DIR"] = str(tmp_path)
    client, main = build_client(monkeypatch, **env)
    seen = []

    def capture(messages, **kwargs):
        seen.append(kwargs)
        return "a plain answer", _usage()

    monkeypatch.setattr(main.upstream, "chat", capture)
    return client, seen


PROSE_REQUEST = {"model": "test-model", "messages": [{"role": "user", "content": "what is on?"}]}


def test_a_request_without_tools_does_not_search(monkeypatch):
    client, seen = _searching_client(monkeypatch)

    client.post("/v1/chat/completions", json=PROSE_REQUEST)

    assert seen[0]["search"] is False
    assert seen[0]["exclude_domains"] is None


def test_the_web_search_tool_turns_grounding_on(monkeypatch):
    client, seen = _searching_client(monkeypatch)

    response = client.post(
        "/v1/chat/completions",
        json={**PROSE_REQUEST, "tools": [{"type": "web_search"}]},
    )

    assert response.status_code == 200
    assert seen[0]["search"] is True


def test_excluded_domains_are_passed_through_lowercased(monkeypatch):
    client, seen = _searching_client(monkeypatch)

    client.post(
        "/v1/chat/completions",
        json={**PROSE_REQUEST,
              "tools": [{"type": "web_search", "exclude_domains": ["News.Harvard.EDU", " "]}]},
    )

    assert seen[0]["exclude_domains"] == ["news.harvard.edu"]


def test_function_calling_is_refused_rather_than_ignored(monkeypatch):
    """There is no tool-execution loop here: a caller that sent functions and
    got prose back would be silently wrong."""
    client, _ = _searching_client(monkeypatch)

    response = client.post(
        "/v1/chat/completions",
        json={**PROSE_REQUEST,
              "tools": [{"type": "function", "function": {"name": "get_weather"}}]},
    )

    assert response.status_code == 400
    assert "web_search" in json.dumps(response.json())


def test_a_grounded_answer_is_not_cached(monkeypatch, tmp_path):
    """Search results go stale, and a caller searching twice means to search twice."""
    client, seen = _searching_client(monkeypatch, tmp_path)
    grounded = {**PROSE_REQUEST, "tools": [{"type": "web_search"}]}

    first = client.post("/v1/chat/completions", json=grounded)
    second = client.post("/v1/chat/completions", json=grounded)

    assert len(seen) == 2, "the second grounded call must reach the model"
    for response in (first, second):
        assert response.headers.get("X-Yardbird-Cache") != "hit"


def test_an_ungrounded_answer_is_still_cached(monkeypatch, tmp_path):
    """The cache the rest of the repo relies on must keep working."""
    client, seen = _searching_client(monkeypatch, tmp_path)

    client.post("/v1/chat/completions", json=PROSE_REQUEST)
    second = client.post("/v1/chat/completions", json=PROSE_REQUEST)

    assert len(seen) == 1, "the second identical call should be replayed"
    assert second.headers.get("X-Yardbird-Cache") == "hit"


def test_stub_mode_answers_a_grounded_request(stub_client):
    """Compose runs in stub mode without credentials; it must not break there."""
    response = stub_client.post(
        "/v1/chat/completions",
        json={**PROSE_REQUEST, "tools": [{"type": "web_search"}]},
    )

    assert response.status_code == 200
