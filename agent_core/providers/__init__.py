"""LLM providers. Each one imports its vendor SDK, which is slow, so the classes are loaded on
first access instead of when this package is imported."""

import importlib

_LAZY = {
    "ClaudeProvider": ".claude",
    "GeminiProvider": ".gemini",
    "GroqProvider": ".groq_provider",
}

__all__ = list(_LAZY)


def __getattr__(name: str):
    if name in _LAZY:
        return getattr(importlib.import_module(_LAZY[name], __name__), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
