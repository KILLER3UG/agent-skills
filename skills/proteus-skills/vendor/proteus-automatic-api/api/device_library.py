"""Read installed Proteus DEVICE LIBRARY v400 catalogues and embedded definitions."""
import argparse
import json
import re
import struct
from pathlib import Path

from pin_geometry import _device_pins
from proteus_project import UnsupportedFormat, _need


import os

def _default_library_root():
    local = os.environ.get("LOCALAPPDATA")
    candidates = []
    if local:
        candidates.append(Path(local) / "Labcenter Electronics" / "Proteus 9 Professional" / "Library")
    candidates.extend([
        Path(r"C:\ProgramData\Labcenter Electronics\Proteus 8 Professional\LIBRARY"),
        Path(r"C:\ProgramData\program\LIBRARY"),
    ])
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[-1]


LIBRARY_ROOT = _default_library_root()


def property_sections(raw):
    """Preserve model/default/footprint sections; do not conflate package pin maps."""
    sections, current = {}, "PREAMBLE"
    for line in raw.splitlines():
        line = line.strip()
        marker = re.fullmatch(r"\{\*([^}]+)\}", line)
        if marker:
            current = marker.group(1)
        elif line.startswith("*PINOUT "):
            current = line
        elif line:
            sections.setdefault(current, []).append(line)
    return sections


def properties_dict(lines):
    result = {}
    for line in lines:
        line = line.strip().strip("{}")
        if "=" in line:
            key, value = line.split("=", 1)
            result[key.strip()] = value.strip()
    return result


def parse_pinout_record(body):
    """Decode a separate package pinout record ("[74LS00]" in a LIB or embedded DSN group).

    Body = u32 size + text + NUL, text like:
        *PINOUT 74LS00 / ELEMENTS=4 / PINS=14 / IP A = 1,4,10,13 / OP Y = 3,6,8,11 / PP (VCC) = 14
    Returns {"name", "elements", "pins": {logical: [pad per element]}, "power": {hidden: pad}}.
    """
    _need(isinstance(body, (bytes, bytearray)) and len(body) >= 6, "Truncated pinout record")
    size = struct.unpack_from("<I", body)[0]
    _need(size == len(body) and body[-1] == 0, "Invalid pinout record boundary")
    text = body[4:-1].decode("cp1252")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    _need(lines and lines[0].startswith("*PINOUT "), "Not a pinout record")
    result = {"name": lines[0][8:].strip(), "elements": 1, "pins": {}, "power": {}}
    for line in lines[1:]:
        key = re.fullmatch(r"([A-Z]+)\s*=\s*(.*)", line)
        if key:
            if key[1] == "ELEMENTS":
                result["elements"] = int(key[2])
            continue
        pin = re.fullmatch(r"([A-Z]{2})\s+(\(([^()]+)\)|\S+)\s*=\s*(.+)", line)
        _need(pin is not None, f"Unsupported pinout line: {line}")
        pads = [pad.strip() for pad in pin[4].split(",")]
        if pin[3] is not None:  # "(VCC)" = hidden power pin shared by the package
            result["power"][pin[3]] = pads[0]
        else:
            result["pins"][pin[2]] = pads
    _need(result["elements"] >= 1 and all(len(p) == result["elements"] for p in result["pins"].values()),
          "Pinout pad lists do not match ELEMENTS")
    return result


def describe_definition(entry, body):
    _need(isinstance(body, (bytes, bytearray)) and len(body) >= 24, "Truncated device definition")
    geometry_end = struct.unpack_from("<I", body, 4)[0]
    _need(20 <= geometry_end <= len(body) - 4, "Invalid geometry/property boundary")
    size = struct.unpack_from("<I", body, geometry_end)[0]
    _need(geometry_end + 4 + size == len(body) and body[-1] == 0, "Invalid device property boundary")
    try:
        raw = body[geometry_end + 4:-1].decode("cp1252")
    except UnicodeDecodeError as exc:
        raise UnsupportedFormat("Unsupported device property encoding") from exc
    sections = property_sections(raw)
    defaults = properties_dict(sections.get("COMPONENT", []))
    index = properties_dict(sections.get("INDEX", []))
    result = dict(entry, description=index.get("DESC", ""), category=index.get("CAT", ""),
                  properties_raw=raw, sections=sections, defaults=defaults,
                  models={k: defaults[k] for k in ("PRIMITIVE", "MODEL", "MODFILE", "MODDLL", "ITFMOD") if k in defaults},
                  package=defaults.get("PACKAGE"), pinouts={k[8:]: v for k, v in sections.items() if k.startswith("*PINOUT ")})
    try:
        result["pins"] = _device_pins(body, 0, len(body))
        result["pin_parse_status"] = "parsed"
    except UnsupportedFormat as exc:
        result["pins"] = []
        result["pin_parse_status"] = str(exc)
    return result


