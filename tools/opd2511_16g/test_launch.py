import unittest
from unittest.mock import patch

import launch


class LaunchTests(unittest.TestCase):
    def test_fastboot_accepts_verified_usb_paths_and_rejects_ambiguous_targets(self):
        row = "0000000000000000    fastboot usb:2097152X\n"
        with patch("subprocess.check_output") as devices:
            for port in ("1048576X", "2097152X", "17825792X", "18874368X"):
                devices.return_value = row.replace("2097152X", port)
                self.assertEqual(launch.transport(), "usb:" + port)
            for bad in (row + row, "", row.replace("2097152X", "2097153X"),
                        row.replace("0000000000000000", "other"), row.replace("fastboot", "device")):
                devices.return_value = bad
                with self.assertRaises(ValueError):
                    launch.transport()

    def test_bootloader_request_needs_the_recorded_coloros_device_and_slot(self):
        props = {"ro.product.model": "OPD2511", "ro.product.device": "OP6546L1",
                 "ro.soc.model": "SM8850P", "ro.build.display.id": "OPD2511_16.0.10.500(CN01)",
                 "ro.boot.slot_suffix": "_a", "sys.boot_completed": "1"}
        connected = "List of devices attached\nfixture1\tdevice\n"
        self.assertEqual(launch.bootloader_command("fixture1", connected, props),
                         ["adb", "-s", "fixture1", "reboot", "bootloader"])
        for devices in ["", connected.replace("fixture1", "unrelated"),
                        connected + "other\tdevice\n", connected.replace("\tdevice", "\tunauthorized")]:
            with self.assertRaises(ValueError):
                launch.bootloader_command("fixture1", devices, props)
        for key in props:
            with self.assertRaises(ValueError):
                launch.bootloader_command("fixture1", connected, {**props, key: ""})

    def test_only_verified_ram_data_packages_can_start(self):
        first = launch.ROOT / "out/opd2511-storage-read/system/candidate"
        self.assertNotEqual(launch.PACKAGE, first)
        report = dict(temporary=launch.SHA, simulated_no_volume_reset=True,
                      storage="read-only SHNGROOT", temporary_data=True,
                      flash_ready=False, write_target=None, emulation=False,
                      ram_data_limit_bytes=1 << 30, boot_panel=True,
                      stack_guard_alignment=True, framebuffer="GOP CPU")
        launch.check_package(report)
        with self.assertRaises(ValueError):
            launch.check_package(report, adreno=True)
        graphics = dict(report, temporary=launch.ADRENO_SHA,
                        graphics_monitor=True, boot_cpus=1, gmu_callback_verified=True,
                        kernel="9c38255443901051c43290744a743d1cb697a1437baf2bd252e9476de7a3e205",
                        adreno={"chip": "44050a01", "region": [0x9959a000, 8192],
                                "plugin": "NativeAdrenoMetal", "hardware_tested": False,
                                "sha256": "8c21a602e386da0eb738e83fb8553af51bc5e6012db28a8d1c4478ff0d78e4c9"})
        launch.check_package(graphics, adreno=True)
        extended = dict(graphics, temporary=launch.EXTENDED_SHA, auto_reboot_s=420)
        launch.check_package(extended, adreno=True, extended=True)
        idle = dict(extended, temporary=launch.IDLE_SHA, kernel=launch.IDLE_KERNEL,
                    idle_panel=True, software_vsync_hz=60, hardware_vblank=False)
        launch.check_package(idle, adreno=True, extended=True, idle=True)
        session = dict(idle, temporary=launch.SESSION_SHA, auto_reboot_s=900)
        launch.check_package(session, adreno=True, session=True)
        smp = dict(session, kernel=launch.PERF_KERNEL, temporary=launch.PERF_SHA["smp"],
                   boot_cpus=8, performance="smp", spi_ipi=True, gpu_copy=False,
                   cpu_fallback=True, direct_scanout=False, early_retire=None)
        accelerated = dict(smp, temporary=launch.PERF_SHA["gpu"], gpu_copy=True,
                           performance="gpu", early_retire=False, framebuffer="GOP GPU with CPU fallback")
        touch = dict(smp, temporary=launch.PERF_SHA["touch"], performance="touch",
                     touch={"controller":"NT36536", "coords":[24000, 33920],
                            "firmware_bytes":258048, "stage":4, "hid":"combined"})
        for bad in (None, {**touch["touch"], "stage": 3}, {**touch["touch"], "hid": "split"},
                    {**touch["touch"], "coords": [33920, 24000]}):
            with self.assertRaises(ValueError):
                launch.check_package(dict(touch, touch=bad), adreno=True, performance="touch")
        with self.assertRaises(ValueError):
            launch.check_package(dict(smp, touch=touch["touch"]), adreno=True, performance="smp")
        debug = dict(touch, input_monitor=True, performance="touch-debug",
                     temporary=launch.PERF_SHA["touch-debug"], kernel=launch.INPUT_KERNEL)
        self.assertNotEqual(launch.INPUT_KERNEL, launch.PERF_KERNEL)
        for packet in (dict(debug, input_monitor=False), dict(debug, kernel=launch.PERF_KERNEL),
                       dict(debug, temporary=touch["temporary"]), dict(debug, gpu_copy=True)):
            with self.assertRaises(ValueError):
                launch.check_package(packet, adreno=True, performance="touch-debug")
        with self.assertRaises(ValueError):
            launch.check_package(dict(touch, input_monitor=True), adreno=True, performance="touch")
        strict = dict(touch, performance="gpu-only", temporary=launch.PERF_SHA["gpu-only"],
                      kernel=launch.GPU_ONLY_KERNEL, gpu_copy=True, gpu_watchdog=True,
                      early_retire=False, framebuffer="GOP GPU only", cpu_fallback=False, idle_panel=False)
        launch.check_package(strict, adreno=True, performance="gpu-only")
        paced = dict(strict, performance="gpu-paced", temporary=launch.PERF_SHA["gpu-paced"],
                     kernel=launch.PACED_KERNEL, ca_pacing=True, stop_screen=True)
        launch.check_package(paced, adreno=True, performance="gpu-paced")
        import metal_scanout
        converted = dict(paced, performance="gpu-convert", temporary=launch.PERF_SHA["gpu-convert"],
                         adreno=dict(paced["adreno"], sha256=metal_scanout.PLUGIN_SHA,
                                     scanout_formats=["BGRX8888", "RGBA16F_LINEAR", "RGBA16F_ENCODED"]))
        launch.check_package(converted, adreno=True, performance="gpu-convert")
        meter = dict(converted, performance="gpu-meter", temporary=launch.PERF_SHA["gpu-meter"],
                     adreno=dict(converted["adreno"], sha256=metal_scanout.CACHED_SHA,
                                 source_cache=4, meter=True))
        launch.check_package(meter, adreno=True, performance="gpu-meter")
        clean = dict(meter, performance="gpu-cache", temporary=launch.PERF_SHA["gpu-cache"],
                     adreno=dict(meter["adreno"], meter=False))
        launch.check_package(clean, adreno=True, performance="gpu-cache")
        import board_io
        keys = dict(clean, performance="io-keys", temporary=launch.PERF_SHA["io-keys"],
                    controls=board_io.BUTTONS)
        launch.check_package(keys, adreno=True, performance="io-keys")
        buttons = dict(meter, performance="io-buttons", temporary=launch.PERF_SHA["io-buttons"],
                       controls=board_io.profile("io-buttons"))
        launch.check_package(buttons, adreno=True, performance="io-buttons")
        for name, address, compression in (
            ("io-lock", None, "efi"), ("io-panel", None, "efi"), ("io-late", None, "efi"),
            ("io-audio", [0xac000000, 0x10000], "lzma"),
            ("io-wifi", [0xb0000000, 0x8000000], "efi"),
            ("io-live", [0xb0000000, 0x8000000], "efi"),
            ("io-press", None, "efi"), ("io-light", None, "efi"),
            ("io-radio", [0xb0000000, 0x8000000], "efi"),
            ("io-combo", [0xb0000000, 0x8000000], "efi"),
            ("io-ready", None, "efi"), ("io-wake", None, "efi"), ("io-trace", None, "efi"),
            ("io-guard", None, "efi"),
            ("io-pools", [[0xb0300000,70<<20],[0xc5200000,20<<20],[0xc4900000,6<<20]], "efi"),
            ("io-fit", [[0xb0300000,70<<20],[0xc5200000,20<<20],[0xc4900000,6<<20]], "lzma"),
            ("io-stage", [[0xb0300000,70<<20],[0xc5200000,20<<20],[0xc4900000,6<<20]], "lzma"),
            ("io-session", [[0xb0300000,70<<20],[0xc5200000,20<<20],[0xc4900000,6<<20]], "lzma"),
            ("io-data", [[0xb0300000,70<<20],[0xc5200000,20<<20],[0xc4900000,6<<20]], "lzma"),
            ("io-reclaim", [[0xb0300000,70<<20],[0xc5200000,20<<20],[0xc4900000,6<<20]], "lzma"),
            ("io-reason", [[0xb0300000,70<<20],[0xc5200000,20<<20],[0xc4900000,6<<20]], "lzma"),
            ("io-desktop", [[0xb0300000,70<<20],[0xc5200000,20<<20],[0xc4900000,6<<20]], "lzma"),
            ("io-peach", [[0xb0300000,70<<20],[0xc5200000,20<<20],[0xc4900000,6<<20]], "lzma"),
        ):
            board = dict(buttons, performance=name, temporary=launch.PERF_SHA[name],
                         ram_data_limit_bytes=(2 if name in ("io-data", "io-reclaim", "io-desktop", "io-reason") else 1) << 30,
                         controls=board_io.profile(name), kernel=board_io.kernel_sha(name),
                         board_dma=address, compression=compression, dma="0xc5000000")
            launch.check_package(board, adreno=True, performance=name)
            is_late = name in ("io-late", "io-live")
            expected = launch.LATE_BASE if is_late else launch.BOARD_BASE
            if name in board_io.CONTROL_MODES:
                expected = launch.INTERACTIVE_BASE if name in board_io.INTERACTIVE_MODES else launch.CONTROL_BASE
                if name == "io-trace":
                    expected = launch.TRACE_BASE
                if name == "io-guard":
                    expected = launch.CANCEL_BASE
                    self.assertEqual(board["controls"],
                                     dict(board_io.profile("io-trace"), cancel_guard=True))
                    with self.assertRaises(ValueError):
                        launch.check_package(dict(board, kernel=board_io.TRACE_KERNEL),
                                             adreno=True, performance=name)
                    with self.assertRaises(ValueError):
                        launch.check_package(dict(board, controls=board_io.profile("io-trace")),
                                             adreno=True, performance=name)
                if name in ("io-pools", "io-fit", "io-stage", "io-session", "io-peach", "io-data", "io-reclaim", "io-desktop", "io-reason"):
                    expected = {"io-stage": launch.STAGE_BASE, "io-session": launch.SESSION_BASE,
                                "io-peach": launch.PEACH_BASE, "io-data": launch.DATA_BASE,
                                "io-reclaim": launch.DATA_BASE, "io-desktop": launch.DATA_BASE,
                                "io-reason": launch.REASON_BASE}.get(name, launch.POOL_BASE)
                    with self.assertRaises(ValueError):
                        launch.check_package(dict(board, compression="efi" if name != "io-pools" else "lzma"),
                                             adreno=True, performance=name)
                if name == "io-session":
                    self.assertEqual(board["controls"], dict(board_io.profile("io-stage"), session_status=True))
                    for change in (dict(controls=board_io.profile("io-stage")),
                                   dict(kernel=board_io.STAGE_KERNEL),
                                   dict(temporary=launch.PERF_SHA["io-stage"])):
                        with self.assertRaises(ValueError):
                            launch.check_package(dict(board, **change), adreno=True, performance=name)
                if name == "io-peach":
                    self.assertEqual(board["controls"], dict(board_io.profile("io-session"),
                                     wifi_chip="WCN7860 hw2.0", wifi_pci="17cb:110e", qdss_after_aux=True))
                    for change in (dict(controls=board_io.profile("io-session")),
                                   dict(kernel=board_io.SESSION_KERNEL),
                                   dict(temporary=launch.PERF_SHA["io-session"])):
                        with self.assertRaises(ValueError):
                            launch.check_package(dict(board, **change), adreno=True, performance=name)
                if name == "io-reason":
                    self.assertFalse(board["controls"]["wifi"] or board["controls"]["sound"])
                    for change in (dict(controls=board_io.profile("io-desktop")),
                                   dict(temporary=launch.PERF_SHA["io-desktop"]),
                                   dict(kernel=board_io.DATA_KERNEL), dict(board_dma=None)):
                        with self.assertRaises(ValueError):
                            launch.check_package(dict(board, **change), adreno=True, performance=name)
                if name == "io-desktop":
                    self.assertFalse(board["controls"]["wifi"] or board["controls"]["sound"])
                    for change in (dict(controls=board_io.profile("io-reclaim")),
                                   dict(ram_data_limit_bytes=1 << 30), dict(board_dma=None),
                                   dict(temporary=launch.PERF_SHA["io-reclaim"])):
                        with self.assertRaises(ValueError):
                            launch.check_package(dict(board, **change), adreno=True, performance=name)
                if name in ("io-data", "io-reclaim"):
                    self.assertEqual(board["controls"], board_io.profile("io-peach"))
                    other = "io-data" if name == "io-reclaim" else "io-reclaim"
                    with self.assertRaises(ValueError):
                        launch.check_package(dict(board, temporary=launch.PERF_SHA[other]), adreno=True, performance=name)
                    for change in (dict(ram_data_limit_bytes=1 << 30), dict(kernel=board_io.PEACH_KERNEL),
                                   dict(temporary=launch.PERF_SHA["io-peach"])):
                        with self.assertRaises(ValueError):
                            launch.check_package(dict(board, **change), adreno=True, performance=name)
                if name in ("io-stage", "io-session", "io-peach", "io-data", "io-reclaim"):
                    self.assertTrue(board["controls"]["manual_radio"] and board["controls"]["cancel_guard"])
                    self.assertFalse(board["controls"]["sound"] or board["controls"]["backlight"])
                    for change in (dict(controls=board_io.profile("io-fit")),
                                   dict(kernel=board_io.POOL_KERNEL),
                                   dict(temporary=launch.PERF_SHA["io-fit"])):
                        with self.assertRaises(ValueError):
                            launch.check_package(dict(board, **change), adreno=True, performance=name)
                for option in ("timed_lock", "readback", "wifi_ready_check"):
                    changed = dict(board["controls"])
                    changed[option] = not changed[option]
                    with self.assertRaises(ValueError):
                        launch.check_package(dict(board, controls=changed), adreno=True, performance=name)
            self.assertEqual(launch.profile(True, False, performance=name)[0], expected / name)
            other_kernel = board_io.BOARD_KERNEL if is_late else board_io.LATE_KERNEL
            for bad in (buttons, dict(board, controls=buttons["controls"]),
                        dict(board, kernel=other_kernel),
                        dict(board, controls=dict(board["controls"], after_dock=not board["controls"].get("after_dock"))),
                        dict(board, temporary=buttons["temporary"]), dict(board, compression="other"),
                        dict(board, board_dma=[0xc5000000, 0x20000]), dict(board, dma="0xac000000"),
                        dict(board, kernel=launch.PACED_KERNEL), dict(board, cpu_fallback=True)):
                with self.assertRaises(ValueError):
                    launch.check_package(bad, adreno=True, performance=name)
        for bad in (meter, keys, dict(buttons, controls=board_io.BUTTONS),
                    dict(buttons, adreno=clean["adreno"]), dict(buttons, temporary=keys["temporary"])):
            with self.assertRaises(ValueError):
                launch.check_package(bad, adreno=True, performance="io-buttons")
        for bad in (clean, dict(keys, controls=None), dict(keys, temporary=clean["temporary"]),
                    dict(keys, controls=dict(board_io.BUTTONS, platform_sleep=True))):
            with self.assertRaises(ValueError):
                launch.check_package(bad, adreno=True, performance="io-keys")
        with self.assertRaises(ValueError):
            launch.check_package(dict(clean, controls=board_io.BUTTONS), adreno=True, performance="gpu-cache")
        for bad in (meter, dict(clean, adreno=meter["adreno"]),
                    dict(clean, adreno=converted["adreno"]), dict(clean, temporary=meter["temporary"]),
                    dict(clean, cpu_fallback=True), dict(clean, gpu_watchdog=False)):
            with self.assertRaises(ValueError):
                launch.check_package(bad, adreno=True, performance="gpu-cache")
        for bad in (converted, dict(meter, adreno=converted["adreno"]),
                    dict(meter, temporary=converted["temporary"]), dict(meter, cpu_fallback=True),
                    dict(meter, adreno=dict(meter["adreno"], meter=False)),
                    dict(meter, adreno=dict(meter["adreno"], source_cache=6))):
            with self.assertRaises(ValueError):
                launch.check_package(bad, adreno=True, performance="gpu-meter")
        for bad in (paced, dict(converted, adreno=paced["adreno"]),
                    dict(converted, adreno=dict(converted["adreno"], scanout_formats=["BGRX8888"])),
                    dict(converted, temporary=paced["temporary"]), dict(converted, cpu_fallback=True),
                    dict(converted, ca_pacing=False), dict(converted, early_retire=True),
                    dict(converted, touch=None), dict(converted, write_target="userdata")):
            with self.assertRaises(ValueError):
                launch.check_package(bad, adreno=True, performance="gpu-convert")
        for bad in (strict, dict(paced, cpu_fallback=True), dict(paced, ca_pacing=False),
                    dict(paced, stop_screen=False), dict(paced, kernel=launch.GPU_ONLY_KERNEL)):
            with self.assertRaises(ValueError):
                launch.check_package(bad, adreno=True, performance="gpu-paced")
        for bad in (accelerated, touch, dict(strict, cpu_fallback=True), dict(strict, gpu_copy=False),
                    dict(strict, early_retire=True), dict(strict, gpu_watchdog=False),
                    dict(strict, idle_panel=True), dict(strict, kernel=launch.PERF_KERNEL),
                    dict(strict, framebuffer="GOP GPU with CPU fallback")):
            with self.assertRaises(ValueError):
                launch.check_package(bad, adreno=True, performance="gpu-only")
        for name, packet in (("smp", smp), ("gpu", accelerated), ("touch", touch), ("touch-debug", debug)):
            launch.check_package(packet, adreno=True, performance=name)
            for bad in (session, dict(packet, boot_cpus=1), dict(packet, spi_ipi=False),
                        dict(packet, early_retire=True), dict(packet, direct_scanout=True),
                        dict(packet, gpu_copy=not packet["gpu_copy"]), dict(packet, cpu_fallback=False),
                        dict(packet, write_target="boot_a"), dict(packet, storage="writable")):
                with self.assertRaises(ValueError):
                    launch.check_package(bad, adreno=True, performance=name)
            with self.assertRaises(ValueError):
                launch.check_package(packet, adreno=True, session=True)
        with self.assertRaises(ValueError):
            launch.check_package(accelerated, adreno=True, performance="smp")
        for opts in ({"session": True}, {"idle": True}, {"extended": True}, {"adreno": False}):
            with self.assertRaises(ValueError):
                launch.check_package(accelerated, **{"adreno": True, "performance": "gpu", **opts})
        for key, bad in (("temporary", launch.IDLE_SHA), ("auto_reboot_s", 420),
                         ("auto_reboot_s", 0), ("idle_panel", False), ("write_target", "boot_a"),
                         ("software_vsync_hz", 0), ("kernel", launch.ADRENO_KERNEL)):
            with self.assertRaises(ValueError):
                launch.check_package({**session, key: bad}, adreno=True, session=True)
        for opts in ({"extended": True}, {"idle": True}, {"adreno": False}):
            with self.assertRaises(ValueError):
                launch.check_package(session, **{"adreno": True, "session": True, **opts})
        with self.assertRaises(ValueError):
            launch.check_package(session, adreno=True, extended=True, idle=True)
        for key, bad in (("temporary", launch.EXTENDED_SHA), ("kernel", launch.ADRENO_KERNEL),
                         ("idle_panel", False), ("software_vsync_hz", 0), ("hardware_vblank", True),
                         ("auto_reboot_s", 180), ("write_target", "userdata")):
            with self.assertRaises(ValueError):
                launch.check_package({**idle, key: bad}, adreno=True, extended=True, idle=True)
        with self.assertRaises(ValueError):
            launch.check_package(extended, adreno=True, extended=True, idle=True)
        with self.assertRaises(ValueError):
            launch.check_package(idle, adreno=True, extended=True)
        for gpu, delay in ((False, True), (True, False), (False, False)):
            with self.assertRaises(ValueError):
                launch.profile(gpu, delay, idle=True)
        with self.assertRaises(ValueError):
            launch.check_package(extended, adreno=True)
        with self.assertRaises(ValueError):
            launch.check_package(dict(extended, auto_reboot_s=0), adreno=True, extended=True)
        with self.assertRaises(ValueError):
            launch.check_package(graphics, adreno=True, extended=True)
        with self.assertRaises(ValueError):
            launch.check_package(report, extended=True)
        for k, v in (("graphics_monitor", False), ("boot_cpus", 8), ("kernel", "other"),
                     ("gmu_callback_verified", False)):
            with self.assertRaises(ValueError):
                launch.check_package({**graphics, k: v}, adreno=True)
        with self.assertRaises(ValueError):
            launch.check_package(graphics)
        for k, v in (("region", [0,8192]), ("plugin", "NativeSoftMetal"), ("chip", "other")):
            with self.assertRaises(ValueError):
                launch.check_package(dict(graphics, adreno={**graphics["adreno"], k: v}), adreno=True)
        for key, bad in [("flash_ready", True), ("write_target", "boot_a"),
                         ("temporary_data", False), ("ram_data_limit_bytes", 0),
                         ("emulation", True), ("temporary", "unverified"), ("boot_panel",False),
                         ("stack_guard_alignment", False), ("framebuffer", "none")]:
            with self.assertRaises(ValueError):
                launch.check_package({**report, key: bad})

    def test_handoff_requires_every_sparse_chunk_and_a_successful_exit(self):
        line = ("Sending sparse 'unixnu' {}/2 (510000 KB)    OKAY [ 1.045s]\n"
                "Writing 'unixnu'     OKAY [ 1.990s]\n")
        complete = line.format(1) + line.format(2) + "Finished. Total time: 3.010s\n"
        self.assertEqual(launch.check_transfer(complete, 0), 2)
        for log, code in [(complete, 1), (line.format(1),0),
                          (complete.replace("1/2","2/2"),0),
                          (complete.replace("unixnu","userdata"),0),
                          (complete.replace("OKAY","FAILED",1),0),
                          (complete.replace("Writing","Erasing",1),0)]:
            with self.assertRaises(ValueError):
                launch.check_transfer(log, code)

    def test_handoff_refuses_old_or_wrong_slot_and_undersized_target(self):
        good = {"current-slot":"a","slot-unbootable:a":"no","slot-successful:a":"yes",
                "slot-unbootable:b":"yes","product":"canoe","unlocked":"yes",
                "is-userspace":"no","partition-size:unixnu":"0x1800000000",
                "partition-type:unixnu":"raw","partition-size:userdata":"0x5A70C14000",
                "partition-size:super":"0x3DF000000", "partition-size:boot_a":"0x6000000",
                "partition-size:boot_b":"0x6000000", "max-download-size":"805306368"}
        launch.check_device(good)
        for k,v in [("current-slot","b"),("partition-size:unixnu","0x8000"),
                    ("partition-size:userdata","0x7270D0F000"),("is-logical:unixnu","yes"),
                    ("is-userspace","yes"), ("product","wrong")]:
            with self.assertRaises(ValueError):
                launch.check_device({**good, k:v})
