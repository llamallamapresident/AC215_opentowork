"""RSVP reminders over WhatsApp: a message before each event a student said I'll go to.

    python -m app.reminders              send what is due now (the cluster runs it every 15 minutes)
    python -m app.reminders --dry-run    list what is due, send nothing

Decision 0010. Only to students who linked WhatsApp and left reminders on
(users.whatsapp_reminders), only for Going (not Maybe, not a heart), never for an event
running for days (an exhibition has no moment to be reminded of), a called-off listing or a
hidden one. When:

    an event starting at 10 AM or later   two hours before (REMINDER_LEAD)
    one starting before 10 AM             at 8 PM the evening before (a 9 AM talk reminded at
                                          7 AM would wake people; one at 8 PM lets them plan)

and only while there is still time to go (until REMINDER_LAST_CALL before the start). An RSVP
made after its reminder time gets none: the student has only just decided. Each reminder is
logged in `notifications` under "<event id>@<start time>", so a rerun never repeats one and an
event that moves gets a fresh one.

Within WhatsApp's 24-hour customer service window (the student messaged the bot lately) the
reminder is an ordinary message with a Can't make it button, which costs nothing; outside it,
only an approved template may be sent: WHATSAPP_REMINDER_TEMPLATE, a Utility template (see
docs/notifications-setup.md for its exact text). Both say only what the student is going to:
anything promotional would make Meta class it as marketing, which US numbers never receive.

The run also forgets what the bot no longer needs (whatsapp.purge: conversations 24 hours
after the student's last message, old message ids, expired link codes).
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, time as clock_time, timedelta, timezone

import httpx

from . import assistant, db, notify, tunnel, whatsapp

log = logging.getLogger("yardbird.reminders")

REMINDER_LEAD = timedelta(hours=2)
EARLY_START_HOUR = 10          # events starting before this local hour ...
EVENING_BEFORE = clock_time(20, 0)  # ... are reminded at this local time the day before
REMINDER_LAST_CALL = timedelta(minutes=10)
LOOKAHEAD = timedelta(hours=16)     # how far ahead the query looks (covers 8 PM -> before 10 AM)

TEMPLATE = os.environ.get("WHATSAPP_REMINDER_TEMPLATE", "event_reminder")
TEMPLATE_LANG = os.environ.get("WHATSAPP_TEMPLATE_LANG", "en_US")

DUE_SQL = f"""
SELECT u.id AS user_id, u.whatsapp_number, u.whatsapp_last_inbound_at, r.updated_at AS rsvp_at,
       e.id, e.title, e.start_time, e.end_time, e.location_name, e.location_address, e.source_id,
       {db.CARD_TAGS_COLUMNS}
FROM rsvps r
JOIN users u ON u.id = r.user_id
JOIN events_effective e ON e.id = r.event_id
{db.CARD_TAGS_JOIN}
{db.CARD_GOING_COUNT_JOIN}
WHERE r.status = 'going'
  AND u.whatsapp_number IS NOT NULL AND u.whatsapp_reminders
  AND {db.VISIBLE}
  AND e.start_time > %(now)s AND e.start_time <= %(horizon)s
ORDER BY e.start_time, u.id
"""


def reminder_time(start: datetime) -> datetime:
    """When the reminder for an event starting at `start` is due (see the module doc)."""
    local = start.astimezone(notify.LOCAL_TZ)
    if local.hour < EARLY_START_HOUR:
        evening = datetime.combine(local.date() - timedelta(days=1), EVENING_BEFORE, tzinfo=notify.LOCAL_TZ)
        return evening.astimezone(timezone.utc)
    return start - REMINDER_LEAD


def ref_for(row: dict) -> str:
    return f"{row['id']}@{row['start_time'].astimezone(timezone.utc).isoformat(timespec='minutes')}"


def is_due(row: dict, now: datetime) -> bool:
    due = reminder_time(row["start_time"])
    return due <= now < row["start_time"] - REMINDER_LAST_CALL and row["rsvp_at"] <= due


def skip_reason(row: dict) -> str | None:
    """Why an event gets no reminder at all: it runs for days, or it was called off."""
    if notify.is_multi_day(row["start_time"], row.get("end_time")):
        return "multi_day"
    if assistant._is_called_off(row):
        return "called_off"
    return None


def when_words(row: dict, now: datetime) -> str:
    """'today, 6–7:30 PM', 'tomorrow, 9 AM': the template's second parameter."""
    text = notify.when_text(row["start_time"], row.get("end_time"), now)
    day, _, rest = text.partition(" · ")
    return f"{day[:1].lower() + day[1:] if day in ('Today', 'Tomorrow') else 'on ' + day}, {rest}" if rest else text


def place_words(row: dict) -> str:
    place = notify.place_text(row)
    return "online" if place == "Online" else (place or "the place on the event page")


