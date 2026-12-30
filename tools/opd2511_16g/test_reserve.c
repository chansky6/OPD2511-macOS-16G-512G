// Drive the EFI application's public entry point with in-memory protocols.
#include <Uefi.h>
#include <Protocol/GraphicsOutput.h>
#include <stdio.h>
#include <string.h>

EFI_STATUS EFIAPI ProbeMain(EFI_HANDLE image, EFI_SYSTEM_TABLE *st);
enum { NORMAL, FIRST, SECOND, THIRD, LOST_MAP, WRONG_TYPE, FREE_FAILED,
       HOLE, OVERLAP, RUNTIME, PERSISTENT, SPECIAL, INVALID_STRIDE, END };
static UINTN scenario, calls, maps, active, drawn;
static char outcome;
static EFI_GRAPHICS_OUTPUT_PROTOCOL gop;
static EFI_MEMORY_DESCRIPTOR rows[7];
static const UINT64 starts[] = {
    0xad0000000, 0xae0000000, 0xaf0000000, 0xae0010000, 0xa00000000, 0x8c0000000
};
static const UINT64 bytes[] = {
    0x1000000, 0x10000, 0x4000000, 0xfff0000, 0xd0000000, 0x140000000
};

static EFI_STATUS EFIAPI get_map(UINTN *size, EFI_MEMORY_DESCRIPTOR *dest, UINTN *key,
                                UINTN *stride, UINT32 *version) {
    ++maps;
    if (*size < sizeof(rows) || (maps == 2 && scenario == LOST_MAP)) return EFI_BUFFER_TOO_SMALL;
    *key = maps;
    *stride = scenario == INVALID_STRIDE ? 0 : sizeof(*dest);
    *version = EFI_MEMORY_DESCRIPTOR_VERSION;
    *size = sizeof(rows);
    memcpy(dest, rows, sizeof(rows));
    if (scenario == WRONG_TYPE && maps == 2) dest[0].Type = EfiReservedMemoryType;
    return EFI_SUCCESS;
}

static EFI_STATUS EFIAPI allocate(EFI_ALLOCATE_TYPE mode, EFI_MEMORY_TYPE type, UINTN pages,
                                  EFI_PHYSICAL_ADDRESS *base) {
    if (mode != AllocateAddress || type != EfiLoaderData) return EFI_UNSUPPORTED;
    ++calls;
    if (calls == scenario) return EFI_OUT_OF_RESOURCES;
    for (int i = 0; i < 3; ++i) {
        if (*base == starts[i] && pages == bytes[i]/4096 && rows[i].Type == EfiConventionalMemory) {
            rows[i].Type = type;
            ++active;
            return EFI_SUCCESS;
        }
    }
    return EFI_NOT_FOUND;
}

static EFI_STATUS EFIAPI release(EFI_PHYSICAL_ADDRESS base, UINTN pages) {
    for (int i = 0; i < 3; ++i) {
        if (base == starts[i] && pages == bytes[i]/4096 && rows[i].Type == EfiLoaderData) {
            if (scenario == FREE_FAILED && i == 1) return EFI_DEVICE_ERROR;
            rows[i].Type = EfiConventionalMemory;
            --active;
            return EFI_SUCCESS;
        }
    }
    return EFI_NOT_FOUND;
}

static EFI_STATUS EFIAPI locate(EFI_GUID *guid, VOID *r, VOID **out) { *out = &gop; return EFI_SUCCESS; }
static EFI_STATUS EFIAPI stall(UINTN delay) { return EFI_SUCCESS; }
static EFI_STATUS EFIAPI text(EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL *con, CHAR16 *line) { return EFI_SUCCESS; }
static EFI_STATUS EFIAPI draw(EFI_GRAPHICS_OUTPUT_PROTOCOL *g, EFI_GRAPHICS_OUTPUT_BLT_PIXEL *p,
                              EFI_GRAPHICS_OUTPUT_BLT_OPERATION op, UINTN x, UINTN y, UINTN left,
                              UINTN top, UINTN w, UINTN h, UINTN delta) {
    if (op != EfiBltVideoFill || left + w > 2400 || top + h > 2400) return EFI_INVALID_PARAMETER;
    char color = p->Blue > 200 ? (p->Red > 200 ? 'W' : 'B') :
                 p->Green > p->Red ? 'G' : p->Green > 120 ? 'Y' : 'R';
    if (!drawn && color != 'B') return EFI_INVALID_PARAMETER;
    outcome = color;
    ++drawn;
    return EFI_SUCCESS;
}

int main(void) {
    EFI_GRAPHICS_OUTPUT_MODE_INFORMATION info = {.HorizontalResolution=2400, .VerticalResolution=3392};
    EFI_GRAPHICS_OUTPUT_PROTOCOL_MODE mode = {.Info=&info};
    gop.Mode = &mode;
    gop.Blt = draw;
    EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL console = {.OutputString=text};
    EFI_BOOT_SERVICES bs = {.AllocatePages=allocate, .FreePages=release, .GetMemoryMap=get_map,
                            .LocateProtocol=locate, .Stall=stall};
    EFI_SYSTEM_TABLE st = {.ConOut=&console, .BootServices=&bs};
    for (scenario=0; scenario<END; ++scenario) {
        calls = maps = active = drawn = 0;
        memset(rows, 0, sizeof(rows));
        for (int i=0; i<6; ++i) {
            rows[i].PhysicalStart = starts[i];
            rows[i].NumberOfPages = bytes[i]/4096;
            rows[i].Type = EfiConventionalMemory;
        }
        if (scenario == HOLE) --rows[4].NumberOfPages;
        if (scenario == OVERLAP) { rows[6].PhysicalStart=0xaf3fff000; rows[6].NumberOfPages=1; }
        if (scenario == RUNTIME) rows[5].Attribute = EFI_MEMORY_RUNTIME;
        if (scenario == PERSISTENT) rows[2].Attribute = EFI_MEMORY_NV;
        if (scenario == SPECIAL) rows[3].Attribute = EFI_MEMORY_SP;
        char want = scenario == NORMAL ? 'G' : scenario == FREE_FAILED ? 'W' : scenario >= HOLE ? 'R' : 'Y';
        if (ProbeMain(NULL, &st) != EFI_SUCCESS || drawn != 2 || outcome != want ||
            active != (scenario == FREE_FAILED) || (scenario >= HOLE && calls != 0)) {
            fprintf(stderr, "scenario %lu: got %c, expected %c, still allocated %lu\n",
                    (unsigned long)scenario, outcome, want, (unsigned long)active);
            return 1;
        }
    }
    return 0;
}
