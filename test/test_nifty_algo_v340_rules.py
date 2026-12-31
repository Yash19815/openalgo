"""Strategy 3.4.0 entry gates, defaults and migration. No broker is contacted."""

from datetime import timedelta

import pytest
from pydantic import ValidationError

import services.nifty_algo.signal_engine as engine
from database.engine_factory import create_db_engine
from database.nifty_algo_db import (
    NiftyOrder,
    NiftyPosition,
    NiftyState,
    NiftyStore,
    StateConflict,
)
from services.nifty_algo.config import (
    CURRENT_STRATEGY_VERSION,
    LEGACY_STRATEGY_VERSIONS,
    StrategyConfig,
    active_configuration,
    migrate_configuration,
)
from services.nifty_algo.models import PCR
from services.nifty_algo.pcr_schedule import ScheduledPCR
from services.nifty_algo.signal_engine import Rules
from test.nifty_v340_fixtures import SIGNAL_AT, TOKEN, signal_bars

USER = "v340-owner"
NEAR = "NIFTY:NFO:2026-11-24:ATM_AND_4_STRIKES_EACH_SIDE"  # What 3.7.0 counts by default.
WHOLE = "NIFTY:NFO:2026-11-24:ALL_LISTED_STRIKES"  # What 3.4.0 to 3.6.0 count.
SLOT = SIGNAL_AT - timedelta(minutes=10)  # 09:50 IST; the signal candle ends at 10:00.


def scheduled(value, **changes):
    fields = {
        "value": value,
        "kind": "OI",
        "scope": NEAR,
        "source_time": SLOT + timedelta(seconds=20),
        "slot": SLOT,
        "coverage": 1,
        "verified": True,
    }
    return ScheduledPCR(**fields | changes)


def with_volumes(bars, *, latest=600, changes=None):
    bars = [*bars[:-1], bars[-1].model_copy(update={"volume": latest})]
    for index, volume in (changes or {}).items():
        bars[index] = bars[index].model_copy(update={"volume": volume})
    return bars


def evaluate(direction, *, value=None, bars=None, config=None, pcr=..., now=SIGNAL_AT):
    entries, higher = signal_bars(direction, SIGNAL_AT)
    config = config or StrategyConfig()
    value = (2 if direction == 1 else 0.5) if value is None else value
    return Rules().evaluate(
        with_volumes(entries) if bars is None else bars,
        higher,
        scheduled(value) if pcr is ... else pcr,
        now,
        config,
        config.version_id,
        TOKEN,
    )


def state(decision, rule):
    return next((c["state"] for c in decision["checks"] if c["rule"] == rule), None)


BOTH = pytest.mark.parametrize("direction", (1, -1), ids=("CE", "PE"))


# Versions -------------------------------------------------------------------


def test_current_version_defaults_switch_on_the_three_confirmations():
    config = StrategyConfig()
    assert config.strategy_version == CURRENT_STRATEGY_VERSION == "3.7.0"
    assert LEGACY_STRATEGY_VERSIONS == ("3.1.0", "3.2.0", "3.3.0")
    assert config.macd_zero_required and config.previous_candle_break
    assert config.volume_confirmation and config.volume_lookback == 20
    assert config.confidence_method == "five-indicator-v2-pinned"
    assert active_configuration(config) is config


def test_a_sparse_3_3_0_record_keeps_its_own_defaults_not_the_older_ones():
    config = StrategyConfig.model_validate({"strategy_version": "3.3.0"})
    assert (config.atr_period, config.atr_multiplier) == (20, 2)
    assert config.confidence_method == "five-indicator-v2-pinned"
    assert str(config.transaction_rate) == "0.000355299"
    assert str(config.stt_sell_rate) == "0.0015"
    assert not (config.macd_zero_required or config.previous_candle_break)
    assert not config.volume_confirmation
    older = StrategyConfig.model_validate({"strategy_version": "3.2.0"})
    assert (older.atr_period, older.atr_multiplier) == (10, 3)
    assert older.confidence_method == "five-indicator-v1"
    assert not (older.macd_zero_required or older.previous_candle_break)


@pytest.mark.parametrize("version", ("3.1.0", "3.2.0", "3.3.0"))
def test_a_legacy_record_cannot_adopt_the_volume_rule_or_admit_an_entry(version):
    for change in ({"volume_confirmation": True}, {"volume_lookback": 10}):
        with pytest.raises(ValidationError):
            StrategyConfig(strategy_version=version, **change)
    with pytest.raises(ValidationError):
        active_configuration(StrategyConfig(strategy_version=version))


@pytest.mark.parametrize("change", ({"volume_confirmation": False}, {"volume_lookback": 10}))
def test_volume_settings_are_part_of_the_current_identity(change):
    changed = StrategyConfig(**change)
    assert changed.version_id != StrategyConfig().version_id
    assert StrategyConfig.model_validate(changed.model_dump(mode="json")) == changed


