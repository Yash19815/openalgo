"""Scheduled PCR readings: slots, retries, validity and rejection. Fake quotes only.

The hourly timing cases are pinned to 3.4.0; 3.5.0 timing is in test_nifty_algo_v350_pcr.
The contents of a whole-chain reading are pinned to 3.6.0; the strikes near the money
that 3.7.0 counts are in test_nifty_algo_v370_pcr_window.
"""

import threading
from datetime import UTC, datetime, timedelta

import pytest

import services.nifty_algo.pcr_schedule as pcr_schedule
from services.nifty_algo.config import StrategyConfig
from services.nifty_algo.native_data import NativeDataAdapter
from services.nifty_algo.pcr_schedule import IST, PcrSchedule, read, status
from test.nifty_calendar_helpers import seed_nifty_calendar_dependencies
from test.test_nifty_algo_paper_executor import USER
from test.test_nifty_algo_paper_executor import store as feature_store  # noqa: F401
from test.test_nifty_algo_pipeline import master_rows

CONFIG = StrategyConfig()
# Stored 3.4.0 records keep their hourly slots and 15-minute grace.
HOURLY = StrategyConfig(strategy_version="3.4.0")
# Stored 3.6.0 records count every listed strike.
WHOLE = StrategyConfig(strategy_version="3.6.0")
FULL = {("CE", 25000): 100, ("PE", 25000): 200, ("CE", 25100): 300, ("PE", 25100): 400}
OTHER = {"CE": 2, "PE": 3}  # Any other strike: every ratio of the fixture stays 1.5.


def ist(hour, minute=0, second=0, *, day=19):
    return datetime(2026, 11, day, hour, minute, second, tzinfo=IST).astimezone(UTC)


class Clock:
    def __init__(self, at):
        self.at = at

    def __call__(self):
        return self.at


def rows(strikes=range(24800, 25201, 50)):
    """Listed strikes of the nearest expiry, today's expiry and a later one."""
    template = next(row for row in master_rows() if row["symbol"] == "OFFLINE_CE")
    result = [row for row in master_rows() if row["symbol"] in ("OFFLINE_FUTURE", "NIFTY")]
    for label, expiry in (
        ("NEAR", "24-NOV-26"),
        ("TODAY", "19-NOV-26"),
        ("LATER", "01-DEC-26"),
    ):
        for strike in strikes:
            for side in ("CE", "PE"):
                symbol = f"{label}{strike}{side}"
                result.append(
                    template
                    | {"symbol": symbol, "token": symbol, "strike": strike, "expiry": expiry}
                )
    return result


class Quotes:
    """Stands in for services.quotes_service.get_multiquotes."""

    def __init__(self, clock, *, seconds=4):
        self.clock, self.seconds = clock, seconds
        self.calls, self.started = [], []
        self.failing, self.index = False, 25000
        self.edit = lambda results: results

    def __call__(self, symbols, api_key):
        self.calls.append((symbols, api_key))
        self.started.append(self.clock.at)
        self.clock.at += timedelta(seconds=self.seconds)
        if self.failing:
            return False, {"status": "error", "message": "synthetic"}, 500
        results = [
            {**item, "data": {"ltp": self.index}}
            if item["exchange"] == "NSE_INDEX"
            else {
                **item,
                "data": {
                    "oi": self.oi(item["symbol"][-2:], int(item["symbol"][-7:-2])),
                    "volume": 7 if item["symbol"].endswith("CE") else 14,
                },
            }
            for item in symbols
        ]
        return True, {"status": "success", "results": self.edit(results)}, 200

    def oi(self, side, strike):
        return FULL.get((side, strike), OTHER[side])


def two_strikes():
    return rows((25000, 25100))


@pytest.fixture
def store(request):
    value = request.getfixturevalue("feature_store")
    seed_nifty_calendar_dependencies(value, USER, 2026)
    return value


def build(store, at, *, broker="angel", master_day=None, **changes):
    clock = Clock(at)
    quotes = Quotes(clock)
    native = NativeDataAdapter(
        instrument_loader=changes.pop("rows", rows),
        market_data=object(),
        master_reader=lambda: {
            "is_ready": True,
            "download_date": master_day or clock.at.astimezone(IST).date().isoformat(),
            "broker": "angel",
        },
        clock=clock,
    )
    schedule = PcrSchedule(
        store, USER, native, clock=clock, quotes=quotes, auth=lambda user: ("key", broker)
    )
    return schedule, clock, quotes


