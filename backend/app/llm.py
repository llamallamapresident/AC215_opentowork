"""The backend's client for llm-service: OpenAI-shaped chat completions with a JSON schema.

Mirrors extractor/parsers/llm.py on purpose:

- LLM_BASE_URL includes /v1, like the OpenAI SDK's base_url. Switching
  providers is a URL change.
- No retries here. The gateway owns them: it retries once on invalid JSON and
  backs off on rate limits. A 502 means it already gave up on this input, so
  the caller treats it as final and moves on.
- gateway_health() and gateway_mode() read /health on every call, so the batch
  jobs (classifier, embedder) can refuse to act on stub answers.
- model_available() is the request path's version of the same question: whether a
  real model answers both chat and embeddings, cached for MODEL_CHECK_TTL_S so a
  user's request does not pay a /health round trip first.

Every call takes an optional `timeout` (seconds). The batch jobs leave it at
LLM_TIMEOUT_S; the assistant passes short ones, because a person is waiting and a
late answer is worth less than the model-free one it falls back to.
"""
from __future__ import annotations

import json
import os
import threading
import time

import httpx

# OpenAI-compatible root including /v1.
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "http://localhost:8001/v1").rstrip("/")
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")
# Empty: let the gateway use its pinned model.
LLM_MODEL = os.environ.get("LLM_MODEL", "")
LLM_TIMEOUT_S = float(os.environ.get("LLM_TIMEOUT_S", "180"))
# Minimum seconds between model calls from this process. The classifier and the
# embedder fire one call after another, which trips a free-tier per-minute limit
# (15 for Gemini's lite model); 4.5 keeps under it. 0 means no pacing, the
# default, which is right for the API process answering /ask. This is pacing,
# not retrying: the gateway still owns retries.
LLM_MIN_INTERVAL_S = float(os.environ.get("LLM_MIN_INTERVAL_S", "0"))
_last_call = 0.0


def _pace() -> float:
    """Wait out LLM_MIN_INTERVAL_S since the last call; return that call's time."""
    global _last_call
    previous = _last_call
    if LLM_MIN_INTERVAL_S <= 0:
        return previous
    wait = _last_call + LLM_MIN_INTERVAL_S - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    _last_call = time.monotonic()
    return previous


def _unpace(response: httpx.Response, previous: float) -> None:
    """A reply the gateway replayed from its local cache (X-Yardbird-Cache: hit) made
    no model call, so it gives its slot back: the next call need not wait for it."""
    global _last_call
    if response.headers.get("X-Yardbird-Cache") == "hit":
        _last_call = previous


class LLMError(Exception):
    """A failed model call. Final for this input; never retried here.

    `kind` names the failure without its message, for logs that must not carry
    model output or a user's words (the gateway's error body can quote both):
    "502" (the gateway gave up after its own retry), "429" (its rate limit),
    "timeout", "unreachable", "http" (any other status), "bad_response"."""

    def __init__(self, message: str, kind: str = "bad_response"):
        super().__init__(message)
        self.kind = kind


def gateway_health(client: httpx.Client, *, timeout: float = 10) -> dict | None:
    """llm-service's /health body; None if it cannot be reached or is some other endpoint."""
    root = LLM_BASE_URL.removesuffix("/v1")
    try:
        response = client.get(f"{root}/health", timeout=timeout)
    except httpx.HTTPError:
        return None
    if response.status_code != 200:
        return None
    try:
        body = response.json()
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


def gateway_mode(client: httpx.Client) -> str | None:
    """'stub' or 'proxy' for llm-service; None if it cannot be reached or is some other endpoint."""
    return (gateway_health(client) or {}).get("mode")


# How long model_available() trusts its last answer. Short enough that a gateway
# coming back is noticed within a minute, long enough that a burst of chat turns
# pays for one /health between them.
MODEL_CHECK_TTL_S = 30.0
# /health answers at once (the gateway's model calls run off its event loop), so a
# slow reply means trouble and the request should go on without the model.
MODEL_CHECK_TIMEOUT_S = 3.0
_model_checks: dict[str, tuple[float, bool]] = {}
_model_checks_lock = threading.Lock()


def model_available(client: httpx.Client) -> bool:
    """Whether a real model answers both chat and embeddings behind LLM_BASE_URL.

    False when the gateway is unreachable, in stub mode, or "mixed" (one route live,
    the other a stub: retrieval over stub vectors would be random). Cached per base URL
    for MODEL_CHECK_TTL_S, the "no" as well as the "yes": a request that finds the model
    gone fails fast and falls back anyway."""
    now = time.monotonic()
    with _model_checks_lock:
        cached = _model_checks.get(LLM_BASE_URL)
    if cached is not None and now - cached[0] < MODEL_CHECK_TTL_S:
        return cached[1]
    # "proxy" is the gateway's word for both routes live (llm-service/config.py Config.mode).
    available = (gateway_health(client, timeout=MODEL_CHECK_TIMEOUT_S) or {}).get("mode") == "proxy"
    with _model_checks_lock:
        _model_checks[LLM_BASE_URL] = (now, available)
    return available


