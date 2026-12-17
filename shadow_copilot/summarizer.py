"""Windowed Markdown activity digest generator across desktop, screen OCR, browser, git, and shell."""

from __future__ import annotations

import time
from collections import Counter
from datetime import datetime
from typing import Any

from .storage import ShadowStorage, local_iso


def build_window_digest(
    storage: ShadowStorage,
    *,
    since_ts: float | None = None,
    until_ts: float | None = None,
    hours: float = 4.0,
) -> str:
    end = until_ts if until_ts is not None else time.time()
    start = since_ts if since_ts is not None else (end - hours * 3600)

    activities = storage.query_activity(start, end)
    screens = storage.query_screen_ocr(start, end)
    browsers = storage.query_browser(start, end)
    commits = storage.query_git(start, end)
    shells = storage.query_shell(start, end)

    app_counts = Counter(a["app_name"] for a in activities if a.get("app_name"))
    state_counts = Counter(a["state"] for a in activities if a.get("state"))
    domain_counts = Counter(b["domain"] for b in browsers if b.get("domain"))

    lines: list[str] = [
        f"# Shadow Copilot Activity Digest ({datetime.fromtimestamp(start).astimezone().strftime('%Y-%m-%d %H:%M')} — {datetime.fromtimestamp(end).astimezone().strftime('%H:%M')})",
        f"_Generated at {local_iso()}_",
        "",
        "## 1. Work Rhythm & App Focus",
    ]
    if app_counts:
        for app, cnt in app_counts.most_common(8):
            lines.append(f"- **{app}**: {cnt} samples")
    else:
        lines.append("- (No desktop samples recorded in this window)")

    if state_counts:
        state_str = ", ".join(f"{st}: {cnt}" for st, cnt in state_counts.most_common())
        lines.append(f"- Rhythm distribution: {state_str}")

    lines.extend(["", "## 2. High-Signal Click Focus & Screen OCR Highlights"])
    if screens:
        for ev in screens[-20:]:
            snippet = " ".join(str(ev.get("ocr_text_scrubbed", "")).splitlines())[:220]
            ts_short = str(ev.get("ts_iso", ""))[11:16]
            lines.append(f"- `{ts_short}` **{ev['app_name']}** ({ev.get('window_title', '')}): {snippet}")
    else:
        lines.append("- (No screen OCR events in this window)")

    lines.extend(["", "## 3. Browser Research Trail"])
    if domain_counts:
        top_domains = ", ".join(f"`{d}` ({c})" for d, c in domain_counts.most_common(8))
        lines.append(f"- Top domains: {top_domains}")
        for b in browsers[-12:]:
            lines.append(f"- [{b['title_scrubbed'] or b['domain']}]({b['url_scrubbed']})")
    else:
        lines.append("- (No browser visits recorded in this window)")

    lines.extend(["", "## 4. Git Commits"])
    if commits:
        for c in commits[-15:]:
            lines.append(f"- `{c['repo_name']}` ({c['branch']}) `{c['commit_hash'][:7]}` — {c['subject']}")
    else:
        lines.append("- (No git commits recorded in this window)")

    if shells:
        lines.extend(["", "## 5. Terminal Commands"])
        for sh in shells[-10:]:
            lines.append(f"- `{sh['command_scrubbed']}` (exit {sh['exit_code']})")

    return "\n".join(lines) + "\n"
