"""The words of every Discord message and command reply. No I/O: facts in, embed out.

The envelope already holds only what may leave OpenAlgo (``event_projection``).
This module decides how that reads to a trader: a plain title, short lines, and
a footer with the account and the time in IST. A value that was not recorded
leaves its line out. Nothing here calculates or guesses one.
"""

import re
from datetime import UTC, datetime
from decimal import Decimal

from .calendar import IST
from .report_labels import code_label, reason_label
from .report_pdf import MONTHS, _decimal, _grouped, month_text

GREEN, RED, AMBER, BLUE = 0x2E7D32, 0xD32F2F, 0xF9A825, 0x1565C0

CHECK = "Open NIFTY Algo in OpenAlgo and check it."
DETAILS = "Open NIFTY Algo in OpenAlgo for the details."
REPORTS = "Open Reports in NIFTY Algo on OpenAlgo."
EXITS_KEEP_WORKING = (
    "No new trades will be opened. Stops and targets keep working for any open position."
)
AUTO_MODE_HELD = "Auto mode will not start the strategy again today."
RESEARCH_ONLY = "Research only, no trade placed"
NO_DETAIL = "Research trades have new updates."

#: Reasons for which Auto mode's refusal to start is worth a message, with the
#: next step. Any other refusal is ordinary waiting and is never sent.
AUTO_MODE_HOLDS = {
    "KILL_SWITCH": CHECK,
    "DAILY_LOCKOUT": "Auto mode can try again on the next trading day.",
    "SAFETY_INTERLOCK": "Open NIFTY Algo in OpenAlgo and check the open safety alert.",
}

#: title, by the trader, by Auto mode, source not recorded, what it means, colour
CONTROLS = {
    "start": (
        "Strategy started",
        "You started the strategy.",
        "Auto mode started the strategy.",
        "The strategy is running.",
        "It can now open sandbox trades.",
        BLUE,
    ),
    "stop": (
        "Strategy stopped",
        "You stopped the strategy.",
        "Auto mode stopped the strategy.",
        "The strategy is stopped.",
        EXITS_KEEP_WORKING,
        BLUE,
    ),
    "pause": (
        "Entries paused",
        "You paused new entries.",
        "Auto mode paused new entries.",
        "New entries are paused.",
        EXITS_KEEP_WORKING,
        BLUE,
    ),
    "kill-switch": (
        "Kill switch turned on",
        "You turned on the kill switch.",
        "Auto mode turned on the kill switch.",
        "The kill switch is on.",
        EXITS_KEEP_WORKING,
        AMBER,
    ),
    "configuration": (
        "Settings saved",
        "You saved the strategy settings.",
        "Auto mode saved the strategy settings.",
        "The strategy settings were saved.",
        "New entries are paused until the strategy is started.",
        BLUE,
    ),
}

#: Messages that are the same every time: title, lines, colour
FIXED = {
    "mode_changed": ("Trading mode changed", ["The trading mode was changed in OpenAlgo."], BLUE),
    "discord_test": ("Test message", ["Discord messages from NIFTY Algo are working."], BLUE),
    "COOLDOWN_SCHEDULED": (
        "Loss cooldown scheduled",
        ["The session ended in a loss, so no new trades will be opened on the next trading day."],
        BLUE,
    ),
    "data_blocked": (
        "Market data problem",
        [
            "Market data is not available, so new entries are on hold.",
            "Check your broker login and the market feed in OpenAlgo.",
        ],
        AMBER,
    ),
    "reconciliation_blocked": (
        "Account check failed",
        [
            "The sandbox account balance could not be confirmed, so new entries are paused.",
            CHECK,
        ],
        AMBER,
    ),
    "configuration_incompatible": (
        "Settings need an update",
        [
            "The saved settings do not fit this version of the strategy, so new entries are "
            "paused.",
            "Open Settings in NIFTY Algo, check the values and save them again.",
        ],
        AMBER,
    ),
    "notification_worker_outage": (
        "Discord messages were interrupted",
        [
            "The message service had stopped and is running again. Some messages may be missing.",
            "Open NIFTY Algo in OpenAlgo to see the current state.",
        ],
        AMBER,
    ),
}

