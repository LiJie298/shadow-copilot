"""Anthropic Messages API provider (Claude Haiku / Sonnet / Opus with optional extended thinking)."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any

from .base import LLMMessage, LLMProvider, LLMResponse, ProviderError


class AnthropicProvider(LLMProvider):
    """Zero-dependency client for Anthropic's `/v1/messages` endpoint."""

    def __init__(self, cfg: dict[str, Any]):
        self.provider_name = "anthropic"
        self.model = str(cfg.get("model", "claude-haiku-4-5") or "claude-haiku-4-5").strip()
        self.base_url = str(cfg.get("base_url", "https://api.anthropic.com") or "https://api.anthropic.com").strip().rstrip("/")
        self.api_key = str(cfg.get("api_key", "") or "").strip()
        self.api_version = str(cfg.get("anthropic_version", "2023-06-01") or "2023-06-01").strip()
        self.default_temperature = cfg.get("temperature", 0.25)
        self.default_max_tokens = int(cfg.get("max_tokens", 1024) or 1024)
        self.thinking_budget = int(cfg.get("thinking_budget_tokens", 0) or 0)
        self.default_timeout = int(cfg.get("timeout_seconds", 45) or 45)

    def is_configured(self) -> bool:
        return bool(self.model and self.api_key and not self.api_key.startswith("${"))

    def complete(
        self,
        messages: list[LLMMessage],
        *,
        json_mode: bool = False,
        temperature: float | None = None,
        max_tokens: int | None = None,
        timeout_seconds: int | None = None,
    ) -> LLMResponse:
        if not self.is_configured():
            raise ProviderError("Anthropic provider is not configured (missing ANTHROPIC_API_KEY).")

        system_parts: list[str] = []
        chat_msgs: list[dict[str, str]] = []
        for m in messages:
            if m.role == "system":
                system_parts.append(m.content)
            else:
                chat_msgs.append({"role": m.role, "content": m.content})
        if not chat_msgs:
            chat_msgs = [{"role": "user", "content": "Hello"}]

        tok_limit = int(max_tokens if max_tokens is not None else self.default_max_tokens)
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": chat_msgs,
            "max_tokens": tok_limit,
        }
        if system_parts:
            payload["system"] = "\n\n".join(system_parts)

        if self.thinking_budget > 0 and not json_mode:
            payload["thinking"] = {"type": "enabled", "budget_tokens": self.thinking_budget}
            if payload["max_tokens"] <= self.thinking_budget:
                payload["max_tokens"] = self.thinking_budget + 2048
        else:
            temp = self.default_temperature if temperature is None else temperature
            if temp is not None:
                payload["temperature"] = float(temp)

        endpoint = self.base_url if self.base_url.endswith("/v1/messages") else f"{self.base_url}/v1/messages"
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "x-api-key": self.api_key,
                "anthropic-version": self.api_version,
                "User-Agent": "ShadowCopilot/0.1",
            },
            method="POST",
        )
        timeout = int(timeout_seconds if timeout_seconds is not None else self.default_timeout)
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:400]
            raise ProviderError(f"Anthropic HTTP {exc.code}: {err_body}") from exc
        except urllib.error.URLError as exc:
            raise ProviderError(f"Anthropic connection error: {exc.reason}") from exc
        except (TimeoutError, json.JSONDecodeError) as exc:
            raise ProviderError(f"Anthropic error: {exc}") from exc

        text_chunks: list[str] = []
        thinking_chunks: list[str] = []
        for block in data.get("content") or []:
            if not isinstance(block, dict):
                continue
            btype = block.get("type")
            if btype == "text":
                text_chunks.append(str(block.get("text") or ""))
            elif btype == "thinking":
                thinking_chunks.append(str(block.get("thinking") or ""))

        return LLMResponse(
            text="\n".join(text_chunks).strip(),
            model=str(data.get("model") or self.model),
            provider=self.provider_name,
            reasoning="\n".join(thinking_chunks).strip(),
            latency_ms=int((time.time() - t0) * 1000),
            raw=data,
        )
