"""The daily email: up to five picks and the events the student is going to.

    python -m app.digest                 every opted-in user (users.email_digest), once a day
    python -m app.digest --user 12       one user, now
    python -m app.digest --dry-run --out /tmp/digests
                                         build and render, write each email as .html/.txt
                                         there, send and store nothing (the whole run is
                                         rolled back, picks included)
    python -m app.digest --force         send again to users already sent today

Compose runs it on demand (`docker compose run --rm digest`); the cluster runs it every
morning at 7:30 New York time (k8s/59-notify.yaml). Decision 0010.

Per user: today's daily picks (assistant.daily_picks, asked for PICKS_STORED_MAX: the same
stored set the pop-up shows the first three of, so the two never disagree; without a
model, Pecking Order's top, as the pop-up's fallback), then their Going events of the next
DIGEST_PLAN_DAYS. Nothing to say (no picks and no plans) sends nothing that day: an empty
email teaches people to ignore the full ones. Each send is logged in `notifications`
(kind digest, ref the New York day), so a rerun never sends twice.

Email clicks are not ranking signals (decision 0010): the buttons are decisions, written
through app/actions.py exactly as the website's are, and nothing else is tracked. No open
pixel, no click redirect.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from . import assistant, db, emails, mailer, notify, ranking, tunnel

log = logging.getLogger("yardbird.digest")

DIGEST_PLAN_DAYS = 7     # "You're going": Going RSVPs starting within this many days (or under way)
DIGEST_PLANS_SHOWN = 5   # ... at most this many listed, the rest counted


@dataclass
class Digest:
    """One student's email for one day, before rendering."""
    user_id: int
    email: str
    username: str
    now: datetime
    picks: list[dict] = field(default_factory=list)    # AskPick: {event (EventCard), why, via}
    plans: list[dict] = field(default_factory=list)    # EventCard, soonest first
    more_plans: int = 0                                # Going events past the ones listed
    mode: str | None = None                            # the picks' mode: "ai" or "fallback"
    personalized: bool = False

    @property
    def empty(self) -> bool:
        return not self.picks and not self.plans


def _card(row: dict) -> dict:
    from .main import to_event_card  # late: main imports the modules this one imports
    return to_event_card(row)


def going_plans(conn, user_id: int, now: datetime) -> tuple[list[dict], int]:
    """The student's Going events that start within DIGEST_PLAN_DAYS or are under way,
    soonest first, as cards: the first DIGEST_PLANS_SHOWN and how many more there are."""
    horizon = now + timedelta(days=DIGEST_PLAN_DAYS)
    rows = [r for r in db.my_plan_rows(conn, user_id)
            if r.get("rsvp_status") == "going" and r["start_time"] < horizon]
    return [_card(r) for r in rows[:DIGEST_PLANS_SHOWN]], max(0, len(rows) - DIGEST_PLANS_SHOWN)


def build(conn, client, user: dict, now: datetime) -> Digest:
    """Today's digest for `user` (a users row with id, email, username)."""
    picks = assistant.daily_picks(conn, client, user["id"], count=assistant.PICKS_STORED_MAX, now=now)
    plans, more = going_plans(conn, user["id"], now)
    return Digest(user_id=user["id"], email=user["email"], username=user["username"], now=now,
                  picks=picks["picks"], plans=plans, more_plans=more, mode=picks["mode"],
                  personalized=bool(picks["personalized"]))


def compose(digest: Digest):
    """The digest as an email message, with its unsubscribe header."""
    rendered = emails.render_digest(digest)
    return mailer.build_message(to=digest.email, subject=rendered.subject, text=rendered.text,
                                html=rendered.html, images=rendered.images, inline_domain=emails.INLINE_DOMAIN,
                                unsubscribe=notify.unsubscribe_url(digest.user_id, now=digest.now))


DIGEST_USERS_SQL = """
SELECT id, email, username FROM users
WHERE email_digest AND (%(user_id)s::int IS NULL OR id = %(user_id)s::int)
ORDER BY id
"""


