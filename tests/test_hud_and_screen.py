"""Tests for HUD click-only anti-replay, P0 shield, multi-provider HUD worker, and reflector."""

from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path

from shadow_copilot.config import build_preset_config
from shadow_copilot.hud.advisor import atomic_write_json, process_hud_cursor, read_json
from shadow_copilot.hud.worker import HudAIWorker
from shadow_copilot.privacy import PrivacyGuard
from shadow_copilot.providers import FallbackProvider, LLMProvider, LLMResponse
from shadow_copilot.reflector import run_reflection
from shadow_copilot.storage import ShadowStorage


class _MockFastProvider(LLMProvider):
    provider_name = "deepseek"
    model = "deepseek-chat"

    def is_configured(self) -> bool:
        return True

    def complete(self, messages, **_kwargs) -> LLMResponse:
        card = {
            "show": True,
            "kind": "insight",
            "task_label": "Diagnose Slow OCR Latency",
            "suggestion": "Parallelize multi-display capture and cap width to 1440px to cut latency under 700ms.",
            "options": [
                {"title": "Parallel fix", "copy_text": "Use Swift TaskGroup across displays with --cap-width 1440."},
                {"title": "Profile cmd", "copy_text": "python3 -m cProfile -s cumtime -m shadow_copilot.hud.advisor"},
            ],
            "todo_text": "",
            "calendar_title": "",
            "ai_action_label": "Find Bottleneck",
            "ai_task_prompt": "Audit the capture pipeline and propose a concrete latency optimization.",
        }
        return LLMResponse(text=json.dumps(card), model=self.model, provider=self.provider_name, latency_ms=120)


class _MockDeepProvider(LLMProvider):
    provider_name = "deepseek"
    model = "deepseek-reasoner"

    def is_configured(self) -> bool:
        return True

    def complete(self, messages, **_kwargs) -> LLMResponse:
        return LLMResponse(
            text="# Deep Analysis\n\n## Verdict\nSwitch sequential capture to Swift TaskGroup.\n",
            model=self.model,
            provider=self.provider_name,
            latency_ms=420,
        )


class TestHUDAndReflector(unittest.TestCase):
    def test_click_anti_replay_even_when_force_true(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cfg = build_preset_config("deepseek")
            storage = ShadowStorage(base)
            privacy = PrivacyGuard(cfg["privacy"])

            ts = time.time()
            atomic_write_json(
                base / "cache" / "hud_cursor.json",
                {
                    "ts": ts,
                    "trigger": "click",
                    "force": True,
                    "norm_x": 0.5,
                    "norm_y": 0.5,
                    "focus_crop": "0.360,0.420,0.280,0.160",
                    "mouse_display_id": 1,
                    "app_name": "Terminal",
                    "window_title": "profiler",
                    "bundle_id": "com.apple.Terminal",
                },
            )
            calls = {"n": 0}

            def fake_runner(_args):
                calls["n"] += 1
                return {
                    "ok": True,
                    "changed": True,
                    "dhash": "aabbccddeeff0011",
                    "hamming": 24,
                    "ocr_text": "span=ocr_capture duration=1612ms sequential",
                    "focus_ocr_text": "duration=1612ms",
                    "ocr_lines": 2,
                }

            r1 = process_hud_cursor(cfg, storage, privacy, runner=fake_runner)
            self.assertTrue(r1.get("ok"))
            self.assertEqual(calls["n"], 1)
            self.assertEqual(storage.counts_summary()["screen_ocr_events"], 1)

            # Second call with exact same cursor_ts and force=True MUST skip!
            r2 = process_hud_cursor(cfg, storage, privacy, runner=fake_runner)
            self.assertEqual(r2.get("skipped"), "already_handled")
            self.assertEqual(calls["n"], 1)

    def test_hud_worker_fast_card_and_deep_delegate_and_reflect(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cfg = build_preset_config("deepseek")
            cfg["notifications"]["macos_enabled"] = False
            storage = ShadowStorage(base)

            fast = FallbackProvider([_MockFastProvider()])
            deep = FallbackProvider([_MockDeepProvider()])
            worker = HudAIWorker(cfg=cfg, base_dir=base, fast_provider=fast, deep_provider=deep)

            ctx = {
                "ts": time.time(),
                "context_id": "ctx_001",
                "trigger": "click",
                "force": True,
                "app_name": "Terminal",
                "window_title": "trace",
                "click_zone": "Main Content / Middle (50%, 50%)",
                "focus_ocr_text": "duration=1612ms",
                "ocr_text": "span=ocr_capture duration=1612ms mode=sequential",
                "p0_blocked": False,
            }
            card = worker.handle_context_once(ctx)
            self.assertIsNotNone(card)
            self.assertEqual(card["provider_label"], "DeepSeek")
            self.assertEqual(len(card["options"]), 2)
            saved = read_json(base / "cache" / "hud_advice.json")
            self.assertEqual(saved["task_label"], "Diagnose Slow OCR Latency")

            del_res = worker.run_delegated_task(
                {"task_label": "Speedup OCR", "suggestion": card["suggestion"], "ai_task_prompt": card["ai_task_prompt"]},
                ctx,
            )
            self.assertTrue(del_res["ok"])
            self.assertTrue(Path(del_res["path"]).exists())

            ref_res = run_reflection(cfg, storage, hours=2.0, trigger_type="test", provider=deep)
            self.assertTrue(ref_res["ok"])
            self.assertTrue(Path(ref_res["output_path"]).exists())


if __name__ == "__main__":
    unittest.main()
