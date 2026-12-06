"""Handoff hook for Claude Code, OpenAI Codex CLI and Google Gemini CLI.

Events: SessionStart + UserPromptSubmit + PostToolUse (Claude Code, Codex) or
SessionStart + BeforeAgent + AfterTool (Gemini CLI). All three accept the same
reply: {"hookSpecificOutput": {"hookEventName": ..., "additionalContext": ...}}.

Tells the model to run the handoff skill and recommend a NEW session only when:

1. Plan usage is near a limit: from usage_statusline.py's state file (Claude
   Code) or from the rate_limits that Codex records in its rollout file:
   5-hour >= HANDOFF_THRESHOLD (98) or weekly >= HANDOFF_WEEKLY_THRESHOLD (97).
   Fires once per session per usage window.
2. The context window is nearly full: >= HANDOFF_CONTEXT_PCT percent, from
   the status line (Claude Code), the rollout's model_context_window (Codex) or
   HANDOFF_CONTEXT_WINDOW (tokens, if set). Off by default (auto-compact keeps
   long chats cheap); set HANDOFF_CONTEXT_PCT > 0 to enable. Fires once per session.
3. A continued session is worth replacing: it was resumed, or the user came back
   after HANDOFF_IDLE_MINUTES (60), AND its context (measured from the
   transcript) is >= HANDOFF_CONTEXT_TOKENS (100000) and at least
   HANDOFF_CONTEXT_RATIO (2) times what a fresh session would start with.

A session that simply keeps working is not interrupted for growing large (only
2 above applies to it, and only if enabled). The context messages quote measured numbers (current
context vs. what this session started with), so Claude can tell the user how much
cheaper a new session is instead of asserting it.

If nothing fires and this is Claude without a fresh status-line reading (e.g. the
desktop app, where no status line runs), it instead asks the model, at most every
HANDOFF_USAGE_POLL_MINUTES (20), to check plan usage (and context, if 2 is enabled) with get_usage.
Sessions not seen for HANDOFF_STATE_KEEP_DAYS (14) are pruned from the state file.

Every reminder lists the HANDOFF*.md notes in cwd and flags finished ones (all
tasks done). On a fresh start (SessionStart, source "startup") it also lists
finished notes once per session, so they get cleaned up even if nobody resumes them.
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
    if os.environ.get("HANDOFF_STATE_DIR"):
        return Path(os.environ["HANDOFF_STATE_DIR"])
    claude = Path.home() / ".claude"
    return claude if claude.is_dir() else Path.home() / ".handoff"


# Gemini CLI uses different names for the same moments.
EVENT_ALIASES = {"BeforeAgent": "UserPromptSubmit", "AfterTool": "PostToolUse"}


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


# Relative price of a cached-input read and a cache write vs. a normal input token,
# per harness. Estimates from public API list prices: Anthropic reads ~0.1x and
# writes ~1.25x (5-min cache); OpenAI cached input ~0.1x, no write premium;
# Gemini implicit-cache reads ~0.25x, no write premium.
WEIGHTS = {"claude": (0.1, 1.25), "codex": (0.1, 1.0), "gemini": (0.25, 1.0)}
_CLAUDE_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def _i(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _usage_entry(line: str) -> dict | None:
    """Normalised input usage of one transcript line, or None.

    Returns {harness, total, read, write, timestamp[, rate_limits]} where total is
    everything sent as input that turn and read is the part served from cache.
    """
    if not any(k in line for k in ('"usage"', '"token_count"', '"tokens"')):
        return None
    try:
        entry = json.loads(line)
    except json.JSONDecodeError:
        return None
    if not isinstance(entry, dict):
        return None
    ts = entry.get("timestamp")

    # Claude Code: {"message": {"usage": {input_tokens, cache_*_input_tokens}}}
    usage = (entry.get("message") or {}).get("usage") if isinstance(entry.get("message"), dict) else None
    if isinstance(usage, dict) and any(k in usage for k in _CLAUDE_KEYS):
        if entry.get("isSidechain"):  # subagent turns don't count toward this session
            return None
        read, write = _i(usage.get("cache_read_input_tokens")), _i(usage.get("cache_creation_input_tokens"))
        return {"harness": "claude", "total": _i(usage.get("input_tokens")) + read + write,
                "read": read, "write": write, "timestamp": ts}

    # Codex rollout: {"type": "event_msg", "payload": {"type": "token_count",
    #   "info": {"last_token_usage": {input_tokens, cached_input_tokens, ...}}, "rate_limits": {...}}}
    payload = entry.get("payload") if isinstance(entry.get("payload"), dict) else entry
    if payload.get("type") == "token_count":
        last = ((payload.get("info") or {}).get("last_token_usage")) or {}
        if not last:
            return None
        # OpenAI counts cached tokens inside input_tokens.
        return {"harness": "codex", "total": _i(last.get("input_tokens")),
                "read": _i(last.get("cached_input_tokens")),
                "write": _i(last.get("cache_write_input_tokens")), "timestamp": ts,
                "rate_limits": payload.get("rate_limits"),
                "window": _i((payload.get("info") or {}).get("model_context_window"))}

    # Gemini CLI chat record: {"type": "gemini", "tokens": {input, cached, output, ...}}
    tokens = entry.get("tokens")
    if isinstance(tokens, dict) and "input" in tokens:
        # promptTokenCount (input) includes the cached part.
        return {"harness": "gemini", "total": _i(tokens.get("input")),
                "read": _i(tokens.get("cached")), "write": 0, "timestamp": ts}
    return None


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
    rate_limits = None
    for line in reversed(tail):
        u = _usage_entry(line)
        if u is not None:
            if rate_limits is None and u.get("rate_limits"):
                rate_limits = u["rate_limits"]
            recent.append(u)
            if len(recent) >= 20:
                break
    last = recent[0] if recent else first
    tot = sum(u["total"] for u in recent) or 1
    hit = sum(u["read"] for u in recent) / tot if recent else 0.0
    return {"harness": first["harness"], "start": first["total"], "current": last["total"],
            "hit_rate": hit, "last_ts": last["timestamp"], "rate_limits": rate_limits,
            "window": last.get("window") or 0}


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


def _windows_from_codex(rate_limits) -> list[tuple]:
    """(pct, label, reset, is_weekly) for each Codex rate-limit window."""
    out = []
    if not isinstance(rate_limits, dict):
        return out
    for name in ("primary", "secondary"):
        w = rate_limits.get(name)
        if not isinstance(w, dict) or w.get("used_percent") is None:
            continue
        minutes = _i(w.get("window_minutes"))
        weekly = minutes >= 24 * 60
        label = "weekly" if weekly else (f"{round(minutes / 60)}-hour" if minutes else name)
        out.append((float(w["used_percent"]), label, w.get("resets_at"), weekly))
    return out


def fresh_usage_state() -> dict | None:
    """The status line's usage reading, or None if missing or older than STALE_MS."""
    s = _load(state_dir() / "usage-state.json")
    if not s or time.time() * 1000 - s.get("updated", 0) > STALE_MS:
        return None
    return s


