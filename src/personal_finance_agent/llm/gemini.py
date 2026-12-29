"""Gemini-backed implementation of the provider-neutral LLMClient.

This adapter translates the provider-neutral ``LLMClient`` interface
(``llm/client.py``) into Google's Gemini API. It is a thin transport/protocol
adapter only: it does not execute tools, compute financial results, verify
evidence, or mutate agent state.

The adapter is built on the current supported Google Python SDK
(``google-genai``, imported as ``google.genai``) — the SDK that replaced the
legacy ``google-generativeai`` package and is now in general availability. It
uses the ``client.models.generate_content`` API with ``GenerateContentConfig``
for system instructions and tool/function declarations.

Provider/transport failures are mapped onto the provider-neutral error
hierarchy defined in ``llm/errors.py``.
"""

from __future__ import annotations

import json
import os
from typing import Any

from .client import LLMClient, validate_model_response
from .errors import (
    ContextLengthError,
    InvalidModelResponseError,
    LLMError,
    MalformedModelResponseError,
    ModelTimeoutError,
    ModelUnavailableError,
)
from .tool_definitions import ToolDefinition
from .types import ConversationTurn, LLMRequest, ModelMetadata, ModelResponse

__all__ = ["GeminiLLMClient"]

_DEFAULT_MODEL = "gemini-3.5-flash-lite"
_DEFAULT_TIMEOUT = 120.0
_ENV_API_KEY = "GEMINI_API_KEY"

