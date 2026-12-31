"""Auto mode: the runner starts entries each trading day and stops them after it.

The clock is controlled throughout. The assessment is a fixture, so a test
decides when the runner is ready. The start and the stop use the real store.
"""

import threading
from datetime import timedelta
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from flask import Flask, jsonify, session
from flask_wtf.csrf import CSRFProtect, generate_csrf

from blueprints.nifty_algo import nifty_algo_bp
from database.engine_factory import create_db_engine
from database.nifty_algo_db import (
    NiftyAccount,
    NiftyMode,
    NiftyOrder,
    NiftyPosition,
    NiftyState,
    NiftyStore,
    StateConflict,
)
from services.nifty_algo import runner as runner_module
from services.nifty_algo.auto_mode import auto_mode_status
from services.nifty_algo.config import StrategyConfig
from services.nifty_algo.paper_executor import NiftyPaperExecutor
from services.nifty_algo.runner import NiftyRunner, restore_runners
from test.nifty_calendar_helpers import seed_approved_nfo_calendar, seed_market_timing
from test.test_nifty_algo_v340_pcr import Clock, ist

USER = "trader"
THURSDAY, FRIDAY, SATURDAY = 19, 20, 21


@pytest.fixture
def store(tmp_path):
    engine = create_db_engine(f"sqlite:///{tmp_path / 'auto.db'}")
    value = NiftyStore(engine)
    value.initialize()
    seed_market_timing()
    value.ensure_user(USER)
    yield value
    engine.dispose()


def approve(store, *holidays):
    seed_approved_nfo_calendar(
        store, USER, 2026, [{"date": day, "name": "Fixture holiday"} for day in holidays]
    )


class Rig:
    """One runner on one clock. ``ready`` is what its next assessment finds."""

    def __init__(self, store, at=None):
        self.store, self.clock = store, Clock(at or ist(9, 0))
        self.ready, self.assessed = True, 0
        self.runner = self.new_runner()

    def new_runner(self):
        return NiftyRunner(
            self.store,
            USER,
            assessment=self.assess,
            executor=NiftyPaperExecutor(self.store, USER, market_data=object()),
            clock=self.clock,
            publish=Mock(),
        )

    def assess(self, config, now):
        self.assessed += 1
        checks = [{"rule": "R-WARMUP", "state": "PASS", "detail": "fixture"}]
        if not self.ready:
            checks.append({"rule": "R-PCR", "state": "UNAVAILABLE", "detail": "fixture"})
        return {
            "decision_id": f"fixture-{self.assessed}-{now.timestamp()}",
            "eligible": False,
            "bias": "NO_TRADE",
            "checks": checks,
            "reasons": [f"{c['rule']}: fixture" for c in checks if c["state"] != "PASS"],
            "pcr_readiness": {} if self.ready else {"reason": "PCR_FIRST_READING_PENDING"},
            "snapshot": {},
        }

    def tick(self, hour, minute, second=2, *, day=THURSDAY, runner=None):
        """One pass of both scheduled jobs at this time."""
        self.clock.at = ist(hour, minute, second, day=day)
        runner = runner or self.runner
        runner.protect()
        runner.evaluate()
        return self.state()

    def state(self):
        return self.store.read(USER)["state"]

    def user(self, action=None, configuration=None):
        return self.store.change(
            USER,
            self.store.read(USER)["revision"],
            action=action,
            configuration=configuration,
            now=self.clock.at,
        )

    def switch(self, enabled):
        return self.store.set_auto_mode(
            USER, self.store.auto_mode(USER)["revision"], enabled, now=self.clock.at
        )

    def status(self):
        return auto_mode_status(
            self.store, USER, self.store.runner_status(USER, self.clock.at), self.clock.at
        )

    def events(self, kind):
        return [row["payload"] for row in self.store.events(USER, kind=kind)]


@pytest.fixture
def rig(store):
    approve(store)
    value = Rig(store)
    value.switch(True)
    return value


def hold(store):
    """An open position, written as the ledger holds one."""
    with store.sessions.begin() as db:
        db.add(
            NiftyPosition(
                user_id=USER,
                token="held",
                symbol="HELD",
                instrument={"kind": "CE"},
                quantity=65,
                entry_price=100,
                entry_order_id="entry",
                highest=100,
                opened_at=ist(11, 0),
            )
        )


