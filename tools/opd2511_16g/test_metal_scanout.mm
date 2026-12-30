// Drive the actual NativeMetalV2 serveOne path with host Metal. Only IOKit is stubbed.
#import <Metal/Metal.h>
#import <IOKit/IOKitLib.h>
#include <mach/mach_time.h>
#include <cassert>
#include <cstdio>
#include <unistd.h>
#include "NativeHalfCodes.h"

static const size_t page = getpagesize();
static uint32_t *dst, *src;
static const uint32_t w = 3392, h = 2400;
static const size_t outStride = w + 64;
static const size_t dstBytes = outStride * 4 * h;
static const size_t srcBytes = (w + 64) * 8 * h;
static uint32_t format, reply, mapID = 1;
#ifdef OPD_TEST_CACHE
static unsigned imports = 0;
@interface DeviceMeter : NSObject
@property(strong) id<MTLDevice> device;
@end
@implementation DeviceMeter
- (id)forwardingTargetForSelector:(SEL)selector { return self.device; }
- (id<MTLBuffer>)newBufferWithBytesNoCopy:(void *)ptr length:(NSUInteger)len
                                  options:(MTLResourceOptions)opts deallocator:(void (^)(void *, NSUInteger))fn {
    if (ptr != dst) ++imports;
    return [self.device newBufferWithBytesNoCopy:ptr length:len options:opts deallocator:fn];
}
@end
#endif
static uint64_t address, bytes, stride, completed;

static kern_return_t request(io_connect_t, uint32_t, const void *, size_t, void *, size_t *);
static kern_return_t mapFb(io_connect_t, uint32_t, task_port_t, mach_vm_address_t *a,
                           mach_vm_size_t *s, uint32_t) {
    *a = (uintptr_t)dst;
    *s = dstBytes;
    return 0;
}
#define IOConnectMapMemory64 mapFb
#define IOConnectCallStructMethod request
#include "client.inc"

static kern_return_t request(io_connect_t, uint32_t, const void *in, size_t, void *out, size_t *) {
    using namespace nm_gop;
    uint32_t m = ((const uint32_t *)in)[1] - kHandoffBase;
    if (m == kMethodMode) *(Mode *)out = {1, 1, w, h, outStride * 4, dstBytes};
    else if (m == kMethodWaitSwap) *(Swap *)out = {completed+1, address, bytes, stride, w, h, format, mapID};
    else if (m == kMethodCompleteSwap) {
        Complete result;
        memcpy(&result, (const char *)in+8, sizeof result);
        ++completed;
        assert(result.sequence == completed);
        reply = result.status;
    } else return 1;
    return 0;
}

