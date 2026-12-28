"""PDF reports and their email delivery. Read-only over feature data; never orders.

Kinds:

- ``DAILY`` (``YYYY-MM-DD``): each approved ``TRADING`` session, once its window
  has closed plus ``REPORT_GRACE``. A session with no primary entry is the
  ``ZERO_TRADE`` variant of the same report and lists why.
- ``MILESTONE`` (``YYYY-MM-LOSS_LOCK`` / ``YYYY-MM-PROFIT_LOCK``): a monthly lock
  latched on ``nifty_algo_month``. Its id is appended to the month row's
  ``milestone_report_ids``.
- ``MONTH_END`` (``YYYY-MM``): the monthly summary, after the last approved
  ``TRADING`` session of the IST month has closed. "Month-end" and "monthly"
  name the same report: same period, same trigger, same content.

Generation and delivery run from the runner's own scheduler job, never a request
thread and never the 1-second protection job. Each tick is bounded: at most
``GENERATIONS_PER_TICK`` PDFs and ``SENDS_PER_TICK`` emails, and every SMTP socket
operation times out after ``SMTP_TIMEOUT_SECONDS``. The job stays on the
scheduler's own worker (a green thread under eventlet), because the sockets are
patched there; a real OS thread would run patched sockets off the hub.
"""

import os
import re
import tempfile
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from utils.logging import get_logger

from .calendar import IST, nifty_session
from .report_labels import code_label, reason_label
from .report_pdf import (
    Column,
    bullets,
    count,
    day_text,
    facts,
    money,
    month_text,
    percent,
    pnl,
    render_pdf,
    stats,
    table,
    time_text,
)

logger = get_logger(__name__)

KINDS = ("DAILY", "MILESTONE", "MONTH_END")
PERIOD_PATTERNS = {
    "DAILY": r"\d{4}-\d{2}-\d{2}",
    "MILESTONE": r"\d{4}-\d{2}-(LOSS|PROFIT)_LOCK",
    "MONTH_END": r"\d{4}-\d{2}",
}
REPORT_GRACE = timedelta(minutes=10)
SCAN_DAYS_PER_TICK = 14  # Durable backlog scan, bounded per scheduler tick
BLOCKED_RECHECKS_PER_TICK = 6  # Recheck unknown dates without starving fresh periods
MAX_GENERATION_ATTEMPTS = 3
MAX_DELIVERY_ATTEMPTS = 5
BACKOFF_BASE_SECONDS = 60
CLAIM_LEASE_SECONDS = 300
SMTP_TIMEOUT_SECONDS = 20.0
GENERATIONS_PER_TICK = 3
SENDS_PER_TICK = 1
DEFAULT_CLOSE = time(15, 30)
SMTP_REQUIRED = ("smtp_server", "smtp_port", "smtp_username", "smtp_password", "smtp_from_email")


def backoff(attempts):
    """Delay before the next attempt after ``attempts`` failures: 1, 2, 4, 8 minutes."""
    return timedelta(seconds=BACKOFF_BASE_SECONDS * 2 ** (max(attempts, 1) - 1))


def user_directory(user_id):
    """A path-safe, collision-free directory name; the raw id never reaches the path."""
    slug = re.sub(r"[^A-Za-z0-9_-]", "_", str(user_id))[:40].strip("_") or "user"
    return f"{slug}-{sha256(str(user_id).encode()).hexdigest()[:12]}"


def relative_path(user_id, kind, period_key):
    if kind not in KINDS or not re.fullmatch(PERIOD_PATTERNS[kind], str(period_key)):
        raise ValueError("REPORT_PERIOD_INVALID")
    return f"{user_directory(user_id)}/{kind.lower()}/{period_key}.pdf"


def resolve_report_path(root, relative):
    """Resolve a stored relative path, refusing anything outside the reports root."""
    base = Path(root).resolve()
    if not relative or Path(relative).is_absolute():
        raise ValueError("REPORT_PATH_INVALID")
    candidate = (base / relative).resolve()
    if candidate == base or not candidate.is_relative_to(base) or candidate.suffix != ".pdf":
        raise ValueError("REPORT_PATH_INVALID")
    return candidate


