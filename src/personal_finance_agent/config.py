"""Non-secret runtime configuration in one place.

Implements docs/06_implementation.md section 14 and docs/08 section 6:
explicit defaults suitable for local use, overridable by environment
variables, then by explicit arguments (the CLI passes its flags here).

==========================  ==========================  ==================
Environment variable        Field                       Default
==========================  ==========================  ==================
``PFA_CSV``                 ``csv_path``                bundled sample
``PFA_PROVIDER``            ``provider``                none (deterministic)
``PFA_MODEL``               ``model``                   provider default
``PFA_OLLAMA_URL``          ``ollama_base_url``         adapter default
``PFA_TIMEOUT``             ``timeout``                 120 (seconds)
``PFA_MAX_MODEL_STEPS``     ``max_model_steps``         6
``PFA_MAX_TOOL_CALLS``      ``max_tool_calls``          4
``PFA_LOG_LEVEL``           ``log_level``               WARNING
``PFA_LOG_FORMAT``          ``log_format``              text (or json)
``PFA_LOG_FILE``            ``log_file``                none
``PFA_LOG_REQUEST_TEXT``    ``log_request_text``        false
==========================  ==========================  ==================

Secrets are deliberately absent: provider adapters read their own keys (for
example ``GEMINI_API_KEY``) from the environment, so a config object can be
logged or stored with an execution record without exposing credentials.

In a checkout of the repository, commands first read ``.env`` in the project
folder (git-ignored) into the environment; see :func:`load_env_file`.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from typing import Any

__all__ = ["AppConfig", "ConfigError", "load_config", "load_env_file"]

_REPO = Path(__file__).resolve().parents[2]

_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off", ""}


class ConfigError(ValueError):
    """A configuration value is invalid; the message names the setting."""


@dataclass(frozen=True, slots=True)
class AppConfig:
    csv_path: str | None = None
    provider: str | None = None
    model: str | None = None
    ollama_base_url: str | None = None
    timeout: float = 120.0
    max_model_steps: int = 6
    max_tool_calls: int = 4
    log_level: str = "WARNING"
    log_format: str = "text"
    log_file: str | None = None
    log_request_text: bool = False

    def __post_init__(self) -> None:
        from .llm.factory import PROVIDERS

        if self.provider is not None and self.provider not in PROVIDERS:
            raise ConfigError(f"provider must be one of {', '.join(PROVIDERS)}; got {self.provider!r}")
        if self.timeout <= 0:
            raise ConfigError(f"timeout must be positive; got {self.timeout}")
        for name in ("max_model_steps", "max_tool_calls"):
            if getattr(self, name) < 1:
                raise ConfigError(f"{name} must be at least 1; got {getattr(self, name)}")
        if self.log_level.upper() not in _LOG_LEVELS:
            raise ConfigError(f"log_level must be one of {', '.join(sorted(_LOG_LEVELS))}; got {self.log_level!r}")
        object.__setattr__(self, "log_level", self.log_level.upper())
        if self.log_format not in {"text", "json"}:
            raise ConfigError(f"log_format must be 'text' or 'json'; got {self.log_format!r}")

    def llm_loop_config(self):
        """The DEC-023 loop budgets, with configured step and tool-call limits."""
        from .runtime.llm_loop import LLMLoopConfig

        return replace(LLMLoopConfig(), max_model_steps=self.max_model_steps,
                       max_tool_calls=self.max_tool_calls)

    def summary(self) -> dict[str, Any]:
        """Effective configuration for execution records (holds no secrets)."""
        return asdict(self)


_ENV = {
    "csv_path": "PFA_CSV",
    "provider": "PFA_PROVIDER",
    "model": "PFA_MODEL",
    "ollama_base_url": "PFA_OLLAMA_URL",
    "timeout": "PFA_TIMEOUT",
    "max_model_steps": "PFA_MAX_MODEL_STEPS",
    "max_tool_calls": "PFA_MAX_TOOL_CALLS",
    "log_level": "PFA_LOG_LEVEL",
    "log_format": "PFA_LOG_FORMAT",
    "log_file": "PFA_LOG_FILE",
    "log_request_text": "PFA_LOG_REQUEST_TEXT",
}
_TYPES = {f.name: f.type for f in fields(AppConfig)}


def _parse(name: str, raw: str) -> Any:
    kind = _TYPES[name]
    try:
        if kind == "float":
            return float(raw)
        if kind == "int":
            return int(raw)
    except ValueError:
        raise ConfigError(f"{_ENV[name]} must be a number; got {raw!r}") from None
    if kind == "bool":
        lowered = raw.strip().lower()
        if lowered in _TRUE:
            return True
        if lowered in _FALSE:
            return False
        raise ConfigError(f"{_ENV[name]} must be true or false; got {raw!r}")
    return raw or None


def load_env_file(path: Path | None = None) -> None:
    """Copy ``NAME=value`` lines from the project's ``.env`` into the environment.

    A filled-in value replaces one already set, so the project file wins over a
    global shell setting; an empty value is ignored. Only the repository's own
    file is read, never one in the current folder, which may not be trusted.
    Errors name the line number, never its text, because it may hold a key.
    """
    if path is None:
        if not (_REPO / "pyproject.toml").is_file():
            return  # installed package or skill, not a checkout
        path = _REPO / ".env"
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        return
    except (OSError, UnicodeDecodeError):
        raise ConfigError(".env could not be read as a text file") from None
    for number, line in enumerate(lines, start=1):
        line = line.strip().removeprefix("export ").strip()
        if not line or line.startswith("#"):
            continue
        name, equals, value = line.partition("=")
        name, value = name.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if not equals or not name.isidentifier() or "\0" in value:
            raise ConfigError(f".env line {number} must look like NAME=value")
        if value:
            os.environ[name] = value


def load_config(env: Mapping[str, str] | None = None, **overrides: Any) -> AppConfig:
    """Build the effective config: defaults < environment < ``overrides``.

    Overrides whose value is ``None`` are ignored, so CLI flags that were not
    given fall through to the environment and defaults.
    """
    env = os.environ if env is None else env
    values: dict[str, Any] = {}
    for name, variable in _ENV.items():
        if variable in env:
            values[name] = _parse(name, env[variable])
    unknown = set(overrides) - set(_TYPES)
    if unknown:
        raise TypeError(f"unknown config field(s): {', '.join(sorted(unknown))}")
    values.update({k: v for k, v in overrides.items() if v is not None})
    return AppConfig(**values)
