"""The WhatsApp chatbot (app/whatsapp.py): the webhook, linking a phone, buttons, commands,
the assistant with the conversation kept server-side, and forgetting it after 24 hours.

Meta is faked: the Graph API is an httpx MockTransport that records what would be sent, and
webhooks are signed here with the test app secret, as Meta signs them. TestClient runs a
route's background tasks before it returns, so a reply has been "sent" when the POST
returns."""
import hashlib
import hmac
import json
import random
import time
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app import assistant, db, llm, main, notify, whatsapp

SECRET = "test-app-secret"


class FakeMeta:
    """The Graph API: every message sent, and a status to answer with per message type."""

    def __init__(self):
        self.sent: list[dict] = []
        self.fail: dict[str, tuple[int, int]] = {}  # type -> (http status, Meta error code)

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert request.headers["Authorization"] == "Bearer test-token"
        assert request.url.path.endswith("/123456/messages")
        if body.get("status") == "read":
            return httpx.Response(200, json={"success": True})
        self.sent.append(body)
        if body.get("type") in self.fail:
            status, code = self.fail[body["type"]]
            return httpx.Response(status, json={"error": {"code": code, "message": "fake"}})
        return httpx.Response(200, json={"messages": [{"id": f"wamid.{uuid.uuid4().hex[:10]}"}]})

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler))

    def texts(self) -> list[str]:
        out = []
        for m in self.sent:
            if m["type"] == "text":
                out.append(m["text"]["body"])
            elif m["type"] == "interactive":
                out.append(m["interactive"]["body"]["text"])
        return out


@pytest.fixture
def meta(monkeypatch):
    fake = FakeMeta()
    for name, value in (("WHATSAPP_TOKEN", "test-token"), ("WHATSAPP_APP_SECRET", SECRET),
                        ("WHATSAPP_VERIFY_TOKEN", "verify-me"), ("WHATSAPP_PHONE_NUMBER_ID", "123456"),
                        ("WHATSAPP_BUSINESS_NUMBER", "15550001111"), ("WHATSAPP_API_BASE", "https://graph.test/v23.0")):
        monkeypatch.setattr(whatsapp, name, value)
    monkeypatch.setattr(whatsapp, "graph_client", fake.client)
    return fake


@pytest.fixture
def number():
    return "+1617" + "".join(random.choice("0123456789") for _ in range(7))


def webhook(client, payload: dict, *, secret: str = SECRET):
    raw = json.dumps(payload).encode()
    signature = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return client.post("/whatsapp/webhook", content=raw,
                       headers={"Content-Type": "application/json", "X-Hub-Signature-256": signature})


def message(number: str, text: str | None = None, *, button: str | None = None, template_button: str | None = None,
            mtype: str | None = None, message_id: str | None = None) -> dict:
    msg = {"from": number.lstrip("+"), "id": message_id or f"wamid.in.{uuid.uuid4().hex[:12]}",
           "timestamp": str(int(time.time()))}
    if text is not None:
        msg.update(type="text", text={"body": text})
    elif button is not None:
        msg.update(type="interactive", interactive={"type": "button_reply", "button_reply": {"id": button,
                                                                                             "title": "x"}})
    elif template_button is not None:
        msg.update(type="button", button={"payload": template_button, "text": "Can't make it"})
    else:
        msg.update(type=mtype or "image", image={"id": "media"})
    return {"object": "whatsapp_business_account",
            "entry": [{"id": "waba", "changes": [{"field": "messages", "value": {
                "messaging_product": "whatsapp", "metadata": {"phone_number_id": "123456"},
                "contacts": [{"wa_id": number.lstrip("+"), "profile": {"name": "Student"}}], "messages": [msg]}}]}]}


def link(client, auth, number) -> None:
    code = client.post("/me/whatsapp/link", headers=auth).json()["code"]
    assert webhook(client, message(number, f"LINK {code}")).status_code == 200


def me(client, auth) -> int:
    return client.get("/me", headers=auth).json()["id"]


@pytest.fixture(autouse=True)
def forget_numbers():
    yield
    with db.connect() as conn:
        conn.execute("UPDATE users SET whatsapp_number = NULL WHERE whatsapp_number LIKE '+1617%%'")


