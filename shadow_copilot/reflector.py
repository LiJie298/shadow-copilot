"""Rest-Period & Nightly Deep Reflector powered by any configured Deep Reasoning LLM."""

from __future__ import annotations

import time
from typing import Any

from .integrations.notifier import notify_user
from .integrations.obsidian import sync_daily_note, write_markdown_output
from .providers import FallbackProvider, LLMMessage, build_provider
from .storage import ShadowStorage
from .summarizer import build_window_digest

REFLECT_SYSTEM_PROMPT = """You are Shadow Copilot's deep reflection & synthesis brain.
Given a scrubbed digest of the user's recent work/study session (apps, click-focus OCR highlights, browser research, git commits), produce a high-leverage, zero-fluff Markdown reflection:

1. **Verdict & Core Thread**: What the user was genuinely pushing forward (never scold about time management or act like a boss).
2. **Bottlenecks, Hidden Pitfalls & Open Questions**: Concrete technical blind spots, unanswered questions, or edge cases implied by their trail.
3. **Highest-Leverage Next Steps (1–3 items)**: Specific, actionable suggestions (paper section, code refactor, profiling command, or design trade-off) that create real progress when they return.
4. **Actionable Checklist**: Optional short `- [ ]` items worth tracking.

Match the user's predominant language (Chinese or English) based on the digest."""


def run_reflection(
    cfg: dict[str, Any],
    storage: ShadowStorage,
    *,
    hours: float = 4.0,
    trigger_type: str = "manual",
    provider: FallbackProvider | None = None,
) -> dict[str, Any]:
    """Summarize the recent window and run deep-reasoning synthesis into Markdown / Obsidian."""
    if storage.is_paused():
        return {"ok": False, "error": "blocked_by_kill_switch"}

    end_ts = time.time()
    start_ts = end_ts - hours * 3600
    digest_md = build_window_digest(storage, since_ts=start_ts, until_ts=end_ts)
    sync_daily_note(cfg, storage, digest_md)

    deep = provider or build_provider(cfg, tier="deep", reuse_session=False)
    if not deep.is_configured():
        out_path = write_markdown_output(
            cfg,
            storage,
            category="Reflections",
            slug=f"digest_{trigger_type}",
            content=digest_md,
        )
        return {
            "ok": True,
            "mode": "digest_only",
            "reason": "deep_provider_not_configured",
            "output_path": str(out_path),
        }

    try:
        resp = deep.complete(
            [
                LLMMessage(role="system", content=REFLECT_SYSTEM_PROMPT),
                LLMMessage(role="user", content=digest_md),
            ]
        )
        header = f"<!-- generated_by: {resp.provider}/{resp.model} | trigger: {trigger_type} | latency_ms: {resp.latency_ms} -->\n\n"
        out_path = write_markdown_output(
            cfg,
            storage,
            category="Reflections",
            slug=f"reflection_{trigger_type}",
            content=header + resp.text,
        )
        storage.record_reflection_run(
            trigger_type=trigger_type,
            period_start=start_ts,
            period_end=end_ts,
            status="ok",
            model_used=f"{resp.provider}/{resp.model}",
            output_path=str(out_path),
            summary_preview=resp.text[:400],
        )
        storage.append_audit(
            action="deep_reflection",
            tier="green",
            target=str(out_path),
            before_snapshot={"trigger_type": trigger_type, "hours": hours},
            after_snapshot={"provider": resp.provider, "model": resp.model, "output_path": str(out_path)},
        )
        notify_user(
            cfg,
            title="✦ Shadow Reflection Ready",
            message=f"[{resp.model}] Saved {out_path.name}",
        )
        return {
            "ok": True,
            "mode": "deep_reflection",
            "provider": resp.provider,
            "model": resp.model,
            "output_path": str(out_path),
            "latency_ms": resp.latency_ms,
        }
    except Exception as exc:
        storage.record_reflection_run(
            trigger_type=trigger_type,
            period_start=start_ts,
            period_end=end_ts,
            status="error",
            summary_preview=str(exc)[:300],
        )
        return {"ok": False, "error": str(exc)}
    finally:
        if provider is None:
            deep.close()
