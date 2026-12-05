# 0001 — LLM serving: cloud, provider, models, and architecture

- **Status:** Accepted
- **Date:** 2026-10-12
- **Owner:** Daniel (infra, LLM, crawler)
- **Affects:** `llm-service/`, `extractor/` (Franco), embeddings and `/ask` (Simon)

## Context

Every LLM call in Yardbird goes through an OpenAI-compatible API at `LLM_BASE_URL`,
so that swapping models is a URL change and never a code change. Until now the
target of that URL was an open question, and `llm-service/` was a stub returning a
canned string and a fixed vector.

Three things had to be settled before the extractor could do real work: which cloud,
which model provider, and how we guarantee the model returns JSON that validates
against `contracts/event.schema.json`.

## Decisions

| | Decision |
|---|---|
| Cloud | **GCP.** Compute Engine for VMs, GKE for Kubernetes |
| Credits | **$50** AC215 course credit, expires 2027-09-02, no service restrictions |
| Provider (now) | **Gemini, via the native API** (`generativelanguage.googleapis.com`). Since 2026-11-01 through Vertex AI where the project pays, so the credits apply: see [0004](0004-vertex-ai.md) |
| Chat model | `gemini-3.5-flash-lite` |
| Embedding model | `gemini-embedding-2` at **768 dimensions** |
| Thinking | `thinking_level: minimal` |
| `llm-service` | Becomes a **gateway**: OpenAI-compatible downstream, Gemini upstream |
| Phase 2 | Self-host the **chat model only**, vLLM on a GCE L4. Embeddings stay on Gemini permanently |

### Why GCP, and not AWS

The course provides GCP credits. `CLAUDE.md` previously recorded "AWS EC2/EKS" as the
target for self-hosting; that is superseded here. AWS credits are held only as a
contingency.

The credit on this project's billing account is **$50**, not the $300 this plan was
first drafted against, which materially changes how self-hosting is scoped — see
Phase 2. It is valid until 2027-09-02 and carries no service restrictions, so GPUs are
permitted. Whether every team member receives the same $50 is not confirmed; it is
listed under open items because it decides how much the team collectively has.

Credits cannot be pooled: they belong to a billing account, and a project bills to one
account at a time. If this project's credit runs low, the fix is to relink it to a
teammate's billing account (`gcloud billing projects link`), which preserves the
project's resources and its GPU quota. Teammates should redeem their coupons and leave
them unspent so that fallback exists.

### Why not Bedrock

Bedrock's native API is not OpenAI-shaped, so adopting it would break the project's
rule that switching providers is a URL change. It would require a translation layer
regardless — and if we are writing one, it may as well point at a provider whose
usage draws on the course credits.

### Why Gemini's native API rather than its OpenAI-compatible layer

Google ships an OpenAI-compatible endpoint, which looked like the obvious fit. It is
not good enough for our purposes:

- Structured output goes through Pydantic/Zod rather than OpenAI's `json_schema`
- `dimensions` is undocumented on its embeddings route
- **Unlisted parameters are silently ignored**, not rejected
- It is labelled beta, and Google's own documentation recommends calling the native API directly

The silent-ignore behaviour is the disqualifying one. We would request 768-dimension
embeddings, have the parameter quietly dropped, and receive 3072 instead — see below
for why that breaks retrieval. A failure we cannot detect at the call site is worse
than one that throws.

The native API also supports more of JSON Schema (`anyOf`, `$ref`,
`additionalProperties`, `type: null`), which are exactly the constructs
`contracts/event.schema.json` uses. Targeting it makes the gateway's schema handling
simpler, not harder.

### Why `gemini-3.5-flash-lite`

Extraction is a bounded, mechanical task — HTML in, fields out. It is limited by
instruction-following and schema conformance, not reasoning depth, so the Pro tier
buys capability we would not use at roughly 10–20x the price.

It is also the highest-volume call in the project: every target page, every run, plus
every re-run while the extractor prompt is being tuned. Cost control matters more here
than anywhere else in the system.

- Explicitly optimised for document parsing and data extraction
- 1M input context, so the extractor can pass fairly raw page HTML rather than relying
  on boilerplate-stripping heuristics that silently discard content
- ~350 output tokens/sec, which keeps the development loop tight
- $0.30 / 1M input tokens, $2.50 / 1M output tokens

It is the newest lite-tier model available on our project (verified 2026-10-12).
If schema conformance proves insufficient under evaluation, the step up is
`gemini-3.6-flash`.

We pin the explicit version rather than the `gemini-flash-lite-latest` alias. The
alias auto-upgrades, which would silently invalidate our evaluation numbers.

### Why 768 dimensions, and why it is locked

Two independent reasons converge on 768:

1. **pgvector cannot index above ~2000 dimensions.** `gemini-embedding-2` returns 3072
   by default. Those vectors are storable but not indexable with HNSW or IVFFlat, which
   would degrade `/ask` similarity search to a sequential scan over the whole events
   table.
