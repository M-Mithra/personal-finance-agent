"""Generate the synthetic tax samples (deterministic; no real personal data).

Writes:

- ``data/sample/tax_india_transactions.csv``: one salaried Indian taxpayer's
  bank account for FY 2025-26 (April 2025 to March 2026), INR. It contains
  the things a CA looks for: salary credits, rent, 80C/80D/80CCD(1B)
  payments, savings and FD interest, a dividend, advance tax challans,
  home-loan EMIs, a donation, freelance receipts nobody declared, a large
  cash deposit and an overseas remittance.
- ``examples/tax/india_profile.json``: the Form 16 facts for the same person.
- ``examples/tax/india_ais.csv``: what the AIS / Form 26AS reports for them,
  including FD interest and a mutual-fund sale missing from the profile.
- ``examples/tax/us_profile.json`` (tax year 2025, matches the bundled
  ``data/sample/transactions.csv``) and ``examples/tax/uk_profile.json``.

Run from the repository root::

    python scripts/make_tax_samples.py
"""

from __future__ import annotations

import csv
import json
import random
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSV_PATH = ROOT / "data" / "sample" / "tax_india_transactions.csv"
EXAMPLES = ROOT / "examples" / "tax"
HEADER = ("transaction_id", "date", "description", "merchant", "amount", "direction", "category", "currency")
SEED = 20250401

FY_MONTHS = [(2025, m) for m in range(4, 13)] + [(2026, m) for m in range(1, 4)]


def india_rows() -> list[dict]:
    rng = random.Random(SEED)
    rows: list[dict] = []

    def add(day: date, description: str, merchant: str, amount: str, direction: str, category: str) -> None:
        rows.append({"date": day.isoformat(), "description": description, "merchant": merchant,
                     "amount": amount, "direction": direction, "category": category, "currency": "INR"})

    # One transaction before the year starts: must be ignored for FY 2025-26.
    add(date(2025, 3, 28), "NEFT SAL CR ACME TECH PVT LTD MAR25", "Acme Tech", "112000.00", "income", "Salary")
    for year, month in FY_MONTHS:
        add(date(year, month, 1), "NEFT SAL CR ACME TECH PVT LTD", "Acme Tech", "115500.00", "income", "Salary")
        add(date(year, month, 3), "Rent to landlord flat 302", "R. Sharma", "30000.00", "expense", "Housing")
        add(date(year, month, 5), "HDFC home loan EMI", "HDFC Ltd", "35000.00", "expense", "Loan")
        add(date(year, month, 10), "ELSS tax saver SIP", "Axis MF", "5000.00", "expense", "Investments")
        for _ in range(3):
            day = date(year, month, rng.randint(6, 27))
            add(day, "Groceries", rng.choice(["BigBasket", "DMart", "Reliance Fresh"]),
                f"{rng.randint(1200, 4800)}.00", "expense", "Groceries")
        add(date(year, month, rng.randint(12, 26)), "Dinner", rng.choice(["Toit", "Truffles", "Meghana"]),
            f"{rng.randint(900, 3200)}.00", "expense", "Dining")
        add(date(year, month, 18), "Electricity bill", "BESCOM", f"{rng.randint(1400, 2600)}.00", "expense",
            "Utilities")
        if month in (6, 9, 12, 3):
            add(date(year, month, 30 if month != 3 else 31), "SB INT CR quarterly", "Bank",
                {6: "2100.00", 9: "2350.00", 12: "2500.00", 3: "2800.00"}[month], "income", "Interest")
        if month in (5, 8, 11, 2):
            add(date(year, month, 20), "ATM cash withdrawal", "ATM", "10000.00", "expense", "Cash")
    extras = [
        (date(2025, 6, 12), "LIC premium policy 4471", "LIC of India", "25000.00", "expense", "Insurance"),
        (date(2025, 8, 9), "Star Health premium family floater", "Star Health", "22000.00", "expense", "Insurance"),
        (date(2025, 9, 25), "PPF deposit", "SBI PPF", "25000.00", "transfer", "Investments"),
        (date(2026, 3, 20), "PPF deposit", "SBI PPF", "50000.00", "transfer", "Investments"),
        (date(2026, 1, 15), "NPS contribution tier 1 PRAN", "NPS Trust", "50000.00", "transfer", "Investments"),
        (date(2025, 7, 22), "Dividend INFY final", "Infosys", "4200.00", "income", "Investments"),
        (date(2026, 3, 28), "FD interest credit", "Bank", "18000.00", "income", "Interest"),
        (date(2025, 12, 12), "Challan 280 advance tax", "Income Tax Dept", "20000.00", "expense", "Tax"),
        (date(2026, 3, 14), "Challan 280 advance tax", "Income Tax Dept", "15000.00", "expense", "Tax"),
        (date(2025, 10, 6), "Donation to Goonj", "Goonj", "10000.00", "expense", "Charity"),
        (date(2025, 7, 3), "UPWORK payout client invoice", "Upwork", "45000.00", "income", "Transfers"),
        (date(2025, 11, 4), "UPWORK payout client invoice", "Upwork", "45000.00", "income", "Transfers"),
        (date(2026, 2, 2), "UPWORK payout client invoice", "Upwork", "45000.00", "income", "Transfers"),
        (date(2025, 10, 17), "Cash deposit CDM", "Bank", "250000.00", "income", "Cash"),
        (date(2026, 1, 8), "Wise outward remittance tuition", "Wise", "800000.00", "transfer", "Transfers"),
        (date(2026, 2, 19), "School fees term 3", "DPS", "48000.00", "expense", "Education"),
    ]
    for item in extras:
        add(*item)
    rows.sort(key=lambda r: (r["date"], r["description"]))
    for index, row in enumerate(rows, start=1):
        row["transaction_id"] = f"IN{row['date'][:7].replace('-', '')}-{index:03d}"
    return rows


