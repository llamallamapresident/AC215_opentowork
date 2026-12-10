# CI/CD with GitHub Actions

Every push and pull request is linted, tested and built; every merge to `main` is tested
again and then deployed to the GKE cluster, if and only if everything passed. All of it
is in [`.github/workflows/`](../../.github/workflows) and visible under the repository's
**Actions** tab, each run with its coverage, test counts and (for a deploy) what was
rolled out in its summary.

```mermaid
flowchart LR
  pr[pull request / push to a branch] --> tests
  merge[merge to main] --> dtests
  subgraph tests [on every push and pull request]
    t1[lint · contracts · k8s] --- t2[backend: unit + integration on Postgres, coverage ≥ 70%]
    t2 --- t3[frontend · llm-service coverage ≥ 70% · extractor · recommender · crawler · synthetic · pipelines]
    t3 --- t4[e2e: the whole stack, API + browser; every image built]
  end
  subgraph deploy [deploy.yml on main]
    dtests[the same tests] --> ch{ranking<br/>changed?}
    ch -- yes --> ml[ml-pipeline.yml:<br/>Vertex AI gate]
    ch -- no --> dep
    ml -- passed --> dep[build + push images<br/>apply manifests<br/>rollout + /health]
    ml -- failed --> stop([no deploy])
    dep -- unhealthy --> undo([rollout undone])
  end
```

## On every pull request

