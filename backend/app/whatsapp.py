"""WhatsApp: the chatbot (the assistant over WhatsApp) and the channel the RSVP reminders use.

Decision 0010 (docs/decisions/0010-notifications.md). Meta's WhatsApp Cloud API both ways:

    a student's message -> Meta -> POST /whatsapp/webhook (signed with the app secret)
                                     -> 200 at once; the work runs after the response
                                     -> who is this? (users.whatsapp_number)
                                     -> LINK <code>, a button, a command, or a question
                                     -> assistant.ask(...)   the same call POST /ask makes
                                     -> replies through the Graph API

The assistant is untouched: Chat sends its history and last plan with every question, and
here the server keeps them instead (whatsapp_conversations: the last six turns, the plan
and the leftovers, deleted 24 hours after the student's last message), because a phone has
no browser to hold them. That is the one place Yardbird stores what students typed (decision
0010); it is never logged. A pick arrives as its own message with I'll go, Interested and
Not for me buttons, written through app/actions.py like the website's.

Linking: /profile asks POST /me/whatsapp/link for a code and opens wa.me with "LINK <code>"
typed in; the student sends it from their phone, which proves the number is theirs. No
verification template, so it works on US numbers. A number speaks for one account.

Config (environment):

    WHATSAPP_TOKEN            a permanent system-user access token (a secret)
    WHATSAPP_APP_SECRET       the Meta app's secret, which signs every webhook (a secret)
    WHATSAPP_VERIFY_TOKEN     any string; Meta echoes it once when the webhook is registered
    WHATSAPP_PHONE_NUMBER_ID  the sending number's id (not the number) from the API setup page
    WHATSAPP_BUSINESS_NUMBER  the number itself, digits with country code, for the wa.me link
    WHATSAPP_API_BASE         https://graph.facebook.com/v23.0 by default; a fake for tests and
                              dev/fake_whatsapp.py
    WHATSAPP_REMINDER_TEMPLATE, WHATSAPP_TEMPLATE_LANG
                              the approved utility template for reminders (app/reminders.py)

Without a token, phone number id and app secret the feature is off: the webhook answers
503, /profile hides the WhatsApp card (GET /me/notifications: available false).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import quote

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from psycopg.types.json import Jsonb

from . import actions, assistant, db, notify

log = logging.getLogger("yardbird.whatsapp")

WHATSAPP_API_BASE = os.environ.get("WHATSAPP_API_BASE", "https://graph.facebook.com/v23.0").rstrip("/")
WHATSAPP_TOKEN = os.environ.get("WHATSAPP_TOKEN", "")
WHATSAPP_APP_SECRET = os.environ.get("WHATSAPP_APP_SECRET", "")
WHATSAPP_VERIFY_TOKEN = os.environ.get("WHATSAPP_VERIFY_TOKEN", "")
WHATSAPP_PHONE_NUMBER_ID = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "")
WHATSAPP_BUSINESS_NUMBER = re.sub(r"\D", "", os.environ.get("WHATSAPP_BUSINESS_NUMBER", ""))
SEND_TIMEOUT_S = 15.0

CONVERSATION_TTL = timedelta(hours=24)   # what students typed, kept this long after their last message
SERVICE_WINDOW = timedelta(hours=24)     # WhatsApp's customer service window: free-form replies allowed
INBOUND_TTL = timedelta(days=7)          # message ids kept for de-duplicating Meta's redeliveries
LINK_CODE_TTL = timedelta(minutes=10)
LINK_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L
LINK_CODE_LENGTH = 6
MAX_TURNS = assistant.MAX_HISTORY
MORE_KEPT, MORE_SHOWN = 10, 3
TEXT_LIMIT, BODY_LIMIT, FOOTER_LIMIT = 4096, 1024, 60
_USER_LOCK = 215_0024                    # pg_advisory_xact_lock(_USER_LOCK, user_id): one message at a time

LINK_PATTERN = re.compile(r"\blink\s+([a-z0-9]{6})\b", re.I)

HELP_TEXT = ("I'm Yardbird's events assistant. Ask me what's on, like:\n"
             "• free food today\n• AI talks this week\n• what are my friends going to?\n\n"
             "Reply *more* after an answer for other options. I also remind you before events you're going to: "
             "send *stop* to turn reminders off, *start* to turn them back on, *unlink* to disconnect this number.")
UNKNOWN_NUMBER = ("Hi! This number isn't connected to a Yardbird account yet. Open Yardbird, go to your profile, "
                  "and tap *Connect WhatsApp*: {url}")
BAD_CODE = "That code didn't work. It may have expired. Get a new one in Yardbird: Profile → Connect WhatsApp."
NOT_TEXT = "I can only read text messages for now. Ask me about events, like \"concerts this weekend\"."
NO_MODEL_NOTE = "AI is offline right now, so these are the closest matches by keywords and your taste."
RATE_LIMITED = "You're asking quickly. Try again in a minute."
NO_MORE = "That's all I have for that one. Ask me something else!"
SORRY = "Sorry, something went wrong on my side. Try again in a minute."


class WhatsAppError(Exception):
    """A send failed. `kind` is safe to log ("http 400", "network", "not_configured")."""

    def __init__(self, kind: str, code: int | None = None):
        super().__init__(kind)
        self.kind = kind
        self.code = code  # Meta's error code when it gave one (131047: outside the service window)


def configured() -> bool:
    return bool(WHATSAPP_TOKEN and WHATSAPP_PHONE_NUMBER_ID and WHATSAPP_APP_SECRET)


def link_available() -> bool:
    """Whether /profile can offer linking: configured and the number to message is known."""
    return configured() and bool(WHATSAPP_BUSINESS_NUMBER)


def graph_client() -> httpx.Client:
    """The HTTP client for the Graph API. A function so tests can swap in a fake Meta."""
    return httpx.Client(timeout=SEND_TIMEOUT_S)


# -- sending ------------------------------------------------------------------------------

def _post(client: httpx.Client, payload: dict) -> dict:
    if not configured():
        raise WhatsAppError("not_configured")
    try:
        response = client.post(f"{WHATSAPP_API_BASE}/{WHATSAPP_PHONE_NUMBER_ID}/messages", json=payload,
                               headers={"Authorization": f"Bearer {WHATSAPP_TOKEN}"}, timeout=SEND_TIMEOUT_S)
    except httpx.HTTPError:
        raise WhatsAppError("network") from None
    if response.status_code >= 400:
        code, reason = None, ""
        try:
            error = response.json().get("error", {})
            reason = str(error.get("message") or "")[:200]
            code = int(error.get("code"))
        except (ValueError, TypeError, AttributeError):
            pass
        # Meta's own words ("Recipient phone number not in allowed list", "Error validating
        # access token"): never a student's text, and what the setup guide's table is keyed on.
        log.warning("graph api http %s code=%s: %s", response.status_code, code, reason)
        raise WhatsAppError(f"http {response.status_code}", code)
    try:
        return response.json()
    except ValueError:
        return {}


def _digits(number: str) -> str:
    return re.sub(r"\D", "", number)


def _send(client: httpx.Client, to: str, body: dict) -> str:
    """Send one message; returns its wamid ('' when Meta gave none)."""
    payload = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": _digits(to), **body}
    data = _post(client, payload)
    messages = data.get("messages") or [{}]
    return str(messages[0].get("id") or "")


def cut(text: str, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def send_text(client: httpx.Client, to: str, text: str) -> str:
    return _send(client, to, {"type": "text", "text": {"body": cut(text, TEXT_LIMIT), "preview_url": False}})


def send_buttons(client: httpx.Client, to: str, body: str, buttons: list[tuple[str, str]],
                 footer: str | None = None) -> str:
    """An interactive message with up to three reply buttons, each (id, title <= 20 chars)."""
    interactive = {
        "type": "button",
        "body": {"text": cut(body, BODY_LIMIT)},
        "action": {"buttons": [{"type": "reply", "reply": {"id": bid[:256], "title": title[:20]}}
                               for bid, title in buttons[:3]]},
    }
    if footer:
        interactive["footer"] = {"text": cut(footer, FOOTER_LIMIT)}
    return _send(client, to, {"type": "interactive", "interactive": interactive})


def send_template(client: httpx.Client, to: str, name: str, lang: str, components: list[dict]) -> str:
    return _send(client, to, {"type": "template",
                              "template": {"name": name, "language": {"code": lang}, "components": components}})


def mark_read(client: httpx.Client, message_id: str) -> None:
    """Blue ticks and a typing indicator while the answer is made. Best effort."""
    try:
        _post(client, {"messaging_product": "whatsapp", "status": "read", "message_id": message_id,
                       "typing_indicator": {"type": "text"}})
    except WhatsAppError:
        pass


# -- the webhook ------------------------------------------------------------------------------

def signature_ok(raw: bytes, header: str | None) -> bool:
    """X-Hub-Signature-256 is 'sha256=' + HMAC-SHA256 of the raw body with the app secret."""
    if not WHATSAPP_APP_SECRET or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(WHATSAPP_APP_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


@dataclass
class Inbound:
    """One message a student sent, as the bot needs it."""
    message_id: str
    number: str                  # E.164, "+16175551234"
    kind: str                    # "text", "button" (a reply button or a template's quick reply), "other"
    text: str = ""
    button_id: str = ""
    at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


def parse_webhook(payload: dict) -> tuple[list[Inbound], list[dict]]:
    """The messages and the delivery statuses in a webhook body (Meta batches both)."""
    messages: list[Inbound] = []
    statuses: list[dict] = []
    for entry in payload.get("entry") or []:
        for change in (entry or {}).get("changes") or []:
            value = (change or {}).get("value") or {}
            statuses += [s for s in value.get("statuses") or [] if isinstance(s, dict)]
            for message in value.get("messages") or []:
                if not isinstance(message, dict) or not message.get("id") or not message.get("from"):
                    continue
                number = "+" + _digits(str(message["from"]))
                try:
                    at = datetime.fromtimestamp(int(message.get("timestamp")), tz=timezone.utc)
                except (TypeError, ValueError):
                    at = datetime.now(timezone.utc)
                kind, text, button_id = "other", "", ""
                mtype = message.get("type")
                if mtype == "text":
                    kind, text = "text", str((message.get("text") or {}).get("body") or "")
                elif mtype == "interactive":
                    reply = (message.get("interactive") or {})
                    picked = reply.get("button_reply") or reply.get("list_reply") or {}
                    kind, button_id, text = "button", str(picked.get("id") or ""), str(picked.get("title") or "")
                elif mtype == "button":  # a template's quick reply
                    picked = message.get("button") or {}
                    kind, button_id, text = "button", str(picked.get("payload") or ""), str(picked.get("text") or "")
                messages.append(Inbound(str(message["id"]), number, kind, text.strip(), button_id, at))
    return messages, statuses


router = APIRouter()


@router.get("/whatsapp/webhook", response_class=PlainTextResponse)
def verify_webhook(mode: str = Query("", alias="hub.mode"), token: str = Query("", alias="hub.verify_token"),
                   challenge: str = Query("", alias="hub.challenge")):
    """Meta's one-time check when the webhook URL is registered: echo the challenge when the
    verify token matches. Spaces around the token are ignored (a copy and paste into Meta's
    form picks them up). A refusal logs why, with lengths only, never the token."""
    expected, given = WHATSAPP_VERIFY_TOKEN.strip(), token.strip()
    if not expected or mode != "subscribe" or not hmac.compare_digest(given.encode(), expected.encode()):
        log.warning("whatsapp webhook verification refused: configured=%s mode=%r token_length=%d (expected %d)",
                    bool(expected), mode[:20], len(given), len(expected))
        raise HTTPException(status_code=403, detail="Verification failed")
    log.info("whatsapp webhook verified")
    return challenge


@router.post("/whatsapp/webhook")
async def receive_webhook(request: Request, background: BackgroundTasks):
    """Messages and delivery reports from Meta. Checked against the app secret's signature,
    answered 200 at once (Meta retries anything slower and would deliver the question
    again), and handled after the response, one message after another."""
    if not configured():
        raise HTTPException(status_code=503, detail="WhatsApp is not configured")
    raw = await request.body()
    if not signature_ok(raw, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(status_code=401, detail="Bad signature")
    try:
        payload = json.loads(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="Not JSON") from None
    messages, statuses = parse_webhook(payload if isinstance(payload, dict) else {})
    if statuses:
        background.add_task(record_statuses, statuses)
    if messages:
        background.add_task(handle_all, messages)
    return {"received": len(messages)}


def record_statuses(statuses: list[dict]) -> None:
    """A message Meta could not deliver marks its notification failed (a reminder, say,
    to a number that is not on WhatsApp). Delivered and read change nothing."""
    failed = [(str(s.get("id")), (s.get("errors") or [{}])[0].get("code")) for s in statuses
              if s.get("status") == "failed" and s.get("id")]
    if not failed:
        return
    with db.connect() as conn:
        for wamid, code in failed:
            conn.execute("UPDATE notifications SET status = 'failed', error = %s, updated_at = now() "
                         "WHERE provider_id = %s AND channel = 'whatsapp'", (f"delivery {code}", wamid))


def handle_all(messages: list[Inbound]) -> None:
    with graph_client() as client:
        for message in messages:
            try:
                handle(client, message)
            except Exception:
                log.exception("whatsapp message %s could not be handled", message.message_id)
                try:  # a student who asked should hear something, even about a bug
                    send_text(client, message.number, SORRY)
                except WhatsAppError:
                    pass


# -- one message ------------------------------------------------------------------------------

def first_time(conn, message_id: str) -> bool:
    """Record the id; False when Meta has delivered this message before."""
    row = conn.execute("INSERT INTO whatsapp_inbound (message_id) VALUES (%s) ON CONFLICT DO NOTHING RETURNING 1",
                       (message_id,)).fetchone()
    return row is not None


def user_by_number(conn, number: str) -> dict | None:
    return conn.execute("SELECT id, username, whatsapp_reminders FROM users WHERE whatsapp_number = %s",
                        (number,)).fetchone()


def handle(client: httpx.Client, message: Inbound, *, now: datetime | None = None) -> None:
    """Answer one message: link a phone, press a button, run a command or ask the assistant."""
    now = now or datetime.now(timezone.utc)
    with db.connect() as conn:
        if not first_time(conn, message.message_id):
            log.info("whatsapp message %s delivered again; ignored", message.message_id)
            return
    mark_read(client, message.message_id)

    code = LINK_PATTERN.search(message.text) if message.kind == "text" else None
    if code:
        reply = link_number(message.number, code.group(1).upper(), now)
        send_text(client, message.number, reply)
        return

    with db.connect() as conn:
        user = user_by_number(conn, message.number)
        if user is not None:
            conn.execute("UPDATE users SET whatsapp_last_inbound_at = %s WHERE id = %s", (now, user["id"]))
    if user is None:
        log.info("whatsapp message from a number no account has linked")
        send_text(client, message.number, UNKNOWN_NUMBER.format(url=f"{notify.APP_URL}/profile#notifications"))
        return

    log.info("whatsapp inbound user=%s kind=%s", user["id"], message.kind)
    if message.kind == "button":
        press(client, user, message.number, message.button_id, now)
    elif message.kind == "text" and message.text:
        command = message.text.strip().lower().rstrip("!.")
        if command in COMMANDS:
            COMMANDS[command](client, user, message.number, now)
        else:
            ask(client, user, message.number, message.text, now)
    else:
        send_text(client, message.number, NOT_TEXT)


def new_link_code(conn, user_id: int, now: datetime) -> tuple[str, datetime]:
    """A fresh code for /profile, replacing the user's earlier one."""
    code = "".join(secrets.choice(LINK_ALPHABET) for _ in range(LINK_CODE_LENGTH))
    expires = now + LINK_CODE_TTL
    conn.execute("DELETE FROM whatsapp_link_codes WHERE user_id = %s OR expires_at < %s", (user_id, now))
    conn.execute("INSERT INTO whatsapp_link_codes (code, user_id, expires_at) VALUES (%s, %s, %s)",
                 (code, user_id, expires))
    return code, expires


