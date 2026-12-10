# Kubernetes: the deployment and how it scales

Yardbird runs on **GKE Autopilot** in `us-east1`, from the images in Artifact Registry
(`us-central1-docker.pkg.dev/yardbird-ac215/yardbird`), built by `deploy-gke.sh build`
on a laptop or by `deploy.yml` on every merge. Autopilot means there are no nodes to
manage: Google provisions machines for whatever pods are asked for, and bills by the
CPU and memory the pods request.

## What runs

```mermaid
flowchart LR
  user([Browser, email client, Meta]) -->|"https://your domain, static IP 136.82.51.33"| ing[Ingress<br/>Google load balancer<br/>managed certificate]
  ing -->|"/auth /feed /events /me /admin /health<br/>/tags /ask /signals /friends /users /email /whatsapp"| be[backend<br/>FastAPI, 1-4 pods<br/>autoscaled on CPU]
  ing -->|everything else| fe[frontend<br/>nginx, the React build]
  be --> pg[(postgres<br/>StatefulSet + disk)]
  be --> llm[llm-service<br/>Gemini gateway]
  llm -->|Workload Identity, no key| vx[Vertex AI<br/>Gemini]
  cron[CronJobs: extractor 07:00, enricher 07:30,<br/>embedder 07:45, ranker 07:55 UTC,<br/>digest 7:30 New York, reminders every 15 min] --> be
  cron --> pg
```

| Manifest | What it creates |
|---|---|
| `00-namespace.yaml` | The `yardbird` namespace |
| `10-postgres.yaml` | Postgres with pgvector: a StatefulSet with its own 2 GiB disk, an internal Service |
| `20-llm-service.yaml` | The Gemini gateway. Internal only; calls Vertex AI as its Kubernetes service account (Workload Identity), so no Google key exists in the cluster |
| `30-backend.yaml` | The API. Migrations run in an initContainer (under a lock, below), then uvicorn |
| `35-backend-autoscaler.yaml` | The backend's HorizontalPodAutoscaler: 1 to 4 pods, target 60% CPU |
| `40-frontend.yaml` | nginx serving the built React app (one image for any address: it calls the API on its own origin) |
| `50`–`59` | The CronJobs: the scraper, the classifier, the RAG index, the nightly ranking pass (which retrains the engagement model, [ml-workflow.md](ml-workflow.md)), the daily email and the WhatsApp reminders |
| `60-ingress.yaml` | One public address: the API's prefixes to the backend, the rest to the frontend; the ingest route deliberately not routed |
| `optional/domain.yaml` | The managed certificate and the http → https redirect for a domain (`deploy-gke.sh domain`) |
| `optional/tunnel.yaml` | A free Cloudflare quick tunnel, for an https address without a domain (superseded by the domain) |

