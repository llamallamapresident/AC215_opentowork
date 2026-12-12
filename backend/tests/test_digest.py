"""The daily email (app/digest.py, app/emails.py): what it holds, how it is sent, and how it
shares the day's picks with the pop-up. Against a fake gateway and a fake mailer, with the
daily picks' fixtures from test_daily_picks (Pecking Order and the written profile faked,
only this run's events in the feed)."""
import re
from datetime import datetime, timedelta, timezone

import pytest

from app import assistant, db, digest, emails, mailer, notify
from test_daily_picks import (  # noqa: F401  (fixtures: pytest finds them by name in this module)
    PERSONALIZED, TASTE, Gateway, fresh_state, gateway, ingest, make_event, me)


class FakeMailer:
    def __init__(self, fail: str | None = None):
        self.sent, self.fail = [], fail

    def send(self, message):
        if self.fail:
            raise mailer.MailError(self.fail)
        self.sent.append(message)
        return message["Message-ID"]

    def close(self):
        pass


@pytest.fixture
def opted_in(client, auth):
    assert client.put("/me/notifications", json={"email_digest": True}, headers=auth).status_code == 200
    return me(client, auth)


def five_events(ingest):
    return ingest(*(make_event(title, hours=26 + i) for i, title in enumerate(
        ["Jazz brunch", "Film night", "Chess club", "Poetry slam", "Robotics demo", "Book swap"])))


def html_and_text(message) -> tuple[str, str]:
    text = message.get_body(("plain",)).get_content()
    html = message.get_body(("html",)).get_content()
    return html, text


