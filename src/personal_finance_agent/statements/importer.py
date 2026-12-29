"""Import a bank or card statement (PDF or text) into the canonical CSV format.

    lines = read_statement_lines("statement.pdf")     # pypdf, layout mode
    result = import_lines(lines, source_name="statement.pdf")
    if result.reconciliation.ok:
        result.write_csv("statement.csv")

Everything runs locally. PDF text extraction needs the optional ``pdf`` extra
(``pypdf``); text files need nothing. Scanned (image-only) PDFs have no text
layer and are reported as such; OCR is out of scope.
"""

from __future__ import annotations

import csv
import io
import logging
import re
from dataclasses import dataclass, replace
from pathlib import Path

from ..data import REQUIRED_COLUMNS
from ..models import Direction
from .parse import Line, StatementError, parse_lines
from .printed import has_hidden_copy, read_printed_pages
from .reconcile import Reconciliation, ReconciliationStatus, reconcile

__all__ = ["ImportResult", "import_lines", "import_statement", "read_statement_lines"]

INSTALMENT_NOTE = "converted to instalments"

_NOISE_PREFIX = re.compile(
    r"^(pos|card purchase|debit card( purchase)?|visa|mastercard|contactless|ach|"
    r"direct debit|standing order|dd|so|fpi|bp|purchase)\b[\s:*-]*",
    re.IGNORECASE,
)
_TRAILING_REF = re.compile(r"(\s+(ref|reference|auth|id)\b.*|\s+[x*#]+\d{2,}\b.*|\s+\d{6,})$", re.IGNORECASE)


def read_statement_lines(path: str | Path) -> list[Line]:
    """Text lines of a PDF (one list entry per printed line) or a text file."""
    source = Path(path)
    if not source.is_file():
        raise StatementError(f"file not found: {source}")
    if source.suffix.lower() != ".pdf":
        text = source.read_text(encoding="utf-8-sig")
        return _paginate(text.split("\f"))
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError as exc:
        raise StatementError(
            "reading PDFs needs the 'pdf' extra: uv sync --extra pdf "
            "(or pip install 'personal-finance-agent[pdf]')"
        ) from exc
    logging.getLogger("pypdf").setLevel(logging.ERROR)  # font warnings bury the report
    try:
        reader = PdfReader(str(source))
        if reader.is_encrypted:
            raise StatementError("the PDF is password-protected; save an unlocked copy first")
        pages = []
        hidden = [number for number, page in enumerate(reader.pages, 1) if has_hidden_copy(page)]
        printed = read_printed_pages(source, hidden) if hidden else {}
        for number, page in enumerate(reader.pages, 1):
            if number in printed:
                pages.append("\n".join(printed[number]))
                continue
            try:
                pages.append(page.extract_text(extraction_mode="layout") or "")
            except Exception:  # noqa: BLE001 - some pages break layout mode
                pages.append(page.extract_text() or "")
    except PdfReadError as exc:
        raise StatementError(f"could not read the PDF: {exc}") from exc
    if not any(page.strip() for page in pages):
        raise StatementError("the PDF has no text layer (probably a scan); OCR is not supported")
    lines = _paginate(pages)
    if hidden and _uses_rupee_font(reader):
        lines.insert(0, Line(1, 0, "Currency: INR"))  # the symbol is a font glyph, not text
    return lines


def _uses_rupee_font(reader) -> bool:
    for page in reader.pages:
        fonts = (page.get("/Resources") or {}).get("/Font") or {}
        if any("rupee" in str(font.get_object().get("/BaseFont", "")).lower() for font in fonts.values()):
            return True
    return False


def _paginate(pages: list[str]) -> list[Line]:
    return [
        Line(page_number, line_number, text)
        for page_number, page in enumerate(pages, 1)
        for line_number, text in enumerate(page.splitlines(), 1)
    ]


