"""Prepare a local OPD2511 firmware build. The input FDT is only read from stdin."""
import json
import lzma
import re
import struct
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from prepare import (FD, HEAP, HIGH, LOAD, OBSERVED, PAYLOAD, STACK, apply_patch,
                     check_memory, memory_window, require)

REGIONS = {"DXE_Heap": HEAP, "High_RAM": HIGH, "UEFI_FD": FD,
           "UEFI_Stack": STACK, "Kernel": LOAD, "Payload": PAYLOAD}


def check_uefi_memory(source, facts):
    """Check the actual EDK II allocation descriptors, including RAM beyond XNU's window."""
    blocks = {}
    for line in source.splitlines():
        if "AddMem," not in line or not line.lstrip().startswith('{"'):
            continue
        fields = [item.strip() for item in line.split(",")]
        name = fields[0][2:-1]
        base, length = (int(value.removesuffix("ULL"), 16) for value in fields[1:3])
        require(name not in blocks and length > 0, "invalid region " + name)
        for other, (addr, size) in blocks.items():
            require(base + length <= addr or addr + size <= base, f"{name} overlaps {other}")
        blocks[name] = (base, length)
        if fields[6] in ("Conv", "BsData", "RtData") or name in ("Kernel", "Payload"):
            require(OBSERVED[0] <= base and base + length <= sum(OBSERVED),
                    name + " outside Fastboot free ranges")
            check_memory(facts, [(base, length)])
    for name, bounds in REGIONS.items():
        require(blocks.get(name) == bounds, "UEFI memory layout " + name)


def sanitize_fdt(raw):
    """Do not persist the original Android boot arguments, device IDs or seeds."""
    text = subprocess.check_output(["dtc", "-q", "-I", "dtb", "-O", "dts"], input=raw)
    require(b'model = "Qualcomm Technologies, Inc. Canoe MTP,iceland";' in text,
            "unexpected device tree model")
    discard = re.compile(
        rb"^\s*(?:bootargs|kaslr-seed|rng-seed|linux,initrd-(?:start|end)|"
        rb"serial-number|(?:local-)?mac-address|bluetooth-address|secretkeeper_public_key)\s*=")
    filtered = b"\n".join(line for line in text.splitlines() if not discard.match(line))
    return subprocess.check_output(["dtc", "-q", "-I", "dts", "-O", "dtb"], input=filtered)


def offline_fdt(inputs):
    """Only the disposable firmware copy has its UFS controller and PHY disabled."""
    with tempfile.TemporaryDirectory() as tmp:
        dtb = Path(tmp) / "board.dtb"
        dtb.write_bytes(sanitize_fdt((inputs / "opd2511-local.dtb").read_bytes()))
        for node in ("/soc/ufshc@1d84000", "/soc/ufsphy_mem@1d80000"):
            subprocess.run(["fdtput", "-ts", dtb, node, "status", "disabled"], check=True)
            state = subprocess.check_output(["fdtget", "-ts", dtb, node, "status"], text=True)
            require(state.strip() == "disabled", "UFS still enabled in firmware FDT")
        return dtb.read_bytes()


def stage_platform(inputs, uefi):
    """Patch a new disposable UEFI tree, never the reference checkout."""
    facts = json.loads((inputs / "device-OPD2511-16-512.json").read_text())
    memory_window(facts)
    dtb = inputs / "opd2511-local.dtb"

    def cells(node, name):
        txt = subprocess.check_output(["fdtget", "-tx", dtb, node, name], text=True)
        return [int(x, 16) for x in txt.split()]

    for key, prop in (("board_id", "qcom,board-id"), ("msm_id", "qcom,msm-id")):
        require(cells("/", prop) == [int(x, 0) for x in facts[key]], "mismatched " + key)
    raw = cells("/memory", "reg")
    require(len(raw) % 4 == 0, "malformed memory reg")
    banks = []
    for i in range(0, len(raw), 4):
        start, size = (raw[i] << 32) | raw[i+1], (raw[i+2] << 32) | raw[i+3]
        if size:
            banks.append([hex(start), hex(start + size - 1)])
    require(sorted(banks) == sorted(facts["memory_reg"]), "FDT memory differs")
    require(uefi.resolve() != (inputs / "references/uefi-opd2511").resolve(), "reference tree")
    platform = uefi / "Platforms/OPPO/opd2511Pkg"
    apply_patch(uefi, "opd2511-16g/uefi.patch")
    require(f"PcdCPUCoresStackBase|0x{STACK[0]:X}" in (platform / "opd2511.dsc").read_text(),
            "stack address not updated in build descriptor")
    check_uefi_memory((platform / "Library/MemoryMapLib/MemoryMapLib.c").read_text(), facts)
    for name in ("opd2511.dsc", "opd2511.fdf", "Include/APRIORI.inc", "Include/DXE.inc"):
        require("Opd2513UfsLogDxe" not in (platform / name).read_text(),
                "persistent UFS logger present")
    with (platform / "FdtBlob/opd2511-local.dtb").open("xb") as f:
        f.write(offline_fdt(inputs))


