"""Build and unpack an offline OPD2511 RAM disk. No device, flash or boot commands."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import secrets
import shutil
import struct
import subprocess
import sys
import tempfile

import build
import prepare
import rebuild
from prepare import LOAD, PAYLOAD, ROOT, require


def entry_tree(base, dest, size):
    """SEC receives this FDT in x0. The initrd end is exclusive and both cells matter."""
    start, capacity = PAYLOAD
    require(0 < size <= capacity, "packed payload outside reserved memory")
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp) / "entry.dtb"
        shutil.copyfile(base, tree)
        for suffix, value in (("start", start), ("end", start + size)):
            key = "linux,initrd-" + suffix
            cells = [f"{value >> 32:x}", f"{value & 0xffffffff:x}"]
            subprocess.run(["fdtput", "-tx", tree, "/chosen", key, *cells], check=True)
            result = subprocess.check_output(["fdtget", "-tx", tree, "/chosen", key], text=True)
            require(result.split() == cells, "wrong 64-bit initrd address")
        require(tree.stat().st_size <= min(LOAD[1], 64 << 10), "entry tree exceeds reserved pages")
        with dest.open("xb") as out:
            out.write(tree.read_bytes())


def make_adt(dtb, work, cfg=None, *, runtime=False, boot_cpu_only=False):
    repo = build.OUT / "checkouts/UniXNU"
    require(rebuild.git(repo, "rev-parse", "HEAD") == rebuild.REVISIONS["UniXNU"] and
            not rebuild.git(repo, "status", "--porcelain", "--", "scripts/unixnu"),
            "unverified RAM disk builder")
    source = work / "unixnu/devicetree.py"
    source.parent.mkdir()
    shutil.copyfile(repo / "scripts/unixnu/devicetree.py", source)
    prepare.apply_patch(work, "opd2511-16g/adt.patch")
    if boot_cpu_only:
        prepare.apply_patch(work, "opd2511-16g/adt-boot-cpu.patch")
    sys.path.insert(0, str(repo / "scripts"))
    try:
        spec = importlib.util.spec_from_file_location("unixnu.opd2511_devicetree", source)
        devicetree = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(devicetree)
        if cfg is None:
            cfg = prepare.stage_board(build.INPUTS, work)
        cfg["payload"].pop("text_fixups", None)
        # Stock DeviceTree.k114cap for 26C5035r names this algorithm in /chosen.
        cfg["adt"]["chosen"].setdefault("string", {})["crypto-hash-method"] = "sha2-384"
        return devicetree.generate(dtb, cfg, unique_chip_id=hex(1 + secrets.randbelow((1 << 64) - 1)),
                                   data=runtime, trust=runtime, addon=runtime)
    finally:
        sys.path.pop(0)


def check_memory_window(chosen):
    """The ADT and the fixed-address loader must agree before packaging."""
    import native
    floor, span = prepare.HIGH
    require(chosen.get(b"darwinboot-memory-size") == struct.pack("<Q", native.WINDOW)
            and chosen.get(b"darwinboot-memory-floor") == struct.pack("<Q", floor)
            and native.BASE == floor + 0x4000 and native.BASE + native.WINDOW < floor + span
            and (256 << 20) <= native.WINDOW <= (16 << 30) and native.WINDOW % (2 << 20) == 0,
            "wrong XNU memory window or floor")


def check_smp_tree(blob):
    """Check the serialized physical ADT, including GIC offsets relative to arm-io."""
    nodes = {}
    pos = 0

    def visit(parent, depth):
        nonlocal pos
        require(depth < 16 and pos + 8 <= len(blob), "short or nested ADT")
        props, children = struct.unpack_from("<II", blob, pos)
        pos += 8
        fields = {}
        for _ in range(props):
            require(pos + 36 <= len(blob), "short property")
            name, length = struct.unpack_from("<32sI", blob, pos)
            pos += 36
            name = name.rstrip(b"\0")
            length &= 0xffffff
            require(name not in fields and pos + length <= len(blob), "invalid property")
            fields[name] = blob[pos:pos + length]
            pos += (length + 3) & ~3
        label = fields.get(b"name", b"").rstrip(b"\0")
        path = parent + b"/" + label
        require(label and b"/" not in label and path not in nodes, "unexpected ADT node")
        nodes[path] = fields
        for _ in range(children):
            visit(path, depth + 1)

    visit(b"", 0)
    check_memory_window(nodes.get(b"/device-tree/chosen", {}))
    cpus = [v for k, v in nodes.items() if k.startswith(b"/device-tree/cpus/")]
    ids = (0, 0x100, 0x200, 0x300, 0x400, 0x500, 0x10000, 0x10100)
    require(pos == len(blob) and len(cpus) == len(ids), "wrong core count or length")
    for i, (cpu, affinity) in enumerate(zip(cpus, ids)):
        require(cpu.get(b"name") == f"cpu{i}\0".encode() and
                cpu.get(b"reg") == struct.pack("<I", affinity) and
                cpu.get(b"cluster-type") == struct.pack("<I", ord("E" if i < 6 else "P")) and
                cpu.get(b"device_type") == b"cpu\0" and cpu.get(b"compatible") == b"arm,armv8\0" and
                cpu.get(b"state") == (b"waiting\0" if i else b"running\0") and
                cpu.get(b"timebase-frequency") == struct.pack("<I", 19200000), "wrong SMP topology")
    bus = nodes.get(b"/device-tree/arm-io", {})
    intc = nodes.get(b"/device-tree/arm-io/intc", {})
    require(nodes.get(b"/device-tree/psci", {}).get(b"method") == b"smc\0" and
            bus.get(b"ranges") == struct.pack("<3Q", 0, 0x1000000, 0x17000000) and
            intc.get(b"reg") == struct.pack("<4Q", 0x16000000, 0x10000, 0x16080000, 0x200000) and
            intc.get(b"redistributor-stride") == struct.pack("<Q", 0x40000) and
            intc.get(b"AAPL,phandle") == intc.get(b"phandle") == struct.pack("<I", 1),
            "wrong interrupt controller or PSCI method")
    return len(cpus)


def assemble(dest):
    bundle = build.OUT / "verified"
    require(build.OUT.resolve() in dest.parents and not dest.exists(), "need a new build subdirectory")
    profile = build.verify_bundle(bundle, build.check_profile())
    require(profile["write_target"] is None and not profile["flash_ready"], "unsafe storage profile")

    edk = ROOT.parent / "pad5mac/work/refs/edk2"
    require(rebuild.git(edk, "rev-parse", "HEAD") == rebuild.REVISIONS["edk2"], "wrong EDK II")
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        work = Path(tmp)
        cfg = prepare.stage_board(build.INPUTS, work)
        # Exercise the actual loader formats without an installed OS or user identity.
        adt = make_adt(bundle / "opd2511.dtb", work, cfg)
        from unixnu import payload, ramdisk
        stage = work / "stage"
        menu = stage / "EFI/UniXNU"
        files = menu / "Payloads"
        files.mkdir(parents=True)
        shutil.copyfile(bundle / "kernel.macho", files / "kernel.macho")
        (files / "kernel.macho.adt").write_bytes(adt)
        # Match the actual board's timer. Keep optional peripherals and CPU bring-up off.
        frequency = subprocess.check_output(
            ["fdtget", "-tu", bundle / "opd2511.dtb", "/cpus", "timebase-frequency"], text=True)
        require(int(frequency) == 19200000, "unexpected timer frequency")
        line = payload.check_args([
            "-v", "serial=3", "debug=0x14e", "vc-text=1", "timebase-hz=19200000", "timebase-user=1",
            "smp=0", "iceland-gpu=0", "gpu-metal=0", "svooc=0", "usb-pd-9v=0",
            "llcc-probe=0", "llcc-act=0", "platform-sleep=0", "use_contiguous_hint=0",
            "window-auto=0", "outside-bs=0", "outside-splash-tail=0", "boot-payload-release=0",
            "payload-disk-outside=0"])
        (menu / "unixnu.toml").write_text(
            'version = 1\n[boot]\ntimeout = -1\ndefault = "reset"\n[kits]\nautoload = false\n'
            '[[entry]]\nid = "reset"\ntitle = "Restart"\ntype = "action"\naction = "reset"\n'
            '[[entry]]\nid = "xnu"\ntitle = "OPD2511 offline test"\ntype = "xnu"\n'
            f'path = "Payloads/kernel.macho"\nargs = "{line}"\n')
        disk = work / "ramdisk.fat"
        payload.write_volume(stage, disk, cfg["payload"]["volume"], cfg["payload"]["size_mib"])
        result = work / "result"
        result.mkdir()
        packed = result / "ramdisk.packed"
        ramdisk.encode(disk, packed, edk)
        size = packed.stat().st_size
        entry_tree(bundle / "opd2511.dtb", result / "entry.dtb", size)
        restored = work / "restored.fat"
        ramdisk.decode(packed, restored, edk)
        require(rebuild.digest(disk) == rebuild.digest(restored), "RAM disk round trip failed")
        for source in (files / "kernel.macho", files / "kernel.macho.adt", menu / "unixnu.toml"):
            copy = work / source.name
            subprocess.run(["mcopy", "-i", restored, "::/" + str(source.relative_to(stage)), copy],
                           check=True)
            require(rebuild.digest(copy) == rebuild.digest(source), "FAT mismatch for " + source.name)
        kernel = rebuild.digest(work / "kernel.macho")
        require(kernel == rebuild.digest(bundle / "kernel.macho"), "kernel changed during assembly")
        info = dict(use="offline only", flash_ready=False, write_target=None, device_boot_tested=False,
                    kernel_sha256=kernel, adt_sha256=rebuild.digest(work / "kernel.macho.adt"),
                    fd_sha256=rebuild.digest(bundle / "SILICIUM_UEFI.fd"),
                    entry_fdt=LOAD[0], entry_sha256=rebuild.digest(result / "entry.dtb"),
                    initrd=[PAYLOAD[0], PAYLOAD[0] + size], packed_sha256=rebuild.digest(packed),
                    packed_bytes=size, disk_bytes=disk.stat().st_size)
        (result / "handoff.json").write_text(json.dumps(info, indent=2) + "\n")
        result.rename(dest)
    return info


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    result = assemble(parser.parse_args().out.resolve())
    print(f"Round trip OK, {result['packed_bytes']} bytes in the reserved RAM disk area")
