"""Execution identifiers, structured events, and privacy-safe logging.

Implements the MVP observability design (docs/06_implementation.md section 17,
docs/08_deployment_and_operations.md section 11): Python ``logging`` plus
explicit execution events, with no tracing platform.

Every trajectory entry recorded on an :class:`AgentState` is also emitted as an
event on the ``personal_finance_agent.events`` logger, tagged with the
execution id. :func:`track_execution` wraps one agent run: it times it, turns
an unexpected exception into a categorized ERROR outcome instead of a crash,
and emits a final ``execution_completed`` summary.

Privacy (docs/08 section 18): events carry stages, tool names, periods,
statuses, counts and timing. The user's request text is replaced with
``[request]`` unless explicitly enabled, response text is never logged, and no
secrets are held here. Nothing is emitted unless logging is configured at INFO
or below, so the default CLI output is unchanged.
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
import sys
import time
import uuid
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator, TextIO

if TYPE_CHECKING:  # pragma: no cover
    from .runtime.state import AgentState, TrajectoryEntry

__all__ = [
    "EVENT_LOGGER_NAME",
    "JsonLinesFormatter",
    "TextEventFormatter",
    "configure_logging",
    "emit_event",
    "emit_trajectory_entry",
    "execution_summary",
    "new_execution_id",
    "reset_logging",
    "track_execution",
]

EVENT_LOGGER_NAME = "personal_finance_agent.events"
_event_logger = logging.getLogger(EVENT_LOGGER_NAME)
_REDACTED_REQUEST = "[request]"
# Marks handlers installed by configure_logging so reconfiguring replaces them.
_HANDLER_TAG = "_pfa_handler"
_settings = {"include_request_text": False}


def new_execution_id() -> str:
    return uuid.uuid4().hex


def _redact(state: "AgentState", text: str) -> str:
    if _settings["include_request_text"] or not state.request:
        return text
    return text.replace(state.request, _REDACTED_REQUEST)


def emit_event(state: "AgentState", event: str, message: str, **data: Any) -> None:
    """Emit one structured event for ``state``'s execution, if logging is on."""
    if not _event_logger.isEnabledFor(logging.INFO):
        return
    payload = {
        "event": event,
        "execution_id": state.execution_id,
        "mode": state.execution_mode,
        **{key: _jsonable(value) for key, value in data.items()},
    }
    _event_logger.info(_redact(state, message), extra={"pfa_event": payload})


def emit_trajectory_entry(state: "AgentState", entry: "TrajectoryEntry") -> None:
    """Emit a trajectory entry as an event (called by ``AgentState.record``)."""
    emit_event(state, entry.stage.value, entry.description, **entry.data)


def execution_summary(state: "AgentState") -> dict[str, Any]:
    """Outcome metrics for one execution: safe to log, store, or display."""
    trust_counts = Counter(record.trust for record in state.verification_records)
    return {
        "execution_id": state.execution_id,
        "mode": state.execution_mode,
        "status": state.response_status.value,
        "intent": state.intent.value,
        "intent_status": state.intent_status.value,
        "periods": [str(getattr(p, "label", p)) for p in state.periods],
        "tools": list(state.completed_actions),
        "verification": dict(trust_counts),
        "error_categories": sorted({record.category.value for record in state.error_records}),
        "error_count": len(state.error_records),
        "duration_ms": state.duration_ms,
        "model": state.model_identifier,
        "llm_steps": state.llm_steps_used,
        "tool_calls": state.tool_calls_used,
        "termination_reason": state.termination_reason,
    }