# -- the webhook --------------------------------------------------------------------------------

def test_meta_verifies_the_webhook_with_the_verify_token(client, meta):
    ok = client.get("/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "verify-me",
                                                 "hub.challenge": "1158201444"})
    assert ok.status_code == 200 and ok.text == "1158201444"
    bad = client.get("/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "nope",
                                                  "hub.challenge": "1"})
    assert bad.status_code == 403
    # Pasted into Meta's form with a stray space: still the token.
    spaced = client.get("/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": " verify-me ",
                                                     "hub.challenge": "2"})
    assert spaced.status_code == 200 and spaced.text == "2"


def test_a_refused_verification_logs_why_but_never_the_token(client, meta, caplog):
    caplog.set_level("WARNING", logger="yardbird.whatsapp")
    client.get("/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "verify-mx", "hub.challenge": "1"})
    line = next(r.getMessage() for r in caplog.records if "verification refused" in r.getMessage())
    assert "token_length=9 (expected 9)" in line and "verify-mx" not in line and "verify-me" not in line


def test_unsigned_or_wrongly_signed_posts_are_refused(client, meta, number):
    assert webhook(client, message(number, "hi"), secret="someone-else").status_code == 401
    assert client.post("/whatsapp/webhook", json=message(number, "hi")).status_code == 401
    assert meta.sent == []


def test_without_configuration_the_webhook_is_off(client, number):
    assert webhook(client, message(number, "hi")).status_code == 503


# -- linking ---------------------------------------------------------------------------------------

def test_linking_a_phone_with_the_code_from_profile(client, auth, meta, number, username):
    made = client.post("/me/whatsapp/link", headers=auth)
    assert made.status_code == 200
    body = made.json()
    assert len(body["code"]) == 6 and body["business_number"] == "+15550001111"
    assert body["link"] == f"https://wa.me/15550001111?text=LINK%20{body['code']}"
    assert webhook(client, message(number, f"link {body['code'].lower()}")).status_code == 200
    assert "You're connected" in meta.texts()[-1] and f"@{username}" in meta.texts()[-1]
    settings = client.get("/me/notifications", headers=auth).json()["whatsapp"]
    assert settings["available"] and settings["linked"] and settings["reminders"]
    assert settings["number"] == f"•••• {number[-4:]}" and settings["business_number"] == "+15550001111"
    # A code works once.
    assert webhook(client, message(number, f"LINK {body['code']}")).status_code == 200
    assert meta.texts()[-1] == whatsapp.BAD_CODE


def test_an_expired_code_is_refused(client, auth, meta, number):
    code = client.post("/me/whatsapp/link", headers=auth).json()["code"]
    with db.connect() as conn:
        conn.execute("UPDATE whatsapp_link_codes SET expires_at = now() - interval '1 minute' WHERE code = %s", (code,))
    webhook(client, message(number, f"LINK {code}"))
    assert meta.texts()[-1] == whatsapp.BAD_CODE
    assert client.get("/me/notifications", headers=auth).json()["whatsapp"]["linked"] is False


def test_a_phone_speaks_for_one_account(client, auth, other_auth, meta, number):
    link(client, auth, number)
    link(client, other_auth, number)
    assert client.get("/me/notifications", headers=auth).json()["whatsapp"]["linked"] is False
    assert client.get("/me/notifications", headers=other_auth).json()["whatsapp"]["linked"] is True


def test_an_unknown_number_is_told_how_to_link(client, meta, number):
    webhook(client, message(number, "any talks today?"))
    assert "isn't connected to a Yardbird account" in meta.texts()[-1]
    assert f"{notify.APP_URL}/profile#notifications" in meta.texts()[-1]


def test_unlinking_from_profile(client, auth, meta, number):
    link(client, auth, number)
    assert client.delete("/me/whatsapp", headers=auth).status_code == 204
    assert client.get("/me/notifications", headers=auth).json()["whatsapp"]["linked"] is False
    webhook(client, message(number, "hello?"))
    assert "isn't connected" in meta.texts()[-1]


def test_a_redelivered_message_is_answered_once(client, auth, meta, number):
    link(client, auth, number)
    before = len(meta.sent)
    payload = message(number, "help", message_id=f"wamid.in.same-{uuid.uuid4().hex}")
    webhook(client, payload)
    webhook(client, payload)
    assert len(meta.sent) == before + 1


# -- commands and buttons ---------------------------------------------------------------------

def test_commands(client, auth, meta, number):
    link(client, auth, number)
    webhook(client, message(number, "Help"))
    assert meta.texts()[-1] == whatsapp.HELP_TEXT
    webhook(client, message(number, "STOP"))
    assert client.get("/me/notifications", headers=auth).json()["whatsapp"]["reminders"] is False
    webhook(client, message(number, "start"))
    assert client.get("/me/notifications", headers=auth).json()["whatsapp"]["reminders"] is True
    webhook(client, message(number, "unlink"))
    assert client.get("/me/notifications", headers=auth).json()["whatsapp"]["linked"] is False


def test_a_picture_gets_a_polite_no(client, auth, meta, number):
    link(client, auth, number)
    webhook(client, message(number))
    assert meta.texts()[-1] == whatsapp.NOT_TEXT


def test_buttons_write_decisions_like_the_website(client, auth, meta, number, make_events):
    going, liked, disliked = make_events(2, 3, 4)
    link(client, auth, number)
    webhook(client, message(number, button=f"go:{going}"))
    assert meta.texts()[-1].startswith("✓ You're going to *Test event*")
    webhook(client, message(number, button=f"like:{liked}"))
    webhook(client, message(number, button=f"no:{disliked}"))
    plans = {e["id"]: e for e in client.get("/me/plans", headers=auth).json()["events"]}
    assert plans[going]["rsvp_status"] == "going" and plans[liked]["liked"] is True and disliked not in plans
    # The reminder's quick reply (a template button) takes the RSVP back.
    webhook(client, message(number, template_button=f"cant:{going}"))
    assert "Removed *Test event*" in meta.texts()[-1]
    assert going not in {e["id"] for e in client.get("/me/plans", headers=auth).json()["events"]}
    # Nonsense ids get the help text, not an error.
    webhook(client, message(number, button="go:abc"))
    assert meta.texts()[-1] == whatsapp.HELP_TEXT


# -- the assistant ----------------------------------------------------------------------------

def card_pick(event_id: int, why: str) -> dict:
    with db.connect() as conn:
        rows = db.cards_for(conn, 0, [event_id])
    return {"event": main.to_event_card(rows[0]), "why": why, "via": "taste"}


def test_questions_go_to_the_assistant_with_the_conversation_kept(client, auth, meta, number, make_events,
                                                                  monkeypatch):
    first, second, third, fourth, fifth = make_events(1, 2, 3, 4, 5)
    calls = []

    def fake_ask(conn, llm_client, user_id, req, *, now=None):
        calls.append({"question": req.question, "history": list(req.history), "previous_plan": req.previous_plan})
        return {"status": "answered", "answer": "Here are two that fit.",
                "picks": [card_pick(first, "You like jazz."), card_pick(second, "Matches your question")],
                "more": {"taste": [card_pick(third, "a"), card_pick(fourth, "b")],
                         "question": [card_pick(fifth, "c"), card_pick(first, "dup")]},
                "plan": {"intent": "find_events", "when": "this_weekend"}, "follow_ups": [], "note": None}
    monkeypatch.setattr(assistant, "ask", fake_ask)
    link(client, auth, number)
    before = len(meta.sent)
    webhook(client, message(number, "  jazz   this weekend? "))
    sent = meta.sent[before:]
    assert [m["type"] for m in sent] == ["text", "interactive", "interactive"]
    assert sent[0]["text"]["body"] == "Here are two that fit."
    pick = sent[1]["interactive"]
    assert pick["body"]["text"].startswith("*Test event*\n")
    assert "✦ You like jazz." in pick["body"]["text"] and f"{notify.APP_URL}/?event={first}" in pick["body"]["text"]
    assert [b["reply"]["id"] for b in pick["action"]["buttons"]] == [f"go:{first}", f"like:{first}", f"no:{first}"]
    assert sent[2]["interactive"]["footer"]["text"] == "Reply more for 3 others"
    assert calls[0] == {"question": "jazz this weekend?", "history": [], "previous_plan": None}

    # The follow-up carries the conversation and the plan, as Chat's browser would send them.
    webhook(client, message(number, "anything later?"))
    assert calls[1]["previous_plan"] == {"intent": "find_events", "when": "this_weekend"}
    assert calls[1]["history"] == [{"role": "user", "text": "jazz this weekend?"},
                                   {"role": "assistant", "text": "Here are two that fit.",
                                    "event_ids": [first, second]}]

    # "more" sends what the composer left, question and taste interleaved, each once.
    before = len(meta.sent)
    webhook(client, message(number, "more"))
    more_sent = meta.sent[before:]
    assert [m["interactive"]["action"]["buttons"][0]["reply"]["id"] for m in more_sent] == [
        f"go:{fifth}", f"go:{third}", f"go:{fourth}"]
    webhook(client, message(number, "more"))
    assert meta.texts()[-1] == whatsapp.NO_MORE


def test_without_a_model_the_real_assistant_answers_and_says_so(client, auth, meta, number, make_events,
                                                                monkeypatch):
    make_events(1)

    def stub_gateway(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "ok", "mode": "stub"})
    monkeypatch.setattr(main, "llm_client", lambda: httpx.Client(transport=httpx.MockTransport(stub_gateway)))
    llm.reset_model_cache()
    link(client, auth, number)
    webhook(client, message(number, "test events"))
    assert whatsapp.NO_MODEL_NOTE in meta.texts()
    llm.reset_model_cache()


