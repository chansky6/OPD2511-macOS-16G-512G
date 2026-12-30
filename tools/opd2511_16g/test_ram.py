"""Boot the temporary EFI board test without any writable disks."""
import hashlib
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from prepare import ROOT
from ram_probe import reservation_flags

BIOS = Path("/opt/homebrew/share/qemu/edk2-aarch64-code.fd")


@unittest.skipUnless(BIOS.exists() and (ROOT.parent / "pad5mac/work/refs/edk2").exists(),
                     "needs AArch64 QEMU and local EDK II headers")
class RamProbeTests(unittest.TestCase):
    def test_temporary_application_returns_to_firmware_without_storage(self):
        self.run_image([], "9ed83261490aae068f7965a5c6a2894a32c602398029161bad6ad61f1ee195df")

    def test_color_windows_with_efi_protocols_and_qemu(self):
        include = ROOT.parent / "pad5mac/work/refs/edk2/MdePkg/Include"
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "windows"
            subprocess.run(["clang", "-fshort-wchar", "-I", include, "-I", include / "AArch64",
                            "-O1", "-Wall", "-Werror", Path(__file__).with_name("test_windows.c"),
                            "-o", binary], check=True)
            subprocess.run([binary], check=True)
        self.run_image(["--windows"], "0748be653fb5d456f71da19135287772c5118a9944315beec7e20f237dfdb26b")

    def test_reservation_refuses_occupied_ranges_and_releases_partial_allocations(self):
        include = ROOT.parent / "pad5mac/work/refs/edk2/MdePkg/Include"
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "reserve"
            subprocess.run(["clang", "-fshort-wchar", "-I", include, "-I", include / "AArch64",
                            "-O1", "-Wall", "-Werror", *reservation_flags(),
                            Path(__file__).with_name("reserve.c"), Path(__file__).with_name("test_reserve.c"),
                            "-o", binary], check=True)
            subprocess.run([binary], check=True)

    def test_fixed_pages_return_to_firmware_in_low_and_high_memory_guests(self):
        digest = "b3912c197a8044d9112c7d3bd4ee1f312afe71cfe916f2f0a418fa81c05e66c7"
        for memory, result in [("1024", b"Map refused"), ("46G", b"Reservation restored")]:
            with self.subTest(memory=memory):
                self.run_image(["--reserve"], digest, memory, result)

    def run_image(self, flags, digest, memory="1024", result=None):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "probe"
            subprocess.run([sys.executable, "-B", Path(__file__).with_name("ram_probe.py"), *flags, out],
                           check=True)
            raw = (out / "probe.img").read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), digest)
            self.assertEqual(raw[:8], b"ANDROID!")
            size, ramdisk, version, header = struct.unpack_from("<4I", raw, 8)
            self.assertEqual((ramdisk, version, header), (0, 0, 1584))
            self.assertEqual(struct.unpack_from("<I", raw, 40)[0], 4)
            self.assertEqual(raw[4096:4096 + size], (out / "esp/EFI/BOOT/BOOTAA64.EFI").read_bytes())
            self.assertFalse(any(raw[4096 + size:]))
            cmd = ["qemu-system-aarch64", "-M", "virt", "-cpu", "cortex-a72", "-m", memory,
                   "-nographic", "-monitor", "none", "-nic", "none", "-bios", str(BIOS),
                   "-drive", f"if=none,id=esp,format=raw,readonly=on,file=fat:ro:{out}/esp",
                   "-device", "virtio-blk-pci,drive=esp", "-no-reboot"]
            with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as vm:
                try:
                    log = vm.communicate(timeout=12)[0]
                except subprocess.TimeoutExpired:
                    vm.terminate()
                    log = vm.communicate(timeout=5)[0]
            self.assertIn(b"OPD2511 RAM check", log, log[-1200:])
            if result:
                self.assertIn(result, log, log[-1200:])
            else:
                self.assertIn(b"High RAM: CHECK", log)
                self.assertIn(b"FD: CHECK", log)
            self.assertIn(b"Returning to firmware", log)
