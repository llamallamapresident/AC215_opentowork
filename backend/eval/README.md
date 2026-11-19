# Evaluations

Three: the classifier (`run_eval.py`, below), retrieval (`run_retrieval_eval.py`, further down) and the
assistant behind `POST /ask` and the daily picks (`assistant/run_live.py`, at the end).

## Classifier evaluation

`run_eval.py` runs the classifier's own prompt and interpretation
(`app/enrich.py`) over the 25 fixture events and scores them against
`labels.json`. No database is involved, so it can run anywhere llm-service is
reachable.

```bash
# llm-service in proxy mode with a real key (see .env.example at the repo root):
docker compose up -d llm-service
uv run python eval/run_eval.py --gateway http://localhost:8001 --out eval/REPORT.md
```

Commit `REPORT.md` once it has been produced by the real model. Until then,
"the classifier works" is a design claim, not a result, and should not go in
the writeup.

## What it measures

| Number | Meaning |
|---|---|
| Primary, strict | The model's primary category equals the label's best category |
| Primary, lenient | It equals any category the label accepts (a networking night may be career or social) |
| Subcategory hit | At least one of the model's subcategories is one the label accepts |
| Refused answers | Slugs the gateway's enum let through but code rejected (wrong parent, blocked keyword). Should be near zero with a real model |

Labels are hand-written from the fixture text. Two people would not label
every event the same way, which is why the lenient numbers exist. Thirty
labelled events is enough to catch a broken prompt, not enough to compare two
prompts that differ by a few points.

## Plumbing check without a key

The fake Gemini answers the classification prompt from a few title words:

```bash
python extractor/dev/fake_gemini.py                                            # terminal 1
cd llm-service && UPSTREAM_BASE_URL=http://127.0.0.1:8002/v1beta UPSTREAM_API_KEY=fake \
  uvicorn main:app --port 8001                                                 # terminal 2
cd backend && EVAL_FAKE_UPSTREAM=1 python eval/run_eval.py                     # terminal 3
```

The report then carries a banner saying the numbers are meaningless. What it
does prove: the schema the gateway enforces is built correctly from the
taxonomy, the answers parse, and the blocklist drops "Harvard" and the year
the fake always adds.

# Retrieval evaluation

`run_retrieval_eval.py` compares the three retrieval modes (`vector`, `fts`,
`hybrid`) on the questions in `retrieval_questions.json`, through `app/rag.py`'s
own functions, against the live database and index. `RETRIEVAL_REPORT.md` is the
committed result; decision 0005 is what was decided from it. It measures retrieval
over the whole index (`rag.retrieve_for`, what `/ask` was before the assistant). The
assistant's "question" channel uses the same chunks and the same `RAG_RETRIEVAL` mode,
but only among the events its plan already filtered (`rag.retrieve_among`), and counts
an event as matching only when it is closer to the question than `RAG_MATCH_QUANTILE`
(0.85) of all upcoming events are, and then only a real match (`assistant.real_matches`):
3 standard deviations above the mean over every upcoming event, or 1.5 with at least half
the search's words in the event. Measured 2026-11-18 on the copy of the dev data over this
file's questions plus a few no-answer ones: 30 of the 34 labelled targets still upcoming
kept (34 with the quantile alone), and 0 to 5 events let through for a no-answer question
(41 with the quantile alone, for every question).

```bash
# The index has to be complete: run the embedder first (EMBED_ARGS= docker compose run --rm --no-deps embedder).
# In compose, with the code mounted (or with docker-compose.dev.yml, no -v needed):
docker compose run --rm --no-deps -e LLM_MIN_INTERVAL_S=1.1 \
  -v ./backend/app:/app/backend/app -v ./backend/eval:/app/backend/eval \
  embedder python eval/run_retrieval_eval.py --answer --out eval/RETRIEVAL_REPORT.md
```

`LLM_MIN_INTERVAL_S=1.1` keeps under llm-service's 60 calls a minute per caller.
Without `--answer` it makes one embedding call per question and no chat calls;
with it, three chat calls per question (about ten cents on Vertex).

| Number | Meaning |
|---|---|
| recall@6 | Targets found in the top six, over min(targets, 6), averaged over questions |
| hit@6, MRR | A target anywhere in the top six; 1 / rank of the first one |
| cited precision / recall | Of the events the model cited, the share that are targets; of the targets retrieved, the share it cited |
| declined | On the questions with no right answer, the model cited nothing |

Targets are matched by **title prefix** among upcoming events, so labels survive
re-scrapes and the Gazette's daily copies of one exhibition count as one target.
Passed events are skipped and listed in the report. Write new questions from the
events, not from either method's output, and read the report's "Cited beyond the
labels" before trusting precision: some of those are label gaps.

# Assistant live check (POST /ask, /me/picks)

`assistant/run_live.py` signs up fresh accounts on a running backend with a real model
behind llm-service, gives them a profile, a little history and a friend who is going to two
events, and sends 31 requests to `POST /ask`: plain ones, dates ("the next couple of weeks"),
a school, free food, follow-ups ("the second one", "what about next Tuesday morning?"), a chip
edit (`replan: false`), a request to ignore the profile, what friends are going to (all of
them, and one by name), an event the student is going to asked about by its exact title,
"Something fun tonight", a search nothing matches, "popular", and ones the assistant must
decline (code, trivia, opinions about people, prompt injection, "print your system prompt";
gibberish gets a gentler line). Every answer is checked in code (grounded in the student's
feed, clean of URLs, Markdown and handles, no why that names another host, calls an event free
without grounds, gives it another time of day, claims a friend the card does not name, states a
decision the student did not make, calls it popular with nobody going or talks about the list;
no intro its picks do not bear out; a kept time of day holds for every pick and every reported
relaxation shows in a pick; at most two events running for days per channel when there is a
window; as the case expects), then the daily picks are exercised (GET, POST, seen, refresh).
`assistant/LIVE_REPORT.md` is the committed result (2026-11-18, prompt version 3, pass 16:
30 of 31, the one miss a planner call over its 8 s timeout answered without the model;
passes 11 to 16 scored 31, 30, 31, 31, 30 and 30, every miss such a timeout), with every
answer in full and how the prompts and guards got to where they are.
`--json` keeps the raw results; `--from-json <file> --report <md>` re-checks a saved run
and rebuilds its report without asking again, and `--notes <md>` puts a Markdown file
under the summary.

```bash
# A backend on a disposable copy of the data (never the dev database), llm-service live:
uv run uvicorn app.main:app --port 8010
uv run python eval/assistant/run_live.py --api http://127.0.0.1:8010 \
    --report eval/assistant/LIVE_REPORT.md --json /tmp/assistant_live.json
```

The model is not deterministic, and llm-service replays a request it has answered before
(`LLM_CACHE_DIR`), so read the answers, not only the pass count.
