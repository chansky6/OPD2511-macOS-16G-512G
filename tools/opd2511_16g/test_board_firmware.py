"""Offline tests against the OPD2511 owner firmware and the project's real MDT reader."""
from pathlib import Path
import subprocess
import tempfile
import unittest

import build
import metal_scanout
import system_ro


@unittest.skipUnless((build.INPUTS/"firmware-OPD2511.json").is_file(), "needs the owner's firmware")
class BoardFirmwareTests(unittest.TestCase):
    def test_only_allow_verified_paths_and_bytes(self):
        import board_firmware as fw
        rows = fw.records()
        item = "wifi-fw/amss20.bin"
        b = (build.INPUTS/item).read_bytes()
        self.assertEqual(fw.validate(rows, item, b), b)
        for path, body in (("wifi-fw/../wifi-fw/amss20.bin", b), (item, b[:-1]),
                           (item, bytes([b[0]^1])+b[1:]), ("wifi-fw/phy_ucode20.elf", b)):
            with self.assertRaises(ValueError):
                fw.validate(rows, path, body)

    def test_split_dsp_files_fit_both_physical_regions(self):
        import board_firmware as fw
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            src = system_ro.GPU_PACED/"checkouts/UniXNU-sheng/package"
            subprocess.run(["clang", "-std=c11", "-Wall", "-Werror", "-O2", "-I", src,
                            Path(__file__).with_suffix(".c"), src/"QcomMdt.c", "-o", out/"check"], check=True)
            for name, (pa, length) in fw.DSP.items():
                blob = fw.assemble(name)
                (out/name).write_bytes(blob)
                subprocess.run([out/"check", out/name, build.INPUTS/f"adsp-fw/{name}.mdt",
                                hex(pa), hex(length)], check=True)
                with self.assertRaises(ValueError):
                    fw.assemble(name, limit=length//4)

    def test_no_ufs_firmware_reads_and_no_boot_tone(self):
        import board_firmware as fw
        pkg = system_ro.GPU_PACED/"checkouts/iceland/package"
        sources = fw.driver_sources(pkg)
        source = ''.join(sources.values())
        for key in ("native_ufs_part_", "fat_open(", "mountModem(", "modemraw:", '"modem:"',
                    "a->tone = true", "endTone"):
            self.assertNotIn(key, source)
        for name in fw.WIFI:
            self.assertIn("/private/var/ngpu/firmware/wifi/peach/"+name, source)
        self.assertIn('"/private/var/ngpu/firmware/audio"', source)
        self.assertIn("authenticateHeader(adsp", source)
        self.assertIn("if (want & ShengAudioOutputRunning)", source)

    def test_staged_files_do_not_replace_desktop_or_extend_trust_for_firmware(self):
        import board_firmware as fw
        with tempfile.TemporaryDirectory() as tmp:
            base = metal_scanout.runtime_parts(Path(tmp), cached=True)
            before = metal_scanout.unpack(base["GpuAddon"])
            radio = fw.overlay(base, Path(tmp), radio=True)
            self.assertEqual(radio["TrustCache"], base["TrustCache"])
            after = metal_scanout.unpack(radio["GpuAddon"])
            self.assertEqual({k: after[k] for k in before}, before)
            self.assertEqual(after.keys()-before.keys(), {"firmware/wifi/peach/"+f for f in fw.WIFI} |
                             {"firmware/bt/"+f for f in fw.BT})
            mixed = fw.overlay(radio, Path(tmp), audio=True)
            combined = metal_scanout.unpack(mixed["GpuAddon"])
            self.assertEqual({k: combined[k] for k in after}, after)
            self.assertIn(fw.HAL_DEST+"MacOS/ShengAudio", combined)
            self.assertEqual(metal_scanout.modules(mixed["TrustCache"])[:-1],
                             metal_scanout.modules(base["TrustCache"]))
            with self.assertRaises(ValueError):
                fw.overlay(radio, Path(tmp), radio=True)
