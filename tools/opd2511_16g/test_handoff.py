"""Exercise the high-memory handoff on files only, without a device."""
from pathlib import Path
import json
import struct
import subprocess
import sys
import tempfile
import unittest

import build
import handoff


class EntryTreeTests(unittest.TestCase):
    def test_window_rejects_a_different_adt_size_or_floor(self):
        import native
        fields = {b"darwinboot-memory-size": struct.pack("<Q", 6 << 30),
                  b"darwinboot-memory-floor": struct.pack("<Q", 0x8d0000000)}
        self.assertEqual(native.BASE, 0x8d0004000)
        handoff.check_memory_window(fields)
        for name in fields:
            for bad in (None, bytes(4), struct.pack("<Q", 8 << 30), struct.pack("<Q", 16 << 30)):
                changed = fields.copy()
                if bad is None:
                    del changed[name]
                else:
                    changed[name] = bad
                with self.assertRaisesRegex(ValueError, "memory"):
                    handoff.check_memory_window(changed)

    def test_an_early_reset_or_a_late_mount_is_not_a_diagnostic_pass(self):
        from simulate import verify_trace
        stages = {"_arm_init": 1, "_kernel_bootstrap": 2, "_bsd_init": 3,
                  "_opd2511_report_panel": 4, "_panic": 5, "_vfsinit": 6}
        line = " PC={:016x} X00=0 X01=0\nX02=0000000000000001 X03={:016x}\n"
        early = "".join(line.format(i, 0) for i in (1, 2, 3))
        full = early + "".join(line.format(4, i) for i in range(12, 0, -1))
        verify_trace(stages, full, "guest-reset")
        for invalid in [early, full + line.format(6, 0), full + line.format(5, 0),
                        full.replace("X02=0000000000000001", "X02=0000000000000000")]:
            with self.assertRaises(ValueError):
                verify_trace(stages, invalid, "guest-reset")
        with self.assertRaises(ValueError):
            verify_trace(stages, full, "host-signal")

    def test_virtual_hardware_adaptation_rejects_unknown_interrupt_layout(self):
        from simulate import virtual_adt
        method = struct.pack("<32sI4s", b"method", 4, b"smc")
        stride = struct.pack("<32sIQ", b"redistributor-stride", 8, 0x40000)
        gic = struct.pack("<4Q", 0x16000000, 0x10000, 0x16080000, 0x200000)
        blob = method + stride + gic
        translated = virtual_adt(blob)
        self.assertIn(b"hvc\0", translated)
        self.assertIn(struct.pack("<4Q", 0x7000000, 0x10000, 0x70a0000, 0xf60000), translated)
        self.assertIn(struct.pack("<Q", 0x20000), translated)
        self.assertIn(b"smc\0", blob)
        for invalid in [method + stride, blob + gic, gic + stride]:
            with self.assertRaises(ValueError):
                virtual_adt(invalid)

    def test_fdt_must_fit_the_pages_reserved_for_the_entry_argument(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "base.dtb"
            tree = Path(tmp) / "entry.dtb"
            subprocess.run(["dtc", "-q", "-I", "dts", "-O", "dtb", "-o", base],
                           input=b"/dts-v1/; / { blob = [" + b"00 " * 65536 + b"]; chosen { }; };",
                           check=True)
            with self.assertRaisesRegex(ValueError, "entry tree"):
                handoff.entry_tree(base, tree, 1 << 20)
            self.assertFalse(tree.exists())

    def test_initrd_carries_both_high_cells_and_cannot_cross_payload_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "base.dtb"
            tree = Path(tmp) / "entry.dtb"
            subprocess.run(["dtc", "-q", "-I", "dts", "-O", "dtb", "-o", base],
                           input=b"/dts-v1/; / { chosen { }; };", check=True)
            original = base.read_bytes()
            handoff.entry_tree(base, tree, 64 << 20)
            for prop, expected in [("start", "af0000000"), ("end", "af4000000")]:
                cells = subprocess.check_output(["fdtget", "-tx", tree, "/chosen",
                                                  "linux,initrd-" + prop], text=True).split()
                self.assertEqual(cells, [expected[0], expected[1:]])
            for invalid in (0, -1, (64 << 20) + 1):
                dest = Path(tmp) / f"bad{invalid}.dtb"
                with self.assertRaisesRegex(ValueError, "payload"):
                    handoff.entry_tree(base, dest, invalid)
                self.assertFalse(dest.exists())
            self.assertEqual(base.read_bytes(), original)


@unittest.skipUnless((build.OUT / "verified/kernel.macho").is_file(),
                     "needs the local diagnostic kernel and pinned build sources")
class PackedDiskTests(unittest.TestCase):
    def test_eight_cpu_simulation_uses_virt_affinities_only_on_the_virtual_copy(self):
        import simulate
        with tempfile.TemporaryDirectory() as tmp:
            tree = handoff.make_adt(build.OUT / "verified/opd2511.dtb", Path(tmp))
        guest = simulate.virtual_smp_adt(tree)
        self.assertEqual(guest.count(b"waiting\0"), 7)
        self.assertIn(struct.pack("<32sI4s", b"method", 4, b"hvc"), guest)
        for i in range(8):
            self.assertIn(struct.pack("<32sI8s32sII", b"name", 5, f"cpu{i}".encode(), b"reg", 4, i), guest)
        self.assertEqual(handoff.check_smp_tree(tree), 8)
        with self.assertRaises(ValueError):
            handoff.check_smp_tree(guest)

    def test_smp_tree_matches_tablet_affinities_interrupts_and_psci(self):
        import simulate
        with tempfile.TemporaryDirectory() as tmp:
            tree = handoff.make_adt(build.OUT / "verified/opd2511.dtb", Path(tmp))
        self.assertEqual(handoff.check_smp_tree(tree), 8)
        for key, old, new in ((b"darwinboot-memory-size", 6 << 30, 8 << 30),
                              (b"darwinboot-memory-floor", 0x8d0000000, 0x8c0000000)):
            orig = struct.pack("<32sIQ", key, 8, old)
            wrong = tree.replace(orig, struct.pack("<32sIQ", key, 8, new), 1)
            self.assertNotEqual(wrong, tree)
            with self.assertRaisesRegex(ValueError, "memory"):
                handoff.check_smp_tree(wrong)
        for key, old, new in [(b"reg", 0x10100, 0x500), (b"cluster-type", 80, 69),
                              (b"timebase-frequency", 19200000, 24000000)]:
            orig = struct.pack("<32sII", key, 4, old)
            wrong = tree.replace(orig, struct.pack("<32sII", key, 4, new), 1)
            self.assertNotEqual(wrong, tree)
            with self.assertRaises(ValueError):
                handoff.check_smp_tree(wrong)
        for wrong in (tree[:-1], tree.replace(b"waiting\x00", b"running\x00", 1),
                      simulate.virtual_adt(tree), tree.replace(b"cpu7\x00", b"cpu6\x00", 1)):
            with self.assertRaises(ValueError):
                handoff.check_smp_tree(wrong)

    def test_uniprocessor_handoff_keeps_psci_and_only_the_boot_cpu(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = handoff.make_adt(build.OUT / "verified/opd2511.dtb", Path(tmp), boot_cpu_only=True)
        self.assertEqual(tree.count(b"running\x00"), 1)
        self.assertIn(b"cpu0\x00", tree)
        self.assertNotIn(b"waiting\x00", tree)
        for n in range(1, 8):
            self.assertNotIn(f"cpu{n}\x00".encode(), tree)
        self.assertEqual(tree.count(struct.pack("<32sI4s", b"method", 4, b"smc")), 1)
        self.assertIn(struct.pack("<32sII", b"timebase-frequency", 4, 19200000), tree)
        self.assertIn(struct.pack("<32sII", b"AAPL,phandle", 4, 1), tree)

    @unittest.skipUnless((build.INPUTS / "phase7-runtime/data.dbr").is_file(), "needs Data seed")
    def test_runtime_head_contains_three_separate_buffers_before_scratch(self):
        import runtime_layout
        kernel = build.OUT / "verified/kernel.macho"
        with tempfile.TemporaryDirectory() as tmp:
            staging = Path(tmp) / "runtime"
            report = runtime_layout.stage(kernel, staging)
            self.assertEqual(report["head_bytes"], 0x103ac000)
            self.assertFalse(report["flash_ready"])
            raw = (staging / "payload.bin").read_bytes()
            self.assertEqual(len(raw), 0x103ac000 - 0x88f0000 - 0x4000 - (96<<20))
            for key, start, size in [(b"PackedRAMDisk", 0x8d8900000, 21782688),
                                     (b"TrustCache", 0x8d9dc8000, 451508),
                                     (b"GpuAddon", 0x8d9e38000, 5718784)]:
                self.assertIn(struct.pack("<32sIQQ", key, 16, start, size), raw[:0x8000])
            self.assertEqual(raw[0x8000:0x8008], b"DBRDISK1")
            self.assertIn(b"ephemeral-storage", raw[:0x8000])
            self.assertIn(b"84581E99-85BE-4957-AC53-2947E887B3E4", raw[:0x8000])

    def test_iokit_can_resolve_the_gic_and_chosen_has_the_k114cap_method(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = handoff.make_adt(build.OUT / "verified/opd2511.dtb", Path(tmp))
        # XNU IODeviceTreeSupport::FindPHandle uses AAPL,phandle.
        for key in (b"AAPL,phandle", b"phandle", b"interrupt-parent"):
            self.assertIn(struct.pack("<32sII", key, 4, 1), tree)
        # Firmware/all_flash/DeviceTree.k114cap.im4p from 26C5035r, /chosen.
        self.assertIn(struct.pack("<32sI12s", b"crypto-hash-method", 9, b"sha2-384"), tree)
        self.assertNotIn(b"ufshc\0", tree)
        self.assertNotIn(b"ufsphy\0", tree)

    def test_ram_disk_roundtrips_the_unchanged_kernel_and_stays_in_high_ram(self):
        with tempfile.TemporaryDirectory(dir=build.OUT) as tmp:
            folder = Path(tmp) / "ram"
            subprocess.run([sys.executable, "-B", Path(__file__).with_name("handoff.py"), folder],
                           check=True)
            info = json.loads((folder / "handoff.json").read_text())
            self.assertFalse(info["flash_ready"])
            self.assertIsNone(info["write_target"])
            self.assertEqual(info["kernel_sha256"], build.digest(build.OUT / "verified/kernel.macho"))
            self.assertEqual(info["disk_bytes"], 200 << 20)
            self.assertLessEqual(info["packed_bytes"], 64 << 20)
            self.assertEqual(info["packed_bytes"], (folder / "ramdisk.packed").stat().st_size)
            self.assertEqual((folder / "ramdisk.packed").read_bytes()[:8], b"UNXNFAT1")
            self.assertEqual(info["initrd"], [0xaf0000000, 0xaf0000000 + info["packed_bytes"]])
            self.assertEqual(info["entry_fdt"], 0xae0000000)
            self.assertFalse(list(folder.glob("*.img")))
