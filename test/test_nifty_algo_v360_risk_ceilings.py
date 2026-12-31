"""Strategy 3.6.0 may plan a loss up to 900 and set a monthly limit up to 10000.

Only the two ceilings differ: the defaults, the older versions and every stored
record stay as they were. The 3.7.0 ceiling is in test_nifty_algo_v370_release.
Nothing here contacts a broker.
"""

import json
from datetime import timedelta
from decimal import Decimal as D

import pytest
from pydantic import ValidationError

from database.nifty_algo_db import NiftyMonth
from services.nifty_algo import execution_replay as replay
from services.nifty_algo.config import (
    StrategyConfig,
    active_configuration,
    migrate_configuration,
)
from services.nifty_algo.paper_executor import OrderRefused, _charges
from services.nifty_algo.risk_manager import plan_entry
from test import test_nifty_algo_phase3b as locks
from test.nifty_calendar_helpers import seed_market_timing
from test.test_nifty_algo_execution_completion import qualifying, tape
from test.test_nifty_algo_macd_window import legacy_record
from test.test_nifty_algo_paper_executor import (
    NOW,
    USER,
    FakeMarket,
    buy_intent,
    executor,
    instrument,
    running,
)
from test.test_nifty_algo_phase1 import account, candidate, pending_order

# The same fixture, without importing a name that every test argument would shadow.
store = locks.store

OLDER = ("3.1.0", "3.2.0", "3.3.0", "3.4.0", "3.5.0")
CEILINGS = (("max_planned_loss", "900", "400"), ("monthly_loss_limit", "10000", "2000"))

# Recorded on the 3.6.0 code before its ceilings were raised: the default record, and
# one with a planned loss of 300 and a monthly limit of 1500. Never regenerate them.
IDENTITY = {
    "3.4.0": (
        "dd2acdc602163ea8239d30966857b5ca91ca7661d764c8b623b12769fbaa48fc",
        "e0eaf26ad69fcc68eebeea3dad45e6c9ccf50d59d46f635671e17f5137e083db",
    ),
    "3.5.0": (
        "f30dd4b7959ec2a7f2f1bf2fdc1ecc343eb4a5bac521553cd41876533182bcaa",
        "3b852aada4ab55f333bc4f24b91c09cb4d4d7fc45a06094db5990a8d7c6a4034",
    ),
    "3.6.0": (
        "c9f5921e14b64d7acd80e35e3aab53ddcccd8373ee735a1bafc5b0a3428c26eb",
        "42285810616a34102a95ecf066af904c36063f88bb83b8e334a0789fa88b6b0b",
    ),
}


@pytest.fixture(autouse=True)
def market_timing():
    seed_market_timing()


def refused_fields(**values):
    with pytest.raises(ValidationError) as refused:
        StrategyConfig(**values)
    return [error["loc"] for error in refused.value.errors()]


# The ceilings ---------------------------------------------------------------


@pytest.mark.parametrize(("field", "ceiling", "default"), CEILINGS)
def test_3_6_0_accepts_its_ceiling_and_nothing_above(field, ceiling, default):
    held = {"strategy_version": "3.6.0"}
    assert getattr(StrategyConfig(**held), field) == D(default)
    for allowed in ("0", default, ceiling):
        config = StrategyConfig(**held, **{field: D(allowed)})
        assert getattr(config, field) == D(allowed)
    assert refused_fields(**held, **{field: D(ceiling) + D("0.01")}) == [(field,)]
    assert refused_fields(**held, **{field: D("-0.01")}) == [(field,)]


@pytest.mark.parametrize(("field", "_ceiling", "older"), CEILINGS)
@pytest.mark.parametrize("version", OLDER)
def test_older_versions_keep_their_ceiling(version, field, _ceiling, older):
    held = StrategyConfig(**{"strategy_version": version, field: D(older)})
    assert getattr(held, field) == D(older)
    assert refused_fields(**{"strategy_version": version, field: D(older) + 1}) == [(field,)]


