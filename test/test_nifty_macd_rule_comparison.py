"""MACD rule comparison: synthetic candles only, no network and no operator database.

The variant boundaries run the real indicators and the real ``Rules`` on seeded
random walks: a search finds candles whose computed crossover age, direction and
zero-line side are the ones each boundary needs, so nothing about MACD is patched.
"""

import json
import os
import re
import subprocess
import sys
from datetime import date, datetime, time, timedelta
from functools import cache
from pathlib import Path

import httpx
import numpy as np
import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from scripts import nifty_macd_rule_comparison as comparison
from services.nifty_algo.assessment import assess_current
from services.nifty_algo.config import StrategyConfig
from services.nifty_algo.models import Candle
from services.nifty_algo.signal_engine import Rules
from test.test_nifty_algo_macd_window import TOKEN, walk

IST = comparison.IST
KEY = "synthetic-key-that-must-never-be-shown"
FIRST_DAY = date(2026, 11, 2)  # a Monday


@cache
def macd_cases():
    """First walk prefix for each (age, crossover agrees, line on the trend's side of zero)."""
    from services.nifty_algo.indicators import macd, supertrend

    config, found = StrategyConfig(), {}
    for seed in range(40):
        bars = walk(seed)
        momentum = macd(bars, config.macd_fast, config.macd_slow, config.macd_signal)
        trend = supertrend(bars, config.atr_period, config.atr_multiplier)
        for index in range(79, len(bars)):
            m, direction = momentum[index], trend[index]["direction"]
            if m["cross_age"] is None or m["histogram"] * m["cross_direction"] <= 0:
                continue
            key = (m["cross_age"], m["cross_direction"] == direction, m["line"] * direction > 0)
            found.setdefault(key, bars[: index + 1])
    return found


def macd_gate(variant, bars):
    config = comparison.variant_configs(StrategyConfig())[variant]
    result = Rules().evaluate(bars, [], None, bars[-1].end, config, "test", TOKEN)
    return next(c["state"] for c in result["checks"] if c["rule"] == "R-MACD")


@pytest.mark.parametrize(
    ("variant", "age", "line_on_side", "gate"),
    (
        ("A", 2, True, "PASS"),
        ("A", 3, True, "FAIL"),
        ("A", 2, False, "FAIL"),
        ("B", 5, True, "PASS"),
        ("B", 6, True, "FAIL"),
        ("B", 5, False, "FAIL"),
        ("C", 8, True, "PASS"),
        ("C", 9, True, "FAIL"),
        ("C", 8, False, "FAIL"),
        ("D", 9, True, "PASS"),
        ("D", 21, True, "PASS"),
        ("D", 0, False, "FAIL"),
        ("E", 2, True, "PASS"),
        ("E", 2, False, "PASS"),
        ("E", 3, False, "FAIL"),
        ("E", 3, True, "FAIL"),
    ),
)
def test_each_variant_passes_and_fails_at_its_own_boundary(variant, age, line_on_side, gate):
    assert macd_gate(variant, macd_cases()[(age, True, line_on_side)]) == gate


@pytest.mark.parametrize("variant", "ABCDE")
def test_no_variant_accepts_a_crossover_against_the_trend(variant):
    assert macd_gate(variant, macd_cases()[(1, False, True)]) == "FAIL"


def test_variants_change_only_macd_and_leave_the_validators_strict():
    saved = StrategyConfig(adx_min=30, macd_zero_required=False, crossover_freshness=1)
    before = saved.model_dump()
    for config in comparison.variant_configs(saved).values():
        changed = {k for k, v in config.model_dump().items() if v != before[k]}
        assert changed <= {"crossover_freshness", "macd_zero_required"}
    assert saved.model_dump() == before
    with pytest.raises(ValidationError):
        StrategyConfig(crossover_freshness=5)


def at(day, hour, minute):
    return datetime.combine(day, time(hour, minute), IST)


