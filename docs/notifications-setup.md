# Notifications: setup

The daily email and WhatsApp (the chatbot and RSVP reminders) are built and tested against
fakes; what is left needs accounts, a domain and phones. This is the checklist, in order.
Why it is built this way: `docs/decisions/0010-notifications.md`.

| Step | Needs | Time |
|---|---|---|
| 0. Try it locally | nothing | 10 min |
| 1. A domain | a card (~$10–15 a year) | 15 min + DNS |
| 2. Resend (email) | the domain | 20 min |
| 3. Meta app and test number | a Facebook account, a phone | 30 min |
| 4. Teammates' phones | up to 5 people with WhatsApp | 2 min each |
| 5. The webhook (dev) | step 3, `cloudflared` | 10 min |
| 6. The reminder template | step 3 | 10 min + Meta's review |
| 7. On GKE, with HTTPS | steps 1–6 | 1 hour + certificate wait |
| 8. Past five phones | Meta's paperwork | days |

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
step 3.

Previews without sending: `DIGEST_ARGS="--dry-run --out /tmp/out" docker compose --profile notify run --rm digest`.

## 1. A domain

Buy one (Cloudflare Registrar or Porkbun are cheapest), e.g. `yardbird.app`. You need control of
its DNS, which is why `@g.harvard.edu` or `@gmail.com` cannot be the sender. One domain covers
both the email sender and the HTTPS address Meta needs. Below, `yardbird.example.com` stands
for it.

Replies: either set `EMAIL_REPLY_TO` to a team inbox, or turn on the registrar's free email
forwarding (Cloudflare Email Routing) so `hello@yourdomain` reaches someone.

## 2. Resend (email)

1. Sign up at resend.com with any address (that is only your login). Free: 3,000 emails a
   month, 100 a day.
2. **Domains → Add domain** → `yardbird.example.com` (or a subdomain like `mail.yardbird.example.com`).
   Resend shows 3–4 DNS records (SPF and MX on a `send` subdomain, a DKIM `resend._domainkey`
   TXT). Add them at your DNS host exactly as shown. Also add a DMARC record:
   `_dmarc` TXT `v=DMARC1; p=none;`. Wait until Resend says **Verified** (minutes to an hour).
3. **API Keys → Create** with "Sending access". Copy it once.
4. Root `.env`:

   ```bash
   SMTP_URL=smtps://resend@smtp.resend.com:465
   SMTP_PASSWORD=re_xxxxxxxx
   EMAIL_FROM=Yardbird <picks@yardbird.example.com>
   EMAIL_REPLY_TO=your-team@gmail.com        # optional
   ```

5. Send yourself one: `docker compose up -d backend`, turn the email on in Profile, then
   `DIGEST_ARGS="--user <your id> --force" docker compose --profile notify run --rm digest`
   (your id: `docker compose exec postgres psql -U yardbird -c "select id, email from users"`).
6. **Check**: it lands in the inbox, not spam, at a `@g.harvard.edu` and a Gmail address; it
   looks right in Gmail (web and phone), Apple Mail and Outlook; Unsubscribe (the client's own
   button too) turns it off. Locally its links point at `localhost`, so the buttons work only on
   your machine; on GKE they point at the domain (step 7).

Until the domain is verified, Resend sends only to the address you signed up with.

## 3. Meta app and test number

1. developers.facebook.com → log in with Facebook → register as a developer (verifies your phone).
2. **My Apps → Create app** → use case "Other" → type **Business** → name it "Yardbird".
3. Add the **WhatsApp** product. Meta creates a test business account and a **test number**
   (free, no payment method, sends to at most 5 numbers).
4. **WhatsApp → API Setup** shows the **Phone number ID** (a long number, not the phone
   number) and the test number itself. Note both.
5. A **permanent token** (the one on API Setup expires in 24 hours):
   business.facebook.com → **Settings → Users → System users → Add** (Admin) → **Add assets**:
   the Yardbird app (full control) and the WhatsApp account (full control) → **Generate token**
   for the app, permissions `whatsapp_business_messaging` and `whatsapp_business_management`,
   expiry "Never". Copy it once.
