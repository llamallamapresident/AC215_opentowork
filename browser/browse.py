"""One grounded model call: a brief in, candidate event-listing sites out.

The model searches the web itself (Grounding with Google Search, enabled by
`tools: [{"type": "web_search"}]` on the gateway) and answers against a schema,
so what comes back is a list of records rather than prose to be parsed. Nothing
here trusts that answer: every URL is fetched before it enters the buffer
(verify.py), so an invented site dies at the first request.

The hosts we already read, have proposed, or have refused are passed as
exclude_domains, so the search spends itself on what we do not have yet.
"""
from __future__ import annotations

import json

import httpx

import config
import tastes

# Gemini drops the keywords it does not know, and the gateway validates the
# answer against this schema anyway, so it is written plainly.
CANDIDATES_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "SourceCandidates",
    "type": "object",
    "properties": {
        "candidates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "The page that lists upcoming events, not the home page.",
                    },
                    "name": {"type": "string", "description": "The organisation's name."},
                    "region": {
                        "type": "string",
                        "description": "Where it is, as a lowercase place name: "
                                       "a state, province or country, e.g. massachusetts, catalonia.",
                    },
                    "kind": {
                        "type": "string",
                        "description": "What kind of organisation it is.",
                        "enum": ["university", "museum", "library", "city", "venue",
                                 "professional", "community", "other"],
                    },
                    "language": {
                        "type": "string",
                        "description": "The page's main language, as a lowercase "
                                       "ISO 639-1 code, e.g. en, es, ja.",
                    },
                    "why": {
                        "type": "string",
                        "description": "One sentence: what this site lists and for whom.",
                    },
                },
                "required": ["url", "name", "region", "kind", "language", "why"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["candidates"],
    "additionalProperties": False,
}

SYSTEM = (
    "You find web pages that list upcoming public events, so that a crawler can read them "
    "every day.\n"
    "A good answer is a page showing several dated, upcoming events: a calendar, an events "
    "index, a what's-on page.\n"
    "Never answer with: a page about one single event; an archive of past events; a ticket "
    "marketplace's search results; a social media profile; a page needing a login; a site's "
    "home page when it has a dedicated events page.\n"
    "Search the web before answering, and give only pages you actually found. Give the URL "
    "exactly as it appeared; never guess or construct one."
)


def build_prompt(brief: str, prefer: list[str], avoid: list[str], count: int) -> str:
    """The user turn: the brief, what was kept before, what was not."""
    lines = [
        f"Find {count} different websites that list upcoming public events for: {brief}",
        "",
        "Spread them across different organisations; do not give several pages of one site.",
    ]
    if prefer:
        lines += ["", f"A reviewer has been keeping sites like these: {tastes.phrase(prefer)}. "
                      "Favour more of that sort."]
    if avoid:
        lines += [f"The same reviewer has been rejecting sites like these: {tastes.phrase(avoid)}. "
                  "Avoid that sort."]
    return "\n".join(lines)


def ask(brief: str, *, count: int, prefer: list[str] | None = None,
        avoid: list[str] | None = None, exclude_domains: list[str] | None = None,
        client: httpx.Client | None = None) -> list[dict]:
    """Ask the gateway for `count` candidates. Returns whatever it answered."""
    body = {
        "model": config.CHAT_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": build_prompt(brief, prefer or [], avoid or [], count)},
        ],
        "tools": [{"type": "web_search"}],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "SourceCandidates", "schema": CANDIDATES_SCHEMA},
        },
        # Grounding works best at 1.0 (Vertex's own guidance), and a round that
        # repeats itself is a wasted round.
        "temperature": 1.0,
    }
    if exclude_domains:
        body["tools"][0]["exclude_domains"] = exclude_domains[:200]

    headers = {"Authorization": f"Bearer {config.LLM_API_KEY}"} if config.LLM_API_KEY else {}
    owned = client is None
    client = client or httpx.Client(timeout=config.LLM_TIMEOUT_S)
    try:
        response = client.post(
            f"{config.LLM_BASE_URL.rstrip('/')}/chat/completions", json=body, headers=headers
        )
    except httpx.HTTPError as exc:
        raise BrowseError(
            f"could not reach the gateway at {config.LLM_BASE_URL}: {type(exc).__name__}. "
            "Is llm-service running, and is LLM_BASE_URL right?"
        ) from exc
    finally:
        if owned:
            client.close()

    if response.status_code != 200:
        # The gateway owns retries: a 502 from it is already final.
        raise BrowseError(f"the gateway answered {response.status_code}: {response.text[:300]}")

    content = (response.json()["choices"][0]["message"] or {}).get("content") or ""
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as exc:
        raise BrowseError(f"the gateway's answer was not JSON: {exc}") from exc
    found = parsed.get("candidates")
    return found if isinstance(found, list) else []


class BrowseError(RuntimeError):
    """The gateway could not be asked, or did not answer usefully."""
