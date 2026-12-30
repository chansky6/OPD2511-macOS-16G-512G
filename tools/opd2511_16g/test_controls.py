"""Replay the driver entry points from the pinned host build, with no device connected."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from prepare import ROOT, apply_patch

HERE = Path(__file__).resolve().parent
BASE = ROOT/"out/opd2511-storage-read/system-late-panel/checkouts"
HID = "UniXNU-sheng/drivers/ShengHidInput/NativeHidInput.cpp"
PANEL = "iceland/package/power/IcelandBacklight.cpp"
WIFI = "iceland/package/wifi/IcelandWifiRuntime.cpp"


def fixture(path, patch, *extra):
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        file = folder/path
        file.parent.mkdir(parents=True)
        file.write_bytes((BASE/path).read_bytes())
        for item in (patch, *extra):
            apply_patch(folder, "opd2511-16g/"+item)
        return file.read_text()


def run_cpp(test, source):
    with tempfile.TemporaryDirectory() as d:
        exe = Path(d)/"test"
        subprocess.run(["clang++", "-std=c++17", "-Wall", "-Werror", "-Wno-unused-function",
                        "-fsanitize=address,undefined", "-I", HERE, "-x", "c++", "-", "-o", exe],
                       input=source, text=True, check=True)
        run = subprocess.run([exe], text=True, capture_output=True)
        test.assertEqual(run.returncode, 0, run.stderr)


@unittest.skipUnless((BASE/HID).is_file(), "requires the previous board source checkout")
class ControlTests(unittest.TestCase):
    def test_one_short_press_sends_a_timed_chord_and_no_consumer_wake(self):
        src = fixture(HID, "timed-lock.patch")
        callback = src[src.index("    static IOReturn buttonsAction"):src.index("    bool hasEventDriverCached()")]
        run_cpp(self, r"""
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <vector>
using OSObject = void;
using IOReturn = int;
constexpr int kIODirectionNone=0, kIOReturnSuccess=0, kIOReturnNoMemory=1;
#define OSDynamicCast(T,p) static_cast<T*>(p)
#define OSSafeReleaseNULL(p) do { delete (p); (p)=nullptr; } while(0)
void native_hid_input_observed(int,int) {}
static int allocFail=-1, writeFail=-1, clockMs=0;
struct IOBufferMemoryDescriptor {
    std::vector<unsigned char> bytes;
    static IOBufferMemoryDescriptor *withBytes(const void *p, size_t n, int) {
        if (allocFail--==0) return nullptr;
        auto *b = static_cast<const unsigned char *>(p);
        return new IOBufferMemoryDescriptor{{b,b+n}};
    }
};
struct IOTimerEventSource {
    int delay=0;
    bool fail=false;
    int setTimeoutMS(int ms) { if(fail)return 1; delay=ms;return 0; }
    void cancelTimeout() { delay=0; }
};
struct NativeHidInput {
    bool down=false;
    uint8_t buttons=0;
    bool hasEventDriverCached(){return true;}
    std::vector<unsigned> keys, consumer;
    std::vector<int> times;
    int submitReport(IOBufferMemoryDescriptor *b) {
        const auto &r=b->bytes;
        if(r[0]==2){consumer.push_back(r[1]);return 0;}
        assert(r.size()==9 && r[0]==1 && r[2]==0 && !r[4] && !r[5] && !r[6] && !r[7] && !r[8]);
        if(writeFail--==0) return 1;
        keys.push_back((r[1]<<8)|r[3]); times.push_back(clockMs);return 0;
    }
    void send(uintptr_t mask){buttonsAction(this,(void*)mask,nullptr,nullptr,nullptr);}
""" + callback + r"""
};
int main(){
    NativeHidInput d;
    IOTimerEventSource t;
    d.opdTimer=&t;
    d.send(16); d.send(0);
    if(d.keys!=std::vector<unsigned>{0x0900} || !d.consumer.empty()){
        fprintf(stderr, "short tap emitted %zu keyboard and %zu consumer reports in a single tick\n",
                d.keys.size(),d.consumer.size());
        return 1;
    }
    auto drain=[&]() {
        for(int i=0;t.delay && i<8;++i){
            clockMs+=t.delay; t.delay=0;
            d.opdTick(&d,&t);
        }
        assert(!t.delay);
    };
    d.send(16); d.send(0);
    drain();
    assert(d.keys==std::vector<unsigned>({0x0900,0x0914,0x0900,0}));
    assert(d.times[1]>=25 && d.times[2]-d.times[1]>=50 && d.times[3]-d.times[2]>=25);
    d.send(2); d.send(0); d.send(4); d.send(0);
    assert(d.consumer==std::vector<unsigned>({2,0,4,0}));
    for(int i=0;i<3;++i){ d.keys.clear();allocFail=i;d.send(16);drain();assert(d.keys.empty()); }
    for(int i=0;i<4;++i){ d.keys.clear();writeFail=i;d.send(16);drain();assert(d.keys.back()==0); }
    t.fail=true; d.send(16);drain();assert(d.keys.back()==0);
    t.fail=false;d.send(16);d.opdCancel();assert(!t.delay && d.keys.back()==0);
}
""")

    def test_wifi_requires_complete_files_and_a_live_network_service(self):
        src = fixture(WIFI, "radio-ready.patch")
        worker = src.split("void wifiWorker(void *arg, wait_result_t) {",1)[1]
        gate = worker.split("    const unsigned mode =",1)[0]
        state = worker[worker.index("    bool radioUp ="):worker.index("    uint64_t nextStatusMs")]
        scan = worker[worker.index("        if (radioUp && !scanRequested)"):
                      worker.index("        if (radioUp && scanRequested && !scanReported")]
        run_cpp(self, r"""
