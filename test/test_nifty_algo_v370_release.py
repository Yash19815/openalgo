"""Strategy 3.7.0: a planned loss up to 1150, and what every older record keeps.

The ratio near the money is in test_nifty_algo_v370_pcr_window. No broker is contacted.
"""

import json
from datetime import timedelta
from decimal import Decimal as D

import pytest
from pydantic import ValidationError

from database.nifty_algo_db import NiftyOrder, NiftyPosition, StateConflict
from services.nifty_algo import execution_replay as replay
from services.nifty_algo.config import (
    CURRENT_STRATEGY_VERSION,
    LEGACY_STRATEGY_VERSIONS,
    StrategyConfig,
    active_configuration,
    migrate_configuration,
)
from services.nifty_algo.pcr_schedule import _timetable
from test import test_nifty_algo_v340_pcr as pcr_tests
from test import test_nifty_algo_v360_macd_window as macd_tests
from test.nifty_v340_fixtures import SIGNAL_AT
from test.test_nifty_algo_execution_completion import confirmed_frame, splits, tape
from test.test_nifty_algo_paper_executor import USER
from test.test_nifty_algo_v340_legacy import digest
from test.test_nifty_algo_v360_macd_window import account, saved
from test.test_nifty_algo_v360_risk_ceilings import plan_at, refused_fields

# The same fixtures, without importing names that every test argument would shadow.
feature_store, store = pcr_tests.feature_store, pcr_tests.store

OLDER = ("3.1.0", "3.2.0", "3.3.0", "3.4.0", "3.5.0", "3.6.0")
RAISED = {"max_planned_loss": D("900"), "monthly_loss_limit": D("10000")}

# Recorded by running these helpers on the 3.6.0 release, before 3.7.0 existed.
# Never regenerate them.
IDENTITY_360 = "c9f5921e14b64d7acd80e35e3aab53ddcccd8373ee735a1bafc5b0a3428c26eb"
RAISED_360 = "9767ed151e09c4092771f2fcae106525a57b1dcaf23adc59f70b9237c07fbd81"
DOCUMENT_360 = "f73221f0cebe579ccf294cb70e9063e6636571651b78fb4744292c597cc858aa"
DECISIONS_360 = "83d0d554d4c377e78eacd08ed572434f0883771bc3eb9a00c4a3247bf65f2d81"
REPLAY_360 = "cf1f741058c819a74a1e709c6716dd6618ff3bd5b44d8f6131c4cc298fa3c97a"


def test_the_current_version_is_3_7_0_with_the_earlier_defaults():
    config = StrategyConfig()
    assert config.strategy_version == CURRENT_STRATEGY_VERSION == "3.7.0"
    assert LEGACY_STRATEGY_VERSIONS == ("3.1.0", "3.2.0", "3.3.0")
    held = StrategyConfig(strategy_version="3.6.0")
    assert _timetable(config) == _timetable(held)
    changed = {"strategy_version": "3.7.0", "pcr_strike_window": 4}
    assert config.model_dump(mode="json") == held.model_dump(mode="json") | changed


# The planned-loss ceiling ---------------------------------------------------


def test_3_7_0_accepts_a_planned_loss_up_to_1150():
    assert StrategyConfig().max_planned_loss == 400
    for allowed in ("0", "400", "900", "1150"):
        assert active_configuration({"max_planned_loss": allowed}).max_planned_loss == D(allowed)
    for refused in ("1150.01", "-0.01"):
        assert refused_fields(max_planned_loss=D(refused)) == [("max_planned_loss",)]


def test_the_monthly_ceiling_stays_at_10000():
    assert active_configuration({"monthly_loss_limit": "10000"}).monthly_loss_limit == 10000
    assert refused_fields(monthly_loss_limit=D("10000.01")) == [("monthly_loss_limit",)]


def test_3_6_0_keeps_its_own_ceilings():
    held = {"strategy_version": "3.6.0"}
    assert StrategyConfig(**held, **RAISED).max_planned_loss == 900
    assert refused_fields(**held, max_planned_loss=D("901")) == [("max_planned_loss",)]
    assert refused_fields(**held, monthly_loss_limit=D("10001")) == [("monthly_loss_limit",)]


def test_one_lot_at_164_needs_a_limit_above_900():
    planned = plan_at("164", "1150")
    assert (planned.lots, planned.quantity) == (1, 65)
    assert D("900") < planned.planned_loss <= D("1150")
    refused = plan_at("164", "900")
    assert refused.instrument is None
    assert ("candidate", 1, "PLANNED_LOSS_LIMIT") in refused.rejections


# Stored records -------------------------------------------------------------


@pytest.mark.parametrize("version", OLDER)
def test_an_older_record_never_gains_the_strike_setting(version):
    config = StrategyConfig(strategy_version=version)
    stored = config.model_dump(mode="json")
    assert config.pcr_strike_window is None and "pcr_strike_window" not in stored
    assert "pcr_strike_window" not in config.model_dump_json()
    assert StrategyConfig.model_validate(json.loads(json.dumps(stored))) == config
    with pytest.raises(ValidationError) as refused:
        StrategyConfig(strategy_version=version, pcr_strike_window=4)
    assert [error["loc"] for error in refused.value.errors()] == [("pcr_strike_window",)]
    with pytest.raises(ValidationError):
        active_configuration(config)


