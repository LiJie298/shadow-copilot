"""Configuration management, provider presets, and .env expansion for Shadow Copilot."""

from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SHADOW_HOME = Path(os.environ.get("SHADOW_COPILOT_HOME", Path.home() / ".shadow_copilot")).expanduser()
CONFIG_PATH = SHADOW_HOME / "config.json"

ENV_REF_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")

PROVIDER_PRESETS: dict[str, dict[str, Any]] = {
    "deepseek": {
        "fast": {
            "provider": "deepseek",
            "model": "deepseek-chat",
            "base_url": "https://api.deepseek.com/v1",
            "api_key": "${DEEPSEEK_API_KEY}",
            "temperature": 0.25,
            "max_tokens": 520,
            "timeout_seconds": 18,
            "fallbacks": [],
        },
        "deep": {
            "provider": "deepseek",
            "model": "deepseek-reasoner",
            "base_url": "https://api.deepseek.com/v1",
            "api_key": "${DEEPSEEK_API_KEY}",
            "temperature": 0.3,
            "max_tokens": 4096,
            "timeout_seconds": 180,
            "fallbacks": [
                {
                    "provider": "deepseek",
                    "model": "deepseek-chat",
                    "base_url": "https://api.deepseek.com/v1",
                    "api_key": "${DEEPSEEK_API_KEY}",
                }
            ],
        },
    },
    "openai": {
        "fast": {
            "provider": "openai",
            "model": "gpt-4.1-mini",
            "base_url": "https://api.openai.com/v1",
            "api_key": "${OPENAI_API_KEY}",
            "temperature": 0.25,
            "max_tokens": 520,
            "timeout_seconds": 18,
            "fallbacks": [],
        },
        "deep": {
            "provider": "openai",
            "model": "o3",
            "base_url": "https://api.openai.com/v1",
            "api_key": "${OPENAI_API_KEY}",
            "temperature": 1.0,
            "max_tokens": 4096,
            "timeout_seconds": 180,
            "fallbacks": [
                {
                    "provider": "openai",
                    "model": "gpt-4.1",
                    "base_url": "https://api.openai.com/v1",
                    "api_key": "${OPENAI_API_KEY}",
                }
            ],
        },
    },
    "anthropic": {
        "fast": {
            "provider": "anthropic",
            "model": "claude-haiku-4-5",
            "base_url": "https://api.anthropic.com",
            "api_key": "${ANTHROPIC_API_KEY}",
            "temperature": 0.25,
            "max_tokens": 520,
            "timeout_seconds": 18,
            "fallbacks": [],
        },
        "deep": {
            "provider": "anthropic",
            "model": "claude-opus-4-6",
            "base_url": "https://api.anthropic.com",
            "api_key": "${ANTHROPIC_API_KEY}",
            "temperature": 0.3,
            "max_tokens": 4096,
            "thinking_budget_tokens": 4000,
            "timeout_seconds": 180,
            "fallbacks": [
                {
                    "provider": "anthropic",
                    "model": "claude-sonnet-4-6",
                    "base_url": "https://api.anthropic.com",
                    "api_key": "${ANTHROPIC_API_KEY}",
                }
            ],
        },
    },
    "gemini": {
        "fast": {
            "provider": "gemini",
            "model": "gemini-2.5-flash",
            "base_url": "https://generativelanguage.googleapis.com",
            "api_key": "${GEMINI_API_KEY}",
            "temperature": 0.25,
            "max_tokens": 520,
            "timeout_seconds": 18,
            "fallbacks": [],
        },
        "deep": {
            "provider": "gemini",
            "model": "gemini-2.5-pro",
            "base_url": "https://generativelanguage.googleapis.com",
            "api_key": "${GEMINI_API_KEY}",
            "temperature": 0.3,
            "max_tokens": 4096,
            "timeout_seconds": 180,
            "fallbacks": [
                {
                    "provider": "gemini",
                    "model": "gemini-2.5-flash",
                    "base_url": "https://generativelanguage.googleapis.com",
                    "api_key": "${GEMINI_API_KEY}",
                }
            ],
        },
    },
    "ollama": {
        "fast": {
            "provider": "ollama",
            "model": "qwen2.5:7b",
            "base_url": "http://localhost:11434/v1",
            "api_key": "ollama",
            "temperature": 0.25,
            "max_tokens": 520,
            "timeout_seconds": 30,
            "fallbacks": [],
        },
        "deep": {
            "provider": "ollama",
            "model": "deepseek-r1:14b",
            "base_url": "http://localhost:11434/v1",
            "api_key": "ollama",
            "temperature": 0.3,
            "max_tokens": 4096,
            "timeout_seconds": 240,
            "fallbacks": [],
        },
    },
    "antigravity": {
        "fast": {
            "provider": "antigravity",
            "model": "gemini-3.5-flash-lite",
            "timeout_seconds": 20,
            "fallbacks": [],
        },
        "deep": {
            "provider": "antigravity",
            "model": "claude-opus-5-5-high",
            "timeout_seconds": 360,
            "fallbacks": [
                {"provider": "antigravity", "model": "gemini-4-neon-xhigh"},
                {"provider": "antigravity", "model": "gemini-4-carbon-high"},
            ],
        },
    },
}

