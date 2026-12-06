---
name: handoff
description: Write a handoff note (HANDOFF-<task>.md, never overwriting another session's note) so a fresh session can pick up exactly where this one stopped. Use when the user types /handoff, asks for a handoff/continuation note, or when a reminder says the 5-hour usage limit is at or above 98%, the weekly limit at or above 97%, the context window is nearly full (only if HANDOFF_CONTEXT_PCT is set), or a resumed/reopened chat is large enough that a new session is worth it. Also use proactively if get_usage shows the 5-hour limit at 98%+ or the weekly limit at 97%+, and when resuming work from a HANDOFF-*.md note (to restore its task list, and to delete the note once all its tasks are done).
---

# Handoff

Goal: before the 5-hour or weekly usage limit (or context window) runs out, leave a note that lets a brand-new session resume the work with **zero** re-discovery. Be fast — you may have very little budget left. Do not start new work first.

## Why a new session beats continuing this one

Every turn re-sends the whole conversation so far, so a long session costs more tokens per message the longer it runs — the same question costs far more at turn 200 than at turn 5, and burns the remaining 5-hour/weekly budget fastest exactly when it is lowest. A fresh session that reads a ~80-line handoff note starts small and stays cheap. So after a handoff, **recommend switching to a new session instead of continuing here** — even after the limit resets, starting fresh from the note is cheaper than resuming this long conversation.

**But don't interrupt working sessions.** Write a handoff and suggest a new session only in the cases under [When this fires](#when-this-fires). A session that is simply long and still working — including a new session started from a handoff note — carries on without a note or a "start a new session" message until it hits one of those limits.

Don't assert this — **show the numbers**. The hook reminder quotes the measured context size (from the transcript's real token usage) and what this session started with; repeat them to the user, e.g. *"This chat is ~150k tokens and every message re-sends all of it; a new session from the handoff note starts near ~33k, so each message costs about 5x less."* Without a hook, get the current size from `get_usage` (`context.tokensUsed`) when available. If a new session would not be at least ~2x cheaper (the chat is still small), don't push for a switch.

**Prompt caching changes the size of the savings, not the direction.** Re-sent context is mostly *cache reads*, billed far below a normal input token. The numbers below are Claude's (reads ~0.1x, writes ~1.25x); other harnesses differ (Codex/OpenAI reads ~0.1x with no write premium, Gemini reads ~0.25x with no write premium; see "Limits and assumptions"), and the hook uses the right ones for the harness it runs in. The hook measures the cache hit rate from the transcript (often 95-99%) and reports one of two cases:

- **Warm cache (working steadily):** both this chat and a new one get cache reads, so the new one is still ~`current / fresh` times cheaper per message, but in absolute terms each message here is cheap. Switching costs a one-time cache write of the new session's start, so it pays off only after *N* more messages (`N = 1.25 x fresh / (0.1 x (current - fresh))`, often ~5-15). If only a few messages are left, finishing here is fine.
- **Cold cache (resumed, or idle longer than the cache lifetime, ~5 min by default and 1 h on some plans):** the cache has expired, so the next message here re-writes the *whole* context at ~1.25x, about 12x the price of a warm message. A new session's first message writes far less, so switching is cheaper immediately. This is the strongest case for a new session, and it's exactly the "reopened old chat" situation.

The weights are API list-price ratios for each provider; how subscription usage limits weight cached tokens is not published, so present the result as an estimate.

> **Automatic trigger (Claude Code, Codex CLI, Gemini CLI):** run `python scripts/install_hooks.py --target claude|codex|gemini` from this skill's folder once. It adds hooks that tell the model to run this skill at 5-hour ≥ 98%, weekly ≥ 97%, or when a large chat is resumed or reopened after a break. In any other agent, the skill still works when you ask for it. See [Automatic trigger setup](#automatic-trigger-setup).

## When this fires

