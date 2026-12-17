"""macOS desktop activity sensor, idle detector, and work rhythm state machine."""

from __future__ import annotations

import ctypes
import re
import subprocess
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from ..storage import local_iso

MEETING_KEYWORDS = ("meeting", "会议", "zoom", "facetime", "teams", "meet", "webex")


@dataclass
class DesktopSnapshot:
    ts: float
    app_name: str
    bundle_id: str
    window_title: str
    idle_seconds: int
    screen_locked: bool


def is_accessibility_trusted() -> bool:
    """Safely check macOS Accessibility permission without triggering a popup."""
    try:
        app_services = ctypes.cdll.LoadLibrary(
            "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"
        )
        app_services.AXIsProcessTrusted.restype = ctypes.c_bool
        return bool(app_services.AXIsProcessTrusted())
    except Exception:
        return False


def get_hid_idle_seconds() -> int:
    """Read real keyboard/mouse idle seconds via macOS IOHIDSystem."""
    try:
        out = subprocess.check_output(
            ["ioreg", "-c", "IOHIDSystem"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=3,
        )
        m = re.search(r'"HIDIdleTime"\s*=\s*(\d+)', out)
        if m:
            return int(int(m.group(1)) // 1_000_000_000)
    except Exception:
        pass
    return 0


def is_screen_locked() -> bool:
    """Detect whether the macOS session screen is currently locked."""
    try:
        out = subprocess.check_output(
            [
                "/usr/bin/python3",
                "-c",
                "import Quartz; d=Quartz.CGSessionCopyCurrentDictionary(); "
                "print(bool(d and d.get('CGSSessionScreenIsLocked', False)))",
            ],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=2,
        ).strip()
        if out in ("True", "False"):
            return out == "True"
    except Exception:
        pass
    try:
        front = subprocess.check_output(
            ["lsappinfo", "front"], text=True, stderr=subprocess.DEVNULL, timeout=2
        ).strip()
        info = subprocess.check_output(
            ["lsappinfo", "info", "-only", "name", front],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=2,
        )
        if any(k in info for k in ("loginwindow", "ScreenSaverEngine", "LockScreen")):
            return True
    except Exception:
        pass
    return False


def get_frontmost_app() -> tuple[str, str]:
    """Return (app_name, bundle_id) using lsappinfo with zero permission popups."""
    try:
        front_asn = subprocess.check_output(
            ["lsappinfo", "front"], text=True, stderr=subprocess.DEVNULL, timeout=2
        ).strip()
        if not front_asn:
            return "Unknown", ""
        info = subprocess.check_output(
            ["lsappinfo", "info", "-only", "name,bundleid", front_asn],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=2,
        )
        name_m = re.search(r'"([^"]+)"', info)
        bundle_m = re.search(r'"CFBundleIdentifier"\s*=\s*"([^"]+)"', info)
        return (name_m.group(1) if name_m else "Unknown"), (bundle_m.group(1) if bundle_m else "")
    except Exception:
        return "Unknown", ""


def get_active_window_title(allow_window_title: bool = True) -> str:
    """Fetch front window title only if Accessibility permission is already granted."""
    if not allow_window_title or not is_accessibility_trusted():
        return ""
    script = (
        'tell application "System Events"\n'
        "  set frontApp to first application process whose frontmost is true\n"
        "  try\n"
        "    return name of front window of frontApp\n"
        "  on error\n"
        '    return ""\n'
        "  end try\n"
        "end tell"
    )
    try:
        return subprocess.check_output(
            ["osascript", "-e", script],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=2,
        ).strip()
    except Exception:
        return ""


def capture_desktop_snapshot(window_title_enabled: bool = True) -> DesktopSnapshot:
    ts = time.time()
    app_name, bundle_id = get_frontmost_app()
    idle = get_hid_idle_seconds()
    locked = is_screen_locked()
    title = "" if locked else get_active_window_title(window_title_enabled)
    return DesktopSnapshot(
        ts=ts,
        app_name=app_name,
        bundle_id=bundle_id,
        window_title=title,
        idle_seconds=idle,
        screen_locked=locked,
    )


class RhythmStateMachine:
    """Infers work rhythm states and triggers autonomous rest-period reflection."""

    def __init__(self, rhythm_cfg: dict[str, Any]):
        self.deep_focus_min = int(rhythm_cfg.get("deep_focus_min_seconds", 1200))
        self.frag_window = int(rhythm_cfg.get("fragmented_window_seconds", 1800))
        self.frag_switches = int(rhythm_cfg.get("fragmented_switch_threshold", 20))
        self.rest_idle_threshold = int(rhythm_cfg.get("rest_idle_threshold_seconds", 900))
        self.min_work_before_rest = int(rhythm_cfg.get("min_work_before_rest_seconds", 1500))
        self.reflection_cooldown = int(rhythm_cfg.get("reflection_cooldown_seconds", 3600))
        self.off_hours_start = int(rhythm_cfg.get("off_hours_start", 23))
        self.off_hours_end = int(rhythm_cfg.get("off_hours_end", 7))

        self.current_state: str = "IDLE"
        self.last_app: str = ""
        self.last_ts: float | None = None
        self.session_start_ts: float | None = None
        self.session_work_seconds: float = 0.0
        self.focus_streak_seconds: float = 0.0
        self.app_switch_times: deque[float] = deque()
        self.last_reflection_trigger_ts: float = 0.0

    def _is_off_hours(self, ts: float) -> bool:
        hour = datetime.fromtimestamp(ts).astimezone().hour
        if self.off_hours_start > self.off_hours_end:
            return hour >= self.off_hours_start or hour < self.off_hours_end
        return self.off_hours_start <= hour < self.off_hours_end

    def _is_meeting(self, snap: DesktopSnapshot) -> bool:
        haystack = f"{snap.app_name} {snap.window_title}".lower()
        return any(k in haystack for k in MEETING_KEYWORDS)

    def update(self, snap: DesktopSnapshot) -> dict[str, Any]:
        dt = 0.0 if self.last_ts is None else max(0.0, min(snap.ts - self.last_ts, 60.0))
        self.last_ts = snap.ts

        prev_state = self.current_state
        is_resting = snap.screen_locked or snap.idle_seconds >= self.rest_idle_threshold

        cutoff = snap.ts - self.frag_window
        while self.app_switch_times and self.app_switch_times[0] < cutoff:
            self.app_switch_times.popleft()

        trigger_reflection = False
        trigger_payload: dict[str, Any] | None = None

        if is_resting:
            new_state = "OFF_HOURS" if self._is_off_hours(snap.ts) else "RESTING"
            cooldown_ok = (snap.ts - self.last_reflection_trigger_ts) >= self.reflection_cooldown
            if (
                prev_state in ("ACTIVE_WORK", "DEEP_FOCUS", "FRAGMENTED", "IN_MEETING")
                and self.session_work_seconds >= self.min_work_before_rest
                and cooldown_ok
            ):
                trigger_reflection = True
                self.last_reflection_trigger_ts = snap.ts
                trigger_payload = {
                    "trigger_type": "rest_period",
                    "triggered_at_ts": snap.ts,
                    "triggered_at_iso": local_iso(snap.ts),
                    "period_start_ts": self.session_start_ts or (snap.ts - self.session_work_seconds),
                    "period_end_ts": snap.ts,
                    "work_seconds": int(self.session_work_seconds),
                    "idle_seconds": snap.idle_seconds,
                    "previous_state": prev_state,
                }
                self.session_work_seconds = 0.0
                self.session_start_ts = None
            self.focus_streak_seconds = 0.0
        else:
            if self.session_start_ts is None:
                self.session_start_ts = snap.ts
            self.session_work_seconds += dt
            if self.last_app and snap.app_name != self.last_app:
                self.app_switch_times.append(snap.ts)
                self.focus_streak_seconds = max(0.0, self.focus_streak_seconds - 60.0)
            else:
                self.focus_streak_seconds += dt
            self.last_app = snap.app_name

            if self._is_meeting(snap):
                new_state = "IN_MEETING"
            elif len(self.app_switch_times) >= self.frag_switches:
                new_state = "FRAGMENTED"
            elif self.focus_streak_seconds >= self.deep_focus_min:
                new_state = "DEEP_FOCUS"
            else:
                new_state = "ACTIVE_WORK"

        self.current_state = new_state
        return {
            "prev_state": prev_state,
            "state": new_state,
            "transitioned": new_state != prev_state,
            "work_seconds": int(self.session_work_seconds),
            "switches_in_window": len(self.app_switch_times),
            "trigger_reflection": trigger_reflection,
            "trigger_payload": trigger_payload,
        }
