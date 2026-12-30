"""Check only synthetic addresses. Never map or power the physical controller."""
import unittest

from test_controls import run_cpp


class PoolTests(unittest.TestCase):
    def test_each_request_fits_one_observed_window(self):
        import radio_memory as radio
        spans = [(2817,2891),(3153,3176),(3144,3152)]
        self.assertEqual(sum(n for _,n in radio.POOLS), 96<<20)
        for base, size in radio.POOLS:
            self.assertTrue(any((lo<<20)<base<base+size<(hi<<20) for lo,hi in spans))
        self.assertNotIn("0xb0000000",radio.header())
        for bad in ([(0xb0000000,128<<20)],[(0xc5000000,131072)],[(0xc5100000,1<<20)],
                    [radio.POOLS[0]]*3, [*radio.POOLS[:2], (0x100000000, 6<<20)]):
            with self.assertRaises(ValueError):
                radio.validate(bad)

    def test_alignment_reuse_overflow_and_exhaustion(self):
        import radio_memory as radio
        run_cpp(self, r"""
#include <cassert>
#include <cstdint>
#include <cstddef>
#include <vector>
#include <algorithm>
#include <random>
""" + radio.header() + r"""
#include "OpdDma.h"
int main(){
    OpdDma pool{};
    assert(pool.locate(opdRegions[0].pa,4096)==-1);
    assert(!pool.alloc(0) && !pool.alloc(SIZE_MAX) && !pool.alloc(71u<<20));
    assert(pool.used==1);
    auto first=pool.alloc(16u<<20);
    assert(first && !(first% (16u<<20)));
    assert(!pool.release(first+4096) && !pool.release(0));
    assert(pool.locate(first+1,(16u<<20)-1)>=0);
    assert(pool.locate(first+1,16u<<20)==-1);
    assert(pool.locate(first,SIZE_MAX)==-1);
    assert(pool.release(first) && !pool.release(first));
    assert(pool.locate(first,1)==-1);
    for(auto &r:opdRegions){
        assert(pool.locate(r.pa-1,4)==-1);
        assert(pool.locate(r.pa+r.bytes-1,2)==-1);
    }
    std::vector<uint64_t> blocks;
    for(unsigned i=0;i<24575;i++){
        uint64_t pa=pool.alloc(4096);
        assert(pa && pa!=opdRegions[0].pa && pool.locate(pa,4096)>=0);
        assert(pool.locate(pa,4097)==-1);
        blocks.push_back(pa);
    }
    assert(!pool.alloc(1) && pool.used==24576 && pool.peak==24576);
    std::sort(blocks.begin(),blocks.end());
    assert(std::adjacent_find(blocks.begin(),blocks.end())==blocks.end());
    std::mt19937 gen(42); std::shuffle(blocks.begin(),blocks.end(),gen);
    for(auto pa:blocks) assert(pool.release(pa));
    assert(pool.used==1 && !pool.release(opdRegions[0].pa));
    for(size_t n=1;n<(32u<<20);n=n*2+1){
        uint64_t p=pool.alloc(n);
        assert(p && pool.locate(p,n)>=0 && !(p&4095));
        assert(pool.release(p));
    }
}
""")