- The user asks (`/handoff`, "make a handoff", "save where we are").
- A hook reminder says `5-hour usage at NN%` (≥ 98%) or `weekly usage at NN%` (≥ 97%).
- A hook reminder says plan usage isn't visible to the hook and asks you to call `get_usage`: call it (load it with ToolSearch if it is deferred); if the 5-hour window is ≥ 98%, or the weekly window ≥ 97% (or `context.percentUsed` at the `HANDOFF_CONTEXT_PCT` the reminder names, if that is set), run this skill; otherwise carry on without mentioning it.
- A hook reminder says this session's context window is nearly full (only when `HANDOFF_CONTEXT_PCT` is set; off by default).
- A hook reminder says a **continued** chat is worth replacing: it **was resumed**, or **the user came back after an hour+ break**, and it is ≥ ~100k tokens and ≥ 2x what a fresh start would be. This is how a reopened old chat gets caught: the first message after resuming triggers the reminder, so write/refresh the handoff and recommend a new session before continuing the long conversation.
- During a long multi-step task, if you have `mcp__ccd_session_mgmt__get_usage` available, check it every ~15 tool calls; if the "5-hour limit" window shows `percentUsed >= 98`, the "Weekly · all models" window shows `percentUsed >= 97`, stop and run this skill. A full context window alone is not a reason: auto-compact handles it.
- **Not** just because the chat is long, and not in a fresh session (e.g. one started from a handoff note) that is below all of these limits.
- When the weekly limit is the trigger, say in the handoff when it resets — the next session may not be able to start until then.

## Steps

1. **Stop starting new work.** Finish only the single edit you are in the middle of, if it is one call away; otherwise leave it and record it.
2. **Gather facts cheaply** — from the conversation itself, not by re-reading the codebase. At most one quick command if needed (e.g. `git status --short` in a git repo).
   - **Secure work that could vanish.** Uncommitted edits in a temp, scratchpad or other session-scoped folder can be wiped before the next session starts. If that's where they are, save them somewhere durable first, in one call: commit them to a WIP branch (`git switch -c wip/<task-slug> && git commit -am "WIP: <task>"`, no push unless the user already approved pushing) or write a patch next to the note (`git diff > HANDOFF-<task-slug>.patch`). Record which you did in **Files touched**. Uncommitted work inside a normal project folder can stay as it is; just record it.
   - **Note the repo state** if it's a git repo: branch and `git rev-parse --short HEAD`, so the next session can tell if things moved.
   - **Collect the task list.** Take every item from this session's task/to-do list (Claude Code `TodoWrite`/`TaskList` or the desktop app's plan list, Codex `update_plan`, Gemini `write_todos`) with its status, plus anything the user asked for that never made it onto the list, and anything you promised to do later. Every task that isn't finished must end up in the note's **Tasks** section — never drop one silently.
3. **Pick the file safely — look before you write.** First, **reuse your own note:** if this session already wrote a handoff and nothing was done since (typical when an old chat is resumed), don't rewrite it or re-read anything: skip to step 5 and point the user to that note. Each message in a long old chat is expensive, so keep this reply short. The hook reminder names the note and gives the line to paste. Otherwise, remember that several sessions often share one working directory, and each may write a handoff. Never overwrite a note you didn't write in this session.
   1. List what's there: every `HANDOFF*.md` in the working directory (e.g. `ls HANDOFF*.md` / `Get-ChildItem HANDOFF*.md`). The hook reminder also lists them and says which ones belong to this session.
   2. Name the file after the task: `HANDOFF-<task-slug>.md` (lowercase, hyphens, ≤ 40 chars, e.g. `HANDOFF-proteus-ic-fix.md`). Don't use a bare `HANDOFF.md` for new notes.
   3. If that name exists, **read it first**. Overwrite it only if its `Session:` line matches this session (you are refreshing your own note). Otherwise — a different session, a different task, or no `Session:` line — leave it alone and add a suffix: `HANDOFF-<task-slug>-2.md`, `-3`, ... until the name is free.
   4. Never rename, move, merge into or delete another session's handoff (the one exception: the note you resumed from, once its work is done; see [Resuming from a handoff note](#resuming-from-a-handoff-note)).
