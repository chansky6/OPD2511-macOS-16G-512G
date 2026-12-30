"""Build the narrowly scoped OPD2511 BSD checkpoint as an in-memory EFI application."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import tomllib
import zlib

import build
import rebuild
from prepare import HIGH, ROOT, require
from simulate import virtual_adt, verify_trace

BASE = HIGH[0] + 0x4000
WINDOW = 6 << 30
VA = 0xfffffff007004000
SYSTEM_PREFIX = "interrupt-masked-debug-mode=0 sched_preemption_disable_debug_mode=0 "
EDK = ROOT.parent / "pad5mac/work/refs/edk2"
UDIR = build.OUT / "checkouts/UniXNU"
DRIVER = UDIR / "drivers/DarwinBoot/DarwinBootPkg/Driver"
HERE = Path(__file__).resolve().parent


def map_kernel(raw, *, wake=False, system=False):
    """Reproduce DarwinBoot's root fileset mappings. Do not copy bytes between segments."""
    length_expected = 0x88f4000 if wake else 0x88f0000
    entry_expected = 0x8d4b87490 if wake else 0x8d4b88490
    require((b"opd-root-ro" in raw) == system, "wrong kernel mode")
    if system:
        require(wake and 0x8800000 <= len(raw) <= 0x8a00000 and not len(raw) % 16384,
                "system kernel sizing")
        length_expected = len(raw)
    require(len(raw) == length_expected and (b"opd-active" in raw) == wake,
            "unexpected diagnostic kernel length or mode")
    magic, cpu, sub, kind, count, size = struct.unpack_from("<6I", raw)
    require((magic, cpu, sub & 0xffffff, kind) == (0xfeedfacf, 0x100000c, 2, 12)
            and 32 + size <= len(raw), "not the tested arm64e fileset")
    image = bytearray(len(raw))
    pos, entry, regions = 32, None, []
    for _ in range(count):
        cmd, n = struct.unpack_from("<II", raw, pos)
        require(8 <= n <= size + 32 - pos and n % 8 == 0, "bad Mach-O command")
        if cmd == 5:
            require(entry is None and n == 288 and struct.unpack_from("<II", raw, pos+8) == (6, 68),
                    "invalid LC_UNIXTHREAD")
            entry = struct.unpack_from("<Q", raw, pos+272)[0] - VA
        if cmd == 25:
            require(n >= 72, "short segment")
            addr, mem, off, length, _, prot = struct.unpack_from("<4QII", raw, pos+24)
            begin = addr - VA
            require(0 <= begin and 0 < length <= mem and begin+mem <= len(image)
                    and off+length <= len(raw) and all(begin >= b or begin+mem <= a
                                                       for a, b, _, _ in regions), "segment outside kernel")
            regions.append((begin, begin+mem, length, prot))
            image[begin:begin+length] = raw[off:off+length]
        pos += n
    require(pos == 32 + size and entry is not None and entry % 4 == 0 and
            any(a <= entry < a+length and prot & 4 for a, _, length, prot in regions),
            "no executable entry")
    valid_entry = (0x8d4b00000 <= BASE + entry < 0x8d4c00000 if system
                   else BASE + entry == entry_expected)
    require(valid_entry and max(stop for _,stop,_,_ in regions) == length_expected
            and BASE + WINDOW < sum(HIGH), "layout differs from DarwinBoot")
    return image, BASE + entry