Secrets (database password, JWT key, gateway key, the email and WhatsApp keys) are a
Kubernetes Secret made by command from the root `.env` ([`k8s/SECRETS.md`](../../k8s/SECRETS.md)),
never in git; the non-secret settings are the `yardbird-notify` ConfigMap (the app's
public URL and the email/WhatsApp settings) and [`k8s/deploy-settings.env`](../../k8s/deploy-settings.env)
(the static IP's name and the domain, in git so they outlive a teardown).

## Deploying

Once per project (both done for `yardbird-ac215`): `./k8s/deploy-gke.sh vertex-iam`
(llm-service may call Vertex AI) and `./k8s/deploy-gke.sh github-iam` (GitHub Actions may
deploy, [cicd.md](cicd.md#keyless-access-to-google-cloud)).

Each time the cluster is brought up:

```bash
./k8s/deploy-gke.sh cluster        # create the Autopilot cluster and fetch its credentials
kubectl apply -f k8s/00-namespace.yaml
# the Secret and the yardbird-notify ConfigMap, from the root .env: k8s/SECRETS.md
./k8s/deploy-gke.sh build          # four images, linux/amd64, tagged with the commit
./k8s/deploy-gke.sh apply          # the manifests, pointed at those images
./k8s/deploy-gke.sh rollout        # wait for the new pods, check /health; undo on failure
./k8s/deploy-gke.sh domain yardbird.example.com
```

After that, every merge to `main` runs `build`, `apply` and `rollout` from GitHub
Actions ([cicd.md](cicd.md)).

**`rollout`** is what makes a deploy safe to automate: it waits for each Deployment's
new pods to be ready, then for `/health` (which checks the database) to answer through
the public address. A Deployment whose pods never become ready is rolled back to its
previous version (`kubectl rollout undo`), and if `/health` never answers, all three
are; the command then exits 1, which fails the workflow. If the Ingress never gets a
public address at all (say the static IP named in `k8s/deploy-settings.env` was deleted),
it also exits 1, without rolling back, since the pods themselves are fine. The backend's rolling update
keeps every serving pod until its replacement is ready (`maxUnavailable: 0`), so a
deploy has no downtime even at one pod. The `/health` wait is ten minutes, because a
new load balancer (a first deploy) takes that long to pass its own checks. What an undo
cannot take back: the CronJobs keep the new image until the next deploy, and a
migration already applied stays (migrations only go forward, which is why each one is
additive).

### The domain

`./k8s/deploy-gke.sh domain <name>` replaces `http://<ip>` and the quick tunnel with a
domain of our own, served over HTTPS:

1. The Ingress takes the reserved global static IP `yardbird-ip` (136.82.51.33), kept
   between clusters, so the domain's DNS never changes. Before running it, give the name
   an **A record** pointing at that IP at the registrar.
2. A **Google-managed certificate** (`ManagedCertificate`) for the name: Google issues
   and renews it, with nothing to install. It is issued only once DNS answers with the
   IP, and takes 15 to 60 minutes; the command waits (up to 45 minutes) and can be run
   again if it stops waiting first. `www.<name>` gets a certificate of its own, so a
   domain without a www record leaves only that one waiting, never the domain's.
3. Once the certificate is Active: `http://` redirects to `https://` (a `FrontendConfig`,
   switched on only then, so the site never redirects to an https that does not work
   yet), the email links use the domain, and Meta's WhatsApp webhook moves to
   `https://<name>/whatsapp/webhook`.

The domain and the static IP's name are written to `k8s/deploy-settings.env`, which is
committed: it is in git so it outlives `destroy` (which deletes everything in the
cluster), and every `apply`, CI's included, re-asserts it on the Ingress, so a deploy
never loses the address or the certificate. Only the redirect, which needs that
cluster's certificate to be Active, is kept in the cluster (the `yardbird-deploy`
ConfigMap); after a teardown, `domain` is run once more when the new certificate is
Active.

**Live since 2026-12-10: https://yardbirdcampus.com.** The certificate (Google Trust
Services) went Active about 25 minutes after `domain` asked for it, and `http://` has
redirected to `https://` since. The first deploy to the fresh cluster found one bug: GKE's
controller takes the reserved address only when it *creates* the load balancer, and
`apply` had added the static-IP annotation a moment after creating the Ingress, so the
load balancer came up on an ephemeral IP. `apply` now writes the annotation into the
Ingress before creating it (`k8s/tests` checks it), and the Ingress was recreated once by
hand. A second check that day found `https://www.yardbirdcampus.com` failing: the www
record points at the same IP, but the certificate named only the bare domain. www now
has its own (`yardbird-cert-www`), added by the next deploy like the first. The same
check found that Autopilot had moved the database pod twice overnight (1:57 and 3:38 AM)
while removing underused nodes: each move kept the disk, so no data was lost, but the
site failed while Postgres restarted elsewhere. Its pod now carries
`cluster-autoscaler.kubernetes.io/safe-to-evict: "false"`, which Autopilot honours for
up to seven days at a time, at no extra cost (billing stays by the pod's requests).

## Scaling

### What scales, and why only that

| Service | Replicas | Why |
|---|---|---|
| **backend** | **1 to 4, autoscaled** | Where load lands: every feed request ranks the whole upcoming catalogue for that user in Python, so CPU follows traffic closely |
| frontend | 1 | nginx serving static files; one pod is far from busy |
| llm-service | 1 | Its rate limit is counted per pod; more pods would let more traffic reach Gemini than the limit allows |
| postgres | 1 | One database on one disk |

The autoscaler ([`k8s/35-backend-autoscaler.yaml`](../../k8s/35-backend-autoscaler.yaml))
adds pods when the backend's average CPU passes **60% of what the pods request**, up to
two at a time, to at most four; it removes one every 30 seconds once load has stayed
lower for a minute (the default five-minute wait is shortened so the scale-in is visible
in a demonstration, without letting a short lull flap). Autopilot provisions the
machines new pods need, typically within a minute or two.

The backend Deployment has no `replicas` field: the autoscaler (or `kubectl scale`) owns
the count, and because the field is absent, a later `kubectl apply` (every deploy) does
not reset a scaled-out backend to one pod.

### What made the backend safe to run as several pods

| Concern | How it is handled |
|---|---|
| Migrations racing | Every pod runs `alembic upgrade head` in its initContainer. `alembic/env.py` now takes a Postgres advisory lock (`pg_advisory_xact_lock`) inside the migration's transaction, before Alembic reads the current version, so the first pod migrates and the rest wait, then find the database at head and do nothing. Checked on 2026-12-08 by starting three migrations at once against an empty database: one applied all 25 revisions, two applied none, all three exited 0 |
| Sessions | None in the process: each request carries a JWT, and everything else is in Postgres |
| The WhatsApp bot | Messages for one student are handled one at a time with a per-user advisory lock, whichever pod Meta's request reaches |
| A deploy | `maxUnavailable: 0`, `maxSurge: 1`: a new pod must be ready before an old one goes |
| Counted per pod | `/ask`'s per-user rate limit and its concurrent model calls: N pods allow N times as much. llm-service's own limit still caps what reaches Gemini |
| Pod size | The migration container had no resource requests, so Autopilot gave it its defaults (half a CPU, 2 GiB) and sized every backend pod by it. It now requests 50m CPU and 128 MiB (`k8s/tests` checks every container has requests) |

### The demonstration

[`k8s/load/scale-demo.sh`](../../k8s/load/scale-demo.sh) runs both parts and records
every command with its output to `docs/milestone5/evidence/scaling-<time>.log`:

```bash
YARDBIRD_TOKEN=<token> ./k8s/load/scale-demo.sh
```

**Part 1, manual scaling.** The autoscaler is removed for this part, so only `kubectl`
changes the count:

```bash
kubectl -n yardbird delete hpa backend
kubectl -n yardbird scale deploy/backend --replicas=1
python3 k8s/load/loadtest.py --url https://<domain> --concurrency 24 --duration 60    # load on one pod
kubectl -n yardbird scale deploy/backend --replicas=3                                 # scale up
kubectl -n yardbird rollout status deploy/backend
python3 k8s/load/loadtest.py --url https://<domain> --concurrency 24 --duration 60    # the same load on three
kubectl -n yardbird scale deploy/backend --replicas=1                                 # scale down
kubectl -n yardbird get pods -l app=backend -o wide
```

**Part 2, autoscaling.** The autoscaler is put back, heavy load is applied until it adds
pods, then the load stops and it removes them:

```bash
kubectl apply -f k8s/35-backend-autoscaler.yaml
python3 k8s/load/loadtest.py --url https://<domain> --concurrency 24 --duration 240 &
kubectl -n yardbird get hpa backend -w            # TARGETS climbs past 60%, REPLICAS 1 -> 2 -> 4
kubectl -n yardbird top pods -l app=backend
# after the load ends: REPLICAS falls back to 1 within a few minutes
kubectl -n yardbird describe hpa backend          # the scaling events and the reason for each
```

**The load generator** ([`k8s/load/loadtest.py`](../../k8s/load/loadtest.py)) is a
standard-library Python script: worker threads loop GET requests on the ranked feed and
`/health` and report the requests per second, the median and 95th-percentile latency and
the errors every few seconds. It only ever reads, and never creates an account, because
it runs against the real deployment: it signs in as an existing user
(`YARDBIRD_TOKEN`, a token copied from the browser's localStorage `yardbird.token`, or
`YARDBIRD_EMAIL`/`YARDBIRD_PASSWORD`). Its tests (`k8s/tests/test_loadtest.py`) check it
sends only GETs, sends the token only to routes that need one, and signs in at most once.

**What to look for in the log.** Part 1: the same load at three pods serves more
requests per second at a lower p95 than at one, and the pod list goes 1 → 3 → 1.
Part 2: `kubectl get hpa` shows the CPU target crossed and the replica count rising,
then falling after the load ends; `describe hpa` lists each `SuccessfulRescale` event
with its reason ("cpu resource utilization (percentage of request) above target").

### The recorded runs

Both on 2026-12-10 against https://yardbirdcampus.com, 24 concurrent readers of the
ranked feed, `/tags` and `/health`, from a laptop. Logs, with every command and its output,
and GKE console screenshots: [evidence/](evidence/).

**Run 1 found a real fault** ([`scaling-20261209-2321.log`](evidence/scaling-20261209-2321.log)).
Scaling the backend from one pod to three raised throughput only from 10.5 to 12.1
requests a second, and under the autoscaler's heavy load (4 pods, CPU at 578% of the 60%
target, [`gke-autoscaler-4-pods.jpg`](evidence/gke-autoscaler-4-pods.jpg)) the site
returned 500s and 503s for 30 seconds: 420 failed requests. The load balancer's logs put
the 500s on the backend, and the backend's on Postgres ("Connection refused"); Postgres's
own log and events showed why. It requested 100m of CPU, so on a busy node it got a
tenth of a core, its `pg_isready` liveness probe missed Kubernetes' default 1-second
timeout six times in a row, and the kubelet restarted the database in the middle of the
load. The database, not the backend, had been the bottleneck all along, which is also why
three pods barely beat one. Fixed in [`k8s/10-postgres.yaml`](../../k8s/10-postgres.yaml):
a 500m CPU request (512 MiB, Autopilot's 1:1 ratio), an explicit 10-second liveness
timeout, and a readiness probe that tolerates 30 seconds of slow answers, since "not
ready" on the only database pod is itself an outage.

**Run 2, after the fix** ([`scaling-20261209-2334.log`](evidence/scaling-20261209-2334.log)):

| | Pods | Requests/s | Median | p95 | Failed requests |
|---|---|---|---|---|---|
| Part 1: load on one pod | 1 | 11.2 | 1,672 ms | 4,454 ms | 0 |
| Part 1: the same load after `kubectl scale --replicas=3` | 3 | **15.0** (+34%) | **954 ms** (−43%) | 4,920 ms | 0 |
| Part 2: the autoscaler under 4 minutes of load | 1 → 4 | 11.3 overall, 16 to 19 once all four served | 1,045 ms | 5,331 ms | 2 from the server, 37 from the client (below) |

The autoscaler's own record (`describe hpa`, end of the log):
`New size: 4; reason: cpu resource utilization (percentage of request) above target`
when the load began, then `New size: 3`, `2` and `1`, each "below target", within two
and a half minutes of the load stopping. The console showed the same:
[`gke-autoscaler-run2.png`](evidence/gke-autoscaler-run2.png) (HPA active, 4 of 4 pods,
min 1, max 4). Of part 2's 39 failed requests, the load balancer logged two, 502s at the
moment new pods joined; the other 37 came in a 20-second stall in which the load
balancer received almost no requests at all and logged no failures, so they never left
the laptop's network. Before either run, the autoscaler had already scaled by itself
during the first data pass (1 → 3 → 2, [`hpa-during-data-pass.log`](evidence/hpa-during-data-pass.log)).

## Checks without a cluster

`k8s/tests/` (run by `.github/workflows/k8s.yml` on every push and pull request, and
before every deploy) checks that every manifest parses and lives in the namespace, every
container requests CPU and memory, every image is one `deploy-gke.sh` points at Artifact
Registry, the autoscaler owns the backend's replica count, a deploy never removes the
last serving pod, the Ingress sends every API prefix in `contracts/openapi.yaml` to the
backend and never the ingest route, and the scripts parse.

## Tearing down

```bash
./k8s/deploy-gke.sh destroy
```

Deletes the namespace first (so the load balancer and the disks go cleanly; deleting only
the cluster can leave them behind, still billing), then the cluster. The static IP is
kept for the next deploy (about $7 a month unused); `gcloud compute addresses delete
yardbird-ip --global` releases it for good.
