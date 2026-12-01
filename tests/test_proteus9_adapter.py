"""Offline unit tests for the Proteus 9–compatible proteus-automatic-api adapter.

Requires zero live Proteus installation or external network calls.
"""
import struct
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
API_DIR = REPO_ROOT / "skills" / "proteus-skills" / "vendor" / "proteus-automatic-api" / "api"
SCRIPTS_DIR = REPO_ROOT / "skills" / "proteus-skills" / "scripts"
sys.path.insert(0, str(API_DIR))
sys.path.insert(0, str(SCRIPTS_DIR))

import device_library  # noqa: E402
import proteus_project  # noqa: E402
import proteus9_uia  # noqa: E402
import setup_proteus9  # noqa: E402


def _make_synthetic_device_body(props="{*INDEX}\n{DESC=Synthetic Part}\n{*COMPONENT}\n{PRIMITIVE=ANALOG}\n"):
    # Minimal device body satisfying describe_definition boundary checks
    geom = struct.pack("<II", 0, 24) + b"\x00" * 16  # 24 bytes placeholder geometry
    prop_bytes = props.encode("cp1252") + b"\x00"
    total_size = len(geom) + 4 + len(prop_bytes)
    body = struct.pack("<II", total_size, len(geom)) + geom[8:] + struct.pack("<I", len(prop_bytes)) + prop_bytes
    return body