def test_the_digest_holds_five_picks_and_the_weeks_going_events(client, auth, ingest, opted_in):
    fake = Gateway(pick=5)
    ids = five_events(ingest)
    going_soon, going_later, too_far, maybe = ingest(
        make_event("Going: lab tour", hours=40), make_event("Going: concert", hours=100),
        make_event("Going: next month", hours=24 * 12), make_event("Maybe: lecture", hours=60))
    for event_id, status in ((going_soon, "going"), (going_later, "going"), (too_far, "going"), (maybe, "interested")):
        assert client.post(f"/events/{event_id}/rsvp", json={"status": status}, headers=auth).status_code == 204
    mail = FakeMailer()

    summary = digest.run(user_id=opted_in, client=fake.client(), mail=mail)
    assert summary["sent"] == 1 and summary["picks_ai"] == 1 and summary["failed"] == 0
    assert fake.calls["DailyPicksAnswer"][0]["messages"][-1]["content"].startswith("Choose up to 5 events")
    message = mail.sent[0]
    html, text = html_and_text(message)
    assert message["Subject"].endswith("Jazz brunch + 4 more picks")
    for title in ("Jazz brunch", "Film night", "Chess club", "Poetry slam", "Robotics demo"):
        assert title in html and title in text
    assert "Book swap" not in html, "five picks at most"
    # You're going: Going only, this week only.
    assert "Going: lab tour" in html and "Going: concert" in html
    assert "Going: next month" not in html and "Maybe: lecture" not in html
    # Every button is a signed link to the confirm page; unsubscribe in the body and the header.
    assert html.count(f"{notify.PUBLIC_API_URL}/email/action?t=") == 15
    assert message["List-Unsubscribe"].startswith(f"<{notify.PUBLIC_API_URL}/email/unsubscribe?t=")
    assert message["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    raw = message.as_bytes()
    assert b"List-Unsubscribe: <" + notify.PUBLIC_API_URL.encode() in raw, "sent raw, not as encoded words"
    assert f"{notify.APP_URL}/?event={ids[0]}" in html
    # Logged once, by day; the pop-up shows the first three of the same stored set.
    with db.connect() as conn:
        row = conn.execute("SELECT status, provider_id FROM notifications WHERE user_id = %s AND kind = 'digest'",
                           (opted_in,)).fetchone()
    assert row["status"] == "sent" and row["provider_id"] == message["Message-ID"]
    popup = client.get("/me/picks", headers=auth).json()
    assert [p["event"]["id"] for p in popup["picks"]] == ids[:3]
    assert [p["event"]["id"] for p in client.post("/me/picks", json={}, headers=auth).json()["picks"]] == ids[:3]
    assert len(fake.calls["DailyPicksAnswer"]) == 1, "the pop-up reused the email's set"


def test_the_pictures_travel_inside_the_email(client, auth, ingest, opted_in):
    """Gmail fetches linked pictures from its own servers, which cannot reach a laptop and lose a
    tunnel when its address changes: the posters and the wordmark are parts of the message."""
    five_events(ingest)
    mail = FakeMailer()
    digest.run(user_id=opted_in, client=Gateway(pick=5).client(), mail=mail)
    message = mail.sent[0]
    html, _ = html_and_text(message)
    assert "/email/art/" not in html
    referenced = set(re.findall(r"cid:([a-z0-9.-]+@yardbird)", html))
    parts = {part["Content-ID"].strip("<>"): part for part in message.walk() if part["Content-ID"]}
    assert referenced == set(parts), "every picture the HTML names is attached, and nothing else"
    assert {"yardbird-wordmark.png@yardbird", "yardbird-wordmark-dark.png@yardbird"} <= referenced
    assert any(cid.endswith(".jpg@yardbird") and "-square" not in cid for cid in referenced), "the first pick's poster"
    assert any("-square.jpg@yardbird" in cid for cid in referenced), "the compact rows' thumbnails"
    for cid, part in parts.items():
        assert part.get_content_disposition() == "inline"
        assert part.get_content_type() == ("image/png" if cid.endswith(".png@yardbird") else "image/jpeg")
    html_part = message.get_body(("html",))
    assert message.get_content_type() == "multipart/alternative"
    assert any(p.get_content_type() == "multipart/related" for p in message.iter_parts())
    assert html_part.get_content_type() == "text/html"
    assert len(message.as_bytes()) < 600_000, "five posters and the wordmark stay small"


def test_a_rerun_the_same_day_sends_nothing_and_force_sends_again(client, auth, ingest, opted_in):
    five_events(ingest)
    mail = FakeMailer()
    digest.run(user_id=opted_in, client=Gateway().client(), mail=mail)
    again = digest.run(user_id=opted_in, client=Gateway().client(), mail=mail)
    assert again["already_sent"] == 1 and len(mail.sent) == 1
    digest.run(user_id=opted_in, client=Gateway().client(), mail=mail, force=True)
    assert len(mail.sent) == 2


def test_only_opted_in_users_get_it_and_nothing_to_say_sends_nothing(client, auth, other_auth, ingest):
    me_id = me(client, auth)
    other = me(client, other_auth)
    mail = FakeMailer()
    # Opted in, but no events this run and no plans: skipped, and logged as skipped.
    assert client.put("/me/notifications", json={"email_digest": True}, headers=auth).status_code == 200
    summary = digest.run(client=Gateway().client(), mail=mail)
    assert summary["skipped_nothing"] >= 1 and not [m for m in mail.sent if m["To"] == client.get(
        "/me", headers=auth).json()["email"]]
    with db.connect() as conn:
        statuses = {r["user_id"]: r["status"] for r in conn.execute(
            "SELECT user_id, status FROM notifications WHERE kind = 'digest' AND user_id = ANY(%s)",
            ([me_id, other],)).fetchall()}
    assert statuses.get(me_id) == "skipped" and other not in statuses


def test_a_dry_run_writes_files_and_leaves_no_trace(client, auth, ingest, opted_in, tmp_path):
    five_events(ingest)
    summary = digest.run(user_id=opted_in, client=Gateway().client(), dry_run=True, out=tmp_path)
    assert summary["sent"] == 1
    preview = (tmp_path / f"digest-{opted_in}.html").read_text()
    assert preview.startswith("<!doctype html>") and "cid:" not in preview
    assert (tmp_path / "yardbird-wordmark.png").is_file() and 'src="yardbird-wordmark.png"' in preview
    assert (tmp_path / f"digest-{opted_in}.txt").read_text().startswith("Subject: ")
    with db.connect() as conn:
        assert conn.execute("SELECT 1 FROM scout_picks WHERE user_id = %s", (opted_in,)).fetchone() is None
        assert conn.execute("SELECT 1 FROM notifications WHERE user_id = %s", (opted_in,)).fetchone() is None


def test_a_failed_send_is_logged_and_retried_on_the_next_run(client, auth, ingest, opted_in):
    five_events(ingest)
    failed = digest.run(user_id=opted_in, client=Gateway().client(), mail=FakeMailer(fail="smtp_connect"))
    assert failed["failed"] == 1 and failed["errors"] == {"smtp_connect": 1}
    with db.connect() as conn:
        row = conn.execute("SELECT status, error FROM notifications WHERE user_id = %s", (opted_in,)).fetchone()
        assert dict(row) == {"status": "failed", "error": "smtp_connect"}
        # The picks were kept: the retry and the pop-up show the same set.
        assert conn.execute("SELECT mode FROM scout_picks WHERE user_id = %s", (opted_in,)).fetchone()["mode"] == "ai"
    mail = FakeMailer()
    assert digest.run(user_id=opted_in, client=Gateway().client(), mail=mail)["sent"] == 1 and mail.sent


def test_one_students_broken_email_is_recorded_and_the_rest_still_go(client, auth, ingest, opted_in, monkeypatch):
    five_events(ingest)
    real_build = digest.build
    monkeypatch.setattr(digest, "build", lambda conn, client, user, now: (_ for _ in ()).throw(KeyError("boom")))
    summary = digest.run(user_id=opted_in, client=Gateway().client(), mail=FakeMailer())
    assert summary["failed"] == 1 and summary["errors"] == {"build": 1} and summary["sent"] == 0
    with db.connect() as conn:
        row = conn.execute("SELECT status, error FROM notifications WHERE user_id = %s", (opted_in,)).fetchone()
        assert dict(row) == {"status": "failed", "error": "build"}
    # Not marked as sent, so the next run tries again.
    monkeypatch.setattr(digest, "build", real_build)
    mail = FakeMailer()
    assert digest.run(user_id=opted_in, client=Gateway().client(), mail=mail)["sent"] == 1 and mail.sent


def test_without_a_model_the_email_carries_the_feeds_top(client, auth, ingest, opted_in):
    five_events(ingest)
    TASTE.update({"Book swap": 3.0})
    mail = FakeMailer()
    summary = digest.run(user_id=opted_in, client=Gateway(mode="stub").client(), mail=mail)
    assert summary["picks_fallback"] == 1
    html, _ = html_and_text(mail.sent[0])
    assert "Book swap" in html


def test_event_text_is_escaped(client, auth, ingest, opted_in):
    ingest(make_event('<script>alert("x")</script> & friends', hours=30))
    mail = FakeMailer()
    digest.run(user_id=opted_in, client=Gateway().client(), mail=mail)
    html, _ = html_and_text(mail.sent[0])
    assert "<script>" not in html and "&lt;script&gt;" in html


def test_a_newcomers_email_says_the_picks_are_popular(client, auth, ingest, opted_in):
    PERSONALIZED["value"] = False
    five_events(ingest)
    mail = FakeMailer()
    digest.run(user_id=opted_in, client=Gateway().client(), mail=mail)
    html, _ = html_and_text(mail.sent[0])
    assert "popular this week" in html and "Heart the ones you like" in html


def test_the_pop_up_still_asks_for_at_most_three():
    assert assistant.PICKS_MAX == 3 and assistant.PICKS_STORED_MAX == 5


def test_post_me_picks_refuses_more_than_three(client, auth):
    assert client.post("/me/picks", json={"count": 5}, headers=auth).status_code == 422


# -- the wording -----------------------------------------------------------------------------

def test_when_and_where_read_like_the_app():
    now = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)  # 7 AM in New York
    ny = notify.LOCAL_TZ
    evening = datetime(2026, 11, 28, 19, 30, tzinfo=ny)
    assert notify.when_text(evening, evening + timedelta(minutes=90), now) == "Today · 7:30–9 PM"
    morning = datetime(2026, 11, 29, 9, tzinfo=ny)
    assert notify.when_text(morning, morning + timedelta(hours=5), now) == "Tomorrow · 9 AM–2 PM"
    later = datetime(2026, 12, 4, 18, tzinfo=ny)
    assert notify.when_text(later, None, now) == "Fri Dec 4 · 6 PM"
    all_day = datetime(2026, 12, 1, 0, tzinfo=ny)
    assert notify.when_text(all_day, all_day + timedelta(hours=23, minutes=59), now) == "Tue Dec 1 · All day"
    assert notify.when_text(all_day, datetime(2026, 12, 6, 0, tzinfo=ny), now) == "Dec 1 – Dec 5"
    assert notify.place_text({"location_name": "", "tags_json": [{"slug": "virtual"}]}) == "Online"
    assert notify.place_text({"location_name": None, "location_address": "1 Oxford St"}) == "1 Oxford St"


