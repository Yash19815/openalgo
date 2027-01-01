"""What a trader reads on Discord: the exact title, text and footer of every message."""

import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from json import dumps
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import delete

from database.nifty_algo_db import (
    NiftyAccount,
    NiftyAutoMode,
    NiftyCooldown,
    NiftyMonth,
    NiftyOrder,
    NiftyPosition,
    NiftyProtection,
    NiftyReport,
    NiftyRunnerLease,
    NiftySafetyIncident,
    NiftyState,
    NiftyTrade,
)
from services.nifty_algo.calendar import IST
from services.nifty_algo.discord_bot import (
    DiscordSettings,
    command_response,
    event_projection,
    message_payload,
)
from services.nifty_algo.discord_messages import contract_name, rupees, when
from services.nifty_algo.notification_worker import NotificationWorker
from services.nifty_algo.report_labels import LABELS
from test.nifty_calendar_helpers import seed_approved_nfo_calendar, seed_market_timing
from test.test_nifty_algo_discord import configuration, configured, critical, interaction
from test.test_nifty_algo_paper_executor import USER
from test.test_nifty_algo_safety_center import client as client
from test.test_nifty_algo_safety_center import store as store

AT = datetime(2027, 1, 1, 4, 5, tzinfo=UTC)  # 9:35 AM IST
SYMBOL = "NIFTY05JAN2725150CE"
NAME = "NIFTY 5 Jan 25150 CE"
GREEN, RED, AMBER, BLUE = 0x2E7D32, 0xD32F2F, 0xF9A825, 0x1565C0
SANDBOX = "Sandbox | 1 Jan, 9:35 AM"
RESEARCH = "Research only, no trade placed | 1 Jan, 9:35 AM"
HELD = "No new trades will be opened. Stops and targets keep working for any open position."
LOOK = "Open NIFTY Algo in OpenAlgo and check it."
ACK = "To confirm that you have seen this alert, use /ack with incident number 12."

#: What must never reach a trader, whatever the message.
RAW = re.compile(
    r"event_id|revision|severity|kind:|token|schema|\{|\}|\+00:00|\d{4}-\d{2}-\d{2}|UTC"
    r"|[A-Za-z0-9]_[A-Za-z0-9]"
)


def envelope(kind, severity="STATUS", mode="PAPER", **detail):
    return {
        "schema_version": 1,
        "event_id": 4,
        "kind": kind,
        "mode": mode,
        "severity": severity,
        "occurred_at": AT.isoformat(),
        **detail,
    }


def shown(data):
    """The one embed of a message as (title, text, footer, colour), checked for raw data."""
    payload = message_payload(data, DiscordSettings.model_validate(configuration()), 7)
    (card,) = payload["embeds"]
    assert set(card) == {"title", "description", "footer", "color"}
    text = (card["title"], card["description"], card["footer"]["text"])
    assert not RAW.search("\n".join(text)), text
    return (*text, card["color"])


def event(kind, payload=None, at=AT):
    return SimpleNamespace(id=4, user_id=USER, kind=kind, payload=payload or {}, created_at=at)


def told(kind, payload=None, incident=None):
    return shown(event_projection(event(kind, payload), incident)[1])


# Values ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "text"),
    [
        ("0", "₹0.00"),
        ("999.5", "₹999.50"),
        ("1234", "₹1,234.00"),
        ("123456.789", "₹1,23,456.79"),
        ("12345678.9000", "₹1,23,45,678.90"),
        ("-1234567.1", "-₹12,34,567.10"),
        (None, None),
        ("", None),
        ("NaN", None),
        ("Infinity", None),
        ("SECRET", None),
        (True, None),
        ({"a": 1}, None),
    ],
)
def test_money_has_the_rupee_sign_and_indian_grouping(value, text):
    assert rupees(value) == text


@pytest.mark.parametrize(
    ("utc", "text"),
    [
        ("2027-01-01T04:05:00+00:00", "1 Jan, 9:35 AM"),
        ("2026-12-31T18:29:59+00:00", "31 Dec, 11:59 PM"),
        ("2026-12-31T18:30:00+00:00", "1 Jan, 12:00 AM"),
        ("2027-01-01T06:30:00+00:00", "1 Jan, 12:00 PM"),
        # A PostgreSQL session may hand back its own zone; SQLite none at all.
        ("2027-01-01T00:10:00+05:30", "1 Jan, 12:10 AM"),
        ("2027-01-01T04:05:00", "1 Jan, 9:35 AM"),
        ("not a time", None),
        (None, None),
    ],
)
def test_time_is_written_in_ist(utc, text):
    assert when(utc) == text


@pytest.mark.parametrize(
    ("symbol", "text"),
    [
        (SYMBOL, NAME),
        ("NIFTY24NOV2624000PE", "NIFTY 24 Nov 24000 PE"),
        ("VEDL25APR24292.5CE", "VEDL 25 Apr 292.5 CE"),
        ("NIFTY24NOV26FUT", "NIFTY 24 Nov FUT"),
        ("TEST_CONTRACT", "TEST CONTRACT"),
        ("@everyone", "everyone"),
        ("", None),
        (None, None),
        (7, None),
    ],
)
def test_contract_names_are_readable(symbol, text):
    assert contract_name(symbol) == text


# Trades ----------------------------------------------------------------------


def fill(side, **detail):
    return envelope(
        "paper_fill_verified",
        "TRADE",
        order_id="order-1",
        side=side,
        quantity=75,
        price="165.0500",
        fees="24.3100",
        **detail,
    )


def test_a_buy():
    assert shown(fill("BUY", contract=SYMBOL, total="12378.7500")) == (
        "Trade opened",
        f"Bought {NAME}.\nQuantity: 75\nPrice: ₹165.05\nTotal: ₹12,378.75\nCharges: ₹24.31",
        SANDBOX,
        BLUE,
    )


@pytest.mark.parametrize(
    ("net", "line", "colour"),
    [
        ("123456.5000", "Net profit after all charges: ₹1,23,456.50", GREEN),
        ("-450.0000", "Net loss after all charges: ₹450.00", RED),
        ("0.0000", "Net result after all charges: ₹0.00", BLUE),
    ],
)
def test_a_sell_says_profit_or_loss_in_words_and_colour(net, line, colour):
    data = fill("SELL", contract=SYMBOL, total="12378.75", net=net, exit_reason="TARGET_HIT")
    assert shown(data) == (
        "Trade closed",
        f"Sold {NAME}.\nQuantity: 75\nPrice: ₹165.05\nTotal: ₹12,378.75\nCharges: ₹24.31\n"
        f"{line}\nReason: Target reached",
        SANDBOX,
        colour,
    )


def test_a_sell_with_no_recorded_result_leaves_those_lines_out():
    assert shown(fill("SELL", contract=SYMBOL)) == (
        "Trade closed",
        f"Sold {NAME}.\nQuantity: 75\nPrice: ₹165.05\nCharges: ₹24.31",
        SANDBOX,
        BLUE,
    )