class TestProteus9Adapter(unittest.TestCase):
    def test_library_parses_v400_and_v610(self):
        body = _make_synthetic_device_body()
        with tempfile.TemporaryDirectory() as tmp:
            lib_dir = Path(tmp)

            # Build synthetic v400 LIB
            v400_dir_size = 2 * 80
            v400_off = 32 + v400_dir_size
            v400_hdr = b"DEVICE LIBRARY\x1a\x00" + struct.pack("<IIH", 400, 2, 1) + b"\x00" * 6
            v400_ent = b"RES_V400".ljust(64, b"\x00") + struct.pack("<II", v400_off, 12345) + b"\x00" * 8
            v400_bytes = v400_hdr + v400_ent + b"\x00" * 80 + body
            (lib_dir / "TEST400.LIB").write_bytes(v400_bytes)

            # Build synthetic v610 LIB (Proteus 9)
            v610_dir_size = 2 * 276
            v610_off = 1352 + v610_dir_size
            v610_hdr = (
                b"DEVICE LIBRARY\x1a\x00"
                + struct.pack("<II", 610, 2)
                + b"\x00\x00"
                + struct.pack("<H", 1)
                + b"\x00" * (1352 - 28)
            )
            v610_ent = b"RES_V610".ljust(128, b"\x00") + struct.pack("<II", v610_off, 67890) + b"\x00" * (276 - 136)
            v610_bytes = v610_hdr + v610_ent + b"\x00" * 276 + body
            (lib_dir / "TEST610.LIB").write_bytes(v610_bytes)

            lib = device_library.Library(lib_dir)
            self.assertEqual(len(lib.skipped), 0)
            names = {e["name"] for e in lib._entries}
            self.assertEqual(names, {"RES_V400", "RES_V610"})

            entry, raw_body = lib.definition("RES_V610", library="TEST610")
            self.assertEqual(entry["timestamp"], 67890)
            self.assertEqual(raw_body, body)

    def test_definition_groups_parses_v8_and_v9(self):
        fake_body = struct.pack("<I", 12) + b"ABCDEFGH"

        # v8 DSN
        v8_gfx = b"\x05$GFX1" + struct.pack("<I", 1) + fake_body
        v8_dev = b"\x04DEV1" + struct.pack("<I", 2) + fake_body
        v8_dsn = (
            b"ISIS SCHEMATIC FILE\x1a"
            + b"\xfe\xff" + v8_gfx + b"\x00"
            + b"\xfe\xff" + v8_dev + b"\x00"
            + struct.pack("<I", 0)
            + b"ISIS CIRCUIT FILE\x1a\x00"
        )
        g8 = device_library.definition_groups(v8_dsn)
        self.assertEqual(g8["version"], 8)
        self.assertIn("$GFX1", g8["graphics"])
        self.assertIn("DEV1", g8["devices"])

        # v9 DSN (0xFB 0xFF, u16 name, 8B ts+res, 2 u16 strings incl. GUID, 1B flag)
        guid = b"{76dc7a00-64b2-427c-803a-66517e3465b8}"
        v9_gfx = (
            struct.pack("<H", 5) + b"$GFX9"
            + struct.pack("<II", 11, 0)
            + struct.pack("<H", 0)
            + struct.pack("<H", len(guid)) + guid
            + b"\x00"
            + fake_body
        )
        v9_dev = (
            struct.pack("<H", 4) + b"DEV9"
            + struct.pack("<II", 22, 0)
            + struct.pack("<HH", 0, 0)
            + b"\x00"
            + fake_body
        )
        v9_dsn = (
            b"ISIS SCHEMATIC FILE\x1a"
            + b"\xfb\xff" + v9_gfx + b"\x00\x00"
            + b"\xfb\xff" + v9_dev + b"\x00\x00"
            + struct.pack("<I", 0)
            + b"ISIS CIRCUIT FILE\x1a\x00"
        )
        g9 = device_library.definition_groups(v9_dsn)
        self.assertEqual(g9["version"], 9)
        self.assertIn("$GFX9", g9["graphics"])
        self.assertIn("DEV9", g9["devices"])

    def test_cdb_v7_and_v9_entity_table_offset(self):
        # Synthetic v7 CDB header (title at 50, entity table at title_end + 29)
        cdb7 = bytearray(90)
        cdb7[:21] = struct.pack("<4I", 7, 1, 1, 0) + b"\x04ROOT"
        cdb7[50] = 0  # empty title
        self.assertFalse(proteus_project._is_v9_cdb(cdb7))
        self.assertEqual(proteus_project._cdb_entity_table_offset(cdb7), 80)

        # Synthetic v9 CDB header (title u16 at 51, entity table at title_end + 30)
        cdb9 = bytearray(96)
        cdb9[:22] = struct.pack("<4I", 9, 1, 1, 0) + b"\x04\x00ROOT"
        struct.pack_into("<H", cdb9, 51, 4)
        cdb9[53:57] = b"Main"
        self.assertTrue(proteus_project._is_v9_cdb(cdb9))
        self.assertEqual(proteus_project._cdb_entity_table_offset(cdb9), 87)

    def test_proteus9_executable_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            p9_bin = Path(tmp) / "p9"
            p8_bin = Path(tmp) / "p8"
            p9_bin.mkdir()
            p8_bin.mkdir()
            (p9_bin / "PDS.exe").write_bytes(b"")
            (p9_bin / "Qt5Widgets.dll").write_bytes(b"")
            (p8_bin / "PDS.EXE").write_bytes(b"")

            self.assertTrue(proteus9_uia.is_proteus9_executable(p9_bin / "PDS.exe"))
            self.assertFalse(proteus9_uia.is_proteus9_executable(p8_bin / "PDS.EXE"))

    def test_setup_script_resolves_vendor_dir(self):
        self.assertTrue(setup_proteus9.VENDOR_API_DIR.is_dir())
        self.assertTrue((setup_proteus9.VENDOR_API_DIR / "proteus_automatic_api.py").is_file())

    def test_screenshot_validation_and_session_method(self):
        import proteus_session

        self.assertTrue(callable(getattr(proteus_session.Session, "screenshot", None)))
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "circuit.jpg"
            with self.assertRaises(ValueError):
                proteus9_uia.screenshot(1234, bad)
            existing = Path(tmp) / "circuit.png"
            existing.write_bytes(b"png")
            with self.assertRaises(FileExistsError):
                proteus9_uia.screenshot(1234, existing, overwrite=False)

    def test_proteus9_simulation_log_and_errors_filtering(self):
        from unittest import mock
        import simulation

        class _FakeProc:
            args = [str(Path(__file__))]
            def poll(self):
                return None

        class _FakeSession:
            pid = 4321
            is_proteus9 = True
            process = _FakeProc()
            def _ready(self):
                return {"hwnd": 1}
            def _wait(self, fn, timeout=15):
                return fn()

        sim = simulation.Simulation(_FakeSession())
        sample_log = (
            "PROSPICE 9.00.00 (Build 40376)\n"
            "Loaded netlist 'test.SDF'\n"
            "[SPICE] ERROR: Singular matrix on node N001\n"
        )
        with mock.patch.object(proteus9_uia, "simulation_log", return_value=sample_log):
            self.assertEqual(sim.log(), sample_log)
            diag = sim.errors()
            self.assertEqual(len(diag["messages"]), 1)
            self.assertIn("Singular matrix", diag["messages"][0])


if __name__ == "__main__":
    unittest.main()
