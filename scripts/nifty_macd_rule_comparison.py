r"""Compare five MACD entry rules for NIFTY Algo on past candles. Offline and read-only.

Run from the repository root while the OpenAlgo app is running and logged in to the broker:
    .\.venv\Scripts\python.exe scripts\nifty_macd_rule_comparison.py

Only the MACD condition differs between variants. Every rule and indicator is the
strategy's own code; this file adds no trading logic and changes no setting.
"""

import json
import os
import sqlite3
import sys
import tempfile
import time as clock
from contextlib import closing
from datetime import date, datetime, time, timedelta
from pathlib import Path
from statistics import mean, median

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Relative to ROOT. The app's own database modules then cannot write either.
READ_ONLY_URL = "sqlite:///file:db/openalgo.db?mode=ro&uri=true"

if __name__ == "__main__":
    # Before any project import: those modules read the environment when imported.
    if not (ROOT / ".env").is_file():
        raise SystemExit("OpenAlgo has no .env file in this folder. Set up the app first.")
    os.chdir(ROOT)
    load_dotenv(ROOT / ".env", override=True)
    os.environ["DATABASE_URL"] = READ_ONLY_URL
    # Importing utils.logging trims errors.jsonl in LOG_DIR; leave the app's own log alone.
    os.environ["LOG_DIR"] = str(Path(tempfile.gettempdir()) / "nifty_macd_rule_comparison_log")
    os.environ["LOG_LEVEL"] = "CRITICAL"

from services.nifty_algo.assessment import _candles, _session, _window
from services.nifty_algo.config import active_configuration
from services.nifty_algo.market_data import session_series
from services.nifty_algo.native_data import NativeDataAdapter
from services.nifty_algo.session_policy import IST
from services.nifty_algo.signal_engine import Rules

APP_URL = "http://127.0.0.1:5000"
FETCH_DAYS, CHUNK_DAYS, REQUEST_GAP_SECONDS = 90, 15, 1.1
HISTORY_DAYS = 9  # the window assessment.py requests
FIRST_CHECK, LAST_CHECK, EXIT_BY = time(10, 30), time(14, 45), time(15, 10)
HOLD = timedelta(minutes=45)
MIN_DAYS, MIN_SIGNALS = 30, 20
# name: (description, oldest crossover age, zero line required)
VARIANTS = {
    "A": ("Current rule: age at most 2, zero line required", 2, True),
    "B": ("Age at most 5, zero line required", 5, True),
    "C": ("Age at most 8, zero line required", 8, True),
    "D": (
        "No age limit; crossover, histogram and zero line all match SuperTrend",
        sys.maxsize,
        True,
    ),
    "E": ("Age at most 2, zero line not required", 2, False),
}


def variant_configs(config):
    # model_copy does not run the validators, so the saved limits stay strict everywhere else.
    return {
        name: config.model_copy(update={"crossover_freshness": age, "macd_zero_required": zero})
        for name, (_text, age, zero) in VARIANTS.items()
    }


def session_window(day, exchange):
    """The app's market calendar, without special sessions, which the strategy never trades."""
    window = _session(day, exchange)
    return None if window and window["is_special"] else window


def outcome(bars, signal_at, side):
    """Points in the signal direction from the first price after the signal candle closed."""
    stop = min(signal_at + HOLD, datetime.combine(signal_at.date(), EXIT_BY, IST))
    path = [bar for bar in bars if bar.start >= signal_at and bar.end <= stop]
    sign, reference = (1 if side == "CE" else -1), path[0].open
    moves = [sign * (price - reference) for bar in path for price in (bar.high, bar.low)]
    return {
        "best": max(moves),
        "worst": min(moves),
        "end": sign * (path[-1].close - reference),
    }


def evaluate_day(day, rows, token, config, session_reader):
    exit_at = datetime.combine(day, EXIT_BY, IST)
    first, last = (datetime.combine(day, value, IST) for value in (FIRST_CHECK, LAST_CHECK))
    try:
        bars, windows = _candles(
            rows, token, exit_at, day - timedelta(days=HISTORY_DAYS), session_reader
        )
    except ValueError:
        return {"day": day, "skipped": "its 9-day history holds an invalid candle"}
    if windows[day][0] > first or windows[day][1] < exit_at:
        return {"day": day, "skipped": "the session does not cover 10:30 to 15:10"}
    if not session_series(bars, windows, exit_at)[2]:
        return {"day": day, "skipped": "1-minute candles are missing between the open and 15:10"}
    # Earlier sessions are closed at every check, so they are aggregated once.
    earlier = {past: window for past, window in windows.items() if past != day}
    past_entry, past_higher, _complete, _discarded = session_series(bars, earlier, first)
    today = [bar for bar in bars if bar.start >= windows[day][0]]
    result = {"day": day, "checks": 0, "others_pass": 0, "signals": {}}
    variants, now = variant_configs(config), first
    while now <= last:
        # session_series drops every candle that had not closed by `now`.
        entry, higher, _complete, _discarded = session_series(today, {day: windows[day]}, now)
        entry, higher = past_entry + entry, past_higher + higher
        for name, variant in variants.items():
            decision = Rules().evaluate(entry, higher, None, now, variant, name, token)
            states = {check["rule"]: check["state"] for check in decision["checks"]}
            others_pass = _others_pass(states)
            if not others_pass:
                break  # the other rules are the same for every variant
            if states["R-MACD"] == "PASS" and name not in result["signals"]:
                result["signals"][name] = {
                    "at": now,
                    "side": decision["side"],
                    "age": decision["snapshot"]["macd"]["cross_age"],
                    **outcome(today, now, decision["side"]),
                }
        if now == first and states["R-WARMUP"] != "PASS":
            return {
                "day": day,
                "skipped": f"too little warm-up at 10:30: {len(entry)} five-minute and "
                f"{len(higher)} fifteen-minute candles, 80 of each needed",
            }
        result["checks"] += 1
        result["others_pass"] += others_pass
        now += timedelta(minutes=5)
    return result


