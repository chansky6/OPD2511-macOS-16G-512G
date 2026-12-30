"""Offline OPD2511 16/512 board preparation. No device or partition writes."""
import hashlib
import json
import os
import shutil
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD = "OPD2511_16.0.10.500(CN01)"
# Read-only Fastboot observation on this board: blue / GGGY / GYRG.
# Treat only those first three 3 GiB spans as candidates. A later boot needs a live map.
OBSERVED = (0x8C0000000, 9 << 30)
HEAP = (OBSERVED[0], 256 << 20)
HIGH = (0x8D0000000, 8 << 30)
FD = (0xAD0100000, 3 << 20)
STACK = (0xAD060D000, 256 << 10)
LOAD = (0xAE0000000, 256 << 20)
PAYLOAD = (0xAF0000000, 64 << 20)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_memory(facts, windows):
    """Verify continuous coverage in both Android's usable RAM and the device tree."""
    for name in ("system_ram", "memory_reg"):
        spans = sorted((int(a, 0), int(b, 0) + 1) for a, b in facts[name])
        for base, length in windows:
            cursor = base
            for first, stop in spans:
                if first > cursor:
                    break
                cursor = max(cursor, stop)
            require(cursor >= base + length, f"{name} does not cover {base:#x} + {length:#x}")


def memory_window(facts):
    check_memory(facts, (OBSERVED,))
    return HIGH


# Stock OPD2511_16.0.10.500(CN01). Independently read twice from /vendor/firmware.
GPU = {
    "gen80200_zap.mbn": "06ddc8c99e533ee1bfb018369157c0368088caa6d90b9a4ec75df1d59e6b8067",
    "gen80200_aqe.fw": "ed7916ca84e663d63fa94b0d40cc8c222e362e6cff860c539a8cca30d3721b68",
    "gen80200_gmu.bin": "7e2f9381dbae6ba3eda632e51e07377a90a9549e2e164a033255ab4ecd431ba8",
    "gen80200_sqe.fw": "1f1c7bae8050a9910902ec42b3d741ff3a68bc21114dea966a502ade2a9b606d",
}


def check_firmware(inputs):
    files = {inputs / "gpu-fw" / name: digest for name, digest in GPU.items()}
    files[inputs / "touch-fw/FW_NT36536_HUAXING.img"] = (
        "768ffdf8731a3185b4bcca786422f748c235c97d762ca3f92be1d12e3876b20c"
    )
    for path, expected in files.items():
        require(path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == expected,
                f"{path.name} missing or wrong SHA-256 for {BUILD}")


def apply_patch(tree, patch):
    # Work even in an ignored output folder below the parent repository.
    subprocess.run(["git", "apply", "--whitespace=nowarn", ROOT / "patches" / patch],
                   check=True, cwd=tree,
                   env=dict(os.environ, GIT_CEILING_DIRECTORIES=str(tree.resolve().parent)))


def stage_board(inputs, out):
    facts = json.loads((inputs / "device-OPD2511-16-512.json").read_text())
    identity = facts["device"]
    require((identity["ro.product.model"], identity["ro.product.device"],
             identity["ro.soc.model"], identity["ro.build.display.id"]) ==
            ("OPD2511", "OP6546L1", "SM8850P", BUILD), "wrong board or ColorOS build")
    base, length = memory_window(facts)
    check_firmware(inputs)
    board = out / "iceland"
    archive = inputs / "references/iceland-4600ec2"
    fingerprint = hashlib.sha256()
    for path in sorted(archive.rglob("*")):
        if path.is_file():
            fingerprint.update(path.relative_to(archive).as_posix().encode() + b"\0"
                               + hashlib.sha256(path.read_bytes()).digest())
    require(fingerprint.hexdigest() ==
            "4560b4890c52ca1d86bc437926bd83a9cad1df1ca527fc6c934aca7f9a74f05a",
            "iceland archive differs from 4600ec2")
    shutil.copytree(archive, board,
                    ignore=shutil.ignore_patterns(".git", "out", "__pycache__"))
    for patch in ("phase6/unixnu-iceland-full.patch", "opd2511-16g/board.patch"):
        apply_patch(board, patch)
    for name in ("opd2511-no-ufs.patch", "opd2511-before-vfs.patch"):
        shutil.copyfile(ROOT / "patches/opd2511-16g" / name, board / "patches/xnu-12377" / name)
    cfg = tomllib.loads((board / "board.toml").read_text())
    require(int(cfg["payload"]["adt"]["owned_memory_floor"], 0) == base, "wrong memory floor")
    require("window-auto=0" in cfg["payload"]["kernel_args"]
            and "0x8c0000000:0x10000000" in cfg["payload"]["adt"]["owned_memory_outside_reserved"],
            "unbounded kernel window or unreserved heap")
    require("userdata" not in cfg and not cfg["payload"]["adt"]["persistent_data"],
            "storage target enabled on the offline board")
    dtb = out / "opd2511.dtb"
    subprocess.run(["dtc", "-q", "-I", "dts", "-O", "dtb", "-i",
                    ROOT / "UniXNU-sm8850-common/dts", "-o", dtb,
                    board / "dts/iceland.dts"], check=True)

    def reg(node):
        cells = subprocess.check_output(["fdtget", "-tx", dtb, node, "reg"], text=True)
        return [int(x, 16) for x in cells.split()]

    require(reg(f"/memory@{base:x}") == [base >> 32, base & 0xffffffff,
                                         length >> 32, length & 0xffffffff], "DT memory")
    for node, source in (("ufshc@1d84000", "ufshc@1d84000"),
                         ("phy@1d80000", "ufsphy_mem@1d80000"),
                         ("gpu@3d00000", "qcom,kgsl-3d0@3d00000"),
                         ("gmu@3d37000", "qcom,gmu@3d37000")):
        require(reg("/soc@0/" + node) == [int(x, 0) for x in facts["soc/" + source]],
                "DT mismatch for " + node)
        if source.startswith("ufs"):
            state = subprocess.check_output(["fdtget", "-ts", dtb, "/soc@0/" + node,
                                             "status"], text=True)
            require(state.strip() == "disabled", "UFS still enabled in board DTB")
    return cfg
