"""One deterministic session in which every 3.3.0 gate passes, for CE and for PE."""

from datetime import timedelta
from functools import cache

from services.nifty_algo.market_data import aggregate
from services.nifty_algo.models import Candle
from test.test_nifty_algo_paper_executor import IST, NOW
from test.test_nifty_algo_pipeline import minute_rows

TOKEN = "15"
PIVOT = 25000
SIGNAL_AT = NOW - timedelta(minutes=30)


@cache
def signal_bars(direction, now=SIGNAL_AT):
    """Completed 5- and 15-minute candles; the PE series mirrors the CE prices."""

    def price(value):
        return value if direction == 1 else 2 * PIVOT - value

    days = {}
    for row in minute_rows():
        start = SIGNAL_AT.fromtimestamp(row["timestamp"], SIGNAL_AT.tzinfo)
        first, second = price(row["high"]), price(row["low"])
        days.setdefault(start.astimezone(IST).date(), []).append(
            Candle(
                token=TOKEN,
                start=start,
                end=start + timedelta(minutes=1),
                timeframe=1,
                open=price(row["open"]),
                high=max(first, second),
                low=min(first, second),
                close=price(row["close"]),
                volume=row["volume"],
                provenance="TEST_FIXTURE",
            )
        )
    entries, higher = [], []
    for minutes in days.values():
        entries.extend(aggregate(minutes, 5, now, minutes[0].start))
        higher.extend(aggregate(minutes, 15, now, minutes[0].start))
    return tuple(entries), tuple(higher)
