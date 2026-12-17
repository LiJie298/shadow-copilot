"""Native macOS Notification Center + optional generic Webhook notifier (Slack / Discord / Feishu)."""

from __future__ import annotations

import json
import subprocess
import urllib.request
from typing import Any


def _escape_applescript(text: str) -> str:
    return (text or "").replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def send_macos_notification(title: str, message: str, subtitle: str = "Shadow Copilot") -> bool:
    script = (
        f'display notification "{_escape_applescript(message[:220])}" '
        f'with title "{_escape_applescript(title[:80])}" '
        f'subtitle "{_escape_applescript(subtitle[:80])}"'
    )
    try:
        proc = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=5)
        return proc.returncode == 0
    except Exception:
        return False


def send_webhook_notification(webhook_url: str, title: str, message: str) -> bool:
    url = (webhook_url or "").strip()
    if not url:
        return False
    # Universal payload compatible with Slack, Discord (content), and Feishu/Lark custom bots
    payload = {
        "msg_type": "text",
        "text": f"{title}\n{message}",
        "content": f"**{title}**\n{message}",
    }
    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "ShadowCopilot/0.1"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def notify_user(cfg: dict[str, Any], *, title: str, message: str, subtitle: str = "Shadow Copilot") -> dict[str, bool]:
    ncfg = cfg.get("notifications", {})
    out = {"macos": False, "webhook": False}
    if ncfg.get("macos_enabled", True):
        out["macos"] = send_macos_notification(title, message, subtitle=subtitle)
    webhook_url = str(ncfg.get("webhook_url", "") or "").strip()
    if webhook_url:
        out["webhook"] = send_webhook_notification(webhook_url, title, message)
    return out
