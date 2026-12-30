#pragma once
#include <Uefi.h>

// DarwinBoot's measured, 16 KiB-aligned 6 GiB window. The first part contains
// the kernel, boot arguments, ADT and 96 MiB of startup scratch space.
#define KERNEL_PA 0x8d0004000ULL
#define KERNEL_WINDOW 0x180000000ULL
#ifdef OPD_SYSTEM_HEAD
#define KERNEL_HEAD OPD_SYSTEM_HEAD
#elif defined(OPD_ACTIVE)
#define KERNEL_HEAD 0xe900000ULL
#else
#define KERNEL_HEAD 0xe8fc000ULL
#endif
#define MAP_LIMIT 0x40000U

#ifdef OPD_GPT_READ
// WRWG in the second row of the passive low-memory check. Recheck the
// allocation immediately before leaving firmware. UFS always uses this exact range.
#define DMA_PA 0xc5000000ULL
#define DMA_BYTES 0x20000ULL
#if defined(OPD_AUDIO_DMA) && defined(OPD_WIFI_DMA)
#error Test one additional driver at a time
#elif defined(OPD_AUDIO_DMA)
#define IO_DMA_PA 0xac000000ULL
#define IO_DMA_BYTES 0x10000ULL
#elif defined(OPD_WIFI_DMA)
#define IO_DMA_PA 0xb0000000ULL
#define IO_DMA_BYTES 0x8000000ULL
#endif
static BOOLEAN dma_range_ok(const VOID *buf, UINTN bytes, UINTN stride, BOOLEAN held, UINT64 pa, UINT64 length) {
    if (!length || length > MAX_UINT64-pa || (pa|length) % EFI_PAGE_SIZE) return FALSE;
    if (!buf || !bytes || bytes > MAP_LIMIT || stride < sizeof(EFI_MEMORY_DESCRIPTOR) ||
        stride % 8 || bytes % stride) return FALSE;
    BOOLEAN found = FALSE;
    for (UINTN i=0; i<bytes; i+=stride) {
        const EFI_MEMORY_DESCRIPTOR *d = (const VOID *)((const UINT8 *)buf+i);
        UINT64 start = d->PhysicalStart;
        if (!d->NumberOfPages || start >= pa+length) continue;
        if (d->NumberOfPages > (MAX_UINT64-start)/EFI_PAGE_SIZE) return FALSE;
        UINT64 end = start+d->NumberOfPages*EFI_PAGE_SIZE;
        if (end <= pa) continue;
        if (found || start > pa || end < pa+length || start % EFI_PAGE_SIZE ||
            d->Type != (held ? EfiLoaderData : EfiConventionalMemory) ||
            (d->Attribute & (EFI_MEMORY_RUNTIME | EFI_MEMORY_RO | EFI_MEMORY_RP |
                             EFI_MEMORY_NV | EFI_MEMORY_SP | EFI_MEMORY_HOT_PLUGGABLE)))
            return FALSE;
        found = TRUE;
    }
    return found;
}
#ifdef OPD_SPLIT_WIFI
#if defined(IO_DMA_PA)
#error Multiple radio or audio regions requested
#endif
#include "radio_guard.h"
#endif
static BOOLEAN dma_map_ok(const VOID *buf, UINTN bytes, UINTN stride, BOOLEAN held) {
    if (!dma_range_ok(buf, bytes, stride, held, DMA_PA, DMA_BYTES)) return FALSE;
#ifdef IO_DMA_PA
    if (!dma_range_ok(buf, bytes, stride, held, IO_DMA_PA, IO_DMA_BYTES)) return FALSE;
#endif
#ifdef OPD_SPLIT_WIFI
    if (!wifi_map_ok(buf, bytes, stride, held)) return FALSE;
#endif
    return TRUE;
}
#endif

// Before a reservation, require the entire window to be ordinary free RAM.
// After it, only our fixed allocation may differ. No loader pages outside it
// are reclaimed. The map key used for ExitBootServices comes from this same map.
static BOOLEAN usable_map(const VOID *buf, UINTN bytes, UINTN stride, BOOLEAN held) {
    if (!buf || !bytes || bytes > MAP_LIMIT || stride < sizeof(EFI_MEMORY_DESCRIPTOR) ||
        stride % 8 || bytes % stride) return FALSE;
    UINT64 cursor = KERNEL_PA;
    const UINT64 limit = KERNEL_PA + KERNEL_WINDOW, split = KERNEL_PA + KERNEL_HEAD;
    while (cursor < limit) {
        UINT64 next = cursor, following = limit;
        for (UINTN i = 0; i < bytes; i += stride) {
            const EFI_MEMORY_DESCRIPTOR *d = (const VOID *)((const UINT8 *)buf + i);
            UINT64 start = d->PhysicalStart;
            if (!d->NumberOfPages || start >= limit) continue;
            if (d->NumberOfPages > (MAX_UINT64 - start) / EFI_PAGE_SIZE) return FALSE;
            UINT64 end = start + d->NumberOfPages * EFI_PAGE_SIZE;
            if (end <= cursor) continue;
            if (start > cursor) {
                if (start < following) following = start;
                continue;
            }
            UINT32 expected = held && cursor < split ? EfiLoaderData : EfiConventionalMemory;
            if (next != cursor || start % EFI_PAGE_SIZE || d->Type != expected ||
                (held && cursor < split && end > split) ||
                (d->Attribute & (EFI_MEMORY_RUNTIME | EFI_MEMORY_RO | EFI_MEMORY_RP |
                                 EFI_MEMORY_NV | EFI_MEMORY_SP | EFI_MEMORY_HOT_PLUGGABLE)))
                return FALSE;
            next = end < limit ? end : limit;
        }
        if (next == cursor || next > following) return FALSE;
        cursor = next;
    }
    return TRUE;
}
