# proteus-automatic-api (Proteus 9 + Proteus 8.16 Edition)

Python library for programmatically creating, editing, and simulating real **Proteus (`.pdsprj`)** circuits on Windows using Python's standard library only.

> **Attribution:** Based on [kudoumakoto6523-design/Proteus_automatic_package](https://github.com/kudoumakoto6523-design/Proteus_automatic_package) `0.2.0` (MIT License), extended with native **Proteus 9 Professional (x64 / Qt5)** support.

---

## Key Additions for Proteus 9 Professional

- **Auto-detected paths:** Automatically locates `%LOCALAPPDATA%\Programs\Labcenter Electronics\Proteus 9 Professional\Bin\PDS.exe`, `%LOCALAPPDATA%\Labcenter Electronics\Proteus 9 Professional\Library`, and `...\Samples\Graph Based Simulation\Rescap.pdsprj` (with fallback to Proteus 8 defaults).
- **`.LIB` `v610` parser (`device_library.py`, `pin_geometry.py`):** Parses both Proteus 9 (`v610`, 1352-byte header, 276-byte entries) and Proteus 8 (`v400`, 32-byte header, 80-byte entries) device catalogs.
- **Native `.pdsprj` `FILEVER="905"` / `CDB v9` codec (`proteus_project.py`, `component_codec.py`, `net_objects.py`, `wire_codec.py`):** Reads and writes `CDB v9` (`<H` strings, 15-byte entity/property bridge), `ROOT.DSN` `<I` text records, `<H` symbols/terminals, `0xFB 0xFF` embedded definition groups with GUID metadata, and `0x06 0x03` pin markers, while preserving Proteus 8 (`FILEVER 840/847`, `CDB v7`) compatibility.
- **Clean Qt5 UI Automation session driver (`proteus9_uia.py`, `proteus_session.py`, `simulation.py`):** Drives `start()`, `pause()`, `stop()`, `close()`, live `StatusBar` simulation time readback, `sim.log()` / `sim.errors()` reading from the UIA `Log message table` (without touching the clipboard), and PNG schematic screenshots (`session.screenshot()`) on Proteus 9 without DLL reverse-engineering or raw process memory reading.

---

## Quick Usage

```python
from proteus_automatic_api import Circuit, Library, Session, Simulation

lib = Library()
print("Indexed devices:", len(lib._entries))

circuit = Circuit()
circuit.add("RESISTOR", "R1", "10k", 0, 0)
circuit.add("CAPACITOR", "C1", "100n", 2540000, 0)
circuit.connect("R1.2", "C1.2")
circuit.add_terminal("ground", "", "C1.1")
project = circuit.save("rc.pdsprj", overwrite=True)

session = Session(project)
try:
    sim = Simulation(session)
    print(sim.start())
    print(sim.stop())
finally:
    session.close()
```

---

## Compatibility Notes

- **Proteus 9 Professional (`9.0.40482.2`, x64 Qt5):** Full library lookup/import, schematic creation/editing/reopen, and UIA-based `Session` / `Simulation` (`start`, `pause`, `stop`, `status`, `close`).
- **Proteus 8.16 SP3 (`8.16.36097`, x86):** Full original feature set including Win32 menus, SDF netlist export, graph CSV export, and `interactive_native.py` actuator readback.
- **License:** MIT (see `LICENSE`).
