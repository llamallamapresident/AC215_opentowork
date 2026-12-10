# The browser against a live model

What happened when the browser ran against Gemini on Vertex AI, rather than the
fake gateway the tests use. Everything below is from 2026-12-10, gateway in
proxy mode (`gemini-3.5-flash-lite`, Vertex, Application Default Credentials),
brief "Boston and Cambridge, MA".

Run it again with:

```
docker compose up -d llm-service          # or uv run uvicorn main:app --port 8001
cd browser && LLM_BASE_URL=http://localhost:8001/v1 uv run python main.py --brief "..."
```

## 1. Grounding fires, but only about two times in three

The component rests on one assumption: that asking the gateway for a web search
actually reaches Google Search, rather than the model answering from memory.
It does -- and not every time.

A question no training set can answer ("what is today's date?"):

| Request | Answer |
|---|---|
| no search tool | refuses: "I do not have access to real-time information" |
| search, no schema | "Thursday, December 10, 2026" -- correct |
| search + JSON schema, date only | correct, 2 of 2 |
| search + JSON schema, date and a headline | correct 2 of 3; the third said June 27 |

So the failure mode of cookbook #1274 (a response schema silently suppressing
grounding) is **not** fixed outright and **not** total: the search usually runs,
and sometimes the model answers from memory instead, with no outward sign. A
wrong answer looks exactly like a right one.

**This is why `verify.py` is not optional.** Every candidate is fetched before
it reaches the buffer, so a host the model invented is dropped rather than
reviewed. Treat the model's URLs as claims, never as facts.

## 2. Two rounds, measured

| Round | Asked | Proposed | Added | Already known | Unreachable |
|---|---|---|---|---|---|
| A | 8 | 8 | 5 | 0 | 3 |
| B | 24 | 24 | 11 | 9 | 4 |

**7 of 32 proposals (22%) failed verification** -- six 404s and one connection
error. The 404s share a shape: a real domain with a plausible, invented path
(`mos.org/explore/events`, `mfa.org/program-calendar`, `goboston.com/events`).
That is the signature of section 1 -- the model knows the institution and
guesses the URL.

What survived round A, none of it Harvard, none of it in `targets.json`:

```
harvardsquare.com/events/     Harvard Square Business Association
meetboston.com                Meet Boston
bostoneventguide.com          Boston Event Guide
cambridgecalendar.com         Cambridge Calendar
bpl.org                       Boston Public Library
```

## 3. `exclude_domains` is a hint, not a filter

Round B passed ~52 known hosts in `exclude_domains` and the model returned
**9 of them anyway**. Vertex accepts the field without error, and it clearly
does some work (round A, with a near-empty exclusion list, repeated nothing),
but it cannot be relied on. `buffer.fill` drops known hosts after the fact,
which is what actually keeps them out.

## 4. One bug the live run found

The same site arrived twice in round B, as `thebostoncalendar.com` and
`www.thebostoncalendar.com`. `verify.host` compared hostnames literally, so the
two counted as different sites -- a duplicate in the buffer, and an exclusion
list that misses whichever spelling it was not given. Fixed: `host()` now drops
a leading `www.` (`tests/test_verify.py::test_www_and_bare_are_one_host`).

## What is still unmeasured

- **Whether the steering works.** Rounds A and B had no accepts or rejects
  behind them, so neither carried a `prefer` or `avoid` sentence. Whether a
  reviewer's decisions measurably change what comes back needs several rounds
  with real decisions between them.
- **Whether the candidates are good sources**, as opposed to live pages. That
  judgement is the crawler's and a reviewer's, not this component's.
