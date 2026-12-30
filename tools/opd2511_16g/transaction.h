// Stock OPD2511 16+512 LUN 0 only. The caller binds I/O to one inspected medium.
// Never address a partition payload. All LBAs refer to the GPTs, including the
// unmodified protective MBR and padding, which are checked but never written.
#pragma once
#include "states.h"
enum { GPT_REFUSED, GPT_APPLIED, GPT_REVERTED, GPT_UNCERTAIN };
typedef struct {
    int (*get)(unsigned lba, unsigned char *dest);
    int (*put)(unsigned lba, const unsigned char *source);
    int (*flush)(void);
} DiskAccess;
static unsigned char snapshot[11][4096];
static unsigned char readback[4096];

static unsigned gpt_lba(unsigned slot) {
    return slot<6 ? slot : 124444667U+(slot-6);
}

static int same_sector(const unsigned char *a, const unsigned char *b) {
    for (unsigned i=0;i<4096;i++) if (a[i]!=b[i]) return 0;
    return 1;
}

static int is_layout(const unsigned char *expected, unsigned begin, unsigned end) {
    for (unsigned i=begin;i<end;i++)
        if (!same_sector(snapshot[i],expected+i*4096)) return 0;
    return 1;
}

static int load_gpt(const DiskAccess *disk) {
    for (unsigned i=0;i<11;i++)
        if (!disk->get(gpt_lba(i),snapshot[i])) return 0;
    return 1;
}

static int set_sector(const DiskAccess *disk, unsigned slot, const unsigned char *target) {
    if (slot!=1 && slot!=2 && slot!=6 && slot!=10) return 0;
    unsigned lba=gpt_lba(slot);
    const unsigned char *want=target+4096*slot;
    if (!disk->get(lba,readback) || !same_sector(readback,snapshot[slot])) return 0;
    if (same_sector(readback,want)) return 1;
    if (!disk->put(lba,want) || !disk->flush() || !disk->get(lba,readback) ||
        !same_sector(readback,want)) return 0;
    for (unsigned j=0;j<4096;j++) snapshot[slot][j]=readback[j];
    return 1;
}

static int update_copy(const DiskAccess *disk, int primary, const unsigned char *target) {
    if (!set_sector(disk,primary?2:6,target) || !set_sector(disk,primary?1:10,target) ||
        !load_gpt(disk)) return 0;
    return is_layout(target,primary?0:6,primary?6:11);
}

// Recovery accepts a partially changed pair only when one whole copy is known
// and every byte in the other is a byte from the exact old or new image.
static int restore_gpt(const DiskAccess *disk) {
    if (!load_gpt(disk)) return GPT_UNCERTAIN;
    int primary=is_layout(stock,0,6)||is_layout(proposed,0,6);
    int secondary=is_layout(stock,6,11)||is_layout(proposed,6,11);
    if (!primary && !secondary) return GPT_REFUSED;
    for (unsigned i=0;i<11;i++) for (unsigned j=0;j<4096;j++) {
        unsigned at=i*4096+j;
        if (snapshot[i][j]!=stock[at] && snapshot[i][j]!=proposed[at]) return GPT_REFUSED;
    }
    if (!update_copy(disk,!primary,stock) || !update_copy(disk,primary,stock) ||
        !is_layout(stock,0,11)) return GPT_UNCERTAIN;
    return GPT_REVERTED;
}

static int split_gpt(const DiskAccess *disk) {
    if (!load_gpt(disk) || !is_layout(stock,0,11)) return GPT_REFUSED;
    if (update_copy(disk,0,proposed) && is_layout(stock,0,6) &&
        update_copy(disk,1,proposed) && is_layout(proposed,0,11)) return GPT_APPLIED;
    return restore_gpt(disk)==GPT_REVERTED ? GPT_REVERTED : GPT_UNCERTAIN;
}
