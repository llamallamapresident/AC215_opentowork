"""What the daily email (app/digest.py), the WhatsApp bot (app/whatsapp.py) and the RSVP
reminders (app/reminders.py) share: where links point, the signed tokens in the email's
links, how an event's time and place are written, and the log of what was sent.

Decision 0010 (docs/decisions/0010-notifications.md). Config, all environment variables:

    APP_URL          the frontend's public address; every "open in Yardbird" link
                     (http://localhost:5173 in compose, https://<your domain> on GKE)
    PUBLIC_API_URL   the backend's public address, for the email's action links and art
                     (http://localhost:8000 in compose; on GKE the same as APP_URL, since
                     the Ingress routes /email to the backend). Defaults to APP_URL.

The log (`notifications`, migration 0024) keeps one row per (user, kind, ref): what was
sent, skipped or failed, with the provider's message id or an error's class. Never the
message: what Yardbird writes to a student stays out of the database and the logs, like
everything else they read or type.
"""
from __future__ import annotations

import logging
import os
import sys
from datetime import date, datetime, timedelta, timezone

import jwt

from . import security, tagging

LOCAL_TZ = tagging.LOCAL_TZ

APP_URL = os.environ.get("APP_URL", "http://localhost:5173").rstrip("/")
PUBLIC_API_URL = (os.environ.get("PUBLIC_API_URL") or APP_URL).rstrip("/")

# The `aud` of the email's link tokens. A login token has none, and PyJWT refuses a token
# with an audience when the decoder names none (security.user_id_from_token), so a link
# token can never be used as a bearer token, nor a bearer token as a link.
LINK_AUDIENCE = "yardbird-email"
# An action link is good for a week: the picks are a
# day's, and an old email's buttons should stop working before its events are long gone.
# Unsubscribing has to work from any old email (RFC 8058 expects it), so a year.
ACTION_TTL = timedelta(days=7)
UNSUBSCRIBE_TTL = timedelta(days=365)
LINK_ACTIONS = ("going", "like", "dislike")  # I'll go, the heart, Not for me: the pop-up's three


def cli_logging(tag: str) -> None:
    """Logging for a command-line job: "[tag] message" on stderr, once. The app's loggers get
    their handler here, before anything imports app.main, whose requestlog.configure() would
    otherwise add a second one and print every line twice."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter(f"[{tag}] %(message)s"))
    for name in ("yardbird", "app"):
        logger = logging.getLogger(name)
        logger.handlers = [handler]
        logger.setLevel(logging.INFO)
        logger.propagate = False
    logging.getLogger("httpx").setLevel(logging.WARNING)


def event_url(event_id: int) -> str:
    """The event in the app: Discover opens its panel from ?event=."""
    return f"{APP_URL}/?event={int(event_id)}"


def friend_names(card: dict) -> list[str]:
    """The usernames in a card's friends_going. Each entry is a Friend ({id, username}, the
    contract's shape); a bare username is accepted too."""
    names = []
    for f in card.get("friends_going") or []:
        name = f.get("username") if isinstance(f, dict) else f
        if isinstance(name, str) and name:
            names.append(name)
    return names


def make_link_token(user_id: int, action: str, event_id: int | None = None, *, now: datetime | None = None) -> str:
    """A signed token for one email link: who, what (an action in LINK_ACTIONS or
    "unsubscribe") and on which event."""
    now = now or datetime.now(timezone.utc)
    ttl = UNSUBSCRIBE_TTL if action == "unsubscribe" else ACTION_TTL
    payload = {"sub": str(user_id), "act": action, "aud": LINK_AUDIENCE, "iat": now, "exp": now + ttl}
    if event_id is not None:
        payload["evt"] = int(event_id)
    return jwt.encode(payload, security.JWT_SECRET, algorithm=security.JWT_ALGORITHM)


def read_link_token(token: str) -> dict | None:
    """{user_id, action, event_id} from a link token, or None when it is bad in any way
    (forged, expired, a login token, an unknown action, an action without its event)."""
    try:
        payload = jwt.decode(token, security.JWT_SECRET, algorithms=[security.JWT_ALGORITHM],
                             audience=LINK_AUDIENCE)
        user_id, action = int(payload["sub"]), payload["act"]
    except (jwt.InvalidTokenError, KeyError, TypeError, ValueError):
        return None
    event_id = payload.get("evt")
    if action == "unsubscribe":
        return {"user_id": user_id, "action": action, "event_id": None}
    if action not in LINK_ACTIONS or not isinstance(event_id, int):
        return None
    return {"user_id": user_id, "action": action, "event_id": event_id}


def action_url(user_id: int, action: str, event_id: int, *, now: datetime | None = None) -> str:
    return f"{PUBLIC_API_URL}/email/action?t={make_link_token(user_id, action, event_id, now=now)}"


def unsubscribe_url(user_id: int, *, now: datetime | None = None) -> str:
    return f"{PUBLIC_API_URL}/email/unsubscribe?t={make_link_token(user_id, 'unsubscribe', now=now)}"