@pytest.mark.parametrize(
    ("side", "title", "text"),
    [
        ("BUY", "Trade opened", "A sandbox buy order was filled."),
        ("SELL", "Trade closed", "A sandbox sell order was filled."),
        (None, "Trade recorded", "A sandbox order was filled."),
    ],
)
def test_a_fill_with_nothing_else_recorded_is_still_a_sentence(side, title, text):
    assert shown(envelope("paper_fill_verified", "TRADE", side=side)) == (
        title,
        text,
        SANDBOX,
        BLUE,
    )


def test_an_unknown_exit_reason_becomes_words():
    data = fill("SELL", net="1", exit_reason="SOME_NEW_PCR_CODE")
    assert shown(data)[1].endswith("Reason: Some new PCR code")


# Controls and who used them --------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "title", "user", "auto", "unsaid", "rest", "colour"),
    [
        (
            "start",
            "Strategy started",
            "You started the strategy.",
            "Auto mode started the strategy.",
            "The strategy is running.",
            "It can now open sandbox trades.",
            BLUE,
        ),
        (
            "stop",
            "Strategy stopped",
            "You stopped the strategy.",
            "Auto mode stopped the strategy.",
            "The strategy is stopped.",
            HELD,
            BLUE,
        ),
        (
            "pause",
            "Entries paused",
            "You paused new entries.",
            "Auto mode paused new entries.",
            "New entries are paused.",
            HELD,
            BLUE,
        ),
        (
            "kill-switch",
            "Kill switch turned on",
            "You turned on the kill switch.",
            "Auto mode turned on the kill switch.",
            "The kill switch is on.",
            HELD,
            AMBER,
        ),
        (
            "configuration",
            "Settings saved",
            "You saved the strategy settings.",
            "Auto mode saved the strategy settings.",
            "The strategy settings were saved.",
            "New entries are paused until the strategy is started.",
            BLUE,
        ),
    ],
)
def test_a_control_says_who_used_it_only_when_that_is_recorded(
    kind, title, user, auto, unsaid, rest, colour
):
    for source, first in (("user", user), ("auto", auto), (None, unsaid), ("<@1>", unsaid)):
        payload = {"revision": 2, **({"source": source} if source else {})}
        assert told(kind, payload) == (title, f"{first}\n{rest}", SANDBOX, colour)


def test_the_kill_switch_says_when_it_also_holds_auto_mode():
    data = envelope("kill-switch", source="user", auto_mode_held=True)
    assert shown(data)[1] == (
        f"You turned on the kill switch.\n{HELD}\nAuto mode will not start the strategy again today."
    )


def test_a_trading_mode_change():
    assert told("mode_changed", {"revision": 3, "actor": "private", "new": "PAPER"}) == (
        "Trading mode changed",
        "The trading mode was changed in OpenAlgo.",
        SANDBOX,
        BLUE,
    )


def test_the_test_message():
    assert told("discord_test") == (
        "Test message",
        "Discord messages from NIFTY Algo are working.",
        SANDBOX,
        BLUE,
    )


# Auto mode -------------------------------------------------------------------


def test_auto_mode_turning_itself_off():
    destination, data = event_projection(
        event(
            "auto_mode",
            {
                "enabled": False,
                "revision": 3,
                "source": "system",
                "reason": "STRATEGY_VERSION_CHANGED",
            },
        )
    )
    assert destination == "system-warnings" and data["severity"] == "WARNING"
    again = "Turn it on again in NIFTY Algo if you want to keep using it."
    assert shown(data) == (
        "Auto mode turned off",
        f"The strategy version changed, so Auto mode was turned off.\n{again}",
        SANDBOX,
        AMBER,
    )
    bare = told("auto_mode", {"enabled": False, "source": "system"})
    assert bare[1] == f"OpenAlgo turned Auto mode off.\n{again}"


@pytest.mark.parametrize(
    "payload",
    [
        {"enabled": True, "source": "user"},
        {"enabled": False, "source": "user"},
        {"enabled": True, "source": "system"},
        {},
    ],
)
def test_the_traders_own_auto_mode_switch_sends_nothing(payload):
    assert event_projection(event("auto_mode", payload)) is None


@pytest.mark.parametrize(
    ("code", "reason", "action"),
    [
        ("KILL_SWITCH", "Kill switch activated", "Open NIFTY Algo in OpenAlgo and check it."),
        (
            "DAILY_LOCKOUT",
            "New entries locked for the day",
            "Auto mode can try again on the next trading day.",
        ),
        (
            "SAFETY_INTERLOCK",
            "Entries held by an open safety incident",
            "Open NIFTY Algo in OpenAlgo and check the open safety alert.",
        ),
    ],
)
def test_auto_mode_refusing_to_start(code, reason, action):
    destination, data = event_projection(
        event("auto_start_refused", {"reasons": [code, "READINESS_EVIDENCE_STALE"]})
    )
    assert destination == "system-warnings" and data["reasons"] == [code]
    assert shown(data) == (
        "Auto mode did not start",
        f"Auto mode did not start the strategy.\nReason: {reason}\n{action}",
        SANDBOX,
        AMBER,
    )


@pytest.mark.parametrize(
    "payload",
    [
        {"reasons": ["READINESS_EVIDENCE_STALE", "RUNNER_LEASE_LOST"]},
        {"reasons": ["RECONCILIATION_REQUIRED"]},
        {"reasons": "KILL_SWITCH"},
        {"reasons": [["KILL_SWITCH"]]},
        {},
    ],
)
def test_ordinary_waiting_sends_nothing(payload):
    assert event_projection(event("auto_start_refused", payload)) is None


# Risk ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kind", ["PROFIT_LOCK_ACTIVATED", "PROFIT_FLOOR_ACTIVATED", "profit_lock_activated"]
)
def test_profit_protected(kind):
    data = envelope(
        kind,
        "RISK",
        token="99",
        contract=SYMBOL,
        stop_before="170",
        stop_after="180",
        estimated_net="1400",
        floor_net="350",
        activation_net="400",
    )
    assert shown(data) == (
        "Profit protected",
        f"The stop loss for {NAME} moved up from ₹170.00 to ₹180.00.\n"
        "Estimated profit at that time: ₹1,400.00 after charges.",
        SANDBOX,
        BLUE,
    )


@pytest.mark.parametrize(
    ("detail", "text"),
    [
        ({}, "The stop loss now protects part of the profit."),
        ({"stop_after": "180"}, "The stop loss is now ₹180.00."),
        ({"stop_before": "180", "stop_after": "180"}, "The stop loss is now ₹180.00."),
        ({"contract": SYMBOL, "stop_after": "180"}, f"The stop loss for {NAME} is now ₹180.00."),
    ],
)
def test_profit_protected_with_missing_values(detail, text):
    assert shown(envelope("PROFIT_LOCK_ACTIVATED", "RISK", **detail))[1] == text


