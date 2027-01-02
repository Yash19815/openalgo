"""Which worker may send, what a takeover may send, and the worker's own permission check."""

import threading
from datetime import timedelta
from unittest.mock import Mock

import httpx
import pytest
from sqlalchemy.exc import OperationalError

from database import sqlite_lock_deadline
from database.nifty_algo_db import (
    NiftyDiscordReportRequest,
    NiftyDiscordSettings,
    NiftyNotificationDelivery,
    NiftyStore,
    StateConflict,
)
from services.nifty_algo.discord_bot import DiscordREST, DiscordSettings
from services.nifty_algo.notification_worker import NotificationWorker
from test.test_nifty_algo_discord import (
    APP,
    GUILD,
    command_response,
    configuration,
    configured,
    critical,
)
from test.test_nifty_algo_discord_old_events import queue
from test.test_nifty_algo_notification_completion import report_interaction
from test.test_nifty_algo_paper_executor import NOW, USER
from test.test_nifty_algo_safety_center import client as client
from test.test_nifty_algo_safety_center import login
from test.test_nifty_algo_safety_center import store as store

DELIVERED = {"outcome": "DELIVERED", "code": "HTTP_ACCEPTED"}
READY = {"ready": True, "errors": [], "bot_id": APP}
MISSING = {"ready": False, "errors": ["bot-status:MISSING_PERMISSIONS"], "bot_id": APP}


class Killed(BaseException):
    """The process ends here: no handler of the worker runs."""


class Clock:
    def __init__(self):
        self.now = NOW

    def __call__(self):
        return self.now

    def forward(self, seconds):
        self.now += timedelta(seconds=seconds)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def worker(store, clock):
    """Build a worker as its own process would: an own store on the same database."""

    def build(**options):
        transport = Mock()
        transport.send.return_value = DELIVERED
        transport.validate.return_value = READY
        options = {
            "transport": transport,
            "email": Mock(return_value={"outcome": "DELIVERED", "code": "SMTP_ACCEPTED"}),
            "clock": clock,
            **options,
        }
        return NotificationWorker(NiftyStore(store.engine), USER, **options)

    return build


def alert(store):
    return next(r for r in store.notifications(USER) if r["destination"] == "critical-alerts")


def check_finished(worker):
    worker.check.thread.join(10)
    assert not worker.check.thread.is_alive()


# --- the lease ----------------------------------------------------------------


def test_a_worker_without_the_lease_sends_nothing_and_waits(store, worker):
    configured(store)
    first, second = worker(), worker()
    first.tick()
    critical(store)
    assert second.tick() == {"status": "STANDBY"}
    assert not second.transport.send.called and not second.email.called
    assert store.notifications(USER) == []
    assert first.tick()["status"] == "DELIVERED"
    assert store.notification_worker_health(USER, NOW)["operational"]


def test_a_lease_that_is_renewed_is_never_taken_and_an_expired_one_is(store, worker, clock):
    configured(store)
    first, second = worker(), worker()
    for _ in range(3):
        first.tick()
        clock.forward(20)
        assert second.tick()["status"] == "STANDBY"
    clock.forward(10)
    assert second.tick()["status"] != "STANDBY"
    assert first.tick()["status"] == "STANDBY"


def test_a_clean_stop_frees_the_lease_at_once(store, worker):
    configured(store)
    first, second = worker(), worker()
    first.tick()
    first.close()
    assert store.notification_worker_health(USER, NOW)["status"] == "STOPPED"
    assert second.tick()["status"] == "IDLE"
    first.close()
    assert store.notification_worker_health(USER, NOW)["operational"]


def test_the_health_record_says_who_started_the_active_worker(store, worker):
    worker(with_openalgo=True).tick()
    assert store.notification_worker_health(USER, NOW)["started_by"] == "OPENALGO"
    assert worker().tick()["status"] == "STANDBY"
    store.heartbeat_notification_worker(USER, "manual", NOW + timedelta(seconds=31))
    later = NOW + timedelta(seconds=32)
    assert store.notification_worker_health(USER, later)["started_by"] == "SEPARATELY"


