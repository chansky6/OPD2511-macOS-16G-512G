"""Offline OPD2511 diagnostics. Never opens a device or generates a flash image."""
import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

import firmware
import prepare
import rebuild
import storage
from prepare import ROOT, require
from rebuild import KERNELCACHE, digest

OUT = ROOT / "out/opd2511-bsd-check"
INPUTS = ROOT / "inputs"
FILES = ("opd2511.dtb", "SILICIUM_UEFI.fd", "kernel.macho", "kernel.json", "profile.json")


def check_profile():
    facts = json.loads((INPUTS / "device-OPD2511-16-512.json").read_text())
    pre = json.loads((INPUTS / "OPD2511-preflight.json").read_text())
    require(facts["device"] == pre["target"] and
            facts["device"]["ro.build.display.id"] == prepare.BUILD, "wrong ColorOS snapshot")
    prepare.memory_window(facts)
    prepare.check_firmware(INPUTS)
    backup = pre["backup"]
    root = ROOT / backup["directory"]
    sums = root / "SHA256SUMS"
    require(digest(sums) == backup["checksums_sha256"] and
            digest(root / "manifest.json") == backup["manifest_sha256"], "backup index mismatch")
    hashes = {name: sha for sha, name in (line.split("  ", 1)
                                         for line in sums.read_text().splitlines())}

    def table(part):
        data = (root / part).read_bytes()
        require(hashlib.sha256(data).hexdigest() == hashes[part], "wrong " + part)
        return data

    plan = storage.inspect_gpt(facts, table("gpt/sda-primary.bin"), table("gpt/sda-backup.bin"))
    plan["protected_boot"] = storage.inspect_boot_gpt(table("gpt/sde-primary.bin"),
                                                      table("gpt/sde-backup.bin"))
    return plan


def verify_ufs(binary, data=None, *, readonly_root=False):
    """Resolve arm64 symbols into executable file ranges in objects and MH_FILESET kernels."""
    if data is None:
        data = binary.read_bytes()
    magic, cpu, subtype, kind, count, size = struct.unpack_from("<6I", data)
    require(magic == 0xfeedfacf and cpu == 0x100000c and subtype & 0xff == 2
            and kind in (1, 12) and size + 32 <= len(data), "expected arm64e Mach-O")
    segments = []
    pos = 32
    for _ in range(count):
        cmd, length = struct.unpack_from("<II", data, pos)
        require(8 <= length <= size + 32 - pos, "bad Mach-O load command")
        if cmd == 0x19:  # LC_SEGMENT_64
            require(length >= 72, "short Mach-O segment")
            addr, mem, offset, nbytes, _, prot = struct.unpack_from("<4Q2I", data, pos + 24)
            if prot & 4:
                require(offset + nbytes <= len(data), "short executable segment")
                segments.append((addr, offset, min(mem, nbytes)))
        pos += length
    require(pos == size + 32, "Mach-O header size mismatch")
    listing = subprocess.check_output(["llvm-nm", "--defined-only", binary], text=True)
    require(("_native_owner_data_status" in listing) == readonly_root, "wrong Data mount mode")
    if kind == 12:
        require(b"OPD2511 RAM-DIAG: BSD init reached before VFS" in data and
                "_opd2511_report_panel" in listing and "_opd2513_bsd_checkpoint" in listing,
                "missing diagnostic stop before VFS")
        stop = "_opd2511_stop_before_vfs"
        addresses = sorted((int(parts[0], 16), parts[2]) for row in listing.splitlines()
                           if len(parts := row.split()) == 3 and parts[1] in ("T", "t", "S", "s"))
        spans = [(addr, end) for (addr, sym), (end, _) in zip(addresses, addresses[1:]) if sym == stop]
        require(len(spans) == 1, "missing PSCI handoff")
        first, end = spans[0]
        code = [data[off + first - start:off + end - start] for start, off, size in segments
                if start <= first < end <= start + size]
        require(len(code) == 1 and all(struct.pack("<I", inst) in code[0]
                                        for inst in (0xd4000002, 0xd4000003)),
                "missing PSCI reset instruction in the diagnostic")
    functions = ["write", "sync"] if readonly_root else ["init", "read", "write", "sync"]
    rows = [row.split() for row in listing.splitlines() if "_opd_ufs_unixnu_" in row]
    for function in functions:
        symbol = "_opd_ufs_unixnu_" + function
        addresses = [int(row[0], 16) for row in rows if row[-1] == symbol]
        require(len(addresses) == 1, f"missing or ambiguous UFS entry {symbol}")
        addr = addresses[0]
        offsets = [off + addr - start for start, off, size in segments
                   if start <= addr and addr + 12 <= start + size]
        require(len(offsets) == 1, f"UFS entry {symbol} outside executable segment")
        # bti c / mov w0, #-1 / ret. No branches, memory access or I/O.
        words = struct.unpack_from("<3I", data, offsets[0])
        require(words == (0xd503245f, 0x12800000, 0xd65f03c0), f"unsafe UFS entry {symbol}")
    return functions


