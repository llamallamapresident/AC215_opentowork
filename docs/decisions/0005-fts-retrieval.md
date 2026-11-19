# 0005 — Postgres full-text search for `POST /ask`, measured against embeddings

- **Status:** Accepted; the review amendments at the end (2026-11-18) note how the assistant uses it
- **Date:** 2026-11-01
- **Owner:** Daniel
- **Affects:** `backend/` (`app/rag.py`, migration 0010, `eval/run_retrieval_eval.py`, `eval/retrieval_questions.json`, `eval/RETRIEVAL_REPORT.md`), `docker-compose.yml` (`RAG_RETRIEVAL`), `frontend/` (the Ask page's comment only)
- **Amends:** 0003's "Later" (a lexical signal next to the vector one) and "Not yet proven" (a labelled set scored as recall at six)

## Context

Our TA suggested switching `/ask`'s retrieval to Postgres full-text search (FTS).
It is simpler: no embedding call per question, no vectors to keep in step, and it
runs on the database we already have. 0003 had planned FTS as a second signal
next to the vectors, and had planned a labelled question set to measure retrieval
at all. This record does both and decides from the numbers.

## Decisions

| | Decision |
|---|---|
| FTS index | A generated `tsvector` column on `event_chunks` (migration 0010), English stemming, the chunk's first line (`Event: <title>`) weighted A; GIN index. Postgres maintains it from `content`, so it cannot drift from what was embedded |
| FTS query | The question's own lexemes **OR**'d, minus filler (`event`, `upcoming`, `harvard`...) and minus words in more than 30% of chunks (Postgres ranks without inverse document frequency). Ranked by `ts_rank` normalised by chunk length |
| Modes | `RAG_RETRIEVAL` = `vector` \| `fts` \| `hybrid` (reciprocal rank fusion, FTS weighted 0.5). Same chunks, same prompt, same answer step |
| **Default** | **`vector`**, because it measured best (below) |
| Fallback | `vector` and `hybrid` retrieve by FTS when the question cannot be embedded (429, 502, gateway down), so a failed embedding no longer fails the answer |
| One per title | Retrieval keeps one event per title, the soonest copy. The Gazette lists an exhibition once a day, and six copies of one exhibition were filling the six slots |
| Prompt | Version 2: recommends every event that fits and none that does not ("a student would be glad to be sent to it"), respects dates in the question, and never mentions "excerpts" |

## The comparison

`backend/eval/run_retrieval_eval.py` runs `rag.py`'s own retrieval and answer
functions over 33 labelled questions, against the 622 upcoming events scraped on
2026-11-01. The full report, per question, is `backend/eval/RETRIEVAL_REPORT.md`.

| Mode | recall@6 | hit@6 | MRR | retrieval time | cited precision | cited recall | declined, none questions |
|---|---|---|---|---|---|---|---|
| **vector** | **95%** | 100% | **0.98** | ~300 ms | 94% | 97% | 4 of 4 |
| fts | 68% | 79% | 0.70 | **~25 ms** | 97% | 98% | 4 of 4 |
| hybrid | 90% | 100% | 0.94 | ~320 ms | 93% | 99% | 4 of 4 |

By kind of question (recall@6):

| Kind | vector | fts | hybrid |
|---|---|---|---|
| name (a person, program, exact term) | 100% | 97% | 100% |
| paraphrase (the idea in other words) | 97% | **30%** | 95% |
| topic (several right answers) | 87% | 70% | 76% |
| date | 100% | 67% | 83% |

### Why not switch to FTS

FTS is as good as embeddings on names, and 12 times faster, but it only matches
words. "Talks about the danger of atomic weapons" finds none of the four nuclear
talks; "where can I go to worship?" finds none of the services; "I'm hoping to
become a doctor" finds neither pre-med event. Students ask in their own words,
so a third of real questions would come back empty or wrong. And because every
chunk carries the event's title, place and date, the embeddings already handle
names: they scored 100% there too.

The speed difference is the embedding call to Vertex (~300 ms), not the
database: both indexes answer in a few milliseconds. Next to the chat call that
follows (1–3 s), it is not what a student waits for.

### Why not hybrid

Hybrid was 0003's plan, and FTS does find two events vector missed (a choir
concert, a Tech & AI seminar). But fused with equal weight it lost to vector alone
(89% recall@6 against 94%), and weighting FTS at 0.5 or 0.25 still did not catch
up (90%, 91%): its noisier lists push good vector results out of the top six more
often than they rescue one. It stays available, at 0.5, for a corpus where exact
names matter more, for example course codes or speaker lists.

### What FTS is for, then

- **The fallback.** An embedding failure used to be a 502; now the answer comes
  from full-text search instead.
- **No-model retrieval** when one is wanted (`RAG_RETRIEVAL=fts`), for example to
  keep costs down or to work on the flow without the gateway.
- **The measurement itself:** the eval and its question set are what make the next
  change to retrieval or the prompt a measured one instead of a guess.

### The prompt

Version 1, retrieval unchanged, scored 98% cited precision but 90% cited recall:
it named three of six banking events. Its declines leaked the plumbing ("in the
provided event excerpts"). Version 2 asks for every event that fits; that alone
once recommended a fitness-tech startup visit for "is there a basketball game?",
so it also defines a fit as an event the student would be glad to be sent to.
Measured: cited recall 97%, precision 94%, every none question declined.

## Limits of the measurement

- **33 questions, one corpus, one run each.** Enough to see a 30-point gap on
  paraphrases, not to rank modes within a few points. The model's answers vary run
  to run.
- **The labels were written by Claude**, from reading the events, not from either
  method's output; two label gaps found while auditing the citations were added
  and are noted in the question file. A teammate should spot-check them.
- **Labels age.** Targets are matched by title, so they survive re-scrapes, and
  passed events are skipped and listed; the set wants refreshing each semester.

## Later

- Date filters parsed from the question ("this weekend") before ranking: date
  questions were the weakest kind for FTS and hybrid.
- The extractor's dedupe should merge the Gazette's daily copies of one exhibition
  (and cross-source copies like the two Entrepreneurship Conference rows) at the
  source; the per-title collapse here only hides them from `/ask`.
- BM25 ranking (ParadeDB's `pg_search`) if FTS is ever made the default; it is not
  in the `pgvector/pgvector` image.

## Review amendments (2026-11-18)

`POST /ask` is now the assistant (decision 0009). Its planner parses dates and times of
day from the question into the plan, so the first item under Later is done that way:
code filters by the window, and the question channel keeps only retrieval's hits among
the filtered events (`rag.retrieve_among`, run once over the user's feed, same modes,
`vector` still the default). Full-text search is
still the fallback when the text cannot be embedded. Since the assistant's second review
round a vector hit counts only as a real match (`assistant.real_matches`: z ≥ 3 over
every upcoming event, or z ≥ 1.5 with half the search's words in the event; 0003's review
amendments), while a full-text hit stands as found, since it shares the question's words
by construction. Measured in `backend/eval/README.md`; this record's comparison, over the
whole index, is unchanged.
