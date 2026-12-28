"""Tag bank transactions with their tax meaning.

A CA going through a client's bank statement marks each line that matters
for the return: interest and dividends to declare, premiums and
contributions that may be deductible, tax already paid, and things that
draw scrutiny (cash, foreign remittances, crypto). This module does that
pass deterministically with transparent rules: each tag records the rule
that fired and a confidence, and nothing is tagged on a guess.

``high`` confidence: the description/merchant matched a specific pattern and
the money moved in the expected direction. ``medium``: only the category
matched, or the pattern is broad; these are shown for confirmation and are
not folded into the computation automatically.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from ..models import Direction, Transaction

__all__ = ["TAGS", "TagRule", "TaggedTransaction", "classify_transactions", "tag_transaction"]

INFLOW = frozenset({Direction.INCOME, Direction.REFUND, Direction.TRANSFER, Direction.UNRESOLVED})
OUTFLOW = frozenset({Direction.EXPENSE, Direction.TRANSFER, Direction.UNRESOLVED})


@dataclass(frozen=True, slots=True)
class TagRule:
    tag: str
    pattern: str
    directions: frozenset[Direction]
    confidence: str = "high"
    categories: tuple[str, ...] = ()      # category-only match gives "medium"
    exclude: str | None = None
    jurisdictions: tuple[str, ...] = ()   # empty: all

    def regex(self) -> re.Pattern[str]:
        return _compiled(self.pattern)


_CACHE: dict[str, re.Pattern[str]] = {}


def _compiled(pattern: str) -> re.Pattern[str]:
    if pattern not in _CACHE:
        _CACHE[pattern] = re.compile(pattern, re.IGNORECASE)
    return _CACHE[pattern]


# Tag -> what it means, for reports.
TAGS: dict[str, str] = {
    "salary": "Salary credit (net of tax withheld)",
    "interest_savings": "Savings-account interest",
    "interest_other": "Deposit / bond interest",
    "dividend": "Dividend",
    "rent_received": "Rent received",
    "business_receipt": "Business / professional receipt",
    "tax_refund": "Income-tax refund (not income)",
    "tax_payment": "Income tax paid (advance / estimated / self-assessment)",
    "life_insurance": "Life-insurance premium",
    "health_insurance": "Health-insurance premium",
    "ppf": "PPF deposit",
    "elss": "ELSS / tax-saver fund",
    "nps": "NPS contribution",
    "tuition_fee": "Children's tuition fees",
    "home_loan_emi": "Home-loan EMI / mortgage payment",
    "education_loan": "Education / student-loan repayment",
    "donation": "Donation",
    "rent_paid": "Rent paid",
    "retirement": "Retirement / pension contribution",
    "hsa": "HSA contribution",
    "property_tax": "Property / municipal tax",
    "state_tax": "State / local income tax",
    "medical": "Medical expense",
    "cash_withdrawal": "Cash withdrawal",
    "cash_deposit": "Cash deposit",
    "foreign_remittance": "Foreign remittance",
    "crypto": "Crypto exchange transfer",
    "electricity": "Electricity bill",
}

# Order matters: the first matching rule wins, so specific rules come first.
RULES: tuple[TagRule, ...] = (
    TagRule("tax_refund", r"\b(tax refund|it refund|income ?tax refund|cpc refund|irs treas|treas 310|hmrc (repay|refund))",
            INFLOW),
    TagRule("tax_payment",
            r"\b(advance tax|self[- ]assessment tax|challan ?280|itns ?280|usataxpymt|eftps|irs (tax )?payment|"
            r"1040-?es|estimated tax|hmrc (self ?assess|sa\b|cumbernauld|shipley)|tin ?nsdl|e-?pay tax)",
            OUTFLOW),
    # Scrutiny tags before deduction tags: an overseas transfer "for tuition" is a
    # remittance (LRS/TCS), not an 80C tuition fee.
    TagRule("foreign_remittance", r"\b(remittance|wise|transferwise|swift|outward|forex|lrs|western union|remitly)\b",
            OUTFLOW | INFLOW),
    TagRule("crypto", r"\b(coinbase|binance|wazirx|coindcx|kraken|crypto)\b", OUTFLOW | INFLOW),
    TagRule("salary", r"\b(salary|payroll|sal cr|wages|pay ?slip|neft.*sal)\b", INFLOW,
            categories=("salary", "income:salary", "payroll")),
    TagRule("dividend", r"\b(dividend|div pay|ach.*div|\bdiv\b)", INFLOW, categories=("dividends", "dividend")),
    TagRule("interest_other", r"\b(fd|fixed deposit|term deposit|rd|recurring deposit|bond|cd)\b.*\b(int|interest)|"
                              r"\b(int|interest)\b.*\b(fd|fixed deposit|term deposit|bond)\b", INFLOW),
    TagRule("interest_savings", r"\b(interest|int\.? ?cr|int pd|sb int|savings int|int paid|credit interest)\b",
            INFLOW, categories=("interest",), exclude=r"\b(loan|emi|card)\b"),
    TagRule("rent_received", r"\brent\b", frozenset({Direction.INCOME}), categories=("rental income",)),
    TagRule("business_receipt",
            r"\b(invoice|inv[- ]?\d+|client|consult\w*|freelanc\w*|upwork|fiverr|toptal|stripe payout|"
            r"paypal payout|professional fee|retainer|1099)\b",
            frozenset({Direction.INCOME}), categories=("business income", "freelance")),
    TagRule("life_insurance", r"\b(lic|life insurance|term (plan|insurance)|hdfc life|icici pru\w*|max life|sbi life|"
                              r"tata aia|bajaj allianz life)\b", OUTFLOW, exclude=r"\bhealth\b"),
    TagRule("health_insurance", r"\b(health insurance|mediclaim|star health|care health|niva bupa|hdfc ergo|"
                                r"aditya birla health|medical insurance)\b", OUTFLOW),
    TagRule("ppf", r"\b(ppf|public provident)\b", OUTFLOW),
    TagRule("elss", r"\b(elss|tax ?saver)\b", OUTFLOW),
    TagRule("nps", r"\b(nps|national pension|pran)\b", OUTFLOW),
    TagRule("hsa", r"\b(hsa|health savings)\b", OUTFLOW, jurisdictions=("US",)),
    TagRule("retirement", r"\b(ira|roth|401\(?k\)?|sipp|pension contrib\w*|personal pension|nest pension|"
                          r"workplace pension)\b", OUTFLOW),
    TagRule("tuition_fee", r"\b(tuition|school fees?|college fees?)\b", OUTFLOW),
    TagRule("education_loan", r"\b(education loan|student loan|navient|nelnet|sallie mae|mohela|slc repayment)\b",
            OUTFLOW),
    TagRule("home_loan_emi", r"\b(home loan|housing loan|hl emi|mortgage)\b", OUTFLOW),
    TagRule("property_tax", r"\b(property tax|municipal tax|house tax)\b", OUTFLOW),
    TagRule("state_tax", r"\b(state (income )?tax|franchise tax board|dept of revenue|department of revenue)\b",
            OUTFLOW, jurisdictions=("US",)),
    TagRule("donation", r"\b(donation|donat\w*|charity|charitable|pm cares|gift aid|ngo|red cross|unicef|goonj|"
                        r"giveindia|cry foundation)\b", OUTFLOW),
    TagRule("rent_paid", r"\brent\b", frozenset({Direction.EXPENSE, Direction.UNRESOLVED}), categories=("rent",),
            exclude=r"\b(car|bike|equipment|tool|movie|video)\b"),
    TagRule("medical", r"\b(pharmacy|hospital|clinic|doctor|dental|dentist|medical|physician|diagnostic|"
                       r"apollo|medplus|cvs|walgreens)\b", OUTFLOW, confidence="medium",
            categories=("health", "medical", "healthcare"), exclude=r"\b(gym|fitness|yoga|spa)\b"),
    TagRule("electricity", r"\b(electricity|power bill|bescom|msedcl|tata power|adani electricity|bses|tneb|"
                           r"kseb|cesc|tsspdcl|uppcl)\b", OUTFLOW, jurisdictions=("IN",)),
    TagRule("cash_withdrawal", r"\b(atm|cash withdrawal|cash wdl|cwdr|cash w/d)\b", OUTFLOW),
    TagRule("cash_deposit", r"\b(cash deposit|cash dep|by cash|cdm)\b", INFLOW),
)


@dataclass(frozen=True, slots=True)
class TaggedTransaction:
    transaction_id: str
    date: object
    amount: Decimal
    currency: str
    direction: str
    description: str
    tag: str
    confidence: str
    rule: str

    def to_dict(self) -> dict[str, object]:
        return {
            "transaction_id": self.transaction_id, "date": str(self.date), "amount": str(self.amount),
            "currency": self.currency, "direction": self.direction, "description": self.description,
            "tag": self.tag, "meaning": TAGS[self.tag], "confidence": self.confidence, "rule": self.rule,
        }


def _text(transaction: Transaction) -> str:
    parts = [transaction.description, transaction.merchant or "", transaction.original_description or ""]
    return " ".join(p for p in parts if p)


def tag_transaction(transaction: Transaction, jurisdiction: str = "") -> TaggedTransaction | None:
    """The first rule that matches this transaction, or ``None``."""
    text = _text(transaction)
    category = (transaction.category or "").strip().lower()
    for rule in RULES:
        if rule.jurisdictions and jurisdiction.upper() not in rule.jurisdictions:
            continue
        if transaction.direction not in rule.directions:
            continue
        if rule.exclude and _compiled(rule.exclude).search(text):
            continue
        if rule.regex().search(text):
            confidence, how = rule.confidence, "description"
        elif category and category in rule.categories:
            confidence, how = "medium", "category"
        else:
            continue
        return TaggedTransaction(
            transaction_id=transaction.transaction_id, date=transaction.date, amount=transaction.amount,
            currency=transaction.currency, direction=transaction.direction.value,
            description=transaction.description, tag=rule.tag, confidence=confidence,
            rule=f"{rule.tag} ({how} match)",
        )
    return None


@dataclass(slots=True)
class Classification:
    tagged: list[TaggedTransaction] = field(default_factory=list)
    untagged_count: int = 0

    def by_tag(self, tag: str, *, min_confidence: str = "medium") -> list[TaggedTransaction]:
        allowed = {"high"} if min_confidence == "high" else {"high", "medium"}
        return [t for t in self.tagged if t.tag == tag and t.confidence in allowed]

    def totals(self) -> dict[str, Decimal]:
        result: dict[str, Decimal] = {}
        for item in self.tagged:
            result[item.tag] = result.get(item.tag, Decimal(0)) + item.amount
        return result

    def to_dict(self) -> dict[str, object]:
        return {
            "tagged": [t.to_dict() for t in self.tagged],
            "untagged_count": self.untagged_count,
            "totals": {tag: str(amount) for tag, amount in sorted(self.totals().items())},
        }


def classify_transactions(transactions: Iterable[Transaction], jurisdiction: str = "") -> Classification:
    result = Classification()
    for transaction in transactions:
        tagged = tag_transaction(transaction, jurisdiction)
        if tagged is None:
            result.untagged_count += 1
        else:
            result.tagged.append(tagged)
    return result


def ids(items: Sequence[TaggedTransaction]) -> tuple[str, ...]:
    return tuple(item.transaction_id for item in items)
