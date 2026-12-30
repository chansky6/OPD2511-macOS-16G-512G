"""Validate an offline network package. Never access a radio or a saved network."""
import plistlib
from pathlib import Path
import tempfile
import unittest

import metal_scanout
import board_firmware
import board_wifi as wifi


@unittest.skipUnless(wifi.PRODUCT.is_file() and (metal_scanout.RUNTIME / "desktop-addon.bin").is_file(),
                     "needs the local signed Wi-Fi client and desktop runtime")
class WirelessTests(unittest.TestCase):
    def test_requires_the_macos_daemon_and_a_profile_free_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            base = metal_scanout.runtime_parts(folder, cached=True)
            before = metal_scanout.unpack(base["GpuAddon"])
            result = wifi.overlay(base, folder)
            files = metal_scanout.unpack(result["GpuAddon"])
            new = files.keys()-before.keys()
            self.assertEqual(new, {wifi.EXE, wifi.CONFIG, wifi.JOB} |
                             {"firmware/wifi/peach/"+f for f in board_firmware.WIFI})
            self.assertEqual(files[wifi.CONFIG], (0o600, b"ap_scan=1\n"))
            job = plistlib.loads(files[wifi.JOB][1])
            self.assertEqual(job["ProgramArguments"], ["/private/var/ngpu/"+wifi.EXE, "-Dsheng", "-ien0",
                                                      "-c/private/var/ngpu/"+wifi.CONFIG, "-q", "-s"])
            self.assertTrue(job["RunAtLoad"] and job["KeepAlive"])
            self.assertEqual(metal_scanout.modules(result["TrustCache"])[:-1], metal_scanout.modules(base["TrustCache"]))
            wifi.check(result)
            for path in (wifi.CONFIG, wifi.JOB, wifi.EXE, "firmware/wifi/peach/bdwlan.elf"):
                changed = files.copy()
                del changed[path]
                with self.assertRaises(ValueError):
                    wifi.check(dict(result, GpuAddon=metal_scanout.pack(changed)))
            with self.assertRaises(ValueError):
                wifi.check(dict(result, TrustCache=base["TrustCache"]))