#: How the research digest names each kind of update.
RESEARCH_UPDATES = {
    "SHADOW_OPENED": "Research trades opened",
    "SHADOW_CLOSED": "Research trades closed",
    "SHADOW_PREEMPTED": "Research trades replaced by a sandbox trade",
    "SHADOW_MIRROR_OPENED": "Sandbox trades copied for research",
    "SHADOW_MIRROR_CLOSED": "Copied sandbox trades closed",
    "trailing_stop_updated": "Trailing stops moved",
    "PROFIT_LOCK_ACTIVATED": "Profits protected",
}

_CONTRACT = re.compile(
    rf"([A-Z]+?)(\d{{2}})({'|'.join(month.upper() for month in MONTHS)})\d{{2}}"
    r"(?:(\d+(?:\.\d+)?)(CE|PE)|(FUT))"
)
#: Everything a label needs. Mentions, links and markdown need more than this.
_UNSAFE = re.compile(r"[^\w\s.,:;&%()'?+-]|_")


# Values ----------------------------------------------------------------------


def _plain(text):
    return " ".join(_UNSAFE.sub(" ", text[:400]).split())[:250]


def words(code, label=code_label):
    """A recorded code in words, or None. It cannot hold a mention, a link or markdown."""
    return (_plain(label(code)) or None) if isinstance(code, str) else None


def _sentence(text):
    return text if text is None or text.endswith((".", "!", "?")) else text + "."


def _number(value):
    return None if isinstance(value, bool) else _decimal(value)


def rupees(value):
    """Rupees with Indian digit grouping, or None for anything that is not an amount."""
    number = _number(value)
    if number is None:
        return None
    text = _grouped(number, 2)
    return f"-₹{text[1:]}" if text.startswith("-") else f"₹{text}"


def _whole(value):
    number = _number(value)
    return None if number is None else _grouped(number, 0)


def moment(value):
    """A stored time with its zone. SQLite drops the zone from UTC."""
    try:
        at = datetime.fromisoformat(value) if isinstance(value, str) else value
        return at.replace(tzinfo=UTC) if at.tzinfo is None else at
    except (AttributeError, ValueError):
        return None


def when(value):
    """9:35 AM on 1 January in IST as "1 Jan, 9:35 AM"."""
    at = moment(value)
    if at is None:
        return None
    at = at.astimezone(IST)
    clock = f"{at.hour % 12 or 12}:{at.minute:02d} {'AM' if at.hour < 12 else 'PM'}"
    return f"{at.day} {MONTHS[at.month - 1]}, {clock}"


def contract_name(symbol):
    """NIFTY05JAN2725150CE as "NIFTY 5 Jan 25150 CE"."""
    if not isinstance(symbol, str):
        return None
    match = _CONTRACT.fullmatch(symbol)
    if match is None:
        return _plain(symbol) or None
    name, day, month, strike, side, future = match.groups()
    return f"{name} {int(day)} {month.capitalize()} {future or f'{strike} {side}'}"


def _line(label, value):
    return None if value is None else f"{label}: {value}"


def _result(net, suffix=""):
    """("Net profit" or "Net loss", amount without its sign). The words carry the sign."""
    number = _number(net)
    if number is None:
        return None
    name = "profit" if number > 0 else "loss" if number < 0 else "result"
    return f"{name}{suffix}: {rupees(abs(number))}"


def _items(value):
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _tally(labels):
    counts = {}
    for label in labels:
        if label is not None:
            counts[label] = counts.get(label, 0) + 1
    return [f"{label}: {number}" for label, number in counts.items()]


# Cards -----------------------------------------------------------------------


def card(title, lines, at, colour=BLUE, account="Sandbox"):
    """One embed, inside Discord's limits. A line that is None was not recorded."""
    return {
        "title": title[:256],
        "description": "\n".join(line for line in lines if line)[:3500],
        "footer": {"text": " | ".join(part for part in (account, when(at)) if part)},
        "color": colour,
    }


