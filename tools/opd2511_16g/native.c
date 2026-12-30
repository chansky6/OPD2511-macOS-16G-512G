// Standalone EFI application for the exact OPD2511 pre-VFS kernel.
// No file, block, runtime variable, watchdog, or device controller services.
#include "native_guard.h"
_Static_assert(KERNEL_PA == OPD_BUILD_BASE && KERNEL_WINDOW == OPD_BUILD_WINDOW,
               "EFI and packager disagree on XNU physical memory");
#include "BootArgs.h"
#include "payload.h"
#include <Library/BaseLib.h>
#include <Library/BaseMemoryLib.h>
#include <Library/UefiDecompressLib.h>
#ifdef OPD_LZMA
#include "LzmaDecompressLibInternal.h"
#endif
#include <Protocol/GraphicsOutput.h>

extern const UINT8 packed[], adt[];
extern UINT64 EFIAPI DarwinCurrentEl(VOID);
extern VOID EFIAPI DarwinEnter(UINT64, UINT64, UINT64, UINT64, UINT64, UINT64);
static EFI_GUID guid = EFI_GRAPHICS_OUTPUT_PROTOCOL_GUID;
static UINT64 map[MAP_LIMIT / 8], scratch[16384];
static EFI_GRAPHICS_OUTPUT_PROTOCOL *gop;
static const CHAR8 arguments[] = XNU_ARGS;
#ifdef OPD_WIFI_REPORT
#if !defined(OPD_SPLIT_WIFI) || !defined(OPD_LZMA)
#error Radio report requires the compact three-pool image
#endif
#include "radio_status.h"
static UINTN failed_phase, range_mask;
#endif
#ifdef OPD_RADIO_SURVEY
#if defined(IO_DMA_PA) || defined(OPD_SPLIT_WIFI)
#error Survey is passive and must not reserve a radio or audio window
#endif
#include "radio_survey.h"
static CHAR8 runs[28];
#endif

// Freestanding dependencies of the unmodified EDK II UEFI decompressor.
UINT64 EFIAPI LShiftU64(UINT64 value, UINTN shift) { return value << shift; }
UINT32 EFIAPI ReadUnaligned32(const VOID *source) {
    const UINT8 *p = source;
    return p[0] | ((UINT32)p[1] << 8) | ((UINT32)p[2] << 16) | ((UINT32)p[3] << 24);
}
VOID *EFIAPI SetMem(VOID *p, UINTN n, UINT8 v) {
    for (UINTN i=0; i<n; ++i) ((UINT8 *)p)[i] = v;
    return p;
}
VOID *EFIAPI SetMem16(VOID *p, UINTN n, UINT16 v) {
    for (UINTN i=0; i<n/2; ++i) ((UINT16 *)p)[i] = v;
    return p;
}

// An accidental-corruption check for the in-memory buffers.
static UINT32 crc(const UINT8 *p, UINTN bytes) {
    UINT32 c = MAX_UINT32;
    while (bytes >= 8) {
        UINT64 value = *(const UINT64 *)p;
        __asm__ volatile("crc32x %w0, %w0, %1" : "+r"(c) : "r"(value));
        bytes -= 8;
        p += 8;
    }
    while (bytes--) {
        UINT32 value = *p++;
        __asm__ volatile("crc32b %w0, %w0, %w1" : "+r"(c) : "r"(value));
    }
    return ~c;
}

