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

        # Synthetic v9 CDB header (title u16 at 73, entity table at title_end + 8).
        # Offset 51 holds fixed bytes 00 00 0a 00 00 00 in real files, not the title:
        # Proteus-saved projects title the sheet "Master Sheet" at 73.
        cdb9 = bytearray(96)
        cdb9[:22] = struct.pack("<4I", 9, 1, 1, 0) + b"\x04\x00ROOT"
        cdb9[51:57] = bytes.fromhex("00000a000000")
        struct.pack_into("<H", cdb9, 73, 4)
        cdb9[75:79] = b"Main"
        self.assertTrue(proteus_project._is_v9_cdb(cdb9))
        self.assertEqual(proteus_project._cdb_entity_table_offset(cdb9), 87)
        # Empty title (the Rescap template) gives the same offset the old formula did.
        struct.pack_into("<H", cdb9, 73, 0)
        self.assertEqual(proteus_project._cdb_entity_table_offset(cdb9), 83)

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


class TestMultiElementParts(unittest.TestCase):
    """Gates/flip-flops packaged several per IC (74LS00 = 4 NANDs as U2:A..U2:D)."""

    def test_pinout_record_parses_elements_and_power(self):
        text = ("*PINOUT 74LS00\r\nELEMENTS=4\r\nPINS=14\r\nIP A = 1,4,10,13\r\nIP B = 2,5,9,12\r\n"
                "OP Y = 3,6,8,11\r\nPP (VCC) = 14\r\nPP (GND) = 7\r\n").encode("cp1252")
        body = struct.pack("<I", len(text) + 5) + text + b"\0"
        pinout = device_library.parse_pinout_record(body)
        self.assertEqual(pinout["name"], "74LS00")
        self.assertEqual(pinout["elements"], 4)
        self.assertEqual(pinout["pins"]["A"], ["1", "4", "10", "13"])
        self.assertEqual(pinout["power"], {"VCC": "14", "GND": "7"})
        bad = text.replace(b"OP Y = 3,6,8,11", b"OP Y = 3,6")
        with self.assertRaises(proteus_project.UnsupportedFormat):
            device_library.parse_pinout_record(struct.pack("<I", len(bad) + 5) + bad + b"\0")

    def test_element_refs_and_pin_table(self):
        import component_codec as codec

        self.assertEqual(codec._split_ref("U2:C"), ("U2", 2))
        self.assertEqual(codec._split_ref("R1"), ("R1", None))
        self.assertEqual([codec._element_letters(i) for i in (0, 3, 25, 26)], ["A", "D", "Z", "AA"])
        for ref in ("U2", "U2:A", "U12:AB"):
            self.assertRegex(ref, "^" + codec.REF_PATTERN + "$")
        for ref in ("U2:a", "U2:", "U:A"):
            self.assertNotRegex(ref, "^" + codec.REF_PATTERN + "$")
        pinout = {"name": "74LS00", "elements": 4,
                  "pins": {"A": ["1", "4", "10", "13"], "B": ["2", "5", "9", "12"], "Y": ["3", "6", "8", "11"]}}
        table = codec._element_table(pinout, ["A", "B", "Y"])
        self.assertEqual(table[2], [("A", "10"), ("B", "9"), ("Y", "8")])  # U2:C pads, as Proteus numbers them

    def test_per_element_properties_merge_into_package_record(self):
        import component_codec as codec

        # INIT is user-editable per flip-flop, so the shared 74LS76 record stores INIT_A / INIT_B.
        self.assertEqual(codec._per_element_keys({"PROPDEFS": [
            "{INIT=Initial State,STRING,0}", "{MODFILE=Model,READONLY}", "{PACKAGE=Package,PACKAGE}"]}), ["INIT"])
        props = "{MODFILE=74XX76.MDF}\n{PACKAGE=DIL16}\n{INIT=1}\n"
        lines = proteus_project.element_property_lines(props, "B", {"INIT"})
        self.assertEqual(lines, ["{MODFILE=74XX76.MDF}", "{PACKAGE=DIL16}", "{INIT_B=1}"])
        self.assertTrue(codec._is_element_line("{INIT_B=1}", {"INIT"}))
        self.assertFalse(codec._is_element_line("{MODFILE=74XX76.MDF}", {"INIT"}))
        package = "{MODFILE=74XX76.MDF}\n{PACKAGE=DIL16}\n{INIT_A=0}\n{ITFMOD=TTLLS}\n{INIT_B=1}\n"
        self.assertTrue(proteus_project._element_properties_match(props, package, "B"))
        self.assertFalse(proteus_project._element_properties_match(props, package, "A"))

    def test_build_branch_save_reopen_with_installed_library(self):
        """End to end with the real Proteus library (skipped where Proteus is not installed)."""
        import component_codec as codec

        if not (codec.SOURCE.is_file() and device_library.LIBRARY_ROOT.is_dir()):
            self.skipTest("Proteus template project / library not installed")
        G = 254000
        c = codec.Circuit()
        for device, library in (("74LS00", "74LS"), ("74LS76", "74LS"), ("RESISTOR", None)):
            if device not in c.templates:
                c.import_device(device, library=library)
        for i, element in enumerate("ABCD"):
            c.add("74LS00", f"U2:{element}", "74LS00", i * 12 * G, 0)
        c.add("74LS76", "U3:A", "74LS76", 0, 20 * G)
        c.add("74LS76", "U3:B", "74LS76", 24 * G, 20 * G)
        c.set_properties("U3:B", INIT="1")
        self.assertEqual([p["number"] for p in c.pins("U2:C")], ["10", "9", "8"])
        for bad in (("74LS00", "U2", "74LS00"), ("74LS00", "U4:E", "74LS00"), ("74LS76", "U2:E", "74LS76")):
            with self.assertRaises(proteus_project.UnsupportedFormat):
                c.add(*bad, 60 * G, 60 * G)
        c.add("RESISTOR", "R1", "1k", 0, -10 * G)
        c.set_properties("R1", VALUE="2k2")  # VALUE maps to the instance value
        self.assertEqual(next(p for p in c.components() if p["ref"] == "R1")["value"], "2k2")

        # Branch a 3rd and 4th pin onto a wired net with an explicit layout.
        c.connect("U2:A.Y", "U2:B.A")
        a_y, b_a, b_b = (next(p for p in c.pins(ref) if p["name"] == pin)["position"]
                         for ref, pin in (("U2:A", "Y"), ("U2:B", "A"), ("U2:B", "B")))
        junction = (a_y[0] + G, a_y[1])  # between U2:A.Y (exits right) and U2:B inputs (exit left)
        with self.assertRaises(proteus_project.UnsupportedFormat):  # must list the whole net
            c.connect_net(["U2:B.A", "U2:B.B", "U2:C.A"], junctions=[junction], paths={})
        c.connect_net(["U2:A.Y", "U2:B.A", "U2:B.B"], junctions=[junction], paths={
            "U2:A.Y": [a_y, junction],
            "U2:B.A": [b_a, (junction[0], b_a[1]), junction],
            "U2:B.B": [b_b, (junction[0], b_b[1]), junction]})
        net = next(n for n in c.nets(physical=True) if ("U2:A", "Y") in n)
        self.assertEqual(set(net), {("U2:A", "Y"), ("U2:B", "A"), ("U2:B", "B")})

        with tempfile.TemporaryDirectory() as folder:
            saved = c.save(Path(folder) / "elements.pdsprj")
            cdb = proteus_project.Project(saved)._cdb
            records, _ = codec._entities(cdb)
            self.assertEqual((records["U2:C"]["auxiliary"], [n for _, n in records["U2:C"]["pins"]]), (2, ["10", "9", "8"]))
            self.assertEqual(records["U2:A"]["property_index"], records["U2:D"]["property_index"])
            self.assertIn(b"{INIT_A=0}", bytes(cdb))
            self.assertIn(b"{INIT_B=1}", bytes(cdb))
            reopened = codec.Circuit.open(saved)
            self.assertEqual([p["number"] for p in reopened.pins("U3:B")][:1], ["9"])
            self.assertIn(("U2:B", "B"), next(n for n in reopened.nets(physical=True) if ("U2:A", "Y") in n))
            reopened.save(Path(folder) / "resaved.pdsprj")


if __name__ == "__main__":
    unittest.main()
