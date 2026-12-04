"""Diagnostic: dump the CDB entity (pin) table and component (property) table of a .pdsprj, without
the codec's strictness, to study native multi-element (U2:A) parts.  python diag_cdb_tables.py file.pdsprj"""
import struct
import sys
import zipfile

sys.path.insert(0, __file__.rsplit("tests", 1)[0] + r"vendor\proteus-automatic-api\api")
from proteus_project import _cdb_entity_table_offset, _is_v9_cdb, _lp  # noqa: E402

cdb = zipfile.ZipFile(sys.argv[1]).read("ROOT.CDB")
v9 = _is_v9_cdb(cdb)
w = 2 if v9 else 1
pos = _cdb_entity_table_offset(cdb)
count = struct.unpack_from("<I", cdb, pos)[0]
pos += 4
print(f"v9={v9} entities={count}")
for _ in range(count):
    index, kind, zero, obj = struct.unpack_from("<4I", cdb, pos)
    pos += 16
    ref, _, pos = _lp(cdb, pos, width=w)
    n = struct.unpack_from("<I", cdb, pos)[0]
    pos += 4
    pins = []
    for _ in range(n):
        a, _, pos = _lp(cdb, pos, width=w)
        b, _, pos = _lp(cdb, pos, width=w)
        pins.append(f"{a}={b}")
    a, pidx, aux = struct.unpack_from("<3I", cdb, pos)
    pos += 12
    print(f"  E idx={index:3d} kind={kind} obj={obj:3d} ref={ref:7s} a={a} prop={pidx:3d} aux={aux:#x} pins={' '.join(pins)}")
print("bridge:", cdb[pos:pos + 15].hex(" "))
pos += 15
count = struct.unpack_from("<I", cdb, pos)[0]
pos += 4
print(f"components={count}")
for _ in range(count):
    hdr = struct.unpack_from("<5I", cdb, pos)
    pos += 20
    s = []
    for _ in range(4):
        v, _, pos = _lp(cdb, pos, width=w)
        s.append(v)
    ln = struct.unpack_from("<I", cdb, pos)[0]
    props = cdb[pos + 4:pos + ln].rstrip(b"\0").decode("ascii", "replace").replace("\r\n", " | ")
    pos += ln
    print(f"  C hdr={hdr} ref={s[0]:7s} val={s[1]:10s} dev={s[2]:10s} pkg={s[3]:10s} props={props[:70]}")
print("tail:", cdb[pos:].hex(" "))
