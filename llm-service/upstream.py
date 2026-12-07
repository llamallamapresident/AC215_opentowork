"""Gemini adapter: OpenAI-shaped calls in, Gemini's native API out.

Everything provider-specific lives here. The routes in main.py speak only
OpenAI shapes, so pointing chat at a self-hosted vLLM server in Phase 2 means
adding a sibling of this module, not touching the routes.

We target Gemini's native API rather than its OpenAI-compatible layer because
that layer silently ignores parameters it does not recognise. We would request
768-dimension embeddings, have the parameter dropped without an error, and get
3072 back. See docs/decisions/0001-llm-serving.md.

The same adapter serves Gemini on Vertex AI, which bills the GCP project (and
so its course credit) instead of an AI Studio key. Vertex is chosen by URL
alone -- a base URL on aiplatform.googleapis.com ending in
.../publishers/google -- so switching provider stays a configuration change.
Its generateContent body is identical; the differences are auth (always an
OAuth token from Application Default Credentials, never a key) and embeddings
(no batchEmbedContents, so one embedContent call per input). See
docs/decisions/0004-vertex-ai.md.
"""
from __future__ import annotations

import logging
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

log = logging.getLogger("llm-service.upstream")

RETRYABLE_STATUS = {429, 500, 502, 503, 504}

VERTEX_HOST = "aiplatform.googleapis.com"
_CLOUD_PLATFORM_SCOPE = "https://www.googleapis.com/auth/cloud-platform"


def is_vertex(base_url: str | None) -> bool:
    return bool(base_url) and VERTEX_HOST in base_url


def _search_tool(base_url: str | None, exclude_domains: list[str] | None) -> dict:
    """The Google Search grounding tool, spelled for this upstream.

    Vertex's REST body is camelCase (googleSearch, next to generationConfig);
    AI Studio's is snake_case (google_search). excludeDomains is Vertex's alone,
    so on AI Studio the list is dropped rather than sent and rejected.
    """
    if not is_vertex(base_url):
        return {"google_search": {}}
    options: dict = {}
    if exclude_domains:
        options["excludeDomains"] = list(exclude_domains)
    return {"googleSearch": options}


