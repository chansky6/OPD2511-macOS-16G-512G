#pragma once
// Post-failure diagnostics only. The admission checks remain in native_guard.h.
// Bits, left to right on screen: kernel, UFS, radio pools 0, 1 and 2.
static UINTN radio_status(const VOID *buf, UINTN bytes, UINTN stride, BOOLEAN held) {
    UINTN mask = usable_map(buf, bytes, stride, held) ? 1u : 0u;
    if (dma_range_ok(buf, bytes, stride, held, DMA_PA, DMA_BYTES)) mask |= 2u;
    for (UINTN i=0; i<3; ++i)
        if (dma_range_ok(buf, bytes, stride, held, opd_wifi[i].pa, opd_wifi[i].bytes))
            mask |= 4u << i;
    return mask;
}
