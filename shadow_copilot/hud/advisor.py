"""Click-triggered HUD cursor processor: dual-path offline OCR, P0 shield, and DB backfeed."""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from ..integrations.mac_calendar import upcoming_mac_events
from ..privacy import PrivacyGuard
from ..sensors.screen import LOCKED_APPS, run_screen_helper
from ..storage import ShadowStorage


def atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def is_hud_muted(base_dir: Path) -> bool:
    state = read_json(base_dir / "cache" / "hud_control.json")
    return float(state.get("mute_until_ts", 0.0) or 0.0) > time.time()


def is_ai_advisor_alive(base_dir: Path, max_age_seconds: float = 20.0) -> bool:
    hb = read_json(base_dir / "cache" / "hud_ai_alive.json")
    ts = float(hb.get("ts", 0.0) or 0.0)
    return (time.time() - ts) <= max_age_seconds


def _check_upcoming_calendar_alert(cfg: dict[str, Any], base_dir: Path) -> dict[str, Any] | None:
    if not cfg.get("mac_calendar", {}).get("enabled", True):
        return None
    lookahead_min = int(cfg.get("hud", {}).get("calendar_lookahead_minutes", 45))
    cache_path = base_dir / "cache" / "hud_cal_cache.json"
    cache = read_json(cache_path)
    now = time.time()

    if now - float(cache.get("fetched_ts", 0.0) or 0.0) >= 300:
        try:
            res = upcoming_mac_events(hours=4)
            events = res.get("events", []) if res.get("ok") else []
        except Exception:
            events = []
        cache = {"fetched_ts": now, "events": events}
        atomic_write_json(cache_path, cache)

    now_dt = datetime.now().astimezone()
    for ev in cache.get("events", []):
        start_raw = str(ev.get("start", ""))
        title = str(ev.get("title", "")).strip()
        if not start_raw or not title:
            continue
        try:
            start_dt = datetime.fromisoformat(start_raw)
        except ValueError:
            continue
        mins_left = (start_dt - now_dt).total_seconds() / 60.0
        if 0 <= mins_left <= lookahead_min:
            return {
                "show": True,
                "p0_shield": False,
                "source": "calendar",
                "provider_label": "Calendar",
                "model": "local-calendar",
                "kind": "reminder",
                "task_label": f"Upcoming · in {int(round(mins_left))} min",
                "suggestion": f"Starting soon: {title} ({start_dt.strftime('%H:%M')}).",
                "todo_text": title,
                "calendar_title": title,
            }
    return None