2. **Google recommends 768** as the quality sweet spot — near-peak retrieval quality at
   a quarter of the storage of the full 3072.

The model is Matryoshka-trained, so reduced dimensions are a supported, first-class
output rather than a lossy truncation.

**768 is a fixed contract.** The gateway asserts it on every embeddings response rather
than assuming it, so a provider change cannot silently alter it.

### Why embeddings stay on Gemini permanently

Changing the embedding model invalidates every stored vector and forces a full re-embed
of the corpus. It is a far stickier decision than the chat model, which can be swapped
freely.

An earlier draft of this plan proposed self-hosting `bge-base-en-v1.5` in Phase 2
because it is natively 768. That is withdrawn. It would trigger exactly the re-embed
this document warns about, and it is text-only — closing off the image inputs on the
roadmap, which `gemini-embedding-2` supports natively as a multimodal model.

**Phase 2 self-hosts the chat model only.** This is also simpler: one vLLM process
instead of two.

### Why `thinking_level: minimal` and not a zero budget

Thinking cannot be disabled on the Gemini 3.x generation. `gemini-3.5-flash-lite`
rejects `thinkingBudget: 0` with `400 INVALID_ARGUMENT`. The parameter is
`thinking_level`, accepting `MINIMAL | LOW | MEDIUM | HIGH`, and `MINIMAL` is
documented as the closest available to zero.

It is configurable via `THINKING_LEVEL`, so it can be raised if evaluation shows
extraction quality suffering.

## Architecture

`llm-service/` stops being a stub and becomes a gateway:

```
extractor ──▶ llm-service /v1 ──▶ Gemini native API
  (OpenAI shape,        (translates, enforces JSON,
   gateway key)          pins 768, owns retries)
```

It keeps the OpenAI-compatible routes everyone already codes against, while the
provider-specific details live in one place. Concretely it provides:

- **Stub mode** when no upstream is configured, so `docker compose up` works from a
  fresh clone with no API key, and CI needs no secret. Stub responses are synthesised
  from whatever JSON Schema the caller sends, so they carry no hardcoded knowledge of
  the event schema and cannot drift from it.
- **JSON enforcement**, validated against the *original* schema the caller sent rather
  than the simplified one sent upstream. Simplification necessarily drops constraints
  like `format` and `minLength`; validating against the simplified version would pass
  records that the backend's ingest then rejects, failing later and less legibly.
- **A pinned 768-dimension guarantee**, asserted rather than assumed.
- **Sole ownership of retries** (see below).
- **Key isolation.** The Gemini key lives server-side only. Nothing else in the repo
  ever holds it.

### Retries are the gateway's job, not the extractor's

The gateway retries once on malformed JSON and backs off on rate limits. The extractor
must **not** retry on top of this: stacked retries multiply rather than add, turning one
bad page into a burst of billed calls. A 502 from the gateway means the page has already
been retried and failed — treat it as permanent for that page and move on. The retry
count is returned in a response header.

## What this means for you

**Franco (extractor):** run `llm-service` locally alongside the rest of compose and make
ordinary OpenAI chat-completions calls with `response_format`. Daniel will issue you a
restricted Gemini key for your own `.env` — because Cloud Run is blocked there is no
shared hosted endpoint, so each of us holds a separate revocable key rather than one
being kept server-side.

You can start before you have that key: with no upstream configured the gateway returns
schema-valid records synthesised from whatever schema you send, so the whole extraction
loop can be built offline and switched to the real model at the end.

Please do not add retry logic — see above. Two things needed from you: agreement on
retry ownership, and the real URLs you intend to fetch, so the evaluation set reflects
pages that will actually be scraped. `targets.json` currently holds `example.edu`
placeholders, so there is nothing real to measure against yet.

**Simon (embeddings, `/ask`):** embedding vectors are **768 dimensions**, fixed. Size
the pgvector column accordingly; it stays indexable with HNSW. Note that if the
embedding model ever did change, a matching dimension would not make old vectors
reusable — same dimension does not mean same vector space, and Postgres would accept
the new vectors without complaint while similarity results quietly became meaningless.
Any such change means a full re-embed. This is a large part of why the model is fixed.

**Everyone:** `docker compose up --build` continues to work with no API key and no
GCP account. You only need credentials if you want to exercise the real model.

## Not yet proven

The gateway's JSON reliability is a design claim until it is measured. An evaluation
script will run real saved event pages through the live model and report schema pass
rate, retry counts, latency and cost, with a hand-labelled subset for field accuracy.

Two cautions for whoever reads those numbers:

- Schema conformance measures *format* reliability, not extraction correctness. A model
  can return a flawlessly valid record containing a hallucinated date.
- No reliability claim should be made to the team, or in the final writeup, before
  those numbers exist.

