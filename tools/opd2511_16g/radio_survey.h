#pragma once
// Read the already-validated EFI map. Never dereference any surveyed address.
// A row describes one whole-MiB run within one conventional descriptor.
typedef struct { UINT32 start, count; } SURVEY_RUN;

static VOID survey_insert(SURVEY_RUN *top, UINT32 start, UINT32 count) {
    for (UINTN i = 0; i < 4; ++i) {
        if (count <= top[i].count) continue;
        for (UINTN j = 3; j > i; --j) top[j] = top[j-1];
        top[i].start = start;
        top[i].count = count;
        break;
    }
}

static VOID survey_map(const VOID *buf, UINTN bytes, UINTN stride, CHAR8 *out) {
    static const UINT32 spans[][2] = { OPD_RADIO_SURVEY };
    SURVEY_RUN top[4] = {};
    for (UINTN s = 0; s < sizeof(spans) / sizeof(spans[0]); ++s) {
        UINT32 start = spans[s][0], stop = spans[s][1];
        if (start >= stop || stop > 4096 || stop - start > 999) continue;
        for (UINT32 pos = start; pos < stop; ++pos) {
            if (dma_range_ok(buf, bytes, stride, FALSE, (UINT64)start << 20,
                             (UINT64)(pos + 1 - start) << 20)) continue;
            survey_insert(top, start, pos - start);
            // The failed extension may be the first MiB of the next descriptor.
            start = dma_range_ok(buf, bytes, stride, FALSE, (UINT64)pos << 20,
                                 1ULL << 20) ? pos : pos + 1;
        }
        survey_insert(top, start, stop - start);
    }
    // Fixed width, ASCII digits only. The command line terminator stays put.
    for (UINTN i = 0; i < 4; ++i) {
        UINT32 v = top[i].start * 1000 + top[i].count;
        for (UINTN j = 7; j; --j) {
            out[i*7 + j-1] = (CHAR8)('0' + v % 10);
            v /= 10;
        }
    }
}
