# k8s/

**At a glance**

| | |
|---|---|
| **What it is** | Kubernetes manifests: one per service, the backend's autoscaler, the CronJobs, one Ingress, the GKE deploy script, and the load generator for the scaling demonstration |
| **Run it** | `./k8s/deploy-gke.sh build && ./k8s/deploy-gke.sh apply && ./k8s/deploy-gke.sh rollout`, then `./k8s/deploy-gke.sh url`; every merge to `main` does the same from GitHub Actions (`.github/workflows/deploy.yml`) |
| **Code** | `NN-<service>.yaml` (applied in order), `deploy-gke.sh`, [`SECRETS.md`](SECRETS.md), `optional/` (`domain.yaml`, `tunnel.yaml`), `load/` (`loadtest.py`, `scale-demo.sh`) |
| **Configuration** | The `yardbird-secrets` Secret, made by command ([`SECRETS.md`](SECRETS.md)); the `yardbird-notify` ConfigMap; `deploy-settings.env` (the static IP and the domain, in git); nothing secret in git |
| **Tests** | `uv run --no-project --with pytest --with pyyaml pytest k8s/tests` (the manifests, the scripts, the load generator; no cluster), in CI as `k8s.yml`. Deployed and checked on GKE (Milestones 3 to 5); [`docs/milestone5/kubernetes.md`](../docs/milestone5/kubernetes.md) |
| **Container** | Runs the images the other folders build, from Artifact Registry |

Kubernetes manifests for Yardbird. **Additive** — `docker compose up` is
unchanged and remains the way to develop. These exist so the app can run
somewhere other than a laptop, with the scraper on a schedule instead of
someone remembering to run it.

| File | What it creates |
|---|---|
| `00-namespace.yaml` | The `yardbird` namespace everything lives in |
| `10-postgres.yaml` | StatefulSet + its own disk + internal Service |
| `20-llm-service.yaml` | The Gemini gateway. Internal only — no public route |
| `30-backend.yaml` | FastAPI, with migrations as an initContainer (under a Postgres advisory lock, so several pods never race) |
| `35-backend-autoscaler.yaml` | The backend's HorizontalPodAutoscaler: 1 to 4 pods at 60% CPU |
| `40-frontend.yaml` | nginx serving the built React app |
| `50-extractor.yaml` | CronJob at 07:00 UTC + a persistent cache |
| `55-enricher.yaml` | CronJob at 07:30 UTC: the classifier (backend image, `python -m app.enrich`) |
| `57-embedder.yaml` | CronJob at 07:45 UTC: the RAG index for `POST /ask` (backend image, `python -m app.rag`) |
| `58-ranker.yaml` | CronJob at 07:55 UTC: the nightly ranking pass (backend image, `python -m app.ranking --offline`), which retrains the engagement model when there is new data and deploys it only past its gate ([`docs/milestone5/ml-workflow.md`](../docs/milestone5/ml-workflow.md)) |
| `59-notify.yaml` | CronJobs for notifications: the daily email at 7:30 New York time, WhatsApp reminders every 15 minutes. Off until configured ([`docs/notifications-setup.md`](../docs/notifications-setup.md)) |
| `60-ingress.yaml` | One public address. Does nothing locally — see below |
| `deploy-gke.sh` | Create the cluster, build, push, apply, roll out (undone on failure), a domain with HTTPS, and tear down on GKE; the one-time IAM for Vertex AI and for GitHub Actions |
| `deploy-settings.env` | The static IP's name and the domain: not secret, and in git so they outlive the cluster; written by `domain`, read by every `apply` (CI's included) |
| `optional/domain.yaml` | Not applied by default: the Google-managed certificate and the http -> https redirect for a domain of our own, filled in and applied by `./k8s/deploy-gke.sh domain <name>` |
| `load/loadtest.py`, `load/scale-demo.sh` | The scaling demonstration: a read-only load generator (GETs only, never creates an account) and the script that runs manual and automatic scaling under it and records everything to `docs/milestone5/evidence/` |
| `tests/` | The checks above, without a cluster |
| `optional/tunnel.yaml` | Not applied by default: a free `https://` address for the app (a Cloudflare quick tunnel), which Meta's WhatsApp webhook needs, and a `tunnel` Service for its metrics, where the backend reads the address and follows it when the pod restarts with a new one (the email links and Meta's webhook). A liveness probe on `/ready` restarts it when Cloudflare drops it. `./k8s/deploy-gke.sh tunnel` starts it and registers the webhook |

