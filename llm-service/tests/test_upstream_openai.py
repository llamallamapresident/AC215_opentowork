"""Tests for the OpenAI-compatible adapter and for adapter selection.

No network: the shared transport's httpx client is monkeypatched. This is the
path Phase 2 uses when chat moves to a self-hosted vLLM server, so it needs to
be right before a GPU is involved -- debugging a wire-format mistake against a
billed instance is the expensive way to find it.
"""
import importlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import transport  # noqa: E402
import upstream_openai  # noqa: E402

VLLM_URL = "http://10.128.0.2:8000/v1"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta"

SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "https://example.com/ticket.json",
    "title": "Ticket",
    "type": "object",
    "properties": {
        "id": {"type": "string", "minLength": 3},
        "url": {"type": ["string", "null"], "format": "uri"},
    },
    "required": ["id"],
    "additionalProperties": False,
}


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.text = str(payload)

    def json(self):
        return self._payload


class FakeClient:
    def __init__(self, responses, record):
        self._responses = responses
        self._record = record

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, url, json=None, headers=None):
        self._record.append({"url": url, "body": json, "headers": headers})
        return self._responses.pop(0)


def patch_httpx(monkeypatch, responses):
    record = []
    monkeypatch.setattr(
        transport.httpx, "Client", lambda **kwargs: FakeClient(responses, record)
    )
    return record


