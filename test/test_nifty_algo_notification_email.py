"""What the critical alert email records, by what the mail server really did.

The worker sends through its real mail code to a mail server on this computer.
"""

import json
import socket

import pytest
from sqlalchemy.exc import OperationalError

from database.nifty_algo_db import (
    NiftyDiscordSettings,
    NiftyNotificationAttempt,
    NiftyNotificationDelivery,
    NiftySafetyIncident,
)
from services.nifty_algo import reports
from services.nifty_algo.report_labels import LABELS
from test.nifty_mail_server import HANGS_UP, SAYS_NOTHING, MailServer
from test.test_nifty_algo_notification_lease import (
    Killed,
    discord_off,
    email,
    failed_alert,
    needed,
)
from test.test_nifty_algo_notification_lease import clock as clock
from test.test_nifty_algo_notification_lease import worker as worker
from test.test_nifty_algo_paper_executor import USER
from test.test_nifty_algo_safety_center import store as store

RECIPIENT, PASSWORD = "trader@example.com", "test-only-password"
SENDER = "bot@example.com"
#: Server text names the recipient, as real ones do.
REFUSES = f"550 5.7.1 <{RECIPIENT}> not wanted here"


@pytest.fixture
def mail(monkeypatch):
    lookups = []
    monkeypatch.setattr(socket, "getfqdn", lambda *_name: lookups.append(1) or "localhost")
    with MailServer() as server:
        settings = {
            "smtp_server": "127.0.0.1",
            "smtp_port": server.port,
            "smtp_username": "test-only",
            "smtp_password": PASSWORD,
            "smtp_use_tls": False,
            "smtp_from_email": SENDER,
        }
        monkeypatch.setattr(reports, "_default_smtp_settings", lambda: dict(settings))
        monkeypatch.setattr(reports, "_default_recipient", lambda _user: RECIPIENT)
        server.lookups = lookups
        yield server


@pytest.fixture
def sender(store, worker, mail):
    """A worker with one critical email waiting and Discord off, as after a restart."""
    failed_alert(store, worker)
    discord_off(store)
    return worker(email=None)


def results(store):
    with store.sessions() as db:
        rows = (
            db.query(NiftyNotificationAttempt)
            .filter_by(delivery_id=email(store)["id"])
            .order_by(NiftyNotificationAttempt.attempt)
        )
        return [(row.result["outcome"], row.result["code"]) for row in rows]


def waits(store, clock):
    """Seconds until the email is tried again."""
    with store.sessions() as db:
        row = db.get(NiftyNotificationDelivery, email(store)["id"])
        return (row.next_at - clock().replace(tzinfo=None)).total_seconds()


def after_sending(monkeypatch, change):
    """Run ``change`` once the mail server has answered, before the worker records it."""
    send = reports._default_send

    def sent(*args, **kwargs):
        result = send(*args, **kwargs)
        change()
        return result

    monkeypatch.setattr(reports, "_default_send", sent)


def never_sent_again(store, sender, mail, clock):
    """Not by this worker, nor by the next one."""
    before = mail.connections
    for _ in range(20):
        sender.tick()
        clock.forward(60)
    assert mail.connections == before
    assert not needed(store, clock())


# --- accepted -------------------------------------------------------------------


@pytest.mark.parametrize("farewell", ["221 bye", "421 closing", HANGS_UP])
def test_an_accepted_email_is_sent_once_whatever_happens_to_the_goodbye(
    store, sender, mail, clock, farewell
):
    mail.answers["QUIT"] = farewell
    sender.tick()
    assert results(store) == [("DELIVERED", "SMTP_ACCEPTED")]
    assert email(store)["status"] == "DELIVERED"
    never_sent_again(store, sender, mail, clock)
    (message,) = mail.received
    assert f"To: {RECIPIENT}" in message and "STALE_DATA" in message


def test_an_accepted_email_acknowledges_no_incident(store, sender, mail):
    def incident():
        with store.sessions() as db:
            row = db.query(NiftySafetyIncident).one()
            return {key: value for key, value in vars(row).items() if key[0] != "_"}

    before = incident()
    sender.tick()
    assert email(store)["status"] == "DELIVERED" and incident() == before
    assert not store.notification_health(USER)["acceptance_is_acknowledgement"]


def test_no_email_waits_for_the_name_of_this_computer(store, sender, mail):
    """Python's mail library looks it up, which took 70 seconds on a macOS computer. The
    claim lasts 60, so an accepted email was recorded as not confirmed."""
    sender.tick()
    assert mail.names == ["127.0.0.1"] and mail.lookups == []


# --- definitely not sent ----------------------------------------------------------