def sessions(day, exchange):
    """Weekday 09:15-15:40 sessions in the market calendar's own reply shape."""
    assert exchange == "NFO"
    if day.weekday() >= 5:
        return None
    return {
        "start_ms": at(day, 9, 15).timestamp() * 1000,
        "end_ms": at(day, 15, 40).timestamp() * 1000,
        "is_special": False,
    }


@cache
def minute_rows(seed=0, days=8):
    """History API rows: a trending seeded walk over consecutive weekday sessions."""
    rng = np.random.default_rng(seed)
    rows, price, day, made = [], 25000.0, FIRST_DAY, 0
    while made < days:
        if day.weekday() < 5:
            made += 1
            for minute in range(385):
                if minute % 45 == 0:
                    drift = rng.normal(0, 1.2)
                opening, price = price, price + drift + rng.normal(0, 2)
                rows.append(
                    {
                        "timestamp": int(at(day, 9, 15).timestamp()) + 60 * minute,
                        "open": opening,
                        "high": max(opening, price) + 1,
                        "low": min(opening, price) - 1,
                        "close": price,
                        "volume": int(rng.integers(100, 1000)),
                        "oi": 0,
                    }
                )
        day += timedelta(days=1)
    return tuple(rows)


def compare(rows, end=None):
    end = end or datetime.fromtimestamp(rows[-1]["timestamp"], IST).date()
    return comparison.compare(list(rows), TOKEN, StrategyConfig(), sessions, end)


def last_day(rows):
    day = datetime.fromtimestamp(rows[-1]["timestamp"], IST).date()
    return comparison.evaluate_day(day, list(rows), TOKEN, StrategyConfig(), sessions)


def signals(results):
    return [
        (result["day"], variant, signal)
        for result in results
        for variant, signal in result.get("signals", {}).items()
    ]


@cache
def day_with_signals():
    """A seeded history whose last day gives every variant a real signal."""
    for seed in range(60):
        result = last_day(minute_rows(seed))
        if len(result.get("signals", {})) == 5:
            return seed, result
    raise AssertionError("No synthetic day gives every variant a signal")


def test_a_looser_rule_never_signals_later_than_a_stricter_one():
    _seed, result = day_with_signals()
    first = {name: signal["at"] for name, signal in result["signals"].items()}
    assert first["D"] <= first["C"] <= first["B"] <= first["A"]
    assert first["E"] <= first["A"]
    assert result["signals"]["A"]["age"] <= 2


def test_rule_a_signals_when_the_strategys_own_assessment_first_passes():
    seed, result = day_with_signals()
    future = {
        "symbol": "OFFLINE_FUTURE",
        "token": TOKEN,
        "name": "NIFTY",
        "exchange": "NFO",
        "instrumenttype": "FUTIDX",
        "expiry": "24-NOV-26",
        "strike": 0,
        "lotsize": 65,
        "tick_size": 0.1,
    }
    now = at(result["day"], 10, 30)
    while True:
        decision = assess_current(
            "offline",
            StrategyConfig(),
            now,
            history_reader=lambda **_: (
                True,
                {"status": "success", "data": list(minute_rows(seed))},
                200,
            ),
            instrument_loader=lambda: [future],
            session_reader=sessions,
            pcr_reader=lambda config, now: {"pcr": None, "reason": None},
        )
        if {c["rule"] for c in decision["checks"] if c["state"] != "PASS"} == {"R-PCR"}:
            break
        now += timedelta(minutes=5)
    found = result["signals"]["A"]
    assert (found["at"], found["side"]) == (now, decision["side"])
    assert found["age"] == decision["snapshot"]["macd"]["cross_age"]