#ifdef OPD_LZMA
VOID *EFIAPI CopyMem(VOID *target, CONST VOID *source, UINTN size) {
    UINT8 *to = target;
    CONST UINT8 *from = source;
    if ((UINTN)target > (UINTN)source) {
        while (size) { --size; to[size] = from[size]; }
    } else {
        for (UINTN i = 0; i < size; i++) to[i] = from[i];
    }
    return target;
}
static BOOLEAN unpack(UINT8 *dst) {
    UINT32 size = 0, need = 0;
    if (PACKED_BYTES < 18 || packed[0] != 0x5d ||
        crc(packed, PACKED_BYTES) != PACKED_CRC || crc(adt, ADT_BYTES) != ADT_CRC ||
        LzmaUefiDecompressGetInfo(packed, PACKED_BYTES, &size, &need) != RETURN_SUCCESS ||
        size != IMAGE_BYTES || need > sizeof(scratch)) return FALSE;
    return LzmaUefiDecompress(packed, PACKED_BYTES, dst, scratch) == RETURN_SUCCESS &&
           crc(dst, IMAGE_BYTES) == IMAGE_CRC;
}
#else
static BOOLEAN unpack(UINT8 *dst) {
    if (crc(packed, PACKED_BYTES) != PACKED_CRC || crc(adt, ADT_BYTES) != ADT_CRC ||
        *(const UINT64 *)(packed+8) != IMAGE_BYTES || ReadUnaligned32(packed+16) != SIZE_1MB)
        return FALSE;
    UINTN count = ReadUnaligned32(packed+20);
    if (count != (IMAGE_BYTES + SIZE_1MB - 1)/SIZE_1MB) return FALSE;
    UINTN at = 0, next = 24 + 8*count;
    for (UINTN i=0; i<count; ++i) {
        UINTN off = ReadUnaligned32(packed+24+8*i), len = ReadUnaligned32(packed+28+8*i);
        UINT32 output = 0, workspace = 0;
        if (off != next || len < 8 || off > PACKED_BYTES || len > PACKED_BYTES-off ||
            ReadUnaligned32(packed+off) != len-8 ||
            UefiDecompressGetInfo(packed+off, len, &output, &workspace) != RETURN_SUCCESS ||
            workspace > sizeof(scratch) || output != MIN(SIZE_1MB, IMAGE_BYTES-at) ||
            UefiDecompress(packed+off, dst+at, scratch) != RETURN_SUCCESS) return FALSE;
        at += output;
        next = ALIGN_VALUE(off+len, 8);
    }
    return at == IMAGE_BYTES && next == PACKED_BYTES && crc(dst, at) == IMAGE_CRC;
}
#endif

static BOOLEAN memory(EFI_BOOT_SERVICES *bs, BOOLEAN held, UINTN *key) {
    UINTN size = sizeof(map), stride = 0;
    UINT32 version = 0;
    BOOLEAN have_map = bs->GetMemoryMap(&size, (VOID *)map, key, &stride, &version) == EFI_SUCCESS &&
           version == EFI_MEMORY_DESCRIPTOR_VERSION;
    BOOLEAN valid = have_map &&
#ifdef OPD_GPT_READ
           dma_map_ok(map, size, stride, held) &&
#endif
           usable_map(map, size, stride, held);
#ifdef OPD_WIFI_REPORT
    if (!valid) {
        failed_phase = have_map ? (held ? 3u : 1u) : 4u;
        range_mask = have_map ? radio_status(map, size, stride, held) : 0;
    }
#endif
#ifdef OPD_RADIO_SURVEY
    if (valid && !held) survey_map(map, size, stride, runs);
#endif
    return valid;
}

static BOOLEAN video(void) {
    EFI_GRAPHICS_OUTPUT_PROTOCOL_MODE *m = gop->Mode;
    EFI_GRAPHICS_OUTPUT_MODE_INFORMATION *p = m->Info;
    UINT64 w = p->HorizontalResolution, h = p->VerticalResolution;
#if VIRTUAL
    if (w != 800 || h != 600) return FALSE;
#else
    // Only this geometry has a matching kernel diagnostic panel.
    if (w != 3392 || h != 2400 || m->FrameBufferBase < 0xfc800000ULL ||
        m->FrameBufferBase >= 0xff300000ULL ||
        4*h*p->PixelsPerScanLine > 0xff300000ULL-m->FrameBufferBase) return FALSE;
#endif
    return m->FrameBufferBase && !(m->FrameBufferBase & 3) &&
           p->PixelsPerScanLine >= w && p->PixelsPerScanLine <= 4096 &&
           m->FrameBufferSize >= 4*h*p->PixelsPerScanLine &&
           (p->PixelFormat == PixelBlueGreenRedReserved8BitPerColor ||
            p->PixelFormat == PixelRedGreenBlueReserved8BitPerColor);
}

static void mark(UINTN index, BOOLEAN good) {
    EFI_GRAPHICS_OUTPUT_BLT_PIXEL blue={255,110,20,0}, green={90,210,30,0}, red={35,40,245,0};
    UINTN s = gop->Mode->Info->HorizontalResolution/6;
    if (!index) gop->Blt(gop,&blue,EfiBltVideoFill,0,0,s,2*s,4*s, s/5,0);
    else gop->Blt(gop,good?&green:&red,EfiBltVideoFill,0,0,index*s,2*s+s/4,s-8,s/3,0);
}

