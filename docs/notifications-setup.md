# Notifications: setup

The daily email and WhatsApp (the chatbot and RSVP reminders) are built and tested against
fakes; what is left needs accounts and phones. This is the checklist, in order. Why it is
built this way: `docs/decisions/0010-notifications.md`.

Steps 0 to 6 cost nothing: no domain, no card. They are enough for a demo with up to five
phones. Steps 7 to 9 are for real users and cost a little.

| Step | Needs | Time |
|---|---|---|
| 0. Try it locally | nothing | 10 min |
| 1. The email, from Gmail | a Google account, a phone for 2-Step Verification | 10 min |
| 2. Meta app and test number | a Facebook account, a phone | 30 min |
| 3. Teammates' phones | up to 5 people with WhatsApp | 2 min each |
| 4. The webhook, from your laptop | step 2, Docker | 10 min |
| 5. On GKE, with a free tunnel | steps 1–3, the cluster up | 20 min |
| 6. The reminder template (optional) | step 2 | 10 min + Meta's review |
| 7. A domain and Resend | a card (~$10–15 a year) | 1 hour + DNS |
| 8. On GKE, with your domain | step 7 | 1 hour + certificate wait |
| 9. Past five phones | Meta's paperwork | days |

Every value below goes in the **root `.env`** (compose) or the cluster's Secret/ConfigMap
(GKE), never in git.

---

## 0. Try it locally (no accounts)

```bash
docker compose up --build -d                       # Mailpit comes up with the stack
# sign up at http://localhost:5173, open Profile, turn on "Daily email"
docker compose --profile notify run --rm digest     # sends to Mailpit
open http://localhost:8025                          # read it; its buttons work against localhost:8000
```

WhatsApp without Meta: put these in the root `.env`, then
`docker compose --profile whatsapp-dev up -d --build fake-whatsapp backend`:

```bash
WHATSAPP_API_BASE=http://fake-whatsapp:8003/v23.0
WHATSAPP_TOKEN=dev
WHATSAPP_APP_SECRET=dev-secret
WHATSAPP_VERIFY_TOKEN=dev
WHATSAPP_PHONE_NUMBER_ID=100000000000001
WHATSAPP_BUSINESS_NUMBER=15550000000
```

Profile → Connect gives a code; open http://localhost:8003 (a pretend phone), send
`LINK <code>`, then ask "jazz this weekend" or press a pick's buttons. Reminders:
`docker compose --profile notify run --rm reminders`. Remove those lines from `.env` before
step 2.

Previews without sending: `DIGEST_ARGS="--dry-run --out /tmp/out" docker compose --profile notify run --rm digest`.

## 1. The email, from Gmail (free)

A Gmail account can send the daily email over SMTP, so no domain or email provider is
needed for a demo. Gmail allows about 500 recipients a day.

1. Make a Google account for Yardbird (e.g. `yardbird.picks@gmail.com`), so no one's
   personal address is the sender.
2. myaccount.google.com → **Security** → turn on **2-Step Verification** (app passwords need it).
3. myaccount.google.com/apppasswords → name it "Yardbird" → **Create**. Copy the 16 letters
   **without the spaces**.
4. Root `.env` (the `%40` is the `@` of the address, escaped):

   ```bash
   SMTP_URL=smtps://yardbird.picks%40gmail.com@smtp.gmail.com:465
   SMTP_PASSWORD=abcdefghijklmnop
   EMAIL_FROM=Yardbird <yardbird.picks@gmail.com>
   ```

5. Send yourself one: `docker compose up -d backend`, turn the email on in Profile, then
   `DIGEST_ARGS="--user <your id> --force" docker compose --profile notify run --rm digest`
   (your id: `docker compose exec postgres psql -U yardbird -c "select id, email from users"`).
6. **Check**: it arrives at a `@g.harvard.edu` and a Gmail address (look in spam too); it
   looks right on a phone; Unsubscribe turns it off. Locally its buttons point at
   `localhost`, so they work only on your machine; on GKE they point at the tunnel (step 5).

`"errors": {"smtp_auth": 1}` in the digest's summary means the app password is wrong, has
spaces, or 2-Step Verification is off.

## 2. Meta app and test number (free)