def wa_link(code: str) -> str:
    """wa.me with "LINK <code>" typed in, ready to send to the business number."""
    return f"https://wa.me/{WHATSAPP_BUSINESS_NUMBER}?text={quote('LINK ' + code)}"


def link_number(number: str, code: str, now: datetime) -> str:
    """Tie `number` to the account that asked for `code`; the reply to send."""
    with db.connect() as conn:
        row = conn.execute("DELETE FROM whatsapp_link_codes WHERE code = %s RETURNING user_id, expires_at",
                           (code,)).fetchone()
        if row is None or row["expires_at"] < now:
            log.info("whatsapp link code refused (unknown or expired)")
            return BAD_CODE
        # A phone speaks for one account: linking it here unlinks it anywhere else.
        conn.execute("UPDATE users SET whatsapp_number = NULL, whatsapp_linked_at = NULL "
                     "WHERE whatsapp_number = %s AND id <> %s", (number, row["user_id"]))
        user = conn.execute(
            "UPDATE users SET whatsapp_number = %s, whatsapp_linked_at = %s, whatsapp_last_inbound_at = %s, "
            "whatsapp_reminders = true WHERE id = %s RETURNING id, username", (number, now, now, row["user_id"])
        ).fetchone()
        conn.execute("DELETE FROM whatsapp_conversations WHERE user_id = %s", (row["user_id"],))
    log.info("whatsapp linked user=%s", user["id"])
    return (f"You're connected, @{user['username']}! Ask me what's on, like \"free food today\" or "
            "\"AI talks this week\". I'll also remind you before events you're going to (send *stop* to turn "
            "that off).")