def order(store, side="BUY", status="PENDING"):
    with store.sessions.begin() as db:
        db.add(
            NiftyOrder(
                user_id=USER,
                order_id="pending",
                intent_id="pending",
                side=side,
                symbol="HELD",
                token="held",
                quantity=65,
                status=status,
                payload={},
                eligible_at=ist(14, 44),
                # Already past its time: an order counts until it is resolved.
                expires_at=ist(14, 45),
                created_at=ist(14, 44),
            )
        )


def clear(store, model):
    with store.sessions.begin() as db:
        db.query(model).delete()


def still(rig):
    """Holds exposure as written: the ledger jobs would act on these bare rows."""
    rig.runner.executor = Mock()
    rig.runner.executor.process.return_value = []


# Off ------------------------------------------------------------------------


def test_it_is_off_for_everyone_and_reading_it_writes_nothing(store):
    approve(store)
    rig = Rig(store)
    assert store.auto_mode(USER)["enabled"] is False
    assert rig.status() == {"code": "OFF", "reason": None, "at": None}
    rig.tick(9, 15)
    rig.tick(10, 0)
    assert rig.state() == "PAUSED"
    assert rig.events("start") == [] and rig.events("auto_mode") == []


def test_off_leaves_a_strategy_the_trader_started_running_after_the_day(store):
    approve(store)
    rig = Rig(store)
    rig.tick(10, 0)
    rig.user("start")
    assert rig.tick(14, 45) == "RUNNING"
    assert rig.events("stop") == []


# When it starts --------------------------------------------------------------


def test_it_starts_at_the_first_ready_assessment_from_0915(rig):
    assert rig.tick(9, 10) == "PAUSED"
    assert rig.status() == {"code": "WAITING_OPEN", "reason": None, "at": None}
    assert rig.tick(9, 15) == "RUNNING"
    assert [event["source"] for event in rig.events("start")] == ["auto"]
    assert rig.status() == {"code": "STARTED", "reason": None, "at": ist(9, 15, 2).isoformat()}


def test_it_waits_for_a_ready_assessment_and_says_what_for(rig):
    rig.ready = False
    assert rig.tick(9, 15) == "PAUSED"
    waiting = {"code": "WAITING_CHECKS", "reason": "PCR_FIRST_READING_PENDING", "at": None}
    assert rig.status() == waiting
    # The reason lasts until the next assessment, not for the 30 seconds one stays fresh.
    rig.tick(9, 17)
    assert rig.status() == waiting
    rig.ready = True
    assert rig.tick(9, 35) == "RUNNING"
    assert rig.events("auto_start_refused") == []


def test_a_late_app_start_starts_at_its_first_ready_assessment(store):
    approve(store)
    rig = Rig(store, ist(12, 32))
    rig.switch(True)
    # Between two candles there is no assessment, so nothing starts yet.
    assert rig.tick(12, 32) == "PAUSED"
    assert rig.status()["code"] == "WAITING_CHECKS"
    assert rig.tick(12, 35) == "RUNNING"


def test_the_last_entry_time_ends_the_starting_period(rig):
    assert rig.tick(14, 45) == "PAUSED"
    assert rig.status() == {"code": "NOT_TODAY", "reason": "ENTRY_CUTOFF", "at": None}
    assert rig.events("start") == [] and rig.events("stop") == []


def test_a_saved_earlier_last_entry_time_is_respected(rig):
    rig.user(configuration=StrategyConfig(entry_before="12:00"))
    assert rig.tick(12, 0) == "PAUSED"
    assert rig.tick(11, 55, day=FRIDAY) == "RUNNING"
    assert rig.tick(12, 0, day=FRIDAY) == "STOPPED"


@pytest.mark.parametrize(
    ("holidays", "day", "reason"),
    [((), SATURDAY, "WEEKEND"), (("2026-11-19",), THURSDAY, "HOLIDAY")],
)
def test_a_day_without_a_session_starts_nothing(store, holidays, day, reason):
    approve(store, *holidays)
    rig = Rig(store)
    rig.switch(True)
    for hour in (10, 15):
        assert rig.tick(hour, 0, day=day) == "PAUSED"
        assert rig.status() == {"code": "NOT_TODAY", "reason": reason, "at": None}
    assert rig.events("start") == [] and rig.events("stop") == []


