"""Regression for a deferred GPU offer before any vsync subscription."""
import unittest

import gpu_only
from test_controls import run_cpp
from test_presenter import GOP


@unittest.skipUnless((GOP/"NativeLegacyDisplay.cpp").is_file(), "needs the pinned display source")
class QueueTests(unittest.TestCase):
    def test_cancelled_offer_does_not_reboot_an_idle_desktop(self):
        """Run the built-in display cancellation callback and heartbeat together."""
        from pathlib import Path
        import subprocess
        import tempfile

        code = gpu_only.retry_queue(gpu_only.display((GOP/"NativeLegacyDisplay.cpp").read_text()),
                                    cancel_guard=True)
        start = code.index("    bool cancelSwapsAfterTimeout()")
        end = code.index("\n    }\n#endif", start)
        cancel = code[start:end].replace(" override", "") + "\n    }"
        fixture = (GOP/"Test/check-fence-wait.py").read_text()
        host = fixture.split("harness = r'''")[1].split("static void query(")[0]
        host = host.replace("struct Display {", """
#define NATIVE_LEGACY_MACOS 1
#include "OpdGpuProgress.h"
static unsigned opd_gpu_waiting;
struct Display {
    bool primary = true;
""")
        host = host.replace('#include "methods.inc"', cancel)
        with tempfile.TemporaryDirectory() as work:
            exe = Path(work)/"cancel"
            subprocess.run(["clang++", "-std=c++17", "-fsanitize=address,undefined",
                            "-I", GOP, "-I", Path(__file__).parent, "-x", "c++",
                            "-", "-o", exe], text=True, check=True, input=host + r"""
int main() {
    Display main, secondary;
    secondary.primary = false;
    OriginalLegacySwapRequest request{};
    main.validated[0] = &request;
    main.timedKickDeferred = true;
    opd_gpu_waiting = 1;
    OpdGpuProgress progress{};
    for (unsigned t=1; t<=5; ++t)
        assert(!progress.stalled(t, opd_gpu_waiting, 44, 44, false));
    assert(!secondary.cancelSwapsAfterTimeout());
    assert(opd_gpu_waiting && main.timedKickDeferred);
    assert(!main.cancelSwapsAfterTimeout());
    assert(!main.validated[0] && !main.timedKickDeferred);
    for (unsigned t=6; t<=180; ++t) {
        if (progress.stalled(t, opd_gpu_waiting, 44, 44, false)) {
            fprintf(stderr, "cancelled frame tripped the idle GPU watchdog at tick %u\n", t);
            return 1;
        }
    }
    // Cancelling a deferred submission must not hide a real GPU hang.
    for (unsigned t=181; t<210; ++t)
        assert(!progress.stalled(t, opd_gpu_waiting, 45, 44, false));
    assert(progress.stalled(210, opd_gpu_waiting, 45, 44, false));
}
""")
            result = subprocess.run([exe], text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_deferred_offer_is_retried_without_a_vsync_client(self):
        src = gpu_only.display((GOP/"NativeLegacyDisplay.cpp").read_text())
        src = gpu_only.retry_queue(src)
        def body(a, b):
            return src[src.index(a):src.index(b, src.index(a))].replace(" override", "")
        run_cpp(self, r"""
#include <cassert>
#include <cstdint>
#include <cstdio>
uint64_t tick;
uint64_t mach_absolute_time() {return tick;}
uint64_t mach_continuous_time() {return tick;}
void nanoseconds_to_absolutetime(uint64_t n,uint64_t *t){*t=n;}
#pragma clang diagnostic ignored "-Wpointer-bool-conversion"
void sheng_dpu_vblank_arm(bool){assert(false);}
void native_legacy_vsync_observed(int,int){}
unsigned notifications;
void native_legacy_vsync_notify(void*,uint64_t,uint64_t,uint64_t){++notifications;}
struct Timer{
    unsigned armed = 0;
    uint64_t when = 0;
    void wakeAtTime(uint64_t t){ ++armed; when=t; }
};
struct Driver {
    bool active=false, vsyncArmed=false, timedKickDeferred=false, transferred=false;
    bool gopHwVblank=false, gopVsyncPll=false, gpuBypass=false;
    bool kicking=false, rekick=false;
    uint64_t vsyncNext=0, vsyncInterval=16, vsyncPllMaxSlew=0, vsyncPllAnchor=0;
    unsigned vsyncHz=60, attempts=0;
    Timer timer;
    Timer *vsyncTimer=&timer;
    bool vsyncWanted() const {return active;}
    void kickOnce() {if (++attempts<3) timedKickDeferred=true; else transferred=true;}
""" + body("    void armVsync() {","    static void vsyncFired") +
            body("    void vsyncTick() {","    void startVsync()") +
            body("    void kickSwapQueue() override {","    void kickOnce()") + r"""
};
int main(){
    Driver d;
    d.kickSwapQueue();
    if(!d.vsyncArmed){fprintf(stderr,"deferred GPU offer lost without a vsync subscription\n");return 1;}
    for(unsigned i=0;i<2;i++){
        assert(d.vsyncArmed && d.timer.when>tick);
        tick=d.timer.when; d.vsyncTick();
    }
    assert(d.transferred && !d.vsyncArmed && d.attempts==3 && !notifications);
    Driver e;
    e.active=true; e.kickSwapQueue();
    tick=e.timer.when; e.vsyncTick();
    assert(notifications==1 && e.vsyncArmed && e.attempts==2);
    e.active=false;
    tick=e.timer.when; e.vsyncTick();
    assert(notifications==1 && !e.vsyncArmed && e.transferred);
    Driver f; f.kickSwapQueue(); f.timedKickDeferred=false;
    tick=f.timer.when; f.vsyncTick();
    assert(!f.vsyncArmed && f.attempts==1 && notifications==1);
}
""")


class CounterTests(unittest.TestCase):
    def test_session_preview_leaves_swap_counters_intact(self):
        from prepare import ROOT
        folder = ROOT/"patches/opd2511-16g"
        patch = folder/"session-status.patch"
        src = (patch if patch.exists() else folder/"radio-hud.patch").read_text()
        body = "\n".join(row[1:] for row in src.splitlines() if row.startswith(("+", " ")))
        call = next(line for line in body.splitlines() if "opd_screen_line(&view," in line)
        run_cpp(self, r"""
#include <cassert>
#include <cstring>
const char *rows[5] = {"ALIVE","RAW","SWAP 809 GPU 809 RET 809","LOGIN","WIFI DESK"};
void opd_screen_line(int *, unsigned n, const char *s, int) {
    assert(n < 5); rows[n]=s;
}
int main() {
    int view=0, iso_font=0;
    const char *line="WIFI READY";
""" + call + r"""
    assert(!strcmp(rows[2],"SWAP 809 GPU 809 RET 809"));
    assert(!strcmp(rows[4],"WIFI READY"));
}
""")

    def test_session_counters_never_substitute_for_dock(self):
        from prepare import ROOT
        patch = ROOT/"patches/opd2511-16g/session-status.patch"
        body = "\n".join(row[1:] for row in patch.read_text().splitlines() if row.startswith("+"))
        run_cpp(self, r"""
#include <cassert>
#include <cstring>
#include <cstdio>
#include <cstdint>
static unsigned opd2511_login=1, opd2511_login_exits=0;
volatile uint64_t native_ram_block_resident_bytes=77ULL<<20, native_ram_block_failures=0;
""" + body[body.index("// Session counters"):body.index("opd_session_note(name, start);")] + r"""
int main() {
    char row[64];
    opd_session_note("Setup Assistant",true);
    opd_session_note("Dock",true);
    opd_session_note("NotControlCenter",true);
    opd_session_line(row,sizeof(row));
    assert(!strcmp(row,"LOGIN 1/0 SET 1/0 UI 0/0 CC 0/0 MB 77 E 0"));
    opd_session_note("Setup Assistant",false);
    opd_session_note("SystemUIServer",true);
    opd_session_note("ControlCenter",true);
    native_ram_block_resident_bytes=1045ULL<<20; native_ram_block_failures=2;
    opd_session_line(row,sizeof(row));
    assert(strlen(row)<=48 && !strcmp(row,"LOGIN 1/0 SET 1/1 UI 1/0 CC 1/0 MB 1045 E 2"));
}
""")

    def test_three_finger_radio_status_observes_only_completed_frames(self):
        from prepare import ROOT
        src = (ROOT/"patches/opd2511-16g/radio-hud.patch").read_text()
        body = "\n".join(row[1:] for row in src.splitlines() if row.startswith(("+", " ")))
        body = body[body.index("static void\nopd_wifi_line"):body.index("void opd2511_queue_poll(unsigned);")]
        run_cpp(self, r"""
#include <cassert>
#include <cstdint>
#include <cstring>
#include <cstdio>
unsigned opd_offer_guard, opd2511_observation=1, calls;
uint64_t native_gop_gpu_completions, native_gop_gpu_offers;
uint64_t native_gop_gpu_failures, native_gop_gpu_abandoned;
volatile uint32_t native_touch_count, native_wifi_stats[29];
char row[64];
void opd2511_wifi_row(const char *s) {
    assert(opd_offer_guard && native_gop_gpu_completions==native_gop_gpu_offers);
    assert(strlen(s)<=48);
    strcpy(row,s); ++calls;
}
""" + body + r"""
int main() {
    native_touch_count=3; opd2511_wifi_tick();
    native_gop_gpu_offers=1; opd2511_wifi_preview();
    native_gop_gpu_completions=1; native_gop_gpu_failures=1; opd2511_wifi_preview();
    native_gop_gpu_failures=0; native_gop_gpu_abandoned=1; opd2511_wifi_preview();
    native_gop_gpu_abandoned=0; opd2511_observation=2; opd2511_wifi_preview();
    opd2511_observation=1; opd_offer_guard=1; opd2511_wifi_tick();
    assert(!calls && opd_offer_guard);
    opd_offer_guard=0; native_wifi_stats[19]=4; opd2511_wifi_preview();
    assert(!opd_offer_guard && calls==1 && !strcmp(row,"WIFI READY F0 E0 C0 M0 S0 B0"));
    native_wifi_stats[19]=7; native_wifi_stats[0]=0xffffffff;
    native_wifi_stats[21]=(unsigned)-5; opd2511_wifi_preview();
    assert(!strcmp(row,"WIFI ERR PCIE F0 E-5 C0 M0 S0 B0"));
    native_touch_count=2;
    for (unsigned i=0;i<4;++i) opd2511_wifi_tick();
    assert(calls==6);
    for (unsigned i=0;i<20;++i) {opd2511_wifi_tick();opd2511_wifi_preview();}
    assert(calls==6 && !opd_offer_guard);
}
""")

    def test_status_requires_a_quiet_healthy_gpu_and_blocks_simultaneous_offers(self):
        from prepare import ROOT
        path = ROOT/"patches/opd2511-16g/queue-box.patch"
        text = "\n".join(line[1:] for line in path.read_text().splitlines() if line.startswith(("+", " ")))
        start = text.index("void\nopd2511_queue_poll(unsigned elapsed)")
        run_cpp(self, r"""
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
unsigned native_gop_gpu_completions=0, native_gop_gpu_offers=0;
unsigned native_gop_gpu_failures=0, native_gop_gpu_abandoned=0, opd_offer_guard=0;
unsigned opd2511_observation=1, opd2511_ws=1, opd2511_ws_exit=0, opd2511_docks=1, opd2511_dock_exits=0;
unsigned opd2511_finder=1, opd2511_finder_exits=0, native_touch_seq=142, native_touch_hid_reports=68;
unsigned native_gop_wait_stats[]={8}, native_legacy_swap_timeouts=0;
unsigned native_legacy_swap_accepted_count=44, native_legacy_retirement_calls=44, opd_gpu_waiting=0;
unsigned native_legacy_swap_rejected_count=0, native_legacy_rej_reason=0, opd_panel_stage=1, opd_panel_level=0;
bool PE_parse_boot_arg_str(const char *,char *p,unsigned len) {
    assert(len==29);
    strcpy(p,"2817074315302331440080000000");
    return true;
}
unsigned calls;
void opd2511_queue_box(const char lines[5][64]) {
    assert(opd_offer_guard==1 && native_gop_gpu_completions==native_gop_gpu_offers);
    assert(strstr(lines[1],"RAW 71 HID 68"));
    assert(strstr(lines[3],"PANEL 1 LEVEL 0"));
    assert(!strcmp(lines[4],"RAM 2817+074 3153+023 3144+008 0000+000"));
    ++calls;
}
""" + text[start:text.index("\n}",start)+2] + r"""
int main() {
    for(unsigned sec=5;sec<=120;sec+=5)opd2511_queue_poll(sec);
    native_gop_gpu_completions=native_gop_gpu_offers=44;
    for(unsigned sec=125;sec<140;sec+=5)opd2511_queue_poll(sec);
    assert(!calls);
    opd_offer_guard=1;
    opd2511_queue_poll(140);
    assert(!calls && opd_offer_guard==1);
    opd_offer_guard=0;
    native_gop_gpu_offers=45;
    opd2511_queue_poll(145);
    assert(!calls && !opd_offer_guard);
    native_gop_gpu_completions=45;
    opd2511_queue_poll(150);
    native_gop_gpu_failures=1;
    opd2511_queue_poll(165);
    native_gop_gpu_failures=0;
    native_gop_gpu_abandoned=1;
    opd2511_queue_poll(170);
    native_gop_gpu_abandoned=0;
    assert(!calls);
    opd2511_queue_poll(175);
    assert(calls==1 && !opd_offer_guard);
}
""")