def verify_kernel(binary, *, gpt_reader=False, readonly_root=False):
    meta = json.loads(binary.with_suffix(".json").read_text())
    data = binary.read_bytes()
    markers = [s in data for s in (b"opd-gpt-read", b"GPT PASS",
                                   b"XNU storage check", b"_opd2511_check_gpt")]
    require(all(v == gpt_reader for v in markers), "wrong diagnostic mode")
    require((b"opd-root-ro" in data) == readonly_root, "wrong root mode")
    require(meta["candidate_sha256"] == hashlib.sha256(data).hexdigest()
            and meta["candidate_bytes"] == len(data) and meta["inputs"]["kernelcache_sha256"]
            == KERNELCACHE, "kernel or kernelcache mismatch")
    require(struct.unpack_from("<I", data, 12)[0] == 12 and meta["mapping_complete"]
            and not meta["missing"] and not meta["stubbed"] and not meta["allow_missing"]
            and meta["page_size"] == 4096, "unexpected kernel prelink")
    prepare.check_firmware(INPUTS)
    blobs = {name: (INPUTS / "gpu-fw" / name).read_bytes() for name in prepare.GPU}
    touch = INPUTS / "touch-fw/FW_NT36536_HUAXING.img"
    blobs[touch.name] = touch.read_bytes()[0x50:]
    for name, blob in blobs.items():
        require(data.count(blob) == 1, "wrong embedded firmware " + name)
    return {"ufs_rejected": verify_ufs(binary, data, readonly_root=readonly_root), "firmware": list(blobs),
            "loadable": meta["loadable"], "runtime_qualified": meta["runtime_qualified"],
            "page_size": meta["page_size"]}


