# llm-service evaluation

- Generated: 2026-10-12 11:15:33 EDT
- Gateway: `http://localhost:8001` (mode: proxy)
- Model: `gemini-3.5-flash-lite`
- Pages: 4

## Schema conformance

- Valid on first try: **4/4** (100%)
- Valid within one retry: **4/4** (100%)
- Failed after retry: 0/4

## Latency

- p50: 7.6s
- p95: 32.7s
- mean: 13.6s

## Tokens and cost

- Prompt: 318,940
- Completion: 22,278
- Estimated cost: **$0.151** for 4 pages ($0.0378/page) at $0.3/1M in, $2.5/1M out

## Per page

| Page | Status | Retries | Latency | Events |
|---|---|---|---|---|
| career_services.html | valid_first_try | 0 | 7.6s | 10 |
| hbs.html | valid_first_try | 0 | 7.1s | 5 |
| hks.html | valid_first_try | 0 | 6.9s | 10 |
| seas.html | valid_first_try | 0 | 32.7s | 25 |

## Field accuracy (labelled pages)

Each cell is hits/checked. A dash means the labels carry no value for
that field, so it was never checked -- which is not the same as the
model getting it wrong.

| Page | Labelled | Found | Matched | Title | Start | Venue | Address | Category |
|---|---|---|---|---|---|---|---|---|
| career_services.html | 10 | 10 | 10 | 10/10 | 10/10 | 9/9 | 2/2 | — |
| hbs.html | 5 | 5 | 5 | 5/5 | 5/5 | 3/3 | — | — |
| hks.html | 10 | 10 | 10 | 10/10 | 10/10 | — | — | — |
| seas.html | 25 | 25 | 25 | 25/25 | 25/25 | 21/21 | — | — |

No mismatches on any checked field.

