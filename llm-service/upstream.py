"""Gemini adapter: OpenAI-shaped calls in, Gemini's native API out.

Everything provider-specific lives here. The routes in main.py speak only
OpenAI shapes, so pointing chat at a self-hosted vLLM server in Phase 2 means
adding a sibling of this module, not touching the routes.

We target Gemini's native API rather than its OpenAI-compatible layer because
that layer silently ignores parameters it does not recognise. We would request
768-dimension embeddings, have the parameter dropped without an error, and get
3072 back. See docs/decisions/0001-llm-serving.md.
"""
from __future__ import annotations

import logging

import schema_tools
from transport import UpstreamError, post_json

log = logging.getLogger("llm-service.upstream")

NAME = "gemini"

# Re-exported so callers can catch upstream failures without importing the
# transport module directly.
__all__ = ["NAME", "UpstreamError", "prepare_schema", "chat", "embed"]


def prepare_schema(schema: dict) -> tuple[dict, list[str]]:
    """Rewrite a caller's JSON Schema into the subset this upstream accepts.

    Each adapter owns this, because what has to be stripped differs by
    provider: Gemini rejects `additionalProperties` outright and accepts
    `format` only on a couple of values, where an OpenAI-compatible server
    takes a wider subset. Whatever is dropped here is still enforced, because
    responses are validated against the caller's original schema.
    """
    return schema_tools.sanitize_for_gemini(schema)



def chat(
    messages: list[dict],
    *,
    base_url: str,
    api_key: str | None,
    model: str,
    response_schema: dict | None = None,
    thinking_level: str = "MINIMAL",
    temperature: float | None = None,
    max_output_tokens: int | None = None,
    timeout: float = 60.0,
    max_attempts: int = 3,
) -> tuple[str, dict]:
    """Return (response text, OpenAI-shaped usage dict)."""
    contents, system_instruction = _to_gemini_messages(messages)

    generation_config: dict = {}
    if response_schema is not None:
        generation_config["responseMimeType"] = "application/json"
        generation_config["responseSchema"] = response_schema
    if temperature is not None:
        generation_config["temperature"] = temperature
    if max_output_tokens is not None:
        generation_config["maxOutputTokens"] = max_output_tokens
    if thinking_level:
        generation_config["thinkingConfig"] = {"thinkingLevel": thinking_level}

    body: dict = {"contents": contents}
    if system_instruction:
        body["systemInstruction"] = system_instruction
    if generation_config:
        body["generationConfig"] = generation_config

    payload = post_json(
        f"{base_url.rstrip('/')}/models/{model}:generateContent",
        body,
        api_key=api_key,
        timeout=timeout,
        max_attempts=max_attempts,
    )
    return _text_from_candidates(payload), _usage_from(payload)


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
    root = base_url.rstrip("/")

    if len(inputs) == 1:
        payload = post_json(
            f"{root}/models/{model}:embedContent",
            {
                "content": {"parts": [{"text": inputs[0]}]},
                "outputDimensionality": dimensions,
            },
            api_key=api_key,
            timeout=timeout,
            max_attempts=max_attempts,
        )
        vectors = [payload.get("embedding", {}).get("values") or []]
    else:
        payload = post_json(
            f"{root}/models/{model}:batchEmbedContents",
            {
                "requests": [
                    {
                        "model": f"models/{model}",
                        "content": {"parts": [{"text": text}]},
                        "outputDimensionality": dimensions,
                    }
                    for text in inputs
                ]
            },
            api_key=api_key,
            timeout=timeout,
            max_attempts=max_attempts,
        )
        vectors = [item.get("values") or [] for item in payload.get("embeddings", [])]

    if len(vectors) != len(inputs):
        raise UpstreamError(
            f"upstream returned {len(vectors)} embeddings for {len(inputs)} inputs"
        )

    # Gemini's embeddings endpoints do not report token usage.
    return vectors, {"prompt_tokens": 0, "total_tokens": 0}


def _to_gemini_messages(messages: list[dict]) -> tuple[list[dict], dict | None]:
    """OpenAI `messages` -> Gemini `contents` plus a systemInstruction.

    Gemini has no system role inside the turn list, and names the assistant
    role "model".
    """
    contents: list[dict] = []
    system_parts: list[dict] = []

    for message in messages:
        role = message.get("role", "user")
        text = _content_to_text(message.get("content"))
        if not text:
            continue
        if role == "system":
            system_parts.append({"text": text})
        else:
            contents.append(
                {
                    "role": "model" if role == "assistant" else "user",
                    "parts": [{"text": text}],
                }
            )

    if not contents:
        raise UpstreamError("no user or assistant messages in request", status=400)

    system_instruction = {"parts": system_parts} if system_parts else None
    return contents, system_instruction


def _content_to_text(content) -> str:
    """OpenAI allows a plain string or a list of typed content parts."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            part.get("text", "")
            for part in content
            if isinstance(part, dict) and part.get("type") in (None, "text")
        )
    return ""


def _text_from_candidates(payload: dict) -> str:
    """Join the text parts of the first candidate.

    Parts can also carry a `thoughtSignature`, and reasoning parts are flagged
    with `thought: true`. Neither belongs in the assistant message, so take
    only the plain text.
    """
    candidates = payload.get("candidates") or []
    if not candidates:
        feedback = payload.get("promptFeedback") or {}
        raise UpstreamError(
            f"upstream returned no candidates (block reason: "
            f"{feedback.get('blockReason', 'unknown')})",
            detail=feedback,
        )

    candidate = candidates[0]
    parts = (candidate.get("content") or {}).get("parts") or []
    text = "".join(
        part["text"]
        for part in parts
        if isinstance(part, dict) and "text" in part and not part.get("thought")
    )

    if not text:
        raise UpstreamError(
            f"upstream returned an empty response "
            f"(finish reason: {candidate.get('finishReason', 'unknown')})",
            detail=candidate,
        )
    return text


def _usage_from(payload: dict) -> dict:
    usage = payload.get("usageMetadata") or {}
    return {
        "prompt_tokens": usage.get("promptTokenCount", 0),
        "completion_tokens": usage.get("candidatesTokenCount", 0),
        "total_tokens": usage.get("totalTokenCount", 0),
    }