def _fill(data):
    side = data.get("side")
    title, verb, order = {
        "BUY": ("Trade opened", "Bought", "buy order"),
        "SELL": ("Trade closed", "Sold", "sell order"),
    }.get(side if isinstance(side, str) else None, ("Trade recorded", None, "order"))
    contract = contract_name(data.get("contract"))
    lines = [
        f"{verb} {contract}." if verb and contract else f"A sandbox {order} was filled.",
        _line("Quantity", _whole(data.get("quantity"))),
        _line("Price", rupees(data.get("price"))),
        _line("Total", rupees(data.get("total"))),
        _line("Charges", rupees(data.get("fees"))),
    ]
    colour = BLUE
    if side == "SELL":
        net = _number(data.get("net"))
        if net is not None:
            lines.append(f"Net {_result(net, ' after all charges')}")
            colour = GREEN if net > 0 else RED if net < 0 else BLUE
        lines.append(_line("Reason", words(data.get("exit_reason"))))
    return title, lines, colour


def _control(data):
    title, user, auto, unsaid, meaning, colour = CONTROLS[data["kind"]]
    source = data.get("source")
    first = user if source == "user" else auto if source == "auto" else unsaid
    return title, [first, meaning, _held(data)], colour


def _held(data):
    return AUTO_MODE_HELD if data.get("auto_mode_held") is True else None


def _auto_mode_off(data):
    reason = _sentence(words(data.get("reason")))
    again = "Turn it on again in NIFTY Algo if you want to keep using it."
    return "Auto mode turned off", [reason or "OpenAlgo turned Auto mode off.", again], AMBER


def _auto_mode_refused(data):
    reasons = data.get("reasons")
    held = [code for code in AUTO_MODE_HOLDS if isinstance(reasons, list) and code in reasons]
    return (
        "Auto mode did not start",
        [
            "Auto mode did not start the strategy.",
            *(_line("Reason", words(code)) for code in held),
            *(AUTO_MODE_HOLDS[code] for code in held),
        ],
        AMBER,
    )


def _stop_move(data, after, unknown):
    """ "The stop loss for X moved up from A to B." with what is recorded of it."""
    before, after = rupees(data.get("stop_before")), rupees(data.get(after))
    if after is None:
        return unknown
    contract = contract_name(data.get("contract"))
    subject = f"The stop loss for {contract}" if contract else "The stop loss"
    if before is None or before == after:
        return f"{subject} is now {after}."
    return f"{subject} moved up from {before} to {after}."


def _profit_protected(data):
    profit = rupees(data.get("estimated_net"))
    return (
        "Profit protected",
        [
            _stop_move(data, "stop_after", "The stop loss now protects part of the profit."),
            f"Estimated profit at that time: {profit} after charges." if profit else None,
        ],
        BLUE,
    )


def _profit_not_protected(data):
    contract = contract_name(data.get("contract"))
    what = f"the profit on {contract}" if contract else "the profit"
    return (
        "Profit could not be protected",
        [f"No stop price could protect {what}, so OpenAlgo is closing the position."],
        AMBER,
    )


def _trailing_stop(data):
    line = _stop_move(data, "stop_price", "The trailing stop moved up.")
    return "Trailing stop moved", [line], BLUE


def _month(key):
    return month_text(key) if isinstance(key, str) and re.fullmatch(r"\d{4}-\d{2}", key) else None


def _monthly_lock(title, colour):
    def render(data):
        month, net = _month(data.get("month")), _result(data.get("realized_net"))
        name, _, amount = (net or "").partition(": ")
        line = f"Net {name} for {month}: {amount}" if month and net else None
        return title, [line, "No new trades will be opened this month."], colour

    return render


def incident_lines(data):
    """What happened, and whether entries wait for it."""
    held = data.get("severity") == "CRITICAL" and data.get("mode") == "PAPER"
    return _sentence(words(data.get("code"))), held


def _incident_number(data):
    number = data.get("incident_id")
    return number if type(number) is int else None


def _safety_alert(title):
    def render(data):
        what, held = incident_lines(data)
        number = _incident_number(data)
        lines = [
            what,
            "New entries are paused." if held else None,
            _held(data),
            _line("Incident number", number),
        ]
        if data.get("status") == "ACKNOWLEDGED":
            lines += [
                "You have acknowledged this alert. It stays open until it is resolved in OpenAlgo.",
                CHECK,
            ]
        else:
            lines.append(CHECK)
            if number is not None:
                lines.append(
                    "To confirm that you have seen this alert, use /ack with incident number "
                    f"{number}."
                )
        return title, lines, RED if data.get("severity") == "CRITICAL" else AMBER

    return render


