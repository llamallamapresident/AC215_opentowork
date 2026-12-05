# 0010 — Notifications: a daily email, a WhatsApp chatbot, and RSVP reminders on WhatsApp

- **Status:** Proposed (needs the team's sign-off, in the PR, on the 24-hour chat storage below)
- **Date:** 2026-11-28
- **Owner:** Daniel
- **Affects:** `backend/` (`app/digest.py`, `app/emails.py`, `app/mailer.py`, `app/notify.py`, `app/whatsapp.py`, `app/reminders.py`, `app/actions.py`, all new; `app/email_assets/`; `app/main.py` routes; `app/assistant.py` `PICKS_STORED_MAX`; migration 0024; `dev/fake_whatsapp.py`, `dev/make_email_art.py`), `contracts/openapi.yaml` (the `notifications` tag: `/me/notifications`, `/me/whatsapp/link`, `/me/whatsapp`, `/whatsapp/webhook`, `/email/*`), `frontend/` (`components/NotificationSettings.jsx` on `/profile`, `notify.js`, the mock), `docker-compose.yml` (Mailpit, `digest`, `reminders`, `fake-whatsapp`), `k8s/` (`59-notify.yaml`, the backend's env, two Ingress paths)
- **Supersedes:** nothing. Realises "WhatsApp reminders and a WhatsApp chatbot" from CLAUDE.md's post-MVP list.

## Context

Yardbird only reaches a student while they have it open. Two asks: a morning message with
picks for the day, and a way to ask what's on and be reminded of plans without opening the
app. WhatsApp was the first idea for all of it, and three facts about the WhatsApp Business
Platform decide where it fits:

1. A message the business starts needs a pre-approved template, and Meta classes templates.
   "Events you might like" is **marketing**, and since April 2025 Meta delivers no marketing
   template to US (+1) numbers, with no end date announced. Most of our students have US
   numbers, so a WhatsApp digest would not reach them.
2. **Utility** templates (about something the user already did, like an RSVP) and
   **authentication** templates still reach US numbers, as do free replies within 24 hours
   of the user's own message (the customer service window). So a chatbot (the student writes
   first) and RSVP reminders (utility) both work.
3. Going past five test numbers needs a real number, an approved display name and, for
   higher limits, business verification: paperwork outside our control.

Email has none of those limits and every account already has an address.

## Decisions

| | Decision |
|---|---|
| Channels | **Email** carries the daily picks; **WhatsApp** carries the chatbot and the RSVP reminders. Reminders are not emailed (the digest's "You're going" section is the morning look-ahead for everyone). |
| The daily email | Opt-in (`users.email_digest`, off by default), daily at 7:30 New York time (a CronJob with `timeZone`). Up to **five** picks plus the student's Going events of the next 7 days (five listed, the rest counted). A day with no picks and no plans sends nothing. |
| Five picks, one set | The email asks `assistant.daily_picks` for up to `PICKS_STORED_MAX` (5); the pop-up still shows at most `PICKS_MAX` (3) of the **same stored set**, so the two never disagree. A student who opened the pop-up before 7:30 already has that day's set of three, and the email sends those three rather than a different five. Without a model: Pecking Order's top, as the pop-up's fallback. |
| The email's buttons | I'll go, Interested and Not for me are signed links (`notify.make_link_token`: a JWT with `aud` "yardbird-email", so it is never a login and a login is never a link; a week for actions, a year for unsubscribe). **A GET only shows a page**; the decision needs its button pressed (a POST), because mail scanners (Outlook Safe Links, campus filters) open every link in an email. The write goes through `app/actions.py`, shared with the website's routes and the WhatsApp buttons, so the ranking totals move exactly as for a click in the app. |
| Unsubscribe | A link in the footer and the `List-Unsubscribe` / `List-Unsubscribe-Post` headers (RFC 8058 one-click), as Gmail and Yahoo require of bulk senders. |
| Email transport | SMTP only (`SMTP_URL`, `SMTP_PASSWORD`): Mailpit in compose, a Gmail account with an app password for the demo (free, no domain; 2026-12-04), Resend (or any provider's SMTP relay) with a domain in production. The provider is a URL, like the model behind `LLM_BASE_URL`. |
| Email HTML | Hand-built tables with inline styles (`app/emails.py`), in the brand colours, light with a dark version for clients that honour `prefers-color-scheme`. Events without an https photo show their category's poster, rendered once to PNG from the app's own art (`dev/make_email_art.py`). |
| Not ranking signals | Email clicks are decisions, recorded like any other, and nothing else: no open pixel, no click redirect, no new `POST /signals` surface. Revisit with data. |
| The chatbot | `POST /whatsapp/webhook` (signature checked against the app secret; answered 200 at once; handled after the response) calls **the same `assistant.ask`** Chat calls. Each pick is its own message with three reply buttons (I'll go, Interested, Not for me); "more" sends what the composer left. Commands: help, more, stop / start (reminders), unlink. |
| Linking a phone | `/profile` gets a six-character code (ten minutes) and opens `wa.me/<number>?text=LINK <code>`; the student sends it from the phone, which proves the number. No verification template, so it works on US numbers. One account per number (`users.whatsapp_number` unique). |
| **Storing what students typed** | Chat keeps its history in the browser; WhatsApp has none, so the server keeps the last six turns, the last plan and the leftovers (`whatsapp_conversations`), **deleted 24 hours after the student's last message** (the reminder job purges every 15 minutes; an expired row reads as empty before that). It is never logged. This is an exception to "nothing a student typed is stored", agreed for the chatbot only. |
| Reminders | For Going RSVPs of linked users with reminders on (`users.whatsapp_reminders`, on once linked): two hours before; for an event starting before 10 AM, at 8 PM the evening before. Not for events running for days, called-off or hidden ones, nor an RSVP made after its reminder time. Logged per `<event id>@<start time>`, so a rerun never repeats one and a moved event gets a new one. Inside the 24-hour service window it is a free message with a Can't make it button; outside it, the approved **Utility** template `event_reminder` (exact text in `docs/notifications-setup.md`); a 131047 (window closed) falls back to the template once. |
| The log | `notifications` (migration 0024): one row per (user, kind, ref) with status, the provider's message id or an error class. Never the message text. Meta's failed-delivery reports mark the row failed. |
| Off by default | Without SMTP the digest refuses to send (exit 2); without the WhatsApp secrets the webhook answers 503, `/profile` says WhatsApp isn't set up, and the reminder job only purges. Every k8s key is optional, so a cluster without them starts as before. |

## Consequences

- Students who never link WhatsApp get no timed reminder, only the morning email's list. Chosen
  deliberately to keep reminders on one channel.
- A WhatsApp digest for US numbers stays impossible while Meta's pause lasts; if it lifts, a
  digest adapter could reuse `digest.build` and the chatbot's pick messages.
- A domain is needed before either goes beyond a test: DKIM/SPF for email deliverability, and
  HTTPS for Meta's webhook (the Ingress is plain HTTP on an IP today). Until then (2026-12-04,
  for the final demo, so nothing is paid for): the email goes from a Gmail account, and a
  Cloudflare quick tunnel gives the app an `https://….trycloudflare.com` address
  (`deploy-gke.sh tunnel`, `k8s/optional/tunnel.yaml`), new each time it starts.
  Amended 2026-12-05, after the first run against Meta (WhatsApp on the test number: linking,
  questions, buttons and a reminder all worked; a quick tunnel died within a day): the backend
  follows the tunnel's address itself (`app/tunnel.py`, from cloudflared's `/quicktunnel`),
  moving Meta's webhook with a phone-number override (`python -m app.whatsapp --set-webhook`)
  only once the address Meta has stops answering, so a laptop and the cluster sharing the test
  number never take it from each other; on GKE the email links follow it too and a liveness
  probe restarts a dropped tunnel. Compose runs the tunnel as a service (`--profile tunnel`),
  so no one installs cloudflared. Meta's dashboard is needed once per app (the webhook, the
  `messages` field, and subscribing the app to the business account, which the test account
  lacked); `python -m app.whatsapp --check` reports each of these.
- Meta sees the chat: end-to-end encryption ends at the Cloud API. The opt-in text on `/profile`
  and this record say so.
- The 24-hour conversation table is new personal data; deleting an account cascades it.