Not here yet: the Phase 2 vLLM deployment — only needed if we
ever self-host the chat model, see `docs/decisions/0001-llm-serving.md`.

The crawler is not a CronJob here on purpose: its proposals must come back to git for
review, so it runs as a GitHub Actions schedule (`.github/workflows/crawl.yml`, see
`crawler/README.md`).

## Running it locally

A local cluster: Docker Desktop → Settings → Kubernetes → Enable (kubeadm),
or `minikube start`. Then:

```bash
docker compose down          # don't run both; two of everything won't fit
```

### 1. Namespace and secrets

```bash
kubectl apply -f k8s/00-namespace.yaml

kubectl -n yardbird create secret generic yardbird-secrets \
  --from-literal=POSTGRES_PASSWORD="$(openssl rand -hex 16)" \
  --from-literal=JWT_SECRET="$(openssl rand -hex 32)" \
  --from-literal=GATEWAY_API_KEY="$(openssl rand -hex 32)"
```

All three are generated on the spot, so nobody — including you — ever sees them.

There is no Gemini key: on GKE llm-service calls Vertex AI through Workload
Identity, after a one-time `./k8s/deploy-gke.sh vertex-iam`. A local cluster
has no Workload Identity, so its llm-service fails `/health` until you give it
an upstream it can use, e.g. an AI Studio key:
`kubectl -n yardbird set env deploy/llm-service UPSTREAM_BASE_URL=https://generativelanguage.googleapis.com/v1beta UPSTREAM_API_KEY=...`.

Check without revealing anything:

```bash
kubectl -n yardbird describe secret yardbird-secrets    # three keys, byte counts, no values
```

### 2. Build the images

```bash
docker build -t yardbird/llm-service:dev ./llm-service
docker build -t yardbird/backend:dev     -f backend/Dockerfile .
docker build -t yardbird/extractor:dev   -f extractor/Dockerfile .
docker build -t yardbird/frontend:dev    -f frontend/Dockerfile . \
  --build-arg VITE_API_BASE_URL=http://localhost:8000
```

That last build argument matters and is explained under *Known awkwardness*.

### 3. Apply

```bash
kubectl apply -f k8s/
kubectl -n yardbird get pods -w
```

Expect `postgres-0` ready first, then `llm-service`, then `backend` — it waits
for its migration initContainer, then for the database.

### 4. Reach it

There is no Ingress controller in a default local cluster, so forward ports:

```bash
kubectl -n yardbird port-forward svc/backend 8000:8000 &
kubectl -n yardbird port-forward svc/frontend 8080:80 &
```

Then open <http://localhost:8080>. The frontend calls `localhost:8000`, which
is why the image was built with that address.

### 5. Run the scraper without waiting for 07:00

```bash
kubectl -n yardbird create job --from=cronjob/extractor extractor-manual
kubectl -n yardbird logs -f job/extractor-manual
```

Then the classifier, which normally follows at 07:30 (rules only while
llm-service is in stub mode):

```bash
kubectl -n yardbird create job --from=cronjob/enricher enricher-manual
kubectl -n yardbird logs -f job/enricher-manual
```

And the embedder, which normally follows at 07:45 and writes nothing in stub mode:

```bash
kubectl -n yardbird create job --from=cronjob/embedder embedder-manual
kubectl -n yardbird logs -f job/embedder-manual
```

### Tearing down

```bash
kubectl delete namespace yardbird
```

Removes everything, **including the database and the extractor cache**. To
keep the data, delete the individual Deployments instead.

## Known awkwardness

### The frontend's backend address is fixed at build time

