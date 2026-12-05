"""A user's decisions about an event, written one way wherever they are made.

The website's buttons (POST/DELETE /events/{id}/rsvp, POST /events/{id}/interaction), the
daily email's links (app/digest.py) and the WhatsApp buttons (app/whatsapp.py) all record
through here, so Pecking Order's totals move with every write (ranking.record_change, in
a savepoint: the totals are a cache, and a failure there must never lose what the user
did) and Saved, Social and the feed agree whichever surface the decision came from.

Each function returns False when there is no such event, and writes nothing then.
"""
import logging

from . import db, ranking

logger = logging.getLogger("yardbird.backend")


def _totals_follow(conn, user_id: int, event_id: int, before) -> None:
    """Pecking Order's totals follow the write just made (app/ranking.py). Inside a
    savepoint, so a failure here is logged and never loses the user's action: the
    totals are a cache, and `python -m app.ranking --rebuild` repairs them."""
    try:
        with conn.transaction():
            ranking.record_change(conn, user_id, event_id, before)
    except Exception:
        logger.exception("ranking totals not updated for user %s, event %s; run python -m app.ranking --rebuild",
                         user_id, event_id)


def rsvp(conn, user_id: int, event_id: int, status: str) -> bool:
    """Save the event as `going` (I'll go) or `interested` (Maybe)."""
    if not db.event_exists(conn, event_id):
        return False
    before = ranking.current_outcome(conn, user_id, event_id)
    db.set_rsvp(conn, user_id, event_id, status)
    _totals_follow(conn, user_id, event_id, before)
    return True


def cancel_rsvp(conn, user_id: int, event_id: int) -> bool:
    """Take the event off the user's list. Not an error when it was not on it."""
    if not db.event_exists(conn, event_id):
        return False
    before = ranking.current_outcome(conn, user_id, event_id)
    db.delete_rsvp(conn, user_id, event_id)
    _totals_follow(conn, user_id, event_id, before)
    return True


def interact(conn, user_id: int, event_id: int, action: str) -> bool:
    """Record `like` (the heart), `dislike` (Not for me) or `skip` (taking either back).
    Checked inside the same transaction as the insert, so the event cannot vanish
    between the two statements."""
    if not db.event_exists(conn, event_id):
        return False
    before = ranking.current_outcome(conn, user_id, event_id)
    conn.execute("INSERT INTO interactions (user_id, event_id, action) VALUES (%s, %s, %s)",
                 (user_id, event_id, action))
    _totals_follow(conn, user_id, event_id, before)
    return True
