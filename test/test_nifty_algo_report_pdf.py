"""What a NIFTY Algo PDF prints: exact figures, words instead of codes, whole tables."""

import re
from datetime import UTC, datetime
from decimal import Decimal
from io import BytesIO

from pypdf import PdfReader

from services.nifty_algo.report_pdf import (
    Column,
    Signed,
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
from services.nifty_algo.reports import trade_table

NOW = datetime(2026, 11, 19, 20, 0, tzinfo=UTC)


def pages(sections, title="NIFTY report"):
    data = render_pdf(title, sections, NOW)
    return [page.extract_text() for page in PdfReader(BytesIO(data)).pages]


def trade(number, net="420.5049"):
    return {
        "closed_at": "2026-11-19T06:00:00+00:00",
        "symbol": f"NIFTY24NOV26{20000 + number}CE",
        "quantity": 75,
        "entry_price": "165.0500",
        "exit_price": "178.8000",
        "fees": "56.9301",
        "net": net,
        "reason": "TARGET_HIT",
    }


def test_missing_is_never_printed_as_zero():
    for written in (money, pnl, count, percent, time_text):
        assert written(None) == "Unavailable"
    assert money("NaN") == "Unavailable"
    assert money("0") == pnl("0.0000") == pnl("-0.001") == "0.00"
    assert count(0) == "0"


def test_amounts_are_grouped_signed_and_rounded_to_the_paisa():
    assert money("1234567.891") == "12,34,567.89"
    assert money("-100000") == "-1,00,000.00"
    assert money("0.125") == "0.13"
    assert pnl("999.999") == "+1,000.00"
    assert isinstance(pnl("1"), Signed) and pnl("-1") == "-1.00"
    assert percent(0.405) == "40.5%"


def test_times_are_ist_and_an_odd_day_does_not_stop_a_report():
    assert time_text("2026-11-19T20:00:00+00:00") == "20 Nov 2026, 01:30"
    assert day_text("2026-11-19") == "19 Nov 2026"
    assert month_text("2026-11") == "Nov 2026"
    assert day_text("unknown") == month_text("unknown") == "unknown"


def test_a_long_table_repeats_its_header_and_numbers_its_pages():
    trades = [trade(number) for number in range(120)]
    found = pages([trade_table("Closed trades", trades)])
    assert len(found) > 2
    for number, text in enumerate(found, 1):
        assert f"Page {number} of {len(found)}" in text
        assert "Exit reason" in text
    whole = "\n".join(found)
    assert [f"NIFTY24NOV26{20000 + n}CE" in whole for n in range(120)] == [True] * 120
    # Added up before rounding: 120 rounded rows would print 50,460.00.
    assert pnl(Decimal("420.5049") * 120) == "+50,460.59"
    assert "+50,460.59" in found[-1] and "NIFTY24NOV2620119CE" in found[-1]


def test_every_layout_prints_its_text_and_escapes_markup():
    text = "\n".join(
        pages(
            [
                stats([["Net P&L (Rs)", pnl("-10")], ["Trades", "1"]]),
                facts("Summary", [["A <b>label</b>", None or "Unavailable"]], "A note & more."),
                bullets("Reasons", ["First reason"]),
                table("Rows", (Column("Name", 0.5), Column("Value", 0.5, True)), []),
                facts("Nothing", [], "None recorded."),
            ]
        )
    )
    for expected in (
        "Net P&L (Rs)",
        "-10.00",
        "A <b>label</b>",
        "A note & more.",
        "First reason",
        "None recorded.",
        "Generated 20 Nov 2026, 01:30.",
    ):
        assert expected in text
    assert not re.search(r"\d{4}-\d{2}-\d{2}T", text)


def test_a_report_with_no_sections_still_renders():
    assert "Page 1 of 1" in pages([])[0]