#: What the mail server does, and the reason the page shows.
REFUSALS = {
    "sign-in": ({"AUTH": "535 5.7.8 Bad credentials"}, "SMTP_SIGN_IN_REFUSED"),
    "recipient": ({"RCPT": REFUSES}, "SMTP_RECIPIENT_REFUSED"),
    "sender": ({"MAIL": REFUSES}, "SMTP_SENDER_REFUSED"),
    "data command": ({"DATA": "554 5.5.1 No"}, "SMTP_MESSAGE_REFUSED"),
    "message": ({"MESSAGE": f"554 5.7.0 From <{SENDER}>"}, "SMTP_MESSAGE_REFUSED"),
    "message for now": ({"MESSAGE": "451 4.3.0 Later"}, "SMTP_MESSAGE_REFUSED"),
    "no greeting in time": ({"CONNECT": SAYS_NOTHING}, "SMTP_UNREACHABLE"),
    "hangs up at once": ({"CONNECT": HANGS_UP}, "SMTP_UNREACHABLE"),
    "hangs up at the sign-in": ({"AUTH": HANGS_UP}, "SMTP_UNREACHABLE"),
}


@pytest.mark.parametrize("case", REFUSALS)
def test_a_refused_email_is_tried_again_and_says_why(store, sender, mail, clock, caplog, case):
    answers, reason = REFUSALS[case]
    mail.answers.update(answers)
    sender.tick()
    assert results(store) == [("RETRY", reason)]
    assert email(store)["status"] == "RETRY" and needed(store, clock())
    assert reason in LABELS
    # Nothing that the mail server, the settings or the account hold.
    with store.sessions() as db:
        kept = json.dumps([row.result for row in db.query(NiftyNotificationAttempt)])
    kept += json.dumps(store.notifications(USER)) + caplog.text
    assert "SMTP" in caplog.text or "Email" in caplog.text
    for private in (RECIPIENT, SENDER, PASSWORD, "test-only", "5.7", "5.5.1", "4.3.0"):
        assert private not in kept
    mail.answers.clear()
    clock.forward(60)
    sender.tick()
    assert results(store)[1:] == [("DELIVERED", "SMTP_ACCEPTED")]


def test_a_mail_server_that_is_not_there_is_tried_again(store, sender, mail):
    mail.shutdown()
    mail.server_close()
    sender.tick()
    assert results(store) == [("RETRY", "SMTP_UNREACHABLE")]


def test_settings_that_cannot_be_read_are_tried_again(store, sender, mail, clock, monkeypatch):
    read = reports._default_smtp_settings

    def busy():
        raise OperationalError("SELECT", {}, Exception("database is locked"))

    monkeypatch.setattr(reports, "_default_smtp_settings", busy)
    sender.tick()
    assert results(store) == [("RETRY", "SMTP_SETTINGS_UNREADABLE")]
    monkeypatch.setattr(reports, "_default_smtp_settings", read)
    clock.forward(60)
    sender.tick()
    assert email(store)["status"] == "DELIVERED"


def test_an_account_without_an_email_address_is_named_as_the_reason(
    store, sender, mail, monkeypatch
):
    monkeypatch.setattr(reports, "_default_recipient", lambda _user: None)
    sender.tick()
    assert results(store) == [("RETRY", "RECIPIENT_UNAVAILABLE")]
    assert mail.connections == 0


def test_a_refused_email_is_given_up_after_five_attempts(store, sender, mail, clock):
    """With Discord off throughout: it keeps its worker until then and asks Discord nothing."""
    mail.answers["AUTH"] = "535 5.7.8 Bad credentials"
    pauses = []
    for attempt in range(1, 6):
        sender.tick()
        assert mail.connections == attempt
        if attempt < 5:
            pauses.append(waits(store, clock))
            assert needed(store, clock())
            clock.forward(pauses[-1] - 1)
            sender.tick()
            assert mail.connections == attempt
            clock.forward(1)
    assert pauses == [60, 120, 240, 480]
    assert email(store)["status"] == "DEAD"
    (failure,) = [
        row
        for row in store.notification_failures(USER)["items"]
        if row["destination"] == "email_fallback"
    ]
    assert failure["last_result"]["code"] == "SMTP_SIGN_IN_REFUSED" and failure["attempts"] == 5
    never_sent_again(store, sender, mail, clock)
    assert mail.received == [] and sender.transport.mock_calls == []
    with store.sessions() as db:
        assert db.get(NiftyDiscordSettings, USER).rate_limit_until is None


# --- not known whether it was sent --------------------------------------------------


@pytest.mark.parametrize("answer", [HANGS_UP, SAYS_NOTHING], ids=["hangs up", "says nothing"])
def test_an_email_whose_answer_was_lost_is_never_sent_again(store, sender, mail, clock, answer):
    mail.answers["MESSAGE"] = answer
    sender.tick()
    assert results(store) == [("AMBIGUOUS", "SMTP_UNKNOWN")]
    mail.answers.clear()
    never_sent_again(store, sender, mail, clock)
    assert len(mail.received) == 1


