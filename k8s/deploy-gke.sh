#!/usr/bin/env bash
#
# Build the four images, push them to Artifact Registry, and point the
# manifests at them. Run from the repo root:
#
#     ./k8s/deploy-gke.sh cluster        # once per demo: create the Autopilot cluster (spends credit)
#     ./k8s/deploy-gke.sh vertex-iam     # once per project: let llm-service call Vertex AI
#     ./k8s/deploy-gke.sh github-iam     # once per project: let GitHub Actions deploy (no key)
#     ./k8s/deploy-gke.sh build          # build and push
#     ./k8s/deploy-gke.sh apply          # apply manifests with registry paths
#     ./k8s/deploy-gke.sh rollout        # wait for the new pods, check /health; undo on failure
#     ./k8s/deploy-gke.sh url            # the public address, once assigned
#     ./k8s/deploy-gke.sh domain <name>  # a real domain with HTTPS (static IP, Google certificate)
#     ./k8s/deploy-gke.sh tunnel         # or: a free https:// address (WhatsApp), no domain
#     ./k8s/deploy-gke.sh frontend <url> # rebuild the frontend for that address
#     ./k8s/deploy-gke.sh destroy        # tear the cluster down
#
# Assumes `gcloud` is authenticated. Everything after `cluster` assumes the
# cluster exists. See k8s/README.md for the one-time setup; .github/workflows/
# deploy.yml runs build, apply and rollout on every merge to main.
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

# The repository GitHub Actions deploys from (github-iam), and the static IP the
# domain uses. Both kept here so the names live in one place.
GITHUB_REPO="${GITHUB_REPO:-llamallamapresident/AC215_opentowork}"
STATIC_IP_NAME="${STATIC_IP_NAME:-yardbird-ip}"
DEPLOYMENTS="llm-service backend frontend"

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }

# Per-deployment settings that are not secret. The static IP's name and the domain
# must outlive the cluster (destroy deletes the namespace and everything in it), so
# they are in git, in k8s/deploy-settings.env, which `domain` writes and CI reads.
# Whether http:// redirects to https:// depends on this cluster's certificate, so it
# lives in the cluster: the `yardbird-deploy` ConfigMap. Empty when unset.
SETTINGS_FILE="k8s/deploy-settings.env"
deploy_setting() {
  case "$1" in
    HTTPS_REDIRECT)
      kubectl -n yardbird get configmap yardbird-deploy -o "jsonpath={.data.$1}" 2>/dev/null || true ;;
    *)
      [ -f "$SETTINGS_FILE" ] && sed -n "s/^$1=//p" "$SETTINGS_FILE" | tail -1 || true ;;
  esac
}

set_file_setting() {  # set_file_setting KEY VALUE: in k8s/deploy-settings.env
  if grep -q "^$1=" "$SETTINGS_FILE" 2>/dev/null; then
    sed -i.bak "s|^$1=.*|$1=$2|" "$SETTINGS_FILE" && rm -f "${SETTINGS_FILE}.bak"
  else
    echo "$1=$2" >> "$SETTINGS_FILE"
  fi
}

ingress_ip() {
  kubectl -n yardbird get ingress yardbird -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null || true
}

# The address people use: https://<domain> once its certificate serves (the
# redirect is only switched on then), else http://<ingress ip>.
public_url() {
  local domain redirect ip
  domain=$(deploy_setting DOMAIN)
  redirect=$(deploy_setting HTTPS_REDIRECT)
  if [ -n "$domain" ] && [ "$redirect" = "true" ]; then
    echo "https://${domain}"
    return
  fi
  ip=$(ingress_ip)
  [ -n "$ip" ] && echo "http://${ip}" || true
}

