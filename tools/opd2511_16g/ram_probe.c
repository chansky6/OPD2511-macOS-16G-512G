// A returnable ARM64 UEFI application. Only query the memory map and the console.
// No block I/O, variable services, memory reservations or ExitBootServices.
#include <Uefi.h>
#include <Protocol/GraphicsOutput.h>

static UINT64 map_buffer[32768];
static EFI_GUID graphics_guid = EFI_GRAPHICS_OUTPUT_PROTOCOL_GUID;

static BOOLEAN free_window(UINTN length, UINTN stride, UINT64 first, UINT64 end) {
    if (length > sizeof(map_buffer) || stride < sizeof(EFI_MEMORY_DESCRIPTOR) ||
        stride % 8 != 0 || length % stride != 0) return FALSE;
    UINT64 cursor = first;
    while (cursor < end) {
        UINT64 before = cursor;
        for (UINTN i = 0; i < length; i += stride) {
            EFI_MEMORY_DESCRIPTOR *d = (EFI_MEMORY_DESCRIPTOR *)((UINT8 *)map_buffer + i);
            if (d->Type != EfiConventionalMemory || d->PhysicalStart > cursor ||
                d->NumberOfPages > (MAX_UINT64 - d->PhysicalStart) / EFI_PAGE_SIZE) continue;
            UINT64 top = d->PhysicalStart + d->NumberOfPages * EFI_PAGE_SIZE;
            if (top > cursor) cursor = top;
        }
        if (cursor == before) return FALSE;
    }
    return TRUE;
}

#ifdef OPD_WINDOW_BARS
// Green: all conventional. Yellow: loader/boot services. Red: reserved or runtime.
// White: no descriptor. Stop at the first obstacle. Never use these results to allocate.
static UINTN classify(UINTN length, UINTN stride, UINT64 at, UINT64 end) {
    while (at < end) {
        UINT64 next = at;
        for (UINTN i = 0; i < length; i += stride) {
            EFI_MEMORY_DESCRIPTOR *d = (EFI_MEMORY_DESCRIPTOR *)((UINT8 *)map_buffer + i);
            if (d->PhysicalStart > at || d->NumberOfPages == 0) continue;
            if (d->NumberOfPages > (MAX_UINT64 - d->PhysicalStart) / EFI_PAGE_SIZE) return 2;
            UINT64 stop = d->PhysicalStart + d->NumberOfPages * EFI_PAGE_SIZE;
            if (stop <= at) continue;
            if (d->Type != EfiConventionalMemory)
                return d->Type >= EfiLoaderCode && d->Type <= EfiBootServicesData ? 1 : 2;
            if (stop > next) next = stop;
        }
        if (next == at) return 3;
        at = next;
    }
    return 0;
}
#endif

EFI_STATUS EFIAPI ProbeMain(EFI_HANDLE image, EFI_SYSTEM_TABLE *st) {
    (void)image;
    if (!st || !st->BootServices || !st->ConOut) return EFI_UNSUPPORTED;
    EFI_BOOT_SERVICES *bs = st->BootServices;
    EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL *console = st->ConOut;
    EFI_GRAPHICS_OUTPUT_PROTOCOL *gop = NULL;
    BOOLEAN panel = FALSE;
    if (!EFI_ERROR(bs->LocateProtocol(&graphics_guid, NULL, (VOID **)&gop)) &&
        gop && gop->Mode && gop->Mode->Info) {
        UINT32 w = gop->Mode->Info->HorizontalResolution;
        UINT32 h = gop->Mode->Info->VerticalResolution;
        panel = (w == 3392 && h == 2400) || (w == 2400 && h == 3392);
    }
    UINTN length = sizeof(map_buffer), key = 0, stride = 0;
    UINT32 version = 0;
    EFI_STATUS status = bs->GetMemoryMap(&length, (EFI_MEMORY_DESCRIPTOR *)map_buffer,
                                         &key, &stride, &version);
    BOOLEAN high = !EFI_ERROR(status) && free_window(length, stride, 0x8c0000000ULL, 0xbc0000000ULL);
    BOOLEAN fd = !EFI_ERROR(status) && free_window(length, stride, 0xc6900000ULL, 0xc6c00000ULL);
    console->OutputString(console, L"\r\nOPD2511 RAM check\r\n");
    console->OutputString(console, panel ? L"Panel: 3392 x 2400\r\n" : L"Panel: CHECK\r\n");
    console->OutputString(console, high ? L"High RAM: FREE\r\n" : L"High RAM: CHECK\r\n");
    console->OutputString(console, fd ? L"FD: FREE\r\n" : L"FD: CHECK\r\n");
    console->OutputString(console, L"No disk access by this test.\r\n");
    // Also show a blue strip and two result strips on firmware with a serial-only console.
    if (panel && gop->Blt) {
        EFI_GRAPHICS_OUTPUT_BLT_PIXEL blue = {255, 110, 20, 0};
#ifdef OPD_WINDOW_BARS
        EFI_GRAPHICS_OUTPUT_BLT_PIXEL colors[] = {
            {90, 210, 30, 0}, {15, 170, 255, 0}, {35, 40, 245, 0}, {255, 255, 255, 0}
        };
        BOOLEAN ok = !EFI_ERROR(status) && length && length <= sizeof(map_buffer) &&
                     stride >= sizeof(EFI_MEMORY_DESCRIPTOR) && stride % 8 == 0 && length % stride == 0;
        gop->Blt(gop, ok ? &blue : &colors[2], EfiBltVideoFill, 0, 0, 120, 940, 2100, 96, 0);
        if (ok) {
            static const UINT64 zones[4][2] = {
#ifdef OPD_SITES
                OPD_SITES
#else
                {0x8c0000000ULL, 0x8d0000000ULL}, {0xc6900000ULL, 0xc6c00000ULL},
                {0xc7800000ULL, 0xd7800000ULL}, {0xaf0000000ULL, 0xaf4000000ULL}
#endif
            };
            for (UINTN i=0; i<8; i++) {
                UINT64 lo = i<4 ? 0x8c0000000ULL + i*0xc0000000ULL : zones[i-4][0];
                UINT64 hi = i<4 ? lo+0xc0000000ULL : zones[i-4][1];
                UINTN index = classify(length, stride, lo, hi);
                gop->Blt(gop, &colors[index], EfiBltVideoFill, 0, 0, 120+535*(i%4),
                         i<4 ? 1080 : 1220, 495, 96, 0);
            }
        }
#else
        EFI_GRAPHICS_OUTPUT_BLT_PIXEL green = {90, 210, 30, 0};
        EFI_GRAPHICS_OUTPUT_BLT_PIXEL amber = {15, 170, 255, 0};
        gop->Blt(gop, &blue, EfiBltVideoFill, 0, 0, 120, 940, 2100, 96, 0);
        gop->Blt(gop, high ? &green : &amber, EfiBltVideoFill, 0, 0, 120, 1080, 2100, 96, 0);
        gop->Blt(gop, fd ? &green : &amber, EfiBltVideoFill, 0, 0, 120, 1220, 2100, 96, 0);
#endif
    }
    bs->Stall(panel ? 18000000 : 4000000);
    console->OutputString(console, L"Returning to firmware\r\n");
    return EFI_SUCCESS;
}