def test_the_profit_lock_does_not_move_with_the_planned_loss():
    config = StrategyConfig(max_planned_loss=D("900"))
    assert (config.profit_lock_activation_net, config.profit_lock_floor_net) == (D(400), D(350))
    assert refused_fields(profit_lock_activation_net=D("900")) == [("profit_lock_activation_net",)]


# Stored records -------------------------------------------------------------


@pytest.mark.parametrize("version", IDENTITY)
def test_stored_records_keep_their_identity(version):
    default, lower = IDENTITY[version]
    assert StrategyConfig(strategy_version=version).version_id == default
    record = StrategyConfig(
        strategy_version=version, max_planned_loss=D("300"), monthly_loss_limit=D("1500")
    )
    assert record.version_id == lower
    stored = json.loads(record.model_dump_json())
    assert StrategyConfig.model_validate(stored).model_dump(mode="json") == stored


def test_raised_limits_survive_saving_and_reloading(store):
    config = StrategyConfig(max_planned_loss=D("900"), monthly_loss_limit=D("10000"))
    store.change(USER, store.read(USER)["revision"], configuration=config)
    row = store.read(USER)
    assert row["configuration_id"] == config.version_id
    assert active_configuration(json.loads(json.dumps(row["configuration"]))) == config


def test_opening_the_store_leaves_a_saved_current_record_alone(store):
    before = store.read(USER)
    store.ensure_user(USER)
    assert store.read(USER) == before
    assert before["configuration"]["max_planned_loss"] == "400"
    assert before["configuration"]["monthly_loss_limit"] == "2000"


@pytest.mark.parametrize("version", ("1.0.0", *OLDER))
def test_migration_caps_older_records_at_the_old_ceilings(version):
    record = legacy_record(2, strategy_version=version, atr_period=17)
    if version not in ("1.0.0", "3.1.0", "3.2.0"):
        record["confidence_method"] = "five-indicator-v2-pinned"
    above = migrate_configuration(
        record | {"max_planned_loss": "900", "monthly_loss_limit": "10000"}
    )
    assert above.strategy_version == "3.7.0"
    assert (above.max_planned_loss, above.monthly_loss_limit) == (D("400"), D("2000"))
    below = migrate_configuration(record | {"max_planned_loss": "300", "monthly_loss_limit": "0"})
    assert (below.max_planned_loss, below.monthly_loss_limit) == (D("300"), D("0"))


def test_a_raised_current_record_is_not_capped_again():
    config = StrategyConfig(max_planned_loss=D("900"), monthly_loss_limit=D("10000"))
    assert migrate_configuration(config.model_dump(mode="json")) == config


# Planned loss ---------------------------------------------------------------


def plan_at(ask, limit):
    item, quote = candidate(lot_size=65)
    quote = quote.model_copy(update={"ask": D(ask), "bid": D(ask) - 1, "ltp": D(ask)})
    config = StrategyConfig(max_planned_loss=D(limit))
    return plan_entry(account(), [(item, quote)], config, 50, _charges, now=NOW)


def test_one_lot_at_150_is_planned_only_with_the_raised_limit():
    planned = plan_at("150", "900")
    assert (planned.lots, planned.quantity) == (1, 65)
    assert D("400") < planned.planned_loss <= D("900")
    refused = plan_at("150", "400")
    assert refused.instrument is None
    assert ("candidate", 1, "PLANNED_LOSS_LIMIT") in refused.rejections


def test_a_planned_loss_above_900_is_refused_when_planned():
    refused = plan_at("165", "900")
    assert refused.instrument is None
    assert ("candidate", 1, "PLANNED_LOSS_LIMIT") in refused.rejections


