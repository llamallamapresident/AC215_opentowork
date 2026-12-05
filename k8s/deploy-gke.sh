#!/usr/bin/env bash
#
# Build the four images, push them to Artifact Registry, and point the
# manifests at them. Run from the repo root:
#
#     ./k8s/deploy-gke.sh vertex-iam     # once: let llm-service call Vertex AI
#     ./k8s/deploy-gke.sh build          # build and push
#     ./k8s/deploy-gke.sh apply          # apply manifests with registry paths
#     ./k8s/deploy-gke.sh url            # the public address, once assigned
#     ./k8s/deploy-gke.sh tunnel         # optional: a free https:// address (WhatsApp)
#     ./k8s/deploy-gke.sh frontend <url> # rebuild the frontend for that address
#     ./k8s/deploy-gke.sh destroy        # tear the cluster down
#
# Assumes `gcloud` is authenticated and the cluster exists. See the GKE
# section of README.md for the one-time setup.
set -euo pipefail

PROJECT="${GCP_PROJECT:-$(gcloud config get-value project 2>/dev/null)}"
REGION="${GCP_REGION:-us-central1}"
REPO="${AR_REPO:-yardbird}"
CLUSTER="${GKE_CLUSTER:-yardbird}"
REGISTRY="${REGION}-docker.pkg.dev/${PROJECT}/${REPO}"
TAG="${TAG:-$(git rev-parse --short HEAD)}"

# The cluster's region is tracked separately from the registry's, because the
# two are not required to match and in practice did not: us-central1 refused
# the first Autopilot cluster with "does not have enough resources available",
# a capacity shortage on Google's side, so the cluster moved to us-east1 while
# the images stayed where they had already been pushed. Cross-region pulls
# work; a `destroy` that looks in the wrong region does not, which is the
# expensive half of the mistake.
CLUSTER_REGION="${GKE_REGION:-us-east1}"

# Tagging images with the git commit rather than :latest, so a rollout is
# always a real change. With :latest Kubernetes may see the same tag and
# decline to restart anything, which produces the memorable experience of
# deploying a fix and watching nothing happen.

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }

case "${1:-}" in
vertex-iam)
  # llm-service calls Gemini on Vertex AI as its Kubernetes service account,
  # through Workload Identity (on by default on Autopilot), so no Google key
  # exists in the cluster. This grants that service account -- and nothing
  # else -- permission to call models. One-time per project; it is an IAM
  # change, so it is its own command rather than a side effect of apply.
  [ -n "$PROJECT" ] || { echo "No GCP project set."; exit 1; }
  number=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
  member="principal://iam.googleapis.com/projects/${number}/locations/global/workloadIdentityPools/${PROJECT}.svc.id.goog/subject/ns/yardbird/sa/llm-service"
  say "Enabling Vertex AI and granting roles/aiplatform.user to yardbird/llm-service"
  gcloud services enable aiplatform.googleapis.com --project "$PROJECT"
  gcloud projects add-iam-policy-binding "$PROJECT" \
    --role roles/aiplatform.user --member "$member" --condition None >/dev/null
  say "Granted. IAM can take a few minutes to apply; until then Vertex answers 403."
  ;;

build)
  [ -n "$PROJECT" ] || { echo "No GCP project set. gcloud config set project <id>"; exit 1; }
  say "Building and pushing to ${REGISTRY} at tag ${TAG}"
  gcloud auth configure-docker "${REGION}-docker.pkg.dev" --quiet

  # linux/amd64 explicitly: an Apple Silicon Mac builds arm64 by default, and
  # GKE nodes are x86. The resulting pods crash with "exec format error",
  # which gives no hint that the architecture is the problem.
  for svc in llm-service backend extractor; do
    case "$svc" in
      llm-service) ctx="./llm-service"; file="llm-service/Dockerfile" ;;
      *)           ctx="."            ; file="${svc}/Dockerfile" ;;
    esac
    say "  ${svc}"
    docker build --platform linux/amd64 -t "${REGISTRY}/${svc}:${TAG}" -f "$file" "$ctx"
    docker push "${REGISTRY}/${svc}:${TAG}"
  done

  # The frontend is built separately because the backend address has to be
  # compiled in. Built here with an empty value, which means "same origin" --
  # possible because of the `??` in frontend/src/api.js, and the reason one
  # image works for any address.
  say "  frontend (same-origin build)"
  docker build --platform linux/amd64 \
    --build-arg VITE_API_BASE_URL= \
    -t "${REGISTRY}/frontend:${TAG}" -f frontend/Dockerfile .
  docker push "${REGISTRY}/frontend:${TAG}"

  say "Pushed. Now: ./k8s/deploy-gke.sh apply"
  ;;