def unlink(conn, user_id: int) -> None:
    conn.execute("UPDATE users SET whatsapp_number = NULL, whatsapp_linked_at = NULL, whatsapp_last_inbound_at = NULL "
                 "WHERE id = %s", (user_id,))
    conn.execute("DELETE FROM whatsapp_conversations WHERE user_id = %s", (user_id,))
    conn.execute("DELETE FROM whatsapp_link_codes WHERE user_id = %s", (user_id,))


# -- commands ---------------------------------------------------------------------------------

def _help(client, user, number, now) -> None:
    send_text(client, number, HELP_TEXT)


def _stop(client, user, number, now) -> None:
    with db.connect() as conn:
        conn.execute("UPDATE users SET whatsapp_reminders = false WHERE id = %s", (user["id"],))
    send_text(client, number, "Reminders are off. You can still ask me about events. Send *start* to turn them back "
                              "on, or *unlink* to disconnect this number.")


def _start(client, user, number, now) -> None:
    with db.connect() as conn:
        conn.execute("UPDATE users SET whatsapp_reminders = true WHERE id = %s", (user["id"],))
    send_text(client, number, "Reminders are on: I'll message you before events you're going to.")


def _unlink(client, user, number, now) -> None:
    with db.connect() as conn:
        unlink(conn, user["id"])
    log.info("whatsapp unlinked by message user=%s", user["id"])
    send_text(client, number, "This number is disconnected from Yardbird. Connect it again from your profile any time.")


