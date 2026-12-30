"""Run the patched nm_gop::Client on the Mac GPU at the actual panel resolution."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import build
import prepare
from test_presenter import GOP
from system_ro import performance_args

METAL = prepare.ROOT / "out/opd2511-install/evidence/screen/performance/metal"
CLIENT = Path("objc/NativeAdrenoMetalV2/NativeAdrenoMetalV2.mm")


class ScanoutTests(unittest.TestCase):
    def test_conversion_uses_strict_paced_kernel_arguments(self):
        base = build.OUT / "efi-inputs/args.txt"
        args = base.read_text() if base.exists() else "smp=0 iceland-gpu=0 gpu-metal=0 svooc=0"
        self.assertEqual(performance_args(args, "gpu-convert"), performance_args(args, "gpu-paced"))
        self.assertEqual(performance_args(args, "gpu-meter"), performance_args(args, "gpu-paced") + " opgm=1")
        self.assertEqual(performance_args(args, "gpu-cache"), performance_args(args, "gpu-paced"))
        with self.assertRaises(ValueError):
            performance_args(args + " opgm=0", "gpu-meter")

    @unittest.skipUnless(sys.platform == "darwin" and (METAL / CLIENT).is_file(),
                         "needs Mac GPU and NativeMetal 7b8620c with patches 0016 through 0028")
    def test_opaque_gpu_swaps_and_bounds(self):
        for cached in (False, True):
            with self.subTest(cached=cached):
                self.run_client(cached)

    def run_client(self, cached):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            src = d / CLIENT
            src.parent.mkdir(parents=True)
            shutil.copyfile(METAL / CLIENT, src)
            prepare.apply_patch(d, "opd2511-16g/metal-scanout.patch")
            if cached:
                prepare.apply_patch(d, "opd2511-16g/metal-cached.patch")
            code = src.read_text()
            client = code[code.index("namespace nm_gop {"):code.index("}  // namespace nm_gop")+1]
            (d / "client.inc").write_text(client)
            subprocess.run(["xcrun", "clang++", "-std=c++20", "-O2", "-fobjc-arc",
                            *(["-DOPD_TEST_CACHE"] if cached else []),
                            "-I", d, "-I", GOP, Path(__file__).with_suffix(".mm"),
                            "-framework", "Foundation", "-framework", "Metal", "-framework", "IOKit",
                            "-o", d / "test"], check=True)
            subprocess.run([d / "test"], check=True)

    @unittest.skipUnless((build.INPUTS/"phase7-runtime/desktop-addon.bin").is_file(),
                         "needs pinned runtime")
    def test_overlay_preserves_all_other_owner_files(self):
        import metal_scanout as metal
        base = (build.INPUTS / "phase7-runtime/desktop-addon.bin").read_bytes()
        files = metal.unpack(base)
        self.assertEqual(len(files), 1020)
        self.assertEqual(len([f for f in files if f.endswith(".nmir3")]), 996)
        self.assertEqual(metal.unpack(metal.pack(files)), files)
        with self.assertRaises(ValueError):
            metal.unpack(base[:-1])
        for key in (metal.PREFIX + "Info.plist", next(f for f in files if f.endswith(".nmir3")),
                    next(f for f in files if not f.startswith(metal.PREFIX))):
            updated = {**files, key: (files[key][0], b"invalid")}
            with self.assertRaises(ValueError):
                metal.check_delta(files, updated)

    def test_staged_runtime_changes_only_driver_and_its_trust_entry(self):
        self.verify_overlay("gpu-convert", False)

    def test_cached_overlay_and_original_are_not_interchangeable(self):
        self.verify_overlay("gpu-meter", True)

    def test_no_meter_uses_identical_kernel_and_gpu_runtime(self):
        from system_ro import GPU_PACED
        source = GPU_PACED / "gpu-meter"
        target = GPU_PACED / "gpu-cache"
        if not target.is_dir():
            self.skipTest("needs packaged GPU cache overlay")
        self.verify_overlay("gpu-cache", True)
        for part in ("runtime/layout.json", "device/payload.h"):
            before = (source / part).read_bytes()
            after = (target / part).read_bytes()
            if part.endswith(".h"):
                before = before.split(b"#define XNU_ARGS ")[1]
                after = after.split(b"#define XNU_ARGS ")[1]
                self.assertEqual(before.count(b" opgm=1"), 1)
                before = before.replace(b" opgm=1", b"")
            self.assertEqual(before, after)
        self.assertEqual((source / "runtime/payload.bin").read_bytes()[32768:],
                         (target / "runtime/payload.bin").read_bytes()[32768:])

    def verify_overlay(self, mode, cached):
        import json
        import metal_scanout as metal
        from system_ro import GPU_PACED
        path = GPU_PACED / mode / "runtime"
        if not (path / "layout.json").is_file():
            self.skipTest("needs packaged GPU conversion overlay")
        layout = json.loads((path / "layout.json").read_text())
        raw = (path / "payload.bin").read_bytes()
        parts = {}
        for item in layout["mappings"]:
            offset = item["address"] - layout["tree_address"]
            parts[item["name"]] = raw[offset:offset + item["size"]]
        self.assertEqual(parts["PackedRAMDisk"], (metal.RUNTIME / "data.dbr").read_bytes())
        base = (metal.RUNTIME / "owner-trust.bundle").read_bytes()
        metal.check_trust(base, parts["TrustCache"], cached=cached)
        with self.assertRaises(ValueError):
            metal.check_trust(base, parts["TrustCache"], cached=not cached)
        for i in (32, -7):
            bad = bytearray(parts["TrustCache"])
            bad[i] ^= 1
            with self.assertRaises(ValueError):
                metal.check_trust(base, bad, cached=cached)
        original = metal.unpack((metal.RUNTIME / "desktop-addon.bin").read_bytes())
        updated = metal.unpack(parts["GpuAddon"])
        metal.check_delta(original, updated, cached=cached)
        with self.assertRaises(ValueError):
            metal.check_delta(original, updated, cached=not cached)
        for key in (metal.PREFIX + "Info.plist", metal.PREFIX + metal.EXE):
            bad = {**updated, key: (updated[key][0], b"invalid")}
            with self.assertRaises(ValueError):
                metal.check_delta(original, bad, cached=cached)
