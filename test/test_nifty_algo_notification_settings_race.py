"""Discord settings saved between the worker's read of them and its claim.

The save lands exactly there: the patched claim saves first and then runs. What
counts is what reached Discord: the token, the channel and the delivery.
"""

from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select, update

from database.nifty_algo_db import (
    NiftyDiscordReportRequest,
    NiftyDiscordSettings,
    NiftyNotificationDelivery,
    StateConflict,
)
from services.nifty_algo import notification_worker
from services.nifty_algo.discord_bot import DiscordSettings, command_response
from test.test_nifty_algo_discord import configuration, configured, critical
from test.test_nifty_algo_discord_old_events import HOUR, queue
from test.test_nifty_algo_notification_completion import report_interaction
from test.test_nifty_algo_notification_lease import (
    DELIVERED,
    MISSING,
    READY,
    check_finished,
)
from test.test_nifty_algo_notification_lease import clock as clock
from test.test_nifty_algo_notification_lease import worker as worker
from test.test_nifty_algo_paper_executor import NOW, USER
from test.test_nifty_algo_safety_center import store as store

OLD_TOKEN, NEW_TOKEN = "test-only-bot-token", "test-only-replacement"
OLD_CHANNELS = configuration()["channels"]
NEW_CHANNELS = {name: str(int(value) + 1000) for name, value in OLD_CHANNELS.items()}
UNCERTAIN = {"outcome": "AMBIGUOUS", "code": "TRANSPORT_OUTCOME_UNKNOWN"}
REFUSED = {"outcome": "RETRY", "code": "RATE_LIMIT", "retry_after": 1}


@pytest.fixture
def discord(monkeypatch):
    """Discord as seen from the network: every request with the token it carried."""
    seen = SimpleNamespace(sent=[], edits=[], result=DELIVERED, during=lambda: None)

    class Transport:
        def __init__(self, token):
            self.token = token

        def validate(self, _settings):
            return READY

        def send(self, channel, payload, attachment=None):
            seen.sent.append((self.token, channel, int(payload["nonce"])))
            during, seen.during = seen.during, lambda: None
            during()
            return seen.result

        def edit_private_report(self, _application, _token, payload, attachment=None):
            seen.edits.append((self.token, payload["embeds"][0]["title"]))
            during, seen.during = seen.during, lambda: None
            during()
            return seen.result

    monkeypatch.setattr(notification_worker, "DiscordREST", Transport)
    return seen


@pytest.fixture
def sender(store, worker, discord):
    configured(store)
    return worker(transport=None)


def save(store, token=None, **updates):
    revision = store.discord_configuration(USER)["revision"]
    store.save_discord_configuration(USER, revision, configuration(**updates), token, NOW)


def at_the_claim(sender, change, method="claim_notification"):
    """Run ``change`` once, after the worker read the settings and before it claims."""
    claim = getattr(sender.store, method)

    def raced(*args, **kwargs):
        setattr(sender.store, method, claim)
        change()
        return claim(*args, **kwargs)

    setattr(sender.store, method, raced)


def row(store, delivery_id):
    with store.sessions() as db:
        found = db.get(NiftyNotificationDelivery, delivery_id)
        return found.status, found.attempts, found.claim_token


def verified_cycles(sender, count=3):
    """Cycles in which the new revision is checked and then used."""
    for _ in range(count):
        sender.tick()
        if sender.check:
            check_finished(sender)


CHANGES = {
    "channel": {"channels": NEW_CHANNELS},
    "token": {"token": NEW_TOKEN},
    "not yet verified": {},
    "discord off": {"enabled": False},
    "category off": {"preferences": {"STATUS": False}},
}


@pytest.mark.parametrize("change", CHANGES)
def test_settings_saved_before_the_claim_stop_the_claim(store, sender, discord, change):
    message = queue(store, at=NOW)
    at_the_claim(sender, lambda: save(store, **CHANGES[change]))
    sender.tick()
    assert discord.sent == []
    ending = "CANCELLED" if change == "category off" else "PENDING"
    assert row(store, message) == (ending, 0, None)


@pytest.mark.parametrize("change", ["channel", "token", "not yet verified"])
def test_the_next_cycles_send_once_with_the_new_settings(store, sender, discord, change):
    message = queue(store, at=NOW)
    at_the_claim(sender, lambda: save(store, **CHANGES[change]))
    sender.tick()
    sender.tick()
    assert discord.sent == [] and row(store, message) == ("PENDING", 0, None)
    check_finished(sender)
    verified_cycles(sender)
    token = NEW_TOKEN if change == "token" else OLD_TOKEN
    channels = NEW_CHANNELS if change == "channel" else OLD_CHANNELS
    assert discord.sent == [(token, channels["bot-status"], message)]
    assert row(store, message)[:2] == ("DELIVERED", 1)