def _more(client, user, number, now) -> None:
    with db.connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s::int, %s::int)", (_USER_LOCK, user["id"]))
        state = load_conversation(conn, user["id"], now)
        if not state.more:
            send_text(client, number, NO_MORE)
            return
        shown, rest = state.more[:MORE_SHOWN], state.more[MORE_SHOWN:]
        cards = {r["id"]: r for r in db.cards_for(conn, user["id"], [m["event_id"] for m in shown])}
        picks = [{"event": _card(cards[m["event_id"]]), "why": m.get("why") or ""} for m in shown
                 if m["event_id"] in cards]
        state.more = rest
        state.turns = (state.turns + [{"role": "user", "text": "more"},
                                      {"role": "assistant", "text": "",
                                       "event_ids": [p["event"]["id"] for p in picks]}])[-MAX_TURNS:]
        save_conversation(conn, user["id"], state, now)
    if not picks:
        send_text(client, number, NO_MORE)
        return
    for i, pick in enumerate(picks):
        last = i == len(picks) - 1
        footer = f"Reply more for {len(rest)} others" if last and rest else None
        send_pick(client, number, pick, now, footer=footer)


COMMANDS = {"help": _help, "?": _help, "stop": _stop, "stop reminders": _stop, "start": _start,
            "reminders on": _start, "unlink": _unlink, "disconnect": _unlink, "more": _more, "more please": _more}


