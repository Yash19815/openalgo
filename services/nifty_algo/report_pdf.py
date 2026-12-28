"""How a NIFTY Algo report looks on paper. No I/O: values in, PDF bytes out.

A report is a title and a list of sections. The content modules decide what is
said; everything about type, tables, page breaks and page numbers is here, so
the daily, monthly, analytics and comparison reports read as one set.
"""

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from io import BytesIO
from typing import NamedTuple
from xml.sax.saxutils import escape

from .calendar import IST

UNAVAILABLE = "Unavailable"
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


class Signed(str):
    """A profit or loss, already written with its sign, printed in its colour."""

    __slots__ = ()


class Column(NamedTuple):
    header: str
    #: Share of the table's width.
    width: float
    numeric: bool = False


class Section(NamedTuple):
    """One heading and what is under it.

    ``rows`` are label and value pairs, or table rows when ``columns`` is given.
    ``stats`` prints the pairs as the headline figures of the report, and
    ``bullets`` prints the first item of each row as a list.
    """

    heading: str
    rows: list
    note: str | None = None
    columns: tuple = ()
    layout: str = "facts"
    #: The last row of the table is its total.
    total: bool = False


def facts(heading, rows, note=None):
    return Section(heading, rows, note)


def stats(rows):
    return Section("", rows, layout="stats")


def bullets(heading, lines, note=None):
    return Section(heading, [[line] for line in lines], note, layout="bullets")


def table(heading, columns, rows, note=None, total=False):
    return Section(heading, rows, note, tuple(columns), "table", total)


# Values -----------------------------------------------------------------------


def _grouped(value, places):
    """Indian digit grouping: 1234567.891 as 12,34,567.89."""
    rounded = value.quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP)
    whole, _, fraction = f"{abs(rounded):f}".partition(".")
    head, tail = whole[:-3], whole[-3:]
    while head:
        head, tail = head[:-2], f"{head[-2:]},{tail}"
    text = f"{tail}.{fraction}" if fraction else tail
    return f"-{text}" if rounded < 0 else text


def _decimal(value):
    if value is None or value == "":
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def money(value, missing=UNAVAILABLE):
    number = _decimal(value)
    return missing if number is None else _grouped(number, 2)


def pnl(value, missing=UNAVAILABLE):
    """Always signed, so a loss reads as one in black and white too."""
    number = _decimal(value)
    if number is None:
        return missing
    text = _grouped(number, 2)
    return Signed(f"+{text}" if number > 0 and text != "0.00" else text)


def count(value, missing=UNAVAILABLE):
    number = _decimal(value)
    return missing if number is None else _grouped(number, 0)


def percent(fraction, missing=UNAVAILABLE):
    number = _decimal(fraction)
    return missing if number is None else f"{_grouped(number * 100, 1)}%"


def day_text(value):
    """A stored day in words. An odd value prints as it is, never stopping a report."""
    try:
        day = value if isinstance(value, date) else date.fromisoformat(value)
    except (TypeError, ValueError):
        return str(value)
    return f"{day.day:02d} {MONTHS[day.month - 1]} {day.year}"


def month_text(key):
    try:
        day = date.fromisoformat(f"{key}-01")
    except ValueError:
        return str(key)
    return f"{MONTHS[day.month - 1]} {day.year}"


def _ist(value):
    at = datetime.fromisoformat(value) if isinstance(value, str) else value
    return at.astimezone(IST)


def time_text(value, missing=UNAVAILABLE):
    """An instant in IST. The label or column header names the zone."""
    if not value:
        return missing
    at = _ist(value)
    return f"{day_text(at.date())}, {at:%H:%M}"


def ist_day_text(value):
    return day_text(_ist(value).date())


# Layout -----------------------------------------------------------------------

INK = "#18181b"
MUTED = "#52525b"
RULE = "#d4d4d8"
SHADE = "#f4f4f5"
GAIN = "#15803d"
LOSS = "#b91c1c"
#: What reportlab leaves empty on each side of a page's text, in points.
FRAME_PADDING = 6
#: A table this short is never split over two pages.
KEEP_TOGETHER_ROWS = 12
CAPTION = (
    "Sandbox results. No orders were placed or sent to a broker. Amounts are in rupees, "
    "rounded to the paisa; totals are worked out before rounding. Times are IST."
)