# Indian bank narrations: "UPI-NAME-vpa@bank-REF", "UPI/REF/NAME/...",
# "NEFT CR-IFSC-NAME-...", "ACH D-NAME-REF", "BIL/BPAY/NAME/REF", "POS 4166XXXXXX1234 NAME".
_RAIL = re.compile(r"(upi|neft|imps|rtgs|ach|nach|ecs|bil)\b(\s+(cr|dr|c|d))?\s*(?P<sep>[-/*])", re.IGNORECASE)
_RAIL_CODE = re.compile(r"(cr|dr|c|d|p2a|p2m|p2p|bpay|onl|inft|upi|mob|[a-z]{4}0[a-z0-9]{6}|[a-z]{3,6}\d{8,}|[x*\d\s]*\d[x*\d\s]*)",
                        re.IGNORECASE)
_POS_CARD = re.compile(r"pos\s+\d{4,6}[x*]+\d{4}\s+(?P<name>\S.*)", re.IGNORECASE)


def _rail_payee(description: str) -> str | None:
    """The payee named in an Indian payment-rail narration, if it is one."""
    text = " ".join(description.split())
    card = _POS_CARD.fullmatch(text)
    if card:
        return card.group("name")
    match = _RAIL.match(text)
    if not match:
        return None
    separators = r"\*" if match.group("sep") == "*" else r"[-/]"
    for part in re.split(separators, text[match.end():]):
        part = re.sub(r"\s+\d{6,}\b.*", "", part.strip())  # a reference-number column
        if part and "@" not in part and not _RAIL_CODE.fullmatch(part):
            return re.sub(r"\s+IN$", "", part)  # country code on card statements
    return None


def merchant_from_description(description: str) -> str:
    """Best-effort merchant name: drop card-network prefixes and trailing refs."""
    rail = _rail_payee(description)
    if rail:
        return rail
    cleaned = _TRAILING_REF.sub("", _NOISE_PREFIX.sub("", description.strip())).strip(" -*")
    return cleaned or description.strip()


@dataclass(slots=True)
class ImportResult:
    source: str
    reconciliation: Reconciliation
    currency: str
    rows: list[dict[str, str]]

    def to_csv(self) -> str:
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=list(REQUIRED_COLUMNS), lineterminator="\n")
        writer.writeheader()
        writer.writerows(self.rows)
        return buffer.getvalue()

    def write_csv(self, path: str | Path) -> Path:
        target = Path(path)
        target.write_text(self.to_csv(), encoding="utf-8")
        return target

    def report(self) -> dict[str, object]:
        """JSON-safe summary of what was found and whether it reconciles."""
        r = self.reconciliation

        def money(value):
            return None if value is None else str(value)

        return {
            "source": self.source,
            "status": r.status.value,
            "reconciled": r.ok,
            "account_type": r.account_type,
            "currency": self.currency,
            "date_order": r.date_order,
            "transactions": len(r.rows),
            "opening_balance": money(r.opening),
            "closing_balance": money(r.closing),
            "computed_closing_balance": money(r.computed_closing),
            "total_out": money(r.total_out),
            "total_in": money(r.total_in),
            "checks": [
                {"name": c.name, "passed": c.passed, "detail": c.detail, "page": c.page, "line": c.line}
                for c in r.checks
            ],
            "issues": list(r.issues),
            "notes": list(r.notes),
        }


_PRINCIPAL = re.compile(r"\bprincipal\b.*?\d+/\d+>?\s*(?P<shop>\S.*)", re.IGNORECASE)


