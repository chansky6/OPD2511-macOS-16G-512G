// One-shot OPD2511 GPT transition. Firmware Block I/O only, never MMIO.
// The four permitted LBAs and both full GPT images are checked independently.
#include <Uefi.h>
#include <Protocol/BlockIo.h>
#include <Protocol/GraphicsOutput.h>
#include "transaction.h"

static EFI_GUID block_guid = EFI_BLOCK_IO_PROTOCOL_GUID;
static EFI_GUID graphics_guid = EFI_GRAPHICS_OUTPUT_PROTOCOL_GUID;
static EFI_HANDLE devices[1024];
static EFI_BLOCK_IO_PROTOCOL *disk;
static UINT32 media_id;
static UINT8 space[8192];

static int present(void) {
    EFI_BLOCK_IO_MEDIA *m=disk->Media;
    return m && m->MediaId==media_id && m->MediaPresent && !m->ReadOnly &&
           !m->RemovableMedia && !m->LogicalPartition && m->BlockSize==4096 &&
           m->LastBlock==124444671ULL && m->IoAlign<=4096 &&
           (!m->IoAlign || !(m->IoAlign & (m->IoAlign-1)));
}

static int read_sector(unsigned lba, unsigned char *out) {
    UINT8 *buf=(UINT8 *)(((UINTN)space+4095) & ~(UINTN)4095);
    if (!present() || !(lba<=5 || (lba>=124444667 && lba<=124444671))) return 0;
    if (disk->ReadBlocks(disk,media_id,lba,4096,buf)!=EFI_SUCCESS) return 0;
    for (unsigned i=0; i<4096; ++i) out[i]=buf[i];
    return 1;
}

static int put_sector(unsigned lba, const unsigned char *in) {
    UINTN slot;
    switch(lba) {
        case 1: slot=1; break;
        case 2: slot=2; break;
        case 124444667: slot=6; break;
        case 124444671: slot=10; break;
        default: return 0;
    }
    if (!present() || (in!=stock+slot*4096 && in!=proposed+slot*4096)) return 0;
#ifdef RESTORE_ONLY
    if (in!=stock+slot*4096) return 0;
#endif
    UINT8 *buf=(UINT8 *)(((UINTN)space+4095) & ~(UINTN)4095);
    for (unsigned i=0; i<4096; ++i) buf[i]=in[i];
    return disk->WriteBlocks(disk,media_id,lba,4096,buf)==EFI_SUCCESS;
}

static int flush(void) {
    return present() && disk->FlushBlocks(disk)==EFI_SUCCESS;
}

static int apply(EFI_BOOT_SERVICES *bs) {
    UINTN size=sizeof(devices);
    if (!bs->LocateHandle || !bs->HandleProtocol ||
        bs->LocateHandle(ByProtocol,&block_guid,NULL,&size,devices)!=EFI_SUCCESS ||
        size>sizeof(devices) || size%sizeof(EFI_HANDLE)) return GPT_REFUSED;
    disk=NULL;
    for (UINTN i=0; i<size/sizeof(EFI_HANDLE); ++i) {
        EFI_BLOCK_IO_PROTOCOL *io=NULL;
        if (bs->HandleProtocol(devices[i],&block_guid,(VOID **)&io)!=EFI_SUCCESS ||
            !io || !io->Media) continue;
        EFI_BLOCK_IO_MEDIA *m=io->Media;
        if (!m->MediaPresent || m->LogicalPartition || m->RemovableMedia ||
            m->BlockSize!=4096 || m->LastBlock!=124444671) continue;
        if (disk) return GPT_REFUSED;
        disk=io;
    }
    if (!disk || !disk->ReadBlocks || !disk->WriteBlocks || !disk->FlushBlocks)
        return GPT_REFUSED;
    media_id=disk->Media->MediaId;
    const DiskAccess access={read_sector,put_sector,flush};
    if (!present() || !load_gpt(&access)) return GPT_REFUSED;
#ifdef RESTORE_ONLY
    (void)split_gpt;
    if (!flush()) return GPT_REFUSED;
    return restore_gpt(&access);
#else
    if (!is_layout(stock,0,11) || !flush()) return GPT_REFUSED;
    return split_gpt(&access);
#endif
}

EFI_STATUS EFIAPI ProbeMain(EFI_HANDLE image, EFI_SYSTEM_TABLE *st) {
    if (!image || !st || !st->BootServices) return EFI_UNSUPPORTED;
    EFI_BOOT_SERVICES *bs=st->BootServices;
    EFI_GRAPHICS_OUTPUT_PROTOCOL *gop=NULL;
    BOOLEAN panel=FALSE;
    EFI_GRAPHICS_OUTPUT_BLT_PIXEL blue={255,110,20,0};
    EFI_GRAPHICS_OUTPUT_BLT_PIXEL colors[]={
        {25,40,240,0},{75,215,30,0},{15,180,255,0},{250,250,250,0}
    };
    if (bs->LocateProtocol && bs->Stall &&
        bs->LocateProtocol(&graphics_guid,NULL,(VOID **)&gop)==EFI_SUCCESS &&
        gop && gop->Blt && gop->Mode && gop->Mode->Info) {
        UINT32 w=gop->Mode->Info->HorizontalResolution,h=gop->Mode->Info->VerticalResolution;
        panel=(w==3392 && h==2400) || (h==3392 && w==2400);
    }
    if (panel) {
        if (gop->Blt(gop,&blue,EfiBltVideoFill,0,0,120,940,2100,96,0)!=EFI_SUCCESS)
            return EFI_UNSUPPORTED;
    } else if (!st->ConOut || !st->ConOut->OutputString) return EFI_UNSUPPORTED;
    int result=apply(bs);
    if (panel) {
        gop->Blt(gop,&colors[result],EfiBltVideoFill,0,0,120,1080,2100,180,0);
        bs->Stall(12000000);
    } else {
        CHAR16 *messages[]={L"GPT REFUSED",L"GPT SPLIT VERIFIED",L"GPT RESTORED",L"GPT UNCERTAIN"};
        st->ConOut->OutputString(st->ConOut,messages[result]);
        st->ConOut->OutputString(st->ConOut,L"\r\nReturning to firmware\r\n");
    }
    return EFI_SUCCESS;
}
