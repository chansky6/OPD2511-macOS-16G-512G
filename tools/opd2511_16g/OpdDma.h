#pragma once
// Metadata stays in host RAM. The caller serializes operations with the radio lock.
// All alignments are applied to the bus address, even for a nonaligned pool base.
struct OpdRegion { uint64_t pa; uint32_t bytes; };
static constexpr OpdRegion opdRegions[] = {OPD_RADIO_RANGES};
static_assert(sizeof(opdRegions)/sizeof(opdRegions[0]) == 3);
static_assert(opdRegions[0].bytes + opdRegions[1].bytes + opdRegions[2].bytes == (96u << 20));

struct OpdDma {
    static constexpr unsigned page = 4096, pages = (96u<<20)/page;
    // One-based first page index in the metadata table. Zero means unused.
    uint16_t owner[pages]{};
    unsigned hint[3]{}, used = 1, peak = 1, failures = 0;

    static unsigned offset(unsigned region) {
        unsigned result = 0;
        for (unsigned i=0; i<region; ++i) result += opdRegions[i].bytes/page;
        return result;
    }

    uint64_t alloc(size_t n) {
        if (!n || n > opdRegions[0].bytes) { ++failures; return 0; }
        const unsigned count = (unsigned)((n+page-1)/page);
        unsigned align = 1;
        while (align < count && align < 4096) align <<= 1;
        for (unsigned pass=0; pass<3; ++pass) {
            const unsigned region = count <= 256 ? 2-pass : pass;
            const auto &r = opdRegions[region];
            const unsigned cap = r.bytes/page, floor = region ? 0 : 1; // MSI sink
            if (cap-floor < count) continue;
            const unsigned base = offset(region), physical = (unsigned)(r.pa/page);
            // Resume small requests at a free hint. The second pass searches
            // the entire pool, including a possible run crossing the hint.
            for (unsigned turn=0; turn<2; ++turn) {
                if (turn && (count != 1 || !hint[region])) break;
                unsigned pos = !turn && count==1 && hint[region] ? hint[region] : floor;
                while (pos <= cap-count) {
                    pos += (0u-(physical+pos)) & (align-1);
                    if (pos > cap-count) break;
                    unsigned j=0;
                    while (j<count && !owner[base+pos+j]) ++j;
                    if (j != count) { pos += j+1; continue; }
                    for (unsigned k=0; k<count; ++k) owner[base+pos+k]=(uint16_t)(base+pos+1);
                    hint[region] = pos+count;
                    used += count;
                    if (used > peak) peak = used;
                    return r.pa + (uint64_t)pos*page;
                }
            }
        }
        ++failures;
        return 0;
    }

    int locate(uint64_t pa, size_t n) const {
        if (!n) return -1;
        for (unsigned i=0; i<3; ++i) {
            const auto &r = opdRegions[i];
            if (pa < r.pa || pa-r.pa >= r.bytes || n > r.bytes-(pa-r.pa)) continue;
            const unsigned a = offset(i) + (unsigned)(pa-r.pa)/page;
            const unsigned b = offset(i) + (unsigned)(pa-r.pa+n-1)/page;
            if (owner[a] && owner[a]==owner[b]) return (int)i;
        }
        return -1;
    }

    bool release(uint64_t pa) {
        const int region = locate(pa, 1);
        if (region < 0 || pa%page) return false;
        const unsigned i = offset((unsigned)region) + (unsigned)(pa-opdRegions[region].pa)/page;
        if (owner[i] != i+1) return false;
        for (unsigned j=i; j<pages && owner[j]==i+1; ++j) { owner[j]=0; --used; }
        return true;
    }
};
