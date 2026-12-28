"""Render synthetic bank/card statements (text and PDF) from transactions.

Used to produce committed sample statements and to test the statement
importer across real-world layouts without any real financial data:

* ``columns``        Money out | Money in | Balance (running balance each row)
* ``signed``         Amount (``-`` for money out) | Balance
* ``daily_balance``  unsigned Amount | Balance printed once per day only
* ``no_balance``     signed Amount only; opening and closing balances printed

PDFs are written by a minimal standard-library writer (Courier, one text line
per printed line, WinAnsi encoding), so no PDF library is needed to create them.
"""

from __future__ import annotations

import datetime as _dt
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path

from .models import Direction, Transaction

__all__ = ["LAYOUTS", "card_flows", "statement_pages", "write_text_pdf"]

LAYOUTS = ("columns", "signed", "daily_balance", "no_balance")
_DATE_W, _DESC_W, _AMT_W = 12, 36, 12


def _fmt(value: Decimal) -> str:
    return f"{value:,.2f}"


def _flow(transaction: Transaction) -> str:
    return "out" if transaction.direction in {Direction.EXPENSE, Direction.TRANSFER} else "in"


def card_flows(transactions: Sequence[Transaction], payment: Decimal = Decimal("1500.00")):
    """Card-statement rows from sample data: expenses as charges, refunds as
    credits, plus one mid-period card payment."""
    rows = [(t.date, t.description, t.amount, _flow(t))
            for t in transactions if t.direction in {Direction.EXPENSE, Direction.REFUND}]
    if rows:
        dates = sorted(r[0] for r in rows)
        rows.append((dates[len(dates) // 2], "Payment - thank you", payment, "in"))
    return sorted(rows, key=lambda r: r[0])


def statement_pages(
    transactions: Sequence[Transaction] | None = None,
    *,
    rows: Sequence[tuple[_dt.date, str, Decimal, str]] | None = None,
    opening: Decimal = Decimal("2500.00"),
    layout: str = "columns",
    account_type: str = "bank",
    date_format: str = "%d %b %Y",
    currency: str = "USD",
    rows_per_page: int = 30,
    include_totals: bool = True,
    title: str = "Example Bank (synthetic sample - not a real statement)",
) -> list[list[str]]:
    """Statement text as pages of printed lines.

    Pass ``transactions`` (flows derived from direction) or explicit
    ``rows`` of ``(date, description, amount, "out"|"in")``.
    """
    if layout not in LAYOUTS:
        raise ValueError(f"layout must be one of {LAYOUTS}")
    if rows is None:
        rows = [(t.date, t.description, t.amount, _flow(t))
                for t in sorted(transactions or (), key=lambda t: (t.date, t.transaction_id))]
    rows = list(rows)
    card = account_type == "card"
    sign = (lambda flow: 1 if flow == "out" else -1) if card else (lambda flow: -1 if flow == "out" else 1)

    first = min(r[0] for r in rows)
    last = max(r[0] for r in rows)
    header = [
        title,
        "Credit card statement" if card else "Current account statement",
        f"Statement period: {first:%d %b %Y} to {last:%d %b %Y}",
        f"Currency: {currency}",
        "",
        ("Previous balance" if card else "Opening balance").ljust(_DATE_W + _DESC_W) + _fmt(opening).rjust(_AMT_W * 3),
        "",
    ]
    out_label, in_label = ("Charges", "Payments") if card else ("Money out", "Money in")
    if layout == "columns":
        table_header = ("Date".ljust(_DATE_W) + "Description".ljust(_DESC_W) + out_label.rjust(_AMT_W)
                        + in_label.rjust(_AMT_W) + "Balance".rjust(_AMT_W))
    elif layout == "no_balance":
        table_header = "Date".ljust(_DATE_W) + "Description".ljust(_DESC_W) + "Amount".rjust(_AMT_W)
    else:
        table_header = ("Date".ljust(_DATE_W) + "Description".ljust(_DESC_W) + "Amount".rjust(_AMT_W)
                        + "Balance".rjust(_AMT_W))

    balance = opening
    body: list[str] = []
    for index, (date, description, amount, flow) in enumerate(rows):
        balance += sign(flow) * amount
        date_text = date.strftime(date_format)
        prefix = date_text.ljust(_DATE_W) + description[:_DESC_W - 1].ljust(_DESC_W)
        if layout == "columns":
            out_col = _fmt(amount) if flow == "out" else ""
            in_col = _fmt(amount) if flow == "in" else ""
            body.append(prefix + out_col.rjust(_AMT_W) + in_col.rjust(_AMT_W) + _fmt(balance).rjust(_AMT_W))
        elif layout == "signed":
            signed = ("-" if (flow == "in") == card else "") + _fmt(amount)
            body.append(prefix + signed.rjust(_AMT_W) + _fmt(balance).rjust(_AMT_W))
        elif layout == "daily_balance":
            last_of_day = index + 1 == len(rows) or rows[index + 1][0] != date
            body.append(prefix + _fmt(amount).rjust(_AMT_W)
                        + (_fmt(balance).rjust(_AMT_W) if last_of_day else ""))
        else:  # no_balance
            signed = ("-" if (flow == "in") == card else "") + _fmt(amount)
            body.append(prefix + signed.rjust(_AMT_W))

    closing = balance
    total_out = sum((r[2] for r in rows if r[3] == "out"), Decimal("0"))
    total_in = sum((r[2] for r in rows if r[3] == "in"), Decimal("0"))

    pages: list[list[str]] = []
    chunks = [body[i:i + rows_per_page] for i in range(0, len(body), rows_per_page)] or [[]]
    running = opening
    consumed = 0
    for number, chunk in enumerate(chunks, 1):
        page = list(header) if number == 1 else [title, ""]
        if number > 1:
            page.append("Balance brought forward".ljust(_DATE_W + _DESC_W) + _fmt(running).rjust(_AMT_W * 3))
        page.append(table_header)
        page.extend(chunk)
        for date, _, amount, flow in rows[consumed:consumed + len(chunk)]:
            running += sign(flow) * amount
        consumed += len(chunk)
        if number < len(chunks):
            page.append("Balance carried forward".ljust(_DATE_W + _DESC_W) + _fmt(running).rjust(_AMT_W * 3))
        else:
            page.append("")
            if include_totals:
                page.append(f"Total {out_label.lower()}".ljust(_DATE_W + _DESC_W) + _fmt(total_out).rjust(_AMT_W * 3))
                page.append(f"Total {in_label.lower()}".ljust(_DATE_W + _DESC_W) + _fmt(total_in).rjust(_AMT_W * 3))
            page.append(("New balance" if card else "Closing balance").ljust(_DATE_W + _DESC_W)
                        + _fmt(closing).rjust(_AMT_W * 3))
            if card:
                page.append("Minimum payment due".ljust(_DATE_W + _DESC_W) + "25.00".rjust(_AMT_W * 3))
        page.append("")
        page.append(f"Page {number} of {len(chunks)}")
        pages.append(page)
    return pages


def _escape(text: str) -> bytes:
    raw = text.encode("cp1252", errors="replace")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _cells(line: str) -> list[tuple[int, str]]:
    """Split a line into (column, text) cells separated by 2+ spaces."""
    import re

    return [(m.start(), m.group()) for m in re.finditer(r"\S+(?: \S+)*", line)]


def write_text_pdf(pages: Sequence[Sequence[str]], path: str | Path, *,
                   font_size: float = 8.0, leading: float = 11.0,
                   positioned: bool = False, font: str = "Courier") -> Path:
    """Write pages of text lines as a minimal, valid PDF.

    By default each line is one text run (monospaced). With ``positioned``,
    every cell is placed separately at its column's x position, the way real
    statements are laid out, so extraction has to rebuild the columns;
    combine with ``font="Helvetica"`` for proportional glyph widths.
    """
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog = add(b"")  # placeholder, filled once page ids are known
    pages_id = add(b"")
    font_id = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /%s /Encoding /WinAnsiEncoding >>"
                  % font.encode())
    char_width = 0.6 * font_size  # Courier advance width; columns keep this pitch
    page_ids = []
    for lines in pages:
        if positioned:
            parts = [b"BT /F1 %g Tf\n" % font_size]
            for row, line in enumerate(lines):
                y = 806 - row * leading
                for column, text in _cells(line):
                    parts.append(b"1 0 0 1 %.2f %.2f Tm (%s) Tj\n"
                                 % (36 + column * char_width, y, _escape(text)))
            content = b"".join(parts) + b"ET"
        else:
            content = b"BT /F1 %g Tf %g TL 36 806 Td\n" % (font_size, leading)
            content += b"".join(b"(" + _escape(line) + b") Tj T*\n" for line in lines) + b"ET"
        stream = add(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
        page_ids.append(add(
            b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 595 842] "
            b"/Resources << /Font << /F1 %d 0 R >> >> /Contents %d 0 R >>" % (pages_id, font_id, stream)
        ))
    objects[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id
    kids = b" ".join(b"%d 0 R" % pid for pid in page_ids)
    objects[pages_id - 1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, len(page_ids))

    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(output))
        output += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(output)
    output += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    output += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    output += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1, catalog, xref)
    target = Path(path)
    target.write_bytes(bytes(output))
    return target
