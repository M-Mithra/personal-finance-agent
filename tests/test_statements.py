"""Statement import: parsing, date resolution, reconciliation, PDF, and CLI."""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import re
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from personal_finance_agent.cli import load_transactions, main
from personal_finance_agent.models import Direction
from personal_finance_agent.observability import reset_logging
from personal_finance_agent.statements import (
    Line,
    ReconciliationStatus,
    StatementError,
    import_lines,
    import_statement,
)
from personal_finance_agent.statements.importer import merchant_from_description, read_statement_lines
from personal_finance_agent.statements.parse import leading_date, parse_lines, trailing_amounts
from personal_finance_agent.statements.reconcile import resolve_dates
from personal_finance_agent.synthetic_statement import (
    LAYOUTS,
    card_flows,
    statement_pages,
    write_text_pdf,
)

REPO = Path(__file__).resolve().parents[1]
SAMPLE = load_transactions(None).transactions
EXPECTED = sorted((t.date.isoformat(), f"{t.amount:.2f}", t.direction.value) for t in SAMPLE)


def lines_of(pages) -> list[Line]:
    return [Line(p, n, text) for p, page in enumerate(pages, 1) for n, text in enumerate(page, 1)]


def rows_of(result) -> list[tuple[str, str, str]]:
    return sorted((r["date"], r["amount"], r["direction"]) for r in result.rows)


def failures(result) -> list[str]:
    return [c.detail for c in result.reconciliation.checks if not c.passed]


class TestAmountsAndDates(unittest.TestCase):
    def test_trailing_amount_formats(self) -> None:
        cases = {
            "Coffee 1,234.56": (Decimal("1234.56"), None),
            "Coffee -12.00": (Decimal("12.00"), "minus"),
            "Coffee 12.00-": (Decimal("12.00"), "minus"),
            "Coffee (12.00)": (Decimal("12.00"), "minus"),
            "Coffee 12.00 CR": (Decimal("12.00"), "cr"),
            "Coffee 12.00DR": (Decimal("12.00"), "dr"),
            "Coffee $12.00": (Decimal("12.00"), None),
        }
        for text, (value, marker) in cases.items():
            amounts, _ = trailing_amounts(text)
            self.assertEqual([(m.value, m.marker) for m in amounts], [(value, marker)], text)

    def test_trailing_amounts_stop_at_text_and_need_cents(self) -> None:
        amounts, start = trailing_amounts("Invoice 2025 ref 12 45.00 1,005.00")
        self.assertEqual([m.value for m in amounts], [Decimal("45.00"), Decimal("1005.00")])
        self.assertEqual(start, len("Invoice 2025 ref 12 "))
        self.assertEqual(trailing_amounts("Order 12345")[0], [])
        self.assertEqual(trailing_amounts("Bad (12.00")[0], [])

    def test_leading_date_formats(self) -> None:
        cases = {
            "2025-08-03 x": ("iso", 3, 8, 2025),
            "03/08/2025 x": ("numeric", 3, 8, 2025),
            "03.08.25 x": ("numeric", 3, 8, 2025),
            "3 Aug 2025 x": ("text_dmy", 3, 8, 2025),
            "Aug 3, 2025 x": ("text_mdy", 3, 8, 2025),
            "03 August x": ("text_dm", 3, 8, None),
            "Aug 03 x": ("text_md", 3, 8, None),
        }
        for text, expected in cases.items():
            token, _ = leading_date(text)
            self.assertEqual((token.kind, token.a, token.b, token.year), expected, text)
        self.assertIsNone(leading_date("Opening balance 100.00"))
        self.assertIsNone(leading_date("03 Foo 2025 x"))

    def _rows(self, *date_texts):
        return parse_lines([Line(1, i, f"{d}  Item  1.00  {i}.00") for i, d in enumerate(date_texts, 1)]).rows

    def test_day_month_order_from_impossible_dates(self) -> None:
        dates, order = resolve_dates(self._rows("03/04/2025", "25/04/2025"))
        self.assertEqual(order, "dmy")
        self.assertEqual(dates[0], dt.date(2025, 4, 3))
        _, order = resolve_dates(self._rows("04/03/2025", "04/25/2025"))
        self.assertEqual(order, "mdy")

    def test_day_month_order_from_chronology(self) -> None:
        _, order = resolve_dates(self._rows("08/01/2025", "08/12/2025", "09/01/2025"))
        self.assertEqual(order, "mdy")  # as day-first these would jump Jan -> Dec -> Jan

    def test_truly_ambiguous_order_must_be_specified(self) -> None:
        rows = self._rows("01/02/2025", "01/03/2025")
        with self.assertRaises(StatementError) as ctx:
            resolve_dates(rows)
        self.assertIn("date-order", str(ctx.exception))
        dates, _ = resolve_dates(rows, date_order="dmy")
        self.assertEqual(dates, [dt.date(2025, 2, 1), dt.date(2025, 3, 1)])

    def test_missing_year_uses_hint_and_rolls_over(self) -> None:
        dates, _ = resolve_dates(self._rows("28 Dec", "02 Jan"), year_hint=2025)
        self.assertEqual(dates, [dt.date(2025, 12, 28), dt.date(2026, 1, 2)])
        with self.assertRaises(StatementError):
            resolve_dates(self._rows("28 Dec"))


