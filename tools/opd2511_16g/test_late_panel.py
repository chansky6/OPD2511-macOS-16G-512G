"""Exercise the same gate and level limits used by both KTZ8869 buses."""
from pathlib import Path
import subprocess
import tempfile
import unittest


class PanelTests(unittest.TestCase):
    def test_desktop_must_run_and_both_initial_reads_must_succeed(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/"test"
            subprocess.run(["clang++","-std=c++17","-Wall","-Werror","-I", Path(__file__).parent,
                            "-x","c++","-","-o",exe], input="""
#include <cassert>
#include <cstdint>
#include "OpdPanel.h"
int main() {
    OpdPanelGate g{};
    for (unsigned i=0; i<300; i++) assert(!g.ready(false, i, false));
    for (unsigned i=0; i<10; i++) assert(!g.ready(true, 300, false));
    assert(!g.ready(true, 301, true));
    for (unsigned i=0; i<6; i++) assert(!g.ready(true, 302+i, false));
    assert(!g.ready(false, 310, false));
    assert(!g.ready(true, 311, false));
    for (unsigned i=0; i<5; i++) assert(!g.ready(true, 312+i, false));
    assert(g.ready(true, 317, false));
    OpdPanelControl p{};
    assert(!p.request(1024) && !p.allow && !p.active);
    assert(!p.initial(550,-1));
    assert(!p.initial(0,0));
    assert(!p.initial(2048,2048));
    assert(!p.initial(159,160));
    assert(p.initial(550,550));
    assert(!p.active && !p.request(0));
    assert(p.request(5) == 96 && p.active);
    assert(p.request(550) == 550);
    assert(p.request(9999) == 2047);
    p.fail();
    assert(!p.request(100) && !p.active && !p.allow);
}
""",text=True, check=True)
            subprocess.run([exe],check=True)

    def test_hardware_flags_match_comparison_and_exclude_sound(self):
        import board_io, system_ro
        from test_board_io import base_args
        base = base_args()
        prior = system_ro.performance_args(base, "io-panel")
        for name, extra in (("io-late", ""), ("io-live", " wifi=3")):
            line = system_ro.performance_args(base, name)
            self.assertEqual(line, prior+extra)
            self.assertLess(len(line) + len(system_ro.native.SYSTEM_PREFIX), 1024)
            self.assertFalse(board_io.profile(name)["sound"])
            self.assertTrue(board_io.profile(name)["after_dock"])
            self.assertEqual(board_io.profile(name)["wifi"], name=="io-live")
            self.assertFalse({"audio","adsp","battery","bt","usb"} & {a.partition("=")[0] for a in line.split()})

    def test_peripheral_kernel_flags_are_exclusive_and_never_select_a_pack_action(self):
        import sys
        cli = [sys.executable, "-B", Path(__file__).with_name("system_ro.py")]
        for args in [("build", "--late-panel", "--board"), ("build", "--board", "--gpu-only"),
                     ("verify", "--controls", "--late-panel"), ("pack-io-light", "--controls"),
                     ("verify", "--late-panel", "--performance"), ("pack-io-live", "--late-panel"),
                     ("pack-io-lock", "--board"), ("verify", "--interactive", "--controls"),
                     ("pack-io-ready", "--interactive")]:
            result = subprocess.run([*cli, *args], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("select only one kernel for build or verify", result.stderr)
