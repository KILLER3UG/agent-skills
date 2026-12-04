# Claude Code Instructions

Read and follow [AGENTS.md](./AGENTS.md).

## Available Skills in This Repository

Claude Code does not automatically discover skills from `.agents/skills.json` or a top-level `skills/` folder. When working inside this repository, load the relevant skill instructions directly before executing tasks:

- **Proteus automation (`.pdsprj` schematics & live simulation):** [skills/proteus-skills/SKILL.md](./skills/proteus-skills/SKILL.md) — use the vendored `proteus_automatic_api` Python library in a native Windows shell; **do NOT use Computer Use or mouse/keyboard GUI automation** to build circuits, run simulations, or capture screenshots.
- **Hermes orchestrator:** [skills/hermes-orchestrator/SKILL.md](./skills/hermes-orchestrator/SKILL.md)
- **Session handoff (usage-limit continuation notes):** [skills/handoff/SKILL.md](./skills/handoff/SKILL.md) — run `python skills/handoff/scripts/install_hooks.py` after installing to trigger it automatically at 5-hour ≥ 98% / weekly ≥ 97% (context-full trigger is opt-in via `HANDOFF_CONTEXT_PCT`).

## Install Globally for Claude Code

Run the cross-agent installer so Claude Code discovers these skills in every workspace (`~/.claude/skills/`):

```powershell
python scripts/install_skills.py --target claude
```

On Windows, this also bootstraps `proteus-skills/.venv-proteus` automatically via `setup_proteus9.py`.