def inputs(work):
    folder = build.OUT / "verified"
    profile = build.verify_bundle(folder, build.check_profile())
    require(not profile["flash_ready"] and profile["write_target"] is None, "unsafe storage")
    qemu = build.OUT / "qemu"
    result = json.loads((qemu / "result.json").read_text())
    verify_trace(json.loads((qemu / "symbols.json").read_text()),
                 (qemu / "trace.log").read_text(), result["shutdown"])
    disk = build.OUT / "ram"
    info = json.loads((disk / "handoff.json").read_text())
    kernel = folder / "kernel.macho"
    require(rebuild.digest(kernel) == info["kernel_sha256"] == result["kernel_sha256"] and
            rebuild.digest(disk / "ramdisk.packed") == info["packed_sha256"], "mismatched BSD kernel")
    for repo, name in [(UDIR, "UniXNU"), (UDIR / "drivers/DarwinBoot", "DarwinBoot"), (EDK, "edk2")]:
        require(rebuild.git(repo, "rev-parse", "HEAD") == rebuild.REVISIONS[name], "wrong " + name)
    require(not rebuild.git(UDIR / "drivers/DarwinBoot", "diff", "--name-only", "HEAD") and
            not rebuild.git(EDK, "diff", "--name-only", "HEAD") and
            not rebuild.git(UDIR, "diff", "--name-only", "HEAD", "--", "scripts/unixnu"),
            "unverified loader sources")
    sys.path.insert(0, str(UDIR / "scripts"))
    from unixnu import ramdisk
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        fat = Path(tmp) / "disk.fat"
        ramdisk.decode(disk / "ramdisk.packed", fat, EDK)
        subprocess.run(["mcopy", "-s", "-i", fat, "::/EFI", tmp], check=True)
        menu = Path(tmp) / "EFI/UniXNU"
        adt = menu / "Payloads/kernel.macho.adt"
        require(rebuild.digest(adt) == info["adt_sha256"] and
                rebuild.digest(menu / "Payloads/kernel.macho") == info["kernel_sha256"], "bad FAT")
        (work / "board.adt").write_bytes(adt.read_bytes())
        (work / "virt.adt").write_bytes(virtual_adt(adt.read_bytes()))
        cfg = tomllib.loads((menu / "unixnu.toml").read_text())
        cmdline = next(e["args"] for e in cfg["entry"] if e["id"] == "xnu")
        require(cmdline.startswith("-v ") and "window-auto=0" in cmdline.split()
                and "svooc=0" in cmdline.split() and len(cmdline) < 900, "diagnostic arguments")
        (work / "args.txt").write_text(cmdline)
        image, entry = map_kernel(kernel.read_bytes())
        plain = Path(tmp) / "view"
        plain.write_bytes(image)
        packed = work / "kernel.packed"
        ramdisk.encode(plain, packed, EDK)
        ramdisk.decode(packed, Path(tmp) / "decoded", EDK)
        require((Path(tmp) / "decoded").read_bytes() == image, "EFI compression round trip")
        meta = dict(entry=entry, image_crc=zlib.crc32(image), image_bytes=len(image),
                    image_sha256=hashlib.sha256(image).hexdigest(), kernel_sha256=info["kernel_sha256"],
                    packed_sha256=rebuild.digest(packed), args_sha256=rebuild.digest(work / "args.txt"),
                    adt_sha256=info["adt_sha256"])
        (work / "inputs.json").write_text(json.dumps(meta, indent=2))


def assemble(out, virtual):
    work = build.OUT / "efi-inputs"
    meta = json.loads((work / "inputs.json").read_text())
    info = json.loads((build.OUT / "ram/handoff.json").read_text())
    raw = (build.OUT / "verified/kernel.macho").read_bytes()
    image, entry = map_kernel(raw)
    require(hashlib.sha256(raw).hexdigest() == info["kernel_sha256"] ==
            json.loads((build.OUT / "qemu/result.json").read_text())["kernel_sha256"] ==
            meta["kernel_sha256"] and zlib.crc32(image) == meta["image_crc"] and
            hashlib.sha256(image).hexdigest() == meta["image_sha256"], "unmatched kernel")
    packed = work / "kernel.packed"
    board = work / "board.adt"
    dt = work / "virt.adt" if virtual else board
    cmd = work / "args.txt"
    require(rebuild.digest(board) == info["adt_sha256"] and
            (not virtual or dt.read_bytes() == virtual_adt(board.read_bytes())) and
            rebuild.digest(packed) == meta["packed_sha256"] and
            rebuild.digest(cmd) == meta["args_sha256"], "unverified input")
    line = cmd.read_text()
    require("opd-gpt-read" not in line, "wrong diagnostic mode")
    return link_app(out, virtual, packed, dt, image, entry, line, meta["kernel_sha256"])