1. developers.facebook.com → log in with Facebook → register as a developer (verifies your phone).
2. **My Apps → Create app** → use case "Other" → type **Business** → name it "Yardbird".
3. Add the **WhatsApp** product. Meta creates a test business account and a **test number**
   (free, no payment method, sends to at most 5 numbers).
4. **WhatsApp → API Setup** shows the **Phone number ID** (a long number, not the phone
   number) and the test number itself. Note both.
5. A token. The one on API Setup works but **expires after 24 hours**: fine for trying it,
   generate a new one on the morning of a demo. For one that does not expire:
   business.facebook.com → **Settings → Users → System users → Add** (Admin) → **Add assets**:
   the Yardbird app (full control) and the WhatsApp account (full control) → **Generate token**
   for the app, permissions `whatsapp_business_messaging` and `whatsapp_business_management`,
   expiry "Never". Copy it once. Both are free.
6. **App settings → Basic → App secret** → Show. Copy it.
7. Make up a verify token: `openssl rand -hex 16`.
8. Root `.env` (no `WHATSAPP_API_BASE`: the default is Meta's):

   ```bash
   WHATSAPP_TOKEN=EAAG...                  # the token from step 5
   WHATSAPP_APP_SECRET=abc123...
   WHATSAPP_VERIFY_TOKEN=<the hex you made>
   WHATSAPP_PHONE_NUMBER_ID=1234567890123
   WHATSAPP_BUSINESS_NUMBER=15551234567    # the test number, digits with country code
   WHATSAPP_BUSINESS_ACCOUNT_ID=1040...    # optional: API Setup's WhatsApp Business Account ID, for --check
   ```

   Teammates running the stack on their own machines need the same lines in their root
   `.env`: share them privately (a password manager or a direct message), never in git or a
   group chat.

The code calls Graph API v23.0. If Meta's dashboard shows a newer version and v23.0 is ever
retired, set `WHATSAPP_API_BASE=https://graph.facebook.com/vXX.0`; nothing else changes.

## 3. Teammates' phones

API Setup → **To** → **Manage phone number list** → add each teammate's number. Each gets a
code in WhatsApp and enters it. Up to 5. Any country works. A number added but not confirmed
fails with error 131030 ("not in allowed list"). While on the test number, only these people can
use the bot: anyone else who links gets no reply.

## 4. The webhook, from your laptop

Meta only calls HTTPS. Compose's `tunnel` service is a Cloudflare quick tunnel (free, no
account, nothing to install) that gives the backend an https address, and the backend
points Meta at it by itself (`backend/app/tunnel.py`):

```bash
docker compose up -d backend
docker compose --profile tunnel up -d tunnel
docker compose logs tunnel | grep trycloudflare        # https://<random>.trycloudflare.com
```

**Once per Meta app** (whoever has the dashboard; it stays done, whatever the address):

1. Meta app → **WhatsApp → Configuration → Webhook → Edit**: callback URL
   `https://<random>.trycloudflare.com/whatsapp/webhook` (wait a minute after the tunnel
   starts, for the address to resolve), verify token = `WHATSAPP_VERIFY_TOKEN`. **Verify and
   save**, then under **Webhook fields** subscribe to **messages**.
2. Subscribe the app to the WhatsApp Business Account. Meta's test account comes subscribed
   only to Meta's own "WA DevX Webhook Events 1P App": the webhook verifies, and no message
   ever arrives, with no error anywhere. With the token (the account id is on API Setup):

   ```bash
   curl -X POST -H "Authorization: Bearer $WHATSAPP_TOKEN" \
     https://graph.facebook.com/v23.0/<WHATSAPP_BUSINESS_ACCOUNT_ID>/subscribed_apps   # {"success":true}
   ```

Optional, once per number: the bot's profile picture and About text
(`cd backend && uv run python dev/set_whatsapp_profile.py`). Its name stays "Test Number" on
the test number; save it in your contacts as Yardbird.

Then check everything from the backend:

```bash
docker compose exec backend python -m app.whatsapp --check
```

which prints `ok` or `!!` for the settings, the token (and when it expires), the number, where
the webhook points and whether it answers, the app's subscription and the reminder template.

