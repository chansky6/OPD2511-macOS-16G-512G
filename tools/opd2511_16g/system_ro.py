"""Build the separate macOS read-only UFS driver with ephemeral Data."""
import argparse
import hashlib
import json
import os
import plistlib
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

from gpu_only import CACHED_MODES, CONVERT_MODES, GPU_MODES, PACED_MODES
from prepare import require
import build
import board_io
import dma_map
import gmu_abi
import handoff
import native
import rehearsal
import root_image
import runtime_layout
import simulate
import storage_read

BASE = storage_read.OUT / "system-display"
KERNEL = BASE / storage_read.RELATIVE_KERNEL
MONITORED = storage_read.OUT / "system-gpu-abi"
IDLE_PANEL = storage_read.OUT / "system-idle-panel"
PERFORMANCE = storage_read.OUT / "system-performance"
INPUT_MONITOR = storage_read.OUT / "system-input"
GPU_ONLY = storage_read.OUT / "system-gpu-only"
GPU_PACED = storage_read.OUT / "system-gpu-paced"
BOARD = storage_read.OUT / "system-board"
LATE_PANEL = storage_read.OUT / "system-late-panel"
CONTROLS = storage_read.OUT / "system-controls"
INTERACTIVE = storage_read.OUT / "system-interactive"
TRACE = storage_read.OUT / "system-trace"
POOLS = storage_read.OUT / "system-pools"
CANCEL = storage_read.OUT / "system-cancel"
STAGED = storage_read.OUT / "system-staged"
QUEUE_DIRS = {"io-trace": TRACE, "io-guard": CANCEL, "io-pools": POOLS,
              "io-fit": POOLS, "io-stage": STAGED, "io-session": storage_read.OUT / "system-session",
              "io-peach": storage_read.OUT / "system-peach",
              **dict.fromkeys(board_io.DATA_MODES, storage_read.OUT / "system-data"),
              "io-reason": storage_read.OUT / "system-reason"}
TOUCH_MODES = ("touch", "touch-debug", *GPU_MODES)
PERFORMANCE_MODES = ("smp", "gpu", *TOUCH_MODES)
DISPLAY_ARGS = (
    "offline-mobile-graphics-load=1 offline-legacy-register=1 offline-legacy-gop=1 "
    "offline-legacy-phase=4 offline-legacy-pm=1 offline-legacy-validate=1 "
    "offline-legacy-transfer=1 offline-legacy-cpu-present=1 offline-legacy-unit-scale=2 "
    "dpu-direct=0 fb-gpu=0 ethernet=1 soft-gpu=1"
)


def check_adreno(*, paced=False):
    """Check the OPD2511 DT reservation and the pinned desktop addon's Metal plugin."""
    root_image.runtime()
    dma_map.reserved_fdt()
    gpu = "/soc/qcom,kgsl-3d0@3d00000"
    region = "/reserved-memory/gpu_microcode_region@9959a000"

    def cells(node, key):
        raw = subprocess.check_output(["fdtget", "-tx", dma_map.FDT, node, key], text=True)
        return [int(s, 16) for s in raw.split()]

    require(cells(gpu, "qcom,chipid") == [0x44050a01] and
            cells(region, "reg") == [0, 0x9959a000, 0, 0x2000] and
            cells(region, "phandle") == cells(gpu + "/zap-shader", "memory-region") and
            "no-map" in subprocess.check_output(["fdtget", "-p", dma_map.FDT, region],
                                               text=True).split(), "wrong GPU reservation")
    data = (build.INPUTS / "phase7-runtime/desktop-addon.bin").read_bytes()
    start = 24
    prefix = b"GPUBundles/NativeAdrenoMetal.bundle/Contents/"
    entries = {}
    for _ in range(struct.unpack_from("<I", data, 8)[0]):
        n, mode, size, length = struct.unpack_from("<IIQQ", data, start)
        start += 24
        require(1 < n <= 160 and start + n <= len(data) and not data[start+n-1], "addon path")
        name = data[start:start+n-1]
        start += (n+7) & ~7
        require(start + length <= len(data), "short addon")
        if name in (prefix+b"Info.plist", prefix+b"MacOS/NativeAdrenoMetal"):
            require(name not in entries and size <= 32 << 20, "duplicated or oversized Metal file")
            raw = zlib.decompress(data[start:start+length])
            require(len(raw) == size, "wrong Metal file size")
            entries[name] = (mode, raw)
        start += (length+7) & ~7
    require(start == len(data) and len(entries) == 2, "missing Metal plugin")
    metadata = plistlib.loads(entries[prefix+b"Info.plist"][1])
    mode, binary = entries[prefix+b"MacOS/NativeAdrenoMetal"]
    digest = hashlib.sha256(binary).hexdigest()
    require(metadata["CFBundleExecutable"] == "NativeAdrenoMetal" and
            metadata["NSPrincipalClass"] == "NativeAdrenoMetalDevice" and mode == 0o755 and
            struct.unpack_from("<4I", binary) == (0xfeedfacf, 0x100000c, 0x80000002, 8) and
            digest == "8c21a602e386da0eb738e83fb8553af51bc5e6012db28a8d1c4478ff0d78e4c9",
            "wrong arm64e Metal plugin")
    if paced:
        require(all(flag in binary for flag in (b"ca-triple-buffer=1", b"ca-free-wakeup=1",
                                                b"nm-gop-scanout", b"fb-gpu")),
                "Metal plugin lacks GPU frame pacing")
    return dict(plugin=metadata["CFBundleExecutable"], sha256=digest, chip="44050a01",
                region=[0x9959a000, 8192], hardware_tested=False)


