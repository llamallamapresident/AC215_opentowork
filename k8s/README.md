# k8s/

**Empty on purpose. Kubernetes manifests go here after the MVP.**

One manifest (or one folder) per service, matching `docker-compose.yml`:

| Service | Resource type | Notes |
|---|---|---|
| `postgres` | StatefulSet + PersistentVolumeClaim + Service | Or a managed database; then only a Secret with `DATABASE_URL`. |
| `backend` | Deployment + Service + Ingress | Reads `DATABASE_URL`, `LLM_BASE_URL`, `JWT_SECRET` from a Secret. |
| `frontend` | Deployment + Service + Ingress | Build the static bundle and serve it; do not run the Vite dev server in the cluster. |
| `llm-service` | Deployment + Service | On EC2/EKS with a GPU node pool when it hosts a real model. Keep the same `/v1/*` routes. |
| `extractor` | CronJob | Runs on a schedule, posts to the backend's ingest endpoint. |
| `crawler` | CronJob | Same pattern as the extractor. |

Until then, run everything with `docker compose up` from the repo root.
