"""Sending email over SMTP: the daily email's only way out (app/digest.py).

SMTP rather than a provider's HTTP API, so the provider is a URL, like the model behind
LLM_BASE_URL: Mailpit in compose (smtp://mailpit:1025, every message caught and shown at
http://localhost:8025), a Gmail account for a free demo (smtps://you%40gmail.com@smtp.gmail.com:465,
the password a Google app password), Resend with a domain in production
(smtps://resend@smtp.resend.com:465, the password its API key), or any other provider's
SMTP relay. Config:

    SMTP_URL        smtp://host:port (plain, as Mailpit wants), smtp+starttls://host:587,
                    or smtps://host:465 (TLS from the start). A user name goes before the
                    host. Empty: email is not configured, and the digest refuses to send.
    SMTP_PASSWORD   the password (a provider's API key). A secret, so not in the URL.
    EMAIL_FROM      "Yardbird <picks@your-domain>": the domain must be one the provider
                    has verified (SPF and DKIM), or the mail lands in spam or bounces.
                    With Gmail, the account's own address ("Yardbird <you@gmail.com>").
    EMAIL_REPLY_TO  optional: where a reply goes (a team inbox). Without it, the From.
"""
from __future__ import annotations

import os
import smtplib
import ssl
from dataclasses import dataclass
from email import policy
from email.message import EmailMessage
from email.utils import formataddr, make_msgid, parseaddr
from urllib.parse import unquote, urlsplit

SMTP_URL = os.environ.get("SMTP_URL", "").strip()
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
EMAIL_FROM = os.environ.get("EMAIL_FROM", "Yardbird <picks@yardbird.localhost>").strip()
EMAIL_REPLY_TO = os.environ.get("EMAIL_REPLY_TO", "").strip()
SMTP_TIMEOUT_S = 20.0


class MailError(Exception):
    """A message could not be handed to the SMTP server. `kind` is safe to log."""

    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    mode: str  # "plain", "starttls" or "tls"
    username: str | None
    password: str | None


def parse_smtp_url(url: str, password: str = "") -> SmtpConfig | None:
    """SMTP_URL as a config, or None when it is empty or not an SMTP URL."""
    if not url:
        return None
    parts = urlsplit(url)
    modes = {"smtp": ("plain", 25), "smtp+starttls": ("starttls", 587), "smtps": ("tls", 465)}
    if parts.scheme not in modes or not parts.hostname:
        return None
    mode, default_port = modes[parts.scheme]
    return SmtpConfig(host=parts.hostname, port=parts.port or default_port, mode=mode,
                      username=unquote(parts.username) if parts.username else None,
                      password=password or (unquote(parts.password) if parts.password else None))


def configured() -> bool:
    return parse_smtp_url(SMTP_URL, SMTP_PASSWORD) is not None


def build_message(*, to: str, subject: str, text: str, html: str, unsubscribe: str | None = None,
                  images: dict[str, bytes] | None = None, inline_domain: str = "yardbird",
                  sender: str = EMAIL_FROM, reply_to: str = EMAIL_REPLY_TO) -> EmailMessage:
    """A multipart/alternative message (plain text first, then HTML). With `unsubscribe`
    (an https URL), the List-Unsubscribe headers that Gmail and Yahoo ask bulk senders
    for: the mail client's own Unsubscribe button POSTs to it (RFC 8058). `images` (file
    name: bytes) go inside the message next to the HTML (multipart/related), each with
    Content-ID <name@inline_domain>, which the HTML refers to as cid:name@inline_domain."""
    # Lines up to RFC 5322's 998 characters: the default 78 folds the long, space-free
    # List-Unsubscribe URL into encoded words, which mail clients then fail to recognise.
    message = EmailMessage(policy=policy.default.clone(max_line_length=998))
    name, address = parseaddr(sender)
    message["From"] = formataddr((name, address)) if name else address
    message["To"] = to
    message["Subject"] = subject
    if reply_to:
        message["Reply-To"] = reply_to
    domain = address.rsplit("@", 1)[-1] if "@" in address else None
    message["Message-ID"] = make_msgid(domain=domain)
    if unsubscribe:
        message["List-Unsubscribe"] = f"<{unsubscribe}>"
        message["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    message.set_content(text)
    message.add_alternative(html, subtype="html")
    if images:
        html_part = message.get_body(("html",))
        for name, data in images.items():
            subtype = "jpeg" if name.endswith((".jpg", ".jpeg")) else "png"
            html_part.add_related(data, "image", subtype, cid=f"<{name}@{inline_domain}>", filename=name,
                                  disposition="inline")
    return message


class Mailer:
    """One SMTP connection for a run of messages, opened on the first send and reopened
    once if the server dropped it. `with Mailer() as mail: mail.send(message)`."""

    def __init__(self, config: SmtpConfig | None = None):
        self.config = config or parse_smtp_url(SMTP_URL, SMTP_PASSWORD)
        self._smtp: smtplib.SMTP | None = None

    def __enter__(self) -> "Mailer":
        return self

    def __exit__(self, *_) -> None:
        self.close()

    def _connect(self) -> smtplib.SMTP:
        config = self.config
        if config is None:
            raise MailError("not_configured")
        try:
            if config.mode == "tls":
                smtp = smtplib.SMTP_SSL(config.host, config.port, timeout=SMTP_TIMEOUT_S,
                                        context=ssl.create_default_context())
            else:
                smtp = smtplib.SMTP(config.host, config.port, timeout=SMTP_TIMEOUT_S)
                if config.mode == "starttls":
                    smtp.starttls(context=ssl.create_default_context())
            if config.username:
                smtp.login(config.username, config.password or "")
        except smtplib.SMTPAuthenticationError:
            raise MailError("smtp_auth") from None
        except (OSError, smtplib.SMTPException):
            raise MailError("smtp_connect") from None
        return smtp

    def send(self, message: EmailMessage) -> str:
        """Hand the message over; returns its Message-ID."""
        for attempt in (1, 2):
            if self._smtp is None:
                self._smtp = self._connect()
            try:
                self._smtp.send_message(message)
                return str(message["Message-ID"])
            except smtplib.SMTPRecipientsRefused:
                raise MailError("smtp_recipient") from None
            except (smtplib.SMTPServerDisconnected, ConnectionError):
                self._smtp = None
                if attempt == 2:
                    raise MailError("smtp_disconnected") from None
            except (OSError, smtplib.SMTPException):
                self._smtp = None
                raise MailError("smtp_send") from None
        raise MailError("smtp_send")  # unreachable

    def close(self) -> None:
        if self._smtp is not None:
            try:
                self._smtp.quit()
            except (OSError, smtplib.SMTPException):
                pass
            self._smtp = None
