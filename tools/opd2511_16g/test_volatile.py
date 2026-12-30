"""Offline tests of the Data driver staged for the read-only boot package."""
from pathlib import Path
import subprocess
import tempfile
import unittest

import storage_read
from prepare import ROOT


class VolatileDataTests(unittest.TestCase):
    def test_large_seed_is_writable_in_ram_without_a_store(self):
        ram = ROOT / "out/opd2511-16g/UniXNU/drivers/RamBlock"
        if not (ram / "SeedDisk.h").is_file():
            self.skipTest("requires the local RamBlock checkout")
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "test"
            subprocess.run(["clang++", "-std=c++17", "-O2", "-Wall", "-Werror", "-isystem", ram,
                            storage_read.HERE / "test_volatile.cpp", "-o", exe], check=True)
            subprocess.run([exe], check=True)