def reset_model_cache() -> None:
    """Forget model_available()'s answers (tests swap gateways between requests)."""
    with _model_checks_lock:
        _model_checks.clear()


def _post(client: httpx.Client, path: str, body: dict, *, timeout: float | None, what: str) -> httpx.Response:
    """POST to the gateway with pacing; any failure becomes an LLMError with its kind."""
    headers = {"Authorization": f"Bearer {LLM_API_KEY}"} if LLM_API_KEY else {}
    previous = _pace()
    limit = LLM_TIMEOUT_S if timeout is None else timeout
    try:
        response = client.post(f"{LLM_BASE_URL}{path}", json=body, headers=headers, timeout=limit)
    except httpx.TimeoutException as exc:
        raise LLMError(f"the LLM at {LLM_BASE_URL} did not answer within {limit:g} s", kind="timeout") from exc
    except httpx.HTTPError as exc:
        raise LLMError(f"could not reach the LLM at {LLM_BASE_URL}: {exc}", kind="unreachable") from exc
    _unpace(response, previous)

    if response.status_code == 502:
        raise LLMError(f"gateway gave up after its own retry (502): {response.text[:300]}", kind="502")
    if response.status_code == 429:
        raise LLMError("gateway rate limit (429); run again later", kind="429")
    if response.status_code != 200:
        raise LLMError(f"{what} returned HTTP {response.status_code}: {response.text[:300]}", kind="http")
    return response


def chat_json(client: httpx.Client, messages: list[dict], *, schema_name: str, schema: dict,
              temperature: float = 0, max_tokens: int | None = None,
              timeout: float | None = None) -> tuple[dict, dict, str, int]:
    """One chat completion constrained to `schema`.

    Returns (parsed JSON, usage, model, gateway retries). Raises LLMError on
    any failure, with the gateway's message where there is one. `max_tokens`
    caps the reply (unset: the model's own limit); `timeout` is in seconds
    (unset: LLM_TIMEOUT_S).
    """
    body = {
        "messages": messages,
        "response_format": {"type": "json_schema", "json_schema": {"name": schema_name, "schema": schema}},
        "temperature": temperature,
    }
    if max_tokens is not None:
        body["max_tokens"] = max_tokens
    if LLM_MODEL:
        body["model"] = LLM_MODEL

    response = _post(client, "/chat/completions", body, timeout=timeout, what="LLM")
    try:
        payload = response.json()
        parsed = json.loads(payload["choices"][0]["message"]["content"])
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise LLMError(f"LLM response was not the expected JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise LLMError("LLM response was not a JSON object")

    return (
        parsed,
        payload.get("usage") or {},
        str(payload.get("model") or LLM_MODEL or "unknown"),
        int(response.headers.get("X-Yardbird-Retries", 0) or 0),
    )


# Fixed by team decision (docs/decisions/0001-llm-serving.md); the gateway pins
# it too. Checked on every response so a wrong upstream cannot fill the index
# with vectors of another size.
EMBEDDING_DIM = int(os.environ.get("EMBEDDING_DIM", "768"))
# Empty: the gateway's pinned embedding model.
EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "")


def embed(client: httpx.Client, texts: list[str], *,
          timeout: float | None = None) -> tuple[list[list[float]], dict, str]:
    """One embeddings call for `texts`, in order.

    Returns (vectors, usage, model). Raises LLMError on any failure, including
    a vector of the wrong dimension. No retries here either. `timeout` is in
    seconds (unset: LLM_TIMEOUT_S).
    """
    body: dict = {"input": texts}
    if EMBEDDING_MODEL:
        body["model"] = EMBEDDING_MODEL

    response = _post(client, "/embeddings", body, timeout=timeout, what="embeddings")
    try:
        payload = response.json()
        data = sorted(payload["data"], key=lambda d: int(d["index"]))
        vectors = [[float(x) for x in d["embedding"]] for d in data]
    except (ValueError, KeyError, TypeError) as exc:
        raise LLMError(f"embeddings response was not the expected JSON: {exc}") from exc

    if len(vectors) != len(texts):
        raise LLMError(f"asked for {len(texts)} embeddings, got {len(vectors)}")
    bad = [len(v) for v in vectors if len(v) != EMBEDDING_DIM]
    if bad:
        raise LLMError(f"embedding dimension {bad[0]} is not the pinned {EMBEDDING_DIM}")

    return vectors, payload.get("usage") or {}, str(payload.get("model") or EMBEDDING_MODEL or "unknown")
