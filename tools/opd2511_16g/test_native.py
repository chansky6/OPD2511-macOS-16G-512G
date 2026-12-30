"""Exercise only local files and the firmware's allocation interface."""
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

import build
import native


class GuardTests(unittest.TestCase):
    def test_wifi_requires_two_complete_separate_dma_ranges(self):
        with tempfile.TemporaryDirectory() as tmp:
            inc = native.EDK / "MdePkg/Include"
            app = Path(tmp) / "check"
            subprocess.run(["clang", "-fshort-wchar", "-I", inc, "-I", inc / "AArch64",
                            "-I", Path(__file__).parent, "-Wall", "-Werror", "-O2",
                            "-x", "c", "-", "-o", app], text=True, check=True, input="""
#include <assert.h>
#define OPD_GPT_READ 1
#define OPD_WIFI_DMA 1
#include "native_guard.h"
int main(void) {
    EFI_MEMORY_DESCRIPTOR map[] = {
        {.Type=EfiConventionalMemory, .PhysicalStart=0xc5000000, .NumberOfPages=32},
        {.Type=EfiConventionalMemory, .PhysicalStart=0xb0000000, .NumberOfPages=32768},
        {.Type=EfiReservedMemoryType, .PhysicalStart=0xb7fff000, .NumberOfPages=0},
    };
    #define OK(held) dma_map_ok(map, sizeof(map), sizeof(map[0]), held)
    assert(OK(FALSE) && !OK(TRUE));
    map[0].Type=EfiLoaderData;
    assert(!OK(FALSE) && !OK(TRUE));
    map[1].Type=EfiLoaderData;
    assert(OK(TRUE));
    map[2].NumberOfPages=1;
    assert(!OK(TRUE));
    map[2].NumberOfPages=0;
    --map[1].NumberOfPages;
    assert(!OK(TRUE));
    ++map[1].NumberOfPages;
    map[0].Attribute=EFI_MEMORY_RUNTIME;
    assert(!OK(TRUE));
    assert(!usable_map(map, sizeof(map), sizeof(map[0]), TRUE));
    return 0;
}
""")
            subprocess.run([app], check=True)

    def test_recheck_refuses_a_hole_a_runtime_page_and_a_lost_reservation(self):
        with tempfile.TemporaryDirectory() as tmp:
            inc = native.EDK / "MdePkg/Include"
            app = Path(tmp) / "check"
            subprocess.run(["clang", "-fshort-wchar", "-I", inc, "-I", inc / "AArch64",
                            "-Wall", "-Werror", "-O2", Path(__file__).with_name("test_native.c"),
                            "-o", app], check=True)
            subprocess.run([app], check=True)


@unittest.skipUnless((build.OUT / "verified/kernel.macho").is_file(), "requires the BSD diagnostic")
class LayoutTests(unittest.TestCase):
    @unittest.skipUnless((build.OUT / "efi-inputs/inputs.json").exists(), "requires local mapped input")
    def test_v4_has_the_verified_diagnostic_and_no_external_ramdisk(self):
        with tempfile.TemporaryDirectory(dir=build.OUT) as tmp:
            out = Path(tmp) / "check"
            native.assemble(out, False)
            app = (out / "esp/EFI/BOOT/BOOTAA64.EFI").read_bytes()
            data = (out / "temporary.img").read_bytes()
            self.assertEqual(struct.unpack_from("<8sIIII", data), (b"ANDROID!", len(app), 0, 0, 1584))
            self.assertEqual(struct.unpack_from("<I", data, 40), (4,))
            self.assertEqual(data[4096:4096+len(app)], app)
            self.assertFalse(any(data[4096+len(app):]))
            self.assertIn((build.OUT / "efi-inputs/board.adt").read_bytes(), app)
            self.assertNotIn((build.OUT / "efi-inputs/virt.adt").read_bytes(), app)
            self.assertEqual(app.count((build.OUT / "efi-inputs/kernel.packed").read_bytes()), 1)

    def test_layout_matches_the_measured_darwinboot_addresses_and_zeros_unmapped_gaps(self):
        raw = (build.OUT / "verified/kernel.macho").read_bytes()
        image, entry = native.map_kernel(raw)
        self.assertEqual(native.BASE + len(image), 0x8d88f4000)
        self.assertEqual(entry, 0x8d4b88490)
        self.assertEqual(image[0x54b0000:0x5880000], bytes(0x3d0000))
        self.assertEqual(image[:0x8000], raw[:0x8000])
        broken = bytearray(raw)
        self.assertEqual(struct.unpack_from("<I", raw, 80), (5,))
        struct.pack_into("<Q", broken, 80+272, 0)
        with self.assertRaises(ValueError):
            native.map_kernel(broken)
        with self.assertRaises(ValueError):
            native.map_kernel(raw[:-1])


class SurveyTests(unittest.TestCase):
    def test_survey_rejects_holes_overlaps_and_nonconventional_memory(self):
        with tempfile.TemporaryDirectory() as tmp:
            inc = native.EDK / "MdePkg/Include"
            app = Path(tmp) / "survey"
            subprocess.run(["clang", "-fshort-wchar", "-I", inc, "-I", inc / "AArch64",
                            "-I", Path(__file__).parent, "-Wall", "-Werror", "-O2",
                            "-fsanitize=undefined,address", "-x", "c", "-", "-o", app],
                           text=True, check=True, input="""
#include <assert.h>
#define OPD_GPT_READ 1
#include "native_guard.h"
#define OPD_RADIO_SURVEY {2600,2752},{2800,3000}
#include "radio_survey.h"
#define FREE(a,b) {.Type=EfiConventionalMemory,.PhysicalStart=(a)*0x100000ULL,.NumberOfPages=(b)*256}
int main(void) {
    EFI_MEMORY_DESCRIPTOR map[] = {
        FREE(2600,150), FREE(2800,64), FREE(2864,64), FREE(2930,90),
        {.Type=EfiReservedMemoryType,.PhysicalStart=2700ULL<<20,.NumberOfPages=1},
        {.Type=EfiConventionalMemory,.PhysicalStart=2752ULL<<20,.NumberOfPages=48*256}
    };
    assert(!usable_map(map,sizeof(map),sizeof(map[0]),FALSE));
    assert(!dma_map_ok(map,sizeof(map),sizeof(map[0]),FALSE));
    CHAR8 out[30] = "X0000000000000000000000000000Y";
    #define TEST(s) do { survey_map(map, sizeof(map), sizeof(map[0]), out+1); \
        assert(out[0]=='X' && out[29]=='Y' && !__builtin_memcmp(out+1,s,28)); } while (0)
    TEST("2600100293007028000642864064");
    map[1].Attribute=EFI_MEMORY_RUNTIME;
    map[2].Type=EfiBootServicesData;
    map[3].Type=EfiLoaderData;
    TEST("2600100270104900000000000000");
    map[4].NumberOfPages=0;
    TEST("2600150000000000000000000000");
    map[0].Attribute=EFI_MEMORY_RO;
    TEST("0000000000000000000000000000");
    map[0].Attribute=0;
    map[0].NumberOfPages=MAX_UINT64;
    TEST("0000000000000000000000000000");
    return 0;
}
""")
            subprocess.run([app],check=True)
