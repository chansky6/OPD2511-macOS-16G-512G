#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "transaction.h"

static unsigned char disk[11][4096];
static int count, torn, flush_failure, fail_read;
static unsigned index_of(unsigned lba) {
    assert(lba<=5 || (lba>=124444667 && lba<=124444671));
    return lba<=5 ? lba : lba-124444667+6;
}
static int get(unsigned lba, unsigned char *p) {
    if (fail_read) return 0;
    memcpy(p,disk[index_of(lba)],4096);
    return 1;
}
static int put(unsigned lba,const unsigned char *p) {
    assert(lba==1||lba==2||lba==124444667||lba==124444671);
    unsigned slot=index_of(lba);
    if (++count==torn) {
        memcpy(disk[slot],p,slot==2||slot==6?1940:40);
        return 0;
    }
    memcpy(disk[slot],p,4096);
    return 1;
}
static int flush(void) { return count!=flush_failure; }
int main(void) {
    DiskAccess api={get,put,flush};
    memcpy(disk,stock,sizeof(disk));
    assert(split_gpt(&api)==GPT_APPLIED && count==4 && !memcmp(disk,proposed,sizeof(disk)));
    assert(split_gpt(&api)==GPT_REFUSED && count==4);
    assert(restore_gpt(&api)==GPT_REVERTED && count==8 && !memcmp(disk,stock,sizeof(disk)));
    puts("transition and rollback OK");
    for(int i=1;i<=4;i++) {
        count=0; torn=i;
        assert(split_gpt(&api)==GPT_REVERTED && !memcmp(disk,stock,sizeof(disk)));
        count=0; torn=0; flush_failure=i;
        assert(split_gpt(&api)==GPT_REVERTED && !memcmp(disk,stock,sizeof(disk)));
        flush_failure=0;
    }
    puts("torn sectors 4/4, failed flushes 4/4");
    for (int i=0;i<11;i++) {
        count=0;
        disk[i][3000]^=1;
        assert(split_gpt(&api)==GPT_REFUSED && restore_gpt(&api)==GPT_REFUSED && !count);
        disk[i][3000]^=1;
    }
    fail_read=1;
    assert(split_gpt(&api)==GPT_REFUSED && !count);
    puts("rejected mismatches 11/11");
}
