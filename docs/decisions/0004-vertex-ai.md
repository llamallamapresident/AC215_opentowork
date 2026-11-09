# 0004 — Gemini on Vertex AI

- **Status:** Accepted
- **Date:** 2026-11-01
- **Owner:** Daniel (infra, LLM, crawler)
- **Affects:** `llm-service/`, `k8s/`, `docker-compose.yml`. Callers are unchanged
- **Amends:** 0001's "Provider (now)": still Gemini, still its native API, now
  reached through Vertex AI wherever the project pays

## Context

Every model call went to Google AI Studio (`generativelanguage.googleapis.com`)
with a free-tier key: 15 requests a minute and 500 a day for
`gemini-3.5-flash-lite` (measured 2026-10-19). One day of extractor runs can
use the 500 up, and the enricher, embedder and `/ask` share them. Meanwhile
the AC215 credit ($50, "any service on this billing account", until
2027-09-02; $45.23 left on 2026-11-01) went unspent.

Vertex AI serves the same models, billed to the GCP project `yardbird-ac215`
and so to the credit, at paid-tier limits. Flash-Lite on Vertex's `global`
endpoint costs $0.30 per million input tokens and $2.50 per million output.

## Decision

- `llm-service` calls Vertex when its base URL is on
  `aiplatform.googleapis.com`. Choosing it is a URL change, as 0001 requires:
  `https://aiplatform.googleapis.com/v1/projects/yardbird-ac215/locations/global/publishers/google`.
  Everything below the URL is the same `generateContent` request.
- **Auth.** A Vertex URL always authenticates with Google's Application
  Default Credentials and ignores any key, so a Vertex deployment holds no
  Google key at all, and an AI Studio key left in someone's `.env` is never
  sent to Vertex (which would reject it). Other URLs use the key as before.
- **Embeddings.** Vertex has no `batchEmbedContents`, and several parts in one
  `embedContent` are pooled into a single vector, so the gateway makes one call
  per input there. 768 dimensions are requested and enforced as before.
- **GKE uses Vertex** through Workload Identity: the `llm-service` Kubernetes
  service account holds `roles/aiplatform.user` (`./k8s/deploy-gke.sh
  vertex-iam`, once per project). `UPSTREAM_API_KEY` leaves the cluster's
  Secret.
- **Compose defaults to Vertex too**, so everyone's model calls use the
  credit: `docker-compose.yml` points llm-service at Vertex and mounts the
  gcloud login (`gcloud auth application-default login`, once per machine).
  The whole team holds `roles/aiplatform.user` (granted 2026-11-01).
- **No login means stub mode, not a crash.** A Vertex URL without Google
  credentials falls back to stub mode with a warning, checked once at
  startup, so a fresh clone still comes up. With `REQUIRE_UPSTREAM` (the
  cluster) it fails `/health` instead.
- **AI Studio stays as an opt-out:** both `UPSTREAM_*` lines in the root
  `.env`, pointing at `generativelanguage.googleapis.com`, take precedence.

## Checked before deciding (2026-11-01)

- Chat with a response schema and `thinkingLevel` works on Vertex unchanged.
- **Stored vectors stay valid.** The same three texts embedded through Vertex
  and AI Studio gave cosine similarity 1.000000 for each, so no re-embed.
- The gateway in compose, with the mounted login, passes `/health` with
  `"chat_auth": "google_credentials"` and serves chat and embeddings. With an
  empty gcloud folder it comes up in stub mode and logs why.

## Consequences

- **Model calls cost credit.** A looping job now spends money instead of
  hitting a 429. Keep a budget alert on the billing account.
- The callers' pacing (`LLM_MIN_INTERVAL_S`) was sized for the free tier and
  can probably come down; measure against the Vertex quota page first.
- Embedding a batch on Vertex is N sequential calls, so the embedder's
  16-text batches take longer per request. The gateway's probes already
  tolerate a blocked event loop (see `k8s/20-llm-service.yaml`).
- Teammates need one `gcloud auth application-default login`, and to remove
  any AI Studio `UPSTREAM_*` lines from their root `.env`, which would
  otherwise keep them on the free tier. No key.
- Everyone's local runs spend the shared credit, with no per-person cap.

## Amended 2026-11-05: local runs pay once

- **No pacing on Vertex.** 28 unpaced calls, 8 of them at once, drew no 429,
  so compose's default `LLM_MIN_INTERVAL_S` is 0 for the extractor too (it was
  4). The AI Studio opt-out sets `LLM_MIN_INTERVAL_S=4` beside its two lines.
- **Embeddings in parallel on Vertex**: `EMBED_CONCURRENCY` (8) of the
  one-text calls run at once, results in input order.
- **Model answers are cached on the host**, in `.cache/` (gitignored), so
  neither a re-run nor `docker compose down -v` pays twice for the same
  answer: the gateway replays any request it already answered
  (`LLM_CACHE_DIR`, llm-service/cache.py), the enricher keeps each event's
  classification by content hash and model (`ENRICH_CACHE_DIR`), and the
  extractor's existing page cache moved from a Docker volume to
  `.cache/extractor`. The cluster sets none of this and always asks the model.
- **The gateway's rate limit counts only requests that reach the model.** A
  burst of cache hits used to trip it (60 a minute, every local job one
  caller); compose's limit is now 120, the cluster's stays 60.

## Not yet proven

- Workload Identity on the cluster: written, not yet run on GKE. If direct
  principal grants turn out not to work for Vertex, the fallback is a Google
  service account with the role, impersonated by the Kubernetes one.
  **Proven 2026-11-08** (Milestone 3): on GKE, `POST /ask` answered through
  Vertex AI with no key in the cluster
  (`docs/milestone3/screenshots/deployed-curl.png`). The direct principal grant
  from `deploy-gke.sh vertex-iam` worked, so the fallback was not needed.
