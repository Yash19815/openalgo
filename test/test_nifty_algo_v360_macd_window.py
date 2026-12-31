"""Strategy 3.6.0: a MACD crossover has no maximum age unless the trader sets one.

``crossover_freshness`` is null by default, meaning no limit; 0 to 20 is a maximum
age. No other rule changes. The age cases run the real indicator on deterministic
candles; nothing there is patched.
"""

import json
from datetime import timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from database.nifty_algo_db import NiftyOrder, NiftyPosition, NiftyState
from services.nifty_algo import execution_replay as replay
from services.nifty_algo import signal_engine
from services.nifty_algo.confidence_comparison import POLICIES, compare_strength
from services.nifty_algo.config import (
    CURRENT_STRATEGY_VERSION,
    LEGACY_STRATEGY_VERSIONS,
    StrategyConfig,
    active_configuration,
    migrate_configuration,
)
from services.nifty_algo.fees import configured_total, estimate_metadata
from services.nifty_algo.pcr_schedule import _timetable, status
from test import test_nifty_algo_v340_pcr as pcr_tests
from test.nifty_v340_fixtures import SIGNAL_AT
from test.test_nifty_algo_execution_completion import confirmed_frame, splits, tape
from test.test_nifty_algo_macd_window import case_bars, evaluate, legacy_record, macd_gate, walk
from test.test_nifty_algo_paper_executor import USER
from test.test_nifty_algo_v340_legacy import digest
from test.test_nifty_algo_v340_pcr import ist
from test.test_nifty_algo_v340_rules import WHOLE, scheduled
from test.test_nifty_algo_v340_rules import evaluate as evaluate_signal
from test.test_nifty_algo_v350_pcr import SLOTS, session

# The same fixtures, without importing names that every test argument would shadow.
feature_store, store = pcr_tests.feature_store, pcr_tests.store

BOTH = pytest.mark.parametrize("direction", (1, -1), ids=("CE", "PE"))
# The candle of trend_bars on which the real MACD reports age 0.
CROSSOVER_AT = 118
OLDER = ("3.1.0", "3.2.0", "3.3.0", "3.4.0", "3.5.0")

# Recorded by running this file's own helpers on the 3.5.0 release, before 3.6.0
# existed. They are evidence, not expectations: never regenerate them.
IDENTITY = {
    "3.1.0": "28cc4f4db8733bc8abcdee3d8dc440f884321257d04c65d662b1deb87a6ea39b",
    "3.2.0": "e7b3243447672bc3be091b1966ef5896a7d6e37840837ca39a3dd1cd94c706db",
    "3.3.0": "08c57f4f1873cd3b1642981e1b92239468c74cd7ac1a89b95b8218580b7926b8",
    "3.4.0": "dd2acdc602163ea8239d30966857b5ca91ca7661d764c8b623b12769fbaa48fc",
    "3.5.0": "f30dd4b7959ec2a7f2f1bf2fdc1ecc343eb4a5bac521553cd41876533182bcaa",
}
CUSTOM_IDENTITY = {
    "3.1.0": "5c268a78b9f4db0c4ed605ea7c2ba43196e4917ac85db8e4cb5fd3d716e5f190",
    "3.2.0": "fcc72eac6d92129115268cf1a99c2c31d4cde5e66e64feaccf7612f9b3c102e1",
    "3.3.0": "43e1f641ebb5b22769026e9d00c0f20631a9e6224071ca7c1fb7a5c74c799f00",
    "3.4.0": "f02ffef94c5b3b484f7cfbb5682fa104ea64796fc2ce4c9d4758dff635159638",
    "3.5.0": "fde34a8ec80c8b3b4832b4b5ba904dce7f3478584cd596a8ebe1ec80fb67f4a0",
}
DECISIONS = {
    "3.4.0": "d5f03b612e0d90d5888262c7a82d24c5fd6c150cd38fb7d70ecc42570233a4a9",
    "3.5.0": "7ace913d9585acfaca9b0077007b6063e50348550b75ba39ef5699dbb8a61c64",
}
REPLAYS = {
    "3.4.0": "8f3deea2aede15308e524ad23c300bc38323f01d20badcab18f634b420be79b9",
    "3.5.0": "aea3c6a31bad5e9a13eff59128f2633222ffd0c5917f77c001160c6afc5fe26a",
}


