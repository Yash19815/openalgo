"""Strategy 3.7.0: the put-call ratio counts the strikes near the money only.

The ATM strike and ``pcr_strike_window`` listed strikes on each side, chosen for
each reading from the index price of the same REST reply. The whole-chain ratio is
kept beside it as information. Fake quotes and a fixed clock only.
"""

from datetime import timedelta

import pytest
from pydantic import ValidationError

from services.nifty_algo.config import StrategyConfig, active_configuration
from services.nifty_algo.pcr_schedule import read, status, usable
from test import test_nifty_algo_v340_pcr as pcr_tests
from test.nifty_v340_fixtures import SIGNAL_AT
from test.test_nifty_algo_paper_executor import USER
from test.test_nifty_algo_v340_pcr import build, failures, ist, readings, rows, value_at
from test.test_nifty_algo_v340_rules import evaluate, state

# The same fixtures, without importing names that every test argument would shadow.
feature_store, store = pcr_tests.feature_store, pcr_tests.store

CONFIG = StrategyConfig()
WHOLE = StrategyConfig(strategy_version="3.6.0")
CHAIN = range(24000, 26001, 50)  # 20 strikes on each side of 25000.
INDEX = {"symbol": "NIFTY", "exchange": "NSE_INDEX"}


def chain(store, at, *, near=(100, 121), far=(1000, 500), strikes=CHAIN, listed=None):
    """A reading over ``strikes``: near is within 200 points of 25000, far is the rest."""
    contracts = rows(strikes) if listed is None else listed
    schedule, clock, quotes = build(store, at, rows=lambda: contracts)

    def oi(side, strike):
        return (near if abs(strike - 25000) <= 200 else far)[side == "PE"]

    quotes.oi = oi
    return schedule, clock, quotes


def taken(store, at=None, config=CONFIG, **changes):
    """The stored payload of one reading, or None with its recorded failure."""
    edit, index = changes.pop("edit", None), changes.pop("index", 25010)
    schedule, clock, quotes = chain(store, at or ist(10, 30), **changes)
    quotes.index = index
    if edit:
        quotes.edit = edit
    return schedule.refresh(config)


def altered(symbol, **change):
    """Replace one row of the reply; no change at all removes it."""

    def edit(results):
        return [
            {**row, **change} if row["symbol"] == symbol else row
            for row in results
            if change or row["symbol"] != symbol
        ]

    return edit


# The rule -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("near", "far", "near_state", "whole_state"),
    (
        ((100, 121), (1000, 500), "PASS", "FAIL"),
        ((100, 66), (500, 1000), "FAIL", "PASS"),
    ),
)
def test_ce_follows_the_ratio_near_the_money(store, near, far, near_state, whole_state):
    at = SIGNAL_AT - timedelta(minutes=10)
    for config, expected in ((CONFIG, near_state), (WHOLE, whole_state)):
        payload = taken(store, at, config, near=near, far=far)
        pcr = read(store, USER, config, SIGNAL_AT)["pcr"]
        assert pcr.value == payload["value"]
        assert state(evaluate(1, pcr=pcr, config=config), "R-PCR") == expected


def test_pe_is_still_blocked_from_one_and_a_half(store):
    at = SIGNAL_AT - timedelta(minutes=10)
    taken(store, at, near=(100, 150), far=(1000, 500))
    pcr = read(store, USER, CONFIG, SIGNAL_AT)["pcr"]
    assert state(evaluate(-1, pcr=pcr), "R-PCR") == "FAIL"


def test_the_strength_score_uses_the_ratio_of_the_rule(store):
    at = SIGNAL_AT - timedelta(minutes=10)
    taken(store, at, near=(100, 200), far=(1000, 500))
    decision = evaluate(1, pcr=read(store, USER, CONFIG, SIGNAL_AT)["pcr"])
    assert decision["eligible"], decision["reasons"]
    # (2 - 1.5) / 1.5: the unchanged formula on the ratio near the money.
    assert decision["confidence"]["contributions"]["pcr"]["normalized"] == 0.33333333


# The setting ----------------------------------------------------------------


@pytest.mark.parametrize("window", (2, 4, 20))
def test_a_window_counts_the_atm_strike_and_that_many_on_each_side(store, window):
    assert CONFIG.pcr_strike_window == 4
    config = active_configuration({"pcr_strike_window": window})
    payload = taken(store, config=config)
    strikes = list(range(25000 - 50 * window, 25001 + 50 * window, 50))
    assert payload["strikes"] == strikes and payload["atm_strike"] == 25000
    assert payload["contracts"] == 2 * len(strikes) == 2 * (2 * window + 1)


@pytest.mark.parametrize("window", (1, 21, 4.5, None, "many"))
def test_a_window_outside_two_to_twenty_is_refused(window):
    with pytest.raises(ValidationError) as refused:
        StrategyConfig(pcr_strike_window=window)
    assert [error["loc"] for error in refused.value.errors()] == [("pcr_strike_window",)]


def test_the_window_is_part_of_the_identity():
    assert StrategyConfig(pcr_strike_window=5).version_id != CONFIG.version_id