def _acknowledged(data):
    what, held = incident_lines(data)
    still = (
        "It is still open. New entries stay paused until it is resolved in OpenAlgo."
        if held
        else "It is still open until it is resolved in OpenAlgo."
    )
    return (
        "Safety alert acknowledged",
        [what, still, _line("Incident number", _incident_number(data))],
        RED if data.get("severity") == "CRITICAL" else AMBER,
    )


def _resolved(data):
    what, held = incident_lines(data)
    return (
        "Safety alert resolved",
        [
            what,
            "New entries stay paused until the strategy is started." if held else None,
            _line("Incident number", _incident_number(data)),
        ],
        BLUE,
    )


def _report(data):
    # A message queued by an older version holds the report's kind as its own.
    kind, period = data.get("report_kind") or data.get("kind"), data.get("period_key")
    period = period if isinstance(period, str) else ""
    if kind == "DAILY":
        title = "Daily report ready"
    elif kind == "MONTH_END":
        title = "Monthly report ready"
    elif kind == "MILESTONE" and period.endswith("LOSS_LOCK"):
        title = "Monthly loss limit report ready"
    elif kind == "MILESTONE" and period.endswith("PROFIT_LOCK"):
        title = "Monthly profit target report ready"
    else:
        title = "Report ready"
    about = _month(period.removesuffix("-LOSS_LOCK").removesuffix("-PROFIT_LOCK"))
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", period):
        month = _month(period[:7])
        about = f"{int(period[8:])} {month}" if month else None
    return title, [f"The report{f' for {about}' if about else ''} is attached."], BLUE


def _trail_digest(data):
    times = _whole(data.get("events"))
    moved = "" if times is None else " once" if times == "1" else f" {times} times"
    latest = {}
    for row in _items(data.get("details")):
        price = rupees(row.get("stop_price"))
        if price is not None:
            latest[contract_name(row.get("contract"))] = price
    return (
        "Trailing stop moved",
        [
            f"The trailing stop moved up{moved}.",
            *(
                f"Stop loss{f' for {contract}' if contract else ''}: {price}"
                for contract, price in list(latest.items())[:10]
            ),
        ],
        BLUE,
    )


def _research_update(kind):
    return (RESEARCH_UPDATES.get(kind) or words(kind)) if isinstance(kind, str) else None


def _shadow_digest(data):
    lines = _tally(_research_update(row.get("kind")) for row in _items(data.get("activity"))[:10])
    omitted = _whole(data.get("omitted_details"))
    if lines and omitted not in (None, "0"):
        lines.append(f"Other updates: {omitted}")
    if lines and _whole(data.get("mirror_events_non_additive")) not in (None, "0"):
        lines.append("Copied trades are already counted in your sandbox results.")
    return "Research trades update", lines or [NO_DETAIL], BLUE


def _shadow_activity(data):
    net = _result(data.get("net"), " after charges")
    return (
        "Research trades update",
        [
            *(_tally([_research_update(data.get("activity"))]) or [NO_DETAIL]),
            f"Estimated {net}" if net else None,
        ],
        BLUE,
    )


def _research_digest(data):
    return (
        "Research results ready",
        [
            _line("Signal studies finished", _whole(data.get("events"))),
            *_tally(words(row.get("outcome")) for row in _items(data.get("details"))[:10]),
            "These studies follow the NIFTY price. They do not show option profit or loss.",
        ],
        BLUE,
    )