def test_checks_run_at_every_five_minute_close_from_1030_to_1445(monkeypatch):
    seen = []

    class Spy(Rules):
        def evaluate(self, bars, higher, pcr, now, *args):
            assert pcr is None
            assert all(bar.end <= now for bar in [*bars, *higher])
            assert min(bar.start for bar in bars).date() >= now.date() - timedelta(days=9)
            seen.append(now.astimezone(IST).time())
            return super().evaluate(bars, higher, pcr, now, *args)

    monkeypatch.setattr(comparison, "Rules", Spy)
    result = compare(minute_rows(days=12))[-1]
    times = sorted(set(seen))
    assert (times[0], times[1], times[-1]) == (time(10, 30), time(10, 35), time(14, 45))
    assert len(times) == result["checks"] == 52


def test_candles_after_a_signal_cannot_change_it():
    seed, result = day_with_signals()
    for name, signal in result["signals"].items():
        cut = signal["at"].timestamp()
        # Every later minute becomes a violent, still complete, move the other way.
        factor = 0.9 if signal["side"] == "CE" else 1.1
        changed = [
            row
            if row["timestamp"] < cut
            else row | {k: row[k] * factor for k in ("open", "high", "low", "close")}
            for row in minute_rows(seed)
        ]
        again = last_day(changed)["signals"][name]
        assert {k: again[k] for k in ("at", "side", "age")} == {
            k: signal[k] for k in ("at", "side", "age")
        }
        assert again["end"] != signal["end"]


def scripted_rules(monkeypatch, passing, adx="PASS"):
    """Rules whose MACD gate passes only at the given times; everything else passes."""

    class Scripted:
        def evaluate(self, bars, higher, pcr, now, *args):
            macd = "PASS" if now.astimezone(IST).time() in passing else "FAIL"
            states = {"R-WARMUP": "PASS", "R-ADX": adx, "R-MACD": macd, "R-PCR": "UNAVAILABLE"}
            return {
                "checks": [{"rule": k, "state": v, "detail": ""} for k, v in states.items()],
                "side": "CE",
                "snapshot": {"macd": {"cross_age": 1}},
            }

    monkeypatch.setattr(comparison, "Rules", Scripted)


def test_only_the_first_signal_of_a_day_is_kept(monkeypatch):
    scripted_rules(monkeypatch, {time(10, 45), time(11, 0), time(14, 45)})
    evaluated = [r for r in compare(minute_rows()) if "signals" in r]
    assert len(evaluated) > 1
    found = signals(evaluated)
    assert len(found) == 5 * len(evaluated)
    assert {signal["at"].time() for _day, _name, signal in found} == {time(10, 45)}


def test_missing_pcr_never_decides_but_any_other_failed_rule_does(monkeypatch):
    scripted_rules(monkeypatch, {time(10, 30)})
    result = last_day(minute_rows())
    assert (result["checks"], result["others_pass"], len(result["signals"])) == (52, 52, 5)
    scripted_rules(monkeypatch, {time(10, 30)}, adx="FAIL")
    result = last_day(minute_rows())
    assert (result["checks"], result["others_pass"], result["signals"]) == (52, 0, {})


def test_days_without_warmup_or_with_a_missing_minute_are_skipped_with_a_reason():
    # Sessions 1-3 lack the 80 confirmation candles; session 6 (Monday 9th) loses 11:00.
    gap = int(at(date(2026, 11, 9), 11, 0).timestamp())
    rows = [row for row in minute_rows() if row["timestamp"] != gap]
    results = {result["day"].day: result for result in compare(rows)}
    assert list(results) == [2, 3, 4, 5, 6, 9, 10, 11]  # the weekend is not a skipped day
    assert all("warm-up" in results[day]["skipped"] for day in (2, 3, 4))
    assert "skipped" not in results[5] and "skipped" not in results[6]
    assert "1-minute candles" in results[9]["skipped"]
    # The gap also breaks the history that the following days need.
    assert all("warm-up" in results[day]["skipped"] for day in (10, 11))


