"""Add (or remove) the handoff status line and hooks in Claude Code's settings.json.

Paths are resolved from this file and Path.home(); nothing is hardcoded.
An existing status line is kept unless --force-statusline is given.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
MARKER = "handoff_check.py"
STATUS_MARKER = "usage_statusline.py"


def _cmd(script: str, python: str) -> str:
    return f'"{Path(python).as_posix()}" "{(SCRIPTS / script).as_posix()}"'


def _is_ours(group: dict) -> bool:
    return any(MARKER in h.get("command", "") for h in group.get("hooks", []))


def merge(settings: dict, python: str = sys.executable, force_statusline: bool = False) -> tuple[dict, list[str]]:
    notes: list[str] = []
    hooks = settings.setdefault("hooks", {})
    check_cmd = _cmd("handoff_check.py", python)
    for event, group in (
        ("SessionStart", {"hooks": [{"type": "command", "command": check_cmd}]}),
        ("UserPromptSubmit", {"hooks": [{"type": "command", "command": check_cmd}]}),
        ("PostToolUse", {"matcher": "*", "hooks": [{"type": "command", "command": check_cmd}]}),
    ):
        groups = [g for g in hooks.get(event, []) if not _is_ours(g)]
        groups.append(group)
        hooks[event] = groups

    existing = (settings.get("statusLine") or {}).get("command", "")
    if existing and STATUS_MARKER not in existing and not force_statusline:
        notes.append(
            "Kept your existing statusLine. The hook needs usage_statusline.py as the status line "
            "to see usage; re-run with --force-statusline to replace it."
        )
    else:
        settings["statusLine"] = {"type": "command", "command": _cmd("usage_statusline.py", python)}
    return settings, notes


def unmerge(settings: dict) -> dict:
    hooks = settings.get("hooks", {})
    for event in list(hooks):
        hooks[event] = [g for g in hooks[event] if not _is_ours(g)]
        if not hooks[event]:
            del hooks[event]
    if STATUS_MARKER in (settings.get("statusLine") or {}).get("command", ""):
        del settings["statusLine"]
    return settings


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--settings", type=Path, default=Path.home() / ".claude" / "settings.json")
    ap.add_argument("--uninstall", action="store_true", help="Remove the hooks and status line this script added.")
    ap.add_argument("--force-statusline", action="store_true", help="Replace an existing statusLine.")
    ap.add_argument("--dry-run", action="store_true", help="Print the resulting settings without writing.")
    args = ap.parse_args(argv)

    path: Path = args.settings
    settings = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    notes: list[str] = []
    if args.uninstall:
        settings = unmerge(settings)
    else:
        settings, notes = merge(settings, force_statusline=args.force_statusline)

    text = json.dumps(settings, indent=2) + "\n"
    if args.dry_run:
        print(text)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file():
            shutil.copy2(path, path.with_suffix(".json.handoff-backup"))
        path.write_text(text, encoding="utf-8")
        print(f"{'Removed from' if args.uninstall else 'Updated'} {path}")
    for n in notes:
        print("Note:", n)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