# Re-assert what `domain` set on the Ingress, so an apply (by hand or from CI) on
# a fresh cluster ends up with the same address and certificate. kubectl apply
# keeps annotations it did not set anyway; this covers a cluster made since.
ingress_extras() {
  local ip_name domain redirect
  ip_name=$(deploy_setting STATIC_IP_NAME)
  domain=$(deploy_setting DOMAIN)
  redirect=$(deploy_setting HTTPS_REDIRECT)
  if [ -n "$ip_name" ]; then
    kubectl -n yardbird annotate ingress yardbird --overwrite \
      "kubernetes.io/ingress.global-static-ip-name=${ip_name}" >/dev/null
  fi
  if [ -n "$domain" ]; then
    sed "s|DOMAIN_NAME|${domain}|" k8s/optional/domain.yaml | kubectl apply -f - >/dev/null
    kubectl -n yardbird annotate ingress yardbird --overwrite \
      "networking.gke.io/managed-certificates=yardbird-cert,yardbird-cert-www" >/dev/null
    if [ "$redirect" = "true" ]; then
      kubectl -n yardbird annotate ingress yardbird --overwrite \
        "networking.gke.io/v1beta1.FrontendConfig=yardbird-https" >/dev/null
    fi
    echo "Ingress: ${domain} on the static IP ${ip_name:-?}$([ "$redirect" = "true" ] && echo ', http redirects to https')"
  fi
}

# Roll each named Deployment back to its previous version. One with no previous
# version (its first deploy) cannot be, and says so without stopping the others.
undo() {
  local d
  for d in "$@"; do
    kubectl -n yardbird rollout undo "deploy/${d}" || echo "  ${d}: no earlier version to go back to"
  done
}

# Point Meta's WhatsApp webhook at an https:// address, retrying while a new
# hostname resolves. Exit code 2 from the backend means WhatsApp is not set up.
point_webhook() {
  local url="$1" code=1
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
    *) echo "  Not registered. Later: kubectl -n yardbird exec deploy/backend -- python -m app.whatsapp --set-webhook ${url}" ;;
  esac
}

case "${1:-}" in
cluster)
  # The line that spends the credit: an Autopilot cluster bills for the pods it
  # runs (roughly $2-4 a day for this app) until `destroy`. Idempotent: an
  # existing cluster is only fetched credentials for.
  [ -n "$PROJECT" ] || { echo "No GCP project set."; exit 1; }
  if gcloud container clusters describe "$CLUSTER" --region "$CLUSTER_REGION" >/dev/null 2>&1; then
    say "Cluster ${CLUSTER} already exists in ${CLUSTER_REGION}"
  else
    say "Creating the Autopilot cluster ${CLUSTER} in ${CLUSTER_REGION} (takes about 10 minutes)"
    gcloud services enable container.googleapis.com artifactregistry.googleapis.com --project "$PROJECT"
    gcloud container clusters create-auto "$CLUSTER" --region "$CLUSTER_REGION" --project "$PROJECT"
  fi
  gcloud container clusters get-credentials "$CLUSTER" --region "$CLUSTER_REGION" --project "$PROJECT"
  say "Ready. Next: kubectl apply -f k8s/00-namespace.yaml, the Secret (k8s/SECRETS.md), then build and apply"
  ;;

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

