/* Single-boot diagnostics. The GOP driver retains the original IOMemoryMap.
 * Do not map or program display registers here. Font is XNU's 8 x 16 iso_font. */
#ifndef OPD_DISPLAY_H
#define OPD_DISPLAY_H
struct opd_screen {
    uintptr_t va;
    unsigned stride;
    unsigned state;
};

static inline bool
opd_screen_bind(struct opd_screen *s, uintptr_t va, uint64_t pa, uint64_t length,
                unsigned w, unsigned h, unsigned stride)
{
    if (!va || (va & 3) || (pa & 3) || w != 3392 || h != 2400 ||
        stride < 3392*4 || stride > 4096*4 || (stride & 3) ||
        length != (uint64_t)stride*h || length > ~(uintptr_t)0 - va ||
        pa < 0xfc800000ULL || pa >= 0xff300000ULL || length > 0xff300000ULL - pa)
        return false;
    unsigned expected = 0;
    if (!__atomic_compare_exchange_n(&s->state, &expected, 1, false,
                                     __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) return false;
    s->stride = stride;
    s->va = va;
    __atomic_fetch_or(&s->state, 2, __ATOMIC_RELEASE);
    return true;
}

/* Bits 0 and 1 mark a bound surface, bit 2 guards one access, bit 3
 * closes the console. The display retries if a row is in flight. */
static inline bool
opd_screen_finish(struct opd_screen *s)
{
    return !(__atomic_fetch_or(&s->state, 8, __ATOMIC_ACQ_REL) & 4);
}

/* On an explicitly requested diagnostic run only, allow a status update
 * after an idle interval on the retained, still-current GOP mapping. Never
 * read beyond the visible scanout or export pixels. Skip the label area. */
static inline bool
opd_screen_idle(struct opd_screen *s, bool quiet, bool enabled)
{
    unsigned expected = 11;
    if (!quiet || !enabled ||
        !__atomic_compare_exchange_n(&s->state, &expected, 15, false,
                                     __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) return false;
    for (unsigned y=16; y<2400; y+=32) {
        const volatile uint32_t *p = (const volatile uint32_t *)(s->va + y*s->stride);
        for (unsigned x=16; x<3392; x+=32) {
            if (x>=1408 && x<3328 && y>=144 && y<624) continue;
            if (p[x] & 0x00e0e0e0) {
                __atomic_store_n(&s->state, 11, __ATOMIC_RELEASE);
                return false;
            }
        }
    }
    __atomic_store_n(&s->state, 3, __ATOMIC_RELEASE);
    return true;
}

static inline bool
opd_screen_line(struct opd_screen *s, unsigned line, const char *text,
                const unsigned char *font)
{
    unsigned expected = 3;
    if (line >= 5 || !text || !font ||
        !__atomic_compare_exchange_n(&s->state, &expected, 7, false,
                                     __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) return false;
    /* 48 characters, 40 x 80 pixels each. Stop reading text at the first NUL. */
    for (unsigned y=0; y<96; ++y) {
        volatile uint32_t *p = (volatile uint32_t *)(s->va + (144+96*line+y)*s->stride);
        const unsigned char *q = (const unsigned char *)text;
        for (unsigned i=0; i<48; ++i) {
            unsigned c = *q;
            if (c) ++q;
            unsigned bits = (c >= 32 && c <= 126 && y>=8 && y<88)
                          ? font[c*16 + (y-8)/5] : 0;
            for (unsigned x=0; x<40; ++x)
                p[1408+i*40+x] = (bits & (1u << (x/5)))
                    ? (line ? 0x00f0f4fd : 0x0082ddda) : 0x00101d2d;
        }
    }
    __atomic_fetch_and(&s->state, ~4u, __ATOMIC_RELEASE);
    return true;
}

/* Only from the synchronous CPU copy completion, while it owns the surface.
 * Keep the text console closed. A private view reuses the bounded row writer. */
static inline bool
opd_screen_input(struct opd_screen *s, bool enabled, const char *input, const char *gui,
                 const unsigned char *font)
{
    unsigned expected = 11;
    if (!enabled || !input || !gui || !font ||
        !__atomic_compare_exchange_n(&s->state, &expected, 15, false,
                                     __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) return false;
    struct opd_screen view = {s->va, s->stride, 3};
    bool ok = opd_screen_line(&view, 0, input, font) && opd_screen_line(&view, 1, gui, font);
    __atomic_store_n(&s->state, 11, __ATOMIC_RELEASE);
    return ok;
}
#endif
