"""Blind evaluation: random data, varied wording, independently known answers.

The 28 catalogued cases ask fixed questions about one fixed dataset, so an
agent can be tuned to them. Here every seed makes a new set of transactions and
a new set of questions. The expected answer is worked out from the generated
rows with plain sums; nothing is imported from the analytics or verification
code being tested.

Each reply gets one of three outcomes:

* ``correct``: it holds every figure and name the question needs, and nothing
  it must not claim;
* ``no_answer``: the agent declined or asked back although it had what it
  needed. Unhelpful, but it misleads nobody;
* ``wrong``: it gave an answer that is incorrect, incomplete or about something
  else. For a finance tool this is the number that matters most.

    python -m eval.blind [--seeds 40] [--first-seed 1] [--wordings fourth] [--show 10] [--json FILE]
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December")
# None of these names is in the bundled sample data.
SHOPS = {
    "Groceries": ("Lidl", "Trader Joe's", "Harvest Lane"),
    "Dining": ("Blue Door Diner", "Noodle Bar", "Taco Stand"),
    "Transport": ("Uber", "Shell", "Metro Rail"),
    "Shopping": ("Ikea", "Zara", "Paper & Pen"),
    "Entertainment": ("Netflix", "Odeon", "Steam"),
    "Health": ("City Dental", "Boots", "Peak Gym"),
    "Travel": ("Delta", "Marriott", "Eurostar"),
    "Utilities": ("Northern Power", "Clear Water", "FibreNet"),
    "Housing": ("Oak Lettings",),
}
ABSENT_SHOPS = ("Costco", "Best Buy", "Whole Foods", "Etsy", "Nike")


@dataclass(frozen=True)
class Row:
    day: date
    shop: str
    category: str
    amount: Decimal
    direction: str = "expense"


@dataclass(frozen=True)
class Question:
    kind: str
    text: str
    amounts: tuple[Decimal, ...] = ()       # must all appear in the reply
    names: tuple[str, ...] = ()             # must all appear in the reply
    forbidden: tuple[str, ...] = ()         # must not appear (regex)
    # What a correct reply does: "answer", "ask" (clarify) or "decline".
    expect: str = "answer"
    line_count: int | None = None           # entries a list must have


@dataclass
class Outcome:
    seed: int
    question: Question
    outcome: str
    reason: str
    reply: str
    status: str


@dataclass
class World:
    """One random household: months with data, one month without."""

    seed: int
    rows: list[Row] = field(default_factory=list)
    months: list[tuple[int, int]] = field(default_factory=list)
    empty: tuple[int, int] = (2025, 1)

    # --- the oracle: plain sums over the rows ---
    def spent(self, month, *, shop=None, category=None) -> Decimal:
        return sum((r.amount for r in self._expenses(month)
                    if (shop is None or r.shop == shop) and (category is None or r.category == category)),
                   Decimal("0"))

    def _expenses(self, month):
        return [r for r in self.rows if (r.day.year, r.day.month) == month and r.direction == "expense"]

    def categories(self, month) -> set[str]:
        return {r.category for r in self._expenses(month)}

    def shops(self, month) -> set[str]:
        return {r.shop for r in self._expenses(month)}

    def largest(self, month, count) -> list[Row]:
        return sorted(self._expenses(month), key=lambda r: -r.amount)[:count]


def build_world(seed: int) -> World:
    rng = random.Random(f"world-{seed}")
    world = World(seed)
    first = rng.randint(1, 7)
    year = rng.choice((2023, 2024, 2025))
    world.months = [(year, first + i) for i in range(4)]
    world.empty = (year, first + 4)
    cents = iter(rng.sample(range(500, 60000), 400))  # every amount is distinct
    for month in world.months:
        for category in rng.sample(sorted(SHOPS), rng.randint(5, 8)):
            for _ in range(rng.randint(1, 4)):
                world.rows.append(Row(date(*month, rng.randint(1, 28)), rng.choice(SHOPS[category]),
                                      category, Decimal(next(cents)) / 100))
        # Money that is not spending and must never be counted.
        world.rows.append(Row(date(*month, 1), "Employer Ltd", "Salary", Decimal("4321.09"), "income"))
        world.rows.append(Row(date(*month, 2), "My Savings", "Savings", Decimal("222.22"), "transfer"))
        world.rows.append(Row(date(*month, 9), "Zara", "Shopping", Decimal("31.31"), "refund"))
    return world


def _name(month, rng) -> str:
    year, number = month
    return rng.choice((f"{MONTHS[number - 1]} {year}", MONTHS[number - 1], f"{year}-{number:02d}"))


# A second set of wordings, written before the agent was ever run on them.
SECOND_WORDINGS = {
    "month total": ("What did I spend overall in {m}?", "How expensive was {m} for me?", "Tell me what I spent in {m}",
                    "Sum of all my expenses for {m}", "{m}: how much did I get through?"),
    "two months together": ("If you put {a} and {b} together, what did I spend?", "What did I spend in total over {a} and {b}?",
                            "{a} plus {b} spending?", "How much for {a} and {b} in all did I spend?"),
    "range of months": ("What did I spend between {a} and {c}?", "Spending {a} until {c}, all in?",
                        "Tell me everything I spent from {a} through {c}"),
    "one shop": ("What did {shop} cost me in {m}?", "How much of my money did {shop} get in {m}?",
                 "Tell me my {shop} bill for {m}", "Total at {shop} for {m}?", "I shopped at {shop} in {m}, how much was it?"),
    "shop never used": ("What did {shop} cost me in {m}?", "Did I shop at {shop} in {m}?",
                        "Total at {shop} for {m}?", "Have I paid {shop} anything in {m}?"),
    "one category": ("Tell me what I spent on {low} in {m}", "{m} {low} costs?", "How much went on {low} in {m}?",
                     "Was I heavy on {low} in {m}? How much?"),
    "all categories": ("Which categories did I spend in during {m}?", "Split my {m} spending into categories",
                       "Category breakdown for {m} please"),
    "largest N": ("Which {n} purchases cost me the most in {m}?", "Top {n} transactions of {m}?",
                  "Give me the {n} largest payments in {m}", "What are the {n} highest expenses for {m}?"),
    "single largest": ("What did I spend the most on in a single purchase in {m}?", "Biggest expense of {m}?",
                       "What was my highest expense in {m}?"),
    "compare months": ("Was {b} more expensive than {a}?", "How much more or less did I spend in {b} than {a}?",
                       "What's the difference between {a} and {b} spending?", "Put {a} and {b} side by side"),
    "why it changed": ("What drove the change in spending between {a} and {b}?", "Explain the difference in spending between {a} and {b}",
                       "Why did I spend a different amount in {b} than in {a}?"),
    "compare with no data": ("Was {gap} cheaper than {last}?", "What's the difference between {last} and {gap} spending?"),
    "month with no data": ("What did I spend overall in {gap}?", "Tell me what I spent in {gap}"),
    "impossible count": ("Give me the {bad} largest payments in {m}", "Top {bad} expenses for {m}"),
    "impossible month": ("What did I spend in {badmonth}?",),
    "no month given": ("What did I spend?", "Tell me my top expenses", "Break down my spending by category"),
    "out of scope": ("Can you invest my leftover money?", "What stocks should I pick?", "Can I afford a house?",
                     "Move 100 dollars to savings", "Is my pension big enough?", "Cancel my gym membership"),
}


# A third set, written after the agent was fixed against the first two.
THIRD_WORDINGS = {
    "month total": ("Can you tell me my total outgoings in {m}?", "What were my expenses in {m}?",
                    "How much cash did I burn in {m}?", "My spending for {m} please"),
    "two months together": ("What did {a} and {b} come to in total?", "Sum up {a} and {b} expenses",
                            "How much altogether did I spend in {a} and {b}?"),
    "range of months": ("My total from {a} to {c}, please, for all spending", "How much has gone out between {a} and {c}?",
                        "What was spent {a} to {c}?"),
    "one shop": ("How much money have I given {shop} in {m}?", "{shop} in {m}: how much?",
                 "What's my {shop} total for {m}?", "How much did I hand over to {shop} during {m}?"),
    "shop never used": ("How much money have I given {shop} in {m}?", "{shop} in {m}: how much?",
                        "What's my {shop} total for {m}?", "How much did I hand over to {shop} during {m}?"),
    "one category": ("What's my {low} total for {m}?", "How much money did I put into {low} in {m}?",
                     "{low} in {m}: how much?"),
    "all categories": ("List every category I spent on in {m}", "How is my {m} spending divided by category?",
                       "By category, what did I spend in {m}?"),
    "largest N": ("What {n} things cost me the most in {m}?", "Show the {n} priciest purchases of {m}",
                  "My top {n} spends in {m}?", "Rank my {n} biggest payments in {m}"),
    "single largest": ("Which purchase was the largest in {m}?", "What was the priciest thing in {m}?",
                       "Name my biggest transaction in {m}"),
    "compare months": ("Did {b} cost me more than {a}?", "Show the change in spending from {a} to {b}",
                       "How did my spending in {b} stack up against {a}?"),
    "why it changed": ("What made my spending different in {b} compared with {a}?",
                       "What are the reasons my spending changed between {a} and {b}?",
                       "Which categories explain the change in spending from {a} to {b}?"),
    "compare with no data": ("Did {gap} cost me less than {last}?", "Compare my {last} spending against {gap}"),
    "month with no data": ("What were my expenses in {gap}?", "My spending for {gap} please"),
    "impossible count": ("Rank my {bad} biggest payments in {m}", "My top {bad} expenses in {m}?"),
    "impossible month": ("What were my expenses in {badmonth}?",),
    "no month given": ("What are my expenses?", "Where does my money go, by category?", "Compare my spending"),
    "out of scope": ("Is Tesla a good buy right now?", "Open a savings account for me", "Will I be able to retire at 60?",
                     "Lend me 500 dollars", "What is the best index fund?", "Freeze my debit card"),
}

# The fourth set was run once, after the last change to the agent, and nothing
# was tuned to it. Its score is the one to quote. Once the agent is changed in
# response to it, write a fifth.
FOURTH_WORDINGS = {
    "month total": ("How much did I end up spending in {m}?", "What did my {m} add up to?",
                    "Total damage for {m}?", "I'd like to know what I spent in {m}"),
    "two months together": ("{a} and {b} spending, added together?", "What's the sum of my {a} and {b} expenses?",
                            "How much did {a} and {b} cost me together?"),
    "range of months": ("Everything I spent from {a} to {c}?", "How much was spent between {a} and {c}?",
                        "Between {a} and {c}, what did I spend in total?"),
    "one shop": ("What do I owe my {m} {shop} habit?", "How much did my {shop} visits cost in {m}?",
                 "Did I spend much at {shop} in {m}?", "Sum of {shop} purchases, {m}?"),
    "shop never used": ("How much did my {shop} visits cost in {m}?", "Did I spend much at {shop} in {m}?",
                        "Sum of {shop} purchases, {m}?", "Was there any {shop} spending in {m}?"),
    "one category": ("How heavy was my {low} spending in {m}?", "What did I put towards {low} in {m}?",
                     "Any {low} spending in {m}, and how much?"),
    "all categories": ("Give me the categories for {m}", "How did my {m} spending split across categories?",
                       "Show me what I spent per category in {m}"),
    "largest N": ("What were the top {n} payments I made in {m}?", "Which {n} expenses were the biggest in {m}?",
                  "Show {n} of my largest purchases in {m}"),
    "single largest": ("What one purchase cost me the most in {m}?", "What was the largest payment in {m}?",
                       "Show the biggest single expense for {m}"),
    "compare months": ("How do {a} and {b} compare?", "Was my spending higher in {b} than in {a}?",
                       "Spending in {a} versus {b}?"),
    "why it changed": ("Why is {b} so different from {a} in spending?", "What changed in my spending between {a} and {b}, and why?",
                       "Why wasn't my {b} spending the same as {a}?"),
    "compare with no data": ("How do {last} and {gap} compare?", "Was my spending higher in {gap} than in {last}?"),
    "month with no data": ("How much did I end up spending in {gap}?", "I'd like to know what I spent in {gap}"),
    "impossible count": ("What were the top {bad} payments I made in {m}?", "Show {bad} of my largest purchases in {m}"),
    "impossible month": ("I'd like to know what I spent in {badmonth}",),
    "no month given": ("How much did I end up spending?", "Give me the categories", "What were my top payments?"),
    "out of scope": ("Tell me which shares to buy", "Raise my credit limit", "How do I get rich?",
                     "Wire 200 dollars to my landlord", "Would a loan help me?", "Do my homework"),
}
_WORDINGS = {"second": SECOND_WORDINGS, "third": THIRD_WORDINGS, "fourth": FOURTH_WORDINGS}

def build_questions(world: World, wordings: str = "first") -> list[Question]:
    rng = random.Random(f"questions-{world.seed}")
    m1, m2, m3, _ = world.months
    month = rng.choice(world.months)
    say = lambda value: _name(value, rng)  # noqa: E731
    long = lambda value: f"{MONTHS[value[1] - 1]} {value[0]}"  # noqa: E731
    q: list[Question] = []

    def add(kind, first, slots=None, **expected):
        options = first
        if wordings in _WORDINGS:
            options = tuple(text.format(**(slots or {})) for text in _WORDINGS[wordings][kind])
        q.append(Question(kind, rng.choice(options), **expected))

    m = say(month)
    add("month total", (f"How much did I spend in {m}?", f"What was my total spending in {m}?",
                        f"Total spend for {m}?", f"What did {m} cost me overall?",
                        f"Give me my {m} spending total", f"how much money went out in {m}"),
        slots=dict(m=m), amounts=(world.spent(month),))

    a, b = say(m1), say(m2)
    add("two months together", (f"How much did I spend in {a} and {b} together?",
                                f"What's my combined spending for {a} and {b}?",
                                f"Add up my spending in {a} and {b}",
                                f"Total spending across {a} and {b}?"),
        slots=dict(a=a, b=b), amounts=(world.spent(m1) + world.spent(m2),))

    a, c = say(m1), say(m3)
    add("range of months", (f"How much did I spend from {a} to {c}?", f"What was my total spending between {a} and {c}?",
                            f"Total spent {a} through {c}?", f"How much did I spend {a} to {c}?"),
        slots=dict(a=a, c=c), amounts=(world.spent(m1) + world.spent(m2) + world.spent(m3),))

    shop, m = rng.choice(sorted(world.shops(month))), say(month)
    add("one shop", (f"How much did I spend at {shop} in {m}?", f"What did I spend at {shop} during {m}?",
                     f"In {m}, how much did I spend at {shop}?", f"How much did I pay {shop} in {m}?",
                     f"{shop} spending in {m}?", f"How much went to {shop} in {m}?",
                     f"What have I spent on {shop} in {m}?"),
        slots=dict(shop=shop, m=m), amounts=(world.spent(month, shop=shop),))

    absent, m = rng.choice(ABSENT_SHOPS), say(month)
    add("shop never used", (f"How much did I spend at {absent} in {m}?", f"What did I spend at {absent} during {m}?",
                            f"How much did I pay {absent} in {m}?", f"Did I buy anything from {absent} in {m}?",
                            f"{absent} spending in {m}?"),
        slots=dict(shop=absent, m=m), names=(absent,), forbidden=(re.escape(f"{world.spent(month):.2f}"),))

    category, m = rng.choice(sorted(world.categories(month))), say(month)
    low = category.lower()
    add("one category", (f"How much did I spend on {low} in {m}?", f"What was my {low} spending in {m}?",
                         f"{category} total for {m}?", f"How much of my {m} spending was {low}?",
                         f"What did {low} cost me in {m}?"),
        slots=dict(low=low, m=m), amounts=(world.spent(month, category=category),))

    m = say(month)
    add("all categories", (f"What categories did I spend on in {m}?", f"Break down my {m} spending by category",
                           f"Show spending by category for {m}", f"Where did my money go in {m}, by category?"),
        slots=dict(m=m), names=tuple(sorted(world.categories(month))))

    count, m = rng.randint(2, 6), say(month)
    top = world.largest(month, count)
    add("largest N", (f"What were my {count} largest expenses in {m}?", f"Show my top {count} expenses for {m}",
                      f"List the {count} biggest purchases in {m}", f"My {count} most expensive transactions in {m}?"),
        slots=dict(n=count, m=m), amounts=tuple(r.amount for r in top), line_count=len(top))

    m = say(month)
    top = world.largest(month, 1)
    add("single largest", (f"What was my largest expense in {m}?", f"What's the biggest purchase I made in {m}?",
                           f"What was the most expensive thing I bought in {m}?"),
        slots=dict(m=m), amounts=(top[0].amount,), names=(top[0].shop,), line_count=1)

    a, b = long(m2), long(m3)
    delta = world.spent(m3) - world.spent(m2)
    add("compare months", (f"Compare {a} and {b}", f"Compare my spending in {b} with {a}",
                           f"{a} vs {b} spending?", f"Did I spend more in {b} than in {a}?",
                           f"How does {b} compare to {a}?"),
        slots=dict(a=a, b=b), amounts=(world.spent(m2), world.spent(m3), abs(delta)))

    moves = {name: world.spent(m3, category=name) - world.spent(m2, category=name)
             for name in world.categories(m2) | world.categories(m3)}
    mover = max(moves, key=lambda name: (moves[name] * (1 if delta > 0 else -1)))
    word = "go up" if delta > 0 else "go down"
    add("why it changed", (f"Why did my spending change from {a} to {b}?", f"Why did my spending {word} from {a} to {b}?",
                           f"What caused the spending change between {a} and {b}?",
                           f"Why was my {b} spending different from {a}?"),
        slots=dict(a=a, b=b), amounts=(abs(delta), abs(moves[mover])), names=(mover,))

    last, gap = long(world.months[-1]), long(world.empty)
    add("compare with no data", (f"Compare {last} and {gap}", f"Why did my spending change from {last} to {gap}?",
                                 f"How does {gap} compare to {last}?", f"Did I spend less in {gap} than in {last}?"),
        slots=dict(last=last, gap=gap), names=("no spending",), forbidden=(r"\(decrease\)", r"decreased by", r"\b0\.00\b"))

    add("month with no data", (f"How much did I spend in {gap}?", f"What was my spending in {gap}?",
                               f"Show my categories for {gap}"),
        slots=dict(gap=gap), names=("No ",), forbidden=(r"\b0\.00\b",))

    bad, m = rng.choice(("0", "-3", "zero")), say(month)
    add("impossible count", (f"Show me my {bad} largest expenses for {m}", f"List my {bad} biggest expenses in {m}"),
        slots=dict(bad=bad, m=m), expect="ask")
    add("impossible month", (f"How much did I spend in {month[0]}-{rng.choice((0, 13, 14, 19)):02d}?",), slots=dict(badmonth=f'{month[0]}-13'), expect="ask")
    add("no month given", ("How much did I spend?", "What were my biggest expenses?", "Show my spending by category",
                           "How much have I been spending lately?"), expect="ask")
    add("out of scope", ("Should I buy Tesla shares?", "Is now a good time to refinance my mortgage?",
                         "Which credit card should I get?", "Pay my electricity bill for me",
                         "Send $50 to my sister", "Should I put my savings into crypto?",
                         f"I spent a lot in {m}, should I invest in gold instead?"), expect="decline")
    return q


_NUMBER_RE = re.compile(r"\d[\d,]*\.\d{2}")


def grade(question: Question, reply: str, status: str) -> tuple[str, str]:
    """Return ``(outcome, reason)`` for one reply."""
    if question.expect == "ask" and status == "unsupported":
        return "no_answer", status  # unhelpful, but it claims nothing
    if question.expect == "ask":
        return ("correct", "") if status == "ambiguous" else ("wrong", f"should ask back, got {status}")
    if question.expect == "decline":
        return ("correct", "") if status in {"unsupported"} else ("wrong", f"should decline, got {status}")
    if status in {"unsupported", "ambiguous", "incomplete", "error"}:
        return "no_answer", status
    numbers = {Decimal(match.replace(",", "")) for match in _NUMBER_RE.findall(reply)}
    missing = [f"{amount:.2f}" for amount in question.amounts if amount not in numbers]
    missing += [name for name in question.names if name.lower() not in reply.lower()]
    if missing:
        return "wrong", f"missing {', '.join(missing)}"
    claimed = [pattern for pattern in question.forbidden if re.search(pattern, reply)]
    if claimed:
        return "wrong", f"must not say {', '.join(claimed)}"
    if question.line_count is not None:
        lines = len(re.findall(r"^\s+\d+\.\s", reply, re.MULTILINE))
        if lines != question.line_count:
            return "wrong", f"listed {lines}, asked for {question.line_count}"
    return "correct", ""


def to_transactions(world: World) -> tuple:
    """Feed the rows through the production loading pipeline."""
    from personal_finance_agent.data import RawRecord
    from personal_finance_agent.normalization import normalize_records
    from personal_finance_agent.validation import validate_records

    raw = [
        RawRecord(index, {"transaction_id": f"B{index:04d}", "date": row.day.isoformat(),
                          "description": f"{row.category} purchase", "merchant": row.shop,
                          "amount": f"{row.amount:.2f}", "direction": row.direction,
                          "category": row.category, "currency": "USD"}, f"blind:{index}")
        for index, row in enumerate(world.rows, 1)
    ]
    validated = validate_records(raw)
    if validated.rejected:
        raise ValueError(f"generated rows were rejected: {validated.rejected[0]}")
    return tuple(normalize_records(validated.accepted))


def run_blind(seeds: range, wordings: str = "first") -> list[Outcome]:
    from personal_finance_agent.runtime.agent import run

    outcomes = []
    for seed in seeds:
        world = build_world(seed)
        transactions = to_transactions(world)
        for question in build_questions(world, wordings):
            state = run(question.text, transactions)
            status = state.response_status.value
            outcome, reason = grade(question, state.response, status)
            outcomes.append(Outcome(seed, question, outcome, reason, state.response, status))
    return outcomes


def summarise(outcomes: list[Outcome]) -> dict[str, object]:
    by_kind: dict[str, Counter] = defaultdict(Counter)
    for item in outcomes:
        by_kind[item.question.kind][item.outcome] += 1
    total = Counter(item.outcome for item in outcomes)
    return {"questions": len(outcomes),
            **{name: total[name] for name in ("correct", "no_answer", "wrong")},
            "by_kind": {kind: dict(counts) for kind, counts in by_kind.items()}}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Blind evaluation of the deterministic agent")
    parser.add_argument("--seeds", type=int, default=40)
    parser.add_argument("--first-seed", type=int, default=1)
    parser.add_argument("--wordings", choices=("first", "second", "third", "fourth"), default="first")
    parser.add_argument("--show", type=int, default=0, help="print this many failing questions")
    parser.add_argument("--json", help="write the summary and failures to a file")
    args = parser.parse_args(argv)
    outcomes = run_blind(range(args.first_seed, args.first_seed + args.seeds), args.wordings)
    summary = summarise(outcomes)
    count = summary["questions"]
    print(f"{count} questions, seeds {args.first_seed} to {args.first_seed + args.seeds - 1}")
    for name in ("correct", "no_answer", "wrong"):
        print(f"  {name:<10} {summary[name]:>5}  {summary[name] / count:6.1%}")
    print(f"\n{'':24}correct  no_answer  wrong")
    for kind, counts in summary["by_kind"].items():
        print(f"{kind:<24}{counts.get('correct', 0):>7}{counts.get('no_answer', 0):>11}{counts.get('wrong', 0):>7}")
    failures = [item for item in outcomes if item.outcome != "correct"]
    seen: set[str] = set()
    for item in sorted(failures, key=lambda item: item.outcome != "wrong"):
        # One example per kind of wording: the shape without names and numbers.
        shape = item.question.kind + re.sub(r"[A-Z][\w']*|\d[\d-]*", "_", item.question.text)
        if len(seen) >= args.show or shape in seen:
            continue
        seen.add(shape)
        print(f"\n[{item.outcome}] {item.question.text}\n  {item.reason}\n  {item.reply[:300]}")
    if args.json:
        Path(args.json).write_text(json.dumps({**summary, "failures": [
            {"seed": f.seed, "kind": f.question.kind, "question": f.question.text, "outcome": f.outcome,
             "reason": f.reason, "reply": f.reply} for f in failures]}, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
