#include <assert.h>
#include "native_guard.h"

int main(void) {
    // Model the measured 6 GiB span across the 0xa00000000 bank boundary.
    EFI_MEMORY_DESCRIPTOR map[5] = {
        {.Type=7, .PhysicalStart=0xa00000000ULL, .NumberOfPages=0x50004},
        {.Type=7, .PhysicalStart=0x8d0004000ULL, .NumberOfPages=0xe8fc},
        {.Type=7, .PhysicalStart=0x8de900000ULL, .NumberOfPages=(0xa00000000ULL-0x8de900000ULL)/4096},
        {.Type=0, .PhysicalStart=0xfc800000, .NumberOfPages=0x2b00},
    };
    #define CHECK(held) usable_map(map, sizeof(map), sizeof(map[0]), held)
    assert(CHECK(FALSE) && !CHECK(TRUE));
    map[1].Type=2;
    assert(CHECK(TRUE) && !CHECK(FALSE));
    map[0].Attribute=EFI_MEMORY_RUNTIME;
    assert(!CHECK(TRUE));
    map[0].Attribute=0;
    --map[0].NumberOfPages;
    assert(!CHECK(TRUE));
    ++map[0].NumberOfPages;
    map[4].PhysicalStart=0xa50003000ULL;
    map[4].NumberOfPages=1;
    assert(!CHECK(TRUE));
    map[4].Type=7;
    assert(!CHECK(TRUE));
    assert(!usable_map(map, sizeof(map), 0, TRUE));
    map[4].NumberOfPages=0;
    map[2].Type=EfiBootServicesData;
    assert(!CHECK(TRUE));
    return 0;
}
