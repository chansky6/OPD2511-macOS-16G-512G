#pragma once
// Each pool must be in one eligible EFI descriptor. Never span a gap or combine
// reservations. All three reservations are required before the radio can run.
#include "OpdWifiRanges.h"
typedef struct { UINT64 pa; UINT32 bytes; } OPD_WIFI_REGION;
static const OPD_WIFI_REGION opd_wifi[] = { OPD_RADIO_RANGES };
STATIC_ASSERT(sizeof(opd_wifi)/sizeof(opd_wifi[0]) == 3, "wrong pool count");

static BOOLEAN wifi_map_ok(const VOID *map, UINTN bytes, UINTN stride, BOOLEAN held) {
    UINT64 total = 0;
    for (UINTN i=0; i<3; ++i) {
        UINT64 pa = opd_wifi[i].pa, length = opd_wifi[i].bytes;
        if (pa < 0x80000000ULL || pa >= 0x100000000ULL || length > 0x100000000ULL-pa ||
            (pa < DMA_PA+DMA_BYTES && pa+length > DMA_PA) ||
            !dma_range_ok(map, bytes, stride, held, pa, length)) return FALSE;
        for (UINTN j=0; j<i; ++j)
            if (pa < opd_wifi[j].pa+opd_wifi[j].bytes && pa+length > opd_wifi[j].pa) return FALSE;
        total += length;
    }
    return total == (96ULL<<20);
}

static BOOLEAN wifi_hold(EFI_BOOT_SERVICES *bs, UINTN *count) {
    if (*count) return FALSE;
    while (*count < 3) {
        const OPD_WIFI_REGION *r = &opd_wifi[*count];
        EFI_PHYSICAL_ADDRESS addr = r->pa;
        if (bs->AllocatePages(AllocateAddress, EfiLoaderData, r->bytes / EFI_PAGE_SIZE, &addr)
            != EFI_SUCCESS || addr != r->pa) return FALSE;
        ++*count;
    }
    return TRUE;
}

static VOID wifi_release(EFI_BOOT_SERVICES *bs, UINTN count) {
    while (count) {
        const OPD_WIFI_REGION *r = &opd_wifi[--count];
        bs->FreePages(r->pa, r->bytes / EFI_PAGE_SIZE);
    }
}
