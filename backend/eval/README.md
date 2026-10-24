# Classifier evaluation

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