# --- a takeover never repeats a delivery whose outcome is uncertain ------------


def test_the_old_worker_dies_before_the_claim(store, worker, clock):
    configured(store)
    old, new = worker(), worker()
    critical(store)
    old.store.claim_notification = Mock(side_effect=Killed)
    with pytest.raises(Killed):
        old.tick()
    assert new.tick()["status"] == "STANDBY"
    clock.forward(31)
    assert new.tick()["status"] == "DELIVERED"
    sent = [c.args[1]["nonce"] for c in new.transport.send.call_args_list]
    assert sent == [str(alert(store)["id"])] and not old.transport.send.called


@pytest.mark.parametrize("moment", ["before the request", "after Discord accepted"])
def test_the_old_worker_dies_after_the_claim(store, worker, clock, moment):
    configured(store)
    old, new = worker(), worker()
    critical(store)
    if moment == "before the request":
        old.transport.send.side_effect = Killed
    else:
        old.store.notification_result = Mock(side_effect=Killed)
    with pytest.raises(Killed):
        old.tick()
    claimed = alert(store)["id"]
    clock.forward(31)
    for _ in range(40):
        new.tick()
        clock.forward(2)
    assert alert(store)["status"] == "AMBIGUOUS"
    nonces = [c.args[1]["nonce"] for c in new.transport.send.call_args_list]
    assert str(claimed) not in nonces
    # The existing recovery tells the trader by email instead.
    assert new.email.call_count == 1
    with pytest.raises(StateConflict):
        store.replay_dead_notification(USER, claimed, 1, clock())


@pytest.mark.parametrize("seconds,status", [(31, "DELIVERED"), (61, "AMBIGUOUS")])
def test_a_slow_old_worker_finishes_after_the_takeover(store, worker, clock, seconds, status):
    configured(store)
    old, new = worker(), worker()
    critical(store)

    def slow(*_args, **_kwargs):
        clock.forward(seconds)
        assert new.tick()["status"] != "STANDBY"
        return DELIVERED

    old.transport.send.side_effect = slow
    old.tick()
    first = alert(store)
    assert first["status"] == status
    new.tick()
    assert alert(store)["status"] == status
    nonces = [c.args[1]["nonce"] for c in new.transport.send.call_args_list]
    assert str(first["id"]) not in nonces
    assert old.tick()["status"] == "STANDBY"


def test_a_lease_lost_just_before_the_claim_stops_the_claim(store, worker, clock):
    """The takeover lands after the worker's last renewal, right at its claim."""
    configured(store)
    old, new = worker(), worker()
    critical(store)
    store.record_event(USER, "discord_test", {}, NOW)
    claim = old.store.claim_notification

    def taken_over(*args, **kwargs):
        clock.forward(31)
        assert new.tick()["status"] == "DELIVERED"
        return claim(*args, **kwargs)

    old.store.claim_notification = taken_over
    old.tick()
    assert not old.transport.send.called and not old.email.called
    assert new.transport.send.call_count == 1
    assert "PENDING" in [r["status"] for r in store.notifications(USER)]


def test_a_lease_lost_before_a_private_report_claim_stops_it(store, worker, clock):
    configured(store)
    settings = DiscordSettings.model_validate(configuration())
    command_response(store, USER, settings, report_interaction(), NOW)
    old, new = worker(), worker()
    claim = old.store.claim_discord_report

    def taken_over(*args, **kwargs):
        clock.forward(31)
        new.store.heartbeat_notification_worker(USER, new.owner, clock())
        return claim(*args, **kwargs)

    old.store.claim_discord_report = taken_over
    old.tick()
    assert not old.transport.edit_private_report.called


# --- the permission check -----------------------------------------------------


def saved(store, revision=0, **updates):
    token = "test-only-bot-token" if revision == 0 else None
    return store.save_discord_configuration(USER, revision, configuration(**updates), token, NOW)