apply)
  [ -n "$PROJECT" ] || { echo "No GCP project set."; exit 1; }
  say "Applying to ${CLUSTER} with images from ${REGISTRY}:${TAG}"

  # sed rather than a templating tool: one substitution, and keeping the
  # manifests directly applyable to a local cluster is worth more than the
  # tidiness of kustomize for a project this size.
  tmp=$(mktemp -d)
  for f in k8s/*.yaml; do
    sed -e "s|image: yardbird/|image: ${REGISTRY}/|g" \
        -e "s|\(image: ${REGISTRY//|/\\|}/[a-z-]*\):dev|\1:${TAG}|g" \
        -e "s|imagePullPolicy: IfNotPresent|imagePullPolicy: Always|g" \
        -e "s|/projects/yardbird-ac215/|/projects/${PROJECT}/|g" \
        "$f" > "$tmp/$(basename "$f")"
  done

  kubectl apply -f "$tmp/00-namespace.yaml"
  echo
  echo "If the secret does not exist yet, create it now (see k8s/SECRETS.md)"
  echo "then re-run this command."
  echo
  kubectl -n yardbird get secret yardbird-secrets >/dev/null 2>&1 || {
    echo "No secret found. Stopping before anything half-starts."; exit 1; }

  kubectl apply -f "$tmp/"
  rm -rf "$tmp"

  say "Applied. Watch it come up:"
  echo "  kubectl -n yardbird get pods -w"
  ;;

url)
  ip=$(kubectl -n yardbird get ingress yardbird -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null || true)
  if [ -z "$ip" ]; then
    echo "No address yet. A GKE load balancer takes a few minutes to provision."
    echo "  kubectl -n yardbird describe ingress yardbird"
  else
    echo "http://${ip}"
  fi
  ;;

tunnel)
  # Meta calls the WhatsApp webhook only over HTTPS, and the Ingress is plain
  # http://<ip>. A Cloudflare quick tunnel (k8s/optional/tunnel.yaml: free, no
  # account, no domain) gives the whole app an https:// address. It is new
  # every time the pod starts, so this also points the email links at it.
  ip=$(kubectl -n yardbird get ingress yardbird -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null || true)
  [ -n "$ip" ] || { echo "No Ingress address yet: wait for ./k8s/deploy-gke.sh url"; exit 1; }
  say "Starting a tunnel to http://${ip}"
  sed "s|ORIGIN_URL|http://${ip}|" k8s/optional/tunnel.yaml | kubectl apply -f -
  kubectl -n yardbird rollout status deploy/tunnel --timeout=180s
  url=""
  for _ in $(seq 1 30); do
    url=$(kubectl -n yardbird logs deploy/tunnel 2>/dev/null | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' | tail -1 || true)
    [ -n "$url" ] && break
    sleep 2
  done
  [ -n "$url" ] || { echo "No address in the tunnel's log yet: kubectl -n yardbird logs deploy/tunnel"; exit 1; }

  # The email's links and pictures use APP_URL and PUBLIC_API_URL; the backend and
  # the notification jobs follow the tunnel's address from its metrics Service
  # after that (TUNNEL_METRICS_URL, backend/app/tunnel.py), so a tunnel restart
  # needs nothing from anyone. Merge them into the ConfigMap (creating it if
  # needed), keeping its other keys.
  data="{\"APP_URL\":\"${url}\",\"PUBLIC_API_URL\":\"${url}\",\"TUNNEL_METRICS_URL\":\"http://tunnel:2000\",\"TUNNEL_IS_PUBLIC_URL\":\"true\"}"
  if kubectl -n yardbird get configmap yardbird-notify >/dev/null 2>&1; then
    kubectl -n yardbird patch configmap yardbird-notify --type merge -p "{\"data\":${data}}"
  else
    kubectl -n yardbird create configmap yardbird-notify \
      --from-literal="APP_URL=${url}" --from-literal="PUBLIC_API_URL=${url}" \
      --from-literal="TUNNEL_METRICS_URL=http://tunnel:2000" --from-literal="TUNNEL_IS_PUBLIC_URL=true"
  fi
  kubectl -n yardbird rollout restart deploy/backend
  kubectl -n yardbird rollout status deploy/backend --timeout=300s

  # Take Meta's webhook now, even from a laptop that still answers (the backend
  # alone moves it only from an address that stopped answering). Meta checks
  # the address at once, and a new hostname takes a minute to resolve, so retry.
  say "Pointing Meta's WhatsApp webhook at ${url}"
  set +e
  for attempt in 1 2 3 4 5 6 7 8; do
    kubectl -n yardbird exec deploy/backend -- python -m app.whatsapp --set-webhook "$url"
    code=$?
    [ "$code" -eq 0 ] || [ "$code" -eq 2 ] && break
    echo "  Meta could not reach it yet (attempt ${attempt}); trying again in 15 s"
    sleep 15
  done
  set -e
  case "$code" in
    0) kubectl -n yardbird exec deploy/backend -- python -m app.whatsapp --check || true ;;
    2) echo "  WhatsApp is not set up in the Secret: skipped (k8s/SECRETS.md)" ;;
    *) echo "  Not registered. The backend keeps trying once the old address stops answering;"
       echo "  or later: kubectl -n yardbird exec deploy/backend -- python -m app.whatsapp --set-webhook ${url}" ;;
  esac

  say "Tunnel up: ${url}"
  echo "  The website and API are there too. If the tunnel pod restarts it gets a new"
  echo "  address, and the backend follows it within a few minutes (email links and Meta)."
  echo "  Check: kubectl -n yardbird exec deploy/backend -- python -m app.whatsapp --check"
  echo "  Stop it: kubectl -n yardbird delete deploy/tunnel service/tunnel"
  ;;

frontend)
  # Only needed if the same-origin build does not suit and the frontend has
  # to know an absolute address after all.
  [ -n "${2:-}" ] || { echo "Usage: $0 frontend http://<address>"; exit 1; }
  say "Rebuilding the frontend for ${2}"
  docker build --platform linux/amd64 \
    --build-arg "VITE_API_BASE_URL=$2" \
    -t "${REGISTRY}/frontend:${TAG}" -f frontend/Dockerfile .
  docker push "${REGISTRY}/frontend:${TAG}"
  kubectl -n yardbird rollout restart deploy/frontend
  ;;

destroy)
  # The cluster costs roughly $13 per node per month whether or not anyone is
  # using it. On a $50 credit this is the most important command in the file.
  say "Deleting the cluster and everything in it"
  read -r -p "Type the cluster name (${CLUSTER} in ${CLUSTER_REGION}) to confirm: " confirm
  [ "$confirm" = "$CLUSTER" ] || { echo "Not confirmed, nothing deleted."; exit 1; }
  gcloud container clusters delete "$CLUSTER" --region "$CLUSTER_REGION" --quiet
  say "Gone. Images remain in Artifact Registry; delete the repo too if you want them gone."
  ;;

*)
  sed -n '3,14p' "$0" | sed 's/^# \{0,1\}//'
  exit 1
  ;;
esac
