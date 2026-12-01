# Proteus Skills: Buttons, Switches, and Logic Inputs

> **Version Scope Note:** The live actuator readback API (`controls()`, `control_state()`, `press()`, `release()`, `set_switch()`) in `interactive_native.py` relies on verified 32-bit **Proteus 8.16 SP3 (`8.16.36097`)** DLL layouts (`ISIS.DLL`, `NETLIST.DLL`, `PRIMS.DLL`, `WINCORE.DLL`).
>
> On **Proteus 9 Professional (x64 / Qt5)**, you can still import, place, wire, and configure `BUTTON`, `SW-SPST`, `SWITCH`, `LOGICSTATE`, and `LOGICTOGGLE` components offline with `Circuit`, or drive automated test stimuli using Proteus 9's built-in **Generator Scripts**, clock/pulse generators, or `LOGICSTATE` `STATE` properties.

Uses the public `proteus-automatic-api` interface for six two-state input devices: `BUTTON`, `SW-SPST`, `SW-SPST-MOM`, `SWITCH`, `LOGICSTATE`, and `LOGICTOGGLE`. Requires real power rails, valid wiring, simulation models, and (for MCU circuits) matching firmware.

---

## Step 1: Bind Controls, Save, and Reopen

Given an existing project containing a wired `BUTTON` named `SW1`:

```python
from proteus_automatic_api import Circuit

c = Circuit.open(control_project_path)
print(c.components(), c.pins("SW1"))
c.bind_controls("SW1")
project = c.save("button_bound.pdsprj", overwrite=True)
```

For newly added controls, call `import_device()` then `add()`, and inspect `pins()` before wiring (for example, `BUTTON` and `SW-SPST` do not share identical pin names).

- Proteus shares 10 global actuator key slots (`0`–`9`) across the project. Each two-state control consumes 2 slots (`INC` and `DEC`), giving a maximum of 5 bound controls (reduced by any existing `INC`, `DEC`, or `KEY` bindings on other components).
- `bind_controls("SW1", "SW2")` preserves bindings on untouched components, assigns `INC`/`DEC` on the targets, and clears `KEY` on the targets. Duplicate references, unknown parts, unsupported devices, or insufficient slot capacity fail atomically before modifying `Circuit`.
- Inspect saved bindings via `c.components()` under `properties`.
- **Save and reopen in a new `Session` after binding.** An already-open Proteus instance caches its old key-binding table; close the old session first so it cannot overwrite the newly bound file.

---

## Step 2: Drive Controls and Record Timing (Proteus 8.16 SP3)

Run against the bound `project` produced above (this snippet validates input state only; verifying downstream electrical or MCU response requires additional observation):

```python
from proteus_automatic_api import Session, Simulation

s = Session(project, executable=executable_path)
sim = Simulation(s)
try:
    controls = {item["ref"]: item for item in sim.controls()}
    assert controls["SW1"]["bound"]
    initial = sim.run_for(0.01)  # Starts and pauses at the breakpoint
    pressed = sim.press("SW1")
    assert sim.control_state("SW1") == 1
    assert sim.press("SW1")["changed"] is False
    held = sim.run_for(0.1)
    released = sim.release("SW1")
    assert sim.control_state("SW1") == 0
    settled = sim.run_for(0.01)  # Allow circuit/firmware time to process release
    print({
        "pressed": pressed,
        "released": released,
        "actual_hold_seconds": released["command_time_seconds"] - pressed["command_time_seconds"],
        "runs": [initial, held, settled],
    })
    sim.stop()
    s.save()
finally:
    try:
        sim.stop()
    finally:
        s.close()
```

### API Reference

| Method | Semantics |
|---|---|
| `controls()` | Lists supported controls with `ref`, `device`, `state`, `kind` (`momentary` or `latched`), and `bound`. |
| `control_state(ref)` | Returns the current `0` or `1` state of a control without exporting a netlist. |
| `press(ref)` | Sets state to `1` and holds it (not an auto-release click; has no `duration` parameter). |
| `release(ref)` | Sets state to `0`. |
| `set_switch(ref, closed)` | Requires boolean `True` or `False` (`1`/`0` rejected). |

- Mutating calls require the simulation to be running or paused (not stopped). Calling them while running briefly pauses, applies the change, and resumes.
- Mutating calls return `ref`, `state`, `changed`, and `command_time_seconds`. If the control is already in the requested state, `changed` is `False` and no command is dispatched.
- Compute actual hold duration from `released["command_time_seconds"] - pressed["command_time_seconds"]` rather than assuming `run_for(0.1)` elapsed an exact 100 ms.

---

## Step 3: Verify Downstream Response

`control_state() == 1` only proves the actuator state changed — it does not prove downstream voltage, MCU pin sampling, or output pin toggling. Continue running the simulation after each input transition, then inspect actual GPIO logs (`sim.gpio_events()` / `sim.log()`) or graph exports. Keep both command timestamps and response event timestamps as evidence.

---

## Troubleshooting

- **Unbound / stale cache:** Close the old `Session`, run `bind_controls()`, save, and open a fresh `Session`.
- **Slot conflict / capacity exceeded:** Check all `INC`/`DEC`/`KEY` properties across the project; the 5-control limit cannot be bypassed by sharing slots.
- **Called while stopped:** Call `run_for()` or `start()` before toggling controls.
- **Control toggles but MCU does not react:** Verify power rails, pin mapping, pull-up/pull-down resistors, clock settings, and loaded firmware; continue simulating and inspect logs rather than repeatedly calling `press()`.
- **Unsupported build/model (e.g., Proteus 9):** Report the limitation clearly; never patch DLL fingerprints or guess memory offsets. Use Generator Scripts, clock sources, or `LOGICSTATE` properties on Proteus 9 instead.
