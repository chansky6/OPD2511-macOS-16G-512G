"""Exercise the target framebuffer queue against the upstream in-memory IOKit fixture."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_presenter import GOP
import system_ro


class GpuOnlyTests(unittest.TestCase):
    def test_idle_does_not_trip_watchdog_and_gpu_stalls_do(self):
        test = b"""
        #include <cstdint>
        #include <cassert>
        #include "OpdGpuProgress.h"
        int main() {
            OpdGpuProgress p{};
            for(unsigned n=1;n<90;++n)assert(!p.stalled(n,true,0,0,false));
            assert(p.stalled(90,true,0,0,false));
            for(unsigned n=91;n<800;++n)assert(!p.stalled(n,false,1,1,false));
            for(unsigned n=800;n<829;++n)assert(!p.stalled(n,false,2,1,false));
            assert(p.stalled(829,false,2,1,false));
            assert(!p.stalled(830,false,2,2,false));
            assert(p.stalled(831,false,3,2,true));
            OpdGpuProgress empty{};
            assert(empty.stalled(420,false,0,0,false));
        }
        """
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "test"
            subprocess.run(["clang++", "-x", "c++", "-std=c++17", "-I", Path(__file__).parent,
                            "-", "-o", exe], input=test, check=True)
            subprocess.run([exe], check=True)

    def test_gpu_only_args(self):
        base = "smp=0 iceland-gpu=0 gpu-metal=0 svooc=0"
        args = system_ro.performance_args(base, "gpu-only").split()
        for flag in ("smp=1", "fb-gpu=1", "early-retire=0", "offline-legacy-cpu-present=0",
                     "gpu-metal=1", "dpu-direct=0", "touch=4", "touch-hid=1", "opd-idle=0",
                     "opd-gpt-read=1", "opd-root-ro=1", "data-persist=0", "opd2513-auto-reboot=900"):
            self.assertIn(flag, args)
        self.assertNotIn("opd-input=1", args)
        paced = system_ro.performance_args(base, "gpu-paced").split()
        self.assertEqual(paced, args + ["ca-triple-buffer=1", "ca-free-wakeup=1"])
        for flag in ("ca-triple-buffer=0", "ca-free-wakeup=1", "offline-legacy-retire=1"):
            with self.assertRaises(ValueError):
                system_ro.performance_args(base + " " + flag, "gpu-paced")

    @unittest.skipUnless((GOP / "NativeLegacyDisplay.cpp").is_file(), "needs GopFramebuffer")
    def test_only_confirmed_gpu_frames_may_retire(self):
        import gpu_only
        code = gpu_only.display((GOP / "NativeLegacyDisplay.cpp").read_text())
        test = (GOP / "Test/check-scaled-swap.py").read_text()
        harness = test.split("harness = r'''")[1].split("    /* === 1.")[0]
        harness = harness.replace("++gC.gpuOfferCalls; return false;",
                                  "++gC.gpuOfferCalls; return gC.gpuReady;")
        harness = harness.replace("struct Display {", """
            static uint64_t native_gop_wait_stats[7];
            static unsigned opd_gpu_waiting, opd_gpu_error;
            struct Display {""")
        def part(start, end):
            pos = code.index(start)
            return code[pos:code.index(end, pos)].replace(" override", "")
        funcs = (part("    void kickOnce() {", "    // Hands the pending head") +
                 part("    bool retirementEnabled(", "    bool retireSwap(") +
                 part("    void finishTransfer(", "#if defined(NATIVE_LEGACY_CANCEL_SWAPS)") +
                 part("    bool validateSwap(", "    // The original slot-188 caller"))
        harness += """
        d.directOn = false;
        gC.cpuPresentArg = 0;
        const uint64_t st = dispW * 4;
        std::vector<unsigned char> buf(st * dispH, 0x11);
        IOMemoryDescriptor mem(buf.data(), buf.size());
        FakeSurface surf(&mem, dispW, dispH, st, buf.size(), 0x42475241U, 0);
        const uint32_t full[4] = {0, 0, dispW, dispH};
        const uint32_t sub[4] = {0, 0, dispW/2, dispH/2};
        auto scaled = makeReq(&surf, dispW, dispH, sub, full, 1, 0, 0);
        auto blank = makeReq(nullptr, dispW, dispH, full, full);
        assert(!d.validateSwap(&scaled) && !d.validateSwap(&blank));
        auto req = makeReq(&surf, dispW, dispH, full, full, 1, 0, 0);
        assert(d.validateSwap(&req));
        d.pendingReq = &req;
        d.kickOnce();
        assert(!gC.gpuOfferCalls && d.timedKickDeferred && !gC.finishCalls);
        native_gop_wait_stats[0] = 1;
        gC.gpuReady = false;
        d.kickOnce();
        assert(!d.transferred && !gC.finishCalls && gC.gpuOfferCalls==1);
        gC.gpuReady = true;
        d.kickOnce();
        assert(d.transferred && !gC.finishCalls && gC.gpuOfferCalls==2);
        d.finishGpuSwap(0);
        assert(gC.finishCalls == 1 && !d.transferred);
        assert(d.validateSwap(&req));
        d.kickOnce();
        d.finishGpuSwap(5);
        d.kickOnce();
        assert(opd_gpu_error && gC.finishCalls == 1 && gC.gpuOfferCalls == 3);
        assert(!gC.directSlotCalls && !gC.flushCalls);
        for (auto byte : bootFb) assert(byte == 0xcc);
        }
        """
        with tempfile.TemporaryDirectory() as temp:
            d = Path(temp)
            (d / "methods.inc").write_text(funcs)
            (d / "test.cpp").write_text(harness)
            subprocess.run(["clang++", "-std=c++17", "-fsanitize=address,undefined",
                            "-O1", "-I", GOP, d / "test.cpp", "-o", d / "test"], check=True)
            subprocess.run([d / "test"], cwd=d, check=True)
