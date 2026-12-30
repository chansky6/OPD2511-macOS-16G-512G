"""Run the pre-VFS kernel on QEMU virt using a disposable read-only ESP."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time

import build
from prepare import ROOT, require
from rebuild import digest


def virtual_adt(blob):
    # Only the simulator copy uses QEMU virt's GICv3 and PSCI conduit.
    changes = (
        (struct.pack("<4Q", 0x16000000, 0x10000, 0x16080000, 0x200000),
         struct.pack("<4Q", 0x7000000, 0x10000, 0x70a0000, 0xf60000)),
        (struct.pack("<32sIQ", b"redistributor-stride", 8, 0x40000),
         struct.pack("<32sIQ", b"redistributor-stride", 8, 0x20000)),
        (struct.pack("<32sI4s", b"method", 4, b"smc"),
         struct.pack("<32sI4s", b"method", 4, b"hvc")),
    )
    for old, new in changes:
        require(blob.count(old) == 1, "unexpected ADT hardware layout")
        blob = blob.replace(old, new)
    return blob


def virtual_smp_adt(blob):
    """virt uses one CPU cluster with contiguous MPIDRs, unlike the OPD2511."""
    import handoff
    handoff.check_smp_tree(blob)
    result = bytearray(virtual_adt(blob))
    for i in range(8):
        node = struct.pack("<32sI8s32sI", b"name", 5, f"cpu{i}".encode(), b"reg", 4)
        require(result.count(node) == 1, "unexpected CPU property layout")
        offset = result.index(node) + len(node)
        struct.pack_into("<I", result, offset, i)
        cluster = struct.pack("<32sI", b"cluster-type", 4)
        field = result.index(cluster, offset, offset + 270) + len(cluster)
        struct.pack_into("<I", result, field, ord("E"))
    return bytes(result)


def stage(src, tmp):
    tree = build.OUT / "checkouts"
    bundle = build.OUT / "verified"
    build.verify_bundle(bundle, build.check_profile())
    info = json.loads((src / "handoff.json").read_text())
    packed = src / "ramdisk.packed"
    require(not info["flash_ready"] and info["write_target"] is None and
            digest(packed) == info["packed_sha256"] and packed.stat().st_size <= 64 << 20 and
            digest(bundle / "SILICIUM_UEFI.fd") == info["fd_sha256"], "unmatched RAM disk")
    sys.path.insert(0, str(tree / "UniXNU/scripts"))
    from unixnu import ramdisk
    disk = tmp / "disk.fat"
    ramdisk.decode(packed, disk, ROOT.parent / "pad5mac/work/refs/edk2")
    esp = tmp / "esp"
    esp.mkdir()
    subprocess.run(["mcopy", "-s", "-i", disk, "::/EFI", esp], check=True)
    menu = esp / "EFI/UniXNU"
    files = menu / "Payloads"
    kernel = files / "kernel.macho"
    adt = files / "kernel.macho.adt"
    require(digest(kernel) == info["kernel_sha256"] == digest(bundle / "kernel.macho")
            and digest(adt) == info["adt_sha256"], "wrong kernel or ADT")
    adt.write_bytes(virtual_adt(adt.read_bytes()))
    binaries = tree / "uefi/Build/opd2511Pkg/DEBUG_CLANGPDB/AARCH64"
    (esp / "EFI/BOOT").mkdir()
    shutil.copyfile(binaries / "UniXNU.efi", esp / "EFI/BOOT/BOOTAA64.EFI")
    shutil.copyfile(binaries / "DarwinBoot.efi", files / "DarwinBoot.efi")
    config = menu / "unixnu.toml"
    text = config.read_text().replace("timeout = -1", "timeout = 0")
    text = text.replace('default = "reset"', 'default = "xnu"')
    # TCG translation stalls exceed XNU's masked-interrupt and preemption timing budgets.
    text = text.replace('args = "', 'args = "interrupt-masked-debug-mode=0 '
                        'sched_preemption_disable_debug_mode=0 ', 1)
    config.write_text(text.replace("[[entry]]", '[[driver]]\npath = "Payloads/DarwinBoot.efi"\n[[entry]]', 1))
    return kernel


def verify_trace(symbols, text, reason):
    order = ["_arm_init", "_kernel_bootstrap", "_bsd_init", "_opd2511_report_panel"]
    at = -1
    for name in order:
        at = text.find(f" PC={symbols[name]:016x} ", at + 1)
        require(at >= 0, "did not reach " + name)
    for name in symbols.keys() - set(order):
        require(f" PC={symbols[name]:016x} " not in text, "unexpected execution of " + name)
    pc = symbols["_opd2511_report_panel"]
    results = [(int(ok, 16), int(t, 16)) for ok, t in re.findall(
        rf" PC={pc:016x} [^\n]*\nX02=([0-9a-f]+) X03=([0-9a-f]+)", text)]
    require(results == [(1, i) for i in range(12, 0, -1)], "self-test or countdown failed")
    require(reason == "guest-reset", "no guest-requested reset")


def monitor(sock, proc):
    with socket.socket(socket.AF_UNIX) as conn:
        deadline = time.monotonic() + 60
        while proc.poll() is None and time.monotonic() < deadline:
            try:
                conn.connect(str(sock))
                break
            except (FileNotFoundError, ConnectionRefusedError):
                time.sleep(0.1)
        else:
            raise RuntimeError("QEMU monitor unavailable")
        conn.settimeout(55)
        with conn.makefile("r") as events:
            require("QMP" in json.loads(events.readline()), "unexpected QMP response")
            conn.sendall(b'{"execute":"qmp_capabilities"}\n')
            for line in events:
                event = json.loads(line)
                if event.get("event") == "SHUTDOWN":
                    return event["data"]["reason"]
    return "unknown"


def trace_kernel(kernel, esp, out, scratch, extra=(), *, smp=False):
    names = {"_arm_init", "_kernel_bootstrap", "_bsd_init", "_opd2511_report_panel",
             "_vfsinit", "_vfs_mountroot", "_panic", "_opd_ufs_unixnu_read",
             "_opd_ufs_unixnu_write", "_opd_ufs_unixnu_sync", "_iceland_power_probe"}
    names.update(extra)
    listing = subprocess.check_output(["llvm-nm", "--defined-only", kernel], text=True)
    symbols = {row[2]: int(row[0], 16) for line in listing.splitlines()
               if len(row := line.split()) == 3 and row[2] in names}
    require(symbols.keys() == names, "missing kernel trace points")
    trace = out / "trace.log"
    serial = out / "serial.log"
    sock = scratch / "qmp"
    code = Path("/opt/homebrew/share/qemu/edk2-aarch64-code.fd")
    # QEMU virt starts RAM at 1 GiB. Sparse RAM puts the board's high addresses in range.
    cmd = ["qemu-system-aarch64", "-machine", "virt,gic-version=3", "-accel", "tcg",
           "-cpu", "cortex-a710,cntfrq=19200000", "-m", "46G", "-smp", "8" if smp else "1", "-nic", "none",
           "-display", "none", "-no-reboot", "-bios", code,
           "-drive", f"if=none,id=esp,format=raw,readonly=on,file=fat:ro:{esp}",
           "-device", "virtio-blk-pci,drive=esp", "-device", "ramfb",
           "-device", "qemu-xhci", "-device", "usb-kbd", "-serial", f"file:{serial}",
           "-qmp", f"unix:{sock},server=on,wait=off", "-d", "in_asm,cpu", "-D", trace,
           "-dfilter", ",".join(f"{pc:#x}+4" for pc in symbols.values())]
    (out / "symbols.json").write_text(json.dumps(symbols, indent=2))
    with (out / "qemu.log").open("wb") as log:
        proc = subprocess.Popen(cmd, stdout=log, stderr=log)
        try:
            reason = monitor(sock, proc)
            require(proc.wait(timeout=5) == 0, "QEMU failed")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    return symbols, reason


def run(src, out):
    require(build.OUT in out.parents and build.OUT in src.parents and not out.exists(),
            "use a fresh output directory under the build")
    out.mkdir()
    with tempfile.TemporaryDirectory(prefix="opd-") as folder:
        tmp = Path(folder)
        kernel = stage(src, tmp)
        symbols, reason = trace_kernel(kernel, tmp / "esp", out, tmp)
        serial, trace = out / "serial.log", out / "trace.log"
        require(b"inputs validated" in serial.read_bytes(), "DarwinBoot did not validate the kernel")
        verify_trace(symbols, trace.read_text(), reason)
        result = dict(environment="QEMU virt, temporary GICv3 + HVC, read-only ESP",
                      kernel_sha256=digest(kernel), reached="BSD pre-VFS diagnostic",
                      countdown=12, shutdown=reason, physical_boot_tested=False, flash_ready=False)
        (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
        return result


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("src", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.src.resolve(), args.out.resolve()), indent=2))
