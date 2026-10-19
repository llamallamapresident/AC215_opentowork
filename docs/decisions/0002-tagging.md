# 0002 — Event tagging: a fixed taxonomy for users, an open keyword set for the recommender

- **Status:** Proposed. The taxonomy lands first; the backend, classifier, and UI follow in separate PRs.
- **Date:** 2026-10-18
- **Owner:** Russell
- **Affects:** `contracts/` (everyone), `backend/` (Simon), `extractor/` (Franco, hints only), `frontend/` (Austin), `llm-service/` usage (Daniel)

## Context

Events carry one free-form `tags` array and a four-value `category`. The array mixes
three different things: labels copied from the source ("Gazette Classification"),
logistics flags the parsers derive (`free`, `virtual`, `registration-required`), and up
to five keywords the extractor's model invents per page. The category is guessed by a
keyword regex. None of it reaches the UI, nothing can be filtered on, and an admin
cannot correct any of it: the extractor overwrites the column on every run.

Two different consumers want two different things from tags:

- **Users** want to filter. That needs a small, stable, sensible vocabulary with labels,
  grouped so a filter bar makes sense.
- **The recommender** wants signal. That benefits from a rich, fine-grained vocabulary
  that can grow as new kinds of events appear, and it does not care about labels.

One vocabulary cannot be both. This record separates them.

## Decisions

| | Decision |
|---|---|
| Two families | **Topics**: fixed, user-facing, in `contracts/taxonomy.json`. **Keywords**: open, model-generated, deduplicated, internal |
| Where classification runs | **The backend, after ingest**, as an enrichment pass. Not the extractor |
| What the extractor sends | Unchanged. Its `category` and `tags` become **hints** the classifier reads |
| Taxonomy shape | Six categories plus a hidden `other` fallback; one to ten subcategories each; flat general tags in five display groups |
| Per-event rules | Exactly one primary category, at most one secondary, one to three subcategories under those, any number of general tags, three to eight keywords |
| Manual edits | Stored as **overrides** in their own table: automatic tags minus removes plus adds. Re-classification never undoes an admin |
| Stub mode | With `llm-service` in stub mode the pass applies **rules only** and makes no model call |
| Slugs | **Permanent.** Rename labels, never slugs. Retire by removing from the file; the backend keeps old rows and marks the tag inactive |

### Why the backend and not the extractor

The vocabulary store, the admin overrides, and the events all live in Postgres. The
classifier needs all three, and only the backend sees them. A backend pass also gives
one code path for every source: today the structured sources (Localist, Trumba, ICS,
JSON-LD) never touch the model, and adding a model call to each parser would be four
implementations of the same thing. Finally, classification writes to its own tables and
re-runs only when an event's text actually changed, so a nightly re-scrape cannot
clobber it and costs nothing when nothing moved.

The backend already plans to call the gateway for `/ask` and to embed events on ingest.
Classification is the same kind of step and shares the client.

### Why the taxonomy is a contract

The frontend renders it, the backend validates against it, the classifier's response
schema is built from it, and the fixtures should exercise it. That is the definition of
a shared agreement in this repo, so it lives in `contracts/` and changes by team
decision in the same PR as the consumers' updates. `validate_fixtures.py` checks it in
CI: schema, unique slugs, known groups, exactly one fallback category.

Descriptions are written as classification rules on purpose. The backend pastes them
into the prompt verbatim, so editing a description is how the team tunes what a tag
means to the model.

### Why six categories and not four

`social` as the home for museum exhibitions, volunteer days, and yoga makes a poor
filter. Arts & Culture, Wellness & Recreation, and Community & Civic are what the
Gazette's own classifications and the survey in `extractor/SOURCES.md` keep producing.
The extractor's four-value enum is left alone for now: its `category` is only a hint,
and widening it is an optional later change for the extractor owner.

### Why an event can have two categories

A networking night is both Career and Social. One primary category keeps the badge and
the fallback simple; one optional secondary lets the event appear under both filters.
Subcategories must belong to one of the two, which the backend checks in code because
JSON Schema cannot express it.

### How the open keyword set stays small

Cheapest layer first:

1. Slug normalization: lowercase, hyphenated, articles stripped, 40 characters at most.
2. An alias table and a blocklist (`event`, `harvard`, years, anything that duplicates a
   taxonomy slug).
3. The prompt lists the most-used existing keywords and asks the model to reuse them.
4. Later: embed new keywords with the 768-dimension model and merge any whose nearest
   neighbour is above a threshold chosen on a labelled sample. Needs pgvector; not in
   the first pass.
5. An admin merge endpoint for whatever is left.

Honest caveat: once event embeddings exist they will carry most of the similarity
signal. Keywords earn their keep for explanations ("because you liked events about
fintech"), cold start, and the period before embeddings land.

### Overrides, not edits

An admin's tag changes are stored as `(event_id, tag_slug, add | remove)` rows.
Effective tags are the automatic set minus the removes plus the adds. The classifier may
rewrite the automatic set whenever it likes; the admin's decisions sit on top. The same
pattern protects field edits (`events.admin_overrides`, decision 0001's successor PR).

## API shape (lands with the backend PR)

- `EventCard` gains optional `categories`, `subcategories`, `general_tags`, and
  `keywords`, all arrays of slugs. Its `category` keeps its name and becomes the
  classifier's primary category, falling back to the extractor's hint, with the enum
  widened to the taxonomy's categories.
- `GET /tags`: the active taxonomy with labels, groups, parents, and a count of upcoming
  events per tag, so a filter bar can hide empty tags.
- `GET /feed` gains repeatable `category`, `subcategory`, and `tag` parameters. Values of
  one parameter are OR; different parameters are AND.
- `PUT` and `DELETE /admin/events/{id}/tags` for overrides, `POST /admin/events/{id}/retag`
  to rerun the classifier for one event, and `GET /admin/keywords` with a merge action.

## Cost and the stub-mode rule

Roughly 800 events exist at first and about 30 new ones arrive a day. At ten events per
call on `gemini-3.5-flash-lite` this is well under a dollar a month. The expensive
mistake would be a wrong change check that re-tags everything nightly, so idempotency
is tested: a second pass over unchanged events makes zero model calls.

Stub mode returns the first enum value for every field, which would label every event
as a career fair. The pass checks the gateway's `/health` mode the way the extractor
does and stops after the rules when it reports `stub`.

## What is still open

- The embedding-based merge threshold needs a labelled sample before anyone picks a number.
- Whether the extractor's `category` enum should widen to the six categories.
- Keyword affinity in `/feed` ranking belongs to the recommender milestone, not here.