def test_new_settings_already_verified_by_hand_still_stop_the_old_ones(store, sender, discord):
    """Discord is on and verified at the claim: only the revision tells them apart."""
    message = queue(store, at=NOW)

    def save_and_verify():
        save(store, token=NEW_TOKEN, channels=NEW_CHANNELS)
        store.verify_discord_configuration(USER, 2, READY, NOW)

    at_the_claim(sender, save_and_verify)
    sender.tick()
    assert discord.sent == [] and row(store, message) == ("PENDING", 0, None)
    sender.tick()
    assert discord.sent == [(NEW_TOKEN, NEW_CHANNELS["bot-status"], message)]


def test_nothing_is_sent_later_while_discord_stays_off(store, sender, discord):
    message = queue(store, at=NOW)
    at_the_claim(sender, lambda: save(store, enabled=False))
    verified_cycles(sender)
    assert discord.sent == [] and row(store, message) == ("PENDING", 0, None)


def test_a_verification_withdrawn_before_the_claim_stops_it(store, sender, discord):
    """The same revision: only the row read at the claim knows the new answer."""
    message = queue(store, at=NOW)
    at_the_claim(sender, lambda: store.verify_discord_configuration(USER, 1, MISSING, NOW))
    sender.tick()
    assert discord.sent == [] and row(store, message) == ("PENDING", 0, None)


def test_settings_that_no_longer_exist_stop_the_claim(store, sender, discord):
    message = queue(store, at=NOW)

    def remove():
        with store.sessions.begin() as db:
            db.execute(delete(NiftyDiscordSettings))

    at_the_claim(sender, remove)
    sender.tick()
    assert discord.sent == [] and row(store, message) == ("PENDING", 0, None)


# --- critical alerts -----------------------------------------------------------


def test_a_critical_alert_waits_for_the_new_settings_and_is_sent_once(store, sender, discord):
    critical(store)
    everything_off = dict.fromkeys(
        ("WARNING", "TRADE", "RISK", "STATUS", "REPORT", "RESEARCH"), False
    )
    at_the_claim(sender, lambda: save(store, channels=NEW_CHANNELS, preferences=everything_off))
    sender.tick()
    (alert,) = store.notifications(USER)
    assert discord.sent == [] and row(store, alert["id"]) == ("PENDING", 0, None)
    verified_cycles(sender)
    assert discord.sent == [(OLD_TOKEN, NEW_CHANNELS["critical-alerts"], alert["id"])]


def test_the_email_fallback_goes_out_on_the_next_cycle(store, sender, discord):
    """It does not wait for the new revision to be verified."""
    critical(store)
    discord.result = {"outcome": "DEAD", "code": "HTTP_403"}
    sender.tick()
    with store.sessions() as db:
        fallback = db.scalar(
            select(NiftyNotificationDelivery.id).where(
                NiftyNotificationDelivery.destination == "email_fallback"
            )
        )
    at_the_claim(sender, lambda: save(store, token=NEW_TOKEN))
    sender.tick()
    assert not sender.email.called and row(store, fallback) == ("PENDING", 0, None)
    assert not store.discord_configuration(USER)["verified"]
    sender.tick()
    assert sender.email.call_count == 1 and row(store, fallback)[:2] == ("DELIVERED", 1)
    verified_cycles(sender)
    assert sender.email.call_count == 1 and len(discord.sent) == 1


# --- private report requests ---------------------------------------------------


def request_report(store):
    settings = DiscordSettings.model_validate(configuration())
    command_response(store, USER, settings, report_interaction(), NOW)


def report_request(store):
    with store.sessions() as db:
        found = db.get(NiftyDiscordReportRequest, (USER, report_interaction()["id"]))
        return found.status, found.attempts, found.claim_token


@pytest.mark.parametrize(
    "updates", [{}, {"authorized_users": ["100000000000000009"]}, {"enabled": False}]
)
def test_a_report_request_is_answered_by_the_new_settings(
    store, sender, discord, monkeypatch, updates
):
    request_report(store)
    texts = []
    card = notification_worker.card
    monkeypatch.setattr(
        notification_worker, "card", lambda *a, **k: texts.append(a[1][0]) or card(*a, **k)
    )
    at_the_claim(
        sender, lambda: save(store, token=NEW_TOKEN, **updates), method="claim_discord_report"
    )
    sender.tick()
    assert discord.edits == [] and report_request(store) == ("PENDING", 0, None)
    verified_cycles(sender)
    assert discord.edits == [(NEW_TOKEN, "Report not available")]
    assert report_request(store)[:2] == ("DELIVERED", 1)
    assert ("no longer allowed" in texts[0]) is bool(updates)


