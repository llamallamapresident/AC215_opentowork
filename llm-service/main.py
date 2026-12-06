"""Yardbird llm-service: an OpenAI-compatible gateway in front of Gemini.

Callers (the extractor; the backend's classifier, embedder and assistant) speak the
OpenAI shapes they already code against: POST /v1/chat/completions and POST
/v1/embeddings.
Everything provider-specific happens here, so switching models stays a URL
change rather than a code change.

What the gateway adds on top of being a proxy:

  * Stub mode. With no upstream configured it synthesises responses from
    whatever JSON Schema the caller sends, so `docker compose up` works from a
    fresh clone with no API key and CI needs no secret. Stub responses are
    built from the request's own schema, so they carry no hardcoded knowledge
    of contracts/event.schema.json and cannot drift from it.
  * JSON enforcement, validated against the ORIGINAL schema the caller sent.
    The copy sent upstream has had unsupported constraints stripped, so
    validating against that one would pass records the backend later rejects.
  * A pinned embedding dimension, asserted on every response rather than
    assumed, because a silently wrong dimension is unindexable in pgvector.
  * Sole ownership of retries. Callers must not add their own: stacked retries
    multiply rather than add. A 502 means the call was already retried.
  * Key isolation. The upstream API key lives here and nowhere else.

The upstream calls are blocking (httpx.Client, time.sleep between attempts), so
the routes run them in the threadpool: one slow model call must not freeze every
other request, /health included, which is what probes and the backend's
availability check read.

Still a stub in one respect: stub mode itself, which exists so the stack runs
without credentials. Everything else is real.

See docs/decisions/0001-llm-serving.md.
"""
from __future__ import annotations

import hmac
import json
import logging
import math
import threading
import time
import uuid
from collections import defaultdict, deque
from typing import NamedTuple

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from jsonschema import Draft202012Validator

import schema_tools
import upstream
from cache import Cache
from config import config

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("llm-service")

app = FastAPI(title="Yardbird llm-service", version="1.0.0")

# Replays answers the model already gave (cache.py). Off unless LLM_CACHE_DIR is
# set: compose turns it on for local runs, the cluster leaves it off.
response_cache = Cache(config.cache_dir)

STUB_REPLY = (
    "This is a canned reply from the Yardbird llm-service running in stub mode. "
    "Configure UPSTREAM_BASE_URL and UPSTREAM_API_KEY to call a real model."
)


# --------------------------------------------------------------------------
# Incoming auth and rate limiting
# --------------------------------------------------------------------------

_request_times: dict[str, deque] = defaultdict(deque)
# Requests run concurrently now that the model calls happen in the threadpool, so the
# check-then-append on a caller's window is done under a lock: two requests must never
# both take the last slot.
_rate_lock = threading.Lock()


def _authenticate(authorization: str | None) -> str:
    """Return the caller's identity, or raise 401.

    With GATEWAY_API_KEY unset there is no check at all, which is what local
    compose and CI depend on. It must be set before the gateway is exposed on
    a public URL, or anyone who finds it can spend the project's credits.
    """
    if not config.gateway_api_key:
        return "anonymous"

    presented = ""
    if authorization and authorization.lower().startswith("bearer "):
        presented = authorization[7:].strip()

    if not hmac.compare_digest(presented, config.gateway_api_key):
        raise HTTPException(status_code=401, detail="invalid or missing API key")
    return "keyed"


def _check_rate_limit(identity: str) -> None:
    """Fixed-window limit per caller.

    Counted only for requests that reach the model, or the stub: the limit
    guards the project's spend, and an answer replayed from the local cache
    spends nothing, so a burst of cache hits (an embedder rebuilding a wiped
    index, say) must neither be refused nor starve the calls that do cost.

    This counter is per process, so behind several Cloud Run instances the
    effective ceiling is instances x limit. That is why max-instances is kept
    low there; this is a guard rail against a leaked key, not a quota system.
    """
    limit = config.rate_limit_per_min
    if limit <= 0:
        return

    with _rate_lock:
        now = time.monotonic()
        window = _request_times[identity]
        while window and now - window[0] > 60:
            window.popleft()

        if len(window) >= limit:
            raise HTTPException(
                status_code=429,
                detail=f"rate limit of {limit} requests/minute exceeded",
            )
        window.append(now)


# --------------------------------------------------------------------------
# Health
# --------------------------------------------------------------------------

