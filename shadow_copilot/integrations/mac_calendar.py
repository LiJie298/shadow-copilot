"""Native macOS Calendar (EventKit) bridge with deduplication, iCloud sync, and reversible undo."""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from ..config import PROJECT_ROOT, ensure_shadow_home, get_shadow_home
from ..storage import ShadowStorage

SWIFT_SRC = PROJECT_ROOT / "native" / "ShadowCalendar.swift"

INFO_PLIST_XML = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>en</string>
  <key>CFBundleExecutable</key>
  <string>ShadowCalendar</string>
  <key>CFBundleIdentifier</key>
  <string>io.shadowcopilot.Calendar</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>Shadow Copilot Calendar</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>0.1.0</string>
  <key>CFBundleVersion</key>
  <string>1</string>
  <key>LSUIElement</key>
  <true/>
  <key>NSCalendarsFullAccessUsageDescription</key>
  <string>Shadow Copilot creates personal reminders and focus blocks in your macOS Calendar (synced via iCloud).</string>
  <key>NSCalendarsUsageDescription</key>
  <string>Shadow Copilot creates personal reminders and focus blocks in your macOS Calendar.</string>
</dict>
</plist>
"""


def compiled_calendar_app(base_dir: Path | None = None) -> Path:
    home = ensure_shadow_home(base_dir or get_shadow_home())
    return home / "bin" / "ShadowCalendar.app"


def ensure_compiled_calendar_bin(base_dir: Path | None = None) -> Path:
    """Build ~/.shadow_copilot/bin/ShadowCalendar.app as an LSUIElement bundle."""
    app_bundle = compiled_calendar_app(base_dir)
    contents_dir = app_bundle / "Contents"
    macos_dir = contents_dir / "MacOS"
    plist_path = contents_dir / "Info.plist"
    binary = macos_dir / "ShadowCalendar"

    plist_stale = (not plist_path.exists()) or (plist_path.read_text(encoding="utf-8", errors="ignore") != INFO_PLIST_XML)
    bin_stale = (not binary.exists()) or (binary.stat().st_mtime < SWIFT_SRC.stat().st_mtime)
    if not plist_stale and not bin_stale:
        return binary

    macos_dir.mkdir(parents=True, exist_ok=True)
    plist_path.write_text(INFO_PLIST_XML, encoding="utf-8")

    proc = subprocess.run(
        [
            "swiftc",
            "-O",
            "-framework",
            "AppKit",
            "-framework",
            "EventKit",
            "-framework",
            "Foundation",
            str(SWIFT_SRC),
            "-o",
            str(binary),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Failed compiling ShadowCalendar.app: {proc.stderr.strip()}")

    subprocess.run(
        ["codesign", "--force", "--deep", "--sign", "-", str(app_bundle)],
        capture_output=True,
        text=True,
        timeout=20,
    )
    return binary


def _run_cal(args: list[str], timeout: int = 35, background: bool = True) -> dict[str, Any]:
    ensure_compiled_calendar_bin()
    app_bundle = compiled_calendar_app()
    with tempfile.NamedTemporaryFile(prefix="shadow_cal_", suffix=".json", delete=False) as tf:
        out_path = Path(tf.name)
    try:
        open_cmd = ["open", "-W", "-n"]
        if background:
            open_cmd.append("-g")
        open_cmd.extend(["-a", str(app_bundle), "--args", *args, "--out-file", str(out_path)])
        proc = subprocess.run(open_cmd, capture_output=True, text=True, timeout=timeout)
        raw = out_path.read_text(encoding="utf-8").strip() if out_path.exists() else ""
        try:
            data = json.loads(raw) if raw else {"ok": False, "stderr": proc.stderr.strip()}
        except json.JSONDecodeError:
            data = {"ok": False, "stdout": raw, "stderr": proc.stderr.strip()}
        data["returncode"] = 0 if data.get("ok") else (proc.returncode or 2)
        return data
    finally:
        out_path.unlink(missing_ok=True)


def mac_calendar_status() -> dict[str, Any]:
    return _run_cal(["status"], timeout=15, background=True)


def mac_calendar_authorize() -> dict[str, Any]:
    return _run_cal(["authorize"], timeout=55, background=False)


def list_mac_calendars() -> dict[str, Any]:
    return _run_cal(["list-calendars"], timeout=10)


def upcoming_mac_events(hours: int = 48) -> dict[str, Any]:
    return _run_cal(["upcoming", "--hours", str(hours)], timeout=10)


def create_mac_calendar_event(
    cfg: dict[str, Any],
    storage: ShadowStorage,
    title: str,
    start_iso: str,
    end_iso: str,
    notes: str = "",
    calendar_name: str = "",
    alert_minutes: int = 15,
) -> dict[str, Any]:
    """L3 Green: create a personal reminder/focus event in macOS Calendar with audit logging."""
    if storage.is_paused():
        return {"ok": False, "error": "blocked_by_kill_switch"}
    clean = title.strip()
    if not clean:
        return {"ok": False, "error": "empty_title"}
    tagged = clean if clean.startswith("[Shadow]") else f"[Shadow] {clean}"

    cal_pref = calendar_name or str(cfg.get("mac_calendar", {}).get("calendar_name", "")).strip()
    args = [
        "create",
        "--title",
        tagged,
        "--start",
        start_iso,
        "--end",
        end_iso,
        "--alert-minutes",
        str(alert_minutes),
    ]
    if notes:
        args.extend(["--notes", notes])
    if cal_pref:
        args.extend(["--calendar", cal_pref])

    res = _run_cal(args, timeout=15)
    audit = storage.append_audit(
        action="mac_calendar_create_event",
        tier="green",
        target=tagged,
        before_snapshot=None,
        after_snapshot={
            "ok": res.get("ok"),
            "event_id": res.get("event_id", ""),
            "calendar": res.get("calendar", ""),
            "start": start_iso,
            "end": end_iso,
        },
        reversible=bool(res.get("ok") and res.get("event_id") and not res.get("deduplicated")),
        status="ok" if res.get("ok") else "failed",
    )
    res["audit_id"] = audit["audit_id"]
    return res


def delete_mac_calendar_event(event_id: str) -> dict[str, Any]:
    return _run_cal(["delete", "--id", event_id], timeout=15)