class TestParsing(unittest.TestCase):
    def test_classifies_balances_totals_headers_and_continuations(self) -> None:
        text = [
            "Acme Bank   Statement period 1 Aug 2025 - 31 Aug 2025   Currency: EUR",
            "Opening balance                          100.00",
            "Date        Description            Money out   Money in    Balance",
            "01 Aug 2025 Coffee shop                 4.50                  95.50",
            "            Card ending 1234",
            "02 Aug 2025 Salary                                 50.00     145.50",
            "Page 1 of 1",
            "Total money out                            4.50",
            "Total money in                            50.00",
            "Closing balance                          145.50",
        ]
        statement = parse_lines([Line(1, i, t) for i, t in enumerate(text, 1)])
        self.assertEqual(statement.currency, "EUR")
        self.assertEqual(statement.year_hint, 2025)
        self.assertEqual([b.kind for b in statement.balances], ["opening", "closing"])
        self.assertEqual([t.kind for t in statement.totals], ["out", "in"])
        self.assertEqual(len(statement.rows), 2)
        self.assertEqual(statement.rows[0].description, "Coffee shop Card ending 1234")
        self.assertTrue(statement.has_balance_column)
        self.assertEqual(statement.rows[0].balance.value, Decimal("95.50"))

    def test_brought_forward_after_opening_is_a_checkpoint(self) -> None:
        text = ["Opening balance 10.00", "01 Aug 2025 A 1.00 9.00",
                "Balance carried forward 9.00", "Balance brought forward 9.00"]
        statement = parse_lines([Line(1, i, t) for i, t in enumerate(text, 1)])
        self.assertEqual([b.kind for b in statement.balances], ["opening", "checkpoint", "checkpoint"])

    def test_card_statement_detected(self) -> None:
        statement = parse_lines([Line(1, 1, "Credit card statement"), Line(1, 2, "01 Aug 2025 A 1.00")])
        self.assertEqual(statement.account_type, "card")


