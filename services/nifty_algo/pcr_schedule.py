"""Scheduled NIFTY put-call ratio readings for strategy 3.4.0 and later.

One reading of the complete option chain is fetched over REST for each slot:
every 10 minutes from 09:30 to 14:40 IST. A stored 3.4.0 record keeps its own
hourly slots at half past, so its decisions replay unchanged.

From 3.7.0 the ratio counts only the ATM strike and ``pcr_strike_window`` strikes
on each side of it. ATM comes from the index price in the same reply, so the
strikes are fixed for one reading and chosen again at the next. The whole-chain
ratio is stored beside it as information and decides nothing.

A reading carries the time its fetch completed, which is when it became
available here. It is never an exchange timestamp: the broker reply states none.
"""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from pydantic import field_validator, model_validator

from utils.keyed_locks import KeyedLocks
from utils.logging import get_logger

from .calendar import next_eligible_session, nifty_session
from .config import CURRENT_STRATEGY_VERSION
from .contract_resolver import NIFTY_SHORT_TERM_STRIKE_INTERVAL, atm_reference
from .indicators import pcr as complete_pcr
from .models import PCR, Quote
from .native_data import _number
from .safe_logging import log_failure

IST = ZoneInfo("Asia/Kolkata")
SLOT_TIMES = tuple(time(*divmod(minute, 60)) for minute in range(9 * 60 + 30, 14 * 60 + 41, 10))
GRACE = timedelta(minutes=10)
HOURLY_SLOT_TIMES = tuple(time(hour, 30) for hour in range(9, 15))  # 3.4.0
HOURLY_GRACE = timedelta(minutes=15)
QUICK_RETRIES = 3
INDEX = ("NSE_INDEX", "NIFTY")
READING, FAILURE = "pcr_reading", "pcr_reading_failed"
# What a reading adds from 3.7.0. The chain values are None when a far quote failed.
NEAR_THE_MONEY = (
    "chain_value",
    "chain_call_total",
    "chain_put_total",
    "index_price",
    "atm_strike",
    "strikes",
)
_FETCHES = KeyedLocks(name="nifty-pcr-fetch")
logger = get_logger(__name__)


class ScheduledPCR(PCR):
    """A PCR whose ``source_time`` is the completion time of its REST fetch."""

    slot: datetime

    @field_validator("slot")
    @classmethod
    def scheduled_slot(cls, value):
        if value.tzinfo is None:
            raise ValueError("Timezone required")
        value = value.astimezone(IST)
        if value.time() not in SLOT_TIMES:
            raise ValueError("PCR slot must be a scheduled reading time")
        return value

    @model_validator(mode="after")
    def completed_after_slot(self):
        if self.source_time < self.slot:
            raise ValueError("PCR reading cannot complete before its slot")
        return self


def _timetable(config):
    """The slots and grace of the configuration's own strategy version."""
    if config.strategy_version == "3.4.0":
        return HOURLY_SLOT_TIMES, HOURLY_GRACE
    return SLOT_TIMES, GRACE


def valid_until(slot, config):
    """End of a slot's validity: the grace past the next slot, never overnight.

    The grace is 10 minutes (15 for a 3.4.0 record). The day's last reading is
    valid until the entry window closes.
    """
    slot = slot.astimezone(IST)
    slots, grace = _timetable(config)
    following = slots.index(slot.time()) + 1
    if following == len(slots):
        return datetime.combine(slot.date(), config.entry_before, IST)
    return datetime.combine(slot.date(), slots[following], IST) + grace


def _strikes_covered(config):
    """The part of a reading's scope that names its strikes."""
    if config.pcr_strike_window is None:
        return "ALL_LISTED_STRIKES"
    return f"ATM_AND_{config.pcr_strike_window}_STRIKES_EACH_SIDE"


def usable(pcr, now, config):
    """Whether this reading may decide an entry assessed at ``now``."""
    return (
        isinstance(pcr, ScheduledPCR)
        and pcr.kind == config.pcr_kind
        and pcr.coverage == 1
        and pcr.verified
        and pcr.scope.endswith(f":{_strikes_covered(config)}")
        and pcr.slot.astimezone(IST).time() in _timetable(config)[0]
        and pcr.source_time <= now < valid_until(pcr.slot, config)
    )


def current_slot(now, config):
    """The latest slot already due today, while its reading can still be used."""
    local = now.astimezone(IST)
    due = [at for at in _timetable(config)[0] if at <= local.time()]
    if not due:
        return None
    slot = datetime.combine(local.date(), due[-1], IST)
    return slot if now < valid_until(slot, config) else None


