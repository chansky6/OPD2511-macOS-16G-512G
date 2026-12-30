"""Desktop-only diagnostics. Simulate ownership without a real scanout."""
import unittest

from test_controls import run_cpp


class NoticeTests(unittest.TestCase):
    def test_reason_keeps_desktop_driver_and_radio_guards(self):
        from test_board_io import base_args
        import board_io
        import system_ro
        base = base_args()
        self.assertEqual(system_ro.performance_args(base, "io-reason"),
                         system_ro.performance_args(base, "io-desktop"))
        self.assertEqual(board_io.dma("io-reason"), board_io.dma("io-desktop"))
        self.assertEqual(board_io.data_limit("io-reason"), 2 << 30)
        self.assertNotIn("io-reason", board_io.RADIO_MODES)
        self.assertEqual(board_io.profile("io-reason"), dict(board_io.profile("io-desktop"),
                         reset_notice=True, three_finger_data=True))
        for field in ("bt=1", "wifi=3", "audio=1", "data-persist=1", "vm_compressor=2"):
            with self.assertRaises(ValueError):
                system_ro.performance_args(base + " " + field, "io-reason")

    def test_no_write_to_a_busy_or_abandoned_scanout(self):
        run_cpp(self, r"""
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
static unsigned opd_offer_guard, opd2511_observation=1;
static uint64_t native_gop_gpu_offers=2, native_gop_gpu_completions=1;
static uint64_t native_gop_gpu_failures, native_gop_gpu_abandoned;
static uint32_t opd_ram_peak=1280, opd_ram_cap, opd_ram_oom;
static uint64_t native_ram_block_failures=0, compressed_swap_chunk_size=1u<<20;
static unsigned vm_page_free_count=51200, vm_swapfile_total_segs_used=8;
#define PAGE_SIZE 4096
static char row[64]={};
static bool bound = true;
static bool opd2511_wifi_row(const char *text){
    assert(opd_offer_guard);
    if(!bound)return false;
    assert(strlen(text)<48); strcpy(row,text); return true;
}
#include "OpdNotice.h"
int main(){
    assert(!opd2511_notice(1) && !opd_offer_guard && !row[0]);
    native_gop_gpu_abandoned=1;
    native_gop_gpu_completions=2;
    assert(!opd2511_notice(1) && !opd_offer_guard && !row[0]);
    native_gop_gpu_abandoned=0;
    opd_offer_guard=1;
    assert(!opd2511_notice(2) && opd_offer_guard && !row[0]);
    opd_offer_guard=0; bound=false;
    assert(!opd2511_notice(2) && !opd_offer_guard && !row[0]);
    bound=true;
    opd2511_observation=2;
    assert(!opd2511_notice(3) && !row[0]);
    opd2511_observation=1;
    assert(opd2511_notice(0) && !strcmp(row, "DATA1280 CAP0 OOM0 FREE200 SW8 E0"));
    assert(opd2511_notice(1) && !strcmp(row,"RESET GPU STOP"));
    assert(opd2511_notice(2) && !strcmp(row,"RESET XNU PANIC"));
    assert(opd2511_notice(3) && !strcmp(row,"RESET SYSTEM REQUEST"));
    assert(opd2511_notice(4) && !strcmp(row,"TIMER DUE"));
    assert(!opd2511_notice(5) && !opd_offer_guard);
    native_gop_gpu_offers=3;native_gop_gpu_failures=1;
    assert(!opd2511_notice(0) && opd2511_notice(1));
    native_gop_gpu_completions=0;
    assert(!opd2511_notice(1) && !opd_offer_guard);
}
""")
