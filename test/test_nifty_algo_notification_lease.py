"""Which worker may send, what a takeover may send, and the worker's own permission check."""

import threading
from datetime import timedelta
from unittest.mock import Mock

import httpx
import pytest

from database import sqlite_lock_deadline
from database.nifty_algo_db import NiftyDiscordSettings, NiftyStore, StateConflict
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