def write_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".report-", suffix=".tmp")
    try:
        output = os.fdopen(descriptor, "wb")
    except BaseException:
        os.close(descriptor)
        Path(temporary).unlink(missing_ok=True)
        raise
    try:
        with output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _day_bounds(day):
    start = datetime.combine(day, time.min, tzinfo=IST)
    return start.astimezone(UTC), (start + timedelta(days=1)).astimezone(UTC)


def _month_bounds(key):
    year, month = (int(part) for part in key.split("-"))
    start = datetime(year, month, 1, tzinfo=IST)
    end = datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=IST)
    return start.astimezone(UTC), end.astimezone(UTC)


def _month_days(key):
    start, end = _month_bounds(key)
    day = start.astimezone(IST).date()
    last = (end - timedelta(microseconds=1)).astimezone(IST).date()
    while day <= last:
        yield day
        day += timedelta(days=1)


def _amount(value):
    return Decimal(str(value or 0))


def _counts(values):
    counts = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))


def _trade_totals(trades):
    nets = [_amount(item["net"]) for item in trades]
    return {
        "trades": len(trades),
        "wins": sum(1 for net in nets if net > 0),
        "gross": str(sum((_amount(item["gross"]) for item in trades), Decimal("0"))),
        "fees": str(sum((_amount(item["fees"]) for item in trades), Decimal("0"))),
        "realized_net": str(sum(nets, Decimal("0"))),
        "best": str(max(nets)) if nets else None,
        "worst": str(min(nets)) if nets else None,
    }


def _refusals(events):
    codes = []
    for event in events:
        if event["kind"] == "entry_rejected":
            codes.extend(str(code) for code in event["payload"].get("reasons") or [])
        elif event["kind"] == "data_blocked" and event["payload"].get("reason"):
            codes.extend(
                part.strip() for part in re.split(r"[;,]", str(event["payload"]["reason"]))
            )
    return [code for code in codes if code]


LOCK_EVENTS = (
    "MONTHLY_LOSS_LOCKED",
    "MONTHLY_PROFIT_LOCKED",
    "SESSION_LOSS_COOLDOWN",
    "COOLDOWN_SCHEDULED",
    "COOLDOWN_RECOMPUTED",
)
CONTROL_EVENTS = ("start", "pause", "stop", "kill-switch")
CONTROL_LABELS = {
    "start": "Entries started",
    "pause": "Entries paused",
    "stop": "Strategy stopped",
    "kill-switch": "Kill switch used",
}


def zero_trade_reasons(inputs, end):
    """Why a session had no primary entry, as codes, in a stable order."""
    reasons = list(inputs["cooldown_reasons"])
    month = inputs["month"] or {}
    if month.get("loss_locked_at") and datetime.fromisoformat(month["loss_locked_at"]) < end:
        reasons.append("MONTHLY_LOSS_LOCK")
    if month.get("profit_locked_at") and datetime.fromisoformat(month["profit_locked_at"]) < end:
        reasons.append("MONTHLY_PROFIT_LOCK")
    reasons.extend(_refusals(inputs["events"]))
    if any(event["kind"] == "kill-switch" for event in inputs["events"]):
        reasons.append("KILL_SWITCH")
    if not inputs["decisions"]:
        reasons.append("NO_ASSESSMENT_RECORDED")
    elif not any(item["eligible"] for item in inputs["decisions"]):
        reasons.append("NO_ELIGIBLE_SIGNAL")
    if inputs["buys"] and not any(item["filled"] for item in inputs["buys"]):
        reasons.append("ENTRY_NOT_FILLED")
    if not reasons:
        reasons.append("NO_ENTRY_ATTEMPTED")
    return list(dict.fromkeys(reasons))


COUNT_COLUMNS = (Column("Reason", 0.8), Column("Times", 0.2, True))


def _reason_table(heading, codes, empty, note=None, most=None):
    """Reasons by how often each was recorded, or one line when there were none."""
    rows = [
        [label, count(number)] for label, number in _counts(reason_label(code) for code in codes)
    ][:most]
    if not rows:
        return facts(heading, [], empty)
    return table(heading, COUNT_COLUMNS, rows, note)


