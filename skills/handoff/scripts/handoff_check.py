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
import math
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


# Relative price of input token kinds (Anthropic API list pricing, 5-minute cache):
# a cache read costs ~0.1x a normal input token, a cache write ~1.25x.
READ_W, WRITE_W = 0.1, 1.25
_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def _usage_entry(line: str) -> dict | None:
    """Input-token usage of one main-thread transcript entry, or None."""
    if '"usage"' not in line:
        return None
    try:
        entry = json.loads(line)
    except json.JSONDecodeError:
        return None
    if entry.get("isSidechain"):  # subagent turns don't count toward this session
        return None
    usage = (entry.get("message") or {}).get("usage") or {}
    if not any(k in usage for k in _KEYS):
        return None
    u = {k: int(usage.get(k) or 0) for k in _KEYS}
    u["total"] = sum(u[k] for k in _KEYS)
    u["timestamp"] = entry.get("timestamp")
    return u


def scan_transcript(transcript_path: str | None, tail_bytes: int = 2_000_000) -> dict | None:
    """Measure the session: start/current context and the cache hit rate of recent turns."""
    if not transcript_path:
        return None
    p = Path(transcript_path)
    try:
        size = p.stat().st_size
        with p.open("rb") as f:
            first = None
            for raw in f:
                first = _usage_entry(raw.decode("utf-8", "replace"))
                if first is not None:
                    break
            if first is None:
                return None
            f.seek(max(0, size - tail_bytes))
            tail = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    recent = []
    for line in reversed(tail):
        u = _usage_entry(line)
        if u is not None:
            recent.append(u)
            if len(recent) >= 20:
                break
    last = recent[0] if recent else first
    tot = sum(u["total"] for u in recent) or 1
    hit = sum(u["cache_read_input_tokens"] for u in recent) / tot if recent else 0.0
    return {"start": first["total"], "current": last["total"], "hit_rate": hit, "last_ts": last["timestamp"]}


def context_tokens(transcript_path: str | None, tail_bytes: int = 2_000_000) -> tuple[int, int] | None:
    """Return (start_tokens, current_tokens) measured from the transcript, or None."""
    m = scan_transcript(transcript_path, tail_bytes)
    return (m["start"], m["current"]) if m else None


def _ts_ms(ts) -> int | None:
    try:
        return int(datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp() * 1000)
    except (ValueError, TypeError):
        return None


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

    m = scan_transcript(hook_input.get("transcript_path"))
    if not m:
        return None
    start, cur = m["start"], m["current"]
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
    hit = m["hit_rate"]
    ttl_ms = _env("HANDOFF_CACHE_TTL_MINUTES", 5) * 60_000
    last_ms = _ts_ms(m["last_ts"])
    gap_ms = now_ms - last_ms if last_ms else None
    # Cold = the prompt cache expired, so the whole context gets re-written at full price.
    cold = gap_ms > ttl_ms if gap_ms is not None else reason != "This session has grown large"

    head = (
        f"{reason}: its context is {_k(cur)} tokens and EVERY message re-sends all of it "
        f"(it started at {_k(start)}); a new session from HANDOFF.md would start near {_k(fresh)}. "
        f"Measured cache hit rate over recent turns: {hit:.0%}"
    )
    if cold:
        gap = f" after {round(gap_ms / 60_000)} min idle" if gap_ms else ""
        return (
            f"{head}. The prompt cache has very likely expired{gap}, so the next message here "
            f"re-writes all {_k(cur)} tokens at ~{WRITE_W}x input price (about "
            f"{WRITE_W / READ_W:.0f}x a warm message), while a new session's first message writes "
            f"only {_k(fresh)}. Switching now is cheaper immediately (~{ratio:.1f}x) and stays "
            f"~{ratio:.1f}x cheaper per message after that"
        )
    breakeven = math.ceil(WRITE_W * fresh / max(1.0, READ_W * (cur - fresh)))
    return (
        f"{head}, so while work continues steadily most of it is cheap cache reads (~{READ_W}x price). "
        f"A new session is still ~{ratio:.1f}x cheaper per message, but switching costs a one-time "
        f"cache write of {_k(fresh)}; it pays off after ~{breakeven} more messages. If only a few "
        f"messages remain, finishing here is fine - but any break longer than the cache lifetime "
        f"(~{round(ttl_ms / 60_000)} min) makes the next message here re-write everything"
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
        "these numbers (unless they show only a few messages are left, in which case say "
        "finishing here is fine). If the user's message is a quick question, answer it briefly "
        "first. If they explicitly choose to continue here, respect that and keep replies short."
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
