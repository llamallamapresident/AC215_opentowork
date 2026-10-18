# k8s/

Kubernetes manifests for Yardbird. **Additive** — `docker compose up` is
unchanged and remains the way to develop. These exist so the app can run
somewhere other than a laptop, with the scraper on a schedule instead of
someone remembering to run it.

| File | What it creates |
|---|---|
| `00-namespace.yaml` | The `yardbird` namespace everything lives in |
| `01-secrets.example.yaml` | **Template only.** Documents the four secrets; never applied |
| `10-postgres.yaml` | StatefulSet + its own disk + internal Service |
| `20-llm-service.yaml` | The Gemini gateway. Internal only — no public route |
| `30-backend.yaml` | FastAPI, with migrations as an initContainer |
| `40-frontend.yaml` | nginx serving the built React app |
| `50-extractor.yaml` | CronJob at 07:00 UTC + a persistent cache |

Not here yet: an Ingress (port-forward locally instead), the crawler, and the
Phase 2 vLLM deployment — only needed if we ever self-host the chat model, see
`docs/decisions/0001-llm-serving.md`.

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
  --from-literal=GATEWAY_API_KEY="$(openssl rand -hex 32)" \
  --from-literal=UPSTREAM_API_KEY="$(grep '^UPSTREAM_API_KEY=' .env | cut -d= -f2-)"
```

Three are generated on the spot, so nobody — including you — ever sees them.
The Gemini key is read out of `.env` rather than retyped, so it stays out of
your shell history.

Check without revealing anything:

```bash
kubectl -n yardbird describe secret yardbird-secrets    # four keys, byte counts, no values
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
they would be silently ignored. One image per environment.

**There is a one-character fix available**, in `frontend/src/api.js`:

```js
const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000')
//                                                      ^^ change to ??
```

With `??`, an explicitly empty value would mean *same origin*, so the app
would call `/auth/login` instead of `http://host:8000/auth/login`. Then one
image works in every environment and CORS disappears entirely, because the
browser is no longer crossing origins. That is Austin's file, so it needs
asking rather than changing.

### Ingest has no authentication

`POST /api/v1/events/ingest` accepts anything. Harmless on a laptop; not
harmless once the backend has a public address, because anyone who finds it
can inject events. Needs deciding with Simon before this is exposed beyond
port-forwarding.

### One replica each

- **backend** — migrations run in an initContainer, so several pods would race
  to migrate the same database. More replicas means moving that to a Job.
- **llm-service** — the rate limit is counted per process, so N replicas means
  the real ceiling is N times the configured one.
- **postgres** — one database.
- **frontend** — genuinely stateless and could scale freely; kept at one only
  so the whole stack fits on a laptop.

## For GKE later

Mostly the same manifests. What changes:

- Images are pushed to Artifact Registry, and `imagePullPolicy` goes back to
  `Always`
- An Ingress replaces the port-forwards, and the frontend image is rebuilt
  with the real public address
- `storageClassName` on the volume claims, if the default is not wanted
- Budget: GKE's free tier covers one cluster's control plane, but nodes are
  roughly $13/month each. On a $50 credit, plan to deploy, demonstrate, and
  tear down rather than leave it running.
