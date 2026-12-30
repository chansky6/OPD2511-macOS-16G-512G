"""Offline Phase 7 output and ColorOS isolation, using tiny local files."""
import hashlib
import struct
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from uuid import UUID

import root_image


class RootImageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.output = self.base / "bundle"
        self.volumes = []
        for i, name in enumerate(("OS", "SystemOS", "App"), 1):
            file = self.base / name
            data = bytearray(8192)
            struct.pack_into("<4sIQ", data, 32, b"NXSB", 4096, 2)
            data[4128:4132] = b"APSB"
            identity = UUID(int=i)
            data[4336:4352] = identity.bytes
            file.write_bytes(data)
            self.volumes.append(root_image.Volume(
                name, file, str(identity), hashlib.sha256(data).hexdigest(),
                hashlib.sha384(data).hexdigest()))

    def test_reader_finds_three_read_only_disks_and_no_flash_target(self):
        report = root_image.assemble(self.volumes, self.output)
        raw = (self.output / "root.img").read_bytes()
        self.assertEqual(len(raw), 4194304)
        self.assertEqual(struct.unpack_from("<8sIIQ", raw), (b"SHNGROOT", 1, 3, 4194304))
        self.assertEqual(raw[4064:4096], hashlib.sha256(raw[:4064]).digest())
        for k, name in enumerate(("OS", "SystemOS", "App")):
            entry = struct.unpack_from("<32sQQII32s40s", raw, 24 + 128*k)
            at = (k + 1) << 20
            disk = (self.base / name).read_bytes()
            self.assertEqual(entry, (name.encode().ljust(32, b"\0"), at, 8192, 512, 1,
                                     hashlib.sha256(disk).digest(), bytes(40)))
            self.assertEqual(raw[at:at+8192], disk)
        self.assertEqual(report["image_sha256"], hashlib.sha256(raw).hexdigest())
        self.assertFalse(report["flash_ready"])
        self.assertIsNone(report["write_target"])

    def test_only_publish_disks_matching_both_manifests_and_apfs_identity(self):
        os_disk, *others = self.volumes
        for fault in (dict(sha384="00"*48), dict(sha256="00"*32), dict(uuid=str(UUID(int=5)))):
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                root_image.assemble([replace(os_disk, **fault), *others], self.output)
            self.assertFalse(self.output.exists())

    @unittest.skipUnless((root_image.ROOT / "inputs/phase7-runtime/data.dbr").is_file(),
                         "local runtime required")
    def test_data_seed_is_separate_and_overlay_reserves_bitmap_and_header(self):
        report = root_image.runtime()
        self.assertEqual(report["checked"], 23)
        self.assertEqual(report["data_bytes"], 68719476736)
        self.assertEqual(report["overlay_bytes"], 68721577984)
        self.assertEqual(report["trust_modules"], 4)
        self.assertEqual(report["addon_files"], 1020)
        self.assertFalse(report["device_tested"])
