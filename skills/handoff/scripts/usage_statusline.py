"""Claude Code status line: show 5-hour / weekly plan usage and record it for handoff_check.py.

Claude Code pipes a JSON object on stdin; plan usage lives in
rate_limits.five_hour and rate_limits.seven_day ({used_percentage, resets_at}) and
this session's context fill in context_window.used_percentage.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

FIVE_HOUR = float(os.environ.get("HANDOFF_THRESHOLD", 98))
WEEKLY = float(os.environ.get("HANDOFF_WEEKLY_THRESHOLD", 97))


def state_dir() -> Path:
    if os.environ.get("HANDOFF_STATE_DIR"):
        return Path(os.environ["HANDOFF_STATE_DIR"])
    claude = Path.home() / ".claude"
    return claude if claude.is_dir() else Path.home() / ".handoff"


def _num(window: dict, *keys: str) -> float | None:
    for k in keys:
        try:
            if window.get(k) is not None:
                return float(window[k])
        except (TypeError, ValueError):
            pass
    return None


def parse(data: dict) -> dict:
    rl = data.get("rate_limits") or {}
    fh = rl.get("five_hour") or rl.get("fiveHour") or {}
    wk = rl.get("seven_day") or rl.get("sevenDay") or rl.get("weekly") or {}
    keys = ("used_percentage", "usedPercentage", "percent_used")
    ctx = data.get("context_window") or {}
    return {
        # Context is per session; plan usage is per account.
        "sessionId": data.get("session_id"),
        "contextPct": _num(ctx, *keys) if isinstance(ctx, dict) else None,
        "fiveHourPct": _num(fh, *keys),
        "resetsAt": fh.get("resets_at", fh.get("resetsAt")),
        "weeklyPct": _num(wk, *keys),
        "weeklyResetsAt": wk.get("resets_at", wk.get("resetsAt")),
    }


def render(data: dict, usage: dict) -> str:
    parts = [((data.get("model") or {}).get("display_name") or "")]
    p, w = usage["fiveHourPct"], usage["weeklyPct"]
    if p is not None:
        parts.append(f"5h: {round(p)}%" + (" ⚠" if p >= FIVE_HOUR else ""))
    if w is not None:
        parts.append(f"wk: {round(w)}%" + (" ⚠" if w >= WEEKLY else ""))
    if (p is not None and p >= FIVE_HOUR) or (w is not None and w >= WEEKLY):
        parts.append("HANDOFF")
    ctx = (data.get("context_window") or {}).get("used_percentage")
    if isinstance(ctx, (int, float)):
        parts.append(f"ctx: {round(ctx)}%")
    return " | ".join(x for x in parts if x)


def main() -> None:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError:
        data = {}
    usage = parse(data)
    if usage["fiveHourPct"] is not None or usage["weeklyPct"] is not None:
        try:
            d = state_dir()
            d.mkdir(parents=True, exist_ok=True)
            (d / "usage-state.json").write_text(
                json.dumps({**usage, "updated": int(time.time() * 1000)}), encoding="utf-8"
            )
        except OSError:
            pass
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(render(data, usage))


if __name__ == "__main__":
    main()