@pytest.mark.parametrize(
    ("ask", "status", "reason"),
    (("150", "FILLED", ""), ("165", "REJECTED", "PLANNED_LOSS_LIMIT")),
)
def test_the_fill_checks_the_raised_limit_again(store, ask, status, reason):
    contract = instrument().model_copy(update={"lot_size": 65})
    market = FakeMarket(bid="149", ask="150", ltp="149.5")
    running(store)
    exe = executor(
        store,
        market=market,
        config=StrategyConfig(latency_ms=1, max_planned_loss=D("900")),
        master=lambda now: [contract],
    )
    order, _created = exe.admit(buy_intent(instrument=contract))
    assert order["quantity"] == 65 and D(order["payload"]["reserved_risk"]) > D("400")
    assert order["payload"]["sizing_plan"]["rejection_details"]["PLANNED_LOSS_LIMIT"] == "900"
    market.bid, market.ask = str(D(ask) - 1), ask
    [fill] = exe.process(now=NOW + timedelta(seconds=1))
    assert (fill["status"], fill["reason"]) == (status, reason)
    assert len(store.positions(USER)) == (status == "FILLED")


@pytest.mark.parametrize(("risk", "admitted"), (("900", True), ("900.01", False)))
def test_the_ledger_admits_a_reservation_up_to_the_saved_limit(store, risk, admitted):
    running(store)
    exe = executor(store, config=StrategyConfig(max_planned_loss=D("900")))
    store.account(USER, NOW)
    order = pending_order(exe.config, "reserved")
    order["payload"]["reserved_risk"] = risk
    if admitted:
        assert store.admit_order(USER, order)[1]
        return
    with pytest.raises(OrderRefused) as refused:
        store.admit_order(USER, order)
    assert refused.value.reasons == ["PLANNED_LOSS_LIMIT"]


# Monthly limit --------------------------------------------------------------


def month_at(store, net):
    with store.sessions.begin() as db:
        db.add(
            NiftyMonth(
                user_id=USER,
                month="2026-11",
                realized_net=D(net),
                lock_detail={},
                milestone_report_ids=[],
                created_at=NOW,
                updated_at=NOW,
            )
        )


@pytest.mark.parametrize(("before", "locked"), (("-3000", False), ("-4950", True)))
def test_a_closed_trade_locks_the_month_at_the_saved_limit(store, before, locked):
    month_at(store, before)
    limit = StrategyConfig(latency_ms=1, monthly_loss_limit=D("5000"))
    locks.round_trip(store, "160", limit)  # A loss of about 110 rupees.
    month = store.risk_locks(USER, NOW)["month"]
    assert month["loss_limit"] == "5000"
    assert (month["loss_locked_at"] is not None) is locked
    if not locked:
        locks.admitted_on(store, locks.TUESDAY, "below-limit")
        return
    [event] = store.events(USER, kind="MONTHLY_LOSS_LOCKED")
    assert event["payload"]["limit"] == "5000"
    assert locks.refused_on(store, locks.TUESDAY, "locked") == ["MONTHLY_LOSS_LOCK"]


# Replay ---------------------------------------------------------------------


@pytest.mark.parametrize(("limit", "trades"), (("400", 0), ("900", 1)))
def test_replay_uses_the_saved_planned_loss(monkeypatch, limit, trades):
    monkeypatch.setattr(replay, "decision_at", qualifying)
    rows = json.loads(json.dumps(tape()).replace('"lot_size": 25', '"lot_size": 50'))
    config = StrategyConfig(max_planned_loss=D(limit))
    result = replay._run(rows, config, True, NOW, NOW + timedelta(minutes=1))
    assert result["performance"]["trades"] == trades


@pytest.mark.parametrize(("limit", "trades"), (("2000", 1), ("5000", 2)))
def test_replay_uses_the_saved_monthly_limit(monkeypatch, limit, trades):
    monkeypatch.setattr(replay, "decision_at", qualifying)
    # One loss of just over 2000, a cooldown session, then the next eligible session.
    rows = tape(loss=True) + tape(NOW + timedelta(days=1)) + tape(NOW + timedelta(days=4))
    config = StrategyConfig(monthly_loss_limit=D(limit))
    result = replay._run(rows, config, True, NOW, NOW + timedelta(days=5))
    assert result["performance"]["trades"] == trades
    codes = {row["code"] for row in result["rejections"]}
    assert ("MONTHLY_RISK_LOCK" in codes) is (trades == 1)
