// One physical extent per request. Never derive a bus address from another
// pool's base. Only page zero of pool 0 is reserved for the MSI target.
#include "OpdWifiRanges.h"
#include "OpdDma.h"

constexpr uint16_t kPcie0SidBase = 0x1400u;
constexpr uint16_t kPcie0SidMask = 0x0001u;
// The existing controller's address-width check needs the highest bus address.
constexpr uint64_t kWifiDmaPa = opdRegions[1].pa;
constexpr uint32_t kWifiDmaSz = opdRegions[1].bytes;
static_assert(opdRegions[0].pa + opdRegions[0].bytes <= opdRegions[2].pa);
static_assert(opdRegions[2].pa + opdRegions[2].bytes <= 0xc5000000ULL);
static_assert(kWifiDmaPa >= 0xc5020000ULL && kWifiDmaPa+kWifiDmaSz <= 0x100000000ULL);

struct OpdWifiArena {
    Region win[3];
    IOLock *lock = nullptr;
    OpdDma pages{};
    uint64_t iova = opdRegions[0].pa;
} gArena;

static void opdCacheRange(uintptr_t va, size_t n) {
    for (uintptr_t p = va & ~static_cast<uintptr_t>(63u); p < va+n; p += 64)
        __asm__ volatile("dc civac, %0" :: "r"(p) : "memory");
    __asm__ volatile("dsb sy" ::: "memory");
}

bool wifiArenaInit() {
    if (gArena.lock) return false;
    for (unsigned i=0; i<3; ++i) {
        const auto &r = opdRegions[i];
        Region &win = gArena.win[i];
        if (!mapRegion(r.pa, r.bytes, win, kIOMapWriteCombineCache) ||
            (win.va & 4095u) || win.va > UINTPTR_MAX-r.bytes ||
            win.keep->getLength() != r.bytes || win.keep->getPhysicalAddress() != r.pa)
            return false;
    }
    gArena.lock = IOLockAlloc();
    if (!gArena.lock) return false;
    bzero(reinterpret_cast<void *>(gArena.win[0].va), 4096u);
    opdCacheRange(gArena.win[0].va, 4096u);
    iceland_power_log("iceland-wifi: OPD2511 three DMA pools ready\n");
    return true;
}

static uint64_t opdToBus(const void *p) {
    const uintptr_t a = reinterpret_cast<uintptr_t>(p);
    for (unsigned i=0; i<3; ++i) {
        const uintptr_t base = gArena.win[i].va;
        if (base && a >= base && a-base < opdRegions[i].bytes)
            return opdRegions[i].pa + (a-base);
    }
    return 0;
}

void *wifiArenaAlloc(size_t n, uint64_t *bus) {
    if (bus) *bus = 0;
    if (!gArena.lock) return nullptr;
    IOLockLock(gArena.lock);
    const uint64_t pa = gArena.pages.alloc(n);
    const int i = pa ? gArena.pages.locate(pa, n) : -1;
    __atomic_store_n(&native_wifi_stats[25], gArena.pages.peak, __ATOMIC_RELEASE);
    __atomic_store_n(&native_wifi_stats[26], gArena.pages.failures, __ATOMIC_RELEASE);
    IOLockUnlock(gArena.lock);
    if (i < 0) return nullptr;
    uintptr_t va = gArena.win[i].va + (pa-opdRegions[i].pa);
    const size_t size = (n+4095) & ~static_cast<size_t>(4095);
    bzero(reinterpret_cast<void *>(va), size);
    opdCacheRange(va, size);
    if (bus) *bus = pa;
    return reinterpret_cast<void *>(va);
}

void wifiArenaFree(void *p) {
    if (!p || !gArena.lock) return;
    IOLockLock(gArena.lock);
    gArena.pages.release(opdToBus(p));
    IOLockUnlock(gArena.lock);
}

uint64_t wifiArenaMap(void *p, size_t n, int) {
    if (!p || !gArena.lock) return 0;
    const uint64_t bus = opdToBus(p);
    IOLockLock(gArena.lock);
    const bool valid = gArena.pages.locate(bus, n) >= 0;
    IOLockUnlock(gArena.lock);
    return valid ? bus : 0;
}

void wifiArenaSync(uint64_t bus, size_t n, int) {
    if (!gArena.lock) return;
    IOLockLock(gArena.lock);
    const int i = gArena.pages.locate(bus, n);
    IOLockUnlock(gArena.lock);
    if (i >= 0) opdCacheRange(gArena.win[i].va + (bus-opdRegions[i].pa), n);
}
