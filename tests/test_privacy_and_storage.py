"""Tests for P0 privacy drop-at-source guards, secret scrubbing, and SQLite storage."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from shadow_copilot.config import DEFAULT_CONFIG
from shadow_copilot.privacy import PrivacyGuard
from shadow_copilot.sensors.browser import sanitize_url
from shadow_copilot.storage import ShadowStorage


class TestPrivacyAndStorage(unittest.TestCase):
    def setUp(self) -> None:
        self.privacy = PrivacyGuard(DEFAULT_CONFIG["privacy"])

    def test_p0_blocked_apps_and_titles(self) -> None:
        self.assertTrue(self.privacy.is_blocked_activity("1Password", "Vault")[0])
        self.assertTrue(self.privacy.is_blocked_activity("SecurityAgent", "Authenticate")[0])
        self.assertTrue(self.privacy.is_blocked_activity("Google Chrome", "Incognito - Docs")[0])
        self.assertTrue(self.privacy.is_blocked_activity("Messages", "您的短信验证码为 482910")[0])
        self.assertFalse(self.privacy.is_blocked_activity("Visual Studio Code", "worker.py")[0])

    def test_private_path_handles_macos_private_var_symlink(self) -> None:
        self.assertFalse(self.privacy.is_private_path("/private/var/folders/xx/tmp/project/app.py"))
        self.assertFalse(self.privacy.is_private_path("/private/tmp/shadow_test/main.py"))
        self.assertTrue(self.privacy.is_private_path("/Users/demo/.ssh/id_ed25519"))
        self.assertTrue(self.privacy.is_private_path("/Users/demo/Notes/Private/diary.md"))

    def test_secret_scrubbing(self) -> None:
        raw = (
            "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.abcdefghijk.lmnopqrstuv "
            "OPENAI_API_KEY=sk-proj-1234567890abcdef123456 "
            "https://alice:supersecret@api.example.com/v1"
        )
        scrubbed = self.privacy.scrub_text(raw, max_len=500)
        self.assertNotIn("supersecret", scrubbed)
        self.assertNotIn("sk-proj-1234567890abcdef123456", scrubbed)
        self.assertIn("[REDACTED", scrubbed)

    def test_url_sanitization(self) -> None:
        blocked = {"1password.com", "paypal.com"}
        self.assertIsNone(sanitize_url("https://my.1password.com/vault", blocked)[0])
        clean, domain = sanitize_url("https://docs.example.com/api?token=abc123&page=2", blocked)
        self.assertEqual(domain, "docs.example.com")
        self.assertIn("page=2", clean or "")
        self.assertNotIn("abc123", clean or "")

    def test_storage_kill_switch_and_audit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = ShadowStorage(Path(tmp))
            self.assertFalse(storage.is_paused())
            storage.set_paused(minutes=10, reason="unit_test")
            self.assertTrue(storage.is_paused())
            storage.resume()
            self.assertFalse(storage.is_paused())

            row_id = storage.record_screen_ocr(
                app_name="Terminal",
                window_title="pytest",
                dhash="0123456789abcdef",
                hamming=12,
                ocr_text_scrubbed="Ran 10 tests in 0.05s",
                ocr_hash="abc123",
                ocr_lines=1,
            )
            self.assertGreater(row_id, 0)
            self.assertEqual(storage.counts_summary()["screen_ocr_events"], 1)

            entry = storage.append_audit("test_action", "green", "demo_target", None, {"ok": True})
            fetched = storage.get_audit_by_id(entry["audit_id"])
            self.assertIsNotNone(fetched)
            self.assertEqual(fetched["target"], "demo_target")
            self.assertGreaterEqual(len(storage.query_screen_ocr(time.time() - 60)), 1)


if __name__ == "__main__":
    unittest.main()
