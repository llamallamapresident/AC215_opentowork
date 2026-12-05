# crawler/

**At a glance**

| | |
|---|---|
| **What it is** | Finds new event listings and proposes them as sources for a person to review |
| **Run it** | `uv run python main.py` · `docker compose --profile crawl run --rm crawler` · every two weeks in [`crawl.yml`](../.github/workflows/crawl.yml) |
| **Code** | `main.py`, `crawl.py` (the frontier), `classify.py` (is it a listing?), `fetch.py`, `seeds.json` |
| **Configuration** | [`.env.example`](.env.example): `MAX_PAGES`, `MAX_SECONDS`, `MIN_HOST_DELAY_S` and the files it reads and writes |
| **Tests** | `uv run pytest -q` (two saved pages and a fake site; no network) |
| **Container** | [`Dockerfile`](Dockerfile), compose profile `crawl` |

Finds web pages that list events and hands them to the extractor as targets. It runs every two weeks, and nothing it finds goes live without a person's review.

```
seeds.json ──▶ crawl (best-first) ──▶ classify each page ──▶ out/candidates.json ──▶ extractor --discover-from ──▶ extractor/pending/ ──▶ review ──▶ targets.json
               polite fetch,          dates + event words,      targets format          sniff platform, profile,      a PR every        a person
               event-like links       platform markup                                   trial run                     two weeks
```

The crawler *finds* pages. The extractor's [`discover.py`](../extractor/discover.py) *decides how to read them* (platform API, feed, Event markup or LLM) and writes a proposal with sample events. A person accepts or rejects it ([`extractor/pending/README.md`](../extractor/pending/README.md)).

## Running it

```bash
cd crawler && cp .env.example .env && uv sync
uv run python main.py                    # crawl from seeds.json -> out/candidates.json, out/report.json
uv run python main.py --max-pages 50     # a quick crawl
uv run pytest -q                         # saved pages and a fake site; no network
cd ../extractor && uv run python main.py --discover-from ../crawler/out/candidates.json   # -> pending/

docker compose --profile crawl run --rm crawler     # the crawl in Docker; output in crawler/out/
```

**Every two weeks:** [`.github/workflows/crawl.yml`](../.github/workflows/crawl.yml) runs on the 1st and 15th of each month at 11:00 UTC, and can also be started by hand (Actions → crawl → Run workflow). It crawls, runs `--discover-from` with llm-service in stub mode (CI has no secrets), and opens a PR named "Crawler proposals, <date>" with the new files in `extractor/pending/`. Merging that PR only stores the proposals. Accepting one is still a person copying its `target` into `targets.json`.

- Scheduled runs start only from the default branch, so the schedule takes effect once this is merged to `main`.
- Opening the PR needs *Allow GitHub Actions to create and approve pull requests* (Settings → Actions → General, which a repo admin can turn on). Without it that step fails, and the proposals are still in the run's `crawl-results` artifact.
- In stub mode no model checks the pages, and sites read through the LLM get no trial. Re-run `--discover <url>` locally with Vertex for a full check before accepting one of those.

## Output: targets

`out/` (gitignored):

| File | Contents |
|---|---|
| `candidates.json` | New listings as a JSON array in the [`contracts/target.schema.json`](../contracts/target.schema.json) format, the one `contracts/fixtures/targets.json` uses. Validated against the schema before it is written |
| `report.json` | Every page read, with depth, verdict and reason, plus the chosen pages' scores and why the crawl stopped. Read this to tune `seeds.json` |

```json
[
  {
    "source_id": "harvard_gsas",
    "url": "https://gsas.harvard.edu/calendar",
    "kind": "html",
    "geo_hint": null,
    "discovered_at": "2026-11-05T12:00:00Z",
    "name": "Calendar | Harvard Griffin GSAS"
  }
]
```

| Field | Meaning |
|---|---|
| `source_id` | From the host (`gsas.harvard.edu` → `harvard_gsas`), the same rule as `discover.py`. Never one already in targets.json |
| `url` | The listing page |
| `kind` | `html`; `image` and `email` are planned |
| `geo_hint` | `null`; the crawler does not know where events are held |
| `discovered_at` | When this crawl found the page |
| `name` | The page title, as a starting point for the reviewer |

The crawler leaves out the extractor hints (`parse`, `fetch`, `timezone`, `category`): `--discover-from` works them out and confirms them with a real request. The extractor also reads the file as is (`python main.py --targets crawler/out/candidates.json --dry-run`), with `parse: auto`.