# -- buttons ----------------------------------------------------------------------------------

BUTTONS = {
    # id prefix: (what to write, the reply)
    "go": ("going", "✓ You're going to *{title}*. It's in your Saved list."),
    "like": ("like", "♥ Saved *{title}* as Interested."),
    "no": ("dislike", "Got it, you'll see fewer events like *{title}*."),
    "cant": ("cancel", "Removed *{title}* from your plans. No more reminders for it."),
}


def press(client: httpx.Client, user: dict, number: str, button_id: str, now: datetime) -> None:
    prefix, _, raw_id = button_id.partition(":")
    try:
        event_id = int(raw_id)
    except ValueError:
        event_id = 0
    if prefix not in BUTTONS or event_id <= 0:
        send_text(client, number, HELP_TEXT)
        return
    what, reply = BUTTONS[prefix]
    with db.connect() as conn:
        row = conn.execute("SELECT title FROM events_effective WHERE id = %s", (event_id,)).fetchone()
        if row is None:
            send_text(client, number, "That event isn't listed any more.")
            return
        if what == "going":
            actions.rsvp(conn, user["id"], event_id, "going")
        elif what == "cancel":
            actions.cancel_rsvp(conn, user["id"], event_id)
        else:
            actions.interact(conn, user["id"], event_id, what)
    log.info("whatsapp button user=%s action=%s event=%s", user["id"], what, event_id)
    send_text(client, number, reply.format(title=cut(row["title"], 120)))


