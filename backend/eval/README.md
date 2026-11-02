# Evaluations

Two: the classifier (`run_eval.py`, below) and `/ask`'s retrieval (`run_retrieval_eval.py`, further down).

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

# Retrieval evaluation (POST /ask)

`run_retrieval_eval.py` compares `/ask`'s three retrieval modes (`vector`, `fts`,
`hybrid`) on the questions in `retrieval_questions.json`, through `app/rag.py`'s
own functions, against the live database and index. `RETRIEVAL_REPORT.md` is the
committed result; decision 0005 is what was decided from it.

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
