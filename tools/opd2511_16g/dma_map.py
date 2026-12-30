"""Reject low DMA candidates that intersect even a single reserved byte."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile

from prepare import BUILD, ROOT, check_memory, require
from ram_probe import compile_app
from rebuild import digest

LENGTH = 128 << 10
FDT = ROOT / "inputs/opd2511-local.dtb"
RAM = ROOT / "out/opd2511-install/evidence/android-ram.json"
SITES = (0x82900000, 0x84800000, 0xa9000000, 0xad800000, 0xc5000000,
         0xd2000000, 0xe4000000, 0xf0000000)


def reserved_fdt():
    # Include all static reservations, even disabled nodes. Dynamic reservations
    # and Linux's nested kernel ranges are checked separately against /proc/iomem.
    require(digest(FDT) == "d0f6f02e09c9e39d8012b0de6632371e7deaf1a3fb19182b882bd29a0478ca2f",
            "unrecognized local device tree")
    parent = "/reserved-memory"
    def read(flags, *args):
        return subprocess.check_output(["fdtget", *flags, FDT, *args], text=True).splitlines()
    require(read(["-tu"], parent, "#address-cells", parent, "#size-cells") == ["2", "2"],
            "unknown reserved-memory format")
    nodes = read(["-l"], parent)
    values = read(["-tx", "-d", "dynamic"],
                  *(s for n in nodes for s in (parent + "/" + n, "reg")))
    require(len(nodes) == len(values) == 67, "incomplete memory reservations")
    ranges = []
    for value in values:
        if value == "dynamic":
            continue
        cells = [int(x, 16) for x in value.split()]
        require(cells and len(cells) % 4 == 0, "invalid reservation")
        for i in range(0, len(cells), 4):
            hi, lo, upper, lower = cells[i:i+4]
            first, size = hi << 32 | lo, upper << 32 | lower
            if size:
                ranges.append((first, first + size))
    require(len(ranges) >= 50, "missing static reservations")
    return ranges


def audit():
    require(digest(RAM) == "170a3783b4fafed7020bf62c7f6a3584bf9dd890c77eedebdb9dc965dd1beb9c",
            "unexpected Android RAM snapshot")
    live = json.loads(RAM.read_text())
    facts = json.loads((ROOT / "inputs/device-OPD2511-16-512.json").read_text())
    require(live["target"] == ["OP6546L1", BUILD, "_a"], "wrong firmware")
    static = reserved_fdt()
    reserved = {"device tree": static, "Android": live["reserved"],
                "other drivers": [(0xac000000, 0xac100000), (0xb0000000, 0xb8000000)]}
    candidates, excluded = [], {}
    for start in SITES:
        end = start + LENGTH
        check_memory(facts, [(start, LENGTH)])
        require(end <= 1 << 32 and any(a <= start < end <= b for a,b in live["system_ram"]),
                "not low system memory")
        conflicts = [name for name, spans in reserved.items()
                     if any(start < b and end > a for a, b in spans)]
        if conflicts:
            excluded[hex(start)] = conflicts
        else:
            candidates.append(hex(start))
    return dict(candidates=candidates, excluded=excluded, static_ranges=len(static),
                android_ranges=len(live["reserved"]), allocation_verified=False, flash_ready=False)


def survey_spans():
    """Return half-open MiB spans only. EFI decides which pages are actually free."""
    audit()
    android = json.loads(RAM.read_text())
    facts = json.loads((ROOT/"inputs/device-OPD2511-16-512.json").read_text())
    avoid = [*reserved_fdt(), *map(tuple, android["reserved"]), (0xac000000, 0xac100000),
             (0xc5000000, 0xc5020000)]
    spans = []
    for first, last in sorted(android["system_ram"]):
        cursor = max(first, 0x80000000)
        last = min(last, 0xfc800000)
        for a, b in sorted(avoid) + [(last, last)]:
            if cursor >= last:
                break
            if b <= cursor:
                continue
            lo, hi = (cursor + 0xfffff) >> 20, min(a, last) >> 20
            if hi - lo >= 4:
                require(hi - lo < 1000 and (not spans or spans[-1][1] <= lo),
                        "unexpected low memory span")
                check_memory(facts, [(lo << 20, (hi-lo) << 20)])
                spans.append((lo, hi))
            cursor = max(cursor, b)
    require(spans and sum(b-a for a, b in spans) <= 1024, "unexpected survey size")
    return spans


def survey_define():
    return "#define OPD_RADIO_SURVEY " + ",".join("{%d,%d}" % pair for pair in survey_spans())


def build_reader(out):
    # The known working application only reads the memory map and outputs bars.
    sites = [int(s, 16) for s in audit()["candidates"]]
    require(sites == [0x84800000, 0xa9000000, 0xad800000, 0xc5000000], "wrong sites")
    old = struct.pack("<8Q", 0x8c0000000, 0x8d0000000, 0xc6900000, 0xc6c00000,
                      0xc7800000, 0xd7800000, 0xaf0000000, 0xaf4000000)
    new = struct.pack("<8Q", *(n for x in sites for n in (x, x+LENGTH)))
    macro = ",".join("{%#xULL,%#xULL}" % (x, x+LENGTH) for x in sites)
    require(not os.path.lexists(out), "use a fresh directory")
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        test = Path(tmp) / "check"
        compile_app(test, Path(__file__).with_name("ram_probe.c"),
                    ["-DOPD_WINDOW_BARS=1", "-mgeneral-regs-only", "-DOPD_SITES=" + macro])
        image = (test / "probe.img").read_bytes()
        require(image.count(new) == 1 and hashlib.sha256(image.replace(new, old)).hexdigest()
                == "0748be653fb5d456f71da19135287772c5118a9944315beec7e20f237dfdb26b",
                "unexpected change to working EFI reader")
        test.rename(out)


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reader", type=Path)
    args = parser.parse_args()
    if args.reader:
        build_reader(args.reader.resolve())
    print(json.dumps(audit(), indent=2))
