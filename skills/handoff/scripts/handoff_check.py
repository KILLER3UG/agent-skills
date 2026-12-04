"""Claude Code hook (SessionStart + UserPromptSubmit + PostToolUse).

Tells Claude to run the handoff skill and recommend a NEW session when either:

1. Plan usage is near a limit (read from usage_statusline.py's state file):
   5-hour >= HANDOFF_THRESHOLD (95) or weekly >= HANDOFF_WEEKLY_THRESHOLD (98).
   Fires once per session per usage window.
2. This session's context is large (measured from the transcript's real token
   usage) >= HANDOFF_CONTEXT_TOKENS (100000) AND at least HANDOFF_CONTEXT_RATIO (2)
   times what a fresh session would start with. Fires when it first crosses the
   threshold, again every HANDOFF_CONTEXT_STEP (50000) more tokens, when the
   session is resumed, and when the user comes back after
   HANDOFF_IDLE_MINUTES (60) without sending a message.

The context message quotes measured numbers (current context vs. what this
session started with), so Claude can tell the user how much cheaper a new
session is instead of asserting it.
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

STALE_MS = 10 * 60 * 1000
HANDOFF_FILE_TOKENS = 3000  # rough size of an ~80-line HANDOFF.md


def _env(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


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


def _usage_tokens(line: str) -> int | None:
    """Context size of one transcript entry: everything sent as input that turn."""
    if '"usage"' not in line:
        return None
    try:
        entry = json.loads(line)
    except json.JSONDecodeError:
        return None
    if entry.get("isSidechain"):  # subagent turns don't count toward this session
        return None
    usage = (entry.get("message") or {}).get("usage") or {}
    keys = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    if not any(k in usage for k in keys):
        return None
    return sum(int(usage.get(k) or 0) for k in keys)


def context_tokens(transcript_path: str | None, tail_bytes: int = 2_000_000) -> tuple[int, int] | None:
    """Return (start_tokens, current_tokens) measured from the transcript, or None."""
    if not transcript_path:
        return None
    p = Path(transcript_path)
    try:
        size = p.stat().st_size
        with p.open("rb") as f:
            start = None
            for raw in f:
                start = _usage_tokens(raw.decode("utf-8", "replace"))
                if start is not None:
                    break
            if start is None:
                return None
            f.seek(max(0, size - tail_bytes))
            tail = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    for line in reversed(tail):
        cur = _usage_tokens(line)
        if cur is not None:
            return start, cur
    return start, start


def _k(n: float) -> str:
    return f"~{round(n / 1000)}k"


def _load(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def usage_hits(seen: dict) -> list[str]:
    s = _load(state_dir() / "usage-state.json")
    if not s or time.time() * 1000 - s.get("updated", 0) > STALE_MS:
        return []
    out = []
    p, w = s.get("fiveHourPct"), s.get("weeklyPct")
    for pct, limit, key, label, reset, day in (
        (p, _env("HANDOFF_THRESHOLD", 95), f"5h|{s.get('resetsAt')}", "5-hour", s.get("resetsAt"), False),
        (w, _env("HANDOFF_WEEKLY_THRESHOLD", 98), f"wk|{s.get('weeklyResetsAt')}", "weekly", s.get("weeklyResetsAt"), True),
    ):
        if pct is not None and pct >= limit and key not in seen:
            seen[key] = True
            out.append(f"{label} usage at {round(pct)}%{fmt_reset(reset, day)}")
    return out


def context_hit(hook_input: dict, sess: dict, now_ms: int) -> str | None:
    limit = _env("HANDOFF_CONTEXT_TOKENS", 100_000)
    step = max(1.0, _env("HANDOFF_CONTEXT_STEP", 50_000))
    idle_ms = _env("HANDOFF_IDLE_MINUTES", 60) * 60_000
    event = hook_input.get("hook_event_name") or ""

    last_prompt = sess.get("lastPrompt")
    if event == "UserPromptSubmit":
        sess["lastPrompt"] = now_ms

    measured = context_tokens(hook_input.get("transcript_path"))
    if not measured:
        return None
    start, cur = measured
    fresh = start + HANDOFF_FILE_TOKENS
    # Only worth switching when a new session is clearly cheaper per message.
    limit = max(limit, _env("HANDOFF_CONTEXT_RATIO", 2) * fresh)
    if cur < limit:
        sess["bucket"] = 0
        return None

    bucket = int((cur - limit) // step) + 1
    reason = None
    if event == "SessionStart" and hook_input.get("source") in ("resume", "startup"):
        reason = "This conversation was just resumed"
    elif event == "UserPromptSubmit" and last_prompt and now_ms - last_prompt > idle_ms:
        reason = f"The user came back after {round((now_ms - last_prompt) / 60_000)} min"
    elif bucket > sess.get("bucket", 0):
        reason = "This session has grown large"
    sess["bucket"] = max(bucket, sess.get("bucket", 0))
    if not reason:
        return None

    ratio = cur / fresh if fresh else 0
    return (
        f"{reason}: its context is {_k(cur)} tokens and EVERY message re-sends all of it "
        f"(it started at {_k(start)}). A new session started from HANDOFF.md would begin near "
        f"{_k(fresh)}, so each message there costs about {ratio:.1f}x less"
    )


def check(hook_input: dict, now_ms: int | None = None) -> dict | None:
    now_ms = now_ms if now_ms is not None else int(time.time() * 1000)
    d = state_dir()
    state_file = d / "handoff-state.json"
    state = _load(state_file)
    sid = hook_input.get("session_id") or "x"
    sess = state.setdefault(sid, {})
    seen = sess.setdefault("seen", {})

    reasons = usage_hits(seen)
    ctx = context_hit(hook_input, sess, now_ms)
    if ctx:
        reasons.append(ctx)
    try:
        d.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps(state), encoding="utf-8")
    except OSError:
        pass
    if not reasons:
        return None

    msg = "; ".join(reasons) + (
        ". Before doing more work, run the handoff skill: write (or refresh) HANDOFF.md, then "
        "recommend the user start a NEW session from it instead of continuing this one, quoting "
        "these numbers. If the user's message is a quick question, answer it briefly first. If "
        "they explicitly choose to continue here, respect that and keep replies short."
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