github-iam)
  # Let .github/workflows/deploy.yml (and ml-pipeline.yml) act in this project
  # without a stored key: GitHub signs a short-lived OIDC token for each run, and
  # Workload Identity Federation trades it for the github-deploy service
  # account's credentials. The provider only accepts tokens from this repository's
  # main branch, so a pull request or a fork can never deploy. The service account
  # can push images, deploy to GKE, start Vertex AI pipeline runs as the
  # pipelines service account, and use the pipelines bucket; nothing else.
  # One-time per project, and an IAM change, so its own command.
  [ -n "$PROJECT" ] || { echo "No GCP project set."; exit 1; }
  number=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
  pool="github"
  provider="github-actions"
  sa="github-deploy@${PROJECT}.iam.gserviceaccount.com"
  pipelines_sa="yardbird-pipelines@${PROJECT}.iam.gserviceaccount.com"
  bucket="${PIPELINES_BUCKET:-${PROJECT}-pipelines}"

  say "Enabling the token exchange APIs"
  gcloud services enable iamcredentials.googleapis.com sts.googleapis.com --project "$PROJECT"

  say "Workload identity pool '${pool}' and provider '${provider}' for ${GITHUB_REPO} (main only)"
  gcloud iam workload-identity-pools describe "$pool" --location global --project "$PROJECT" >/dev/null 2>&1 ||
    gcloud iam workload-identity-pools create "$pool" --location global --project "$PROJECT" \
      --display-name "GitHub Actions"
  gcloud iam workload-identity-pools providers describe "$provider" --location global \
      --workload-identity-pool "$pool" --project "$PROJECT" >/dev/null 2>&1 ||
    gcloud iam workload-identity-pools providers create-oidc "$provider" --location global \
      --workload-identity-pool "$pool" --project "$PROJECT" \
      --display-name "GitHub Actions (main only)" \
      --issuer-uri "https://token.actions.githubusercontent.com" \
      --attribute-mapping "google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref" \
      --attribute-condition "assertion.repository == '${GITHUB_REPO}' && assertion.ref == 'refs/heads/main'"

  say "Service account ${sa}"
  gcloud iam service-accounts describe "$sa" --project "$PROJECT" >/dev/null 2>&1 ||
    gcloud iam service-accounts create github-deploy --project "$PROJECT" \
      --display-name "GitHub Actions: deploy to GKE, run Vertex pipelines"
  for role in roles/container.developer roles/aiplatform.user; do
    gcloud projects add-iam-policy-binding "$PROJECT" --member "serviceAccount:${sa}" \
      --role "$role" --condition None >/dev/null
  done
  gcloud artifacts repositories add-iam-policy-binding "$REPO" --location "$REGION" --project "$PROJECT" \
    --member "serviceAccount:${sa}" --role roles/artifactregistry.writer >/dev/null
  gcloud iam service-accounts add-iam-policy-binding "$pipelines_sa" --project "$PROJECT" \
    --member "serviceAccount:${sa}" --role roles/iam.serviceAccountUser >/dev/null
  # objectAdmin for the run's files; legacyBucketReader because starting a run first
  # checks that the bucket exists (storage.buckets.get), which objectAdmin lacks.
  for role in roles/storage.objectAdmin roles/storage.legacyBucketReader; do
    gcloud storage buckets add-iam-policy-binding "gs://${bucket}" \
      --member "serviceAccount:${sa}" --role "$role" >/dev/null
  done

  say "Letting ${GITHUB_REPO}'s workflows act as it"
  gcloud iam service-accounts add-iam-policy-binding "$sa" --project "$PROJECT" \
    --role roles/iam.workloadIdentityUser \
    --member "principalSet://iam.googleapis.com/projects/${number}/locations/global/workloadIdentityPools/${pool}/attribute.repository/${GITHUB_REPO}" >/dev/null

  say "Done. The workflows use (already written into .github/workflows/deploy.yml):"
  echo "  workload_identity_provider: projects/${number}/locations/global/workloadIdentityPools/${pool}/providers/${provider}"
  echo "  service_account:            ${sa}"
  ;;

