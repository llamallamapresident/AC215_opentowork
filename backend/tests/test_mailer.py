"""app/mailer.py's SMTP side: connecting in each mode, signing in, one connection for a
run of messages, one reconnect when the server drops it, and an error kind (never a
message's content) for each way a send fails. The digest's tests use a fake mailer, so
these are the only tests of the real one; smtplib's classes are replaced by a stand-in
that records what it was asked to do, so no server or network is needed."""
import smtplib

import pytest

from app import mailer

PLAIN = mailer.SmtpConfig(host="mailpit", port=1025, mode="plain", username=None, password=None)
STARTTLS = mailer.SmtpConfig(host="smtp.example.com", port=587, mode="starttls", username="me", password="pw")
TLS = mailer.SmtpConfig(host="smtp.gmail.com", port=465, mode="tls", username="me@gmail.com", password="app")


class FakeSMTP:
    """smtplib.SMTP's surface that Mailer uses. Class attributes script the failures."""
    instances: list["FakeSMTP"] = []
    connect_error: Exception | None = None
    login_error: Exception | None = None
    send_errors: list[Exception] = []

    def __init__(self, host, port, timeout=None, context=None):
        if FakeSMTP.connect_error is not None:
            raise FakeSMTP.connect_error
        self.host, self.port, self.timeout, self.context = host, port, timeout, context
        self.calls: list[tuple] = []
        self.sent: list = []
        FakeSMTP.instances.append(self)

    def starttls(self, context=None):
        self.calls.append(("starttls",))

    def login(self, user, password):
        if FakeSMTP.login_error is not None:
            raise FakeSMTP.login_error
        self.calls.append(("login", user, password))

    def send_message(self, message):
        if FakeSMTP.send_errors:
            raise FakeSMTP.send_errors.pop(0)
        self.sent.append(message)

    def quit(self):
        self.calls.append(("quit",))


class FakeSMTPSSL(FakeSMTP):
    pass


@pytest.fixture(autouse=True)
def fake_smtp(monkeypatch):
    FakeSMTP.instances, FakeSMTP.connect_error, FakeSMTP.login_error, FakeSMTP.send_errors = [], None, None, []
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", FakeSMTPSSL)
    return FakeSMTP


def message(to="student@example.edu"):
    return mailer.build_message(to=to, subject="Your picks", text="Hi", html="<p>Hi</p>",
                                sender="Yardbird <picks@yardbird.example>")


def test_plain_smtp_needs_no_login_and_one_connection_carries_a_run():
    with mailer.Mailer(PLAIN) as mail:
        first, second = message(), message("other@example.edu")
        assert mail.send(first) == str(first["Message-ID"])
        mail.send(second)
    (smtp,) = FakeSMTP.instances
    assert type(smtp) is FakeSMTP and (smtp.host, smtp.port) == ("mailpit", 1025)
    assert smtp.sent == [first, second]
    assert smtp.calls == [("quit",)]  # no starttls, no login; closed on leaving the block


def test_starttls_upgrades_then_signs_in():
    mailer.Mailer(STARTTLS).send(message())
    (smtp,) = FakeSMTP.instances
    assert smtp.calls == [("starttls",), ("login", "me", "pw")]


def test_tls_connects_with_tls_from_the_start():
    mailer.Mailer(TLS).send(message())
    (smtp,) = FakeSMTP.instances
    assert type(smtp) is FakeSMTPSSL and smtp.port == 465 and smtp.context is not None
    assert smtp.calls == [("login", "me@gmail.com", "app")]


def test_no_configuration_is_its_own_error(monkeypatch):
    monkeypatch.setattr(mailer, "SMTP_URL", "")
    with pytest.raises(mailer.MailError) as caught:
        mailer.Mailer().send(message())
    assert caught.value.kind == "not_configured" and FakeSMTP.instances == []


def test_a_refused_password_and_an_unreachable_server_say_which():
    FakeSMTP.login_error = smtplib.SMTPAuthenticationError(535, b"bad credentials")
    with pytest.raises(mailer.MailError) as caught:
        mailer.Mailer(STARTTLS).send(message())
    assert caught.value.kind == "smtp_auth"
    FakeSMTP.login_error, FakeSMTP.connect_error = None, ConnectionRefusedError()
    with pytest.raises(mailer.MailError) as caught:
        mailer.Mailer(PLAIN).send(message())
    assert caught.value.kind == "smtp_connect"


def test_a_dropped_connection_is_reopened_once():
    FakeSMTP.send_errors = [smtplib.SMTPServerDisconnected("gone")]
    sent = message()
    assert mailer.Mailer(PLAIN).send(sent) == str(sent["Message-ID"])
    assert len(FakeSMTP.instances) == 2 and FakeSMTP.instances[1].sent == [sent]


def test_dropped_twice_gives_up():
    FakeSMTP.send_errors = [smtplib.SMTPServerDisconnected("gone"), ConnectionResetError()]
    with pytest.raises(mailer.MailError) as caught:
        mailer.Mailer(PLAIN).send(message())
    assert caught.value.kind == "smtp_disconnected"


def test_a_refused_recipient_and_other_server_errors():
    FakeSMTP.send_errors = [smtplib.SMTPRecipientsRefused({"x@example.edu": (550, b"no such user")})]
    with pytest.raises(mailer.MailError) as caught:
        mailer.Mailer(PLAIN).send(message())
    assert caught.value.kind == "smtp_recipient"
    FakeSMTP.send_errors = [smtplib.SMTPDataError(554, b"rejected")]
    with pytest.raises(mailer.MailError) as caught:
        mailer.Mailer(PLAIN).send(message())
    assert caught.value.kind == "smtp_send"


def test_closing_ignores_a_server_that_already_hung_up():
    mail = mailer.Mailer(PLAIN)
    mail.send(message())
    FakeSMTP.instances[0].quit = lambda: (_ for _ in ()).throw(smtplib.SMTPServerDisconnected("gone"))
    mail.close()
    mail.close()  # twice is fine


def test_configured_reads_the_url(monkeypatch):
    monkeypatch.setattr(mailer, "SMTP_URL", "")
    assert not mailer.configured()
    monkeypatch.setattr(mailer, "SMTP_URL", "smtps://me%40gmail.com@smtp.gmail.com")
    monkeypatch.setattr(mailer, "SMTP_PASSWORD", "app-password")
    assert mailer.configured()
    config = mailer.parse_smtp_url(mailer.SMTP_URL, mailer.SMTP_PASSWORD)
    assert (config.username, config.port, config.mode, config.password) == ("me@gmail.com", 465, "tls", "app-password")