def test_a_save_asks_discord_nothing_and_waits_for_the_worker(store, client, monkeypatch):
    def no_network(*_args, **_kwargs):
        raise AssertionError("the save reached Discord")

    monkeypatch.setattr(DiscordREST, "request", no_network)
    headers = login(client)
    data = {
        "revision": 0,
        "configuration": configuration(),
        "token": "test-only-bot-token",
        "confirm": "SAVE_DISCORD_SETTINGS",
    }
    result = client.post("/api/nifty-algo/discord", json=data, headers=headers)
    assert result.status_code == 200
    assert result.json["data"]["check"] == "WAITING" and not result.json["data"]["verified"]


def test_the_worker_verifies_a_saved_revision_on_its_next_cycle(store, worker):
    saved(store)
    sender = worker()
    sender.tick()
    check_finished(sender)
    critical(store)
    assert sender.tick()["status"] == "DELIVERED"
    result = store.discord_configuration(USER)
    assert result["verified"] and result["check"] == "VERIFIED"
    assert sender.transport.validate.call_count == 1


def test_a_permission_problem_is_stored_and_not_asked_again(store, worker, clock):
    saved(store)
    sender = worker()
    sender.transport.validate.return_value = MISSING
    sender.tick()
    check_finished(sender)
    for _ in range(5):
        sender.tick()
        clock.forward(1000)
    result = store.discord_configuration(USER)
    assert result["check"] == "PROBLEMS" and not result["verified"]
    assert result["verification"]["errors"] == ["bot-status:MISSING_PERMISSIONS"]
    assert sender.transport.validate.call_count == 1
    assert not sender.transport.send.called