# -- the conversation -------------------------------------------------------------------------

@dataclass
class Conversation:
    turns: list[dict] = field(default_factory=list)
    plan: dict | None = None
    more: list[dict] = field(default_factory=list)   # [{event_id, why}], what "more" sends next


def load_conversation(conn, user_id: int, now: datetime) -> Conversation:
    row = conn.execute("SELECT turns, last_plan, last_more, updated_at FROM whatsapp_conversations WHERE user_id = %s",
                       (user_id,)).fetchone()
    if row is None or row["updated_at"] < now - CONVERSATION_TTL:
        return Conversation()
    return Conversation(turns=list(row["turns"] or []), plan=row["last_plan"], more=list(row["last_more"] or []))


def save_conversation(conn, user_id: int, state: Conversation, now: datetime) -> None:
    conn.execute(
        """
        INSERT INTO whatsapp_conversations (user_id, turns, last_plan, last_more, updated_at)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (user_id) DO UPDATE SET turns = EXCLUDED.turns, last_plan = EXCLUDED.last_plan,
            last_more = EXCLUDED.last_more, updated_at = EXCLUDED.updated_at
        """,
        (user_id, Jsonb(state.turns[-MAX_TURNS:]), Jsonb(state.plan) if state.plan is not None else None,
         Jsonb(state.more[:MORE_KEPT]), now),
    )


def purge(conn, now: datetime) -> dict:
    """Forget what has outlived its use: conversations 24 hours after the last message,
    message ids after a week, expired link codes. The reminder job runs this every
    quarter hour."""
    counts = {}
    for name, sql, cutoff in (
        ("conversations", "DELETE FROM whatsapp_conversations WHERE updated_at < %s", now - CONVERSATION_TTL),
        ("inbound", "DELETE FROM whatsapp_inbound WHERE received_at < %s", now - INBOUND_TTL),
        ("link_codes", "DELETE FROM whatsapp_link_codes WHERE expires_at < %s", now),
    ):
        counts[name] = conn.execute(sql, (cutoff,)).rowcount
    return counts


def _card(row: dict) -> dict:
    from .main import to_event_card  # late: main imports this module
    return to_event_card(row)


def leftovers(result: dict) -> list[dict]:
    """What "more" will send: each channel's candidates the composer did not pick, taste
    and question interleaved, each event once."""
    picked = {p["event"]["id"] for p in result.get("picks") or []}
    taste = list((result.get("more") or {}).get("taste") or [])
    question = list((result.get("more") or {}).get("question") or [])
    out, seen = [], set(picked)
    while taste or question:
        for queue in (question, taste):
            if queue:
                item = queue.pop(0)
                event_id = item["event"]["id"]
                if event_id not in seen:
                    seen.add(event_id)
                    out.append({"event_id": event_id, "why": item.get("why") or ""})
    return out[:MORE_KEPT]