def _others_pass(states):
    """Every rule except MACD, which is compared, and PCR, which has no past data."""
    return all(state == "PASS" for rule, state in states.items() if rule not in ("R-MACD", "R-PCR"))


def compare(rows, token, config, session_reader, end):
    results, day = [], datetime.fromtimestamp(rows[0]["timestamp"], IST).date()
    while day <= end:
        if _window(day, session_reader):
            start = datetime.combine(day - timedelta(days=HISTORY_DAYS), time(), IST).timestamp()
            stop = datetime.combine(day + timedelta(days=1), time(), IST).timestamp()
            recent = [row for row in rows if start <= row["timestamp"] < stop]
            results.append(evaluate_day(day, recent, token, config, session_reader))
        day += timedelta(days=1)
    return results


def fetch(client, api_key, symbol, end, sleep=clock.sleep):
    """Up to 90 days of 1-minute candles, newest range first."""
    rows, empty = {}, []
    for index in range(FETCH_DAYS // CHUNK_DAYS):
        if index:
            sleep(REQUEST_GAP_SECONDS)
        last = end - timedelta(days=index * CHUNK_DAYS)
        first = last - timedelta(days=CHUNK_DAYS - 1)
        chunk = _request(client, api_key, symbol, first, last)
        if not chunk and not index:
            # The front contract always has recent candles, so do not try older ranges.
            raise SystemExit(
                f"No candles came back for {symbol}. Your broker login may have expired: "
                "log in to your broker in OpenAlgo, then run this again."
            )
        if not chunk:
            empty.append([first.isoformat(), last.isoformat()])
        rows.update((row["timestamp"], row) for row in chunk)
    return {"rows": [rows[stamp] for stamp in sorted(rows)], "empty": sorted(empty)}


def _request(client, api_key, symbol, first, last):
    # No server text is repeated in a message: it could echo the request and its key.
    try:
        response = client.post(
            f"{APP_URL}/api/v1/history",
            json={
                "apikey": api_key,
                "symbol": symbol,
                "exchange": "NFO",
                "interval": "1m",
                "start_date": first.isoformat(),
                "end_date": last.isoformat(),
            },
        )
        if response.status_code == 200:
            return response.json()["data"]
    except httpx.ConnectError:
        raise SystemExit(
            f"OpenAlgo is not running at {APP_URL}. Start it, log in to your broker, "
            "then run this again."
        ) from None
    except httpx.HTTPError:
        raise SystemExit(
            "OpenAlgo did not answer the price history request in time. Check that the app "
            "is working, then run this again."
        ) from None
    except (ValueError, KeyError, TypeError):
        pass
    raise SystemExit(
        "OpenAlgo could not fetch price history. Your broker login may have expired: "
        "log in to your broker in OpenAlgo, then run this again."
    )


def cached(path, fetch_candles):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = fetch_candles()
    partial = path.with_suffix(".tmp")
    partial.write_text(json.dumps(data), encoding="utf-8")
    partial.replace(path)
    return data


def last_finished_day(now):
    """Today only once its session is over, so a cached day is never half a day."""
    return now.date() if now.time() >= time(15, 45) else now.date() - timedelta(days=1)


def front_future(now, instrument_loader=None):
    futures = [
        row
        for row in NativeDataAdapter(instrument_loader=instrument_loader)._instruments(now)
        if row["kind"] == "FUT"
    ]
    if not futures:
        raise SystemExit(
            "OpenAlgo has no current NIFTY future in its contract list. Log in to your broker "
            "so the contracts download, then run this again."
        )
    return min(futures, key=lambda row: (row["expiry"], row["symbol"]))


def saved_state(path):
    if not path.is_file():
        raise SystemExit("The OpenAlgo database was not found at db/openalgo.db.")
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
            row = db.execute(
                "SELECT user_id, configuration FROM nifty_algo_state ORDER BY updated_at DESC"
            ).fetchone()
    except sqlite3.Error:
        row = None
    if row is None:
        raise SystemExit("NIFTY Algo has no saved settings yet. Open it in OpenAlgo once first.")
    try:
        return row[0], active_configuration(json.loads(row[1]))
    except ValueError:
        raise SystemExit(
            "The saved NIFTY Algo settings are not valid for the current strategy version. "
            "Review and save them in OpenAlgo, then run this again."
        ) from None


def _variant_lines(name, evaluated):
    found = [day["signals"][name] for day in evaluated if name in day["signals"]]
    lines = [
        "",
        f"{name}. {VARIANTS[name][0]}",
        f"  Days evaluated: {len(evaluated)}",
        f"  Checks evaluated: {sum(day['checks'] for day in evaluated)}",
        f"  Checks where all other rules pass: {sum(day['others_pass'] for day in evaluated)}",
        f"  Days with at least one signal: {len(found)}",
    ]
    if len(found) < MIN_SIGNALS:
        lines.append(f"  WARNING: fewer than {MIN_SIGNALS} signals. Too few to judge this rule.")
    if not found:
        return lines
    lines.append(f"  {'First signal of each day':<31}{'Best':>10}{'Worst':>10}{'At end':>10}")

    def row(label, values):
        return f"  {label:<31}" + "".join(f"{value:>+10.2f}" for value in values)

    columns = [[signal[key] for signal in found] for key in ("best", "worst", "end")]
    for signal in found:
        label = f"{signal['at']:%Y-%m-%d %H:%M}  {signal['side']}  age {signal['age']}"
        lines.append(row(label, (signal["best"], signal["worst"], signal["end"])))
    lines.append(row("Average", map(mean, columns)))
    lines.append(row("Median", map(median, columns)))
    lines.append(f"  Ended positive: {sum(move > 0 for move in columns[2])} of {len(found)}")
    return lines


def report(results, future, config, data, cache_path):
    evaluated = [day for day in results if "skipped" not in day]
    skipped = [day for day in results if "skipped" in day]
    fetched = [datetime.fromtimestamp(data["rows"][i]["timestamp"], IST).date() for i in (0, -1)]
    zero = "required" if config.macd_zero_required else "not required"
    lines = [
        "NIFTY Algo MACD rule comparison (offline, read-only)",
        f"Contract: {future['symbol']}, 1-minute candles from {fetched[0]} to {fetched[1]}",
        f"Cache file (delete it to fetch again): {cache_path}",
        f"Saved MACD setting: age at most {config.crossover_freshness}, zero line {zero}",
        f"Days evaluated: {evaluated[0]['day']} to {evaluated[-1]['day']}, {len(evaluated)} days"
        if evaluated
        else "Days evaluated: none",
    ]
    if len(evaluated) < MIN_DAYS:
        lines.append(f"WARNING: fewer than {MIN_DAYS} evaluated days. Treat every figure as weak.")
    lines += [
        "",
        "How to read this:",
        "- Moves are NIFTY future points before costs. They are not option profit or loss.",
        "- Past PCR is not available, so R-PCR is left out of the pass decision for every rule.",
        "  Live checks could still have blocked some of these signals.",
        "- Moves start at the first price after the signal candle closes and run for 45 minutes,",
        "  stopping at 15:10, so signals after 14:25 have less time.",
        "- This contract is the front month today. On earlier days it was a later month with",
        "  thinner trading, so its volume, VWAP and trend readings can differ from the contract",
        "  the strategy would have used then.",
        "- All rules are measured on the same days with no separate test period, so differences",
        "  between them can be chance.",
    ]
    if data["empty"]:
        lines += ["", "No candles returned for (not listed yet, or the broker did not answer):"]
        lines += [f"  {first} to {last}" for first, last in data["empty"]]
    lines += ["", f"Days skipped: {len(skipped)}"]
    lines += [f"  {day['day']}: {day['skipped']}" for day in skipped]
    for name in VARIANTS:
        lines += _variant_lines(name, evaluated)
    return "\n".join(lines)


def main():
    from database.auth_db import get_api_key_for_tradingview

    now = datetime.now(IST)
    user, config = saved_state(ROOT / "db" / "openalgo.db")
    future, end = front_future(now), last_finished_day(now)

    def fetch_candles():
        api_key = get_api_key_for_tradingview(user)
        if not api_key:
            raise SystemExit("No OpenAlgo API key is saved. Create one on the API Key page first.")
        print(f"Fetching up to {FETCH_DAYS} days of {future['symbol']} candles...", flush=True)
        # trust_env=False: a proxy setting must never carry the key off this computer.
        with httpx.Client(timeout=120, trust_env=False) as client:
            return fetch(client, api_key, future["symbol"], end)

    cache_path = Path(tempfile.gettempdir()) / f"nifty_macd_rules_{future['symbol']}_{end}.json"
    data = cached(cache_path, fetch_candles)
    results = compare(data["rows"], future["token"], config, session_window, end)
    if not results:
        raise SystemExit("The app's market calendar returned no trading day for these candles.")
    print(report(results, future, config, data, cache_path))


if __name__ == "__main__":
    main()