def readings(store):
    return [row["payload"] for row in store.events(USER, kind="pcr_reading")]


def failures(store):
    return [row["payload"]["reason"] for row in store.events(USER, kind="pcr_reading_failed")]


def value_at(store, at, config=CONFIG):
    result = read(store, USER, config, at)
    return result["pcr"].value if result["pcr"] else None


# Slots ----------------------------------------------------------------------


@pytest.mark.parametrize("hour", range(9, 15))
def test_each_slot_takes_one_reading_when_it_is_due(store, hour):
    schedule, clock, quotes = build(store, ist(hour, 30))
    assert schedule.refresh(CONFIG)["slot"] == ist(hour, 30).astimezone(IST).isoformat()
    clock.at = ist(hour, 31)
    assert schedule.refresh(CONFIG) is None
    assert len(quotes.calls) == 1


def test_a_whole_session_takes_exactly_six_readings(store):
    schedule, clock, quotes = build(store, ist(9, 15))
    while clock.at < ist(15, 41):
        schedule.refresh(HOURLY)
        clock.at += timedelta(seconds=5)
    assert [at.astimezone(IST).strftime("%H:%M") for at in quotes.started] == [
        "09:30",
        "10:30",
        "11:30",
        "12:30",
        "13:30",
        "14:30",
    ]


@pytest.mark.parametrize(
    "at",
    (
        ist(9, 29, 59),
        ist(14, 45),
        ist(15, 45),
        ist(11, 0, day=21),  # Saturday
        datetime(2026, 1, 26, 11, 0, tzinfo=IST).astimezone(UTC),  # Approved holiday
        datetime(2027, 1, 4, 11, 0, tzinfo=IST).astimezone(UTC),  # No approved calendar
    ),
)
def test_no_reading_outside_the_slots_the_session_or_a_trading_day(store, at):
    schedule, _, quotes = build(store, at)
    assert schedule.refresh(CONFIG) is None
    assert quotes.calls == [] and readings(store) == [] and failures(store) == []


def test_a_slot_outside_a_shortened_session_is_not_read(store, monkeypatch):
    window = (ist(11, 0).astimezone(IST), ist(12, 0).astimezone(IST))
    monkeypatch.setattr(
        pcr_schedule, "nifty_session", lambda *a, **k: {"status": "TRADING", "window": window}
    )
    schedule, clock, quotes = build(store, ist(11, 5))
    assert schedule.refresh(HOURLY) is None and quotes.calls == []
    clock.at = ist(12, 30)
    assert schedule.refresh(HOURLY) is None and quotes.calls == []


def test_a_mid_session_start_reads_the_current_slot_at_once(store):
    schedule, _, quotes = build(store, ist(11, 47))
    assert schedule.refresh(HOURLY)["slot"] == ist(11, 30).astimezone(IST).isoformat()
    assert len(quotes.calls) == 1


def test_a_restart_reuses_the_stored_reading_of_the_current_slot(store):
    build(store, ist(11, 31))[0].refresh(HOURLY)
    restarted, clock, quotes = build(store, ist(12, 10))
    assert restarted.refresh(HOURLY) is None and quotes.calls == []
    assert value_at(store, clock.at, HOURLY) == 1.5
    clock.at = ist(12, 30)
    assert restarted.refresh(HOURLY)["slot"] == ist(12, 30).astimezone(IST).isoformat()


@pytest.mark.parametrize(
    "change", ({"pcr_kind": "VOLUME"}, {"pcr_expiry": "2026-12-01"}, {"avoid_expiry_day": False})
)
def test_a_reading_of_another_scope_is_not_reused(store, change):
    schedule, clock, quotes = build(store, ist(11, 31))
    schedule.refresh(CONFIG)
    config = StrategyConfig(**change)
    assert value_at(store, clock.at, config) is None
    assert schedule.refresh(config) is not None and len(quotes.calls) == 2
    assert read(store, USER, config, clock.at)["pcr"] is not None
    # An edit that does not change the scope keeps the reading.
    assert schedule.refresh(StrategyConfig(**change, adx_min=30)) is None


# Retries --------------------------------------------------------------------


