// The callback must release the display outside the presenter lock exactly once.
#include "NativeGOPWire.h"
#include <cassert>
using IOReturn = int;
using task_t = unsigned *;
using wait_result_t = int;
enum {kIOReturnSuccess, kIOReturnUnsupported, kIOReturnTimeout, kIOReturnNotReady,
      kIOReturnNoMemory, kIOReturnBadArgument, kIOReturnAborted, kIOMapAnywhere,
      kMillisecondScale, THREAD_ABORTSAFE, THREAD_AWAKENED, THREAD_INTERRUPTED, THREAD_TIMED_OUT};
struct IOService {};
struct IOLock { bool held = false; } lock;
static void IOLockLock(IOLock *l) { assert(!l->held); l->held = true; }
static void IOLockUnlock(IOLock *l) { assert(l->held); l->held = false; }
static void IOLockWakeup(IOLock *, void *, bool) {}
static int IOLockSleepDeadline(IOLock *, void *, uint64_t, int) {return THREAD_TIMED_OUT;}
static void clock_interval_to_deadline(uint32_t, int, uint64_t *d) {*d = 4;}
static uint64_t mach_absolute_time() {return 0;}
static void absolutetime_to_nanoseconds(uint64_t t, uint64_t *out) {*out = t;}
static int proc_selfpid() {return 1;}
static void task_reference(task_t t) {++*t;}
static void task_deallocate(task_t t) {assert(*t); --*t;}
struct Reference {
    int refs = 1;
    void retain() {assert(refs > 0); ++refs;}
    void release() {assert(refs > 0); --refs;}
    uint64_t getLength() {return 4096;}
};
struct IOMemoryMap : Reference {
    uint64_t address = 0;
    uint64_t getVirtualAddress() {return address;}
};
struct IOMemoryDescriptor : Reference {
    IOMemoryMap *mapping = nullptr;
    void (*onMap)() = nullptr;
    IOMemoryMap *createMappingInTask(task_t, int, int) {
        if (onMap) onMap();
        if (mapping) mapping->retain();
        return mapping;
    }
};
#define OSSafeReleaseNULL(p) do { if (p) (p)->release(); (p) = nullptr; } while (0)
static uint64_t native_gop_gpu_offers, native_gop_gpu_completions, native_gop_gpu_failures;
static uint64_t native_gop_gpu_abandoned, native_gop_wait_stats[7], native_gop_wait_ring[64][3];
static uint32_t native_gop_wait_ring_count, native_gop_wait_reasons[4];
struct Display { unsigned count = 0; int status = 0; };
static void native_legacy_gpu_complete(void *ctx, int status) {
    assert(!lock.held);
    auto &display = *static_cast<Display *>(ctx);
    display.count++;
    display.status = status;
}
#include "presenter.inc"

int main() {
    static NativeGOPPresenter p;
    static IOMemoryDescriptor frame;
    static Display display;
    unsigned task = 0;
    NGPSwap result{};
    p.online = p.gpuMode = p.gpuClient = true;
    IOMemoryMap map;
    for (int attempt = 0; attempt < 2; ++attempt) {
        frame.mapping = attempt ? &map : nullptr;
        assert(p.offer(&display, &frame, 64, 16, 16, NGP_BGRX8888));
        assert(p.waitSwap(&task, 1, &result) == kIOReturnNoMemory);
        assert(!p.swap.offered && !p.swap.delivered);
        assert(display.count == attempt + 1 && display.status == kIOReturnNoMemory);
        assert(native_gop_gpu_failures == display.count && frame.refs == 1 && map.refs == 1);
    }
    // Cancelling the original frame during mapping must leave the next frame untouched.
    frame.mapping = nullptr;
    frame.onMap = [] {
        p.abandonSwap();
        p.gpuClient = true;
        assert(p.offer(&display, &frame, 64, 16, 16, NGP_BGRX8888));
    };
    assert(p.offer(&display, &frame, 64, 16, 16, NGP_BGRX8888));
    assert(p.waitSwap(&task, 1, &result) == kIOReturnNoMemory);
    assert(display.count == 3 && display.status == kIOReturnAborted);
    assert(p.swap.offered && !p.swap.delivered && native_gop_gpu_failures == 2);
    frame.onMap = nullptr;
    frame.mapping = &map;
    map.address = 0x4000;
    assert(p.waitSwap(&task, 1, &result) == kIOReturnSuccess && result.sequence == 4);
    assert(p.completeSwap(result.sequence, 0) == kIOReturnSuccess);
    assert(display.count == 4 && display.status == 0 && native_gop_gpu_completions == 1);
    p.abandonSwap();
    assert(frame.refs == 1 && map.refs == 1 && !task && !lock.held);
}