RENDERERS = {
    "paper_fill_verified": _fill,
    **dict.fromkeys(CONTROLS, _control),
    "auto_mode": _auto_mode_off,
    "auto_start_refused": _auto_mode_refused,
    **dict.fromkeys(
        ("PROFIT_LOCK_ACTIVATED", "PROFIT_FLOOR_ACTIVATED", "profit_lock_activated"),
        _profit_protected,
    ),
    "PROFIT_FLOOR_UNREPRESENTABLE": _profit_not_protected,
    "trailing_stop_updated": _trailing_stop,
    "TRAILING_STOP_UPDATED": _trailing_stop,
    "MONTHLY_LOSS_LOCKED": _monthly_lock("Monthly loss limit reached", AMBER),
    "MONTHLY_PROFIT_LOCKED": _monthly_lock("Monthly profit target reached", BLUE),
    "safety_incident": _safety_alert("Safety alert"),
    "incident_reminder": _safety_alert("Safety alert still open"),
    "safety_acknowledged": _acknowledged,
    "safety_resolved": _resolved,
    "report_generated": _report,
    "trail_digest": _trail_digest,
    "shadow_digest": _shadow_digest,
    "shadow_activity": _shadow_activity,
    "research_digest": _research_digest,
}


def render(envelope):
    """The embed for one queued message, whatever version queued it."""
    kind, mode = envelope.get("kind"), envelope.get("mode")
    kind = kind if isinstance(kind, str) else None
    if envelope.get("severity") == "REPORT":
        title, lines, colour = _report(envelope)
    elif kind in RENDERERS:
        title, lines, colour = RENDERERS[kind](envelope)
    elif kind in FIXED:
        title, lines, colour = FIXED[kind]
    else:
        title = words(kind) or "NIFTY Algo update"
        lines, colour = [_sentence(words(envelope.get("code"))), DETAILS], BLUE
    account = RESEARCH_ONLY if mode in ("SHADOW", "RESEARCH") else words(mode) or "NIFTY Algo"
    return card(title, lines, envelope.get("occurred_at"), colour, account)


# Command replies -------------------------------------------------------------


def status_reply(name, state, blocked, runner, holds, now):
    reasons = list(holds)
    if blocked and isinstance(runner.get("reason"), str):
        reasons += runner["reason"].split(", ")
    lines = [
        _line("Strategy", words(state)),
        _line("New entries", "Blocked" if blocked else "Allowed"),
        _line("Strategy monitor", "Connected" if runner.get("operational") else "Not connected"),
        *dict.fromkeys(_line("Reason", words(code, reason_label)) for code in reasons),
        _line("Last check", when(runner.get("assessed_at"))),
    ]
    return card(f"Strategy {name}", lines, now)


def position_reply(positions, now):
    if not positions:
        return card("No open position", ["There is no open sandbox position."], now)
    lines = []
    for row in positions:
        lines += [
            contract_name(row.get("symbol")),
            _line("Quantity", _whole(row.get("quantity"))),
            _line("Buy price", rupees(row.get("entry_price"))),
            _line("Stop loss", rupees(row.get("stop_price"))),
            _line("Status", words(row.get("exit_state"))),
        ]
    return card("Open position", lines, now)


def results_reply(name, metrics, month, now):
    title, period = (
        ("This month's results", "this month") if name == "month" else ("Today's results", "today")
    )
    if metrics["trades"]:
        gross = _result(metrics["total_gross"], " before charges")
        net = _result(metrics["total_net"])
        lines = [
            _line("Trades closed", _whole(metrics["trades"])),
            _line("In profit", _whole(metrics["wins"])),
            _line("In loss", _whole(metrics["losses"])),
            gross and gross[0].upper() + gross[1:],
            _line("Charges", rupees(metrics["costs"])),
            net and f"Net {net}",
        ]
    else:
        lines = [f"No trades were closed {period}."]
    lines.append("Open positions are not included.")
    for locked, reached in (
        ("loss_locked", "Monthly loss limit reached."),
        ("profit_locked", "Monthly profit target reached."),
    ):
        if month[locked]:
            lines.append(f"{reached} No new trades will be opened this month.")
    return card(title, lines, now)


def acknowledgement_reply(incident, now):
    """``incident`` holds ``incident_id``, ``code``, ``severity``, ``mode`` and ``status``."""
    if incident["status"] == "RESOLVED":
        what, _ = incident_lines(incident)
        number = _line("Incident number", _incident_number(incident))
        return card("Safety alert already resolved", [what, number], now)
    title, lines, _ = _acknowledged(incident)
    return card(title, lines, now)
