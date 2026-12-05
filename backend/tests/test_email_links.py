"""The notification settings (GET/PUT /me/notifications) and what the daily email's links
open (/email/action, /email/unsubscribe, /email/art): a confirm page first, then the
decision, written as the website writes it."""
from datetime import datetime, timedelta, timezone

import pytest

from app import db, notify, security


def me(client, auth) -> int:
    return client.get("/me", headers=auth).json()["id"]


def token_of(url: str) -> str:
    return url.split("?t=", 1)[1]


# -- settings ---------------------------------------------------------------------------------

def test_the_daily_email_is_off_until_turned_on(client, auth, email):
    body = client.get("/me/notifications", headers=auth).json()
    assert body["email"] == email and body["email_digest"] is False and body["email_available"] is True
    assert body["whatsapp"] == {"available": False, "linked": False, "number": None, "reminders": False,
                                "linked_at": None, "business_number": None}
    on = client.put("/me/notifications", json={"email_digest": True}, headers=auth)
    assert on.status_code == 200 and on.json()["email_digest"] is True
    assert client.get("/me/notifications", headers=auth).json()["email_digest"] is True
    with db.connect() as conn:
        assert conn.execute("SELECT email_digest_at FROM users WHERE id = %s",
                            (me(client, auth),)).fetchone()["email_digest_at"] is not None
    # Only what is sent changes.
    assert client.put("/me/notifications", json={}, headers=auth).json()["email_digest"] is True


def test_settings_need_a_token_and_refuse_unknown_fields(client, auth):
    assert client.get("/me/notifications").status_code == 401
    assert client.put("/me/notifications", json={"sms": True}, headers=auth).status_code == 422
    assert client.put("/me/notifications", json={"email_digest": "yes please"}, headers=auth).status_code == 422


def test_linking_needs_whatsapp_set_up(client, auth):
    assert client.post("/me/whatsapp/link", headers=auth).status_code == 503
    assert client.delete("/me/whatsapp", headers=auth).status_code == 204


# -- the email's buttons ----------------------------------------------------------------------

def rsvp_of(user_id: int, event_id: int):
    with db.connect() as conn:
        row = conn.execute("SELECT status FROM rsvps WHERE user_id = %s AND event_id = %s",
                           (user_id, event_id)).fetchone()
    return row["status"] if row else None


def last_action(user_id: int, event_id: int):
    with db.connect() as conn:
        row = conn.execute("SELECT action FROM interactions WHERE user_id = %s AND event_id = %s "
                           "ORDER BY id DESC LIMIT 1", (user_id, event_id)).fetchone()
    return row["action"] if row else None


def test_opening_a_button_only_shows_a_page_and_confirming_writes_it(client, auth, make_events):
    (event_id,) = make_events(2)
    user_id = me(client, auth)
    url = notify.action_url(user_id, "going", event_id)
    page = client.get(f"/email/action?t={token_of(url)}")
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    assert "Going to this?" in page.text and "Test event" in page.text and 'method="post"' in page.text
    assert page.headers["cache-control"] == "no-store" and page.headers["referrer-policy"] == "no-referrer"
    assert page.headers["x-frame-options"] == "DENY"
    assert rsvp_of(user_id, event_id) is None, "a mail scanner opening the link must not RSVP"

    done = client.post(f"/email/action?t={token_of(url)}")
    assert done.status_code == 200 and "going. It&#x27;s in your Saved list" in done.text
    assert rsvp_of(user_id, event_id) == "going"
    # The feed and Saved agree.
    plans = client.get("/me/plans", headers=auth).json()["events"]
    assert [e["id"] for e in plans] == [event_id]


def test_the_heart_and_not_for_me(client, auth, make_events):
    liked, disliked = make_events(2, 3)
    user_id = me(client, auth)
    assert client.post(f"/email/action?t={token_of(notify.action_url(user_id, 'like', liked))}").status_code == 200
    assert client.post(f"/email/action?t={token_of(notify.action_url(user_id, 'dislike', disliked))}"
                       ).status_code == 200
    assert last_action(user_id, liked) == "like" and last_action(user_id, disliked) == "dislike"
    feed_ids = [e["id"] for e in client.get("/feed?sort=soonest&limit=100", headers=auth).json()["events"]]
    assert disliked not in feed_ids


