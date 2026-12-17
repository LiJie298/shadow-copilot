"""Command-line interface for Shadow Copilot."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from .config import (
    PROJECT_ROOT,
    PROVIDER_PRESETS,
    build_preset_config,
    ensure_shadow_home,
    get_shadow_home,
    load_config,
    save_config,
)
from .daemon import ShadowDaemon
from .hud.advisor import is_ai_advisor_alive
from .hud.launcher import emit_demo_hud_card, hud_status, start_hud, stop_hud
from .hud.worker import HudAIWorker
from .integrations.mac_calendar import (
    create_mac_calendar_event,
    delete_mac_calendar_event,
    mac_calendar_authorize,
    mac_calendar_status,
)
from .integrations.notifier import notify_user
from .integrations.obsidian import append_todo_task
from .providers import build_provider
from .reflector import run_reflection
from .sensors.screen import mac_screen_authorize, mac_screen_status
from .storage import ShadowStorage
from .summarizer import build_window_digest


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _pid_alive(pid_path: Path) -> tuple[bool, int | None]:
    if not pid_path.exists():
        return False, None
    try:
        pid = int(pid_path.read_text(encoding="utf-8").strip())
        os.kill(pid, 0)
        return True, pid
    except (ValueError, OSError):
        return False, None


def _stop_pid(pid_path: Path) -> bool:
    alive, pid = _pid_alive(pid_path)
    if alive and pid is not None:
        try:
            os.kill(pid, signal.SIGTERM)
            time.sleep(0.4)
            return True
        except OSError:
            pass
    pid_path.unlink(missing_ok=True)
    return False


def _spawn_background_module(module: str, log_path: Path) -> int:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{PROJECT_ROOT}:{existing_pp}" if existing_pp else str(PROJECT_ROOT)
    fh = log_path.open("a", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", module],
        stdout=fh,
        stderr=fh,
        start_new_session=True,
        env=env,
    )
    return proc.pid


def cmd_init(args: argparse.Namespace) -> int:
    home = ensure_shadow_home()
    cfg = build_preset_config(
        provider=args.provider,
        fast_model=args.fast_model or "",
        deep_model=args.deep_model or "",
        base_url=args.base_url or "",
        obsidian_vault=args.obsidian_vault or "",
    )
    path = save_config(cfg)
    _print_json(
        {
            "ok": True,
            "config_path": str(path),
            "shadow_home": str(home),
            "provider": args.provider,
            "fast_model": cfg["llm"]["fast"]["model"],
            "deep_model": cfg["llm"]["deep"]["model"],
            "next_steps": [
                "Set your API key in environment or ~/.shadow_copilot/.env (skip if using ollama/antigravity)",
                "./scripts/shadow-copilot screen-auth",
                "./scripts/shadow-copilot start",
            ],
        }
    )
    return 0


def cmd_doctor(_args: argparse.Namespace) -> int:
    home = ensure_shadow_home()
    cfg = load_config()
    fast_p = build_provider(cfg, tier="fast")
    deep_p = build_provider(cfg, tier="deep")
    swiftc_path = shutil.which("swiftc") or ""
    daemon_ok, daemon_pid = _pid_alive(home / "daemon.pid")
    worker_ok, worker_pid = _pid_alive(home / "hud_worker.pid")

    screen_st = {"ok": False, "authorized": False}
    cal_st = {"ok": False, "ready": False}
    if swiftc_path:
        try:
            screen_st = mac_screen_status()
        except Exception as exc:
            screen_st = {"ok": False, "error": str(exc)}
        try:
            cal_st = mac_calendar_status()
        except Exception as exc:
            cal_st = {"ok": False, "error": str(exc)}

    _print_json(
        {
            "ok": bool(swiftc_path and fast_p.is_configured()),
            "shadow_home": str(home),
            "python": sys.version.split()[0],
            "swiftc": swiftc_path or "MISSING (run: xcode-select --install)",
            "providers": {
                "fast": {
                    "provider": fast_p.provider_name,
                    "model": fast_p.model,
                    "configured": fast_p.is_configured(),
                },
                "deep": {
                    "provider": deep_p.provider_name,
                    "model": deep_p.model,
                    "configured": deep_p.is_configured(),
                },
            },
            "permissions": {
                "screen_recording": screen_st,
                "mac_calendar": cal_st,
            },
            "processes": {
                "daemon": {"running": daemon_ok, "pid": daemon_pid},
                "hud_worker": {"running": worker_ok, "pid": worker_pid, "heartbeat_live": is_ai_advisor_alive(home)},
                "hud_app": hud_status(home),
            },
        }
    )
    return 0


def cmd_status(_args: argparse.Namespace) -> int:
    home = ensure_shadow_home()
    storage = ShadowStorage(home)
    daemon_ok, daemon_pid = _pid_alive(home / "daemon.pid")
    worker_ok, worker_pid = _pid_alive(home / "hud_worker.pid")
    _print_json(
        {
            "ok": True,
            "shadow_home": str(home),
            "pause": storage.get_pause_status(),
            "counts": storage.counts_summary(),
            "processes": {
                "daemon": {"running": daemon_ok, "pid": daemon_pid},
                "hud_worker": {"running": worker_ok, "pid": worker_pid},
                "hud_app": hud_status(home),
            },
        }
    )
    return 0


def cmd_start(args: argparse.Namespace) -> int:
    home = ensure_shadow_home()
    cfg = load_config()
    result: dict[str, Any] = {"ok": True}

    daemon_ok, daemon_pid = _pid_alive(home / "daemon.pid")
    if not daemon_ok:
        daemon_pid = _spawn_background_module("shadow_copilot.daemon", home / "logs" / "daemon.log")
    result["daemon"] = {"running": True, "pid": daemon_pid}

    worker_ok, worker_pid = _pid_alive(home / "hud_worker.pid")
    if not worker_ok:
        worker_pid = _spawn_background_module("shadow_copilot.hud.worker", home / "logs" / "hud_worker.log")
    result["hud_worker"] = {"running": True, "pid": worker_pid}

    if not args.no_hud:
        result["hud_app"] = start_hud(cfg, rebuild=bool(args.rebuild), base_dir=home)
    _print_json(result)
    return 0


def cmd_stop(_args: argparse.Namespace) -> int:
    home = ensure_shadow_home()
    _print_json(
        {
            "ok": True,
            "daemon_stopped": _stop_pid(home / "daemon.pid"),
            "hud_worker_stopped": _stop_pid(home / "hud_worker.pid"),
            "hud_app": stop_hud(home),
        }
    )
    return 0


def cmd_undo(args: argparse.Namespace) -> int:
    storage = ShadowStorage()
    entry = storage.get_audit_by_id(args.audit_id)
    if not entry:
        _print_json({"ok": False, "error": f"audit_id_not_found:{args.audit_id}"})
        return 1
    if not entry.get("reversible"):
        _print_json({"ok": False, "error": "action_not_reversible", "entry": entry})
        return 1

    action = entry.get("action")
    if action == "mac_calendar_create_event":
        event_id = str((entry.get("after") or {}).get("event_id", ""))
        if not event_id:
            _print_json({"ok": False, "error": "missing_event_id"})
            return 1
        res = delete_mac_calendar_event(event_id)
        storage.append_audit("undo_mac_calendar", "green", event_id, entry, res, reversible=False)
        _print_json(res)
        return 0 if res.get("ok") else 1

    if action == "obsidian_append_todo":
        target = Path(str(entry.get("target", "")))
        line = str((entry.get("before") or {}).get("line", ""))
        if target.exists() and line:
            text = target.read_text(encoding="utf-8", errors="replace")
            if line in text:
                target.write_text(text.replace(line, "", 1), encoding="utf-8")
                storage.append_audit("undo_todo", "green", str(target), entry, {"removed": True}, reversible=False)
                _print_json({"ok": True, "removed_from": str(target)})
                return 0
        _print_json({"ok": False, "error": "todo_line_not_found"})
        return 1

    _print_json({"ok": False, "error": f"unsupported_undo_action:{action}"})
    return 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="shadow-copilot",
        description="Shadow Copilot — Click-triggered macOS Liquid Glass AI Copilot & Rest-Period Reflector.",
    )
    sub = p.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Generate ~/.shadow_copilot/config.json for a chosen LLM provider")
    p_init.add_argument("--provider", choices=sorted(PROVIDER_PRESETS.keys()), default="deepseek")
    p_init.add_argument("--fast-model", default="")
    p_init.add_argument("--deep-model", default="")
    p_init.add_argument("--base-url", default="")
    p_init.add_argument("--obsidian-vault", default="")
    p_init.set_defaults(func=cmd_init)

    sub.add_parser("doctor", help="Check toolchain, macOS permissions, provider config, and live processes").set_defaults(func=cmd_doctor)
    sub.add_parser("status", help="Show storage metrics, pause status, and process state").set_defaults(func=cmd_status)

    p_start = sub.add_parser("start", help="Launch daemon + HUD AI worker + native ShadowHUD.app")
    p_start.add_argument("--rebuild", action="store_true", help="Force recompile ShadowHUD.app")
    p_start.add_argument("--no-hud", action="store_true", help="Run headless without ShadowHUD.app")
    p_start.set_defaults(func=cmd_start)

    sub.add_parser("stop", help="Stop daemon, HUD AI worker, and ShadowHUD.app").set_defaults(func=cmd_stop)
    sub.add_parser("daemon", help="Run collector daemon in foreground").set_defaults(func=lambda _a: (ShadowDaemon().run_forever() or 0))
    sub.add_parser("worker", help="Run HUD AI worker in foreground").set_defaults(func=lambda _a: (HudAIWorker().run_forever() or 0))

    p_hud = sub.add_parser("hud", help="Control native ShadowHUD.app")
    p_hud.add_argument("action", choices=["start", "stop", "status", "demo", "rebuild"])
    p_hud.set_defaults(
        func=lambda a: (
            _print_json(
                start_hud(rebuild=(a.action == "rebuild"))
                if a.action in ("start", "rebuild")
                else stop_hud()
                if a.action == "stop"
                else emit_demo_hud_card()
                if a.action == "demo"
                else hud_status()
            )
            or 0
        )
    )

    sub.add_parser("screen-status", help="Check macOS Screen Recording TCC permission").set_defaults(func=lambda _a: (_print_json(mac_screen_status()) or 0))
    sub.add_parser("screen-auth", help="Request macOS Screen Recording permission").set_defaults(func=lambda _a: (_print_json(mac_screen_authorize()) or 0))
    sub.add_parser("calendar-status", help="Check macOS Calendar TCC permission").set_defaults(func=lambda _a: (_print_json(mac_calendar_status()) or 0))
    sub.add_parser("calendar-auth", help="Request macOS Calendar permission").set_defaults(func=lambda _a: (_print_json(mac_calendar_authorize()) or 0))

    p_cal = sub.add_parser("calendar-add", help="Add a personal event to macOS Calendar")
    p_cal.add_argument("--title", required=True)
    p_cal.add_argument("--start", required=True)
    p_cal.add_argument("--end", required=True)
    p_cal.add_argument("--notes", default="")
    p_cal.add_argument("--calendar", default="")
    p_cal.add_argument("--alert-minutes", type=int, default=15)
    p_cal.set_defaults(
        func=lambda a: (
            _print_json(
                create_mac_calendar_event(
                    load_config(),
                    ShadowStorage(),
                    title=a.title,
                    start_iso=a.start,
                    end_iso=a.end,
                    notes=a.notes,
                    calendar_name=a.calendar,
                    alert_minutes=a.alert_minutes,
                )
            )
            or 0
        )
    )

    p_todo = sub.add_parser("add-todo", help="Append a todo task to Obsidian Shadow/Inbox_Tasks.md or local outputs")
    p_todo.add_argument("--task", required=True)
    p_todo.set_defaults(func=lambda a: (_print_json(append_todo_task(load_config(), ShadowStorage(), a.task)) or 0))

    p_dig = sub.add_parser("digest", help="Print a scrubbed Markdown digest of recent activity")
    p_dig.add_argument("--hours", type=float, default=4.0)
    p_dig.set_defaults(func=lambda a: (print(build_window_digest(ShadowStorage(), hours=a.hours)) or 0))

    p_ref = sub.add_parser("reflect", help="Run a deep-reasoning reflection over recent activity")
    p_ref.add_argument("--hours", type=float, default=4.0)
    p_ref.set_defaults(func=lambda a: (_print_json(run_reflection(load_config(), ShadowStorage(), hours=a.hours)) or 0))

    p_pause = sub.add_parser("pause", help="Kill Switch: pause all sensing")
    p_pause.add_argument("minutes", nargs="?", type=int, default=None)
    p_pause.set_defaults(func=lambda a: (_print_json(ShadowStorage().set_paused(minutes=a.minutes)) or 0))

    sub.add_parser("resume", help="Resume sensing after pause").set_defaults(func=lambda _a: (_print_json(ShadowStorage().resume()) or 0))

    p_aud = sub.add_parser("audit", help="Show recent reversible L3 audit entries")
    p_aud.add_argument("--limit", type=int, default=20)
    p_aud.set_defaults(func=lambda a: (_print_json(ShadowStorage().list_recent_audits(limit=a.limit)) or 0))

    p_undo = sub.add_parser("undo", help="Revert a reversible action by audit_id")
    p_undo.add_argument("audit_id")
    p_undo.set_defaults(func=cmd_undo)

    p_not = sub.add_parser("notify", help="Send a test macOS / webhook notification")
    p_not.add_argument("--title", required=True)
    p_not.add_argument("--message", required=True)
    p_not.set_defaults(func=lambda a: (_print_json(notify_user(load_config(), title=a.title, message=a.message)) or 0))

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
