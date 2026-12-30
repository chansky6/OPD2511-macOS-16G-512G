"""Bounded RAM Data, including a host-only fixture for a clean checkout."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from prepare import ROOT
from test_board_io import base_args
import system_ro


class RamDataTests(unittest.TestCase):
    def test_no_swap_preserves_desktop_and_gated_radio(self):
        words = base_args()
        before = system_ro.performance_args(words, "io-peach")
        current = system_ro.performance_args(words, "io-data")
        self.assertEqual(current, before + " vm_compressor=2")
        self.assertLess(len((system_ro.native.SYSTEM_PREFIX + current).encode()), 1024)
        for arg in ("vm_compressor=2", "vm_compressor=4", "data-persist=1", "data-reset=1"):
            with self.assertRaises(ValueError):
                system_ro.performance_args(words + " " + arg, "io-data")

    def test_reclaim_restores_only_default_vm_policy(self):
        import board_io
        base = base_args()
        mode = "io-reclaim"
        line = system_ro.performance_args(base, mode)
        self.assertEqual(line, system_ro.performance_args(base, "io-peach"))
        self.assertEqual(line + " vm_compressor=2", system_ro.performance_args(base, "io-data"))
        self.assertEqual(board_io.data_limit(mode), 2 << 30)
        self.assertEqual(board_io.kernel_sha(mode), board_io.DATA_KERNEL)
        self.assertEqual(board_io.profile(mode), board_io.profile("io-data"))
        self.assertEqual(system_ro.QUEUE_DIRS[mode], system_ro.QUEUE_DIRS["io-data"])
        for extra in ("vm_compressor=2", "vm_compressor=4", "data-persist=1", "data-reset=1"):
            with self.assertRaises(ValueError):
                system_ro.performance_args(base + " " + extra, mode)

    def test_desktop_has_no_wireless_start_path(self):
        import board_io
        base = base_args()
        mode = "io-desktop"
        args = system_ro.performance_args(base, mode).split()
        expected = system_ro.performance_args(base, "io-reclaim").split()
        expected.remove("wifi=3")
        self.assertEqual(args, expected)
        self.assertFalse(set(w.split("=")[0] for w in args) & {"bt", "wifi", "audio", "adsp"})
        self.assertNotIn(mode, board_io.RADIO_MODES)
        self.assertFalse(board_io.profile(mode)["wifi"])
        self.assertFalse(board_io.profile(mode).get("manual_radio"))
        self.assertEqual(board_io.data_limit(mode), 2 << 30)
        self.assertEqual(board_io.kernel_sha(mode), board_io.DATA_KERNEL)
        self.assertEqual(board_io.dma(mode), board_io.dma("io-reclaim"))
        for extra in ("wifi=3", "audio=3", "bt=2", "vm_compressor=2", "data-persist=1"):
            with self.assertRaises(ValueError):
                system_ro.performance_args(base + " " + extra, mode)

    def test_actual_seed_or_standalone_fixture(self):
        here = Path(__file__).resolve().parent
        ram = ROOT / "out/opd2511-16g/UniXNU/drivers/RamBlock"
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            if not (ram / "SeedDisk.h").is_file():
                ram = out
                (out / "SeedDisk.h").write_text("""
#pragma once
#include <cstdint>
struct SeedDisk {
    uint64_t bytes, count, capacity, resident, *index;
    uint8_t **page;
    const uint8_t *find(uint64_t i) const {
        return count && i == index[0] ? page[0] : nullptr;
    }
};
""")
            exe = out / "test"
            subprocess.run(["clang++", "-std=c++17", "-O1", "-Wall", "-Werror",
                            "-fsanitize=address,undefined", "-isystem", ram,
                            here / "test_ram_data.cpp", "-o", exe], check=True)
            subprocess.run([exe], check=True)


if __name__ == "__main__":
    unittest.main()
