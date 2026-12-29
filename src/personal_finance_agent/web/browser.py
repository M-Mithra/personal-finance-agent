"""The web API without a server, for the online version of the page.

The online version runs this package inside the visitor's browser (Pyodide, in
a web worker). There is no socket there, so each request is handed to the same
handler that ``serve`` uses, over in-memory streams. The visitor's file never
leaves the browser. Model providers are off: they need a key or a local server.
"""

from __future__ import annotations

import io
from collections.abc import Mapping

from ..cli import load_transactions
from ..config import AppConfig
from .server import AppState, _Handler

__all__ = ["BrowserApp"]

_HOST = "page"


class _InMemoryHandler(_Handler):
    """One request read from bytes, one response written to bytes."""

    allowed_hosts = {_HOST}

    def __init__(self, raw: bytes, app: AppState) -> None:
        self.app = app
        self._raw = raw
        super().__init__(None, (_HOST, 0), None)  # type: ignore[arg-type]

    def setup(self) -> None:
        self.rfile = io.BytesIO(self._raw)  # type: ignore[assignment]
        self.wfile = io.BytesIO()  # type: ignore[assignment]

    def finish(self) -> None:
        pass  # keep the response readable


class BrowserApp:
    """Holds the visitor's data for as long as the page is open."""

    def __init__(self) -> None:
        self.state = AppState(AppConfig(), load_transactions(None), "Sample data", models=False)

    def handle(self, method: str, path: str, headers: Mapping[str, str], body: bytes) -> tuple[int, str]:
        """Answer one API request: (status, JSON text)."""
        sent = {**headers, "Host": _HOST, "Content-Length": str(len(body))}
        lines = [f"{method} {path} HTTP/1.0", *(f"{name}: {value}" for name, value in sent.items())]
        if any("\r" in line or "\n" in line for line in lines):
            raise ValueError("a request line or header contains a line break")
        raw = "\r\n".join(lines).encode("latin-1") + b"\r\n\r\n" + body
        response = _InMemoryHandler(raw, self.state).wfile.getvalue()  # type: ignore[attr-defined]
        head, _, text = response.partition(b"\r\n\r\n")
        return int(head.split(b" ", 2)[1]), text.decode("utf-8")