class Library:
    def __init__(self, directory=LIBRARY_ROOT):
        self.directory = Path(directory).resolve()
        _need(self.directory.is_dir(), f'Missing Proteus library directory: {self.directory}')
        _need(self.directory.is_dir(), "Device library directory does not exist")
        self._entries = []
        self.skipped = []
        for path in sorted(self.directory.glob("*.LIB")):
            file_size = path.stat().st_size
            with path.open("rb") as stream:
                header = stream.read(32)
                if len(header) < 32 or not header.startswith(b"DEVICE LIBRARY\x1a\0"):
                    continue
                version, capacity = struct.unpack_from("<II", header, 16)
                if version == 400:
                    count = struct.unpack_from("<H", header, 24)[0]
                    if not 0 <= count <= capacity <= 65535:
                        self.skipped.append({"path": str(path), "version": version})
                        continue
                    directory_bytes = stream.read(capacity * 80)
                    _need(len(directory_bytes) == capacity * 80, "Truncated LIB directory")
                    for index in range(count):
                        entry = directory_bytes[index * 80:(index + 1) * 80]
                        name = entry[:64].split(b"\0", 1)[0].decode("cp1252")
                        offset = struct.unpack_from("<I", entry, 64)[0]
                        _need(name and 32 + capacity * 80 <= offset <= file_size - 4,
                              "Device pointer outside LIB body area")
                        self._entries.append({"name": name, "library": path.stem,
                            "path": str(path), "offset": offset, "timestamp": struct.unpack_from("<I", entry, 68)[0]})
                elif version == 610:
                    count = struct.unpack_from("<H", header, 26)[0]
                    if not 0 <= count <= capacity <= 65535 or 1352 + capacity * 276 > file_size:
                        self.skipped.append({"path": str(path), "version": version})
                        continue
                    stream.seek(1352)
                    directory_bytes = stream.read(capacity * 276)
                    _need(len(directory_bytes) == capacity * 276, "Truncated v610 LIB directory")
                    for index in range(count):
                        entry = directory_bytes[index * 276:(index + 1) * 276]
                        name = entry[:128].split(b"\0", 1)[0].decode("cp1252")
                        offset = struct.unpack_from("<I", entry, 128)[0]
                        _need(name and 1352 + capacity * 276 <= offset <= file_size - 4,
                              "Device pointer outside v610 LIB body area")
                        self._entries.append({"name": name, "library": path.stem,
                            "path": str(path), "offset": offset, "timestamp": struct.unpack_from("<I", entry, 132)[0]})
                else:
                    self.skipped.append({"path": str(path), "version": version})
                    continue

    def search(self, query="", limit=30):
        _need(isinstance(query, str) and type(limit) is int and 1 <= limit <= 1000, "Invalid search")
        tokens = query.casefold().split()
        return [dict(entry) for entry in self._entries
                if all(token in (entry["name"] + " " + entry["library"]).casefold() for token in tokens)][:limit]

    def _entry(self, name, library=None):
        _need(isinstance(name, str) and 0 < len(name) <= 63, "Invalid device name")
        _need(library is None or isinstance(library, (str, Path)), "Invalid library selector")
        matches = [entry for entry in self._entries if entry["name"].casefold() == name.casefold()
                   and (library is None or entry["library"].casefold() == Path(library).stem.casefold())]
        if len(matches) > 1 and library is None:
            # Common case: the same part in DEVICE and DEVIEEE (IEEE-style symbol duplicate).
            # Prefer the non-IEEE library; pass library=... to choose explicitly.
            plain = [entry for entry in matches if not entry["library"].upper().endswith("IEEE")]
            if len(plain) == 1:
                matches = plain
        _need(len(matches) == 1, f"Expected one device {name}; matches: {[e['library'] for e in matches]}"
              " (pass library=... to choose)")
        return matches[0]

    def pinout(self, name, library=None):
        """Return (entry, body) of a separate pinout record such as [74LS00], or None."""
        try:
            entry = self._entry(f"[{name}]", library)
        except UnsupportedFormat:
            if library is None:
                return None
            try:
                entry = self._entry(f"[{name}]", None)
            except UnsupportedFormat:
                return None
        return self.definition(entry["name"], entry["library"])

    def definition(self, name, library=None):
        """Return exact device bytes for an explicit importer, with catalogue provenance."""
        entry = self._entry(name, library)
        with Path(entry["path"]).open("rb") as stream:
            stream.seek(entry["offset"])
            header = stream.read(4)
            _need(len(header) == 4, "Truncated device length")
            size = struct.unpack("<I", header)[0]
            _need(20 <= size <= 32 * 1024 * 1024, "Invalid device size")
            body = struct.pack("<I", size) + stream.read(size - 4)
        _need(len(body) == size, "Truncated device body")
        return dict(entry), body

    def get(self, name, library=None):
        entry, body = self.definition(name, library)
        return describe_definition(entry, body)