def run(*, user_id: int | None = None, dry_run: bool = False, force: bool = False, out: Path | None = None,
        now: datetime | None = None, client: httpx.Client | None = None, mail: mailer.Mailer | None = None) -> dict:
    """Send (or, dry, render) today's digest to every opted-in user, or to `user_id`
    whether or not they opted in. One transaction per user, so one failure costs one
    email. Returns the run's summary."""
    now = now or datetime.now(timezone.utc)
    day = notify.local_day(now).isoformat()
    started = time.perf_counter()
    summary = {"git_commit": os.environ.get("GIT_COMMIT") or "unknown", "day": day, "dry_run": dry_run,
               "users": 0, "sent": 0, "skipped_nothing": 0, "already_sent": 0, "failed": 0,
               "picks_ai": 0, "picks_fallback": 0, "errors": {}}
    with db.connect() as conn:
        if user_id is not None:
            users = conn.execute("SELECT id, email, username FROM users WHERE id = %s", (user_id,)).fetchall()
        else:
            users = conn.execute(DIGEST_USERS_SQL, {"user_id": None}).fetchall()
    summary["users"] = len(users)
    if out:
        out.mkdir(parents=True, exist_ok=True)

    own_client = client is None
    client = client or httpx.Client()
    own_mail = mail is None and not dry_run
    mail = mail or (None if dry_run else mailer.Mailer())
    try:
        for user in users:
            _one(user, now=now, day=day, dry_run=dry_run, force=force, out=out, client=client, mail=mail,
                 summary=summary)
    finally:
        if own_client:
            client.close()
        if own_mail and mail is not None:
            mail.close()
    summary["ms"] = round((time.perf_counter() - started) * 1000)
    return summary


def _one(user: dict, *, now, day, dry_run, force, out, client, mail, summary) -> None:
    with db.connect() as conn:
        if not dry_run and not force and notify.already_sent(conn, user["id"], "digest", day):
            summary["already_sent"] += 1
            return
        try:
            digest = build(conn, client, user, now)
        except Exception:
            log.exception("digest for user %s could not be built", user["id"])
            conn.rollback()
            summary["failed"] += 1
            summary["errors"]["build"] = summary["errors"].get("build", 0) + 1
            if not dry_run:
                with db.connect() as log_conn:
                    notify.record(log_conn, user["id"], "digest", "email", day, "failed", error="build")
            return
        if digest.picks:
            summary["picks_ai" if digest.mode == "ai" else "picks_fallback"] += 1
        if digest.empty:
            summary["skipped_nothing"] += 1
            log.info("digest user=%s skipped: no picks and no plans", user["id"])
            if dry_run:
                conn.rollback()
            else:
                notify.record(conn, user["id"], "digest", "email", day, "skipped", error="nothing")
            return
        message = compose(digest)
        if dry_run:
            if out:
                rendered = emails.render_digest(digest)
                # A browser cannot resolve cid: pictures, so the preview links the copies beside it.
                for name, data in rendered.images.items():
                    (out / name).write_bytes(data)
                preview = emails.INLINE_RE.sub(lambda m: m.group(1), rendered.html)
                (out / f"digest-{user['id']}.html").write_text(preview, encoding="utf-8")
                (out / f"digest-{user['id']}.txt").write_text(f"Subject: {rendered.subject}\n\n{rendered.text}",
                                                              encoding="utf-8")
            summary["sent"] += 1
            log.info("digest user=%s rendered (dry run): picks=%d plans=%d", user["id"], len(digest.picks),
                     len(digest.plans))
            conn.rollback()  # the picks daily_picks stored, too: a dry run leaves no trace
            return
        # The picks are committed before the send, so the pop-up shows the same set even if
        # the send fails and is retried later.
        conn.commit()
        try:
            message_id = mail.send(message)
        except mailer.MailError as exc:
            summary["failed"] += 1
            summary["errors"][exc.kind] = summary["errors"].get(exc.kind, 0) + 1
            log.warning("digest user=%s not sent: %s", user["id"], exc.kind)
            notify.record(conn, user["id"], "digest", "email", day, "failed", error=exc.kind)
            return
        notify.record(conn, user["id"], "digest", "email", day, "sent", provider_id=message_id)
        summary["sent"] += 1
        log.info("digest user=%s sent: picks=%d mode=%s plans=%d", user["id"], len(digest.picks), digest.mode,
                 len(digest.plans))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--user", type=int, default=None, help="one user, opted in or not")
    parser.add_argument("--dry-run", action="store_true", help="build and render, send and store nothing")
    parser.add_argument("--out", type=Path, default=None, help="with --dry-run: write each email here")
    parser.add_argument("--force", action="store_true", help="send even to users already sent today")
    args = parser.parse_args(argv)

    notify.cli_logging("digest")
    if not args.dry_run and not mailer.configured():
        log.error("SMTP_URL is not set (or not an smtp://, smtp+starttls:// or smtps:// URL): nothing can be "
                  "sent. Use --dry-run --out DIR to preview.")
        return 2
    ranking.source_label("manual")  # warm the label cache before the first email, not inside it
    tunnel.refresh_public_url()      # behind a quick tunnel on GKE, its address as of now
    summary = run(user_id=args.user, dry_run=args.dry_run, force=args.force, out=args.out)
    print(json.dumps(summary, indent=2))
    # Non-zero only when every attempted send failed, so one bad address does not fail a scheduled run.
    attempted = summary["sent"] + summary["failed"]
    return 1 if attempted and not summary["sent"] else 0


if __name__ == "__main__":
    sys.exit(main())