def verify_fd(image):
    require(len(image) == FD[1], "wrong FV size")
    files = _files(image)
    sec = files.get("9affb503-e643-4141-8b90-17e8588b1d35", b"")
    # Skip aligned padding sections to find the SEC driver TE image.
    pos = 0
    while pos + 4 <= len(sec) and sec[pos+3] != 0x12:
        size = int.from_bytes(sec[pos:pos+3], "little")
        require(size >= 4, "bad SEC section")
        pos += (size + 3) & ~3
    require(pos + 44 <= len(sec), "missing SEC header")
    magic, cpu, _, _, stripped, entry, _, address = struct.unpack_from("<2sHBBHIIQ", sec, pos+4)
    require(magic == b"VZ" and cpu == 0xaa64 and address == FD[0],
            "wrong SEC image address or architecture")
    require(image.index(sec) + pos + 4 == stripped - 40 and entry < len(image)
            and struct.unpack_from("<I", image)[0] == (0x14000000 | (entry >> 2)),
            "invalid SEC entry address")
    # The actual static descriptors in MemoryMapLib have a 32-byte ASCII name.
    for name, bounds in REGIONS.items():
        record = struct.pack("<32sQQ", name.encode("ascii"), *bounds)
        require(sec.count(record) == 1, "missing or wrong compiled address for " + name)
    return files


def _files(volume):
    """Parse standard 24-byte FFS headers in this board's small firmware volumes."""
    require(len(volume) >= 72 and volume[40:44] == b"_FVH", "missing FV")
    length, = struct.unpack_from("<Q", volume, 32)
    header, _, ext = struct.unpack_from("<HHH", volume, 48)
    require(length == len(volume) and 56 <= header <= length and header % 2 == 0,
            "invalid FV geometry")
    require(sum(struct.unpack_from(f"<{header // 2}H", volume)) % 65536 == 0,
            "bad FV checksum")
    if ext:
        require(ext + 20 <= length, "FV extension")
        header = ext + struct.unpack_from("<I", volume, ext + 16)[0]
    files = {}
    pos = (header + 7) & ~7
    while pos + 24 <= length:
        guid = volume[pos:pos+16]
        if guid == b"\xff" * 16:
            break
        size = int.from_bytes(volume[pos+20:pos+23], "little")
        require(24 <= size <= length - pos, "invalid FFS size")
        if volume[pos+18] != 0xf0:
            key = str(uuid.UUID(bytes_le=guid))
            require(key not in files, "duplicate FFS file")
            files[key] = volume[pos+24:pos+size]
        pos = (pos + size + 7) & ~7
    return files


def inspect_modules(image, dtb):
    outer = verify_fd(image)
    section = outer["9e21fd93-9c72-4c15-8c4b-e77f1db2d792"]
    require(section[3] == 2 and section[4:20] ==
            uuid.UUID("EE4E5898-3914-4259-9D6E-DC7BD79403CF").bytes_le,
            "expected LZMA FV section")
    offset = int.from_bytes(section[20:22], "little")
    decompressor = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE, memlimit=64 << 20)
    data = decompressor.decompress(section[offset:], max_length=16 << 20)
    require(data[:4] == b"\x04\0\0\x19" and data[7] == 0x17
            and int.from_bytes(data[4:7], "little") == len(data)-4, "unexpected FV section")
    files = _files(data[8:])
    required = {
        "UniXNU": "9b665204-a133-47a2-9396-9e2b370a4e25",
        "UniXNUDxe": "29b950cf-586d-49ea-9d71-f88645ccdaf6",
        "UniXNURamDiskDxe": "75ca63ad-fbae-4a06-92a0-f937c671251d",
        "DarwinBoot": "1b64af87-8415-4b57-9b16-680d70913b9f",
    }
    for name, key in required.items():
        require(key in files, "missing " + name)
    require(b"darwinboot-memory-floor\0" in files[required["DarwinBoot"]],
            "DarwinBoot lacks memory floor support")
    require("4f504432-2513-4885-a001-5546534c4f47" not in files, "UFS logger in FV")
    tree = files["25462cda-221f-47df-ac1d-259cfaa4e326"]
    require(dtb and tree[3] == 0x19 and tree[4:4+len(dtb)] == dtb
            and int.from_bytes(tree[:3], "little") == 4+len(dtb), "wrong device tree")
    return list(required)


if __name__ == "__main__":
    blob = sanitize_fdt(sys.stdin.buffer.read())
    with Path(sys.argv[1]).open("xb") as f:
        f.write(blob)