build)
  [ -n "$PROJECT" ] || { echo "No GCP project set. gcloud config set project <id>"; exit 1; }
  say "Building and pushing to ${REGISTRY} at tag ${TAG}"
  gcloud auth configure-docker "${REGION}-docker.pkg.dev" --quiet

  # linux/amd64 explicitly: an Apple Silicon Mac builds arm64 by default, and
  # GKE nodes are x86. The resulting pods crash with "exec format error",
  # which gives no hint that the architecture is the problem.
  # GIT_COMMIT goes into the images, so the backend logs which commit it runs
  # (docs/data-versioning.md); llm-service's Dockerfile takes no such argument.
  for svc in llm-service backend extractor; do
    case "$svc" in
      llm-service) ctx="./llm-service"; file="llm-service/Dockerfile" ;;
      *)           ctx="."            ; file="${svc}/Dockerfile" ;;
    esac
    say "  ${svc}"
    docker build --platform linux/amd64 --build-arg "GIT_COMMIT=${TAG}" \
      -t "${REGISTRY}/${svc}:${TAG}" -f "$file" "$ctx"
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

  # The static IP goes on the Ingress before it is first created: GKE's controller
  # takes the address only when it creates the load balancer, and an annotation
  # added a moment later (ingress_extras) left a fresh cluster on an ephemeral IP
  # (2026-12-10). awk, not sed, so the inserted line works with BSD and GNU alike.
  ip_name=$(deploy_setting STATIC_IP_NAME)
  if [ -n "$ip_name" ]; then
    awk -v ip="$ip_name" '{ print }
      /^    kubernetes\.io\/ingress\.class: gce$/ { print "    kubernetes.io/ingress.global-static-ip-name: " ip }' \
      "$tmp/60-ingress.yaml" > "$tmp/ingress.tmp" && mv "$tmp/ingress.tmp" "$tmp/60-ingress.yaml"
  fi

  kubectl apply -f "$tmp/00-namespace.yaml"
  kubectl -n yardbird get secret yardbird-secrets >/dev/null 2>&1 || {
    echo
    echo "No secret found. Create it now (see k8s/SECRETS.md), then re-run this command."
    echo "Stopping before anything half-starts."
    exit 1; }

  kubectl apply -f "$tmp/"
  rm -rf "$tmp"
  ingress_extras

  say "Applied. Watch it come up:"
  echo "  kubectl -n yardbird get pods -w      (or: ./k8s/deploy-gke.sh rollout)"
  ;;

rollout)
  # What a deploy waits for before calling itself done: every Deployment's new
  # pods ready, then /health answering through the public address (the database
  # behind it included). A Deployment that does not become ready is rolled back
  # to its previous ReplicaSet, and so is everything if /health never answers, so
  # a bad deploy leaves the last good version serving. Exit 1 either way.
  timeout="${ROLLOUT_TIMEOUT:-600s}"
  failed=""
  for d in $DEPLOYMENTS; do
    say "Waiting for ${d}"
    kubectl -n yardbird rollout status "deploy/${d}" --timeout="$timeout" || failed="${failed} ${d}"
  done
  if [ -n "$failed" ]; then
    say "Not ready:${failed}. Rolling back."
    undo $failed
    exit 1
  fi

  # A load balancer that is new (the first deploy to a cluster) can take ten minutes
  # to get its address and pass its own health checks.
  health_wait="${HEALTH_WAIT_S:-600}"
  say "Checking /health through the public address (up to ${health_wait} s)"
  url=""
  for _ in $(seq 1 $((health_wait / 10))); do
    # Asked again each time: right after a first deploy the Ingress has no address,
    # or a temporary one before it settles on the reserved one.
    url=$(public_url)
    if [ -n "$url" ] && curl -fsS --max-time 10 "${url}/health"; then
      echo
      say "Deployed ${TAG}: ${url}"
      exit 0
    fi
    sleep 10
  done
  if [ -z "$url" ]; then
    # The pods are ready, so nothing is rolled back: the Ingress has no address.
    say "The Ingress has no public address after ${health_wait} s."
    echo "  kubectl -n yardbird describe ingress yardbird"
    echo "  Is the static IP '$(deploy_setting STATIC_IP_NAME)' (k8s/deploy-settings.env) reserved?"
    echo "    gcloud compute addresses describe $(deploy_setting STATIC_IP_NAME) --global"
    exit 1
  fi
  say "${url}/health did not answer within ${health_wait} s. Rolling everything back."
  undo $DEPLOYMENTS
  exit 1
  ;;

url)
  url=$(public_url)
  if [ -z "$url" ]; then
    echo "No address yet. A GKE load balancer takes a few minutes to provision."
    echo "  kubectl -n yardbird describe ingress yardbird"
  else
    echo "$url"
  fi
  ;;