def definition_groups(dsn):
    """Decode the two name/timestamp/length-delimited graphics and device groups (v8 and v9)."""
    root = dsn.find(b"ISIS CIRCUIT FILE\x1a\0")
    _need(root > 0, "Missing circuit section")
    # Proteus 9 (FILEVER 905): marker 0xFB 0xFF, u16 name length, 8B ts/res + 2 u16 strings + 1B flag + body
    for marker in (match.start() for match in re.finditer(b"\xfb\xff", dsn[:root])):
        try:
            pos, groups = marker, []
            for _ in range(2):
                _need(dsn[pos:pos + 2] == b"\xfb\xff", "Missing v9 definition-group marker")
                pos += 2
                entries = {}
                while pos + 2 <= root - 4:
                    start = pos
                    length = struct.unpack_from("<H", dsn, pos)[0]
                    if length == 0:
                        pos += 2
                        break
                    _need(0 < length < 256, "Unsupported v9 definition name")
                    name = dsn[pos + 2:pos + 2 + length].decode("cp1252")
                    p = pos + 2 + length + 8
                    _need(p + 5 <= root - 4, "Truncated v9 definition header")
                    l1 = struct.unpack_from("<H", dsn, p)[0]
                    p += 2 + l1
                    _need(p + 3 <= root - 4, "Truncated v9 definition string 1")
                    l2 = struct.unpack_from("<H", dsn, p)[0]
                    p += 2 + l2 + 1
                    body = p
                    _need(body + 4 <= root - 4, "Truncated v9 definition size")
                    size = struct.unpack_from("<I", dsn, body)[0]
                    end = body + size
                    _need(4 <= size and end <= root - 4 and name not in entries, "Invalid v9 definition boundary")
                    entries[name] = {"entry": bytes(dsn[start:end]), "body": bytes(dsn[body:end])}
                    pos = end
                groups.append(entries)
            _need(pos == root - 4, "v9 definition groups do not end at the circuit pointer")
            return {"start": marker, "end": pos, "graphics": groups[0], "devices": groups[1], "version": 9}
        except (UnsupportedFormat, UnicodeDecodeError, struct.error, IndexError):
            continue
    # Proteus 8 (FILEVER 840/847): marker 0xFE 0xFF, u8 name length, 4B timestamp + body
    for marker in (match.start() for match in re.finditer(b"\xfe\xff", dsn[:root])):
        try:
            pos, groups = marker, []
            for _ in range(2):
                _need(dsn[pos:pos + 2] == b"\xfe\xff", "Missing definition-group marker")
                pos += 2
                entries = {}
                while dsn[pos] != 0:
                    start, length = pos, dsn[pos]
                    _need(0 < length < 255, "Unsupported definition name")
                    name = dsn[pos + 1:pos + 1 + length].decode("ascii")
                    body = pos + 1 + length + 4
                    size = struct.unpack_from("<I", dsn, body)[0]
                    end = body + size
                    _need(4 <= size and end <= root - 4 and name not in entries, "Invalid definition boundary")
                    entries[name] = {"entry": bytes(dsn[start:end]), "body": bytes(dsn[body:end])}
                    pos = end
                pos += 1
                groups.append(entries)
            _need(pos == root - 4, "Definition groups do not end at the circuit pointer")
            return {"start": marker, "end": pos, "graphics": groups[0], "devices": groups[1], "version": 8}
        except (UnsupportedFormat, UnicodeDecodeError, struct.error, IndexError):
            continue
    raise UnsupportedFormat("Unsupported embedded-definition directory")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query")
    parser.add_argument("--get", action="store_true")
    parser.add_argument("--library")
    args = parser.parse_args()
    catalogue = Library()
    print(json.dumps(catalogue.get(args.query, args.library) if args.get else catalogue.search(args.query),
                     ensure_ascii=False, indent=2))
