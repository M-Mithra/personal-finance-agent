"""Generate the committed sample statements under data/sample/.

All three are rendered from the synthetic sample transactions
(data/sample/transactions.csv); none contain real data.

    statement.pdf         bank statement, Money out | Money in | Balance, 3 pages
    card_statement.pdf    credit card statement (charges, a refund, a payment)
    statement_broken.pdf  the bank statement with one row removed, to show how a
                          failed reconciliation is reported

Usage::

    uv run python scripts/make_sample_statements.py [--out DIR]
"""

from __future__ import annotations

import argparse
from decimal import Decimal
from pathlib import Path

from personal_finance_agent.cli import load_transactions
from personal_finance_agent.synthetic_statement import card_flows, statement_pages, write_text_pdf

REPO = Path(__file__).resolve().parents[1]
BROKEN_PAGE, BROKEN_LINE = 0, 12  # 0-based page index and line removed in the broken sample


def build(out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    transactions = load_transactions(None).transactions
    bank = statement_pages(transactions, layout="columns", rows_per_page=25)
    card = statement_pages(rows=card_flows(transactions), opening=Decimal("350.00"),
                           account_type="card", layout="signed", rows_per_page=25,
                           title="Example Card Co. (synthetic sample - not a real statement)")
    broken = [list(page) for page in bank]
    del broken[BROKEN_PAGE][BROKEN_LINE]
    return [
        write_text_pdf(bank, out / "statement.pdf"),
        write_text_pdf(card, out / "card_statement.pdf"),
        write_text_pdf(broken, out / "statement_broken.pdf"),
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=REPO / "data" / "sample")
    for path in build(parser.parse_args().out):
        print(f"wrote {path} ({path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