domain)
  # A domain you own, served over HTTPS, in place of http://<ip> and a quick
  # tunnel: the Ingress on a reserved global IP (the same address every deploy),
  # a Google-managed certificate for the name, the email links and Meta's
  # WhatsApp webhook on https://<name>. Before running it, give the name an A
  # record pointing at the static IP (printed below). Safe to run again: it picks
  # up where it left off, which is what to do if the certificate is still
  # provisioning when it stops waiting.
  name="${2:-}"
  [ -n "$name" ] || { echo "Usage: $0 domain <name>     e.g. $0 domain yardbird.example.com"; exit 1; }
  [ -n "$PROJECT" ] || { echo "No GCP project set."; exit 1; }
  kubectl -n yardbird get ingress yardbird >/dev/null 2>&1 || {
    echo "No Ingress yet: run ./k8s/deploy-gke.sh apply first."; exit 1; }

  # 1. The static IP: reserved once, kept between clusters (about $7 a month
  #    while nothing uses it), so the domain's A record never has to change.
  if ! ip=$(gcloud compute addresses describe "$STATIC_IP_NAME" --global --project "$PROJECT" \
              --format='value(address)' 2>/dev/null); then
    say "Reserving the global static IP ${STATIC_IP_NAME}"
    gcloud compute addresses create "$STATIC_IP_NAME" --global --project "$PROJECT"
    ip=$(gcloud compute addresses describe "$STATIC_IP_NAME" --global --project "$PROJECT" --format='value(address)')
  fi
  say "${name} -> ${ip} (${STATIC_IP_NAME})"

  # 2. DNS: Google only issues the certificate once the name answers with the IP.
  resolved=$(python3 -c 'import socket, sys
try:
    print(" ".join(sorted({a[4][0] for a in socket.getaddrinfo(sys.argv[1], 443, socket.AF_INET)})))
except OSError:
    pass' "$name" || true)
  if [ "$resolved" != "$ip" ]; then
    echo "  DNS for ${name} answers '${resolved:-nothing}', not ${ip}."
    echo "  Add an A record: ${name} -> ${ip} at your registrar. The certificate waits for it."
  else
    echo "  DNS already answers ${ip}."
  fi
  echo "  www.${name} has its own certificate: give it an A record to ${ip} too, or ignore it."

  # 3. Remember the settings, so every later apply keeps them: the domain and the IP
  #    in git (commit k8s/deploy-settings.env; CI deploys from the repository), the
  #    redirect, which depends on this cluster's certificate, in the cluster.
  redirect=""
  [ "$(deploy_setting DOMAIN)" = "$name" ] && redirect=$(deploy_setting HTTPS_REDIRECT)
  set_file_setting DOMAIN "$name"
  set_file_setting STATIC_IP_NAME "$STATIC_IP_NAME"
  kubectl -n yardbird create configmap yardbird-deploy \
    --from-literal="HTTPS_REDIRECT=${redirect:-false}" \
    --dry-run=client -o yaml | kubectl apply -f - >/dev/null
  if ! git diff --quiet -- "$SETTINGS_FILE" 2>/dev/null; then
    echo "  Wrote ${SETTINGS_FILE}. Commit it, so CI's deploys keep the domain too."
  fi

  # 4. The certificate and the Ingress annotations.
  ingress_extras

  # 5. The links in the emails and on WhatsApp, and the end of the quick tunnel
  #    if one was running: the backend stops following it once TUNNEL_* are gone.
  url="https://${name}"
  if kubectl -n yardbird get configmap yardbird-notify >/dev/null 2>&1; then
    kubectl -n yardbird patch configmap yardbird-notify --type merge -p \
      "{\"data\":{\"APP_URL\":\"${url}\",\"PUBLIC_API_URL\":\"${url}\",\"TUNNEL_METRICS_URL\":null,\"TUNNEL_IS_PUBLIC_URL\":null}}" >/dev/null
  else
    kubectl -n yardbird create configmap yardbird-notify \
      --from-literal="APP_URL=${url}" --from-literal="PUBLIC_API_URL=${url}" >/dev/null
  fi
  kubectl -n yardbird delete deploy/tunnel service/tunnel --ignore-not-found
  kubectl -n yardbird rollout restart deploy/backend
  kubectl -n yardbird rollout status deploy/backend --timeout=300s

  # 6. Wait for the certificate (15-60 minutes once DNS is right), then switch
  #    on the http -> https redirect and move Meta's webhook to the domain.
  wait_min="${CERT_WAIT_MIN:-45}"
  say "Waiting up to ${wait_min} minutes for the certificate (Ctrl-C is safe; run this again later)"
  status=""
  for _ in $(seq 1 $((wait_min * 2))); do
    status=$(kubectl -n yardbird get managedcertificate yardbird-cert \
               -o jsonpath='{.status.certificateStatus}' 2>/dev/null || true)
    [ "$status" = "Active" ] && break
    domain_status=$(kubectl -n yardbird get managedcertificate yardbird-cert \
                      -o jsonpath='{.status.domainStatus[0].status}' 2>/dev/null || true)
    echo "  $(date +%H:%M) certificate: ${status:-pending}${domain_status:+ (${domain_status})}"
    sleep 30
  done
  if [ "$status" != "Active" ]; then
    say "The certificate is still ${status:-pending}."
    echo "  The site works meanwhile at http://${ip}. When"
    echo "    kubectl -n yardbird get managedcertificate yardbird-cert"
    echo "  reads Active, run: ./k8s/deploy-gke.sh domain ${name}"
    exit 0
  fi
  kubectl -n yardbird create configmap yardbird-deploy --from-literal=HTTPS_REDIRECT=true \
    --dry-run=client -o yaml | kubectl apply -f - >/dev/null
  ingress_extras
  point_webhook "$url"
  say "Live: ${url} (http redirects to https once the load balancer picks up the change, a few minutes)"
  ;;

tunnel)
  # Meta calls the WhatsApp webhook only over HTTPS, and the Ingress is plain
  # http://<ip>. A Cloudflare quick tunnel (k8s/optional/tunnel.yaml: free, no
  # account, no domain) gives the whole app an https:// address. It is new
  # every time the pod starts, so this also points the email links at it.
  # With a domain (`domain` above) none of this is needed.
  ip=$(ingress_ip)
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
  point_webhook "$url"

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
  # The namespace first: deleting it removes the Ingress's load balancer and the
  # Postgres and extractor disks cleanly, which deleting only the cluster can
  # leave behind, still billing. Named by the GKE cluster's own context, never the
  # current one, which could be a laptop's local cluster.
  context="gke_${PROJECT}_${CLUSTER_REGION}_${CLUSTER}"
  if gcloud container clusters get-credentials "$CLUSTER" --region "$CLUSTER_REGION" --project "$PROJECT" >/dev/null 2>&1; then
    kubectl --context "$context" delete namespace yardbird --ignore-not-found --timeout=10m || true
  fi
  gcloud container clusters delete "$CLUSTER" --region "$CLUSTER_REGION" --quiet
  say "Gone. Images remain in Artifact Registry; delete the repo too if you want them gone."
  if gcloud compute addresses describe "$STATIC_IP_NAME" --global >/dev/null 2>&1; then
    echo "The static IP ${STATIC_IP_NAME} is kept for the next deploy (about \$7 a month unused)."
    echo "  For good: gcloud compute addresses delete ${STATIC_IP_NAME} --global, and empty"
    echo "  STATIC_IP_NAME in ${SETTINGS_FILE}, or the next deploy waits for an address that is gone."
  fi
  ;;

*)
  sed -n '3,20p' "$0" | sed 's/^# \{0,1\}//'
  exit 1
  ;;
esac
