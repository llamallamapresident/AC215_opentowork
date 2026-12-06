"""Tests for the Gemini adapter's request and response translation.

No network: httpx is monkeypatched. These cover the shape conversions that are
easy to get subtly wrong and that would otherwise only fail against a live
model, which CI cannot call.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import upstream  # noqa: E402


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.text = str(payload)

    def json(self):
        return self._payload


class FakeClient:
    """Stands in for httpx.Client, recording what was posted."""

    def __init__(self, responses, record):
        # Shared, not copied: _post builds a fresh client per attempt, so a
        # per-client copy would replay the first response on every retry.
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
        upstream.httpx, "Client", lambda **kwargs: FakeClient(responses, record)
    )
    return record


def chat_payload(text="hi"):
    return {
        "candidates": [
            {"content": {"parts": [{"text": text}], "role": "model"}, "finishReason": "STOP"}
        ],
        "usageMetadata": {
            "promptTokenCount": 5,
            "candidatesTokenCount": 2,
            "totalTokenCount": 7,
        },
    }


# --------------------------------------------------------------------------
# Message translation
# --------------------------------------------------------------------------

def test_system_messages_become_system_instruction(monkeypatch):
    """Gemini has no system role inside the turn list."""
    record = patch_httpx(monkeypatch, [FakeResponse(chat_payload())])

    upstream.chat(
        [
            {"role": "system", "content": "Be terse."},
            {"role": "user", "content": "Hello"},
        ],
        base_url="https://example.com/v1beta",
        api_key="k",
        model="m",
    )

    body = record[0]["body"]
    assert body["systemInstruction"]["parts"][0]["text"] == "Be terse."
    assert [c["role"] for c in body["contents"]] == ["user"]


def test_assistant_role_is_renamed_to_model(monkeypatch):
    record = patch_httpx(monkeypatch, [FakeResponse(chat_payload())])

    upstream.chat(
        [
            {"role": "user", "content": "a"},
            {"role": "assistant", "content": "b"},
            {"role": "user", "content": "c"},
        ],
        base_url="https://example.com/v1beta",
        api_key="k",
        model="m",
    )

    assert [c["role"] for c in record[0]["body"]["contents"]] == ["user", "model", "user"]


def test_structured_content_parts_are_flattened(monkeypatch):
    """OpenAI allows content to be a list of typed parts."""
    record = patch_httpx(monkeypatch, [FakeResponse(chat_payload())])

    upstream.chat(
        [{"role": "user", "content": [{"type": "text", "text": "one"}, {"type": "text", "text": "two"}]}],
        base_url="https://example.com/v1beta",
        api_key="k",
        model="m",
    )

    assert record[0]["body"]["contents"][0]["parts"][0]["text"] == "onetwo"


def test_a_request_with_no_usable_messages_is_rejected(monkeypatch):
    patch_httpx(monkeypatch, [])
    with pytest.raises(upstream.UpstreamError) as exc:
        upstream.chat(
            [{"role": "system", "content": "only a system prompt"}],
            base_url="https://example.com/v1beta",
            api_key="k",
            model="m",
        )
    assert exc.value.status == 400


# --------------------------------------------------------------------------
# Generation config
# --------------------------------------------------------------------------

def test_schema_becomes_response_schema_with_json_mime_type(monkeypatch):
    record = patch_httpx(monkeypatch, [FakeResponse(chat_payload())])

    upstream.chat(
        [{"role": "user", "content": "x"}],
        base_url="https://example.com/v1beta",
        api_key="k",
        model="m",
        response_schema={"type": "object"},
    )

    config = record[0]["body"]["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    assert config["responseSchema"] == {"type": "object"}


def test_thinking_level_is_sent_as_a_level_not_a_budget(monkeypatch):
    """A thinkingBudget of 0 is rejected with 400 on Gemini 3.x."""
    record = patch_httpx(monkeypatch, [FakeResponse(chat_payload())])

    upstream.chat(
        [{"role": "user", "content": "x"}],
        base_url="https://example.com/v1beta",
        api_key="k",
        model="m",
        thinking_level="MINIMAL",
    )

    thinking = record[0]["body"]["generationConfig"]["thinkingConfig"]
    assert thinking == {"thinkingLevel": "MINIMAL"}
    assert "thinkingBudget" not in record[0]["body"]["generationConfig"]


def test_api_key_goes_in_the_goog_header(monkeypatch):
    record = patch_httpx(monkeypatch, [FakeResponse(chat_payload())])

    upstream.chat(
        [{"role": "user", "content": "x"}],
        base_url="https://example.com/v1beta",
        api_key="secret-key",
        model="m",
    )

    assert record[0]["headers"]["x-goog-api-key"] == "secret-key"


# --------------------------------------------------------------------------
# Response translation
# --------------------------------------------------------------------------

def test_thought_signatures_are_not_treated_as_content(monkeypatch):
    """Live responses carry a thoughtSignature alongside the text; it must not
    leak into the assistant message."""
    payload = {
        "candidates": [
            {
                "content": {
                    "parts": [{"text": "OK", "thoughtSignature": "EmAKXgFpFH0..."}],
                    "role": "model",
                },
                "finishReason": "STOP",
            }
        ],
        "usageMetadata": {"promptTokenCount": 6, "candidatesTokenCount": 1, "totalTokenCount": 7},
    }
    patch_httpx(monkeypatch, [FakeResponse(payload)])

    text, usage = upstream.chat(
        [{"role": "user", "content": "x"}],
        base_url="https://example.com/v1beta",
        api_key="k",
        model="m",
    )

    assert text == "OK"
    assert usage == {"prompt_tokens": 6, "completion_tokens": 1, "total_tokens": 7}


def test_reasoning_parts_are_skipped(monkeypatch):
    payload = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {"text": "internal reasoning", "thought": True},
                        {"text": "the answer"},
                    ]
                },
                "finishReason": "STOP",
            }
        ],
        "usageMetadata": {},
    }
    patch_httpx(monkeypatch, [FakeResponse(payload)])

    text, _ = upstream.chat(
        [{"role": "user", "content": "x"}],
        base_url="https://example.com/v1beta",
        api_key="k",
        model="m",
    )
    assert text == "the answer"


def test_a_blocked_prompt_raises_rather_than_returning_empty(monkeypatch):
    patch_httpx(
        monkeypatch,
        [FakeResponse({"candidates": [], "promptFeedback": {"blockReason": "SAFETY"}})],
    )

    with pytest.raises(upstream.UpstreamError, match="SAFETY"):
        upstream.chat(
            [{"role": "user", "content": "x"}],
            base_url="https://example.com/v1beta",
            api_key="k",
            model="m",
        )


# --------------------------------------------------------------------------
# Embeddings
# --------------------------------------------------------------------------

def test_single_input_uses_embed_content_with_the_pinned_dimension(monkeypatch):
    record = patch_httpx(
        monkeypatch, [FakeResponse({"embedding": {"values": [0.1, 0.2]}})]
    )

    vectors, _ = upstream.embed(
        ["hello"],
        base_url="https://example.com/v1beta",
        api_key="k",
        model="gemini-embedding-2",
        dimensions=768,
    )

    assert record[0]["url"].endswith("/models/gemini-embedding-2:embedContent")
    assert record[0]["body"]["outputDimensionality"] == 768
    assert vectors == [[0.1, 0.2]]


def test_multiple_inputs_use_the_batch_endpoint(monkeypatch):
    record = patch_httpx(
        monkeypatch,
        [FakeResponse({"embeddings": [{"values": [0.1]}, {"values": [0.2]}]})],
    )

    vectors, _ = upstream.embed(
        ["a", "b"],
        base_url="https://example.com/v1beta",
        api_key="k",
        model="gemini-embedding-2",
        dimensions=768,
    )

    assert record[0]["url"].endswith(":batchEmbedContents")
    assert len(record[0]["body"]["requests"]) == 2
    assert all(r["outputDimensionality"] == 768 for r in record[0]["body"]["requests"])
    assert vectors == [[0.1], [0.2]]


def test_a_short_batch_response_is_an_error(monkeypatch):
    patch_httpx(monkeypatch, [FakeResponse({"embeddings": [{"values": [0.1]}]})])

    with pytest.raises(upstream.UpstreamError, match="1 embeddings for 2 inputs"):
        upstream.embed(
            ["a", "b"],
            base_url="https://example.com/v1beta",
            api_key="k",
            model="m",
            dimensions=768,
        )


# --------------------------------------------------------------------------
# Vertex AI
# --------------------------------------------------------------------------

VERTEX = (
    "https://aiplatform.googleapis.com/v1/projects/p/locations/global"
    "/publishers/google"
)


def test_vertex_without_a_key_sends_a_google_token(monkeypatch):
    """Vertex bills the project; it authenticates with ADC, not a key."""
    monkeypatch.setattr(upstream, "_google_token", lambda: "tok")
    record = patch_httpx(monkeypatch, [FakeResponse(chat_payload())])

    upstream.chat(
        [{"role": "user", "content": "hi"}],
        base_url=VERTEX,
        api_key=None,
        model="gemini-3.5-flash-lite",
    )

    assert record[0]["url"] == f"{VERTEX}/models/gemini-3.5-flash-lite:generateContent"
    assert record[0]["headers"]["Authorization"] == "Bearer tok"
    assert "x-goog-api-key" not in record[0]["headers"]


def test_vertex_ignores_a_key(monkeypatch):
    """Compose defaults to Vertex; an AI Studio key left in .env must not be
    sent there, where it would be rejected."""
    monkeypatch.setattr(upstream, "_google_token", lambda: "tok")
    record = patch_httpx(monkeypatch, [FakeResponse(chat_payload())])

    upstream.chat(
        [{"role": "user", "content": "hi"}], base_url=VERTEX, api_key="k", model="m"
    )

    assert record[0]["headers"]["Authorization"] == "Bearer tok"
    assert "x-goog-api-key" not in record[0]["headers"]


def test_other_hosts_without_a_key_send_no_auth(monkeypatch):
    """A self-hosted vLLM server needs nothing, and must not trigger ADC."""
    monkeypatch.setattr(upstream, "_google_token", lambda: 1 / 0)
    record = patch_httpx(monkeypatch, [FakeResponse(chat_payload())])

    upstream.chat(
        [{"role": "user", "content": "hi"}],
        base_url="http://10.0.0.2:8000/v1",
        api_key=None,
        model="m",
    )

    assert "Authorization" not in record[0]["headers"]


def test_vertex_embeds_each_input_separately(monkeypatch):
    """Vertex has no batchEmbedContents, and pools parts into one vector."""
    monkeypatch.setattr(upstream, "_google_token", lambda: "tok")
    record = patch_httpx(
        monkeypatch,
        [
            FakeResponse({"embedding": {"values": [0.1]}}),
            FakeResponse({"embedding": {"values": [0.2]}}),
        ],
    )

    vectors, _ = upstream.embed(
        ["a", "b"], base_url=VERTEX, api_key=None, model="gemini-embedding-2",
        dimensions=768,
    )

    assert [r["url"] for r in record] == [
        f"{VERTEX}/models/gemini-embedding-2:embedContent"
    ] * 2
    assert [r["body"]["content"]["parts"][0]["text"] for r in record] == ["a", "b"]
    assert all(r["body"]["outputDimensionality"] == 768 for r in record)
    assert vectors == [[0.1], [0.2]]


def test_missing_google_credentials_are_an_upstream_error(monkeypatch):
    import google.auth
    import google.auth.exceptions

    def no_credentials(**kwargs):
        raise google.auth.exceptions.DefaultCredentialsError("none found")

    monkeypatch.setattr(upstream, "_credentials", None)
    monkeypatch.setattr(google.auth, "default", no_credentials)
    patch_httpx(monkeypatch, [])

    with pytest.raises(upstream.UpstreamError, match="Google credentials"):
        upstream.chat(
            [{"role": "user", "content": "hi"}], base_url=VERTEX, api_key=None,
            model="m",
        )
    assert "none found" in upstream.google_credentials_problem()


# --------------------------------------------------------------------------
# Retries and backoff
# --------------------------------------------------------------------------

def test_rate_limits_are_retried(monkeypatch):
    """Gemini's free tier rate-limits readily; that must not surface to the
    caller as a failure."""
    monkeypatch.setattr(upstream.time, "sleep", lambda _: None)
    record = patch_httpx(
        monkeypatch,
        [FakeResponse({"error": "slow down"}, 429), FakeResponse(chat_payload("done"))],
    )

    text, _ = upstream.chat(
        [{"role": "user", "content": "x"}],
        base_url="https://example.com/v1beta",
        api_key="k",
        model="m",
    )

    assert text == "done"
    assert len(record) == 2


def test_client_errors_are_not_retried(monkeypatch):
    """A 400 means the request is wrong; retrying it just spends money."""
    monkeypatch.setattr(upstream.time, "sleep", lambda _: None)
    record = patch_httpx(
        monkeypatch, [FakeResponse({"error": {"message": "bad request"}}, 400)]
    )

    with pytest.raises(upstream.UpstreamError, match="bad request"):
        upstream.chat(
            [{"role": "user", "content": "x"}],
            base_url="https://example.com/v1beta",
            api_key="k",
            model="m",
        )

    assert len(record) == 1


def test_retries_give_up_after_the_configured_number_of_attempts(monkeypatch):
    monkeypatch.setattr(upstream.time, "sleep", lambda _: None)
    record = patch_httpx(monkeypatch, [FakeResponse({}, 503)] * 3)

    with pytest.raises(upstream.UpstreamError):
        upstream.chat(
            [{"role": "user", "content": "x"}],
            base_url="https://example.com/v1beta",
            api_key="k",
            model="m",
            max_attempts=3,
        )

    assert len(record) == 3


def test_vertex_embeds_in_parallel_and_keeps_the_order(monkeypatch):
    """With concurrency, Vertex's one-input calls overlap; the vectors still come
    back in input order."""
    import threading
    import time as _time

    monkeypatch.setattr(upstream, "_google_token", lambda: "tok")
    in_flight, peak, lock = [0], [0], threading.Lock()

    def post(url, body, **kwargs):
        with lock:
            in_flight[0] += 1
            peak[0] = max(peak[0], in_flight[0])
        _time.sleep(0.05)
        with lock:
            in_flight[0] -= 1
        text = body["content"]["parts"][0]["text"]
        return {"embedding": {"values": [float(ord(text))]}}

    monkeypatch.setattr(upstream, "_post", post)
    vectors, _ = upstream.embed(list("abcdef"), base_url=VERTEX, api_key=None,
                                model="gemini-embedding-2", dimensions=768, concurrency=4)
    assert vectors == [[float(ord(c))] for c in "abcdef"]
    assert peak[0] > 1


# --------------------------------------------------------------------------
# Google Search grounding
# --------------------------------------------------------------------------

def test_no_tools_are_sent_unless_search_is_asked_for(monkeypatch):
    """Every existing caller must keep sending exactly the body it sent before."""
    record = patch_httpx(monkeypatch, [FakeResponse(chat_payload())])

    upstream.chat(
        [{"role": "user", "content": "Hello"}],
        base_url="https://example.com/v1beta",
        api_key="k",
        model="m",
    )

    assert "tools" not in record[0]["body"]


def test_vertex_spells_the_search_tool_in_camel_case(monkeypatch):
    monkeypatch.setattr(upstream, "_google_token", lambda: "tok")
    record = patch_httpx(monkeypatch, [FakeResponse(chat_payload())])

    upstream.chat(
        [{"role": "user", "content": "Hello"}],
        base_url=VERTEX,
        api_key=None,
        model="m",
        search=True,
    )

    assert record[0]["body"]["tools"] == [{"googleSearch": {}}]


def test_ai_studio_spells_the_search_tool_in_snake_case(monkeypatch):
    """The two upstreams disagree on the name; the caller passes a flag, not a tool."""
    record = patch_httpx(monkeypatch, [FakeResponse(chat_payload())])

    upstream.chat(
        [{"role": "user", "content": "Hello"}],
        base_url="https://generativelanguage.googleapis.com/v1beta",
        api_key="k",
        model="m",
        search=True,
    )

    assert record[0]["body"]["tools"] == [{"google_search": {}}]


def test_excluded_domains_reach_vertex(monkeypatch):
    monkeypatch.setattr(upstream, "_google_token", lambda: "tok")
    record = patch_httpx(monkeypatch, [FakeResponse(chat_payload())])

    upstream.chat(
        [{"role": "user", "content": "Hello"}],
        base_url=VERTEX,
        api_key=None,
        model="m",
        search=True,
        exclude_domains=["news.harvard.edu", "www.trumba.com"],
    )

    assert record[0]["body"]["tools"] == [
        {"googleSearch": {"excludeDomains": ["news.harvard.edu", "www.trumba.com"]}}
    ]


def test_excluded_domains_are_dropped_on_ai_studio(monkeypatch):
    """AI Studio has no such option; sending it would be rejected outright."""
    record = patch_httpx(monkeypatch, [FakeResponse(chat_payload())])

    upstream.chat(
        [{"role": "user", "content": "Hello"}],
        base_url="https://generativelanguage.googleapis.com/v1beta",
        api_key="k",
        model="m",
        search=True,
        exclude_domains=["news.harvard.edu"],
    )

    assert record[0]["body"]["tools"] == [{"google_search": {}}]


def test_search_and_a_response_schema_travel_together(monkeypatch):
    """Grounded structured output: one call, tools beside generationConfig.

    This combination was silently dropped by Gemini until October 2026
    (google-gemini/cookbook#1274). The adapter sends both; whether the model
    honours both is verified against a live model, not here.
    """
    monkeypatch.setattr(upstream, "_google_token", lambda: "tok")
    record = patch_httpx(monkeypatch, [FakeResponse(chat_payload('{"ok": true}'))])

    upstream.chat(
        [{"role": "user", "content": "Hello"}],
        base_url=VERTEX,
        api_key=None,
        model="m",
        response_schema={"type": "object"},
        search=True,
    )

    body = record[0]["body"]
    assert body["tools"] == [{"googleSearch": {}}]
    assert body["generationConfig"]["responseMimeType"] == "application/json"