def test_profit_that_could_not_be_protected():
    title, text, footer, colour = shown(
        envelope("PROFIT_FLOOR_UNREPRESENTABLE", "RISK", contract=SYMBOL, stop_after="180")
    )
    assert (title, footer, colour) == ("Profit could not be protected", SANDBOX, AMBER)
    assert text == (
        f"No stop price could protect the profit on {NAME}, so OpenAlgo is closing the position."
    )
    assert shown(envelope("PROFIT_FLOOR_UNREPRESENTABLE", "RISK"))[1] == (
        "No stop price could protect the profit, so OpenAlgo is closing the position."
    )


@pytest.mark.parametrize("kind", ["trailing_stop_updated", "TRAILING_STOP_UPDATED"])
def test_one_trailing_stop_change(kind):
    data = envelope(kind, "RISK", contract=SYMBOL, stop_before="170", stop_price="172.5")
    assert shown(data) == (
        "Trailing stop moved",
        f"The stop loss for {NAME} moved up from ₹170.00 to ₹172.50.",
        SANDBOX,
        BLUE,
    )
    assert shown(envelope(kind, "RISK"))[1] == "The trailing stop moved up."


@pytest.mark.parametrize(
    ("kind", "net", "title", "text", "colour"),
    [
        (
            "MONTHLY_LOSS_LOCKED",
            "-2050.25",
            "Monthly loss limit reached",
            "Net loss for Jan 2027: ₹2,050.25",
            AMBER,
        ),
        (
            "MONTHLY_PROFIT_LOCKED",
            "512345",
            "Monthly profit target reached",
            "Net profit for Jan 2027: ₹5,12,345.00",
            BLUE,
        ),
    ],
)
def test_monthly_locks(kind, net, title, text, colour):
    rest = "No new trades will be opened this month."
    payload = {"month": "2027-01", "realized_net": net, "limit": "987654"}
    assert told(kind, payload) == (title, f"{text}\n{rest}", SANDBOX, colour)
    assert told(kind) == (title, rest, SANDBOX, colour)


def test_loss_cooldown():
    assert told("COOLDOWN_SCHEDULED", {"loss_session": "2027-01-01"}) == (
        "Loss cooldown scheduled",
        "The session ended in a loss, so no new trades will be opened on the next trading day.",
        SANDBOX,
        BLUE,
    )


# Warnings --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "title", "text"),
    [
        (
            "data_blocked",
            "Market data problem",
            "Market data is not available, so new entries are on hold.\n"
            "Check your broker login and the market feed in OpenAlgo.",
        ),
        (
            "reconciliation_blocked",
            "Account check failed",
            "The sandbox account balance could not be confirmed, so new entries are paused.\n"
            "Open NIFTY Algo in OpenAlgo and check it.",
        ),
        (
            "configuration_incompatible",
            "Settings need an update",
            "The saved settings do not fit this version of the strategy, so new entries are "
            "paused.\nOpen Settings in NIFTY Algo, check the values and save them again.",
        ),
        (
            "notification_worker_outage",
            "Discord messages were interrupted",
            "The message service had stopped and is running again. Some messages may be missing.\n"
            "Open NIFTY Algo in OpenAlgo to see the current state.",
        ),
    ],
)
def test_warnings_say_what_to_do_and_never_repeat_the_provider_text(kind, title, text):
    destination, data = event_projection(event(kind, {"reason": "private provider text"}))
    assert destination == "system-warnings"
    assert shown(data) == (title, text, SANDBOX, AMBER)


# Safety ----------------------------------------------------------------------


def alert(kind="safety_incident", severity="CRITICAL", mode="PAPER", **detail):
    detail = {"incident_id": 12, "code": "STALE_DATA", "status": "OPEN", **detail}
    return envelope(kind, severity, mode, **detail)


def test_a_safety_alert_keeps_its_incident_number():
    first = "Market data stopped updating.\nNew entries are paused."
    assert shown(alert()) == (
        "Safety alert",
        f"{first}\nIncident number: 12\n{LOOK}\n{ACK}",
        SANDBOX,
        RED,
    )
    assert shown(alert("incident_reminder")) == (
        "Safety alert still open",
        f"{first}\nIncident number: 12\n{LOOK}\n{ACK}",
        SANDBOX,
        RED,
    )


def test_an_acknowledged_alert_is_not_asked_to_be_acknowledged_again():
    seen = "You have acknowledged this alert. It stays open until it is resolved in OpenAlgo."
    for kind in ("safety_incident", "incident_reminder"):
        text = shown(alert(kind, status="ACKNOWLEDGED"))[1]
        assert text == (
            "Market data stopped updating.\nNew entries are paused.\nIncident number: 12\n"
            f"{seen}\n{LOOK}"
        )


def test_a_safety_alert_says_when_it_also_holds_auto_mode():
    assert (
        "New entries are paused.\nAuto mode will not start the strategy again today.\n"
        in shown(alert(auto_mode_held=True))[1]
    )


def test_a_warning_alert_does_not_claim_that_entries_are_paused():
    assert shown(alert(severity="WARNING")) == (
        "Safety alert",
        f"Market data stopped updating.\nIncident number: 12\n{LOOK}\n{ACK}",
        SANDBOX,
        AMBER,
    )


def test_acknowledged_and_resolved():
    assert shown(alert("safety_acknowledged", status="ACKNOWLEDGED")) == (
        "Safety alert acknowledged",
        "Market data stopped updating.\n"
        "It is still open. New entries stay paused until it is resolved in OpenAlgo.\n"
        "Incident number: 12",
        SANDBOX,
        RED,
    )
    assert shown(alert("safety_resolved", status="RESOLVED")) == (
        "Safety alert resolved",
        "Market data stopped updating.\nNew entries stay paused until the strategy is started.\n"
        "Incident number: 12",
        SANDBOX,
        BLUE,
    )


def test_an_alert_with_missing_or_unknown_values():
    assert shown(alert(code="SOME_NEW_CODE"))[1].startswith("Some new code.\n")
    bare = envelope("safety_incident", "CRITICAL")
    assert shown(bare)[1] == f"New entries are paused.\n{LOOK}"
    assert shown(alert(mode="SHADOW"))[2] == RESEARCH
    assert shown(alert(mode="LIVE"))[2] == "Live | 1 Jan, 9:35 AM"


# Reports and digests ---------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "period", "title", "text"),
    [
        ("DAILY", "2026-12-31", "Daily report ready", "The report for 31 Dec 2026 is attached."),
        ("DAILY", "2027-01-01", "Daily report ready", "The report for 1 Jan 2027 is attached."),
        ("MONTH_END", "2026-12", "Monthly report ready", "The report for Dec 2026 is attached."),
        (
            "MILESTONE",
            "2026-12-LOSS_LOCK",
            "Monthly loss limit report ready",
            "The report for Dec 2026 is attached.",
        ),
        (
            "MILESTONE",
            "2026-12-PROFIT_LOCK",
            "Monthly profit target report ready",
            "The report for Dec 2026 is attached.",
        ),
        ("DAILY", None, "Daily report ready", "The report is attached."),
        ("NEW_KIND", "SOME_KEY", "Report ready", "The report is attached."),
    ],
)
def test_reports(kind, period, title, text):
    data = {"report_id": 9, "kind": kind, "period_key": period, "sha256": "secret"}
    assert told("report_generated", data) == (title, text, SANDBOX, BLUE)