def test_a_report_answer_already_started_is_not_sent_again(store, sender, discord):
    request_report(store)
    discord.during, discord.result = lambda: save(store, token=NEW_TOKEN), UNCERTAIN
    verified_cycles(sender, 4)
    assert len(discord.edits) == 1 and report_request(store)[0] == "AMBIGUOUS"


def test_report_requests_still_end_during_a_mismatch(store, sender, discord, clock):
    request_report(store)
    store.claim_discord_report(USER, NOW)
    clock.forward(31)
    at_the_claim(sender, lambda: save(store), method="claim_discord_report")
    sender.tick()
    assert discord.edits == [] and report_request(store)[0] == "AMBIGUOUS"


# --- a request that already started --------------------------------------------


@pytest.mark.parametrize("result", [DELIVERED, UNCERTAIN])
def test_a_request_already_started_finishes_once(store, sender, discord, result):
    message = queue(store, at=NOW)
    discord.result = result
    discord.during = lambda: save(store, token=NEW_TOKEN, channels=NEW_CHANNELS)
    verified_cycles(sender, 5)
    assert discord.sent == [(OLD_TOKEN, OLD_CHANNELS["bot-status"], message)]
    assert row(store, message)[:2] == (result["outcome"], 1)


def test_a_refused_request_is_not_tried_again_for_a_category_turned_off(
    store, sender, discord, clock
):
    message = queue(store, at=NOW)
    discord.result = REFUSED
    discord.during = lambda: save(store, preferences={"STATUS": False})
    sender.tick()
    assert row(store, message)[0] == "RETRY"
    clock.forward(5)
    verified_cycles(sender)
    assert len(discord.sent) == 1 and row(store, message)[:2] == ("CANCELLED", 1)


# --- recovery ------------------------------------------------------------------


def test_recovery_and_expiry_still_run_during_a_mismatch(store, sender, discord, clock):
    abandoned = queue(store, at=NOW)
    assert store.claim_notification(USER, now=NOW)["id"] == abandoned
    clock.forward(61)
    old = queue(store, at=NOW - 2 * HOUR, event_id=901)
    waiting = queue(store, at=NOW, event_id=902)
    at_the_claim(sender, lambda: save(store))
    sender.tick()
    assert row(store, abandoned)[:2] == ("AMBIGUOUS", 1)
    assert row(store, old) == ("EXPIRED", 0, None)
    assert row(store, waiting) == ("PENDING", 0, None) and discord.sent == []


# --- a category turned off -----------------------------------------------------


def test_turning_a_category_off_ends_its_queued_messages_for_good(store, sender, discord):
    message = queue(store, at=NOW)
    kept = [
        queue(store, at=NOW, event_id=901, severity="TRADE"),
        queue(store, at=NOW, event_id=902, severity="CRITICAL"),
    ]
    save(store, preferences={"STATUS": False})
    assert row(store, message) == ("CANCELLED", 0, None)
    assert [row(store, other)[0] for other in kept] == ["PENDING", "PENDING"]
    save(store)
    verified_cycles(sender, 5)
    assert sorted(nonce for _, _, nonce in discord.sent) == kept
    assert store.notification_failures(USER)["items"] == []
    with pytest.raises(StateConflict):
        store.replay_dead_notification(USER, message, 0, NOW)


def test_messages_left_by_an_older_version_are_cancelled_too(store, sender, discord):
    """Its save left them queued. The worker ends them, whoever else may claim."""
    message = queue(store, at=NOW)
    with store.sessions.begin() as db:
        db.execute(
            update(NiftyDiscordSettings).values(
                configuration=configuration(preferences={"STATUS": False})
            )
        )
    sender.tick()
    assert discord.sent == [] and row(store, message) == ("CANCELLED", 0, None)


def test_a_worker_that_names_no_revision_claims_nothing(store, worker):
    configured(store)
    queue(store, at=NOW)
    owner = worker().owner
    store.heartbeat_notification_worker(USER, owner, NOW)
    assert store.claim_notification(USER, now=NOW, owner=owner) is None
    assert store.claim_notification(USER, now=NOW) is not None