@pytest.mark.parametrize("lookback", (0, 201))
def test_volume_lookback_is_bounded(lookback):
    with pytest.raises(ValidationError):
        StrategyConfig(volume_lookback=lookback)


# R-PCR ----------------------------------------------------------------------


@BOTH
@pytest.mark.parametrize(
    ("value", "ce", "pe"),
    ((0.99, "FAIL", "PASS"), (1.0, "PASS", "PASS"), (1.49, "PASS", "PASS"), (1.5, "PASS", "FAIL")),
)
def test_pcr_levels(direction, value, ce, pe):
    decision = evaluate(direction, value=value)
    expected = ce if direction == 1 else pe
    assert state(decision, "R-PCR") == expected
    assert decision["eligible"] is (expected == "PASS")
    assert [c["rule"] for c in decision["checks"] if c["state"] != "PASS"] == (
        [] if expected == "PASS" else ["R-PCR"]
    )


@BOTH
@pytest.mark.parametrize("value", (1.0, 1.49))
def test_a_neutral_pcr_earns_no_confidence_points(direction, value):
    decision = evaluate(direction, value=value)
    assert decision["eligible"]
    assert decision["confidence"]["contributions"]["pcr"]["points"] == 0
    assert decision["indicator_states"]["pcr"]["direction"] == 0


@BOTH
@pytest.mark.parametrize(
    "pcr",
    (
        None,
        scheduled(1.2, kind="VOLUME"),
        scheduled(1.2, verified=False),
        scheduled(1.2, coverage=0.99),
        # The websocket reading of earlier versions is not a scheduled reading.
        PCR(value=1.2, kind="OI", scope="S", source_time=SIGNAL_AT, coverage=1, verified=True),
        # Yesterday's last reading, and one that has not been completed yet.
        scheduled(1.2, slot=SLOT - timedelta(days=1), source_time=SLOT - timedelta(days=1)),
        scheduled(1.2, source_time=SIGNAL_AT + timedelta(seconds=1)),
    ),
)
def test_an_unusable_pcr_blocks_both_sides(direction, pcr):
    decision = evaluate(direction, pcr=pcr)
    assert state(decision, "R-PCR") == "UNAVAILABLE"
    assert not decision["eligible"] and decision["bias"] == "DATA_UNAVAILABLE"


def test_an_old_quote_age_does_not_expire_a_scheduled_reading():
    """The reading is 10 minutes old, far beyond the 90-second websocket limit."""
    assert (SIGNAL_AT - scheduled(2).source_time).total_seconds() > 90
    assert evaluate(1)["eligible"]


# R-MACD zero line -----------------------------------------------------------


@BOTH
@pytest.mark.parametrize(("line", "expected"), ((1, "PASS"), (0, "FAIL"), (-1, "FAIL")))
def test_macd_line_must_be_on_the_side_of_the_trade(monkeypatch, direction, line, expected):
    original = engine.snapshot

    def shifted(bars, config):
        result = original(bars, config)
        return result | {"macd": result["macd"] | {"line": line * direction}}

    monkeypatch.setattr(engine, "snapshot", shifted)
    decision = evaluate(direction)
    assert state(decision, "R-MACD") == expected
    assert decision["eligible"] is (expected == "PASS")
    relaxed = evaluate(direction, config=StrategyConfig(macd_zero_required=False))
    assert state(relaxed, "R-MACD") == "PASS"


# R-CANDLE -------------------------------------------------------------------


@BOTH
@pytest.mark.parametrize(("gap", "expected"), ((0.05, "PASS"), (0, "FAIL"), (-0.05, "FAIL")))
def test_the_close_must_break_the_previous_candle(direction, gap, expected):
    bars = with_volumes(signal_bars(direction)[0])
    level = bars[-1].close - gap * direction
    extreme = {"high": level} if direction == 1 else {"low": level}
    bars[-2] = bars[-2].model_copy(update=extreme)
    decision = evaluate(direction, bars=bars)
    assert state(decision, "R-CANDLE") == expected
    assert decision["eligible"] is (expected == "PASS")


# R-VOLUME -------------------------------------------------------------------


@BOTH
@pytest.mark.parametrize(("latest", "expected"), ((501, "PASS"), (500, "FAIL"), (499, "FAIL")))
def test_volume_must_exceed_the_average_of_the_twenty_earlier_candles(direction, latest, expected):
    decision = evaluate(direction, bars=with_volumes(signal_bars(direction)[0], latest=latest))
    assert state(decision, "R-VOLUME") == expected
    assert decision["eligible"] is (expected == "PASS")


def test_the_latest_candle_is_not_part_of_its_own_average():
    """20 candles averaging 505 (one of 600) are above 504 and below 506."""
    bars = signal_bars(1)[0]
    for latest, expected in ((504, "FAIL"), (505, "FAIL"), (506, "PASS")):
        volumes = with_volumes(bars, latest=latest, changes={-21: 600})
        assert state(evaluate(1, bars=volumes), "R-VOLUME") == expected
    # The 21st candle back is outside the average.
    outside = with_volumes(bars, latest=501, changes={-22: 100000})
    assert state(evaluate(1, bars=outside), "R-VOLUME") == "PASS"


