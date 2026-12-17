"""Local Git commit discovery sensor across configured developer roots."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from ..privacy import PrivacyGuard
from ..storage import ShadowStorage


def _discover_repos(roots: list[str], max_depth: int = 2) -> list[Path]:
    repos: list[Path] = []
    seen: set[Path] = set()
    for root_raw in roots:
        root = Path(root_raw).expanduser()
        if not root.exists() or not root.is_dir():
            continue
        if (root / ".git").exists():
            res = root.resolve()
            if res not in seen:
                seen.add(res)
                repos.append(res)
            continue
        queue: list[tuple[Path, int]] = [(root, 0)]
        while queue:
            cur, depth = queue.pop(0)
            if depth >= max_depth:
                continue
            try:
                children = list(cur.iterdir())
            except OSError:
                continue
            for child in children:
                if not child.is_dir() or child.name.startswith(".") or child.name in ("node_modules", "venv", ".venv", "build", "dist"):
                    continue
                if (child / ".git").exists():
                    res = child.resolve()
                    if res not in seen:
                        seen.add(res)
                        repos.append(res)
                else:
                    queue.append((child, depth + 1))
    return repos


def scan_git_commits(
    dev_roots: list[str],
    storage: ShadowStorage,
    privacy: PrivacyGuard,
    since_hours: int = 24,
) -> dict[str, Any]:
    """Scan local git repositories for recent commits and store scrubbed metadata."""
    repos = _discover_repos(dev_roots)
    inserted = 0
    for repo in repos:
        if privacy.is_private_path(str(repo)):
            continue
        try:
            branch = subprocess.check_output(
                ["git", "-C", str(repo), "rev-parse", "--abbrev-ref", "HEAD"],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=5,
            ).strip()
            log_out = subprocess.check_output(
                [
                    "git",
                    "-C",
                    str(repo),
                    "log",
                    f"--since={since_hours} hours ago",
                    "--pretty=format:%H\t%ct\t%s",
                    "-n",
                    "30",
                ],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=5,
            ).strip()
        except Exception:
            continue

        for line in log_out.splitlines():
            parts = line.split("\t", 2)
            if len(parts) < 3:
                continue
            chash, ts_str, subject = parts
            try:
                ts = float(ts_str)
            except ValueError:
                continue
            clean_subject = privacy.scrub_text(subject, max_len=200)
            if storage.record_git_commit(
                repo_name=repo.name,
                repo_path=str(repo),
                branch=branch,
                commit_hash=chash,
                subject=clean_subject,
                ts=ts,
            ):
                inserted += 1
    return {"ok": True, "repos_scanned": len(repos), "new_commits": inserted}
