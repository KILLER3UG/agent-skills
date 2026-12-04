"""Claude Code hook (UserPromptSubmit + PostToolUse).

If the last status-line reading shows 5-hour usage >= HANDOFF_THRESHOLD (95)
or weekly usage >= HANDOFF_WEEKLY_THRESHOLD (98), print hook JSON whose
additionalContext tells Claude to run the handoff skill. Fires once per
session per usage window; readings older than 10 minutes are ignored.
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

STALE_MS = 10 * 60 * 1000


def state_dir() -> Path:
    return Path(os.environ.get("HANDOFF_STATE_DIR") or Path.home() / ".claude")


def fmt_reset(value, with_day: bool = False) -> str:
    if value is None:
        return ""
    try:
        if isinstance(value, (int, float)):
            ts = value / 1000 if value > 1e12 else value
            dt = datetime.fromtimestamp(ts)
        else:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone()
    except (ValueError, OSError, OverflowError):
        return ""
    return f" (resets {dt.strftime('%a %H:%M' if with_day else '%H:%M')})"


def check(hook_input: dict, now_ms: int | None = None) -> dict | None:
    five = float(os.environ.get("HANDOFF_THRESHOLD", 95))
    weekly = float(os.environ.get("HANDOFF_WEEKLY_THRESHOLD", 98))
    now_ms = now_ms if now_ms is not None else int(time.time() * 1000)
    d = state_dir()
    try:
        s = json.loads((d / "usage-state.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if now_ms - s.get("updated", 0) > STALE_MS:
        return None

    hits = []
    p, w = s.get("fiveHourPct"), s.get("weeklyPct")
    if p is not None and p >= five:
        hits.append((f"5h|{s.get('resetsAt')}", f"5-hour usage at {round(p)}%{fmt_reset(s.get('resetsAt'))}"))
    if w is not None and w >= weekly:
        hits.append((f"wk|{s.get('weeklyResetsAt')}", f"weekly usage at {round(w)}%{fmt_reset(s.get('weeklyResetsAt'), True)}"))
    if not hits:
        return None

    fired_file = d / "handoff-fired.json"
    try:
        fired = json.loads(fired_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        fired = {}
    sid = hook_input.get("session_id") or "x"
    fresh = [(k, t) for k, t in hits if f"{sid}|{k}" not in fired]
    if not fresh:
        return None
    for k, _ in fresh:
        fired[f"{sid}|{k}"] = now_ms
    try:
        fired_file.write_text(json.dumps(fired), encoding="utf-8")
    except OSError:
        pass

    msg = "; ".join(t for _, t in fresh) + (
        ". Stop starting new work and run the handoff skill now: "
        "write HANDOFF.md so the next session can continue, then recommend the user "
        "start a NEW session from it instead of continuing this one (this long "
        "conversation is re-sent every turn and burns far more tokens)."
    )
    return {
        "hookSpecificOutput": {
            "hookEventName": hook_input.get("hook_event_name") or "PostToolUse",
            "additionalContext": msg,
        }
    }


def main() -> None:
    try:
        hook_input = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError:
        hook_input = {}
    out = check(hook_input)
    if out:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stdout.write(json.dumps(out))


if __name__ == "__main__":
    main()