def test_a_bug_still_gets_an_apology(client, auth, meta, number, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("a bug")
    monkeypatch.setattr(assistant, "ask", broken)
    link(client, auth, number)
    assert webhook(client, message(number, "jazz?")).status_code == 200
    assert meta.texts()[-1] == whatsapp.SORRY


def test_a_non_ascii_verify_token_is_refused_not_an_error(client, meta):
    response = client.get("/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "vérifier",
                                                       "hub.challenge": "1"})
    assert response.status_code == 403


def test_the_rate_limit_is_said_in_words(client, auth, meta, number, monkeypatch):
    def limited(*args, **kwargs):
        raise assistant.RateLimited()
    monkeypatch.setattr(assistant, "ask", limited)
    link(client, auth, number)
    webhook(client, message(number, "jazz?"))
    assert meta.texts()[-1] == whatsapp.RATE_LIMITED


# -- forgetting -----------------------------------------------------------------------------------

def test_the_conversation_is_forgotten_after_24_hours(client, auth):
    user_id = me(client, auth)
    now = datetime.now(timezone.utc)
    state = whatsapp.Conversation(turns=[{"role": "user", "text": "jazz?"}], plan={"when": "today"},
                                  more=[{"event_id": 1, "why": ""}])
    with db.connect() as conn:
        whatsapp.save_conversation(conn, user_id, state, now - timedelta(hours=25))
        assert whatsapp.load_conversation(conn, user_id, now).turns == [], "expired, so empty"
        assert whatsapp.load_conversation(conn, user_id, now - timedelta(hours=2)).turns == state.turns
        whatsapp.purge(conn, now)
        assert conn.execute("SELECT 1 FROM whatsapp_conversations WHERE user_id = %s", (user_id,)).fetchone() is None