def compile_fd(out, edk, clang):
    uefi = out / "uefi"
    fw = tomllib.loads((out / "iceland/board.toml").read_text())["firmware"]
    tree = out / "UniXNU"
    packages = os.pathsep.join(p.format(uefi=uefi, edk2=edk, tree=tree)
                               for p in fw["packages"])
    tools = edk / "BaseTools"
    conf = out / "conf"
    conf.mkdir(exist_ok=True)
    for item in ("target", "tools_def", "build_rule"):
        shutil.copyfile(tools / "Conf" / (item + ".template"), conf / (item + ".txt"))
    path = os.pathsep.join([str(tools / "BinWrappers/PosixLike"),
                            str(tools / "Source/C/bin"), os.environ["PATH"]])
    epoch = subprocess.check_output(["git", "-C", uefi, "log", "-1", "--format=%ct"],
                                    text=True).strip()
    env = dict(os.environ, WORKSPACE=str(uefi), EDK_TOOLS_PATH=str(tools),
               CONF_PATH=str(conf), PACKAGES_PATH=packages, PYTHON_COMMAND="python3",
               PATH=path, CLANG_BIN=str(clang) + "/", SOURCE_DATE_EPOCH=epoch)
    fd = tomllib.loads((uefi / "Resources/Configs/opd2511.toml").read_text())["uefi_fd"]
    require((fd["base"], fd["size"]) == prepare.FD, "FD mismatch")
    flags = dict(FD_BASE=hex(fd["base"]), FD_SIZE=hex(fd["size"]),
                 FD_BLOCKS=fd["size"] // 4096, **fw["defines"])
    args = ["build", "--conf", str(conf), "-p", fw["dsc"], "-a", "AARCH64",
            "-b", "DEBUG", "-t", "CLANGPDB", "-n", "6"]
    for k, v in flags.items():
        args.extend(["-D", f"{k}={v}"])
    log = out / "edk2.log"
    with log.open("w") as handle:
        run = subprocess.run(args, cwd=uefi, env=env, stdout=handle, stderr=subprocess.STDOUT)
    if run.returncode:
        raise SystemExit(log.read_text(errors="replace")[-2300:])
    return uefi / fw["fd"].format(target="DEBUG")


def inspect_bundle(folder, plan):
    with tempfile.TemporaryDirectory() as tmp:
        prepare.stage_board(INPUTS, Path(tmp))
        require(digest(Path(tmp) / "opd2511.dtb") == digest(folder / "opd2511.dtb"),
                "board DTB does not match the checked inputs")
    modules = firmware.inspect_modules((folder / "SILICIUM_UEFI.fd").read_bytes(),
                                       firmware.offline_fdt(INPUTS))
    windows = {"xnu": prepare.HIGH, "dxe": prepare.HEAP, "fd": prepare.FD,
               "stack": prepare.STACK, "load": prepare.LOAD, "payload": prepare.PAYLOAD}
    return dict(plan, use="offline diagnostic only", device_boot_tested=False,
                fastboot_probe="B/GGGY/GYRG", live_allocation_verified=False,
                candidate_windows={k: [hex(base), hex(size)] for k, (base, size) in windows.items()},
                build=prepare.BUILD, sources=rebuild.REVISIONS, uefi_modules=modules,
                kernel=verify_kernel(folder / "kernel.macho"))


def checksums(folder):
    return "".join(f"{digest(folder / name)}  {name}\n" for name in FILES)


def verify_bundle(folder, plan):
    require({p.name for p in folder.iterdir()} == set(FILES) | {"SHA256SUMS"}
            and all(p.is_file() and not p.is_symlink() for p in folder.iterdir()),
            "unexpected diagnostic files")
    require((folder / "SHA256SUMS").read_text() == checksums(folder), "checksum mismatch")
    report = inspect_bundle(folder, plan)
    require(json.loads((folder / "profile.json").read_text()) == report, "profile mismatch")
    return report


def build_bundle(out, sources, cache, plan):
    os.environ.update(PYTHONDONTWRITEBYTECODE="1", GIT_TERMINAL_PROMPT="0",
                      GIT_ALLOW_PROTOCOL="file", PYTHONUNBUFFERED="1",
                      PATH=f"{cache}/host-bin:/opt/homebrew/opt/llvm/bin:/opt/homebrew/opt/lld/bin:"
                      "/opt/homebrew/opt/unifdef/bin:/opt/homebrew/bin:" + os.environ["PATH"])
    print("Preparing local sources", file=sys.stderr)
    work, edk, clang = rebuild.stage(out, sources, cache)
    print(f"Building UEFI, see {work}/edk2.log", file=sys.stderr)
    fd = compile_fd(work, edk, clang)
    firmware.inspect_modules(fd.read_bytes(), firmware.offline_fdt(INPUTS))
    print(f"Building XNU, see {work}/kernel.log", file=sys.stderr)
    kernel = rebuild.compile_kernel(work, cache, edk)
    folder = out / "staging"
    folder.mkdir()
    for path in (work / "opd2511.dtb", fd, kernel):
        shutil.copyfile(path, folder / path.name)
    # Keep only prelink facts. Do not export local paths or the complete kernel map.
    meta = json.loads(kernel.with_suffix(".json").read_text())
    summary = {k: meta[k] for k in ("candidate_sha256", "candidate_bytes", "page_size",
                                   "mapping_complete", "missing", "stubbed", "allow_missing",
                                   "runtime_qualified", "loadable")}
    summary["inputs"] = {"kernelcache_sha256": meta["inputs"]["kernelcache_sha256"]}
    (folder / "kernel.json").write_text(json.dumps(summary, indent=2) + "\n")
    report = inspect_bundle(folder, plan)
    (folder / "profile.json").write_text(json.dumps(report, indent=2) + "\n")
    (folder / "SHA256SUMS").write_text(checksums(folder))
    verify_bundle(folder, plan)
    folder.rename(out / "verified")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check", "build", "verify"])
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--sources", type=Path, default=ROOT / "out/opd2511-16g")
    parser.add_argument("--cache", type=Path, default=ROOT.parent / "pad5mac/work")
    args = parser.parse_args()
    out = args.out.resolve()
    if args.action == "build":
        if out.exists():
            parser.error(f"{out} already exists, use a fresh directory")
        if ROOT / "out" not in out.parents:
            parser.error("output must be below the project's out/ directory")
    plan = check_profile()
    if args.action == "build":
        os.umask(0o077)
        out.mkdir(parents=True)
        plan = build_bundle(out, args.sources.resolve(), args.cache.resolve(), plan)
    elif args.action == "verify":
        plan = verify_bundle(out / "verified", plan)
    print(json.dumps(plan, indent=2))


if __name__ == "__main__":
    main()
