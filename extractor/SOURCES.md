# Event sources

Every site we have looked at as a source of Harvard events, and how to read it.
Each site was surveyed with plain HTTP requests on 2026-10-15. **Active** sources
are in [`contracts/fixtures/targets.json`](../contracts/fixtures/targets.json).
Everything else is a candidate, listed with the work it would take.

Method, in order of preference. Use the first one a site supports:

1. **A platform API** (`localist`, `trumba`, `tribe`). Exact data, every page of results, stable IDs, free. The `tribe` adapter is tested, but no active source uses it yet; see HSPH below.
2. **An iCalendar feed** (`ics`). Exact, but carries fewer fields.
3. **schema.org JSON-LD** in the page (`jsonld`). Exact, but covers only the first page of listings.
4. **The LLM** (`llm`). For server-rendered pages with no structured data. Costs credits; output is checked against the page.
5. **Playwright + LLM**. For pages that build their event list in JavaScript. Use it only when nothing above works.

## Active

| source_id | Site | Platform | parse | Endpoint the extractor calls | Default category | Volume (60–90 days) |
|---|---|---|---|---|---|---|
| `harvard_seas` | [SEAS events](https://events.seas.harvard.edu/) | Localist | `localist` | `/api/2/events?days=90&pp=100` | academic | ~50 |
| `harvard_hbs` | [HBS events](https://events.hbs.edu/) | Localist | `localist` | `/api/2/events?days=90&pp=100` | from event type | ~20 |
| `harvard_gazette` | [Harvard Gazette calendar](https://news.harvard.edu/gazette/harvard-events/events-calendar/) | Trumba (rendered in the browser) | `trumba` | `https://www.trumba.com/calendars/gazette.json?startdate=…&days=30` | from classification | ~490 in 30 days; ~77 sponsoring units |
| `harvard_library` | [Harvard Library](https://libcal.library.harvard.edu/calendar/main) | Springshare LibCal | `ics` | `ical_subscribe.php?src=p&cid=15049` | academic | ~140 in the feed |
| `harvard_ocs` | [Mignone Center for Career Success](https://careerservices.fas.harvard.edu/events/) | WordPress (uConnect) | `llm` | the listing page | career | 10 per page |
| `harvard_hks` | [Harvard Kennedy School](https://www.hks.harvard.edu/more/events) | Drupal | `llm` | the listing page | from keywords | ~10 per page |
| `harvard_ilab` | [Harvard Innovation Labs](https://innovationlabs.harvard.edu/events/upcoming) | Craft CMS | `llm` | the listing page | career | ~60 |
| `harvard_art_museums` | [Harvard Art Museums](https://harvardartmuseums.org/calendar) | no structured data (rendered in a browser) | `llm` | the listing page | social | 38 in trial |
| `harvard_radcliffe` | [Radcliffe Institute](https://www.radcliffe.harvard.edu/events-and-exhibitions) | no structured data | `llm` | the listing page | academic | 19 in trial |
| `harvard_bkc` | [Berkman Klein Center](https://cyber.harvard.edu/events) | no structured data | `llm` | the listing page | academic | 3 in trial |
| `harvard_hdsi` | [Harvard Data Science Initiative](https://datascience.harvard.edu/events/) | no structured data | `llm` | the listing page | academic | 3 in trial |
| `harvard_salata` | [The Salata Institute for Climate and Sustainability](https://salatainstitute.harvard.edu/events/) | no structured data | `llm` | the listing page | academic | 4 in trial |
| `harvard_countway` | [Countway Library: Countway Reads](https://countway.harvard.edu/events/countway-reads) | no structured data | `llm` | the listing page | academic | 4 in trial |
| `harvard_jchs` | [Harvard Joint Center for Housing Studies](https://www.jchs.harvard.edu/calendar) | no structured data | `llm` | the listing page | academic | 1 in trial |
| `harvard_forest` | [Harvard Forest](https://harvardforest.fas.harvard.edu/) | WordPress + The Events Calendar | `tribe` | `https://harvardforest.fas.harvard.edu/` | academic | 2 in trial |

Notes on the active sources:

- **The Gazette window is 30 days.** Its feed stops at 1000 records, and 90 days hit that limit.
- **The Gazette overlaps the others.** It aggregates many units, including some events that SEAS and HBS also publish. Events are not yet deduplicated across sources, so the same event can appear once per source. Doing that needs a cross-source key such as normalized title plus start time. That is for the backend or a later extractor pass.
- **The Gazette is also how we get the sites that block us.** HMNH, the Office for the Arts and others turn away non-browser clients (the Art Museums are read in a browser; Radcliffe answered plain HTTP again on 2026-11-18). They all publish to the Gazette feed.
- **LLM sources follow their listing's pages** (since 2026-10-15; `parsers/paging.py`). Before, only page 1 was read and most events were missing: a live run found 169 Career Services events on 17 pages (about 10 before) and 113 HKS events on 12 pages. OCS has no `rel="next"`, so its numbered `/page/N/` links are followed; HKS marks `rel="next"` (`?page=N`, zero-based). Innovation Labs is one page. Reading stops at a page whose events all start after the lookahead window, so listings that run into next year are not read to the end.
- **SEAS and HBS publish JSON-LD too.** The Localist API is used instead because it returns every page of results, not only the first, plus event types, registration and in-person or online. `parse: jsonld` on the same URL also works, and `auto` picks it.

## Candidates

| Suggested source_id | Site | Platform | Best method | Status |
|---|---|---|---|---|
| `harvard_hsph` | [Harvard Chan School](https://hsph.harvard.edu/events/) | WordPress + Tribe (on Pantheon) | `tribe` | The API works from curl, but the host returns 403 to Python HTTP clients whatever the User-Agent, probably by TLS fingerprint. Ask the site to allow us, or rely on the Gazette. We do not disguise the client. About 65 events |
| `harvard_kempner` | [Kempner Institute](https://kempnerinstitute.harvard.edu/events/) | WordPress + Tribe (on Pantheon) | `tribe` | Same 403 as HSPH. Includes many recurring office hours |
| `harvard_cmsa` | [CMSA](https://cmsa.fas.harvard.edu/events/) | WordPress + Tribe | `tribe` | Cloudflare returns 403 to non-browser user agents. Ask the site, or skip. We do not disguise the bot |
| `harvard_square` | [Harvard Square Business Association](https://harvardsquare.com/happenings/) | WordPress + Tribe | `tribe` | Same Cloudflare 403. About 650 listings, many of them recurring (church services); would need filtering |
| `harvard_iop` | [Institute of Politics](https://iop.harvard.edu/events) | Drupal | `llm` | Works. The listing shows few dates; detail pages are needed |
| `harvard_gsas` | [Griffin GSAS](https://gsas.harvard.edu/calendar) | Drupal | `llm` | Works, but the calendar is one 415 KB page (~143 events, ~70k tokens): the model call outlasts llm-service's 60 s upstream timeout (`UPSTREAM_TIMEOUT_SECONDS`) and passed only at 180 s. Proposal in `pending/` (2026-11-18 trial: 53 events after series collapse) |
| `harvard_hmsc` | [Museums of Science & Culture](https://hmsc.harvard.edu/events/) | WordPress | `llm` on detail pages / Gazette | The listing is rendered in the browser. Covered by the Gazette |
| `harvard_worldwide` | [Harvard Worldwide](https://worldwide.harvard.edu/events/) | WordPress | Playwright + `llm` | No dates in static HTML |
| `harvard_gsd` | [GSD Public Programs](https://www.gsd.harvard.edu/public-programs/) | WordPress | `llm` | Loads over plain HTTP since 2026-11-18, but the model reads both `/public-programs/` and `/calendar/` as navigation, not a listing (2 events in trial). Proposal in `pending/` |
| `harvard_hls` | [Harvard Law School](https://hls.harvard.edu/calendar/) | WordPress | `llm` | Works; REST API locked |
| `harvard_film_archive` | [Harvard Film Archive](https://harvardfilmarchive.org/calendar) | custom | `llm` | Works; about 50 screenings a month with clean `<time datetime>` markup. Good for social events |
| `harvard_art_theater` | [American Repertory Theater](https://americanrepertorytheater.org/shows-events/) | WordPress | `llm` | Few events |
| `harvard_gse` | [Graduate School of Education](https://www.gse.harvard.edu/ideas/events) | Drupal | Playwright + `llm` | No dates in static HTML |
| `harvard_student_orgs` | [Student organizations (CampusGroups)](https://harvard.campusgroups.com/events) | CampusGroups | n/a | Needs a HarvardKey login. The best social source, but it needs permission and an authentication plan |
| `mit_calendar` | [MIT calendar](https://calendar.mit.edu/) | Localist | `localist` | Works; about 390 events in 30 days. Ready to add if the app goes beyond Harvard |

**Blocked (403 from Akamai, Imperva or Cloudflare, even to browser user agents):** the Office for the Arts, Divinity School, HMNH, Weatherhead Center, Ed Portal, Dean of Students Office, Harvard Medical School and the Math department. Mahindra Humanities Center did not resolve. Most of these publish to the Gazette feed.

**Not surveyed:** Luma, Eventbrite and Meetup, for off-campus events in Boston. All three render in the browser, and Eventbrite's API needs a token.

## Adding a source

The quick way: `python main.py --discover <url>`. It does steps 1 to 3 and writes a proposal to [`pending/`](pending/) with sample events; review it as [`pending/README.md`](pending/README.md) says. By hand:

1. Find the platform. Look in the page source for `localist`, `trumba`, `wp-json/tribe`, `.ics`/`webcal:` links, or `application/ld+json`.
2. Add a target to `contracts/fixtures/targets.json` with the matching `parse` value and a short `label`, the name users see (at most 40 characters, like "Harvard SEAS"; `tests/test_targets_file.py` fails without one). For a new site with none of the above, use `parse: auto` (or `llm`). The schema is `contracts/target.schema.json`.
3. Try it without posting anything: `python main.py --only <source_id> --dry-run`. Then read `rejected.jsonl` in the run folder that the command prints.
4. Add a row here.
