"""Tests for multi-provider LLM routing, JSON extraction, and automatic fallback."""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from shadow_copilot.config import build_preset_config
from shadow_copilot.providers import (
    AnthropicProvider,
    FallbackProvider,
    GeminiProvider,
    LLMMessage,
    LLMProvider,
    LLMResponse,
    OpenAICompatProvider,
    ProviderError,
    build_provider,
    extract_json_object,
)


class _DummyHTTPResponse:
    def __init__(self, payload: dict):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class _FailingProvider(LLMProvider):
    provider_name = "primary_mock"
    model = "mock-primary"

    def is_configured(self) -> bool:
        return True

    def complete(self, messages, **_kwargs) -> LLMResponse:
        raise ProviderError("HTTP 429 rate limited")


class _SuccessProvider(LLMProvider):
    provider_name = "fallback_mock"
    model = "mock-fallback"

    def is_configured(self) -> bool:
        return True

    def complete(self, messages, **_kwargs) -> LLMResponse:
        return LLMResponse(text='{"show": true}', model=self.model, provider=self.provider_name)


class TestProviders(unittest.TestCase):
    def test_extract_json_strips_think_and_fences(self) -> None:
        raw = "<think>reasoning step</think>\n```json\n{\"show\": true, \"task_label\": \"Speedup\"}\n```"
        parsed = extract_json_object(raw)
        self.assertEqual(parsed, {"show": True, "task_label": "Speedup"})

    def test_presets_build_all_providers(self) -> None:
        for name in ("deepseek", "openai", "anthropic", "gemini", "ollama", "antigravity"):
            cfg = build_preset_config(provider=name)
            fast = build_provider(cfg, tier="fast")
            deep = build_provider(cfg, tier="deep")
            self.assertEqual(fast.provider_name, name)
            self.assertEqual(deep.provider_name, name)

    def test_ollama_configured_without_api_key(self) -> None:
        p = OpenAICompatProvider({"provider": "ollama", "model": "qwen2.5:7b", "base_url": "http://localhost:11434/v1"})
        self.assertTrue(p.is_configured())

    @patch("urllib.request.urlopen")
    def test_deepseek_openai_compat_call(self, mock_open) -> None:
        mock_open.return_value = _DummyHTTPResponse(
            {
                "model": "deepseek-chat",
                "choices": [{"message": {"content": '{"show": true}', "reasoning_content": "thought"}}],
            }
        )
        p = OpenAICompatProvider(
            {"provider": "deepseek", "model": "deepseek-chat", "api_key": "test-dummy-key"}
        )
        resp = p.complete([LLMMessage("user", "hi")], json_mode=True)
        self.assertEqual(resp.text, '{"show": true}')
        self.assertEqual(resp.reasoning, "thought")
        self.assertEqual(resp.model, "deepseek-chat")

    @patch("urllib.request.urlopen")
    def test_anthropic_provider_call(self, mock_open) -> None:
        mock_open.return_value = _DummyHTTPResponse(
            {
                "model": "claude-opus-4-6",
                "content": [
                    {"type": "thinking", "thinking": "deep analysis"},
                    {"type": "text", "text": "# Verdict\nLooks solid."},
                ],
            }
        )
        p = AnthropicProvider({"model": "claude-opus-4-6", "api_key": "test-dummy-key", "thinking_budget_tokens": 2000})
        resp = p.complete([LLMMessage("system", "sys"), LLMMessage("user", "hi")])
        self.assertIn("Verdict", resp.text)
        self.assertEqual(resp.reasoning, "deep analysis")

    @patch("urllib.request.urlopen")
    def test_gemini_provider_call(self, mock_open) -> None:
        mock_open.return_value = _DummyHTTPResponse(
            {
                "modelVersion": "gemini-2.5-flash",
                "candidates": [{"content": {"parts": [{"text": '{"show": true}'}]}}],
            }
        )
        p = GeminiProvider({"model": "gemini-2.5-flash", "api_key": "test-dummy-key"})
        resp = p.complete([LLMMessage("system", "sys"), LLMMessage("user", "hi")], json_mode=True)
        self.assertEqual(resp.text, '{"show": true}')
        req_arg = mock_open.call_args[0][0]
        self.assertEqual(req_arg.get_header("X-goog-api-key"), "test-dummy-key")

    def test_fallback_provider_recovers_on_429(self) -> None:
        fb = FallbackProvider([_FailingProvider(), _SuccessProvider()])
        resp = fb.complete([LLMMessage("user", "test")])
        self.assertEqual(resp.provider, "fallback_mock")
        self.assertEqual(resp.text, '{"show": true}')


if __name__ == "__main__":
    unittest.main()
