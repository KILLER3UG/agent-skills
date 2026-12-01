# Library Setup, Distribution, and Version Compatibility

This skill ships with a vendored, **Proteus 9 Professional + Proteus 8.16**–compatible copy of `proteus-automatic-api` under `<skill-dir>/vendor/proteus-automatic-api/api/`, adapted from the MIT-licensed upstream repository.

## Sources & Attribution

| Item | Value |
|---|---|
| Skill / Invoke Name | Proteus Skills / `$proteus-skills` |
| Python Package / Import | `proteus-automatic-api` / `proteus_automatic_api` |
| Vendored Path (Proteus 8 + 9) | `<skill-dir>/vendor/proteus-automatic-api/api/` |
| Upstream Skill Repo | https://github.com/kudoumakoto6523-design/proteus-skills |
| Upstream Package Repo (Proteus 8.16 only) | https://github.com/kudoumakoto6523-design/Proteus_automatic_package |

---

## Recommended Portable Setup (Proteus 9 & Proteus 8.16)

Run the bundled setup script from any directory:

```powershell
python "<skill-dir>/scripts/setup_proteus9.py"
```

What `setup_proteus9.py` does:
1. Creates `<skill-dir>/.venv-proteus` (or a custom path via `--venv <dir>`) using Python's built-in `venv` module — no network access or external packages required.
2. Writes `proteus_automatic_api.pth` inside the venv's `site-packages` pointing directly to `<skill-dir>/vendor/proteus-automatic-api/api/`.
3. Probes the local Windows environment and prints JSON reporting:
   - `python`: absolute path to the ready virtual environment interpreter
   - `library_dir` / `library_exists`
   - `template_source` / `template_exists`
   - `pds_executable` / `pds_exists`
   - `is_proteus9`: `true` if `Qt5Widgets.dll` is present next to `PDS.exe`

Use the returned `python` executable for all subsequent Proteus task scripts.

---

## Upstream `ensure_library.py` Notice

The original `scripts/ensure_library.py` script from upstream downloads the unpatched `0.2.0` ZIP from GitHub, which **only supports Proteus 8.16 (`v400` `.LIB`, `CDB v7`, `FILEVER 840/847`, 32-bit Win32/MFC)**.

- **On Proteus 9 Professional:** Always use `scripts/setup_proteus9.py` and do **not** run `scripts/ensure_library.py --update`.
- **On Proteus 8.16 SP3:** You can use either the vendored runtime (`setup_proteus9.py`, which preserves full Proteus 8.16 compatibility) or the upstream installer (`ensure_library.py`).

---

## Verification Scope

- **Proteus 9 Professional (`9.0.40482.2`, x64 Qt5) + Python 3.12:** Verified `v610` `.LIB` catalog indexing (57,010 devices, 0 skipped), `Circuit` creation + `import_device()` + `save()` + `Circuit.open()`, and live `Session` + `Simulation` (`stopped → running → paused → stopped`, live `StatusBar` clock readback, clean exit code `0`).
- **Proteus 8.16 SP3 (`8.16.36097`, x86) + Python 3.12:** Original upstream verification baseline for `v400` `.LIB`, `CDB v7`, Win32 menus, SDF netlist export, graph CSV export, and `interactive_native.py` actuator controls.