def usage_hits(seen: dict, rate_limits=None) -> list[str]:
    windows = _windows_from_codex(rate_limits)
    if not windows:
        s = fresh_usage_state()
        if not s:
            return []
        windows = [(s.get("fiveHourPct"), "5-hour", s.get("resetsAt"), False),
                   (s.get("weeklyPct"), "weekly", s.get("weeklyResetsAt"), True)]
    out = []
    for pct, label, reset, day in windows:
        limit = _env("HANDOFF_WEEKLY_THRESHOLD", 97) if day else _env("HANDOFF_THRESHOLD", 98)
        key = f"{'wk' if day else '5h' if label == '5-hour' else label}|{reset}"
        if pct is not None and pct >= limit and key not in seen:
            seen[key] = True
            out.append(f"{label} usage at {round(pct)}%{fmt_reset(reset, day)}")
    return out


def context_pct(hook_input: dict, m: dict) -> float | None:
    """How full this session's context window is, in percent, or None if unknown."""
    s = fresh_usage_state()
    sid = hook_input.get("session_id")
    if s and s.get("contextPct") is not None and sid and s.get("sessionId") == sid:
        return float(s["contextPct"])
    window = _env("HANDOFF_CONTEXT_WINDOW", 0) or m.get("window") or 0
    return 100.0 * m["current"] / window if window > 0 else None


