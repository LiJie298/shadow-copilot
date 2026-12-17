"""Base abstractions and helpers for pluggable Shadow Copilot LLM providers."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class LLMMessage:
    role: str  # "system" | "user" | "assistant"
    content: str


@dataclass
class LLMResponse:
    text: str
    model: str
    provider: str
    reasoning: str = ""
    latency_ms: int = 0
    raw: dict[str, Any] = field(default_factory=dict)


class ProviderError(RuntimeError):
    """Raised when an LLM provider call fails or returns an invalid payload."""


def extract_json_object(raw: str) -> dict[str, Any] | None:
    """Extract the first valid JSON object from an LLM response (handles fenced code blocks)."""
    text = (raw or "").strip()
    if not text:
        return None
    # Strip <think>...</think> tags emitted by local reasoning models (e.g. DeepSeek-R1 on Ollama)
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE).strip()

    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    if fenced:
        candidate = fenced.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        candidate = text[start : end + 1] if (start >= 0 and end > start) else text
    try:
        obj = json.loads(candidate)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


class LLMProvider(ABC):
    """Abstract base interface for all Shadow Copilot LLM backends."""

    provider_name: str = "base"
    model: str = ""

    @property
    def display_name(self) -> str:
        label_map = {
            "deepseek": "DeepSeek",
            "openai": "OpenAI",
            "anthropic": "Claude",
            "gemini": "Gemini",
            "ollama": "Ollama",
            "lmstudio": "LM Studio",
            "openrouter": "OpenRouter",
            "openai_compat": "OpenAI API",
            "antigravity": "Antigravity",
        }
        return label_map.get(self.provider_name.lower(), self.provider_name)

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if credentials/endpoints required for this provider are present."""

    @abstractmethod
    def complete(
        self,
        messages: list[LLMMessage],
        *,
        json_mode: bool = False,
        temperature: float | None = None,
        max_tokens: int | None = None,
        timeout_seconds: int | None = None,
    ) -> LLMResponse:
        """Execute a chat completion and return a normalized LLMResponse."""

    def close(self) -> None:
        """Optional hook to clean up persistent session resources."""
        return None