#ifdef OPD_WIFI_REPORT
// On the stage-three failure path only, after releasing every acquired page.
// Never map memory to draw. The same GOP already drew the successful stages.
static VOID report_ranges(UINTN acquired) {
    EFI_GRAPHICS_OUTPUT_BLT_PIXEL red={35,40,245,0}, green={90,210,30,0};
    EFI_GRAPHICS_OUTPUT_BLT_PIXEL yellow={10,215,245,0}, white={245,245,245,0};
    EFI_GRAPHICS_OUTPUT_BLT_PIXEL blue={255,110,20,0}, gray={90,90,90,0};
    UINTN s=gop->Mode->Info->HorizontalResolution/8;
    EFI_GRAPHICS_OUTPUT_BLT_PIXEL *phase = failed_phase==1 ? &red :
        failed_phase==3 ? &white : failed_phase==4 ? &blue : &yellow;
    gop->Blt(gop,phase,EfiBltVideoFill,0,0,s,4*s,s-8,s/3,0);
    for (UINTN i=0; i<5; ++i) {
        EFI_GRAPHICS_OUTPUT_BLT_PIXEL *c;
        if (!failed_phase) c = i<acquired ? &green : i==acquired ? &red : &gray;
        else if (failed_phase==4) c=&gray;
        else c = (range_mask & (1u<<i)) ? &green : &red;
        gop->Blt(gop,c,EfiBltVideoFill,0,0,(i+2)*s,4*s,s-8,s/3,0);
    }
}
#endif