def test_friends_lines():
    # friends_going holds Friend objects, as the cards carry them
    maya, sam, lee = ({"id": i, "username": n} for i, n in enumerate(["maya", "sam", "lee"], 1))
    assert emails.friends_line({"friends_going": [maya]}) == "@maya is going"
    assert emails.friends_line({"friends_going": [maya, sam]}) == "@maya and @sam are going"
    assert emails.friends_line({"friends_going": [maya, sam, lee]}) == "@maya and 2 friends are going"
    assert emails.friends_line({"friends_going": ["maya"]}) == "@maya is going"
    assert emails.friends_line({"friends_going": []}) == ""


def test_smtp_urls():
    assert mailer.parse_smtp_url("") is None and mailer.parse_smtp_url("https://x") is None
    plain = mailer.parse_smtp_url("smtp://mailpit:1025")
    assert (plain.host, plain.port, plain.mode, plain.username) == ("mailpit", 1025, "plain", None)
    resend = mailer.parse_smtp_url("smtps://resend@smtp.resend.com", "re_key")
    assert (resend.host, resend.port, resend.mode, resend.username, resend.password) == (
        "smtp.resend.com", 465, "tls", "resend", "re_key")
    assert mailer.parse_smtp_url("smtp+starttls://u@h").port == 587
    # Gmail's user name is the whole address: escaped, or not (the host is after the last @).
    for url in ("smtps://yardbird.picks%40gmail.com@smtp.gmail.com:465",
                "smtps://yardbird.picks@gmail.com@smtp.gmail.com:465"):
        gmail = mailer.parse_smtp_url(url, "app-password")
        assert (gmail.host, gmail.port, gmail.mode, gmail.username) == (
            "smtp.gmail.com", 465, "tls", "yardbird.picks@gmail.com")
