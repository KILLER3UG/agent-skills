---
name: handoff
description: Write a handoff note (HANDOFF.md) so a fresh session can pick up exactly where this one stopped. Use when the user types /handoff, asks for a handoff/continuation note, or when a reminder says the 5-hour usage limit is at or above 95% or the weekly limit is at or above 98%, or that this session's context is large (e.g. on resume or after a long break). Also use proactively during long tasks if get_usage shows the 5-hour limit at 95%+ or the weekly limit at 98%+.
---

# Handoff

Goal: before the 5-hour or weekly usage limit (or context window) runs out, leave a note that lets a brand-new session resume the work with **zero** re-discovery. Be fast — you may have very little budget left. Do not start new work first.

## Why a new session beats continuing this one

Every turn re-sends the whole conversation so far, so a long session costs more tokens per message the longer it runs — the same question costs far more at turn 200 than at turn 5, and burns the remaining 5-hour/weekly budget fastest exactly when it is lowest. A fresh session that reads a ~80-line `HANDOFF.md` starts small and stays cheap. So after the handoff, **recommend switching to a new session instead of continuing here** — even after the limit resets, starting fresh from the note is cheaper than resuming this long conversation.

Don't assert this — **show the numbers**. The hook reminder quotes the measured context size (from the transcript's real token usage) and what this session started with; repeat them to the user, e.g. *"This chat is ~150k tokens and every message re-sends all of it; a new session from HANDOFF.md starts near ~33k, so each message costs about 5x less."* Without a hook, get the current size from `get_usage` (`context.tokensUsed`) when available. If a new session would not be at least ~2x cheaper (the chat is still small), don't push for a switch.

**Prompt caching changes the size of the savings, not the direction.** Re-sent context is mostly *cache reads*, billed at ~0.1x a normal input token (cache writes ~1.25x). The hook measures the cache hit rate from the transcript (often 95-99%) and reports one of two cases:

- **Warm cache (working steadily):** both this chat and a new one get cache reads, so the new one is still ~`current / fresh` times cheaper per message, but in absolute terms each message here is cheap. Switching costs a one-time cache write of the new session's start, so it pays off only after *N* more messages (`N = 1.25 x fresh / (0.1 x (current - fresh))`, often ~5-15). If only a few messages are left, finishing here is fine.
- **Cold cache (resumed, or idle longer than the cache lifetime, ~5 min by default and 1 h on some plans):** the cache has expired, so the next message here re-writes the *whole* context at ~1.25x, about 12x the price of a warm message. A new session's first message writes far less, so switching is cheaper immediately. This is the strongest case for a new session, and it's exactly the "reopened old chat" situation.

The weights are Anthropic API list-price ratios; how subscription usage limits weight cached tokens is not published, so present the result as an estimate.

> **Automatic trigger (Claude Code):** run `python scripts/install_hooks.py` from this skill's folder once. It adds a status line that records plan usage and a hook that tells Claude to run this skill at 5-hour ≥ 95% or weekly ≥ 98%. See [Automatic trigger setup](#automatic-trigger-setup).

## When this fires

- The user asks (`/handoff`, "make a handoff", "save where we are").
- A hook reminder says `5-hour usage at NN%` (≥ 95%) or `weekly usage at NN%` (≥ 98%).
- A hook reminder says this session's context is large: it crossed ~100k tokens (and ≥ 2x a fresh start), grew another 50k, **was resumed**, or **the user came back after an hour+ break**. This is how a reopened old chat gets caught: the very first message after resuming triggers the reminder, so write/refresh the handoff and recommend a new session before continuing the long conversation.
- During a long multi-step task, if you have `mcp__ccd_session_mgmt__get_usage` available, check it every ~15 tool calls; if the "5-hour limit" window shows `percentUsed >= 95`, the "Weekly · all models" window shows `percentUsed >= 98`, or `context.tokensUsed` is past ~100k and at least 2x where this session started, stop and run this skill.
- When the weekly limit is the trigger, say in the handoff when it resets — the next session may not be able to start until then.

## Steps