4. **Write the note** with the template below. Keep it under ~80 lines. Use absolute paths. Fill in the `Session:` line with this session's id (the hook reminder gives it; otherwise use a short unique tag such as the date-time plus the task slug) so later you, and other sessions, can tell whose note it is.
5. **Tell the user** in 2–4 lines: the exact file name and path, the usage % and reset time (if known), a clear recommendation to **start a new session rather than continue this one** (it re-sends this whole long conversation every turn, so continuing costs far more tokens), and the exact line to paste into the new session:
   `Read <working dir>\HANDOFF-<task-slug>.md, load its "Tasks" into your task list, and continue from "Next steps".`
6. **Then stop.** Don't offer to keep working in this session. If the user insists on continuing here anyway, do so, but keep replies and tool output short.

## Template

```markdown
# Handoff — <short task title>
_Written: <date time> · Session: <session id or unique tag> · Reason: <5-hour usage at NN% (resets HH:MM) | weekly usage at NN% (resets <day time>) | context full | user asked>_

## Goal
<What the user asked for, in their words where possible. 1–3 lines.>

## Tasks
<!-- One line per task, in order. [x] done · [~] in progress · [ ] not started. Copy this session's task list; add any requested work that wasn't on it. -->
- [x] <finished task> — <file paths / commit>
- [~] <task that was mid-way> — <exactly how far it got, what is left>
- [ ] <task still to do> — <enough detail to do it without asking>

## Key decisions & context
- <Decisions made with the user, constraints, preferences, gotchas discovered — the stuff not obvious from the files>
- Repo state: <path> on <branch> @ <short commit>; uncommitted work: <none | WIP branch wip/... | HANDOFF-<task-slug>.patch | left in place>

## Dead ends
- <Approaches already tried that failed or were rejected, and why — so the next session doesn't retry them. "none" if none.>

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

## Resuming from a handoff note

When a new session is told to continue from a `HANDOFF-*.md` note:
1. Read the note. **Check it is still true** before trusting it, in one quick call: in a git repo compare `git log -1 --oneline` / `git status --short` with the note's repo state, and check that the paths in **Files touched** still exist. If the commit moved, the files are gone, or a WIP branch/patch is mentioned, restore or reconcile first (e.g. re-apply `HANDOFF-<task-slug>.patch`, or redo lost edits from the note) and tell the user in one line what had changed. Read **Dead ends** and don't retry those approaches unless the user asks. Then put every `[~]` and `[ ]` line from **Tasks** into your task-list tool (the same tools as in step 2), keeping the order; mark the `[~]` one in progress.
2. Ask the user anything listed under **Open questions** that blocks the first step; otherwise start on **Next steps** 1 right away.
3. Don't write a new handoff or suggest yet another session just because this one gets long — only at the limits in [When this fires](#when-this-fires).
4. If you later write your own handoff for the same work, it is a new note with your own `Session:` line (step 3) — don't edit the one you resumed from.
5. **Delete the note when its work is done.** Once every task in the note's **Tasks** is actually finished (and verified where the note says how), nothing in **Open questions** is still waiting on the user, and nothing you were asked to add is left, delete the note you resumed from (e.g. `rm HANDOFF-<task-slug>.md` / `Remove-Item HANDOFF-<task-slug>.md`) and tell the user in one line which file you deleted (delete its `HANDOFF-<task-slug>.patch` too, if there is one, and the `wip/<task-slug>` branch only if its commits are already merged or pushed elsewhere). The same goes for a note this session wrote itself if the user kept working here and finished it. Delete only that one note — never another `HANDOFF*.md`, even if it looks finished. If anything is left, failed or was skipped, keep the note (or write your own, step 4) and say what remains. If the hook is installed, it also flags notes whose tasks are all done (every task line `[x]`, or `all tasks done`), in its reminders and once at session startup: delete such a note only if it is yours; for another session's, mention it to the user once and offer to delete it.

## Rules

- Facts only — never claim something was tested or finished if it wasn't. Mark a task `[x]` only if it is actually done.
- If nothing is left, say so explicitly (`- [x] all tasks done` and `Next steps: none`) so the next session doesn't hunt for work.
- The note must be self-contained: the new session will not see this conversation, so include every decision and detail it needs.
- No secrets, tokens or passwords in the file.
- Never overwrite, rename or delete a handoff file another session wrote (see step 3) — except the note you resumed from, which you delete once all its work is done (see [Resuming from a handoff note](#resuming-from-a-handoff-note)).
- For study or tutoring sessions, record: subject, topic reached, which questions the user got wrong, and what to drill next.

## Automatic trigger setup

Skills can't watch usage on their own, so the automatic trigger is one stdlib-only Python hook, `scripts/handoff_check.py`, that works in three harnesses. All three send the same reply format (`hookSpecificOutput.additionalContext`), which adds the reminder to the model's context.

| Harness | Install | Hook events | Chat size from | Plan usage (5-hour / weekly) from |
|---|---|---|---|---|
| **Claude Code** | `python scripts/install_hooks.py --target claude` → `~/.claude/settings.json` | `SessionStart`, `UserPromptSubmit`, `PostToolUse` | transcript `message.usage` (`input_tokens` + `cache_read_input_tokens` + `cache_creation_input_tokens`) | `scripts/usage_statusline.py` status line (`rate_limits.five_hour` / `seven_day`) → `~/.claude/usage-state.json`; where no status line runs (desktop app), a reminder every ~20 min to call `get_usage` |
| **OpenAI Codex CLI** | `python scripts/install_hooks.py --target codex` → `$CODEX_HOME/hooks.json` (default `~/.codex`), then trust it with `/hooks` in Codex | `SessionStart`, `UserPromptSubmit`, `PostToolUse` | rollout `token_count` events: `info.last_token_usage.input_tokens` (includes `cached_input_tokens`) | the same `token_count` events: `rate_limits.primary` / `secondary` (`used_percent`, `window_minutes`) — no status line needed |
| **Google Gemini CLI** | `python scripts/install_hooks.py --target gemini` → `~/.gemini/settings.json` | `SessionStart`, `BeforeAgent`, `AfterTool` | chat records `tokens.input` (includes `tokens.cached`) | not available, so only the chat-size check runs |

Other agents (Antigravity, Hermes, ...) can still use this skill when you ask for it ("make a handoff"); install it with the repo's `scripts/install_skills.py`.

What the hook does:
1. **Plan usage:** 5-hour ≥ 98% or weekly ≥ 97%. Fires once per session per usage window. Status-line readings older than 10 minutes are ignored.
2. **Context window nearly full (off by default; set `HANDOFF_CONTEXT_PCT` to enable):** ≥ `HANDOFF_CONTEXT_PCT`% (e.g. 90, just before the desktop app auto-compacts at ~92%; auto-compact already keeps long chats cheap, so this is opt-in), read from the status line's `context_window.used_percentage` (Claude Code CLI), Codex's `model_context_window`, or `HANDOFF_CONTEXT_WINDOW` if you set it. Fires once per session. In the desktop app the usage poll (4) covers it via `get_usage` when enabled.
3. **Continued chat worth replacing:** the chat is resumed, or the user comes back after 60+ minutes, **and** it is at least 100k tokens and at least 2x what a fresh session starts with. A session that keeps working is not interrupted for growing. The reminder quotes the measured numbers and the cache hit rate, and says whether the cache is warm (reports after how many messages switching pays off) or cold (switching is cheaper right away).
4. **Usage poll (Claude only):** when none of the above fires and there is no status-line reading from the last 10 minutes, at most every 20 minutes it asks the model to call `mcp__ccd_session_mgmt__get_usage` itself and run this skill only if 5-hour ≥ 98% or weekly ≥ 97% (plus context ≥ `HANDOFF_CONTEXT_PCT`, if set); otherwise the model carries on silently. Codex has its own usage data and Gemini has none, so they never get this reminder.
5. **Safe file names:** if this session already wrote a note, the reminder says to point the user to it instead of writing another (unless work happened since). Every reminder includes this session's id and lists the existing `HANDOFF*.md` files in the working directory, marked as this session's note (may refresh) or another session's (do not overwrite).
6. **Finished notes:** a note whose `## Tasks` has at least one `- [x]` line and no `- [ ]` / `- [~]` line (or says `all tasks done`) is marked "all tasks done" in that list: delete it if it is this session's, otherwise mention it to the user once and offer to delete it. On a fresh start (`SessionStart`, source `startup`) the hook also lists finished notes once per session, so they get cleaned up even if nobody resumes them. Only the first 200 lines of each note are read.