def test_a_failed_delivery_marks_the_notification(client, auth, meta):
    user_id = me(client, auth)
    with db.connect() as conn:
        notify.record(conn, user_id, "reminder", "whatsapp", "1@x", "sent", provider_id="wamid.out.1")
    payload = {"entry": [{"changes": [{"value": {"statuses": [
        {"id": "wamid.out.1", "status": "failed", "errors": [{"code": 131026}]}]}}]}]}
    assert webhook(client, payload).status_code == 200
    with db.connect() as conn:
        row = conn.execute("SELECT status, error FROM notifications WHERE user_id = %s", (user_id,)).fetchone()
    assert dict(row) == {"status": "failed", "error": "delivery 131026"}


def test_parse_ignores_what_it_cannot_read():
    messages, statuses = whatsapp.parse_webhook({"entry": [{"changes": [{"value": {
        "messages": [{"id": "x"}, "junk", {"from": "1555", "id": "y", "type": "text", "text": {"body": " hi "}}]}}]}]})
    assert [(m.message_id, m.number, m.kind, m.text) for m in messages] == [("y", "+1555", "text", "hi")]
    assert statuses == [] and whatsapp.parse_webhook({}) == ([], [])


# -- the webhook's address ------------------------------------------------------------------------

class FakeNumber:
    """The phone number node: its webhook_configuration, and what --set-webhook asked for."""

    def __init__(self, refuse: bool = False):
        self.config = {"application": "https://old.trycloudflare.com/whatsapp/webhook"}
        self.posted: list[dict] = []
        self.refuse = refuse

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer test-token"
        assert request.url.path == "/v23.0/123456", "the number itself, not /messages"
        if request.method == "GET":
            assert request.url.params["fields"] == "webhook_configuration"
            return httpx.Response(200, json={"webhook_configuration": self.config, "id": "123456"})
        if self.refuse:  # Meta's handshake could not reach the backend at that address
            return httpx.Response(400, json={"error": {"code": 2200, "message": "Callback verification failed"}})
        body = json.loads(request.content)
        self.posted.append(body)
        self.config = {**self.config, "phone_number": body["webhook_configuration"]["override_callback_uri"]}
        return httpx.Response(200, json={"success": True})


