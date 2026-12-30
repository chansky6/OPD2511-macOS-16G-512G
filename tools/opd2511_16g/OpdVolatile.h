#pragma once
#include "SeedDisk.h"

// One 64 GiB Data disk. NativeRamBlock holds its gate across each request.
// The original seed stays immutable. No UFS callbacks or backing store.
struct OpdVolatile {
    static constexpr uint64_t bytes = 64ULL << 30;
    static constexpr uint64_t budget = 1ULL << 30;
    struct Leaf { uint8_t *pages[512]; };
    struct Group { Leaf *leaves[512]; };
    static_assert(sizeof(Leaf) == 4096 && sizeof(Group) == 4096, "arm64 pages");
    Group *groups[64] = {};
    uint64_t used = 0;

    void *allocate() {
        if (used >= budget) return nullptr;
        void *p = IOMallocZero(4096);
        if (p) used += 4096;
        return p;
    }

    template<class Buffer>
    uint64_t transfer(const SeedDisk &seed, Buffer *buffer, bool write,
                      uint64_t offset, uint64_t length, bool &oom) {
        static const uint8_t zeros[4096] = {};
        oom = false;
        if (!buffer || seed.bytes != bytes || offset >= bytes || length > bytes - offset)
            return 0;
        uint64_t done = 0;
        while (done < length) {
            uint64_t pos = offset + done;
            uint64_t skip = pos & 4095;
            uint64_t n = 4096 - skip;
            if (n > length - done) n = length - done;
            Group *&group = groups[pos >> 30];
            if (write && !group) group = static_cast<Group *>(allocate());
            unsigned l = (pos >> 21) & 511, p = (pos >> 12) & 511;
            if (write && group && !group->leaves[l])
                group->leaves[l] = static_cast<Leaf *>(allocate());
            Leaf *leaf = group ? group->leaves[l] : nullptr;
            uint8_t *page = leaf ? leaf->pages[p] : nullptr;
            const uint8_t *src = page ? page : seed.find(pos >> 12);
            if (write && !page) {
                if (!leaf || !(page = static_cast<uint8_t *>(allocate()))) {
                    oom = true;
                    break;
                }
                if (src) memcpy(page, src, 4096);
                leaf->pages[p] = page;
            }
            uint64_t actual = write ? buffer->readBytes(done, page + skip, n)
                                    : buffer->writeBytes(done, (src ? src : zeros) + skip, n);
            if (actual > n) break;
            done += actual;
            if (actual != n) break;
        }
        return done;
    }

    void clear() {
        for (Group *&g : groups) {
            if (!g) continue;
            for (Leaf *leaf : g->leaves) {
                if (!leaf) continue;
                for (uint8_t *page : leaf->pages) if (page) IOFree(page, 4096);
                IOFree(leaf, 4096);
            }
            IOFree(g, 4096);
            g = nullptr;
        }
        used = 0;
    }
};