class TestReconciliation(unittest.TestCase):
    def test_every_layout_round_trips_exactly(self) -> None:
        for layout in LAYOUTS:
            for date_format in ("%d %b %Y", "%m/%d/%Y", "%Y-%m-%d"):
                with self.subTest(layout=layout, date_format=date_format):
                    result = import_lines(lines_of(statement_pages(SAMPLE, layout=layout,
                                                                   date_format=date_format)))
                    self.assertEqual(result.reconciliation.status, ReconciliationStatus.RECONCILED,
                                     failures(result))
                    self.assertEqual(rows_of(result), EXPECTED)

    def test_card_statement_round_trips(self) -> None:
        for layout in ("columns", "signed", "no_balance"):
            with self.subTest(layout=layout):
                flows = card_flows(SAMPLE)
                result = import_lines(lines_of(statement_pages(
                    rows=flows, opening=Decimal("350.00"), account_type="card", layout=layout)))
                self.assertTrue(result.reconciliation.ok, failures(result))
                self.assertEqual(result.reconciliation.account_type, "card")
                directions = {r["description"]: r["direction"] for r in result.rows}
                self.assertEqual(directions["Payment - thank you"], "transfer")
                self.assertEqual(directions["Refund for returned item"], "refund")
                self.assertEqual(directions["Monthly apartment rent"], "expense")

    def test_missing_row_is_located(self) -> None:
        for layout in ("columns", "signed", "no_balance"):
            with self.subTest(layout=layout):
                pages = [list(p) for p in statement_pages(SAMPLE, layout=layout)]
                del pages[0][12]  # 03 Aug water bill, 41.20
                result = import_lines(lines_of(pages))
                self.assertEqual(result.reconciliation.status, ReconciliationStatus.FAILED)
                first = failures(result)[0]
                self.assertIn("off by 41.20", first)
                self.assertIn("41.20 is probably missing", first)
                self.assertIn("page 1 line", first)

    def test_flipped_direction_is_named(self) -> None:
        pages = [list(p) for p in statement_pages(SAMPLE, layout="signed")]
        # Make the "-15.99" money-out row look like money in, keep the balance.
        pages[0][14] = pages[0][14].replace("-15.99", " 15.99 CR") if "-15.99" in pages[0][14] else pages[0][14]
        result = import_lines(lines_of(pages))
        self.assertFalse(result.reconciliation.ok)
        self.assertTrue(any("probably flipped" in f for f in failures(result)), failures(result))

    def test_duplicated_row_is_named(self) -> None:
        pages = [list(p) for p in statement_pages(SAMPLE, layout="no_balance")]
        pages[0].insert(13, pages[0][12])
        result = import_lines(lines_of(pages))
        self.assertFalse(result.reconciliation.ok)
        self.assertTrue(any("may be duplicated" in f for f in failures(result)), failures(result))

    def test_lost_minus_sign_is_recovered_with_a_note(self) -> None:
        pages = [list(p) for p in statement_pages(SAMPLE, layout="signed")]
        pages[0][14] = pages[0][14].replace("-15.99", " 15.99")
        result = import_lines(lines_of(pages))
        self.assertTrue(result.reconciliation.ok, failures(result))
        self.assertEqual(rows_of(result), EXPECTED)
        self.assertTrue(any("against the statement's sign convention" in n
                            for n in result.reconciliation.notes))

    def test_ambiguous_directions_are_not_guessed(self) -> None:
        rows = [(dt.date(2025, 8, 1), "Shop A", Decimal("10.00"), "out"),
                (dt.date(2025, 8, 1), "Shop B", Decimal("10.00"), "in")]
        result = import_lines(lines_of(statement_pages(rows=rows, layout="daily_balance",
                                                       include_totals=False)))
        self.assertEqual(result.reconciliation.status, ReconciliationStatus.FAILED)
        self.assertEqual(result.rows, [])
        self.assertTrue(any("combinations" in f for f in failures(result)))

    def test_partial_without_opening_and_closing(self) -> None:
        pages = statement_pages(SAMPLE, layout="columns", include_totals=False)
        stripped = [[l for l in page if "Opening balance" not in l and "Closing balance" not in l]
                    for page in pages]
        result = import_lines(lines_of(stripped))
        self.assertEqual(result.reconciliation.status, ReconciliationStatus.PARTIAL)

    def test_unverified_when_nothing_to_check(self) -> None:
        pages = statement_pages(SAMPLE, layout="no_balance", include_totals=False, rows_per_page=100)
        stripped = [[l for l in page if "balance" not in l.lower()] for page in pages]
        result = import_lines(lines_of(stripped))
        self.assertEqual(result.reconciliation.status, ReconciliationStatus.UNVERIFIED)

    def test_currency_required(self) -> None:
        pages = [[l for l in page if "Currency" not in l] for page in statement_pages(SAMPLE)]
        with self.assertRaises(StatementError):
            import_lines(lines_of(pages))
        self.assertEqual(import_lines(lines_of(pages), currency="usd").currency, "USD")

    def test_ids_are_unique_and_point_at_the_page_and_line(self) -> None:
        result = import_lines(lines_of(statement_pages(SAMPLE, rows_per_page=25)),
                              source_name="aug sep.pdf")
        ids = [r["transaction_id"] for r in result.rows]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(i.startswith("aug-sep-p") for i in ids))

    def test_merchant_cleanup(self) -> None:
        self.assertEqual(merchant_from_description("POS COFFEE BAR REF 998877"), "COFFEE BAR")
        self.assertEqual(merchant_from_description("CARD PURCHASE Fresh Mart *1234"), "Fresh Mart")
        self.assertEqual(merchant_from_description("Monthly apartment rent"), "Monthly apartment rent")


