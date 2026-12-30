#include <cassert>
#include <cstdlib>
#include <cstring>
#include <initializer_list>
#include "SeedDisk.h"

static unsigned live = 0, limit = 32;
static void *IOMallocZero(size_t n) {
    assert(n == 4096);
    if (live == limit) return nullptr;
    ++live;
    return calloc(1, n);
}
static void IOFree(void *ptr, size_t n) {
    assert(n == 4096 && ptr && live);
    --live;
    free(ptr);
}
#include "OpdVolatile.h"

struct Buffer {
    uint8_t data[8192] = {};
    size_t max = sizeof(data);
    size_t writeBytes(size_t off, const void *p, size_t n) {
        n = n > max ? max : n;
        memcpy(data + off, p, n);
        return n;
    }
    size_t readBytes(size_t off, void *p, size_t n) {
        n = n > max ? max : n;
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
    OpdVolatile disk;
    Buffer b;
    bool oom = false;
    auto io = [&](bool write, uint64_t at, uint64_t count) {
        return disk.transfer(seed, &b, write, at, count, oom);
    };
    assert(io(false, 0, 8192) == 8192 && b.data[0] == 0x42 && !b.data[4096] && !live);
    memset(b.data, 0xa6, sizeof(b.data));
    assert(io(true, 512, 4096) == 4096 && !oom);
    assert(io(false, 0, 8192) == 8192 && !oom);
    assert(b.data[511] == 0x42 && b.data[512] == 0xa6 && b.data[4607] == 0xa6 &&
           b.data[4608] == 0 && original[512] == 0x42);
    for (auto edge : {1ULL << 21, 1ULL << 30, 63ULL << 30}) {
        memset(b.data, 0x80, sizeof(b.data));
        assert(io(true, edge - 512, 1024) == 1024 && !oom);
        memset(b.data, 0, sizeof(b.data));
        assert(io(false, edge - 512, 1024) == 1024 && b.data[0] == 0x80 && b.data[1023] == 0x80);
    }
    limit = live;
    assert(!io(true, seed.bytes - 4096, 4096) && oom);
    assert(!io(true, seed.bytes - 512, 1024) && !oom);
    assert(!io(true, UINT64_MAX, 4096));
    limit += 3;
    b.max = 256;
    assert(io(true, seed.bytes - 4096, 4096) == 256 && !oom);
    b.max = 4096;
    assert(io(false, seed.bytes - 4096, 4096) == 4096 && b.data[255] == 0x80 && !b.data[256]);
    disk.clear();
    assert(live == 0 && io(false, 0, 4096) == 4096 && b.data[512] == 0x42);
}
