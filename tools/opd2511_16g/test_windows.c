// Exercise the EFI entry point with stub memory and graphics protocols.
// Deliberately provide no disk, variable, reboot, allocation or exit services.
#define OPD_WINDOW_BARS 1
#include "ram_probe.c"

static UINTN seen, failed, scenario;
static EFI_GRAPHICS_OUTPUT_MODE_INFORMATION info;
static EFI_GRAPHICS_OUTPUT_PROTOCOL_MODE mode;
static EFI_GRAPHICS_OUTPUT_PROTOCOL output;
static EFI_SYSTEM_TABLE st;
static EFI_BOOT_SERVICES bs;
static EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL text;

static EFI_STATUS EFIAPI do_map(UINTN *size, EFI_MEMORY_DESCRIPTOR *p, UINTN *key, UINTN *step, UINT32 *v) {
    (void)key; (void)v;
    if (scenario == 1) return EFI_BUFFER_TOO_SMALL;
    *step = sizeof(*p);
    if (*size < 8 * *step) return EFI_BUFFER_TOO_SMALL;
    *size = 8 * *step;
    if (scenario == 2) *step = 0;
    const UINT64 starts[] = {0x920000000ULL,0x8c0000000ULL,0x980000000ULL,0xa40000000ULL,
                             0xc6900000ULL,0xc7800000ULL,0xb00000000ULL,0x80000000ULL};
    const UINT64 lengths[] = {0x60000000,0x60000000,0xc0000000,0xc0000000,
                              0x300000,0x10000000,0x10000000,0x1000};
    const UINT32 types[] = {7,7,4,0,6,1,7,7};
    for (UINTN i=0; i<8; i++) {
        p[i].Type=types[i]; p[i].PhysicalStart=starts[i]; p[i].NumberOfPages=lengths[i]>>12;
    }
    return EFI_SUCCESS;
}
static EFI_STATUS EFIAPI locate(EFI_GUID *g, VOID *r, VOID **result) {
    (void)g; (void)r; *result=&output; return EFI_SUCCESS;
}
static EFI_STATUS EFIAPI fill(EFI_GRAPHICS_OUTPUT_PROTOCOL *g, EFI_GRAPHICS_OUTPUT_BLT_PIXEL *p,
                              EFI_GRAPHICS_OUTPUT_BLT_OPERATION op, UINTN x, UINTN y, UINTN left,
                              UINTN top, UINTN w, UINTN h, UINTN delta) {
    (void)g;
    if (op!=EfiBltVideoFill || x || y || delta || !w || !h || left+w>2400 || top+h>2400) failed++;
    const char expected[] = "BGYRWGRYR";
    char got = p->Green>240 && p->Blue>240 ? 'W' : p->Blue>200 ? 'B' :
               p->Green>p->Red ? 'G' : p->Green>120 ? 'Y' : 'R';
    if (scenario ? (seen || got!='R') : (seen >= 9 || got!=expected[seen])) failed++;
    seen++;
    return EFI_SUCCESS;
}
static EFI_STATUS EFIAPI pause_test(UINTN delay) {
    if (delay > 30000000) failed++;
    return EFI_SUCCESS;
}
static EFI_STATUS EFIAPI show_text(EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL *self, CHAR16 *line) {
    (void)self; (void)line; return EFI_SUCCESS;
}
int main(void) {
    st.ConOut=&text; text.OutputString=show_text;
    st.BootServices=&bs; bs.GetMemoryMap=do_map; bs.LocateProtocol=locate; bs.Stall=pause_test;
    output.Mode=&mode; output.Blt=fill; mode.Info=&info;
    info.HorizontalResolution=3392; info.VerticalResolution=2400;
    for (scenario=0; scenario<3; scenario++) {
        seen=0;
        if (ProbeMain(NULL,&st)!=EFI_SUCCESS || seen!=(scenario ? 1 : 9) || failed) return 1;
    }
    return 0;
}