def message_text(row: dict, now: datetime) -> str:
    """The free-form version (inside the service window), saying what the template says."""
    return (f"Reminder: you're going to *{whatsapp.cut(row['title'], 200)}*. It starts {when_words(row, now)} "
            f"at {place_words(row)}.\n\nDetails: {notify.event_url(row['id'])}")


def template_components(row: dict, now: datetime) -> list[dict]:
    """The template's body parameters (title, when, place, link) and its quick reply's payload."""
    def param(text: str) -> dict:
        # Template parameters may not hold newlines, tabs or runs of spaces.
        return {"type": "text", "text": " ".join(str(text).split())[:300]}
    return [
        {"type": "body", "parameters": [param(whatsapp.cut(row["title"], 200)), param(when_words(row, now)),
                                        param(place_words(row)), param(notify.event_url(row["id"]))]},
        {"type": "button", "sub_type": "quick_reply", "index": "0",
         "parameters": [{"type": "payload", "payload": f"cant:{row['id']}"}]},
    ]


def in_service_window(row: dict, now: datetime) -> bool:
    last = row.get("whatsapp_last_inbound_at")
    return last is not None and now - last < whatsapp.SERVICE_WINDOW - timedelta(minutes=5)


def send_one(client: httpx.Client, row: dict, now: datetime) -> str:
    """Send the reminder: free-form inside the service window, else the template. Returns
    the wamid. When Meta says the window has closed after all (131047), falls back to the
    template once."""
    if in_service_window(row, now):
        try:
            return whatsapp.send_buttons(client, row["whatsapp_number"], message_text(row, now),
                                         [(f"cant:{row['id']}", "Can't make it")])
        except whatsapp.WhatsAppError as exc:
            if exc.code != 131047:
                raise
    return whatsapp.send_template(client, row["whatsapp_number"], TEMPLATE, TEMPLATE_LANG,
                                  template_components(row, now))


def run(*, now: datetime | None = None, dry_run: bool = False, client: httpx.Client | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    started = time.perf_counter()
    summary = {"git_commit": os.environ.get("GIT_COMMIT") or "unknown", "at": now.isoformat(timespec="minutes"),
               "dry_run": dry_run, "due": 0, "sent": 0, "skipped": 0, "already_sent": 0, "failed": 0,
               "errors": {}, "purged": {}}
    with db.connect() as conn:
        rows = conn.execute(DUE_SQL, {"now": now, "horizon": now + LOOKAHEAD}).fetchall()
        if not dry_run:
            summary["purged"] = whatsapp.purge(conn, now)
    due = [r for r in rows if is_due(r, now)]
    summary["due"] = len(due)
    own_client = client is None
    client = client or whatsapp.graph_client()
    try:
        for row in due:
            ref = ref_for(row)
            with db.connect() as conn:
                if notify.already_sent(conn, row["user_id"], "reminder", ref):
                    summary["already_sent"] += 1
                    continue
                reason = skip_reason(row)
                if reason:
                    summary["skipped"] += 1
                    if not dry_run:
                        notify.record(conn, row["user_id"], "reminder", "whatsapp", ref, "skipped", error=reason)
                    continue
                if dry_run:
                    log.info("reminder due user=%s event=%s (dry run)", row["user_id"], row["id"])
                    summary["sent"] += 1
                    continue
                try:
                    wamid = send_one(client, row, now)
                except whatsapp.WhatsAppError as exc:
                    summary["failed"] += 1
                    summary["errors"][exc.kind] = summary["errors"].get(exc.kind, 0) + 1
                    log.warning("reminder user=%s event=%s not sent: %s (code %s)", row["user_id"], row["id"],
                                exc.kind, exc.code)
                    notify.record(conn, row["user_id"], "reminder", "whatsapp", ref, "failed",
                                  error=f"{exc.kind} {exc.code or ''}".strip())
                    continue
                notify.record(conn, row["user_id"], "reminder", "whatsapp", ref, "sent", provider_id=wamid or None)
                summary["sent"] += 1
                log.info("reminder sent user=%s event=%s", row["user_id"], row["id"])
    finally:
        if own_client:
            client.close()
    summary["ms"] = round((time.perf_counter() - started) * 1000)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="list what is due, send nothing")
    args = parser.parse_args(argv)
    notify.cli_logging("reminders")
    if not args.dry_run and not whatsapp.configured():
        # Not an error: a deployment without WhatsApp still runs the CronJob, and the purge.
        with db.connect() as conn:
            purged = whatsapp.purge(conn, datetime.now(timezone.utc))
        print(json.dumps({"configured": False, "purged": purged}))
        return 0
    tunnel.refresh_public_url()  # behind a quick tunnel on GKE, the event links' address as of now
    summary = run(dry_run=args.dry_run)
    print(json.dumps(summary, indent=2))
    attempted = summary["sent"] + summary["failed"]
    return 1 if attempted and not summary["sent"] else 0


if __name__ == "__main__":
    sys.exit(main())