def test_an_unapproved_calendar_starts_nothing_until_it_is_approved(store):
    rig = Rig(store)
    rig.switch(True)
    assert rig.tick(10, 0) == "PAUSED"
    assert rig.status() == {"code": "NOT_TODAY", "reason": "CALENDAR_UNAPPROVED", "at": None}
    approve(store)
    assert rig.tick(10, 5) == "RUNNING"


# What refuses a start ---------------------------------------------------------


def test_the_kill_switch_holds_every_day_and_is_never_cleared(rig):
    rig.user("kill-switch")
    for day in (THURSDAY, FRIDAY):
        assert rig.tick(10, 0, day=day) == "KILLED"
        assert rig.status() == {"code": "NOT_TODAY", "reason": "KILL_SWITCH", "at": None}
    assert rig.store.read(USER)["killed"] is True
    assert rig.events("start") == []


def test_the_daily_loss_lock_holds_for_its_day_only(rig):
    rig.tick(9, 0)
    with rig.store.sessions.begin() as db:
        db.get(NiftyState, USER).daily_locked = 1
    assert rig.tick(10, 0) == "PAUSED"
    assert rig.status() == {"code": "NOT_TODAY", "reason": "DAILY_LOCKOUT", "at": None}
    assert rig.tick(10, 0, day=FRIDAY) == "RUNNING"


def raise_incident(rig, key="lost-feed"):
    return rig.store.raise_safety_incident(
        USER, key, mode="PAPER", code="STALE_DATA", severity="CRITICAL", now=rig.clock.at
    )


def resolve(rig, incident):
    seen = rig.store.acknowledge_safety_incident(
        USER, incident["id"], incident["revision"], actor=USER, now=rig.clock.at
    )
    rig.store.resolve_safety_incident(
        USER,
        incident["id"],
        seen["revision"],
        rig.store.read(USER)["revision"],
        actor=USER,
        now=rig.clock.at,
    )


def test_an_incident_from_before_the_open_waits_and_is_recorded_once(rig):
    rig.clock.at = ist(9, 5)
    incident = raise_incident(rig)
    for minute in (15, 20, 25):
        assert rig.tick(9, minute) == "PAUSED"
        assert rig.status() == {"code": "WAITING_CHECKS", "reason": "SAFETY_INTERLOCK", "at": None}
    refused = rig.events("auto_start_refused")
    assert refused == [{"reasons": ["SAFETY_INTERLOCK"], "source": "auto"}]
    resolve(rig, incident)
    assert rig.tick(9, 30) == "RUNNING"


def test_a_refusal_is_recorded_again_when_its_reason_changes(rig):
    rig.clock.at = ist(9, 5)
    incident = raise_incident(rig)
    rig.tick(9, 15)
    resolve(rig, incident)
    with rig.store.sessions.begin() as db:
        db.get(NiftyAccount, USER).available = 1
    rig.tick(9, 20)
    assert [event["reasons"] for event in reversed(rig.events("auto_start_refused"))] == [
        ["SAFETY_INTERLOCK"],
        ["RECONCILIATION_BLOCKED"],
    ]
    assert rig.state() == "PAUSED"
    assert rig.status()["reason"] == "RECONCILIATION_BLOCKED"


def test_an_unreconciled_account_starts_nothing(rig):
    rig.tick(9, 0)
    with rig.store.sessions.begin() as db:
        db.get(NiftyAccount, USER).reconciled = 0
    assert rig.tick(9, 15) == "PAUSED"
    assert rig.status() == {
        "code": "WAITING_CHECKS",
        "reason": "RECONCILIATION_REQUIRED",
        "at": None,
    }
    assert rig.events("start") == []


def test_an_assessment_that_went_stale_before_the_start_is_refused(rig):
    def slow(payload):
        if payload["kind"] == "decision":
            rig.clock.at += timedelta(seconds=31)

    rig.runner.publish = slow
    assert rig.tick(9, 15) == "PAUSED"
    assert "READINESS_EVIDENCE_STALE" in rig.events("auto_start_refused")[0]["reasons"]
    rig.runner.publish = Mock()
    assert rig.tick(9, 20) == "RUNNING"


def test_a_failure_in_auto_mode_never_loses_the_assessment(rig, monkeypatch):
    monkeypatch.setattr(rig.store, "auto_mode", Mock(side_effect=RuntimeError("fixture")))
    rig.clock.at = ist(9, 15, 2)
    rig.runner.protect()
    assert rig.runner.evaluate()["bias"] == "NO_TRADE"
    assert rig.runner.ready and rig.state() == "PAUSED"