def test_a_minute_missing_after_1510_does_not_skip_the_day():
    late = int(at(date(2026, 11, 11), 15, 10).timestamp())
    assert "skipped" not in last_day([r for r in minute_rows() if r["timestamp"] != late])


def minute_bars(day, moves=()):
    """Flat 25000 candles from 09:15 to 15:40; ``moves`` maps a time to (open, high, low, close)."""
    bars, moves = [], dict(moves)
    for minute in range(385):
        start = at(day, 9, 15) + timedelta(minutes=minute)
        opening, high, low, close = moves.get(start.time(), (25000, 25000, 25000, 25000))
        bars.append(
            Candle(
                token=TOKEN,
                start=start,
                end=start + timedelta(minutes=1),
                timeframe=1,
                open=opening,
                high=high,
                low=low,
                close=close,
                volume=1,
                provenance="TEST_FIXTURE",
            )
        )
    return bars


def test_outcome_covers_exactly_the_next_45_minutes():
    bars = minute_bars(
        FIRST_DAY,
        {
            time(10, 29): (25000, 25900, 24100, 25000),  # before the signal
            time(10, 30): (25010, 25010, 25010, 25010),  # first price after it: the reference
            time(10, 40): (25000, 25000, 24980, 25000),
            time(11, 14): (25000, 25050, 25000, 25040),  # last minute inside
            time(11, 15): (25000, 25900, 24100, 25000),  # first minute outside
        },
    )
    signal = at(FIRST_DAY, 10, 30)
    assert comparison.outcome(bars, signal, "CE") == {"best": 40, "worst": -30, "end": 30}
    assert comparison.outcome(bars, signal, "PE") == {"best": 30, "worst": -40, "end": -30}


def test_outcome_stops_at_1510():
    bars = minute_bars(
        FIRST_DAY,
        {
            time(15, 9): (25000, 25020, 24995, 25015),
            time(15, 10): (25015, 25900, 24100, 25800),
        },
    )
    expected = {"best": 20, "worst": -5, "end": 15}
    assert comparison.outcome(bars, at(FIRST_DAY, 14, 45), "CE") == expected