def _total_net(rows):
    return sum((_amount(row["net"]) for row in rows), Decimal("0"))


def _shadow_section(inputs):
    independent = [row for row in inputs["shadows"] if row["additive"]]
    mirrors = [row for row in inputs["shadows"] if not row["additive"]]
    outcomes = _counts(
        code_label(row["outcome"] or row["status"]) for row in inputs["opportunities"]
    )
    rows = [
        ["Independent shadow trades", count(len(independent))],
        ["Independent hypothetical net P&L (Rs)", pnl(_total_net(independent))],
        ["Mirror trades", count(len(mirrors))],
        ["Mirror net P&L, not added to totals (Rs)", pnl(_total_net(mirrors))],
        ["Signals followed for research", count(len(inputs["opportunities"]))],
    ]
    rows.extend([f"Outcome: {label}", count(number)] for label, number in outcomes)
    return facts(
        "Shadow and research (hypothetical)",
        rows,
        "A mirror repeats a sandbox trade, so its result is non-additive: it is never added to "
        "totals.",
    )


def _decision_sections(inputs):
    decisions = inputs["decisions"]
    eligible = [item for item in decisions if item["eligible"]]
    rows = [
        ["Signal checks", count(len(decisions))],
        ["Passed every check", count(len(eligible))],
        ["Passed for a call (CE)", count(sum(1 for item in eligible if item["side"] == "CE"))],
        ["Passed for a put (PE)", count(sum(1 for item in eligible if item["side"] == "PE"))],
    ]
    sections = [facts("Signal checks", rows)]
    reasons = [code for item in decisions for code in item["reasons"]]
    if reasons:
        sections.append(
            _reason_table(
                "Most common reasons a signal did not pass",
                reasons,
                "",
                "Up to ten. One check can have several reasons.",
                most=10,
            )
        )
    return sections


TRADE_COLUMNS = (
    Column("Closed (IST)", 0.165),
    Column("Contract", 0.21),
    Column("Qty", 0.07, True),
    Column("Entry", 0.075, True),
    Column("Exit", 0.075, True),
    Column("Charges", 0.085, True),
    Column("Net P&L", 0.13, True),
    Column("Exit reason", 0.2),
)


def trade_table(heading, trades, note=None, total=True):
    """Closed trades, one row each, with the charges and net P&L added up."""
    rows = [
        [
            time_text(item["closed_at"]),
            item["symbol"],
            count(item["quantity"]),
            money(item["entry_price"]),
            money(item["exit_price"]),
            money(item["fees"]),
            pnl(item["net"]),
            code_label(item["reason"]),
        ]
        for item in trades
    ]
    total = total and len(rows) > 1
    if total:
        charges = sum((_amount(item["fees"]) for item in trades), Decimal("0"))
        rows.append(["Total", "", "", "", "", money(charges), pnl(_total_net(trades)), ""])
    return table(heading, TRADE_COLUMNS, rows, note, total)


def _trade_stats(totals):
    trades = totals["trades"]
    return stats(
        [
            ["Net P&L (Rs)", pnl(totals["realized_net"])],
            ["Closed trades", count(trades)],
            ["Win rate", percent(totals["wins"] / trades) if trades else "No trades"],
            ["Charges (Rs)", money(totals["fees"])],
        ]
    )


def _lock_section(inputs):
    month = inputs["month"] or {}
    rows = [["Entry lock in force", code_label(code)] for code in inputs["cooldown_reasons"]]
    rows.append(
        ["Monthly loss lock since (IST)", time_text(month.get("loss_locked_at"), "Not set")]
    )
    rows.append(
        ["Monthly profit lock since (IST)", time_text(month.get("profit_locked_at"), "Not set")]
    )
    for event in inputs["events"]:
        if event["kind"] in LOCK_EVENTS:
            payload = event["payload"]
            if payload.get("month"):
                detail = month_text(payload["month"])
            elif payload.get("loss_session"):
                detail = f"Losing session {day_text(payload['loss_session'])}"
            else:
                detail = "Recorded"
            if payload.get("cooldown_session"):
                detail = f"{detail}, no entries on {day_text(payload['cooldown_session'])}"
            rows.append([code_label(event["kind"]), detail])
    controls = _counts(e["kind"] for e in inputs["events"] if e["kind"] in CONTROL_EVENTS)
    rows.extend([f"{CONTROL_LABELS[kind]}, times", count(number)] for kind, number in controls)
    return facts("Entry locks and controls", rows)


