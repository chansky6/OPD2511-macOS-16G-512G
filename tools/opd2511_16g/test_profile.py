"""Offline checks. Run with python3 -B -m unittest discover -s tools/opd2511_16g."""
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

import build
import firmware
import prepare
import storage


CLI = [sys.executable, "-B", str(Path(__file__).resolve().with_name("build.py"))]


class CliTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("OPD2511_REBUILD_DIR") or (build.OUT / "verified").is_dir(),
                         "requires a local diagnostic build or OPD2511_REBUILD_DIR")
    def test_clean_rebuild_yields_only_a_verified_diagnostic_bundle(self):
        out = build.OUT
        if os.environ.get("OPD2511_REBUILD_DIR"):
            out = Path(os.environ["OPD2511_REBUILD_DIR"]).resolve()
            subprocess.run([*CLI, "build", "--out", out], check=True, cwd=prepare.ROOT)
        result = subprocess.check_output([*CLI, "verify", "--out", out], text=True)
        report = json.loads(result)
        self.assertFalse(report["flash_ready"])
        self.assertIsNone(report["write_target"])
        self.assertEqual(report["kernel"]["ufs_rejected"], ["init", "read", "write", "sync"])
        self.assertIn("DarwinBoot", report["uefi_modules"])
        self.assertEqual({p.name for p in (out / "verified").iterdir()},
                         {"opd2511.dtb", "SILICIUM_UEFI.fd", "kernel.macho", "kernel.json",
                          "profile.json", "SHA256SUMS"})

    def test_rebuild_does_not_overwrite_a_previous_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "previous"
            marker.write_bytes(b"keep")
            run = subprocess.run([*CLI, "build", "--out", tmp], capture_output=True, text=True)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("already exists", run.stderr)
            self.assertEqual(marker.read_bytes(), b"keep")


def machine():
    return {
        "device": {"ro.product.model": "OPD2511", "ro.product.device": "OP6546L1",
                   "ro.soc.model": "SM8850P", "ro.boot.slot_suffix": "_a",
                   "ro.build.display.id": "OPD2511_16.0.10.500(CN01)"},
        "system_ram": [["0xc4800000", "0xd77fffff"], ["0x8c0000000", "0xbffdbefff"]],
        "memory_reg": [["0xc4800000", "0xd77fffff"], ["0x8c0000000", "0x9ffffffff"],
                       ["0xa00000000", "0xbffffffff"]],
        "ufs_blocks": 124444672, "ufs_block_bytes": 4096,
        "rawdump": [49736, 115271], "userdata": [4444908, 124444666],
        "unixnu_exists": False,
    }


class MachineTests(unittest.TestCase):
    def test_only_uses_high_memory_between_heap_and_firmware(self):
        facts = machine()
        self.assertEqual(prepare.memory_window(facts), (0x8d0000000, 8 << 30))
        facts["system_ram"][1:] = [["0x8c0000000", "0x97fffffff"],
                                    ["0x980001000", "0xbffdbefff"]]
        with self.assertRaisesRegex(ValueError, "system_ram"):
            prepare.memory_window(facts)

    def test_rejects_substituted_gpu_blob_before_staging(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "gpu-fw").mkdir()
            (root / "gpu-fw/gen80200_zap.mbn").write_bytes(b"other build")
            with self.assertRaisesRegex(ValueError, "gen80200_zap.mbn"):
                prepare.check_firmware(root)


@unittest.skipUnless((prepare.ROOT / "inputs/references/iceland-4600ec2").is_dir()
                     and (prepare.ROOT / "inputs/firmware-OPD2511.json").is_file(),
                     "requires local OPD2511 inputs")
