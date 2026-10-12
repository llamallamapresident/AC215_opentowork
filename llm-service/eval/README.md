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

## Findings so far

`REPORT.md` is regenerated on every run, so interpretation lives here.

### Schema conformance is not the problem

4/4 pages valid on the first attempt, no retries, across 50 events. The
gateway's JSON guarantee holds against real pages. Franco can rely on a 200
meaning valid, schema-conforming JSON.

### The model gets timezone offsets wrong across a DST boundary

The one genuine extraction error found so far. For an HKS event running from
7 October to 4 November 2026, the model returned the end time as
`2026-11-04T18:00:00-04:00`. US daylight saving ends on 1 November 2026, so
4 November is EST and the correct offset is `-05:00`. It was an hour out.

It handled October dates correctly, so this is specifically a failure to
notice that an offset changes partway through a date range -- which is both
easy to miss in review and exactly the kind of error that matters for a feed
of upcoming events.

Worth mitigating in the extraction prompt: state the venue's timezone by name
rather than letting the model infer an offset, or ask for a local time plus an
IANA zone and convert afterwards. Re-run this evaluation after changing the
prompt to confirm it actually helped.

### Dates without times get expanded to end-of-day

HBS publishes one event with `endDate: "2026-10-12"` and no time. The model
returned `2026-10-12T23:59:59-04:00`. The schema does require a date-time, so
this is a defensible reading rather than a clear error -- but it is a value
the page never stated, and the scorer counts it as a mismatch. Decide as a
team whether invented end-of-day times are wanted before treating this as
either a pass or a failure.

### Two pages did not need the model at all

SEAS and HBS publish schema.org `Event` JSON-LD. Reading it is cheaper, faster
and exact. The extractor should prefer markup where it exists and fall back to
the model only where it does not.