def _scope(config):
    """The settings that decide which contracts and which total a reading covers."""
    scope = {
        "kind": config.pcr_kind,
        "pcr_expiry": config.pcr_expiry.isoformat() if config.pcr_expiry else None,
        "avoid_expiry_day": config.avoid_expiry_day,
    }
    if config.pcr_strike_window is not None:
        scope["pcr_strike_window"] = config.pcr_strike_window
    return scope


def _stored(store, user_id, kind, config):
    scope = _scope(config)
    return [
        row["payload"]
        for row in store.events(user_id, kind=kind, limit=20)
        if scope.items() <= row["payload"].items()
        # A whole-chain scope is a subset of a windowed one, so absence must match too.
        and row["payload"].get("pcr_strike_window") == config.pcr_strike_window
    ]


def _reading(payload):
    return ScheduledPCR(
        value=payload["value"],
        kind=payload["kind"],
        scope=payload["scope"],
        source_time=payload["completed_at"],
        slot=payload["slot"],
        coverage=1,
        verified=True,
    )


def _unavailable(store, user_id, config, now):
    """Why no reading is usable now, as a code the page puts into words."""
    session = nifty_session(user_id, now, store=store)
    if session["status"] in (
        "CALENDAR_UNAPPROVED",
        "CALENDAR_DISAGREEMENT",
        "SESSION_WINDOW_UNAVAILABLE",
    ):
        return "PCR_CALENDAR_UNCONFIRMED"
    if session["status"] != "TRADING":
        return "PCR_MARKET_CLOSED"
    if now.astimezone(IST).time() < _timetable(config)[0][0]:
        return "PCR_FIRST_READING_PENDING"
    slot = current_slot(now, config)
    if slot is None:
        return "PCR_ENTRY_WINDOW_CLOSED"
    failed = next(iter(_stored(store, user_id, FAILURE, config)), None)
    if failed and failed["slot"] == slot.isoformat():
        return failed["reason"]
    return "PCR_READING_DUE"


def read(store, user_id, config, now):
    """The latest stored reading valid at ``now``. Never starts a fetch."""
    for payload in _stored(store, user_id, READING, config):
        reading = _reading(payload)
        if usable(reading, now, config):
            return {
                "pcr": reading,
                "reason": None,
                "expected_contracts": payload["contracts"],
                "observed_contracts": payload["contracts"],
                "timestamp_policy": "REST_FETCH_COMPLETION_V1",
                **{
                    key: payload[key]
                    for key in (
                        "scope",
                        "slot",
                        "started_at",
                        "completed_at",
                        "expiry",
                        "zero_oi_contracts",
                        "call_total",
                        "put_total",
                    )
                },
                **{key: payload[key] for key in NEAR_THE_MONEY if key in payload},
            }
    return {
        "pcr": None,
        "reason": _unavailable(store, user_id, config, now),
        "scope": None,
        "timestamp_policy": "REST_FETCH_COMPLETION_V1",
    }


def _next_slot(store, user_id, config, now):
    local = now.astimezone(IST)
    day = local.date()
    try:
        while True:
            window = nifty_session(user_id, day, store=store)["window"]
            for at in _timetable(config)[0]:
                slot = datetime.combine(day, at, IST)
                if window and slot > local and window[0] <= slot < window[1]:
                    return slot.isoformat()
            day = next_eligible_session(user_id, day, store=store)
    except ValueError:
        return None


def status(store, user_id, config, now, *, monitoring):
    """What the page shows: the usable reading, or why there is none."""
    if config.strategy_version != CURRENT_STRATEGY_VERSION:
        return {
            "value": None,
            "taken_at": None,
            "next_reading_at": None,
            "reason": "PCR_STRATEGY_UPDATE_PENDING",
            "strikes": None,
            "chain_value": None,
        }
    current = read(store, user_id, config, now)
    reason = current["reason"]
    if not monitoring and reason in ("PCR_FIRST_READING_PENDING", "PCR_READING_DUE"):
        reason = "PCR_MONITOR_DISCONNECTED"
    return {
        "value": current["pcr"].value if current["pcr"] else None,
        "taken_at": current.get("completed_at"),
        "next_reading_at": _next_slot(store, user_id, config, now),
        "reason": reason,
        "strikes": 2 * config.pcr_strike_window + 1,
        "chain_value": current.get("chain_value"),
    }