```bash
# from the installed skill folder, e.g. ~/.claude/skills/handoff
python scripts/install_hooks.py --target claude              # or codex / gemini
python scripts/install_hooks.py --target claude --dry-run    # print the merged settings, change nothing
python scripts/install_hooks.py --target claude --uninstall  # remove what it added
```

The installer backs the settings file up first (`*.handoff-backup`), replaces only its own entries when re-run, and keeps an existing Claude Code status line unless you pass `--force-statusline`.

Smoke test (writes only the small state files in `~/.claude`, or `~/.handoff` if there's no `~/.claude`):

```bash
echo '{"rate_limits":{"five_hour":{"used_percentage":96},"seven_day":{"used_percentage":40}}}' | python scripts/usage_statusline.py
echo '{"session_id":"smoke","hook_event_name":"PostToolUse","cwd":"."}' | python scripts/handoff_check.py
```

Settings (environment variables): `HANDOFF_THRESHOLD` (5-hour %, default 98), `HANDOFF_WEEKLY_THRESHOLD` (weekly %, default 97), `HANDOFF_CONTEXT_PCT` (context window %, default 0 = off; if you enable it, keep it below the ~92% where the desktop app auto-compacts, e.g. 90), `HANDOFF_CONTEXT_WINDOW` (window size in tokens; unset = use what the harness reports), `HANDOFF_CONTEXT_TOKENS` (minimum size of a resumed chat, default 100000), `HANDOFF_CONTEXT_RATIO` (default 2), `HANDOFF_IDLE_MINUTES` (default 60), `HANDOFF_CACHE_TTL_MINUTES` (default 5; set 60 if your plan uses the 1-hour cache), `HANDOFF_USAGE_POLL_MINUTES` (default 20; 0 turns the usage poll off), `HANDOFF_STATE_KEEP_DAYS` (default 14; sessions not seen for this long are dropped from `handoff-state.json`), `HANDOFF_STATE_DIR`.

Limits and assumptions:
- A hook can only remind. It can't open a new session; the user decides.
- Cache prices are estimates from public API price ratios: Claude reads ~0.1x, writes ~1.25x; Codex (OpenAI) cached input ~0.1x; Gemini cached input ~0.25x. How subscription limits count cached tokens isn't published.
- The Codex and Gemini file formats come from their official docs and source code, but haven't been tested against a real Codex or Gemini install yet. If a format differs, the hook finds no data and stays silent; it doesn't crash.
- In Claude Code, the hook reads plan usage only from the status line, which doesn't run in every host (e.g. the desktop app). There it falls back to the usage poll: a short reminder, at most every 20 minutes, that asks the model to call `get_usage`. That works only if the model has that tool (the desktop app does) and follows the reminder, and usage can climb between two polls. The chat-size check reads the transcript directly, so it works wherever hooks run.
- `~/.claude/handoff-state.json` keeps one small entry per session; entries not touched for 14 days are pruned.