def context_hit(hook_input: dict, sess: dict, now_ms: int, m: dict | None = None) -> str | None:
    limit = _env("HANDOFF_CONTEXT_TOKENS", 100_000)
    idle_ms = _env("HANDOFF_IDLE_MINUTES", 60) * 60_000
    event = hook_input.get("hook_event_name") or ""
    event = EVENT_ALIASES.get(event, event)

    last_prompt = sess.get("lastPrompt")
    if event == "UserPromptSubmit":
        sess["lastPrompt"] = now_ms

    if m is None:
        m = scan_transcript(hook_input.get("transcript_path"))
    if not m:
        return None
    start, cur = m["start"], m["current"]
    fresh = start + HANDOFF_FILE_TOKENS

    reason = None
    pct = context_pct(hook_input, m)
    ctx_limit = _env("HANDOFF_CONTEXT_PCT", 0)  # off by default: auto-compact handles full chats
    if ctx_limit > 0 and pct is not None and pct >= ctx_limit and not sess.get("ctxFull"):
        sess["ctxFull"] = True
        reason = f"This session's context window is {round(pct)}% full"
    else:
        # A continued session: only worth replacing when a new one is clearly cheaper per message.
        if cur < max(limit, _env("HANDOFF_CONTEXT_RATIO", 2) * fresh):
            return None
        if event == "SessionStart" and hook_input.get("source") == "resume":
            reason = "This conversation was just resumed"
        elif event == "UserPromptSubmit" and last_prompt and now_ms - last_prompt > idle_ms:
            reason = f"The user came back after {round((now_ms - last_prompt) / 60_000)} min"
    if not reason:
        return None

    ratio = cur / fresh if fresh else 0
    hit = m["hit_rate"]
    READ_W, WRITE_W = WEIGHTS.get(m["harness"], WEIGHTS["claude"])
    ttl_ms = _env("HANDOFF_CACHE_TTL_MINUTES", 5) * 60_000
    last_ms = _ts_ms(m["last_ts"])
    gap_ms = now_ms - last_ms if last_ms else None
    # Cold = the prompt cache expired, so the whole context gets re-written at full price.
    cold = gap_ms > ttl_ms if gap_ms is not None else not reason.startswith("This session's context window")

    head = (
        f"{reason}: its context is {_k(cur)} tokens and EVERY message re-sends all of it "
        f"(it started at {_k(start)}); a new session from a handoff note would start near {_k(fresh)}. "
        f"Measured cache hit rate over recent turns: {hit:.0%}"
    )
    if cold:
        gap = f" after {round(gap_ms / 60_000)} min idle" if gap_ms else ""
        return (
            f"{head}. The prompt cache has very likely expired{gap}, so the next message here "
            f"pays for all {_k(cur)} tokens at ~{WRITE_W}x input price (about "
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


NOTE_MAX_LINES = 200  # how much of each HANDOFF*.md the hook reads


def note_done(lines: list[str]) -> bool:
    """True if a note's '## Tasks' section shows every task finished.

    Done = at least one '- [x]' line and no '- [ ]' / '- [~]' line, or a line in
    the section saying 'all tasks done' with no open task.
    """
    in_tasks = False
    done = open_ = 0
    all_done = False
    for ln in lines:
        s = ln.strip()
        if s.startswith("## "):
            in_tasks = s[3:].strip().lower().startswith("tasks")
            continue
        if not in_tasks:
            continue
        if "all tasks done" in s.lower():
            all_done = True
        box = s[2:5].lower() if s[:2] in ("- ", "* ") else ""
        if box == "[x]":
            done += 1
        elif box in ("[ ]", "[~]"):
            open_ += 1
    return open_ == 0 and (done > 0 or all_done)


def find_handoffs(cwd: str | None, session_id: str) -> list[tuple[str, str, bool, bool]]:
    """(file name, title, written by this session, all tasks done) for each HANDOFF*.md in cwd."""
    if not cwd:
        return []
    out = []
    try:
        files = sorted(Path(cwd).glob("HANDOFF*.md"))[:10]
    except OSError:
        return []
    for f in files:
        lines = []
        try:
            with f.open(encoding="utf-8", errors="replace") as fh:
                for i, ln in enumerate(fh):
                    if i >= NOTE_MAX_LINES:
                        break
                    lines.append(ln.rstrip("\r\n"))
        except OSError:
            continue
        head = "\n".join(lines)[:600]
        title = next((ln.lstrip("# ").strip() for ln in head.splitlines() if ln.startswith("#")), "?")
        out.append((f.name, title[:60], bool(session_id and session_id in head), note_done(lines)))
    return out


def _describe(mine: bool, done: bool) -> str:
    if done and mine:
        return "all tasks done; THIS session's note: delete it (only that file) and tell the user"
    if done:
        return ("all tasks done; another session or unknown: mention it to the user once and "
                "offer to delete it; don't delete it unasked")
    return "THIS session's note: you may refresh it" if mine else "another session or unknown: do NOT overwrite"


def existing_handoffs(cwd: str | None, session_id: str) -> list[str]:
    """Describe HANDOFF*.md files in cwd, whether each belongs to this session and is finished."""
    return [
        f"{name} ({title}; {_describe(mine, done)})"
        for name, title, mine, done in find_handoffs(cwd, session_id)
    ]


def finished_notes_reminder(hook_input: dict, sess: dict) -> str | None:
    """Once per session, on a fresh start, list handoff notes whose tasks are all done."""
    event = hook_input.get("hook_event_name") or ""
    if event != "SessionStart" or hook_input.get("source") != "startup" or sess.get("finishedNotes"):
        return None
    sid = hook_input.get("session_id") or ""
    done = [f"{name} ({title}; {_describe(mine, True)})"
            for name, title, mine, fin in find_handoffs(hook_input.get("cwd"), sid) if fin]
    if not done:
        return None
    sess["finishedNotes"] = True
    return f"Handoff check: finished handoff notes (all tasks done) in {hook_input.get('cwd')}: {'; '.join(done)}."


def own_note_guidance(hook_input: dict) -> str:
    """If this session already wrote a note, reuse it instead of writing a new one."""
    cwd = hook_input.get("cwd")
    mine = [name for name, _, own, done in find_handoffs(cwd, hook_input.get("session_id") or "")
            if own and not done]
    if not mine:
        return ""
    path = str(Path(cwd) / mine[-1])
    return (
        f" This session already wrote {', '.join(mine)}. If nothing was done since it was written "
        "(e.g. the chat was just resumed), do NOT rewrite it or re-read files: keep your reply "
        "short, give the numbers, and hand the user this line to paste into a new session: "
        f"Read {path}, load its \"Tasks\" into your task list, and continue from \"Next steps\". "
        "Only refresh it if work happened after it was written."
    )


def file_guidance(hook_input: dict) -> str:
    sid = hook_input.get("session_id") or ""
    files = existing_handoffs(hook_input.get("cwd"), sid)
    listing = "; ".join(files) if files else "none"
    return (
        f" Session id for the note's 'Session:' line: {sid or 'unknown - use a unique tag'}. "
        f"Existing handoff files in {hook_input.get('cwd') or 'the working dir'}: {listing}. "
        "Name yours HANDOFF-<task-slug>.md; if that name is taken by another session, add -2, -3, ..."
    )


def harness_of(hook_input: dict, m: dict | None) -> str:
    """Which harness sent this hook: from the transcript's format, else from hints."""
    if m and m.get("harness"):
        return m["harness"]
    if (hook_input.get("hook_event_name") or "") in EVENT_ALIASES:
        return "gemini"
    path = str(hook_input.get("transcript_path") or "").replace("\\", "/").lower()
    if "/.codex/" in path:
        return "codex"
    if "/.gemini/" in path:
        return "gemini"
    return "claude"


def usage_poll(hook_input: dict, sess: dict, now_ms: int, m: dict | None) -> str | None:
    """Ask Claude to check plan usage itself when the hook can't see it.

    The status line (the only source of plan usage in Claude Code) doesn't run in
    every host, e.g. the desktop app. There, at most every HANDOFF_USAGE_POLL_MINUTES
    (default 20; 0 turns it off), remind the model to call get_usage.
    """
    every_ms = _env("HANDOFF_USAGE_POLL_MINUTES", 20) * 60_000
    if every_ms <= 0 or harness_of(hook_input, m) != "claude" or fresh_usage_state():
        return None
    last = sess.get("usagePoll")
    if last is not None and now_ms - last < every_ms:
        return None
    sess["usagePoll"] = now_ms
    five = round(_env("HANDOFF_THRESHOLD", 98))
    week = round(_env("HANDOFF_WEEKLY_THRESHOLD", 97))
    ctx = _env("HANDOFF_CONTEXT_PCT", 0)
    limits = f"the 5-hour window is at or above {five}% or the weekly window at or above {week}%"
    if ctx > 0:
        limits = (f"the 5-hour window is at or above {five}%, the weekly window at or above "
                  f"{week}%, or context.percentUsed at or above {round(ctx)}%")
    sid = hook_input.get("session_id") or "unknown"
    return (
        "Handoff check: plan usage isn't visible to the hook here (no status line runs in this "
        "host). If you have the mcp__ccd_session_mgmt__get_usage tool (load it with ToolSearch "
        "'select:mcp__ccd_session_mgmt__get_usage' if it is deferred), call it now. If "
        f"{limits}, run the handoff skill before more work and "
        "recommend a NEW session (say when a limit resets). Otherwise, or without that tool, "
        "don't write a note or suggest a new session: carry on and don't mention this check to "
        f"the user. Session id for a note's 'Session:' line: {sid}."
    )


def prune_state(state: dict, now_ms: int) -> None:
    """Drop sessions not seen for HANDOFF_STATE_KEEP_DAYS (default 14) days."""
    keep_ms = _env("HANDOFF_STATE_KEEP_DAYS", 14) * 86_400_000
    for sid in list(state):
        sess = state[sid]
        if not isinstance(sess, dict):
            del state[sid]
        elif "touched" not in sess:
            sess["touched"] = now_ms  # entry from an older version: start its clock now
        elif now_ms - _i(sess["touched"]) > keep_ms:
            del state[sid]


def check(hook_input: dict, now_ms: int | None = None) -> dict | None:
    now_ms = now_ms if now_ms is not None else int(time.time() * 1000)
    d = state_dir()
    state_file = d / "handoff-state.json"
    state = _load(state_file)
    if not isinstance(state, dict):
        state = {}
    prune_state(state, now_ms)
    sid = hook_input.get("session_id") or "x"
    sess = state.setdefault(sid, {})
    sess["touched"] = now_ms
    seen = sess.setdefault("seen", {})

    m = scan_transcript(hook_input.get("transcript_path"))
    reasons = usage_hits(seen, (m or {}).get("rate_limits"))
    ctx = context_hit(hook_input, sess, now_ms, m or {})
    if ctx:
        reasons.append(ctx)
    poll = None if reasons else usage_poll(hook_input, sess, now_ms, m)
    finished = finished_notes_reminder(hook_input, sess)
    try:
        d.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps(state), encoding="utf-8")
    except OSError:
        pass
    if not reasons:
        # The full reminder below already lists finished notes, so this only joins the poll.
        extra = " ".join(x for x in (poll, finished) if x)
        if not extra:
            return None
        return {
            "hookSpecificOutput": {
                "hookEventName": hook_input.get("hook_event_name") or "PostToolUse",
                "additionalContext": extra,
            }
        }

    msg = "; ".join(reasons) + (
        ". Before doing more work, run the handoff skill: write (or refresh your own) handoff "
        "note, then recommend the user start a NEW session from it instead of continuing this "
        "one, quoting these numbers (unless they show only a few messages are left, in which "
        "case say finishing here is fine). If the user's message is a quick question, answer it "
        "briefly first. If they explicitly choose to continue here, respect that and keep "
        "replies short."
    ) + own_note_guidance(hook_input) + file_guidance(hook_input)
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