# Phrases that, in a Gemini error body, indicate a context-length / token-limit
# problem rather than a generic bad request.
_CONTEXT_LENGTH_PHRASES = (
    "context",
    "token limit",
    "token length",
    "maximum input token",
    "max input token",
    "too long",
    "prompt too long",
    "exceeds the maximum",
    "payload too large",
)
class GeminiLLMClient(LLMClient):
    """Google Gemini-backed :class:`LLMClient`.

    The adapter is a thin transport layer. It proposes nothing, executes
    nothing, and verifies nothing. The deterministic Agent Runtime remains the
    control boundary.

    Provider-specific configuration lives entirely inside this client (nothing
    is added to ``LLMLoopConfig``).

    Parameters
    ----------
    model:
        Gemini model name, e.g. ``"gemini-3.5-flash-lite"``.
    api_key:
        Gemini API key. When ``None``, read from the ``GEMINI_API_KEY``
        environment variable. Never hardcoded and never written to disk.
    timeout:
        Per-request timeout in seconds. Defaults to 120s. The Gemini SDK
        expects whole seconds, so the value is rounded up to at least 1.
    system_instruction:
        Default system instruction used when the request does not supply one.
    generation_config:
        Optional Gemini ``GenerateContentConfig`` fields (``temperature``,
        ``top_p``, ``top_k``, ``max_output_tokens``, ...). Request-level system
        instructions, tools, and ``http_options`` always take precedence over
        values supplied here.
    safety_settings:
        Optional list of Gemini safety settings, forwarded verbatim.
    """

    def __init__(
        self,
        *,
        model: str = _DEFAULT_MODEL,
        api_key: str | None = None,
        timeout: float = _DEFAULT_TIMEOUT,
        system_instruction: str | None = None,
        generation_config: dict[str, object] | None = None,
        safety_settings: list[Any] | None = None,
    ) -> None:
        if not model or not isinstance(model, str):
            raise ValueError("model must be a non-empty string")

        self._model = model
        self._timeout = float(timeout)
        self._system_instruction = system_instruction
        self._generation_config = dict(generation_config) if generation_config else {}
        self._safety_settings = list(safety_settings) if safety_settings else []

        resolved_key = api_key or os.environ.get(_ENV_API_KEY)
        if not resolved_key:
            raise ModelUnavailableError(
                f"Gemini API key is not configured. Set the {_ENV_API_KEY} "
                "environment variable or pass api_key explicitly."
            )
        self._api_key = resolved_key

        self._genai: Any = None
        self._client: Any = None

    @property
    def model_identifier(self) -> str:
        """Stable identifier for observability, e.g. ``"gemini:gemini-3.5-flash-lite"``."""
        return f"gemini:{self._model}"

    def _ensure_client(self) -> Any:
        """Lazily construct the ``google.genai`` client (no network on setup).

        Uses an IPv4-only httpx transport to work around environments where
        IPv6 routing to Google's APIs is broken (the Gemini API server accepts
        IPv4 connections but IPv6 connections may stall on some networks).
        """
        if self._client is not None:
            return self._client
        try:
            import httpx

            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise ModelUnavailableError(
                "The google-genai package is not installed. "
                "Install the Gemini extra with: uv sync --extra gemini "
                "(or pip install 'personal-finance-agent[gemini]')"
            ) from exc
        self._genai = genai

        # Force IPv4-only HTTP transport to avoid IPv6 stalls on some networks.
        transport = httpx.HTTPTransport(local_address="0.0.0.0")
        httpx_client = httpx.Client(transport=transport, timeout=int(self._timeout))
        self._client = genai.Client(
            api_key=self._api_key,
            http_options=types.HttpOptions(httpx_client=httpx_client),
        )
        return self._client

    def complete(self, request: LLMRequest) -> ModelResponse:
        """Send one structured request to Gemini and return a structured response.

        The response is validated with :func:`validate_model_response` before
        being returned, so a malformed provider response never reaches the
        runtime as a valid result.
        """
        client = self._ensure_client()
        contents = self._build_contents(request)
        config = self._build_generation_config(request)

        try:
            response = client.models.generate_content(
                model=self._model,
                contents=contents,
                config=config,
            )
        except LLMError:
            raise
        except Exception as exc:
            raise self._map_exception(exc) from exc

        model_response = self._parse_response(response)
        validate_model_response(model_response)
        return model_response

    # ------------------------------------------------------------------
    # Request mapping (provider-neutral -> Gemini)
    # ------------------------------------------------------------------

    def _build_generation_config(self, request: LLMRequest) -> Any:
        """Map request context into a Gemini ``GenerateContentConfig``."""
        from google.genai import types

        system_instruction = self._system_instruction_text(request)

        kwargs: dict[str, Any] = dict(self._generation_config)
        if system_instruction:
            kwargs["system_instruction"] = system_instruction
        tools = self._build_tools(request.tool_definitions)
        if tools:
            kwargs["tools"] = tools
        if self._safety_settings:
            kwargs["safety_settings"] = list(self._safety_settings)
        kwargs["http_options"] = types.HttpOptions(
            timeout=max(1000, int(self._timeout * 1000))
        )
        return types.GenerateContentConfig(**kwargs)

    def _system_instruction_text(self, request: LLMRequest) -> str | None:
        """Resolve the effective system instruction.

        Gemini has no in-turn ``system`` role, so system-role conversation
        turns are folded into the (single) system instruction.
        """
        parts: list[str] = []
        explicit = request.system_instruction or self._system_instruction
        if explicit:
            parts.append(explicit)
        for turn in request.conversation:
            if turn.role == "system":
                parts.append(turn.content)
        return "\n\n".join(parts) if parts else None

    def _build_contents(self, request: LLMRequest) -> list[Any]:
        """Map conversation history + current turn to Gemini ``Content`` turns."""
        from google.genai import types

        contents: list[Any] = []
        for turn in request.conversation:
            if turn.role == "system":
                continue  # folded into the system instruction
            role = "model" if turn.role in ("assistant", "model") else "user"
            contents.append(
                types.Content(
                    role=role,
                    parts=[types.Part(text=turn.content)],
                )
            )
        contents.append(
            types.Content(
                role="user",
                parts=[types.Part(text=self._build_user_message(request))],
            )
        )
        return contents

    def _build_user_message(self, request: LLMRequest) -> str:
        """Build the current user message from the request and its context.

        Intentionally mirrors the Ollama adapter so both providers receive the
        same context for the controlled evaluation experiment.
        """
        parts = [request.user_request]

        context: dict[str, object] = {}
        if request.intent:
            context["intent"] = request.intent
        if request.observations:
            context["observations"] = [
                getattr(obs, "result", obs) for obs in request.observations
            ]
        if request.verification:
            context["verification"] = [
                self._verification_summary(rec) for rec in request.verification
            ]
        if request.state_summary:
            context["state"] = request.state_summary

        if context:
            parts.append(
                "\n\nContext:\n" + json.dumps(context, default=str, indent=2)
            )

        return "\n".join(parts)

    @staticmethod
    def _verification_summary(record: object) -> dict[str, object]:
        """Render one verification record or summary for model context.

        The runtime passes pre-summarised mappings (``action_name``,
        ``trust``, ``status``); individual verification records may also
        arrive as objects with attributes. Both are transmitted so the
        verification/state information required by the provider-neutral
        contract is preserved.
        """
        if isinstance(record, dict):
            return dict(record)
        return {
            "action": getattr(record, "action_name", None),
            "trust": getattr(record, "trust", None),
        }

    def _build_tools(
        self, tool_definitions: tuple[ToolDefinition, ...]
    ) -> list[Any]:
        """Map provider-neutral tool definitions to Gemini function declarations.

        Tool names, argument names, and argument semantics are preserved
        unchanged.
        """
        from google.genai import types

        declarations: list[Any] = []
        for definition in tool_definitions:
            properties: dict[str, Any] = {}
            required: list[str] = []
            for arg in definition.arguments:
                properties[arg.name] = types.Schema(
                    type=self._map_type(arg.type),
                    description=arg.description,
                )
                if arg.required:
                    required.append(arg.name)
            declarations.append(
                types.FunctionDeclaration(
                    name=definition.name,
                    description=definition.description,
                    parameters=types.Schema(
                        type=types.Type.OBJECT,
                        properties=properties,
                        required=required,
                    ),
                )
            )

        if not declarations:
            return []
        return [types.Tool(function_declarations=declarations)]

    @staticmethod
    def _map_type(provider_type: str) -> Any:
        """Map provider-neutral type strings to Gemini ``Type`` enums."""
        from google.genai import types

        mapping = {
            "Period": types.Type.STRING,
            "string": types.Type.STRING,
            "int": types.Type.INTEGER,
            "number": types.Type.NUMBER,
            "boolean": types.Type.BOOLEAN,
        }
        return mapping.get(provider_type, types.Type.STRING)

    # ------------------------------------------------------------------
    # Response mapping (Gemini -> provider-neutral)
    # ------------------------------------------------------------------

    def _parse_response(self, response: Any) -> ModelResponse:
        """Map a Gemini response to a provider-neutral response."""
        metadata = ModelMetadata(
            model_identifier=self.model_identifier,
            provider="gemini",
            usage=self._extract_usage(response),
            extra=self._extract_model_version(response),
        )

        candidates = getattr(response, "candidates", None)
        if not candidates:
            raise MalformedModelResponseError("Gemini response has no candidates")

        candidate = candidates[0]
        content = getattr(candidate, "content", None)
        if content is None:
            raise MalformedModelResponseError("Gemini candidate has no content")

        parts = getattr(content, "parts", None)
        if not parts:
            raise MalformedModelResponseError("Gemini candidate content has no parts")

        # Function/tool calls take precedence; take the first one.
        for part in parts:
            function_call = getattr(part, "function_call", None)
            if function_call is not None and getattr(function_call, "name", None):
                return ModelResponse.tool_call_request(
                    name=function_call.name,
                    arguments=self._function_call_arguments(function_call),
                    metadata=metadata,
                )

        # Otherwise join the (non-thought) text parts into a final response.
        text_parts = [
            part.text
            for part in parts
            if getattr(part, "text", None)
            and not getattr(part, "thought", False)
        ]
        if text_parts:
            content_text = "\n".join(text_parts).strip()
            if content_text:
                return ModelResponse.final_response(
                    content=content_text, metadata=metadata
                )

        raise InvalidModelResponseError(
            "Gemini response has neither function calls nor text content"
        )

    @classmethod
    def _function_call_arguments(cls, function_call: Any) -> dict[str, object]:
        """Convert Gemini function-call arguments to a structured mapping."""
        raw = getattr(function_call, "args", None) or {}
        if not isinstance(raw, dict):
            raise InvalidModelResponseError(
                "Gemini function call arguments must be a structured mapping"
            )
        return {
            str(key): cls._coerce_arg_value(value) for key, value in raw.items()
        }

    @classmethod
    def _coerce_arg_value(cls, value: Any) -> Any:
        """Defensively unwrap google-genai protobuf scalar wrappers.

        Current SDK releases deserialize function-call arguments to native
        Python values; this guard also handles the wrapper objects older
        releases used.
        """
        if isinstance(value, dict):
            return {key: cls._coerce_arg_value(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [cls._coerce_arg_value(item) for item in value]
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        scalar = getattr(value, "value", None)
        return scalar if scalar is not None else value

    @staticmethod
    def _extract_usage(response: Any) -> dict[str, object]:
        """Extract token usage metadata when Gemini provides it."""
        usage: dict[str, object] = {}
        usage_metadata = getattr(response, "usage_metadata", None)
        if usage_metadata is None:
            return usage
        for field in (
            "prompt_token_count",
            "candidates_token_count",
            "total_token_count",
            "thoughts_token_count",
            "cached_content_token_count",
            "tool_use_prompt_token_count",
        ):
            value = getattr(usage_metadata, field, None)
            if value is not None:
                usage[field] = value
        return usage

    @staticmethod
    def _extract_model_version(response: Any) -> dict[str, object]:
        """Record the model version reported by Gemini when available."""
        model_version = getattr(response, "model_version", None)
        if model_version:
            return {"model_version": model_version}
        return {}
# ------------------------------------------------------------------
    # Error mapping (Gemini SDK -> provider-neutral hierarchy)
    # ------------------------------------------------------------------

    def _map_exception(self, exc: Exception) -> LLMError:
        """Map a Gemini SDK exception to the provider-neutral error hierarchy."""
        import httpx

        try:
            from google.genai import errors as genai_errors
        except ImportError:  # pragma: no cover - google-genai requires httpx
            genai_errors = None

        if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
            return ModelTimeoutError(
                f"Gemini request timed out after {self._timeout:.0f}s"
            )
        if isinstance(exc, (httpx.TransportError, ConnectionError, OSError)):
            return ModelUnavailableError(
                f"could not reach the Gemini API: {exc}"
            )

        if genai_errors is not None and isinstance(exc, genai_errors.APIError):
            code = getattr(exc, "code", None) or 0
            detail = str(exc)
            lowered = detail.lower()

            if code in (400, 413) and _indicates_context_length(detail):
                return ContextLengthError(
                    f"Gemini rejected the request as too long: {exc}"
                )
            if code in (400, 401, 403) and "api key" in lowered:
                return ModelUnavailableError(
                    f"Gemini authentication failed: {exc}"
                )
            if code == 403:
                return ModelUnavailableError(
                    f"Gemini permission denied: {exc}"
                )
            if code == 404:
                return ModelUnavailableError(
                    f"Gemini model not found: {exc}"
                )
            if code == 429:
                return ModelUnavailableError(
                    f"Gemini rate limit or quota exceeded: {exc}"
                )
            if code == 408:
                return ModelTimeoutError(
                    f"Gemini request timed out after {self._timeout:.0f}s"
                )
            if isinstance(exc, genai_errors.ServerError):
                return ModelUnavailableError(
                    f"Gemini service unavailable: {exc}"
                )
            return ModelUnavailableError(f"Gemini API error: {exc}")

        return ModelUnavailableError(
            f"unexpected error calling Gemini: {exc}"
        )


def _indicates_context_length(detail: str) -> bool:
    """True when a Gemini error body clearly signals a context/token limit."""
    lowered = detail.lower()
    return any(phrase in lowered for phrase in _CONTEXT_LENGTH_PHRASES)