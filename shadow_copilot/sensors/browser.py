"""Read-only browser history collector (Chrome / Arc / Safari) with P0 domain & query scrubbing."""

from __future__ import annotations

import shutil
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from ..privacy import PrivacyGuard
from ..storage import ShadowStorage

WEBKIT_EPOCH_OFFSET = 11644473600
COREDATA_EPOCH_OFFSET = 978307200

SENSITIVE_QUERY_KEYS = {
    "token", "access_token", "refresh_token", "id_token", "code", "auth",
    "key", "api_key", "apikey", "secret", "password", "passwd", "session",
    "sid", "sig", "signature", "ticket", "jwt",
}


def sanitize_url(raw_url: str, blocked_domains: set[str]) -> tuple[str | None, str]:
    """Return (clean_url, domain) or (None, reason) if P0-blocked."""
    try:
        parsed = urlparse(raw_url)
    except Exception:
        return None, "invalid_url"
    if parsed.scheme not in ("http", "https"):
        return None, f"non_http_scheme:{parsed.scheme}"
    host = (parsed.hostname or "").lower()
    if not host:
        return None, "missing_host"
    for blocked in blocked_domains:
        b = blocked.lower().strip()
        if b and (host == b or host.endswith(f".{b}") or b in host):
            return None, f"blocked_domain:{b}"
    clean_pairs = [
        (k, "[REDACTED]" if k.lower() in SENSITIVE_QUERY_KEYS else v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
    ]
    netloc = host if not parsed.port else f"{host}:{parsed.port}"
    clean = urlunparse((parsed.scheme, netloc, parsed.path, "", urlencode(clean_pairs), ""))
    return clean[:320], host


def _copy_sqlite_readonly(src: Path, tmp_dir: Path, name: str) -> Path | None:
    if not src.exists():
        return None
    dst = tmp_dir / name
    try:
        shutil.copy2(src, dst)
        for suffix in ("-wal", "-shm"):
            side = Path(str(src) + suffix)
            if side.exists():
                try:
                    shutil.copy2(side, Path(str(dst) + suffix))
                except OSError:
                    pass
        return dst
    except OSError:
        return None


def _scan_chromium_history(
    browser: str,
    history_path: Path,
    since_ts: float,
    blocked_domains: set[str],
    storage: ShadowStorage,
    privacy: PrivacyGuard,
) -> tuple[int, str]:
    with tempfile.TemporaryDirectory() as tmp:
        snap = _copy_sqlite_readonly(history_path, Path(tmp), f"{browser}_history.db")
        if snap is None:
            return 0, "unavailable_or_permission_denied"
        inserted = 0
        min_webkit = int((since_ts + WEBKIT_EPOCH_OFFSET) * 1_000_000)
        try:
            conn = sqlite3.connect(f"file:{snap}?mode=ro", uri=True, timeout=5)
            rows = conn.execute(
                """
                SELECT u.url, u.title, v.visit_time, u.visit_count
                FROM visits v
                JOIN urls u ON v.url = u.id
                WHERE v.visit_time >= ?
                ORDER BY v.visit_time ASC
                LIMIT 500
                """,
                (min_webkit,),
            ).fetchall()
            conn.close()
        except sqlite3.Error as exc:
            return 0, f"sqlite_error:{exc}"

        for raw_url, raw_title, visit_time, visit_count in rows:
            clean_url, domain = sanitize_url(raw_url or "", blocked_domains)
            if clean_url is None:
                continue
            blocked, _ = privacy.is_blocked_activity(browser, raw_title or "")
            if blocked:
                continue
            ts = float(int(visit_time / 1_000_000.0 - WEBKIT_EPOCH_OFFSET))
            clean_title = privacy.scrub_text(raw_title or "", max_len=160)
            if storage.record_browser_visit(
                browser=browser,
                domain=domain,
                url_scrubbed=clean_url,
                title_scrubbed=clean_title,
                ts=ts,
                visit_count=int(visit_count or 1),
            ):
                inserted += 1
        return inserted, "ok"


def _scan_safari_history(
    history_path: Path,
    since_ts: float,
    blocked_domains: set[str],
    storage: ShadowStorage,
    privacy: PrivacyGuard,
) -> tuple[int, str]:
    with tempfile.TemporaryDirectory() as tmp:
        snap = _copy_sqlite_readonly(history_path, Path(tmp), "safari_history.db")
        if snap is None:
            return 0, "permission_denied_needs_full_disk_access"
        inserted = 0
        min_cd = since_ts - COREDATA_EPOCH_OFFSET
        try:
            conn = sqlite3.connect(f"file:{snap}?mode=ro", uri=True, timeout=5)
            rows = conn.execute(
                """
                SELECT i.url, v.title, v.visit_time, i.visit_count
                FROM history_visits v
                JOIN history_items i ON v.history_item = i.id
                WHERE v.visit_time >= ?
                ORDER BY v.visit_time ASC
                LIMIT 500
                """,
                (min_cd,),
            ).fetchall()
            conn.close()
        except sqlite3.Error as exc:
            return 0, f"sqlite_error:{exc}"

        for raw_url, raw_title, visit_time, visit_count in rows:
            clean_url, domain = sanitize_url(raw_url or "", blocked_domains)
            if clean_url is None:
                continue
            blocked, _ = privacy.is_blocked_activity("Safari", raw_title or "")
            if blocked:
                continue
            ts = float(int(float(visit_time) + COREDATA_EPOCH_OFFSET))
            clean_title = privacy.scrub_text(raw_title or "", max_len=160)
            if storage.record_browser_visit(
                browser="Safari",
                domain=domain,
                url_scrubbed=clean_url,
                title_scrubbed=clean_title,
                ts=ts,
                visit_count=int(visit_count or 1),
            ):
                inserted += 1
        return inserted, "ok"


def scan_browsers(
    browser_cfg: dict[str, Any],
    storage: ShadowStorage,
    privacy: PrivacyGuard,
    since_hours: float = 24.0,
) -> dict[str, Any]:
    if not browser_cfg.get("enabled", True):
        return {"ok": True, "skipped": "disabled"}

    since_ts = time.time() - since_hours * 3600
    blocked_domains = {d.lower() for d in browser_cfg.get("blocked_domains", [])}
    results: dict[str, Any] = {}
    total_new = 0

    for label, key in (("Chrome", "chrome_history"), ("Arc", "arc_history")):
        raw = str(browser_cfg.get(key, "") or "").strip()
        if not raw:
            continue
        p = Path(raw).expanduser()
        if p.exists():
            count, status = _scan_chromium_history(label, p, since_ts, blocked_domains, storage, privacy)
            results[label] = {"new_visits": count, "status": status}
            total_new += count

    safari_raw = str(browser_cfg.get("safari_history", "") or "").strip()
    if safari_raw:
        safari_p = Path(safari_raw).expanduser()
        if safari_p.exists():
            count, status = _scan_safari_history(safari_p, since_ts, blocked_domains, storage, privacy)
            results["Safari"] = {"new_visits": count, "status": status}
            total_new += count

    return {"ok": True, "total_new": total_new, "browsers": results}