def _numbered_canvas(title):
    """A canvas that knows the page count, for "Page 2 of 5" on every page."""
    from reportlab.lib.colors import HexColor
    from reportlab.lib.units import mm
    from reportlab.pdfgen.canvas import Canvas

    class NumberedCanvas(Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._pages = []

        def showPage(self):  # noqa: N802 - reportlab's name
            self._pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            for page in self._pages:
                self.__dict__.update(page)
                self._furniture(len(self._pages))
                super().showPage()
            super().save()

        def _furniture(self, pages):
            width, height = self._pagesize
            left, right = 15 * mm + FRAME_PADDING, width - 15 * mm - FRAME_PADDING
            self.saveState()
            self.setStrokeColor(HexColor(RULE))
            self.setLineWidth(0.5)
            self.setFillColor(HexColor(MUTED))
            self.setFont("Helvetica", 8)
            if self._pageNumber > 1:
                self.drawString(left, height - 11 * mm, title)
                self.line(left, height - 13 * mm, right, height - 13 * mm)
            self.line(left, 13 * mm, right, 13 * mm)
            self.drawString(left, 9 * mm, "OpenAlgo NIFTY Algo, sandbox account")
            self.drawRightString(right, 9 * mm, f"Page {self._pageNumber} of {pages}")
            self.restoreState()

    return NumberedCanvas


class _Styles:
    def __init__(self):
        from reportlab.lib.colors import HexColor
        from reportlab.lib.enums import TA_RIGHT
        from reportlab.lib.styles import ParagraphStyle

        def style(name, size, leading, color=INK, bold=False, **extra):
            return ParagraphStyle(
                f"Nifty{name}",
                fontName="Helvetica-Bold" if bold else "Helvetica",
                fontSize=size,
                leading=leading,
                textColor=HexColor(color),
                **extra,
            )

        self.title = style("Title", 17, 21, bold=True)
        self.caption = style("Caption", 8.5, 12, MUTED, spaceBefore=3, spaceAfter=12)
        self.heading = style("Heading", 11, 14, bold=True, spaceBefore=12, spaceAfter=4)
        self.note = style("Note", 8.5, 11.5, MUTED, spaceAfter=5)
        self.label = style("Label", 9, 12, MUTED)
        self.value = style("Value", 9, 12, alignment=TA_RIGHT)
        self.bullet = style("Bullet", 9, 13, leftIndent=10, bulletIndent=1)
        self.head = style("Head", 8, 10, MUTED, bold=True)
        self.head_right = style("HeadRight", 8, 10, MUTED, bold=True, alignment=TA_RIGHT)
        self.cell = style("Cell", 8, 10.5)
        self.cell_right = style("CellRight", 8, 10.5, alignment=TA_RIGHT)
        self.total = style("Total", 8, 10.5, bold=True)
        self.total_right = style("TotalRight", 8, 10.5, bold=True, alignment=TA_RIGHT)
        self.stat_label = style("StatLabel", 8, 10, MUTED)
        self.stat_value = style("StatValue", 14, 18, bold=True)


def _text(value):
    text = escape(str(value))
    if isinstance(value, Signed) and text[:1] in "+-":
        return f'<font color="{GAIN if text[0] == "+" else LOSS}">{text}</font>'
    if value == UNAVAILABLE:
        return f'<font color="{MUTED}">{text}</font>'
    return text


def _stat_tiles(rows, width, styles):
    from reportlab.lib.colors import HexColor
    from reportlab.platypus import Paragraph, Table, TableStyle

    cells = [
        [Paragraph(escape(label), styles.stat_label), Paragraph(_text(value), styles.stat_value)]
        for label, value in rows
    ]
    return Table(
        [cells],
        colWidths=[width / len(cells)] * len(cells),
        style=TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.5, HexColor(RULE)),
                ("LINEBEFORE", (1, 0), (-1, -1), 0.5, HexColor(RULE)),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ("LEFTPADDING", (0, 0), (-1, -1), 9),
            ]
        ),
    )


