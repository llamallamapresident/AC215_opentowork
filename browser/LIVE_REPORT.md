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

## 5. The steering works

A controlled run, same day. The brief named **two** regions on purpose --
"university event calendars in California and Massachusetts" -- so that a
reviewer's decisions and the brief itself would pull in opposite directions.

Round 1 came back evenly split. Every Massachusetts candidate was accepted and
every California one rejected, which left:

```
region:massachusetts   +0.60   3 kept, 0 refused
kind:university        -0.11   3 kept, 4 refused
language:en            -0.11   3 kept, 4 refused
region:california      -0.67   0 kept, 4 refused
```

Only `region` passed the +/-0.25 threshold, so only `region` entered the next
prompt. `kind` and `language` were on every candidate, so they carried no
signal and correctly said nothing -- the facet model isolating the one thing
that actually varied.

Rounds 2 and 3 then ran with those two sentences appended, and the brief
unchanged:

| | Massachusetts | California | California share |
|---|---|---|---|
| Round 1, before any decisions | 3 | 4 | 57% |
| Rounds 2-3, after | 18 | 1 | **5%** |

One-tailed Fisher exact **p = 0.010** (n = 26). The reviewer's decisions
measurably changed what came back, **against a brief still asking for
California by name**.

Two honest qualifications. The effect is a prompt hint, not a filter: UCLA
still came through in round 2. And this measures one facet over one brief on
one day; it is evidence the mechanism works, not a characterisation of how
strongly it works in general.

## 6. The handoff to the crawler works

Run end to end on 2026-12-10: a browser round, a reviewer's accepts, the seed
export, then the crawler pointed at that file.

```
browser  --brief ...            7 accepted over 7 hosts
browser  --export-seeds S       allowed_domains + seeds, crawler/seeds.json's shape
crawler  SEEDS_FILE=S           30 pages in 27s, 10 listings, 4 candidates
```

The four candidates validate against `contracts/target.schema.json`, which is
what `extractor --discover-from` reads, so the chain is browser -> reviewer ->
crawler -> extractor proposals with no manual editing in between.

The crawler also improved on what the browser found: given
`umass.edu/events` it proposed `events.umass.edu/calendar`, the actual Localist
listing. That is the division of labour working -- the browser finds the
institution, the crawler finds the right page on it.

**One bug this found.** A grounded answer sometimes returns Google's own
wrapper URL (`vertexaisearch.cloud.google.com/grounding-api-redirect/...`),
which verification passed, since the redirect resolves to a live page. Had a
reviewer accepted it, `vertexaisearch.cloud.google.com` would have gone into
the crawler's `allowed_domains` and the crawler would have crawled Google's
redirector. Fixed generally rather than by blocklist: `verify.check` now
returns the URL the fetch landed on, and `verify_all` keeps that instead of
what the model said (`tests/test_verify.py::test_a_redirect_is_followed_and_its_landing_url_kept`).

## What is still unmeasured

- **Whether the candidates are good sources**, as opposed to live pages. That
  judgement is the crawler's and a reviewer's, not this component's.
- **How the steering behaves over many rounds** -- whether it narrows usefully
  or collapses onto one region and stops exploring. `EXPLORE_SHARE` exists to
  prevent that, and is itself untested at length.