def crossover_age(monkeypatch, age):
    """The real MACD of the signal candles, with only the crossover age replaced."""
    real = signal_engine.macd

    def aged(*args):
        rows = real(*args)
        if rows[-1]:
            rows[-1] = rows[-1] | {"cross_age": age}
        return rows

    monkeypatch.setattr(signal_engine, "macd", aged)


def custom(version):
    return StrategyConfig(
        strategy_version=version,
        crossover_freshness=1,
        adx_min=30,
        macd_zero_required=False,
        entry_before="14:00",
    )


def reading(version, value):
    """The latest reading of that version's own timetable: 09:30 or 09:50 IST."""
    slot = SIGNAL_AT - timedelta(minutes=30 if version == "3.4.0" else 10)
    return scheduled(value, slot=slot, source_time=slot + timedelta(seconds=20), scope=WHOLE)


def decisions(monkeypatch, version):
    """Both sides, every PCR boundary and every crossover age around the old window."""
    config, rows = StrategyConfig(strategy_version=version), []
    for age in range(7):
        with monkeypatch.context() as patch:
            crossover_age(patch, age)
            rows += [
                evaluate_signal(direction, pcr=reading(version, value), config=config)
                for direction in (1, -1)
                for value in (0.99, 1.0, 1.49, 1.5)
            ]
    return rows


def replayed(version):
    config = StrategyConfig(strategy_version=version).model_dump(mode="json")
    slot = ist(9, 30) if version == "3.4.0" else ist(10, 20)
    completed = (slot + timedelta(minutes=1)).isoformat()
    frame = confirmed_frame()
    frame["payload"]["configuration_id"] = IDENTITY[version]
    frame["payload"]["pcr"].update(
        slot=slot.isoformat(),
        source_time=completed,
        scope="NIFTY:NFO:2026-12-01:ALL_LISTED_STRIKES",
    )
    frame["payload"]["pcr_available_at"] = completed
    return replay.compare([frame, *tape()[1:]], config, config, splits())


# The rule -------------------------------------------------------------------


@pytest.mark.parametrize("version", ("3.6.0", CURRENT_STRATEGY_VERSION))
def test_3_6_0_and_later_have_no_age_limit(version):
    config = StrategyConfig(strategy_version=version)
    assert config.crossover_freshness is None
    # 3.4.0 and later are not websocket-PCR versions.
    assert LEGACY_STRATEGY_VERSIONS == ("3.1.0", "3.2.0", "3.3.0")


def trend_bars(direction, age):
    """A trend that pauses and then accelerates, cut ``age`` candles after its crossover."""
    count = CROSSOVER_AT + age + 1
    moves = [
        3 * i if i < 100 else 300 if i < 110 else 300 + (i - 109) ** 2 * 0.4 for i in range(count)
    ]
    closes = [22000 + direction * move for move in moves]
    return [
        bar.model_copy(
            update={
                "open": opening,
                "close": close,
                "high": max(opening, close) + 2,
                "low": min(opening, close) - 2,
            }
        )
        for bar, opening, close in zip(
            walk(0, count), [closes[0], *closes[:-1]], closes, strict=True
        )
    ]


@BOTH
@pytest.mark.parametrize("age", (0, 6, 20, 42))
def test_a_crossover_of_any_real_age_passes(age, direction):
    bars, config = trend_bars(direction, age), StrategyConfig()
    result = evaluate(bars, bars[-1].end, config)
    actual = result["snapshot"]["macd"]
    assert actual["cross_age"] == age and actual["cross_direction"] == direction
    assert actual["histogram"] * direction > 0 and actual["line"] * direction > 0
    assert result["snapshot"]["supertrend"]["direction"] == direction
    assert macd_gate(result) == "PASS"


@BOTH
@pytest.mark.parametrize("age", (0, 42))
@pytest.mark.parametrize(
    ("wrong", "zero_required", "gate"),
    (
        ("cross_direction", True, "FAIL"),
        ("histogram", True, "FAIL"),
        ("line", True, "FAIL"),
        ("cross_direction", False, "FAIL"),
        ("histogram", False, "FAIL"),
        ("line", False, "PASS"),
    ),
)
def test_without_a_limit_the_other_macd_conditions_still_decide(
    monkeypatch, wrong, zero_required, gate, age, direction
):
    bars = trend_bars(direction, age)
    config = StrategyConfig(macd_zero_required=zero_required)
    real = signal_engine.snapshot(bars, config)
    assert macd_gate(evaluate(bars, bars[-1].end, config)) == "PASS"
    altered = real | {"macd": real["macd"] | {wrong: -real["macd"][wrong]}}
    monkeypatch.setattr(signal_engine, "snapshot", lambda b, c: altered if b else {})
    assert macd_gate(evaluate(bars, bars[-1].end, config)) == gate


