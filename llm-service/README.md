# llm-service

An OpenAI-compatible gateway in front of Gemini. Call it the way you would call
OpenAI; everything provider-specific happens inside.

| | |
|---|---|
| Local URL | `http://localhost:8001` (from another compose service: `http://llm-service:8001`) |
| Routes | `POST /v1/chat/completions`, `POST /v1/embeddings`, `GET /health` |
| Chat model | `gemini-3.5-flash-lite` |
| Embeddings | `gemini-embedding-2`, **768 dimensions, fixed** |
| Auth | None locally. A bearer token once `GATEWAY_API_KEY` is set |

Why it exists, and why Gemini's native API rather than its OpenAI-compatible
one: [`docs/decisions/0001-llm-serving.md`](../docs/decisions/0001-llm-serving.md).
Why the deployed gateway uses Vertex AI:
[`docs/decisions/0004-vertex-ai.md`](../docs/decisions/0004-vertex-ai.md).

## Two modes

**Stub mode** (no upstream configured) — the default, and what you get from a
fresh clone. It synthesises a valid instance of whatever JSON Schema you send,
so you can build and test against it with **no API key and no GCP account**.
CI runs this way too.

**Proxy mode** — set an upstream and the same routes call Gemini, through
either of two doors. Credentials stay server-side; callers never hold any.

| | `UPSTREAM_BASE_URL` | Credentials | Billed to |
|---|---|---|---|
| AI Studio | `https://generativelanguage.googleapis.com/v1beta` | `UPSTREAM_API_KEY` | the key (free tier) |
| Vertex AI | `https://aiplatform.googleapis.com/v1/projects/yardbird-ac215/locations/global/publishers/google` | none: Google's Application Default Credentials | the GCP project, so the course credit |

The request is the same either way; the URL picks the door. **Compose uses
Vertex by default.** On Vertex the gateway ignores any key and uses your
`gcloud auth application-default login` (outside Docker), the same login
mounted into the container (compose), or Workload Identity (GKE). Using Vertex
needs `roles/aiplatform.user` on the project. With no Google credentials a
Vertex URL falls back to stub mode, logging why, unless `REQUIRE_UPSTREAM` is
on.

```bash
curl -s localhost:8001/health      # {"mode": "stub"|"proxy", "chat_auth": ..., ...}
```

`mode` says which upstream is *configured*, not whether it will accept us. A
base URL with no API key reports `proxy` and then fails every call with a 403,
so check `chat_auth` too: `api_key`, `google_credentials` (Vertex) or `none`.
That distinction cost an hour of debugging once.

## Getting JSON back — for the extractor

Send `response_format` with your schema. The gateway simplifies it for the
model, then validates the reply against **your original schema** before
returning it.

```bash
curl -s localhost:8001/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{
    "messages": [{"role": "user", "content": "Extract the events on this page"}],
    "response_format": {
      "type": "json_schema",
      "json_schema": {
        "name": "EventList",
        "schema": {
          "type": "object",
          "properties": {"events": {"type": "array", "items": {"type": "object",
            "properties": {"title": {"type": "string"}},
            "required": ["title"]}}},
          "required": ["events"]
        }
      }
    }
  }'
```

In stub mode that returns a populated, schema-valid skeleton. In proxy mode it
returns the model's answer, guaranteed to validate against the schema you sent
or to fail with a 502.

Python, using the OpenAI SDK unchanged:

```python
from openai import OpenAI
client = OpenAI(base_url="http://llm-service:8001/v1", api_key="not-used-locally")
```

### Please do not add retries

**The gateway owns retries.** It retries once on malformed JSON and backs off
on rate limits. Stacked retries multiply rather than add, so one bad page
becomes a burst of billed calls.

- **502** — already retried, and it failed. Treat it as permanent for that
  input, log it, move on.
- **429** — you are over the gateway's own per-key limit. Slow down; this is
  not an upstream rate limit.
- `X-Yardbird-Retries` on every response tells you whether a retry happened,
  so you can track quality without guessing.

### What the simplifier drops

Gemini accepts a subset of JSON Schema, so constraints like `format: "uri"`
and `minLength` are stripped from the copy sent to the model. They are still
enforced, because validation runs against the schema you sent. Every drop is
logged — `docker compose logs llm-service` — so if a field is coming back
badly, look there first.

## Embeddings — for the backend

```bash
curl -s localhost:8001/v1/embeddings \
  -H 'Content-Type: application/json' \
  -d '{"input": ["first text", "second text"]}'
```

Always **768 dimensions**, unit norm, one vector per input. Asserted on every
response, not assumed: the gateway returns 502 rather than handing back a
vector of the wrong size.

Size your pgvector column `vector(768)`. It stays indexable with HNSW, which a
3072-dimension vector would not be.

One thing worth knowing: if the embedding model ever changed, a matching
dimension would **not** make existing vectors reusable. Same dimension does not
mean same vector space — Postgres would accept the new vectors without
complaint while similarity results quietly became meaningless. Any such change
means re-embedding everything, which is a large part of why the model is fixed.

In stub mode vectors are deterministic and differ per input, so similarity
ordering is exercisable before anyone has a key.

## Configuration

Everything is an environment variable; see `.env.example`.

| Variable | Default | Notes |
|---|---|---|
| `UPSTREAM_BASE_URL` / `UPSTREAM_API_KEY` | unset (compose: Vertex) | Unset ⇒ stub mode. A Vertex URL ignores the key |
| `GOOGLE_APPLICATION_CREDENTIALS` | unset | Points Vertex at a credentials file; compose sets it to the mounted gcloud login |
| `CHAT_UPSTREAM_*` / `EMBEDDING_UPSTREAM_*` | fall back to the above | Per-route override |
| `CHAT_MODEL` | `gemini-3.5-flash-lite` | Pinned, never a `-latest` alias |
| `EMBEDDING_MODEL` | `gemini-embedding-2` | |
| `EMBEDDING_DIM` | `768` | Team decision; do not change alone |
| `THINKING_LEVEL` | `minimal` | `MINIMAL\|LOW\|MEDIUM\|HIGH`. A budget of `0` is rejected by Gemini 3.x |
| `GATEWAY_API_KEY` | unset | Unset ⇒ no auth. **Must** be set before any public deployment |
| `RATE_LIMIT_PER_MIN` | `60` | Per caller, per process |
| `REQUIRE_UPSTREAM` | `false` | When true, `/health` returns 503 if no model is reachable. Set in the Kubernetes manifests |

## Running and testing

```bash
gcloud auth application-default login    # once per machine
docker compose up llm-service            # proxy mode, Vertex (stub mode without the login)

export UPSTREAM_BASE_URL=https://generativelanguage.googleapis.com/v1beta
export UPSTREAM_API_KEY=...              # never commit this
docker compose up llm-service            # proxy mode, AI Studio

cd llm-service
uv sync                      # .venv from pyproject.toml + uv.lock
uv run pytest tests/ -q       # no key, no network
```

Reliability numbers come from `eval/` — see [`eval/README.md`](eval/README.md).
Until that report exists, treat JSON reliability as a design claim rather than
a measured result.