## Deployment: GCE, not Cloud Run

An earlier version of this plan deployed the gateway to Cloud Run, so that the Gemini
key could live server-side and teammates would hold only a gateway key.

**Harvard's Google Workspace organisation forbids it.** The org policy
`constraints/iam.allowedPolicyMemberDomains` (domain-restricted sharing) blocks IAM
bindings to `allUsers`, which is exactly what a public Cloud Run service requires. The
Console greys the option out. The policy is inherited from the organisation, so it
cannot be changed or even listed from inside the project.

> **Update 2026-11-09:** no longer in effect. The project's effective
> `iam.allowedPolicyMemberDomains` now resolves to allow all values, and no other
> organisation policy is set on it (`gcloud resource-manager org-policies describe
> iam.allowedPolicyMemberDomains --project yardbird-ac215 --effective`), so a public
> Cloud Run service should now be possible. The deployment stayed on GKE for its own
> reasons (one cluster for the database, the API, the gateway and the nightly jobs);
> what follows records why the decision was made in October.

Two consequences:

**Teammates run the gateway locally**, each with their own restricted Gemini API key,
rather than sharing one hosted endpoint. Key isolation was one of four things the
gateway provides; the other three — JSON enforcement, the pinned embedding dimension,
and retry ownership — are unaffected by where it runs. Individually issued keys are
restricted to the Generative Language API and separately revocable, which is an
acceptable trade for a four-person team.

**Self-hosting goes to Compute Engine.** Network access to a GCE VM is governed by VPC
firewall rules rather than IAM bindings, so the same policy does not apply. Verified
against the live project on 2026-10-12:

| Constraint | Result |
|---|---|
| Public Cloud Run (`allUsers`) | **Blocked** (no longer, as of 2026-11-09: see the update above) |
| `compute.vmExternalIpAccess` | Allowed |
| `compute.trustedImageProjects` | Allowed — Deep Learning VM images usable |
| `compute.requireShieldedVm` | Not enforced |
| `compute.requireOsLogin` | Not enforced |
| `iam.disableServiceAccountKeyCreation` | Not enforced |
| `NVIDIA_L4_GPUS` quota, us-central1 | Granted, limit 1 |
| `PREEMPTIBLE_NVIDIA_L4_GPUS` | Available |

Org policies set above the project cannot be listed from within it, so these were
established by testing each constraint individually. Future infrastructure work should
assume the same: test empirically rather than trying to enumerate.

## Phase 2 — self-hosting

Chat moves to vLLM on a GCE instance with an L4 GPU; embeddings stay on Gemini. vLLM
supports constrained decoding, so the JSON guarantee survives the move, and the gateway
absorbs the split by routing chat and embeddings to different upstreams.

One correction to an earlier claim in this plan: pointing chat at vLLM is **not** purely
a configuration change. `upstream.py` speaks Gemini's native API; vLLM speaks the
OpenAI-compatible one. The per-route configuration is the right groundwork, but a second
upstream adapter has to be written. That is tracked as its own change.

### Scoped as a bounded exercise, not as infrastructure

At $300 it would have been reasonable to run a self-hosted model as the team's working
LLM. At $50 it is not, and it would also block the extractor every time the VM is down.

A `g2-standard-4` (1x L4) is roughly $0.71/hour on demand and $0.22-0.28/hour on Spot,
so the credit is worth about 70 on-demand hours or 180-220 Spot hours. A persistent disk
bills even while the VM is stopped, so the VM and its disk get deleted between sessions
rather than merely stopped.

Phase 2 is therefore: provision, serve the model, point the gateway at it, run the same
evaluation used for Gemini, record the comparison, tear down. Roughly 5-10 GPU-hours,
about $2-3 on Spot, leaving the credit substantially intact.

Gemini remains the served model for day-to-day project work. Spot instances are used for
development and on-demand for any live demonstration, since Spot can be reclaimed with
about 30 seconds' notice.

`Qwen2.5-7B-Instruct` is preferred over `Llama-3.1-8B-Instruct`: it fits comfortably in
24GB at bf16 and is not gated behind a Hugging Face access request.

## Open items

- Whether the course's definition of "serve an LLM" requires self-hosting, which would
  promote Phase 2 from stretch to required
- Whether each team member receives $50, and if so the agreed order for relinking the
  project's billing account as each credit is exhausted

Resolved since this was first written: GPU quota is granted, the credit permits GPU
SKUs and expires 2027-09-02, and public Cloud Run was blocked by org policy in October
(no longer as of 2026-11-09; see *Deployment*).

## Superseded

This replaces the earlier "hosted API first, then self-hosted on AWS EC2/EKS (not
Bedrock)" note in `CLAUDE.md`. The direction is unchanged — hosted first, self-hosted
later, never a code change to switch — but the cloud is GCP and the scope of
self-hosting is now chat only.