6. **App settings → Basic → App secret** → Show. Copy it.
7. Make up a verify token: `openssl rand -hex 16`.
8. Root `.env` (no `WHATSAPP_API_BASE`: the default is Meta's):

   ```bash
   WHATSAPP_TOKEN=EAAG...                  # the system user's token
   WHATSAPP_APP_SECRET=abc123...
   WHATSAPP_VERIFY_TOKEN=<the hex you made>
   WHATSAPP_PHONE_NUMBER_ID=1234567890123
   WHATSAPP_BUSINESS_NUMBER=15551234567    # the test number, digits with country code
   ```

The code calls Graph API v23.0. If Meta's dashboard shows a newer version and v23.0 is ever
retired, set `WHATSAPP_API_BASE=https://graph.facebook.com/vXX.0`; nothing else changes.

## 4. Teammates' phones

API Setup → **To** → **Manage phone number list** → add each teammate's number. Each gets a
code in WhatsApp and enters it. Up to 5. Any country works. A number added but not confirmed
fails with error 131030 ("not in allowed list"). While on the test number, only these people can
use the bot: anyone else who links gets no reply.

## 5. The webhook (development)

Meta only calls HTTPS. Until step 7, a tunnel to your laptop:

```bash
brew install cloudflared
docker compose up -d backend
cloudflared tunnel --url http://localhost:8000       # prints https://<random>.trycloudflare.com
```

Meta app → **WhatsApp → Configuration → Webhook → Edit**: callback URL
`https://<random>.trycloudflare.com/whatsapp/webhook`, verify token = `WHATSAPP_VERIFY_TOKEN`.
**Verify and save**, then under **Webhook fields** subscribe to **messages**. (The tunnel's
address changes every run; paste the new one each time, or use step 7's domain.)

**Check** from a teammate's phone: Profile → WhatsApp → Connect → Open WhatsApp → send the
`LINK` message → the page shows Connected and the phone gets "You're connected"; ask "free food
today" (needs llm-service on Vertex for real answers; without it the bot says AI is offline and
answers by keywords); press I'll go on a pick and see it in Saved; send `stop`, `start`, `help`,
`more`.

## 6. The reminder template

Reminders outside the 24-hour window need an approved template. business.facebook.com →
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

**Check**: RSVP I'll go to an event starting in about 2 hours (or move one: `update events set
start_time = now() + interval '110 minutes' where id = ...`), then
`docker compose --profile notify run --rm reminders`. If the phone messaged the bot within 24
hours you get a plain message with a button; otherwise the template. Error 132001 means the
template is not approved yet (or the name or language differs).

## 7. On GKE, with HTTPS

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

3. The secrets (added to the existing Secret; `read -rs` keeps them out of shell history):

   ```bash
   read -rs SMTP_PASSWORD; read -rs WHATSAPP_TOKEN; read -rs WHATSAPP_APP_SECRET; read -rs WHATSAPP_VERIFY_TOKEN
   kubectl -n yardbird patch secret yardbird-secrets --type merge -p "$(jq -n \
     --arg a "$SMTP_PASSWORD" --arg b "$WHATSAPP_TOKEN" --arg c "$WHATSAPP_APP_SECRET" --arg d "$WHATSAPP_VERIFY_TOKEN" \
     '{stringData: {SMTP_PASSWORD: $a, WHATSAPP_TOKEN: $b, WHATSAPP_APP_SECRET: $c, WHATSAPP_VERIFY_TOKEN: $d}}')"
   ```

4. The non-secret settings, as a ConfigMap (made by command, like the Secret, so
   `kubectl apply -f k8s/` never blanks it):

   ```bash
   kubectl -n yardbird create configmap yardbird-notify \
     --from-literal=APP_URL=https://yardbird.example.com \
     --from-literal=PUBLIC_API_URL=https://yardbird.example.com \
     --from-literal=SMTP_URL=smtps://resend@smtp.resend.com:465 \
     --from-literal="EMAIL_FROM=Yardbird <picks@yardbird.example.com>" \
     --from-literal=EMAIL_REPLY_TO=your-team@gmail.com \
     --from-literal=WHATSAPP_PHONE_NUMBER_ID=1234567890123 \
     --from-literal=WHATSAPP_BUSINESS_NUMBER=15551234567 \
     --dry-run=client -o yaml | kubectl apply -f -
   ```

5. Deploy and restart: `./k8s/deploy-gke.sh build && ./k8s/deploy-gke.sh apply`, then
   `kubectl -n yardbird rollout restart deploy/backend` (env from a Secret or ConfigMap is read
   only at start).
6. In Meta, change the webhook to `https://yardbird.example.com/whatsapp/webhook` (step 5's
   screen) and verify.
7. **Check**: open `https://yardbird.example.com`; send yourself a digest now with
   `kubectl -n yardbird create job --from=cronjob/digest digest-now` and
   `kubectl -n yardbird logs -f job/digest-now`; tap a button in the email (it opens
   `https://yardbird.example.com/email/action?...`); link a phone and chat; watch a reminder
   (`kubectl -n yardbird logs job/<a reminders job>`). The digest then runs every morning at
   7:30 New York time, the reminders every 15 minutes.

## 8. Past the five test phones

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
| Summary `"errors": {"smtp_auth": 1}` | wrong `SMTP_PASSWORD` (the Resend API key) |
| Email in spam | the domain is not verified in Resend, or DMARC/SPF/DKIM records are missing |
| Email buttons open `localhost` | `APP_URL`/`PUBLIC_API_URL` not set for that deployment |
| "This link has expired" | the email is over a week old, or `JWT_SECRET` differs between the digest job and the backend |
| Profile says WhatsApp isn't set up | one of `WHATSAPP_TOKEN`, `WHATSAPP_APP_SECRET`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_BUSINESS_NUMBER` is missing on the backend |
| Meta can't verify the webhook | wrong `WHATSAPP_VERIFY_TOKEN`, the URL is not HTTPS, or `/whatsapp` is not routed (k8s Ingress) |
| Webhook 401 in the backend's log | `WHATSAPP_APP_SECRET` is not the app's secret |
| No reply on the phone; Graph error 131030 | the number is not in the test number's allowed list (step 4) |
| Reminder fails with 132001 | the template is not approved, or its name or language differs from the config |
| Reminder fails with 131047 | outside the 24-hour window with no template: approve `event_reminder` |