def ask(client: httpx.Client, user: dict, number: str, text: str, now: datetime) -> None:
    """A question for the assistant, with the conversation so far, answered in WhatsApp's
    own shapes: the answer as text, each pick as a message with buttons."""
    question = cut(" ".join(text.split()), 500)
    with db.connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s::int, %s::int)", (_USER_LOCK, user["id"]))
        state = load_conversation(conn, user["id"], now)
        request = SimpleNamespace(question=question, history=state.turns[-MAX_TURNS:], previous_plan=state.plan,
                                  replan=True)
        try:
            with _llm_client() as llm_client:
                result = assistant.ask(conn, llm_client, user["id"], request, now=now)
        except assistant.RateLimited:
            send_text(client, number, RATE_LIMITED)
            return
        state.turns = (state.turns + [{"role": "user", "text": question},
                                      {"role": "assistant", "text": result.get("answer") or "",
                                       "event_ids": [p["event"]["id"] for p in result.get("picks") or []]}])
        state.turns = state.turns[-MAX_TURNS:]
        state.plan = result.get("plan")
        state.more = leftovers(result)
        save_conversation(conn, user["id"], state, now)
    send_answer(client, number, result, now, more=len(state.more))


def _llm_client() -> httpx.Client:
    from .main import llm_client  # late, and through main, so the tests' fake gateway is used here too
    return llm_client()


def answer_text(result: dict) -> str:
    """The words of an answer: the offline note, the answer, the relaxation note, and,
    with no picks, the follow-up suggestions."""
    parts = []
    if result.get("status") == "no_model":
        parts.append(NO_MODEL_NOTE)
    if result.get("answer"):
        parts.append(result["answer"])
    if result.get("note"):
        parts.append(f"_{result['note']}_")
    if not result.get("picks") and result.get("follow_ups"):
        parts.append("Try: " + " · ".join(result["follow_ups"][:3]))
    return "\n\n".join(parts)


def pick_body(pick: dict, now: datetime) -> str:
    """A pick as WhatsApp text: the title in bold, when and where, friends going, why, the link."""
    card = pick["event"]
    start = datetime.fromisoformat(card["start_time"])
    end = datetime.fromisoformat(card["end_time"]) if card.get("end_time") else None
    when = notify.when_text(start, end, now)
    place = notify.place_text({"location_name": card.get("location_name"),
                               "location_address": card.get("location_address"),
                               "tags_json": [{"slug": s} for s in card.get("general_tags") or []]})
    lines = [f"*{cut(card['title'], 200)}*", f"{when} · {place}" if place else when]
    friends = [f"@{n}" for n in card.get("friends_going") or []]
    if friends:
        lines.append(f"{', '.join(friends[:3])} {'is' if len(friends) == 1 else 'are'} going")
    if pick.get("why"):
        lines += ["", f"✦ {pick['why']}"]
    lines += ["", notify.event_url(card["id"])]
    return "\n".join(lines)


def pick_buttons(event_id: int) -> list[tuple[str, str]]:
    return [(f"go:{event_id}", "I'll go"), (f"like:{event_id}", "♥ Interested"), (f"no:{event_id}", "Not for me")]


def send_pick(client: httpx.Client, number: str, pick: dict, now: datetime, footer: str | None = None) -> str:
    return send_buttons(client, number, pick_body(pick, now), pick_buttons(pick["event"]["id"]), footer=footer)


def send_answer(client: httpx.Client, number: str, result: dict, now: datetime, *, more: int = 0) -> None:
    text = answer_text(result)
    if text:
        send_text(client, number, text)
    picks = result.get("picks") or []
    for i, pick in enumerate(picks):
        footer = f"Reply more for {more} others" if i == len(picks) - 1 and more else None
        send_pick(client, number, pick, now, footer=footer)
    if not text and not picks:
        send_text(client, number, NO_MORE)