def test_it_does_nothing_outside_paper_mode(rig):
    rig.store.trading_mode(USER)
    with rig.store.sessions.begin() as db:
        db.get(NiftyMode, USER).mode = "LIVE"
    assert rig.tick(9, 15) == "PAUSED"
    assert rig.status() == {"code": "NOT_TODAY", "reason": "PAPER_MODE_REQUIRED", "at": None}
    with rig.store.sessions.begin() as db:
        db.get(NiftyState, USER).state = "RUNNING"
    assert rig.tick(14, 50) == "RUNNING"
    assert rig.events("stop") == []


# The trader's own controls ------------------------------------------------------


def pause(rig):
    rig.user("pause")


def stop(rig):
    rig.user("stop")


def save(rig):
    rig.user(configuration=StrategyConfig(adx_min=30))


def incident_then_resolved(rig):
    incident = raise_incident(rig)
    rig.tick(9, 45)  # Resolving one needs an assessment made after it.
    resolve(rig, incident)


BLOCKS = [
    (pause, "USER_PAUSED"),
    (stop, "USER_STOPPED"),
    (save, "SETTINGS_SAVED"),
    (incident_then_resolved, "SAFETY_INCIDENT_TODAY"),
]


@pytest.mark.parametrize(("action", "reason"), BLOCKS)
def test_an_action_after_the_open_blocks_that_day_but_not_the_next(rig, action, reason):
    assert rig.tick(9, 40) == "RUNNING"
    rig.clock.at += timedelta(seconds=1)
    action(rig)
    held = rig.state()
    assert held in ("PAUSED", "STOPPED")
    for hour in (10, 14):
        assert rig.tick(hour, 0) == held
        assert rig.status() == {"code": "NOT_TODAY", "reason": reason, "at": None}
    assert len(rig.events("start")) == 1
    assert rig.tick(9, 15, day=FRIDAY) == "RUNNING"
    assert len(rig.events("start")) == 2


@pytest.mark.parametrize(("action", "reason"), BLOCKS[:3])
def test_the_same_action_blocks_a_day_that_has_not_started_yet(rig, action, reason):
    rig.ready = False
    rig.tick(9, 15)
    action(rig)
    rig.ready = True
    assert rig.tick(9, 20) != "RUNNING"
    assert rig.status()["reason"] == reason


@pytest.mark.parametrize("action", [pause, stop, save])
def test_an_action_before_the_open_does_not_block_the_day(rig, action):
    rig.clock.at = ist(9, 14, 59)
    action(rig)
    assert rig.tick(9, 15) == "RUNNING"


def test_the_trader_may_start_again_after_pausing(rig):
    rig.tick(9, 40)
    rig.user("pause")
    rig.tick(10, 0)
    assert rig.user("start")["state"] == "RUNNING"
    assert rig.status() == {"code": "STARTED", "reason": None, "at": ist(10, 0, 2).isoformat()}
    assert [event["source"] for event in rig.events("start")] == ["user", "auto"]
    assert rig.tick(14, 45) == "STOPPED"


def test_the_traders_controls_are_recorded_as_theirs(rig):
    rig.tick(9, 0)
    for action in ("pause", "stop", "start", "kill-switch"):
        rig.user(action)
        assert rig.events(action)[0]["source"] == "user"
    rig.user(configuration=StrategyConfig(adx_min=30))
    assert rig.events("configuration")[0]["source"] == "user"


# The end of the day --------------------------------------------------------------


def test_it_stops_once_when_entries_can_no_longer_open(rig):
    rig.tick(9, 15)
    assert rig.tick(14, 44, 55) == "RUNNING"
    assert rig.tick(14, 45, 0) == "STOPPED"
    assert [event["source"] for event in rig.events("stop")] == ["auto"]
    stopped = {"code": "STOPPED", "reason": None, "at": ist(14, 45, 0).isoformat()}
    assert rig.status() == stopped
    # The trader may still start it. That day's stop is already made.
    rig.user("start")
    assert rig.tick(15, 0) == "RUNNING"
    assert len(rig.events("stop")) == 1
    assert rig.tick(9, 15, day=FRIDAY) == "RUNNING"
    assert rig.tick(14, 45, day=FRIDAY) == "STOPPED"
    assert len(rig.events("stop")) == 2