def test_retries_three_times_after_twenty_seconds_then_once_a_minute(store):
    schedule, clock, quotes = build(store, ist(10, 30))
    quotes.seconds, quotes.failing = 0, True
    while clock.at < ist(10, 34, 30):
        schedule.refresh(CONFIG)
        clock.at += timedelta(seconds=1)
    offsets = [(at - ist(10, 30)).total_seconds() for at in quotes.started]
    assert offsets == [0, 20, 40, 60, 120, 180, 240]
    # A repeated failure is recorded once, not once a minute.
    assert failures(store) == ["PCR_QUOTES_UNAVAILABLE"]
    quotes.failing = False
    clock.at = ist(10, 35)
    assert schedule.refresh(CONFIG)["slot"] == ist(10, 30).astimezone(IST).isoformat()


def test_the_next_slot_starts_at_once_with_fresh_retries(store):
    schedule, clock, quotes = build(store, ist(11, 29, 50))
    quotes.seconds, quotes.failing = 0, True
    schedule.refresh(CONFIG)
    clock.at = ist(11, 30)
    schedule.refresh(CONFIG)
    clock.at = ist(11, 30, 20)
    schedule.refresh(CONFIG)
    assert quotes.started == [ist(11, 29, 50), ist(11, 30), ist(11, 30, 20)]


def test_an_exception_while_fetching_is_a_failed_attempt(store):
    schedule, clock, quotes = build(store, ist(10, 30))
    quotes.edit = lambda results: 1 / 0
    assert schedule.refresh(CONFIG) is None
    assert failures(store) == ["PCR_QUOTES_UNAVAILABLE"]
    quotes.edit = lambda results: results
    clock.at += timedelta(seconds=20)
    assert schedule.refresh(CONFIG) is not None


def test_only_one_fetch_per_user_runs_at_a_time(store):
    schedule, _, quotes = build(store, ist(10, 30))
    second, _, second_quotes = build(store, ist(10, 30))
    entered, release = threading.Event(), threading.Event()

    def slow(results):
        entered.set()
        assert release.wait(10)
        return results

    quotes.edit = slow
    worker = threading.Thread(target=schedule.refresh, args=(CONFIG,))
    worker.start()
    try:
        assert entered.wait(10)
        assert second.refresh(CONFIG) is None and second_quotes.calls == []
    finally:
        release.set()
        worker.join(10)
    assert len(readings(store)) == 1
    # The other caller finds the finished reading instead of fetching again.
    assert second.refresh(CONFIG) is None and second_quotes.calls == []


# Validity -------------------------------------------------------------------


def test_the_previous_reading_serves_until_fifteen_minutes_past_the_next_slot(store):
    schedule, clock, quotes = build(store, ist(10, 30))
    schedule.refresh(HOURLY)
    clock.at, quotes.failing = ist(11, 30), True
    schedule.refresh(HOURLY)
    assert value_at(store, ist(11, 44, 59), HOURLY) == 1.5
    result = read(store, USER, HOURLY, ist(11, 45))
    assert result["pcr"] is None and result["reason"] == "PCR_QUOTES_UNAVAILABLE"


def test_a_reading_is_not_visible_before_its_fetch_completed(store):
    schedule, clock, _ = build(store, ist(9, 30))
    schedule.refresh(CONFIG)
    assert clock.at == ist(9, 30, 4)
    assert value_at(store, ist(9, 30, 3)) is None
    assert value_at(store, ist(9, 30, 4)) == 1.5


def test_a_new_reading_replaces_the_previous_one_only_once_it_is_available(store):
    schedule, clock, quotes = build(store, ist(9, 30))
    schedule.refresh(HOURLY)
    clock.at = ist(10, 30)
    quotes.edit = lambda results: [
        row | {"data": {"oi": 9 if row["symbol"].endswith("PE") else 10}} for row in results
    ]
    schedule.refresh(HOURLY)
    assert value_at(store, ist(10, 30, 3), HOURLY) == 1.5
    assert value_at(store, ist(10, 30, 4), HOURLY) == 0.9


def test_the_last_reading_ends_with_the_entry_window(store):
    schedule, _, _ = build(store, ist(14, 30))
    schedule.refresh(HOURLY)
    assert value_at(store, ist(14, 44, 59), HOURLY) == 1.5
    result = read(store, USER, HOURLY, ist(14, 45))
    assert result["pcr"] is None and result["reason"] == "PCR_ENTRY_WINDOW_CLOSED"
    earlier = StrategyConfig(strategy_version="3.4.0", entry_before="14:40")
    assert value_at(store, ist(14, 39, 59), earlier) == 1.5
    assert value_at(store, ist(14, 40), earlier) is None


