/* Exercise the same checked framebuffer output used by the target XNU build. */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "opd_display.h"

int main(void) {
    const uint64_t pa = 0xfc800000, stride = 3648*4, len = stride*2400;
    uint8_t *bytes = malloc(len + 32);
    assert(bytes);
    memset(bytes, 0x55, len + 32);
    uintptr_t va = (uintptr_t)(bytes + 16);
    struct opd_screen s = {0};
    unsigned char font[256*16];
    memset(font, 0xff, sizeof(font));
    assert(!opd_screen_line(&s, 0, "START", font));
    assert(!opd_screen_bind(&s, va, pa, len-4, 3392, 2400, stride));
    assert(!opd_screen_bind(&s, va, pa-4, len, 3392, 2400, stride));
    assert(!opd_screen_bind(&s, va, 0xff200000, len, 3392, 2400, stride));
    assert(!opd_screen_bind(&s, va, pa, len, 800, 600, stride));
    assert(!opd_screen_bind(&s, va, pa, len, 3392, 2400, stride-1));
    assert(!opd_screen_bind(&s, UINTPTR_MAX-15, pa, len, 3392, 2400, stride));
    assert(!opd_screen_bind(&s, va+1, pa, len, 3392, 2400, stride));
    assert(opd_screen_bind(&s, va, pa, len, 3392, 2400, stride));
    assert(!opd_screen_bind(&s, va+4, pa, len, 3392, 2400, stride));
    assert(!opd_screen_line(&s, UINT32_MAX, "BAD", font));
    for (unsigned n=0; n<5; ++n)
        assert(opd_screen_line(&s, n, "WINDOWSERVER 1 EXIT 0 / 0 GPU READY 0123456789 abcdefghijklmnopqrstuvwxyz", font));
    assert(!opd_screen_line(&s, 5, "BAD", font));
    unsigned changed = 0;
    for (unsigned i=0; i<len+32; ++i) {
        if (bytes[i] == 0x55) continue;
        assert(i>=16 && i<16+len);
        unsigned x = (i-16)%stride/4, y = (i-16)/stride;
        assert(x>=1400 && x<3392 && y>=128 && y<700);
        ++changed;
    }
    assert(changed>10000);
    opd_screen_finish(&s);
    memset(bytes, 0x55, len+32);
    assert(!opd_screen_line(&s, 0, "AFTER HANDOFF", font));
    for (unsigned i=0; i<len+32; ++i) assert(bytes[i]==0x55);
    struct opd_screen unbound = {0};
    assert(!opd_screen_idle(&unbound, true, true));
    assert(!opd_screen_idle(&s, true, true)); /* non-black scanout */
    memset(bytes+16, 0, len);
    assert(!opd_screen_idle(&s, false, true)); /* an active compositor */
    assert(!opd_screen_idle(&s, true, false)); /* monitoring not requested */
    assert(opd_screen_idle(&s, true, true));
    assert(opd_screen_line(&s, 0, "IDLE", font));
    assert(opd_screen_finish(&s));
    assert(!opd_screen_line(&s, 1, "ACTIVE", font));
    assert(opd_screen_idle(&s, true, true)); /* ignore the status box itself */
    assert(opd_screen_finish(&s));
    assert(!opd_screen_line(&s, 0, "CLOSED", font));
    assert(!opd_screen_input(&s, false, "TOUCH", "WIN", font));
    assert(!opd_screen_input(&unbound, true, "TOUCH", "WIN", font));
    memset(bytes + 16, 0, len);
    assert(opd_screen_input(&s, true, "TOUCH", "WIN", font));
    assert(s.state == 11 && !opd_screen_line(&s, 0, "CLOSED", font));
    assert(bytes[16+144*stride+1408*4] && bytes[16+240*stride+1408*4]);
    assert(!bytes[16+336*stride+1408*4] && !bytes[16+144*stride+3328*4]);
    s.state = 15;
    assert(!opd_screen_input(&s, true, "BUSY", "WIN", font) && s.state == 15);
    for (unsigned i=0; i<16; ++i) assert(bytes[i]==0x55 && bytes[len+16+i]==0x55);
    free(bytes);
}
