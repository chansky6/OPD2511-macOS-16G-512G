"""Use only the backed-up GPT and the offline build output."""
import json
import hashlib
import struct
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from prepare import ROOT
import rehearsal


@unittest.skipUnless((ROOT / "inputs/OPD2511-preflight.json").is_file(),
                     "requires the local OPD2511 stock GPT")
class RehearsalTests(unittest.TestCase):
    def setUp(self):
        pre = json.loads((ROOT / "inputs/OPD2511-preflight.json").read_text())
        folder = ROOT / pre["backup"]["directory"] / "gpt"
        self.primary = (folder / "sda-primary.bin").read_bytes()
        self.secondary = (folder / "sda-backup.bin").read_bytes()

    def test_only_data_boundary_changes_and_each_interruption_leaves_a_good_mirror(self):
        r = rehearsal.simulate(self.primary, self.secondary, 86187708416)
        self.assertEqual(r["proposed"]["userdata"], [4444908, 99278591])
        self.assertEqual(r["proposed"]["unixnu"], [99278592, 124444415])
        self.assertEqual(r["protected_entries"], 14)
        self.assertEqual(r["other_luns_changed"], [])
        self.assertEqual(r["changed_blocks"], [1, 2, 124444667, 124444671])
        self.assertEqual(r["valid_mirrors_after_step"], [2, 1, 2, 1, 2])
        self.assertTrue(r["gpt_round_trip"])
        self.assertFalse(r["device_restore_tested"])
        self.assertFalse(r["flash_ready"])
        self.assertIsNone(r["write_target"])

    def test_rejects_wrong_layout_or_capacity(self):
        for offset in (0, 4096, 8192, 16384):
            damaged = bytearray(self.primary)
            damaged[offset] ^= 1
            with self.assertRaises(ValueError):
                rehearsal.simulate(bytes(damaged), self.secondary, 86187708416)
        for needed in (0, (96 << 30) + 1):
            with self.assertRaises(ValueError):
                rehearsal.simulate(self.primary, self.secondary, needed)

    def test_transaction_recovers_from_each_partial_sector_without_crossing_the_gpt(self):
        import transaction
        result = transaction.host_check()
        self.assertIn("transition and rollback OK", result)
        self.assertIn("torn sectors 4/4", result)
        self.assertIn("rejected mismatches 11/11", result)

    @unittest.skipUnless(shutil.which("qemu-img") and shutil.which("qemu-system-aarch64"),
                         "requires QEMU")
    def test_efi_round_trip_on_a_disposable_512gb_virtual_lun(self):
        import transaction
        with tempfile.TemporaryDirectory() as tmp:
            report = transaction.rehearse(Path(tmp) / "efi")
            self.assertTrue(report["gpt_round_trip"])
            self.assertTrue(report["read_only_unchanged"])
            self.assertEqual(report["changed_lbas"], [1, 2, 124444667, 124444671])

    @unittest.skipUnless((ROOT / "out/opd2511-install/evidence/android-ram.json").is_file(),
                         "requires /proc/iomem snapshot and captured FDT")
    def test_dma_candidates_exclude_reserved_subranges_even_in_system_ram(self):
        import dma_map
        report = dma_map.audit()
        self.assertEqual(report["candidates"], ["0x84800000", "0xa9000000", "0xad800000", "0xc5000000"])
        self.assertIn("device tree", report["excluded"]["0x82900000"])
        for address in ("0xd2000000", "0xe4000000", "0xf0000000"):
            self.assertIn("Android", report["excluded"][address])
        self.assertFalse(report["allocation_verified"])
        self.assertFalse(report["flash_ready"])

    @unittest.skipUnless((ROOT / "out/opd2511-install/evidence/android-ram.json").is_file(),
                         "requires local captures")
    def test_new_map_reader_only_changes_four_pairs_of_literal_bounds(self):
        import dma_map
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "map"
            dma_map.build_reader(out)
            image = (out / "probe.img").read_bytes()
            low = struct.pack("<8Q", 0x84800000, 0x84820000, 0xa9000000, 0xa9020000,
                              0xad800000, 0xad820000, 0xc5000000, 0xc5020000)
            old = struct.pack("<8Q", 0x8c0000000, 0x8d0000000, 0xc6900000, 0xc6c00000,
                              0xc7800000, 0xd7800000, 0xaf0000000, 0xaf4000000)
            self.assertEqual(image.count(low), 1)
            self.assertEqual(hashlib.sha256(image.replace(low, old)).hexdigest(),
                             "0748be653fb5d456f71da19135287772c5118a9944315beec7e20f237dfdb26b")

    @unittest.skipUnless(shutil.which("qemu-system-aarch64") and shutil.which("qemu-io"),
                         "needs QEMU and EDK II")
    def test_temporary_efi_reads_only_an_exact_stock_gpt_and_reports_a_changed_mirror(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            probe = path / "probe"
            script = Path(__file__).with_name("disk_probe.py")
            subprocess.run([sys.executable, "-B", script, probe], check=True)
            disk = path / "mock.qcow2"
            subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", disk,
                            str(124444672*4096)], check=True)
            def seed(start, data):
                piece = path / "piece"
                piece.write_bytes(data)
                subprocess.run(["qemu-io", "-f", "qcow2", "-c",
                                f"write -q -s {piece} {start*4096} {len(data)}", disk], check=True)

            seed(0, self.primary)
            for damaged in [False, True]:
                mirror = bytearray(self.secondary)
                mirror[19] ^= int(damaged)
                seed(124444667, mirror)
                run = ["qemu-system-aarch64", "-M", "virt", "-cpu", "cortex-a72", "-m", "1024",
                       "-nographic", "-monitor", "none", "-nic", "none", "-no-reboot",
                       "-bios", "/opt/homebrew/share/qemu/edk2-aarch64-code.fd",
                       "-drive", f"if=none,id=esp,format=raw,readonly=on,file=fat:ro:{probe}/esp",
                       "-device", "virtio-blk-pci,drive=esp,bootindex=2",
                       "-drive", f"if=none,id=test,format=qcow2,readonly=on,file={disk}",
                       "-device", "virtio-scsi-pci,id=scsi",
                       "-device", "scsi-hd,bus=scsi.0,drive=test,logical_block_size=4096,physical_block_size=4096,bootindex=1"]
                with subprocess.Popen(run, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as vm:
                    try:
                        log = vm.communicate(timeout=9)[0]
                    except subprocess.TimeoutExpired:
                        vm.terminate()
                        log = vm.communicate(timeout=5)[0]
                expected = b"GPT mismatch" if damaged else b"GPT match"
                self.assertTrue(expected in log, log[:1300])
                self.assertIn(b"Returning to firmware", log)
