"""Construct a provider-backed :class:`LLMClient` from a provider name.

Shared by the user CLI and the evaluation CLI so both pick the same default
models and pass options the same way. Adding a provider means adding one entry
to :data:`DEFAULT_MODELS` and one branch in :func:`create_llm_client`.
"""

from __future__ import annotations

from .client import LLMClient

__all__ = ["DEFAULT_MODELS", "PROVIDERS", "create_llm_client"]

DEFAULT_MODELS: dict[str, str] = {
    "ollama": "qwen3:1.7b",
    "gemini": "gemini-3.5-flash-lite",
}
PROVIDERS: tuple[str, ...] = tuple(DEFAULT_MODELS)


def create_llm_client(
    provider: str,
    *,
    model: str | None = None,
    base_url: str | None = None,
    timeout: float = 120.0,
) -> LLMClient:
    """Return a client for ``provider``, using its default model if none given.

    ``base_url`` applies to Ollama only; when omitted the adapter's own default
    (``http://localhost:11434``) is used. Construction does no network I/O.
    Raises ``ValueError`` for an unknown provider and lets adapter
    configuration errors (e.g. a missing Gemini API key) propagate.
    """
    if provider not in DEFAULT_MODELS:
        raise ValueError(f"unknown provider {provider!r}; choose from {', '.join(PROVIDERS)}")
    model = model or DEFAULT_MODELS[provider]
    if provider == "ollama":
        from .ollama import OllamaLLMClient

        options: dict[str, object] = {"model": model, "timeout": timeout}
        if base_url is not None:
            options["base_url"] = base_url
        return OllamaLLMClient(**options)
    from .gemini import GeminiLLMClient

    return GeminiLLMClient(model=model, timeout=timeout)