def test_its_own_stop_does_not_count_as_the_traders(rig):
    rig.tick(9, 15)
    rig.tick(14, 45)
    assert rig.status()["code"] == "STOPPED"
    assert rig.store.auto_mode_block(USER, rig.clock.at) != "USER_STOPPED"
    assert rig.tick(9, 15, day=FRIDAY) == "RUNNING"


@pytest.mark.parametrize(
    ("expose", "model"),
    [
        (hold, NiftyPosition),
        (order, NiftyOrder),
        (lambda store: order(store, "SELL"), NiftyOrder),
        (lambda store: order(store, status="PARTIAL"), NiftyOrder),
    ],
    ids=["position", "pending buy", "pending exit", "part filled"],
)
def test_the_stop_waits_for_open_exposure(rig, expose, model):
    rig.tick(9, 15)
    still(rig)
    expose(rig.store)
    for minute in (45, 50):
        assert rig.tick(14, minute) == "RUNNING"
    assert rig.status()["code"] == "STARTED"
    clear(rig.store, model)
    assert rig.tick(15, 11) == "STOPPED"
    assert len(rig.events("stop")) == 1


def test_the_stop_needs_no_market_data(rig, monkeypatch):
    rig.tick(9, 15)
    rig.runner.assessment = None
    monkeypatch.setattr(rig.runner, "_native_feed", Mock(side_effect=RuntimeError("feed down")))
    assert rig.tick(14, 46) == "STOPPED"


@pytest.mark.parametrize("action", [pause, stop])
def test_a_strategy_the_trader_halted_is_left_as_they_left_it(rig, action):
    rig.tick(9, 15)
    action(rig)
    held = rig.state()
    assert rig.tick(14, 45) == held
    assert all(event["source"] == "user" for event in rig.events("stop"))


def test_turning_it_off_leaves_the_strategy_and_position_alone(rig):
    rig.tick(9, 15)
    still(rig)
    hold(rig.store)
    before = rig.store.positions(USER)
    rig.switch(False)
    assert rig.state() == "RUNNING"
    clear(rig.store, NiftyPosition)
    assert before[0]["quantity"] == 65
    assert rig.tick(14, 50) == "RUNNING"
    assert rig.status()["code"] == "OFF"
    assert rig.events("stop") == []


# Restart and competing runners ------------------------------------------------------


def restart(rig):
    """The process ends without a word; the next one opens the same database."""
    rig.store = NiftyStore(rig.store.engine)
    rig.runner = rig.new_runner()


def test_a_restart_after_the_start_makes_no_second_one(rig):
    rig.tick(9, 15)
    restart(rig)
    assert rig.tick(9, 20) == "RUNNING"
    assert len(rig.events("start")) == 1
    assert rig.status()["code"] == "STARTED"
    assert rig.tick(14, 45) == "STOPPED"


def test_a_start_already_made_today_is_not_repeated_whatever_paused_it(rig):
    rig.tick(9, 15)
    with rig.store.sessions.begin() as db:
        db.get(NiftyState, USER).state = "PAUSED"  # As a failed reconciliation leaves it.
    restart(rig)
    assert rig.tick(9, 20) == "PAUSED"
    assert rig.status() == {"code": "NOT_TODAY", "reason": "AUTO_ALREADY_STARTED", "at": None}
    assert rig.tick(9, 15, day=FRIDAY) == "RUNNING"


def test_a_restart_after_the_stop_makes_no_second_one(rig):
    rig.tick(9, 15)
    rig.tick(14, 45)
    restart(rig)
    assert rig.tick(14, 50) == "STOPPED"
    assert len(rig.events("start")) == len(rig.events("stop")) == 1
    assert rig.status()["code"] == "STOPPED"


def test_a_restart_that_missed_the_end_of_the_day_stops_then(rig):
    rig.tick(9, 15)
    restart(rig)
    assert rig.tick(18, 0) == "STOPPED"


def test_a_second_runner_without_the_lease_does_nothing(rig):
    rig.clock.at = ist(9, 14, 50)
    rig.runner.protect()
    assert rig.tick(9, 15, runner=rig.new_runner()) == "PAUSED"
    assert rig.tick(9, 15, 7) == "RUNNING"
    assert len(rig.events("start")) == 1


