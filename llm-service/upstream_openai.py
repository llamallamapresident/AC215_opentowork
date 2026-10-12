"""Adapter for OpenAI-compatible servers: vLLM, Ollama, OpenAI itself.

Phase 2 self-hosts the chat model on a GCE GPU instance running vLLM, which
serves OpenAI-compatible routes rather than Gemini's native ones. Pointing
`CHAT_UPSTREAM_BASE_URL` at it is not enough on its own -- upstream.py speaks
Gemini's `contents`/`generationConfig` shapes, and vLLM would reject them.
This module is the other half of that switch.

Embeddings stay on Gemini permanently (changing the model would invalidate
every stored vector), so in practice this serves chat while upstream.py
serves embeddings. The embeddings path here exists so the pairing is not
assumed, not because we plan to use it.

Translation is nearly the identity function, since the gateway's own public
interface is the OpenAI one. What this really adds is schema preparation,
error handling and retries that match the rest of the service.

A caveat on strict mode: this sends `response_format` with a plain
`json_schema` and does not set `strict: true`. vLLM's guided decoding accepts
a wide subset of JSON Schema that way. OpenAI's own strict mode is narrower --
it requires every property in `required` and `additionalProperties: false`
everywhere, and rejects `format` -- so targeting that would need a further
transform in prepare_schema. Responses are validated against the caller's
original schema regardless, so a server that ignores the hint still cannot
return something invalid without the retry catching it.
"""
from __future__ import annotations

import logging

from transport import UpstreamError, post_json

log = logging.getLogger("llm-service.upstream_openai")

NAME = "openai"

# Bookkeeping that servers reject or ignore. Constraints are left in place:
# vLLM honours many of them, and anything it ignores is still enforced when
# the response is validated against the caller's original schema.
_METADATA_KEYS = {"$schema", "$id", "$comment", "title", "default", "examples"}


def prepare_schema(schema: dict) -> tuple[dict, list[str]]:
    """Strip JSON Schema bookkeeping, keep the constraints."""
    dropped: list[str] = []
    return _strip(schema, "$", dropped), dropped


def _strip(node, path: str, dropped: list[str]):
    if not isinstance(node, dict):
        return node
    out = {}
    for key, value in node.items():
        if key in _METADATA_KEYS:
            continue
        if key == "properties" and isinstance(value, dict):
            out[key] = {k: _strip(v, f"{path}.{k}", dropped) for k, v in value.items()}
        elif key == "items":
            out[key] = _strip(value, f"{path}[]", dropped)
        elif key == "anyOf" and isinstance(value, list):
            out[key] = [_strip(v, f"{path}|{i}", dropped) for i, v in enumerate(value)]
        else:
            out[key] = value
    return out


def chat(
    messages: list[dict],
    *,
    base_url: str,
    api_key: str | None,
    model: str,
    response_schema: dict | None = None,
    thinking_level: str = "",  # Gemini-only; accepted and ignored
    temperature: float | None = None,
    max_output_tokens: int | None = None,
    timeout: float = 60.0,
    max_attempts: int = 3,
) -> tuple[str, dict]:
    """Return (response text, OpenAI-shaped usage dict)."""
    body: dict = {"model": model, "messages": messages}
    if response_schema is not None:
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "response", "schema": response_schema},
        }
    if temperature is not None:
        body["temperature"] = temperature
    if max_output_tokens is not None:
        body["max_tokens"] = max_output_tokens

    payload = post_json(
        f"{base_url.rstrip('/')}/chat/completions",
        body,
        api_key=api_key,
        timeout=timeout,
        max_attempts=max_attempts,
        auth_style="bearer",
    )

    choices = payload.get("choices") or []
    if not choices:
        raise UpstreamError("upstream returned no choices", detail=payload)

    message = choices[0].get("message") or {}
    text = message.get("content")
    if not text:
        raise UpstreamError(
            "upstream returned an empty response "
            f"(finish reason: {choices[0].get('finish_reason', 'unknown')})",
            detail=choices[0],
        )

    usage = payload.get("usage") or {}
    return text, {
        "prompt_tokens": usage.get("prompt_tokens", 0),
        "completion_tokens": usage.get("completion_tokens", 0),
        "total_tokens": usage.get("total_tokens", 0),
    }


def embed(
    inputs: list[str],
    *,
    base_url: str,
    api_key: str | None,
    model: str,
    dimensions: int,
    timeout: float = 60.0,
    max_attempts: int = 3,
) -> tuple[list[list[float]], dict]:
    """Return (one vector per input, OpenAI-shaped usage dict)."""
    body: dict = {"model": model, "input": inputs, "dimensions": dimensions}

    payload = post_json(
        f"{base_url.rstrip('/')}/embeddings",
        body,
        api_key=api_key,
        timeout=timeout,
        max_attempts=max_attempts,
        auth_style="bearer",
    )

    # Order is not guaranteed by the spec, so sort by the index each row
    # carries rather than trusting the order they arrive in.
    rows = sorted(payload.get("data") or [], key=lambda row: row.get("index", 0))
    vectors = [row.get("embedding") or [] for row in rows]

    if len(vectors) != len(inputs):
        raise UpstreamError(
            f"upstream returned {len(vectors)} embeddings for {len(inputs)} inputs"
        )

    usage = payload.get("usage") or {}
    return vectors, {
        "prompt_tokens": usage.get("prompt_tokens", 0),
        "total_tokens": usage.get("total_tokens", 0),
    }
