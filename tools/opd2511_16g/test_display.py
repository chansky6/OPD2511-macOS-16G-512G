"""Exercise the diagnostic panel with a memory-backed, padded GOP surface."""
import subprocess
import tempfile
import unittest
from pathlib import Path


class DisplayTests(unittest.TestCase):
    def test_panel_checks_exact_gop_bounds_and_stops_at_handoff(self):
        with tempfile.TemporaryDirectory() as d:
            app = Path(d) / "check"
            subprocess.run(["clang", "-std=c11", "-O2", "-Wall", "-Werror",
                            "-fsanitize=address,undefined", Path(__file__).with_suffix(".c"),
                            "-o", app], check=True)
            subprocess.run([app], check=True)
