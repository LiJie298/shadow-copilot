"""Universal OpenAI-compatible HTTP client (DeepSeek, OpenAI, Ollama, LM Studio, OpenRouter, etc.)."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any

from .base import LLMMessage, LLMProvider, LLMResponse, ProviderError

DEFAULT_BASE_URLS = {
    "deepseek": "https://api.deepseek.com/v1",
    "openai": "https://api.openai.com/v1",
    "ollama": "http://localhost:11434/v1",
    "lmstudio": "http://localhost:1234/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "dashscope": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "siliconflow": "https://api.siliconflow.cn/v1",
}

LOCAL_PROVIDERS = {"ollama", "lmstudio"}


class OpenAICompatProvider(LLMProvider):
    """Zero-dependency OpenAI `/chat/completions` client using Python's stdlib `urllib`."""

    def __init__(self, cfg: dict[str, Any]):
        self.provider_name = str(cfg.get("provider", "openai_compat") or "openai_compat").strip().lower()
        self.model = str(cfg.get("model", "") or "").strip()
        default_url = DEFAULT_BASE_URLS.get(self.provider_name, "https://api.openai.com/v1")
        self.base_url = str(cfg.get("base_url", "") or default_url).strip().rstrip("/")
        self.api_key = str(cfg.get("api_key", "") or "").strip()
        self.default_temperature = cfg.get("temperature", 0.25)
        self.default_max_tokens = int(cfg.get("max_tokens", 1024) or 1024)
        self.default_timeout = int(cfg.get("timeout_seconds", 30) or 30)
        self.extra_headers = dict(cfg.get("headers", {}) or {})

    def is_configured(self) -> bool:
        if not self.model or not self.base_url:
            return False
        if self.provider_name in LOCAL_PROVIDERS or "localhost" in self.base_url or "127.0.0.1" in self.base_url:
            return True
        return bool(self.api_key and not self.api_key.startswith("${"))

    def _is_openai_reasoning_model(self) -> bool:
        m = self.model.lower()
        return self.provider_name == "openai" and (
            m.startswith("o1") or m.startswith("o3") or m.startswith("o4") or m.startswith("gpt-5")
        )

    def _is_deepseek_reasoner(self) -> bool:
        return "deepseek-reasoner" in self.model.lower()

    def _endpoint_url(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        return f"{self.base_url}/chat/completions"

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
            raise ProviderError(f"Provider '{self.provider_name}' is not configured (missing model or API key).")

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": False,
        }

        tok_limit = int(max_tokens if max_tokens is not None else self.default_max_tokens)
        if self._is_openai_reasoning_model():
            payload["max_completion_tokens"] = tok_limit
        else:
            payload["max_tokens"] = tok_limit
            temp = self.default_temperature if temperature is None else temperature
            if temp is not None and not self._is_deepseek_reasoner():
                payload["temperature"] = float(temp)

        if json_mode and not self._is_deepseek_reasoner():
            payload["response_format"] = {"type": "json_object"}

        headers = {
            "Content-Type": "application/json",
            "User-Agent": "ShadowCopilot/0.1",
            **self.extra_headers,
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        req = urllib.request.Request(
            self._endpoint_url(),
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        timeout = int(timeout_seconds if timeout_seconds is not None else self.default_timeout)
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw_body = resp.read().decode("utf-8", errors="replace")
                data = json.loads(raw_body)
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:400]
            raise ProviderError(f"{self.provider_name} HTTP {exc.code}: {err_body}") from exc
        except urllib.error.URLError as exc:
            raise ProviderError(f"{self.provider_name} connection error: {exc.reason}") from exc
        except (TimeoutError, json.JSONDecodeError) as exc:
            raise ProviderError(f"{self.provider_name} error: {exc}") from exc

        choices = data.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            raise ProviderError(f"{self.provider_name} returned no choices: {str(data)[:240]}")

        msg = choices[0].get("message") or {}
        content = str(msg.get("content") or "").strip()
        reasoning = str(msg.get("reasoning_content") or "").strip()
        used_model = str(data.get("model") or self.model)

        return LLMResponse(
            text=content,
            model=used_model,
            provider=self.provider_name,
            reasoning=reasoning,
            latency_ms=int((time.time() - t0) * 1000),
            raw=data,
        )
