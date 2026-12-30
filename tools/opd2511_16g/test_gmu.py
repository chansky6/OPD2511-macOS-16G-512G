"""Arm64e interoperability test for the target Adreno archive."""
import unittest

from gmu_abi import exercise, fixture
import system_ro


class GmuTests(unittest.TestCase):
    @unittest.skipUnless(fixture(system_ro.MONITORED)[1].is_file(), 'needs the local monitored GPU build')
    def test_xnu_driver_callbacks_in_arm64e_guest(self):
        self.assertEqual(exercise(system_ro.MONITORED), b'BRK')
