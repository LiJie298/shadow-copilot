"""Automated open-source repository privacy & secret hygiene audit."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Hardcoded macOS user home path", re.compile(r"/Users/(?!demo\b|your-name\b|<user>)[A-Za-z0-9._-]+/")),
    ("Real OpenAI/DeepSeek/Anthropic API key", re.compile(r"\b(sk-[A-Za-z0-9]{24,}|sk-ant-[A-Za-z0-9_-]{24,})\b")),
    ("Real Google API key", re.compile(r"\bAIza[0-9A-Za-z\-_]{30,}\b")),
    ("Real GitHub token", re.compile(r"\b(ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("Real AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Real Feishu/Lark App ID", re.compile(r"\bcli_[a-f0-9]{16}\b")),
    ("Real Feishu/Lark open_id", re.compile(r"\bou_[a-f0-9]{20,}\b")),
    ("Personal email address", re.compile(r"\b[A-Za-z0-9._%+-]+@(?:gmail|163|qq|outlook|hotmail)\.com\b", re.IGNORECASE)),
]

SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "build", "dist"}


class TestRepoPrivacyHygiene(unittest.TestCase):
    def test_no_secrets_or_personal_paths_in_repo(self) -> None:
        violations: list[str] = []
        for path in sorted(REPO_ROOT.rglob("*")):
            if any(part in SKIP_DIRS for part in path.parts) or not path.is_file():
                continue
            if path.suffix in (".png", ".jpg", ".jpeg", ".gif", ".mp4", ".ico", ".icns", ".db"):
                continue
            try:
                content = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            rel = path.relative_to(REPO_ROOT)
            for label, pat in FORBIDDEN_PATTERNS:
                for m in pat.finditer(content):
                    # Allow explicit synthetic test fixtures inside test_privacy_and_storage.py
                    if rel.name == "test_privacy_and_storage.py" and "1234567890abcdef" in m.group(0):
                        continue
                    violations.append(f"{rel}: {label} -> {m.group(0)!r}")
        self.assertEqual(violations, [], "Privacy hygiene violations found:\n" + "\n".join(violations))


if __name__ == "__main__":
    unittest.main()
