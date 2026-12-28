"""Statements whose invisible text disagrees with the printed page (made-up data)."""

from __future__ import annotations

import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

from pypdf import PdfReader

from personal_finance_agent.statements import ReconciliationStatus, StatementError, import_lines, import_statement
from personal_finance_agent.statements import importer, printed
from personal_finance_agent.statements.parse import Line, trailing_amounts

# (x, y, text) as printed: a side panel, a summary box, and the transactions.
PANEL = [(40, 700, "Total Amount due"), (44, 685, "4,310.50"), (40, 660, "Minimum Amount due"), (44, 645, "220.00")]
BOX = [(210, 700, "Previous Balance"), (310, 700, "Purchases / Charges"), (410, 700, "Cash Advances"),
       (500, 700, "Payments / Credits"), (214, 685, "2,000.00"), (314, 685, "4,560.50"), (414, 685, "0.00"),
       (504, 685, "2,250.00"), (210, 660, "Credit Limit"), (214, 645, "1,00,000.00"),
       (210, 610, "Date"), (260, 610, "SerNo."), (320, 610, "Transaction Details"), (440, 610, "Reward Points"),
       (520, 610, "Amount")]
ROWS = [("17/10/2026", "10000000001", "GREEN GROCER PUNE IN", "12", "1,240.50", "1,873.20"),
        ("19/10/2026", "10000000002", "UPI-600000000001-CORNER CAFE IN", "3", "320.00", "95.10"),
        ("25/10/2026", "10000000003", "UPI Payment received", "0", "2,000.00 CR", "3,100.00 CR"),
        ("02/11/2026", "10000000004", "BOOK SHOP MUMBAI IN", "30", "3,000.00", "410.75"),
        ("05/11/2026", "10000000005", "GREEN GROCER PUNE IN refund", "-2", "250.00 CR", "12.00 CR")]


def _printed_cells() -> list[tuple[float, float, str]]:
    cells = PANEL + BOX
    for index, (date, serial, details, points, amount, _decoy) in enumerate(ROWS):
        y = 590 - 16 * index
        cells = cells + [(210, y, date), (260, y, serial), (320, y, details), (460, y, points), (520, y, amount)]
    return cells


def _pdf(path: Path, *, hidden: bool, visible: bool = True) -> Path:
    """A one-page PDF; ``hidden`` adds invisible rows carrying the decoy amounts."""
    def show(cells, mode):
        return b"BT /F1 7 Tf %d Tr\n" % mode + b"".join(
            b"1 0 0 1 %.1f %.1f Tm (%s) Tj\n" % (x, y, text.encode()) for x, y, text in cells) + b"ET\n"

    content = b""
    if hidden:
        content += show([(210, 590 - 16 * i, f"{r[0]} {r[1]} {r[2]} {r[3]} {r[5]}") for i, r in enumerate(ROWS)], 3)
    if visible:
        content += show(_printed_cells(), 0)
    bodies = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
              b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
              b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
              b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
              b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream"]
    data, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, body in enumerate(bodies, 1):
        offsets.append(len(data))
        data += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(data)
    data += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    data += b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % xref
    path.write_bytes(bytes(data))
    return path


def _recognised(changes: dict[str, str] | None = None) -> list[dict[str, object]]:
    return [{"x": x, "x2": x + 3.6 * len(text), "y": y, "text": (changes or {}).get(text, text)}
            for x, y, text in _printed_cells()]


def _lines(changes: dict[str, str] | None = None) -> list[Line]:
    return [Line(1, n, text) for n, text in enumerate(printed.layout_lines(_recognised(changes)), 1)]


