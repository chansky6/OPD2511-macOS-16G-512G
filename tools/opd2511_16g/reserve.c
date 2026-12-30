// Returnable UEFI check. Never dereference a reserved page or leave Boot Services.
#include <Uefi.h>
#include <Protocol/GraphicsOutput.h>

typedef struct { UINT64 base, size; } RANGE;
static const RANGE targets[] = {
    {WORK_BASE, WORK_SIZE}, {LOAD_BASE, 0x10000}, {DISK_BASE, DISK_SIZE}
};
static UINT64 buffer[32768];
static EFI_GUID graphics = EFI_GRAPHICS_OUTPUT_PROTOCOL_GUID;
enum { REFUSED, ALLOC_FAILED, RESTORE_FAILED, RESTORED };

// Accept adjacent descriptors in any order. A hole, overlap or protected page
// invalidates the whole interval, including when only its last page is affected.
static BOOLEAN covers(UINTN length, UINTN stride, RANGE span, UINT32 type) {
    UINT64 at = span.base, end = at + span.size;
    while (at < end) {
        UINT64 next = at;
        for (UINTN i = 0; i < length; i += stride) {
            EFI_MEMORY_DESCRIPTOR *d = (EFI_MEMORY_DESCRIPTOR *)((UINT8 *)buffer + i);
            UINT64 base = d->PhysicalStart;
            if (base >= end || !d->NumberOfPages) continue;
            if (d->NumberOfPages > (MAX_UINT64 - base) / EFI_PAGE_SIZE) return FALSE;
            UINT64 top = base + d->NumberOfPages * EFI_PAGE_SIZE;
            if (top <= at || base > at) continue;
            if (next != at || (base < at && at != span.base) || base % EFI_PAGE_SIZE ||
                d->Type != type || (d->Attribute & (EFI_MEMORY_RUNTIME | EFI_MEMORY_RP | EFI_MEMORY_RO |
                                                    EFI_MEMORY_NV | EFI_MEMORY_SP | EFI_MEMORY_HOT_PLUGGABLE)))
                return FALSE;
            next = top;
        }
        if (next == at) return FALSE;
        for (UINTN i = 0; i < length; i += stride) {
            EFI_MEMORY_DESCRIPTOR *d = (EFI_MEMORY_DESCRIPTOR *)((UINT8 *)buffer + i);
            if (d->NumberOfPages && at < d->PhysicalStart && d->PhysicalStart < next &&
                d->PhysicalStart < end) return FALSE;
        }
        at = next;
    }
    return TRUE;
}

static BOOLEAN check_map(EFI_BOOT_SERVICES *bs, UINT32 type) {
    UINTN length = sizeof(buffer), stride = 0, key = 0;
    UINT32 version = 0;
    if (bs->GetMemoryMap(&length, (EFI_MEMORY_DESCRIPTOR *)buffer, &key, &stride, &version) != EFI_SUCCESS ||
        version != EFI_MEMORY_DESCRIPTOR_VERSION || !length || length > sizeof(buffer) ||
        stride < sizeof(EFI_MEMORY_DESCRIPTOR) || stride % 8 || length % stride) return FALSE;
    for (UINTN i = 0; i < ARRAY_SIZE(targets); ++i)
        if (!covers(length, stride, targets[i], type)) return FALSE;
    // Do not allocate the multi-GiB kernel range. It must stay conventional.
    return covers(length, stride, (RANGE){HEAP_BASE, HEAP_SIZE}, EfiConventionalMemory) &&
           covers(length, stride, (RANGE){XNU_BASE, XNU_SIZE}, EfiConventionalMemory) &&
           covers(length, stride, (RANGE){LOAD_BASE+0x10000, LOAD_SIZE-0x10000}, EfiConventionalMemory);
}

static UINTN reserve(EFI_BOOT_SERVICES *bs) {
    EFI_PHYSICAL_ADDRESS held[ARRAY_SIZE(targets)];
    UINTN count = 0;
    if (!bs->GetMemoryMap || !bs->AllocatePages || !bs->FreePages ||
        !check_map(bs, EfiConventionalMemory)) return REFUSED;
    BOOLEAN ok = TRUE, released = TRUE;
    for (UINTN i = 0; i < ARRAY_SIZE(targets); ++i) {
        EFI_PHYSICAL_ADDRESS ptr = targets[i].base;
        EFI_STATUS status = bs->AllocatePages(AllocateAddress, EfiLoaderData,
                                               targets[i].size / EFI_PAGE_SIZE, &ptr);
        if (!EFI_ERROR(status)) held[count++] = ptr;
        if (status != EFI_SUCCESS || ptr != targets[i].base) {
            ok = FALSE;
            break;
        }
    }
    if (ok) ok = check_map(bs, EfiLoaderData);
    while (count) {
        --count;
        if (bs->FreePages(held[count], targets[count].size / EFI_PAGE_SIZE) != EFI_SUCCESS)
            released = FALSE;
    }
    if (!released || !check_map(bs, EfiConventionalMemory)) return RESTORE_FAILED;
    return ok ? RESTORED : ALLOC_FAILED;
}

EFI_STATUS EFIAPI ProbeMain(EFI_HANDLE image, EFI_SYSTEM_TABLE *st) {
    (void)image;
    if (!st || !st->BootServices || !st->ConOut || !st->ConOut->OutputString) return EFI_UNSUPPORTED;
    EFI_BOOT_SERVICES *bs = st->BootServices;
    EFI_GRAPHICS_OUTPUT_PROTOCOL *gop = NULL;
    BOOLEAN panel = FALSE;
    if (bs->LocateProtocol && bs->Stall && !EFI_ERROR(bs->LocateProtocol(&graphics, NULL, (VOID **)&gop))
        && gop && gop->Blt && gop->Mode && gop->Mode->Info) {
        UINT32 w = gop->Mode->Info->HorizontalResolution, h = gop->Mode->Info->VerticalResolution;
        panel = (w == 3392 && h == 2400) || (w == 2400 && h == 3392);
    }
    UINTN result = reserve(bs);
    if (panel) {
        EFI_GRAPHICS_OUTPUT_BLT_PIXEL blue = {255, 110, 20, 0};
        EFI_GRAPHICS_OUTPUT_BLT_PIXEL colors[] = {
            {35, 40, 245, 0}, {15, 170, 255, 0}, {255, 255, 255, 0}, {90, 210, 30, 0}
        };
        gop->Blt(gop, &blue, EfiBltVideoFill, 0, 0, 120, 940, 2100, 96, 0);
        gop->Blt(gop, &colors[result], EfiBltVideoFill, 0, 0, 120, 1080, 2100, 160, 0);
        bs->Stall(12000000);
    } else {
        CHAR16 *lines[] = {L"Map refused", L"Reservation refused", L"Restore failed",
                           L"Reservation restored"};
        st->ConOut->OutputString(st->ConOut, L"OPD2511 RAM check\r\n");
        st->ConOut->OutputString(st->ConOut, lines[result]);
        st->ConOut->OutputString(st->ConOut, L"\r\nReturning to firmware\r\n");
    }
    return EFI_SUCCESS;
}
