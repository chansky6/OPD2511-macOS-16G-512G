"""Read-only UFS transfer policy and physically separate loader reservations."""
import subprocess
import tempfile
import unittest
from pathlib import Path

import native
import build
import rebuild
import storage_read
import system_ro


class StorageReadTests(unittest.TestCase):
    def test_touch_only_adds_one_integrated_digitizer_to_smp(self):
        base = "smp=0 iceland-gpu=0 gpu-metal=0 svooc=0"
        self.assertEqual(system_ro.performance_args(base, "touch"),
                         system_ro.performance_args(base, "smp") +
                         " offline-hid-input=1 touch-hid=1 touch=4")
        self.assertEqual(system_ro.performance_args(base, "touch-debug"),
                         system_ro.performance_args(base, "touch") + " opd-input=1")
        for mode in ("smp", "gpu", "touch", "touch-debug"):
            for flag in ("touch=3", "touch-hid=0", "touch-split=1", "touch-rot=0",
                         "touch-flip=2", "offline-hid-input=1", "opd-input=1"):
                with self.assertRaises(ValueError):
                    system_ro.performance_args(base + " " + flag, mode)

    @unittest.skipUnless((system_ro.PERFORMANCE / storage_read.RELATIVE_KERNEL).is_file(),
                         "needs the SMP kernel and local touch firmware")
    def test_verify_panel_firmware_and_hid_in_smp_kernel(self):
        kernel = system_ro.PERFORMANCE / storage_read.RELATIVE_KERNEL
        touch = system_ro.check_touch(kernel)
        self.assertEqual(touch["controller"], "NT36536")
        self.assertEqual(touch["coords"], [24000, 33920])
        self.assertEqual(touch["firmware_bytes"], 258048)
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "wrong.macho"
            fw = (build.INPUTS / "touch-fw/FW_NT36536_HUAXING.img").read_bytes()[0x50:]
            bad.write_bytes(kernel.read_bytes().replace(fw, bytes(len(fw))))
            with self.assertRaisesRegex(ValueError, "embedded touch firmware"):
                system_ro.check_touch(bad)
        with self.assertRaisesRegex(ValueError, "input monitor"):
            system_ro.verify_input_monitor(kernel)

    def test_smp_and_gpu_handoff_keep_the_desktop_boot_guards(self):
        base = "smp=0 iceland-gpu=0 gpu-metal=0 svooc=0"
        cpu = system_ro.performance_args(base, "smp").split()
        gpu = system_ro.performance_args(base, "gpu").split()
        for flag in ("smp=1", "armcpu-spi-ipi=1", "armcpu-self-ipi=1", "data-persist=0",
                     "opd-root-ro=1", "opd-gpt-read=1", "opd2513-auto-reboot=900",
                     "gpu-metal=1", "soft-gpu=0", "dpu-direct=0", "vsync=60", "gop-hw-vblank=0"):
            self.assertIn(flag, cpu)
        self.assertEqual(set(cpu) - set(gpu), {"fb-gpu=0"})
        self.assertEqual(set(gpu) - set(cpu), {"fb-gpu=1", "early-retire=0"})
        for bad in ("armcpu-self-ipi=0", "early-retire=1", "armcpu-spi-ipi=0",
                    "smp=1", "fb-gpu=1", "dpu-direct=1", "data-persist=1", "data-reset=1"):
            with self.assertRaises(ValueError):
                system_ro.performance_args(base + " " + bad, "gpu")
        with self.assertRaises(ValueError):
            system_ro.performance_args(base, "unknown")

    @unittest.skipUnless((system_ro.IDLE_PANEL / storage_read.RELATIVE_KERNEL).is_file(),
                         "needs the desktop kernel")
    def test_performance_checks_reject_single_core_graphics_panel(self):
        with self.assertRaisesRegex(ValueError, "performance panel"):
            system_ro.verify(system_ro.IDLE_PANEL / storage_read.RELATIVE_KERNEL,
                             monitor=True, idle=True, performance=True)

    def test_long_session_keeps_the_working_gpu_and_only_extends_the_timer(self):
        base = "smp=0 iceland-gpu=0 gpu-metal=0 svooc=0"
        last = system_ro.display_args(base, True, monitor=True, extended=True, idle=True)
        session = system_ro.display_args(base, True, monitor=True, session=True)
        self.assertEqual(session, last.replace("opd2513-auto-reboot=420", "opd2513-auto-reboot=900"))
        for extra in ({"extended": True}, {"idle": True}, {"monitor": False}):
            with self.assertRaises(ValueError):
                system_ro.display_args(base, True, session=True, **{"monitor": True, **extra})
        with self.assertRaises(ValueError):
            system_ro.display_args(base, False, monitor=True, session=True)

    def test_idle_panel_only_adds_software_vsync_to_monitored_extended_adreno(self):
        base = "smp=0 iceland-gpu=0 gpu-metal=0 svooc=0"
        previous = system_ro.display_args(base, True, monitor=True, extended=True)
        args = system_ro.display_args(base, True, monitor=True, extended=True, idle=True)
        self.assertEqual(args, previous + " opd-idle=1 vsync=60 gop-hw-vblank=0")
        for hw, panel, delay in ((False, True, True), (True, False, True), (True, True, False)):
            with self.assertRaises(ValueError):
                system_ro.display_args(base, hw, monitor=panel, extended=delay, idle=True)
        for flag in ("vsync=0", "gop-hw-vblank=1", "opd-idle=0", "dpu-direct=1"):
            with self.assertRaises(ValueError):
                system_ro.display_args(base + " " + flag, True, monitor=True, extended=True, idle=True)

    @unittest.skipUnless((system_ro.MONITORED / storage_read.RELATIVE_KERNEL).is_file(),
                         "requires the GPU ABI build")
    def test_idle_probe_rejects_the_earlier_handoff_only_kernel(self):
        with self.assertRaisesRegex(ValueError, "idle panel"):
            system_ro.verify(system_ro.MONITORED / storage_read.RELATIVE_KERNEL,
                             monitor=True, idle=True)

    def test_extended_trial_changes_only_the_reboot_timer(self):
        base = "smp=0 iceland-gpu=0 gpu-metal=0 svooc=0"
        normal = system_ro.display_args(base, True, monitor=True)
        extended = system_ro.display_args(base, True, monitor=True, extended=True)
        self.assertEqual(extended, normal.replace("opd2513-auto-reboot=180", "opd2513-auto-reboot=420"))
        for hw, panel in ((True, False), (False, True), (False, False)):
            with self.assertRaises(ValueError):
                system_ro.display_args(base, hw, monitor=panel, extended=True)

    def test_graphics_monitor_requires_single_core_cpu_scanout_and_no_persistence(self):
        base = "smp=0 iceland-gpu=0 gpu-metal=0 svooc=0"
        for hw in (False, True):
            opts = system_ro.display_args(base, hw, monitor=True).split()
            for flag in ("smp=0", "fb-gpu=0", "dpu-direct=0", "opd-screen=1",
                         "data-persist=0", "opd-root-ro=1", "opd2513-auto-reboot=180"):
                self.assertIn(flag, opts)
            self.assertNotIn("opd-screen=1", system_ro.display_args(base, hw).split())
        for bad in (base.replace("smp=0", "smp=1"), base + " dpu-scanout=2",
                    base + " opd-screen=0", base + " fb-gpu=1"):
            with self.assertRaises(ValueError):
                system_ro.display_args(bad, True, monitor=True)

    @unittest.skipUnless(system_ro.KERNEL.is_file(), "needs the first graphics kernel")
    def test_earlier_console_cannot_be_packaged_as_monitored_graphics(self):
        with self.assertRaisesRegex(ValueError, "graphics monitor"):
            system_ro.verify(system_ro.KERNEL, monitor=True)

    @unittest.skipUnless((build.INPUTS / "phase7-runtime/desktop-addon.bin").is_file()
                         and (build.INPUTS / "opd2511-local.dtb").is_file(), "needs tablet GPU inputs")
    def test_adreno_package_requires_the_local_firmware_region_and_arm64e_plugin(self):
        profile = system_ro.check_adreno()
        self.assertEqual(profile["region"], [0x9959a000, 8192])
        self.assertEqual(profile["plugin"], "NativeAdrenoMetal")
        self.assertEqual(profile["chip"], "44050a01")
        self.assertFalse(profile["hardware_tested"])

    def test_adreno_is_opt_in_and_never_mixed_with_the_software_device(self):
        base = "smp=0 iceland-gpu=0 gpu-metal=0 svooc=0"
        cpu = system_ro.display_args(base, False).split()
        self.assertIn("soft-gpu=1", cpu)
        self.assertNotIn("gpu-addon=1", cpu)
        gpu = system_ro.display_args(base, True).split()
        self.assertIn("soft-gpu=0", gpu)
        self.assertIn("iceland-gpu=11", gpu)
        self.assertIn("gpu-metal=1", gpu)
        self.assertIn("gpu-addon=1", gpu)
        self.assertIn("gpu-bundle-system=1", gpu)
        self.assertIn("data-persist=0", gpu)
        self.assertIn("opd-root-ro=1", gpu)
        self.assertIn("svooc=0", gpu)
        self.assertEqual(len(gpu), len({x.split("=")[0] for x in gpu}))
        for extra in [" data-reset=2", " iceland-gpu=3", " data-persist=1"]:
            with self.assertRaises(ValueError):
                system_ro.display_args(base + extra, True)

    @unittest.skipUnless((storage_read.OUT / "system-panel" / storage_read.RELATIVE_KERNEL).is_file(),
                         "needs pre-alignment diagnostic image")
    def test_full_system_requires_alignment_including_guard_pages(self):
        with self.assertRaisesRegex(ValueError, "stack alignment"):
            system_ro.verify(storage_read.OUT / "system-panel" / storage_read.RELATIVE_KERNEL)

    @unittest.skipUnless((storage_read.OUT / "virtual-volume" / storage_read.RELATIVE_KERNEL).is_file(),
                         "needs local QEMU volume simulation")
    def test_simulator_disk_driver_is_not_a_physical_boot_candidate(self):
        with self.assertRaisesRegex(ValueError, "simulator"):
            system_ro.verify(storage_read.OUT / "virtual-volume" / storage_read.RELATIVE_KERNEL)

    @unittest.skipUnless((storage_read.OUT / "system-ram" / storage_read.RELATIVE_KERNEL).is_file(),
                         "needs first RAM write capable build")
    def test_rejects_an_image_without_the_failure_panel(self):
        with self.assertRaisesRegex(ValueError, "failure panel"):
            system_ro.verify(storage_read.OUT / "system-ram" / storage_read.RELATIVE_KERNEL)

    @unittest.skipUnless((storage_read.OUT / "system" / storage_read.RELATIVE_KERNEL).is_file(),
                         "needs first system build")
    def test_data_profile_rejects_first_kernel_that_refused_volatile_writes(self):
        with self.assertRaisesRegex(ValueError, "RAM write support"):
            system_ro.verify(storage_read.OUT / "system" / storage_read.RELATIVE_KERNEL)

    @unittest.skipUnless((build.OUT / "verified/kernel.macho").is_file(), "needs diagnostic build")
    def test_read_only_system_rejects_the_diagnostic_kernel(self):
        with self.assertRaises(ValueError):
            system_ro.verify(build.OUT / "verified/kernel.macho")
        if system_ro.KERNEL.is_file():
            result = system_ro.verify(system_ro.KERNEL)
            self.assertEqual(result["page_size"], 4096)
            self.assertFalse(result["writes"])
            self.assertTrue(result["ephemeral_data"])
            with self.assertRaises(ValueError):
                build.verify_kernel(system_ro.KERNEL, gpt_reader=True)

    @unittest.skipUnless((storage_read.OUT / "wake" / storage_read.RELATIVE_KERNEL).is_file(),
                         "needs local wake build")
    def test_wake_fileset_uses_its_own_entry_and_extra_page(self):
        raw = (storage_read.OUT / "wake" / storage_read.RELATIVE_KERNEL).read_bytes()
        with self.assertRaises(ValueError):
            native.map_kernel(raw)
        image, entry = native.map_kernel(raw, wake=True)
        self.assertEqual(entry, 0x8d4b87490)
        self.assertEqual(len(image) + 0xc000 + (96 << 20), 0xe900000)
        with self.assertRaises(ValueError):
            native.map_kernel(raw[:-0x4000], wake=True)

    @unittest.skipUnless((build.OUT / "verified/kernel.macho").is_file(), "needs diagnostic build")
    def test_ram_only_and_gpt_read_builds_cannot_be_interchanged(self):
        with self.assertRaisesRegex(ValueError, "mode"):
            build.verify_kernel(build.OUT / "verified/kernel.macho", gpt_reader=True)
        reader = (build.ROOT / "out/opd2511-storage-read/checkouts/UniXNU"
                  / rebuild.TARGET / "kernel/kernel.macho")
        if reader.is_file():
            with self.assertRaisesRegex(ValueError, "mode"):
                build.verify_kernel(reader)
            build.verify_kernel(reader, gpt_reader=True)

    def test_only_gpt_reads_and_unit_ready_can_reach_the_bus(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "check"
            include = native.EDK / "MdePkg/Include"
            subprocess.run(["clang", "-fshort-wchar", "-I", include, "-I", include / "AArch64",
                            "-Wall", "-Werror", "-O2", Path(__file__).with_name("test_gpt_read.c"),
                            "-o", binary], check=True)
            subprocess.run([binary], check=True)