int main() {
    using namespace nm_gop;
    assert(!posix_memalign((void **)&dst, page, dstBytes));
    assert(!posix_memalign((void **)&src, page, srcBytes));
#ifdef OPD_TEST_CACHE
    uint32_t *ring[5] = {};
    for (auto &p : ring) assert(!posix_memalign((void **)&p, page, dstBytes));
#endif
    int errors = 0;
    @autoreleasepool {
        id<MTLDevice> gpu = MTLCreateSystemDefaultDevice();
        assert(gpu);
#ifdef OPD_TEST_CACHE
        DeviceMeter *proxy = [DeviceMeter new];
        proxy.device = gpu;
        gpu = (id<MTLDevice>)proxy;
#endif
        Stats stats{};
        Client client;
        assert(client.open(1, gpu, &stats));
        auto serve = [&] {
            const auto before = completed;
            reply = ~0u;
            assert(client.serveOne(1) && completed == before + 1);
        };
        address = (uintptr_t)src;
        for (format = 1; format <= 3; ++format) {
            memset(dst, 0x3c, dstBytes);
            stride = (w + 32) * (format == 1 ? 4 : 8);
            bytes = (stride * h + page - 1) & ~(page - 1);
            assert(bytes <= srcBytes);
            for (unsigned i = 0; i < bytes/4; ++i)
                src[i] = (i & 65535) | (((i >> 1) & 65535) << 16);
            serve();
            printf("format %u, status %x, result %u\n", format, reply, stats.lastResult);
            if (reply) { ++errors; continue; }
            uint32_t lut[65536];
            for (unsigned i = 0; i < 65536; ++i) lut[i] = native_half::code(i, format == 3);
            for (size_t y = 0; y < h; ++y) {
                const uint32_t *p = src + y * stride / 4;
                for (size_t x = 0; x < w; ++x) {
                    uint32_t color = format == 1 ? p[x] :
                        (lut[p[2*x] & 65535] << 16) | (lut[p[2*x] >> 16] << 8) | lut[p[2*x+1] & 65535];
                    assert(dst[y*outStride+x] == (0xff000000u | color));
                }
                for (size_t x = w; x < outStride; ++x) assert(dst[y*outStride+x] == 0x3c3c3c3c);
            }
        }
        if (!errors) {
            memset(dst, 0x3c, dstBytes);
            serve(); assert(reply == 0x401);
            format = 2; ++address; serve(); assert(reply == 0x202);
            --address; bytes = page; serve(); assert(reply == 0x205);
            stride = UINT64_MAX; serve(); assert(reply == 0x204);
            for (size_t i = 0; i < dstBytes/4; ++i) assert(dst[i] == 0x3c3c3c3c);
            assert(stats.frames == 3 && stats.failures == 4);
#ifdef OPD_TEST_CACHE
            // Format 1 used a different span. Formats 2 and 3 share one live mapping.
            printf("source imports after 3 swaps: %u\n", imports);
            if (imports != 2) return 4;
            format = 1;
            stride = w*4;
            bytes = srcBytes;
            mapID = 4;
            serve(); assert(!reply && imports == 3);
            src[0] = 0x00112233;
            serve(); assert(!reply && imports == 3 && dst[0] == 0xff112233);
            ++mapID;
            serve(); assert(!reply && imports == 4);
            mapID = 0;
            serve(); serve(); assert(!reply && imports == 6);
            // Show 0010 123. The counter must be part of the displayed GPU dispatch.
            client.enableMeter(true);
            stats.frames = 9;
            stats.lastMs = 123;
            serve(); assert(!reply && imports == 7);
            auto digit = [](unsigned cell, unsigned row, unsigned col) {
                return dst[(112 + row*8)*outStride + w-344 + cell*40 + col*8];
            };
            assert(digit(0,1,1) == 0xff52ffc0);
            assert(digit(2,1,1) == 0xff111620);
            assert(digit(2,1,2) == 0xff52ffc0);
            assert(digit(5,1,2) == 0xffffcc58);
            assert(digit(6,4,1) == 0xffffcc58);
            assert(digit(7,4,1) == 0xff111620);
            assert(dst[0] == 0xff112233);
            format = 2; stride = w * 8; mapID = 8;
            serve(); assert(!reply && imports == 8 && digit(0,1,1) == 0xff52ffc0);
            client.enableMeter(false);
            serve(); assert(!reply && imports == 8 && digit(0,1,1) != 0xff52ffc0);
            // Rotate through the real four-entry cache. Reusing a mapping must
            // show its current content, including after an eviction.
            format = 1; stride = outStride * 4; bytes = dstBytes;
            auto swapBuffer = [&](unsigned which) {
                address = (uintptr_t)ring[which];
                mapID = 10 + which;
                const uint32_t color = 0xff000000 | (uint32_t)(completed + 1);
                ring[which][0] = color;
                serve();
                assert(!reply && dst[0] == color);
            };
            for (unsigned i = 0; i < 12; ++i) swapBuffer(i % 4);
            assert(imports == 12);
            swapBuffer(0); swapBuffer(4); swapBuffer(0);
            assert(imports == 13);
            swapBuffer(1); assert(imports == 14);
            mapID = 0; serve(); assert(!reply && imports == 15);
            swapBuffer(0); assert(imports == 16);
#endif
        }
    }
    free(src); free(dst);
#ifdef OPD_TEST_CACHE
    for (auto p : ring) free(p);
#endif
    return errors;
}
