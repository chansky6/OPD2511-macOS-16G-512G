#pragma once
#include "OpdVolatile.h"

// RAM Data only. NativeRamBlock holds the device gate across each operation.
// The seed is immutable. Reuse the original sparse directory and cleanup path.
struct OpdRamData : OpdVolatile {
    static constexpr uint64_t budget = 2ULL << 30;
    uint32_t capped = 0, no_memory = 0;
    uint64_t peak = 0, reclaimed = 0;
    uint8_t scratch[4096] = {};

    void clear() {
        OpdVolatile::clear();
        peak = reclaimed = 0;
        capped = no_memory = 0;
        memset(scratch, 0, sizeof(scratch));
    }

    void *pageAlloc() {
        if (used >= budget) { ++capped; return nullptr; }
        void *p = IOMallocZero(4096);
        if (!p) { ++no_memory; return nullptr; }
        used += 4096;
        if (peak < used) peak = used;
        return p;
    }

    uint8_t **slot(uint64_t index, bool create) {
        Group *&g = groups[index >> 18];
        if (!g && create) g = static_cast<Group *>(pageAlloc());
        if (!g) return nullptr;
        Leaf *&l = g->leaves[(index >> 9) & 511];
        if (!l && create) l = static_cast<Leaf *>(pageAlloc());
        return l ? &l->pages[index & 511] : nullptr;
    }

    void drop(uint8_t **entry) {
        if (!entry || !*entry) return;
        IOFree(*entry, 4096);
        *entry = nullptr;
        used -= 4096;
        ++reclaimed;
    }

    // Hints concern only whole unseeded pages. Never expose the original
    // contents of a page whose seed was overwritten, even after a discard.
    template<class Extent>
    bool discard(const SeedDisk &seed, const Extent *ranges, unsigned count) {
        if (seed.bytes != bytes || (!ranges && count)) return false;
        for (unsigned i=0; i<count; ++i) {
            uint64_t first = ranges[i].blockStart;
            if (first > bytes/512 || ranges[i].blockCount > bytes/512 - first) return false;
        }
        for (unsigned i=0; i<count; ++i) {
            uint64_t first = ranges[i].blockStart, end = (first + ranges[i].blockCount) / 8;
            for (uint64_t index = (first+7)/8; index < end;) {
                if (!groups[index >> 18]) { index = ((index >> 18)+1) << 18; continue; }
                uint8_t **entry = slot(index, false);
                if (!entry) { index = ((index >> 9)+1) << 9; continue; }
                if (*entry && !seed.find(index)) drop(entry);
                ++index;
            }
        }
        return true;
    }

    template<class Buffer>
    uint64_t transfer(const SeedDisk &seed, Buffer *buffer, bool write,
                      uint64_t offset, uint64_t length, bool &oom) {
        static const uint8_t zero[4096] = {};
        oom = false;
        if (!buffer || seed.bytes != bytes || offset >= bytes || length > bytes - offset) return 0;
        uint64_t done = 0;
        while (done < length) {
            uint64_t at = offset + done, index = at >> 12, skip = at & 4095;
            uint64_t n = 4096 - skip;
            if (n > length - done) n = length - done;
            uint8_t **entry = slot(index, false);
            const uint8_t *original = seed.find(index);
            if (!original) original = zero;
            const uint8_t *current = entry && *entry ? *entry : original;
            if (!write) {
                uint64_t actual = buffer->writeBytes(done, current + skip, n);
                if (actual > n) break;
                done += actual;
                if (actual != n) break;
                continue;
            }
            // Stage one page off the kernel stack. No allocations for a zero
            // write to a hole, a duplicate page, or a return to the seed.
            if (n != 4096) memcpy(scratch, current, 4096);
            uint64_t actual = buffer->readBytes(done, scratch + skip, n);
            if (!actual || actual > n) break;
            if (n == 4096 && actual < n) memcpy(scratch+actual, current+actual, n-actual);
            if (memcmp(scratch, original, 4096) == 0) {
                drop(entry);
            } else {
                if (!entry) entry = slot(index, true);
                if (entry && !*entry) *entry = static_cast<uint8_t *>(pageAlloc());
                if (!entry || !*entry) { oom = true; break; }
                memcpy(*entry, scratch, 4096);
            }
            done += actual;
            if (actual != n) break;
        }
        return done;
    }
};