#include <cassert>
#include <cstdint>
#include <cstdio>
int native_gpu_addon_stage=1, native_gpu_addon_error=0, native_gpu_addon_failed=0;
int sheng_ethernet_state=1;
uint32_t native_wifi_stats[29]={};
bool powered;
void IOSleep(int) {}
void *current_thread(){return nullptr;}
void thread_terminate(void *){}
void iceland_power_log(const char *,...) {}
void startup(){
    powered=false;
""" +gate+ r"""
    powered=true;
}
struct nw_control_stats{uint64_t active_session;};
uint64_t active=0;
void nw_wifi_control_stats_get(nw_control_stats *s){s->active_session=active;}
int calls=0, failures=1;
int nw_wifi_scan(void *,int){return ++calls<=failures ? -1 : 0;}
void run(){
""" + state + r"""
    radioUp=true;
    (void)scanReported;
    auto poll=[&](uint64_t now,uint64_t session){
        active=session;
""" + scan + r"""
    };
    poll(1,1);poll(1002,0);assert(!calls);
    poll(1100,2);poll(2020,2);assert(!calls);
    poll(2201,2);assert(calls==1 && !scanRequested);
    poll(2250,2);assert(calls==1);
    poll(2500,0);poll(4000,0);assert(calls==1);
    poll(4100,3);poll(5200,3);assert(calls==2);
    for(unsigned i=0;i<80;i++)poll(6000+i*1000,3);
    assert(failures==1 ? (scanRequested && calls==2) : (!scanRequested && calls<=5));
}
int main(){
    startup();
    if(powered){fprintf(stderr,"radio startup permitted with only stage 1, before addon validation\n");return 1;}
    native_gpu_addon_stage=5; native_gpu_addon_failed=1; startup();assert(!powered);
    native_gpu_addon_failed=0;native_gpu_addon_error=5;startup();assert(!powered);
    native_gpu_addon_error=0;sheng_ethernet_state=-1;startup();assert(!powered);
    sheng_ethernet_state=0;startup();assert(!powered);
    sheng_ethernet_state=1;startup();assert(powered);
    run(); calls=0;failures=100; run();
}
""")

    def test_panel_reports_only_matching_hardware_levels(self):
        src = fixture(PANEL, "panel-readback.patch")
        fields = src[src.index("    enum Step"):src.index("    static inline const OSMetaClass")]
        buses = src[src.index("    void kick("):src.index("    void armTick()")]
        request = src[src.index("    IOReturn setProperties("):src.index("\n};\n\nIcelandBacklight::MetaClass")]
        run_cpp(self, r"""
