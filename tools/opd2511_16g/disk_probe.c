// Read both original LUN 0 GPT copies. No write/reset/flush, variables, or exit from Boot Services.
#include <Uefi.h>
#include <Protocol/BlockIo.h>
#include <Protocol/GraphicsOutput.h>
#include "reference.h"

static EFI_GUID block_guid = EFI_BLOCK_IO_PROTOCOL_GUID;
static EFI_GUID graphics_guid = EFI_GRAPHICS_OUTPUT_PROTOCOL_GUID;
static EFI_HANDLE devices[1024];
static UINT64 memory[32768];
static UINT8 scratch[8192];
enum { ABSENT, IO_FAILED, MISMATCH, READ_ONLY, MATCH };

static UINTN inspect(EFI_BOOT_SERVICES *bs) {
    UINTN size = sizeof(devices);
    if (!bs->LocateHandle || !bs->HandleProtocol ||
        bs->LocateHandle(ByProtocol, &block_guid, NULL, &size, devices) != EFI_SUCCESS ||
        size > sizeof(devices) || size % sizeof(EFI_HANDLE)) return ABSENT;
    EFI_BLOCK_IO_PROTOCOL *disk = NULL;
    for (UINTN i = 0; i < size / sizeof(EFI_HANDLE); ++i) {
        EFI_BLOCK_IO_PROTOCOL *candidate = NULL;
        if (bs->HandleProtocol(devices[i], &block_guid, (VOID **)&candidate) != EFI_SUCCESS ||
            !candidate || !candidate->Media) continue;
        EFI_BLOCK_IO_MEDIA *media = candidate->Media;
        if (!media->MediaPresent || media->LogicalPartition || media->RemovableMedia ||
            media->BlockSize != 4096 || media->LastBlock != 124444671) continue;
        if (disk) return MISMATCH;
        disk = candidate;
    }
    if (!disk) return ABSENT;
    UINT32 id = disk->Media->MediaId, align = disk->Media->IoAlign;
    if (!disk->ReadBlocks || align > 4096 || (align && (align & (align - 1)))) return IO_FAILED;
    UINT8 *buf = (UINT8 *)(((UINTN)scratch + 4095) & ~(UINTN)4095);
    STATIC_ASSERT(sizeof(reference) == 11*4096, "stock GPT length");
    for (UINTN i = 0; i < 11; ++i) {
        EFI_LBA at = i < 6 ? i : 124444667 + (i-6);
        if (disk->ReadBlocks(disk, id, at, 4096, buf) != EFI_SUCCESS) return IO_FAILED;
        for (UINTN k = 0; k < 4096; ++k)
            if (buf[k] != reference[i*4096+k]) return MISMATCH;
    }
    return disk->Media->ReadOnly ? READ_ONLY : MATCH;
}

// Look at descriptors only. The low scratch region must be reserved afresh by a future loader.
static BOOLEAN dma_available(EFI_BOOT_SERVICES *bs) {
    UINTN size = sizeof(memory), key = 0, stride = 0;
    UINT32 version = 0;
    if (!bs->GetMemoryMap ||
        bs->GetMemoryMap(&size, (EFI_MEMORY_DESCRIPTOR *)memory, &key, &stride, &version) != EFI_SUCCESS ||
        version != EFI_MEMORY_DESCRIPTOR_VERSION || !size || size > sizeof(memory) ||
        stride < sizeof(EFI_MEMORY_DESCRIPTOR) || stride % 8 || size % stride) return FALSE;
    for (UINTN page = 0x82900000; page < 0x82922000; page += EFI_PAGE_SIZE) {
        BOOLEAN ok = FALSE;
        for (UINTN i = 0; i < size; i += stride) {
            EFI_MEMORY_DESCRIPTOR *d = (VOID *)((UINT8 *)memory + i);
            if (d->PhysicalStart > page || (page-d->PhysicalStart)/EFI_PAGE_SIZE >= d->NumberOfPages)
                continue;
            if (ok || d->PhysicalStart % EFI_PAGE_SIZE || d->Type != EfiConventionalMemory ||
                d->NumberOfPages > (MAX_UINT64-d->PhysicalStart)/EFI_PAGE_SIZE ||
                (d->Attribute & (EFI_MEMORY_RUNTIME | EFI_MEMORY_RP | EFI_MEMORY_RO | EFI_MEMORY_NV |
                                 EFI_MEMORY_SP | EFI_MEMORY_HOT_PLUGGABLE))) return FALSE;
            ok = TRUE;
        }
        if (!ok) return FALSE;
    }
    return TRUE;
}

EFI_STATUS EFIAPI ProbeMain(EFI_HANDLE image, EFI_SYSTEM_TABLE *st) {
    (void)image;
    if (!st || !st->BootServices) return EFI_UNSUPPORTED;
    EFI_BOOT_SERVICES *bs = st->BootServices;
    EFI_GRAPHICS_OUTPUT_PROTOCOL *gop = NULL;
    BOOLEAN panel = FALSE;
    EFI_GRAPHICS_OUTPUT_BLT_PIXEL blue = {255,110,20,0};
    EFI_GRAPHICS_OUTPUT_BLT_PIXEL colors[] = {
        {250,250,250,0}, {210,20,230,0}, {30,40,245,0}, {15,185,255,0}, {75,215,30,0}
    };
    if (bs->LocateProtocol && bs->Stall &&
        bs->LocateProtocol(&graphics_guid, NULL, (VOID **)&gop) == EFI_SUCCESS &&
        gop && gop->Blt && gop->Mode && gop->Mode->Info) {
        UINT32 w = gop->Mode->Info->HorizontalResolution, h = gop->Mode->Info->VerticalResolution;
        panel = (w == 3392 && h == 2400) || (w == 2400 && h == 3392);
    }
    if (panel) gop->Blt(gop, &blue, EfiBltVideoFill, 0,0,120,940,2100,96,0);
    UINTN result = inspect(bs);
    BOOLEAN low = dma_available(bs);
    if (panel) {
        gop->Blt(gop, &colors[result], EfiBltVideoFill, 0,0,120,1080,1000,190,0);
        gop->Blt(gop, &colors[low ? MATCH : MISMATCH], EfiBltVideoFill, 0,0,1220,1080,1000,190,0);
        bs->Stall(12000000);
    } else if (st->ConOut && st->ConOut->OutputString) {
        CHAR16 *results[] = {L"No LUN", L"Read failed", L"GPT mismatch",
                             L"GPT match (read-only media)", L"GPT match"};
        st->ConOut->OutputString(st->ConOut, results[result]);
        st->ConOut->OutputString(st->ConOut, L"\r\nReturning to firmware\r\n");
    }
    return EFI_SUCCESS;
}