@app.get("/health")
def health():
    """Liveness and readiness.

    `mode` says which upstream is configured; it does NOT say whether that
    upstream will accept us. A base URL with no API key reports "proxy" and
    then fails every request with a 403 -- which is exactly what happened in
    practice, and cost an hour of debugging because this endpoint said "ok"
    throughout. `chat_key_set` makes that visible at a glance.

    With REQUIRE_UPSTREAM on, a misconfigured instance returns 503 instead, so
    a readiness probe keeps traffic away from a pod that cannot do real work.
    Off by default, because local compose and CI are *meant* to run with no
    credentials.
    """
    body = {
        "status": "ok",
        "mode": config.mode,
        "chat_model": config.chat_model if config.chat_is_live else None,
        "embedding_model": (
            config.embedding_model if config.embeddings_are_live else None
        ),
        "embedding_dim": config.embedding_dim,
        "auth_required": bool(config.gateway_api_key),
        "chat_key_set": config.chat_key_set,
        "embedding_key_set": config.embedding_key_set,
        # api_key, google_credentials (Vertex with no key) or none.
        "chat_auth": config.chat_auth,
        "embedding_auth": config.embedding_auth,
        # on/off, and how many requests it answered since start.
        **response_cache.stats(),
    }

    problem = config.misconfigured
    if problem:
        body["status"] = "misconfigured"
        body["detail"] = problem
        log.error("health check failing: %s", problem)
        return JSONResponse(status_code=503, content=body)
    return body


# --------------------------------------------------------------------------
# Chat completions
# --------------------------------------------------------------------------

@app.post("/v1/chat/completions")
async def chat_completions(request: Request, authorization: str | None = Header(None)):
    identity = _authenticate(authorization)
    body = await _json_body(request)
    messages = body.get("messages") or []
    if not isinstance(messages, list) or not messages:
        raise HTTPException(status_code=400, detail="messages must be a non-empty list")

    requested_schema = _requested_schema(body.get("response_format"))
    wants_json = requested_schema is not None or _wants_json_object(
        body.get("response_format")
    )
    search, exclude_domains = _requested_search(body.get("tools"))
    model = body.get("model") or config.chat_model

    if not config.chat_is_live:
        _check_rate_limit(identity)
        content = _stub_content(requested_schema, wants_json)
        return _chat_response(content, model, _empty_usage(), retries=0)

    validator = (
        Draft202012Validator(
            requested_schema, format_checker=Draft202012Validator.FORMAT_CHECKER
        )
        if requested_schema is not None
        else None
    )

    upstream_schema = None
    if requested_schema is not None:
        upstream_schema, dropped = schema_tools.sanitize_for_gemini(requested_schema)
        # Every object schema says additionalProperties: false, and Gemini rejects the
        # keyword, so that drop happens on nearly every call; logging it buried the drops
        # worth seeing. Those are no longer asked of the model -- which is precisely why
        # the response is validated against the original.
        notable = [d for d in dropped if "additionalProperties=" not in d]
        if notable:
            log.info(
                "schema simplified for upstream, %d constraint(s) dropped: %s",
                len(notable), "; ".join(notable),
            )

    # A request the model already answered is replayed from the local cache:
    # same messages, schema, settings and model, same reply, no call, no cost.
    # A grounded request is never cached: its answer is whatever the web said at
    # the time, so replaying one would hand a caller yesterday's search for ever
    # -- and a caller searching twice means to search twice.
    cache_key = None
    if response_cache.enabled and not search:
        cache_key = response_cache.key(
            "chat", model, messages, requested_schema, wants_json, body.get("temperature"),
            body.get("max_tokens") or body.get("max_completion_tokens"), config.thinking_level,
        )
        cached = response_cache.get("chat", cache_key)
        if isinstance(cached, dict) and isinstance(cached.get("text"), str):
            return _chat_response(cached["text"], model, _empty_usage(), 0, cache="hit")

    _check_rate_limit(identity)
    attempt_messages = list(messages)
    retries = 0
    last_errors: list[str] = []

    for attempt in range(2):
        try:
            # Blocking (httpx.Client, sleeps between attempts): in the threadpool, so
            # the event loop keeps serving other requests and /health meanwhile.
            text, usage = await run_in_threadpool(
                upstream.chat,
                attempt_messages,
                base_url=config.chat_base_url,
                api_key=config.chat_api_key,
                model=model,
                response_schema=upstream_schema,
                search=search,
                exclude_domains=exclude_domains,
                thinking_level=config.thinking_level,
                temperature=body.get("temperature"),
                max_output_tokens=body.get("max_tokens") or body.get("max_completion_tokens"),
                timeout=config.request_timeout,
                max_attempts=config.max_backoff_attempts,
            )
        except upstream.UpstreamError as exc:
            raise HTTPException(status_code=exc.status, detail=str(exc)) from exc

        if not wants_json:
            if cache_key:
                response_cache.put("chat", cache_key, {"text": text})
            return _chat_response(text, model, usage, retries, cache=_miss(cache_key))

        parsed, problems = _parse_and_validate(text, validator)
        if not problems:
            if cache_key:
                response_cache.put("chat", cache_key, {"text": text})
            return _chat_response(text, model, usage, retries, parsed=parsed, cache=_miss(cache_key))

        errors = [f"{p.path}: {p.message}" for p in problems]
        last_errors = errors
        if attempt == 0:
            retries = 1
            # Where and which rule only. A validator's message quotes the failing value,
            # and that value is model output, which can echo a user's question or profile.
            log.warning(
                "model output failed validation, retrying once: %s",
                "; ".join(f"{p.path} ({p.keyword})" for p in problems[:5]),
            )
            attempt_messages = list(messages) + [
                {"role": "assistant", "content": text},
                {
                    "role": "user",
                    "content": (
                        "That response was not valid. Problems:\n"
                        + "\n".join(f"- {e}" for e in errors[:10])
                        + "\n\nReturn only corrected JSON. No prose, no code fences."
                    ),
                },
            ]

    raise HTTPException(
        status_code=502,
        detail={
            "message": (
                "model did not return schema-valid JSON after one retry; "
                "treat this as permanent for this input and do not retry"
            ),
            "errors": last_errors[:10],
        },
    )