def daily_content(store, user_id, period_key):
    day = date.fromisoformat(period_key)
    start, end = _day_bounds(day)
    inputs = store.report_inputs(user_id, start, end)
    totals = _trade_totals(inputs["trades"])
    entries = sum(1 for item in inputs["buys"] if item["filled"])
    zero = not inputs["trades"] and not entries
    reasons = zero_trade_reasons(inputs, end) if zero else []
    sections = [
        _trade_stats(totals),
        facts(
            "Session summary",
            [
                ["Trading session", day_text(day)],
                ["Entries filled", count(entries)],
                ["Gross P&L (Rs)", pnl(totals["gross"])],
                ["Charges (Rs)", money(totals["fees"])],
                ["Realized net P&L (Rs)", pnl(totals["realized_net"])],
            ],
        ),
    ]
    if zero:
        sections.append(bullets("Why there were no trades", map(code_label, reasons)))
    if inputs["trades"]:
        sections.append(trade_table("Closed trades", inputs["trades"]))
    sections.extend(_decision_sections(inputs))
    sections.append(
        _reason_table("Entries refused", _refusals(inputs["events"]), "No entry was refused.")
    )
    sections.append(_lock_section(inputs))
    sections.append(_shadow_section(inputs))
    sections.append(_advanced_operations(inputs))
    summary = {
        "session": period_key,
        "trades": totals["trades"],
        "entries": entries,
        "realized_net": totals["realized_net"],
        "zero_trade_reasons": reasons,
    }
    title = f"NIFTY daily report, {day_text(day)}" + (" (no trades)" if zero else "")
    return ("ZERO_TRADE" if zero else "STANDARD"), title, sections, summary


SAFETY_EVENTS = {
    "safety_incident": "Safety incidents raised",
    "safety_acknowledged": "Safety incidents acknowledged",
    "safety_resolved": "Safety incidents resolved",
    "PROFIT_LOCK_ACTIVATED": "Profit locks started",
    "PROFIT_FLOOR_UNREPRESENTABLE": "Profit floors with no matching price",
    "paper_fill_verified": "Fills checked against the account",
}


def _advanced_operations(inputs):
    counts = _event_counts(inputs)
    return table(
        "Protection and safety events",
        (Column("Event", 0.8), Column("Times", 0.2, True)),
        [[label, count(counts.get(kind, 0))] for kind, label in SAFETY_EVENTS.items()],
        "Events recorded in this period only. Acknowledging an incident does not resolve it, and "
        "a sent notification does not prove that anyone read it or that a position was closed.",
    )


def _event_counts(inputs):
    return dict(_counts(event["kind"] for event in inputs["events"]))


def milestone_content(store, user_id, period_key):
    month_key, lock = period_key[:7], period_key[8:]
    month = next((row for row in store.report_months(user_id) if row["month"] == month_key), None)
    if month is None:
        raise ValueError("MONTH_ROW_MISSING")
    field = "loss" if lock == "LOSS_LOCK" else "profit"
    locked_at = month[f"{field}_locked_at"]
    if locked_at is None:
        raise ValueError("LOCK_NOT_SET")
    detail = month["lock_detail"].get(field, {})
    start, _ = _month_bounds(month_key)
    locked = datetime.fromisoformat(locked_at)
    inputs = store.report_inputs(user_id, start, locked + timedelta(microseconds=1))
    totals = _trade_totals(inputs["trades"])
    threshold = detail.get("limit") if field == "loss" else detail.get("target")
    loss = field == "loss"
    reached = "Monthly loss limit reached" if loss else "Monthly profit target reached"
    realized = detail.get("realized_net", month["realized_net"])
    sections = [
        stats(
            [
                ["Net P&L when reached (Rs)", pnl(realized)],
                ["Loss limit (Rs)" if loss else "Profit target (Rs)", money(threshold)],
                ["Trades this month", count(totals["trades"])],
            ]
        ),
        facts(
            reached,
            [
                ["Month", month_text(month_key)],
                ["Reached at (IST)", time_text(locked_at)],
                ["Charges this month (Rs)", money(totals["fees"])],
            ],
            "New entries are refused for the rest of the month. Exits and protection continue.",
        ),
    ]
    if inputs["trades"]:
        sections.append(trade_table("Trades this month", inputs["trades"]))
    summary = {
        "month": month_key,
        "lock": f"MONTHLY_{field.upper()}_LOCK",
        "realized_net": str(detail.get("realized_net", month["realized_net"])),
        "locked_at": locked_at,
    }
    return "STANDARD", f"NIFTY {reached.lower()}, {month_text(month_key)}", sections, summary