def check_touch(kernel):
    """Match this tablet's no-flash SPI controller to the existing SMP kernel."""
    wrapper = "/soc/qcom,qupv3_4_geni_se@1ac0000"
    spi = wrapper + "/spi@1a80000"
    panel = spi + "/nt36536@0"

    def read(fmt, *args):
        return subprocess.check_output(["fdtget", "-t" + fmt, dma_map.FDT, *args], text=True)

    # The device tree itself and the vendor image are pinned by check_adreno and verify.
    require(read("s", spi, "status", spi, "compatible", panel, "status", panel, "compatible")
            .splitlines() == ["ok", "qcom,spi-geni", "ok", "novatek,nf_nt36536"],
            "wrong touch controller")
    lines = read("u", wrapper, "reg", spi, "reg", spi, "interrupts", panel, "reg",
                 panel, "spi-max-frequency", panel, "irq-gpio", panel, "cs-gpio",
                 panel, "touchpanel,display-coords", panel, "touchpanel,panel-coords")
    require([list(map(int, row.split())) for row in lines.splitlines()] == [
        [0, 0x1ac0000, 0, 0x2000], [0x1a80000, 0x4000], [0, 0x358, 4], [0],
        [12000000], [0x30, 158, 0x2002], [0x30, 51, 0], [2400, 3392], [24000, 33920]],
        "wrong SPI wiring or touch axes")
    image = (build.INPUTS / "touch-fw/FW_NT36536_HUAXING.img").read_bytes()[0x50:]
    firmware = bytes(map(int, read("bu", panel, "firmware-data-0").split()))
    # The vendor container has another 128 bytes after the DT payload.
    require(len(firmware) == 258048 and image[:-128] == firmware, "wrong panel firmware")
    data = kernel.read_bytes()
    require(data.count(image + struct.pack("<I", len(image))) == 1, "wrong embedded touch firmware")
    symbols = subprocess.check_output(["llvm-nm", "--defined-only", kernel], text=True)
    require(all(key in data for key in (b"offline-hid-input", b"touch-hid", b"displayUUID",
                                        b"DigitizerCollectionDispatch", b"kUSBContainerID")) and
            all(sym in symbols for sym in ("_iceland_hid_probe", "_iceland_touch_probe",
                 "_native_hid_input_allocate", "_native_touch_set_sink", "_native_touch_hid_reports",
                 "_nvt_download_firmware_nt36536", "_nvt_read_coords_nt36536")),
            "missing integrated digitizer")
    return dict(controller="NT36536", coords=[24000, 33920], firmware_bytes=len(firmware),
                stage=4, hid="combined")


def verify_input_monitor(kernel):
    data = kernel.read_bytes()
    require(all(s in data for s in (b"opd-input", b"TOUCH %u RAW %u HID %u/%d", b"DOCK %u/%u FRAME %u",
                                    b"_opd2511_touch_step", b"_opd2511_input_frame",
                                    b"_opd2511_input_overlay")), "missing input monitor")


