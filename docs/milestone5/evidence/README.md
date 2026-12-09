# Evidence from the running deployment

Logs and screenshots captured from the cluster, quoted by the Milestone 5 documents.

| File | What it shows | Made by |
|---|---|---|
| `scaling-<time>.log` | The scaling demonstration: the backend under load at one pod, scaled to three with `kubectl scale` and back, then the autoscaler adding pods under load and removing them after; every command with its output and the load generator's throughput and latency | `YARDBIRD_TOKEN=... ./k8s/load/scale-demo.sh` |
| `deploy-run.png` | A `deploy` run on a merge to `main`: the tests, the deploy job, the rolled-out image in its summary | a screenshot of the run under **Actions → deploy** |
| `ml-pipeline-run.png` | A Vertex AI pipeline run and its gate in the run summary | a screenshot of **Actions → ml-pipeline**, and of the run graph in the Vertex AI console |
| `models.txt` | The engagement model registry after a nightly pass (`python -m app.ranking --models`) | `kubectl -n yardbird exec deploy/backend -- python -m app.ranking --models > docs/milestone5/evidence/models.txt` |

The cluster exists only around demos, so these are captured while it is up (see
[the checklist](../README.md#bringing-the-cluster-up-for-the-demo)).