def test_without_a_limit_a_missing_crossover_still_fails(monkeypatch):
    bars, config = trend_bars(1, 0), StrategyConfig()
    crossover_age(monkeypatch, None)
    assert macd_gate(evaluate(bars, bars[-1].end, config)) == "FAIL"


@BOTH
@pytest.mark.parametrize(("age", "gate"), ((0, "PASS"), (5, "PASS"), (6, "FAIL")))
def test_a_number_works_as_a_maximum_age(age, gate, direction):
    bars, config = case_bars(age, direction), StrategyConfig(crossover_freshness=5)
    result = evaluate(bars, bars[-1].end, config)
    assert result["snapshot"]["macd"]["cross_age"] == age
    assert macd_gate(result) == gate


@pytest.mark.parametrize("version", OLDER)
def test_older_versions_refuse_a_missing_limit(version):
    with pytest.raises(ValidationError) as refused:
        StrategyConfig(strategy_version=version, crossover_freshness=None)
    assert [e["loc"] for e in refused.value.errors()] == [("crossover_freshness",)]


@pytest.mark.parametrize("version", ("3.2.0", "3.3.0", "3.4.0", "3.5.0"))
def test_older_versions_keep_their_maximum_of_two(version):
    assert StrategyConfig(strategy_version=version, crossover_freshness=2)
    with pytest.raises(ValidationError) as refused:
        StrategyConfig(strategy_version=version, crossover_freshness=3)
    assert [e["loc"] for e in refused.value.errors()] == [("crossover_freshness",)]


def test_3_1_0_keeps_its_own_range():
    assert StrategyConfig(
        strategy_version="3.1.0", confidence_method="five-indicator-v1", crossover_freshness=20
    )


def test_3_6_0_allows_no_limit_or_zero_to_twenty():
    for allowed in (None, *range(21)):
        config = StrategyConfig(crossover_freshness=allowed)
        assert active_configuration(config).crossover_freshness == allowed
    for outside in (21, -1, 2.5):
        with pytest.raises(ValidationError) as refused:
            StrategyConfig(crossover_freshness=outside)
        assert [e["loc"] for e in refused.value.errors()] == [("crossover_freshness",)]


# Strength -------------------------------------------------------------------


@BOTH
def test_an_entry_at_age_42_has_a_valid_strength_score(monkeypatch, direction):
    results = {}
    for age in (0, 2, 3, 42):
        with monkeypatch.context() as patch:
            crossover_age(patch, age)
            results[age] = evaluate_signal(direction)
    assert all(result["eligible"] for result in results.values())
    confidence = results[42]["confidence"]
    assert confidence["method"] == "five-indicator-v2-pinned"
    assert confidence["normalization"]["macd_recency_denominator"] == 3
    assert 0 <= confidence["score"] <= 100
    assert Decimal("0.10") <= Decimal(confidence["target_fraction"]) <= Decimal("0.15")
    points = {age: r["confidence"]["contributions"]["macd"]["points"] for age, r in results.items()}
    # Recency is worth 10 points at age 0 and nothing, never less, from age 3.
    assert points[42] == points[3] >= 0
    assert points[0] - points[42] == pytest.approx(10)
    assert points[2] - points[42] == pytest.approx(10 / 3)


@pytest.mark.parametrize("policy", POLICIES)
@pytest.mark.parametrize("age", (0, 42))
def test_every_offline_strength_proposal_accepts_no_limit(policy, age):
    trend = {"atr": 10.0, "duration": 10, "distance": 20.0, "direction": 1}
    snap = {
        "supertrend": trend,
        "macd": {"cross_age": age, "histogram": 1.0},
        "adx": {"adx": 40.0},
        "price": 100.0,
        "vwap": 100.0,
    }
    config = StrategyConfig()
    result = compare_strength(snap, {"supertrend": trend}, scheduled(2), 1, config, policy)
    assert 0 <= result["score"] <= 100


# Saving, reloading and replaying --------------------------------------------


