"""Add (or remove) the handoff hooks for Claude Code, Codex CLI or Gemini CLI.

  --target claude  ~/.claude/settings.json   SessionStart, UserPromptSubmit, PostToolUse + statusLine
  --target codex   $CODEX_HOME/hooks.json    SessionStart, UserPromptSubmit, PostToolUse
                   (default ~/.codex; Codex asks you to trust new hooks via /hooks)
  --target gemini  ~/.gemini/settings.json   SessionStart, BeforeAgent, AfterTool

Paths are resolved from this file and Path.home(); nothing is hardcoded.
An existing Claude Code status line is kept unless --force-statusline is given.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
MARKER = "handoff_check.py"
STATUS_MARKER = "usage_statusline.py"

EVENTS = {
    "claude": ("SessionStart", "UserPromptSubmit", "PostToolUse"),
    "codex": ("SessionStart", "UserPromptSubmit", "PostToolUse"),
    "gemini": ("SessionStart", "BeforeAgent", "AfterTool"),
}
TOOL_EVENTS = {"PostToolUse", "AfterTool"}


def default_settings(target: str) -> Path:
    home = Path.home()
    if target == "codex":
        return Path(os.environ.get("CODEX_HOME") or home / ".codex") / "hooks.json"
    if target == "gemini":
        return home / ".gemini" / "settings.json"
    return home / ".claude" / "settings.json"


def _cmd(script: str, python: str) -> str:
    return f'"{Path(python).as_posix()}" "{(SCRIPTS / script).as_posix()}"'


def _is_ours(group: dict) -> bool:
    return any(MARKER in h.get("command", "") for h in group.get("hooks", []))


def _handler(target: str, command: str) -> dict:
    h = {"type": "command", "command": command}
    if target == "gemini":
        h.update({"name": "handoff-check", "timeout": 10000})  # Gemini timeouts are in ms
    elif target == "codex":
        h["timeout"] = 10  # seconds
    return h


def merge(settings: dict, python: str = sys.executable, force_statusline: bool = False,
          target: str = "claude") -> tuple[dict, list[str]]:
    notes: list[str] = []
    hooks = settings.setdefault("hooks", {})
    check_cmd = _cmd("handoff_check.py", python)
    for event in EVENTS[target]:
        group = {"hooks": [_handler(target, check_cmd)]}
        if event in TOOL_EVENTS and target != "codex":
            group = {"matcher": "*" if target == "claude" else ".*", **group}
        groups = [g for g in hooks.get(event, []) if not _is_ours(g)]
        groups.append(group)
        hooks[event] = groups

    if target != "claude":
        if target == "codex":
            notes.append("Run /hooks in Codex once to review and trust the new hook.")
        return settings, notes

    existing = (settings.get("statusLine") or {}).get("command", "")
    if existing and STATUS_MARKER not in existing and not force_statusline:
        notes.append(
            "Kept your existing statusLine. The plan-usage check needs usage_statusline.py as the "
            "status line; re-run with --force-statusline to replace it."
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
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", choices=sorted(EVENTS), default="claude")
    ap.add_argument("--settings", type=Path, help="Settings/hooks file (default depends on --target).")
    ap.add_argument("--uninstall", action="store_true", help="Remove the hooks (and status line) this script added.")
    ap.add_argument("--force-statusline", action="store_true", help="Claude Code: replace an existing statusLine.")
    ap.add_argument("--dry-run", action="store_true", help="Print the resulting settings without writing.")
    args = ap.parse_args(argv)

    path: Path = args.settings or default_settings(args.target)
    settings = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    notes: list[str] = []
    if args.uninstall:
        settings = unmerge(settings)
    else:
        settings, notes = merge(settings, force_statusline=args.force_statusline, target=args.target)

    text = json.dumps(settings, indent=2) + "\n"
    if args.dry_run:
        print(text)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file():
            shutil.copy2(path, path.with_suffix(path.suffix + ".handoff-backup"))
        path.write_text(text, encoding="utf-8")
        print(f"{'Removed from' if args.uninstall else 'Updated'} {path}")
    for n in notes:
        print("Note:", n)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
