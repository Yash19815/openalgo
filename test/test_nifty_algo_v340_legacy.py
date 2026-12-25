"""Stored 3.1.0, 3.2.0 and 3.3.0 records keep their identity and their decisions.

Every digest below was recorded by running this file's own helpers on the 3.3.0
release, before strategy 3.4.0 existed. They are evidence, not expectations
derived from the current code: never regenerate one to make a test pass.
"""

from datetime import timedelta
from hashlib import sha256
from json import dumps

import pytest

from services.nifty_algo import execution_replay as replay
from services.nifty_algo.config import StrategyConfig
from services.nifty_algo.fees import configured_total, estimate_metadata
from services.nifty_algo.models import PCR
from services.nifty_algo.signal_engine import Rules
from test.nifty_v340_fixtures import SIGNAL_AT, TOKEN, signal_bars
from test.test_nifty_algo_execution_completion import splits, tape, warmed_frame
from test.test_nifty_algo_paper_executor import NOW

VERSIONS = ("3.1.0", "3.2.0", "3.3.0")
IDENTITY = {
    "3.1.0": "28cc4f4db8733bc8abcdee3d8dc440f884321257d04c65d662b1deb87a6ea39b",
    "3.2.0": "e7b3243447672bc3be091b1966ef5896a7d6e37840837ca39a3dd1cd94c706db",
    "3.3.0": "08c57f4f1873cd3b1642981e1b92239468c74cd7ac1a89b95b8218580b7926b8",
}
CUSTOM_IDENTITY = {
    "3.1.0": "2c34c1f370d09e27c6ba82dd77c5d244d1acada06a11e6ce28e13df52e4450ac",
    "3.2.0": "94f81a98e70a55db5857d8d045cf59a64c012dbbbf159f18d36a9728aabeca8a",
    "3.3.0": "7fa9cff0e6262a2b46070289e5524dddce0ef84cd19e9d7f1e6e01a1c1366b89",
}
DUMP = {
    "3.1.0": "8d2ce497f6294fd35154df3e3f3028b11f68e36d51650a06beecd4dc51fad366",
    "3.2.0": "5b4deb1008c061a388a76c3e9ad9c2b649f457755ef424f6787e0ad0a59e6971",
    "3.3.0": "ea50599d776301da0e5b66f1e2ed6f91d2a8c7d436a29f9748a42b8864830b69",
}
DECISIONS = {
    "3.1.0": "68cffb540a21197430adefb1ca7ccb8638a86f9416acf3ec024ccb7946e23619",
    "3.2.0": "d3fe5884ac49ce7e809400e551588b9d5dcb521db4ae8477e260491fc167a482",
    "3.3.0": "1b5e54e9b823abcb453ef243e8ad0a10ab74973c4b12f369fdeb2442199c2011",
}
FEES = {
    "3.1.0": (["28.2575", "32.7200"], "configured-legacy-v1"),
    "3.2.0": (["28.2575", "32.7200"], "configured-legacy-v1"),
    "3.3.0": (["26.9783", "38.0033"], "configured-nse-options-2026-04-estimate-v1"),
}

REPLAYS = {
    "3.1.0": "85b28b237b56cbf64b4a52ed70da2f50ce3750c28c20d3d0dc18a02162498d30",
    "3.2.0": "fee70d96df75640ca83a9b0865fd9c9e1b56320c8936a91879268d26d2a9f738",
    "3.3.0": "34d1b8fc56c957d216efd4453b2c41f4345866839bf6d668bcf1a852008fc17c",
}


def digest(value):
    return sha256(dumps(value, sort_keys=True).encode()).hexdigest()


def reading(value, at):
    return PCR(value=value, kind="OI", scope="LEGACY", source_time=at, coverage=1, verified=True)


def decisions(version):
    """Both sides, every PCR boundary, a fresh and a stale quote-time reading."""
    config = StrategyConfig(strategy_version=version)
    rows = []
    for direction in (1, -1):
        for offset in (-30, 0, 15):
            now = SIGNAL_AT + timedelta(minutes=offset)
            entries, higher = signal_bars(direction, now)
            for value in (0.99, 1.0, 1.49, 1.5):
                for age in (0, 90, 91):
                    pcr = reading(value, now - timedelta(seconds=age))
                    rows.append(
                        Rules().evaluate(
                            entries, higher, pcr, now, config, config.version_id, TOKEN
                        )
                    )
    return rows


@pytest.mark.parametrize("version", VERSIONS)
def test_legacy_identity_and_stored_document_are_unchanged(version):
    config = StrategyConfig(strategy_version=version)
    assert config.version_id == IDENTITY[version]
    assert sha256(config.model_dump_json().encode()).hexdigest() == DUMP[version]
    stored = config.model_dump(mode="json")
    assert StrategyConfig.model_validate(stored).version_id == IDENTITY[version]
    assert StrategyConfig.model_validate(stored).model_dump(mode="json") == stored
    custom = StrategyConfig(
        strategy_version=version,
        macd_zero_required=True,
        previous_candle_break=True,
        entry_before="14:00",
        selector_weights=("20", "20", "20", "20", "20"),
    )
    assert custom.version_id == CUSTOM_IDENTITY[version]


@pytest.mark.parametrize("version", VERSIONS)
def test_legacy_decisions_are_unchanged(version):
    rows = decisions(version)
    # The evidence covers approved entries on both sides, not only refusals.
    assert {row["side"] for row in rows if row["eligible"]} == {"CE", "PE"}
    assert digest(rows) == DECISIONS[version]


@pytest.mark.parametrize("version", VERSIONS)
def test_legacy_charges_are_unchanged(version):
    config = StrategyConfig(strategy_version=version)
    totals = [str(configured_total(side, 100, 75, config)) for side in ("BUY", "SELL")]
    assert (totals, estimate_metadata(config)["method"]) == FEES[version]


def legacy_replay(version):
    config = StrategyConfig(strategy_version=version).model_dump(mode="json")
    frame = warmed_frame()
    # State the recorded evidence here, so a change to the shared fixture for the
    # current version cannot move what a legacy recording contained.
    frame["payload"]["configuration_id"] = IDENTITY[version]
    frame["payload"]["pcr"] = reading(2, NOW).model_dump(mode="json") | {
        "source_time": NOW.isoformat()
    }
    frame["payload"]["pcr_available_at"] = NOW.isoformat()
    for bar in frame["payload"]["minute_bars"]:
        bar["volume"] = 1000
    return replay.compare([frame, *tape()[1:]], config, config, splits())


@pytest.mark.parametrize("version", VERSIONS)
def test_legacy_recordings_replay_to_the_same_result(version):
    result = legacy_replay(version)
    assert result["variants"][1]["splits"][0]["performance"]["trades"] == 1
    assert result["sha256"] == REPLAYS[version]