@pytest.mark.parametrize(
    "result",
    [
        None,
        True,
        "sent",
        [{"success": True}],
        {},
        {"success": "yes"},
        {"success": 1},
        {"message": "Email sent successfully"},
        {"success": False, "message": "no"},
        {"success": False, "retry_safe": None},
        {"success": False, "retry_safe": "yes"},
        {"success": False, "retry_safe": False, "error_type": "SMTPAuthenticationError"},
        {"success": None, "retry_safe": True},
        {"retry_safe": True},
        {"success": True, "retry_safe": True},
    ],
    ids=repr,
)
def test_a_result_that_is_not_understood_is_held(store, sender, mail, clock, monkeypatch, result):
    sent = []
    monkeypatch.setattr(reports, "_default_send", lambda *_a, **_k: sent.append(1) or result)
    for _ in range(20):
        sender.tick()
        clock.forward(60)
    assert results(store) == [("AMBIGUOUS", "SMTP_UNKNOWN")] and len(sent) == 1


@pytest.mark.parametrize("kind", [f"550 <{RECIPIENT}>", None, 5, ["x"], "MessageError"])
def test_an_unknown_reason_is_not_repeated(store, sender, mail, monkeypatch, kind):
    refused = {"success": False, "retry_safe": True, "error_type": kind, "message": RECIPIENT}
    monkeypatch.setattr(reports, "_default_send", lambda *_a, **_k: refused)
    sender.tick()
    assert results(store) == [("RETRY", "SMTP_SEND_FAILED")]


# --- a restart or a takeover while the email is being sent ----------------------------


def test_an_email_accepted_while_the_lease_was_lost_is_recorded_and_sent_once(
    store, sender, worker, mail, clock, monkeypatch
):
    other = worker(email=None)

    def taken_over():
        clock.forward(31)
        assert other.tick()["status"] != "STANDBY"

    after_sending(monkeypatch, taken_over)
    sender.tick()
    assert results(store) == [("DELIVERED", "SMTP_ACCEPTED")]
    never_sent_again(store, other, mail, clock)
    assert len(mail.received) == 1


def test_an_email_refused_while_the_lease_was_lost_is_sent_by_the_new_worker(
    store, sender, worker, mail, clock, monkeypatch
):
    other = worker(email=None)
    mail.answers["RCPT"] = REFUSES

    def taken_over():
        mail.answers.clear()
        clock.forward(31)
        other.tick()
        assert mail.connections == 1

    with monkeypatch.context() as during:
        after_sending(during, taken_over)
        sender.tick()
    assert results(store) == [("RETRY", "SMTP_RECIPIENT_REFUSED")]
    clock.forward(60)
    other.tick()
    assert sender.tick()["status"] == "STANDBY"
    assert results(store)[1:] == [("DELIVERED", "SMTP_ACCEPTED")] and len(mail.received) == 1


@pytest.mark.parametrize("answers", [{}, {"AUTH": "535 5.7.8 Bad credentials"}])
def test_an_answer_that_comes_after_the_claim_ended_changes_nothing(
    store, sender, worker, mail, clock, monkeypatch, answers
):
    other = worker(email=None)
    mail.answers.update(answers)

    def ended_by_another_worker():
        clock.forward(61)
        other.tick()
        assert email(store)["status"] == "AMBIGUOUS"

    after_sending(monkeypatch, ended_by_another_worker)
    sender.tick()
    assert email(store)["status"] == "AMBIGUOUS" and results(store) == []
    never_sent_again(store, other, mail, clock)


def test_a_worker_killed_after_sending_leaves_no_second_email(
    store, sender, worker, mail, clock, monkeypatch
):
    def killed():
        raise Killed

    with monkeypatch.context() as during:
        after_sending(during, killed)
        with pytest.raises(Killed):
            sender.tick()
    clock.forward(61)
    never_sent_again(store, worker(email=None), mail, clock)
    assert email(store)["status"] == "AMBIGUOUS" and len(mail.received) == 1


def test_a_restart_between_two_attempts_keeps_the_count_and_the_wait(
    store, sender, worker, mail, clock
):
    mail.answers["AUTH"] = "535 5.7.8 Bad credentials"
    sender.tick()
    sender.close()
    for attempt in range(2, 6):
        restarted = worker(email=None)
        restarted.tick()
        assert mail.connections == attempt - 1
        clock.forward(waits(store, clock))
        restarted.tick()
        assert mail.connections == attempt
        restarted.close()
    assert email(store)["status"] == "DEAD" and email(store)["attempts"] == 5