class TestHiddenCopy(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def _check(self, result) -> None:
        r = result.reconciliation
        self.assertEqual(r.status, ReconciliationStatus.RECONCILED,
                         [c.detail for c in r.checks if not c.passed] + r.issues)
        self.assertEqual((r.account_type, len(r.rows), r.total_out, r.total_in),
                         ("card", 5, Decimal("4560.50"), Decimal("2250.00")))

    def test_detection(self) -> None:
        for hidden, visible, expected in ((True, True, True), (False, True, False), (True, False, False)):
            with self.subTest(hidden=hidden, visible=visible):
                page = PdfReader(str(_pdf(self.folder / "s.pdf", hidden=hidden, visible=visible))).pages[0]
                self.assertEqual(printed.has_hidden_copy(page), expected)

    def test_refused_when_the_printed_page_cannot_be_read(self) -> None:
        path = _pdf(self.folder / "s.pdf", hidden=True)
        with mock.patch.object(printed, "available", return_value=False):
            with self.assertRaisesRegex(StatementError, "cannot be trusted"):
                import_statement(path, currency="INR")

    def test_printed_page_replaces_the_text(self) -> None:
        path = _pdf(self.folder / "s.pdf", hidden=True)
        pages = {1: printed.layout_lines(_recognised())}
        with mock.patch.object(importer, "read_printed_pages", return_value=pages):
            self._check(import_statement(path, currency="INR"))

    @unittest.skipUnless(printed.available(), "needs macOS with the Command Line Tools")
    def test_reads_the_page_with_the_macs_text_recognition(self) -> None:
        self._check(import_statement(_pdf(self.folder / "s.pdf", hidden=True), currency="INR"))

    def test_layout_names_and_directions(self) -> None:
        result = import_lines(_lines(), currency="INR")
        self._check(result)
        self.assertEqual([r["merchant"] for r in result.rows][:2], ["GREEN GROCER PUNE IN", "CORNER CAFE"])
        self.assertEqual([r["direction"] for r in result.rows],
                         ["expense", "expense", "transfer", "expense", "refund"])

    def test_currency_sign_recognised_as_another_character(self) -> None:
        self._check(import_lines(_lines({"2,000.00": "\u20b42,000.00", "4,310.50": "x4,310.50"}), currency="INR"))

    def test_misread_digits_are_refused(self) -> None:
        for text, wrong in (("1,240.50", "1,240.60"), ("320.00", "820.00"), ("3,000.00", "3,000.00 CR"),
                            ("2,000.00", "72,000.00"), ("4,310.50", "4,810.50"), ("2,250.00", "2,260.00")):
            with self.subTest(text):
                self.assertEqual(import_lines(_lines({text: wrong}), currency="INR").reconciliation.status,
                                 ReconciliationStatus.FAILED)

    def test_worked_example_on_a_later_page_is_ignored(self) -> None:
        extra = [Line(2, 1, "3    Closing Balance    9,999.00"), Line(2, 2, "Total Amount Due"), Line(2, 3, "5,000.00")]
        self._check(import_lines(_lines() + extra, currency="INR"))


class TestInstalments(unittest.TestCase):
    """A purchase converted to instalments counts as what is billed."""

    HEAD = ["Credit card statement  Currency: INR",
            "Previous Balance    Purchases / Charges    Cash Advances    Payments / Credits",
            "{opening}           {out}                  0.00             {credits}",
            "Total Amount due", "{closing}",
            "Date        SerNo.       Transaction Details             Reward Points   Amount",
            "4000XXXXXXXX0001"]
    PURCHASE = "17/10/2026  10000000001  PHONEWORLD* MOBILE PUNE          300   60,000.00"
    CREDIT = "18/10/2026  10000000002  PHONEWORLD* MOBILE PUNE          -300  60,000.00 CR"
    PRINCIPAL = "18/10/2026  10000000003  Principal Amount Amortization - <1/12>PHONEWORLD* MOBILE   0   4,700.00"
    INTEREST = "18/10/2026  10000000004  Interest Amount Amortization - <1/12>PHONEWORLD* MOBILE    0   800.00"
    GROCER = "20/10/2026  10000000005  GREEN GROCER PUNE                2     1,000.00"

    def _import(self, *rows: str):
        amounts = [trailing_amounts(row)[0][0] for row in rows if row[:2].isdigit() and "/" in row[:3]]
        credits = sum((m.value for m in amounts if m.marker), Decimal("0"))
        out = sum((m.value for m in amounts if not m.marker), Decimal("0"))
        values = {"opening": "70,000.00", "out": f"{out:,.2f}", "credits": f"{credits:,.2f}",
                  "closing": f"{Decimal('70000') + out - credits:,.2f}"}
        text = [line.format(**values) for line in self.HEAD] + list(rows)
        result = import_lines([Line(1, n, line) for n, line in enumerate(text, 1)])
        r = result.reconciliation
        self.assertEqual(r.status, ReconciliationStatus.RECONCILED, [c.detail for c in r.checks if not c.passed])
        return result

    def _spent(self, result) -> Decimal:
        return sum((Decimal(r["amount"]) for r in result.rows if r["direction"] == "expense"), Decimal("0"))

    def _noted(self, result) -> int:
        return sum(note.startswith("converted to instalments") for note in result.reconciliation.notes)

    def test_purchase_and_its_credit_are_left_out(self) -> None:
        result = self._import(self.PURCHASE, self.CREDIT, self.PRINCIPAL, self.INTEREST, self.GROCER)
        self.assertEqual(self._spent(result), Decimal("6500.00"))
        self.assertEqual([r["direction"] for r in result.rows][:2], ["transfer", "transfer"])
        self.assertEqual(self._noted(result), 1)
        self.assertEqual(len(result.rows), 5)

    def test_anything_less_than_an_exact_match_is_unchanged(self) -> None:
        cases = {
            "no instalment": (self.PURCHASE, self.CREDIT, self.GROCER),
            "partial credit": (self.PURCHASE, self.CREDIT.replace("60,000", "59,000"), self.PRINCIPAL),
            "other shop": (self.PURCHASE, self.CREDIT.replace("PHONEWORLD*", "TABLETLAND*"), self.PRINCIPAL),
            "instalment of another shop": (self.PURCHASE, self.CREDIT,
                                           self.PRINCIPAL.replace("PHONEWORLD*", "TABLETLAND*")),
            "credit before purchase": (self.CREDIT.replace("18/10", "16/10"), self.PURCHASE, self.PRINCIPAL),
        }
        for name, rows in cases.items():
            with self.subTest(name):
                result = self._import(*rows)
                self.assertEqual(self._noted(result), 0)
                self.assertGreaterEqual(self._spent(result), Decimal("60000.00"))
                self.assertIn("refund", [r["direction"] for r in result.rows])

    def test_one_credit_cancels_one_purchase(self) -> None:
        second = self.PURCHASE.replace("10000000001", "10000000009")
        result = self._import(self.PURCHASE, second, self.CREDIT, self.PRINCIPAL)
        self.assertEqual(self._spent(result), Decimal("64700.00"))
        self.assertEqual(self._noted(result), 1)

    def test_card_number_heading_is_not_part_of_a_name(self) -> None:
        result = self._import(self.GROCER, "4000XXXXXXXX0002", self.INTEREST)
        self.assertEqual(result.rows[0]["merchant"], "GREEN GROCER PUNE")


if __name__ == "__main__":
    unittest.main()