def display_mode(adreno, monitor, extended, idle, session):
    require(not session or not (extended or idle), "select only one duration")
    require(not idle or extended, "idle panel requires extended Adreno run")
    require(not (session or extended) or (adreno and monitor), "requires monitored Adreno")
    return idle or session, 900 if session else 420 if extended else 180


def display_args(base, adreno, *, monitor=False, extended=False, idle=False, session=False):
    panel, timeout = display_mode(adreno, monitor, extended, idle, session)
    words = (base + " opd-gpt-read=1 opd-active=1 opd-root-ro=1 data-persist=0"
             f" opd2513-auto-reboot={timeout} acm_fastsim=1 apfs-boot-shim=1 cs-lazy=1 " + DISPLAY_ARGS).split()
    if adreno:
        for old, new in [("iceland-gpu=0", "iceland-gpu=11"), ("gpu-metal=0", "gpu-metal=1"),
                         ("soft-gpu=1", "soft-gpu=0")]:
            require(words.count(old) == 1, "wrong base GPU selection")
            words[words.index(old)] = new
        # HFI level 9 is 500 MHz. Keep direct DPU access and charging overrides off.
        words += ["gpu-addon=1", "gpu-bundle-system=1", "iceland-gpu-perf=9",
                  "iceland-gpu-pool=512", "gpu-owned-coherent=1"]
    if monitor:
        require("smp=0" in words and not any(w.partition("=")[0] == "dpu-scanout" for w in words),
                "monitor requires uniprocessor GOP")
        words.append("opd-screen=1")
    if panel:
        words += ["opd-idle=1", "vsync=60", "gop-hw-vblank=0"]
    keys = {w.partition("=")[0] for w in words}
    require(len(keys) == len(words) and "data-reset" not in keys and "svooc=0" in words and
            len((native.SYSTEM_PREFIX+" ".join(words)).encode()) < 1024, "unexpected boot arguments")
    return " ".join(words)


def performance_args(base, mode):
    """Keep the eight-core desktop as the base for two independent options."""
    require(mode in PERFORMANCE_MODES, "invalid performance profile")
    words = display_args(base, True, monitor=True, session=True).split()
    require(not any(w.startswith(("armcpu-", "early-retire=", "smp-gic=", "touch-", "touch=",
                                  "ca-triple-buffer=", "ca-free-wakeup=", "offline-legacy-retire=",
                                  "offline-hid-input=", "opd-input=", "opgm=")) for w in words),
            "unexpected SMP, presentation or touch overrides")
    words[words.index("smp=0")] = "smp=1"
    words += ["armcpu-spi-ipi=1", "armcpu-self-ipi=1"]
    if mode == "gpu" or mode in GPU_MODES:
        words[words.index("fb-gpu=0")] = "fb-gpu=1"
        # A client must acknowledge the copy before a swap can retire.
        words.append("early-retire=0")
    if mode in GPU_MODES:
        words[words.index("offline-legacy-cpu-present=1")] = "offline-legacy-cpu-present=0"
        words[words.index("opd-idle=1")] = "opd-idle=0"
    if mode in TOUCH_MODES:
        words += ["offline-hid-input=1", "touch-hid=1", "touch=4"]
        if mode == "touch-debug":
            words.append("opd-input=1")
        if mode in PACED_MODES:
            words += ["ca-triple-buffer=1", "ca-free-wakeup=1"]
        if mode in board_io.METER_MODES:
            words.append("opgm=1")
    if mode in board_io.MODES:
        words = board_io.configure(words, mode)
    require(len((native.SYSTEM_PREFIX+" ".join(words)).encode()) < 1024, "performance arguments exceed kernel buffer")
    return " ".join(words)


def packed_gpt(target):
    # Every block of this 32-entry GPT ends in 2 KiB of zeros. The kernel
    # compares the prefix, then verifies every omitted byte is still zero.
    require(all(len(b) == 4096 and b[2048:] == bytes(2048) for b in target.values()),
            "nonzero GPT padding")
    return b"".join(target[i][:2048] for i in sorted(target))


