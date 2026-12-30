"""A tap locks only upon release. A long or interrupted press cannot also lock."""
import subprocess
import tempfile
import unittest
from pathlib import Path


class PowerKeyTests(unittest.TestCase):
    def test_short_long_fault_and_held_at_boot(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp)/"test"
            subprocess.run(["clang++", "-std=c++17", "-Wall", "-Werror", "-I", Path(__file__).parent,
                            "-x", "c++", "-", "-o", binary], input="""
#include <cassert>
#include <cstdint>
#include "OpdPowerKey.h"
int main() {
    OpdPowerKey key{};
    assert(!key.report(true,true,0,350));   // held during startup
    assert(!key.report(true,false,200,350));
    assert(!key.report(true,true,250,350));
    assert(key.report(true,false,350,350)==16);
    assert(!key.report(true,false,400,350));
    assert(!key.report(true,true,510,350));
    assert(!key.report(true,true,810,350));
    assert(key.report(true,true,860,350)==2);
    assert(key.report(true,true,1010,350)==2);
    assert(!key.report(true,false,1100,350));
    assert(!key.report(true,true,1450,350));
    assert(!key.report(false,false,1500,350));
    assert(!key.report(true,false,1550,350));
    assert(!key.report(true,true,1700,350));
    assert(!key.report(true,false,2500,350)); // no false tap after a scheduling gap
}
""", text=True, check=True)
            subprocess.run([binary], check=True)
