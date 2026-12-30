"""OPD2511 low DMA regions, checked against the owner's passive EFI survey."""
import json
from pathlib import Path
import struct

import build
import dma_map
from prepare import check_memory, require

MIB = 1 << 20
# Each allocation is physically contiguous within exactly one of these regions.
# Leave at least a MiB at each edge, including the boundary with the UFS arena.
OBSERVED = ((2817, 74), (3153, 23), (3144, 8))
POOLS = ((0xb0300000, 70*MIB), (0xc5200000, 20*MIB), (0xc4900000, 6*MIB))


def validate(pools):
    require(len(pools) == len(OBSERVED) and sum(n for _,n in pools) == 96*MIB,
            "wrong Wi-Fi memory budget")
    for (pa, size), (lo, length) in zip(pools, OBSERVED):
        require(pa % MIB == size % MIB == 0 and
                lo*MIB < pa < pa+size < (lo+length)*MIB <= 1 << 32 and
                (pa + size <= 0xc5000000 or pa >= 0xc5020000),
                "radio region exceeds EFI observation")


def header():
    validate(POOLS)
    return "#define OPD_RADIO_RANGES " + ",".join(
        "{%#xULL,%#xU}" % pair for pair in POOLS) + "\n"


def check_mapped(image, arena):
    """Check the pinned arm64e layout after segment mapping, before any driver runs."""
    table = b"".join(struct.pack("<QII", base, size, 0) for base, size in POOLS)
    require(image.count(table) == 1, "missing or ambiguous radio address table")
    # Three Region pairs and a lock pointer, followed by an initially empty
    # 16-bit owner array and three 32-bit hints. Only the MSI page is counted.
    pages = sum(size for _, size in POOLS) // 4096
    empty = bytes((3*2+1)*8 + pages*2 + 3*4)
    expected = empty + struct.pack("<IIIQ", 1, 1, 0, POOLS[0][0])
    require(0 <= arena <= len(image)-len(expected) and image[arena:arena+len(expected)] == expected,
            "wrong radio pool state or MSI target in mapped kernel")


def check_local():
    validate(POOLS)
    spans = dma_map.survey_spans()
    facts = json.loads((build.INPUTS/"device-OPD2511-16-512.json").read_text())
    check_memory(facts, POOLS)
    for pa, size in POOLS:
        require(any(a*MIB <= pa < pa+size <= b*MIB for a,b in spans),
                "Wi-Fi overlaps Android, UFS or a reserved region")
    # Keep owner observations local. Do not assume the next EFI map is identical.
    evidence = dma_map.RAM.parent.parent/"physical/tool35/trial-20261230-184225/physical-result.json"
    result = json.loads(evidence.read_text())
    require(result["performance"] == "io-wake" and result["screen_witness"] and not result["flash"]
            and result["ram_survey_observed"] == [list(w) for w in OBSERVED]+[[0,0]],
            "missing board-specific RAM observation")


def board_toml(path):
    src = path.read_text()
    require(src.count('"0xb0000000:0x08000000"') == 1, "unexpected upstream DMA reservations")
    ranges = ", ".join(f'"{a:#x}:{b:#010x}"' for a,b in POOLS)
    path.write_text(src.replace('"0xb0000000:0x08000000"', ranges)
                    .replace("128 MiB Peach DMA arena", "96 MiB in three separate regions"))


def stage(work):
    """Prepare a separate board with matching firmware, pmap and driver ranges."""
    check_local()
    iceland = work/"iceland"
    board_toml(iceland/"board.toml")
    root = iceland/"package/wifi"
    arena = root/"IcelandWifiDma.inc"
    pmap = iceland/"patches/xnu-12377/iceland-wifi-dma-normal-nc.patch"
    require(build.digest(arena) == "8e1b723b9b68ac3d8c97e57439632b3b61408b8f1d45ae438c74c7705eee25bd" and
            build.digest(pmap) == "183dc9ecc1b843cef976b071e8ed08405b823b43ca8098a6c6296601e3b2ab31",
            "unrecognized DMA driver or XNU memory attributes")
    old = arena.read_text()
    code = old[:old.index("constexpr uint64_t kWifiDmaPa")]
    code += '#include "OpdWifiArena.inc"\n\n' + old[old.index("uint32_t smmuReadCb("):]
    arena.write_text(code.replace("128 MiB", "96 MiB"))
    for name in ("OpdWifiArena.inc", "OpdDma.h"):
        (root/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    (root/"OpdWifiRanges.h").write_text(header())
    text = pmap.read_text()
    for var in ("start","pa"):
        match = f"({var} >= 0xb0000000ULL && {var} < 0xb8000000ULL)"
        require(text.count(match) == 1, "unexpected pmap check")
        text = text.replace(match, " || ".join(
            f"({var} >= {pa:#x}ULL && {var} < {pa+length:#x}ULL)" for pa,length in POOLS))
    pmap.write_text(text)