class EfiTests(unittest.TestCase):
    def test_each_pool_must_survive_exit_recheck_and_partial_failure_unwinds(self):
        from pathlib import Path
        import subprocess
        import tempfile

        import native, radio_memory
        inc = native.EDK/"MdePkg/Include"
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out/"OpdWifiRanges.h").write_text(radio_memory.header())
            subprocess.run(["clang", "-fshort-wchar", "-O2", "-Wall", "-Werror", "-I", inc,
                            "-I", inc/"AArch64", "-I", out, "-I", Path(__file__).parent, "-x", "c",
                            "-", "-o", out/"test"], text=True, check=True, input=r"""
#include <assert.h>
#define OPD_GPT_READ 1
#define OPD_SPLIT_WIFI 1
#include "native_guard.h"
#include "radio_status.h"
EFI_MEMORY_DESCRIPTOR map[5];
unsigned allocated, fail;
EFI_STATUS EFIAPI reserve(EFI_ALLOCATE_TYPE how, EFI_MEMORY_TYPE ty, UINTN n, EFI_PHYSICAL_ADDRESS *pa) {
    assert(how==AllocateAddress && ty==EfiLoaderData && allocated<3);
    assert(*pa==opd_wifi[allocated].pa && n==opd_wifi[allocated].bytes/EFI_PAGE_SIZE);
    if(allocated==fail)return EFI_OUT_OF_RESOURCES;
    map[allocated++].Type=ty;
    return EFI_SUCCESS;
}
EFI_STATUS EFIAPI release(EFI_PHYSICAL_ADDRESS pa, UINTN n) {
    assert(allocated && pa==opd_wifi[allocated-1].pa && n==map[allocated-1].NumberOfPages);
    map[--allocated].Type=EfiConventionalMemory;
    return EFI_SUCCESS;
}
#define VALID(held) dma_map_ok(map,sizeof(map),sizeof(map[0]),held)
int main(void) {
    // A different loader footprint can consume just the tail of any one pool.
    // Diagnose all five ranges and still reject the full transfer.
    EFI_MEMORY_DESCRIPTOR probe[5] = {
        {.Type=7,.PhysicalStart=KERNEL_PA,.NumberOfPages=KERNEL_WINDOW/EFI_PAGE_SIZE},
        {.Type=7,.PhysicalStart=DMA_PA,.NumberOfPages=DMA_BYTES/EFI_PAGE_SIZE}
    };
    for(unsigned i=0;i<3;i++)probe[i+2]=(EFI_MEMORY_DESCRIPTOR){.Type=7,
        .PhysicalStart=opd_wifi[i].pa,.NumberOfPages=opd_wifi[i].bytes/EFI_PAGE_SIZE};
    #define RESULT radio_status(probe, sizeof(probe), sizeof(probe[0]), FALSE)
    assert(RESULT==31);
    for(unsigned i=0;i<5;++i) {
        --probe[i].NumberOfPages;
        assert(RESULT==(31u^(1u<<i)));
        assert(i==0 ? !usable_map(probe,sizeof(probe),sizeof(probe[0]),FALSE) :
                      !dma_map_ok(probe,sizeof(probe),sizeof(probe[0]),FALSE));
        ++probe[i].NumberOfPages;
    }
    assert(!radio_status(NULL, sizeof(probe), sizeof(probe[0]), FALSE));
    assert(!radio_status(probe, sizeof(probe), sizeof(probe[0]), TRUE));
    EFI_BOOT_SERVICES bs={.AllocatePages=reserve,.FreePages=release};
    for(unsigned i=0;i<3;i++)map[i]=(EFI_MEMORY_DESCRIPTOR){.Type=7,.PhysicalStart=opd_wifi[i].pa,
        .NumberOfPages=opd_wifi[i].bytes/EFI_PAGE_SIZE};
    map[3]=(EFI_MEMORY_DESCRIPTOR){.Type=7,.PhysicalStart=DMA_PA,.NumberOfPages=DMA_BYTES/EFI_PAGE_SIZE};
    assert(!usable_map(map,sizeof(map),sizeof(map[0]),FALSE));
    assert(VALID(FALSE) && !VALID(TRUE));
    for (fail=0;fail<=3;fail++) {
        UINTN n=0;
        assert(wifi_hold(&bs,&n)==(fail==3));
        assert(n==fail && !VALID(TRUE));
        map[3].Type=EfiLoaderData;
        assert(VALID(TRUE)==(fail==3));
        if(fail==3)for(unsigned i=0;i<3;i++){
            map[i].Attribute=EFI_MEMORY_RUNTIME;
            assert(!VALID(TRUE));
            map[i].Attribute=0;--map[i].NumberOfPages;
            assert(!VALID(TRUE)); ++map[i].NumberOfPages;
        }
        wifi_release(&bs,n);
        map[3].Type=EfiConventionalMemory;
        assert(!allocated && VALID(FALSE));
    }
    for(unsigned i=0;i<3;i++){
        map[i].Type=EfiBootServicesData;
        assert(!VALID(FALSE));
        map[i].Type=7;map[4]=(EFI_MEMORY_DESCRIPTOR){.Type=EfiReservedMemoryType,
            .PhysicalStart=map[i].PhysicalStart+EFI_PAGE_SIZE,.NumberOfPages=1};
        assert(!VALID(FALSE));
        map[4].NumberOfPages=0;
    }
}
""")
            subprocess.run([out/"test"],check=True)


    def test_staged_radio_needs_an_interactive_desktop_and_explicit_release(self):
        from test_controls import BASE, WIFI, fixture
        if not (BASE/WIFI).is_file():
            self.skipTest("needs the pinned wireless source")
        from prepare import ROOT
        import subprocess, tempfile
        from pathlib import Path
        source = fixture(WIFI, "radio-ready.patch")
        with tempfile.TemporaryDirectory() as d:
            file = Path(d)/"package/wifi/IcelandWifiRuntime.cpp"
            file.parent.mkdir(parents=True)
            file.write_text(source)
            for patch in ("pool-status.patch", "radio-trigger.patch"):
                subprocess.run(["git", "apply", "--include=package/wifi/IcelandWifiRuntime.cpp",
                                ROOT/"patches/opd2511-16g"/patch], cwd=d, check=True)
            src = file.read_text()
        gate = src[src.index("static bool opdArmWifi("):src.index('    iceland_power_log("iceland-wifi: PCIe0 bring-up')]
        run_cpp(self, r"""
#include <cassert>
#include <cstdint>
#include "OpdInteractive.h"
using wait_result_t = int;
int native_gpu_addon_stage=5, native_gpu_addon_failed=0, native_gpu_addon_error=0, sheng_ethernet_state=1;
unsigned native_touch_count, native_touch_seq, native_touch_hid_reports, native_wifi_stats[29];
uint64_t native_gop_gpu_completions, native_gop_gpu_failures, native_gop_gpu_abandoned;
unsigned ticks, scenario, power;
void IOSleep(unsigned ms) {
    if (ms!=500) return;
    ++ticks;
    if (scenario!=1) ++native_gop_gpu_completions;
    native_touch_count = ticks>=16 && ticks<22 ? 2 : 0;
    ++native_touch_hid_reports;
    if (scenario==2 && ticks==21) sheng_ethernet_state=-1;
    if (scenario==3 && ticks==22) native_gpu_addon_failed=1;
    if (scenario==4 && ticks==21) native_gop_gpu_failures=1;
    if (scenario==5) native_touch_count=0;
    if (scenario==6) native_touch_seq=1;
}
bool opd2511_panel_desktop(){return ticks>=3 && scenario!=7;}
void *current_thread(){return nullptr;}
void thread_terminate(void *){}
void iceland_power_log(const char *,...){}
""" + gate + r"""
    assert(mode==3 && ticks>=22 && !native_touch_count); ++power;
}
int main(){
    for(scenario=1;scenario<=8;scenario++){
        ticks=power=native_touch_count=native_touch_seq=native_gpu_addon_failed=0;
        native_gop_gpu_completions=native_gop_gpu_failures=0;
        sheng_ethernet_state=1;
        wifiWorker((void*)3,0);
        assert(power==(scenario==8 ? 1u : 0u));
    }
}
""")