1. **Stop starting new work.** Finish only the single edit you are in the middle of, if it is one call away; otherwise leave it and record it.
2. **Gather facts cheaply** — from the conversation itself, not by re-reading the codebase. At most one quick command if needed (e.g. `git status --short` in a git repo).
3. **Write `HANDOFF.md` in the session's working directory** (overwrite an old one; if an old one exists and is about different work, rename it to `HANDOFF-<YYYY-MM-DD-HHMM>.md` first). Use the template below. Keep it under ~80 lines. Use absolute paths.
4. **Tell the user** in 2–4 lines: where the file is, the usage % and reset time (if known), a clear recommendation to **start a new session rather than continue this one** (it re-sends this whole long conversation every turn, so continuing costs far more tokens), and the exact line to paste into the new session:
   `Read HANDOFF.md in <working dir> and continue from "Next steps".`
5. **Then stop.** Don't offer to keep working in this session. If the user insists on continuing here anyway, do so, but keep replies and tool output short.

## Template

```markdown
# Handoff — <short task title>
_Written: <date time> · Reason: <5-hour usage at NN% (resets HH:MM) | weekly usage at NN% (resets <day time>) | context full | user asked>_

## Goal
<What the user asked for, in their words where possible. 1–3 lines.>

## Status
- Done: <finished pieces, with file paths>
- In progress: <the piece that was mid-way, and exactly how far it got>
- Not started: <remaining pieces>

## Key decisions & context
- <Decisions made with the user, constraints, preferences, gotchas discovered — the stuff not obvious from the files>

## Files touched
- `<absolute path>` — <what changed>

## Next steps
1. <Concrete first action for the next session — specific enough to do without asking>
2. ...

## Open questions for the user
- <anything waiting on the user, or "none">

## Verification
- <what has been tested/checked, and what has not>
```

## Rules

- Facts only — never claim something was tested or finished if it wasn't.
- The note must be self-contained: the new session will not see this conversation, so include every decision and detail it needs.
- No secrets, tokens or passwords in the file.
- For study or tutoring sessions, record: subject, topic reached, which questions the user got wrong, and what to drill next.

## Automatic trigger setup

Skills cannot watch usage on their own, so the automatic trigger uses two small Python (stdlib-only) scripts in `scripts/`:

| Script | Runs as | What it does |
|---|---|---|
| `usage_statusline.py` | Claude Code `statusLine` | Reads `rate_limits.five_hour` / `rate_limits.seven_day` from the status-line JSON, shows `5h: NN% \| wk: NN%`, and saves the numbers to `~/.claude/usage-state.json`. |
| `handoff_check.py` | `SessionStart` + `UserPromptSubmit` + `PostToolUse` hooks | (1) Plan usage: at 5-hour ≥ 95% or weekly ≥ 98% (from that file; readings older than 10 min ignored) — once per session per window. (2) Context size, measured from the session transcript's real token usage (no status line needed): ≥ 100k **and** ≥ 2x what a fresh session starts with — fires on crossing, every +50k, on resume, and after a 60-min idle gap. The reminder quotes the measured numbers and tells Claude to write HANDOFF.md and recommend a new session. |
| `install_hooks.py` | one-time setup | Merges the hooks and status line into `~/.claude/settings.json` (backs it up first; keeps an existing status line unless `--force-statusline`). |

```bash
# from the installed skill folder, e.g. ~/.claude/skills/handoff
python scripts/install_hooks.py              # install
python scripts/install_hooks.py --dry-run    # print the merged settings, change nothing
python scripts/install_hooks.py --uninstall  # remove the hooks / status line it added
```

Smoke test (only writes `~/.claude/usage-state.json` and `~/.claude/handoff-fired.json`):

```bash
echo '{"rate_limits":{"five_hour":{"used_percentage":96},"seven_day":{"used_percentage":40}}}' | python scripts/usage_statusline.py
echo '{"session_id":"smoke","hook_event_name":"PostToolUse"}' | python scripts/handoff_check.py
```

Thresholds (environment variables): `HANDOFF_THRESHOLD` (5-hour %, default 95), `HANDOFF_WEEKLY_THRESHOLD` (weekly %, default 98), `HANDOFF_CONTEXT_TOKENS` (default 100000), `HANDOFF_CONTEXT_RATIO` (default 2), `HANDOFF_CONTEXT_STEP` (default 50000), `HANDOFF_IDLE_MINUTES` (default 60), `HANDOFF_CACHE_TTL_MINUTES` (default 5; set 60 if your plan uses the 1-hour cache).

Limits: the plan-usage check only knows what the status line saw, so it works where Claude Code renders a status line (the terminal CLI); elsewhere the skill falls back to Claude checking `get_usage` itself. The context-size check reads the transcript directly, so it works wherever Claude Code runs hooks. A hook can only remind — it can't open a new session for the user; the user still chooses.