## How it decides

**Where it goes** ([`crawl.py`](crawl.py)). It starts from the seeds in [`seeds.json`](seeds.json) (the university homepage, the schools, a few centers) and stays inside `allowed_domains` (`harvard.edu`, `hbs.edu`). The frontier is a priority queue, so the most event-like links are read first:

- A link scores up for `events`, `calendar`, `seminars`, `talks`... in its URL (+3) or text (+2), and down for `news`, `people`, `admissions`, `login`, `archive`... (−4). Only links scoring above 0 are followed.
- A neutral link to *another* allowed host near the seeds ("Graduate School of Design" on the schools page) is followed too, because that site's events page hangs off its own homepage.
- One event's own page (`/event/<slug>`) and one day of a calendar (`/2026/11/05`) are never followed.
- URLs lose their query and fragment, and `http` becomes `https`. Calendar widgets put months and filters in the query, which is how crawlers get stuck walking a calendar forever.

**What counts as a listing** ([`classify.py`](classify.py), plain code, no model). A page qualifies when it has at least `MIN_DATES` (4) distinct dates ("Nov 5", "5 November", `2026-11-05`, `11/05/2026`, `<time datetime>`) **and** `MIN_EVENT_WORDS` (5) event words (seminar, lecture, workshop, reception, screening...). Calendar platform markup (Localist, Trumba, Tribe, an `.ics` link, schema.org Event) with 2 dates also qualifies. Archives (`past`, `archive`) and single event pages never do.

- The score favours many dates and words, platform markup, and a URL that says `events`/`calendar` (+10). A homepage that merely features events scores −5, so a site's calendar beats its front page.
- Only the best-scoring page per host is proposed (`MAX_CANDIDATES_PER_HOST`).

Saved real pages keep this honest in the tests: the GSAS calendar is a listing (127 dates, 68 event words), but the HLS *academic* calendar is not (35 dates, 3 event words).

**Checked live on 2026-11-05**, with the default budget:

- 400 pages in 5 to 12 minutes, depending on the sites. 39 to 47 listings were found and 17 to 18 new candidates proposed.
- Genuine new sources it found:
  - GSAS calendar
  - Radcliffe events and exhibitions
  - Berkman Klein events
  - Data Science Initiative
  - GSD calendar and GSD LibCal
  - Ash Center
  - Joint Center for Housing Studies
  - Countway Library
  - Harvard Forest
  - I Tatti seminars
  - Fine Arts Library exhibitions
- `--discover-from` then wrote 18 proposals. Harvard Forest turned out to be a WordPress site with The Events Calendar API (`parse: tribe`), confirmed with a request, and 3 events were accepted in its trial. The others go through the LLM.
- Each noise case found in those runs is now rejected by a rule and a test:
  - a program page beating a center's `/events`
  - alumni and online-course hosts
  - an admin fee page
  - a degree page on a site that loads a Localist widget everywhere
- About a third of what remains is still borderline (a "visit Harvard" page, a regulations page). The review step is there for those.

**What it never proposes:**

- hosts already in `contracts/fixtures/targets.json`
- hosts with a proposal waiting in `extractor/pending/`
- the hosts under `ignore` in `seeds.json` (logins, sites that block bots, the Gazette's own pages)

Links to those hosts are not followed at all. To stop a rejected site from coming back, add it to `ignore` with a reason. `--discover-from` also drops a candidate whose detected feed is already a target (a department page embedding the Gazette's Trumba calendar).

**Politeness** ([`fetch.py`](fetch.py), same rules as the extractor): an honest User-Agent, robots.txt respected, `MIN_HOST_DELAY_S` (1 s) between requests to a host (more if robots.txt says so), no retries, HTML only. The budget caps a run: `MAX_PAGES` (400), `MAX_PAGES_PER_HOST` (12), `MAX_DEPTH` (3), `MAX_SECONDS` (1800).

## Not done yet

- **Only websites.** Mailing lists and social accounts (the Oct 22 notes for Simon and Russell) would be more seed types feeding the same `candidates.json`.
- **No search engine.** Seeds are a hand-written list. Search results ("Harvard <topic> events") would be another seed source.
- **Pages built in JavaScript** show no dates to a plain fetch, so they are missed. The extractor already supports `fetch: playwright` once such a page is known.
- **Kubernetes.** The schedule is a GitHub Actions workflow, not a CronJob, because proposals need to come back to git for review. A CronJob would need somewhere to put them.
