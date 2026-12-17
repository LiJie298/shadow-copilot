"""Native macOS Screen Perception Engine (parallel multi-display capture + offline Apple Vision OCR)."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import time
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from ..config import PROJECT_ROOT, ensure_shadow_home, get_shadow_home
from ..privacy import PrivacyGuard
from ..storage import ShadowStorage
from .desktop import DesktopSnapshot, capture_desktop_snapshot

SWIFT_SRC = PROJECT_ROOT / "native" / "ShadowScreen.swift"
LOCKED_APPS = {"loginwindow", "ScreenSaverEngine", "LockScreen"}


def default_screen_bin() -> Path:
    return ensure_shadow_home(get_shadow_home()) / "bin" / "shadow-screen"


def ensure_screen_binary(bin_path: Path | None = None) -> Path:
    """Compile native/ShadowScreen.swift -> ~/.shadow_copilot/bin/shadow-screen if missing or stale."""
    target = bin_path or default_screen_bin()
    target.parent.mkdir(parents=True, exist_ok=True)
    needs_build = not target.exists()
    if not needs_build and SWIFT_SRC.exists():
        needs_build = SWIFT_SRC.stat().st_mtime > target.stat().st_mtime
    if needs_build:
        subprocess.run(
            [
                "swiftc",
                "-O",
                "-parse-as-library",
                "-framework",
                "CoreGraphics",
                "-framework",
                "ImageIO",
                "-framework",
                "ScreenCaptureKit",
                "-framework",
                "UniformTypeIdentifiers",
                "-framework",
                "Vision",
                str(SWIFT_SRC),
                "-o",
                str(target),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=90,
        )
    return target


def run_screen_helper(
    args: list[str],
    timeout: int = 25,
    bin_path: Path | None = None,
    low_priority: bool = True,
) -> dict[str, Any]:
    binary = ensure_screen_binary(bin_path)
    cmd = ["nice", "-n", "15", str(binary), *args] if low_priority else [str(binary), *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    out = (proc.stdout or "").strip()
    if not out:
        return {"ok": False, "error": (proc.stderr or f"exit_{proc.returncode}").strip()}
    try:
        return json.loads(out.splitlines()[-1])
    except json.JSONDecodeError:
        return {"ok": False, "error": f"invalid_json: {out[:200]}"}


def mac_screen_status(bin_path: Path | None = None) -> dict[str, Any]:
    return run_screen_helper(["status"], timeout=10, bin_path=bin_path, low_priority=False)


def mac_screen_authorize(bin_path: Path | None = None) -> dict[str, Any]:
    return run_screen_helper(["authorize"], timeout=30, bin_path=bin_path, low_priority=False)


def ocr_image_file(image_path: Path, bin_path: Path | None = None) -> dict[str, Any]:
    return run_screen_helper(["ocr", "--image", str(image_path)], timeout=30, bin_path=bin_path, low_priority=False)


def _safe_slug(name: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff_-]+", "_", name.strip()).strip("_")
    return (cleaned or "Desktop")[:32]


def _normalize_for_dedup(text: str) -> str:
    cleaned = re.sub(r"\b\d{1,2}:\d{2}(?::\d{2})?\b", "", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip().lower()
    return cleaned[:1500]


def _text_similarity(a: str, b: str) -> float:
    na = _normalize_for_dedup(a)
    nb = _normalize_for_dedup(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return SequenceMatcher(None, na, nb).ratio()


def _load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def capture_screen_perception(
    cfg: dict[str, Any],
    storage: ShadowStorage,
    privacy: PrivacyGuard,
    snap: DesktopSnapshot | None = None,
    *,
    force: bool = False,
    runner=None,
) -> dict[str, Any]:
    """Perform one P0-guarded, change-triggered screen perception + offline Vision OCR cycle."""
    sp_cfg = cfg.get("screen_perception", {})
    if not force and not sp_cfg.get("enabled", True):
        return {"ok": True, "skipped": "disabled"}
    if storage.is_paused():
        return {"ok": True, "skipped": "paused"}

    current_snap = snap or capture_desktop_snapshot(
        window_title_enabled=bool(cfg.get("sensing", {}).get("window_title_enabled", True))
    )
    app_name = current_snap.app_name or "Unknown"
    window_title = current_snap.window_title or ""

    if not force:
        if current_snap.screen_locked or app_name in LOCKED_APPS:
            return {"ok": True, "skipped": "screen_locked"}
        max_idle = int(sp_cfg.get("max_idle_seconds", 60))
        if current_snap.idle_seconds > max_idle:
            return {"ok": True, "skipped": "idle", "idle_seconds": current_snap.idle_seconds}

    blocked, reason = privacy.is_blocked_activity(app_name, window_title, current_snap.bundle_id)
    if blocked:
        return {"ok": True, "dropped_p0": True, "stage": "pre_capture", "reason": reason}

    state_path = storage.base_dir / "cache" / "screen_perception_state.json"
    state = _load_state(state_path)
    now = time.time()

    if not force and state.get("unauthorized_until_ts", 0) > now:
        return {"ok": True, "skipped": "unauthorized_backoff"}

    prev_dhash = "" if force else str(state.get("last_dhash", ""))
    prev_app = str(state.get("last_app", ""))
    last_kf_ts = float(state.get("last_keyframe_ts", 0.0))
    kf_min_interval = int(sp_cfg.get("keyframe_min_interval_seconds", 120))
    max_kf_day = int(sp_cfg.get("max_keyframes_per_day", 80))

    dt_now = datetime.now().astimezone()
    day_start = dt_now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    today_keyframes = storage.count_screen_keyframes_since(day_start)
    app_switched = bool(prev_app and prev_app != app_name)
    allow_keyframe = (
        today_keyframes < max_kf_day
        and (force or app_switched or (now - last_kf_ts >= kf_min_interval))
    )

    month_str = dt_now.strftime("%Y-%m")
    day_str = dt_now.strftime("%Y-%m-%d")
    ts_tag = dt_now.strftime("%H%M%S")
    obs_cfg = cfg.get("obsidian", {})
    vault_raw = str(obs_cfg.get("vault_path", "") or "").strip() if obs_cfg.get("enabled") else ""
    shadow_subdir = str(obs_cfg.get("shadow_subdir", "Shadow") or "Shadow")
    rel_keyframe = f"{shadow_subdir}/Assets/{month_str}/{day_str}/screen_{ts_tag}_{_safe_slug(app_name)}.jpg"
    out_jpg = (
        Path(vault_raw).expanduser() / rel_keyframe
        if vault_raw
        else storage.base_dir / "cache" / "keyframes" / day_str / f"screen_{ts_tag}_{_safe_slug(app_name)}.jpg"
    )

    helper_args = [
        "capture",
        "--min-hamming",
        str(int(sp_cfg.get("min_hamming", 5))),
        "--keyframe-hamming",
        str(int(sp_cfg.get("keyframe_hamming", 14))),
        "--max-width",
        str(int(sp_cfg.get("jpeg_max_width", 1440))),
        "--quality",
        str(float(sp_cfg.get("jpeg_quality", 0.62))),
        "--allow-keyframe",
        "true" if allow_keyframe else "false",
    ]
    if prev_dhash:
        helper_args.extend(["--prev-dhash", prev_dhash])
    if allow_keyframe:
        helper_args.extend(["--out-jpg", str(out_jpg)])
    if force:
        helper_args.append("--force")

    call_fn = runner or run_screen_helper
    res = call_fn(helper_args)

    if not res.get("ok"):
        if res.get("error") == "screen_recording_not_authorized":
            state["unauthorized_until_ts"] = now + 300
            _save_state(state_path, state)
        return {"ok": False, "error": res.get("error", "capture_failed"), "authorized": res.get("authorized", False)}

    state.pop("unauthorized_until_ts", None)

    if not res.get("changed"):
        _save_state(state_path, state)
        return {"ok": True, "changed": False, "dhash": res.get("dhash", ""), "hamming": res.get("hamming", 0)}

    saved_path = Path(res["image_path"]) if res.get("saved_keyframe") and res.get("image_path") else None
    raw_ocr = str(res.get("ocr_text", "")).strip()

    ocr_blocked, ocr_reason = privacy.is_blocked_activity(app_name, raw_ocr, current_snap.bundle_id)
    if ocr_blocked:
        if saved_path and saved_path.exists():
            saved_path.unlink(missing_ok=True)
        state["last_dhash"] = res.get("dhash", prev_dhash)
        state["last_app"] = app_name
        _save_state(state_path, state)
        return {"ok": True, "dropped_p0": True, "stage": "post_ocr", "reason": ocr_reason}

    scrubbed_ocr = privacy.scrub_text(raw_ocr, max_len=2400)
    min_chars = int(sp_cfg.get("min_ocr_chars", 15))
    if not force and len(scrubbed_ocr) < min_chars:
        if saved_path and saved_path.exists():
            saved_path.unlink(missing_ok=True)
        state["last_dhash"] = res.get("dhash", prev_dhash)
        state["last_app"] = app_name
        _save_state(state_path, state)
        return {"ok": True, "skipped": "too_little_text", "chars": len(scrubbed_ocr)}

    dedup_ratio = float(sp_cfg.get("text_dedup_ratio", 0.85))
    prev_ocr = str(state.get("last_ocr_text", ""))
    sim = _text_similarity(scrubbed_ocr, prev_ocr) if (prev_app == app_name and prev_ocr) else 0.0
    if not force and sim >= dedup_ratio:
        if saved_path and saved_path.exists():
            saved_path.unlink(missing_ok=True)
        state["last_dhash"] = res.get("dhash", prev_dhash)
        _save_state(state_path, state)
        return {"ok": True, "skipped": "duplicate_ocr_text", "similarity": round(sim, 3)}

    clean_title = privacy.scrub_text(window_title, max_len=160)
    ocr_hash = hashlib.sha256(scrubbed_ocr.encode("utf-8")).hexdigest()[:16]
    stored_rel = rel_keyframe if (saved_path and saved_path.exists()) else ""
    image_bytes = int(res.get("image_bytes", 0)) if stored_rel else 0

    row_id = storage.record_screen_ocr(
        app_name=app_name,
        window_title=clean_title,
        dhash=str(res.get("dhash", "")),
        hamming=int(res.get("hamming", 0)),
        ocr_text_scrubbed=scrubbed_ocr,
        ocr_hash=ocr_hash,
        ocr_lines=int(res.get("ocr_lines", 0)),
        keyframe_rel_path=stored_rel,
        image_bytes=image_bytes,
        ts=now,
    )

    if stored_rel and saved_path:
        storage.record_media_asset(
            source="mac_screen_keyframe",
            source_fingerprint=f"mac_screen:{res.get('dhash', '')}:{int(now)}",
            filename=saved_path.name,
            rel_obsidian_path=stored_rel,
            media_type="image",
            file_size=image_bytes,
            app_hint=app_name,
            ocr_text=scrubbed_ocr[:600],
            ts=now,
        )
        state["last_keyframe_ts"] = now

    state["last_dhash"] = res.get("dhash", prev_dhash)
    state["last_app"] = app_name
    state["last_ocr_text"] = scrubbed_ocr[:1600]
    _save_state(state_path, state)

    return {
        "ok": True,
        "changed": True,
        "stored_id": row_id,
        "app_name": app_name,
        "hamming": res.get("hamming", 0),
        "ocr_chars": len(scrubbed_ocr),
        "ocr_lines": res.get("ocr_lines", 0),
        "saved_keyframe": bool(stored_rel),
        "keyframe_rel_path": stored_rel,
        "image_bytes": image_bytes,
        "duration_ms": res.get("duration_ms", 0),
    }


def prune_expired_screen_keyframes(cfg: dict[str, Any], base_dir: Path | None = None) -> int:
    """Delete auto-captured `screen_*.jpg` keyframes older than retention_days."""
    sp_cfg = cfg.get("screen_perception", {})
    retention_days = int(sp_cfg.get("keyframe_retention_days", 14))
    if retention_days <= 0:
        return 0
    roots: list[Path] = []
    obs_cfg = cfg.get("obsidian", {})
    if obs_cfg.get("enabled") and obs_cfg.get("vault_path"):
        roots.append(Path(obs_cfg["vault_path"]).expanduser() / obs_cfg.get("shadow_subdir", "Shadow") / "Assets")
    roots.append((base_dir or get_shadow_home()) / "cache" / "keyframes")

    cutoff = time.time() - retention_days * 86400
    removed = 0
    for root in roots:
        if not root.exists():
            continue
        for img in root.rglob("screen_*.jpg"):
            try:
                if img.is_file() and img.stat().st_mtime < cutoff:
                    img.unlink(missing_ok=True)
                    removed += 1
            except OSError:
                continue
    return removed
