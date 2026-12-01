# Proteus Skills (Proteus 9 Professional + Proteus 8.16)

AI agent skill for creating, editing, and simulating real **Proteus (`.pdsprj`)** circuit projects programmatically from Python on Windows.

> **Attribution:** Adapted from [kudoumakoto6523-design/proteus-skills](https://github.com/kudoumakoto6523-design/proteus-skills) and [kudoumakoto6523-design/Proteus_automatic_package](https://github.com/kudoumakoto6523-design/Proteus_automatic_package) (MIT License), extended with native **Proteus 9 Professional (x64 / Qt5)** support.

---

## What It Supports

| Task | Supported Workflow |
|---|---|
| **Device Library Lookup** | Indexes both Proteus 9 (`v610`) and Proteus 8 (`v400`) `.LIB` catalogs (57,000+ parts with pin geometry, models, and package pinouts). |
| **Schematic Create & Edit** | Creates or opens `.pdsprj` projects (`FILEVER="905"` / `CDB v9` and `FILEVER="840"/"847"` / `CDB v7`), imports devices, places/moves/rotates parts, routes orthogonal wires & junctions, adds power/ground/net terminals, and verifies via save + reopen. |
| **Live Simulation & Log Diagnostics** | Launches Proteus via `Session`, runs `start()` / `pause()` / `stop()`, reads the live simulation clock (`ANIMATING` / `PAUSED`), and checks `sim.log()` / `sim.errors()` directly via Windows UI Automation on Proteus 9 (without touching the clipboard) or Win32 on Proteus 8.16. |
| **Circuit Screenshots (PNG — Required Output)** | Captures clean PNG screenshots of the schematic or running simulation via `session.screenshot("circuit.png", zoom_to_sheet=True, overwrite=True)` using native `Zoom To View Entire Sheet` + Windows `PrintWindow`, and includes the screenshot in the final output. |
| **Firmware Utilities** | Validates Intel `.hex` checksums and `.elf` headers (`firmware_info`), extracts embedded firmware (`extract_firmware`), and configures MCU properties. |
| **Interactive Controls & Waveforms (Proteus 8.16)** | Binds switches/buttons (`bind_controls`), toggles states during timed runs, exports SDF netlists, and exports waveform CSVs (`export_graph`, `sample_graph`). |

---

## Requirements

- **Windows** with **Proteus 9 Professional** (tested on `9.0.40482.2`) or **Proteus 8.16 SP3** (`8.16.36097`) installed.
- **Python 3.10+** (3.12 recommended; uses Python standard library only).

---

## Quick Setup

1. Install this skill into your agent's global skills directory (from the repo root, run `python scripts/install_skills.py --target all --skill proteus-skills`, or copy this folder manually to `~/.gemini/config/skills/proteus-skills`, `~/.claude/skills/proteus-skills`, or `~/.codex/skills/proteus-skills`).
2. Run the portable bootstrap script (automatically executed by `install_skills.py` on Windows):

   ```powershell
   python "<skill-dir>/scripts/setup_proteus9.py"
   ```

3. Run the non-destructive smoke test:

   ```powershell
   "<skill-dir>/.venv-proteus/Scripts/python.exe" -c "import proteus_automatic_api as p; lib = p.Library(); print('Devices:', len(lib._entries), 'Skipped:', len(lib.skipped))"
   ```

> **Programmatic only (no Computer Use):** All schematic editing, simulation control, log inspection, and PNG screenshots run through `proteus_automatic_api` in a **native Windows shell** (not WSL). Do not drive Proteus with Computer Use / mouse-keyboard GUI tools.

---

## Minimal Example

```python
from pathlib import Path
import proteus_automatic_api as p

c = p.Circuit()  # Auto-detects Proteus 9 (or Proteus 8) Rescap.pdsprj template
c.import_device("LED-RED", library="ACTIVE")
c.import_device("BUTTON", library="ACTIVE")

c.add("RESISTOR", "R1", "330", 0, 0)
c.add("LED-RED", "D1", "LED-RED", 2540000, 0)
c.add("BUTTON", "SW1", "BUTTON", -2540000, 0)
c.connect("SW1.2", "R1.1")
c.connect("R1.2", "D1.A")
c.add_terminal("power", "+5V", "SW1.1")
c.add_terminal("ground", "", "D1.K")

project = c.save(Path("led_test.pdsprj"), title="LED Button Test", overwrite=True)

session = p.Session(project)
try:
    sim = p.Simulation(session)
    print("Started:", sim.start())
    print("Paused:", sim.pause())
    print("Stopped:", sim.stop())
finally:
    session.close()
```

---

## Contents

| Path | Purpose |
|---|---|
| `SKILL.md` | Agent entry point, capabilities table, setup, and operating rules |
| `scripts/setup_proteus9.py` | Portable venv bootstrapper wired to the vendored Proteus 8/9 API |
| `vendor/proteus-automatic-api/` | Vendored `proteus-automatic-api` runtime with Proteus 9 Professional support |
| `references/api-workflows.md` | Schematic, netlist, MCU simulation, and analog measurement workflows |
| `references/interactive-controls.md` | Button, switch, and logic-state interaction guide (Proteus 8.16) |
| `references/distribution.md` | Packaging, environment setup, and version compatibility notes |
| `references/evidence-contract.md` | Recording and verification evidence rules |
| `LICENSE` | MIT License |