def ready_to(rig, action):
    """Both runners have decided on the action and hold the same revision."""
    if action == "start":
        rig.ready = False
        rig.tick(9, 15)
        rig.runner.ready = True
        rig.runner.last_assessed_at = rig.clock.at
        rig.runner.assessed_configuration_id = rig.store.read(USER)["configuration_id"]
        rig.runner._lease(rig.clock.at)
    else:
        rig.tick(9, 15)
        rig.clock.at = ist(14, 45)
    return rig.store.read(USER)["revision"]


@pytest.mark.parametrize("action", ["start", "stop"])
def test_two_writers_at_once_make_one_change(rig, action):
    revision = ready_to(rig, action)
    done = len(rig.events(action))
    gate, results = threading.Barrier(2), []

    def write():
        own = NiftyStore(rig.store.engine)
        gate.wait(10)
        try:
            own.change(USER, revision, action=action, source="auto", now=rig.clock.at)
            results.append("changed")
        except StateConflict:
            results.append("refused")

    threads = [threading.Thread(target=write) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert sorted(results) == ["changed", "refused"]
    assert len(rig.events(action)) == done + 1


@pytest.mark.parametrize("action", ["start", "stop"])
def test_a_second_change_is_refused_even_with_the_current_revision(rig, action):
    revision = ready_to(rig, action)
    rig.store.change(USER, revision, action=action, source="auto", now=rig.clock.at)
    with rig.store.sessions.begin() as db:
        db.get(NiftyState, USER).state = "PAUSED" if action == "start" else "RUNNING"
    with pytest.raises(StateConflict):
        rig.store.change(
            USER,
            rig.store.read(USER)["revision"],
            action=action,
            source="auto",
            now=rig.clock.at,
        )


def switched_off(rig):
    rig.switch(False)


def went_live(rig):
    with rig.store.sessions.begin() as db:
        db.get(NiftyMode, USER).mode = "LIVE"


@pytest.mark.parametrize("competing", [pause, stop, save, raise_incident, switched_off, went_live])
def test_nothing_that_lands_just_before_the_write_is_overruled(rig, monkeypatch, competing):
    """The competing change commits after the runner's last check, before its write."""
    original = rig.store.change

    def change(*args, source="user", **kwargs):
        if source == "auto":
            monkeypatch.setattr(rig.store, "change", original)
            competing(rig)
            # Even a runner that read the revision afterwards must be refused.
            args = (USER, rig.store.read(USER)["revision"])
        return original(*args, source=source, **kwargs)

    rig.store.trading_mode(USER)
    monkeypatch.setattr(rig.store, "change", change)
    assert rig.tick(9, 15) != "RUNNING"
    assert rig.events("start") == []


def test_exposure_that_lands_just_before_the_stop_is_not_abandoned(rig, monkeypatch):
    rig.tick(9, 15)
    still(rig)
    original = rig.store.change

    def change(*args, **kwargs):
        hold(rig.store)
        return original(*args, **kwargs)

    monkeypatch.setattr(rig.store, "change", change)
    assert rig.tick(14, 45) == "RUNNING"


# The switch ----------------------------------------------------------------------------


def test_the_switch_needs_the_current_revision_and_records_who_changed_it(rig):
    current = rig.store.auto_mode(USER)
    assert current["enabled"] and current["revision"] == 2
    with pytest.raises(StateConflict):
        rig.store.set_auto_mode(USER, 1, False, now=rig.clock.at)
    assert rig.switch(False)["revision"] == 3
    assert [(event["enabled"], event["source"]) for event in reversed(rig.events("auto_mode"))] == [
        (True, "user"),
        (False, "user"),
    ]
    assert NiftyStore(rig.store.engine).auto_mode(USER)["enabled"] is False


def test_the_switch_keeps_the_strategy_identity(rig):
    before = rig.store.read(USER)
    rig.switch(False)
    rig.switch(True)
    assert rig.store.read(USER) == before


def test_what_it_did_today_does_not_move_the_switch_revision(rig):
    revision = rig.store.auto_mode(USER)["revision"]
    rig.tick(9, 15)
    rig.tick(14, 45)
    assert rig.store.auto_mode(USER)["revision"] == revision


def version_off(rig):
    assert rig.store.auto_mode(USER)["enabled"] is False
    assert rig.status() == {"code": "OFF", "reason": "STRATEGY_VERSION_CHANGED", "at": None}
    assert rig.events("auto_mode")[0] == {
        "enabled": False,
        "revision": 3,
        "source": "system",
        "reason": "STRATEGY_VERSION_CHANGED",
    }
    assert rig.tick(9, 15) == "PAUSED"


def store_version(rig, values):
    with rig.store.sessions.begin() as db:
        db.get(NiftyState, USER).configuration = values


def test_an_upgraded_strategy_version_turns_it_off(rig):
    store_version(rig, StrategyConfig(strategy_version="3.6.0").model_dump(mode="json"))
    rig.store.read(USER)
    version_off(rig)
    assert rig.switch(True)["change_reason"] is None
    assert rig.tick(9, 20) == "RUNNING"


def test_a_version_the_trader_saves_turns_it_off(rig):
    store_version(rig, {**StrategyConfig().model_dump(mode="json"), "strategy_version": "9.9.9"})
    rig.user(configuration=StrategyConfig())
    version_off(rig)


def test_saving_settings_of_the_same_version_keeps_it_on(rig):
    save(rig)
    assert rig.store.auto_mode(USER)["enabled"] is True


# Monitoring after a restart and a broker login ------------------------------------------


class Scheduler:
    running = True

    def __init__(self):
        self.jobs = {}

    def add_job(self, method, trigger, **kwargs):
        self.jobs[kwargs["id"]] = method

    def remove_job(self, job_id):
        self.jobs.pop(job_id)

    def get_job(self, job_id):
        return self.jobs.get(job_id)


PREFIX = "nifty-paper:" + sha256(USER.encode()).hexdigest()[:24]


@pytest.fixture
def app(store, monkeypatch):
    import utils.shutdown

    monkeypatch.setattr(utils.shutdown, "register_shutdown_hook", Mock())
    value = Flask(__name__)
    value.extensions["nifty_algo_store"] = store
    return value


def test_a_restart_attaches_monitoring_which_waits_for_the_broker_login(rig, app, monkeypatch):
    from services.nifty_algo.paper_executor import OrderRefused

    scheduler = Scheduler()
    assert restore_runners(app, scheduler) == {"restored": 1, "failed": 0}
    assert set(scheduler.jobs) >= {f"{PREFIX}:protect", f"{PREFIX}:entries"}
    attached = app.extensions["nifty_algo_runners"][USER]
    attached.clock = rig.clock
    attached.publish = Mock()
    logged_in = []

    def feed(config, now):
        if not logged_in:
            raise OrderRefused(["MARKET_DATA_AUTH_UNAVAILABLE"])
        return "key"

    monkeypatch.setattr(attached, "_native_feed", feed)
    monkeypatch.setattr(
        runner_module, "assess_current", lambda key, config, now, **kwargs: rig.assess(config, now)
    )

    def jobs(hour, minute):
        rig.clock.at = ist(hour, minute, 2)
        scheduler.jobs[f"{PREFIX}:protect"]()
        scheduler.jobs[f"{PREFIX}:entries"]()

    jobs(9, 15)
    assert rig.status() == {
        "code": "WAITING_CHECKS",
        "reason": "MARKET_DATA_AUTH_UNAVAILABLE",
        "at": None,
    }
    logged_in.append(True)
    jobs(9, 20)
    assert rig.state() == "RUNNING"


def test_a_failed_restart_is_attached_again_while_auto_mode_is_on(rig, app):
    scheduler = Scheduler()
    runner_module.keep_auto_mode_attached(app, scheduler)
    app.extensions["nifty_algo_restore_unavailable"] = True  # The whole restoration failed.
    retry = scheduler.jobs[runner_module.AUTO_ATTACH_JOB]
    retry()
    assert USER in app.extensions["nifty_algo_runners"]
    assert app.extensions["nifty_algo_restore_unavailable"] is False
    attached = app.extensions["nifty_algo_runners"][USER]
    retry()
    assert app.extensions["nifty_algo_runners"][USER] is attached


def test_nothing_is_attached_on_its_own_while_auto_mode_is_off(rig, app):
    scheduler = Scheduler()
    rig.switch(False)
    runner_module.keep_auto_mode_attached(app, scheduler)
    scheduler.jobs[runner_module.AUTO_ATTACH_JOB]()
    assert not app.extensions.get("nifty_algo_runners")


def test_shutdown_ends_the_attaching_job(rig, app, monkeypatch):
    import utils.shutdown

    scheduler = Scheduler()
    runner_module.keep_auto_mode_attached(app, scheduler)
    restore_runners(app, scheduler)
    utils.shutdown.register_shutdown_hook.call_args.args[0]()
    assert scheduler.jobs == {}


# API --------------------------------------------------------------------------------------


@pytest.fixture
def client(app, monkeypatch):
    import sys

    import utils.session

    monkeypatch.setattr(utils.session, "is_session_valid", lambda: bool(session.get("user")))
    app.scheduler = Scheduler()
    monkeypatch.setitem(
        sys.modules,
        "blueprints.python_strategy",
        SimpleNamespace(SCHEDULER=app.scheduler),
    )
    app.secret_key = "test-only-auto-mode-key"
    app.config["TESTING"] = True
    CSRFProtect(app)
    app.register_blueprint(nifty_algo_bp)

    @app.get("/fixture-csrf")
    def csrf():
        return jsonify(token=generate_csrf())

    return app.test_client()


URL = "/api/nifty-algo/auto-mode"


def sign_in(client):
    with client.session_transaction() as browser:
        browser["user"] = USER
    return {"X-CSRFToken": client.get("/fixture-csrf").json["token"]}


def test_the_endpoints_require_a_session_and_a_csrf_token(client, store):
    json = {"Accept": "application/json"}
    assert client.get(URL, headers=json).status_code == 401
    token = {"X-CSRFToken": client.get("/fixture-csrf").json["token"], **json}
    body = {"enabled": True, "revision": 1}
    assert client.post(URL, json=body, headers=token).status_code == 401
    sign_in(client)
    assert client.post(URL, json=body).status_code == 400
    assert store.auto_mode(USER)["enabled"] is False


def test_the_switch_is_read_and_changed_with_its_revision(client, store):
    approve(store)
    headers = sign_in(client)
    first = client.get(URL).json["data"]
    assert first["enabled"] is False and first["revision"] == 1
    assert first["status"] == {"code": "OFF", "reason": None, "at": None}
    body = {"enabled": True, "revision": 1}
    changed = client.post(URL, json=body, headers=headers)
    assert changed.status_code == 200
    assert changed.json["data"]["enabled"] is True and changed.json["data"]["revision"] == 2
    assert client.get(URL).json["data"]["enabled"] is True
    stale = client.post(URL, json={"enabled": False, "revision": 1}, headers=headers)
    assert stale.status_code == 409 and stale.json["code"] == "REVISION_CONFLICT"
    assert store.auto_mode(USER)["enabled"] is True


@pytest.mark.parametrize(
    "body",
    [
        None,
        {},
        {"enabled": True},
        {"enabled": "yes", "revision": 1},
        {"enabled": 1, "revision": 1},
        {"enabled": True, "revision": "1"},
        {"enabled": True, "revision": True},
        {"enabled": True, "revision": 0},
        {"enabled": True, "revision": 1, "user": "someone-else"},
    ],
)
def test_a_malformed_change_is_refused(client, store, body):
    headers = sign_in(client)
    assert client.post(URL, json=body, headers=headers).status_code == 400
    assert store.auto_mode(USER)["enabled"] is False


def test_turning_it_on_connects_the_monitor_and_turning_it_off_keeps_it(client, app):
    headers = sign_in(client)
    client.post(URL, json={"enabled": True, "revision": 1}, headers=headers)
    assert f"{PREFIX}:entries" in app.scheduler.jobs
    client.post(URL, json={"enabled": False, "revision": 2}, headers=headers)
    assert f"{PREFIX}:entries" in app.scheduler.jobs


def test_the_switch_is_saved_even_when_the_scheduler_is_not_running(client, app):
    app.scheduler.running = False
    headers = sign_in(client)
    response = client.post(URL, json={"enabled": True, "revision": 1}, headers=headers)
    assert response.status_code == 200 and response.json["data"]["enabled"] is True
    assert app.scheduler.jobs == {}


def test_a_missing_monitor_is_the_reason_it_waits(rig):
    rig.clock.at = ist(10, 0)
    assert rig.status() == {
        "code": "WAITING_CHECKS",
        "reason": "RUNNER_NOT_ATTACHED",
        "at": None,
    }
    rig.tick(9, 10)
    rig.clock.at = ist(10, 0)
    assert rig.status()["reason"] == "RUNNER_LEASE_LOST"
