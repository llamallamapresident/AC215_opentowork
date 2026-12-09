#!/usr/bin/env bash
#
# The scaling demonstration (Milestone 5), every command and its output recorded.
#
#     YARDBIRD_TOKEN=<token> ./k8s/load/scale-demo.sh
#
# Part 1, manual: the backend at one pod under load, scaled up to three with
# `kubectl scale`, the same load again, then scaled back down to one.
# Part 2, automatic: the HorizontalPodAutoscaler (k8s/35-backend-autoscaler.yaml)
# put back, heavy load until it adds pods, then no load until it removes them.
#
# The log goes to docs/milestone5/evidence/ (OUT=... to change it), which is what
# docs/milestone5/kubernetes.md quotes. The load is read-only (k8s/load/loadtest.py):
# YARDBIRD_TOKEN, or YARDBIRD_EMAIL and YARDBIRD_PASSWORD, of an existing account
# for the feed; without them only /health is loaded, which barely moves the CPU.
#
# Knobs: URL (default: ./k8s/deploy-gke.sh url), WORKERS (24), PART1_SECONDS (60),
# PART2_SECONDS (240), SCALE_TO (3). Needs kubectl pointed at the cluster.
set -euo pipefail
cd "$(dirname "$0")/../.."

NS=yardbird
URL="${URL:-$(./k8s/deploy-gke.sh url)}"
WORKERS="${WORKERS:-24}"
PART1_SECONDS="${PART1_SECONDS:-60}"
PART2_SECONDS="${PART2_SECONDS:-240}"
SCALE_TO="${SCALE_TO:-3}"
mkdir -p docs/milestone5/evidence
OUT="${OUT:-docs/milestone5/evidence/scaling-$(date +%Y%m%d-%H%M).log}"
[ -n "$URL" ] && [ "${URL#http}" != "$URL" ] || { echo "No public address (URL=...)."; exit 1; }

exec > >(tee "$OUT") 2>&1

step() { printf '\n==== %s  %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }
run() { printf '$ %s\n' "$*"; "$@"; }
pods() { kubectl -n "$NS" get pods -l app=backend --no-headers 2>/dev/null | grep -c Running || true; }
state() {
  run kubectl -n "$NS" get deploy backend
  kubectl -n "$NS" get hpa backend 2>/dev/null || echo "(no autoscaler)"
  run kubectl -n "$NS" get pods -l app=backend -o wide
  kubectl -n "$NS" top pods -l app=backend 2>/dev/null || echo "(no metrics yet)"
}
wait_for_pods() {  # wait until exactly $1 backend pods are Running
  for _ in $(seq 1 60); do
    [ "$(pods)" -eq "$1" ] && return 0
    sleep 10
  done
  echo "still $(pods) pods after 10 minutes"
}
load() { run python3 k8s/load/loadtest.py --url "$URL" --concurrency "$WORKERS" --duration "$1" --every 10; }

step "Scaling demonstration on $(kubectl config current-context) against ${URL}"
run kubectl -n "$NS" get deploy,hpa
state

step "PART 1: manual scaling. The autoscaler is removed for this part, so only kubectl changes the count."
run kubectl -n "$NS" delete hpa backend --ignore-not-found
run kubectl -n "$NS" scale deploy/backend --replicas=1
wait_for_pods 1
state

step "1a. Load on ONE backend pod: ${WORKERS} concurrent readers for ${PART1_SECONDS} s"
load "$PART1_SECONDS"
state

step "Scale UP: 1 -> ${SCALE_TO}"
run kubectl -n "$NS" scale deploy/backend --replicas="$SCALE_TO"
run kubectl -n "$NS" rollout status deploy/backend --timeout=600s
state

step "1b. The same load on ${SCALE_TO} backend pods"
load "$PART1_SECONDS"
state

step "Scale DOWN: ${SCALE_TO} -> 1"
run kubectl -n "$NS" scale deploy/backend --replicas=1
wait_for_pods 1
state

step "PART 2: autoscaling. The HorizontalPodAutoscaler is back (1 to 4 pods, target 60% CPU)."
run kubectl apply -f k8s/35-backend-autoscaler.yaml
sleep 45
state

step "Load UP: ${WORKERS} concurrent readers for ${PART2_SECONDS} s; the autoscaler should add pods"
python3 k8s/load/loadtest.py --url "$URL" --concurrency "$WORKERS" --duration "$PART2_SECONDS" --every 20 &
loader=$!
while kill -0 "$loader" 2>/dev/null; do
  sleep 30
  printf -- '-- %s\n' "$(date +%H:%M:%S)"
  kubectl -n "$NS" get hpa backend --no-headers 2>/dev/null || true
  kubectl -n "$NS" get pods -l app=backend --no-headers 2>/dev/null || true
done
wait "$loader" || true
state

step "Load DOWN: no traffic; the autoscaler should remove pods after its one-minute window"
for _ in $(seq 1 16); do
  sleep 30
  printf -- '-- %s\n' "$(date +%H:%M:%S)"
  kubectl -n "$NS" get hpa backend --no-headers 2>/dev/null || true
  [ "$(pods)" -le 1 ] && break
done
state

step "What the autoscaler decided, and why"
run kubectl -n "$NS" describe hpa backend

step "Done. Log: ${OUT}"
