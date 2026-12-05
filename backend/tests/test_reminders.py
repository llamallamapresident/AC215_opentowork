"""RSVP reminders over WhatsApp (app/reminders.py): who gets one, when, in which shape, and
never twice. The Graph API is test_whatsapp's fake."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app import db, notify, reminders, whatsapp
from test_whatsapp import FakeMeta, forget_numbers, link, meta, number  # noqa: F401  (fixtures)

NY = notify.LOCAL_TZ


def test_when_a_reminder_is_due():
    six_pm = datetime(2026, 12, 3, 18, tzinfo=NY)
    assert reminders.reminder_time(six_pm) == six_pm - timedelta(hours=2)
    ten_am = datetime(2026, 12, 3, 10, tzinfo=NY)
    assert reminders.reminder_time(ten_am) == datetime(2026, 12, 3, 8, tzinfo=NY)
    nine_am = datetime(2026, 12, 3, 9, tzinfo=NY)
    assert reminders.reminder_time(nine_am) == datetime(2026, 12, 2, 20, tzinfo=NY)
    # Across a daylight saving change: still 8 PM on the wall clock.
    after_dst = datetime(2027, 3, 14, 8, tzinfo=NY)
    assert reminders.reminder_time(after_dst).astimezone(NY).hour == 20


def test_the_words_of_when():
    now = datetime(2026, 12, 3, 15, tzinfo=timezone.utc)  # 10 AM in New York
    row = {"start_time": datetime(2026, 12, 3, 18, tzinfo=NY), "end_time": datetime(2026, 12, 3, 19, 30, tzinfo=NY)}
    assert reminders.when_words(row, now) == "today, 6–7:30 PM"
    row = {"start_time": datetime(2026, 12, 4, 9, tzinfo=NY), "end_time": None}
    assert reminders.when_words(row, now) == "tomorrow, 9 AM"
    row = {"start_time": datetime(2026, 12, 7, 9, tzinfo=NY), "end_time": None}
    assert reminders.when_words(row, now) == "on Mon Dec 7, 9 AM"


@pytest.fixture
def event_at():
    ids = []

    def make(start: datetime, *, title="Jazz night", hours=2.0, place="Sackler Courtyard") -> int:
        record = {"source_id": "test_source", "external_id": f"rem-{uuid.uuid4().hex[:10]}",
                  "source_url": "https://example.edu/e", "title": title, "start_time": start.isoformat(),
                  "end_time": (start + timedelta(hours=hours)).isoformat(),
                  "extracted_at": datetime.now(timezone.utc).isoformat(), "location": {"name": place}}
        with db.connect() as conn:
            event_id, _ = db.upsert_event_with_id(conn, record)
        ids.append(event_id)
        return event_id
    yield make
    with db.connect() as conn:
        conn.execute("DELETE FROM notifications WHERE kind = 'reminder' AND ref LIKE ANY(%s)",
                     ([f"{i}@%" for i in ids],))
        conn.execute("DELETE FROM events WHERE id = ANY(%s)", (ids,))


def going(client, auth, event_id, *, at: datetime | None = None, status="going"):
    assert client.post(f"/events/{event_id}/rsvp", json={"status": status}, headers=auth).status_code == 204
    if at is not None:
        with db.connect() as conn:
            conn.execute("UPDATE rsvps SET updated_at = %s WHERE event_id = %s", (at, event_id))


def mine(meta, number):
    return [m for m in meta.sent if m["to"] == number.lstrip("+")]


def outside_window(client, auth):
    with db.connect() as conn:
        conn.execute("UPDATE users SET whatsapp_last_inbound_at = now() - interval '3 days' "
                     "WHERE id = (SELECT id FROM users WHERE email = %s)",
                     (client.get("/me", headers=auth).json()["email"],))


def test_a_due_reminder_goes_out_once_as_the_template(client, auth, meta, number, event_at):
    link(client, auth, number)
    outside_window(client, auth)
    now = datetime.now(timezone.utc)
    event_id = event_at(now + timedelta(hours=1, minutes=50))
    going(client, auth, event_id, at=now - timedelta(days=1))
    meta.sent.clear()

    summary = reminders.run(now=now, client=meta.client())
    sent = mine(meta, number)
    assert len(sent) == 1 and summary["sent"] >= 1
    template = sent[0]["template"]
    assert sent[0]["type"] == "template" and template["name"] == reminders.TEMPLATE
    assert template["language"]["code"] == reminders.TEMPLATE_LANG
    body, button = template["components"]
    params = [p["text"] for p in body["parameters"]]
    assert params[0] == "Jazz night" and params[2] == "Sackler Courtyard"
    assert params[1].startswith(("today, ", "tomorrow, ")) and params[3] == notify.event_url(event_id)
    assert all("\n" not in p and "  " not in p for p in params)
    assert button == {"type": "button", "sub_type": "quick_reply", "index": "0",
                      "parameters": [{"type": "payload", "payload": f"cant:{event_id}"}]}
    # Never twice.
    reminders.run(now=now + timedelta(minutes=15), client=meta.client())
    assert len(mine(meta, number)) == 1
    with db.connect() as conn:
        row = conn.execute("SELECT status, channel, provider_id FROM notifications WHERE kind = 'reminder' "
                           "AND ref LIKE %s", (f"{event_id}@%",)).fetchone()
    assert row["status"] == "sent" and row["channel"] == "whatsapp" and row["provider_id"].startswith("wamid.")


def test_inside_the_service_window_it_is_a_free_message_with_a_button(client, auth, meta, number, event_at):
    link(client, auth, number)  # linking counts as a message from the student just now
    now = datetime.now(timezone.utc)
    event_id = event_at(now + timedelta(hours=1, minutes=30))
    going(client, auth, event_id, at=now - timedelta(days=1))
    meta.sent.clear()
    reminders.run(now=now, client=meta.client())
    (sent,) = mine(meta, number)
    assert sent["type"] == "interactive"
    assert sent["interactive"]["body"]["text"].startswith("Reminder: you're going to *Jazz night*")
    assert sent["interactive"]["action"]["buttons"] == [{"type": "reply", "reply": {"id": f"cant:{event_id}",
                                                                                     "title": "Can't make it"}}]


def test_a_closed_window_falls_back_to_the_template(client, auth, meta, number, event_at):
    link(client, auth, number)
    now = datetime.now(timezone.utc)
    event_id = event_at(now + timedelta(hours=1, minutes=30))
    going(client, auth, event_id, at=now - timedelta(days=1))
    meta.sent.clear()
    meta.fail["interactive"] = (400, 131047)
    reminders.run(now=now, client=meta.client())
    assert [m["type"] for m in mine(meta, number)] == ["interactive", "template"]


def test_who_gets_none(client, auth, other_auth, meta, number, event_at):
    link(client, auth, number)
    now = datetime.now(timezone.utc)
    soon = now + timedelta(hours=1, minutes=40)
    # Not due yet at any hour: its reminder is at least 2 hours before it, at most 14 (8 PM
    # before a 9:59 AM start), so 15 hours out stays ahead of it and inside the lookahead.
    too_early = event_at(now + timedelta(hours=15))
    decided_late = event_at(soon, title="Decided late")                    # RSVP after its reminder time
    maybe = event_at(soon, title="Only a maybe")
    festival = event_at(soon, title="Three-day festival", hours=72)       # runs for days
    called_off = event_at(soon, title="Cancelled: Jazz night")
    hidden = event_at(soon, title="Hidden")
    starting = event_at(now + timedelta(minutes=5), title="Starting now")  # past the last call
    for event_id in (too_early, decided_late, festival, called_off, hidden, starting):
        going(client, auth, event_id, at=now - timedelta(days=1))
    going(client, auth, maybe, at=now - timedelta(days=1), status="interested")
    going(client, auth, decided_late, at=now - timedelta(minutes=5))
    with db.connect() as conn:
        conn.execute("UPDATE events SET hidden = true WHERE id = %s", (hidden,))
    meta.sent.clear()
    summary = reminders.run(now=now, client=meta.client())
    assert mine(meta, number) == []
    with db.connect() as conn:
        skipped = {r["ref"].split("@")[0]: r["error"] for r in conn.execute(
            "SELECT ref, error FROM notifications WHERE kind = 'reminder' AND status = 'skipped' AND ref LIKE ANY(%s)",
            ([f"{festival}@%", f"{called_off}@%"],)).fetchall()}
    assert skipped == {str(festival): "multi_day", str(called_off): "called_off"}
    assert summary["failed"] == 0


def test_reminders_off_or_unlinked_get_none(client, auth, meta, number, event_at):
    link(client, auth, number)
    now = datetime.now(timezone.utc)
    event_id = event_at(now + timedelta(hours=1, minutes=40))
    going(client, auth, event_id, at=now - timedelta(days=1))
    client.put("/me/notifications", json={"whatsapp_reminders": False}, headers=auth)
    meta.sent.clear()
    reminders.run(now=now, client=meta.client())
    assert mine(meta, number) == []
    client.put("/me/notifications", json={"whatsapp_reminders": True}, headers=auth)
    client.delete("/me/whatsapp", headers=auth)
    reminders.run(now=now, client=meta.client())
    assert mine(meta, number) == []


def test_a_morning_event_is_reminded_the_evening_before(client, auth, meta, number, event_at):
    link(client, auth, number)
    outside_window(client, auth)
    tomorrow = (datetime.now(NY) + timedelta(days=1)).date()
    start = datetime(tomorrow.year, tomorrow.month, tomorrow.day, 9, tzinfo=NY)
    event_id = event_at(start)
    going(client, auth, event_id, at=start - timedelta(days=3))
    meta.sent.clear()
    reminders.run(now=start - timedelta(hours=14), client=meta.client())  # 7 PM: not yet
    assert mine(meta, number) == []
    reminders.run(now=start - timedelta(hours=12, minutes=55), client=meta.client())  # 8:05 PM
    assert len(mine(meta, number)) == 1


def test_a_moved_event_is_reminded_again(client, auth, meta, number, event_at):
    link(client, auth, number)
    now = datetime.now(timezone.utc)
    event_id = event_at(now + timedelta(hours=1, minutes=40))
    going(client, auth, event_id, at=now - timedelta(days=1))
    meta.sent.clear()
    reminders.run(now=now, client=meta.client())
    with db.connect() as conn:
        conn.execute("UPDATE events SET start_time = start_time + interval '1 day', end_time = end_time + "
                     "interval '1 day' WHERE id = %s", (event_id,))
    reminders.run(now=now + timedelta(days=1), client=meta.client())
    assert len(mine(meta, number)) == 2


def test_a_send_failure_is_logged_and_retried(client, auth, meta, number, event_at):
    link(client, auth, number)
    outside_window(client, auth)
    now = datetime.now(timezone.utc)
    event_id = event_at(now + timedelta(hours=1, minutes=40))
    going(client, auth, event_id, at=now - timedelta(days=1))
    meta.fail["template"] = (400, 132001)  # the template does not exist (not approved yet)
    summary = reminders.run(now=now, client=meta.client())
    assert summary["failed"] >= 1 and "http 400" in summary["errors"]
    with db.connect() as conn:
        row = conn.execute("SELECT status, error FROM notifications WHERE ref LIKE %s",
                           (f"{event_id}@%",)).fetchone()
    assert dict(row) == {"status": "failed", "error": "http 400 132001"}
    meta.fail.clear()
    meta.sent.clear()
    reminders.run(now=now + timedelta(minutes=15), client=meta.client())
    assert len(mine(meta, number)) == 1


def test_the_run_forgets_old_conversations(client, auth, meta):
    user_id = client.get("/me", headers=auth).json()["id"]
    with db.connect() as conn:
        whatsapp.save_conversation(conn, user_id, whatsapp.Conversation(turns=[{"role": "user", "text": "x"}]),
                                   datetime.now(timezone.utc) - timedelta(hours=30))
    summary = reminders.run(client=meta.client())
    assert summary["purged"]["conversations"] >= 1