def _requested_search(tools) -> tuple[bool, list[str] | None]:
    """Read an OpenAI-shaped `tools` list: web search, and nothing else.

    Only [{"type": "web_search"}] is accepted, with an optional
    "exclude_domains". Function calling is refused rather than ignored: this
    gateway has no tool-execution loop, so a caller that sent functions and got
    a plain answer back would be silently wrong. Google Search grounding is the
    one tool the model runs on its own, upstream, which is why it fits here.
    """
    if tools is None:
        return False, None
    if not isinstance(tools, list) or not tools:
        raise HTTPException(status_code=400, detail="tools must be a non-empty list")
    if len(tools) > 1:
        raise HTTPException(status_code=400, detail="only one tool is supported: web_search")
    tool = tools[0]
    if not isinstance(tool, dict) or tool.get("type") != "web_search":
        raise HTTPException(
            status_code=400,
            detail='the only supported tool is {"type": "web_search"}; '
                   "this gateway does not run function calls",
        )
    excluded = tool.get("exclude_domains")
    if excluded is not None:
        if not isinstance(excluded, list) or not all(isinstance(d, str) for d in excluded):
            raise HTTPException(status_code=400, detail="exclude_domains must be a list of strings")
        excluded = [d.strip().lower() for d in excluded if d.strip()] or None
    return True, excluded


def _requested_schema(response_format) -> dict | None:
    if not isinstance(response_format, dict):
        return None
    if response_format.get("type") != "json_schema":
        return None
    block = response_format.get("json_schema") or {}
    schema = block.get("schema")
    return schema if isinstance(schema, dict) else None


def _wants_json_object(response_format) -> bool:
    return (
        isinstance(response_format, dict)
        and response_format.get("type") == "json_object"
    )


class Problem(NamedTuple):
    """One reason a reply failed validation. `message` goes back to the model in the
    corrective turn and may quote the reply; `path` and `keyword` are safe to log."""
    path: str
    keyword: str
    message: str


def _parse_and_validate(text: str, validator) -> tuple[object, list[Problem]]:
    try:
        parsed = json.loads(_strip_code_fence(text))
    except json.JSONDecodeError as exc:
        return None, [Problem("<root>", "json", f"response was not valid JSON: {exc}")]

    if validator is None:
        return parsed, []

    problems = [
        Problem("/".join(str(p) for p in e.absolute_path) or "<root>", str(e.validator), e.message)
        for e in validator.iter_errors(parsed)
    ]
    return parsed, problems


def _strip_code_fence(text: str) -> str:
    """Models sometimes wrap JSON in ```json fences despite being told not to."""
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped
    body = stripped.split("\n", 1)[1] if "\n" in stripped else ""
    if body.rstrip().endswith("```"):
        body = body.rstrip()[:-3]
    return body.strip()


def _stub_content(schema: dict | None, wants_json: bool) -> str:
    """Stub mode's reply.

    Built from the caller's own schema, so the gateway stays generic and the
    stub cannot drift from a schema it does not know about.
    """
    if schema is not None:
        return json.dumps(schema_tools.synthesize(schema), indent=2)
    if wants_json:
        return json.dumps({"note": STUB_REPLY})
    return STUB_REPLY


def _miss(cache_key: str | None) -> str | None:
    return "miss" if cache_key else None


def _chat_response(content: str, model: str, usage: dict, retries: int, parsed=None,
                   cache: str | None = None):
    # X-Yardbird-Cache says whether the reply came from the local cache (hit),
    # was fetched and stored (miss), or the cache is off (absent). A hit costs
    # nothing, so callers that pace their calls do not wait after one.
    headers = {"X-Yardbird-Retries": str(retries)}
    if cache:
        headers["X-Yardbird-Cache"] = cache
    return JSONResponse(
        content={
            "id": f"chatcmpl-{uuid.uuid4().hex[:24]}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }
            ],
            "usage": usage,
        },
        headers=headers,
    )


