# agent-skills

Cross-agent skills and runner utilities designed for **Antigravity**, **Codex**, **Claude Code**, **Gemini CLI**, and **Hermes Agent**.

Each skill is self-contained, cross-platform, and documented with exact commands, flag references, and offline tests so other agents can adopt and run them without trial and error.

---

## Included Skills

| Skill | Purpose | Default Backend | Location |
|---|---|---|---|
| `hermes-orchestrator` | Model-agnostic orchestrator workflow where your chosen orchestrator model plans, delegates, reviews, and verifies while Hermes Agent executes tasks. | `nous` / `tencent/hy4-flash:free` (configurable anytime) | [SKILL.md](./skills/hermes-orchestrator/SKILL.md) |
| `proteus-skills` | Create, edit, and simulate real Proteus (`.pdsprj`) schematics and MCU circuits on Windows — extended with native **Proteus 9 Professional (x64/Qt5)** `v610` `.LIB`, `CDB v9` / `FILEVER="905"`, and UI Automation simulation support alongside Proteus 8.16. | Vendored `proteus-automatic-api` (Proteus 8.16 + Proteus 9) | [SKILL.md](./skills/proteus-skills/SKILL.md) |
| `handoff` | Writes `HANDOFF-<task>.md` (with the session's remaining task list) so a fresh session can resume exactly where the last one stopped, and deletes the note once its tasks are all done; optional hooks for Claude Code, Codex CLI and Gemini CLI trigger it automatically at 5-hour usage ≥ 98%, weekly ≥ 97%, or when a large chat is reopened. Never overwrites another session's note. | Python stdlib (`scripts/install_hooks.py`) | [SKILL.md](./skills/handoff/SKILL.md) |

---

## Quick Install

Use the included cross-agent installer (copies skills and automatically runs `setup_proteus9.py` on Windows):

```powershell
# Install all skills for Antigravity, Claude Code, and Codex at once
python scripts/install_skills.py --target all

# Or install for a specific agent only (claude | codex | antigravity | agents | hermes)
python scripts/install_skills.py --target claude --skill proteus-skills
python scripts/install_skills.py --target codex --skill proteus-skills
```

Or copy (or symlink) the desired skill folder manually from `skills/<skill-name>` into your agent's global or project skills directory:

| Agent / Environment | Global Skills Path | Project Skills Path |
|---|---|---|
| **Antigravity** | `~/.gemini/config/skills/` | `.agents/skills/` (or `.agents/skills.json`, already configured here) |
| **Codex** | `~/.codex/skills/` | `.agents/skills/` |
| **Claude Code** | `~/.claude/skills/` | `.claude/skills/` |
| **Hermes Agent** | `~/.hermes/skills/` (Windows: `%LOCALAPPDATA%\hermes\skills\`) | `.hermes/skills/` |

> **Important for Claude Code & Codex users:** Claude Code and Codex do not read `.agents/skills.json`. Install `proteus-skills` into `~/.claude/skills/` or `~/.codex/skills/` (using `scripts/install_skills.py`) so the agent discovers the programmatic Python API instead of falling back to Computer Use. On Windows, run Proteus simulation commands in a **native Windows shell** (not WSL) with desktop access enabled.

### Example (Windows PowerShell — install `hermes-orchestrator` globally for Antigravity)

```powershell
Copy-Item -Recurse -Force ".\skills\hermes-orchestrator" "$HOME\.gemini\config\skills\hermes-orchestrator"
```

### Example (macOS / Linux — install `hermes-orchestrator` globally)

```bash
mkdir -p ~/.gemini/config/skills
cp -R ./skills/hermes-orchestrator ~/.gemini/config/skills/hermes-orchestrator
```

---

## Using `hermes-orchestrator`

1. **Choose any orchestrator model** in your IDE/CLI (e.g., Argon, Opus, Hydrogen, Codex, Claude, GPT). The orchestrator plans, splits work, reviews diffs, and runs verification gates.
2. **Choose any Hermes worker model/provider** dynamically without editing skill code:

   ```bash
   # Show current orchestrator & worker configuration
   python skills/hermes-orchestrator/scripts/hermes_worker.py --show-config

   # List cached Nous Portal models (free & paid)
   python skills/hermes-orchestrator/scripts/hermes_worker.py --list-models

   # Persist a new default worker model or provider
   python skills/hermes-orchestrator/scripts/hermes_worker.py --set-model "stepfun/step-3.7-flash:free"
   python skills/hermes-orchestrator/scripts/hermes_worker.py --set-provider "nous"

   # Record which orchestrator model/persona you prefer (optional metadata)
   python skills/hermes-orchestrator/scripts/hermes_worker.py --set-orchestrator "Argon"
   ```

3. **Run a smoke test** (requires `hermes` CLI installed and authenticated, e.g. `hermes portal`):

   ```bash
   python skills/hermes-orchestrator/scripts/hermes_worker.py --prompt "Reply with exactly: HERMES_OK" --safe-mode --max-turns 1
   ```

See [SKILL.md](./skills/hermes-orchestrator/SKILL.md) for the full orchestration workflow, parallel `--worktree` isolation, and multi-turn `--session` usage.

---

## Using `proteus-skills` (Proteus 9 & Proteus 8.16)

1. **Install globally for Antigravity (Windows PowerShell):**

   ```powershell
   Copy-Item -Recurse -Force ".\skills\proteus-skills" "$HOME\.gemini\config\skills\proteus-skills"
   python "$HOME\.gemini\config\skills\proteus-skills\scripts\setup_proteus9.py"
   ```

2. **Run the non-destructive smoke test:**

   ```powershell
   "$HOME\.gemini\config\skills\proteus-skills\.venv-proteus\Scripts\python.exe" -c "import proteus_automatic_api as p; lib = p.Library(); print('Devices:', len(lib._entries), 'Skipped:', len(lib.skipped))"
   ```

Adapted from [kudoumakoto6523-design/proteus-skills](https://github.com/kudoumakoto6523-design/proteus-skills) and [kudoumakoto6523-design/Proteus_automatic_package](https://github.com/kudoumakoto6523-design/Proteus_automatic_package) (MIT License). See [skills/proteus-skills/SKILL.md](./skills/proteus-skills/SKILL.md) for details.

---

## Verification & Testing

Run the offline unit test suite (requires Python 3.10+, no network calls):

```bash
python -m unittest discover -s tests -v
```