def test_trailing_stop_digest_shows_the_latest_stop_of_each_contract():
    details = [
        {"token": "1", "contract": SYMBOL, "stop_price": "110"},
        {"token": "2", "contract": "NIFTY05JAN2725000PE", "stop_price": "90"},
        {"token": "1", "contract": SYMBOL, "stop_price": "111.5"},
    ]
    assert shown(envelope("trail_digest", "RISK", events=12, details=details)) == (
        "Trailing stop moved",
        "The trailing stop moved up 12 times.\n"
        f"Stop loss for {NAME}: ₹111.50\nStop loss for NIFTY 5 Jan 25000 PE: ₹90.00",
        SANDBOX,
        BLUE,
    )
    old = envelope("trail_digest", "RISK", events=1, details=[{"token": "9", "stop_price": "90"}])
    assert shown(old)[1] == "The trailing stop moved up once.\nStop loss: ₹90.00"
    assert shown(envelope("trail_digest", "RISK"))[1] == "The trailing stop moved up."


def test_research_trades_digest():
    activity = [
        {"shadow_id": 1, "kind": "SHADOW_OPENED"},
        {"shadow_id": 2, "kind": "SHADOW_OPENED"},
        {"shadow_id": 1, "kind": "SHADOW_CLOSED"},
        {"shadow_id": 1, "kind": "SHADOW_PREEMPTED"},
        {"shadow_id": 3, "kind": "SHADOW_MIRROR_OPENED"},
        {"shadow_id": 3, "kind": "SHADOW_MIRROR_CLOSED"},
        {"shadow_id": 3, "kind": "trailing_stop_updated"},
        {"shadow_id": 3, "kind": "PROFIT_LOCK_ACTIVATED"},
        {"shadow_id": 3, "kind": "SOME_NEW_UPDATE"},
    ]
    data = envelope(
        "shadow_digest",
        "TRADE",
        "SHADOW",
        events=12,
        mirror_events_non_additive=2,
        activity=activity,
        omitted_details=3,
    )
    assert shown(data) == (
        "Research trades update",
        "Research trades opened: 2\n"
        "Research trades closed: 1\n"
        "Research trades replaced by a sandbox trade: 1\n"
        "Sandbox trades copied for research: 1\n"
        "Copied sandbox trades closed: 1\n"
        "Trailing stops moved: 1\n"
        "Profits protected: 1\n"
        "Some new update: 1\n"
        "Other updates: 3\n"
        "Copied trades are already counted in your sandbox results.",
        RESEARCH,
        BLUE,
    )
    assert shown(envelope("shadow_digest", "TRADE", "SHADOW"))[1] == (
        "Research trades have new updates."
    )


@pytest.mark.parametrize(
    ("net", "line"),
    [
        ("1234.5", "\nEstimated profit after charges: ₹1,234.50"),
        ("-90", "\nEstimated loss after charges: ₹90.00"),
        (None, ""),
    ],
)
def test_one_research_trade(net, line):
    payload = {"shadow_id": 3, "activity": "SHADOW_CLOSED", "additive": True, "net": net}
    assert told("shadow_activity", payload) == (
        "Research trades update",
        f"Research trades closed: 1{line}",
        RESEARCH,
        BLUE,
    )


def test_research_results_digest():
    details = [
        {"opportunity_id": "a" * 64, "outcome": "THRESHOLD_FAVORABLE", "basis": "UNDERLYING_ATR"},
        {"opportunity_id": "b" * 64, "outcome": "THRESHOLD_FAVORABLE", "basis": "UNDERLYING_ATR"},
        {"opportunity_id": "c" * 64, "outcome": None, "basis": "UNDERLYING_ATR"},
    ]
    data = envelope("research_digest", "RESEARCH", "RESEARCH", events=5, details=details)
    note = "These studies follow the NIFTY price. They do not show option profit or loss."
    assert shown(data) == (
        "Research results ready",
        f"Signal studies finished: 5\nFavorable threshold reached: 2\n{note}",
        RESEARCH,
        BLUE,
    )
    assert shown(envelope("research_digest", "RESEARCH", "RESEARCH"))[1] == note


# Anything else ---------------------------------------------------------------


def test_an_unknown_or_damaged_queued_message_is_still_readable():
    assert shown(envelope("some_new_event", code="NEW_CODE")) == (
        "Some new event",
        "New code.\nOpen NIFTY Algo in OpenAlgo for the details.",
        SANDBOX,
        BLUE,
    )
    assert shown({"occurred_at": "broken"}) == (
        "NIFTY Algo update",
        "Open NIFTY Algo in OpenAlgo for the details.",
        "NIFTY Algo",
        BLUE,
    )
    for kind in ("trail_digest", "shadow_digest", "research_digest"):
        for broken in ("text", [1, None], {"a": 1}):
            shown(envelope(kind, details=broken, activity=broken, events="many"))


def test_the_old_envelope_format_is_still_readable():
    old = envelope(
        "paper_fill_verified",
        "TRADE",
        order_id="a1",
        side="BUY",
        quantity=65,
        price="120.0000",
        fees="20.1",
    )
    assert shown(old)[1] == (
        "A sandbox buy order was filled.\nQuantity: 65\nPrice: ₹120.00\nCharges: ₹20.10"
    )
    assert shown(envelope("stop", revision=2, control="stop"))[1] == (
        f"The strategy is stopped.\n{HELD}"
    )


def test_every_label_survives_the_mention_filter():
    from services.nifty_algo.discord_messages import words

    for code, label in LABELS.items():
        assert words(code) == label


def test_text_that_looks_like_a_mention_or_a_link_is_defused():
    nasty = "@everyone <@&123> <#9> [x](https://evil.invalid) `a_b` **c**"
    for data in (
        fill("SELL", contract=nasty, exit_reason=nasty),
        alert(code=nasty),
        envelope(nasty),
        envelope("trail_digest", events=1, details=[{"contract": nasty, "stop_price": "1"}]),
        envelope("research_digest", events=1, details=[{"outcome": nasty}]),
        envelope("shadow_digest", events=1, activity=[{"kind": nasty}]),
        envelope("report_generated", period_key=nasty),
        envelope("discord_test", mode=nasty),
    ):
        text = "\n".join(shown(data)[:3])
        assert not re.search(r"[@<>\[\]`*_#]|://", text), text
        payload = message_payload(data, DiscordSettings.model_validate(configuration()), 7)
        assert payload["allowed_mentions"]["parse"] == []


def test_discord_length_limits_hold_for_oversized_values():
    long = "LONG_" * 2000
    details = [{"contract": f"{n}{long}", "stop_price": "1", "outcome": long} for n in range(500)]
    for data in (
        fill("SELL", contract=long, exit_reason=long),
        alert(code=long),
        envelope(long),
        envelope("trail_digest", events=1, details=details),
        envelope("research_digest", events=1, details=details),
        envelope("discord_test", mode=long),
    ):
        title, text, footer, _ = shown(data)
        assert len(title) <= 256 and len(text) <= 4096 and len(footer) <= 2048
        assert len(title) + len(text) + len(footer) <= 6000


