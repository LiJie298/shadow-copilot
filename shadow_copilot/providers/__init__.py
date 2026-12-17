"""Provider factory and automatic fallback wrapper for Shadow Copilot."""

from __future__ import annotations

from typing import Any

from .anthropic_provider import AnthropicProvider
from .antigravity_provider import AntigravityProvider
from .base import LLMMessage, LLMProvider, LLMResponse, ProviderError, extract_json_object
from .gemini_provider import GeminiProvider
from .openai_compat import OpenAICompatProvider

OPENAI_COMPAT_ALIASES = {
    "deepseek",
    "openai",
    "ollama",
    "lmstudio",
    "openrouter",
    "dashscope",
    "siliconflow",
    "vllm",
    "openai_compat",
    "openai-compatible",
}


class FallbackProvider(LLMProvider):
    """Wraps a primary provider + ordered fallback providers for quota/timeout resilience."""

    def __init__(self, providers: list[LLMProvider]):
        if not providers:
            raise ValueError("FallbackProvider requires at least one provider.")
        self.providers = providers
        self.provider_name = providers[0].provider_name
        self.model = providers[0].model

    @property
    def display_name(self) -> str:
        return self.providers[0].display_name

    def is_configured(self) -> bool:
        return any(p.is_configured() for p in self.providers)

    def complete(
        self,
        messages: list[LLMMessage],
        *,
        json_mode: bool = False,
        temperature: float | None = None,
        max_tokens: int | None = None,
        timeout_seconds: int | None = None,
    ) -> LLMResponse:
        errors: list[str] = []
        for provider in self.providers:
            if not provider.is_configured():
                errors.append(f"{provider.provider_name}/{provider.model}: not_configured")
                continue
            try:
                return provider.complete(
                    messages,
                    json_mode=json_mode,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    timeout_seconds=timeout_seconds,
                )
            except Exception as exc:
                errors.append(f"{provider.provider_name}/{provider.model}: {exc}")
        raise ProviderError("All configured LLM providers failed: " + " | ".join(errors))

    def close(self) -> None:
        for provider in self.providers:
            provider.close()


def create_single_provider(spec: dict[str, Any], *, reuse_session: bool = False) -> LLMProvider:
    kind = str(spec.get("provider", "deepseek") or "deepseek").strip().lower()
    if kind in OPENAI_COMPAT_ALIASES:
        return OpenAICompatProvider(spec)
    if kind in ("anthropic", "claude"):
        return AnthropicProvider(spec)
    if kind in ("gemini", "google"):
        return GeminiProvider(spec)
    if kind == "antigravity":
        return AntigravityProvider(spec, reuse_session=reuse_session)
    # Default unknown providers to OpenAI-compatible so custom gateways work seamlessly
    return OpenAICompatProvider(spec)


def build_provider(
    cfg: dict[str, Any],
    *,
    tier: str = "fast",
    reuse_session: bool = False,
) -> FallbackProvider:
    """Build a FallbackProvider for the requested tier ('fast' or 'deep')."""
    llm_cfg = cfg.get("llm", {})
    tier_cfg = dict(llm_cfg.get(tier) or llm_cfg.get("fast") or {})
    fallbacks = list(tier_cfg.get("fallbacks") or [])

    chain: list[LLMProvider] = [create_single_provider(tier_cfg, reuse_session=reuse_session)]
    for fb in fallbacks:
        if isinstance(fb, dict) and fb.get("model"):
            merged = {**tier_cfg, **fb}
            merged.pop("fallbacks", None)
            chain.append(create_single_provider(merged, reuse_session=reuse_session))
    return FallbackProvider(chain)


__all__ = [
    "AnthropicProvider",
    "AntigravityProvider",
    "FallbackProvider",
    "GeminiProvider",
    "LLMMessage",
    "LLMProvider",
    "LLMResponse",
    "OpenAICompatProvider",
    "ProviderError",
    "build_provider",
    "create_single_provider",
    "extract_json_object",
]