class BoardBuildTests(unittest.TestCase):
    def test_no_ufs_controller_is_advertised_by_the_diagnostic_board(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            prepare.stage_board(prepare.ROOT / "inputs", out)
            for node in ("/soc@0/ufshc@1d84000", "/soc@0/phy@1d80000"):
                result = subprocess.check_output(["fdtget", "-ts", out / "opd2511.dtb",
                                                  node, "status"], text=True)
                self.assertEqual(result.strip(), "disabled")

    def test_board_builds_an_8_gib_dtb_without_an_android_write_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            prepare.stage_board(prepare.ROOT / "inputs", out)
            board = tomllib.loads((out / "iceland/board.toml").read_text())
            self.assertNotIn("userdata", board)
            self.assertEqual(board["payload"]["runtime"]["data_gib"], 64)
            self.assertIn("window-auto=0", board["payload"]["kernel_args"])
            self.assertIn("0x8c0000000:0x10000000",
                          board["payload"]["adt"]["owned_memory_outside_reserved"])
            self.assertEqual(board["payload"]["adt"]["owned_memory_floor"], "0x8d0000000")
            self.assertEqual(board["firmware"]["config"], "opd2511")
            config = (out / "iceland/configs/iceland_macos_defconfig").read_text()
            self.assertIn("CONFIG_XNU_OWNER_DATA_MOUNT=n", config)
            series = out / "iceland/patches/xnu-12377/series"
            self.assertEqual(series.read_text().splitlines()[-2:],
                             ["opd2511-no-ufs.patch", "opd2511-before-vfs.patch"])
            cells = subprocess.check_output(["fdtget", "-tx", out / "opd2511.dtb",
                                             "/memory@8d0000000", "reg"], text=True)
            self.assertEqual(cells.split(), ["8", "d0000000", "2", "0"])


BUILT = build.OUT / "checkouts"
XNU_OUT = BUILT / "UniXNU/out/iceland/macos-27.3-26C5035r/iceland_macos"
UFS_OBJECT = XNU_OUT / ("tree/build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/"
                        "pexpert/DEVELOPMENT/pe_kprintf.o")


@unittest.skipUnless(UFS_OBJECT.exists(), "requires a built diagnostic object")
class KernelTests(unittest.TestCase):
    @unittest.skipUnless((prepare.ROOT / "out/opd2511-pre-vfs/verified/kernel.macho").is_file(),
                         "needs the early build missing its HVC instruction")
    def test_missing_reset_instruction_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "PSCI"):
            build.verify_kernel(prepare.ROOT / "out/opd2511-pre-vfs/verified/kernel.macho")

    @unittest.skipUnless((prepare.ROOT / "out/opd2511-16g-high/verified/kernel.macho").is_file(),
                         "needs the earlier build without the BSD checkpoint")
    def test_earlier_kernel_would_run_storage_and_power_initialization(self):
        with self.assertRaisesRegex(ValueError, "before VFS"):
            build.verify_kernel(prepare.ROOT / "out/opd2511-16g-high/verified/kernel.macho")

    @unittest.skipUnless((XNU_OUT / "kernel/kernel.macho").exists(),
                         "requires a prelinked kernel")
    def test_prelinked_kernel_keeps_ufs_disabled_and_embeds_the_measured_firmware(self):
        report = build.verify_kernel(XNU_OUT / "kernel/kernel.macho")
        self.assertEqual(report["ufs_rejected"], ["init", "read", "write", "sync"])
        self.assertEqual(len(report["firmware"]), 5)
        self.assertFalse(report["loadable"])
        self.assertFalse(report["runtime_qualified"])

    def test_all_four_ufs_entry_points_fail_without_io(self):
        self.assertEqual(build.verify_ufs(UFS_OBJECT), ["init", "read", "write", "sync"])
        with tempfile.TemporaryDirectory() as folder:
            changed = Path(folder) / "changed.o"
            # Change return -1 to return 0 in the compiled code.
            raw = UFS_OBJECT.read_bytes()
            changed.write_bytes(raw.replace(bytes.fromhex("00008012c0035fd6"),
                                            bytes.fromhex("00008052c0035fd6")))
            with self.assertRaisesRegex(ValueError, "UFS"):
                build.verify_ufs(changed)


