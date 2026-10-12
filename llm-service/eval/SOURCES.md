# Evaluation pages

Byte-exact snapshots, fetched 2026-10-12. Saved rather than fetched live so the
measurement is reproducible and so the Gemini and vLLM runs see identical input.

| File | Source | Events | Label provenance |
|---|---|---|---|
| `career_services.html` | https://careerservices.fas.harvard.edu/events/ | 10 | Transcribed from page text, human-verified 2026-10-12 |
| `hks.html` | https://www.hks.harvard.edu/more/events | 10 | Transcribed from page text, human-verified 2026-10-12 |
| `seas.html` | https://events.seas.harvard.edu/ | 25 | Publisher's own schema.org JSON-LD |
| `hbs.html` | https://events.hbs.edu/ | 5 | Publisher's own schema.org JSON-LD |

50 events across 4 pages. All are page 1 of a paginated listing; later pages
are not included.

## Where the labels came from, precisely

This matters for how much the accuracy numbers are worth.

**30 of the 50** (SEAS, HBS) were extracted by script from the pages' own
schema.org `Event` markup. No model was involved and no transcription step
could have introduced an error. These are as close to objective ground truth
as this exercise gets.

**20 of the 50** (Career Services, HKS) were transcribed by an assistant
(Claude) reading the pages' stripped text and writing the records out. This is
**not** the model under test — a different model, reading the raw text rather
than running through the gateway — so the measurement is not circular. But it
is still machine-produced ground truth: a misread time becomes "truth", and the
model under test would then be marked wrong for being right.

Those 20 were **checked by hand against the saved pages on 2026-10-12** and
found correct, which is what makes the accuracy figures quotable. The check was
worth doing: two earlier scoring discrepancies both turned out to be errors in
these labels rather than in the model.

If these labels are ever regenerated or extended, repeat the check before
citing the numbers again.

## Read the two groups separately

**Career Services and HKS carry the real signal.** Neither publishes structured
data, so the model has to read the rendered page the way a person would. These
are the honest test of extraction.

**SEAS and HBS embed schema.org `Event` JSON-LD** with titles, dates and
locations already machine-readable. A model that scores well on them may simply
be parsing that markup rather than reading the page. Their labels come from that
same markup, so treat high accuracy there as a weaker result than the same
number on the two unstructured pages. They are included because they are
representative of what the extractor will actually meet.

That finding has a consequence for the extractor itself: pages carrying JSON-LD
do not need an LLM at all. Reading the markup directly would be cheaper, faster
and exact. The LLM path is for pages that lack it.

## One page deliberately excluded

`news.harvard.edu/harvard-events/events-calendar/` is **JavaScript-rendered**.
119KB of HTML yields about 1,500 characters of visible text and no dates at all
-- the events are fetched client-side. Plain HTTP fetching returns an empty
shell, and a model asked to extract from it would appear to fail at content that
was never there.

This matters more for the extractor than for this evaluation: any target like
this needs a headless browser (Playwright or similar) rather than `httpx`. Worth
settling before the fetch layer is written.

## Refreshing

```bash
curl -sL -A "Mozilla/5.0" "<url>" -o llm-service/eval/pages/<source_id>.html
```

Pages change, so refreshing invalidates the existing labels and any committed
report. Prefer adding new pages over replacing these.