def _set_aside_instalment_conversions(reconciliation: Reconciliation) -> None:
    """Count a purchase turned into instalments once, as it is billed.

    The bank charges the purchase, cancels it with an equal credit, and bills
    instalments ("Principal Amount Amortization - <1/12>SHOP"). Counting the
    purchase and the instalments would count the money twice, so the purchase
    and its credit are both marked as transfers. That needs an exact match:
    same payee, same amount, credit not earlier, and an instalment for that
    payee on the statement. Each credit cancels one purchase, with a note.
    """
    def key(text: str) -> str:
        return re.sub(r"[^a-z0-9]", "", text.lower())

    rows = reconciliation.rows
    shops = [key(m.group("shop")) for m in (_PRINCIPAL.search(r.description) for r in rows) if m]
    shops = [shop for shop in shops if len(shop) >= 4]
    for i, credit in enumerate(rows):
        payee = key(merchant_from_description(credit.description))
        if (credit.direction is not Direction.REFUND or not credit.amount
                or not any(payee.startswith(shop) for shop in shops)):
            continue
        for j, charge in enumerate(rows):
            if (charge.direction is Direction.EXPENSE and charge.amount == credit.amount
                    and charge.date <= credit.date
                    and key(merchant_from_description(charge.description)) == payee):
                rows[i] = replace(credit, direction=Direction.TRANSFER)
                rows[j] = replace(charge, direction=Direction.TRANSFER)
                reconciliation.notes.append(
                    f"{INSTALMENT_NOTE}: the purchase of {charge.amount} on page {charge.page} line {charge.line} "
                    f"({charge.description!r}) and the credit cancelling it are left out of spending; "
                    "the instalments, interest and tax billed are counted")
                break


def import_lines(lines: list[Line], *, source_name: str = "statement", currency: str | None = None,
                 date_order: str | None = None, year: int | None = None,
                 account_type: str | None = None) -> ImportResult:
    """Parse and reconcile statement lines; see :func:`import_statement`."""
    if date_order not in {None, "dmy", "mdy"}:
        raise ValueError("date_order must be 'dmy' or 'mdy'")
    if account_type not in {None, "bank", "card"}:
        raise ValueError("account_type must be 'bank' or 'card'")
    statement = parse_lines(lines)
    if not statement.rows:
        raise StatementError("no transaction rows found (rows must start with a date and end with an amount)")
    resolved_currency = (currency or statement.currency or "").upper()
    if not re.fullmatch(r"[A-Z]{3}", resolved_currency):
        raise StatementError("the statement does not state its currency; pass currency= (CLI: --currency)")

    reconciliation = reconcile(statement, date_order=date_order, year=year, account_type=account_type)
    if (account_type is None and reconciliation.account_type == "card"
            and reconciliation.status is ReconciliationStatus.FAILED):
        # Wording can mislead (a bank advertising its credit card). The printed
        # balances cannot: charges raise a card's balance and lower a bank's.
        as_bank = reconcile(statement, date_order=date_order, year=year, account_type="bank")
        if as_bank.status is ReconciliationStatus.RECONCILED:
            reconciliation = as_bank
    reconciliation.currency = resolved_currency
    if reconciliation.account_type == "card":
        _set_aside_instalment_conversions(reconciliation)
    reconciliation.notes.append("merchant names are derived from transaction descriptions")

    stem = re.sub(r"[^A-Za-z0-9]+", "-", Path(source_name).stem).strip("-") or "statement"
    rows = [
        {
            "transaction_id": f"{stem}-p{row.page}l{row.line}",
            "date": row.date.isoformat(),
            "description": row.description or "(no description)",
            "merchant": merchant_from_description(row.description),
            "amount": f"{row.amount:.2f}",
            "direction": row.direction.value,
            "category": "",
            "currency": resolved_currency,
        }
        for row in reconciliation.rows
    ]
    return ImportResult(source_name, reconciliation, resolved_currency, rows)


def import_statement(path: str | Path, *, currency: str | None = None, date_order: str | None = None,
                     year: int | None = None, account_type: str | None = None) -> ImportResult:
    """Read, parse and reconcile a statement file.

    ``currency`` (ISO code), ``date_order`` (``"dmy"``/``"mdy"``), ``year``
    (for dates printed without one) and ``account_type`` (``"bank"``/``"card"``)
    override what is detected from the statement.
    """
    lines = read_statement_lines(path)
    return import_lines(lines, source_name=Path(path).name, currency=currency,
                        date_order=date_order, year=year, account_type=account_type)