def history(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def success(rows):
    return httpx.Response(200, json={"status": "success", "data": rows})


def test_fetch_walks_90_days_in_chunks_at_least_a_second_apart():
    requests, pauses, end = [], [], date(2026, 12, 30)

    def handler(request):
        body = json.loads(request.content)
        requests.append(body)
        stamp = int(at(date.fromisoformat(body["start_date"]), 9, 15).timestamp())
        return success([{"timestamp": stamp}] if body["start_date"] >= "2026-11-01" else [])

    with history(handler) as client:
        fetched = comparison.fetch(client, KEY, "NIFTY26JAN27FUT", end, pauses.append)
    assert {(r["symbol"], r["exchange"], r["interval"]) for r in requests} == {
        ("NIFTY26JAN27FUT", "NFO", "1m")
    }
    spans = sorted((r["start_date"], r["end_date"]) for r in requests)
    assert (spans[0][0], spans[-1][1]) == ("2026-10-02", "2026-12-30")
    for (_, left), (right, _) in zip(spans, spans[1:], strict=False):
        assert date.fromisoformat(right) - date.fromisoformat(left) == timedelta(days=1)
    assert len(pauses) == len(requests) - 1 and min(pauses) >= 1
    stamps = [row["timestamp"] for row in fetched["rows"]]
    assert stamps == sorted(stamps) and len(stamps) == 4
    # Ranges the broker had nothing for are named, never silently dropped.
    assert fetched["empty"] == [list(span) for span in spans if span[0] < "2026-11-01"]


def refuse(request):
    raise httpx.ConnectError("refused", request=request)


def too_slow(request):
    raise httpx.ReadTimeout("slow", request=request)


@pytest.mark.parametrize(
    ("handler", "words"),
    (
        (refuse, "not running"),
        (too_slow, "did not answer"),
        (lambda r: httpx.Response(403, json={"message": f"Invalid {KEY}"}), "log in"),
        (lambda r: httpx.Response(500, json={"message": f"Broken {KEY}"}), "log in"),
        (lambda r: httpx.Response(200, text="<html>"), "log in"),
        (lambda r: success([]), "No candles"),
    ),
)
def test_a_failed_fetch_stops_with_one_message_without_the_key(handler, words, capsys):
    with history(handler) as client, pytest.raises(SystemExit) as stopped:
        comparison.fetch(client, KEY, "NIFTY26JAN27FUT", date(2026, 12, 30), lambda _: None)
    message = str(stopped.value)
    assert words.lower() in message.lower() and "\n" not in message
    assert KEY not in message + "".join(capsys.readouterr())


def test_a_rerun_reads_the_cache_and_a_damaged_cache_is_fetched_again(tmp_path):
    calls, path = [], tmp_path / "cache.json"

    def fetch():
        calls.append(1)
        return {"rows": [{"timestamp": 1}], "empty": []}

    assert comparison.cached(path, fetch) == comparison.cached(path, fetch)
    assert len(calls) == 1 and [p.name for p in tmp_path.iterdir()] == ["cache.json"]
    path.write_text("{", encoding="utf-8")
    assert comparison.cached(path, fetch)["rows"] == [{"timestamp": 1}]
    assert len(calls) == 2


def test_only_finished_sessions_are_fetched():
    day = date(2026, 12, 30)
    assert comparison.last_finished_day(at(day, 15, 44)) == date(2026, 12, 29)
    assert comparison.last_finished_day(at(day, 15, 45)) == day


def test_the_front_future_comes_from_the_contract_rows():
    def row(symbol, expiry, kind="FUTIDX"):
        return {
            "symbol": symbol,
            "token": symbol,
            "name": "NIFTY",
            "exchange": "NFO",
            "instrumenttype": kind,
            "expiry": expiry,
            "strike": 25000,
            "lotsize": 65,
            "tick_size": 0.1,
        }

    rows = [
        row("FEB", "23-FEB-27"),
        row("JAN", "26-JAN-27"),
        row("DEC", "29-DEC-26"),
        row("WEEKLY25000CE", "05-JAN-27", "OPTIDX"),
    ]
    now = at(date(2026, 12, 30), 12, 0)
    assert comparison.front_future(now, lambda: rows)["symbol"] == "JAN"
    with pytest.raises(SystemExit, match="contract"):
        comparison.front_future(now, lambda: [])


def test_special_sessions_are_left_out_as_the_strategy_leaves_them_out(monkeypatch):
    window = {"start_ms": 1, "end_ms": 2, "is_special": True}
    monkeypatch.setattr(comparison, "_session", lambda day, exchange: window)
    assert comparison.session_window(FIRST_DAY, "NFO") is None
    window["is_special"] = False
    assert comparison.session_window(FIRST_DAY, "NFO") == window


@pytest.fixture
def database(tmp_path, monkeypatch):
    """An app database holding one saved strategy, in a folder the process runs from."""
    (tmp_path / "db").mkdir()
    monkeypatch.chdir(tmp_path)
    engine = create_engine("sqlite:///db/openalgo.db")
    with engine.begin() as db:
        db.execute(text("CREATE TABLE nifty_algo_state (user_id, configuration, updated_at)"))
        db.execute(
            text("INSERT INTO nifty_algo_state VALUES ('trader', :configuration, '2026-12-30')"),
            {"configuration": StrategyConfig(adx_min=31).model_dump_json()},
        )
    engine.dispose()
    return tmp_path / "db" / "openalgo.db"


def test_saved_settings_are_read_and_nothing_can_be_written(database):
    user, config = comparison.saved_state(database)
    assert (user, config.adx_min) == ("trader", 31)
    engine = create_engine(comparison.READ_ONLY_URL)
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM nifty_algo_state")) == 1
        with pytest.raises(OperationalError, match="readonly"):
            db.execute(text("DELETE FROM nifty_algo_state"))
    engine.dispose()


def test_a_missing_database_stops_without_creating_one(tmp_path):
    with pytest.raises(SystemExit, match="database"):
        comparison.saved_state(tmp_path / "openalgo.db")
    assert list(tmp_path.iterdir()) == []


def report(results):
    return comparison.report(
        results,
        {"symbol": "NIFTY26JAN27FUT"},
        StrategyConfig(),
        {"rows": list(minute_rows()), "empty": [["2026-10-02", "2026-10-16"]]},
        Path("cache.json"),
    )


def result_day(day, **found):
    return {"day": day, "checks": 52, "others_pass": 3, "signals": found}


def signal(day, best, worst, end):
    return {
        "at": at(day, 11, 5),
        "side": "PE",
        "age": 4,
        "best": best,
        "worst": worst,
        "end": end,
    }


def section(output, variant):
    return re.split(r"\n(?=[A-E]\. )", output)[1:]["ABCDE".index(variant)]


def test_report_gives_each_variant_its_counts_signals_and_averages():
    days = [FIRST_DAY + timedelta(days=i) for i in range(4)]
    moves = [(10, -5, 4), (20, -10, -6), (60, -30, 11)]
    results = [result_day(d, B=signal(d, *m)) for d, m in zip(days, moves, strict=False)]
    output = report([*results, {"day": days[3], "skipped": "a stated reason"}])
    block = section(output, "B")
    assert "Days evaluated: 3" in block
    assert "Checks evaluated: 156" in block
    assert "Checks where all other rules pass: 9" in block
    assert "Days with at least one signal: 3" in block
    assert re.search(r"2026-11-02 +11:05 +PE +age 4 +\+10\.00 +-5\.00 +\+4\.00", block)
    assert re.search(r"Average +\+30\.00 +-15\.00 +\+3\.00", block)
    assert re.search(r"Median +\+20\.00 +-10\.00 +\+4\.00", block)
    assert "Ended positive: 2 of 3" in block
    assert "Days with at least one signal: 0" in section(output, "A")
    assert "2026-11-05: a stated reason" in output
    assert "2026-11-02 to 2026-11-04" in output
    assert "2026-10-02 to 2026-10-16" in output


def test_report_states_its_limits_and_picks_no_winner():
    output = report([result_day(FIRST_DAY)])
    assert "R-PCR" in output and "before costs" in output
    assert "not option profit or loss" in output
    assert not re.search(r"\b(recommend|winner|best rule|best variant)", output, re.I)
    assert output.isascii()


@pytest.mark.parametrize(("days", "warned"), ((29, True), (30, False)))
def test_too_few_days_is_warned_about(days, warned):
    output = report([result_day(FIRST_DAY + timedelta(days=i)) for i in range(days)])
    assert ("fewer than 30" in output) is warned


@pytest.mark.parametrize(("count", "warned"), ((19, True), (20, False)))
def test_too_few_signals_is_warned_about(count, warned):
    days = [FIRST_DAY + timedelta(days=i) for i in range(count)]
    output = report([result_day(d, C=signal(d, 1, -1, 0)) for d in days])
    assert ("fewer than 20" in section(output, "C")) is warned
    assert "fewer than 20" in section(output, "A")


def test_project_imports_resolve_when_started_by_path(tmp_path):
    # Isolated mode adds neither the current folder nor PYTHONPATH, so only the
    # script itself can make the project importable. It is loaded, not run.
    script = Path(comparison.__file__).resolve()
    code = f"import runpy; runpy.run_path({str(script)!r}, run_name='loaded')"
    environment = {**os.environ, "LOG_DIR": str(tmp_path)}
    done = subprocess.run(
        [sys.executable, "-I", "-c", code],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=50,
    )
    assert done.returncode == 0, done.stderr
