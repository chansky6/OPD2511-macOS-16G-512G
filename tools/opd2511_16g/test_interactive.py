"""Desktop handshake, brightness adjustment and low-memory survey safeguards."""
import unittest
from unittest.mock import patch

import launch
from test_controls import run_cpp, BASE, PANEL, fixture


class InteractiveTests(unittest.TestCase):
    def test_wallpaper_and_touch_without_new_frames_cannot_start_backlight(self):
        run_cpp(self, r"""
#include <cstdint>
#include <cassert>
#include "OpdInteractive.h"
int main() {
    OpdGesture gate{};
    // In io-light, live processes and advancing frames alone allowed I2C.
    for (unsigned i=0;i<80;i++) assert(!gate.ready(true, 100+i, false, 0, i));
    assert(!gate.ready(true,180,false,2,81));
    assert(!gate.ready(true,181,false,2,82));
    assert(!gate.ready(true,182,false,0,83)); // short tap
    for (unsigned i=0;i<6;i++) assert(!gate.ready(true,183,false,2,84));
    for (unsigned i=0;i<30;i++) assert(!gate.ready(true,184+i,false,0,84)); // stale HID
    for (unsigned i=0;i<6;i++) assert(!gate.ready(true,230,false,2,90+i));
    for (unsigned i=0;i<30;i++) assert(!gate.ready(true,230,false,0,97)); // timeout
    assert(!gate.ready(true,231,false,0,98));
    for (unsigned i=0;i<5;i++) assert(!gate.ready(true,240+i,false,2,100+i));
    assert(!gate.ready(true,245,true,0,105)); // lost GPU
    assert(!gate.ready(false,246,false,0,106));
    for (unsigned i=0;i<10;i++) assert(!gate.ready(true,250+i,false,0,107+i));
    for (unsigned i=0;i<6;i++) assert(!gate.ready(true,260+i,false,2,120+i));
    assert(!gate.ready(true,265,false,1,126));
    assert(!gate.ready(true,265,false,0,127));
    assert(gate.ready(true,266,false,0,128));
    OpdBrightnessStep step{};
    assert(!step.direction(0,0));
    for (int i=0;i<8;i++) assert(!step.direction(2,1000));
    assert(!step.direction(0,0));
    for (int i=0;i<4;i++) assert(!step.direction(3,18000));
    assert(step.direction(3,18000)==-1);
    for (int i=0;i<40;i++) assert(!step.direction(3,1000)); // no auto-repeat
    assert(!step.direction(0,0));
    for (int i=0;i<4;i++) assert(!step.direction(3,1000));
    assert(step.direction(3,1000)==1);
    assert(step.nextLevel(60,-1)==0 && step.nextLevel(110,-1)==96);
    assert(step.nextLevel(1500,-1)==1372 && step.nextLevel(1500,1)==1628);
    assert(step.nextLevel(2020,1)==2047 && step.nextLevel(2047,1)==0);
}
""")

    def test_known_bad_radio_address_is_offline_only(self):
        for mode in ("io-radio","io-live","io-wifi","io-combo","io-pools","io-fit","io-stage","io-session","io-peach","io-data"):
            with self.subTest(mode=mode), patch.object(launch, "validate") as validate, \
                    patch.object(launch, "inspect", side_effect=AssertionError("opened device")):
                with self.assertRaisesRegex(ValueError,"EFI"):
                    launch.boot(adreno=True, performance=mode)
                validate.assert_not_called()

    @unittest.skipUnless((BASE/PANEL).is_file(), "requires prior board checkout")
    def test_no_early_metaclass_mmio_or_registration(self):
        src = fixture(PANEL, "panel-readback.patch", "interactive-panel.patch")
        self.assertNotIn("preModLoad", src.split('extern "C" void iceland_backlight_probe(void) {')[1])
        self.assertNotIn("gImpersonating", src)
        self.assertIn("OpdGesture", src)
        self.assertLess(src.index("static void opdStartPanel()"), src.index("preModLoad"))

    def test_silent_profile_uses_only_ufs_and_a_fixed_size_display_slot(self):
        import board_io, system_ro
        from test_board_io import base_args
        base = base_args()
        args = system_ro.performance_args(base, "io-ready")
        self.assertEqual(args, system_ro.performance_args(base, "io-press")+" bgo=1 wm="+"0"*28)
        self.assertLess(len(system_ro.native.SYSTEM_PREFIX + args), 1024)
        self.assertIsNone(board_io.dma("io-ready"))
        self.assertTrue(board_io.profile("io-ready")["two_finger_hold"])
        for bad in ("wm=1", "bgo=1", "backlight=1", "wifi=3", "audio=3"):
            with self.assertRaises(ValueError):
                system_ro.performance_args(base+" "+bad, "io-ready")

    @unittest.skipUnless((BASE/PANEL).is_file(), "requires prior board checkout")
    def test_step_callback_never_writes_on_torn_contacts_or_with_outstanding_io(self):
        src = fixture(PANEL, "panel-readback.patch", "interactive-panel.patch")
        contacts = src[src.index("bool opdContacts("):src.index("bool mapWin(")]
        callback = src[src.index("    static void stepFired("):src.index("    static uint64_t nowAbs()")]
        run_cpp(self, r"""
#include <cstdint>
#include <cassert>
#include "OpdInteractive.h"
volatile uint32_t native_touch_seq, native_touch_count;
volatile int native_touch_ys[12];
volatile uint64_t gRequest;
using OSObject = void;
struct IOTimerEventSource {
    unsigned ticks = 0;
    void setTimeoutMS(unsigned ms) { assert(ms == 250); ++ticks; }
};
bool geni_i2c_busy(bool *b) { return *b; }
""" + contacts + r"""
struct IcelandBacklight {
    bool ioFailed = false;
    OpdPanelControl controlGate;
    OpdBrightnessStep stepper;
    int confirmed = 512;
    unsigned to = 512, submissions = 0;
    struct { bool bus; } eng[2]{};
    void beginFade(unsigned goal, unsigned delay) {
        assert(!delay); to = goal; ++submissions;
    }
""" + callback + r"""
};
int main() {
    IcelandBacklight panel{};
    IOTimerEventSource timer;
    auto sample = [&](int n, int y, unsigned ticks=1) {
        native_touch_count = n;
        native_touch_ys[0] = y;
        native_touch_ys[1] = y;
        native_touch_ys[2] = y;
        while (ticks--) panel.stepFired(&panel, &timer);
    };
    sample(0,0);
    assert(!timer.ticks);
    assert(panel.controlGate.initial(512,512));
    sample(0,0);
    native_touch_seq=1;
    sample(3,17000,10);
    native_touch_seq=2;
    native_touch_ys[2]=450;
    for (int i=0;i<10;i++) panel.stepFired(&panel, &timer);
    assert(!panel.submissions && timer.ticks==21);
    for (unsigned fault=0;fault<4;++fault) {
        sample(0,0);
        panel.eng[0].bus = fault==0;
        panel.eng[1].bus = fault==1;
        gRequest = fault==2;
        panel.to = fault==3 ? 513 : 512;
        sample(3,17000,10);
        assert(!panel.submissions);
    }
    panel.to=512;
    sample(0,0);
    sample(3,17000,12);
    assert(panel.submissions==1 && panel.to==384);
    panel.confirmed=384;
    sample(0,0);
    sample(3,3000,12);
    assert(panel.submissions==2 && panel.to==512);
    panel.ioFailed=true;
    unsigned ticks=timer.ticks;
    sample(0,0); sample(3,17000,8);
    assert(panel.submissions==2 && timer.ticks==ticks);
}
""")

    def test_windowserver_control_changes_only_one_option(self):
        import board_io, system_ro
        from test_board_io import base_args
        base = base_args()
        original = system_ro.performance_args(base, "io-ready")
        control = system_ro.performance_args(base, "io-wake")
        self.assertEqual(control, original.replace("ca-free-wakeup=1", "ca-free-wakeup=0"))
        self.assertEqual(original.count("ca-free-wakeup=1"), 1)
        self.assertEqual(board_io.kernel_sha("io-ready"), board_io.kernel_sha("io-wake"))
        self.assertFalse(board_io.profile("io-wake")["free_wakeup"])
        self.assertIsNone(board_io.dma("io-wake"))
        self.assertIn("ca-triple-buffer=1", control)