class ArenaTests(unittest.TestCase):
    def test_map_and_sync_cannot_cross_an_allocation(self):
        from pathlib import Path
        import radio_memory
        impl = Path(__file__).with_name('OpdWifiArena.inc').read_text()
        impl = impl.replace('#include "OpdWifiRanges.h"', radio_memory.header())
        impl = impl[:impl.index("static void opdCacheRange")] + """
static unsigned syncs;
static void opdCacheRange(uintptr_t,size_t){++syncs;}
""" + impl[impl.index("bool wifiArenaInit()"):]
        run_cpp(self, r"""
#include <cassert>
#include <cstdint>
#include <cstddef>
#include <cstring>
#include <cstdlib>
#include <vector>
#include <memory>
using IOLock = bool;
static IOLock lock;
IOLock *IOLockAlloc() {return &lock;}
void IOLockLock(IOLock *l) {assert(!*l); *l=true;}
void IOLockUnlock(IOLock *l) {assert(*l); *l=false;}
volatile unsigned native_wifi_stats[29];
constexpr int kIOMapWriteCombineCache=7;
void iceland_power_log(const char *,...) {}
struct FakeMap {
    uintptr_t base;
    size_t n;
    void *addr;
    ~FakeMap(){free(addr);}
    uintptr_t getPhysicalAddress() const{return base;}
    size_t getLength() const{return n;}
};
struct Region{std::unique_ptr<FakeMap> keep; uintptr_t va=0;};
bool mapRegion(uint64_t pa,size_t bytes,Region &r,int flags) {
    assert(flags==kIOMapWriteCombineCache);
    void *p=nullptr;
    if(posix_memalign(&p,4096,bytes))return false;
    r.keep.reset(new FakeMap{pa,bytes,p});r.va=(uintptr_t)p;return true;
}
""" + impl + r"""
int main(){
    assert(kPcie0SidBase==0x1400u && kPcie0SidMask==1u);
    assert(!wifiArenaAlloc(1,nullptr) && !wifiArenaMap(nullptr,1,0));
    assert(wifiArenaInit() && !wifiArenaInit() && syncs==1);
    assert(!wifiArenaMap((void*)gArena.win[0].va,1,0));
    uint64_t pa=1;
    assert(!wifiArenaAlloc(SIZE_MAX,&pa) && pa==0);
    for(size_t n:{4096u,1u<<20,8u<<20,32u<<20}){
        auto p=(uint8_t*)wifiArenaAlloc(n,&pa);
        assert(p && pa && !p[0] && !p[n-1]);
        assert(wifiArenaMap(p,n,0)==pa && wifiArenaMap(p+n-1,1,0)==pa+n-1);
        assert(!wifiArenaMap(p+n-1,2,0) && !wifiArenaMap(p,0,0));
        unsigned before=syncs;
        wifiArenaSync(pa+n-1,2,0); wifiArenaSync(pa, SIZE_MAX,0);
        assert(syncs==before);
        wifiArenaSync(pa,n,0);assert(syncs==before+1);
        wifiArenaFree(p+16);assert(wifiArenaMap(p,n,0)==pa);
        wifiArenaFree(p);assert(!wifiArenaMap(p,1,0));
        wifiArenaFree(p);
    }
    assert(gArena.pages.used==1 && !lock && native_wifi_stats[26]==1);
}
""")

    def test_pools_enable_only_the_radio_and_buttons(self):
        import board_io, system_ro
        from test_board_io import base_args
        base = base_args()
        line = system_ro.performance_args(base,"io-pools")
        self.assertEqual(line, system_ro.performance_args(base,"io-press")+" wifi=3")
        self.assertLess(len(system_ro.native.SYSTEM_PREFIX + line), 1024)
        flags = board_io.profile("io-pools")
        self.assertFalse(flags["backlight"] or flags["sound"])
        self.assertTrue(flags["wifi"] and flags["timed_lock"] and flags["queue_diagnostics"])
        self.assertEqual(system_ro.performance_args(base, "io-fit"), line)
        self.assertEqual(board_io.kernel_sha("io-fit"), board_io.POOL_KERNEL)
        self.assertEqual(board_io.profile("io-fit"), flags)
        self.assertEqual(board_io.dma("io-fit"), board_io.dma("io-pools"))
        self.assertEqual(system_ro.QUEUE_DIRS["io-fit"], system_ro.POOLS)
        self.assertEqual(board_io.compression("io-fit"), "lzma")
        self.assertEqual(board_io.compression("io-pools"), "efi")

    def test_mapped_kernel_must_have_matching_ranges_msi_and_empty_owners(self):
        import radio_memory as radio
        import struct
        table = b"".join(struct.pack("<QII",a,b,0) for a,b in radio.POOLS)
        arena = bytes(56 + 2*24576 + 12) + struct.pack("<IIIQ",1,1,0,radio.POOLS[0][0])
        binary = bytearray(table + arena)
        radio.check_mapped(binary, len(table))
        for pos in (3, 16+2, 32+1, len(table)+56, len(binary)-20, len(binary)-8):
            binary[pos] ^= 1
            with self.assertRaises(ValueError):
                radio.check_mapped(binary, len(table))
            binary[pos] ^= 1
        for pos in (-1, 0, len(table)+1, len(binary)):
            with self.assertRaises(ValueError):
                radio.check_mapped(binary, pos)
