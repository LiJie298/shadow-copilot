"""Local SQLite WAL storage, Kill Switch pause state, and reversible L3 audit log."""

from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import ensure_shadow_home


def local_iso(ts: float | None = None) -> str:
    """Format a timestamp in the user's local timezone (ISO-8601)."""
    dt = datetime.fromtimestamp(ts).astimezone() if ts is not None else datetime.now().astimezone()
    return dt.isoformat(timespec="seconds")


class ShadowStorage:
    """Manages ~/.shadow_copilot/shadow.db, pause state, pending triggers, and audit log."""

    def __init__(self, base_dir: Path | None = None):
        self.base_dir = ensure_shadow_home(base_dir)
        self.db_path = self.base_dir / "shadow.db"
        self.pause_path = self.base_dir / "pause_state.json"
        self.pending_path = self.base_dir / "pending_reflection.json"
        self.audit_path = self.base_dir / "audit_log.jsonl"
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS activity_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    ts_iso TEXT NOT NULL,
                    app_name TEXT NOT NULL,
                    bundle_id TEXT DEFAULT '',
                    window_title TEXT DEFAULT '',
                    idle_seconds INTEGER NOT NULL DEFAULT 0,
                    screen_locked INTEGER NOT NULL DEFAULT 0,
                    state TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_activity_ts ON activity_events(ts);

                CREATE TABLE IF NOT EXISTS shell_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    ts_iso TEXT NOT NULL,
                    cwd TEXT DEFAULT '',
                    command_scrubbed TEXT NOT NULL,
                    exit_code INTEGER DEFAULT 0,
                    duration_ms INTEGER DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_shell_ts ON shell_events(ts);

                CREATE TABLE IF NOT EXISTS git_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    ts_iso TEXT NOT NULL,
                    repo_name TEXT NOT NULL,
                    repo_path TEXT NOT NULL,
                    branch TEXT DEFAULT '',
                    commit_hash TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    files_changed INTEGER DEFAULT 0,
                    insertions INTEGER DEFAULT 0,
                    deletions INTEGER DEFAULT 0,
                    UNIQUE(repo_path, commit_hash)
                );
                CREATE INDEX IF NOT EXISTS idx_git_ts ON git_events(ts);

                CREATE TABLE IF NOT EXISTS browser_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    ts_iso TEXT NOT NULL,
                    browser TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    url_scrubbed TEXT NOT NULL,
                    title_scrubbed TEXT DEFAULT '',
                    visit_count INTEGER DEFAULT 1,
                    UNIQUE(browser, ts, url_scrubbed)
                );
                CREATE INDEX IF NOT EXISTS idx_browser_ts ON browser_events(ts);

                CREATE TABLE IF NOT EXISTS screen_ocr_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    ts_iso TEXT NOT NULL,
                    app_name TEXT NOT NULL,
                    window_title TEXT DEFAULT '',
                    dhash TEXT NOT NULL,
                    hamming INTEGER DEFAULT 0,
                    ocr_text_scrubbed TEXT NOT NULL,
                    ocr_hash TEXT NOT NULL,
                    ocr_lines INTEGER DEFAULT 0,
                    keyframe_rel_path TEXT DEFAULT '',
                    image_bytes INTEGER DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_screen_ocr_ts ON screen_ocr_events(ts);

                CREATE TABLE IF NOT EXISTS media_assets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    ts_iso TEXT NOT NULL,
                    source TEXT NOT NULL,
                    source_fingerprint TEXT NOT NULL UNIQUE,
                    filename TEXT NOT NULL,
                    rel_obsidian_path TEXT NOT NULL,
                    media_type TEXT NOT NULL DEFAULT 'image',
                    file_size INTEGER DEFAULT 0,
                    app_hint TEXT DEFAULT '',
                    ocr_text TEXT DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_media_ts ON media_assets(ts);

                CREATE TABLE IF NOT EXISTS state_transitions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    ts_iso TEXT NOT NULL,
                    from_state TEXT NOT NULL,
                    to_state TEXT NOT NULL,
                    work_seconds INTEGER DEFAULT 0,
                    idle_seconds INTEGER DEFAULT 0,
                    note TEXT DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_transitions_ts ON state_transitions(ts);

                CREATE TABLE IF NOT EXISTS reflection_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    ts_iso TEXT NOT NULL,
                    trigger_type TEXT NOT NULL,
                    period_start REAL NOT NULL,
                    period_end REAL NOT NULL,
                    status TEXT NOT NULL,
                    model_used TEXT DEFAULT '',
                    output_path TEXT DEFAULT '',
                    summary_preview TEXT DEFAULT ''
                );
                """
            )
        try:
            os.chmod(self.db_path, 0o600)
        except OSError:
            pass

    # --- Inserts ---

    def record_activity(
        self,
        app_name: str,
        bundle_id: str,
        window_title: str,
        idle_seconds: int,
        screen_locked: bool,
        state: str,
        ts: float | None = None,
    ) -> None:
        now = ts if ts is not None else time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO activity_events
                (ts, ts_iso, app_name, bundle_id, window_title, idle_seconds, screen_locked, state)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (now, local_iso(now), app_name, bundle_id, window_title, idle_seconds, int(screen_locked), state),
            )

    def record_shell(
        self,
        cwd: str,
        command_scrubbed: str,
        exit_code: int = 0,
        duration_ms: int = 0,
        ts: float | None = None,
    ) -> None:
        now = ts if ts is not None else time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO shell_events (ts, ts_iso, cwd, command_scrubbed, exit_code, duration_ms)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (now, local_iso(now), cwd, command_scrubbed, exit_code, duration_ms),
            )

    def record_git_commit(
        self,
        repo_name: str,
        repo_path: str,
        branch: str,
        commit_hash: str,
        subject: str,
        files_changed: int = 0,
        insertions: int = 0,
        deletions: int = 0,
        ts: float | None = None,
    ) -> bool:
        now = ts if ts is not None else time.time()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO git_events
                (ts, ts_iso, repo_name, repo_path, branch, commit_hash, subject, files_changed, insertions, deletions)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (now, local_iso(now), repo_name, repo_path, branch, commit_hash, subject, files_changed, insertions, deletions),
            )
            return cur.rowcount > 0

    def record_browser_visit(
        self,
        browser: str,
        domain: str,
        url_scrubbed: str,
        title_scrubbed: str,
        ts: float,
        visit_count: int = 1,
    ) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO browser_events
                (ts, ts_iso, browser, domain, url_scrubbed, title_scrubbed, visit_count)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (ts, local_iso(ts), browser, domain, url_scrubbed, title_scrubbed, visit_count),
            )
            return cur.rowcount > 0

    def record_screen_ocr(
        self,
        *,
        app_name: str,
        window_title: str,
        dhash: str,
        hamming: int,
        ocr_text_scrubbed: str,
        ocr_hash: str,
        ocr_lines: int = 0,
        keyframe_rel_path: str = "",
        image_bytes: int = 0,
        ts: float | None = None,
    ) -> int:
        now = ts if ts is not None else time.time()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO screen_ocr_events
                (ts, ts_iso, app_name, window_title, dhash, hamming, ocr_text_scrubbed,
                 ocr_hash, ocr_lines, keyframe_rel_path, image_bytes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now,
                    local_iso(now),
                    app_name,
                    window_title,
                    dhash,
                    hamming,
                    ocr_text_scrubbed,
                    ocr_hash,
                    ocr_lines,
                    keyframe_rel_path,
                    image_bytes,
                ),
            )
            return int(cur.lastrowid or 0)

    def record_media_asset(
        self,
        source: str,
        source_fingerprint: str,
        filename: str,
        rel_obsidian_path: str,
        media_type: str = "image",
        file_size: int = 0,
        app_hint: str = "",
        ocr_text: str = "",
        ts: float | None = None,
    ) -> bool:
        now = ts if ts is not None else time.time()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO media_assets
                (ts, ts_iso, source, source_fingerprint, filename, rel_obsidian_path,
                 media_type, file_size, app_hint, ocr_text)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (now, local_iso(now), source, source_fingerprint, filename, rel_obsidian_path, media_type, file_size, app_hint, ocr_text),
            )
            return cur.rowcount > 0

    def record_transition(
        self,
        from_state: str,
        to_state: str,
        work_seconds: int = 0,
        idle_seconds: int = 0,
        note: str = "",
        ts: float | None = None,
    ) -> None:
        now = ts if ts is not None else time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO state_transitions (ts, ts_iso, from_state, to_state, work_seconds, idle_seconds, note)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (now, local_iso(now), from_state, to_state, work_seconds, idle_seconds, note),
            )

    def record_reflection_run(
        self,
        trigger_type: str,
        period_start: float,
        period_end: float,
        status: str,
        model_used: str = "",
        output_path: str = "",
        summary_preview: str = "",
    ) -> None:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO reflection_runs
                (ts, ts_iso, trigger_type, period_start, period_end, status, model_used, output_path, summary_preview)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (now, local_iso(now), trigger_type, period_start, period_end, status, model_used, output_path, summary_preview[:500]),
            )

    # --- Queries ---

    def _query_window(self, table: str, since_ts: float, until_ts: float | None = None) -> list[dict[str, Any]]:
        end = until_ts if until_ts is not None else time.time()
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM {table} WHERE ts >= ? AND ts <= ? ORDER BY ts ASC",
                (since_ts, end),
            ).fetchall()
        return [dict(r) for r in rows]

    def query_activity(self, since_ts: float, until_ts: float | None = None) -> list[dict[str, Any]]:
        return self._query_window("activity_events", since_ts, until_ts)

    def query_shell(self, since_ts: float, until_ts: float | None = None) -> list[dict[str, Any]]:
        return self._query_window("shell_events", since_ts, until_ts)

    def query_git(self, since_ts: float, until_ts: float | None = None) -> list[dict[str, Any]]:
        return self._query_window("git_events", since_ts, until_ts)

    def query_browser(self, since_ts: float, until_ts: float | None = None) -> list[dict[str, Any]]:
        return self._query_window("browser_events", since_ts, until_ts)

    def query_screen_ocr(self, since_ts: float, until_ts: float | None = None) -> list[dict[str, Any]]:
        return self._query_window("screen_ocr_events", since_ts, until_ts)

    def query_transitions(self, since_ts: float, until_ts: float | None = None) -> list[dict[str, Any]]:
        return self._query_window("state_transitions", since_ts, until_ts)

    def count_screen_keyframes_since(self, since_ts: float) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM screen_ocr_events WHERE ts >= ? AND keyframe_rel_path != ''",
                (since_ts,),
            ).fetchone()
        return int(row[0]) if row else 0

    def counts_summary(self) -> dict[str, int]:
        with self._connect() as conn:
            return {
                "activity_events": conn.execute("SELECT COUNT(*) FROM activity_events").fetchone()[0],
                "shell_events": conn.execute("SELECT COUNT(*) FROM shell_events").fetchone()[0],
                "git_events": conn.execute("SELECT COUNT(*) FROM git_events").fetchone()[0],
                "browser_events": conn.execute("SELECT COUNT(*) FROM browser_events").fetchone()[0],
                "screen_ocr_events": conn.execute("SELECT COUNT(*) FROM screen_ocr_events").fetchone()[0],
                "media_assets": conn.execute("SELECT COUNT(*) FROM media_assets").fetchone()[0],
                "state_transitions": conn.execute("SELECT COUNT(*) FROM state_transitions").fetchone()[0],
                "reflection_runs": conn.execute("SELECT COUNT(*) FROM reflection_runs").fetchone()[0],
            }

    def prune_old_events(self, retention_days: int = 14) -> dict[str, int]:
        cutoff = time.time() - retention_days * 86400
        deleted: dict[str, int] = {}
        with self._connect() as conn:
            for table in (
                "activity_events",
                "shell_events",
                "browser_events",
                "screen_ocr_events",
                "state_transitions",
            ):
                cur = conn.execute(f"DELETE FROM {table} WHERE ts < ?", (cutoff,))
                deleted[table] = cur.rowcount
        return deleted

    # --- Kill Switch ---

    def set_paused(self, minutes: int | None = None, reason: str = "manual") -> dict[str, Any]:
        now = time.time()
        until = now + minutes * 60 if minutes else None
        payload = {
            "paused": True,
            "reason": reason,
            "paused_at": local_iso(now),
            "until_ts": until,
            "until_iso": local_iso(until) if until else None,
        }
        self.pause_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        self.append_audit("kill_switch_pause", "system", "local_collector", None, payload)
        return payload

    def resume(self) -> dict[str, Any]:
        prev = self.get_pause_status()
        self.pause_path.unlink(missing_ok=True)
        payload = {"paused": False, "resumed_at": local_iso()}
        self.append_audit("kill_switch_resume", "system", "local_collector", prev, payload)
        return payload

    def get_pause_status(self) -> dict[str, Any]:
        if not self.pause_path.exists():
            return {"paused": False}
        try:
            data = json.loads(self.pause_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"paused": False}
        until_ts = data.get("until_ts")
        if data.get("paused") and until_ts is not None and time.time() >= float(until_ts):
            self.pause_path.unlink(missing_ok=True)
            return {"paused": False, "auto_resumed": True}
        return data

    def is_paused(self) -> bool:
        return bool(self.get_pause_status().get("paused", False))

    # --- Pending Rest-Period Reflection ---

    def write_pending_reflection(self, payload: dict[str, Any]) -> Path:
        tmp = self.pending_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.pending_path)
        return self.pending_path

    def read_pending_reflection(self) -> dict[str, Any] | None:
        if not self.pending_path.exists():
            return None
        try:
            return json.loads(self.pending_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    def clear_pending_reflection(self) -> bool:
        if self.pending_path.exists():
            self.pending_path.unlink()
            return True
        return False

    # --- Reversible L3 Audit Log ---

    def append_audit(
        self,
        action: str,
        tier: str,
        target: str,
        before_snapshot: Any = None,
        after_snapshot: Any = None,
        reversible: bool = True,
        status: str = "ok",
    ) -> dict[str, Any]:
        entry = {
            "audit_id": uuid.uuid4().hex[:12],
            "ts": local_iso(),
            "action": action,
            "tier": tier,
            "target": target,
            "status": status,
            "reversible": reversible,
            "before": before_snapshot,
            "after": after_snapshot,
        }
        with self.audit_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def get_audit_by_id(self, audit_id: str) -> dict[str, Any] | None:
        if not self.audit_path.exists():
            return None
        for line in reversed(self.audit_path.read_text(encoding="utf-8").splitlines()):
            try:
                entry = json.loads(line)
                if entry.get("audit_id") == audit_id:
                    return entry
            except json.JSONDecodeError:
                continue
        return None

    def list_recent_audits(self, limit: int = 20) -> list[dict[str, Any]]:
        if not self.audit_path.exists():
            return []
        lines = self.audit_path.read_text(encoding="utf-8").splitlines()
        out: list[dict[str, Any]] = []
        for line in lines[-limit:]:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out