@BOTH
@pytest.mark.parametrize("missing", (-1, -21))
def test_a_missing_volume_makes_the_gate_unavailable(direction, missing):
    bars = with_volumes(signal_bars(direction)[0], changes={missing: None})
    decision = evaluate(direction, bars=bars)
    assert state(decision, "R-VOLUME") == "UNAVAILABLE"
    assert not decision["eligible"]


def test_too_few_candles_make_the_gate_unavailable():
    bars = with_volumes(signal_bars(1)[0][-20:])
    assert state(evaluate(1, bars=bars), "R-VOLUME") == "UNAVAILABLE"


def test_the_volume_gate_can_be_switched_off_and_its_lookback_changed():
    bars = with_volumes(signal_bars(1)[0], latest=1)
    off = evaluate(1, bars=bars, config=StrategyConfig(volume_confirmation=False))
    assert state(off, "R-VOLUME") is None and off["eligible"]
    # Three earlier candles average 700; twenty average 530.
    bars = with_volumes(signal_bars(1)[0], latest=600, changes=dict.fromkeys((-2, -3, -4), 700))
    assert state(evaluate(1, bars=bars), "R-VOLUME") == "PASS"
    short = evaluate(1, bars=bars, config=StrategyConfig(volume_lookback=3))
    assert state(short, "R-VOLUME") == "FAIL"


# Migration ------------------------------------------------------------------


def stored(version="3.3.0", **changes):
    return StrategyConfig(strategy_version=version, **changes).model_dump(mode="json")


def test_migration_from_3_3_0_switches_on_the_rules_and_keeps_every_other_setting():
    saved = stored(
        atr_period=10,
        atr_multiplier=3,
        adx_min=30,
        pcr_kind="VOLUME",
        max_lots=2,
        max_spread_bps=90,
    )
    migrated = migrate_configuration(saved).model_dump(mode="json")
    assert saved["crossover_freshness"] == 2
    switched = {
        "crossover_freshness": None,
        "strategy_version": "3.7.0",
        "macd_zero_required": True,
        "previous_candle_break": True,
        "volume_confirmation": True,
        "volume_lookback": 20,
        "pcr_strike_window": 4,
    }
    assert migrated == saved | switched


def test_older_versions_migrate_through_to_the_current_rules():
    for version in ("3.1.0", "3.2.0"):
        saved = stored(version, atr_period=20, atr_multiplier=2) | {
            "transaction_rate": "0.000355299",
            "stt_sell_rate": "0.0015",
        }
        migrated = migrate_configuration(saved)
        assert migrated.strategy_version == "3.7.0"
        assert migrated.macd_zero_required and migrated.previous_candle_break
        assert migrated.volume_confirmation


def test_a_current_record_is_not_migrated_again():
    chosen = StrategyConfig(macd_zero_required=False, volume_confirmation=False)
    assert migrate_configuration(chosen.model_dump(mode="json")) == chosen


@pytest.fixture
def store(tmp_path):
    db = create_db_engine(f"sqlite:///{tmp_path / 'v340.db'}")
    value = NiftyStore(db)
    value.initialize()
    yield value
    db.dispose()


def legacy_state(store):
    store.read(USER)
    config = StrategyConfig(strategy_version="3.3.0", adx_min=30)
    with store.sessions.begin() as db:
        row = db.get(NiftyState, USER)
        row.configuration = config.model_dump(mode="json")
        row.configuration_id, row.state = config.version_id, "RUNNING"
    return config


def test_the_store_migrates_a_flat_3_3_0_account_once(store):
    legacy_state(store)
    state_row = store.read(USER)
    assert state_row["state"] == "PAUSED"
    assert state_row["configuration"]["strategy_version"] == "3.7.0"
    assert state_row["configuration"]["adx_min"] == 30
    assert state_row["configuration"]["volume_confirmation"] is True
    assert store.events(USER, kind="configuration_migration")[0]["payload"]["from"] == "3.3.0"
    assert store.read(USER)["revision"] == state_row["revision"]


@pytest.mark.parametrize("exposure", ("POSITION", "PENDING"))
def test_open_exposure_postpones_the_migration_and_keeps_its_own_rules(store, exposure):
    config = legacy_state(store)
    shared = {"user_id": USER, "token": "held", "symbol": "SYNTHETIC", "quantity": 25}
    row = (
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
        db.add(row)
    state_row = store.read(USER)
    assert state_row["configuration_id"] == config.version_id
    assert state_row["configuration"]["strategy_version"] == "3.3.0"
    assert state_row["state"] == "PAUSED"
    with pytest.raises(StateConflict):
        store.change(USER, state_row["revision"], configuration=StrategyConfig())
    with store.sessions.begin() as db:
        db.query(type(row)).filter_by(user_id=USER).delete()
    assert store.read(USER)["configuration"]["strategy_version"] == "3.7.0"
