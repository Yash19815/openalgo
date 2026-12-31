"""Strategy 3.5.0 ten-minute PCR readings. Fake quotes and a fixed clock only."""

import threading
from datetime import timedelta

import pytest

from database.nifty_algo_db import NiftyOrder, NiftyPosition, NiftyState
from services.nifty_algo.config import (
    CURRENT_STRATEGY_VERSION,
    LEGACY_STRATEGY_VERSIONS,
    StrategyConfig,
    migrate_configuration,
)
from services.nifty_algo.fees import configured_total, estimate_metadata
from services.nifty_algo.pcr_schedule import read, status, usable
from test import test_nifty_algo_v340_pcr as pcr_tests
from test.nifty_v340_fixtures import SIGNAL_AT
from test.test_nifty_algo_paper_executor import USER
from test.test_nifty_algo_v340_legacy import digest
from test.test_nifty_algo_v340_pcr import build, ist, readings, value_at
from test.test_nifty_algo_v340_rules import WHOLE, evaluate, scheduled

# The same fixtures, without importing names that every test argument would shadow.
feature_store, store = pcr_tests.feature_store, pcr_tests.store

CONFIG = StrategyConfig()
HOURLY = StrategyConfig(strategy_version="3.4.0")
SLOTS = [f"{m // 60:02d}:{m % 60:02d}" for m in range(9 * 60 + 30, 14 * 60 + 41, 10)]

# Recorded on the 3.4.0 release, before 3.5.0 existed. Never regenerate these.
IDENTITY_340 = "dd2acdc602163ea8239d30966857b5ca91ca7661d764c8b623b12769fbaa48fc"
CUSTOM_340 = "768589780c0d49d9ec8dff8cb8f715341222352a38b842ce8429edeb0c6daacd"
DECISIONS_340 = "605fc4e6916c90d91b15b0f036f14e75ad313ab2ff9ed1f44c599606bdf38add"


def hhmm(at):
    return at.astimezone(pcr_tests.IST).strftime("%H:%M")


def session(store, config):
    """Poll every five seconds from before the open to after the close."""
    schedule, clock, quotes = build(store, ist(9, 15))
    while clock.at < ist(15, 41):
        schedule.refresh(config)
        clock.at += timedelta(seconds=5)
    return [hhmm(at) for at in quotes.started]


def test_the_current_version_and_3_4_0_are_not_websocket_versions():
    assert CONFIG.strategy_version == CURRENT_STRATEGY_VERSION == "3.7.0"
    assert LEGACY_STRATEGY_VERSIONS == ("3.1.0", "3.2.0", "3.3.0")


# Slots ----------------------------------------------------------------------


def test_each_of_the_32_slots_is_fetched_once(store):
    assert len(SLOTS) == 32
    assert session(store, CONFIG) == SLOTS


def test_3_4_0_still_reads_hourly(store):
    assert session(store, HOURLY) == ["09:30", "10:30", "11:30", "12:30", "13:30", "14:30"]


def test_a_mid_session_start_reads_the_current_slot_at_once(store):
    schedule, clock, quotes = build(store, ist(11, 47))
    assert schedule.refresh(CONFIG)["slot"] == "2026-11-19T11:40:00+05:30"
    clock.at = ist(11, 49, 59)
    assert schedule.refresh(CONFIG) is None and len(quotes.calls) == 1


# Validity -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("config", "slot", "end"),
    (
        (CONFIG, (10, 30), (10, 50)),
        (CONFIG, (14, 30), (14, 50)),
        (CONFIG, (14, 40), (14, 45)),
        (HOURLY, (10, 30), (11, 45)),
        (HOURLY, (14, 30), (14, 45)),
    ),
)
def test_a_reading_lasts_until_the_grace_after_the_next_slot(store, config, slot, end):
    schedule, _, _ = build(store, ist(*slot))
    schedule.refresh(config)
    assert value_at(store, ist(*end) - timedelta(seconds=1), config) == 1.5
    assert value_at(store, ist(*end), config) is None


def test_the_last_reading_follows_an_earlier_entry_cutoff(store):
    config = StrategyConfig(entry_before="14:42")
    schedule, _, _ = build(store, ist(14, 40))
    schedule.refresh(config)
    assert value_at(store, ist(14, 41, 59), config) == 1.5
    assert value_at(store, ist(14, 42), config) is None


def test_a_reading_never_crosses_a_trading_day(store):
    schedule, _, _ = build(store, ist(14, 40))
    schedule.refresh(CONFIG)
    assert value_at(store, ist(9, 30, day=20)) is None


def test_a_failed_slot_falls_back_to_the_previous_reading_then_expires(store):
    schedule, clock, quotes = build(store, ist(10, 30))
    schedule.refresh(CONFIG)
    clock.at, quotes.failing = ist(10, 40), True
    schedule.refresh(CONFIG)
    assert value_at(store, ist(10, 49, 59)) == 1.5
    result = read(store, USER, CONFIG, ist(10, 50))
    assert result["pcr"] is None and result["reason"] == "PCR_READING_DUE"
    clock.at = ist(10, 50)
    schedule.refresh(CONFIG)
    result = read(store, USER, CONFIG, ist(10, 51))
    assert result["pcr"] is None and result["reason"] == "PCR_QUOTES_UNAVAILABLE"


