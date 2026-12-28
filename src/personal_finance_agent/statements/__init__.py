"""Statement import: PDF or text bank/card statements to verified transactions.

The pipeline is parse (what is printed) -> reconcile (which way money moved,
proven against the statement's own balances) -> canonical CSV rows, which
then go through the normal load/validate/normalize pipeline like any CSV.
See docs/12_statement_import.md.
"""

from .importer import ImportResult, import_lines, import_statement, read_statement_lines
from .parse import Line, StatementError
from .reconcile import Reconciliation, ReconciliationStatus

__all__ = [
    "ImportResult",
    "Line",
    "Reconciliation",
    "ReconciliationStatus",
    "StatementError",
    "import_lines",
    "import_statement",
    "read_statement_lines",
]
