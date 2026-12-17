"""Compile, configure runtime.json, launch, stop, and inspect native macOS ShadowHUD.app."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import Any

from ..config import PROJECT_ROOT, ensure_shadow_home, get_shadow_home, load_config
from ..providers import build_provider

SWIFT_SRC = PROJECT_ROOT / "native" / "ShadowHUD.swift"

HUD_INFO_PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>en</string>
  <key>CFBundleExecutable</key>
  <string>ShadowHUD</string>
  <key>CFBundleIdentifier</key>
  <string>io.shadowcopilot.HUD</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>Shadow Copilot</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>0.1.0</string>
  <key>CFBundleVersion</key>
  <string>1</string>
  <key>LSUIElement</key>
  <true/>
  <key>NSHighResolutionCapable</key>
  <true/>
</dict>
</plist>
"""


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def hud_app_bundle(base_dir: Path | None = None) -> Path:
    home = ensure_shadow_home(base_dir or get_shadow_home())
    return home / "bin" / "ShadowHUD.app"


def write_runtime_manifest(cfg: dict[str, Any] | None = None, base_dir: Path | None = None) -> Path:
    """Write ~/.shadow_copilot/runtime.json so ShadowHUD.app has zero hardcoded user paths."""
    home = ensure_shadow_home(base_dir or get_shadow_home())
    active_cfg = cfg or load_config()
    obs_cfg = active_cfg.get("obsidian", {})
    cli_path = PROJECT_ROOT / "scripts" / "shadow-copilot"
    provider = build_provider(active_cfg, tier="fast")
    manifest = {
        "cli_path": str(cli_path),
        "obsidian_vault": str(obs_cfg.get("vault_path", "") or "") if obs_cfg.get("enabled") else "",
        "shadow_subdir": str(obs_cfg.get("shadow_subdir", "Shadow") or "Shadow"),
        "provider_label": provider.display_name,
    }
    target = home / "runtime.json"
    _atomic_write_json(target, manifest)
    return target


def ensure_compiled_hud_app(base_dir: Path | None = None) -> Path:
    """Compile native/ShadowHUD.swift -> ~/.shadow_copilot/bin/ShadowHUD.app if missing or stale."""
    app_bundle = hud_app_bundle(base_dir)
    contents = app_bundle / "Contents"
    macos = contents / "MacOS"
    plist = contents / "Info.plist"
    binary = macos / "ShadowHUD"

    plist_stale = (not plist.exists()) or (plist.read_text(encoding="utf-8", errors="ignore") != HUD_INFO_PLIST)
    bin_stale = (not binary.exists()) or (binary.stat().st_mtime < SWIFT_SRC.stat().st_mtime)
    if not plist_stale and not bin_stale:
        return app_bundle

    macos.mkdir(parents=True, exist_ok=True)
    plist.write_text(HUD_INFO_PLIST, encoding="utf-8")

    proc = subprocess.run(
        [
            "swiftc",
            "-O",
            "-parse-as-library",
            "-framework",
            "AppKit",
            "-framework",
            "CoreGraphics",
            "-framework",
            "Foundation",
            "-framework",
            "SwiftUI",
            str(SWIFT_SRC),
            "-o",
            str(binary),
        ],
        capture_output=True,
        text=True,
        timeout=90,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Failed compiling ShadowHUD.app: {proc.stderr.strip()}")

    subprocess.run(
        ["codesign", "--force", "--deep", "--sign", "-", str(app_bundle)],
        capture_output=True,
        text=True,
        timeout=20,
    )
    return app_bundle


def is_hud_running(base_dir: Path | None = None) -> tuple[bool, int | None]:
    binary = str(hud_app_bundle(base_dir) / "Contents" / "MacOS" / "ShadowHUD")
    proc = subprocess.run(["pgrep", "-f", binary], capture_output=True, text=True)
    if proc.returncode != 0 or not proc.stdout.strip():
        return False, None
    first = proc.stdout.strip().splitlines()[0]
    return True, int(first) if first.isdigit() else None


def stop_hud(base_dir: Path | None = None) -> dict[str, Any]:
    binary = str(hud_app_bundle(base_dir) / "Contents" / "MacOS" / "ShadowHUD")
    running, pid = is_hud_running(base_dir)
    if running:
        subprocess.run(["pkill", "-f", binary], capture_output=True)
        time.sleep(0.5)
    return {"ok": True, "was_running": running, "prev_pid": pid}


def start_hud(cfg: dict[str, Any] | None = None, rebuild: bool = False, base_dir: Path | None = None) -> dict[str, Any]:
    write_runtime_manifest(cfg, base_dir=base_dir)
    if rebuild:
        stop_hud(base_dir)
    app_bundle = ensure_compiled_hud_app(base_dir)
    running, pid = is_hud_running(base_dir)
    if not running:
        subprocess.run(["open", "-g", "-a", str(app_bundle)], check=True, timeout=15)
        time.sleep(0.8)
        running, pid = is_hud_running(base_dir)
    return {"ok": running, "running": running, "pid": pid, "app": str(app_bundle)}


def hud_status(base_dir: Path | None = None) -> dict[str, Any]:
    home = ensure_shadow_home(base_dir or get_shadow_home())
    running, pid = is_hud_running(home)
    advice = _read_json(home / "cache" / "hud_advice.json")
    ctrl = _read_json(home / "cache" / "hud_control.json")
    mute_until = float(ctrl.get("mute_until_ts", 0.0) or 0.0)
    return {
        "ok": True,
        "running": running,
        "pid": pid,
        "app": str(hud_app_bundle(home)),
        "muted": mute_until > time.time(),
        "latest_advice": advice or None,
    }


def emit_demo_hud_card(cfg: dict[str, Any] | None = None, base_dir: Path | None = None) -> dict[str, Any]:
    """Emit an instant demo card so users can test double-tap Option + Enter copy immediately."""
    home = ensure_shadow_home(base_dir or get_shadow_home())
    active_cfg = cfg or load_config()
    provider = build_provider(active_cfg, tier="fast")
    card = {
        "ts": time.time(),
        "context_id": f"welcome_{int(time.time())}",
        "show": True,
        "p0_shield": False,
        "source": "ai",
        "provider_label": provider.display_name,
        "model": provider.model,
        "kind": "insight",
        "task_label": "Shadow Copilot Ready",
        "suggestion": "Click anywhere for 84px ripple + local OCR. Double-tap ⌥ Option to pick, ↩ Enter to copy:",
        "options": [
            {
                "title": "Quick Test · Press ↩ to copy",
                "copy_text": "Shadow Copilot is live — local Apple Vision OCR + multi-provider AI at your cursor.",
            },
            {
                "title": "Deep Reasoning · Press ⌘↩",
                "copy_text": "Investigate the bottleneck in this trace and propose a zero-regression fix.",
            },
        ],
        "todo_text": "Try Shadow Copilot click-to-copilot + double-tap Option copy workflow",
        "calendar_title": "Review Shadow Copilot setup",
        "ai_action_label": "Let AI Do It",
        "ai_task_prompt": "Summarize my recent work context and suggest the highest-leverage next step.",
        "ttl_seconds": 40,
    }
    _atomic_write_json(home / "cache" / "hud_advice.json", card)
    return {"ok": True, "card": card}