def _empty_usage() -> dict:
    return {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}


# --------------------------------------------------------------------------
# Embeddings
# --------------------------------------------------------------------------

@app.post("/v1/embeddings")
async def embeddings(request: Request, authorization: str | None = Header(None)):
    identity = _authenticate(authorization)
    body = await _json_body(request)
    raw_input = body.get("input")
    if isinstance(raw_input, str):
        inputs = [raw_input]
    elif isinstance(raw_input, list) and all(isinstance(i, str) for i in raw_input):
        inputs = raw_input
    else:
        raise HTTPException(
            status_code=400, detail="input must be a string or a list of strings"
        )
    if not inputs:
        raise HTTPException(status_code=400, detail="input must not be empty")

    model = body.get("model") or config.embedding_model
    dim = config.embedding_dim

    headers = {}
    if not config.embeddings_are_live:
        _check_rate_limit(identity)
        vectors = [_stub_vector(text, dim) for text in inputs]
        usage = {"prompt_tokens": 0, "total_tokens": 0}
    else:
        # Each text is its own cache entry, so a batch mixing old and new
        # texts only sends the new ones upstream.
        keys = [response_cache.key("embed", model, dim, text) for text in inputs] \
            if response_cache.enabled else [None] * len(inputs)
        vectors = [response_cache.get("embed", k) if k else None for k in keys]
        missing = [i for i, v in enumerate(vectors)
                   if not (isinstance(v, list) and len(v) == dim)]
        usage = {"prompt_tokens": 0, "total_tokens": 0}
        if missing:
            _check_rate_limit(identity)
            try:
                # Blocking, like the chat call: in the threadpool.
                fresh, usage = await run_in_threadpool(
                    upstream.embed,
                    [inputs[i] for i in missing],
                    base_url=config.embedding_base_url,
                    api_key=config.embedding_api_key,
                    model=model,
                    dimensions=dim,
                    timeout=config.request_timeout,
                    max_attempts=config.max_backoff_attempts,
                    concurrency=config.embed_concurrency,
                )
            except upstream.UpstreamError as exc:
                raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
            for i, vector in zip(missing, fresh):
                vectors[i] = _enforce_dimension(vector, dim, i)
                if keys[i]:
                    response_cache.put("embed", keys[i], vectors[i])
        if response_cache.enabled:
            headers["X-Yardbird-Cache"] = (
                "hit" if not missing else "miss" if len(missing) == len(inputs) else "partial"
            )

    return JSONResponse(
        content={
            "object": "list",
            "data": [
                {"object": "embedding", "index": i, "embedding": v}
                for i, v in enumerate(vectors)
            ],
            "model": model,
            "usage": usage,
        },
        headers=headers,
    )


def _enforce_dimension(vector: list[float], dim: int, index: int) -> list[float]:
    """Guarantee the pinned dimension, and unit norm.

    A wrong dimension here is not a cosmetic problem: pgvector cannot build an
    HNSW index above ~2000 dimensions, so a silently larger vector would turn
    similarity search into a sequential scan. Fail loudly instead.

    Renormalising matters whenever a vector has been truncated, because the
    truncated prefix of a unit vector is not itself a unit vector.
    """
    if len(vector) < dim:
        raise HTTPException(
            status_code=502,
            detail=(
                f"upstream returned {len(vector)} dimensions for input {index}, "
                f"fewer than the required {dim}"
            ),
        )

    if len(vector) > dim:
        log.warning(
            "upstream returned %d dimensions, truncating to %d and renormalising",
            len(vector), dim,
        )
        vector = vector[:dim]

    norm = math.sqrt(sum(x * x for x in vector))
    if norm == 0:
        raise HTTPException(status_code=502, detail="upstream returned a zero vector")
    if abs(norm - 1.0) > 1e-3:
        vector = [x / norm for x in vector]
    return vector


def _stub_vector(text: str, dim: int) -> list[float]:
    """A deterministic unit vector, different for different inputs.

    Returning the same vector for every input would make similarity ordering
    meaningless, so anyone building retrieval against stub mode would see
    nothing at all. This is cheap and distinguishes inputs.
    """
    seed = 0
    for char in text:
        seed = (seed * 31 + ord(char)) % 1_000_003
    values = []
    state = seed or 1
    for _ in range(dim):
        state = (1103515245 * state + 12345) % 2147483648
        values.append(state / 2147483648 - 0.5)
    norm = math.sqrt(sum(v * v for v in values)) or 1.0
    return [v / norm for v in values]


# --------------------------------------------------------------------------

async def _json_body(request: Request) -> dict:
    try:
        body = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="body must be JSON") from exc
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="body must be a JSON object")
    return body
