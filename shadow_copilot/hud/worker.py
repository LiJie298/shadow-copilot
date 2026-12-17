"""Multi-provider real-time HUD AI Worker (Fast tier HUD cards + Deep tier 'Let AI Do It')."""

from __future__ import annotations

import logging
import os
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Any

from ..config import ensure_shadow_home, get_shadow_home, load_config
from ..integrations.notifier import notify_user
from ..integrations.obsidian import get_shadow_obsidian_root, write_markdown_output
from ..providers import (
    AntigravityProvider,
    FallbackProvider,
    LLMMessage,
    build_provider,
    extract_json_object,
)
from ..storage import ShadowStorage
from .advisor import atomic_write_json, is_hud_muted, read_json

SYSTEM_PRIMER_TEMPLATE = """You are Shadow Copilot — a real-time, click-triggered desktop copilot, NOT a screen narrator and NOT a corporate chatbot.
Your job is to infer the user's TRUE intent from the active scene + clicked pinpoint text + short-term trail, and offer immediately usable help.

## Scene-First Intent Deduction (Think WHY they clicked!)
1. **Debugging / Logs / Traces / Terminal / Metrics**:
   - Clicking a latency/duration/timestamp or error means they likely want to know *why it is slow or failing* and *how to speed it up or fix it*.
   - Output concrete root-cause intuition + actionable fix or profiling command in `options`; set `ai_action_label` like "Find Bottleneck" / "Debug Root Cause".
2. **Learning / Papers / Docs / GitHub / Technical Reading**:
   - Clicking a concept, metric, or unfamiliar term means they want a crisp, first-principles explanation of *what it means* and *why it is designed that way*.
   - Output a sharp plain-language definition in `suggestion`, a copyable study note in `options[0]`, and a sharp follow-up question in `options[1]`.
3. **Coding / IDE / Code Review**:
   - Clicking a function, lock, query, or config → spot subtle concurrency, edge-case, or performance pitfalls and provide a clean snippet or review comment.
4. **Work Collaboration / Tickets / Docs**:
   - Help scope risks, uncover hidden dependencies, or draft a concise, high-signal professional reply.
5. **Personal / Friends / Family Messaging**:
   - Use warm, natural human language (NEVER robotic corporate boilerplate like "Received, will handle later"). If a time/date/event appears, populate `calendar_title`.
6. **Ambiguous Click (2 plausible intents)**:
   - Cover Intent A in `options[0]` and Intent B in `options[1]` so the user picks the right one with one keypress.

## Strict Noise Reduction Rules
- **NEVER narrate the screen** (never write "You are looking at X" or "Screen shows Y").
- **Two-column IM separation**: If the click is in the main/right message pane, completely ignore unrelated chats visible in the left sidebar.
- **Match the user's screen language**: Respond in Chinese if the screen content is predominantly Chinese; respond in English if predominantly English (or follow configured language preference: {language_pref}).
- If the user clicked blank whitespace or pure navigation chrome with no useful intent, return `"show": false`.

## User Persona Context (Internalize silently; do not repeat)
{persona_context}

## Output Format (STRICT)
Return ONLY ONE valid JSON object (no markdown fences, no commentary):
{{
  "show": true or false,
  "kind": "insight" | "warning" | "reminder" | "none",
  "task_label": "concise 3-8 word intent header",
  "suggestion": "1 crisp, high-signal takeaway responding to their real intent (<= 110 chars; empty if show=false)",
  "options": [
    {{
      "title": "short label (2-6 words)",
      "copy_text": "immediately copyable / sendable / savable high-value text (20-200 chars)"
    }}
  ],
  "todo_text": "fill only if a clear action item exists, else empty string",
  "calendar_title": "fill only if a concrete schedule/event exists, else empty string",
  "ai_action_label": "short action button label (e.g. Find Bottleneck / Explain Deeply / Draft Reply)",
  "ai_task_prompt": "1 concrete instruction for the deep reasoning model if the user clicks Let AI Do It"
}}"""