EFI_STATUS EFIAPI XnuMain(EFI_HANDLE image, EFI_SYSTEM_TABLE *st) {
    if (!image || !st || !st->BootServices) return EFI_UNSUPPORTED;
    EFI_BOOT_SERVICES *bs = st->BootServices;
    if (!bs->LocateProtocol || !bs->Stall || !bs->GetMemoryMap || !bs->ExitBootServices ||
        !bs->AllocatePages || !bs->FreePages ||
        EFI_ERROR(bs->LocateProtocol(&guid,NULL,(VOID **)&gop)) || !gop || !gop->Blt ||
        !gop->Mode || !gop->Mode->Info || gop->Mode->Info->HorizontalResolution < 640 ||
        gop->Mode->Info->VerticalResolution < 480) return EFI_UNSUPPORTED;
    UINTN stage = 1, key = 0;
    BOOLEAN held = FALSE;
#ifdef OPD_GPT_READ
    BOOLEAN dma_held = FALSE;
    EFI_PHYSICAL_ADDRESS dma = DMA_PA;
#ifdef OPD_SPLIT_WIFI
    UINTN pool_count = 0;
#endif
#ifdef IO_DMA_PA
    BOOLEAN io_held = FALSE;
    EFI_PHYSICAL_ADDRESS extra = IO_DMA_PA;
#endif
#endif
    EFI_PHYSICAL_ADDRESS base = KERNEL_PA;
    mark(0, TRUE);
    if (DarwinCurrentEl() != 4) goto reject;
    UINT64 hz, features, mmfr2;
    __asm__ volatile("mrs %0, cntfrq_el0" : "=r"(hz));
    __asm__ volatile("mrs %0, id_aa64isar0_el1" : "=r"(features));
    __asm__ volatile("mrs %0, id_aa64mmfr2_el1" : "=r"(mmfr2));
    if (hz != 19200000 || !(features & (15ULL << 16)) || (mmfr2 & (15ULL << 16))) goto reject;
    mark(stage++, TRUE);
    if (!video()) goto reject;
    mark(stage++, TRUE);
    if (!memory(bs, FALSE, &key)) goto reject;
    if (bs->AllocatePages(AllocateAddress, EfiLoaderData, KERNEL_HEAD/EFI_PAGE_SIZE, &base) != EFI_SUCCESS)
        goto reject;
    held = TRUE;
#ifdef OPD_GPT_READ
    if (bs->AllocatePages(AllocateAddress, EfiLoaderData, DMA_BYTES/EFI_PAGE_SIZE, &dma) != EFI_SUCCESS)
        goto reject;
    dma_held = TRUE;
    if (dma != DMA_PA) goto reject;
#ifdef OPD_SPLIT_WIFI
    if (!wifi_hold(bs, &pool_count)) goto reject;
#endif
#ifdef IO_DMA_PA
    if (bs->AllocatePages(AllocateAddress, EfiLoaderData, IO_DMA_BYTES/EFI_PAGE_SIZE, &extra) != EFI_SUCCESS)
        goto reject;
    io_held = TRUE;
    if (extra != IO_DMA_PA) goto reject;
#endif
#endif
    if (base != KERNEL_PA || !memory(bs, TRUE, &key)) goto reject;
    mark(stage++, TRUE);
    if (!unpack((UINT8 *)(UINTN)base)) goto reject;

#ifdef OPD_SYSTEM_HEAD
    STATIC_ASSERT(MACHO_BYTES + 3*SIZE_16KB < IMAGE_BYTES &&
                  IMAGE_BYTES + (96ULL<<20) == KERNEL_HEAD &&
                  (IMAGE_BYTES % SIZE_16KB) == 0 && KERNEL_HEAD < KERNEL_WINDOW, "system layout");
#else
#define MACHO_BYTES IMAGE_BYTES
    STATIC_ASSERT(IMAGE_BYTES+3*SIZE_16KB+(96ULL<<20) == KERNEL_HEAD, "diagnostic layout");
#endif
    UINT64 tree = base+MACHO_BYTES+SIZE_16KB;
    DARWIN_BOOT_ARGS *args = (VOID *)(UINTN)(base+MACHO_BYTES);
    STATIC_ASSERT((MACHO_BYTES % SIZE_16KB) == 0 &&
                  ADT_BYTES > SIZE_16KB && ADT_BYTES <= 2*SIZE_16KB, "layout");
    STATIC_ASSERT(sizeof(arguments) <= 1024, "boot argument size");
    SetMem(args, SIZE_16KB*3, 0);
    args->Revision = 2;
    args->Version = 2;
    args->VirtualBase = 0xfffffff007004000ULL;
    args->PhysicalBase = base;
    args->MemorySize = args->MemorySizeActual = KERNEL_WINDOW;
#ifdef OPD_SYSTEM_HEAD
    args->TopOfKernelData = base+IMAGE_BYTES;
#else
    args->TopOfKernelData = ALIGN_VALUE(tree+ADT_BYTES, SIZE_16KB);
#endif
    args->DeviceTree = args->VirtualBase+(tree-base);
    args->DeviceTreeLength = ADT_BYTES;
    args->Video[0] = gop->Mode->FrameBufferBase;
    args->Video[1] = 1;
    args->Video[2] = gop->Mode->Info->PixelsPerScanLine*4;
    args->Video[3] = gop->Mode->Info->HorizontalResolution;
    args->Video[4] = gop->Mode->Info->VerticalResolution;
    args->Video[5] = 32;
    for (UINTN i=0; i<sizeof(arguments); ++i) args->CommandLine[i] = arguments[i];
#ifdef OPD_RADIO_SURVEY
    STATIC_ASSERT(sizeof(arguments) > sizeof(runs) + 5, "missing survey slot");
    const UINTN slot = sizeof(arguments) - 1 - sizeof(runs);
    if (arguments[slot-4] != ' ' || arguments[slot-3] != 'w' ||
        arguments[slot-2] != 'm' || arguments[slot-1] != '=') goto reject;
    for (UINTN i=0; i<sizeof(runs); ++i) {
        if (arguments[slot+i] != '0' || runs[i] < '0' || runs[i] > '9') goto reject;
        args->CommandLine[slot+i] = runs[i];
    }
#endif
    for (UINTN i=0; i<ADT_BYTES; ++i) ((UINT8 *)(UINTN)tree)[i] = adt[i];
    if (crc((const UINT8 *)(UINTN)tree, ADT_BYTES) != ADT_CRC ||
        args->TopOfKernelData + (96ULL<<20) != base + KERNEL_HEAD) goto reject;
    mark(stage, TRUE);
    bs->Stall(1400000);
    // After a first ExitBootServices call only the memory map and exit can be retried.
    for (UINTN attempt=0; attempt<3; ++attempt) {
        if (!memory(bs, TRUE, &key)) {
            if (!attempt) goto reject;
            break;
        }
        EFI_STATUS status = bs->ExitBootServices(image,key);
        if (status == EFI_SUCCESS) {
            DarwinEnter((UINTN)args, ENTRY_PA, base, KERNEL_WINDOW,
                        args->Video[0], args->Video[2]*args->Video[4]);
            break;
        }
        if (status != EFI_INVALID_PARAMETER) break;
    }
    for (;;) __asm__ volatile("wfe");
reject:
#ifdef OPD_SPLIT_WIFI
    wifi_release(bs, pool_count);
#endif
#ifdef IO_DMA_PA
    if (io_held) bs->FreePages(extra, IO_DMA_BYTES/EFI_PAGE_SIZE);
#endif
#ifdef OPD_GPT_READ
    if (dma_held) bs->FreePages(dma, DMA_BYTES/EFI_PAGE_SIZE);
#endif
    if (held) bs->FreePages(base, KERNEL_HEAD/EFI_PAGE_SIZE);
    mark(stage, FALSE);
#ifdef OPD_WIFI_REPORT
    if (stage == 3) report_ranges(!held || base != KERNEL_PA ? 0 :
                                 !dma_held || dma != DMA_PA ? 1 : 2+pool_count);
#endif
    bs->Stall(10000000);
    return EFI_SUCCESS;
}