**After that the address looks after itself.** Every minute the backend reads the tunnel's
address; when Meta's webhook points at an address that has stopped answering (two checks in a
row), it moves it to its own, with no dashboard. It never takes the webhook from a backend that
still answers, so a teammate's stack, or the cluster, keeps it while it is up: everyone shares
the one test number, and messages go to whichever backend has it. To take it on purpose:
`docker compose exec backend python -m app.whatsapp --set-webhook https://<address>`
(`--webhook` shows where it points). If Cloudflare drops the tunnel while it runs, the
backend's log says "does not reach this backend": `docker compose --profile tunnel restart
tunnel`, and the webhook follows within about two minutes. Keep the laptop awake while you use
it. (A `cloudflared tunnel --url http://localhost:8000` started by hand works too, without the
following: `--set-webhook` its address.)

**Check** from a teammate's phone: Profile → WhatsApp → Connect → Open WhatsApp → send the
`LINK` message → the page shows Connected and the phone gets "You're connected"; ask "free food
today" (needs llm-service on Vertex for real answers; without it the bot says AI is offline and
answers by keywords); press I'll go on a pick and see it in Saved; send `stop`, `start`, `help`,
`more`.

**Reminders without a template**: send the bot any message, RSVP I'll go to an event starting
in about 2 hours (or move one: `update events set start_time = now() + interval '110 minutes'
where id = ...`), then `docker compose --profile notify run --rm reminders`. Because the phone
wrote within 24 hours, the reminder is a free message with a Can't make it button.

## 5. On GKE, with a free tunnel

The cluster's Ingress is plain `http://<ip>`. `deploy-gke.sh tunnel` runs a Cloudflare quick
tunnel inside the cluster (`k8s/optional/tunnel.yaml`), so the whole app is also at
`https://<random>.trycloudflare.com`: the website, the webhook and the email's links.

1. Deploy as usual (`./k8s/deploy-gke.sh build && ./k8s/deploy-gke.sh apply`) and wait for
   `./k8s/deploy-gke.sh url`.
2. The secrets (added to the existing Secret; `read -rs` keeps them out of shell history):

   ```bash
   read -rs SMTP_PASSWORD; read -rs WHATSAPP_TOKEN; read -rs WHATSAPP_APP_SECRET; read -rs WHATSAPP_VERIFY_TOKEN
   kubectl -n yardbird patch secret yardbird-secrets --type merge -p "$(jq -n \
     --arg a "$SMTP_PASSWORD" --arg b "$WHATSAPP_TOKEN" --arg c "$WHATSAPP_APP_SECRET" --arg d "$WHATSAPP_VERIFY_TOKEN" \
     '{stringData: {SMTP_PASSWORD: $a, WHATSAPP_TOKEN: $b, WHATSAPP_APP_SECRET: $c, WHATSAPP_VERIFY_TOKEN: $d}}')"
   ```

3. The other settings, as a ConfigMap. Make it **before** the tunnel: the tunnel command adds
   its address to it, and re-running this command afterwards would drop that.

   ```bash
   kubectl -n yardbird create configmap yardbird-notify \
     --from-literal=SMTP_URL='smtps://yardbird.picks%40gmail.com@smtp.gmail.com:465' \
     --from-literal="EMAIL_FROM=Yardbird <yardbird.picks@gmail.com>" \
     --from-literal=WHATSAPP_PHONE_NUMBER_ID=1234567890123 \
     --from-literal=WHATSAPP_BUSINESS_NUMBER=15551234567 \
     --from-literal=WHATSAPP_BUSINESS_ACCOUNT_ID=1040840869061449 \
     --dry-run=client -o yaml | kubectl apply -f -
   ```

4. `./k8s/deploy-gke.sh tunnel`: starts the tunnel, waits for its address, writes it to the
   ConfigMap (`APP_URL`, `PUBLIC_API_URL`, and `TUNNEL_METRICS_URL`/`TUNNEL_IS_PUBLIC_URL` so
   the backend follows it), restarts the backend, points Meta's webhook at it (taking it from
   a laptop that has it) and runs `--check`. Step 4's once-per-app setup must be done; nothing
   else in Meta's dashboard. If the tunnel pod restarts (its liveness probe restarts it when
   Cloudflare drops the tunnel), the address changes and the backend follows within a few
   minutes: the email links, the event links in WhatsApp, and Meta's webhook. Emails sent
   before then keep the old address in their buttons.
