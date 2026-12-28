"""Read a statement page as it is printed, when its text cannot be trusted.

Some banks put an invisible second copy of the text in the PDF whose amounts
differ from the printed ones, so that copying from the file gives wrong
numbers. :func:`has_hidden_copy` detects that. :func:`read_printed_pages` then
reads what a person sees, using the text recognition built into macOS (Vision,
through ``swift`` from the Command Line Tools). It runs on this computer and
uploads nothing. Recognition can misread a digit, so the result still has to
reconcile with the statement's own balances like any other.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from .parse import StatementError

__all__ = ["available", "has_hidden_copy", "layout_lines", "read_printed_pages"]

_DATE = re.compile(r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b|\d{1,2}[ -][A-Za-z]{3,9}[ -]\d{2,4}\b")
# A currency sign is often recognised as some other single character. A sign
# read as a digit stays, and then the balances don't reconcile.
_SYMBOL = re.compile(r"^[^\d\s(+\-.,]\s?(?=\d[\d,]*\.\d{2}(\s?CR)?$)")
_INVISIBLE = 3          # PDF text rendering mode: neither filled nor stroked
_CELL = 4.0             # points per character column
_TIMEOUT_SECONDS = 120

_SWIFT = """
import Foundation
import PDFKit
import Vision
let args = CommandLine.arguments
guard let doc = PDFDocument(url: URL(fileURLWithPath: args[1])) else { exit(2) }
var out: [[String: Any]] = []
for number in args[2].split(separator: ",").compactMap({ Int($0) }) {
  guard let page = doc.page(at: number - 1) else { exit(3) }
  let b = page.bounds(for: .mediaBox), s: CGFloat = 4
  guard let ctx = CGContext(data: nil, width: Int(b.width * s), height: Int(b.height * s), bitsPerComponent: 8,
    bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
    bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { exit(4) }
  ctx.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
  ctx.fill(CGRect(x: 0, y: 0, width: b.width * s, height: b.height * s))
  ctx.scaleBy(x: s, y: s)
  page.draw(with: .mediaBox, to: ctx)
  guard let image = ctx.makeImage() else { exit(5) }
  let request = VNRecognizeTextRequest()
  request.recognitionLevel = .accurate
  request.usesLanguageCorrection = false
  try VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
  for found in request.results ?? [] {
    guard let best = found.topCandidates(1).first else { continue }
    let q = found.boundingBox
    out.append(["page": number, "x": q.minX * b.width, "x2": q.maxX * b.width,
                "y": q.midY * b.height, "text": best.string])
  }
}
FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: out))
"""


def has_hidden_copy(page: Any) -> bool:
    """Whether dated rows are present both visibly and as invisible text.

    A scan with an ordinary recognised-text layer has only invisible text and
    is not affected.
    """
    mode = 0
    stack: list[int] = []
    dated = {True: 0, False: 0}

    def before(operator: bytes, operands: list[Any], _cm: Any, _tm: Any) -> None:
        nonlocal mode
        if operator == b"Tr":
            mode = int(operands[0])
        elif operator == b"q":
            stack.append(mode)
        elif operator == b"Q" and stack:
            mode = stack.pop()

    def text(value: str, *_rest: Any) -> None:
        if _DATE.match(value.strip()):
            dated[mode == _INVISIBLE] += 1

    page.extract_text(visitor_operand_before=before, visitor_text=text)
    return dated[True] > 0 and dated[False] > 0


def available() -> bool:
    return sys.platform == "darwin" and shutil.which("swift") is not None


def read_printed_pages(path: Path, pages: list[int]) -> dict[int, list[str]]:
    """Recognised text lines for the given 1-based pages."""
    if not available():
        raise StatementError(
            "this PDF hides a second copy of its text, and the hidden amounts may differ from the printed "
            "ones, so its text cannot be trusted. Reading the printed page instead needs macOS with the "
            "Command Line Tools; otherwise use a CSV or Excel export from the bank"
        )
    with tempfile.TemporaryDirectory() as folder:
        script = Path(folder) / "read_page.swift"
        script.write_text(_SWIFT, encoding="utf-8")
        try:
            done = subprocess.run(
                ["swift", str(script), str(path.resolve()), ",".join(map(str, pages))],
                capture_output=True, timeout=_TIMEOUT_SECONDS, check=True)
            found = json.loads(done.stdout)
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            raise StatementError("this PDF's text cannot be trusted, and reading the printed page with the "
                                 "Mac's text recognition failed; use a CSV export from the bank") from exc
    return {page: layout_lines([item for item in found if item["page"] == page]) for page in pages}


def layout_lines(items: list[dict[str, Any]]) -> list[str]:
    """Lay recognised fragments out as text lines, keeping column spacing.

    When the transactions sit to the right of a side panel, the panel is read
    first, as separate lines, so that it does not run into the rows.
    """
    dated = [item["x"] for item in items if _DATE.match(item["text"].strip())]
    edge = min(dated) - 3 if dated else 0.0
    panel = [item for item in items if item["x"] < edge]
    return _rows(panel) + _rows([item for item in items if item["x"] >= edge])


def _rows(items: list[dict[str, Any]]) -> list[str]:
    grouped: list[list[dict[str, Any]]] = []
    for item in sorted(items, key=lambda i: -i["y"]):
        if grouped and abs(grouped[-1][0]["y"] - item["y"]) <= 3.5:
            grouped[-1].append(item)
        else:
            grouped.append([item])
    lines = []
    for group in grouped:
        line = ""
        for item in sorted(group, key=lambda i: i["x"]):
            text = _SYMBOL.sub("", item["text"].strip())
            # Right edges line up in amount columns, so place by right edge.
            start = max(round(item["x2"] / _CELL) - len(text), len(line) + 2 if line else 0)
            line = line.ljust(start) + text
        lines.append(line)
    return lines
