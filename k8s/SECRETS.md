# Secrets

Four values the cluster needs (three, without geocoding), and four optional ones for the daily email and WhatsApp. **There is deliberately no manifest for these.**

An earlier version of this folder had `01-secrets.example.yaml` — a real
`kind: Secret` with `REPLACE_ME` in every field, and a comment at the top
saying not to apply it. `kubectl apply -f k8s/` applies every file in the
directory, so it silently overwrote a correctly-created secret with
`REPLACE_ME`, and the only symptom was Google rejecting the API key several
minutes later.

A comment cannot stop `kubectl`. So the template is prose now: there is
nothing in `k8s/` for apply to pick up.

## Creating them

```bash
kubectl -n yardbird create secret generic yardbird-secrets \
  --from-literal=POSTGRES_PASSWORD="$(openssl rand -hex 16)" \
  --from-literal=JWT_SECRET="$(openssl rand -hex 32)" \
  --from-literal=GATEWAY_API_KEY="$(openssl rand -hex 32)" \
  --from-literal=GEOCODING_API_KEY="$(grep '^GEOCODING_API_KEY=' .env | cut -d= -f2-)"
```

Drop the last line if geocoding is not in use. The backend reads that one as
`optional`, so a Secret without it starts normally and simply does no
geocoding.

Three are generated on the spot, so nobody — including you — ever sees them.
The geocoding key is read straight out of `.env` rather than retyped, so it
stays out of shell history.

There is no Gemini key. llm-service calls Gemini on Vertex AI as its own
Kubernetes service account, through Workload Identity, granted once per project
with `./k8s/deploy-gke.sh vertex-iam` (see `docs/decisions/0004-vertex-ai.md`).
An `UPSTREAM_API_KEY` left in an older Secret is harmless: the manifest no
longer reads it.

## What each one is for

| Key | Used by | Notes |
|---|---|---|
| `POSTGRES_PASSWORD` | postgres, backend | The backend's `DATABASE_URL` is assembled from this, so there is one copy rather than two that can drift |
| `JWT_SECRET` | backend | Signs login tokens. Changing it invalidates every existing login, which is correct |
| `GATEWAY_API_KEY` | llm-service, and its callers | What callers present *to* the gateway. Unset in docker-compose because nothing else can reach it there |
| `SMTP_PASSWORD` | backend's `digest` CronJob | **Optional.** The email provider's password (Gmail: an app password; Resend: its API key). Without it no daily email is sent. Added with `kubectl patch`, see below |
| `WHATSAPP_TOKEN` | backend, `reminders` CronJob | **Optional.** Meta's access token (the 24-hour one from API Setup, or a system user's that does not expire). With the next two, turns WhatsApp on |
| `WHATSAPP_APP_SECRET` | backend, `reminders` CronJob | **Optional.** The Meta app's secret; checks every webhook's signature |
| `WHATSAPP_VERIFY_TOKEN` | backend | **Optional.** Any string; Meta echoes it once when the webhook is registered |
| `GEOCODING_API_KEY` | extractor | **Optional.** Turns each event's place into coordinates before posting (`extractor/geocode.py`), so the frontend can pin it on the map. A *server* key with the Geocoding API enabled: a key restricted to HTTP referrers is refused by Google, and the extractor then falls back to OpenStreetMap. Absent means OpenStreetMap, not a failure |

## Notifications: the optional keys and the ConfigMap

The daily email and WhatsApp (decision 0010) are off until their keys exist. Add them to the
existing Secret without retyping the others, and put the non-secret settings (the sender, the
WhatsApp number, the app's address) in a ConfigMap made the same way, by command, so `kubectl
apply -f k8s/` never blanks it. The full walk-through, with where each value comes from, is
`docs/notifications-setup.md`: step 5 for the free demo (a Gmail sender, `deploy-gke.sh tunnel`
writes `APP_URL` and `PUBLIC_API_URL`), step 8 with a domain, as below:

```bash
read -rs SMTP_PASSWORD; read -rs WHATSAPP_TOKEN; read -rs WHATSAPP_APP_SECRET; read -rs WHATSAPP_VERIFY_TOKEN
kubectl -n yardbird patch secret yardbird-secrets --type merge -p "$(jq -n \
  --arg a "$SMTP_PASSWORD" --arg b "$WHATSAPP_TOKEN" --arg c "$WHATSAPP_APP_SECRET" --arg d "$WHATSAPP_VERIFY_TOKEN" \
  '{stringData: {SMTP_PASSWORD: $a, WHATSAPP_TOKEN: $b, WHATSAPP_APP_SECRET: $c, WHATSAPP_VERIFY_TOKEN: $d}}')"

kubectl -n yardbird create configmap yardbird-notify \
  --from-literal=APP_URL=https://<domain> --from-literal=PUBLIC_API_URL=https://<domain> \
  --from-literal=SMTP_URL=smtps://resend@smtp.resend.com:465 \
  --from-literal="EMAIL_FROM=Yardbird <picks@<domain>>" \
  --from-literal=WHATSAPP_PHONE_NUMBER_ID=<id> --from-literal=WHATSAPP_BUSINESS_NUMBER=<digits> \
  --from-literal=WHATSAPP_BUSINESS_ACCOUNT_ID=<id> \
  --dry-run=client -o yaml | kubectl apply -f -
kubectl -n yardbird rollout restart deploy/backend
```

With a domain, `./k8s/deploy-gke.sh domain <name>` writes `APP_URL` and `PUBLIC_API_URL`
(`https://<name>`) into this ConfigMap itself and removes a tunnel's keys, so the two URLs can
be left out here too. It writes the domain and the static IP's name to `k8s/deploy-settings.env` (in git, so
they outlive the cluster) and whether http redirects to https to a second ConfigMap,
`yardbird-deploy`; nothing in either is secret.

With the free tunnel instead of a domain, `./k8s/deploy-gke.sh tunnel` adds `APP_URL`,
`PUBLIC_API_URL`, `TUNNEL_METRICS_URL` and `TUNNEL_IS_PUBLIC_URL` to this ConfigMap itself, so
make the ConfigMap first, without the two URLs. Then
`kubectl -n yardbird exec deploy/backend -- python -m app.whatsapp --check` checks Meta's side.

## Checking without revealing anything

```bash
kubectl -n yardbird describe secret yardbird-secrets
```

Keys with byte counts, no values. A `GEOCODING_API_KEY` of 10 bytes means
something overwrote it with `REPLACE_ME`; a real Google key is around 40–55.

## Replacing one

`kubectl create secret` fails if it already exists, so replace rather than
create:

```bash
kubectl -n yardbird create secret generic yardbird-secrets \
  --from-literal=... --dry-run=client -o yaml | kubectl apply -f -
```

Pods do not pick up a changed secret on their own when it arrives through
`env`. Restart them:

```bash
kubectl -n yardbird rollout restart deploy/llm-service deploy/backend
```

## Worth knowing

Kubernetes Secrets are base64-encoded, **not encrypted**. Anyone who can read
the namespace can read them, as the command above demonstrates. Acceptable for
a course project; a production system would use Secret Manager with workload
identity instead.