5. **Check**: `kubectl -n yardbird exec deploy/backend -- python -m app.whatsapp --check`.
   The cluster has its own database, so sign up on the https address, turn on the email and
   link a phone there (a phone linked to a laptop's stack is not linked here); chat, and
   press I'll go on a pick. Send yourself a digest now with
   `kubectl -n yardbird create job --from=cronjob/digest digest-now` and
   `kubectl -n yardbird logs -f job/digest-now`, and tap a button in it (it opens the tunnel's
   `/email/action?...`). The digest then runs every morning at 7:30 New York time, the
   reminders every 15 minutes (`kubectl -n yardbird logs job/<a reminders job>`).
6. When the demo is over: `kubectl -n yardbird delete deploy/tunnel service/tunnel` (or destroy
   the cluster). A laptop's stack with its tunnel up then takes the webhook back by itself.

## 6. The reminder template (optional)

Reminders outside the 24-hour window need an approved template; inside it (the student
messaged the bot that day) they are free messages and need none. business.facebook.com →
**WhatsApp Manager → Message templates → Create template**:

- Category: **Utility**. Name: `event_reminder`. Language: **English (US)** (`en_US`).
- Body, exactly (the four numbers are filled in by the code):

  ```
  Reminder: you're going to {{1}}. It starts {{2}} at {{3}}.

  Details: {{4}}

  Can't go anymore? Tap the button below.
  ```

  Samples Meta asks for: `Jazz Night at the Sackler`, `today, 6–7:30 PM`, `Sackler Courtyard`,
  `https://yardbird.example.com/?event=123`.
- Buttons: **Quick reply**, text `Can't make it`.
- Submit. Approval takes minutes to a day. A different name or language goes in
  `WHATSAPP_REMINDER_TEMPLATE` / `WHATSAPP_TEMPLATE_LANG`.

Don't add anything promotional ("you might also like..."): Meta would reclassify it as
marketing, which US numbers never receive.

**Check**: as in step 4, but without messaging the bot first (or more than 24 hours after).
Error 132001 means the template is not approved yet (or the name or language differs).

## 7. A domain and Resend (for real users)

A Gmail sender is fine for a demo; for real users the email should come from a domain you
control, with SPF and DKIM, or it lands in spam at scale.

1. Buy a domain (Cloudflare Registrar or Porkbun are cheapest), e.g. `yardbird.app`. One
   domain covers both the email sender and the HTTPS address. Below, `yardbird.example.com`
   stands for it. Replies: set `EMAIL_REPLY_TO` to a team inbox, or turn on the registrar's
   free email forwarding (Cloudflare Email Routing).
2. Sign up at resend.com (free: 3,000 emails a month, 100 a day). **Domains → Add domain** →
   `yardbird.example.com`. Add the 3–4 DNS records it shows (SPF and MX on a `send`
   subdomain, a DKIM `resend._domainkey` TXT) and a DMARC record, `_dmarc` TXT
   `v=DMARC1; p=none;`. Wait until Resend says **Verified**.
3. **API Keys → Create** with "Sending access". Then:

   ```bash
   SMTP_URL=smtps://resend@smtp.resend.com:465
   SMTP_PASSWORD=re_xxxxxxxx
   EMAIL_FROM=Yardbird <picks@yardbird.example.com>
   EMAIL_REPLY_TO=your-team@gmail.com        # optional
   ```

Until the domain is verified, Resend sends only to the address you signed up with.

## 8. On GKE, with your domain

Replaces the tunnel with a fixed https address.

1. A static IP and the domain on it:

   ```bash
   gcloud compute addresses create yardbird-ip --global
   gcloud compute addresses describe yardbird-ip --global --format='value(address)'
   ```

   At your DNS host: an `A` record for `yardbird.example.com` → that address.

2. A Google-managed certificate. Save as `k8s/61-certificate.yaml` with your domain (it is
   per deployment, so keep it out of git or commit it once the domain is final):

   ```yaml
   apiVersion: networking.gke.io/v1
   kind: ManagedCertificate
   metadata:
     name: yardbird-cert
     namespace: yardbird
   spec:
     domains: [yardbird.example.com]
   ```

   and add two annotations to `k8s/60-ingress.yaml` under `metadata.annotations`:

   ```yaml
   kubernetes.io/ingress.global-static-ip-name: yardbird-ip
   networking.gke.io/managed-certificates: yardbird-cert
   ```

   The certificate turns Active up to an hour after DNS points at the IP
   (`kubectl -n yardbird describe managedcertificate yardbird-cert`).

3. Secrets as in step 5.2; the ConfigMap as in step 5.3 with the Resend values and
   `--from-literal=APP_URL=https://yardbird.example.com --from-literal=PUBLIC_API_URL=https://yardbird.example.com`.
   Delete the tunnel if it runs.
4. Deploy and restart: `./k8s/deploy-gke.sh build && ./k8s/deploy-gke.sh apply`, then
   `kubectl -n yardbird rollout restart deploy/backend` (env from a Secret or ConfigMap is read
   only at start).
5. In Meta, change the webhook to `https://yardbird.example.com/whatsapp/webhook` and verify.
   Check as in step 5.5.

## 9. Past the five test phones

For real users the bot needs a real number:

1. WhatsApp Manager → **Phone numbers → Add** a number that is not on any WhatsApp account
   (a new SIM or a virtual number that can receive an SMS or call). Choose a **display name**
   ("Yardbird"); Meta reviews it.
2. Add a **payment method** (WhatsApp Manager → Payment settings). Free replies within the
   24-hour window cost nothing; each Utility template (a reminder outside the window) costs a
   cent or two in the US.
3. **Business verification** (Business settings → Security center) raises the limit on
   conversations the business starts. It needs business documents, which is the slow part for
   a student project; until then the starting limit applies.
4. Recreate `event_reminder` on the real account if it was made on the test one, and update
   `WHATSAPP_PHONE_NUMBER_ID` and `WHATSAPP_BUSINESS_NUMBER`.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `digest` exits 2 | `SMTP_URL` unset or not `smtp://`, `smtp+starttls://` or `smtps://` |
| Summary `"errors": {"smtp_auth": 1}` | wrong `SMTP_PASSWORD` (Gmail: the app password, no spaces, 2-Step Verification on; Resend: the API key) |
| Email in spam | Gmail sender: expected now and then, mark it "Not spam"; Resend: the domain is not verified, or DMARC/SPF/DKIM records are missing |
| Email buttons open `localhost` | `APP_URL`/`PUBLIC_API_URL` not set for that deployment (on GKE, run `deploy-gke.sh tunnel`) |
| "This link has expired" | the email is over a week old, or `JWT_SECRET` differs between the digest job and the backend |
| Profile says WhatsApp isn't set up | one of `WHATSAPP_TOKEN`, `WHATSAPP_APP_SECRET`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_BUSINESS_NUMBER` is missing on the backend |
| Anything WhatsApp | `docker compose exec backend python -m app.whatsapp --check` (or `kubectl -n yardbird exec deploy/backend -- ...`) names what is wrong |
| Meta can't verify the webhook | wrong `WHATSAPP_VERIFY_TOKEN`, the URL is not HTTPS, the tunnel's address is new or not resolving yet (wait a minute), or `/whatsapp` is not routed (k8s Ingress) |
| Webhook verified, but no `POST /whatsapp/webhook` in the backend's log when you message the bot | the app is not subscribed to the WhatsApp Business Account (step 4, once per app) |
| Backend's log: "webhook stays at ..., where another backend answers" | a teammate's stack or the cluster has the test number; `--set-webhook` takes it |
| Backend's log: "the tunnel's address ... does not reach this backend" | Cloudflare dropped the quick tunnel: `docker compose --profile tunnel restart tunnel` (GKE restarts it by itself) |
| "This number isn't connected" though you linked it | the webhook points at another stack (each has its own database): `--webhook` shows which, `--set-webhook` moves it |
| Webhook 401 in the backend's log | `WHATSAPP_APP_SECRET` is not the app's secret |
| Graph error 190 in the backend's log | the token expired (the API Setup token lasts 24 hours): generate a new one |
| No reply on the phone; Graph error 131030 | the number is not in the test number's allowed list (step 3) |
| Reminder fails with 132001 | the template is not approved, or its name or language differs from the config |
| Reminder fails with 131047 | outside the 24-hour window with no template: message the bot first, or approve `event_reminder` |
