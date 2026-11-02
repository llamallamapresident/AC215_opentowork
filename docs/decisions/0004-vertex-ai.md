# 0004 — Gemini on Vertex AI

- **Status:** Accepted
- **Date:** 2026-11-01
- **Owner:** Daniel (infra, LLM, crawler)
- **Affects:** `llm-service/`, `k8s/`, `docker-compose.vertex.yml`. Callers are unchanged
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
- **Auth.** A key, when set, always wins (AI Studio, or Vertex express mode).
  With no key, a Vertex URL authenticates with Google's Application Default
  Credentials, so a Vertex deployment holds no Google key at all.
- **Embeddings.** Vertex has no `batchEmbedContents`, and several parts in one
  `embedContent` are pooled into a single vector, so the gateway makes one call
  per input there. 768 dimensions are requested and enforced as before.
- **GKE uses Vertex** through Workload Identity: the `llm-service` Kubernetes
  service account holds `roles/aiplatform.user` (`./k8s/deploy-gke.sh
  vertex-iam`, once per project). `UPSTREAM_API_KEY` leaves the cluster's
  Secret.
- **Local development is unchanged.** Stub mode and AI Studio keys keep
  working. `docker-compose.vertex.yml` layers Vertex on for anyone with the
  role and a `gcloud auth application-default login`.

## Checked before deciding (2026-11-01)

- Chat with a response schema and `thinkingLevel` works on Vertex unchanged.
- **Stored vectors stay valid.** The same three texts embedded through Vertex
  and AI Studio gave cosine similarity 1.000000 for each, so no re-embed.
- The gateway in compose, with the mounted login, passes `/health` with
  `"chat_auth": "google_credentials"` and serves chat and embeddings.

## Consequences

- **Model calls cost credit.** A looping job now spends money instead of
  hitting a 429. Keep a budget alert on the billing account.
- The callers' pacing (`LLM_MIN_INTERVAL_S`) was sized for the free tier and
  can probably come down; measure against the Vertex quota page first.
- Embedding a batch on Vertex is N sequential calls, so the embedder's
  16-text batches take longer per request. The gateway's probes already
  tolerate a blocked event loop (see `k8s/20-llm-service.yaml`).
- Teammates need nothing new. Using Vertex themselves takes the role on the
  project, not a key.

## Not yet proven

- Workload Identity on the cluster: written, not yet run on GKE. If direct
  principal grants turn out not to work for Vertex, the fallback is a Google
  service account with the role, impersonated by the Kubernetes one.