DAILY_VARIANTS = {"STANDARD": "Created", "ZERO_TRADE": "Created, no trades"}


def month_content(store, user_id, period_key, sessions):
    start, end = _month_bounds(period_key)
    inputs = store.report_inputs(user_id, start, end)
    totals = _trade_totals(inputs["trades"])
    by_session = {}
    for item in inputs["trades"]:
        day = datetime.fromisoformat(item["closed_at"]).astimezone(IST).date().isoformat()
        by_session.setdefault(day, []).append(_amount(item["net"]))
    month = inputs["month"] or {}
    daily = {
        row["period_key"]: row["variant"]
        for row in store.reports(user_id, limit=400)
        if row["kind"] == "DAILY" and row["period_key"].startswith(period_key)
    }
    traded = [day for day in sessions if day in by_session]
    sections = [
        _trade_stats(totals),
        facts(
            "Month summary",
            [
                ["Month", month_text(period_key)],
                ["Trading sessions", count(len(sessions))],
                ["Sessions with trades", count(len(traded))],
                ["Sessions with no trades", count(len(sessions) - len(traded))],
                ["Winning trades", f"{count(totals['wins'])} of {count(totals['trades'])}"],
                ["Gross P&L (Rs)", pnl(totals["gross"])],
                ["Charges (Rs)", money(totals["fees"])],
                ["Realized net P&L (Rs)", pnl(totals["realized_net"])],
                ["Best trade (Rs)", pnl(totals["best"], "No trades")],
                ["Worst trade (Rs)", pnl(totals["worst"], "No trades")],
                [
                    "Monthly loss lock since (IST)",
                    time_text(month.get("loss_locked_at"), "Not set"),
                ],
                [
                    "Monthly profit lock since (IST)",
                    time_text(month.get("profit_locked_at"), "Not set"),
                ],
            ],
        ),
        table(
            "Sessions",
            (
                Column("Session", 0.3),
                Column("Trades", 0.15, True),
                Column("Net P&L (Rs)", 0.25, True),
                Column("Daily report", 0.3),
            ),
            [
                [
                    day_text(day),
                    count(len(by_session.get(day, []))),
                    pnl(sum(by_session.get(day, []), Decimal("0"))),
                    DAILY_VARIANTS.get(daily.get(day), "Not created"),
                ]
                for day in sessions
            ],
        ),
    ]
    if inputs["cooldowns"]:
        sections.append(
            table(
                "Loss cooldowns",
                (
                    Column("Losing session", 0.35),
                    Column("No entries on", 0.35),
                    Column("Net P&L (Rs)", 0.3, True),
                ),
                [
                    [
                        day_text(row["loss_session"]),
                        day_text(row["cooldown_session"])
                        if row["cooldown_session"]
                        else "Not yet decided",
                        pnl(row["realized_net"]),
                    ]
                    for row in inputs["cooldowns"]
                ],
            )
        )
    sections.append(
        _reason_table(
            "Entries refused", _refusals(inputs["events"]), "No entry was refused.", most=15
        )
    )
    sections.append(_shadow_section(inputs))
    sections.append(_advanced_operations(inputs))
    summary = {
        "month": period_key,
        "sessions": len(sessions),
        "trades": totals["trades"],
        "realized_net": totals["realized_net"],
    }
    return "STANDARD", f"NIFTY month-end report, {month_text(period_key)}", sections, summary