def test_the_role_ping_is_unchanged():
    settings = DiscordSettings.model_validate(configuration())
    for kind, pings in (("safety_incident", 1), ("incident_reminder", 1), ("safety_resolved", 0)):
        payload = message_payload(alert(kind), settings, 7)
        assert len(payload["allowed_mentions"]["roles"]) == pings
        assert bool(payload["content"]) is bool(pings)
        assert payload["nonce"] == "7" and payload["enforce_nonce"] is True


# What the projector looks up -------------------------------------------------


def filled_order(store, side, order_id, *, token="99", at=AT, symbol=SYMBOL):
    with store.sessions.begin() as db:
        db.add(
            NiftyOrder(
                user_id=USER,
                order_id=order_id,
                intent_id=order_id,
                side=side,
                symbol=symbol,
                token=token,
                quantity=75,
                status="FILLED",
                reason="",
                price=Decimal("165.05"),
                fees=Decimal("24.31"),
                payload={"secret": "must-not-leak"},
                eligible_at=at,
                expires_at=at,
                created_at=at,
            )
        )
    store.record_event(
        USER,
        "paper_fill_verified",
        {
            "order_id": order_id,
            "side": side,
            "quantity": 75,
            "price": "165.05",
            "fees": "24.31",
        },
        at,
    )


def journal(store, net, *, reason="TRAILING_STOP"):
    with store.sessions.begin() as db:
        db.add(
            NiftyTrade(
                user_id=USER,
                entry_order_id="buy-1",
                exit_order_id="sell-1",
                symbol=SYMBOL,
                quantity=75,
                entry_price=Decimal("160"),
                exit_price=Decimal("165.05"),
                gross=Decimal("378.75"),
                fees=Decimal("48"),
                net=Decimal(net),
                reason=reason,
                opened_at=AT,
                closed_at=AT,
            )
        )


def queued(store, at=AT):
    """Every newly queued message, oldest first, as the trader reads it."""
    store.project_discord_notifications(USER, at)
    rows = store.notifications(USER)
    assert "must-not-leak" not in dumps(rows)
    return [shown(row["envelope"]) for row in reversed(rows)]


def test_a_fill_is_completed_from_the_recorded_order_and_trade(store):
    configured(store)
    filled_order(store, "BUY", "buy-1")
    filled_order(store, "SELL", "sell-1")
    journal(store, "330.75")
    opened, closed = queued(store)
    assert opened[1] == (
        f"Bought {NAME}.\nQuantity: 75\nPrice: ₹165.05\nTotal: ₹12,378.75\nCharges: ₹24.31"
    )
    assert closed[1].endswith("Net profit after all charges: ₹330.75\nReason: Trailing stop")
    assert closed[3] == GREEN


def test_a_fill_whose_records_are_missing_guesses_nothing(store):
    configured(store)
    store.record_event(USER, "paper_fill_verified", {"order_id": "gone", "side": "SELL"}, AT)
    store.record_event(USER, "paper_fill_verified", {"order_id": ["bad"], "side": "SELL"}, AT)
    assert [row[1] for row in queued(store)] == ["A sandbox sell order was filled."] * 2


def test_another_users_order_is_never_looked_up(store):
    configured(store)
    filled_order(store, "SELL", "sell-1")
    with store.sessions.begin() as db:
        db.get(NiftyOrder, (USER, "sell-1")).user_id = "other"
    assert NAME not in queued(store)[0][1]


def test_real_executor_fills_match_the_ledger(store):
    from test.test_nifty_algo_analytics_integration import round_trip
    from test.test_nifty_algo_paper_executor import NOW

    seed_market_timing()
    configured(store)
    trade = round_trip(store)
    opened, closed = [row for row in queued(store, NOW) if row[0].startswith("Trade ")]
    assert opened[1].startswith("Bought TEST CONTRACT.\nQuantity: ")
    assert rupees(abs(Decimal(trade["net"]))) in closed[1]
    assert closed[1].endswith("Reason: Target reached")


def test_a_stop_change_names_the_contract_recorded_for_its_token(store):
    configured(store)
    filled_order(store, "BUY", "older", at=AT - timedelta(days=30), symbol="NIFTY01DEC2624000CE")
    filled_order(store, "BUY", "buy-1")
    filled_order(store, "BUY", "later", at=AT + timedelta(days=30), symbol="NIFTY02FEB2724000CE")
    lock = {"token": "99", "stop_before": "170", "stop_after": "180", "estimated_net": "400"}
    store.record_event(USER, "PROFIT_LOCK_ACTIVATED", lock, AT)
    store.record_event(USER, "PROFIT_LOCK_ACTIVATED", {**lock, "token": "unknown"}, AT)
    known, unknown = [row for row in queued(store) if row[0] == "Profit protected"]
    assert known[1].startswith(f"The stop loss for {NAME} moved up")
    assert unknown[1].startswith("The stop loss moved up")


def test_the_trailing_digest_names_the_contract(store):
    configured(store)
    filled_order(store, "BUY", "buy-1")
    for price in ("171", "172"):
        store.record_event(USER, "trailing_stop_updated", {"token": "99", "stop_price": price}, AT)
    store.project_discord_notifications(USER, AT)
    assert store.project_routine_digests(USER, AT + timedelta(minutes=1)) == 1
    assert shown(store.notifications(USER)[0]["envelope"]) == (
        "Trailing stop moved",
        f"The trailing stop moved up 2 times.\nStop loss for {NAME}: ₹172.00",
        SANDBOX,
        BLUE,
    )


def auto_mode(store, enabled=1):
    with store.sessions.begin() as db:
        db.add(
            NiftyAutoMode(
                user_id=USER, enabled=enabled, revision=2, changed_at=AT, change_source="user"
            )
        )


@pytest.mark.parametrize(
    ("enabled", "at", "held"),
    [(1, AT, True), (0, AT, False), (1, datetime(2027, 1, 1, 3, 30, tzinfo=UTC), False)],
)
def test_an_alert_or_kill_switch_after_the_open_says_it_holds_auto_mode(store, enabled, at, held):
    configured(store)
    auto_mode(store, enabled)
    store.raise_safety_incident(
        USER, "feed", mode="PAPER", code="STALE_DATA", severity="CRITICAL", now=at
    )
    store.raise_safety_incident(
        USER, "small", mode="PAPER", code="STALE_DATA", severity="WARNING", now=at
    )
    store.record_event(USER, "kill-switch", {"source": "user"}, at)
    line = "Auto mode will not start the strategy again today."
    assert [line in row[1] for row in queued(store, AT)] == [held, False, held]