class LayoutTests(unittest.TestCase):
    @unittest.skipUnless((prepare.ROOT / "inputs/OPD2511-preflight.json").is_file(),
                         "requires the local OPD2511 backup")
    def test_boot_slot_disk_must_keep_both_original_images(self):
        pre = json.loads((prepare.ROOT / "inputs/OPD2511-preflight.json").read_text())
        path = prepare.ROOT / pre["backup"]["directory"] / "gpt"
        primary = (path / "sde-primary.bin").read_bytes()
        mirror = (path / "sde-backup.bin").read_bytes()
        result = storage.inspect_boot_gpt(primary, mirror)
        self.assertEqual(result["boot_a"], [120102, 144677])
        self.assertEqual(result["boot_b"], [379830, 404405])
        damaged = bytearray(primary)
        damaged[8192 + 11 * 128 + 54] ^= 1
        with self.assertRaisesRegex(ValueError, "CRC"):
            storage.inspect_boot_gpt(damaged, mirror)
        self.assertEqual(primary, (path / "sde-primary.bin").read_bytes())
        self.assertEqual(mirror, (path / "sde-backup.bin").read_bytes())

    @unittest.skipUnless((prepare.ROOT / "inputs/OPD2511-preflight.json").is_file(),
                         "requires the local OPD2511 backup")
    def test_cli_check_reports_the_real_backup_without_a_write_target(self):
        result = subprocess.check_output([*CLI, "check"], text=True)
        report = json.loads(result)
        self.assertEqual(report["android_slot"], "_a")
        self.assertEqual(report["overlaps"], ["userdata"])
        self.assertEqual(report["free_blocks"], 0)
        self.assertEqual(set(report["protected_boot"]), {"boot_a", "boot_b"})
        self.assertFalse(report["flash_ready"])
        self.assertIsNone(report["write_target"])

    def test_rejects_the_256_gb_install_region_inside_coloros(self):
        with self.assertRaisesRegex(ValueError, "userdata"):
            storage.check_region((36687872, 61853690), {"userdata": (4444908, 124444666)})

    def test_inclusive_boundary(self):
        with self.assertRaisesRegex(ValueError, "userdata"):
            storage.check_region((99278592, 124444415), {"userdata": (4444908, 99278592)})

    def test_preview_never_assigns_an_occupied_lba(self):
        plan = storage.preview(machine(), {"rawdump": (49736, 115271),
                               "userdata": (4444908, 124444666)})
        self.assertEqual(plan["simulated_tail"], [99278592, 124444415])
        self.assertEqual(plan["overlaps"], ["userdata"])
        self.assertIsNone(plan["write_target"])

    @unittest.skipUnless((prepare.ROOT / "inputs/OPD2511-preflight.json").is_file(),
                         "requires a local GPT backup")
    def test_real_gpt_is_unchanged_and_a_damaged_mirror_fails(self):
        pre = json.loads((prepare.ROOT / "inputs/OPD2511-preflight.json").read_text())
        path = prepare.ROOT / pre["backup"]["directory"] / "gpt"
        original = (path / "sda-primary.bin").read_bytes()
        mirror = (path / "sda-backup.bin").read_bytes()
        result = storage.inspect_gpt(machine(), original, mirror)
        self.assertEqual(result["overlaps"], ["userdata"])
        self.assertEqual((path / "sda-primary.bin").read_bytes(), original)
        damaged = bytearray(mirror)
        damaged[80] ^= 1
        with self.assertRaisesRegex(ValueError, "CRC"):
            storage.inspect_gpt(machine(), original, damaged)