Vite reads `VITE_API_BASE_URL` when the bundle is compiled, so by the time the
image exists the address is already inside the JavaScript. No environment
variable on the pod can change it, which is why `40-frontend.yaml` sets none —
they would be silently ignored.

`frontend/src/api.js` uses `??` rather than `||`, so building with an
**empty** value means *same origin*: the app calls `/auth/login` rather than
`http://host:8000/auth/login`. Behind the Ingress, where one address serves
both, that means one image works anywhere and the browser never crosses
origins, so CORS does not arise. `deploy-gke.sh build` does exactly this.

Locally there is no Ingress, so the frontend and backend are on different
ports and the address has to be compiled in — which is why the local build
command passes `http://localhost:8000` and the GKE one passes nothing.

### Ingest is not routed publicly

`POST /api/v1/events/ingest` takes no credential — `contracts/openapi.yaml`
marks it `security: []` deliberately.

Rather than exposing it and then protecting it, **it is simply not routed**.
`60-ingress.yaml` lists the prefixes the browser actually uses
(`/auth`, `/feed`, `/events`, `/me`, `/admin`, `/health`, `/tags`, `/ask`, `/signals`, `/friends`, `/users`) and nothing else reaches the
backend. There is no rule to bypass and no credential to leak, because there
is no path.

This costs nothing, because ingest was never a public endpoint: it is a
service-to-service call between the extractor and the backend, both of which
run in this cluster and reach each other over `backend:8000` without going
near an Ingress.

**Adding a backend endpoint? Add it to `60-ingress.yaml` too.** That is the
price of listing paths rather than using a catch-all: a new route is
unreachable from the public address until it appears there, and the failure
is quiet. It works locally, works through `port-forward`, passes its tests —
then returns the frontend's `index.html` in the deployed app, because the `/`
rule catches anything unlisted. HTML that parses as "not JSON" sends people
looking at the wrong layer. Worth asking in review: *does this need an
Ingress path?* Query strings do not matter — `/feed?cursor=abc` is still
`/feed`. Since Milestone 5 a test asks it too: `k8s/tests/test_manifests.py`
fails when a prefix in `contracts/openapi.yaml` is not routed to the backend, or
when anything under `/api` is.

**The weakness, stated plainly:** this is security by routing. Add a catch-all
sending `/api` to the backend — easy to do while debugging something else —
and ingest is public again with nothing failing to warn you. If that is ever
unacceptable, the fix is a credential on the endpoint itself, which is a
coordinated change across `contracts/`, the backend and the extractor, and
worth doing deliberately rather than to unblock a deploy.

### Replicas

- **backend** — 1 to 4, by the autoscaler (`35-backend-autoscaler.yaml`); the
  Deployment has no `replicas` field, so `kubectl apply` never resets a scaled-out
  backend. Migrations run in each pod's initContainer and take a Postgres advisory
  lock (`backend/alembic/env.py`), so several pods starting together do not race: the
  first migrates, the rest find the database at head. `/ask`'s rate limit is counted per
  pod, so N pods allow N times as much.
- **llm-service** — one: the rate limit is counted per process, so N replicas would
  mean the real ceiling is N times the configured one.
- **postgres** — one database.
- **frontend** — one; genuinely stateless and could scale freely, but nginx serving
  static files is far from busy.

## Deploying to GKE

`deploy-gke.sh` does the repetitive parts. The one-time setup is yours.

### Once

```bash
gcloud config set project <your-project-id>
gcloud services enable container.googleapis.com artifactregistry.googleapis.com

gcloud artifacts repositories create yardbird \
  --repository-format=docker --location=us-central1

# Autopilot, roughly $1-1.50/day for our four pods. This is the line that
# spends the credit, so set a budget alert before running it.
gcloud container clusters create-auto yardbird --region us-east1
gcloud container clusters get-credentials yardbird --region us-east1

# kubectl needs this to authenticate to GKE. Homebrew installs it but does
# not put it on PATH, and the error it produces names the plugin without
# saying it is already on disk.
gcloud components install gke-gcloud-auth-plugin

# Let llm-service call Gemini on Vertex AI, billed to the project's credit:
# enables the API and grants roles/aiplatform.user to the llm-service
# Kubernetes service account (Workload Identity, no key). An IAM change.
./k8s/deploy-gke.sh vertex-iam

# Let GitHub Actions deploy (deploy.yml) and run the Vertex pipeline (ml-pipeline.yml)
# with no stored key: a Workload Identity Federation pool that trusts this repository's
# main branch only, and a github-deploy service account. An IAM change.
./k8s/deploy-gke.sh github-iam
```

