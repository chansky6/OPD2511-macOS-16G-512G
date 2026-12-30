// Bare-metal QEMU virt fixture. Only its private emulated RAM stands in for the device.
// Execute the C adapter from the target archive via the same C++ callback types as XNU.
#include "ArmSmmu4KMmio.h"

static inline void mark(unsigned char c) {
    *reinterpret_cast<volatile uint32_t *>(0x09000000) = c;  // virt PL011
}

extern "C" void check_gmu(void) {
    alignas(8) static volatile uint32_t words[16] = {};
    words[10] = 0x1122;
    static ArmSmmu4KMmio regs = {reinterpret_cast<volatile unsigned char *>(words), sizeof(words)};
    static ArmSmmu4KIo io = {};
    if (ArmSmmu4KBindMmio(&regs, &io) != ArmSmmu4KSuccess) return;
    mark('B');
    static uint32_t id2 = 0;
    if (io.read32(io.cookie, 0x28, &id2) || id2 != 0x1122) return;
    mark('R');
    static uint64_t v = 0;
    if (io.write32(io.cookie, 0, 0x1234) || words[0]!=0x1234 ||
        io.write64(io.cookie, 8, 0xabcde12345678ULL) || io.barrier(io.cookie) ||
        io.read64(io.cookie, 8, &v) || v!=0xabcde12345678ULL) return;
    if (!io.read32(io.cookie, sizeof(words), &id2)) return;
    mark('K');
}

__asm__(
    ".text\n"
    ".global _start\n"
    ".p2align 4\n"
    "_start:\n"
    "mov x0, #0x44000000\n"
    "mov sp, x0\n"
    "mov x0, #0x300000\n"
    "msr cpacr_el1, x0\n"
    "mrs x0, sctlr_el1\n"
    "orr x0, x0, #0xc0000000\n"
    "msr sctlr_el1, x0\n"
    "isb\n"
    "bl _check_gmu\n"
    "mov x0, #8\n"
    "movk x0, #0x8400, lsl #16\n"
    "hvc #0\n"
    "1: wfe\n"
    "b 1b\n"
);