INDIA_PROFILE = {
    "name": "Synthetic taxpayer (sample)",
    "jurisdiction": "IN",
    "tax_year": "2025-26",
    "regime": "auto",
    "age": 34,
    "resident": True,
    "parents_senior": True,
    "salary": {"employer": "Acme Tech Pvt Ltd", "gross": 1800000, "basic": 720000, "hra_received": 288000,
               "professional_tax": 2500, "employee_retirement": 86400, "tax_withheld": 145000},
    "metro": True,
    "house_properties": [{"kind": "self_occupied", "loan_interest": 240000, "label": "Home (Bengaluru)"}],
    "deductions": {"80D_parents": 30000},
    "notes": "Bank-derived figures fill interest, dividends, 80C/80D/NPS, rent and advance tax.",
}

INDIA_AIS = [
    ("salary", "1800000", "145000", "Acme Tech Pvt Ltd (TAN BLRA12345B)", "26AS Part A", ""),
    ("interest_savings", "9750", "0", "State Bank of India", "AIS SFT-016", ""),
    ("interest_other", "24000", "2400", "State Bank of India (FD)", "26AS 194A", ""),
    ("dividends", "4200", "0", "Infosys Ltd", "AIS", ""),
    ("business", "135000", "13500", "Upwork Global (194J)", "26AS 194J", ""),
    ("securities_sale", "320000", "0", "CAMS (mutual fund redemption)", "AIS SFT-018", "2025-11-21"),
]

US_PROFILE = {
    "name": "Synthetic taxpayer (sample)",
    "jurisdiction": "US",
    "tax_year": "2025",
    "filing_status": "single",
    "age": 31,
    "salary": {"employer": "Acme Corp", "gross": 82000, "tax_withheld": 8900},
    "interest_savings": 420,
    "deductions": {"ira": 7000, "hsa": 2500, "salt": 4100, "charity": 600},
    "notes": "Matches data/sample/transactions.csv (Acme Corp salary).",
}

UK_PROFILE = {
    "name": "Synthetic taxpayer (sample)",
    "jurisdiction": "UK",
    "tax_year": "2026-27",
    "salary": {"employer": "Acme Ltd", "gross": 65000, "tax_withheld": 13432},
    "business": {"gross_receipts": 8000, "expenses": 1200, "nature": "freelance design"},
    "dividends": 2000,
    "interest_savings": 1400,
    "deductions": {"pension_relief_at_source": 2400, "gift_aid": 400},
}


def main() -> None:
    rows = india_rows()
    CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    with CSV_PATH.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=HEADER)
        writer.writeheader()
        writer.writerows(rows)
    EXAMPLES.mkdir(parents=True, exist_ok=True)
    for name, data in (("india_profile.json", INDIA_PROFILE), ("us_profile.json", US_PROFILE),
                       ("uk_profile.json", UK_PROFILE)):
        (EXAMPLES / name).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    with (EXAMPLES / "india_ais.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(("category", "amount", "tax_deducted", "source", "reference", "date"))
        writer.writerows(INDIA_AIS)
    print(f"wrote {CSV_PATH.relative_to(ROOT)} ({len(rows)} rows) and {EXAMPLES.relative_to(ROOT)}/")


if __name__ == "__main__":
    main()
