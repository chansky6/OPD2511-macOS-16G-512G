"""Offline handoff layout using the diagnostic kernel size. No executable installer."""
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import tomllib

import build
import handoff
import native
import prepare
import root_image
from prepare import ROOT, require

PAGE = 16384
FILES = {"PackedRAMDisk": "data.dbr", "TrustCache": "owner-trust.bundle",
         "GpuAddon": "desktop-addon.bin"}


def align(value):
    return (value+PAGE-1) & -PAGE


def stage(kernel, folder, *, system=False, boot_cpu_only=False, gpu_convert=False, gpu_cached=False, board_mode=None):
    require(not os.path.lexists(folder), "need a new staging folder")
    require(not gpu_cached or gpu_convert, "GPU cache needs conversion")
    require(not gpu_convert or (system and not boot_cpu_only), "GPU conversion needs the SMP system")
    if system:
        from system_ro import verify_profile
        verify_profile(kernel, board_mode, monitor=bool(board_mode), panel=bool(board_mode))
    else:
        build.verify_kernel(kernel)
    root_image.runtime()
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        work = Path(tmp)
        board = prepare.stage_board(build.INPUTS, work)
        import board_io
        if board_mode in board_io.SPLIT_RADIO:
            import radio_memory
            radio_memory.check_local()
            config = work/"iceland/board.toml"
            radio_memory.board_toml(config)
            board = tomllib.loads(config.read_text())
        sys.path.insert(0, str(native.UDIR / "scripts"))
        try:
            from unixnu.profiles import merge
        finally:
            sys.path.pop(0)
        profile = {}
        for file in (native.UDIR / "profiles/arch/arm64e/profile.toml",
                     ROOT / "UniXNU-sm8850-common/soc.toml", root_image.PROFILE):
            profile = merge(profile, tomllib.loads(file.read_text()))
        cfg = merge(profile, board)
        blob = bytearray(handoff.make_adt(work/"opd2511.dtb", work, cfg, runtime=True,
                                         boot_cpu_only=boot_cpu_only))
        length = len(blob)
        require(cfg["root"]["os_volume_uuid"].encode() in blob and b"root-matching" in blob
                and b"ephemeral-storage" in blob, "missing ephemeral Data or root selector")
        # DarwinBoot PlaceImage: one args page, tree, sparse disk, trust cache and addon.
        tree = native.BASE + align(kernel.stat().st_size) + PAGE
        refs = []
        overlay = {}
        if gpu_convert:
            import metal_scanout
            overlay = metal_scanout.runtime_parts(work, cached=gpu_cached)
            require(set(overlay) == {"TrustCache", "GpuAddon"}, "unexpected GPU override")
        if board_mode:
            import board_firmware
            require(board_mode in board_io.BOARD_MODES and gpu_cached and build.digest(kernel) == board_io.kernel_sha(board_mode),
                    "wrong board runtime")
            if board_mode in board_io.RADIO_MODES:
                import board_wifi
                overlay = board_wifi.overlay(overlay, work)
            if board_mode == "io-audio":
                overlay = board_firmware.overlay(overlay, work, audio=True)
        for key, name in FILES.items():
            slot = struct.pack("<32sI16s", key.encode(), 16, b"")
            require(blob.count(slot, 0, length) == 1, "expected unique " + key)
            body = overlay[key] if key in overlay else (build.INPUTS / "phase7-runtime" / name).read_bytes()
            blob.extend(bytes(align(len(blob))-len(blob)))
            address = tree+len(blob)
            struct.pack_into("<QQ", blob, blob.index(slot)+36, address, len(body))
            blob.extend(body)
            refs.append(dict(name=key, address=address, size=len(body),
                             sha256=hashlib.sha256(body).hexdigest()))
        blob.extend(bytes(align(len(blob))-len(blob)))
        required = tree + len(blob) - native.BASE + (96 << 20)
        require(required < native.WINDOW, "payload outside the kernel window")
        report = dict(tree_address=tree, tree_bytes=length, mappings=refs,
                      head_bytes=required, flash_ready=False, write_target=None,
                      template_kernel=build.digest(kernel), bootable=False)
        if board_mode:
            report["board_mode"] = board_mode
        bundle = work / "stage"
        bundle.mkdir(mode=0o700)
        image = bundle / "payload.bin"
        image.write_bytes(blob)
        raw = image.read_bytes()
        require(raw == blob, "payload read-back")
        for record in refs:
            off = record["address"]-tree
            require(hashlib.sha256(raw[off:off+record["size"]]).hexdigest() == record["sha256"],
                    "wrong mapping " + record["name"])
        (bundle / "layout.json").write_text(json.dumps(report, indent=2))
        bundle.rename(folder)
        return report


if __name__ == "__main__":
    os.umask(0o077)
    print(json.dumps(stage(build.OUT / "verified/kernel.macho",
                           root_image.OUT / "runtime-template"), indent=2))