# The strikes ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("index", "atm"),
    (
        (25000, 25000),
        (25010.35, 25000),
        (25030, 25050),
        (25025, 25000),  # The lower strike at an exact midpoint.
        (24190, 24200),  # The window ends on the first listed strike.
        (25810, 25800),  # And here on the last.
    ),
)
def test_atm_is_the_listed_strike_nearest_the_index(store, index, atm):
    payload = taken(store, index=index)
    assert (payload["atm_strike"], payload["index_price"]) == (atm, index)
    assert payload["strikes"] == list(range(atm - 200, atm + 201, 50))


def test_the_strikes_are_chosen_again_at_the_next_reading(store):
    schedule, clock, quotes = chain(store, ist(10, 30))
    quotes.index = 25010
    first = schedule.refresh(CONFIG)
    clock.at, quotes.index = ist(10, 35), 25110
    assert schedule.refresh(CONFIG) is None and len(quotes.calls) == 1
    clock.at = ist(10, 40)
    second = schedule.refresh(CONFIG)
    assert (first["atm_strike"], second["atm_strike"]) == (25000, 25100)
    assert second["strikes"] == [strike + 100 for strike in first["strikes"]]
    assert value_at(store, ist(10, 39)) == first["value"]
    assert value_at(store, ist(10, 41)) == second["value"] != first["value"]


# Contents -------------------------------------------------------------------


def test_one_call_fetches_the_index_and_the_whole_chain(store):
    schedule, _, quotes = chain(store, ist(10, 30, 2))
    quotes.index = 25010.35
    payload = schedule.refresh(CONFIG)
    [(symbols, _key)] = quotes.calls
    assert symbols.count(INDEX) == 1 and len(symbols) == 1 + 2 * len(CHAIN)
    # 9 strikes at 100 and 121, the other 32 at 1000 and 500.
    assert (
        payload
        == readings(store)[0]
        == {
            "kind": "OI",
            "pcr_expiry": None,
            "avoid_expiry_day": True,
            "pcr_strike_window": 4,
            "value": 1.21,
            "slot": "2026-11-19T10:30:00+05:30",
            "started_at": ist(10, 30, 2).isoformat(),
            "completed_at": ist(10, 30, 6).isoformat(),
            "expiry": "2026-11-24",
            "scope": "NIFTY:NFO:2026-11-24:ATM_AND_4_STRIKES_EACH_SIDE",
            "contracts": 18,
            "zero_oi_contracts": 0,
            "call_total": 900,
            "put_total": 1089,
            "chain_value": 17089 / 32900,
            "chain_call_total": 32900,
            "chain_put_total": 17089,
            "index_price": 25010.35,
            "atm_strike": 25000,
            "strikes": [24800, 24850, 24900, 24950, 25000, 25050, 25100, 25150, 25200],
        }
    )
    result = read(store, USER, CONFIG, ist(10, 31))
    assert (result["pcr"].value, result["chain_value"]) == (1.21, 17089 / 32900)
    assert result["strikes"] == payload["strikes"]


def test_a_3_6_0_reading_asks_for_no_index_and_stores_nothing_new(store):
    schedule, _, quotes = chain(store, ist(10, 30))
    payload = schedule.refresh(WHOLE)
    assert INDEX not in quotes.calls[0][0]
    assert payload["value"] == 17089 / 32900
    assert not {"pcr_strike_window", "strikes", "chain_value", "index_price"} & payload.keys()


def test_the_page_gets_both_ratios_and_the_number_of_strikes(store):
    taken(store)
    result = status(store, USER, CONFIG, ist(10, 31), monitoring=True)
    assert (result["value"], result["strikes"]) == (1.21, 9)
    assert result["chain_value"] == 17089 / 32900
    held = status(store, USER, WHOLE, ist(10, 31), monitoring=True)
    assert held["reason"] == "PCR_STRATEGY_UPDATE_PENDING"
    assert held["strikes"] is None and held["chain_value"] is None


# Failures -------------------------------------------------------------------


def listed_without(*symbols):
    return [row for row in rows(CHAIN) if row["symbol"] not in symbols]