def test_a_repeated_refusal_for_the_same_cause_is_one_message(store):
    configured(store)
    for reasons in (
        ["RUNNER_LEASE_LOST"],
        ["KILL_SWITCH"],
        ["KILL_SWITCH", "READINESS_EVIDENCE_STALE"],
        ["SAFETY_INTERLOCK"],
    ):
        store.record_event(USER, "auto_start_refused", {"reasons": reasons, "source": "auto"}, AT)
    store.record_event(USER, "start", {"source": "auto"}, AT)
    store.record_event(USER, "auto_start_refused", {"reasons": ["SAFETY_INTERLOCK"]}, AT)
    titles = [row[0] for row in queued(store)]
    assert titles == ["Auto mode did not start"] * 2 + [
        "Strategy started",
        "Auto mode did not start",
    ]


# Command replies -------------------------------------------------------------


def ask(store, name, *, at=AT, **updates):
    response = command_response(
        store,
        USER,
        DiscordSettings.model_validate(configuration()),
        interaction(name, **updates),
        at,
    )
    assert response["type"] == 4 and response["data"]["flags"] == 64
    assert response["data"]["allowed_mentions"]["parse"] == []
    return response["data"]


def answer(*args, **kwargs):
    data = ask(*args, **kwargs)
    assert data["content"] == ""
    (card,) = data["embeds"]
    text = (card["title"], card["description"], card["footer"]["text"])
    assert not RAW.search("\n".join(text)), text
    assert card["color"] == BLUE
    return text


OPEN = datetime(2027, 1, 1, 5, 30, tzinfo=UTC)  # 11:00 AM IST, inside the entry window
WAITING = "AWAITING_NEXT_COMPLETED_ENTRY_BAR"
ON = "On. Next check after the current 5-minute candle closes."


def trading(store, *, at=OPEN, state="RUNNING", holidays=(), settings=None, **lease):
    """A strategy on a trading day whose monitor was last ready a few minutes ago."""
    seed_market_timing()
    configured(store)
    store.account(USER, at)
    seed_approved_nfo_calendar(store, USER, 2027, holidays)
    with store.sessions.begin() as db:
        row = db.get(NiftyState, USER)
        row.state = state
        row.configuration = {**row.configuration, **(settings or {})}
        configuration_id = row.configuration_id
    payload = {
        "entries_ready": False,
        "reason": WAITING,
        "waiting_for": None,
        "started_at": at.isoformat(),
        "last_boundary": 6001234,
        "configuration_id": configuration_id,
        "assessed_at": (at - timedelta(minutes=3)).isoformat(),
    }
    store.claim_runner(USER, "private-owner", at, payload={**payload, **lease})


def entries(store, at=OPEN, name="status"):
    """The "New entries" line of a reply, and every reason under it."""
    lines = answer(store, name, at=at)[1].split("\n")
    (line,) = [line for line in lines if line.startswith("New entries: ")]
    reasons = [line.removeprefix("Reason: ") for line in lines if line.startswith("Reason: ")]
    return line.removeprefix("New entries: "), reasons


@pytest.mark.parametrize(
    ("name", "title"), [("status", "Strategy status"), ("health", "Strategy health")]
)
def test_status_and_health_replies(store, name, title):
    trading(store)
    assert answer(store, name, at=OPEN) == (
        title,
        f"Strategy: Running\nNew entries: {ON}\nStrategy monitor: Connected\n"
        "Last check: 1 Jan, 10:57 AM",
        "Sandbox | 1 Jan, 11:00 AM",
    )


def test_entries_are_on_right_after_a_passed_check(store):
    trading(store, entries_ready=True, reason=None, assessed_at=OPEN.isoformat())
    assert entries(store) == ("On", [])


@pytest.mark.parametrize(
    ("problem", "words"),
    [
        (
            "DATA_PIPELINE_UNAVAILABLE",
            "Market data is unavailable. Check your broker connection and market feed, then wait "
            "for the next assessment.",
        ),
        ("HISTORY_TEMPORARILY_UNAVAILABLE", "Price history not available yet"),
        ("WARMUP_REQUIRED", "Not enough completed candles yet"),
        (
            "PCR_QUOTES_UNAVAILABLE",
            "Your broker did not return the option quotes. Check that you are logged in to your "
            "broker. The reading is tried again automatically.",
        ),
        ("R-PCR", "Put-call ratio"),
    ],
)
@pytest.mark.parametrize("reason", [WAITING, "R-PCR: PCR_STALE; R-ADX"])
def test_a_real_problem_is_told_instead_of_the_wait(store, reason, problem, words):
    trading(store, reason=reason, waiting_for=problem)
    assert entries(store) == ("Blocked", [words])


@pytest.mark.parametrize(
    ("reason", "words"),
    [
        ("COMPLETED_CANDLE_TEMPORARILY_UNAVAILABLE", ["Latest completed candle not available yet"]),
        ("R-ADX, NEW_CODE", ["ADX trend strength", "New code"]),
        ("R-ADX; NEW_CODE", ["ADX trend strength", "New code"]),
        (None, ["Not checked yet"]),
    ],
)
def test_a_check_that_did_not_finish_blocks_entries(store, reason, words):
    trading(store, reason=reason)
    assert entries(store) == ("Blocked", words)


def test_a_ready_check_that_has_aged_is_not_called_on(store):
    trading(store, entries_ready=True, reason=None)
    assert entries(store) == ("Blocked", ["The last readiness check is too old"])


IST_DAY = datetime(2026, 12, 31, 18, 30, tzinfo=UTC)  # midnight IST on 1 January


@pytest.mark.parametrize(
    ("clock", "settings", "line"),
    [
        ((9, 0), {}, "Open from 10:30 AM"),
        ((10, 29), {}, "Open from 10:30 AM"),
        ((10, 30), {}, ON),
        ((14, 44), {}, ON),
        ((14, 45), {}, "Closed for today"),
        ((20, 0), {}, "Closed for today"),
        ((11, 0), {"entry_after": "11:15:00"}, "Open from 11:15 AM"),
        ((12, 59), {"entry_after": "11:15:00", "entry_before": "13:00:00"}, ON),
        ((13, 0), {"entry_before": "13:00:00"}, "Closed for today"),
    ],
)
@pytest.mark.parametrize("problem", [None, "DATA_PIPELINE_UNAVAILABLE"])
def test_the_saved_entry_window_is_told(store, clock, settings, line, problem):
    at = IST_DAY + timedelta(hours=clock[0], minutes=clock[1])
    trading(store, at=at, settings=settings, waiting_for=problem)
    if problem and line == ON:
        assert entries(store, at)[0] == "Blocked"
    else:
        assert entries(store, at) == (line, [])


@pytest.mark.parametrize(("close", "line"), [(12, "Closed for today"), (15, ON)])
def test_a_shortened_session_closes_entries_earlier(store, monkeypatch, close, line):
    trading(store)
    at = IST_DAY + timedelta(hours=11, minutes=56)
    store.claim_runner(
        USER, "private-owner", at, payload={"entries_ready": False, "reason": WAITING}
    )
    day = IST_DAY.astimezone(IST)
    window = (day + timedelta(hours=9, minutes=15), day + timedelta(hours=close))
    monkeypatch.setattr(
        "services.nifty_algo.discord_bot.nifty_session",
        lambda *args, **kwargs: {"status": "TRADING", "window": window},
    )
    assert entries(store, at) == (line, [])


