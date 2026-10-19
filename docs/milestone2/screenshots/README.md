# Screenshots

Captured 19 October 2026 from `docker compose up --build` on commit `6462e27`.

| Image | What it shows | Deliverable |
|---|---|---|
| `running-instances.png` | `docker compose ps -a` — the four long-running services `Up (healthy)`, and `extractor` and `enricher` as `Exited (0)` after completing | 1 — running instances |
| `docker-desktop.png` | The same containers in Docker Desktop, with engine and Kubernetes status | 1 — running instances |
| `pipeline-run.png` | The extractor's per-source report: found / ok / rejected / merged / new / updated for all seven sources, plus the run's token count | 2 — evidence it works end to end |
| `feed.png` | The feed with real scraped events: images, tags, categories, and the filter bar | 5 — working app skeleton |
| `rsvp.png` | My list after marking two events, showing saved state persisted per user | 5 — UI/backend interaction |

## Reading the pipeline run

```
source           method    status  found  ok   rejected  merged  new  updated
harvard_seas     localist  ok      42     37   0         5       0    37
harvard_hbs      localist  ok      14     4    0         10      0    4
harvard_library  ics       ok      127    43   42        42      0    43
harvard_ocs      llm       ok      158    135  0         23      127  8
harvard_hks      llm       ok      117    111  1         5       102  9
harvard_ilab     llm       ok      25     18   0         7       4    14
harvard_gazette  trumba    ok      559    134  0         425     24   110
```

**1,011 events** from seven sources in one run.

Three things worth noticing:

- **`method` differs per source.** Four sources publish structured data (Localist APIs, an ICS feed, Trumba), so they cost nothing and need no model. Only the three marked `llm` go through `llm-service` to Gemini.
- **`merged` is not `rejected`.** The Gazette republishes events that SEAS and HBS also list, so 425 of its 559 were merged into existing records rather than duplicated.
- **`rejected` means schema validation did its job.** 42 library entries failed `contracts/event.schema.json` and were dropped before reaching the database rather than stored and cleaned up later.

## Note on the extractor

`extractor` and `enricher` show `Exited (0)` because both are one-shot jobs, not
services. They run, finish, and stop. In Kubernetes the same images run as
CronJobs — `k8s/50-extractor.yaml` at 07:00 UTC and `k8s/55-enricher.yaml` at
07:30 — which is the difference between a scrape someone remembers to run and
one that is part of the deployment.

## Cloud deployment

The app was also deployed to GKE on 19 October (four pods, a public load
balancer, 719 events ingested by the CronJob). The cluster was destroyed the
same day to preserve course credit, so these screenshots are from the local
Compose stack. Deliverable 1 accepts either. `k8s/README.md` has the full
deployment procedure, and the images remain in Artifact Registry.