DEFAULT_CONFIG: dict[str, Any] = {
    "language": "auto",
    "llm": copy.deepcopy(PROVIDER_PRESETS["deepseek"]),
    "hud": {
        "enabled": True,
        "trigger_mode": "click_only",
        "roi_cooldown_seconds": 2,
        "ai_cooldown_seconds": 2,
        "card_ttl_seconds": 35,
        "calendar_lookahead_minutes": 45,
        "ignore_self_apps": ["ShadowHUD"],
    },
    "sensing": {
        "poll_interval_seconds": 10,
        "window_title_enabled": True,
        "git_scan_interval_seconds": 300,
        "browser_scan_interval_seconds": 300,
        "screen_archive_interval_seconds": 60,
        "dev_roots": ["~/Projects", "~/Developer", "~/Code"],
    },
    "screen_perception": {
        "enabled": True,
        "max_idle_seconds": 60,
        "min_hamming": 5,
        "keyframe_hamming": 14,
        "keyframe_min_interval_seconds": 120,
        "max_keyframes_per_day": 80,
        "jpeg_max_width": 1440,
        "jpeg_quality": 0.62,
        "min_ocr_chars": 15,
        "text_dedup_ratio": 0.85,
        "keyframe_retention_days": 14,
    },
    "browsers": {
        "enabled": True,
        "chrome_history": "~/Library/Application Support/Google/Chrome/Default/History",
        "arc_history": "~/Library/Application Support/Arc/User Data/Default/History",
        "safari_history": "~/Library/Safari/History.db",
        "blocked_domains": [
            "accounts.google.com",
            "login.microsoftonline.com",
            "1password.com",
            "bitwarden.com",
            "paypal.com",
            "alipay.com",
        ],
    },
    "rhythm": {
        "deep_focus_min_seconds": 1200,
        "fragmented_window_seconds": 1800,
        "fragmented_switch_threshold": 20,
        "rest_idle_threshold_seconds": 900,
        "min_work_before_rest_seconds": 1500,
        "reflection_cooldown_seconds": 3600,
        "auto_reflect_on_rest": True,
        "off_hours_start": 23,
        "off_hours_end": 7,
    },
    "privacy": {
        "blocked_apps": [
            "1Password",
            "1Password 7",
            "Keychain Access",
            "Passwords",
            "SecurityAgent",
            "Bitwarden",
            "KeePassXC",
            "LastPass",
            "Dashlane",
            "Authy Desktop",
        ],
        "blocked_title_keywords": [
            "Incognito",
            "Private Browsing",
            "InPrivate",
            "无痕",
            "密码",
            "Password",
            "One-Time Code",
            "验证码",
            "短信验证码",
            "网银",
            "Online Banking",
            "支付宝付款",
            "收银台",
            "Private Vault",
            "Secret Key",
        ],
        "blocked_paths": [
            ".ssh",
            ".gnupg",
            ".aws",
            ".kube",
            "Private",
            "Secrets",
        ],
        "blocked_shell_prefixes": [
            "security ",
            "op ",
            "pass ",
            "gpg ",
            "ssh-add ",
            "pbpaste",
        ],
    },
    "obsidian": {
        "enabled": False,
        "vault_path": "",
        "shadow_subdir": "Shadow",
        "sync_interval_seconds": 300,
    },
    "mac_calendar": {
        "enabled": True,
        "calendar_name": "",
    },
    "notifications": {
        "macos_enabled": True,
        "webhook_url": "",
    },
    "storage": {
        "retention_days": 14,
    },
}


