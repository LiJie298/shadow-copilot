"""Shadow Copilot background collector daemon (HUD click dispatch + sensors + rest-period reflection)."""

from __future__ import annotations

import logging
import os
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Any

from .config import ensure_shadow_home, get_shadow_home, load_config
from .hud.advisor import process_hud_cursor
from .integrations.obsidian import sync_daily_note
from .privacy import PrivacyGuard
from .reflector import run_reflection
from .sensors.browser import scan_browsers
from .sensors.desktop import RhythmStateMachine, capture_desktop_snapshot
from .sensors.git_sensor import scan_git_commits
from .sensors.screen import capture_screen_perception, prune_expired_screen_keyframes
from .storage import ShadowStorage
from .summarizer import build_window_digest


class ShadowDaemon:
    """Orchestrates ultra-responsive HUD click OCR alongside low-overhead desktop/browser/git sensing."""

    def __init__(self, cfg: dict[str, Any] | None = None, base_dir: Path | None = None) -> None:
        self.base_dir = ensure_shadow_home(base_dir or get_shadow_home())
        self.cfg = cfg or load_config()
        self.storage = ShadowStorage(self.base_dir)
        self.privacy = PrivacyGuard(self.cfg.get("privacy", {}))
        self.rhythm = RhythmStateMachine(self.cfg.get("rhythm", {}))
        self.running = True
        self.pid_path = self.base_dir / "daemon.pid"

        log_path = self.base_dir / "logs" / "daemon.log"
        self.log = logging.getLogger("shadow_copilot.daemon")
        if not self.log.handlers:
            self.log.setLevel(logging.INFO)
            fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
            fh = logging.FileHandler(log_path, encoding="utf-8")
            fh.setFormatter(fmt)
            sh = logging.StreamHandler(sys.stdout)
            sh.setFormatter(fmt)
            self.log.addHandler(fh)
            self.log.addHandler(sh)

        self._last_desktop_poll = 0.0
        self._last_git_scan = 0.0
        self._last_browser_scan = 0.0
        self._last_screen_archive = 0.0
        self._last_obsidian_sync = 0.0
        self._last_prune = 0.0

    def _stop(self, signum: int, _frame: object) -> None:
        self.log.info("Stopping Shadow Copilot daemon (signal %s).", signum)
        self.running = False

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

    def _trigger_rest_reflection_async(self, payload: dict[str, Any]) -> None:
        self.storage.write_pending_reflection(payload)
        if not self.cfg.get("rhythm", {}).get("auto_reflect_on_rest", True):
            return
        work_hours = max(0.5, min(8.0, float(payload.get("work_seconds", 1800)) / 3600.0 + 0.5))

        def _worker() -> None:
            res = run_reflection(self.cfg, self.storage, hours=work_hours, trigger_type="rest_period")
            self.log.info("Auto rest-period reflection completed: %s", res)
            self.storage.clear_pending_reflection()

        threading.Thread(target=_worker, daemon=True, name="shadow-rest-reflect").start()

    def step(self) -> None:
        now = time.time()
        if self.storage.is_paused():
            return

        # 1. Fast path (~150ms loop): consume click-triggered HUD cursor events immediately
        try:
            hud_res = process_hud_cursor(self.cfg, self.storage, self.privacy)
            if hud_res.get("context_id") and not hud_res.get("dismissed"):
                self.log.info("HUD click captured: ctx=%s chars=%s", hud_res.get("context_id"), hud_res.get("ocr_chars", 0))
        except Exception as exc:
            self.log.warning("HUD cursor error: %s", exc)

        sensing = self.cfg.get("sensing", {})
        poll_interval = int(sensing.get("poll_interval_seconds", 10))
        if now - self._last_desktop_poll >= poll_interval:
            self._last_desktop_poll = now
            snap = capture_desktop_snapshot(window_title_enabled=bool(sensing.get("window_title_enabled", True)))
            blocked, _ = self.privacy.is_blocked_activity(snap.app_name, snap.window_title, snap.bundle_id)
            if not blocked:
                state_info = self.rhythm.update(snap)
                clean_title = self.privacy.scrub_text(snap.window_title, max_len=160)
                self.storage.record_activity(
                    app_name=snap.app_name,
                    bundle_id=snap.bundle_id,
                    window_title=clean_title,
                    idle_seconds=snap.idle_seconds,
                    screen_locked=snap.screen_locked,
                    state=state_info["state"],
                    ts=snap.ts,
                )
                if state_info["transitioned"]:
                    self.storage.record_transition(
                        from_state=state_info["prev_state"],
                        to_state=state_info["state"],
                        work_seconds=state_info["work_seconds"],
                        idle_seconds=snap.idle_seconds,
                    )
                if state_info["trigger_reflection"] and state_info["trigger_payload"]:
                    self.log.info("Rest period detected; triggering autonomous reflection.")
                    self._trigger_rest_reflection_async(state_info["trigger_payload"])

        screen_interval = int(sensing.get("screen_archive_interval_seconds", 60))
        if now - self._last_screen_archive >= screen_interval:
            self._last_screen_archive = now
            try:
                capture_screen_perception(self.cfg, self.storage, self.privacy)
            except Exception as exc:
                self.log.warning("Background screen archive error: %s", exc)

        browser_interval = int(sensing.get("browser_scan_interval_seconds", 300))
        if now - self._last_browser_scan >= browser_interval:
            self._last_browser_scan = now
            try:
                scan_browsers(self.cfg.get("browsers", {}), self.storage, self.privacy, since_hours=6.0)
            except Exception as exc:
                self.log.warning("Browser scan error: %s", exc)

        git_interval = int(sensing.get("git_scan_interval_seconds", 300))
        if now - self._last_git_scan >= git_interval:
            self._last_git_scan = now
            try:
                scan_git_commits(list(sensing.get("dev_roots", []) or []), self.storage, self.privacy, since_hours=24)
            except Exception as exc:
                self.log.warning("Git scan error: %s", exc)

        obs_interval = int(self.cfg.get("obsidian", {}).get("sync_interval_seconds", 300))
        if self.cfg.get("obsidian", {}).get("enabled") and (now - self._last_obsidian_sync >= obs_interval):
            self._last_obsidian_sync = now
            try:
                digest = build_window_digest(self.storage, hours=12.0)
                sync_daily_note(self.cfg, self.storage, digest)
            except Exception as exc:
                self.log.warning("Obsidian sync error: %s", exc)

        if now - self._last_prune >= 3600:
            self._last_prune = now
            retention = int(self.cfg.get("storage", {}).get("retention_days", 14))
            self.storage.prune_old_events(retention_days=retention)
            prune_expired_screen_keyframes(self.cfg, base_dir=self.base_dir)

    def run_forever(self) -> None:
        if not self._claim_single_instance():
            self.log.info("Another Shadow Copilot daemon is already running; exiting.")
            return
        signal.signal(signal.SIGTERM, self._stop)
        signal.signal(signal.SIGINT, self._stop)
        self.log.info("Shadow Copilot daemon started (pid=%s, home=%s).", os.getpid(), self.base_dir)
        try:
            while self.running:
                self.step()
                time.sleep(0.15)
        finally:
            self.pid_path.unlink(missing_ok=True)
            self.log.info("Shadow Copilot daemon stopped cleanly.")


def main() -> None:
    ShadowDaemon().run_forever()


if __name__ == "__main__":
    main()
