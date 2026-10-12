# Evaluation pages

Byte-exact snapshots, fetched 2026-10-12. Saved rather than fetched live so the
measurement is reproducible and so the Gemini and vLLM runs see identical input.

| File | Source | Events | Ground truth |
|---|---|---|---|
| `career_services.html` | https://careerservices.fas.harvard.edu/events/ | 10 | Hand-labelled |
| `hks.html` | https://www.hks.harvard.edu/more/events | 10 | Hand-labelled |
| `seas.html` | https://events.seas.harvard.edu/ | 25 | schema.org JSON-LD |
| `hbs.html` | https://events.hbs.edu/ | 5 | schema.org JSON-LD |

50 events across 4 pages. All are page 1 of a paginated listing; later pages
are not included.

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
