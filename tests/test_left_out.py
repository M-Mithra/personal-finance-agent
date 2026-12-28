"""Money left out of spending is explained, never denied. All data is made up."""

from __future__ import annotations

import unittest

from personal_finance_agent.cli import answer
from personal_finance_agent.left_out import explain_left_out
from personal_finance_agent.llm import FakeLLMClient, ModelResponse
from personal_finance_agent.runtime.llm_loop import summarise_observation_for_llm

from tests.support import tx


def rows(direction: str = "transfer") -> list:
    shops = [tx(f"S{n}", n, f"{100 + n}.00", month=3, merchant=f"Shop {n}", currency="INR",
                description=f"UPI/DR/12345678{n:02}/SHOP {n}/TEST") for n in range(1, 13)]
    return shops + [tx("T1", 20, "17000.00", direction, month=3, merchant="Asha Test", currency="INR"),
                    tx("F1", 2, "50.00", month=2, merchant="Shop 1", currency="INR")]


class TestExplainLeftOut(unittest.TestCase):
    def test_transfer_is_explained_however_the_amount_is_written(self) -> None:
        for question in ("why my 17000 spending in march not counted as largest expense",
                         "Why isn't the 17,000.00 in March 2025 included?",
                         "where is my 17k payment", "Where did the Rs. 17,000 go in March?"):
            with self.subTest(question):
                state = answer(question, rows())
                self.assertIn("INR 17000.00 (Asha Test, 20 March 2025) is a transfer between your own accounts",
                              state.response)
                self.assertIn("largest expense in 2025-03 was INR 112.00 at Shop 12", state.response)
                self.assertEqual((state.response_status.value, state.request), ("verified", question))

    def test_a_payment_in_another_month_is_still_found(self) -> None:
        self.assertIn("20 March 2025", answer("why is my 17000 in february not counted", rows()).response)

    def test_the_model_is_not_asked(self) -> None:
        fake = FakeLLMClient([])
        state = answer("why is my 17000 in march not counted", rows(), fake)
        self.assertIn("transfer between your own accounts", state.response)
        self.assertIsNone(state.model_identifier)

    def test_income_and_refunds_have_their_own_reason(self) -> None:
        self.assertIn("money you received", answer("why is 17000 not in my march spending", rows("income")).response)
        self.assertIn("a refund", answer("why is 17000 not in my march spending", rows("refund")).response)

    def test_other_questions_are_left_alone(self) -> None:
        data = rows()
        for question in ("How much did I spend in March 2025?", "Why did my spending change in March 2025?",
                         "Show expenses above 17000 in March", "Should I invest 17000?", "Can I afford a 17000 phone?",
                         "why is my 18000 in march not counted", "why was 112 counted in march"):
            with self.subTest(question):
                self.assertIsNone(explain_left_out(question, data))
        self.assertIsNone(explain_left_out("why is my 17000 in march so high", rows("expense")))


class TestLeftOutNote(unittest.TestCase):
    NOTE = "Not counted: INR 17000.00 (Asha Test, 20 March 2025), a transfer between your own accounts."

    def test_large_transfer_is_mentioned(self) -> None:
        for question in ("What was my largest expense in March 2025?", "How much did I spend in March 2025?",
                         "Compare February and March 2025"):
            with self.subTest(question):
                self.assertTrue(answer(question, rows()).response.endswith(self.NOTE))

    def test_it_is_added_to_a_model_answer_too(self) -> None:
        fake = FakeLLMClient([
            ModelResponse.tool_call_request(name="noteworthy_transactions", arguments={"period": "2025-03"}),
            ModelResponse.final_response(content="Your largest expense was INR 112.00 at Shop 12."),
        ])
        state = answer("What was my largest expense in March 2025?", rows(), fake)
        self.assertEqual(state.response, f"Your largest expense was INR 112.00 at Shop 12.\n\n{self.NOTE}")

    def test_not_mentioned_when_small_or_beside_the_point(self) -> None:
        small = rows()[:-2] + [tx("T1", 20, "90.00", "transfer", month=3, merchant="Asha Test", currency="INR")]
        self.assertNotIn("Not counted", answer("What was my largest expense in March 2025?", small).response)
        self.assertNotIn("Not counted", answer("How much did I spend at Shop 3 in March 2025?", rows()).response)
        self.assertNotIn("Not counted", answer("How much did I spend in February 2025?", rows()).response)

    def test_several_transfers_are_added_up(self) -> None:
        two = rows() + [tx("T2", 21, "3000.00", "transfer", month=3, merchant="Asha Test", currency="INR")]
        self.assertIn("Not counted: 2 transfers between your own accounts, INR 20000.00 in total.",
                      answer("How much did I spend in March 2025?", two).response)


class TestBankDescriptions(unittest.TestCase):
    def test_neither_the_model_nor_the_answer_gets_reference_numbers(self) -> None:
        state = answer("What were my 3 largest expenses in March 2025?", rows())
        self.assertNotIn("UPI/", state.response)
        self.assertNotIn("UPI/", str([summarise_observation_for_llm(o) for o in state.observations]))

    def test_payment_ids_inside_a_name_are_hidden_from_the_model(self) -> None:
        for name, shown in (("asha.test@okbank", "[number hidden]"), ("Asha 98765 43210", "Asha [number hidden]"),
                            ("Shop 24", "Shop 24"), ("Page & Ink", "Page & Ink")):
            data = [tx("A", 1, "9.00", merchant=name)]
            for question in ("What was my largest expense in August 2025?", "Top merchants in August 2025"):
                state = answer(question, data)
                sent = [summarise_observation_for_llm(o)["result_summary"] for o in state.observations]
                rows_sent = [r for s in sent for r in s.get("largest", s.get("top_merchants", []))]
                with self.subTest(name=name, question=question):
                    self.assertEqual({r["merchant"] for r in rows_sent}, {shown})

    def test_a_readable_description_is_kept_in_the_answer(self) -> None:
        data = [tx("A", 1, "9.00", merchant="Corner Shop", description="Birthday cake")]
        self.assertIn("Corner Shop (Birthday cake)", answer("What was my largest expense in August 2025?", data).response)


if __name__ == "__main__":
    unittest.main()