def test_a_reading_never_crosses_a_trading_day(store):
    schedule, _, _ = build(store, ist(14, 30))
    schedule.refresh(CONFIG)
    result = read(store, USER, CONFIG, ist(9, 20, day=20))
    assert result["pcr"] is None and result["reason"] == "PCR_FIRST_READING_PENDING"
    assert value_at(store, ist(10, 0, day=20)) is None


# Contents -------------------------------------------------------------------


def test_the_reading_records_its_complete_scope_and_times(store, monkeypatch):
    lines = []
    monkeypatch.setattr(pcr_schedule.logger, "info", lambda text, *args: lines.append(text % args))
    schedule, _, quotes = build(store, ist(10, 30, 2), rows=two_strikes)
    quotes.edit = lambda results: [
        row | {"data": row["data"] | {"oi": 0}} if row["symbol"] == "NEAR25000CE" else row
        for row in results
    ]
    schedule.refresh(WHOLE)
    symbols, key = quotes.calls[0]
    assert key == "key"
    assert sorted(symbols, key=lambda row: row["symbol"]) == [
        {"symbol": f"NEAR{strike}{side}", "exchange": "NFO"}
        for strike in (25000, 25100)
        for side in ("CE", "PE")
    ]
    assert readings(store)[0] == {
        "value": 2.0,
        "kind": "OI",
        "pcr_expiry": None,
        "avoid_expiry_day": True,
        "slot": "2026-11-19T10:30:00+05:30",
        "started_at": ist(10, 30, 2).isoformat(),
        "completed_at": ist(10, 30, 6).isoformat(),
        "expiry": "2026-11-24",
        "scope": "NIFTY:NFO:2026-11-24:ALL_LISTED_STRIKES",
        "contracts": 4,
        "zero_oi_contracts": 1,
        "call_total": 300,
        "put_total": 600,
    }
    assert len(lines) == 1 and "zero_oi=1" in lines[0] and "contracts=4" in lines[0]
    result = read(store, USER, WHOLE, ist(10, 31))
    assert result["pcr"].source_time == ist(10, 30, 6) and result["reason"] is None
    assert result["timestamp_policy"] == "REST_FETCH_COMPLETION_V1"


def test_volume_pcr_uses_traded_volume(store):
    schedule, clock, _ = build(store, ist(10, 30))
    config = StrategyConfig(pcr_kind="VOLUME")
    schedule.refresh(config)
    assert value_at(store, clock.at, config) == 2


@pytest.mark.parametrize(
    ("missing", "value"), (("NEAR25100PE", 200 / 400), ("NEAR25000CE", 600 / 300))
)
def test_an_unpaired_strike_counts_in_the_totals(store, monkeypatch, missing, value):
    lines = []
    monkeypatch.setattr(pcr_schedule.logger, "info", lambda text, *args: lines.append(text % args))
    listed = [row for row in two_strikes() if row["symbol"] != missing]
    schedule, clock, _ = build(store, ist(10, 30), rows=lambda: listed)
    assert schedule.refresh(WHOLE)["contracts"] == 3
    assert value_at(store, clock.at, WHOLE) == value and failures(store) == []
    assert len(lines) == 1 and "unpaired_strikes=1 " in lines[0]


def drop(results):
    return results[1:]


def errored(results):
    return [
        {"symbol": r["symbol"], "exchange": r["exchange"], "error": "x"} for r in results[:1]
    ] + (results[1:])


def without_oi(results):
    return [results[0] | {"data": {"volume": 1}}, *results[1:]]


def no_calls(results):
    return [
        r | {"data": r["data"] | {"oi": 0}} if r["symbol"].endswith("CE") else r for r in results
    ]


@pytest.mark.parametrize(
    ("edit", "reason"),
    (
        (drop, "PCR_CONTRACT_MISSING"),
        (lambda results: [], "PCR_CONTRACT_MISSING"),
        (lambda results: [*results[1:], results[1]], "PCR_CONTRACT_MISSING"),
        (errored, "PCR_CONTRACT_ERROR"),
        (without_oi, "PCR_CONTRACT_ERROR"),
        (no_calls, "PCR_CALL_TOTAL_ZERO"),
    ),
)
def test_an_incomplete_reply_is_rejected_and_never_filled_in(store, edit, reason):
    schedule, clock, quotes = build(store, ist(10, 30), rows=two_strikes)
    quotes.edit = edit
    assert schedule.refresh(WHOLE) is None
    assert readings(store) == [] and failures(store) == [reason]
    result = read(store, USER, WHOLE, clock.at)
    assert result["pcr"] is None and result["reason"] == reason


