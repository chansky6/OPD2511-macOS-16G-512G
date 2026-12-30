// Reparse the host-assembled MBN with the same reader used by the ADSP driver.
#include "QcomMdt.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int read_piece(void *ctx, uint64_t offset, void *dst, size_t count) {
    FILE *src = ctx;
    return fseek(src, (long)offset, SEEK_SET) || fread(dst, 1, count, src) != count;
}
int main(int argc, char **argv) {
    assert(argc == 5);
    FILE *image = fopen(argv[1], "rb"), *metadata = fopen(argv[2], "rb");
    assert(image && metadata && !fseek(image, 0, SEEK_END));
    uint64_t pa = strtoull(argv[3], NULL, 0), capacity = strtoull(argv[4], NULL, 0);
    QcomMdtImage parsed;
    assert(qcom_mdt_parse(&parsed, ftell(image), read_piece, image) == QcomMdtOk);
    assert(parsed.relocatable && qcom_mdt_span(&parsed) <= capacity);
    for (unsigned i = 0; i < parsed.count; ++i) {
        if (!parsed.segment[i].load) continue;
        uint64_t offset = 0;
        assert(qcom_mdt_place(&parsed, i, pa, capacity, &offset) == QcomMdtOk);
        assert(parsed.segment[i].memory_size <= capacity - offset);
    }
    uint8_t expected[16384], actual[16384];
    size_t bytes = fread(expected, 1, sizeof expected, metadata);
    assert(feof(metadata) && bytes == qcom_mdt_metadata_size(&parsed));
    assert(qcom_mdt_metadata(&parsed, read_piece, image, actual, sizeof actual) == QcomMdtOk);
    assert(!memcmp(expected, actual, bytes));
    fclose(metadata);
    fclose(image);
    return 0;
}