def test_bad_links_say_so_and_write_nothing(client, auth, make_events):
    (event_id,) = make_events(2)
    user_id = me(client, auth)
    for token in ("garbage", security.create_access_token(user_id),
                  notify.make_link_token(user_id, "going", event_id, now=datetime.now(timezone.utc) - timedelta(days=8)),
                  notify.make_link_token(user_id, "unsubscribe")):
        for method in (client.get, client.post):
            response = method(f"/email/action?t={token}")
            assert response.status_code == 400 and "expired" in response.text
    assert rsvp_of(user_id, event_id) is None
    assert client.get("/email/action").status_code == 400


def test_an_event_that_is_over_or_hidden_is_gone(client, auth, make_events):
    past, hidden = make_events(-2, 2)
    with db.connect() as conn:
        conn.execute("UPDATE events SET hidden = true WHERE id = %s", (hidden,))
    user_id = me(client, auth)
    for event_id in (past, hidden):
        response = client.post(f"/email/action?t={token_of(notify.action_url(user_id, 'going', event_id))}")
        assert response.status_code == 410 and "listed any more" in response.text
        assert rsvp_of(user_id, event_id) is None


def test_link_tokens_are_not_logins(client, auth, make_events):
    (event_id,) = make_events(2)
    token = notify.make_link_token(me(client, auth), "going", event_id)
    assert client.get("/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


# -- unsubscribing ----------------------------------------------------------------------------

def test_unsubscribe_asks_then_turns_the_email_off(client, auth, email):
    client.put("/me/notifications", json={"email_digest": True}, headers=auth)
    token = token_of(notify.unsubscribe_url(me(client, auth)))
    page = client.get(f"/email/unsubscribe?t={token}")
    assert page.status_code == 200 and email in page.text and 'method="post"' in page.text
    assert client.get("/me/notifications", headers=auth).json()["email_digest"] is True
    done = client.post(f"/email/unsubscribe?t={token}")
    assert done.status_code == 200 and "unsubscribed" in done.text
    assert client.get("/me/notifications", headers=auth).json()["email_digest"] is False


def test_a_mail_clients_one_click_unsubscribe(client, auth):
    client.put("/me/notifications", json={"email_digest": True}, headers=auth)
    token = token_of(notify.unsubscribe_url(me(client, auth)))
    response = client.post(f"/email/unsubscribe?t={token}", content="List-Unsubscribe=One-Click",
                           headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert response.status_code == 200
    assert client.get("/me/notifications", headers=auth).json()["email_digest"] is False


def test_an_action_token_cannot_unsubscribe(client, auth, make_events):
    (event_id,) = make_events(2)
    token = notify.make_link_token(me(client, auth), "going", event_id)
    assert client.post(f"/email/unsubscribe?t={token}").status_code == 400


# -- pictures ---------------------------------------------------------------------------------

@pytest.mark.parametrize("name,kind,magic", [
    ("yardbird-wordmark.png", "image/png", b"\x89PNG\r\n\x1a\n"),
    ("yardbird-wordmark-dark.png", "image/png", b"\x89PNG\r\n\x1a\n"),
    ("poster-arts.jpg", "image/jpeg", b"\xff\xd8\xff"),
])
def test_the_emails_pictures(client, name, kind, magic):
    response = client.get(f"/email/art/{name}")
    assert response.status_code == 200 and response.headers["content-type"] == kind
    assert response.content.startswith(magic)


@pytest.mark.parametrize("name", ["poster-nope.jpg", "..%2Fmain.py", "README.md", "POSTER-ARTS.jpg", "poster-arts.png"])
def test_nothing_else_is_served(client, name):
    assert client.get(f"/email/art/{name}").status_code == 404


def test_every_poster_the_email_can_name_exists():
    from app import emails
    for category in emails.CATEGORY_COLORS:
        for name in (f"poster-{category}.jpg", f"poster-{category}-square.jpg"):
            assert (emails.ASSETS / name).is_file(), name
