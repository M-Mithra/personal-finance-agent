"""Money check-up: expected values are worked out by hand from small histories."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import unittest
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from personal_finance_agent.checkup import build_checkup, checkup_topic, format_checkup, verify_checkup
from personal_finance_agent.cli import answer, load_transactions, main
from personal_finance_agent.models import Direction, Transaction


def history(*rows) -> list[Transaction]:
    """Rows of (month, day, payee, amount[, direction[, currency]]) in 2025."""
    out = []
    for number, (month, day, payee, amount, *rest) in enumerate(rows):
        out.append(Transaction(
            transaction_id=f"H{number:03d}", date=date(2025, month, day), amount=Decimal(amount),
            direction=rest[0] if rest else Direction.EXPENSE, currency=rest[1] if len(rest) > 1 else "USD",
            description="x", merchant=payee, category="Any"))
    return out


class TestCashFlow(unittest.TestCase):
    ROWS = history((1, 1, "Job", "1000", Direction.INCOME), (1, 9, "Shop", "700"),
                   (1, 20, "Shop", "50", Direction.REFUND), (1, 25, "Pot", "300", Direction.TRANSFER),
                   (2, 1, "Job", "1000", Direction.INCOME), (2, 10, "Shop", "1200"), (2, 27, "Shop", "1"))

    def test_transfers_are_not_spending_and_refunds_count_back(self) -> None:
        january, february = build_checkup(self.ROWS).months
        self.assertEqual((january.net, january.saved_percent), (Decimal("350"), Decimal("35.0")))
        self.assertEqual(february.net, Decimal("-201"))
        self.assertIn("USD 201.00 more than came in", format_checkup(build_checkup(self.ROWS)))

    def test_no_income_means_no_savings_rate(self) -> None:
        checkup = build_checkup(history((1, 1, "Shop", "5"), (1, 30, "Shop", "6")))
        self.assertIsNone(checkup.months[0].saved_percent)
        self.assertIn("can't work out what you saved", format_checkup(checkup))

    def test_no_spending_recorded_is_not_everything_saved(self) -> None:
        checkup = build_checkup(history((1, 28, "Job", "900", Direction.INCOME), (2, 1, "Shop", "5"), (2, 27, "Shop", "6")))
        self.assertIsNone(checkup.months[0].saved_percent)
        self.assertNotIn("100", format_checkup(checkup))

    def test_half_a_month_is_flagged(self) -> None:
        months = build_checkup(history((1, 15, "A", "5"), (2, 3, "B", "6"), (3, 30, "C", "6"))).months
        self.assertEqual([m.partial for m in months], [True, False, False])

    def test_other_currencies_are_left_out_and_named(self) -> None:
        text = format_checkup(build_checkup(history(
            (1, 1, "A", "5"), (1, 30, "B", "6"), (1, 3, "C", "99", Direction.EXPENSE, "EUR"))))
        self.assertIn("covers USD only; EUR is left out", text)
        self.assertNotIn("99", text)


class TestRegularPayments(unittest.TestCase):
    def test_price_rise_is_reported_with_its_yearly_cost(self) -> None:
        checkup = build_checkup(history((1, 5, "Film", "10"), (2, 5, "Film", "10"), (3, 5, "Film", "12.50")))
        payment, = checkup.price_changes
        self.assertEqual((payment.previous_amount, payment.amount, payment.yearly_change),
                         (Decimal("10"), Decimal("12.50"), Decimal("30.00")))
        self.assertTrue(payment.confirmed)

    def test_two_equal_payments_are_only_possible(self) -> None:
        checkup = build_checkup(history((1, 5, "Gym", "30"), (2, 5, "Gym", "30")))
        self.assertFalse(checkup.regular[0].confirmed)
        self.assertIn("possible: only 2 payments", format_checkup(checkup))

    def test_shopping_that_varies_is_not_a_subscription(self) -> None:
        self.assertEqual(build_checkup(history(
            (1, 5, "Books", "20"), (2, 5, "Books", "24"), (3, 5, "Books", "21"),
            (1, 1, "Food", "9"), (1, 9, "Food", "9"), (1, 17, "Food", "9"))).regular, ())

    def test_monthly_charge_among_other_purchases(self) -> None:
        payment, = build_checkup(history(
            (1, 5, "Store", "15"), (1, 11, "Store", "42"), (2, 5, "Store", "15"), (3, 5, "Store", "15"))).regular
        self.assertEqual((payment.amount, payment.payments), (Decimal("15"), 3))

    def test_stopped_payment_is_not_a_commitment(self) -> None:
        checkup = build_checkup(history((1, 5, "Gym", "30"), (2, 5, "Gym", "30"), (3, 5, "Gym", "30"),
                                        (6, 5, "Shop", "1")))
        self.assertEqual(checkup.monthly_commitment, 0)
        self.assertIn("seems to have stopped", format_checkup(checkup))


class TestDoubleCharges(unittest.TestCase):
    def test_same_payee_and_amount_close_together(self) -> None:
        charge, = build_checkup(history((1, 5, "Hotel", "80"), (1, 6, "Hotel", "80"), (1, 20, "Hotel", "80"))).double_charges
        self.assertEqual((charge.excess, len(charge.dates)), (Decimal("80"), 2))

    def test_refunded_habitual_and_distant_charges_are_not_raised(self) -> None:
        self.assertEqual(build_checkup(history(
            (1, 5, "Hotel", "80"), (1, 6, "Hotel", "80"), (1, 12, "Hotel", "80", Direction.REFUND),
            *((1, day, "Bus", "2.90") for day in (1, 1, 2, 2)),
            (1, 5, "Cafe", "4"), (1, 9, "Cafe", "4"))).double_charges, ())


class TestVerification(unittest.TestCase):
    ROWS = history((1, 1, "Job", "100", Direction.INCOME), (1, 5, "Film", "10"), (2, 5, "Film", "10"),
                   (1, 7, "Inn", "8"), (1, 7, "Inn", "8"))

    def test_correct_result_passes_and_tampering_fails(self) -> None:
        good = build_checkup(self.ROWS)
        self.assertEqual(verify_checkup(good, self.ROWS), [])
        flow, payment, charge = good.months[0], good.regular[0], good.double_charges[0]
        for bad in (
            replace(good, months=(replace(flow, spending=flow.spending + 1), *good.months[1:])),
            replace(good, months=(replace(flow, net=Decimal("1")), *good.months[1:])),
            replace(good, months=good.months[:1]),
            replace(good, regular=(replace(payment, amount=Decimal("11")),)),
            replace(good, regular=(replace(payment, transaction_ids=("H001", "H003")),)),
            replace(good, double_charges=(replace(charge, amount=Decimal("9")),)),
            replace(good, double_charges=(replace(charge, transaction_ids=("H003", "H003")),)),
        ):
            self.assertTrue(verify_checkup(bad, self.ROWS))


class TestQuestions(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sample = load_transactions(None).transactions

    def test_routing(self) -> None:
        for question, topic in {
            "What subscriptions do I have?": "regular", "Was I charged twice for anything?": "double_charges",
            "Which of my bills have gone up?": "price_changes", "How much did I save in August?": "cash_flow",
            "Give me a money check-up": "all", "How much did I spend on subscriptions in August?": None,
            "Why did my spending go up in September?": None, "Which subscriptions should I cancel?": None,
            "How much did I spend in August?": None,
        }.items():
            with self.subTest(question):
                self.assertEqual(checkup_topic(question), topic)

    def test_savings_for_one_month_from_the_sample(self) -> None:
        # August: 5200.00 income less 3459.67 spent.
        state = answer("How much did I save in August?", self.sample)
        self.assertEqual(state.response_status.value, "verified")
        self.assertIn("USD 1740.33 left over (33.5% of income)", state.response)
        self.assertNotIn("2025-09", state.response)

    def test_month_without_data_is_not_zero_savings(self) -> None:
        self.assertIn("no data for 2025-07", answer("How much did I save in July?", self.sample).response)

    def test_command_prints_text_and_json(self) -> None:
        for extra in ([], ["--json"]):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(["checkup", *extra]), 0)
            self.assertIn("1740.33", out.getvalue())
        self.assertEqual(json.loads(out.getvalue())["trust"], "verified")


if __name__ == "__main__":
    unittest.main()