def test_an_unreachable_discord_is_asked_again_with_growing_delays(store, worker, clock):
    saved(store)
    sender = worker()
    asked = []

    def unreachable(_settings):
        asked.append(clock())
        raise httpx.ConnectTimeout("test-only-bot-token")

    sender.transport.validate.side_effect = unreachable
    sender.tick()
    check_finished(sender)
    sender.tick()
    assert store.discord_configuration(USER)["check"] == "UNREACHABLE"
    for _ in range(3600 // 15):
        clock.forward(15)
        sender.tick()
        if sender.check:
            check_finished(sender)
    gaps = [(b - a).total_seconds() for a, b in zip(asked, asked[1:], strict=False)]
    assert gaps[:5] == pytest.approx([30, 60, 120, 300, 900], abs=20)
    assert all(gap == pytest.approx(900, abs=20) for gap in gaps[4:])
    # A worker started again goes on with the same delay instead of asking at once.
    sender.close()
    again = worker()
    again.tick()
    assert again.check is None
    assert "test-only-bot-token" not in str(store.discord_configuration(USER))


def test_an_answer_for_an_older_revision_never_verifies_a_newer_one(store, worker):
    """The newer save lands after the check's answer, right at the write."""
    saved(store)
    sender = worker()
    sender.tick()
    check_finished(sender)
    record = sender.store.record_discord_check

    def newer_save_first(*args, **kwargs):
        saved(store, 1)
        return record(*args, **kwargs)

    sender.store.record_discord_check = newer_save_first
    sender.transport.validate.return_value = MISSING
    sender.tick()
    sender.store.record_discord_check = record
    result = store.discord_configuration(USER)
    assert result["revision"] == 2 and result["check"] == "WAITING" and not result["verified"]
    sender.tick()
    check_finished(sender)
    sender.tick()
    assert store.discord_configuration(USER)["check"] == "PROBLEMS"


def test_a_check_made_by_hand_meanwhile_is_not_overwritten(store, worker):
    saved(store)
    sender = worker()
    sender.transport.validate.return_value = MISSING
    sender.tick()
    check_finished(sender)
    store.verify_discord_configuration(USER, 1, READY, NOW)
    sender.tick()
    assert store.discord_configuration(USER)["verified"]


def test_a_slow_check_holds_up_neither_the_lease_nor_the_email_fallback(store, worker, clock):
    configured(store)
    critical(store)
    failing = worker()
    failing.transport.send.return_value = {"outcome": "DEAD", "code": "HTTP_403"}
    failing.tick()
    failing.close()
    saved(store, 1)
    sender, release = worker(), threading.Event()
    sender.transport.validate.side_effect = lambda _settings: release.wait(30) and READY
    try:
        assert sender.tick()["status"] == "DELIVERED"
        assert sender.email.call_count == 1 and not sender.transport.send.called
        for _ in range(4):
            clock.forward(20)
            sender.tick()
            assert store.notification_worker_health(USER, clock())["operational"]
        assert sender.transport.validate.call_count == 1
    finally:
        release.set()
    check_finished(sender)
    sender.tick()
    assert store.discord_configuration(USER)["verified"]


def test_the_check_runs_outside_any_database_transaction(store, worker):
    saved(store)
    sender, wrote = worker(), []

    def writes_meanwhile(_settings):
        with sqlite_lock_deadline(0.2):
            NiftyStore(store.engine).record_event(USER, "discord_test", {}, NOW)
        wrote.append(True)
        return READY

    sender.transport.validate.side_effect = writes_meanwhile
    sender._check_permissions(NOW)
    check_finished(sender)
    assert wrote == [True]


def test_discord_turned_off_is_not_checked(store, worker):
    saved(store, enabled=False)
    sender = worker()
    sender.tick()
    assert sender.check is None and store.discord_configuration(USER)["check"] is None


def test_verification_survives_an_app_restart_and_a_worker_restart(store, worker):
    configured(store)
    for _ in range(2):
        reopened = NiftyStore(store.engine)
        reopened.initialize()
        assert reopened.discord_configuration(USER)["check"] == "VERIFIED"
        sender = worker()
        sender.tick()
        assert sender.check is None and not sender.transport.validate.called
        sender.close()


@pytest.mark.parametrize(
    "path,status,error",
    [
        ("/users/@me", 401, "TOKEN_REFUSED"),
        ("/members/", 404, "BOT_NOT_IN_SERVER"),
        ("/members/", 403, "BOT_NOT_IN_SERVER"),
        ("/channels", 403, "BOT_NOT_IN_SERVER"),
        ("/users/@me", 500, None),
        ("/roles", 429, None),
    ],
)
def test_a_refusal_is_a_problem_and_an_outage_is_not(path, status, error):
    def respond(request):
        if path in request.url.path:
            return httpx.Response(status, json={"message": "provider text"})
        if request.url.path.endswith("/@me"):
            return httpx.Response(200, json={"id": APP})
        if "/members/" in request.url.path:
            return httpx.Response(200, json={"roles": []})
        return httpx.Response(200, json=[{"id": GUILD, "permissions": "8"}])

    settings = DiscordSettings.model_validate(configuration())
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        rest = DiscordREST("test-only-token", http)
        if error is None:
            with pytest.raises(ValueError):
                rest.validate(settings)
        else:
            assert rest.validate(settings) == {"ready": False, "errors": [error], "bot_id": None}


def test_no_token_in_logs_when_the_check_fails(store, worker, caplog):
    saved(store)
    sender = worker()
    sender.transport.validate.side_effect = ValueError("test-only-bot-token")
    sender.tick()
    check_finished(sender)
    sender.tick()
    assert caplog.records and "test-only-bot-token" not in caplog.text


def test_a_saved_token_that_cannot_be_read_holds_up_no_email_fallback(store, worker):
    """After the encryption keys changed. The trader has to enter the token again."""
    configured(store)
    critical(store)
    failing = worker()
    failing.transport.send.return_value = {"outcome": "DEAD", "code": "HTTP_403"}
    failing.tick()
    failing.close()
    saved(store, 1)
    with store.sessions.begin() as db:
        db.get(NiftyDiscordSettings, USER).token_encrypted = "not readable"
    sender = worker(transport=None)
    assert sender.tick()["status"] == "DELIVERED"
    assert sender.email.call_count == 1 and sender.check is None
    result = store.discord_configuration(USER)
    assert result["check"] == "PROBLEMS"
    assert result["verification"]["errors"] == ["TOKEN_UNREADABLE"]


def test_which_users_need_a_worker(store):
    assert store.notification_worker_targets(NOW) == {}
    saved(store, enabled=False)
    assert store.notification_worker_targets(NOW) == {}
    saved(store, 1)
    assert store.notification_worker_targets(NOW) == {USER: False}
    store.heartbeat_notification_worker(USER, "manual", NOW)
    assert store.notification_worker_targets(NOW) == {USER: True}
    assert store.notification_worker_targets(NOW + timedelta(seconds=31)) == {USER: False}
    store.heartbeat_notification_worker(USER, "manual", NOW, "STOPPED")
    assert store.notification_worker_targets(NOW) == {USER: False}


# --- the critical email fallback while Discord is off ---------------------------

ACCEPTED = {"outcome": "DELIVERED", "code": "SMTP_ACCEPTED"}
NO_MAIL_SETUP = {"outcome": "RETRY", "code": "SMTP_NOT_CONFIGURED", "retry_after": 60}
UNKNOWN = {"outcome": "AMBIGUOUS", "code": "SMTP_UNKNOWN"}


def discord_off(store):
    saved(store, store.discord_configuration(USER)["revision"], enabled=False)


def failed_alert(store, worker):
    """A critical alert that Discord refused: its email fallback is queued."""
    configured(store)
    critical(store)
    failing = worker()
    failing.transport.send.return_value = {"outcome": "DEAD", "code": "HTTP_403"}
    failing.tick()
    failing.close()
    assert email(store)["status"] == "PENDING"


def email(store):
    rows = [r for r in store.notifications(USER) if r["destination"] == "email_fallback"]
    assert len(rows) <= 1
    return rows[0] if rows else None


def needed(store, now):
    """Whether OpenAlgo keeps a worker for the user."""
    return USER in store.notification_worker_targets(now)


def test_a_waiting_critical_email_keeps_a_worker_until_it_is_sent(store, worker, clock):
    failed_alert(store, worker)
    discord_off(store)
    assert store.notification_worker_targets(NOW) == {USER: False}
    sender = worker()
    assert sender.tick()["status"] == "DELIVERED"
    assert sender.email.call_count == 1 and sender.transport.mock_calls == []
    assert email(store)["status"] == "DELIVERED"
    assert store.notification_worker_targets(clock()) == {}


def test_a_scheduled_email_retry_keeps_the_worker_through_the_whole_wait(store, worker, clock):
    failed_alert(store, worker)
    discord_off(store)
    sender = worker()
    sender.email.side_effect = [NO_MAIL_SETUP, NO_MAIL_SETUP, ACCEPTED]
    for _ in range(2):
        sender.tick()
        for _ in range(5):
            assert needed(store, clock())
            clock.forward(10)
            sender.tick()
        clock.forward(10)
    assert sender.email.call_count == 2 and needed(store, clock())
    sender.tick()
    assert sender.email.call_count == 3 and not needed(store, clock())
    assert sender.transport.mock_calls == []


def test_an_email_that_is_refused_to_the_end_keeps_no_worker(store, worker, clock):
    failed_alert(store, worker)
    discord_off(store)
    sender = worker()
    sender.email.return_value = NO_MAIL_SETUP
    for _ in range(40):
        sender.tick()
        clock.forward(20)
    assert sender.email.call_count == 5
    assert email(store)["status"] == "DEAD" and not needed(store, clock())


def test_discord_turned_off_while_an_email_is_being_sent(store, worker, clock):
    failed_alert(store, worker)
    sender = worker()

    def turned_off_meanwhile(_claim):
        discord_off(store)
        assert email(store)["status"] == "DISPATCHING" and needed(store, clock())
        return ACCEPTED

    sender.email.side_effect = turned_off_meanwhile
    sender.tick()
    assert email(store)["status"] == "DELIVERED" and not needed(store, clock())
    sender.tick()
    assert sender.email.call_count == 1


def test_an_abandoned_email_is_held_and_then_keeps_no_worker(store, worker, clock):
    failed_alert(store, worker)
    discord_off(store)
    old, new = worker(), worker()
    old.email.side_effect = Killed
    with pytest.raises(Killed):
        old.tick()
    for _ in range(3):
        assert needed(store, clock())
        clock.forward(20)
        new.tick()
    clock.forward(1)
    new.tick()
    assert email(store)["status"] == "AMBIGUOUS" and not needed(store, clock())
    assert not new.email.called


def test_an_abandoned_critical_discord_message_still_becomes_one_email(store, worker, clock):
    """The worker died while sending, then Discord was turned off. Nothing new: this
    recovery exists already, but it needs a worker."""
    configured(store)
    critical(store)
    old, new = worker(), worker()
    old.transport.send.side_effect = Killed
    with pytest.raises(Killed):
        old.tick()
    discord_off(store)
    for _ in range(3):
        assert needed(store, clock())
        clock.forward(20)
        new.tick()
    assert alert(store)["status"] == "AMBIGUOUS" and email(store)["status"] == "DELIVERED"
    assert new.email.call_count == 1 and new.transport.mock_calls == []
    assert not needed(store, clock())


def test_an_email_with_an_unknown_outcome_is_never_sent_again(store, worker, clock):
    failed_alert(store, worker)
    discord_off(store)
    sender = worker()
    sender.email.return_value = UNKNOWN
    for _ in range(20):
        sender.tick()
        clock.forward(20)
    sender.close()
    worker().tick()
    assert sender.email.call_count == 1 and email(store)["status"] == "AMBIGUOUS"
    assert not needed(store, clock())


def test_messages_that_only_discord_could_send_keep_no_worker(store, worker):
    configured(store)
    queue(store, at=NOW)
    queue(store, at=NOW, event_id=901, severity="CRITICAL", destination="critical-alerts")
    queue(store, at=NOW, event_id=902)
    with store.sessions.begin() as db:
        db.query(NiftyNotificationDelivery).filter_by(event_id=902).update(
            {"status": "DISPATCHING", "claimed_until": NOW + timedelta(seconds=60)}
        )
    discord_off(store)
    assert store.notification_worker_targets(NOW) == {}


def test_another_users_waiting_email_keeps_no_worker_here(store, worker):
    failed_alert(store, worker)
    discord_off(store)
    with store.sessions.begin() as db:
        db.query(NiftyNotificationDelivery).update({"user_id": "someone-else"})
    assert store.notification_worker_targets(NOW) == {}


def test_discord_is_asked_nothing_while_it_is_off(store, worker, clock):
    """Queued messages, a critical alert, a report request and the permission check."""
    failed_alert(store, worker)
    settings = DiscordSettings.model_validate(configuration())
    command_response(store, USER, settings, report_interaction(), NOW)
    queue(store, at=NOW, event_id=901)
    queue(store, at=NOW, event_id=902, severity="CRITICAL", destination="critical-alerts")
    discord_off(store)
    sender = worker()
    for _ in range(50):
        sender.tick()
        clock.forward(20)
    assert sender.transport.mock_calls == [] and sender.email.call_count == 1
    with store.sessions() as db:
        request = db.query(NiftyDiscordReportRequest).one()
        assert request.status == "EXPIRED" and request.token_encrypted is None


def test_discord_turned_off_right_before_the_check_asks_nothing(store, worker):
    """The save lands between the worker's reads of the settings."""
    saved(store)
    sender = worker()
    read = sender.store.discord_configuration

    def turned_off_after(*args, **kwargs):
        found = read(*args, **kwargs)
        sender.store.discord_configuration = read
        discord_off(store)
        return found

    sender.store.discord_configuration = turned_off_after
    sender._check_permissions(NOW)
    if sender.check:
        check_finished(sender)
        # The check began with the settings as they were: on.
        (asked,) = sender.transport.validate.call_args.args
        assert asked.enabled
    sender._check_permissions(NOW)
    assert store.discord_configuration(USER)["check"] is None


def test_two_workers_send_one_waiting_email_once(store, worker, clock):
    """The second one takes the lease over right at the first one's claim."""
    failed_alert(store, worker)
    discord_off(store)
    first, second = worker(), worker()
    claim = first.store.claim_notification

    def taken_over(*args, **kwargs):
        assert second.tick()["status"] == "STANDBY"
        clock.forward(31)
        assert second.tick()["status"] == "DELIVERED"
        return claim(*args, **kwargs)

    first.store.claim_notification = taken_over
    first.tick()
    first.store.claim_notification = claim
    first.tick()
    assert (first.email.call_count, second.email.call_count) == (0, 1)


def test_saved_settings_that_are_no_longer_valid_hold_up_no_email(store, worker):
    failed_alert(store, worker)
    queue(store, at=NOW, event_id=901)
    with store.sessions.begin() as db:
        row = db.get(NiftyDiscordSettings, USER)
        row.configuration = {**row.configuration, "authorized_users": []}
    sender = worker()
    sender.tick()
    sender.tick()
    assert sender.email.call_count == 1 and sender.transport.mock_calls == []


# --- a check result of a worker that lost its lease ------------------------------

#: What a check can find; ``None`` is no answer from Discord.
RESULTS = {"verified": READY, "problem": MISSING, "no answer": None}


def verification(store):
    with store.sessions() as db:
        row = db.get(NiftyDiscordSettings, USER)
        return row.revision, row.verified_revision, row.verification


def answers(sender, result):
    if result is None:
        sender.transport.validate.side_effect = httpx.ConnectTimeout("no answer")
    else:
        sender.transport.validate.return_value = result


def at_the_record(sender, change):
    """Run ``change`` once, right before the worker stores what its check found."""
    record = sender.store.record_discord_check

    def raced(*args, **kwargs):
        sender.store.record_discord_check = record
        change()
        return record(*args, **kwargs)

    sender.store.record_discord_check = raced


@pytest.mark.parametrize("result", RESULTS)
def test_a_result_is_stored_only_by_the_current_owner(store, result):
    saved(store)
    store.record_discord_check(USER, 1, None, NOW, owner=None)
    before = verification(store)
    store.heartbeat_notification_worker(USER, "first", NOW)

    def record(owner, now):
        return store.record_discord_check(USER, 1, RESULTS[result], now, owner=owner)

    later = NOW + timedelta(seconds=30)
    assert not record("second", NOW)
    assert not record("first", later)
    store.heartbeat_notification_worker(USER, "first", NOW, "STOPPED")
    assert not record("first", NOW)
    store.heartbeat_notification_worker(USER, "second", later)
    assert not record("first", later)
    assert verification(store) == before
    assert record("second", later)
    assert verification(store) != before


@pytest.mark.parametrize("result", RESULTS)
def test_a_result_is_dropped_when_another_worker_takes_over_at_the_write(
    store, worker, clock, result
):
    saved(store)
    old, new = worker(), worker()
    answers(old, RESULTS[result])
    old.tick()
    check_finished(old)
    before = verification(store)

    def taken_over():
        clock.forward(31)
        new.store.heartbeat_notification_worker(USER, new.owner, clock())

    at_the_record(old, taken_over)
    old.tick()
    assert verification(store) == before
    new.tick()
    check_finished(new)
    new.tick()
    assert store.discord_configuration(USER)["verified"]


def test_an_unreadable_token_is_not_recorded_by_a_replaced_worker(store, worker, clock):
    saved(store)
    with store.sessions.begin() as db:
        db.get(NiftyDiscordSettings, USER).token_encrypted = "not readable"
    old, new = worker(transport=None), worker(transport=None)
    before = verification(store)

    def taken_over():
        clock.forward(31)
        new.store.heartbeat_notification_worker(USER, new.owner, clock())

    at_the_record(old, taken_over)
    old.tick()
    assert verification(store) == before
    new.tick()
    assert verification(store)[2]["errors"] == ["TOKEN_UNREADABLE"]


@pytest.mark.parametrize("finished", [True, False])
@pytest.mark.parametrize("result", RESULTS)
def test_a_lease_that_ran_out_during_the_check_drops_its_result(
    store, worker, clock, result, finished
):
    """The computer slept, say. Nobody else took the lease, so the worker gets it back."""
    saved(store)
    sender, release = worker(), threading.Event()
    answers(sender, RESULTS[result])
    if not finished:
        sender.transport.validate.side_effect = lambda _settings: release.wait(30) and MISSING
    sender.tick()
    first, before = sender.check, verification(store)
    if finished:
        check_finished(sender)
    clock.forward(31)
    sender.transport.validate.side_effect, sender.transport.validate.return_value = None, READY
    sender.tick()
    release.set()
    first.thread.join(10)
    assert verification(store) == before and sender.check not in (None, first)
    check_finished(sender)
    sender.tick()
    assert store.discord_configuration(USER)["verified"]


def test_a_worker_that_was_replaced_and_returns_forgets_its_old_result(store, worker, clock):
    """It never ran a cycle while the other one held the lease."""
    saved(store)
    old, new = worker(), worker()
    answers(old, None)
    answers(new, None)
    old.tick()
    check_finished(old)
    clock.forward(31)
    new.tick()
    check_finished(new)
    new.tick()
    new.close()
    between = verification(store)
    assert between[2]["attempts"] == 1
    old.tick()
    assert verification(store) == between


def test_new_settings_and_a_takeover_at_the_same_write(store, worker, clock):
    saved(store)
    old, new = worker(), worker()
    old.tick()
    check_finished(old)

    def both():
        saved(store, 1)
        clock.forward(31)
        new.store.heartbeat_notification_worker(USER, new.owner, clock())

    at_the_record(old, both)
    old.tick()
    assert verification(store) == (2, None, None)
    new.transport.validate.return_value = MISSING
    new.tick()
    check_finished(new)
    new.tick()
    assert store.discord_configuration(USER)["check"] == "PROBLEMS"


def test_the_lease_cannot_change_between_its_check_and_the_write(store, worker):
    saved(store)
    sender, refused = worker(), []
    sender.tick()
    check_finished(sender)
    holds = sender.store._holds_lease

    def another_writer_first(*args, **kwargs):
        found = holds(*args, **kwargs)
        with sqlite_lock_deadline(0.2), pytest.raises(OperationalError):
            NiftyStore(store.engine).heartbeat_notification_worker(USER, sender.owner, NOW)
        refused.append(True)
        return found

    sender.store._holds_lease = another_writer_first
    sender._check_permissions(NOW)
    sender.store._holds_lease = holds
    assert refused == [True] and store.discord_configuration(USER)["verified"]


@pytest.mark.parametrize("automatic", RESULTS)
@pytest.mark.parametrize("by_hand", [READY, MISSING])
def test_a_check_by_hand_works_without_a_lease_and_stays(store, worker, automatic, by_hand):
    saved(store)
    sender = worker()
    answers(sender, RESULTS[automatic])
    sender.tick()
    check_finished(sender)
    at_the_record(sender, lambda: store.verify_discord_configuration(USER, 1, by_hand, NOW))
    sender.tick()
    sender.tick()
    assert store.discord_configuration(USER)["verified"] is by_hand["ready"]
    assert sender.transport.validate.call_count == 1
    with pytest.raises(StateConflict):
        store.verify_discord_configuration(USER, 2, READY, NOW)


def test_a_single_cycle_keeps_the_lease_while_it_waits_for_a_slow_check(store, worker, clock):
    saved(store)
    sender, release = worker(), threading.Event()
    sender.transport.validate.side_effect = lambda _settings: release.wait(30) and READY
    sender.tick()
    join = sender.check.thread.join

    def wait(_seconds):
        clock.forward(10)
        if clock() >= NOW + timedelta(seconds=45):
            release.set()
            join(10)

    sender.check.thread.join = wait
    sender.finish_check()
    assert store.discord_configuration(USER)["verified"]
    assert sender.transport.validate.call_count == 1
