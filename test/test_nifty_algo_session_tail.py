"""A prior session may lack only its tail after the 15:30 IST cash close."""

from datetime import date, datetime, time, timedelta

import pytest

from services.nifty_algo.market_data import IST, session_series
from services.nifty_algo.models import Candle
from services.nifty_algo.signal_engine import completed_series

TODAY = date(2026, 12, 30)
EXPIRY = date(2026, 12, 29)
EARLIER = [date(2026, 12, 23), date(2026, 12, 24), date(2026, 12, 28)]
NOW = datetime.combine(TODAY, time(10, 30), IST)
WARMUP_BARS = 80


def candles(day, end, skip=(), start=time(9, 15)):
    """Contiguous minutes from start up to end, without the skipped minutes."""
    bars = []
    at = datetime.combine(day, start, IST)
    while at < datetime.combine(day, end, IST):
        if at.time() not in skip:
            bars.append(
                Candle(
                    token="future",
                    start=at,
                    end=at + timedelta(minutes=1),
                    timeframe=1,
                    open=22000,
                    high=22001,
                    low=21999,
                    close=22000,
                    volume=1000,
                    provenance="DETERMINISTIC_FIXTURE",
                )
            )
        at += timedelta(minutes=1)
    return bars


def run(expiry_bars, close=time(15, 40), today_bars=None, now=NOW):
    days = [*EARLIER, EXPIRY, TODAY]
    windows = {
        day: (datetime.combine(day, time(9, 15), IST), datetime.combine(day, close, IST))
        for day in days
    }
    bars = [bar for day in EARLIER for bar in candles(day, close)]
    bars += expiry_bars
    bars += candles(TODAY, now.time()) if today_bars is None else today_bars
    return session_series(bars, windows, now)


def days_in(bars):
    return sorted({bar.start.astimezone(IST).date() for bar in bars})


@pytest.mark.parametrize("close", [time(15, 40), time(15, 45)])
def test_prior_session_ending_at_the_cash_close_keeps_the_warmup(close):
    entries, higher, current, discarded = run(candles(EXPIRY, time(15, 30)), close)
    assert discarded == []
    assert current
    assert days_in(entries) == days_in(higher) == [*EARLIER, EXPIRY, TODAY]
    assert len(completed_series(higher, NOW, "future", 15)) >= WARMUP_BARS
    # Nothing is invented after the last real candle of the short session.
    last = [bar for bar in entries if bar.start.astimezone(IST).date() == EXPIRY][-1]
    assert last.end == datetime.combine(EXPIRY, time(15, 30), IST)


@pytest.mark.parametrize(
    "expiry_bars",
    [
        pytest.param(candles(EXPIRY, time(15, 30), skip={time(12, 0)}), id="missing-1200"),
        pytest.param(candles(EXPIRY, time(15, 29)), id="missing-1529"),
        pytest.param(candles(EXPIRY, time(15, 40), skip={time(15, 32)}), id="missing-1532"),
        pytest.param(candles(EXPIRY, time(15, 30), skip={time(9, 15)}), id="missing-opening"),
        pytest.param([], id="no-candles"),
    ],
)
def test_prior_session_with_any_other_gap_is_discarded_with_earlier_ones(expiry_bars):
    entries, higher, current, discarded = run(expiry_bars)
    assert discarded == [EXPIRY.isoformat()]
    assert current
    assert days_in(entries) == days_in(higher) == [TODAY]


@pytest.mark.parametrize(
    ("now", "today_bars"),
    [
        pytest.param(NOW, candles(TODAY, time(10, 30), skip={time(10, 0)}), id="missing-1000"),
        pytest.param(
            datetime.combine(TODAY, time(15, 36), IST),
            candles(TODAY, time(15, 30)),
            id="missing-tail",
        ),
    ],
)
def test_todays_session_missing_a_minute_is_still_refused(now, today_bars):
    entries, _higher, current, discarded = run(
        candles(EXPIRY, time(15, 40)), today_bars=today_bars, now=now
    )
    assert not current
    assert discarded == []
    assert TODAY not in days_in(entries)


def test_evening_session_after_the_cash_close_still_needs_every_minute():
    window = (
        datetime.combine(EXPIRY, time(18, 0), IST),
        datetime.combine(EXPIRY, time(19, 0), IST),
    )
    for bars in ([], candles(EXPIRY, time(18, 50), start=time(18, 0))):
        assert session_series(bars, {EXPIRY: window}, NOW)[3] == [EXPIRY.isoformat()]
