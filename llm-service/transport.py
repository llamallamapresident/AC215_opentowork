"""HTTP plumbing shared by the upstream adapters.

Retries live here so that they have exactly one owner across the whole
service. Callers of the gateway must not add their own: stacked retries
multiply rather than add, and one bad page becomes a burst of billed calls.
"""
from __future__ import annotations

import logging
import random
import time

import httpx

log = logging.getLogger("llm-service.transport")

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class UpstreamError(RuntimeError):
    """An upstream call failed in a way the caller should surface, not retry."""

    def __init__(self, message: str, status: int = 502, detail=None):
        super().__init__(message)
        self.status = status
        self.detail = detail


def post_json(
    url: str,
    body: dict,
    *,
    api_key: str | None,
    timeout: float,
    max_attempts: int,
    auth_style: str = "goog",
) -> dict:
    """POST with exponential backoff on rate limits and transient failures.

    `auth_style` selects the header: Gemini's native API wants
    `x-goog-api-key`, OpenAI-compatible servers want a bearer token.
    """
    headers = {"Content-Type": "application/json"}
    if api_key:
        if auth_style == "bearer":
            headers["Authorization"] = f"Bearer {api_key}"
        else:
            headers["x-goog-api-key"] = api_key

    last_error = None
    for attempt in range(max_attempts):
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


def _error_detail(response: httpx.Response):
    try:
        return response.json().get("error", response.json())
    except ValueError:
        return response.text[:500]
