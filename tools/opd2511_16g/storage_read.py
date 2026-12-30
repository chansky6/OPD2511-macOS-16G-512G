"""Separate, pre-VFS XNU GPT reader. Build and test locally, with no device commands."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

import build
import dma_map
import native
import rebuild
import simulate
from prepare import ROOT, require, apply_patch

OUT = ROOT / "out/opd2511-storage-read"
RELATIVE_KERNEL = Path("checkouts/UniXNU") / rebuild.TARGET / "kernel/kernel.macho"
HERE = Path(__file__).resolve().parent


def kernel(base, wake, link=False, *, readonly_root=None, monitor=False, idle=False,
           performance=False, input_monitor=False, strict_gpu=False, gpu_paced=False, peripherals=False,
           late_panel=False, controls=False, interactive=False, trace_queue=False, pools=False,
           cancel_guard=False, session_status=False, peach_radio=False, ram_data=False, reset_notice=False):
    require(not reset_notice or ram_data, "reset notices require the Data counter kernel")
    require(not ram_data or peach_radio, "RAM Data trial requires the staged WCN7860 profile")
    require(not peach_radio or session_status, "Peach requires staged radio diagnostics")
    require(not session_status or (pools and cancel_guard), "session counters require staged radio")
    require(not cancel_guard or trace_queue, "guarded queue requires retries")
    require(not pools or trace_queue, "split Wi-Fi needs queue status")
    require(not trace_queue or interactive, "queue diagnostics require the interactive kernel")
    require(not interactive or controls, "interactive panel requires timed input")
    require(not controls or late_panel, "control fixes require the delayed panel kernel")
    require(not late_panel or peripherals, "late backlight needs board controls")
    require(not peripherals or gpu_paced, "peripherals require the proven GPU path")
    require(not gpu_paced or strict_gpu, "paced display requires GPU-only transfer")
    require(not strict_gpu or (performance and not input_monitor), "GPU-only requires a separate SMP build")
    require(not input_monitor or performance, "input monitoring requires the SMP kernel")
    require(not performance or idle, "performance counters require the idle panel")
    require(not idle or monitor, "idle panel needs monitored GOP")
    require(not monitor or readonly_root is not None, "monitor needs read-only storage")
    cache = ROOT.parent / "pad5mac/work"
    os.environ.update(PYTHONDONTWRITEBYTECODE="1", GIT_TERMINAL_PROMPT="0",
                      GIT_ALLOW_PROTOCOL="file", PYTHONUNBUFFERED="1",
                      PATH=f"{cache}/host-bin:/opt/homebrew/opt/llvm/bin:/opt/homebrew/opt/lld/bin:"
                      "/opt/homebrew/opt/unifdef/bin:/opt/homebrew/bin:" + os.environ["PATH"])
    base.mkdir()
    work, edk, _ = rebuild.stage(base, ROOT / "out/opd2511-16g", cache)
    patches = work / "iceland/patches/xnu-12377"
    patch = "opd2511-gpt-read.patch"
    policy = (HERE / "gpt_read.h").read_text().splitlines()
    if wake:
        policy.extend((HERE / "ufs_active.h").read_text().splitlines())
    if link:
        policy.extend((HERE / "link_state.h").read_text().splitlines())
    if readonly_root is not None:
        require(wake and link, "read-only system requires TX state check")
        ram = work / "UniXNU/drivers/RamBlock"
        require(rebuild.git(ram, "rev-parse", "HEAD") ==
                "847e7207056bd9d2b93543b43cc272fdf6ebf57d", "unverified RamBlock")
        apply_patch(ram, "opd2511-16g/volatile-data.patch")
        (ram / "OpdVolatile.h").write_bytes((HERE / "OpdVolatile.h").read_bytes())
        if ram_data:
            apply_patch(ram, "opd2511-16g/ram-data.patch")
            (ram / "OpdRamData.h").write_bytes((HERE / "OpdRamData.h").read_bytes())
        config = work / "iceland/configs/iceland_macos_defconfig"
        flag = "CONFIG_XNU_OWNER_DATA_MOUNT="
        text = config.read_text()
        require(text.count(flag+"n") == 1, "unexpected Data configuration")
        config.write_text(text.replace(flag+"n", flag+"y"))
        policy.extend((HERE / "root_read.h").read_text().splitlines())
        policy.extend(readonly_root.splitlines())
    text = (ROOT / "patches/opd2511-16g" / patch).read_text()
    text += "--- /dev/null\n+++ b/pexpert/arm/opd2511_gpt_read.h\n"
    text += f"@@ -0,0 +1,{len(policy)} @@\n" + "".join("+" + s + "\n" for s in policy)
    (patches / patch).write_text(text)
    with (patches / "series").open("a") as f:
        f.write(patch + "\n")
        extras = ["opd2511-ufs-active.patch"] if wake else []
        if link:
            extras.append("opd2511-ufs-link.patch")
        if readonly_root is not None:
            extras.extend(["opd2511-root-ro.patch", "boot-panel.patch", "stack-alignment.patch"])
        if monitor:
            apply_patch(work / "iceland", "opd2511-16g/gui-driver.patch")
            apply_patch(work / "iceland", "opd2511-16g/gpu-kernel-c.patch")
            extras.append("gui-events.patch")
            if idle:
                extras.append("idle-panel.patch")
            if performance:
                extras.append("performance-panel.patch")
            if input_monitor or strict_gpu:
                gop = work / "UniXNU/drivers/GopFramebuffer"
                require(rebuild.digest(gop / "NativeGOPPresenter.cpp") ==
                        "6260912583decf8c4374085c5021cffa2f59898fd5c2873d75871196839dab66",
                        "unrecognized GPU presenter")
                apply_patch(gop, "opd2511-16g/gop-map-fallback.patch")
            if strict_gpu:
                import gpu_only
                gpu_only.stage(work, gop, retry=trace_queue, cancel_guard=cancel_guard)
                if gpu_paced:
                    apply_patch(work / "iceland", "opd2511-16g/gpu-status.patch")
                    extras.append("gpu-stop-screen.patch")
                if late_panel:
                    power = work/"iceland/package/power"
                    require(rebuild.digest(power/"IcelandBacklight.cpp") ==
                            "7565fb29598f0189bed4c78852af7054d9a1a8895d0759267b453b88cb6bfa0c",
                            "unexpected KTZ8869 driver")
                    apply_patch(work/"iceland", "opd2511-16g/late-backlight.patch")
                    (power/"OpdPanel.h").write_bytes((HERE/"OpdPanel.h").read_bytes())
                    extras.append("desktop-ready.patch")
                    if interactive:
                        extras.append("radio-display.patch")
                    if trace_queue:
                        extras.append("queue-box.patch")
                    if pools:
                        extras.append("pool-display.patch")
                        if cancel_guard:
                            extras.append("radio-hud.patch")
                            if session_status:
                                extras.append("session-status.patch")
                                if peach_radio:
                                    extras.append("peach-hud.patch")
                                    if ram_data:
                                        extras.append("data-hud.patch")
                                        if reset_notice:
                                            extras.append("reset-hud.patch")
            if input_monitor:
                apply_patch(work / "iceland", "opd2511-16g/input-driver.patch")
                extras.append("input-panel.patch")
        for extra in extras:
            (patches / extra).write_bytes((ROOT / "patches/opd2511-16g" / extra).read_bytes())
            f.write(extra + "\n")
        if reset_notice:
            rows = (HERE / "OpdNotice.h").read_text().splitlines()
            with (patches / "reset-hud.patch").open("a") as notice:
                notice.write("--- /dev/null\n+++ b/pexpert/arm/OpdNotice.h\n")
                notice.write(f"@@ -0,0 +1,{len(rows)} @@\n")
                notice.writelines("+" + row + "\n" for row in rows)
        if monitor:
            rows = (HERE / "opd_display.h").read_text().splitlines()
            with (patches / "gui-events.patch").open("a") as monitor_patch:
                monitor_patch.write("--- /dev/null\n+++ b/osfmk/console/opd_display.h\n")
                monitor_patch.write(f"@@ -0,0 +1,{len(rows)} @@\n")
                monitor_patch.writelines("+" + row + "\n" for row in rows)
    if peripherals:
        import board_firmware
        board_firmware.stage(work)
        if controls:
            board_firmware.stage_controls(work)
        if interactive:
            require(rebuild.digest(power/"IcelandBacklight.cpp") ==
                    "1a64e9e2460ddf71d0f76fca813e97565b1e4b73a7dc79c203e7fd46867b9cb8",
                    "unexpected panel readback driver")
            apply_patch(work, "opd2511-16g/interactive-panel.patch")
            (power/"OpdInteractive.h").write_bytes((HERE/"OpdInteractive.h").read_bytes())
        if trace_queue:
            apply_patch(work/"iceland", "opd2511-16g/queue-driver.patch")
        if pools:
            import radio_memory
            radio_memory.stage(work)
            apply_patch(work/"iceland", "opd2511-16g/pool-status.patch")
            if cancel_guard:
                apply_patch(work/"iceland", "opd2511-16g/radio-trigger.patch")
                if peach_radio:
                    apply_patch(work/"iceland", "opd2511-16g/peach-status.patch")
    if reset_notice:
        apply_patch(work/"iceland", "opd2511-16g/reset-driver.patch")
    require(rebuild.compile_kernel(work, cache, edk, peach_radio=peach_radio) == base / RELATIVE_KERNEL,
            "wrong output")


def check(binary, wake, link=False):
    require("0xc5000000" in dma_map.audit()["candidates"], "DMA conflict")
    recorded = json.loads((dma_map.RAM.parent.parent / "map-2/observations.json").read_text())
    require(recorded["rows"] == ["GGGY","WRWG"] and
            recorded["observed_conventional"] == "0xc5000000", "no live observation")
    build.check_profile()
    build.verify_kernel(binary, gpt_reader=True)
    tree = binary.parents[1] / "tree/.cache/xnu-work"
    expected = (HERE / "gpt_read.h").read_bytes()
    if wake:
        expected += (HERE / "ufs_active.h").read_bytes()
    if link:
        expected += (HERE / "link_state.h").read_bytes()
    require((tree / "pexpert/arm/opd2511_gpt_read.h").read_bytes() == expected, "wrong command filter")
    source = (tree / "pexpert/arm/pe_kprintf.c").read_text()
    require("#define OPD_DMA_PHYS_BASE     0xC5000000UL" in source and
            "ml_io_map(0x82921000" not in source and
            "!gpt_command(" in source and ("opd-active" in source) == wake and
            (b"opd-active" in binary.read_bytes()) == wake and
            (b"TX QUERY" in binary.read_bytes()) == link, "wrong storage driver")
    return rebuild.digest(binary)


def pack(folder, binary, wake, link=False):
    sha = check(binary, wake, link)
    original = build.OUT / "efi-inputs"
    board, virt = original / "board.adt", original / "virt.adt"
    require(rebuild.digest(board) == "3c6033f0be2b4de6f95163f6aa2e8a2e1ab39fb8e5bb69f1d411fcae1a2c2c2b"
            and virt.read_bytes() == simulate.virtual_adt(board.read_bytes()), "unmatched ADT")
    cmd = original / "args.txt"
    require(rebuild.digest(cmd) == "2cfa2525776bf01df7349a770506242a10d568e4456a9342cd98b55bb9cfd290",
            "wrong boot arguments")
    line = cmd.read_text() + " opd-gpt-read=1"
    if wake:
        line += " opd-active=1"
    image, entry = native.map_kernel(binary.read_bytes(), wake=wake)
    sys.path.insert(0, str(native.UDIR / "scripts"))
    from unixnu import ramdisk
    require(OUT in folder.resolve().parents, "output must be below storage-read")
    folder.mkdir()
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        plain, packed, restored = (Path(tmp) / n for n in ("image", "packed", "restored"))
        plain.write_bytes(image)
        ramdisk.encode(plain, packed, native.EDK)
        ramdisk.decode(packed, restored, native.EDK)
        require(restored.read_bytes() == image, "compression round trip")
        vm = folder / "virtual"
        native.link_app(vm, True, packed, virt, image, entry, line, sha, gpt_reader=True)
        with tempfile.TemporaryDirectory(prefix="opd-") as sock:
            symbols, reason = simulate.trace_kernel(
                binary, vm / "esp", vm, Path(sock),
                ["_opd2511_check_gpt", "_opd_ufs_scsi", "_opd_ufs_ensure_ready_locked"])
        trace = (vm / "trace.log").read_text()
        gpt = symbols.pop("_opd2511_check_gpt")
        require(trace.count(f" PC={gpt:016x} ") == 1, "did not reach storage checkpoint")
        simulate.verify_trace(symbols, trace, reason)
        require(check(binary, wake, link) == sha, "kernel changed")
        report = native.link_app(folder / "device", False, packed, board, image, entry,
                                 line, sha, gpt_reader=True)
        report.update(simulated="checkpoint and guest reset, no UFS emulation", hardware_tested=False,
                      allow_active_request=wake, query_tx_lane=link)
        (folder / "result.json").write_text(json.dumps(report, indent=2))
        return report


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["build", "pack"])
    parser.add_argument("--out", type=Path)
    parser.add_argument("--wake", action="store_true", help="allow one UFS ACTIVE power request")
    parser.add_argument("--link", action="store_true", help="check TX link state before wake")
    args = parser.parse_args()
    wake = args.wake or args.link
    base = OUT / "link" if args.link else OUT / "wake" if wake else OUT
    binary = base / RELATIVE_KERNEL
    if args.action == "build":
        kernel(base, wake, args.link)
        print(check(binary, wake, args.link))
    else:
        print(json.dumps(pack((args.out or base / "probe").resolve(), binary, wake, args.link), indent=2))