def smtp_ready(settings):
    return bool(settings) and all(settings.get(field) for field in SMTP_REQUIRED)


def _default_smtp_settings():
    from database.settings_db import get_smtp_settings

    return get_smtp_settings()


def _default_recipient(user_id):
    from database.user_db import find_user_by_exact_username

    user = find_user_by_exact_username(user_id)
    return getattr(user, "email", None) or None


def _default_send(*args, **kwargs):
    from utils.email_utils import send_email

    return send_email(*args, **kwargs)


SUMMARY_LINES = (
    ("realized_net", "Net P&L (Rs)", pnl),
    ("trades", "Closed trades", count),
    ("entries", "Entries filled", count),
    ("sessions", "Trading sessions", count),
)


def _report_name(kind, period_key):
    if kind == "DAILY":
        return f"daily report, {day_text(period_key)}"
    if kind == "MONTH_END":
        return f"month-end report, {month_text(period_key)}"
    reached = "loss limit" if period_key.endswith("LOSS_LOCK") else "profit target"
    return f"monthly {reached} report, {month_text(period_key[:7])}"


class ReportService:
    def __init__(
        self,
        store,
        user_id,
        *,
        clock=None,
        since=None,
        smtp_settings=None,
        recipient=None,
        send=None,
    ):
        self.store, self.user_id = store, user_id
        self.clock = clock or (lambda: datetime.now(UTC))
        self.since = since
        self.smtp_settings = smtp_settings or _default_smtp_settings
        self.recipient = recipient or (lambda: _default_recipient(user_id))
        self.send = send or _default_send
        self._sessions = {}
        self._scan_expected = None
        self._scan_next = None
        self._scan_unblocked = []

    # Triggers --------------------------------------------------------------

    def _session(self, day):
        if day not in self._sessions:
            try:
                self._sessions[day] = nifty_session(self.user_id, day, store=self.store)
            except Exception as exc:
                logger.warning("NIFTY report session lookup failed: %s", type(exc).__name__)
                self._sessions[day] = {"status": "UNAVAILABLE", "window": None}
        return self._sessions[day]

    def _closes_at(self, day):
        window = self._session(day)["window"]
        close = window[1] if window else datetime.combine(day, DEFAULT_CLOSE, tzinfo=IST)
        return close.astimezone(UTC) + REPORT_GRACE

    def eligible_sessions(self, month_key):
        return [
            day
            for day in _month_days(month_key)
            if self._session(day)["status"] == "TRADING"
            and self._session(day).get("window") is not None
        ]

    def _since(self):
        if self.since is not None:
            return self.since
        first = self.store.user_since(self.user_id)
        return first.astimezone(IST).date() if first else None

    def due_periods(self, now):
        # Service instances may survive calendar amendments and repeated ticks.
        # Never let a prior calendar/window result decide today's report eligibility.
        self._sessions.clear()
        self._scan_expected = self._scan_next = None
        self._scan_unblocked = []
        since = self._since()
        if since is None:
            return []
        today = now.astimezone(IST).date()
        if since > today:
            return []
        stored = self.store.report_scan_cursor(self.user_id, since)
        first = max(since, date.fromisoformat(stored))
        due = []
        months = {
            today.strftime("%Y-%m"),
            (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m"),
        }
        unknown = {
            "CALENDAR_UNAPPROVED",
            "CALENDAR_DISAGREEMENT",
            "SESSION_WINDOW_UNAVAILABLE",
            "UNAVAILABLE",
        }

        # The forward cursor never blocks on a historical unknown day. Instead,
        # every unknown day gets a durable record and bounded periodic rechecks.
        if first <= today:
            self._scan_expected = stored
            last = min(today, first + timedelta(days=SCAN_DAYS_PER_TICK - 1))
            day = first
            while day <= last:
                session = self._session(day)
                if session["status"] in unknown:
                    self.store.record_report_scan_block(
                        self.user_id, day.isoformat(), session["status"], now
                    )
                elif session["status"] == "TRADING":
                    if not session.get("window") or now < self._closes_at(day):
                        # Never consume an unfinished live session.
                        break
                    due.append(("DAILY", day.isoformat()))
                months.add(day.strftime("%Y-%m"))
                day += timedelta(days=1)
            self._scan_next = day.isoformat()

        # Previously blocked dates are rechecked oldest-attempt-first. Only
        # delete a block AFTER ensure_report has reserved any newly due period.
        for blocked in self.store.report_scan_blocks(self.user_id, BLOCKED_RECHECKS_PER_TICK):
            blocked_day = date.fromisoformat(blocked["day"])
            if blocked_day > today:
                continue
            session = self._session(blocked_day)
            if session["status"] in unknown:
                self.store.record_report_scan_block(
                    self.user_id, blocked["day"], session["status"], now
                )
                continue
            if session["status"] == "TRADING":
                if not session.get("window") or now < self._closes_at(blocked_day):
                    continue
                if blocked_day >= since:
                    due.append(("DAILY", blocked["day"]))
            self._scan_unblocked.append(blocked["day"])
            months.add(blocked_day.strftime("%Y-%m"))

        # Never publish a monthly report if ANY date in that month is unknown.
        # Calendar approval also rewinds the main cursor to re-evaluate history.
        for month in sorted(months):
            if self.store.approved_calendar_version(self.user_id, int(month[:4])) is None:
                continue
            sessions = [self._session(d) for d in _month_days(month)]
            if any(row["status"] in unknown for row in sessions):
                continue
            last = next(
                (
                    d
                    for d in reversed(list(_month_days(month)))
                    if self._session(d)["status"] == "TRADING" and self._session(d).get("window")
                ),
                None,
            )
            if last is not None and last >= since and now >= self._closes_at(last):
                due.append(("MONTH_END", month))
        for month in self.store.report_months(self.user_id):
            if month["loss_locked_at"]:
                due.append(("MILESTONE", f"{month['month']}-LOSS_LOCK"))
            if month["profit_locked_at"]:
                due.append(("MILESTONE", f"{month['month']}-PROFIT_LOCK"))
        return list(dict.fromkeys(due))

    # Generation ------------------------------------------------------------

    def content(self, kind, period_key):
        if kind == "DAILY":
            return daily_content(self.store, self.user_id, period_key)
        if kind == "MILESTONE":
            return milestone_content(self.store, self.user_id, period_key)
        return month_content(
            self.store,
            self.user_id,
            period_key,
            [d.isoformat() for d in self.eligible_sessions(period_key)],
        )

    def generate(self, row):
        """Write the PDF atomically and record it. ``created_at`` is the stable generated_at."""
        try:
            relative = relative_path(self.user_id, row["kind"], row["period_key"])
            variant, title, sections, summary = self.content(row["kind"], row["period_key"])
            generated_at = datetime.fromisoformat(row["created_at"])
            data = render_pdf(title, sections, generated_at)
            write_atomic(resolve_report_path(self.store.report_dir, relative), data)
            self.store.complete_report_generation(
                self.user_id,
                row["id"],
                path=relative,
                sha256=sha256(data).hexdigest(),
                size_bytes=len(data),
                variant=variant,
                summary=summary,
                now=self.clock(),
            )
            if row["kind"] == "MILESTONE":
                self.store.link_milestone_report(
                    self.user_id, row["period_key"][:7], row["id"], self.clock()
                )
            return True
        except Exception as exc:
            logger.warning("NIFTY report generation failed: %s", type(exc).__name__)
            self.store.fail_report_generation(
                self.user_id, row["id"], type(exc).__name__, self.clock()
            )
            return False

    def generate_due(self, now):
        for kind, period_key in self.due_periods(now):
            self.store.ensure_report(self.user_id, kind, period_key, now)
        # Only commit cursor progress after reserving every discovered period.
        if self._scan_expected is not None and self._scan_next > self._scan_expected:
            self.store.advance_report_scan_cursor(
                self.user_id, self._scan_expected, self._scan_next
            )
        for day in self._scan_unblocked:
            self.store.clear_report_scan_block(self.user_id, day)
        generated = []
        for row in self.store.reports_needing_generation(self.user_id, MAX_GENERATION_ATTEMPTS):
            if len(generated) >= GENERATIONS_PER_TICK:
                break
            if self.generate(row):
                generated.append(row["id"])
        return generated

    # Delivery --------------------------------------------------------------

    def _message(self, row):
        summary = row["summary"]
        name = _report_name(row["kind"], row["period_key"])
        lines = [f"{name[:1].upper()}{name[1:]}, sandbox account.", ""]
        if "lock" in summary:
            lines.append(f"{code_label(summary['lock'])}.")
        for key, label, written in SUMMARY_LINES:
            if key in summary:
                lines.append(f"{label}: {written(summary[key])}")
        if summary.get("zero_trade_reasons"):
            lines += ["", "Why there were no trades:"]
            lines += [f"- {code_label(code)}" for code in summary["zero_trade_reasons"]]
        lines += [
            "",
            "These are sandbox results. No orders were sent to a broker. "
            "The PDF report is attached.",
            "",
            "--",
            "Sent by OpenAlgo",
        ]
        return f"OpenAlgo NIFTY {name}", "\n".join(lines)

    def _attachment(self, row):
        path = resolve_report_path(self.store.report_dir, row["path"])
        data = path.read_bytes()
        if sha256(data).hexdigest() != row["sha256"]:
            raise ValueError("REPORT_FILE_MODIFIED")
        return (Path(row["path"]).name, data, "application/pdf")

    def deliver_due(self, now):
        self.store.fail_interrupted_deliveries(self.user_id, now)
        rows = self.store.deliverable_reports(self.user_id, now, MAX_DELIVERY_ATTEMPTS)
        if not rows:
            return []
        try:
            settings = self.smtp_settings()
            recipient = self.recipient() if smtp_ready(settings) else None
        except Exception as exc:
            # Leave rows PENDING: a failed settings read is not "SMTP not configured".
            logger.warning("NIFTY report SMTP settings unavailable: %s", type(exc).__name__)
            return []
        if not smtp_ready(settings) or not recipient:
            reason = "SMTP_NOT_CONFIGURED" if not smtp_ready(settings) else "RECIPIENT_UNAVAILABLE"
            for row in rows:
                self.store.skip_report_delivery(self.user_id, row["id"], reason, now)
            return [(row["id"], "SKIPPED_NO_SMTP") for row in rows]
        outcomes = []
        for row in rows:
            if len(outcomes) >= SENDS_PER_TICK:
                break
            token = uuid4().hex
            attempts = self.store.claim_report_delivery(
                self.user_id,
                row["id"],
                token,
                now,
                lease_seconds=CLAIM_LEASE_SECONDS,
                max_attempts=MAX_DELIVERY_ATTEMPTS,
            )
            if attempts is None:
                continue
            error_type = None
            retry_safe = True
            sending = False
            try:
                subject, text = self._message(row)
                attachment = self._attachment(row)
                sending = True
                result = self.send(
                    recipient,
                    subject,
                    text,
                    smtp_settings=settings,
                    attachments=[attachment],
                    timeout=SMTP_TIMEOUT_SECONDS,
                    redact=True,
                )
                sent = bool(result and result.get("success"))
                if not sent:
                    error_type = (result or {}).get("error_type") or "SMTP_SEND_FAILED"
                    retry_safe = bool(result and result.get("retry_safe"))
            except Exception as exc:
                sent, error_type = False, type(exc).__name__
                retry_safe = not sending
            if not sent and not retry_safe:
                error_type = "DELIVERY_OUTCOME_UNKNOWN"
            if error_type:
                logger.warning("NIFTY report delivery failed: %s", error_type)
            finished = self.clock()
            self.store.finish_report_delivery(
                self.user_id,
                row["id"],
                token,
                finished,
                sent=sent,
                error_type=error_type,
                next_attempt_at=(
                    None
                    if sent or not retry_safe or attempts >= MAX_DELIVERY_ATTEMPTS
                    else finished + backoff(attempts)
                ),
            )
            outcomes.append((row["id"], "SENT" if sent else error_type))
        return outcomes

    def tick(self, now=None):
        now = now or self.clock()
        return {"generated": self.generate_due(now), "delivered": self.deliver_due(now)}
