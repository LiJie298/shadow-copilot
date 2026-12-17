"""Google Gemini Developer REST API provider (zero external dependencies)."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any

from .base import LLMMessage, LLMProvider, LLMResponse, ProviderError


class GeminiProvider(LLMProvider):
    """Calls Gemini's `v1beta/models/<model>:generateContent` endpoint with header auth."""

    def __init__(self, cfg: dict[str, Any]):
        self.provider_name = "gemini"
        self.model = str(cfg.get("model", "gemini-2.5-flash") or "gemini-2.5-flash").strip()
        self.base_url = str(
            cfg.get("base_url", "https://generativelanguage.googleapis.com")
            or "https://generativelanguage.googleapis.com"
        ).strip().rstrip("/")
        self.api_key = str(cfg.get("api_key", "") or "").strip()
        self.default_temperature = cfg.get("temperature", 0.25)
        self.default_max_tokens = int(cfg.get("max_tokens", 1024) or 1024)
        self.default_timeout = int(cfg.get("timeout_seconds", 30) or 30)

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
            raise ProviderError("Gemini provider is not configured (missing GEMINI_API_KEY).")

        system_parts: list[str] = []
        contents: list[dict[str, Any]] = []
        for m in messages:
            if m.role == "system":
                system_parts.append(m.content)
            else:
                g_role = "model" if m.role == "assistant" else "user"
                contents.append({"role": g_role, "parts": [{"text": m.content}]})
        if not contents:
            contents = [{"role": "user", "parts": [{"text": "Hello"}]}]

        gen_cfg: dict[str, Any] = {
            "maxOutputTokens": int(max_tokens if max_tokens is not None else self.default_max_tokens),
        }
        temp = self.default_temperature if temperature is None else temperature
        if temp is not None:
            gen_cfg["temperature"] = float(temp)
        if json_mode:
            gen_cfg["responseMimeType"] = "application/json"

        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": gen_cfg,
        }
        if system_parts:
            payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}

        model_path = self.model if self.model.startswith("models/") else f"models/{self.model}"
        url = f"{self.base_url}/v1beta/{model_path}:generateContent"

        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": self.api_key,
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
            raise ProviderError(f"Gemini HTTP {exc.code}: {err_body}") from exc
        except urllib.error.URLError as exc:
            raise ProviderError(f"Gemini connection error: {exc.reason}") from exc
        except (TimeoutError, json.JSONDecodeError) as exc:
            raise ProviderError(f"Gemini error: {exc}") from exc

        candidates = data.get("candidates") or []
        if not candidates:
            raise ProviderError(f"Gemini returned no candidates: {str(data)[:240]}")

        parts = (candidates[0].get("content") or {}).get("parts") or []
        text_out = "\n".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)).strip()
        return LLMResponse(
            text=text_out,
            model=str(data.get("modelVersion") or self.model),
            provider=self.provider_name,
            latency_ms=int((time.time() - t0) * 1000),
            raw=data,
        )
