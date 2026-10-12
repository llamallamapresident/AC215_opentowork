# Evaluation

Measures how reliably the model returns JSON that validates against
`contracts/event.schema.json`. Until these numbers exist, "the gateway
reliably returns JSON" is a design claim, not a result — and it should not be
told to the team or put in the writeup.

## Setup

1. **Pick the pages with Franco.** He owns `targets.json`; pages he will not
   actually fetch would make these numbers meaningless.
2. Save 5–10 of them as `pages/<source_id>.html`:
   ```bash
   curl -sL "https://example.edu/events" -o eval/pages/career_center.html
   ```
3. **Label a few.** For each page, write `labels/<same-name>.json`: a JSON
   array of the events actually on that page, with at least `title` and
   `start_time`. If the page publishes schema.org `Event` JSON-LD, extract
   the labels from that instead of transcribing -- it is the publisher's own
   data and cannot be misread. Record where each label came from in
   `SOURCES.md`; not all provenance is equally strong evidence.

## Run

```bash
export UPSTREAM_BASE_URL=https://generativelanguage.googleapis.com/v1beta
export UPSTREAM_API_KEY=...        # your Gemini key
docker compose up -d llm-service

python eval/run_eval.py --gateway http://localhost:8001 --out eval/REPORT.md
```

Commit `REPORT.md`. It is the evidence behind the reliability claim.

## Reading the numbers

**Schema conformance measures format reliability, not extraction
correctness.** A model can return a flawlessly valid record containing a
hallucinated date, and it will score 100% here. That is still the right
headline number for this service — returning well-formed JSON is what the
gateway is responsible for — but it is not evidence that extraction works.

Field accuracy on the labelled subset is what answers that, which is why
labelling even three pages is worth the hour.

The report also records the raw model output under `raw/`, so a mismatch can
be attributed to the model or to the label without paying for another run.
