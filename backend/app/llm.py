"""The backend's client for llm-service: OpenAI-shaped chat completions with a JSON schema.

Mirrors extractor/parsers/llm.py on purpose:

- LLM_BASE_URL includes /v1, like the OpenAI SDK's base_url. Switching
  providers is a URL change.
- No retries here. The gateway owns them: it retries once on invalid JSON and
  backs off on rate limits. A 502 means it already gave up on this input, so
  the caller treats it as final and moves on.
- gateway_mode() reads /health so callers can refuse to act on stub answers.
"""
from __future__ import annotations

import json
import os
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
    """A failed model call. Final for this input; never retried here."""


def gateway_health(client: httpx.Client) -> dict | None:
    """llm-service's /health body; None if it cannot be reached or is some other endpoint."""
    root = LLM_BASE_URL.removesuffix("/v1")
    try:
        response = client.get(f"{root}/health", timeout=10)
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


def chat_json(client: httpx.Client, messages: list[dict], *, schema_name: str, schema: dict,
              temperature: float = 0) -> tuple[dict, dict, str, int]:
    """One chat completion constrained to `schema`.

    Returns (parsed JSON, usage, model, gateway retries). Raises LLMError on
    any failure, with the gateway's message where there is one.
    """
    body = {
        "messages": messages,
        "response_format": {"type": "json_schema", "json_schema": {"name": schema_name, "schema": schema}},
        "temperature": temperature,
    }
    if LLM_MODEL:
        body["model"] = LLM_MODEL
    headers = {"Authorization": f"Bearer {LLM_API_KEY}"} if LLM_API_KEY else {}

    previous = _pace()
    try:
        response = client.post(f"{LLM_BASE_URL}/chat/completions", json=body, headers=headers,
                               timeout=LLM_TIMEOUT_S)
    except httpx.HTTPError as exc:
        raise LLMError(f"could not reach the LLM at {LLM_BASE_URL}: {exc}") from exc
    _unpace(response, previous)

    if response.status_code == 502:
        raise LLMError(f"gateway gave up after its own retry (502): {response.text[:300]}")
    if response.status_code == 429:
        raise LLMError("gateway rate limit (429); run again later")
    if response.status_code != 200:
        raise LLMError(f"LLM returned HTTP {response.status_code}: {response.text[:300]}")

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


def embed(client: httpx.Client, texts: list[str]) -> tuple[list[list[float]], dict, str]:
    """One embeddings call for `texts`, in order.

    Returns (vectors, usage, model). Raises LLMError on any failure, including
    a vector of the wrong dimension. No retries here either.
    """
    body: dict = {"input": texts}
    if EMBEDDING_MODEL:
        body["model"] = EMBEDDING_MODEL
    headers = {"Authorization": f"Bearer {LLM_API_KEY}"} if LLM_API_KEY else {}

    previous = _pace()
    try:
        response = client.post(f"{LLM_BASE_URL}/embeddings", json=body, headers=headers, timeout=LLM_TIMEOUT_S)
    except httpx.HTTPError as exc:
        raise LLMError(f"could not reach the LLM at {LLM_BASE_URL}: {exc}") from exc
    _unpace(response, previous)

    if response.status_code == 502:
        raise LLMError(f"gateway gave up after its own retry (502): {response.text[:300]}")
    if response.status_code == 429:
        raise LLMError("gateway rate limit (429); run again later")
    if response.status_code != 200:
        raise LLMError(f"embeddings returned HTTP {response.status_code}: {response.text[:300]}")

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