def test_no_limit_survives_saving_and_reloading(store):
    config = StrategyConfig(adx_min=30)
    first = store.read(USER)
    store.change(USER, first["revision"], configuration=config)
    row = store.read(USER)
    assert row["configuration"]["crossover_freshness"] is None
    assert row["configuration_id"] == config.version_id
    reloaded = active_configuration(json.loads(json.dumps(row["configuration"])))
    assert reloaded == config and reloaded.version_id == config.version_id
    assert store.read(USER)["revision"] == row["revision"]


@pytest.mark.parametrize(("limit", "trades"), ((None, 1), (5, 0)))
def test_a_3_6_0_recording_replays_with_an_old_crossover(monkeypatch, limit, trades):
    config = StrategyConfig(crossover_freshness=limit)
    document = json.loads(config.model_dump_json())
    frame = confirmed_frame()
    frame["payload"]["configuration_id"] = config.version_id
    events = [frame, *tape()[1:]]
    crossover_age(monkeypatch, 42)
    result = replay.compare(events, document, document, splits())
    split = result["variants"][1]["splits"][0]
    assert ((split["performance"] or {}).get("trades") or 0) == trades
    assert result == replay.compare(events, document, document, splits())


def test_a_comparison_may_set_a_limit_against_a_baseline_without_one():
    limited = StrategyConfig(crossover_freshness=5)
    assert replay.research_configuration(StrategyConfig(), limited) == limited


# PCR timing -----------------------------------------------------------------


def test_3_6_0_keeps_the_3_5_0_pcr_timetable():
    previous = StrategyConfig(strategy_version="3.5.0")
    assert _timetable(StrategyConfig()) == _timetable(previous)


@pytest.mark.parametrize("version", ("3.5.0", "3.6.0"))
def test_both_versions_read_the_same_32_slots(store, version):
    assert session(store, StrategyConfig(strategy_version=version)) == SLOTS


def test_status_of_a_held_3_5_0_record_says_the_update_is_pending(store):
    held = StrategyConfig(strategy_version="3.5.0")
    result = status(store, USER, held, ist(10, 0), monitoring=True)
    assert result["reason"] == "PCR_STRATEGY_UPDATE_PENDING"


# Stored records -------------------------------------------------------------


@pytest.mark.parametrize("version", OLDER)
def test_older_identities_are_unchanged(version):
    config = StrategyConfig(strategy_version=version)
    assert config.version_id == IDENTITY[version]
    assert custom(version).version_id == CUSTOM_IDENTITY[version]
    stored = config.model_dump(mode="json")
    assert StrategyConfig.model_validate(stored).model_dump(mode="json") == stored


@pytest.mark.parametrize("version", OLDER)
def test_an_older_record_without_the_setting_still_means_two(version):
    sparse = StrategyConfig(strategy_version=version).model_dump(mode="json")
    del sparse["crossover_freshness"]
    for record in ({"strategy_version": version}, sparse):
        before = dict(record)
        config = StrategyConfig.model_validate(record)
        assert config.crossover_freshness == 2
        assert config.version_id == IDENTITY[version]
        assert record == before


@pytest.mark.parametrize("version", ("3.4.0", "3.5.0"))
def test_stored_decisions_and_charges_are_unchanged(monkeypatch, version):
    rows = decisions(monkeypatch, version)
    # Ages 0, 1 and 2 on both sides at the three PCR values each side accepts.
    assert sum(row["eligible"] for row in rows) == 18
    assert digest(rows) == DECISIONS[version]
    config = StrategyConfig(strategy_version=version)
    totals = [str(configured_total(side, 100, 75, config)) for side in ("BUY", "SELL")]
    assert totals == ["26.9783", "38.0033"]
    assert estimate_metadata(config)["method"] == "configured-nse-options-2026-04-estimate-v1"


@pytest.mark.parametrize("version", ("3.4.0", "3.5.0"))
def test_stored_recordings_replay_to_the_same_result(version):
    result = replayed(version)
    assert result["variants"][1]["splits"][0]["performance"]["trades"] == 1
    assert result["sha256"] == REPLAYS[version]


# Migration ------------------------------------------------------------------