def verify(binary, *, monitor=False, idle=False, performance=False, interactive=False, trace_queue=False,
           pools=False, cancel_guard=False, session_status=False, peach_radio=False, ram_data=False,
           reset_notice=False):
    require(not reset_notice or ram_data, "reset notices require the Data counter kernel")
    require(not ram_data or peach_radio, "RAM Data trial requires the WCN7860 desktop")
    require(not peach_radio or session_status, "Peach requires session status")
    require(not session_status or (pools and cancel_guard), "session status requires staged radio")
    require(not cancel_guard or trace_queue, "guarded queue requires retries")
    require(not pools or trace_queue, "split DMA needs queue counters")
    require(not trace_queue or interactive, "queue diagnostics require the survey kernel")
    if interactive:
        expected = board_io.TRACE_KERNEL if trace_queue else board_io.INTERACTIVE_KERNEL
        if cancel_guard:
            expected = board_io.CANCEL_KERNEL
        if pools:
            expected = board_io.STAGE_KERNEL if cancel_guard else board_io.POOL_KERNEL
            if session_status:
                expected = board_io.PEACH_KERNEL if peach_radio else board_io.SESSION_KERNEL
                if ram_data:
                    expected = board_io.REASON_KERNEL if reset_notice else board_io.DATA_KERNEL
        require(performance and build.digest(binary) == expected,
                "unverified survey kernel")
    profile = build.verify_kernel(binary, gpt_reader=True, readonly_root=True)
    data = binary.read_bytes()
    require(b"OPD2511-QEMU-ONLY" not in data, "simulator storage cannot run on hardware")
    require(b"OPD2511: volatile Data 64 GiB, RAM only" in data,
            "missing large Data disk RAM write support")
    require((b"RESET XNU PANIC" in data) == reset_notice, "wrong reset notice kernel")
    require((b"OPD2511: reclaimable RAM Data, limit 2048 MiB" in data) == ram_data,
            "wrong RAM Data version")
    require(all(mark in data for mark in (b"XNU PANIC", b"LAUNCHD LOADED", b"DATA READY",
                                          b"CRITICAL EXIT", b"_opd2511_boot_panel")),
            "missing failure panel")
    _, target = rehearsal.verified_layouts()
    require(data.count(packed_gpt(target)) == 1,
            "kernel not bound to the rehearsed GPT")
    require(data.count(root_image.layout(root_image.local_volumes())[0]) == 1,
            "wrong root header")
    symbols = subprocess.check_output(["llvm-nm", "--defined-only", binary], text=True)
    sections = subprocess.check_output(["llvm-nm", "-m", "--defined-only", binary], text=True)
    require(any("(__DATA_CONST,__const)" in line and line.endswith(" _unixnu_kernel_stack_shift")
                for line in sections.splitlines()), "missing boot-time stack alignment")
    require("_opd_ufs_write10" not in symbols and "_opd_ufs_flush" not in symbols and
            "_opd_ufs_unixnu_read" in symbols and "_opd2511_check_gpt" in symbols,
            "unexpected UFS code")
    require(profile["ufs_rejected"] == ["write","sync"], "write gate")
    if monitor:
        require(b"OPD2511 / GRAPHICS" in data and b"WINDOWSERVER %u" in data and
                b"opd-screen" in data and all(s in symbols for s in
                ("_opd2511_screen_row", "_opd2511_gpu_state", "_opd2511_gui_proc",
                 "_boot_progress_pulse_anchor", "_boot_progress_prepare_scanout")),
                "missing graphics monitor")
    if idle:
        label = b"RAM %.4s+%.3s" if interactive else b"LOGIN %u/%u"
        require(monitor and b"opd-idle" in data and label in data
                and "_opd2511_idle_start" in symbols and "_opd2511_idle_end" in symbols,
                "missing idle panel")
    if performance:
        require(idle and b"GRAPHICS  CPU %u" in data and b"GPU COPY %u/%u" in data
                and all(sym in symbols for sym in ("_processor_avail_count", "_armcpu_smp_requested",
                    "_armcpu_smp_psci_rc", "_native_gop_gpu_offers", "_native_gop_gpu_completions",
                    "_native_gop_gpu_failures", "_native_gop_gpu_abandoned")),
                "missing performance panel")
    return dict(profile, writes=False, ephemeral_data=True)