@pytest.mark.parametrize(
    ("changes", "reason"),
    (
        ({"edit": altered("NIFTY")}, "PCR_INDEX_PRICE_UNAVAILABLE"),
        ({"edit": altered("NIFTY", error="x", data=None)}, "PCR_INDEX_PRICE_UNAVAILABLE"),
        ({"edit": lambda results: [*results, results[0]]}, "PCR_INDEX_PRICE_UNAVAILABLE"),
        ({"index": None}, "PCR_INDEX_PRICE_UNAVAILABLE"),
        ({"index": 0}, "PCR_INDEX_PRICE_UNAVAILABLE"),
        ({"index": "nan"}, "PCR_INDEX_PRICE_UNAVAILABLE"),
        ({"index": 23990}, "PCR_ATM_UNAVAILABLE"),
        ({"index": 26001}, "PCR_ATM_UNAVAILABLE"),
        ({"listed": listed_without("NEAR25000CE", "NEAR25000PE")}, "PCR_ATM_UNAVAILABLE"),
        # Three strikes are left below or above the ATM strike, not four.
        ({"index": 24160}, "PCR_NEAR_STRIKE_MISSING"),
        ({"index": 25840}, "PCR_NEAR_STRIKE_MISSING"),
        # A gap is never bridged with the next strike out.
        ({"listed": listed_without("NEAR25150CE", "NEAR25150PE")}, "PCR_NEAR_STRIKE_MISSING"),
        ({"listed": listed_without("NEAR25200CE")}, "PCR_NEAR_STRIKE_MISSING"),
        ({"listed": listed_without("NEAR24800PE")}, "PCR_NEAR_STRIKE_MISSING"),
        ({"edit": altered("NEAR25200CE")}, "PCR_CONTRACT_MISSING"),
        ({"edit": altered("NEAR24800PE", error="x")}, "PCR_CONTRACT_ERROR"),
        ({"edit": altered("NEAR24800PE", data={"volume": 1})}, "PCR_CONTRACT_ERROR"),
        ({"edit": altered("NEAR24800PE", data={"oi": -1})}, "PCR_CONTRACT_ERROR"),
        ({"near": (0, 100)}, "PCR_CALL_TOTAL_ZERO"),
    ),
)
def test_a_reading_that_cannot_cover_the_window_fails_with_its_reason(store, changes, reason):
    assert taken(store, **changes) is None
    assert readings(store) == [] and failures(store) == [reason]
    result = read(store, USER, CONFIG, ist(10, 31))
    assert result["pcr"] is None and result["reason"] == reason


def test_a_failed_reading_is_retried_and_chooses_its_strikes_again(store):
    schedule, clock, quotes = chain(store, ist(10, 30))
    quotes.seconds, quotes.index, quotes.edit = 0, 25010, altered("NEAR25000CE")
    assert schedule.refresh(CONFIG) is None
    quotes.edit, quotes.index = (lambda results: results), 25060
    clock.at += timedelta(seconds=19)
    assert schedule.refresh(CONFIG) is None and len(quotes.calls) == 1
    clock.at += timedelta(seconds=1)
    assert schedule.refresh(CONFIG)["atm_strike"] == 25050


@pytest.mark.parametrize(
    "edit",
    (
        altered("NEAR24000CE"),
        altered("NEAR26000PE", error="x"),
        altered("NEAR26000PE", data={"volume": 1}),
        altered("NEAR26000PE", data={"oi": -1}),
        lambda results: [*results, results[-1]],
    ),
)
def test_a_failed_far_quote_only_removes_the_whole_chain_ratio(store, edit):
    payload = taken(store, edit=edit)
    assert (payload["value"], payload["call_total"], payload["put_total"]) == (1.21, 900, 1089)
    assert failures(store) == []
    for key in ("chain_value", "chain_call_total", "chain_put_total"):
        assert payload[key] is None
    result = status(store, USER, CONFIG, ist(10, 31), monitoring=True)
    assert (result["value"], result["chain_value"], result["reason"]) == (1.21, None, None)


def test_an_unlisted_far_side_still_counts_in_the_whole_chain(store):
    payload = taken(store, listed=listed_without("NEAR26000PE"))
    assert payload["value"] == 1.21
    assert payload["chain_put_total"] == 17089 - 500


# Readings never mix ---------------------------------------------------------

SCOPES = {
    "3.6.0": {"strategy_version": "3.6.0"},
    "window 4": {},
    "window 14": {"pcr_strike_window": 14},
}


@pytest.mark.parametrize("reader", SCOPES)
@pytest.mark.parametrize("writer", SCOPES)
def test_a_reading_serves_only_the_version_and_window_it_was_taken_for(store, writer, reader):
    schedule, clock, quotes = chain(store, ist(10, 30))
    quotes.index = 25010
    taken_for, config = StrategyConfig(**SCOPES[writer]), StrategyConfig(**SCOPES[reader])
    schedule.refresh(taken_for)
    pcr = read(store, USER, taken_for, clock.at)["pcr"]
    same = writer == reader
    assert (read(store, USER, config, clock.at)["pcr"] is not None) is same
    # Replay and research hold the reading itself, without its stored payload.
    assert usable(pcr, clock.at, config) is same
    # Another scope is fetched at once instead of waiting for the next slot.
    assert (schedule.refresh(config) is None) is same
    assert len(quotes.calls) == (1 if same else 2)


@pytest.mark.parametrize(("writer", "reader"), ((CONFIG, WHOLE), (WHOLE, CONFIG)))
def test_a_failure_is_never_reported_for_the_other_version(store, writer, reader):
    schedule, _, quotes = chain(store, ist(10, 30))
    quotes.failing = True
    schedule.refresh(writer)
    at = ist(10, 31)
    assert read(store, USER, writer, at)["reason"] == "PCR_QUOTES_UNAVAILABLE"
    assert read(store, USER, reader, at)["reason"] == "PCR_READING_DUE"
