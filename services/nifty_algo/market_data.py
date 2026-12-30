"""Causal candles: no interpolation, no synthetic volume, no incomplete aggregates."""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from .models import Candle

IST = ZoneInfo("Asia/Kolkata")
# On monthly expiry day the broker's history for the new front future can stop at
# the cash close, although the NFO session window runs later.
CASH_CLOSE = time(15, 30)


def session_series(bars, windows, now):
    """Shared PAPER/replay completeness policy using only available minutes.

    Drop history through the latest incomplete prior session. Refuse a current
    session with a missing minute, opening bucket or confirmation bucket.
    A prior session may lack only its tail after CASH_CLOSE.
    Windows must be causal calendar evidence supplied by the caller.
    """
    today = now.astimezone(IST).date()
    entries, higher = [], []
    current_complete = False
    discarded = []
    for day, window in sorted(windows.items()):
        if window is False and day <= today:
            entries, higher = [], []
            discarded.append(day.isoformat())
        if not window or day > today:
            continue
        opening, closing = window
        minutes = [
            b for b in bars if b.complete and opening <= b.start and b.end <= min(now, closing)
        ]
        count = max(0, int((min(now, closing) - opening).total_seconds() // 60))
        if day < today:
            required_end = min(datetime.combine(day, CASH_CLOSE, IST), closing)
            required = int((required_end - opening).total_seconds() // 60)
            # Only the tail may be absent: what is present is still checked for gaps below.
            if 0 < required <= len(minutes) < count:
                count = len(minutes)
        complete = len(minutes) == count and all(
            b.start == opening + timedelta(minutes=i) and b.end == b.start + timedelta(minutes=1)
            for i, b in enumerate(minutes)
        )
        entry = aggregate(minutes, 5, now, opening)
        confirmation = aggregate(minutes, 15, now, opening)
        complete = complete and (count < 5 or bool(entry) and entry[0].start == opening)
        complete = complete and (
            count < 15 or bool(confirmation) and confirmation[0].start == opening
        )
        if not complete:
            if day < today:
                entries, higher = [], []
                discarded.append(day.isoformat())
            continue
        entries.extend(entry)
        higher.extend(confirmation)
        if day == today:
            current_complete = count >= 5
    return entries, higher, current_complete, discarded


def aggregate(bars, minutes, now, session_open=None):
    if minutes not in (1, 5, 15):
        raise ValueError("Unsupported candle timeframe")
    if len({bar.token for bar in bars}) > 1 or any(bar.timeframe != 1 for bar in bars):
        raise ValueError("Aggregation requires one instrument's minute bars")
    if any(left.start >= right.start for left, right in zip(bars, bars[1:], strict=False)):
        raise ValueError("Duplicate or out-of-order minute bars")
    groups = {}
    for bar in bars:
        if not bar.complete or bar.end > now:
            continue
        anchor = session_open
        if anchor is None:
            raise ValueError("Effective session opening timestamp required")
        if anchor.tzinfo is None:
            raise ValueError("Session opening timestamp requires timezone")
        if bar.start.astimezone(IST).date() != anchor.astimezone(IST).date():
            continue
        offset = int((bar.start - anchor).total_seconds() // 60)
        if offset < 0:
            continue
        start = anchor + timedelta(minutes=offset // minutes * minutes)
        groups.setdefault(start, []).append(bar)
    result = []
    for start, group in sorted(groups.items()):
        group.sort(key=lambda b: b.start)
        end = start + timedelta(minutes=minutes)
        if (
            end > now
            or len(group) != minutes
            or any(b.start != start + timedelta(minutes=i) for i, b in enumerate(group))
        ):
            continue
        result.append(
            Candle(
                token=group[0].token,
                start=start,
                end=end,
                timeframe=minutes,
                open=group[0].open,
                high=max(b.high for b in group),
                low=min(b.low for b in group),
                close=group[-1].close,
                volume=sum(b.volume for b in group)
                if all(b.volume is not None for b in group)
                else None,
                provenance=group[-1].provenance,
            )
        )
    return result


class CandleBuilder:
    def __init__(self):
        self.current = {}
        self.previous = {}
        self.valid_start = {}

    def push(self, quote, instrument):
        if quote.ltp is None:
            return None
        old = self.previous.get(quote.token)
        if old and (
            quote.source_time < old.source_time
            or (quote.source_time == old.source_time and quote.sequence <= old.sequence)
        ):
            return None
        self.previous[quote.token] = quote
        start = quote.source_time.replace(second=0, microsecond=0)
        current = self.current.get(quote.token)
        emitted = None
        if current is None or start > current.start:
            if current is not None and self.valid_start.get(quote.token):
                emitted = current.model_copy(update={"complete": True})
            # First observed minute is partial. A consecutive minute boundary proves its next start.
            valid = current is not None and start == current.end
            self.valid_start[quote.token] = valid
            self.current[quote.token] = Candle(
                token=quote.token,
                start=start,
                end=start + timedelta(minutes=1),
                timeframe=1,
                open=float(quote.ltp),
                high=float(quote.ltp),
                low=float(quote.ltp),
                close=float(quote.ltp),
                volume=0
                if instrument.kind != "SPOT" and quote.volume is not None and old is not None
                else None,
                complete=False,
                provenance=quote.provider,
            )
            current = self.current[quote.token]
        current.high = max(current.high, float(quote.ltp))
        current.low = min(current.low, float(quote.ltp))
        current.close = float(quote.ltp)
        if current.volume is not None and old is not None:
            same_day = (
                old.source_time.astimezone(IST).date() == quote.source_time.astimezone(IST).date()
            )
            if (
                quote.volume is None
                or old.volume is None
                or quote.volume < old.volume
                or not same_day
            ):
                current.volume = None
            else:
                current.volume += quote.volume - old.volume
        return emitted