def verify_profile(kernel, mode, *, monitor, panel):
    return verify(kernel, monitor=monitor, idle=panel, performance=bool(mode),
                  interactive=mode in (*board_io.INTERACTIVE_MODES, *board_io.SPLIT_RADIO),
                  trace_queue=mode in board_io.QUEUE_MODES, pools=mode in board_io.SPLIT_RADIO,
                  cancel_guard=mode in board_io.CANCEL_MODES, session_status=mode in board_io.SESSION_RADIO,
                  peach_radio=mode in board_io.PEACH_MODES, ram_data=mode in board_io.DATA_MODES,
                  reset_notice=mode == "io-reason")


def pins():
    old, new = rehearsal.verified_layouts()
    require(sorted(old) == list(range(6)) + list(range(124444667,124444672)), "wrong UFS geometry")
    folder = root_image.OUT / "shngroot"
    expected = root_image.layout(root_image.local_volumes())[0]
    with (folder/"root.img").open("rb") as f:
        header = f.read(4096)
    require(header == expected and hashlib.sha256(header).hexdigest() ==
            "c807f8a9c790c13bfd60d8dbaf7000222c74aa9dedc94d772c8990e9f0773ea7",
            "wrong SHNGROOT header")
    arrays = {"opd2511_target": packed_gpt(new),
              "opd2511_manifest": header}
    text = ""
    for name, data in arrays.items():
        text += f"static const uint8_t {name}[{len(data)}] = {{\n"
        for i in range(0, len(data), 64):
            text += ",".join(str(b) for b in data[i:i+64])+",\n"
        text += "};\n"
    return text