class TestPdf(unittest.TestCase):
    def setUp(self) -> None:
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.dir = Path(self._dir.name)

    def test_real_pdf_extraction_with_positioned_cells(self) -> None:
        for font in ("Courier", "Helvetica"):
            for layout in ("columns", "daily_balance"):
                with self.subTest(font=font, layout=layout):
                    path = write_text_pdf(statement_pages(SAMPLE, layout=layout),
                                          self.dir / f"{font}-{layout}.pdf", positioned=True, font=font)
                    result = import_statement(path)
                    self.assertTrue(result.reconciliation.ok, failures(result))
                    self.assertEqual(rows_of(result), EXPECTED)

    def test_pdf_without_text_layer(self) -> None:
        path = write_text_pdf([[]], self.dir / "scan.pdf")
        with self.assertRaises(StatementError) as ctx:
            import_statement(path)
        self.assertIn("no text layer", str(ctx.exception))

    def test_text_file_input(self) -> None:
        path = self.dir / "statement.txt"
        path.write_text("\f".join("\n".join(page) for page in statement_pages(SAMPLE)), encoding="utf-8")
        self.assertTrue(import_statement(path).reconciliation.ok)

    def test_committed_samples_are_reproducible(self) -> None:
        import importlib.util

        spec = importlib.util.spec_from_file_location("make", REPO / "scripts" / "make_sample_statements.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for generated in module.build(self.dir):
            committed = REPO / "data" / "sample" / generated.name
            self.assertEqual(generated.read_bytes(), committed.read_bytes(),
                             f"{committed.name} is stale; run scripts/make_sample_statements.py")


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class TestBankStyleLayouts(unittest.TestCase):
    """Made-up statements printed by a browser, laid out like real ones.

    The expected totals were worked out when the data was made up, not by
    this project's code.
    """

    FIXTURES = REPO / "tests" / "fixtures"
    EXPECTED = {
        "statement_india_style.pdf": (None, 36, "87164.03", "190000.00", "144086.72", "44125.34"),
        "statement_us_style.pdf": ("USD", 38, "4498.68", "10400.00", "9021.76", "2243.20"),
    }

    def test_reconciles_with_the_known_totals(self) -> None:
        for name, (currency, count, out, money_in, closing, august) in self.EXPECTED.items():
            with self.subTest(name):
                result = import_statement(self.FIXTURES / name, currency=currency)
                r = result.reconciliation
                self.assertEqual(r.status, ReconciliationStatus.RECONCILED, failures(result))
                self.assertEqual((len(r.rows), str(r.total_out), str(r.total_in), str(r.closing)),
                                 (count, out, money_in, closing))
                spent = sum(Decimal(row["amount"]) for row in result.rows
                            if row["date"].startswith("2025-08") and row["direction"] == "expense")
                self.assertEqual(str(spent), august)

    def test_no_missing_or_altered_row_gets_through(self) -> None:
        for name, (currency, *_rest) in self.EXPECTED.items():
            lines = read_statement_lines(self.FIXTURES / name)
            rows = [i for i, line in enumerate(lines)
                    if leading_date(line.text.strip()) and trailing_amounts(line.text)[0]]
            self.assertGreater(len(rows), 30)
            for i in rows:
                line = lines[i]
                money = trailing_amounts(line.text)[0][0]
                digit = line.text[money.end - 1]
                altered = (line.text[:money.end - 1] + str((int(digit) + 1) % 10) + line.text[money.end:])
                for label, changed in (("missing", lines[:i] + lines[i + 1:]),
                                       ("altered", lines[:i] + [Line(line.page, line.number, altered)]
                                        + lines[i + 1:])):
                    with self.subTest(name, row=line.text, change=label):
                        result = import_lines(changed, currency=currency, date_order=None)
                        self.assertEqual(result.reconciliation.status, ReconciliationStatus.FAILED)

    def test_wrong_summary_balance_fails(self) -> None:
        lines = read_statement_lines(self.FIXTURES / "statement_india_style.pdf")
        for old, new in (("41,250.75 ", "41,250.76 "), ("1,44,086.72", "1,44,086.73"), ("87,164.03", "87,164.04")):
            changed = [Line(x.page, x.number, x.text.replace(old, new)) if x.page == 1 and x.number == 7 else x
                       for x in lines]
            self.assertNotEqual(changed, lines)
            with self.subTest(old):
                self.assertEqual(import_lines(changed).reconciliation.status, ReconciliationStatus.FAILED)

    def test_summary_after_the_rows_with_counts_and_value_dates(self) -> None:
        page = [
            "Account statement  Currency: INR",
            "Date      Narration                     Chq./Ref.No.      Value Dt   Withdrawal Amt.  Deposit Amt.  Closing Balance",
            "15/08/25  UPI-SWIGGY-swiggy@icici       0000524512345678  15/08/25          500.00                     1,09,500.00",
            "16/08/25  NEFT CR-CITI0000004-ACME LTD  0000524512345679  17/08/25                     25,000.00       1,34,500.00",
            "STATEMENT SUMMARY",
            "Opening Balance    Dr Count    Cr Count    Debits    Credits      Closing Bal",
            "1,10,000.00        1           1           500.00    25,000.00    1,34,500.00",
        ]
        result = import_lines(lines_of([page]))
        self.assertEqual(result.reconciliation.status, ReconciliationStatus.RECONCILED, failures(result))
        self.assertEqual([r["merchant"] for r in result.rows], ["SWIGGY", "ACME LTD"])
        self.assertNotIn("15/08/25", result.rows[0]["description"])
        self.assertNotIn("SUMMARY", result.rows[1]["description"])
        page[-1] = page[-1].replace("1,10,000.00", "1,10,000.01")
        self.assertEqual(import_lines(lines_of([page])).reconciliation.status, ReconciliationStatus.FAILED)

    def test_centred_narration_stays_with_its_own_row(self) -> None:
        rows = import_statement(self.FIXTURES / "statement_india_style.pdf").rows
        rent = [r for r in rows if r["amount"] == "22000.00"]
        self.assertEqual([r["merchant"] for r in rent], ["RAMESH KUMAR"] * 2)
        salary = [r for r in rows if r["amount"] == "95000.00"]
        self.assertTrue(all("RAMESH" not in r["description"] for r in salary))

    def test_payment_rail_names(self) -> None:
        for text, name in {
            "UPI-SWIGGY-swiggy@icici-52451": "SWIGGY",
            "UPI/DR/524512345678/BIGBASKET/HDFC/bb@hdfc": "BIGBASKET",
            "UPI/P2M/524512345678/UBER INDIA/pay": "UBER INDIA",
            "NEFT CR-CITI0000004-ACME TECH PVT LTD-SALARY": "ACME TECH PVT LTD",
            "IMPS-524512345678-RAMESH KUMAR-HDFC": "RAMESH KUMAR",
            "ACH D-NETFLIX COM-N1234567": "NETFLIX COM",
            "BIL/BPAY/AIRTEL BROADBAND/000123": "AIRTEL BROADBAND",
            "POS 4166XXXXXX1234 DMART": "DMART",
            "POS COFFEE HOUSE": "COFFEE HOUSE",
            "UPI-524512345678": "UPI-524512345678",
        }.items():
            with self.subTest(text):
                self.assertEqual(merchant_from_description(text), name)

    SAVINGS = [
        "NEVER share your ATM, DEBIT/CREDIT CARD number, PIN and OTP with anyone.",
        "Deposit type           Currency    Balance",
        "SAVINGS ACCOUNT        INR         41000.50",
        "    Date      Transaction Reference                     Ref.No./Chq.No.   Credit      Debit      Balance",
        "Your Opening Balance on 01-11-26:printed   9000.00   over other words",
        "  22-11-26    UPI/DR/600000000001/CORNER  /BANK/corner1/Pay   -             0         243.17     8756.83",
        "  23-11-26    NEFT*ABCD0000001*ABCDN5000000001*ACME WIDGETS   -          35000.50       0       43757.33",
        "              PVT LTD",
        "  25-11-26    UPI/DR/600000000002/BOOK SHOP/BANK/9000000001/Paid  -         0        2756.83    41000.50",
        "Your Closing Balance on 30-11-26:   41000.50",
    ]

    def test_savings_statement_with_zero_cells(self) -> None:
        result = import_lines(lines_of([self.SAVINGS]))
        r = result.reconciliation
        self.assertEqual(r.status, ReconciliationStatus.RECONCILED, failures(result) + r.issues)
        self.assertEqual((r.account_type, r.currency, str(r.total_out), str(r.total_in)),
                         ("bank", "INR", "3000.00", "35000.50"))
        self.assertEqual([x["merchant"] for x in result.rows], ["CORNER", "ACME WIDGETS PVT LTD", "BOOK SHOP"])

    def test_savings_statement_changes_are_refused(self) -> None:
        for old, new in (("9000.00 ", "9000.01 "), ("243.17  ", "253.17  "), ("35000.50", "35000.60"),
                         ("30-11-26:   41000.50", "30-11-26:   41000.60")):
            page = [line.replace(old, new) for line in self.SAVINGS]
            self.assertNotEqual(page, self.SAVINGS)
            with self.subTest(old):
                self.assertEqual(import_lines(lines_of([page])).reconciliation.status, ReconciliationStatus.FAILED)
        for index in (5, 6, 8):
            with self.subTest(missing=index):
                page = self.SAVINGS[:index] + self.SAVINGS[index + 1:]
                self.assertEqual(import_lines(lines_of([page])).reconciliation.status, ReconciliationStatus.FAILED)

    def test_card_warning_is_not_a_card_statement(self) -> None:
        for text, kind in (("Never share your debit/credit card PIN", "bank"), ("ATM, Debit or Credit Card", "bank"),
                           ("Credit card statement", "card"), ("Credit Limit 81,234.00", "card")):
            with self.subTest(text):
                self.assertEqual(parse_lines([Line(1, 1, text)]).account_type, kind)

    BILL_ROWS = [
        (dt.date(2026, 11, 2), "Salary", Decimal("52340.00"), "in"),
        (dt.date(2026, 11, 9), "Credit card bill payment", Decimal("7315.40"), "out"),
        (dt.date(2026, 11, 14), "Corner Grocer", Decimal("845.25"), "out"),
        (dt.date(2026, 11, 21), "Debit card payment Shoe Shop", Decimal("1930.00"), "out"),
    ]

    def test_paying_a_card_bill_does_not_make_a_card_statement(self) -> None:
        for layout in LAYOUTS:
            with self.subTest(layout=layout):
                result = import_lines(lines_of(statement_pages(rows=self.BILL_ROWS, layout=layout)))
                self.assertEqual(result.reconciliation.status, ReconciliationStatus.RECONCILED, failures(result))
                self.assertEqual(result.reconciliation.account_type, "bank")
                self.assertEqual([r["direction"] for r in result.rows], ["income", "transfer", "expense", "expense"])

    def test_a_wrapped_card_bill_row_does_not_make_a_card_statement(self) -> None:
        statement = parse_lines([Line(1, 1, "09 Nov 2026 Bill payment 7,315.40"), Line(1, 2, "Credit card ending 0000")])
        self.assertEqual(statement.account_type, "bank")
        self.assertIn("Credit card", statement.rows[0].description)

    def test_balances_overrule_a_banks_card_advert(self) -> None:
        pages = statement_pages(rows=self.BILL_ROWS)
        pages[-1].append("Apply for our new credit card today")
        result = import_lines(lines_of(pages))
        self.assertEqual(result.reconciliation.status, ReconciliationStatus.RECONCILED, failures(result))
        self.assertEqual(result.reconciliation.account_type, "bank")
        self.assertFalse(import_lines(lines_of(pages), account_type="card").reconciliation.ok)

    def test_an_incomplete_statement_never_passes_as_the_other_kind(self) -> None:
        for kind, rows in (("card", card_flows(SAMPLE)[:12]), ("bank", self.BILL_ROWS)):
            for layout in LAYOUTS:
                pages = statement_pages(rows=rows, layout=layout, account_type=kind, include_totals=False)
                pages[-1].append("Apply for our new credit card today")
                first = next(i for i, line in enumerate(pages[0]) if line.startswith("Date")) + 1
                for index in range(first, first + len(rows)):
                    with self.subTest(kind=kind, layout=layout, missing=index):
                        page = pages[0][:index] + pages[0][index + 1:]
                        self.assertFalse(import_lines(lines_of([page])).reconciliation.ok)

    def test_card_bills_are_transfers_but_card_purchases_are_not(self) -> None:
        for text, moved in (("Credit card bill payment", True), ("CREDIT CARD PAYMENT", True), ("CC bill pymt", True),
                            ("Payment to Example credit card", True), ("Card payment", True), ("Creditcard autopay", True),
                            ("EXAMPLE CARD AUTOPAY", True), ("Debit card autopay Gym", False),
                            ("Debit card payment Shoe Shop", False), ("Card payment to Shoe Shop", False),
                            ("Credit card annual fee", False), ("Credit card payment fee", False),
                            ("Gift card", False)):
            with self.subTest(text):
                rows = [(dt.date(2026, 11, 2), text, Decimal("73.15"), "out")]
                result = import_lines(lines_of(statement_pages(rows=rows)))
                self.assertEqual(result.rows[0]["direction"], "transfer" if moved else "expense")

    CR_DOT = [
        "IFSC : ABCD0123456        MICR : 000000000",
        "Date         Particulars                    Cheque No.  Withdrawal     Deposit       Balance",
        "             Opening Balance                                                       512.40CR.",
        "04-Nov-2026  UPI/CR/000000000001/EXAMPLE/                           265.10         777.50CR.",
        "09-Nov-2026  UPI/DR/000000000002/CORNER SHOP/              900.00                  122.50DR.",
        "15-Nov-2026  NEFT/EXAMPLE LABS                                     4310.25        4187.75CR.",
        "                                                  Closing Balance                 4187.75CR.",
        "             (Amount in Rs.)",
    ]

    def test_balances_marked_cr_with_a_full_stop(self) -> None:
        for page in (self.CR_DOT, [re.sub(r"(CR|DR)\.$", r" \1.", line) for line in self.CR_DOT]):
            result = import_lines(lines_of([page]))
            self.assertEqual(result.reconciliation.status, ReconciliationStatus.RECONCILED, failures(result))
            self.assertEqual(result.currency, "INR")
            self.assertEqual([r["direction"] for r in result.rows], ["income", "expense", "income"])
        for index in (3, 4, 5):
            with self.subTest(missing=index):
                page = self.CR_DOT[:index] + self.CR_DOT[index + 1:]
                self.assertFalse(import_lines(lines_of([page])).reconciliation.ok)

    def test_only_the_accounts_own_ifsc_means_rupees(self) -> None:
        for page in (self.CR_DOT[1:], self.CR_DOT[1:] + self.CR_DOT[:1], ["Accounts held in  USD  INR"] + self.CR_DOT):
            with self.assertRaisesRegex(StatementError, "currency"):
                import_lines(lines_of([page]))

    def test_two_currencies_are_not_guessed(self) -> None:
        page = [line.replace("SAVINGS ACCOUNT        INR", "SAVINGS  USD   INR") for line in self.SAVINGS]
        with self.assertRaisesRegex(StatementError, "currency"):
            import_lines(lines_of([page]))

    def test_odd_comma_grouping_is_not_an_amount(self) -> None:
        self.assertEqual(trailing_amounts("Rent 1,36,250.75")[0][0].value, Decimal("136250.75"))
        self.assertEqual(trailing_amounts("Rent 1,00,36,250.75")[0][0].value, Decimal("10036250.75"))
        for text in ("Rent 1,3,250.75", "Rent 136,25,0.75", "Rent 1,36,25.75"):
            with self.subTest(text):
                self.assertEqual(trailing_amounts(text)[0], [])


class TestStatementCLI(unittest.TestCase):
    sample = REPO / "data" / "sample" / "statement.pdf"
    broken = REPO / "data" / "sample" / "statement_broken.pdf"

    def setUp(self) -> None:
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.addCleanup(reset_logging)
        self.dir = Path(self._dir.name)

    def test_import_writes_csv_that_loads(self) -> None:
        target = self.dir / "out.csv"
        code, out, _ = _run(["import", str(self.sample), "-o", str(target)])
        self.assertEqual(code, 0)
        self.assertIn("RECONCILED", out)
        self.assertIn("Wrote 64 transactions", out)
        report = load_transactions(target)
        self.assertEqual(len(report.transactions), 64)
        self.assertEqual(report.rejected, ())

    def test_broken_statement_is_not_written(self) -> None:
        target = self.dir / "out.csv"
        code, out, _ = _run(["import", str(self.broken), "-o", str(target)])
        self.assertEqual(code, 3)
        self.assertIn("41.20 is probably missing", out)
        self.assertFalse(target.exists())
        code, _, _ = _run(["import", str(self.broken), "-o", str(target), "--allow-unreconciled"])
        self.assertEqual(code, 3)
        self.assertTrue(target.exists())

    def test_existing_output_needs_force(self) -> None:
        target = self.dir / "out.csv"
        target.write_text("keep me")
        code, _, err = _run(["import", str(self.sample), "-o", str(target)])
        self.assertEqual(code, 1)
        self.assertIn("--force", err)
        self.assertEqual(target.read_text(), "keep me")

    def test_import_json(self) -> None:
        code, out, _ = _run(["import", str(self.sample), "--json"])
        report = json.loads(out)
        self.assertEqual(code, 0)
        self.assertTrue(report["reconciled"])
        self.assertEqual(report["closing_balance"], report["computed_closing_balance"])
        self.assertIsNone(report["written"])

    def test_ask_reads_a_statement_directly(self) -> None:
        code, out, _ = _run(["ask", "Compare August and September", "--csv", str(self.sample)])
        self.assertEqual(code, 0)
        self.assertIn("2025-08: USD 3459.67; 2025-09: USD 3162.20", out)

    def test_ask_refuses_a_statement_that_does_not_reconcile(self) -> None:
        code, _, err = _run(["ask", "How much did I spend in August?", "--csv", str(self.broken)])
        self.assertEqual(code, 1)
        self.assertIn("does not reconcile", err)

    def test_card_statement_check(self) -> None:
        code, out, _ = _run(["check", "--csv", str(REPO / "data" / "sample" / "card_statement.pdf")])
        self.assertEqual(code, 0)
        self.assertIn("62 usable", out)

    def test_sample_and_statement_agree(self) -> None:
        csv_report = load_transactions(None)
        pdf_report = load_transactions(self.sample)
        self.assertEqual(
            sorted((t.date, t.amount, t.direction) for t in csv_report.transactions),
            sorted((t.date, t.amount, t.direction) for t in pdf_report.transactions),
        )
        self.assertEqual(pdf_report.statement["status"], "reconciled")
        self.assertIn(Direction.TRANSFER, {t.direction for t in pdf_report.transactions})


if __name__ == "__main__":
    unittest.main()
