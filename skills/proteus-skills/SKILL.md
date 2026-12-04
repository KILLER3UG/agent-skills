---
name: proteus-skills
description: Programmatically create, edit, and simulate real Proteus/ISIS circuit projects (.pdsprj) via the vendored proteus-automatic-api Python library (supports both Proteus 9 Professional and Proteus 8.16), load MCU firmware, inspect live simulation state/logs, and capture PNG screenshots without using Computer Use or mouse/keyboard GUI automation. Use whenever the user asks for Proteus automation, creating or modifying .pdsprj schematics, or simulating circuits in Proteus; do not use for plain circuit theory or conceptual diagrams.
license: MIT
---

# Proteus Skills (Proteus 9 Professional + Proteus 8.16)

> **Attribution:** Adapted from [kudoumakoto6523-design/proteus-skills](https://github.com/kudoumakoto6523-design/proteus-skills) and [kudoumakoto6523-design/Proteus_automatic_package](https://github.com/kudoumakoto6523-design/Proteus_automatic_package) (MIT License), extended with native **Proteus 9 Professional (x64 / Qt5)** support (`v610` `.LIB` catalog parser, `FILEVER="905"` / `CDB v9` `.pdsprj` codec, and clean Windows UI Automation simulation controls).

Build, edit, and verify real editable `.pdsprj` schematics and live Proteus simulations through the vendored `proteus_automatic_api` package located in `<skill-dir>/vendor/proteus-automatic-api/api/`.

---

## Environment Setup & Quick Verification (Portable)

Run the included bootstrap script to create `<skill-dir>/.venv-proteus` and wire it to the vendored Proteus 8/9–compatible API:

```powershell
python "<skill-dir>/scripts/setup_proteus9.py"
```

The script outputs JSON containing the `python` interpreter path, auto-detected `library_dir`, `template_source`, `pds_executable`, and `is_proteus9` flag. **Do not run `scripts/ensure_library.py --update`** — upstream `0.2.0` only supports Proteus 8.16 and would replace the Proteus 9–compatible runtime.

### Non-Destructive Smoke Test

```powershell
"<skill-dir>/.venv-proteus/Scripts/python.exe" -c "import proteus_automatic_api as p; lib = p.Library(); print('Devices:', len(lib._entries), 'Skipped:', len(lib.skipped))"
```

On Windows with Proteus 9 Professional installed, this auto-detects `%LOCALAPPDATA%\Labcenter Electronics\Proteus 9 Professional\Library` and indexes all `v610` and `v400` `.LIB` devices.

---

## Proteus 9 vs. Proteus 8.16 Capabilities

| Capability | Proteus 9 Professional (`9.0.x`, x64 Qt5) | Proteus 8.16 SP3 (`8.16.36097`, x86) |
|---|---|---|
| **Path auto-detection** | Auto-detects `%LOCALAPPDATA%\Programs\Labcenter Electronics\Proteus 9 Professional\Bin\PDS.exe`, `\Library`, and `\Samples\Graph Based Simulation\Rescap.pdsprj` | Supports explicit path arguments or default Proteus 8 paths |
| **Library search & import (`Library`, `Circuit.import_device`)** | Full support for `v610` and `v400` `.LIB` catalogs (pins, models, packages), including multi-element logic ICs (74LS00, 74LS76, … via their `[PINOUT]` records) | Supports `v400` `.LIB` |
| **Schematic create / edit / reopen (`Project`, `Circuit`)** | Full support for `FILEVER="905"/"907"` / `CDB v9` / `0xFB 0xFF` definition groups, components, element parts (`U2:A`…`U2:D`), wires, junctions, and power/ground terminals; opens projects saved by Proteus itself | Full support for `FILEVER="840"/"847"` / `CDB v7` |
| **Live session, simulation & log diagnostics (`Session`, `Simulation`)** | Drives `start()`, `pause()`, `stop()`, `close()`, reads the live `StatusBar` simulation clock + `message_label`, reads `sim.log()` / `sim.errors()` from the UIA `Log message table` (without touching the clipboard), and captures PNG circuit screenshots (`session.screenshot()`) via Windows UI Automation (`proteus9_uia.py`, zero DLL memory reading) | Uses Win32 menus, WINCORE status bar, Copy All log capture, and supports `session.screenshot()` |
| **Live actuator memory readback (`interactive_native.py`)** | Not applicable (32-bit 8.16 only); on Proteus 9 use **Generator Scripts**, clock/pulse sources, or `LOGICSTATE` properties for stimulus | Supports `bind_controls`, `press`, `release`, `set_switch` |

---

## Workflow & Operating Rules

### Programmatic-Only Rule (Do NOT Use Computer Use)

- **Never use Computer Use or external GUI/mouse/keyboard automation** (including Claude Computer Use, Codex `computer`, `orca-computer-use` / `orca computer`, PyAutoGUI, AutoHotkey, or manual clicking/dragging inside the Proteus UI) to build schematics, wire components, run simulations, inspect logs, or capture screenshots.
- Perform **all** Proteus operations through the vendored `proteus_automatic_api` Python API (`Library`, `Circuit`, `Project`, `Session`, `Simulation`). On Proteus 9, `Session` and `Simulation` already include a built-in, zero-mouse Windows UI Automation bridge (`proteus9_uia.py`) that starts/stops simulations, reads the Simulation Log table, and captures PNG screenshots via `session.screenshot()`.
- **Native Windows & sandbox requirement (Claude Code / Codex):** Run `setup_proteus9.py` and simulation scripts in a **native Windows shell** (PowerShell or `cmd.exe`, **not WSL/Linux**). Live simulation (`Session`, `Simulation`, `session.screenshot()`) launches `PDS.exe` and calls Windows `.NET UIAutomationClient` / `PrintWindow`, which require access to the interactive Windows desktop session. If a shell sandbox blocks launching `PDS.exe` or querying Windows UI Automation, **stop and request unsandboxed / native Windows execution permissions** — do **not** fall back to Computer Use.
- Report capability gaps honestly rather than faking simulation results. If a task requires a Proteus 9 GUI-only interaction not yet covered by `proteus_automatic_api` (such as toggling an interactive switch where `interactive_native.py` is 8.16-only), explain the gap first and ask the user before attempting any GUI workaround.

### Task Routing

| Task | Public API & Reference |
|---|---|
| Search device catalogs | `Library().search(query)` / `Library().get(name, library)` |
| Create or edit schematics, parts, wires, power/ground terminals | [API Workflows](references/api-workflows.md#schematics-and-netlists): `Circuit`, `Circuit.open`, `Circuit.import_device`, `add`, `connect`, `connect_net`, `add_terminal`, `save` |
| Gates / flip-flops of multi-element ICs (74LS00, 74LS76, …) | [Multi-Gate ICs](references/api-workflows.md#multi-gate-ics-74ls00-74ls76--use-element-references): place each as `U2:A`, `U2:B`, … — never as separate `U2A`, `U2B` parts (wrong pads, one package per gate, broken PCB) |
| Add a pin to an existing 4+ pin net | [Branching](references/api-workflows.md#branching-onto-an-existing-multi-pin-net): `connect_net(pins, junctions=..., paths=..., links=...)` |
| Launch Proteus, control simulation, inspect live clock, logs & firmware | [API Workflows](references/api-workflows.md#mcu-simulation): `Session`, `Simulation` (`start`, `pause`, `stop`, `status`, `log`, `errors`), `firmware_info`, `extract_firmware` |
| Capture circuit screenshot (PNG) — **mandatory deliverable** | [API Workflows](references/api-workflows.md#circuit-screenshots): `session.screenshot("circuit.png", zoom_to_sheet=True, overwrite=True)` |
| Buttons, switches, and logic inputs (Proteus 8.16) | [Interactive Controls](references/interactive-controls.md): `bind_controls` → save/reopen → `press` / `release` / `set_switch` |
| Voltage/current graphs & waveform CSV (Proteus 8.16 / existing graphs) | [API Workflows](references/api-workflows.md#graphs-and-analog-measurements): `graphs`, `export_graph`, `sample_graph` |

### Build & Verification Order (Mandatory Final Screenshot)

1. Confirm whether the user wants a new project or edits to an existing `.pdsprj`, plus target output path, components/firmware, and expected behavior.
2. **Use `Circuit()`** (auto-loads the default `Rescap.pdsprj` template) or `Circuit(template_project=...)` for new schematics; **use `Circuit.open(path)`** to modify an existing project.
3. Search parts with `Library().search(...)`, import missing parts with `circuit.import_device(name, library=...)` (works directly with Proteus 9 `v610` `.LIB` files), place and wire with `add` / `connect` / `add_terminal`, configure power rails via `configure_power(...)` when needed, and write with `save(output_path, overwrite=True)`.
4. Reopen the saved file with `Circuit.open(output_path)` to assert components and nets.
5. **Run live simulation & log verification:** Open `Session(output_path)` and `Simulation(session)`, call `sim.start()`, wait for the simulation clock in `sim.status()` to advance, and inspect `sim.errors()` / `sim.log()` to confirm zero SPICE/netlist errors.
6. **Mandatory final screenshot deliverable:** For **every** circuit creation, edit, or simulation task, you **MUST**:
   - Capture a PNG screenshot via `session.screenshot(png_path, zoom_to_sheet=True, overwrite=True)` — taken **while the simulation is running** (or paused mid-simulation) when verifying circuit behavior so live current arrows, voltage dots, LED states, and meter/probe readouts are visible.
   - Visually inspect the captured PNG yourself to verify wiring, component labels (`label_offsets`), and electrical operation before finishing.
   - **Include the final screenshot (clickable link / saved path) in your final response to the user** alongside the `.pdsprj` path and simulation status/error summary.
7. Stop the simulation (`sim.stop()`) and close cleanly (`session.close()`). Never overwrite official installed sample projects; always write to a separate working output path.