def _facts_table(rows, width, styles):
    from reportlab.lib.colors import HexColor
    from reportlab.platypus import Paragraph, Table, TableStyle

    return Table(
        [
            [Paragraph(escape(str(label)), styles.label), Paragraph(_text(value), styles.value)]
            for label, value in rows
        ],
        colWidths=[width * 0.45, width * 0.55],
        style=TableStyle(
            [
                ("LINEBELOW", (0, 0), (-1, -1), 0.4, HexColor(RULE)),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (0, -1), 0),
                ("RIGHTPADDING", (-1, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        ),
    )


def _data_table(section, width, styles):
    from reportlab.lib.colors import HexColor
    from reportlab.platypus import Paragraph, Table, TableStyle

    columns = section.columns
    last = len(section.rows) - 1

    def style_for(index, column):
        if section.total and index == last:
            return styles.total_right if column.numeric else styles.total
        return styles.cell_right if column.numeric else styles.cell

    body = [
        [
            Paragraph(_text(value), style_for(index, column))
            for column, value in zip(columns, row, strict=True)
        ]
        for index, row in enumerate(section.rows)
    ]
    head = [
        Paragraph(escape(column.header), styles.head_right if column.numeric else styles.head)
        for column in columns
    ]
    shares = sum(column.width for column in columns)
    rules = [
        ("BACKGROUND", (0, 0), (-1, 0), HexColor(SHADE)),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, HexColor(RULE)),
        ("VALIGN", (0, 0), (-1, 0), "BOTTOM"),
        ("VALIGN", (0, 1), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    rules += [
        # Room between a right-aligned number and the words after it.
        ("LEFTPADDING", (index, 0), (index, -1), 14)
        for index in range(1, len(columns))
        if columns[index - 1].numeric and not columns[index].numeric
    ]
    if section.total:
        rules += [
            ("LINEABOVE", (0, -1), (-1, -1), 0.8, HexColor(INK)),
            # A total never starts a page on its own.
            ("NOSPLIT", (0, -2), (-1, -1)),
        ]
    return Table(
        [head, *body],
        colWidths=[width * column.width / shares for column in columns],
        repeatRows=1,
        style=TableStyle(rules),
    )


def _flowables(section, width, styles):
    from reportlab.lib.units import mm
    from reportlab.platypus import CondPageBreak, KeepTogether, Paragraph, Spacer

    if section.layout == "stats":
        return [_stat_tiles(section.rows, width, styles), Spacer(1, 2 * mm)]
    # The note sits above its table, so it cannot be left alone on the next page.
    opening = [Paragraph(escape(section.heading), styles.heading)]
    if section.note:
        opening.append(Paragraph(escape(section.note), styles.note))
    if section.layout == "bullets":
        body = [Paragraph(escape(row[0]), styles.bullet, bulletText="•") for row in section.rows]
    elif not section.rows:
        body = []
    elif section.layout == "table":
        body = [_data_table(section, width, styles)]
    else:
        body = [_facts_table(section.rows, width, styles)]
    if len(section.rows) <= KEEP_TOGETHER_ROWS:
        return [KeepTogether(opening + body)]
    return [CondPageBreak(60 * mm), *opening, *body]


def render_pdf(title, sections, generated_at):
    """Deterministic PDF bytes: no wall clock, invariant document id and dates."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate

    styles = _Styles()
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        invariant=1,
        title=title,
        author="OpenAlgo",
        creator="OpenAlgo",
        subject="NIFTY Algo sandbox report",
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=17 * mm,
        bottomMargin=18 * mm,
    )
    width = document.width - 2 * FRAME_PADDING
    story = [
        Paragraph(escape(title), styles.title),
        Paragraph(escape(f"{CAPTION} Generated {time_text(generated_at)}."), styles.caption),
    ]
    for section in sections:
        story.extend(_flowables(Section(*section), width, styles))
    document.build(story, canvasmaker=_numbered_canvas(title))
    return buffer.getvalue()