def test_a_ten_minute_reading_never_serves_the_hourly_version(store):
    schedule, clock, _ = build(store, ist(10, 40))
    schedule.refresh(CONFIG)
    reading = read(store, USER, CONFIG, clock.at)["pcr"]
    assert usable(reading, clock.at, CONFIG)
    assert not usable(reading, clock.at, HOURLY)
    assert read(store, USER, HOURLY, clock.at)["pcr"] is None


def test_an_assessment_uses_the_last_finished_reading_while_a_fetch_is_running(store):
    schedule, clock, quotes = build(store, ist(10, 30))
    schedule.refresh(CONFIG)
    entered, release = threading.Event(), threading.Event()

    def slow(results):
        entered.set()
        assert release.wait(20)
        return results

    quotes.edit, clock.at = slow, ist(10, 40)
    worker = threading.Thread(target=schedule.refresh, args=(CONFIG,))
    worker.start()
    try:
        assert entered.wait(10)
        # Returns at once although the 10:40 fetch is still blocked.
        assert read(store, USER, CONFIG, ist(10, 40, 30))["slot"] == ("2026-11-19T10:30:00+05:30")
    finally:
        release.set()
        worker.join(10)
    assert len(readings(store)) == 2


def test_status_counts_to_the_next_ten_minute_slot(store):
    schedule, _, _ = build(store, ist(10, 30))
    schedule.refresh(CONFIG)
    result = status(store, USER, CONFIG, ist(10, 35), monitoring=True)
    assert result["value"] == 1.5 and result["reason"] is None
    assert result["next_reading_at"] == "2026-11-19T10:40:00+05:30"


def test_status_of_a_held_3_4_0_record_says_the_update_is_pending(store):
    result = status(store, USER, HOURLY, ist(10, 0), monitoring=True)
    assert result["reason"] == "PCR_STRATEGY_UPDATE_PENDING"


# Stored 3.4.0 records -------------------------------------------------------


def test_stored_3_4_0_identity_and_charges_are_unchanged():
    custom = StrategyConfig(
        strategy_version="3.4.0", adx_min=30, pcr_kind="VOLUME", entry_before="14:00"
    )
    assert HOURLY.version_id == IDENTITY_340
    assert custom.version_id == CUSTOM_340
    totals = [str(configured_total(side, 100, 75, HOURLY)) for side in ("BUY", "SELL")]
    assert totals == ["26.9783", "38.0033"]
    assert estimate_metadata(HOURLY)["method"] == "configured-nse-options-2026-04-estimate-v1"


def test_stored_3_4_0_decisions_are_unchanged():
    slot = SIGNAL_AT - timedelta(minutes=30)  # The hourly 09:30 IST reading.
    taken = slot + timedelta(seconds=20)
    rows = [
        evaluate(
            direction,
            pcr=scheduled(value, slot=slot, source_time=taken, scope=WHOLE),
            config=HOURLY,
            now=SIGNAL_AT + timedelta(minutes=offset),
        )
        for direction in (1, -1)
        for offset in (0, 15, 44, 45, 46)
        for value in (0.99, 1.0, 1.49, 1.5)
    ]
    assert sum(row["eligible"] for row in rows) == 6
    assert digest(rows) == DECISIONS_340


# Migration ------------------------------------------------------------------


def saved_340():
    return StrategyConfig(
        strategy_version="3.4.0",
        macd_zero_required=False,
        previous_candle_break=False,
        volume_confirmation=False,
        volume_lookback=7,
        atr_period=10,
        atr_multiplier=3,
        adx_min=30,
        pcr_kind="VOLUME",
        max_lots=2,
    )


def test_migration_from_3_4_0_keeps_every_user_setting_but_the_old_macd_maximum():
    saved = saved_340().model_dump(mode="json")
    migrated = migrate_configuration(saved).model_dump(mode="json")
    assert migrated == saved | {
        "strategy_version": "3.7.0",
        "crossover_freshness": None,
        "pcr_strike_window": 4,
    }


def account_340(store):
    store.read(USER)
    config = saved_340()
    with store.sessions.begin() as db:
        row = db.get(NiftyState, USER)
        row.configuration = config.model_dump(mode="json")
        row.configuration_id, row.state = config.version_id, "RUNNING"
    return config


def test_a_flat_3_4_0_account_migrates_once(store):
    account_340(store)
    row = store.read(USER)
    assert row["state"] == "PAUSED"
    assert row["configuration"]["strategy_version"] == "3.7.0"
    assert row["configuration"]["volume_lookback"] == 7
    assert store.events(USER, kind="configuration_migration")[0]["payload"]["from"] == "3.4.0"
    assert store.read(USER)["revision"] == row["revision"]


@pytest.mark.parametrize("exposure", ("POSITION", "PENDING"))
def test_open_exposure_postpones_the_3_4_0_migration(store, exposure):
    config = account_340(store)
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
    assert row["configuration_id"] == config.version_id
    assert row["configuration"]["strategy_version"] == "3.4.0"
    with store.sessions.begin() as db:
        db.query(type(record)).filter_by(user_id=USER).delete()
    assert store.read(USER)["configuration"]["strategy_version"] == "3.7.0"