def completion(text="hi"):
    return {
        "choices": [{"index": 0, "message": {"role": "assistant", "content": text},
                     "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
    }


# --------------------------------------------------------------------------
# Schema preparation
# --------------------------------------------------------------------------

def test_prepare_schema_strips_only_bookkeeping():
    """Unlike Gemini, an OpenAI-compatible server takes the constraints. They
    are kept so the model is actually asked to honour them."""
    prepared, _ = upstream_openai.prepare_schema(SCHEMA)

    assert "$schema" not in prepared
    assert "$id" not in prepared
    assert "title" not in prepared
    assert prepared["properties"]["id"]["minLength"] == 3
    assert prepared["properties"]["url"]["format"] == "uri"
    assert prepared["additionalProperties"] is False


def test_prepare_schema_recurses():
    schema = {
        "type": "object",
        "properties": {
            "items": {"type": "array", "items": {"title": "drop me", "type": "string"}},
            "nested": {"type": "object", "$id": "x",
                       "properties": {"a": {"type": "string", "title": "drop"}}},
        },
    }
    prepared, _ = upstream_openai.prepare_schema(schema)

    assert "title" not in prepared["properties"]["items"]["items"]
    assert "$id" not in prepared["properties"]["nested"]
    assert "title" not in prepared["properties"]["nested"]["properties"]["a"]


def test_prepare_schema_leaves_the_original_alone():
    import json
    before = json.dumps(SCHEMA, sort_keys=True)
    upstream_openai.prepare_schema(SCHEMA)
    assert json.dumps(SCHEMA, sort_keys=True) == before


def test_the_two_adapters_prepare_schemas_differently():
    """The reason preparation belongs to the adapter rather than to main."""
    import upstream

    gemini, _ = upstream.prepare_schema(SCHEMA)
    openai, _ = upstream_openai.prepare_schema(SCHEMA)

    assert "additionalProperties" not in gemini, "Gemini rejects it outright"
    assert openai["additionalProperties"] is False, "vLLM accepts it"


# --------------------------------------------------------------------------
# Chat
# --------------------------------------------------------------------------

def test_messages_pass_through_unchanged(monkeypatch):
    """The gateway's own interface is already OpenAI-shaped, so chat needs no
    role or content translation -- unlike the Gemini adapter."""
    record = patch_httpx(monkeypatch, [FakeResponse(completion())])
    messages = [
        {"role": "system", "content": "Be terse."},
        {"role": "user", "content": "Hello"},
        {"role": "assistant", "content": "Hi"},
    ]

    upstream_openai.chat(messages, base_url=VLLM_URL, api_key=None, model="qwen")

    assert record[0]["body"]["messages"] == messages
    assert record[0]["url"] == "http://10.128.0.2:8000/v1/chat/completions"


def test_schema_becomes_response_format(monkeypatch):
    record = patch_httpx(monkeypatch, [FakeResponse(completion())])

    upstream_openai.chat(
        [{"role": "user", "content": "x"}],
        base_url=VLLM_URL, api_key=None, model="qwen",
        response_schema={"type": "object"},
    )

    fmt = record[0]["body"]["response_format"]
    assert fmt["type"] == "json_schema"
    assert fmt["json_schema"]["schema"] == {"type": "object"}


def test_thinking_level_is_not_sent(monkeypatch):
    """thinking_level is Gemini-only. Forwarding it would 400 on vLLM."""
    record = patch_httpx(monkeypatch, [FakeResponse(completion())])

    upstream_openai.chat(
        [{"role": "user", "content": "x"}],
        base_url=VLLM_URL, api_key=None, model="qwen", thinking_level="MINIMAL",
    )

    body = record[0]["body"]
    assert "thinking_level" not in body
    assert "thinkingConfig" not in body
    assert "generationConfig" not in body


def test_max_tokens_uses_the_openai_spelling(monkeypatch):
    record = patch_httpx(monkeypatch, [FakeResponse(completion())])

    upstream_openai.chat(
        [{"role": "user", "content": "x"}],
        base_url=VLLM_URL, api_key=None, model="qwen", max_output_tokens=256,
    )

    assert record[0]["body"]["max_tokens"] == 256
    assert "maxOutputTokens" not in record[0]["body"]


def test_api_key_is_sent_as_a_bearer_token(monkeypatch):
    """Gemini wants x-goog-api-key; an OpenAI-compatible server wants Bearer."""
    record = patch_httpx(monkeypatch, [FakeResponse(completion())])

    upstream_openai.chat(
        [{"role": "user", "content": "x"}],
        base_url=VLLM_URL, api_key="sk-test", model="qwen",
    )

    assert record[0]["headers"]["Authorization"] == "Bearer sk-test"
    assert "x-goog-api-key" not in record[0]["headers"]


def test_no_key_sends_no_auth_header(monkeypatch):
    """A self-hosted vLLM server behind a firewall needs no key."""
    record = patch_httpx(monkeypatch, [FakeResponse(completion())])

    upstream_openai.chat(
        [{"role": "user", "content": "x"}], base_url=VLLM_URL, api_key=None, model="q")

    assert "Authorization" not in record[0]["headers"]


def test_usage_is_returned(monkeypatch):
    patch_httpx(monkeypatch, [FakeResponse(completion("done"))])

    text, usage = upstream_openai.chat(
        [{"role": "user", "content": "x"}], base_url=VLLM_URL, api_key=None, model="q")

    assert text == "done"
    assert usage == {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}


def test_empty_content_raises_rather_than_returning_nothing(monkeypatch):
    patch_httpx(monkeypatch, [FakeResponse(
        {"choices": [{"message": {"content": ""}, "finish_reason": "length"}]})])

    with pytest.raises(transport.UpstreamError, match="length"):
        upstream_openai.chat(
            [{"role": "user", "content": "x"}], base_url=VLLM_URL, api_key=None, model="q")


def test_no_choices_raises(monkeypatch):
    patch_httpx(monkeypatch, [FakeResponse({"choices": []})])

    with pytest.raises(transport.UpstreamError, match="no choices"):
        upstream_openai.chat(
            [{"role": "user", "content": "x"}], base_url=VLLM_URL, api_key=None, model="q")


# --------------------------------------------------------------------------
# Embeddings
# --------------------------------------------------------------------------

def test_embeddings_send_the_pinned_dimension(monkeypatch):
    record = patch_httpx(monkeypatch, [FakeResponse(
        {"data": [{"index": 0, "embedding": [0.1]}], "usage": {"prompt_tokens": 3}})])

    vectors, _ = upstream_openai.embed(
        ["hello"], base_url=VLLM_URL, api_key=None, model="bge", dimensions=768)

    assert record[0]["url"].endswith("/v1/embeddings")
    assert record[0]["body"]["dimensions"] == 768
    assert record[0]["body"]["input"] == ["hello"]
    assert vectors == [[0.1]]


def test_embeddings_are_reordered_by_index(monkeypatch):
    """The spec does not guarantee ordering, and a silently transposed pair of
    vectors would be invisible until similarity results looked wrong."""
    patch_httpx(monkeypatch, [FakeResponse({"data": [
        {"index": 1, "embedding": [0.2]},
        {"index": 0, "embedding": [0.1]},
    ]})])

    vectors, _ = upstream_openai.embed(
        ["a", "b"], base_url=VLLM_URL, api_key=None, model="bge", dimensions=768)

    assert vectors == [[0.1], [0.2]]


def test_a_short_embeddings_response_is_an_error(monkeypatch):
    patch_httpx(monkeypatch, [FakeResponse({"data": [{"index": 0, "embedding": [0.1]}]})])

    with pytest.raises(transport.UpstreamError, match="1 embeddings for 2 inputs"):
        upstream_openai.embed(
            ["a", "b"], base_url=VLLM_URL, api_key=None, model="bge", dimensions=768)


# --------------------------------------------------------------------------
# Shared transport behaviour applies to both adapters
# --------------------------------------------------------------------------

def test_rate_limits_are_retried(monkeypatch):
    monkeypatch.setattr(transport.time, "sleep", lambda _: None)
    record = patch_httpx(monkeypatch, [
        FakeResponse({"error": "slow down"}, 429), FakeResponse(completion("done"))])

    text, _ = upstream_openai.chat(
        [{"role": "user", "content": "x"}], base_url=VLLM_URL, api_key=None, model="q")

    assert text == "done"
    assert len(record) == 2


def test_client_errors_are_not_retried(monkeypatch):
    monkeypatch.setattr(transport.time, "sleep", lambda _: None)
    record = patch_httpx(monkeypatch, [FakeResponse({"error": {"message": "bad"}}, 400)])

    with pytest.raises(transport.UpstreamError, match="bad"):
        upstream_openai.chat(
            [{"role": "user", "content": "x"}], base_url=VLLM_URL, api_key=None, model="q")

    assert len(record) == 1


# --------------------------------------------------------------------------
# Adapter selection
# --------------------------------------------------------------------------

def reload_with(monkeypatch, **env):
    for key in ("UPSTREAM_BASE_URL", "UPSTREAM_API_KEY",
                "CHAT_UPSTREAM_BASE_URL", "EMBEDDING_UPSTREAM_BASE_URL",
                "CHAT_UPSTREAM_KIND", "EMBEDDING_UPSTREAM_KIND"):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, str(value))
    import config
    import main
    importlib.reload(config)
    importlib.reload(main)
    return config.config, main


def test_google_hosts_infer_the_gemini_adapter(monkeypatch):
    cfg, main = reload_with(monkeypatch, UPSTREAM_BASE_URL=GEMINI_URL)
    assert cfg.chat_upstream_kind == "gemini"
    assert main.chat_adapter().NAME == "gemini"


def test_any_other_host_infers_the_openai_adapter(monkeypatch):
    """Phase 2 points chat at vLLM. That should be a URL change, as the
    project requires, not a code change."""
    cfg, main = reload_with(monkeypatch, CHAT_UPSTREAM_BASE_URL=VLLM_URL)
    assert cfg.chat_upstream_kind == "openai"
    assert main.chat_adapter().NAME == "openai"


def test_chat_and_embeddings_can_use_different_adapters(monkeypatch):
    """The Phase 2 arrangement: chat self-hosted, embeddings still on Gemini,
    because changing the embedding model would invalidate every stored vector."""
    cfg, main = reload_with(
        monkeypatch,
        CHAT_UPSTREAM_BASE_URL=VLLM_URL,
        EMBEDDING_UPSTREAM_BASE_URL=GEMINI_URL,
    )
    assert main.chat_adapter().NAME == "openai"
    assert main.embedding_adapter().NAME == "gemini"


def test_inference_can_be_overridden(monkeypatch):
    """For a proxy or gateway in front of Gemini that does not look like one."""
    cfg, main = reload_with(
        monkeypatch, CHAT_UPSTREAM_BASE_URL=VLLM_URL, CHAT_UPSTREAM_KIND="gemini")
    assert main.chat_adapter().NAME == "gemini"


def test_health_reports_the_adapters(monkeypatch):
    from fastapi.testclient import TestClient
    _, main = reload_with(
        monkeypatch, CHAT_UPSTREAM_BASE_URL=VLLM_URL,
        EMBEDDING_UPSTREAM_BASE_URL=GEMINI_URL)

    body = TestClient(main.app).get("/health").json()
    assert body["chat_upstream"] == "openai"
    assert body["embedding_upstream"] == "gemini"


def test_stub_mode_reports_no_adapters(monkeypatch):
    from fastapi.testclient import TestClient
    _, main = reload_with(monkeypatch)

    body = TestClient(main.app).get("/health").json()
    assert body["mode"] == "stub"
    assert body["chat_upstream"] is None
    assert body["embedding_upstream"] is None
