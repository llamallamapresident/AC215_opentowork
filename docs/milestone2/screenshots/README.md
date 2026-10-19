# Screenshots for the Milestone 2 submission

Drop the images here and link them from `../README.md` (the "Virtual environment"
and "Application" sections have the placeholders). The cluster is torn down
between demos (`k8s/deploy-gke.sh destroy`), so capture these while it is up:

| File | What to capture | How |
|---|---|---|
| `gke-pods.png` | `kubectl -n yardbird get pods` with every pod Running and the three CronJobs listed (`kubectl -n yardbird get cronjobs`) | after `./k8s/deploy-gke.sh apply` |
| `gke-console.png` | The GKE cluster page in the Google Cloud console (cluster `yardbird`, region us-east1, Autopilot) or the Compute Engine VM list | console.cloud.google.com |
| `compose-ps.png` | `docker compose ps -a` on a laptop after `docker compose up --build`: the five long-running services up, the three one-shots exited 0 | the text version is in `../evidence/docker-compose-ps.txt` |
| `app-discover.png`, `app-ask.png`, `app-panel.png` | Discover with filters, the Ask page with an answer and its events, the event panel | http://localhost:5173 (or the GKE address from `./k8s/deploy-gke.sh url`) |

Keep them under 1 MB each (PNG at window size is fine).