class HudAIWorker:
    """Watches hud_context.json & hud_ai_delegate.json using pluggable fast + deep LLM providers."""

    def __init__(
        self,
        cfg: dict[str, Any] | None = None,
        base_dir: Path | None = None,
        fast_provider: FallbackProvider | None = None,
        deep_provider: FallbackProvider | None = None,
    ) -> None:
        self.base_dir = ensure_shadow_home(base_dir or get_shadow_home())
        self.cfg = cfg or load_config()
        self.storage = ShadowStorage(self.base_dir)
        self.fast_provider = fast_provider or build_provider(self.cfg, tier="fast", reuse_session=True)
        self.deep_provider = deep_provider or build_provider(self.cfg, tier="deep", reuse_session=False)

        self.running = True
        self.last_processed_id = ""
        self.last_delegate_ts = 0.0
        self.last_ai_call_ts = 0.0
        self.last_app = ""
        self.recent_summaries: list[str] = []
        self.recent_trail: list[str] = []
        self.pid_path = self.base_dir / "hud_worker.pid"
        self.hb_path = self.base_dir / "cache" / "hud_ai_alive.json"

        log_path = self.base_dir / "logs" / "hud_worker.log"
        self.log = logging.getLogger("shadow_copilot.hud.worker")
        if not self.log.handlers:
            self.log.setLevel(logging.INFO)
            fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
            fh = logging.FileHandler(log_path, encoding="utf-8")
            fh.setFormatter(fmt)
            sh = logging.StreamHandler(sys.stdout)
            sh.setFormatter(fmt)
            self.log.addHandler(fh)
            self.log.addHandler(sh)

    def _stop(self, signum: int, _frame: object) -> None:
        self.log.info("Stopping HUD AI worker (signal %s).", signum)
        self.running = False

    def _write_heartbeat(self) -> None:
        atomic_write_json(
            self.hb_path,
            {
                "ts": time.time(),
                "pid": os.getpid(),
                "ready": self.fast_provider.is_configured(),
                "provider": self.fast_provider.provider_name,
                "provider_label": self.fast_provider.display_name,
                "model": self.fast_provider.model,
            },
        )

    def _load_persona_context(self) -> str:
        roots: list[Path] = [self.base_dir / "persona"]
        obs_root = get_shadow_obsidian_root(self.cfg)
        if obs_root is not None:
            roots.insert(0, obs_root / "Persona_Memory")

        chunks: list[str] = []
        seen_names: set[str] = set()
        for folder in roots:
            if not folder.exists():
                continue
            for fname, limit in (("active_projects.md", 1400), ("preferences.md", 900)):
                if fname in seen_names:
                    continue
                p = folder / fname
                if p.exists():
                    try:
                        text = p.read_text(encoding="utf-8", errors="replace").strip()
                        if text:
                            chunks.append(text[:limit])
                            seen_names.add(fname)
                    except OSError:
                        pass
        return "\n\n".join(chunks) if chunks else "(No custom persona file configured yet.)"

    def _build_system_prompt(self) -> str:
        lang = str(self.cfg.get("language", "auto") or "auto")
        return SYSTEM_PRIMER_TEMPLATE.format(
            language_pref=lang,
            persona_context=self._load_persona_context(),
        )

    def _build_delta_prompt(self, ctx: dict[str, Any]) -> str:
        prev_block = "\n".join(f"- {s}" for s in self.recent_summaries[-3:]) or "(none)"
        trail_block = "\n".join(f"- {t}" for t in self.recent_trail[-3:]) or "(first click)"
        trigger = str(ctx.get("trigger", "click"))
        click_zone = str(ctx.get("click_zone", "")).strip()
        focus_text = str(ctx.get("focus_ocr_text", "")).strip()
        full_text = str(ctx.get("ocr_text", "")).strip()

        parts = [
            f"[Trigger: {trigger}] Deduce the active scene from the full screen + trail, then infer WHY the user clicked the pinpoint area below.",
            f"- App: {ctx.get('app_name', '')}",
            f"- Window: {ctx.get('window_title', '')}",
            f"- Click Zone: {click_zone or 'unknown'}",
            f"- Recent Behavioral Trail:\n{trail_block}",
        ]
        if focus_text:
            parts.append(f"- ★ Pinpoint Click Area (2-4 lines directly under cursor):\n{focus_text[:900]}")
        parts.append(f"- Full Screen Context:\n{full_text[:2400]}")
        parts.append(f"- Recently Shown Cards (avoid repeating):\n{prev_block}")
        parts.append("Output ONLY one valid JSON object.")
        return "\n".join(parts)

    def handle_context_once(self, ctx: dict[str, Any]) -> dict[str, Any] | None:
        """Process one hud_context dict through the configured fast provider and write hud_advice.json."""
        ctx_id = str(ctx.get("context_id", ""))
        app_name = str(ctx.get("app_name", ""))
        focus_snip = " ".join(str(ctx.get("focus_ocr_text", "")).splitlines())[:70]
        self.recent_trail.append(f"[{app_name} @ {ctx.get('click_zone', '')}] {focus_snip}")
        self.recent_trail = self.recent_trail[-5:]

        messages = [
            LLMMessage(role="system", content=self._build_system_prompt()),
            LLMMessage(role="user", content=self._build_delta_prompt(ctx)),
        ]
        t0 = time.time()
        resp = self.fast_provider.complete(messages, json_mode=True)
        elapsed = round(time.time() - t0, 2)
        parsed = extract_json_object(resp.text)
        if not parsed:
            self.log.warning("Fast provider returned invalid JSON for %s (%ss).", app_name, elapsed)
            return None

        show = bool(parsed.get("show", False))
        suggestion = str(parsed.get("suggestion", "")).strip()
        task_label = str(parsed.get("task_label", "") or app_name).strip()[:32]
        if not show or len(suggestion) < 4:
            self.log.info("HUD quiet [%s/%s, %.1fs] %s", resp.provider, resp.model, elapsed, app_name)
            return None

        raw_options = parsed.get("options") if isinstance(parsed.get("options"), list) else []
        clean_options: list[dict[str, str]] = []
        for item in raw_options[:3]:
            if isinstance(item, dict):
                ct = str(item.get("copy_text", "")).strip()[:220]
                tt = str(item.get("title", "")).strip()[:28]
                if ct:
                    clean_options.append({"title": tt or "Suggestion", "copy_text": ct})
        if not clean_options and suggestion:
            clean_options = [{"title": "Suggestion", "copy_text": suggestion[:180]}]

        hud_cfg = self.cfg.get("hud", {})
        card = {
            "ts": time.time(),
            "context_id": ctx_id,
            "show": True,
            "p0_shield": False,
            "source": "ai",
            "provider_label": self.fast_provider.display_name,
            "model": resp.model,
            "kind": str(parsed.get("kind", "insight") or "insight"),
            "task_label": task_label,
            "suggestion": suggestion[:140],
            "options": clean_options,
            "todo_text": str(parsed.get("todo_text", "")).strip()[:140],
            "calendar_title": str(parsed.get("calendar_title", "")).strip()[:70],
            "ai_action_label": str(parsed.get("ai_action_label", "")).strip()[:18] or "Let AI Do It",
            "ai_task_prompt": str(parsed.get("ai_task_prompt", "")).strip()[:260],
            "ttl_seconds": int(hud_cfg.get("card_ttl_seconds", 35)),
        }
        atomic_write_json(self.base_dir / "cache" / "hud_advice.json", card)
        self.recent_summaries.append(f"{task_label}: {suggestion[:50]}")
        self.recent_summaries = self.recent_summaries[-8:]
        self.log.info("HUD card [%s/%s, %.1fs]: %s", resp.provider, resp.model, elapsed, task_label)
        return card

    def _check_delegate_request(self) -> None:
        req_path = self.base_dir / "cache" / "hud_ai_delegate.json"
        if not req_path.exists():
            return
        req = read_json(req_path)
        ts = float(req.get("ts", 0.0) or 0.0)
        if ts <= self.last_delegate_ts or (time.time() - ts > 120):
            return
        self.last_delegate_ts = ts
        ctx = read_json(self.base_dir / "cache" / "hud_context.json")
        threading.Thread(
            target=self.run_delegated_task,
            args=(req, ctx),
            daemon=True,
            name="shadow-copilot-delegate",
        ).start()

    def run_delegated_task(self, req: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
        """Execute '⚡ Let AI Do It' on any configured deep provider (or launch Antigravity Agent)."""
        task_label = str(req.get("task_label", "") or "Delegated Task").strip()[:48]
        suggestion = str(req.get("suggestion", "")).strip()
        selected_opt = str(req.get("selected_option", "")).strip()
        ai_prompt = str(req.get("ai_task_prompt", "")).strip()
        app_name = str(req.get("app_name", "") or ctx.get("app_name", "")).strip()
        focus_ocr = str(ctx.get("focus_ocr_text", "")).strip()[:1800]
        full_ocr = str(ctx.get("ocr_text", "")).strip()[:2800]

        task_body = "\n".join(
            [
                f"# ⚡ Shadow Copilot — Delegated Deep Task: {task_label}",
                "",
                "The user triggered **Let AI Do It** from their floating HUD.",
                "",
                "## Objective",
                f"- Instruction: {ai_prompt or suggestion or task_label}",
                f"- HUD Insight: {suggestion}" if suggestion else "",
                f"- Selected Option: {selected_opt}" if selected_opt else "",
                f"- Source App: {app_name}",
                "",
                "## Pinpoint Clicked Content (OCR)",
                focus_ocr or "(none)",
                "",
                "## Full Screen Background Context (OCR)",
                full_ocr or "(none)",
                "",
                "## Deliverable Requirements",
                "- Produce a crisp, deeply reasoned, immediately actionable Markdown document (Verdict / Root Cause / Concrete Steps or Code / Next Verification).",
                "- Match the language of the screen context (Chinese or English).",
            ]
        )

        # Path 1: If deep primary is Antigravity, launch a visible full-tool Antigravity Agent conversation
        for prov in self.deep_provider.providers:
            if isinstance(prov, AntigravityProvider) and prov.is_configured():
                try:
                    cid, model_used = prov.launch_visible_agent_task(
                        title=f"⚡ Shadow Copilot · {task_label}",
                        prompt=task_body,
                    )
                    self.storage.append_audit(
                        action="hud_delegate_antigravity",
                        tier="green",
                        target=f"conversation:{cid}",
                        before_snapshot={"task_label": task_label, "app_name": app_name},
                        after_snapshot={"model": model_used, "conversation_id": cid},
                    )
                    notify_user(
                        self.cfg,
                        title="⚡ Shadow Copilot Task Launched",
                        message=f"Running on {model_used}: {task_label}",
                    )
                    return {"ok": True, "mode": "antigravity", "model": model_used, "conversation_id": cid}
                except Exception as exc:
                    self.log.warning("Antigravity delegate failed on %s: %s", prov.model, exc)

        # Path 2: Universal multi-provider deep reasoning -> Markdown report + macOS notification
        try:
            resp = self.deep_provider.complete(
                [
                    LLMMessage(
                        role="system",
                        content="You are Shadow Copilot's flagship deep-reasoning brain. Produce clear, rigorous, directly actionable Markdown reports without fluff.",
                    ),
                    LLMMessage(role="user", content=task_body),
                ]
            )
            header = f"<!-- generated_by: {resp.provider}/{resp.model} | latency_ms: {resp.latency_ms} -->\n\n"
            out_path = write_markdown_output(
                self.cfg,
                self.storage,
                category="Outputs",
                slug=task_label,
                content=header + resp.text,
            )
            self.storage.append_audit(
                action="hud_delegate_report",
                tier="green",
                target=str(out_path),
                before_snapshot={"task_label": task_label, "app_name": app_name},
                after_snapshot={"provider": resp.provider, "model": resp.model, "path": str(out_path)},
            )
            notify_user(
                self.cfg,
                title=f"⚡ Done: {task_label}",
                message=f"[{resp.model}] Saved report -> {out_path.name}",
            )
            self.log.info("Delegated report saved via %s/%s -> %s", resp.provider, resp.model, out_path)
            return {"ok": True, "mode": "report", "provider": resp.provider, "model": resp.model, "path": str(out_path)}
        except Exception as exc:
            self.log.error("Delegated deep task failed: %s", exc)
            notify_user(self.cfg, title="Shadow Copilot Task Failed", message=f"{task_label}: {str(exc)[:100]}")
            return {"ok": False, "error": str(exc)}

    def tick(self) -> None:
        self._write_heartbeat()
        if not self.fast_provider.is_configured():
            return
        self._check_delegate_request()
        if self.storage.is_paused() or is_hud_muted(self.base_dir):
            return

        ctx_path = self.base_dir / "cache" / "hud_context.json"
        if not ctx_path.exists():
            return
        ctx = read_json(ctx_path)
        ctx_id = str(ctx.get("context_id", ""))
        if not ctx_id or ctx_id == self.last_processed_id or ctx.get("p0_blocked"):
            return
        if time.time() - float(ctx.get("ts", 0.0) or 0.0) > 120:
            self.last_processed_id = ctx_id
            return

        force = bool(ctx.get("force", False))
        app_name = str(ctx.get("app_name", ""))
        app_changed = bool(app_name and app_name != self.last_app)

        hud_cfg = self.cfg.get("hud", {})
        ai_cooldown = int(hud_cfg.get("ai_cooldown_seconds", 2))
        if not force and not app_changed and (time.time() - self.last_ai_call_ts < ai_cooldown):
            return

        ctrl = read_json(self.base_dir / "cache" / "hud_control.json")
        if not force and ctx_id in set(ctrl.get("dismissed_context_ids", []) or []):
            self.last_processed_id = ctx_id
            return

        trigger = str(ctx.get("trigger", ""))
        if trigger not in ("click", "manual"):
            self.last_processed_id = ctx_id
            return

        ignore_apps = set(hud_cfg.get("ignore_self_apps", ["ShadowHUD"]) or [])
        if app_name in ignore_apps and trigger != "manual":
            self.last_processed_id = ctx_id
            self.last_app = app_name
            return

        ocr_text = str(ctx.get("ocr_text", "")).strip()
        if not force and len(ocr_text) < 16:
            self.last_processed_id = ctx_id
            return

        self.last_processed_id = ctx_id
        self.last_ai_call_ts = time.time()
        self.last_app = app_name
        self.handle_context_once(ctx)

    def _claim_single_instance(self) -> bool:
        if self.pid_path.exists():
            try:
                old_pid = int(self.pid_path.read_text(encoding="utf-8").strip())
                if old_pid != os.getpid():
                    os.kill(old_pid, 0)
                    return False
            except (ValueError, OSError):
                pass
        self.pid_path.write_text(f"{os.getpid()}\n", encoding="utf-8")
        return True

    def run_forever(self) -> None:
        if not self._claim_single_instance():
            self.log.info("Another HUD AI worker is already running; exiting.")
            return
        signal.signal(signal.SIGTERM, self._stop)
        signal.signal(signal.SIGINT, self._stop)
        self.log.info(
            "Shadow Copilot HUD AI Worker started (pid=%s, fast=%s/%s, deep=%s/%s).",
            os.getpid(),
            self.fast_provider.provider_name,
            self.fast_provider.model,
            self.deep_provider.provider_name,
            self.deep_provider.model,
        )
        try:
            while self.running:
                try:
                    self.tick()
                except Exception as exc:
                    self.log.warning("HUD AI worker tick error: %s", exc)
                time.sleep(0.15)
        finally:
            self.fast_provider.close()
            self.deep_provider.close()
            self.hb_path.unlink(missing_ok=True)
            self.pid_path.unlink(missing_ok=True)
            self.log.info("Shadow Copilot HUD AI Worker stopped cleanly.")


def main() -> None:
    HudAIWorker().run_forever()


if __name__ == "__main__":
    main()
