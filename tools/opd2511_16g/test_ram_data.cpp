#include <cassert>
#include <cstdlib>
#include <cstring>
#include <cstdint>
#include <initializer_list>
static unsigned live, limit = 32;
static void *IOMallocZero(size_t n) {
    assert(n == 4096);
    if (live >= limit) return nullptr;
    ++live;
    return calloc(1, n);
}
static void IOFree(void *ptr, size_t n) {
    assert(n == 4096 && ptr && live);
    --live;
    free(ptr);
}
#include "OpdRamData.h"

struct Range { uint64_t blockStart, blockCount; };
struct Buffer {
    uint8_t data[8192] = {};
    size_t max = sizeof(data);
    size_t writeBytes(size_t off, const void *p, size_t n) {
        if (n > max) n = max;
        memcpy(data + off, p, n);
        return n;
    }
    size_t readBytes(size_t off, void *p, size_t n) {
        if (n > max) n = max;
        memcpy(p, data + off, n);
        return n;
    }
};

int main() {
    uint8_t original[4096];
    memset(original, 0x42, sizeof(original));
    uint8_t *pages[] = {original};
    uint64_t index[] = {0};
    SeedDisk seed{64ULL << 30, 1, 1, 4096, index, pages};
    static_assert(OpdRamData::budget == 2ULL << 30 && OpdVolatile::budget == 1ULL << 30);
    OpdRamData disk{};
    Buffer b;
    bool oom = false;
    auto io = [&](bool write, uint64_t at, uint64_t count) {
        return disk.transfer(seed, &b, write, at, count, oom);
    };
    auto fill = [&](int byte) { memset(b.data, byte, sizeof(b.data)); };
    assert(io(true, 4096, 8192) == 8192 && !live);
    assert(io(true, 0, 4096) == 4096 && live == 3);
    Range seedOnly{0, 8};
    assert(disk.discard(seed, &seedOnly, 1) && live == 3);
    assert(io(false, 0, 4096) == 4096 && !b.data[0] && original[0] == 0x42);
    fill(0x42);
    assert(io(true, 0, 4096) == 4096 && live == 2 && disk.reclaimed == 1);
    fill(0x27);
    assert(io(true, 3584, 1024) == 1024 && !oom);
    Range bad[] = {{8,8}, {seed.bytes / 512 - 1, 2}}, wrap{1, UINT64_MAX};
    assert(!disk.discard(seed, bad, 2) && !disk.discard(seed, &wrap, 1));
    Range partial{9,7};
    assert(disk.discard(seed, &partial, 1));
    assert(io(false, 0, 8192) == 8192 && b.data[3583] == 0x42 && b.data[3584] == 0x27 &&
           b.data[4607] == 0x27 && !b.data[4608]);
    assert(disk.discard(seed, bad, 1) && disk.reclaimed == 2);
    assert(io(false, 4096, 4096) == 4096 && !b.data[0]);
    fill(0x76);
    b.max = 512;
    assert(io(true, 0, 4096) == 512 && !oom);
    assert(io(true, 4096-256, 4096) == 768 && !oom);
    b.max = 8192;
    assert(io(false, 0, 8192) == 8192 && b.data[511] == 0x76 && b.data[512] == 0x42 &&
           b.data[4095] == 0x76 && b.data[4096] == 0x76 && !b.data[4608]);
    assert(!io(true, seed.bytes - 512, 1024) && !io(true, UINT64_MAX, 512) && !oom);
    limit = live;
    fill(0x7e);
    assert(!io(true, seed.bytes - 4096, 4096) && oom && disk.no_memory == 1 && !disk.capped);
    limit += 8;
    // Simulate accounting near both limits without allocating GiB in CI.
    disk.used = OpdVolatile::budget;
    assert(io(true, 8192, 4096) == 4096 && !oom);
    disk.used = disk.budget - 4096;
    assert(io(true, 12288, 8192) == 4096 && oom && disk.capped == 1 && disk.no_memory == 1);
    assert(disk.peak == disk.budget && disk.used == disk.budget);
    fill(0x19);
    assert(io(true, 12288, 4096) == 4096 && !oom);
    fill(0);
    assert(io(true, 12288, 4096) == 4096 && disk.used == disk.budget - 4096);
    fill(0x73);
    assert(io(true, 16384, 4096) == 4096 && !oom);
    disk.used = live * 4096;
    assert(io(true, seed.bytes - 4096, 4096) == 4096);
    Range all{0, seed.bytes / 512};
    assert(disk.discard(seed, &all, 1));
    assert(io(false, seed.bytes - 4096, 4096) == 4096 && !b.data[0]);
    assert(io(false, 0, 4096) == 4096 && b.data[0] == 0x76);
    disk.clear();
    assert(!live && !disk.used && !disk.peak && !disk.reclaimed && !disk.capped && !disk.no_memory);
}
