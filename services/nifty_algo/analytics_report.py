"""PDF exports of an analytics snapshot. Read-only: every figure comes from the caller."""

from datetime import datetime, timedelta

from .report_labels import code_label
from .report_pdf import (
    UNAVAILABLE,
    Column,
    count,
    day_text,
    facts,
    ist_day_text,
    money,
    percent,
    pnl,
    render_pdf,
    stats,
    table,
)
from .reports import trade_table


def _period(period):
    """The days covered. The stored end is the first instant after the last of them."""
    last = datetime.fromisoformat(period["end"]) - timedelta(microseconds=1)
    first, final = ist_day_text(period["start"]), ist_day_text(last)
    return first if first == final else f"{first} to {final}"


def _factor(value):
    return UNAVAILABLE if value is None else money(value)


def analytics_pdf(snapshot, generated_at):
    metrics = snapshot["metrics"]
    risk = metrics["risk_coverage"]
    details = snapshot["details"]
    items = details["items"]
    first = details["offset"] + 1
    shown = (
        f"Fills {count(first)} to {count(details['offset'] + len(items))} of "
        f"{count(details['total'])}. Open the next page of fills on the Performance page to "
        "export the others."
        if items
        else "No fills on this page."
    )
    daily = [
        [day_text(day), count(values["trades"]), pnl(values["net"])]
        for day, values in sorted(metrics["groups"]["daily"].items())
    ]
    sections = [
        stats(
            [
                ["Net P&L (Rs)", pnl(metrics["total_net"])],
                ["Closed trades", count(metrics["trades"])],
                ["Win rate", percent(metrics["win_rate"])],
                ["Maximum drawdown (Rs)", money(metrics["maximum_drawdown"])],
            ]
        ),
        facts(
            "Results for the period",
            [
                ["Period", _period(snapshot["period"])],
                ["Gross P&L (Rs)", pnl(metrics["total_gross"])],
                ["Charges (Rs)", money(metrics["costs"])],
                ["Net P&L (Rs)", pnl(metrics["total_net"])],
                ["Winning trades", count(metrics["wins"])],
                ["Losing trades", count(metrics["losses"])],
                ["Trades at zero", count(metrics["breakeven"])],
                ["Best trade (Rs)", pnl(metrics["best"])],
                ["Worst trade (Rs)", pnl(metrics["worst"])],
                ["Profit factor", _factor(metrics["profit_factor"])],
                [
                    "Average result as a multiple of planned risk",
                    _factor(metrics["average_realized_r"]),
                ],
                [
                    "Trades with a planned risk recorded",
                    f"{count(risk['available'])} of {count(risk['total'])}",
                ],
                ["Closing fills", count(metrics["fills"])],
                ["Account value at the start (Rs)", money(snapshot["opening_realized_equity"])],
                ["Unrealized P&L of open positions", UNAVAILABLE],
            ],
            "Closed sandbox trades only, not mark-to-market: prices of open positions are not "
            "stored, so drawdown is measured on realized results. A trade closed in parts counts "
            "once here and once per part in the list of fills.",
        ),
        table(
            "Daily results",
            (
                Column("Day (IST)", 0.4),
                Column("Trades", 0.25, True),
                Column("Net P&L (Rs)", 0.35, True),
            ),
            daily,
        )
        if daily
        else facts("Daily results", [], "No trades closed in this period."),
        trade_table("Closed fills", items, shown, total=False)
        if items
        else facts("Closed fills", [], shown),
    ]
    return render_pdf(
        f"NIFTY performance report, {_period(snapshot['period'])}", sections, generated_at
    )


def _quality_rows(entry, exit_):
    def row(label, key, written):
        return [label, written(entry.get(key)), written(exit_.get(key))]

    return [
        [
            "Fills with a verified quote",
            *(
                f"{count(side.get('available'))} of {count(side.get('total'))}"
                for side in (entry, exit_)
            ),
        ],
        row("Average spread (points)", "quantity_weighted_spread", money),
        row("Average slippage (points)", "quantity_weighted_adverse_slippage", money),
    ]


COMPARISON_ROWS = (
    ("Trades", "trades", count),
    ("Closing fills", "fills", count),
    ("Gross P&L (Rs)", "total_gross", pnl),
    ("Charges (Rs)", "costs", money),
    ("Net P&L (Rs)", "total_net", pnl),
    ("Maximum drawdown (Rs)", "maximum_drawdown", money),
)


def comparative_pdf(data, generated_at):
    """Sandbox beside independent shadow. The two are never added together."""
    quality = data["paper"]["quality"]
    filters = data["filters"]
    protection = quality["protection"]
    modes = [data[mode]["metrics"] or {} for mode in ("paper", "independent_shadow")]
    period = _period(data["period"])
    sides = {"CE": "Call (CE)", "PE": "Put (PE)"}
    sections = [
        facts(
            "What is compared",
            [
                ["Period", period],
                ["Option type", sides.get(filters["side"], "All option types")],
                [
                    "Exit reason",
                    code_label(filters["reason"]) if filters["reason"] else "All exit reasons",
                ],
            ],
        ),
        table(
            "Sandbox and shadow results",
            (
                Column("Measure", 0.4),
                Column("Sandbox", 0.3, True),
                Column("Independent shadow", 0.3, True),
            ),
            [
                [label, *(written(metrics.get(key)) for metrics in modes)]
                for label, key, written in COMPARISON_ROWS
            ],
            "Shadow trades are hypothetical. Shadow and research results are never added to the "
            "sandbox account.",
        ),
        facts(
            "Shadow trades left out",
            [
                [
                    "Mirrors of sandbox trades, never added to totals",
                    count(data["mirrors"]["total"]),
                ],
                [
                    "Shadow trades with no usable result",
                    count(data["independent_shadow"]["unavailable_outcomes"]),
                ],
            ],
        ),
        table(
            "Sandbox fill quality",
            (Column("Measure", 0.5), Column("Entry", 0.25, True), Column("Exit", 0.25, True)),
            _quality_rows(quality["entry"], quality["exit"]),
            "Averages are weighted by quantity and use only fills with a verified quote. They "
            "describe sandbox fills, not fills at a broker.",
        ),
        facts(
            "Price tracking while positions were open",
            [
                ["Trades", count(protection["trades"])],
                ["Profit locks reached", count(protection["recorded_profit_locks"])],
                ["Trades with no bids recorded", count(protection["missing_observation_series"])],
                ["Trades with gaps in the bids", count(protection["gapped_series"])],
                [
                    "Trades whose gaps could not be measured",
                    count(protection["unavailable_gap_series"]),
                ],
            ],
            "Bids are recorded at intervals, so prices between them are not known.",
        ),
        table(
            "Suggestions for research",
            (Column("Suggestion", 0.3), Column("Detail", 0.55), Column("Cases", 0.15, True)),
            [
                [
                    code_label(row["code"]),
                    code_label(f"{row['code']}_ADVICE"),
                    count(row["evidence_count"]),
                ]
                for row in quality["suggestions"]
            ],
            "Nothing here changes the strategy. Any change to the settings needs your approval.",
        )
        if quality["suggestions"]
        else facts("Suggestions for research", [], "No suggestion is supported by these trades."),
    ]
    return render_pdf(f"NIFTY sandbox and shadow comparison, {period}", sections, generated_at)