@contextmanager
def track_execution(state: "AgentState", mode: str,
                    config: dict[str, Any] | None = None) -> Iterator["AgentState"]:
    """Time one agent run, contain unexpected failures, emit a summary.

    An exception escaping the run is recorded as an ``unexpected`` error with
    a generic response (details go to the log, not the user) and is not
    re-raised, so callers always get an inspectable state back.
    """
    from .runtime.state import ErrorCategory, ResponseStatus

    state.execution_mode = mode
    state.started_at = _dt.datetime.now(_dt.timezone.utc).isoformat()
    emit_event(state, "execution_started", "execution started", config=config or {})
    started = time.perf_counter()
    try:
        yield state
    except Exception as exc:  # noqa: BLE001 - boundary: never crash the caller
        state.add_error(ErrorCategory.UNEXPECTED, f"unexpected {type(exc).__name__}")
        state.response_status = ResponseStatus.ERROR
        state.response = (
            "The request could not be completed because of an internal error. "
            f"Reference: {state.execution_id}"
        )
        logging.getLogger("personal_finance_agent").exception(
            "unexpected error in execution %s", state.execution_id
        )
    finally:
        state.duration_ms = round((time.perf_counter() - started) * 1000, 3)
        summary = execution_summary(state)
        emit_event(state, "execution_completed",
                   f"execution completed: {summary['status']}", **summary)


# --- logging configuration ---------------------------------------------------


def _jsonable(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    return str(getattr(value, "label", None) or value)


class JsonLinesFormatter(logging.Formatter):
    """One JSON object per line: timestamp, level, logger, message, event fields."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": _dt.datetime.fromtimestamp(record.created, _dt.timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        entry.update(getattr(record, "pfa_event", {}))
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


class TextEventFormatter(logging.Formatter):
    """Compact human-readable lines: ``[exec-id] event: message``."""

    def format(self, record: logging.LogRecord) -> str:
        event = getattr(record, "pfa_event", None)
        if event:
            line = f"[{event['execution_id'][:8]}] {event['event']}: {record.getMessage()}"
        else:
            line = f"{record.levelname.lower()}: {record.getMessage()}"
        if record.exc_info:
            line += "\n" + self.formatException(record.exc_info)
        return line


def configure_logging(
    level: str | int = "WARNING",
    *,
    log_format: str = "text",
    log_file: str | Path | None = None,
    include_request_text: bool = False,
    stream: TextIO | None = None,
) -> list[logging.Handler]:
    """Install (or replace) this package's log handlers.

    ``level``/``log_format`` apply to the console stream (stderr by default).
    ``log_file`` additionally writes every event at INFO as JSON lines,
    whatever the console level. Calling again replaces earlier handlers.
    """
    if log_format not in {"text", "json"}:
        raise ValueError(f"log_format must be 'text' or 'json', got {log_format!r}")
    _settings["include_request_text"] = include_request_text
    root = logging.getLogger("personal_finance_agent")
    for handler in [h for h in root.handlers if getattr(h, _HANDLER_TAG, False)]:
        root.removeHandler(handler)
        handler.close()

    console_level = logging.getLevelName(level.upper()) if isinstance(level, str) else level
    if not isinstance(console_level, int):
        raise ValueError(f"unknown log level {level!r}")
    console = logging.StreamHandler(stream or sys.stderr)
    console.setLevel(console_level)
    console.setFormatter(JsonLinesFormatter() if log_format == "json" else TextEventFormatter())
    handlers: list[logging.Handler] = [console]

    if log_file is not None:
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setLevel(logging.INFO)
        file_handler.setFormatter(JsonLinesFormatter())
        handlers.append(file_handler)

    for handler in handlers:
        setattr(handler, _HANDLER_TAG, True)
        root.addHandler(handler)
    root.setLevel(min(h.level for h in handlers))
    root.propagate = False
    return handlers


def reset_logging() -> None:
    """Remove handlers installed by :func:`configure_logging` (used by tests)."""
    _settings["include_request_text"] = False
    root = logging.getLogger("personal_finance_agent")
    for handler in [h for h in root.handlers if getattr(h, _HANDLER_TAG, False)]:
        root.removeHandler(handler)
        handler.close()
    root.setLevel(logging.NOTSET)
    root.propagate = True
