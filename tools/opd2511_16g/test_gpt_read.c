#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include "gpt_read.h"
#include "ufs_active.h"
#include "link_state.h"
#include "root_read.h"
#undef NULL
#define OPD_GPT_READ 1
#include "native_guard.h"

int main(void) {
    // Exact pre-command values reported by the OPD2511. IS=0x400 is a UIC
    // completion event, and cannot tell us the physical transmit lane state.
    assert(link_action(0x10f,0x400,0,1) == LINK_EXIT_HIBERN8);
    assert(link_action(0x10f,0x400,0,3) == LINK_QUERY_READY);
    assert(link_action(0x10f,0x400,0,UINT32_MAX) == LINK_STOP);
    assert(link_action(0x10f,0x400,1,1) == LINK_STOP);
    assert(link_action(0x10f,0x20400,0,1) == LINK_STOP);
    assert(link_action(0x10e,0x400,0,1) == LINK_STOP);
    EFI_MEMORY_DESCRIPTOR map[3] = {
        {.Type=7, .PhysicalStart=0xc5000000, .NumberOfPages=32},
        {.Type=0, .PhysicalStart=0xc5020000, .NumberOfPages=12},
    };
    #define OK(held) dma_map_ok(map, sizeof(map), sizeof(map[0]), held)
    assert(OK(FALSE) && !OK(TRUE));
    map[0].Type = EfiLoaderData;
    assert(!OK(FALSE) && OK(TRUE));
    map[0].Attribute = EFI_MEMORY_RUNTIME;
    assert(!OK(TRUE));
    map[0].Attribute = 0;
    --map[0].NumberOfPages;
    assert(!OK(TRUE));
    ++map[0].NumberOfPages;
    map[2].PhysicalStart=0xc501f000;
    map[2].NumberOfPages=1;
    assert(!OK(TRUE));
    assert(!usable_map(map, sizeof(map), sizeof(map[0]), FALSE));
    for (int wifi=0; wifi<=1; ++wifi) {
        UINT64 pa = wifi ? 0xb0000000 : 0xac000000, span = wifi ? 0x8000000 : 0x10000;
        EFI_MEMORY_DESCRIPTOR regions[3] = {
            {.Type=EfiConventionalMemory, .PhysicalStart=pa, .NumberOfPages=span/4096},
            {.Type=EfiConventionalMemory, .PhysicalStart=DMA_PA, .NumberOfPages=DMA_BYTES/4096},
        };
        #define EXTRA(h) dma_range_ok(regions,sizeof(regions),sizeof(regions[0]),h,pa,span)
        assert(EXTRA(FALSE) && !EXTRA(TRUE));
        regions[0].Type=EfiLoaderData;
        assert(EXTRA(TRUE) && !EXTRA(FALSE));
        regions[0].Attribute=EFI_MEMORY_RUNTIME;
        assert(!EXTRA(TRUE));
        regions[0].Attribute=0;
        regions[2].PhysicalStart=pa+span-4096;
        regions[2].NumberOfPages=1;
        assert(!EXTRA(TRUE));
        regions[2].NumberOfPages=0;
        --regions[0].NumberOfPages;
        assert(!EXTRA(TRUE));
        #undef EXTRA
    }
    uint8_t cdb[16] = {0};
    uint8_t root[10] = {0x28,0,0,0,0,0,0,0,1,0};
    const uint32_t sectors[] = {0, 1, 49736, 4444908, 99278591, 99278592, 103542783,
                                103542784, 124444415, 124444667, 0xffffffff};
    for (unsigned i=0; i<sizeof(sectors)/sizeof(sectors[0]); ++i) {
        for (int j=0; j<4; ++j) root[5-j] = (uint8_t)(sectors[i] >> (8*j));
        for (int len=0; len<=29; ++len) {
            root[8] = len;
            for (int op=0; op<256; ++op) {
                root[0]=op;
                bool ok = op == 0x28 && ((i==5 && len>=1 && len<=28) || (i==6 && len==1));
                assert(root_read_ok(true,0,root,10,2,8192,len*4096) == ok);
                assert(!root_read_ok(false,0,root,10,2,8192,len*4096));
                assert(!root_read_ok(true,0,root,10,1,8192,len*4096));
                assert(!root_read_ok(true,1,root,10,2,8192,len*4096));
            }
        }
    }
    assert(gpt_command(0, cdb, 6, 0, 0, 0));
    uint8_t active[6] = {0x1b,0,0,0,0x10,0};
    assert(!gpt_command(0xd0, active, 6, 0, 0, 0));
    assert(ufs_active(0xd0,active,6,0,0,0));
    assert(!ufs_active(0xd0,active,6,1,0,0));
    assert(!ufs_active(0xd0,active,6,0,0,1));
    assert(!ufs_active(0xd0,active,6,0,1,0));
    assert(!ufs_active(0xd0,active,10,0,0,0));
    for (int k=0; k<256; ++k) {
        assert(ufs_active(k,active,6,0,0,0) == (k==0xd0));
        for (int j=0; j<6; ++j) {
            uint8_t saved = active[j];
            active[j] = k;
            assert(ufs_active(0xd0,active,6,0,0,0) == (k==saved));
            active[j] = saved;
        }
    }
    for (int op = 0; op < 256; ++op) {
        cdb[0] = op;
        assert(gpt_command(0, cdb, 6, 0, 0, 0) == (op == 0));
    }
    cdb[8] = 1;
    const uint32_t addresses[] = {0, 1, 2, 5, 6, 49736, 4444908, 99278592, 124444666,
                                  124444667, 124444671, 124444672, UINT32_MAX};
    for (unsigned i=0; i<sizeof(addresses)/sizeof(addresses[0]); i++) {
        for (int j=0; j<4; ++j) cdb[5-j] = (uint8_t)(addresses[i] >> (8*j));
        for (int op=0; op<256; ++op) for (int dir=0; dir<4; ++dir) {
            cdb[0] = op;
            bool ok = op == 0x28 && dir == 2 && (i <= 3 || i == 9 || i == 10);
            assert(gpt_command(0,cdb,10,dir,8192,4096) == ok);
            assert(!gpt_command(1,cdb,10,dir,8192,4096));
            assert(!gpt_command(0,cdb,10,dir,8192,8192));
            assert(!gpt_command(0,cdb,10,dir,0,4096));
            assert(!gpt_command(0,cdb,16,dir,8192,4096));
        }
    }
    return 0;
}