def link_app(out, virtual, packed, dt, image, entry, line, kernel_sha, *,
             gpt_reader=False, system=None):
    import board_io
    mode = system.get("board_mode") if system else None
    extra = {w for w in line.split() if w.partition("=")[0] in {"oplock", "adsp", "audio", "wifi"}}
    expected = {"oplock=1"} if mode else set()
    if mode in board_io.RADIO_MODES:
        expected.add("wifi=3")
    elif mode == "io-audio":
        expected.update(("adsp=2", "audio=3"))
    require((mode is None or mode in board_io.BOARD_MODES) and extra == expected,
            "driver options do not match reserved RAM")
    compressor = [w for w in line.split() if w.partition("=")[0] == "vm_compressor"]
    require(compressor == (["vm_compressor=2"] if mode == "io-data" else []),
            "unexpected VM swap configuration")
    survey = [w for w in line.split() if w.partition("=")[0] in {"bgo", "wm"}]
    require(survey == (list(board_io.INTERACTIVE_ARGS) if mode in board_io.INTERACTIVE_MODES else []),
            "unexpected interactive panel or map placeholder")
    if survey:
        require([w for w in line.split() if w.startswith("ca-free-wakeup=")] ==
                ["ca-free-wakeup=0" if mode == "io-wake" else "ca-free-wakeup=1"],
                "unexpected WindowServer timing")
    if mode:
        require(kernel_sha == board_io.kernel_sha(mode), "wrong driver kernel")
        panel = {w for w in line.split() if w.partition("=")[0] in {"backlight", "backlight-control"}}
        require(panel == (set(board_io.CONTROLS[2:]) if mode in board_io.PANEL_MODES and not survey else set()),
                "unexpected backlight profile")
    require(("opd-gpt-read=1" in line.split()) == gpt_reader, "wrong EFI memory contract")
    wake = "opd-active=1" in line.split()
    require(("opd-root-ro=1" in line.split()) == bool(system), "wrong root handoff")
    require(not wake or (gpt_reader and (system or
            (len(image) == 0x88f4000 and entry == 0x8d4b87490))),
            "wrong wake layout")
    # Use the board profile's scheduler debug settings during full system
    # bring-up too. The 180 s boot timer is independent of both debug traps.
    if virtual or system:
        line = SYSTEM_PREFIX + line
    require(len(line.encode()) < 1024, "EFI command line too long")
    base = ROOT / "out/opd2511-storage-read" if gpt_reader else build.OUT
    require(base in out.resolve().parents and not out.exists(), "need a fresh output folder")
    out.mkdir()
    boot = out / "esp/EFI/BOOT/BOOTAA64.EFI"
    boot.parent.mkdir(parents=True)
    defs = {"IMAGE_BYTES": len(image), "IMAGE_CRC": zlib.crc32(image), "ENTRY_PA": entry,
            "PACKED_BYTES": packed.stat().st_size, "PACKED_CRC": zlib.crc32(packed.read_bytes()),
            "ADT_BYTES": dt.stat().st_size, "ADT_CRC": zlib.crc32(dt.read_bytes()),
            "VIRTUAL": int(virtual)}
    if system:
        require(system["head_bytes"] == len(image) + (96<<20) and system["head_bytes"] < WINDOW
                and system["template_kernel"] == kernel_sha and not system["flash_ready"]
                and "data-persist=0" in line.split() and wake and gpt_reader, "unsafe runtime")
        defs["MACHO_BYTES"] = system["tree_address"] - BASE - 16384
    (out / "payload.h").write_text("".join(f"#define {k} {v:#x}ULL\n" for k, v in defs.items())
                                   + "#define XNU_ARGS " + json.dumps(line) + "\n")
    if survey:
        import dma_map
        require(line.endswith(" " + " ".join(survey)) and board_io.dma(mode) is None,
                "survey must be the last argument and run without wireless DMA")
        with (out / "payload.h").open("a") as f:
            f.write(dma_map.survey_define() + "\n")
    (out / "blobs.S").write_text(
        f'.section .rdata,"dr"\n.balign 16\n.global packed\npacked:\n.incbin "{packed}"\n'
        f'.balign 16\n.global adt\nadt:\n.incbin "{dt}"\n')
    incl = EDK / "MdePkg/Include"
    clang = ["/opt/homebrew/opt/llvm/bin/clang", "-target", "aarch64-windows-msvc"]
    opts = ["-O2", "-march=armv8-a+crc", "-mgeneral-regs-only", "-fshort-wchar",
            "-fno-stack-protector", "-ffreestanding", "-nostdinc", "-DMDEPKG_NDEBUG",
            "-I", incl, "-I", incl / "AArch64", "-I", DRIVER, "-I", out]
    opts.extend([f"-DOPD_BUILD_BASE={BASE:#x}ULL", f"-DOPD_BUILD_WINDOW={WINDOW:#x}ULL"])
    if gpt_reader:
        opts.append("-DOPD_GPT_READ=1")
    if wake:
        opts.append("-DOPD_ACTIVE=1")
    if system:
        opts.append(f"-DOPD_SYSTEM_HEAD={system['head_bytes']:#x}ULL")
    decompress = EDK / "MdePkg/Library/BaseUefiDecompressLib/BaseUefiDecompressLib.c"
    decoders = [(decompress, "decode.obj")]
    if board_io.compression(mode) == "lzma":
        lz = EDK/"MdeModulePkg/Library/LzmaCustomDecompressLib"
        opts.extend(["-I", lz, "-I", EDK/"MdeModulePkg/Include", "-include", "Uefi.h",
                     "-DOPD_LZMA=1"])
        decoders = [(lz/"LzmaDecompress.c", "lzma.obj"), (lz/"Sdk/C/LzmaDec.c", "decode.obj")]
    if mode == "io-audio":
        opts.append("-DOPD_AUDIO_DMA=1")
    elif mode in board_io.SPLIT_RADIO:
        import radio_memory
        radio_memory.check_local()
        (out/"OpdWifiRanges.h").write_text(radio_memory.header())
        opts.append("-DOPD_SPLIT_WIFI=1")
        if mode in ("io-fit", *board_io.MANUAL_RADIO):
            opts.append("-DOPD_WIFI_REPORT=1")
    elif mode in board_io.RADIO_MODES:
        opts.append("-DOPD_WIFI_DMA=1")
    for src, name in [(HERE/"native.c", "app.obj"), *decoders]:
        subprocess.run([*clang, *opts, "-Wall", "-Werror", "-c", src, "-o", out / name], check=True)
    subprocess.run([*clang, "-c", out / "blobs.S", "-o", out / "blobs.obj"], check=True)
    obj = (build.OUT / "checkouts/uefi/Build/opd2511Pkg/DEBUG_CLANGPDB/AARCH64/"
           "DarwinBootPkg/Driver/DarwinBoot/OUTPUT/Entry.obj")
    subprocess.run(["/opt/homebrew/opt/lld/bin/lld-link", "/machine:arm64", "/nodefaultlib",
                    "/subsystem:efi_application", "/entry:XnuMain", "/timestamp:0", "/opt:ref",
                    "/out:" + str(boot), out/"app.obj", *(out/name for _, name in decoders),
                    obj, out/"blobs.obj"], check=True)
    app = boot.read_bytes()
    pe = struct.unpack_from("<I", app, 60)[0]
    require(app[:2] == b"MZ" and app[pe:pe+6] == b"PE\0\0\x64\xaa" and
            struct.unpack_from("<H", app, pe+24+68)[0] == 10 and
            app.count(dt.read_bytes()) == 1 and app.count(packed.read_bytes()) == 1,
            "bad PE payload")
    report = dict(kernel=kernel_sha, efi=rebuild.digest(boot), emulation=virtual,
                  bytes=len(app), address=hex(BASE), entry=hex(entry), flash_ready=False)
    if gpt_reader:
        report.update(storage="read-only GPT", dma="0xc5000000", write_target=None)
    if system:
        report.update(storage="read-only SHNGROOT", temporary_data=True, head=system["head_bytes"])
    if mode:
        report.update(board_dma=board_io.dma(mode),
                      compression=board_io.compression(mode))
    if not virtual:
        header = bytearray(4096)
        struct.pack_into("<8sIIII", header, 0, b"ANDROID!", len(app), 0, 0, 1584)
        struct.pack_into("<I", header, 40, 4)
        data = header + app + bytes(-len(app) % 4096)
        require(len(data) < 64 << 20, "temporary image too large")
        (out / "temporary.img").write_bytes(data)
        report["temporary"] = hashlib.sha256(data).hexdigest()
    (out / "report.json").write_text(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--virtual", action="store_true")
    args = parser.parse_args()
    work = build.OUT / "efi-inputs"
    if not work.exists():
        work.mkdir()
        inputs(work)
    print(json.dumps(assemble(args.out.resolve(), args.virtual), indent=2))