# -- how an event's time and place are written ------------------------------------------
#
# The frontend's words (format.js compactTimeRange, eventSpan): "7:30–9 PM", "9 AM–2 PM",
# "7 PM" with no end; "Today", "Tomorrow", else "Fri Nov 20"; All day; a span over days as
# "Nov 20 – Dec 2". New York time, like everything Yardbird says about a day.

WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
WEEKDAYS_LONG = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
MONTHS_LONG = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
               "November", "December")
EN_DASH = "–"


def local_day(moment: datetime) -> date:
    return moment.astimezone(LOCAL_TZ).date()


def _clock_parts(moment: datetime) -> tuple[str, str]:
    local = moment.astimezone(LOCAL_TZ)
    hour = local.hour % 12 or 12
    text = f"{hour}" if local.minute == 0 else f"{hour}:{local.minute:02d}"
    return text, "AM" if local.hour < 12 else "PM"


def clock(moment: datetime) -> str:
    """'7 PM', '7:30 PM'."""
    text, half = _clock_parts(moment)
    return f"{text} {half}"


def time_range(start: datetime, end: datetime | None) -> str:
    """'7:30–9 PM', '9 AM–2 PM', or '7 PM' when there is no end after the start."""
    if end is None or end <= start:
        return clock(start)
    s, s_half = _clock_parts(start)
    e, e_half = _clock_parts(end)
    return f"{s}{EN_DASH}{e} {s_half}" if s_half == e_half else f"{s} {s_half}{EN_DASH}{e} {e_half}"


def short_day(day: date, today: date) -> str:
    """'Today', 'Tomorrow', or 'Fri Nov 20' (with the year when it is not this year's)."""
    offset = (day - today).days
    if offset == 0:
        return "Today"
    if offset == 1:
        return "Tomorrow"
    text = f"{WEEKDAYS[day.weekday()]} {MONTHS[day.month - 1]} {day.day}"
    return text if day.year == today.year else f"{text}, {day.year}"


def long_day(day: date) -> str:
    """'Friday, November 28'."""
    return f"{WEEKDAYS_LONG[day.weekday()]}, {MONTHS_LONG[day.month - 1]} {day.day}"


def _all_day(start: datetime, end: datetime | None) -> bool:
    if end is None:
        return False
    s, e = start.astimezone(LOCAL_TZ), end.astimezone(LOCAL_TZ)
    return s.hour == 0 and s.minute == 0 and ((e.hour == 23 and e.minute >= 59) or (e - s) >= timedelta(hours=24))


def _last_day(start: datetime, end: datetime | None) -> date:
    """The last calendar day the event is on; an end at exactly midnight belongs to the
    day before (the Gazette's all-day convention)."""
    if end is None or end <= start:
        return local_day(start)
    local_end = end.astimezone(LOCAL_TZ)
    if local_end.hour == 0 and local_end.minute == 0:
        local_end -= timedelta(minutes=1)
    return local_end.date()


def is_multi_day(start: datetime, end: datetime | None) -> bool:
    """format.js eventSpan's rule: the last day after the first and 20 hours or longer."""
    return end is not None and _last_day(start, end) > local_day(start) and (end - start) >= timedelta(hours=20)


def when_text(start: datetime, end: datetime | None, now: datetime) -> str:
    """'Today · 7:30–9 PM', 'Tomorrow · All day', 'Fri Nov 20 · 6 PM', 'Nov 20 – Dec 2'."""
    today = local_day(now)
    if is_multi_day(start, end):
        first, last = local_day(start), _last_day(start, end)
        return f"{MONTHS[first.month - 1]} {first.day} {EN_DASH} {MONTHS[last.month - 1]} {last.day}"
    day = short_day(local_day(start), today)
    return f"{day} · All day" if _all_day(start, end) else f"{day} · {time_range(start, end)}"


def place_text(row: dict) -> str:
    """Where it is, as the tiles write it: the venue, else the address; Online for an event
    tagged virtual with no place; '' when nothing is known."""
    name = (row.get("location_name") or "").strip()
    if name:
        return name
    address = (row.get("location_address") or "").strip()
    if address:
        return address
    tags = row.get("tags_json") or []
    return "Online" if any(t.get("slug") == "virtual" for t in tags if isinstance(t, dict)) else ""


# -- the log -----------------------------------------------------------------------------

def already_sent(conn, user_id: int, kind: str, ref: str) -> bool:
    """Whether this notification went out (or was deliberately skipped) already."""
    row = conn.execute("SELECT status FROM notifications WHERE user_id = %s AND kind = %s AND ref = %s",
                       (user_id, kind, ref)).fetchone()
    return row is not None and row["status"] in ("sent", "skipped")


def record(conn, user_id: int, kind: str, channel: str, ref: str, status: str, *,
           provider_id: str | None = None, error: str | None = None) -> None:
    """Upsert the outcome. A failed row is overwritten by the next try's outcome."""
    conn.execute(
        """
        INSERT INTO notifications (user_id, kind, channel, ref, status, provider_id, error)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (user_id, kind, ref) DO UPDATE SET
            channel = EXCLUDED.channel, status = EXCLUDED.status, provider_id = EXCLUDED.provider_id,
            error = EXCLUDED.error, updated_at = now()
        """,
        (user_id, kind, channel, ref, status, provider_id, error),
    )