def process_hud_cursor(
    cfg: dict[str, Any],
    storage: ShadowStorage,
    privacy: PrivacyGuard,
    *,
    runner=None,
) -> dict[str, Any]:
    """Consume hud_cursor.json written by ShadowHUD.app, run offline dual-path OCR, and update HUD state."""
    base_dir = storage.base_dir
    hud_cfg = cfg.get("hud", {})
    if not hud_cfg.get("enabled", True):
        return {"ok": True, "skipped": "hud_disabled"}
    if storage.is_paused() or is_hud_muted(base_dir):
        return {"ok": True, "skipped": "paused_or_muted"}

    cursor_path = base_dir / "cache" / "hud_cursor.json"
    if not cursor_path.exists():
        return {"ok": True, "skipped": "no_cursor"}

    cursor = read_json(cursor_path)
    cursor_ts = float(cursor.get("ts", 0.0) or 0.0)
    if cursor_ts <= 0:
        return {"ok": True, "skipped": "empty_cursor"}

    state_path = base_dir / "cache" / "hud_daemon_state.json"
    state = read_json(state_path)
    last_handled_ts = float(state.get("last_cursor_ts", 0.0) or 0.0)
    # Unconditional anti-replay: NEVER re-process the exact same cursor timestamp twice even when force=True!
    if cursor_ts <= last_handled_ts:
        return {"ok": True, "skipped": "already_handled"}

    now = time.time()
    force = bool(cursor.get("force", False))
    cooldown = int(hud_cfg.get("roi_cooldown_seconds", 2))
    app_name = str(cursor.get("app_name", "") or "Desktop")
    window_title = str(cursor.get("window_title", "") or "")
    bundle_id = str(cursor.get("bundle_id", "") or "")
    same_app = app_name == state.get("last_app", "")

    if not force and same_app and (now - float(state.get("last_roi_ts", 0.0) or 0.0) < cooldown):
        return {"ok": True, "skipped": "cooldown"}

    context_path = base_dir / "cache" / "hud_context.json"
    advice_path = base_dir / "cache" / "hud_advice.json"

    # Pre-capture P0 guard: drop before capturing any pixels
    blocked, reason = privacy.is_blocked_activity(app_name, window_title, bundle_id)
    if blocked or app_name in LOCKED_APPS:
        state["last_cursor_ts"] = cursor_ts
        state["last_app"] = app_name
        atomic_write_json(state_path, state)
        atomic_write_json(
            advice_path,
            {
                "ts": now,
                "context_id": "p0_shield",
                "show": False,
                "p0_shield": True,
                "source": "p0",
                "task_label": "Privacy Shield",
                "suggestion": "",
            },
        )
        return {"ok": True, "dropped_p0": True, "reason": reason or "locked"}

    mouse_display = int(cursor.get("mouse_display_id", 0) or 0)
    focus_crop = str(cursor.get("focus_crop", "") or "")
    trigger = str(cursor.get("trigger", "click") or "click")
    prev_dhash = "" if (force or not same_app or trigger == "click") else str(state.get("last_dhash", ""))
    helper_args = [
        "capture",
        "--allow-keyframe",
        "false",
        "--all-displays",
        "true",
        "--min-hamming",
        "4",
        "--ocr-level",
        "accurate",
        "--cap-width",
        "1440",
    ]
    if mouse_display > 0:
        helper_args.extend(["--mouse-display", str(mouse_display)])
    if focus_crop:
        helper_args.extend(["--focus-crop", focus_crop])
    if prev_dhash:
        helper_args.extend(["--prev-dhash", prev_dhash])
    if force:
        helper_args.append("--force")

    res = runner(helper_args) if runner is not None else run_screen_helper(helper_args, timeout=12, low_priority=False)
    state["last_cursor_ts"] = cursor_ts
    state["last_roi_ts"] = now
    state["last_app"] = app_name

    if not res.get("ok"):
        atomic_write_json(state_path, state)
        return {"ok": False, "error": res.get("error", "roi_capture_failed")}

    if not res.get("changed") and not force:
        atomic_write_json(state_path, state)
        return {"ok": True, "changed": False}

    raw_ocr = str(res.get("ocr_text", "")).strip()
    raw_focus = str(res.get("focus_ocr_text", "")).strip()
    ocr_blocked, ocr_reason = privacy.is_blocked_activity(app_name, f"{raw_focus}\n{raw_ocr}", bundle_id)
    if ocr_blocked:
        state["last_dhash"] = res.get("dhash", prev_dhash)
        atomic_write_json(state_path, state)
        atomic_write_json(
            advice_path,
            {
                "ts": now,
                "context_id": "p0_shield",
                "show": False,
                "p0_shield": True,
                "source": "p0",
                "task_label": "Privacy Shield",
                "suggestion": "",
            },
        )
        return {"ok": True, "dropped_p0": True, "stage": "post_ocr", "reason": ocr_reason}

    scrubbed_ocr = privacy.scrub_text(raw_ocr, max_len=3600)
    scrubbed_focus = privacy.scrub_text(raw_focus, max_len=1500)
    clean_title = privacy.scrub_text(window_title, max_len=140)
    recent_browsers = storage.query_browser(now - 900, now)[-5:]
    recent_urls = [f"{b['title_scrubbed']} ({b['url_scrubbed']})" for b in recent_browsers]

    norm_x_val = float(cursor.get("norm_x", 0.5) or 0.5)
    norm_y_val = float(cursor.get("norm_y", 0.5) or 0.5)
    h_zone = "Left Sidebar" if norm_x_val < 0.26 else ("Right Pane" if norm_x_val > 0.74 else "Main Content")
    v_zone = "Top" if norm_y_val < 0.25 else ("Bottom" if norm_y_val > 0.78 else "Middle")
    click_zone = f"{h_zone} / {v_zone} ({int(round(norm_x_val * 100))}%, {int(round(norm_y_val * 100))}%)"

    ctx_id = hashlib.sha256(
        f"{app_name}|{clean_title}|{scrubbed_focus[:350]}|{scrubbed_ocr[:250]}".encode("utf-8")
    ).hexdigest()[:12]
    context = {
        "ts": now,
        "context_id": ctx_id,
        "trigger": trigger,
        "force": force,
        "app_name": app_name,
        "window_title": clean_title,
        "click_zone": click_zone,
        "focus_ocr_text": scrubbed_focus,
        "ocr_text": scrubbed_ocr,
        "recent_urls": recent_urls,
        "p0_blocked": False,
    }
    atomic_write_json(context_path, context)

    # Backfeed high-signal click-focus observations into SQLite for rest/nightly reflections
    stored_ocr_text = (
        f"[Click Focus]\n{scrubbed_focus}\n\n[Full Screen]\n{scrubbed_ocr[:900]}"
        if (trigger == "click" and scrubbed_focus)
        else scrubbed_ocr[:1800]
    )
    if len(stored_ocr_text.strip()) >= 20 and ctx_id != state.get("last_recorded_ctx_id", ""):
        norm_x = round(norm_x_val * 100)
        norm_y = round(norm_y_val * 100)
        tag = f"[Click @{norm_x}%,{norm_y}%]" if trigger == "click" else f"[Screen:{trigger}]"
        rec_title = f"{tag} {clean_title}".strip()[:160]
        try:
            storage.record_screen_ocr(
                app_name=app_name,
                window_title=rec_title,
                dhash=str(res.get("dhash", "")),
                hamming=int(res.get("hamming", 0)),
                ocr_text_scrubbed=stored_ocr_text[:2400],
                ocr_hash=ctx_id,
                ocr_lines=int(res.get("ocr_lines", 0)),
                keyframe_rel_path="",
                image_bytes=0,
                ts=now,
            )
            state["last_recorded_ctx_id"] = ctx_id
        except Exception:
            pass

    state["last_dhash"] = res.get("dhash", prev_dhash)
    atomic_write_json(state_path, state)

    ctrl = read_json(base_dir / "cache" / "hud_control.json")
    dismissed_ids = set(ctrl.get("dismissed_context_ids", []) or [])
    if not force and ctx_id in dismissed_ids:
        return {"ok": True, "context_id": ctx_id, "dismissed": True}

    if runner is None:
        cal_card = _check_upcoming_calendar_alert(cfg, base_dir)
        if cal_card:
            cal_card["ts"] = now
            cal_card["context_id"] = ctx_id
            cal_card["ttl_seconds"] = int(hud_cfg.get("card_ttl_seconds", 35))
            atomic_write_json(advice_path, cal_card)
            return {"ok": True, "context_id": ctx_id, "calendar_alert": True}

    return {
        "ok": True,
        "context_id": ctx_id,
        "delegated_to_ai": is_ai_advisor_alive(base_dir),
        "ocr_chars": len(scrubbed_ocr),
    }