| Workflow | What it checks | Level |
|---|---|---|
| `lint.yml` | ruff over every Python service (pyflakes and pycodestyle errors, `ruff.toml`) | static |
| `contracts.yml` | Every fixture and the taxonomy against their JSON Schemas; `openapi.yaml` linted with Redocly | static |
| `k8s.yml` | The manifests and deploy scripts, without a cluster ([kubernetes.md § Checks](kubernetes.md#checks-without-a-cluster)); the load generator's tests | unit |
| `backend.yml` | Unit tests and **integration tests of the API**: every route through FastAPI's TestClient against a real Postgres with pgvector (a service container), migrations applied first; the model gateway, the mail server and Meta's API faked. Coverage of `backend/app`, **failing under 70%**; the run summary lists every module's coverage and every function no test runs | unit + integration |
| `frontend.yml` | ESLint, Vitest with coverage (formatters, filters, the deck's, Chat's and the pop-up's rules, components in jsdom, the mock backend against `openapi.yaml`), the production build | unit + build |
| `llm-service.yml` | The gateway in stub mode and in proxy mode against a faked upstream; coverage **failing under 70%** | unit + integration |
| `extractor.yml` | Every parser on saved pages and API responses; the whole pipeline against fake services | unit + integration |
| `recommender.yml` | The ranking math and the engagement model, including the retraining gate | unit |
| `crawler.yml`, `browser.yml` | Link scoring on saved pages and a fake site; the source browser against a fake gateway and web | unit |
| `synthetic.yml`, `pipelines.yml` | The simulation's seeded regression tests and a CI-sized run; the pipeline specs compile to the expected graphs (when those folders change) | unit + integration |
| `e2e.yml` | **System tests**: the stack started with docker compose (Postgres, backend, gateway in stub mode, the nginx-served website), then Playwright drives the **API over HTTP** (`api.spec.js`) and a real browser at desktop and phone sizes (sign-up, the quiz, Discover, Catalog, I'll go, Saved, Chat); a second job builds every service's image | system |

No workflow needs a secret: every external service is faked or stubbed, so a pull request
from anyone runs the same checks.

### Unit tests for every container

| Container (Dockerfile) | Workflow | Tests |
|---|---|---|
| `backend` (also the enricher, embedder, ranker, digest and reminders jobs) | `backend.yml` | 584, with the recommender package's own 74 in `recommender.yml` |
| `frontend` | `frontend.yml` | 578 (Vitest) |
| `llm-service` | `llm-service.yml` | 114 |
| `extractor` | `extractor.yml` | 150 |
| `crawler` | `crawler.yml` | 17 |
| `synthetic` (the Vertex pipeline's image) | `synthetic.yml` | 31, plus `pipelines.yml`'s 15 |

Plus the 14 system tests (`e2e.yml`), the 19 deployment checks (`k8s.yml`) and the
source browser's 30 (`browser.yml`, no container of its own).

## On every merge to main: deploy.yml

[`deploy.yml`](../../.github/workflows/deploy.yml) runs on every push to `main` (which is
every merged pull request) and on demand (**Actions → deploy → Run workflow**):

1. **The tests.** The same workflows as a pull request, called from `deploy.yml`
   (`uses: ./.github/workflows/backend.yml` and so on): lint, contracts, k8s, backend,
   frontend, llm-service, extractor, recommender, e2e. On `main` they run only here
   (`branches-ignore: [main]` on their own push trigger), so each runs once per merge and
   the deploy can wait for it.
2. **The ML gate, when the ranking changed.** A `changes` job diffs the push's commits;
   if any touched `recommender/`, `synthetic/` or `pipelines/`, `ml-pipeline.yml` runs the
   Vertex AI pipeline at that commit and fails unless its gate passed
   ([ml-workflow.md](ml-workflow.md#automated-and-gating-the-deploy)). Otherwise it is
   skipped. The **Run workflow** button has a *retrain* box to force it.
3. **The deploy**, only if every test job succeeded and the ML gate passed or was skipped:
   - Google Cloud credentials for this run, keyless (below);
   - if the cluster does not exist (it is torn down between demos), the run summary says
     so and the job stops, green: the tests still ran, and the next merge after
     `./k8s/deploy-gke.sh cluster` deploys;
   - `./k8s/deploy-gke.sh build`: the four images at linux/amd64, tagged with the commit
     (`abc1234`, never `latest`, so every rollout is a real change), the commit baked in
     so the backend logs which one it runs;
   - `./k8s/deploy-gke.sh apply`: the manifests pointed at those images, and the domain's
     settings re-applied;
   - `./k8s/deploy-gke.sh rollout`: waits for every Deployment's new pods, then for
     `/health` through the public address; a Deployment that never becomes ready is rolled
     back to its previous version, and everything is if `/health` never answers. The job
     then fails;
   - the summary: the address, the image tag, and the pods.

These are the same three commands a person runs from a laptop, so CI and a manual deploy
cannot drift apart. Deploys are serialized (`concurrency: deploy-main`): a second merge
waits for the first to finish rather than racing it.

**Recorded runs.** The merge of #46 on 2026-12-10 (run
[48629061007](https://github.com/llamallamapresident/AC215_opentowork/actions/runs/48629061007),
7 minutes): every test job green, the ML gate skipped (no ranking code changed), then build,
apply and rollout to the live cluster, ending `Deployed 6f178a4: https://yardbirdcampus.com`
after `/health` answered through the domain
([`deploy-run.png`](evidence/deploy-run.png), [`deploy-run.log`](evidence/deploy-run.log)).
The merge of #45 the day before ran the ML gate, the Vertex AI pipeline at that commit,
and passed it; that day there was no cluster, so the deploy job said so and stopped green
([`ml-pipeline-run.png`](evidence/ml-pipeline-run.png)).

### Keyless access to Google Cloud

There is no service account key anywhere, in GitHub or elsewhere. Each run asks GitHub
for a short-lived OIDC token that says which repository and branch it is running for;
Google's **Workload Identity Federation** exchanges it for credentials of the
`github-deploy` service account (`google-github-actions/auth`). The identity provider
accepts tokens only from `llamallamapresident/AC215_opentowork` **on `main`**, so a pull
request, a fork or another branch cannot deploy. The service account can do four things:
push images to the `yardbird` registry, deploy to GKE (`roles/container.developer`), start
Vertex AI pipeline runs as the pipelines service account, and use the pipelines bucket.

Set up once per project with `./k8s/deploy-gke.sh github-iam`; the provider's name and
the service account are written into the two workflows (neither is a secret).

### Protecting main

Deploy-on-merge means "deploy what was merged", so `main` should only receive changes
that passed. A repository admin can require it under **Settings → Branches → Branch
protection rule** for `main`: require a pull request, and require the status checks
`Backend tests`, `Frontend lint, tests and build`, `System tests (compose + Playwright)`,
`Python lint (ruff)`, `Manifests and deploy scripts`, `Gateway tests` and
`Validate fixtures and lint OpenAPI` to pass. Even without the rule, `deploy.yml` itself
never deploys a commit whose tests failed.

## Coverage

| Code | Coverage | Gate |
|---|---|---|
| Backend (the API and everything behind it, `backend/app`) | **95%** of lines (95.14%) | CI fails under 70% (`backend/pyproject.toml`) |
| llm-service (the gateway API) | **93%** | CI fails under 70% (`llm-service/pyproject.toml`) |
| Frontend (`frontend/src`) | 78% of statements | reported, not gated (the milestone does not require it) |

What the tests do not reach, module by module and function by function: [coverage.md](coverage.md).
Each `backend.yml` and `llm-service.yml` run lists the same in its summary
(`backend/dev/coverage_gaps.py`), and uploads the full HTML report as an artifact.

## Running the same checks locally

[`docs/testing.md`](../testing.md) has every suite and its command; in short:

```bash
uvx ruff@0.17.6 check .
cd backend && uv run pytest --cov            # needs the pgvector Postgres: docker compose up -d postgres
cd llm-service && uv run pytest --cov
cd frontend && npm run lint && npm run coverage
uv run --no-project --with pytest --with pyyaml pytest k8s/tests
cd e2e && npm run stack:up && npx playwright test && npm run stack:down
```
