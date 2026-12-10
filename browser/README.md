# browser — finding sources anywhere on the web

**At a glance**

| | |
|---|---|
| **What it is** | Finds event calendars anywhere on the web: Gemini with Google Search grounding proposes pages, every link is fetched before it is believed, a person accepts or rejects each one, and the next round asks for more of what was kept |
| **Run it** | `uv run python main.py --brief "Boston and Cambridge, MA"`, then `--pending`, `--accept <id>`, `--reject <id>`, `--export-seeds ../crawler/seeds.new.json` |
| **Code** | `main.py` (the CLI), `browse.py` (the grounded call), `verify.py` (fetch before believing), `tastes.py` (what was kept, scored), `buffer.py` (the review queue) |
| **Configuration** | [`.env.example`](.env.example): `LLM_BASE_URL`, `CHAT_MODEL`, `BROWSER_BUFFER_SIZE`, `BROWSER_EXPLORE_SHARE` (20%), `BROWSER_VERIFY` |
| **Tests** | `uv run pytest -q` (30 tests: a fake gateway and a fake web, no network); [`browser.yml`](../.github/workflows/browser.yml) in CI |
| **Container** | None: a CLI run by a person, since every proposal needs one to review it |

The crawler walks sites it is given and cannot leave them: `crawler/seeds.json`
lists the hosts, and `crawl.py` drops every link outside them. That makes it
very good at finding a new *page* at Harvard and structurally unable to find a
new *institution*. The browser is how that list grows.

One grounded model call searches the open web for pages that list upcoming
events, every answer is fetched before it is believed, and a person accepts or
rejects each one. Those decisions score what the candidates had in common, and
the next round asks for more of what was kept.

```
  --brief "Boston, MA"   ->  llm-service (web search)  ->  verify  ->  buffer
                                                                        |
                                            a person: --accept / --reject
                                                                        |
                                      scores on region / kind / language
                                                                        |
                                              the next round's prompt  <-+
```

## Running it

```bash
cd browser && cp .env.example .env && uv sync
uv run python main.py --brief "Boston and Cambridge, MA"   # fill the buffer
uv run python main.py --pending                            # what is waiting
uv run python main.py --accept 522292a31c
uv run python main.py --reject 78cc09fdad --reason "wrong coast"
uv run python main.py --tastes                             # what it learned
uv run python main.py --export-seeds ../crawler/seeds.new.json
```

A brief is a place or a theme — `"Boston, MA"`, `"public universities in
Catalonia"`, `"jazz venues in Chicago"`. Nothing in the code is about Harvard.

Needs `llm-service` in proxy mode, with Google credentials: grounding is a real
web search and there is no stub for it. Without credentials, use the fake:

```bash
python dev/fake_gateway.py            # a stand-in on :8042, invents candidates
LLM_BASE_URL=http://127.0.0.1:8042/v1 BROWSER_VERIFY=false \
    uv run python main.py --brief "Boston, MA"
```

## Testing

```bash
uv run pytest -q          # 30 tests: a fake gateway and a fake web, no network
```

## How it works

**The call** (`browse.py`). One request to `POST /v1/chat/completions` with
`tools: [{"type": "web_search"}]` and a JSON schema, so the model searches and
answers with records rather than prose. The hosts already in `targets.json`, in
`crawler/seeds.json`, in `extractor/pending/`, in `rejected.json` and in the
buffer go out as `exclude_domains`, so the search is spent on what we lack.
Grounding runs at temperature 1.0 (Vertex's guidance) and is never cached: a
round that replays last week's search is a wasted round.

**Verification** (`verify.py`). Every proposed URL is fetched once before it
reaches a person. A host that does not resolve, a 404, a PDF, a login wall —
dropped, with the reason kept. This is the whole defence against an invented
URL, and it is why the browser does not need the model to be right, only useful.
Whether a page really lists events is the crawler's question, and it answers it
properly on the pages it walks.

**The scores** (`tastes.py`). A rejected candidate leaves the buffer and is
never seen again, so scoring the candidate teaches nothing. What carries the
score is what candidates have in common: `region`, `kind`, `language`. A term's
score is `(accepts - rejects) / (accepts + rejects + 2)`, so one decision moves
it a little and ten move it a lot — a single reject never turns a whole region
off. This is `recommender/DESIGN.md`'s idea (score the tags, not the events)
applied to sources.

**The round** (`buffer.py`). A round tops the buffer back up to
`BROWSER_BUFFER_SIZE`, so accepting ten means looking for ten. Of each round,
`BROWSER_EXPLORE_SHARE` (20%) is asked for with no preferences, because a loop
that only asks for more of what was kept converges on one region and stops
discovering — the exploring batch is how Catalonia gets looked at before anyone
has ever kept a Catalan site. It still carries what the reviewer *refused*:
exploration aims at our ignorance, not at a no already given.

**The handoff.** `--export-seeds` writes the accepted sites in
`crawler/seeds.json`'s shape. Nothing is automatic: a person reads the file and
points the crawler at it. The browser proposes places to look; it never adds a
source.

## Known gaps

- **The listing test is the crawler's, and it is English-only**
  (`crawler/classify.py`: English month names and event words). The browser will
  happily propose a Japanese or Catalan calendar that the crawler then cannot
  judge. Scaling past English means that file, not this one.
- **No evaluation yet.** The loop is tested, not measured. The honest next step
  is `synthetic/`'s trick: script a reviewer who accepts by a known rule, run
  twenty rounds, and chart the acceptance rate.
- **`exclude_domains` is Vertex-only** and capped at 200 here. On AI Studio the
  gateway drops it, so known hosts come back and are filtered locally instead.
- **No admin page.** Review is the CLI, matching `extractor --pending/--accept`.