@pytest.fixture
def number_node(meta, monkeypatch):
    fake = FakeNumber()
    monkeypatch.setattr(whatsapp, "graph_client", lambda: httpx.Client(transport=httpx.MockTransport(fake.handler)))
    return fake


def test_set_webhook_points_this_number_at_the_new_address(number_node):
    with whatsapp.graph_client() as client:
        address = whatsapp.set_webhook(client, "https://new-name.trycloudflare.com/")
    assert number_node.posted == [{"webhook_configuration": {
        "override_callback_uri": "https://new-name.trycloudflare.com/whatsapp/webhook", "verify_token": "verify-me"}}]
    assert address["phone_number"] == "https://new-name.trycloudflare.com/whatsapp/webhook"
    assert whatsapp.webhook_url("https://x.example/whatsapp/webhook") == "https://x.example/whatsapp/webhook"


def test_set_webhook_refuses_plain_http_without_calling_meta(number_node):
    with pytest.raises(ValueError), whatsapp.graph_client() as client:
        whatsapp.set_webhook(client, "http://34.1.2.3")
    assert number_node.posted == []


def test_the_command_line_shows_and_sets_the_address(number_node, capsys):
    assert whatsapp.main(["--webhook"]) == 0
    assert json.loads(capsys.readouterr().out) == {"phone_number": None,
                                                   "application": "https://old.trycloudflare.com/whatsapp/webhook"}
    assert whatsapp.main(["--set-webhook", "https://new-name.trycloudflare.com"]) == 0
    assert json.loads(capsys.readouterr().out)["phone_number"] == "https://new-name.trycloudflare.com/whatsapp/webhook"
    number_node.refuse = True
    assert whatsapp.main(["--set-webhook", "https://dead.trycloudflare.com"]) == 1
    assert "Meta refused" in capsys.readouterr().err


def test_the_command_line_needs_the_configuration(monkeypatch, capsys):
    monkeypatch.setattr(whatsapp, "WHATSAPP_TOKEN", "")
    assert whatsapp.main(["--webhook"]) == 2
    assert "not configured" in capsys.readouterr().err


def test_a_pick_names_friends_going_by_username():
    """friends_going holds Friend objects ({id, username}); the message names them, never the dicts."""
    ny = timezone(timedelta(hours=-5))
    now = datetime(2026, 12, 12, 12, 0, tzinfo=ny)
    card = {"id": 7, "title": "Gallery Night", "start_time": "2026-12-12T19:00:00-05:00",
            "end_time": "2026-12-12T21:00:00-05:00", "location_name": "Harvard Art Museums",
            "friends_going": [{"id": 1, "username": "maya"}, {"id": 2, "username": "sam"}]}
    body = whatsapp.pick_body({"event": card, "why": "You like arts events"}, now)
    assert "@maya, @sam are going" in body
    assert "{" not in body and "'id'" not in body
    one = whatsapp.pick_body({"event": {**card, "friends_going": [{"id": 1, "username": "maya"}]}}, now)
    assert "@maya is going" in one
