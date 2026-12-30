"""Read GPT backup files and report conflicts only. Never creates replacement tables."""
import struct
import zlib


def check_region(region, partitions):
    """Reject overlap, even by a single block. Ranges are inclusive."""
    start, end = region
    if not 6 <= start <= end <= 124444666:
        raise ValueError("region outside usable 512 GB disk")
    for name, (first, last) in partitions.items():
        if max(start, first) <= min(end, last):
            raise ValueError(f"region overlaps {name}")


def preview(facts, partitions):
    """Use the project's 96 GiB size only for an offline feasibility calculation."""
    if (facts["ufs_blocks"], facts["ufs_block_bytes"]) != (124444672, 4096):
        raise ValueError("unsupported UFS geometry")
    if facts["device"]["ro.boot.slot_suffix"] != "_a":
        raise ValueError("expected ColorOS on A")
    if facts["unixnu_exists"] or "unixnu" in partitions:
        raise ValueError("unexpected existing unixnu partition")
    if (partitions.get("userdata") != tuple(facts["userdata"])
            or partitions["userdata"] != (4444908, 124444666)
            or partitions.get("rawdump") != (49736, 115271)):
        raise ValueError("not the original 512 GB userdata layout")
    align = (1 << 20) // facts["ufs_block_bytes"]
    limit = (partitions["userdata"][1] + 1) // align * align
    start = limit - (96 << 30) // facts["ufs_block_bytes"]
    region = [start, limit - 1]
    occupied = [name for name, (a, b) in partitions.items()
                if max(start, a) < min(limit, b + 1)]
    if occupied != ["userdata"]:
        raise ValueError("unexpected overlap")
    return {"simulated_tail": region, "overlaps": occupied, "write_target": None,
            "android_slot": "_a", "flash_ready": False}


def _table(header, table, here, peer, base, rows):
    sig, ver, length, crc, reserved, cur, alt, first, last, guid, index, count, width, checksum = (
        struct.unpack_from("<8sIIIIQQQQ16sQIII", header))
    if ((sig, ver, length, reserved) != (b"EFI PART", 65536, 92, 0)
            or (cur, alt, first, last) != (here, peer, 6, max(here, peer) - 5)
            or (index, count, width) != (base, rows, 128)):
        raise ValueError("unexpected GPT geometry")
    entries = table[:count * width]
    if (zlib.crc32(header[:16] + bytes(4) + header[20:length]) != crc
            or zlib.crc32(entries) != checksum):
        raise ValueError("GPT CRC mismatch")
    return guid, entries


def _pair(primary, backup, tail, rows):
    if (len(primary), len(backup)) != (24576, 20480) or primary[510:512] != b"\x55\xaa":
        raise ValueError("invalid GPT backup")
    disk, entries = _table(primary[4096:8192], primary[8192:], 1, tail, 2, rows)
    if (disk, entries) != _table(backup[-4096:], backup[:-4096], tail, 1, tail - 4, rows):
        raise ValueError("GPT mirrors disagree")
    return entries


def inspect_boot_gpt(primary, backup):
    """Bind both boot slots to the original backup. Neither slot is a flash target."""
    entries = _pair(primary, backup, 504831, 128)
    protected = {}
    for index, name, first, last, flags in ((11, "boot_a", 120102, 144677, 0x77),
                                            (55, "boot_b", 379830, 404405, 0xf3)):
        row = entries[index * 128:(index + 1) * 128]
        if (row[56:].decode("utf-16le").rstrip("\0") != name
                or struct.unpack_from("<QQ", row, 32) != (first, last)
                or row[54] != flags):
            raise ValueError(f"unexpected {name} slot state")
        protected[name] = [first, last]
    return protected


def inspect_gpt(facts, primary, backup):
    entries = _pair(primary, backup, 124444671, 32)
    partitions = {}
    for i in range(32):
        row = entries[i * 128:(i + 1) * 128]
        if row == bytes(128):
            continue
        name = row[56:].decode("utf-16le").rstrip("\0")
        if not name or name in partitions or row[:16] == bytes(16):
            raise ValueError("invalid GPT entry")
        interval = struct.unpack_from("<QQ", row, 32)
        check_region(interval, partitions)
        if {10: "rawdump", 13: "super", 14: "userdata"}.get(i, name) != name or i >= 15:
            raise ValueError("non-stock partition order")
        partitions[name] = interval
    if len(partitions) != 15:
        raise ValueError("incomplete GPT")
    plan = preview(facts, partitions)
    plan["free_blocks"] = 124444666 - 6 + 1 - sum(
        last - first + 1 for first, last in partitions.values())
    if plan["free_blocks"] != 0 or tuple(facts["rawdump"]) != partitions["rawdump"]:
        raise ValueError("not the measured stock GPT layout")
    return plan