class FirmwareTests(unittest.TestCase):
    @unittest.skipUnless((prepare.ROOT / "out/opd2511-16g-rev2/verified/SILICIUM_UEFI.fd").is_file(),
                         "requires the earlier firmware build")
    def test_rejects_loader_that_ignores_memory_floor(self):
        image = (prepare.ROOT / "out/opd2511-16g-rev2/verified/SILICIUM_UEFI.fd").read_bytes()
        with self.assertRaisesRegex(ValueError, "memory floor"):
            firmware.inspect_modules(image, firmware.offline_fdt(prepare.ROOT / "inputs"))

    @unittest.skipUnless((BUILT / "uefi/Build/opd2511Pkg/DEBUG_CLANGPDB/FV/SILICIUM_UEFI.fd").is_file(),
                         "requires a built OPD2511 firmware")
    def test_firmware_rejects_low_address_regressions_in_the_binary(self):
        fd = BUILT / "uefi/Build/opd2511Pkg/DEBUG_CLANGPDB/FV/SILICIUM_UEFI.fd"
        original = fd.read_bytes()
        firmware.verify_fd(original)
        for new, old in ((0xAD0100000, 0xC6900000), (0xAE0000000, 0xC7800000)):
            damaged = original.replace(struct.pack("<Q", new), struct.pack("<Q", old), 1)
            with self.assertRaisesRegex(ValueError, "address"):
                firmware.verify_fd(damaged)

    def test_fdt_drops_old_kernel_state_and_keeps_memory(self):
        raw = subprocess.check_output(["dtc", "-q", "-I", "dts", "-O", "dtb"], input=b"""
        /dts-v1/;
        / {
            model = "Qualcomm Technologies, Inc. Canoe MTP,iceland";
            chosen { bootargs = "stale"; kaslr-seed = <1 2>; linux,initrd-start = <3>; };
            memory { reg = <8 0xc0000000 3 0x40000000>; };
        };""")
        clean = firmware.sanitize_fdt(raw)
        self.assertNotIn(b"stale", clean)
        self.assertNotIn(b"kaslr-seed", clean)
        self.assertNotIn(b"linux,initrd-start", clean)
        self.assertIn(b"memory", clean)

    @unittest.skipUnless((prepare.ROOT / "inputs/opd2511-local.dtb").is_file(),
                         "requires local OPD2511 FDT")
    def test_uefi_selects_local_fdt_and_excludes_persistent_logging(self):
        source = prepare.ROOT / "inputs/references/uefi-opd2511"
        pkg = Path("Platforms/OPPO/opd2511Pkg")
        with tempfile.TemporaryDirectory() as folder:
            uefi = Path(folder)
            shutil.copytree(source / pkg, uefi / pkg)
            (uefi / "Resources/Configs").mkdir(parents=True)
            shutil.copyfile(source / "Resources/Configs/opd2511.toml",
                            uefi / "Resources/Configs/opd2511.toml")
            firmware.stage_platform(prepare.ROOT / "inputs", uefi)
            board = uefi / pkg
            blob = board / "FdtBlob/opd2511-local.dtb"
            for node in ("/soc/ufshc@1d84000", "/soc/ufsphy_mem@1d80000"):
                status = subprocess.check_output(["fdtget", "-ts", blob, node, "status"], text=True)
                self.assertEqual(status.strip(), "disabled")
            fdf = (board / "opd2511.fdf").read_text()
            self.assertIn("opd2511Pkg/FdtBlob/opd2511-local.dtb", fdf)
            self.assertNotIn("Opd2513UfsLogDxe", fdf)
            self.assertNotIn("Opd2513UfsLogDxe", (board / "Include/APRIORI.inc").read_text())
            facts = json.loads((prepare.ROOT / "inputs/device-OPD2511-16-512.json").read_text())
            source = (board / "Library/MemoryMapLib/MemoryMapLib.c").read_text()
            firmware.check_uefi_memory(source, facts)
            with self.assertRaisesRegex(ValueError, "overlap"):
                firmware.check_uefi_memory(source.replace("0x8D0000000ULL", "0x8CFFFF000ULL"), facts)
            self.assertIn('0xAD0100000ULL', source)
            self.assertIn('0xAE0000000ULL', source)
            with self.assertRaisesRegex(ValueError, "Fastboot"):
                firmware.check_uefi_memory(source.replace("0xAD0100000ULL", "0xC6900000"), facts)
            with self.assertRaisesRegex(ValueError, "Fastboot"):
                firmware.check_uefi_memory(source.replace("0xAE0000000ULL", "0xC7800000"), facts)

    def test_firmware_validation_rejects_an_empty_rom(self):
        with self.assertRaisesRegex(ValueError, "FV"):
            firmware.verify_fd(bytes(0x300000))


@unittest.skipUnless((build.OUT / "verified/SILICIUM_UEFI.fd").is_file(),
                     "requires a compiled OPD2511 firmware volume")
class BuiltFirmwareTests(unittest.TestCase):
    def test_binary_has_the_local_device_tree(self):
        fd = build.OUT / "verified/SILICIUM_UEFI.fd"
        image = fd.read_bytes()
        dtb = firmware.offline_fdt(prepare.ROOT / "inputs")
        modules = firmware.inspect_modules(image, dtb)
        self.assertIn("DarwinBoot", modules)
        with self.assertRaisesRegex(ValueError, "device tree"):
            firmware.inspect_modules(image, b"incorrect-device-tree")