@pytest.mark.parametrize("hour", [5, 11, 20])
def test_a_holiday_is_blocked_whatever_the_time(store, hour):
    at = IST_DAY + timedelta(hours=hour)
    trading(store, at=at, holidays=[{"date": "2027-01-01", "name": "Test holiday"}])
    assert entries(store, at) == ("Blocked", ["The market is closed for a holiday"])


def test_a_weekend_is_blocked(store):
    at = OPEN + timedelta(days=1)
    trading(store, at=at)
    assert entries(store, at) == ("Blocked", ["The market is closed for the weekend"])


@pytest.mark.parametrize(
    ("state", "words"),
    [
        ("PAUSED", "New entries are paused"),
        ("STOPPED", "Strategy stopped"),
        ("KILLED", "Kill switch activated"),
    ],
)
@pytest.mark.parametrize("hour", [9, 11, 20])
def test_a_strategy_that_is_not_running_is_blocked(store, state, words, hour):
    at = IST_DAY + timedelta(hours=hour)
    trading(store, at=at, state=state)
    assert entries(store, at) == ("Blocked", [words])


@pytest.mark.parametrize(
    ("hold", "words"),
    [
        ("killed", "Kill switch activated"),
        ("daily", "New entries locked for the day"),
        ("cooldown", "Loss cooldown active for this session"),
        ("unresolved", "Loss cooldown date not yet resolved"),
        ("loss", "Monthly loss limit reached"),
        ("profit", "Monthly profit target reached"),
        ("incident", "Entries held by an open safety incident"),
        ("account", "Account balance needs to be reconciled"),
    ],
)
@pytest.mark.parametrize("ready", [True, False])
def test_every_hold_blocks_with_its_reason(store, hold, words, ready):
    lease = {"entries_ready": True, "reason": None, "assessed_at": OPEN.isoformat()}
    trading(store, **(lease if ready else {}))
    with store.sessions.begin() as db:
        if hold == "killed":
            db.get(NiftyState, USER).killed = 1
        elif hold == "daily":
            db.get(NiftyState, USER).daily_locked = 1
        elif hold == "account":
            db.get(NiftyAccount, USER).reconciled = 0
        elif hold in ("cooldown", "unresolved"):
            db.add(
                NiftyCooldown(
                    user_id=USER,
                    loss_session="2026-12-31",
                    cooldown_session="2027-01-01" if hold == "cooldown" else None,
                    loss_event_id=1,
                    entry_order_id="prior-entry",
                    realized_net=-1,
                    created_at=AT,
                    updated_at=AT,
                )
            )
        elif hold in ("loss", "profit"):
            db.add(
                NiftyMonth(
                    user_id=USER,
                    month="2027-01",
                    created_at=AT,
                    updated_at=AT,
                    **{f"{hold}_locked_at": AT},
                )
            )
        elif hold == "incident":
            db.add(
                NiftySafetyIncident(
                    user_id=USER,
                    incident_key="feed",
                    mode="PAPER",
                    code="STALE_DATA",
                    severity="CRITICAL",
                    status="OPEN",
                    created_at=AT,
                )
            )
    assert entries(store) == ("Blocked", [words])


def test_a_monitor_that_is_not_connected_blocks_entries(store):
    trading(store)
    later = OPEN + timedelta(hours=1)
    assert entries(store, later) == ("Blocked", ["The strategy monitor lost its connection"])
    with store.sessions.begin() as db:
        db.execute(delete(NiftyRunnerLease))
    assert entries(store) == ("Blocked", ["The strategy monitor is not connected"])


def test_the_days_entry_already_made_is_not_called_on(store):
    trading(store)
    with store.sessions.begin() as db:
        db.get(NiftyAccount, USER).daily_entries = 1
    assert entries(store) == ("Blocked", ["Session entry allowance already used"])
    with store.sessions.begin() as db:
        db.get(NiftyAccount, USER).day = "2026-12-31"  # Not rolled over yet today.
    assert entries(store) == (ON, [])


def test_settings_that_cannot_be_read_block_entries(store):
    trading(store)
    with store.sessions.begin() as db:
        row = db.get(NiftyState, USER)
        row.configuration = {**row.configuration, "entry_after": "not a time"}
    assert entries(store) == ("Blocked", ["The saved settings need to be updated"])


def test_a_new_installation_is_blocked_with_every_reason(store):
    configured(store)
    with store.sessions.begin() as db:
        db.execute(delete(NiftyState))
    assert entries(store) == (
        "Blocked",
        [
            "Strategy not set up",
            "Account balance needs to be reconciled",
            "The strategy monitor is not connected",
        ],
    )


@pytest.mark.parametrize("name", ["status", "health"])
def test_only_the_reason_text_of_the_monitor_is_sent(store, name):
    trading(store, waiting_for="R-PCR")
    sent = dumps(ask(store, name, at=OPEN))
    for private in ("private-owner", "6001234", store.read(USER)["configuration_id"], "expires"):
        assert private not in sent


def test_a_status_reply_writes_nothing(store):
    trading(store)
    before = store.read(USER), store.events(USER), store.runner_status(USER, OPEN)
    entries(store)
    assert (store.read(USER), store.events(USER), store.runner_status(USER, OPEN)) == before


def test_position_reply(store):
    assert answer(store, "position") == (
        "No open position",
        "There is no open sandbox position.",
        SANDBOX,
    )
    with store.sessions.begin() as db:
        db.add(
            NiftyPosition(
                user_id=USER,
                token="99",
                symbol=SYMBOL,
                instrument={},
                quantity=75,
                entry_price=Decimal("165.05"),
                entry_order_id="buy-1",
                highest=Decimal("170"),
                opened_at=AT,
            )
        )
    first = f"{NAME}\nQuantity: 75\nBuy price: ₹165.05\n"
    assert answer(store, "position") == ("Open position", f"{first}Status: Open", SANDBOX)
    with store.sessions.begin() as db:
        protection = {"stop_price": "150", "exit_reason": "TRAILING_STOP"}
        db.add(NiftyProtection(user_id=USER, token="99", payload=protection))
    assert answer(store, "position")[1] == f"{first}Stop loss: ₹150.00\nStatus: Exit needed"


@pytest.mark.parametrize(
    ("name", "title", "period"),
    [("today", "Today's results", "today"), ("month", "This month's results", "this month")],
)
def test_result_replies(store, monkeypatch, name, title, period):
    rest = "Open positions are not included."
    assert answer(store, name) == (title, f"No trades were closed {period}.\n{rest}", SANDBOX)
    metrics = {
        "trades": 4,
        "wins": 2,
        "losses": 1,
        "total_gross": "123656.5",
        "costs": "200",
        "total_net": "123456.5",
    }
    monkeypatch.setattr(store, "analytics_snapshot", lambda *a, **k: {"metrics": metrics})
    assert answer(store, name)[1] == (
        "Trades closed: 4\nIn profit: 2\nIn loss: 1\nProfit before charges: ₹1,23,656.50\n"
        f"Charges: ₹200.00\nNet profit: ₹1,23,456.50\n{rest}"
    )
    metrics.update(total_gross="-10", total_net="-210")
    with store.sessions.begin() as db:
        db.add(
            NiftyMonth(
                user_id=USER, month="2027-01", created_at=AT, updated_at=AT, loss_locked_at=AT
            )
        )
    assert answer(store, name)[1] == (
        "Trades closed: 4\nIn profit: 2\nIn loss: 1\nLoss before charges: ₹10.00\n"
        f"Charges: ₹200.00\nNet loss: ₹210.00\n{rest}\n"
        "Monthly loss limit reached. No new trades will be opened this month."
    )


