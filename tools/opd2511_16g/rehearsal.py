"""Rehearse a data reset in memory only. No device handles or export of new GPTs."""
import hashlib
import json
import struct
import zlib
from uuid import UUID, uuid5

import build
import root_image
import storage
from prepare import ROOT, require

BLOCK = 4096
TAIL = 124444671
PRIMARY = "07601619d49b1ff0b9ee1f3a9523709918e2e19172743258e4c1e76eec852b37"
BACKUP = "5588f67ef268172b3086fa3aa9f581ce11d335ea5084dd600dd7681d6136070b"


def stock():
    build.check_profile()
    pre = json.loads((ROOT / "inputs/OPD2511-preflight.json").read_text())
    path = ROOT / pre["backup"]["directory"] / "gpt"
    return (path / "sda-primary.bin").read_bytes(), (path / "sda-backup.bin").read_bytes()


def _header(block, entries):
    result = bytearray(block)
    struct.pack_into("<I", result, 88, zlib.crc32(entries))
    struct.pack_into("<I", result, 16, 0)
    struct.pack_into("<I", result, 16, zlib.crc32(result[:92]))
    return bytes(result)


def _valid(blocks, header, entries):
    try:
        storage._table(blocks[header], blocks[entries], header, TAIL+1-header, entries, 32)
        return True
    except ValueError:
        return False


def _exercise(primary, backup, required):
    facts = json.loads((ROOT / "inputs/device-OPD2511-16-512.json").read_text())
    profile = storage.inspect_gpt(facts, primary, backup)
    require(hashlib.sha256(primary).hexdigest() == PRIMARY and
            hashlib.sha256(backup).hexdigest() == BACKUP, "wrong stock disk")
    first, last = profile["simulated_tail"]
    require(0 < required <= (last - first + 1)*BLOCK, "insufficient proposed capacity")
    original = {i: primary[i*BLOCK:(i+1)*BLOCK] for i in range(6)}
    original.update({TAIL-4+i: backup[i*BLOCK:(i+1)*BLOCK] for i in range(5)})
    rows = bytearray(original[2])
    # The actual userdata filesystem cannot be resized by this operation.
    # Preserve its type, partition ID, attributes, starting LBA and label.
    struct.pack_into("<Q", rows, 14*128+40, first-1)
    disk_id = UUID(bytes_le=primary[BLOCK+56:BLOCK+72])
    struct.pack_into("<16s16sQQQ72s", rows, 15*128,
                     UUID("0fc63daf-8483-4772-8e79-3d69d8477de4").bytes_le,
                     uuid5(disk_id, "unixnu").bytes_le, first, last, 0, "unixnu".encode("utf-16le"))
    require(rows[:14*128+40] == original[2][:14*128+40] and
            rows[14*128+48:15*128] == original[2][14*128+48:15*128] and
            rows[16*128:] == original[2][16*128:], "unexpected change")
    regions = {}
    for i in range(16):
        row = rows[i*128:(i+1)*128]
        name = row[56:].decode("utf-16le").rstrip("\0")
        interval = struct.unpack_from("<QQ", row, 32)
        storage.check_region(interval, regions)
        require(name and name not in regions, "duplicate partition")
        regions[name] = interval
    proposed = {k: list(regions[k]) for k in ("userdata", "unixnu")}
    state = original.copy()
    steps = [TAIL-4, TAIL, 2, 1]

    def count():
        return int(_valid(state, 1, 2)) + int(_valid(state, TAIL, TAIL-4))

    def pair():
        return storage._pair(b"".join(state[k] for k in range(6)),
                             b"".join(state[k] for k in range(TAIL-4, TAIL+1)), TAIL, 32)

    counts = [count()]
    for k in steps:
        state[k] = bytes(rows) if k in (2, TAIL-4) else _header(state[k], rows)
        counts.append(count())
        require(counts[-1] > 0, "lost both GPT copies")
    require(pair() == rows, "new mirror mismatch")
    candidate = state.copy()
    changed = sorted(k for k in state if state[k] != original[k])
    for k in steps:
        state[k] = original[k]
        require(count() > 0, "no valid GPT during rollback")
    require(pair() == original[2] and state == original, "rollback mismatch")
    report = dict(proposed=proposed, protected_entries=14, other_luns_changed=[],
                changed_blocks=changed, valid_mirrors_after_step=counts,
                required_bytes=required, gpt_round_trip=True, device_restore_tested=False,
                preserves_userdata=False, simulation_only=True, write_target=None, flash_ready=False)
    require(changed == [1, 2, TAIL-4, TAIL], "unexpected GPT delta")
    return report, original, candidate


def simulate(primary, backup, required):
    return _exercise(primary, backup, required)[0]


def verified_layouts():
    info, original, candidate = _exercise(*stock(), 86187708416)
    require(info["proposed"] == {"userdata": [4444908, 99278591],
                                 "unixnu": [99278592, 124444415]}, "wrong disk layout")
    return original, candidate


if __name__ == "__main__":
    data = json.loads((root_image.OUT / "evidence/root-runtime.json").read_text())
    required = data["root"]["image_bytes"] + root_image.runtime()["overlay_bytes"]
    require(data["required_bytes"] == required, "inconsistent storage requirement")
    print(json.dumps(simulate(*stock(), required), indent=2))