#include <cassert>
#include <cstdio>
#include <cstdint>
#include "OpdPanel.h"
using IOReturn=int;
using OSObject=void;
struct OSNumber { unsigned n; unsigned unsigned32BitValue(){return n;} };
struct OSDictionary {
    OSNumber n;
    void *getObject(const char *name){return __builtin_strcmp(name,"brightness")==0 ? &n : nullptr;}
};
#define OSDynamicCast(T,p) static_cast<T*>(p)
struct IOWorkLoop {};
struct IOTimerEventSource {int setTimeoutUS(int){return 0;}};
constexpr int kIOReturnSuccess=0,kIOReturnBadArgument=-1,kIOReturnIOError=-2,GeniDone=1;
constexpr unsigned kMaxLevel=2047,kMaxNits=600,kDeadlineMs=25,kRegBrtLsb=4,kRegBrtMsb=5;
static uint64_t gRequest;
static int writes;
void iceland_power_log(const char *,...) {}
uint64_t afterMs(unsigned x){return x;}
struct GeniI2c { uint8_t data; bool busy; int reg; bool read; };
bool geni_i2c_busy(GeniI2c *b){return b->busy;}
int geni_i2c_start_read(GeniI2c *b,int reg){b->busy=true;b->read=true;b->reg=reg;return 0;}
int geni_i2c_start_write(GeniI2c *b,int reg,uint8_t v){
    ++writes;b->busy=true;b->read=false;b->reg=reg;b->data=v;return 0;
}
struct Panel {
    virtual IOReturn setProperties(OSObject *)=0;
};
struct Driver: Panel {
""" + fields + buses + request + r"""
    unsigned reportedLevel=0, reports=0;
    void publishParams(unsigned v){reportedLevel=v;++reports;}
    void publishFirst(){
        if(controlGate.initial(eng[0].initLevel,eng[1].initLevel)) {
            published=true;level=target=to=eng[0].initLevel;
        }
    }
    void finishOne(unsigned i, unsigned actual,int ok=GeniDone) {
        auto &b=eng[i].bus;assert(b.busy);
        if(b.read)b.data=(b.reg==4 ? (actual&7) : (actual>>3));
        b.busy=false; finished(i,ok);
    }
    void drain(unsigned i,unsigned actual){
        for(int step=0;step<8 && eng[i].bus.busy;step++)finishOne(i,actual);
        assert(!eng[i].bus.busy);
    }
    void start(IOTimerEventSource *timer){
        reqTimer=timer;
        for(auto &e:eng){e.usable=true;e.initLevel=e.written=-1;}
        kick(0);kick(1);drain(0,525);drain(1,525);
        assert(published && !writes);
    }
    IOReturn set(unsigned val) {
        OSDictionary prop{{val}};
        return setProperties(&prop);
    }
    void update(){
        to=target=level=controlGate.request((gRequest>>16)&65535);
        kick(0);kick(1);
    }
};
int main(){
    IOTimerEventSource timer;
    for(int fault=0;fault<3;++fault){
        writes=0;gRequest=0;
        Driver d; d.start(&timer);
        assert(!d.set(0) && !gRequest && !writes);
        assert(!d.set(322));
        if(d.reports){fprintf(stderr,"published %u before either I2C completion\n",d.reportedLevel);return 1;}
        d.update();
        if(fault==1)d.finishOne(0,525,-1);
        else d.drain(0,322);
        assert(!d.reports);
        d.drain(1,fault==2 ? 321 : 322);
        if(!fault) {
            assert(d.reports==1 && d.reportedLevel==322 && writes==4);
            assert(!d.set(1));d.update();d.drain(1,96);d.drain(0,96);
            assert(d.reportedLevel==96 && d.reports==2);
        } else {
            assert(!d.reports && !d.controlGate.allow && d.set(800)==kIOReturnIOError);
            if(fault==1)assert(writes==2);
        }
    }
}
""")


class PackageTests(unittest.TestCase):
    def test_controls_keep_the_same_desktop_and_isolate_backlight_and_radio(self):
        import board_io
        import system_ro
        from test_board_io import base_args
        base = base_args()
        for name, prior, panel, radio in (
            ("io-press", "io-lock", False, False),
            ("io-light", "io-late", True, False),
            ("io-guard", "io-trace", True, False),
            ("io-radio", "io-wifi", False, True),
            ("io-combo", "io-live", True, True),
        ):
            with self.subTest(name=name):
                args = system_ro.performance_args(base, name)
                self.assertEqual(args, system_ro.performance_args(base, prior))
                self.assertLess(len((system_ro.native.SYSTEM_PREFIX+args).encode()), 1024)
                self.assertFalse({"audio", "adsp", "bt", "wifi-aj", "battery"} &
                                 {w.split("=")[0] for w in args.split()})
                flags = board_io.profile(name)
                self.assertFalse(flags["sound"])
                self.assertEqual(flags["timed_lock"], True)
                self.assertEqual(flags.get("readback", False), panel)
                self.assertEqual(flags.get("after_dock", False), panel)
                self.assertEqual(flags.get("wifi_ready_check", False), radio)
                self.assertEqual(board_io.dma(name), [0xb0000000, 128<<20] if radio else None)
                self.assertNotEqual(board_io.kernel_sha(prior), board_io.kernel_sha(name))