`./k8s/deploy-gke.sh cluster` creates the Autopilot cluster (and only fetches
credentials if it exists), for each time it is brought back after a teardown.

The registry is in **us-central1** and the cluster is in **us-east1**. They do
not have to match, and here they do not: us-central1 refused the first cluster
with "Google Compute Engine does not have enough resources available", a
capacity shortage on Google's side, so the cluster moved and the images stayed
where they had already been pushed. Cross-region pulls work fine.

If a region refuses a cluster, try another one rather than waiting — and check
the output rather than the exit code, because that failure still exits 0.

`deploy-gke.sh` keeps the two regions in separate variables (`GCP_REGION` for
the registry, `GKE_REGION` for the cluster) so `destroy` looks where the
cluster actually is.

### Each deploy

```bash
./k8s/deploy-gke.sh build          # build for linux/amd64, push to Artifact Registry

kubectl apply -f k8s/00-namespace.yaml
# then create the secret -- see SECRETS.md

./k8s/deploy-gke.sh apply          # apply with registry paths and :<commit> tags
./k8s/deploy-gke.sh rollout        # wait for the new pods and /health; undo a failed rollout

./k8s/deploy-gke.sh url            # the public address, once the load balancer exists
./k8s/deploy-gke.sh domain <name>  # a domain with HTTPS: static IP, Google certificate, email links, Meta's webhook
./k8s/deploy-gke.sh tunnel         # or, without a domain: a free https:// address for WhatsApp (notifications-setup.md step 5)
```

After the first deploy, merging to `main` runs build, apply and rollout from GitHub
Actions (`.github/workflows/deploy.yml`, [`docs/milestone5/cicd.md`](../docs/milestone5/cicd.md)).

`domain` needs an A record for the name pointing at the static IP `yardbird-ip`
(`gcloud compute addresses describe yardbird-ip --global --format='value(address)'`).
It waits for the certificate (15-60 minutes once DNS answers) and can be run again if
it stops waiting first. The domain and the static IP's name are written to
`k8s/deploy-settings.env` (commit it): it is in git so it outlives `destroy`, and every
`apply`, CI's included, re-asserts it on the Ingress. Only the https redirect, which
needs that cluster's certificate, lives in the cluster (the `yardbird-deploy` ConfigMap):
after a teardown, run `domain` again once the new certificate is Active.

The load balancer takes a few minutes to get an address. Until then `url`
says so rather than printing nothing.

### Two things that will otherwise waste an afternoon

**Build for `linux/amd64`.** An Apple Silicon Mac builds arm64 by default and
GKE nodes are x86. The pods crash with `exec format error`, which gives no
hint that the architecture is the problem. The script passes `--platform`
for exactly this reason.

**Images are tagged with the git commit, not `latest`.** With `latest`,
Kubernetes can see an unchanged tag and decline to restart anything — so you
deploy a fix and watch nothing happen.

### Tearing it down

```bash
./k8s/deploy-gke.sh destroy
```

Asks for the cluster name before doing it, then deletes the namespace first (so the
load balancer and the disks go cleanly; deleting only the cluster can leave them behind,
still billing) and the cluster, and keeps the static IP for the next deploy. **The most
important command here**: nodes bill continuously whether or not anyone is using them, and on a
$50 credit a cluster left running over a weekend is a meaningful fraction of
the budget. Deploy, demonstrate, destroy.

Worth capturing while it is up — a screenshot of the public URL and
`kubectl -n yardbird get pods` — because the cluster will not exist later.