def pack(*, adreno=False, monitor=False, extended=False, idle=False, session=False, mode=None):
    if mode is not None:
        require(mode in PERFORMANCE_MODES and not any((adreno, monitor, extended, idle, session)),
                "select only one performance profile")
        adreno = monitor = session = True
    panel, timeout = display_mode(adreno, monitor, extended, idle, session)
    graphics = check_adreno(paced=mode in PACED_MODES) if adreno else None
    base = PERFORMANCE if mode else IDLE_PANEL if panel else MONITORED if monitor else BASE
    if mode == "touch-debug":
        base = INPUT_MONITOR
    if mode in GPU_MODES:
        base = GPU_PACED if mode in PACED_MODES else GPU_ONLY
    board_mode = mode if mode in board_io.BOARD_MODES else None
    if board_mode:
        base = LATE_PANEL if mode in board_io.LATE_MODES else BOARD
        if mode in board_io.CONTROL_MODES:
            base = INTERACTIVE if mode in board_io.INTERACTIVE_MODES else CONTROLS
        if mode in board_io.QUEUE_MODES:
            base = QUEUE_DIRS[mode]
        import board_firmware
        board_firmware.check_kernel(base / storage_read.RELATIVE_KERNEL, board_mode)
    kernel = base / storage_read.RELATIVE_KERNEL
    verify_profile(kernel, mode, monitor=monitor, panel=panel)
    touch = check_touch(kernel) if mode in TOUCH_MODES else None
    controls = board_io.inputs(kernel, mode) if mode in board_io.MODES else None
    if mode == "touch-debug":
        verify_input_monitor(kernel)
    if mode in GPU_MODES:
        import gpu_only
        gpu_only.verify(base, kernel, paced=mode in PACED_MODES, retry=mode in board_io.QUEUE_MODES,
                        cancel_guard=mode in board_io.CANCEL_MODES)
    if adreno and monitor:
        require(gmu_abi.exercise(base) == b"BRK", "Adreno GMU callback failed")
    sha = build.digest(kernel)
    image, entry = native.map_kernel(kernel.read_bytes(), wake=True, system=True)
    dest = base / ("adreno" if adreno else "candidate")
    if timeout != 180:
        dest = base / f"adreno-{timeout}"
    if mode:
        dest = base / mode
    require(not dest.exists(), "existing output")
    with tempfile.TemporaryDirectory(dir=base) as directory:
        tmp = Path(directory)
        bundle = tmp / "bundle"
        bundle.mkdir()
        layout = runtime_layout.stage(kernel, bundle / "runtime", system=True,
                                      boot_cpu_only=monitor and not mode,
                                      gpu_convert=mode in CONVERT_MODES,
                                      gpu_cached=mode in CACHED_MODES, board_mode=board_mode)
        if mode in CONVERT_MODES:
            import metal_scanout
            graphics["sha256"] = metal_scanout.PLUGIN_SHA
            if mode in CACHED_MODES:
                graphics.update(sha256=metal_scanout.CACHED_SHA, source_cache=4, meter=mode in board_io.METER_MODES)
            graphics["scanout_formats"] = ["BGRX8888", "RGBA16F_LINEAR", "RGBA16F_ENCODED"]
        data = (bundle / "runtime/payload.bin").read_bytes()
        n = layout["tree_bytes"]
        require(16384 < n <= 32768 and not len(data)%16384, "wrong ADT size")
        require(layout["tree_address"] == native.BASE + len(image) + 16384, "wrong ADT base")
        stream = image + bytes(3*16384) + data[32768:]
        require(len(stream)+(96<<20) == layout["head_bytes"], "wrong top of kernel")
        for record in layout["mappings"]:
            offset = record["address"]-native.BASE
            chunk = stream[offset:offset+record["size"]]
            require(hashlib.sha256(chunk).hexdigest() == record["sha256"], "wrong staged data")
        sys.path.insert(0, str(native.UDIR/"scripts"))
        from unixnu import ramdisk
        plain, packed, restored = (tmp / name for name in ("stream","packed","restored"))
        plain.write_bytes(stream)
        if board_io.compression(mode) == "lzma":
            import lzma
            raw = lzma.compress(stream, format=lzma.FORMAT_ALONE, preset=6)
            packed.write_bytes(raw[:5]+struct.pack("<Q", len(stream))+raw[13:])
            restored.write_bytes(lzma.decompress(packed.read_bytes(), format=lzma.FORMAT_ALONE))
        else:
            ramdisk.encode(plain, packed, native.EDK)
            ramdisk.decode(packed, restored, native.EDK)
        require(restored.read_bytes() == stream, "bad compressed payload")
        cmd = build.OUT/"efi-inputs/args.txt"
        require(build.digest(cmd) == "2cfa2525776bf01df7349a770506242a10d568e4456a9342cd98b55bb9cfd290",
                "unrecognized arguments")
        args = (performance_args(cmd.read_text(), mode) if mode else
                display_args(cmd.read_text(), adreno, monitor=monitor, extended=extended,
                             idle=idle, session=session))
        if mode:
            handoff.check_smp_tree(data[:n])
        elif monitor:
            require(data[:n].count(b"running\x00") == 1 and b"waiting\x00" not in data[:n]
                    and b"cpu0\x00" in data[:n] and b"cpu1\x00" not in data[:n],
                    "unexpected CPU topology")
        dt = bundle / "device.adt"
        dt.write_bytes(data[:n])
        virt = bundle / "virtual.adt"
        virt.write_bytes(simulate.virtual_smp_adt(data[:n]) if mode else simulate.virtual_adt(data[:n]))
        vm = bundle / "virtual"
        # virt has working SGIs and lacks the high numbered SPIs used by the tablet.
        virtual_args = args.replace(" armcpu-spi-ipi=1", "") if mode else args
        native.link_app(vm, True, packed, virt, stream, entry, virtual_args, sha, gpt_reader=True, system=layout)
        with tempfile.TemporaryDirectory(prefix="opd-") as sockets:
            symbols, reason = simulate.trace_kernel(
                kernel, vm / "esp", vm, Path(sockets), ["_opd2511_check_gpt", "_opd_ufs_scsi"],
                smp=bool(mode))
        trace = (vm/"trace.log").read_text()
        gate = symbols.pop("_opd2511_check_gpt")
        require(f" PC={gate:016x} " in trace, "no partition guard")
        simulate.verify_trace(symbols, trace, reason)
        report = native.link_app(bundle/"device", False, packed, dt, stream, entry, args, sha,
                                 gpt_reader=True, system=layout)
        report.update(simulated_no_volume_reset=True, macos_boot_verified=False,
                      ram_data_limit_bytes=board_io.data_limit(mode), boot_panel=True,
                      stack_guard_alignment=True, framebuffer="GOP CPU")
        if adreno:
            report["adreno"] = graphics
        if monitor:
            report.update(graphics_monitor=True, boot_cpus=8 if mode else 1)
            report["auto_reboot_s"] = timeout
            if adreno:
                report["gmu_callback_verified"] = True
        if panel:
            report.update(idle_panel=True, software_vsync_hz=60, hardware_vblank=False)
        if mode:
            copy = mode == "gpu" or mode in GPU_MODES
            report.update(performance=mode, gpu_copy=copy, cpu_fallback=mode not in GPU_MODES,
                          spi_ipi=True, direct_scanout=False, early_retire=False if copy else None)
            if mode == "gpu":
                report["framebuffer"] = "GOP GPU with CPU fallback"
            if mode in GPU_MODES:
                report.update(framebuffer="GOP GPU only", idle_panel=False, gpu_watchdog=True)
            if mode in PACED_MODES:
                report.update(ca_pacing=True, stop_screen=True)
            if controls:
                report["controls"] = controls
            if touch:
                report["touch"] = touch
            if mode == "touch-debug":
                report["input_monitor"] = True
        (bundle/"report.json").write_text(json.dumps(report, indent=2))
        bundle.rename(dest)
        return report


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    performance_actions = ["pack-" + name for name in PERFORMANCE_MODES]
    parser.add_argument("action", choices=["build", "verify", "pack", "pack-adreno", *performance_actions])
    parser.add_argument("--monitor", action="store_true", help="separate GOP graphics diagnostic build")
    parser.add_argument("--idle", action="store_true", help="show graphics counts on a stalled dark screen")
    parser.add_argument("--extended", action="store_true", help="420-second monitored Adreno run")
    parser.add_argument("--session", action="store_true", help="900-second run with the idle panel kernel")
    parser.add_argument("--performance", action="store_true", help="separate SMP and GPU monitoring kernel")
    parser.add_argument("--input-monitor", action="store_true", help="separate SMP kernel with touch diagnostics")
    parser.add_argument("--gpu-only", action="store_true", help="dedicated GPU-only kernel without CPU fallback")
    parser.add_argument("--gpu-paced", action="store_true", help="GPU-only with Core Animation pacing")
    parser.add_argument("--board", action="store_true", help="paced GPU kernel with board controls")
    parser.add_argument("--late-panel", action="store_true", help="board kernel with deferred KTZ8869 control")
    parser.add_argument("--controls", action="store_true", help="timed lock, verified brightness and Wi-Fi readiness")
    parser.add_argument("--interactive", action="store_true", help="touch-armed backlight and passive EFI survey")
    parser.add_argument("--trace-queue", action="store_true", help="retry pending GPU offers and show idle counters")
    parser.add_argument("--cancel-guard", action="store_true", help="clear the GPU wait flag on primary display cancellation")
    parser.add_argument("--pools", action="store_true", help="three separately reserved Wi-Fi DMA pools")
    parser.add_argument("--staged-radio", action="store_true", help="defer Wi-Fi until a desktop gesture, enable status on demand")
    parser.add_argument("--session-status", action="store_true", help="staged radio with login and Data counters")
    parser.add_argument("--peach", action="store_true", help="gesture-gated WCN7860 hw2.0 and QDSS configuration")
    parser.add_argument("--ram-data", action="store_true", help="shared reclaimable Data kernel for io-data and io-reclaim")
    parser.add_argument("--reset-notice", action="store_true", help="report reset path after desktop handoff")
    args = parser.parse_args()
    board_flags = (args.board, args.late_panel, args.controls, args.interactive,
                   args.trace_queue, args.cancel_guard, args.pools, args.staged_radio, args.session_status, args.peach,
                   args.ram_data, args.reset_notice)
    peripherals = any(board_flags)
    if args.input_monitor or args.gpu_only or args.gpu_paced or peripherals:
        choices = (args.performance, args.input_monitor, args.gpu_only, args.gpu_paced, *board_flags)
        if args.action not in ("build", "verify") or sum(choices) != 1:
            parser.error("select only one kernel for build or verify")
        args.ram_data |= args.reset_notice
        args.peach |= args.ram_data
        args.session_status |= args.peach
        args.staged_radio |= args.session_status
        args.pools |= args.staged_radio
        args.cancel_guard |= args.staged_radio
        args.trace_queue |= args.pools or args.cancel_guard
        args.interactive |= args.trace_queue
        args.performance = True
        args.gpu_paced |= peripherals
        args.gpu_only |= args.gpu_paced
    if args.action in performance_actions:
        if any((args.monitor, args.extended, args.session, args.idle, args.performance)):
            parser.error("use a single performance profile without modifiers")
        root_image.runtime()
        evidence = json.loads((storage_read.OUT/"link/probe/device/physical-result.json").read_text())
        require(evidence["gpt_read_by_xnu"] and evidence["matched"] == 30, "no hardware GPT check")
        print(json.dumps(pack(mode=args.action[5:]), indent=2))
        sys.exit(0)
    if args.performance:
        if args.action not in ("build", "verify") or args.monitor or args.extended or args.session or args.idle:
            parser.error("use build or verify --performance alone")
        args.monitor = args.idle = True
    if args.session and (args.extended or args.idle or not args.monitor or args.action != "pack-adreno"):
        parser.error("--session requires pack-adreno --monitor, without --idle or --extended")
    if args.idle and not args.monitor:
        parser.error("--idle requires --monitor")
    if args.extended and not (args.monitor and args.action == "pack-adreno"):
        parser.error("--extended requires pack-adreno --monitor")
    if args.idle and args.action.startswith("pack") and not args.extended:
        parser.error("packaging --idle requires pack-adreno --monitor --extended")
    evidence = json.loads((storage_read.OUT/"link/probe/device/physical-result.json").read_text())
    require(evidence["gpt_read_by_xnu"] and evidence["matched"] == 30, "no hardware GPT check")
    root_image.runtime()
    base = IDLE_PANEL if args.idle or args.session else MONITORED if args.monitor else BASE
    if args.performance:
        base = GPU_ONLY if args.gpu_only else INPUT_MONITOR if args.input_monitor else PERFORMANCE
        if args.gpu_paced:
            base = GPU_PACED
        if peripherals:
            base = CONTROLS if args.controls else LATE_PANEL if args.late_panel else BOARD
            if args.interactive:
                panel_mode = "io-trace" if args.trace_queue else "io-ready"
                if args.pools:
                    panel_mode = "io-stage" if args.staged_radio else "io-pools"
                    if args.session_status:
                        panel_mode = "io-peach" if args.peach else "io-session"
                        if args.ram_data:
                            panel_mode = "io-reason" if args.reset_notice else "io-data"
                elif args.cancel_guard:
                    panel_mode = "io-guard"
                base = QUEUE_DIRS.get(panel_mode, INTERACTIVE)
    if args.action == "build":
        storage_read.kernel(base, True, True, readonly_root=pins(), monitor=args.monitor, idle=args.idle,
                            performance=args.performance, input_monitor=args.input_monitor, strict_gpu=args.gpu_only,
                            gpu_paced=args.gpu_paced, peripherals=peripherals,
                            late_panel=args.late_panel or args.controls or args.interactive,
                            controls=args.controls or args.interactive, interactive=args.interactive,
                            trace_queue=args.trace_queue, pools=args.pools, cancel_guard=args.cancel_guard,
                            session_status=args.session_status, peach_radio=args.peach, ram_data=args.ram_data,
                            reset_notice=args.reset_notice)
    if peripherals:
        import board_firmware
        mode = "io-light" if args.controls else "io-late" if args.late_panel else "io-lock"
        if args.interactive:
            mode = panel_mode
        board_firmware.check_kernel(base / storage_read.RELATIVE_KERNEL, mode)
        board_io.inputs(base / storage_read.RELATIVE_KERNEL, mode)
    if args.gpu_only:
        import gpu_only
        gpu_only.verify(base, base / storage_read.RELATIVE_KERNEL, paced=args.gpu_paced,
                        retry=args.trace_queue, cancel_guard=args.cancel_guard)
        check_touch(base / storage_read.RELATIVE_KERNEL)
    if args.input_monitor:
        verify_input_monitor(base / storage_read.RELATIVE_KERNEL)
        check_touch(base / storage_read.RELATIVE_KERNEL)
    print(json.dumps(verify(base / storage_read.RELATIVE_KERNEL, monitor=args.monitor,
                            idle=args.idle or args.session, performance=args.performance,
                            interactive=args.interactive, trace_queue=args.trace_queue, pools=args.pools,
                            cancel_guard=args.cancel_guard, session_status=args.session_status,
                            peach_radio=args.peach, ram_data=args.ram_data,
                            reset_notice=args.reset_notice), indent=2))
    if args.action in ("pack", "pack-adreno"):
        print(json.dumps(pack(adreno=args.action == "pack-adreno", monitor=args.monitor,
                              extended=args.extended, idle=args.idle, session=args.session), indent=2))