def test_result_replies_never_send_the_profit_target(store):
    with store.sessions.begin() as db:
        state = db.get(NiftyState, USER)
        state.configuration = {**state.configuration, "monthly_profit_target": "98765"}
    assert "98,765" not in answer(store, "month")[1]
    assert "98765" not in dumps(ask(store, "month"))


def acknowledge(value):
    return {"data": {"name": "ack", "options": [{"name": "incident-id", "value": value}]}}


def test_ack_replies(store):
    configured(store)
    incident = critical(store)
    number = str(incident["id"])
    text = (
        "Safety alert acknowledged",
        "Market data stopped updating.\n"
        "It is still open. New entries stay paused until it is resolved in OpenAlgo.\n"
        f"Incident number: {number}",
        SANDBOX,
    )
    assert answer(store, "ack", **acknowledge(number)) == text
    assert answer(store, "ack", id="300000000000000002", **acknowledge(number)) == text
    with store.sessions.begin() as db:
        db.get(NiftySafetyIncident, incident["id"]).status = "RESOLVED"
    assert answer(store, "ack", id="300000000000000003", **acknowledge(number)) == (
        "Safety alert already resolved",
        f"Market data stopped updating.\nIncident number: {number}",
        SANDBOX,
    )
    assert ask(store, "ack", id="300000000000000004", **acknowledge("999"))["content"] == (
        "No safety alert has that incident number. Check the number and try again."
    )
    for value in ("abc", "0", None, 12):
        assert ask(store, "ack", **acknowledge(value))["content"] == (
            "Enter the incident number shown in the safety alert, for example 12."
        )


def test_refused_commands_are_plain_sentences(store):
    denied = "Not authorized, or this command is not available here."
    assert ask(store, "buy")["content"] == denied
    assert ask(store, "ack", **acknowledge("1"))["content"] == (
        "Discord messages are turned off in OpenAlgo."
    )
    report = {"data": {"name": "report", "options": []}}
    assert ask(store, "report", **report)["content"] == "Choose the daily or the monthly report."
    daily = {"data": {"name": "report", "options": [{"name": "daily", "type": 1}]}}
    assert ask(store, "report", **daily)["content"] == (
        "The report could not be sent here. Open Reports in NIFTY Algo on OpenAlgo."
    )


def test_interaction_endpoint_refusals_are_plain_sentences(client, store, monkeypatch):
    from test.test_nifty_algo_discord import APP, KEY

    configured(store)
    url = f"/api/nifty-algo/discord/interactions/{APP}"

    def post():
        raw = dumps(interaction("status")).encode()
        stamp = str(int(datetime.now(UTC).timestamp()))
        headers = {
            "X-Signature-Timestamp": stamp,
            "X-Signature-Ed25519": KEY.sign(stamp.encode() + raw).hex(),
        }
        return client.post(url, data=raw, headers=headers).json["data"]["content"]

    monkeypatch.setattr(store, "discord_status_snapshot", Mock(side_effect=OSError("private")))
    assert post() == (
        "This information is not available right now. Check OpenAlgo. Your trading was not changed."
    )
    store.save_discord_configuration(USER, 1, configuration(enabled=False), None, AT)
    assert post() == "Discord messages are turned off in OpenAlgo."


@pytest.mark.parametrize(
    ("case", "title", "text"),
    [
        ("attached", "Report ready", "The report is attached."),
        (
            "no_permission",
            "Report not attached",
            "The bot may not attach files here. Open Reports in NIFTY Algo on OpenAlgo.",
        ),
        (
            "too_large",
            "Report not attached",
            "The report is too large to attach here. Open Reports in NIFTY Algo on OpenAlgo.",
        ),
        (
            "damaged",
            "Report not attached",
            "The report file could not be checked. Open Reports in NIFTY Algo on OpenAlgo.",
        ),
        (
            "missing",
            "Report not available",
            "There is no report to send yet. Open Reports in NIFTY Algo on OpenAlgo.",
        ),
        (
            "not_authorized",
            "Report not available",
            "You are no longer allowed to use this command here.",
        ),
    ],
)
def test_private_report_replies(store, monkeypatch, case, title, text):
    configured(store)
    limit = {"no_permission": 0, "too_large": 1}.get(case, 8 * 1024 * 1024)
    if case != "missing":
        with store.sessions.begin() as db:
            db.add(
                NiftyReport(
                    user_id=USER,
                    kind="DAILY",
                    period_key="2026-12-31",
                    generation_status="GENERATED",
                    delivery_status="SKIPPED",
                    generated_at=AT,
                    created_at=AT,
                    updated_at=AT,
                )
            )
    response = command_response(
        store,
        USER,
        DiscordSettings.model_validate(configuration()),
        interaction(
            "report",
            token="opaque",
            attachment_size_limit=limit,
            app_permissions=str(1 << 15),
            data={"name": "report", "options": [{"name": "daily", "type": 1}]},
        ),
        AT,
    )
    assert response == {"type": 5, "data": {"flags": 64}}
    if case == "not_authorized":
        other = configuration(authorized_users=["100000000000000099"])
        store.save_discord_configuration(USER, 1, other, None, AT)
    transport = Mock()
    transport.edit_private_report.return_value = {"outcome": "DELIVERED", "code": "OK"}
    worker = NotificationWorker(store, USER, transport=transport, clock=lambda: AT)
    found = Mock(return_value=("report.pdf", b"%PDF-1.4", "application/pdf"))
    if case == "damaged":
        found.side_effect = ValueError("private path")
    monkeypatch.setattr(worker, "_attachment", found)
    store.heartbeat_notification_worker(USER, worker.owner, AT)
    worker._report_due()
    payload, attachment = transport.edit_private_report.call_args.args[2:]
    (card,) = payload["embeds"]
    assert (card["title"], card["description"], card["footer"]["text"]) == (title, text, SANDBOX)
    assert payload["content"] == "" and payload["attachments"] == []
    assert payload["allowed_mentions"]["parse"] == []
    assert (attachment is not None) is (case == "attached")


def test_an_unknown_source_never_leaves_openalgo(store):
    configured(store)
    store.record_event(USER, "stop", {"revision": 2, "source": "broker said no"}, AT)
    store.project_discord_notifications(USER, AT)
    (sent,) = [
        row["envelope"] for row in store.notifications(USER) if row["envelope"]["kind"] == "stop"
    ]
    assert sent["source"] is None
    assert shown(sent)[1].startswith("The strategy is stopped.")
