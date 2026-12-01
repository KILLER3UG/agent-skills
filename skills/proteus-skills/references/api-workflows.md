# Proteus Skills: Projects, Simulation, and Measurements

Reference workflows for the vendored `proteus-automatic-api` (`0.2.0` + Proteus 9 Professional support). Read only the section relevant to the current task; for button and switch automation (Proteus 8.16), see [Interactive Controls](interactive-controls.md).

Before running scripts, initialize the portable environment via `python "<skill-dir>/scripts/setup_proteus9.py"` (see [SKILL.md](../SKILL.md#environment-setup--quick-verification-portable)). Always write generated `.pdsprj` files to the user's working directory rather than inside the skill folder.

---

## Schematics and Netlists

### Create, Save, and Reopen

The example below creates a passive RC schematic with wiring and a ground terminal. It does not attach a signal source, so do not claim an electrical transient simulation was performed from this snippet alone. `Circuit()` auto-detects the installed `Rescap.pdsprj` template on Proteus 9 (or Proteus 8), which provides `RESISTOR` and `CAPACITOR` templates; if using a different template, import any missing devices via `import_device()` or `import_from_project()`.

```python
from pathlib import Path
from proteus_automatic_api import Circuit

out = Path("proteus-output").resolve()
out.mkdir(parents=True, exist_ok=True)
c = Circuit()  # Or pass template_project=Path(template_path).resolve(strict=True)
c.add("RESISTOR", "R1", "10k", 0, 0)
c.add("CAPACITOR", "C1", "100n", 2540000, 0)
c.connect("R1.2", "C1.2")
c.add_terminal("ground", "", "C1.1")
project = c.save(out / "rc.pdsprj", overwrite=True)

loaded = Circuit.open(project)
assert {p["ref"]: p["value"] for p in loaded.components()} == {"R1": "10k", "C1": "100n"}
assert any({("R1", "2"), ("C1", "2")} <= set(net) for net in loaded.nets())
assert not any({("R1", "2"), ("C1", "1")} <= set(net) for net in loaded.nets())
print(project)
```

For native SDF netlist confirmation on Proteus 8.16, continue in the same script. In parsed SDF output, `nets` is a list of dicts (`name`, `pins`, `terminals`, `properties`), and each pin dict has `ref`, `kind`, and `pin`. Always inspect the actual SDF endpoints before writing assertions (MCU pin names may be logical names like `PA0-WKUP` rather than numeric package pins).

```python
from proteus_automatic_api import Session

s = Session(project)  # Auto-detects PDS.exe; pass executable=... to override
try:
    data = s.export_netlist(out / "rc.sdf")  # Proteus 8.16 Win32 menu path
    assert {ref: part["value"] for ref, part in data["parts"].items()} == {"R1": "10k", "C1": "100n"}
    nets = [{(pin["ref"], pin["pin"]) for pin in net["pins"]} for net in data["nets"]]
    assert any({("R1", "2"), ("C1", "2")} <= net for net in nets)
    assert not any({("R1", "2"), ("C1", "1")} <= net for net in nets)
    ground = next(net for net in data["nets"] if net["name"] == "GND")
    assert any(pin["ref"] == "C1" and pin["pin"] == "1" for pin in ground["pins"])
    s.save()
finally:
    s.close()
```

`export_netlist()` and `export_graph()` require non-existent output paths; use a fresh output directory when re-running. Use `s.netlist()` when you only need the parsed netlist in memory.

### Edit an Existing Circuit

```python
from proteus_automatic_api import Circuit

c = Circuit.open("proteus-output/rc.pdsprj")
print(c.components(), c.connections(), c.terminals())
c.update("R1", value="22k")
c.move("R1", -2540000, 0)
c.rename("C1", "C_FILTER2")
c.update("C_FILTER2", value="220n")
revised = c.save("proteus-output/revised.pdsprj", overwrite=True)
assert {p["ref"]: p["value"] for p in Circuit.open(revised).components()} == {
    "R1": "22k", "C_FILTER2": "220n"
}
```

- `Circuit.move(ref, x, y)` sets absolute coordinates and reroutes connected wires.
- `rotate(ref, degrees)` rotates incrementally in multiples of 90 degrees; `mirror(ref, "x"/"y")` toggles reflection.
- `add(..., rotation=90)` sets initial orientation. Always inspect `pins()` for exact world coordinates (`rotation_raw` is not degrees).
- To separate component labels from graphics and nearby wires, pass `label_offsets` to `update()` (int32 offsets relative to the component origin; applied after rotation and preserved on move):

```python
c.update("R1", label_offsets={
    "reference": (762000, 508000),
    "value": (762000, 127000),
    "device": (762000, -254000),
    "properties": (762000, -635000),
})
```

For read-only inspection of projects that cannot be structurally rewritten, use `Project(path).components()`. Note that `Project.set_value()` requires equal ASCII byte length and `Project.move(ref, dx, dy)` is relative and **does not move wires**.

### Devices, Pins, and Topology

```python
from proteus_automatic_api import Library

catalogue = Library()  # Auto-detects Proteus 9 (v610) or Proteus 8 (v400) Library dir
print(catalogue.search("ATMEGA328", limit=10))
device = catalogue.get("ATMEGA328P")
print(device["pins"], device["models"], device["pin_parse_status"])

# Import once into Circuit c, then instantiate as many copies as needed:
c.import_device("ATMEGA328P")
c.add("ATMEGA328P", "U1", "ATMEGA328P", 10160000, 0)
print(c.pins("U1"))
```

- Disambiguate duplicate device names by passing `library=...` from `catalogue.search(...)`.
- Do not re-import a device already present in `c.templates`.
- Use `c.import_from_project(donor_path, device_name)` to pull an embedded device definition and its graphic dependencies from another `.pdsprj` without copying its circuit or firmware.
- `pins(ref)` returns a list of dicts with `name`, `number`, `position`, and `direction`. Connect endpoints via `"REF.PIN"` or `(ref, pin)`, preferring logical pin names.

| Goal | Public API |
|---|---|
| Inspect parts & nets | `components()`, `connections()`, `nets()`, `nets(physical=True)` |
| Connect & branch nets | `connect(first, second)` (shared pins create real junctions) |
| Manual orthogonal route | `connect(first, second, points=[...])` or `set_route(first, second, points)` |
| Restore auto-routing | `set_route(first, second, None)` |
| Disconnect edge or pin | `disconnect(first, second)` / `disconnect(pin)` |
| Edit properties | `set_properties(ref, **properties)` or `update(ref, value=..., properties={...})` |
| Copy or delete parts | `copy_component(ref, new_ref, x, y)`, `delete_component(ref)` |
| Add connected terminal | `add_terminal(kind, name, pin)` (`kind`: `ground`, `power`, `label`, `input`, `output`, `bidir`) |
| Add standalone terminal | `add_terminal(kind, name, position=(x, y))`, then `update_terminal(id, pin="U1.PB0")` |
| Modify/detach/delete terminal | `update_terminal(id, name=...)`, `update_terminal(id, pin=None)`, `delete_terminal(id)` |

If routing fails, adjust component placement/orientation or use named net terminals rather than running unbounded coordinate searches. Power rails can be configured explicitly:

```python
c.configure_power({"GND": 0, "VCC": 3.3}, {"VDD": "VCC", "VSS": "GND"})
print(c.power_rails())
```

`configure_power()` replaces the full rail table; when editing an existing project, read `c.power_rails()` first to preserve existing rails and bindings.

---

## MCU Simulation

Always verify the target MCU reference, part number, clock configuration, and matching firmware binary on a working project copy. `firmware_info(path)` validates ELF headers/machine type or Intel HEX checksums and EOF records (it does not compile firmware or guarantee MCU architecture compatibility).

### Live Simulation Control (Proteus 9 Professional & Proteus 8.16)

```python
import time
from pathlib import Path
from proteus_automatic_api import Session, Simulation, firmware_info

# Validate firmware before attaching (optional for non-MCU circuits)
# print(firmware_info(Path(firmware_path).resolve(strict=True)))

s = Session(project_path)  # Auto-detects Proteus 9 or Proteus 8 PDS.exe
sim = Simulation(s)
try:
    print("Start:", sim.start())
    time.sleep(1.5)
    print("Running:", sim.status())
    diag = sim.errors()
    print("Error lines:", diag["messages"])
    print("Log:\n", diag["log"])
    shot = s.screenshot("proteus-output/sim_running.png", zoom_to_sheet=True, overwrite=True)
    print("Screenshot:", shot)
    print("Paused:", sim.pause())
    print("Stopped:", sim.stop())
finally:
    s.close()
```

- On **Proteus 9 Professional**, `Session` and `Simulation` operate cleanly via Windows UI Automation (`proteus9_uia.py`):
  - `start()`, `pause()`, `stop()` invoke the native Animation toolbar buttons.
  - `status()` reads the live simulation clock (`ANIMATING` / `PAUSED`) and the bottom-left `message_label` (e.g., `"2 Messages"`).
  - `log()` and `errors()` read the UIA **`Log message table`** inside Proteus 9's `Simulation Log` window directly (without overwriting the Windows clipboard) and automatically close the log popup afterward so screenshots stay unobstructed.
- On **Proteus 8.16 SP3**, `Simulation` additionally supports `sim.set_firmware("U1", firmware)`, `sim.run_for(seconds, tolerance_seconds=0.003)`, and `sim.gpio_events(ref="U1", port=0, pin=5)`. Note that reading native simulation logs on 8.16 via `log()` / `gpio_events()` / `errors()` overwrites the Windows clipboard.
- When a template project contains embedded VSM Studio `FIRMWARE*` members, `Circuit(template_project=...).save(...)` strips them so old template firmware does not overwrite newly assigned firmware. `Circuit.open(path)` preserves existing `FIRMWARE*` members. To inspect or extract embedded binaries from an existing project, check `zipfile.ZipFile(project).namelist()` and call `extract_firmware(project, destination, member=...)`.

---

## Graphs and Analog Measurements

Graph exports require an existing project that already contains configured graphs and probes. Do not start from `Circuit(template_project=graph_project)` when intending to measure its graphs, because `Circuit.save()` clears unowned graph caches (`GRAPHS.DAT`).

```python
from pathlib import Path
from proteus_automatic_api import (
    Session, generators, set_generator_properties, graphs, export_graph, sample_graph,
)

source = Path(graph_project_path).resolve(strict=True)
print(generators(source))
project = set_generator_properties(source, "analogue-work.pdsprj", "INPUT", AMP="2")
s = Session(project)
try:
    print(graphs(s))
    data = export_graph(s, "ANALOGUE ANALYSIS", "waveforms.csv", simulate=True)
    print(data["axis"]["name"], [trace["name"] for trace in data["traces"]])
    print(sample_graph(data, "R1(2)", 0.00025))
    print(sample_graph(data, "ICAP", 0.00025))
    s.save()
finally:
    s.close()
```

- `set_generator_properties(source, destination, name, **properties)` edits existing generator properties in-place with equal ASCII byte length and writes a new `.pdsprj`. For variable-length voltage source values, use a regular `VSOURCE` component via `Circuit`.
- `export_graph(..., simulate=True)` clears stale graph results and re-simulates before exporting CSV. `sample_graph(data, name, x, occurrence=0)` linearly interpolates between samples without extrapolating. Note that graph export automation currently uses the Proteus 8.16 Win32 menu path.

---

## Circuit Screenshots (Required Deliverable)

Every completed Proteus schematic or simulation task **must** include a final PNG screenshot in the response to the user. Capture what the schematic or live simulation looks like in Proteus programmatically via `session.screenshot(...)` — **do not use Computer Use or external screen-capture/clicking tools**. On Proteus 9, `zoom_to_sheet=True` invokes the native **Zoom To View Entire Sheet** toolbar button via UIA (without moving the mouse) before capturing via Windows `PrintWindow` (with automatic fallback if needed):

```python
from pathlib import Path
from proteus_automatic_api import Session

s = Session(project_path)
try:
    shot = s.screenshot(Path("proteus-output/circuit.png"), zoom_to_sheet=True, overwrite=True)
    print(shot)  # {'path': '...', 'width': 1936, 'height': 1208, 'method': 'PrintWindow'}
finally:
    s.close()
```

- When verifying a working circuit, capture `s.screenshot(...)` **while `sim.start()` is active** (after `sim.errors()` closes the Simulation Log popup) so animated LEDs, current arrows, voltage dots, and voltmeter/probe readouts are clearly visible.
- Visually inspect the PNG yourself to catch overlapping component labels (`label_offsets`), cramped spacing, or electrical issues, and always include the screenshot in your final reply to the user.

---

## Per-Task Verification

Prefer focused assertions in each task script to verify component values, expected connections, expected isolations, and live simulation health:
- **File-level:** Reopen saved `.pdsprj` via `Circuit.open()` and assert `components()` and `nets()`.
- **Simulation-level:** Launch `Session` + `Simulation`, confirm zero error dialogs on open, verify `sim.start()` advances `simulation_seconds`, and confirm clean shutdown (`session.close()`).
- Never claim electrical or firmware behavior was verified unless it was actually simulated and observed.
