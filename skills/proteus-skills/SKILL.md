---
name: proteus-skills
description: Create, edit, and simulate real Proteus/ISIS circuit projects (.pdsprj) via the vendored proteus-automatic-api Python library (supports both Proteus 9 Professional and Proteus 8.16), load MCU firmware, and inspect live simulation state. Use when the user asks for Proteus automation, creating or modifying .pdsprj schematics, or simulating circuits in Proteus; do not use for plain circuit theory or conceptual diagrams.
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
| **Library search & import (`Library`, `Circuit.import_device`)** | Full support for `v610` and `v400` `.LIB` catalogs (pins, models, packages) | Supports `v400` `.LIB` |
| **Schematic create / edit / reopen (`Project`, `Circuit`)** | Full support for `FILEVER="905"` / `CDB v9` / `0xFB 0xFF` definition groups, components, wires, junctions, and power/ground terminals | Full support for `FILEVER="840"/"847"` / `CDB v7` |
| **Live session & simulation control (`Session`, `Simulation`)** | Drives `start()`, `pause()`, `stop()`, `close()`, reads the live `StatusBar` simulation clock, and captures PNG circuit screenshots (`session.screenshot()`) via Windows UI Automation (`proteus9_uia.py`, zero DLL memory reading) | Uses Win32 menus, WINCORE status bar, and supports `session.screenshot()` |
| **Live actuator memory readback (`interactive_native.py`)** | Not applicable (32-bit 8.16 only); on Proteus 9 use **Generator Scripts**, clock/pulse sources, or `LOGICSTATE` properties for stimulus | Supports `bind_controls`, `press`, `release`, `set_switch` |

---

## Workflow & Operating Rules

Perform Proteus operations through the public `proteus_automatic_api` API (`Library`, `Circuit`, `Project`, `Session`, `Simulation`). Report capability gaps honestly rather than faking simulation results.

### Task Routing

| Task | Public API & Reference |
|---|---|
| Search device catalogs | `Library().search(query)` / `Library().get(name, library)` |
| Create or edit schematics, parts, wires, power/ground terminals | [API Workflows](references/api-workflows.md#schematics-and-netlists): `Circuit`, `Circuit.open`, `Circuit.import_device`, `add`, `connect`, `add_terminal`, `save` |
| Launch Proteus, control simulation, inspect live clock & firmware | [API Workflows](references/api-workflows.md#mcu-simulation): `Session`, `Simulation` (`start`, `pause`, `stop`, `status`), `firmware_info`, `extract_firmware` |
| Capture circuit screenshot (PNG) for visual inspection | [API Workflows](references/api-workflows.md#circuit-screenshots): `session.screenshot("circuit.png", zoom_to_sheet=True, overwrite=True)` |
| Buttons, switches, and logic inputs (Proteus 8.16) | [Interactive Controls](references/interactive-controls.md): `bind_controls` → save/reopen → `press` / `release` / `set_switch` |
| Voltage/current graphs & waveform CSV (Proteus 8.16 / existing graphs) | [API Workflows](references/api-workflows.md#graphs-and-analog-measurements): `graphs`, `export_graph`, `sample_graph` |

### Build & Verification Order

1. Confirm whether the user wants a new project or edits to an existing `.pdsprj`, plus target output path, components/firmware, and expected behavior.
2. **Use `Circuit()`** (auto-loads the default `Rescap.pdsprj` template) or `Circuit(template_project=...)` for new schematics; **use `Circuit.open(path)`** to modify an existing project.
3. Search parts with `Library().search(...)`, import missing parts with `circuit.import_device(name, library=...)` (works directly with Proteus 9 `v610` `.LIB` files), place and wire with `add` / `connect` / `add_terminal`, and write with `save(output_path, overwrite=True)`.
4. Reopen the saved file with `Circuit.open(output_path)` to assert components and nets. For live simulation and visual verification, open a `Session(output_path)` and `Simulation(session)`, optionally capture a PNG via `session.screenshot(png_path, zoom_to_sheet=True, overwrite=True)` and inspect it to check wiring and label spacing, call `sim.start()` and verify `sim.status()` advances with zero error dialogs, then call `sim.stop()` and `session.close()`.
5. Never overwrite official installed sample projects; always write to a separate working output path.