@pytest.mark.parametrize(
    ("changes", "reason"),
    (
        ({"master_day": "2026-11-18"}, "MASTER_FRESHNESS_UNVERIFIED"),
        ({"broker": "zerodha"}, "INSTRUMENT_MASTER_BROKER_MISMATCH"),
        (
            {"rows": lambda: [r for r in rows() if r["symbol"][-2:] != "PE"]},
            "MASTER_UNIVERSE_INVALID",
        ),
        ({"rows": lambda: [r | {"expiry": "19-NOV-26"} for r in rows()]}, "PCR_EXPIRY_UNAVAILABLE"),
    ),
)
def test_an_unverified_contract_list_is_never_read(store, changes, reason):
    schedule, _, _ = build(store, ist(10, 30), **changes)
    assert schedule.refresh(WHOLE) is None
    assert readings(store) == [] and failures(store) == [reason]


def test_a_missing_api_key_is_a_failed_attempt(store):
    schedule, _, quotes = build(store, ist(10, 30))
    schedule.auth = lambda user: (None, None)
    assert schedule.refresh(CONFIG) is None
    assert quotes.calls == [] and failures(store) == ["MARKET_DATA_AUTH_UNAVAILABLE"]


def test_the_default_reader_is_the_quotes_service(monkeypatch):
    import services.quotes_service as service

    seen = []
    monkeypatch.setattr(service, "get_multiquotes", lambda **kwargs: seen.append(kwargs) or "reply")
    assert pcr_schedule._multiquotes([{"symbol": "A", "exchange": "NFO"}], "key") == "reply"
    assert seen == [{"symbols": [{"symbol": "A", "exchange": "NFO"}], "api_key": "key"}]


# Display --------------------------------------------------------------------


def test_status_shows_the_value_its_time_and_the_next_reading(store):
    schedule, _, _ = build(store, ist(10, 30))
    schedule.refresh(CONFIG)
    assert status(store, USER, CONFIG, ist(10, 40), monitoring=True) == {
        "value": 1.5,
        "taken_at": ist(10, 30, 4).isoformat(),
        "next_reading_at": "2026-11-19T10:50:00+05:30",
        "reason": None,
        "strikes": 9,
        "chain_value": 1.5,
    }


@pytest.mark.parametrize(
    ("at", "monitoring", "reason", "following"),
    (
        (ist(9, 20), True, "PCR_FIRST_READING_PENDING", "2026-11-19T09:30:00+05:30"),
        (ist(9, 20), False, "PCR_MONITOR_DISCONNECTED", "2026-11-19T09:30:00+05:30"),
        (ist(10, 0), True, "PCR_READING_DUE", "2026-11-19T10:10:00+05:30"),
        (ist(10, 0), False, "PCR_MONITOR_DISCONNECTED", "2026-11-19T10:10:00+05:30"),
        # Friday after the window: Monday is the next trading day.
        (ist(14, 50, day=20), True, "PCR_ENTRY_WINDOW_CLOSED", "2026-11-23T09:30:00+05:30"),
        (ist(11, 0, day=21), True, "PCR_MARKET_CLOSED", "2026-11-23T09:30:00+05:30"),
        (datetime(2027, 1, 4, 6, tzinfo=UTC), True, "PCR_CALENDAR_UNCONFIRMED", None),
    ),
)
def test_status_explains_an_unavailable_reading(store, at, monitoring, reason, following):
    result = status(store, USER, CONFIG, at, monitoring=monitoring)
    assert result == {
        "value": None,
        "taken_at": None,
        "next_reading_at": following,
        "reason": reason,
        "strikes": 9,
        "chain_value": None,
    }


def test_status_says_a_postponed_update_still_uses_the_earlier_rules(store):
    held = StrategyConfig(strategy_version="3.3.0")
    result = status(store, USER, held, ist(10, 0), monitoring=True)
    assert result["reason"] == "PCR_STRATEGY_UPDATE_PENDING"
    assert result["value"] is None and result["next_reading_at"] is None