def saved(version="3.5.0", **changes):
    return StrategyConfig(
        **{
            "strategy_version": version,
            "macd_zero_required": False,
            "previous_candle_break": False,
            "volume_confirmation": False,
            "volume_lookback": 7,
            "atr_period": 10,
            "atr_multiplier": 3,
            "adx_min": 30,
            "pcr_kind": "VOLUME",
            "max_lots": 2,
        }
        | changes
    )


@pytest.mark.parametrize("zero_required", (False, True))
@pytest.mark.parametrize(("freshness", "expected"), ((0, 0), (1, 1), (2, None)))
@pytest.mark.parametrize("version", ("3.4.0", "3.5.0"))
def test_migration_removes_only_the_old_maximum(version, freshness, expected, zero_required):
    record = saved(
        version, crossover_freshness=freshness, macd_zero_required=zero_required
    ).model_dump(mode="json")
    migrated = migrate_configuration(record).model_dump(mode="json")
    assert migrated == record | {
        "strategy_version": "3.7.0",
        "crossover_freshness": expected,
        "pcr_strike_window": 4,
    }


@pytest.mark.parametrize(
    ("version", "freshness", "expected"),
    (
        ("3.3.0", 0, 0),
        ("3.3.0", 1, 1),
        ("3.3.0", 2, None),
        ("3.2.0", 0, 0),
        ("3.2.0", 1, 1),
        ("3.2.0", 2, None),
        ("3.1.0", 0, 0),
        ("3.1.0", 1, 1),
        ("3.1.0", 2, None),
        # 3.1.0 admitted wider windows. They lose their limit too.
        ("3.1.0", 3, None),
        ("3.1.0", 20, None),
        ("1.0.0", 1, 1),
        ("1.0.0", 3, None),
    ),
)
def test_older_versions_migrate_by_the_same_rule(version, freshness, expected):
    record = legacy_record(freshness, strategy_version=version, atr_period=17)
    if version == "3.3.0":
        record["confidence_method"] = "five-indicator-v2-pinned"
    migrated = migrate_configuration(record)
    assert migrated.strategy_version == "3.7.0"
    assert migrated.crossover_freshness == expected
    assert migrated.atr_period == 17


@pytest.mark.parametrize("version", ("1.0.0", *OLDER))
def test_a_record_without_the_setting_migrates_to_the_new_default(version):
    assert migrate_configuration({"strategy_version": version}).crossover_freshness is None


@pytest.mark.parametrize("version", ("3.3.0", "3.4.0", "3.5.0"))
def test_migration_refuses_a_null_the_old_version_never_allowed(version):
    record = saved(version, volume_lookback=20).model_dump(mode="json")
    with pytest.raises(ValueError):
        migrate_configuration(record | {"crossover_freshness": None})


@pytest.mark.parametrize("limit", (None, 0, 2, 20))
def test_a_limit_chosen_in_3_6_0_is_kept(limit):
    chosen = StrategyConfig(strategy_version="3.6.0", crossover_freshness=limit)
    migrated = migrate_configuration(chosen.model_dump(mode="json"))
    assert migrated.crossover_freshness == limit
    assert migrate_configuration(migrated.model_dump(mode="json")) == migrated


def account(store, config):
    store.read(USER)
    with store.sessions.begin() as db:
        row = db.get(NiftyState, USER)
        row.configuration = config.model_dump(mode="json")
        row.configuration_id, row.state = config.version_id, "RUNNING"


@pytest.mark.parametrize("version", ("3.4.0", "3.5.0"))
def test_a_flat_account_migrates_once_and_stays_paused(store, version):
    account(store, saved(version))
    row = store.read(USER)
    assert row["state"] == "PAUSED"
    assert row["configuration"]["strategy_version"] == "3.7.0"
    assert row["configuration"]["crossover_freshness"] is None
    assert row["configuration"]["macd_zero_required"] is False
    payload = store.events(USER, kind="configuration_migration")[0]["payload"]
    assert (payload["from"], payload["to"]) == (version, "3.7.0")
    assert store.read(USER)["revision"] == row["revision"]


@pytest.mark.parametrize("exposure", ("POSITION", "PENDING"))
def test_open_exposure_postpones_the_3_5_0_migration(store, exposure):
    config = saved()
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
    assert row["configuration"]["strategy_version"] == "3.5.0"
    with store.sessions.begin() as db:
        db.query(type(record)).filter_by(user_id=USER).delete()
    row = store.read(USER)
    assert row["state"] == "PAUSED"
    assert row["configuration"]["strategy_version"] == "3.7.0"
