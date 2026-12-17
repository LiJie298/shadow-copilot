"""Local-first Obsidian integration strictly scoped to `<vault>/<shadow_subdir>/`."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from ..storage import ShadowStorage, local_iso


def get_shadow_obsidian_root(cfg: dict[str, Any]) -> Path | None:
    obs_cfg = cfg.get("obsidian", {})
    if not obs_cfg.get("enabled", False):
        return None
    vault_raw = str(obs_cfg.get("vault_path", "") or "").strip()
    if not vault_raw:
        return None
    vault = Path(vault_raw).expanduser()
    if not vault.exists():
        return None
    subdir = str(obs_cfg.get("shadow_subdir", "Shadow") or "Shadow").strip() or "Shadow"
    root = vault / subdir
    root.mkdir(parents=True, exist_ok=True)
    return root


def append_todo_task(
    cfg: dict[str, Any],
    storage: ShadowStorage,
    task_text: str,
) -> dict[str, Any]:
    """L3 Green: append a Markdown checklist item to Obsidian `Shadow/Inbox_Tasks.md` or local `outputs/Inbox_Tasks.md`."""
    if storage.is_paused():
        return {"ok": False, "error": "blocked_by_kill_switch"}
    clean = " ".join((task_text or "").split()).strip()
    if not clean:
        return {"ok": False, "error": "empty_task"}

    root = get_shadow_obsidian_root(cfg) or (storage.base_dir / "outputs")
    root.mkdir(parents=True, exist_ok=True)
    target = root / "Inbox_Tasks.md"

    before = target.read_text(encoding="utf-8", errors="replace") if target.exists() else ""
    if not before:
        before = "# Shadow Copilot Inbox Tasks\n\n"
    line = f"- [ ] {clean} _(added {local_iso()})_\n"
    if clean in before:
        return {"ok": True, "deduplicated": True, "path": str(target), "task": clean}

    updated = before if before.endswith("\n") else before + "\n"
    updated += line
    target.write_text(updated, encoding="utf-8")

    audit = storage.append_audit(
        action="obsidian_append_todo",
        tier="green",
        target=str(target),
        before_snapshot={"line": line},
        after_snapshot={"task": clean, "path": str(target)},
        reversible=True,
    )
    return {"ok": True, "deduplicated": False, "path": str(target), "task": clean, "audit_id": audit["audit_id"]}


def write_markdown_output(
    cfg: dict[str, Any],
    storage: ShadowStorage,
    *,
    category: str,
    slug: str,
    content: str,
) -> Path:
    """Write a report into `<vault>/Shadow/<category>/` (or `~/.shadow_copilot/outputs/<category>/`)."""
    obs_root = get_shadow_obsidian_root(cfg)
    if obs_root is not None:
        out_dir = obs_root / category
    else:
        out_dir = storage.base_dir / "outputs" if category.lower() == "outputs" else storage.base_dir / "outputs" / category
    out_dir.mkdir(parents=True, exist_ok=True)
    ts_tag = datetime.now().astimezone().strftime("%Y-%m-%d_%H%M%S")
    safe = "".join(ch if (ch.isalnum() or ch in ("-", "_", " ")) else "_" for ch in slug).strip().replace(" ", "_")[:48]
    fname = f"{ts_tag}_{safe or 'report'}.md"
    path = out_dir / fname
    tmp = path.with_suffix(".md.tmp")
    tmp.write_text(content.rstrip() + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def sync_daily_note(cfg: dict[str, Any], storage: ShadowStorage, digest_md: str) -> dict[str, Any]:
    """Write/update today's structured Daily Note inside `<vault>/Shadow/Daily/YYYY-MM/YYYY-MM-DD.md`."""
    root = get_shadow_obsidian_root(cfg)
    if root is None:
        return {"ok": True, "skipped": "obsidian_disabled"}
    now = datetime.now().astimezone()
    daily_dir = root / "Daily" / now.strftime("%Y-%m")
    daily_dir.mkdir(parents=True, exist_ok=True)
    path = daily_dir / f"{now.strftime('%Y-%m-%d')}.md"
    tmp = path.with_suffix(".md.tmp")
    tmp.write_text(digest_md.rstrip() + "\n", encoding="utf-8")
    tmp.replace(path)
    return {"ok": True, "path": str(path)}