class UpstreamError(RuntimeError):
    """An upstream call failed in a way the caller should surface, not retry."""

    def __init__(self, message: str, status: int = 502, detail=None):
        super().__init__(message)
        self.status = status
        self.detail = detail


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
    search: bool = False,
    exclude_domains: list[str] | None = None,
    timeout: float = 60.0,
    max_attempts: int = 3,
) -> tuple[str, dict]:
    """Return (response text, OpenAI-shaped usage dict).

    `search` turns on Grounding with Google Search: the model issues its own web
    searches and answers from what it reads. The tool's name differs by upstream
    -- Vertex spells it googleSearch, AI Studio google_search -- so callers pass
    a flag and the adapter builds the right object, the same way the rest of
    this module hides the two APIs behind one shape.

    `exclude_domains` is Vertex-only and is dropped on AI Studio: hosts the
    search must not return, so a caller that already knows a site can ask for
    what it does not have yet.
    """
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
    if search:
        body["tools"] = [_search_tool(base_url, exclude_domains)]

    payload = _post(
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
    concurrency: int = 1,
) -> tuple[list[list[float]], dict]:
    """Return (one vector per input, OpenAI-shaped usage dict).

    `concurrency` is how many of Vertex's one-input calls run at once; the
    vectors come back in input order either way. Each call keeps its own
    retries, and the token helper is locked, so the calls are independent."""
    root = base_url.rstrip("/")

    def embed_one(text: str) -> list[float]:
        payload = _post(
            f"{root}/models/{model}:embedContent",
            {
                "content": {"parts": [{"text": text}]},
                "outputDimensionality": dimensions,
            },
            api_key=api_key,
            timeout=timeout,
            max_attempts=max_attempts,
        )
        return payload.get("embedding", {}).get("values") or []

    # Vertex has no batchEmbedContents, and several parts in one content are
    # pooled into a single vector, so each input is its own call there.
    if len(inputs) == 1 or is_vertex(base_url):
        if concurrency > 1 and len(inputs) > 1:
            with ThreadPoolExecutor(max_workers=min(concurrency, len(inputs))) as pool:
                vectors = list(pool.map(embed_one, inputs))
        else:
            vectors = [embed_one(text) for text in inputs]
    else:
        payload = _post(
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


def _post(url: str, body: dict, *, api_key, timeout: float, max_attempts: int) -> dict:
    """POST with exponential backoff on rate limits and transient failures.

    Backoff lives here rather than in callers so that retries have exactly one
    owner across the whole system -- callers of the gateway must not add their
    own, because stacked retries multiply rather than add.
    """
    last_error = None
    for attempt in range(max_attempts):
        # Per attempt, so a token that expires during backoff is refreshed.
        headers = {"Content-Type": "application/json", **_auth_headers(url, api_key)}
        try:
            with httpx.Client(timeout=timeout) as client:
                response = client.post(url, json=body, headers=headers)
        except httpx.RequestError as exc:
            last_error = UpstreamError(f"could not reach upstream: {exc}", status=502)
        else:
            if response.status_code < 400:
                return response.json()

            detail = _error_detail(response)
            if response.status_code not in RETRYABLE_STATUS:
                # Log before raising: the message only reaches the caller in
                # the response body, which they may well discard, and this is
                # usually the one line that explains the failure.
                log.error(
                    "upstream rejected the request with %d: %s",
                    response.status_code, detail,
                )
                raise UpstreamError(
                    f"upstream returned {response.status_code}: {detail}",
                    status=502,
                    detail=detail,
                )
            last_error = UpstreamError(
                f"upstream returned {response.status_code}: {detail}",
                status=502,
                detail=detail,
            )

        if attempt < max_attempts - 1:
            delay = (2**attempt) + random.uniform(0, 0.5)
            log.warning(
                "upstream attempt %d/%d failed, retrying in %.1fs: %s",
                attempt + 1, max_attempts, delay, last_error,
            )
            time.sleep(delay)

    log.error("upstream failed after %d attempts: %s", max_attempts, last_error)
    raise last_error


def _auth_headers(url: str, api_key: str | None) -> dict:
    """A Google OAuth token for Vertex, the key for anything else that has
    one (AI Studio), nothing for a self-hosted server.

    Vertex ignores the key on purpose: compose defaults to Vertex, and an AI
    Studio key left in someone's .env would otherwise be sent there and
    rejected."""
    if is_vertex(url):
        return {"Authorization": f"Bearer {_google_token()}"}
    if api_key:
        return {"x-goog-api-key": api_key}
    return {}


# Application Default Credentials, loaded once and refreshed when they expire:
# `gcloud auth application-default login` on a laptop, a mounted credentials
# file in compose, Workload Identity on GKE. No key exists in any of them.
_credentials = None
_credentials_lock = threading.Lock()


def _load_credentials():
    import google.auth

    global _credentials
    if _credentials is None:
        _credentials, _ = google.auth.default(scopes=[_CLOUD_PLATFORM_SCOPE])
    return _credentials


def _google_token() -> str:
    import google.auth.exceptions
    import google.auth.transport.requests

    with _credentials_lock:
        try:
            credentials = _load_credentials()
            if not credentials.valid:
                credentials.refresh(google.auth.transport.requests.Request())
        except google.auth.exceptions.GoogleAuthError as exc:
            log.error("could not get Google credentials for Vertex: %s", exc)
            raise UpstreamError(
                f"could not get Google credentials for Vertex: {exc}", status=502
            ) from exc
        return credentials.token


def google_credentials_problem() -> str | None:
    """Why Vertex calls cannot authenticate, or None if they can."""
    import google.auth.exceptions

    with _credentials_lock:
        try:
            _load_credentials()
        except google.auth.exceptions.GoogleAuthError as exc:
            return f"Vertex upstream has no Google credentials: {exc}"
    return None


def _error_detail(response: httpx.Response):
    try:
        return response.json().get("error", response.json())
    except ValueError:
        return response.text[:500]