def test_stored_3_6_0_records_are_unchanged(monkeypatch):
    held = StrategyConfig(strategy_version="3.6.0")
    raised = StrategyConfig(strategy_version="3.6.0", crossover_freshness=1, max_lots=2, **RAISED)
    assert (held.version_id, raised.version_id) == (IDENTITY_360, RAISED_360)
    assert digest(held.model_dump(mode="json")) == DOCUMENT_360
    assert digest(macd_tests.decisions(monkeypatch, "3.6.0")) == DECISIONS_360


def test_a_stored_3_6_0_recording_replays_to_the_same_result(monkeypatch):
    monkeypatch.setitem(macd_tests.IDENTITY, "3.6.0", IDENTITY_360)
    result = macd_tests.replayed("3.6.0")
    assert result["variants"][1]["splits"][0]["performance"]["trades"] == 1
    assert digest(result) == REPLAY_360


def test_a_replay_cannot_change_the_strike_window():
    """The recording holds one window's ratio, so another cannot be worked out from it."""
    baseline = StrategyConfig().model_dump(mode="json")
    with pytest.raises(ValueError, match="Research overrides"):
        replay.compare(
            [confirmed_frame(), *tape()[1:]],
            baseline,
            baseline | {"pcr_strike_window": 5},
            splits(),
        )


# Migration ------------------------------------------------------------------


@pytest.mark.parametrize("freshness", (None, 0, 2, 5, 20))
def test_migration_from_3_6_0_only_adds_the_strike_setting(freshness):
    record = saved("3.6.0", crossover_freshness=freshness, **RAISED).model_dump(mode="json")
    migrated = migrate_configuration(record).model_dump(mode="json")
    assert migrated == record | {"strategy_version": "3.7.0", "pcr_strike_window": 4}
    assert (migrated["max_planned_loss"], migrated["monthly_loss_limit"]) == ("900", "10000")
    assert (migrated["max_lots"], migrated["crossover_freshness"]) == (2, freshness)


@pytest.mark.parametrize("version", ("3.4.0", "3.5.0"))
def test_migration_from_3_4_0_and_3_5_0_keeps_its_earlier_result(version):
    record = saved(version).model_dump(mode="json")
    above = record | {"max_planned_loss": "900", "monthly_loss_limit": "10000"}
    assert migrate_configuration(above).model_dump(mode="json") == record | {
        "strategy_version": "3.7.0",
        "pcr_strike_window": 4,
        "crossover_freshness": None,
        "max_planned_loss": "400",
        "monthly_loss_limit": "2000",
    }


def test_a_window_chosen_in_3_7_0_is_not_migrated_again():
    chosen = StrategyConfig(pcr_strike_window=10, max_planned_loss=D("1150"))
    assert migrate_configuration(chosen.model_dump(mode="json")) == chosen


def test_a_flat_3_6_0_account_migrates_once_and_stays_paused(store):
    account(store, saved("3.6.0", crossover_freshness=5, **RAISED))
    row = store.read(USER)
    assert row["state"] == "PAUSED"
    assert row["configuration"]["strategy_version"] == "3.7.0"
    assert row["configuration"]["pcr_strike_window"] == 4
    assert row["configuration"]["max_planned_loss"] == "900"
    assert row["configuration"]["monthly_loss_limit"] == "10000"
    payload = store.events(USER, kind="configuration_migration")[0]["payload"]
    assert (payload["from"], payload["to"]) == ("3.6.0", "3.7.0")
    assert store.read(USER)["revision"] == row["revision"]


@pytest.mark.parametrize("exposure", ("POSITION", "PENDING"))
def test_open_exposure_postpones_the_3_6_0_migration(store, exposure):
    config = saved("3.6.0", **RAISED)
    account(store, config)
    shared = {"user_id": USER, "token": "held", "symbol": "SYNTHETIC", "quantity": 25}
    record = (
        NiftyPosition(
            **shared,
            instrument={},
            entry_price=100,
            entry_order_id="entry",
            highest=100,
            opened_at=SIGNAL_AT,
        )
        if exposure == "POSITION"
        else NiftyOrder(
            **shared,
            order_id="entry",
            intent_id="entry",
            side="BUY",
            status="PENDING",
            payload={"configuration": config.model_dump(mode="json")},
            eligible_at=SIGNAL_AT,
            expires_at=SIGNAL_AT + timedelta(seconds=10),
            created_at=SIGNAL_AT,
        )
    )
    with store.sessions.begin() as db:
        db.add(record)
    row = store.read(USER)
    assert row["state"] == "PAUSED"
    assert row["configuration_id"] == config.version_id
    assert row["configuration"] == config.model_dump(mode="json")
    with pytest.raises(StateConflict):
        store.change(USER, row["revision"], configuration=StrategyConfig())
    with store.sessions.begin() as db:
        db.query(type(record)).filter_by(user_id=USER).delete()
    row = store.read(USER)
    assert (row["state"], row["configuration"]["strategy_version"]) == ("PAUSED", "3.7.0")
