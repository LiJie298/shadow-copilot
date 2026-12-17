"""P0 drop-at-source privacy filter and PII/secret redaction engine."""

from __future__ import annotations

import re
from typing import Any

# Patterns replaced with redacted placeholders before text hits SQLite, Obsidian, or any LLM.
SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # Bearer / Authorization headers
    (re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s\"']+"), r"\1[REDACTED_TOKEN]"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9\-._~+/]+=*"), r"\1[REDACTED_TOKEN]"),
    # Well-known API key prefixes (OpenAI, DeepSeek, Anthropic, Google, GitHub, Slack, AWS)
    (re.compile(r"\b(sk-[A-Za-z0-9_-]{16,}|sk-ant-[A-Za-z0-9_-]{16,})\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{30,}\b"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"\b(ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"\b(xoxb|xoxp|xoxa|xoxr)-[A-Za-z0-9-]{10,}\b"), "[REDACTED_SLACK_TOKEN]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    # JWTs
    (re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"), "[REDACTED_JWT]"),
    # URL embedded credentials user:pass@host
    (re.compile(r"(https?://)([^:/\s]+):([^@/\s]+)@"), r"\1\2:[REDACTED_PASS]@"),
    # CLI flags and env assignments holding sensitive keys
    (
        re.compile(
            r"(?i)\b([A-Z0-9_]*(?:TOKEN|SECRET|PASSWORD|PASSWD|API_KEY|APIKEY|PRIVATE_KEY|ACCESS_KEY|CREDENTIAL)[A-Z0-9_]*)\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s]+)"
        ),
        r"\1=[REDACTED]",
    ),
    (
        re.compile(
            r"(?i)(--?(?:token|password|passwd|secret|api-key|apikey|auth|key|client-secret)(?:=|\s+))(?:\"[^\"]*\"|'[^']*'|[^\s]+)"
        ),
        r"\1[REDACTED]",
    ),
    # curl -u user:pass
    (re.compile(r"(-u\s+|--user(?:=|\s+))(?:\"[^\"]*\"|'[^']*'|[^\s]+)"), r"\1[REDACTED_CRED]"),
    # Bank card / 16-19 digit sequences
    (re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4,7}\b"), "[REDACTED_CARD]"),
    # 18-digit national ID pattern
    (re.compile(r"\b[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx]\b"), "[REDACTED_ID]"),
]


class PrivacyGuard:
    """Enforces P0 drop-at-source boundaries and PII/secret scrubbing."""

    def __init__(self, privacy_cfg: dict[str, Any]):
        self.blocked_apps = {a.lower() for a in privacy_cfg.get("blocked_apps", [])}
        self.blocked_title_keywords = [
            kw.lower() for kw in privacy_cfg.get("blocked_title_keywords", [])
        ]
        self.blocked_paths = [p.lower() for p in privacy_cfg.get("blocked_paths", [])]
        self.blocked_shell_prefixes = [
            p.lower() for p in privacy_cfg.get("blocked_shell_prefixes", [])
        ]

    def is_blocked_activity(
        self, app_name: str, window_title: str = "", bundle_id: str = ""
    ) -> tuple[bool, str]:
        """Return (True, reason) if this activity is P0 and must be dropped immediately."""
        app_low = (app_name or "").strip().lower()
        bundle_low = (bundle_id or "").strip().lower()
        title_low = (window_title or "").strip().lower()

        if app_low in self.blocked_apps:
            return True, f"blocked_app:{app_name}"
        for blocked in self.blocked_apps:
            if blocked and (blocked in app_low or blocked in bundle_low):
                return True, f"blocked_app_match:{blocked}"

        for kw in self.blocked_title_keywords:
            if kw and kw in title_low:
                return True, f"blocked_title_keyword:{kw}"

        return False, ""

    def is_private_path(self, path: str) -> bool:
        """Return True if a file or repo path falls under P0 private directories."""
        norm = (path or "").replace("\\", "/")
        # macOS symlinks /var and /tmp to /private/var and /private/tmp; do not false-positive on system temp dirs.
        if norm.lower().startswith("/private/var/") or norm.lower().startswith("/private/tmp/"):
            norm = norm[len("/private") :]
        low = norm.lower()
        parts = [seg for seg in low.split("/") if seg]
        for blocked in self.blocked_paths:
            if blocked in parts or low.endswith(blocked):
                return True
        return False

    def scrub_text(self, text: str, max_len: int = 500) -> str:
        """Redact tokens, secrets, passwords, and sensitive identifiers."""
        if not text:
            return ""
        cleaned = text
        for pattern, replacement in SECRET_PATTERNS:
            cleaned = pattern.sub(replacement, cleaned)
        if len(cleaned) > max_len:
            cleaned = cleaned[: max_len - 3] + "..."
        return cleaned

    def scrub_command(self, cmd: str) -> tuple[str | None, str]:
        """Return (scrubbed_cmd, drop_reason). None means P0 drop-at-source."""
        raw = (cmd or "").strip()
        if not raw:
            return None, "empty"
        low = raw.lower()
        for prefix in self.blocked_shell_prefixes:
            if low.startswith(prefix):
                return None, f"blocked_shell_prefix:{prefix.strip()}"
        if any(tok in low for tok in ("id_rsa", "id_ed25519", ".pem", "keychain")):
            return None, "blocked_key_material"
        return self.scrub_text(raw, max_len=300), ""