def get_shadow_home() -> Path:
    return Path(os.environ.get("SHADOW_COPILOT_HOME", Path.home() / ".shadow_copilot")).expanduser()


def ensure_shadow_home(base_dir: Path | None = None) -> Path:
    home = (base_dir or get_shadow_home()).expanduser()
    for sub in ("", "bin", "cache", "logs", "outputs", "persona", "reflections"):
        (home / sub).mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(home, 0o700)
    except OSError:
        pass
    return home


def load_dotenv_files(base_dir: Path | None = None) -> None:
    """Load key=value pairs from ~/.shadow_copilot/.env and project .env without overriding real env."""
    candidates = [
        (base_dir or get_shadow_home()) / ".env",
        PROJECT_ROOT / ".env",
    ]
    for path in candidates:
        if not path.exists() or not path.is_file():
            continue
        try:
            for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                if line.startswith("export "):
                    line = line[len("export ") :].strip()
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = val
        except OSError:
            continue


def expand_env_vars(value: Any) -> Any:
    """Recursively expand `${ENV_VAR}` placeholders in config strings."""
    if isinstance(value, str):
        return ENV_REF_RE.sub(lambda m: os.environ.get(m.group(1), ""), value)
    if isinstance(value, dict):
        return {k: expand_env_vars(v) for k, v in value.items()}
    if isinstance(value, list):
        return [expand_env_vars(v) for v in value]
    return value


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _deep_merge(merged[k], v)
        else:
            merged[k] = copy.deepcopy(v)
    return merged


def build_preset_config(
    provider: str = "deepseek",
    *,
    fast_model: str = "",
    deep_model: str = "",
    base_url: str = "",
    obsidian_vault: str = "",
) -> dict[str, Any]:
    """Generate a clean config dict tailored to the chosen LLM provider."""
    key = provider.strip().lower()
    preset = copy.deepcopy(PROVIDER_PRESETS.get(key, PROVIDER_PRESETS["deepseek"]))
    if fast_model:
        preset["fast"]["model"] = fast_model
    if deep_model:
        preset["deep"]["model"] = deep_model
    if base_url:
        preset["fast"]["base_url"] = base_url
        preset["deep"]["base_url"] = base_url

    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["llm"] = preset
    if obsidian_vault:
        cfg["obsidian"]["enabled"] = True
        cfg["obsidian"]["vault_path"] = obsidian_vault
    return cfg


def load_config(path: Path | None = None, *, expand_env: bool = True) -> dict[str, Any]:
    home = get_shadow_home()
    load_dotenv_files(home)
    cfg_path = path or (home / "config.json")
    raw = copy.deepcopy(DEFAULT_CONFIG)
    if cfg_path.exists():
        try:
            user_cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(user_cfg, dict):
                raw = _deep_merge(raw, user_cfg)
        except (OSError, json.JSONDecodeError):
            pass
    return expand_env_vars(raw) if expand_env else raw


def save_config(cfg: dict[str, Any], path: Path | None = None) -> Path:
    home = ensure_shadow_home()
    cfg_path = path or (home / "config.json")
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cfg_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(cfg_path)
    try:
        os.chmod(cfg_path, 0o600)
    except OSError:
        pass
    return cfg_path
