"""Set up a local Python virtual environment wired to the vendored Proteus 8/9 API.

Portable across Windows machines: resolves paths relative to this script and
%LOCALAPPDATA% with zero hardcoded user paths.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import venv


SKILL_DIR = Path(__file__).resolve().parent.parent
VENDOR_API_DIR = SKILL_DIR / "vendor" / "proteus-automatic-api" / "api"


def venv_python(venv_dir: Path) -> Path:
    if sys.platform == "win32":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def ensure_venv(venv_dir: Path) -> Path:
    py = venv_python(venv_dir)
    if not py.is_file():
        venv.create(venv_dir, with_pip=False)
    site_pkg = subprocess.check_output(
        [str(py), "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
        text=True,
    ).strip()
    pth = Path(site_pkg) / "proteus_automatic_api.pth"
    pth.write_text(str(VENDOR_API_DIR) + "\n", encoding="utf-8")
    return py


def probe_environment(py: Path) -> dict:
    code = (
        "import json, proteus_automatic_api as p, device_library as dl, component_codec as cc, proteus9_uia as uia; "
        "pds = uia.default_pds_executable(); "
        "print(json.dumps({"
        "'version': p.__version__, "
        "'library_dir': str(dl.LIBRARY_ROOT), "
        "'library_exists': dl.LIBRARY_ROOT.is_dir(), "
        "'template_source': str(cc.SOURCE), "
        "'template_exists': cc.SOURCE.is_file(), "
        "'pds_executable': str(pds), "
        "'pds_exists': pds.is_file(), "
        "'is_proteus9': uia.is_proteus9_executable(pds) if pds.is_file() else False"
        "}))"
    )
    out = subprocess.check_output([str(py), "-c", code], text=True).strip()
    return json.loads(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--venv",
        type=Path,
        default=SKILL_DIR / ".venv-proteus",
        help="Target virtual environment directory (default: <skill-dir>/.venv-proteus)",
    )
    args = parser.parse_args(argv)
    if not VENDOR_API_DIR.is_dir():
        raise SystemExit(f"Missing vendored API directory: {VENDOR_API_DIR}")
    py = ensure_venv(args.venv.resolve())
    info = probe_environment(py)
    result = {
        "action": "ready",
        "python": str(py),
        "vendor_api": str(VENDOR_API_DIR),
        **info,
    }
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