class ReadingRejected(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _rows_of(results, keys):
    return [row for row in results if (row.get("exchange"), row.get("symbol")) in keys]


def _near_the_money(contracts, results, window):
    """The index price, ATM strike, strikes and contracts that one reading counts."""
    rows = _rows_of(results, {INDEX})
    data = rows[0].get("data") if len(rows) == 1 and not rows[0].get("error") else None
    price = _number(data.get("ltp"), positive=True) if isinstance(data, dict) else None
    if price is None:
        raise ReadingRejected("PCR_INDEX_PRICE_UNAVAILABLE")
    atm = atm_reference([item.strike for item in contracts], price)
    if atm is None:
        raise ReadingRejected("PCR_ATM_UNAVAILABLE")
    # Every step of the exchange's grid, so a gap is refused and never bridged with
    # a strike farther out. The same rule atm_reference applies next to the price.
    step = NIFTY_SHORT_TERM_STRIKE_INTERVAL
    strikes = [atm + step * offset for offset in range(-window, window + 1)]
    near = [item for item in contracts if item.strike in strikes]
    if {(item.strike, item.kind) for item in near} != {
        (strike, side) for strike in strikes for side in ("CE", "PE")
    }:
        raise ReadingRejected("PCR_NEAR_STRIKE_MISSING")
    return price, atm, strikes, near


def _count(contracts, results, kind, scope, completed, *, require_pairs=False):
    """The ratio, totals and zero-OI count of exactly these contracts, or a rejection."""
    rows = {(row.get("exchange"), row.get("symbol")): row for row in results}
    if len(results) != len(contracts) or set(rows) != {(i.exchange, i.symbol) for i in contracts}:
        raise ReadingRejected("PCR_CONTRACT_MISSING")
    field = "oi" if kind == "OI" else "volume"
    quotes, totals, zero_oi = {}, {"CE": 0, "PE": 0}, 0
    for item in contracts:
        row = rows[(item.exchange, item.symbol)]
        data = row.get("data")
        if row.get("error") or not isinstance(data, dict) or data.get(field) is None:
            raise ReadingRejected("PCR_CONTRACT_ERROR")
        try:
            quote = Quote(
                token=item.token,
                source_time=completed,
                received_time=completed,
                provider="OPENALGO_REST_QUOTES",
                **{field: data[field]},
            )
        except ValueError:
            raise ReadingRejected("PCR_CONTRACT_ERROR") from None
        quotes[item.token] = quote
        totals[item.kind] += getattr(quote, field)
        # Some brokers report a missing open interest as 0, so it is counted.
        zero_oi += not data.get("oi")
    if totals["CE"] == 0:
        raise ReadingRejected("PCR_CALL_TOTAL_ZERO")
    # The websocket PCR's completeness rules, without its age limits. The whole chain
    # is not paired: an expiry normally lists some strikes with only a CE or only a PE.
    result = complete_pcr(
        contracts, quotes, kind, scope, completed, verified=True, require_pairs=require_pairs
    )
    if result is None:
        raise ReadingRejected("MASTER_UNIVERSE_INVALID")
    return result.value, totals, zero_oi


def _multiquotes(symbols, api_key):
    from services.quotes_service import get_multiquotes

    return get_multiquotes(symbols=symbols, api_key=api_key)


def _auth(user_id):
    from database.auth_db import get_api_key_for_tradingview, get_broker_name

    key = get_api_key_for_tradingview(user_id)
    return key, get_broker_name(key) if key else None


class PcrSchedule:
    """Takes each due reading once and retries it until its slot has one."""

    def __init__(self, store, user_id, native, *, clock, quotes=None, auth=None):
        self.store, self.user_id, self.native, self.clock = store, user_id, native, clock
        self.quotes, self.auth = quotes or _multiquotes, auth or _auth
        self._begin(None)

    def _begin(self, attempt):
        self.attempt, self.done = attempt, False
        self.failures, self.retry_at, self.reason = 0, None, None

    def refresh(self, config):
        """Fetch the current slot when it is due; return the stored payload or None."""
        with _FETCHES.try_hold(self.user_id, timeout=0) as held:
            if not held:
                return None
            now = self.clock()
            slot = current_slot(now, config)
            if slot is None:
                return None
            attempt = (slot, _scope(config))
            if attempt != self.attempt:
                self._begin(attempt)
            if self.done or (self.retry_at is not None and now < self.retry_at):
                return None
            window = nifty_session(self.user_id, now, store=self.store)["window"]
            if not window or not window[0] <= slot or now >= window[1]:
                return None
            if any(
                payload["slot"] == slot.isoformat()
                for payload in _stored(self.store, self.user_id, READING, config)
            ):
                self.done = True
                return None
            try:
                payload, unpaired = self._fetch(config, slot)
                completed = datetime.fromisoformat(payload["completed_at"])
                self.store.record_event(self.user_id, READING, payload, completed)
            except ReadingRejected as exc:
                self._failed(config, slot, exc.reason)
                return None
            except Exception as exc:
                log_failure(logger, "NIFTY PCR reading", exc)
                self._failed(config, slot, "PCR_QUOTES_UNAVAILABLE")
                return None
            self.done = True
            logger.info(
                "NIFTY PCR reading slot=%s expiry=%s contracts=%d unpaired_strikes=%d "
                "zero_oi=%d calls=%d puts=%d value=%.4f atm=%s chain_value=%s",
                payload["slot"],
                payload["expiry"],
                payload["contracts"],
                unpaired,
                payload["zero_oi_contracts"],
                payload["call_total"],
                payload["put_total"],
                payload["value"],
                payload.get("atm_strike"),
                payload.get("chain_value"),
            )
            return payload

    def _failed(self, config, slot, reason):
        now = self.clock()
        self.failures += 1
        self.retry_at = now + timedelta(seconds=20 if self.failures <= QUICK_RETRIES else 60)
        if reason == self.reason:
            return
        self.reason = reason
        logger.warning("NIFTY PCR reading failed slot=%s reason=%s", slot.isoformat(), reason)
        self.store.record_event(
            self.user_id,
            FAILURE,
            {**_scope(config), "slot": slot.isoformat(), "reason": reason},
            now,
        )

    def _fetch(self, config, slot):
        key, broker = self.auth(self.user_id)
        if not key:
            raise ReadingRejected("MARKET_DATA_AUTH_UNAVAILABLE")
        started = self.clock()
        universe = self.native.pcr_contracts(config, started)
        contracts = universe["contracts"]
        if universe["reason"]:
            raise ReadingRejected(universe["reason"])
        if not contracts:
            raise ReadingRejected("PCR_EXPIRY_UNAVAILABLE")
        if universe["broker"] != broker:
            raise ReadingRejected("INSTRUMENT_MASTER_BROKER_MISMATCH")
        window = config.pcr_strike_window
        wanted = [(i.exchange, i.symbol) for i in contracts]
        ok, response, _ = self.quotes(
            symbols=[
                {"symbol": symbol, "exchange": exchange}
                for exchange, symbol in ([] if window is None else [INDEX]) + wanted
            ],
            api_key=key,
        )
        completed = self.clock()
        if not ok or response.get("status") != "success":
            raise ReadingRejected("PCR_QUOTES_UNAVAILABLE")
        results, kind = response["results"], config.pcr_kind
        scope = f"NIFTY:NFO:{universe['expiry']}:{_strikes_covered(config)}"
        if window is None:
            counted, extra = contracts, {}
            value, totals, zero_oi = _count(contracts, results, kind, scope, completed)
        else:
            price, atm, strikes, counted = _near_the_money(contracts, results, window)
            value, totals, zero_oi = _count(
                counted,
                _rows_of(results, {(i.exchange, i.symbol) for i in counted}),
                kind,
                scope,
                completed,
                require_pairs=True,
            )
            try:
                chain, chain_totals, _ = _count(
                    contracts, _rows_of(results, set(wanted)), kind, scope, completed
                )
            except ReadingRejected:
                # Information only: a failed far quote never blocks the reading.
                chain, chain_totals = None, {"CE": None, "PE": None}
            extra = {
                "chain_value": chain,
                "chain_call_total": chain_totals["CE"],
                "chain_put_total": chain_totals["PE"],
                "index_price": price,
                "atm_strike": int(atm),
                "strikes": [int(strike) for strike in strikes],
            }
        sides = {side: {item.strike for item in contracts if item.kind == side} for side in totals}
        payload = {
            **_scope(config),
            "value": value,
            "slot": slot.isoformat(),
            "started_at": started.isoformat(),
            "completed_at": completed.isoformat(),
            "expiry": universe["expiry"].isoformat(),
            "scope": scope,
            "contracts": len(counted),
            "zero_oi_contracts": zero_oi,
            "call_total": totals["CE"],
            "put_total": totals["PE"],
            **extra,
        }
        return payload, len(sides["CE"] ^ sides["PE"])
