// IcelandCamera CMIOExtension: bridges UniXNU IcelandCameraUserClient (1632x1224 MIPI RAW10)
// into macOS CoreMediaIO with full-res bilinear debayer + BLC + Gray-World AWB + gamma 2.2 -> 420v NV12.
#import <Foundation/Foundation.h>
#import <CoreMediaIO/CoreMediaIO.h>
#import <CoreMedia/CoreMedia.h>
#import <CoreVideo/CoreVideo.h>
#import <IOKit/IOKitLib.h>
#import <mach/mach_time.h>
#import <mach/mach_vm.h>
#import <time.h>
#import <math.h>
#import <stdatomic.h>

static const int kCamW = 1632;
static const int kCamH = 1224;
static const int kCamFPS = 30;

static uint8_t gGammaLUT[1024];
static void initGammaLUT(void) {
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        for (int i = 0; i < 1024; i++) {
            int v = i - 64; // SC820CS 10-bit black level ~64
            if (v < 0) v = 0;
            float n = (float)v / (1023.0f - 64.0f);
            int g = (int)lroundf(powf(n, 1.0f / 2.2f) * 255.0f);
            if (g < 0) g = 0;
            if (g > 255) g = 255;
            gGammaLUT[i] = (uint8_t)g;
        }
    });
}

// Unpack 1632x1224 MIPI RAW10 into 16-bit 0..1023 array, run Gray-World AWB + highlight roll-off + bilinear BGGR demosaic -> NV12 (420v).
static void debayerRAW10ToNV12(const uint8_t *raw, size_t stride,
                               uint16_t *bayer,
                               uint8_t *yPlane, size_t yStride,
                               uint8_t *uvPlane, size_t uvStride,
                               float *gainR, float *gainB) {
    // 1. Unpack MIPI RAW10 (5 bytes -> 4 pixels)
    const int groups = kCamW / 4;
    for (int y = 0; y < kCamH; y++) {
        const uint8_t *src = raw + (size_t)y * stride;
        uint16_t *dst = bayer + (size_t)y * kCamW;
        for (int g = 0; g < groups; g++) {
            const uint8_t b0 = src[0], b1 = src[1], b2 = src[2], b3 = src[3], lsb = src[4];
            dst[0] = ((uint16_t)b0 << 2) | ((lsb >> 0) & 3);
            dst[1] = ((uint16_t)b1 << 2) | ((lsb >> 2) & 3);
            dst[2] = ((uint16_t)b2 << 2) | ((lsb >> 4) & 3);
            dst[3] = ((uint16_t)b3 << 2) | ((lsb >> 6) & 3);
            src += 5;
            dst += 4;
        }
    }

    // 2. Subsampled Gray-World AWB ignoring saturated highlights (>=900) and dark floor (<=80)
    uint64_t sumR = 1, sumG = 1, sumB = 1;
    uint32_t validPx = 0;
    for (int y = 16; y < kCamH - 16; y += 8) {
        const uint16_t *r0 = bayer + (size_t)y * kCamW;
        const uint16_t *r1 = r0 + kCamW;
        for (int x = 16; x < kCamW - 16; x += 8) {
            const int bRaw = r0[x];
            const int gRaw = ((int)r0[x + 1] + (int)r1[x]) >> 1;
            const int rRaw = r1[x + 1];
            if (bRaw >= 900 || gRaw >= 900 || rRaw >= 900) continue;
            if (bRaw <= 80 && gRaw <= 80 && rRaw <= 80) continue;
            int bv = bRaw - 64; if (bv < 0) bv = 0;
            int gv = gRaw - 64; if (gv < 0) gv = 0;
            int rv = rRaw - 64; if (rv < 0) rv = 0;
            sumB += (uint64_t)bv;
            sumG += (uint64_t)gv;
            sumR += (uint64_t)rv;
            validPx++;
        }
    }
    if (validPx > 64) {
        float targetR = (float)sumG / (float)sumR;
        float targetB = (float)sumG / (float)sumB;
        if (targetR < 1.0f) targetR = 1.0f; else if (targetR > 2.0f) targetR = 2.0f;
        if (targetB < 1.0f) targetB = 1.0f; else if (targetB > 2.0f) targetB = 2.0f;
        *gainR = (*gainR) * 0.85f + targetR * 0.15f;
        *gainB = (*gainB) * 0.85f + targetB * 0.15f;
    }
    const int grFix = (int)(*gainR * 256.0f);
    const int gbFix = (int)(*gainB * 256.0f);

    // 3. Full-res 2x2-block bilinear BGGR demosaic + highlight desaturation + BT.601 video-range NV12
    for (int y = 0; y < kCamH; y += 2) {
        const int ym = (y > 0) ? y - 1 : 1;
        const int yp = (y + 2 < kCamH) ? y + 2 : kCamH - 2;
        const uint16_t *rowM = bayer + (size_t)ym * kCamW;
        const uint16_t *row0 = bayer + (size_t)y * kCamW;
        const uint16_t *row1 = bayer + (size_t)(y + 1) * kCamW;
        const uint16_t *rowP = bayer + (size_t)yp * kCamW;
        uint8_t *y0 = yPlane + (size_t)y * yStride;
        uint8_t *y1 = yPlane + (size_t)(y + 1) * yStride;
        uint8_t *uv = uvPlane + (size_t)(y >> 1) * uvStride;

        for (int x = 0; x < kCamW; x += 2) {
            const int xm = (x > 0) ? x - 1 : 1;
            const int xp = (x + 2 < kCamW) ? x + 2 : kCamW - 2;

            // (x, y) = B
            int b00 = row0[x];
            int g00 = ((int)row0[xm] + (int)row0[x + 1] + (int)rowM[x] + (int)row1[x]) >> 2;
            int r00 = ((int)rowM[xm] + (int)rowM[x + 1] + (int)row1[xm] + (int)row1[x + 1]) >> 2;

            // (x+1, y) = Gb
            int g01 = row0[x + 1];
            int b01 = ((int)row0[x] + (int)row0[xp]) >> 1;
            int r01 = ((int)rowM[x + 1] + (int)row1[x + 1]) >> 1;

            // (x, y+1) = Gr
            int g10 = row1[x];
            int r10 = ((int)row1[xm] + (int)row1[x + 1]) >> 1;
            int b10 = ((int)row0[x] + (int)rowP[x]) >> 1;

            // (x+1, y+1) = R
            int r11 = row1[x + 1];
            int g11 = ((int)row1[x] + (int)row1[xp] + (int)row0[x + 1] + (int)rowP[x + 1]) >> 2;
            int b11 = ((int)row0[x] + (int)row0[xp] + (int)rowP[x] + (int)rowP[xp]) >> 2;

            // Highlight roll-off prevents magenta/thermal wrap when one channel clips near 1023
            #define APPLY_AWB_LUT(r, g, b, outR, outG, outB) do { \
                int mx = (r) > (g) ? (r) : (g); if ((b) > mx) mx = (b); \
                int rr = (((r) > 64 ? ((r) - 64) : 0) * grFix) >> 8; \
                int gg = ((g) > 64 ? ((g) - 64) : 0); \
                int bb = (((b) > 64 ? ((b) - 64) : 0) * gbFix) >> 8; \
                rr += 64; if (rr > 1023) rr = 1023; \
                gg += 64; if (gg > 1023) gg = 1023; \
                bb += 64; if (bb > 1023) bb = 1023; \
                if (mx > 880) { \
                    int t = mx - 880; if (t > 128) t = 128; \
                    int hi = rr > gg ? rr : gg; if (bb > hi) hi = bb; \
                    rr = rr + (((hi - rr) * t) >> 7); \
                    gg = gg + (((hi - gg) * t) >> 7); \
                    bb = bb + (((hi - bb) * t) >> 7); \
                } \
                (outR) = gGammaLUT[rr]; (outG) = gGammaLUT[gg]; (outB) = gGammaLUT[bb]; \
            } while (0)

            uint8_t R0, G0, B0, R1, G1, B1, R2, G2, B2, R3, G3, B3;
            APPLY_AWB_LUT(r00, g00, b00, R0, G0, B0);
            APPLY_AWB_LUT(r01, g01, b01, R1, G1, B1);
            APPLY_AWB_LUT(r10, g10, b10, R2, G2, B2);
            APPLY_AWB_LUT(r11, g11, b11, R3, G3, B3);
            #undef APPLY_AWB_LUT

            y0[x]     = (uint8_t)(((66 * R0 + 129 * G0 + 25 * B0 + 128) >> 8) + 16);
            y0[x + 1] = (uint8_t)(((66 * R1 + 129 * G1 + 25 * B1 + 128) >> 8) + 16);
            y1[x]     = (uint8_t)(((66 * R2 + 129 * G2 + 25 * B2 + 128) >> 8) + 16);
            y1[x + 1] = (uint8_t)(((66 * R3 + 129 * G3 + 25 * B3 + 128) >> 8) + 16);

            int Ra = (R0 + R1 + R2 + R3) >> 2;
            int Ga = (G0 + G1 + G2 + G3) >> 2;
            int Ba = (B0 + B1 + B2 + B3) >> 2;
            int uVal = (((-38 * Ra - 74 * Ga + 112 * Ba + 128) >> 8) + 128);
            int vVal = (((112 * Ra - 94 * Ga - 18 * Ba + 128) >> 8) + 128);
            if (uVal < 16) uVal = 16; else if (uVal > 240) uVal = 240;
            if (vVal < 16) vVal = 16; else if (vVal > 240) vVal = 240;
            uv[x]     = (uint8_t)uVal;
            uv[x + 1] = (uint8_t)vVal;
        }

        // Light 3-tap horizontal chroma smooth [1,2,1]/4 to suppress column color-FPN without softening luma
        int prevU = uv[0], prevV = uv[1];
        for (int x = 2; x < kCamW - 2; x += 2) {
            int curU = uv[x], curV = uv[x + 1];
            uv[x]     = (uint8_t)((prevU + (curU << 1) + uv[x + 2] + 2) >> 2);
            uv[x + 1] = (uint8_t)((prevV + (curV << 1) + uv[x + 3] + 2) >> 2);
            prevU = curU;
            prevV = curV;
        }
    }
}

@interface IcelandStreamSource : NSObject <CMIOExtensionStreamSource>
@property (nonatomic, strong) CMIOExtensionStream *stream;
@property (nonatomic, strong) CMIOExtensionStreamFormat *format;
@property (nonatomic, strong) dispatch_queue_t queue;
@property (nonatomic, assign) atomic_bool running;
@end

@implementation IcelandStreamSource {
    CVPixelBufferPoolRef _pool;
    CMVideoFormatDescriptionRef _fmtDesc;
}

- (instancetype)initWithLocalizedName:(NSString *)name streamID:(NSUUID *)sid {
    if ((self = [super init])) {
        initGammaLUT();
        CMVideoFormatDescriptionCreate(kCFAllocatorDefault,
                                       kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange,
                                       kCamW, kCamH, NULL, &_fmtDesc);
        _format = [[CMIOExtensionStreamFormat alloc] initWithFormatDescription:_fmtDesc
                                                              maxFrameDuration:CMTimeMake(1, kCamFPS)
                                                              minFrameDuration:CMTimeMake(1, kCamFPS)
                                                        validFrameDurations:nil];
        _stream = [[CMIOExtensionStream alloc] initWithLocalizedName:name
                                                            streamID:sid
                                                           direction:CMIOExtensionStreamDirectionSource
                                                           clockType:CMIOExtensionStreamClockTypeHostTime
                                                              source:self];
        _queue = dispatch_queue_create("com.opd2511.icelandcamera.stream", DISPATCH_QUEUE_SERIAL);
        NSDictionary *attrs = @{
            (id)kCVPixelBufferPixelFormatTypeKey: @(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange),
            (id)kCVPixelBufferWidthKey: @(kCamW),
            (id)kCVPixelBufferHeightKey: @(kCamH),
            (id)kCVPixelBufferIOSurfacePropertiesKey: @{},
        };
        CVPixelBufferPoolCreate(kCFAllocatorDefault, NULL, (__bridge CFDictionaryRef)attrs, &_pool);
    }
    return self;
}

- (NSArray<CMIOExtensionStreamFormat *> *)formats { return @[self.format]; }
- (NSSet<CMIOExtensionProperty> *)availableProperties {
    return [NSSet setWithObjects:CMIOExtensionPropertyStreamActiveFormatIndex, CMIOExtensionPropertyStreamFrameDuration, nil];
}
- (CMIOExtensionStreamProperties *)streamPropertiesForProperties:(NSSet<CMIOExtensionProperty> *)properties error:(NSError **)outError {
    CMIOExtensionStreamProperties *p = [CMIOExtensionStreamProperties streamPropertiesWithDictionary:@{}];
    if ([properties containsObject:CMIOExtensionPropertyStreamActiveFormatIndex]) p.activeFormatIndex = @(0);
    if ([properties containsObject:CMIOExtensionPropertyStreamFrameDuration]) {
        p.frameDuration = (__bridge_transfer NSDictionary *)CMTimeCopyAsDictionary(CMTimeMake(1, kCamFPS), kCFAllocatorDefault);
    }
    return p;
}
- (BOOL)setStreamProperties:(CMIOExtensionStreamProperties *)streamProperties error:(NSError **)outError { return YES; }

- (BOOL)authorizedToStartStreamForClient:(CMIOExtensionClient *)client { return YES; }

- (BOOL)startStreamAndReturnError:(NSError **)outError {
    if (atomic_exchange(&_running, true)) return YES;
    dispatch_async(self.queue, ^{ [self captureLoop]; });
    return YES;
}

- (BOOL)stopStreamAndReturnError:(NSError **)outError {
    atomic_store(&_running, false);
    return YES;
}

- (void)captureLoop {
    io_service_t svc = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching("IcelandCamera"));
    if (!svc) { NSLog(@"[IcelandCamExt] IcelandCamera IOService not found"); atomic_store(&_running, false); return; }
    io_connect_t conn = 0;
    kern_return_t kr = IOServiceOpen(svc, mach_task_self(), 0, &conn);
    IOObjectRelease(svc);
    if (kr != KERN_SUCCESS) { NSLog(@"[IcelandCamExt] IOServiceOpen err=0x%x", kr); atomic_store(&_running, false); return; }

    uint64_t info[8] = {0}; uint32_t cnt = 8;
    IOConnectCallScalarMethod(conn, 3, NULL, 0, info, &cnt);
    const size_t stride = (size_t)info[3];
    const size_t bufBytes = (size_t)info[4];
    const uint64_t nbufs = info[5];

    mach_vm_address_t mapAddr = 0; mach_vm_size_t mapSize = 0;
    kr = IOConnectMapMemory64(conn, 0, mach_task_self(), &mapAddr, &mapSize, kIOMapAnywhere);
    if (kr != KERN_SUCCESS) { IOServiceClose(conn); atomic_store(&_running, false); return; }

    uint64_t sOut[1] = {0}; uint32_t sCnt = 1;
    kr = IOConnectCallScalarMethod(conn, 0, NULL, 0, sOut, &sCnt);
    if (kr != KERN_SUCCESS || sOut[0] != 0) {
        IOConnectUnmapMemory64(conn, 0, mach_task_self(), mapAddr);
        IOServiceClose(conn);
        atomic_store(&_running, false);
        return;
    }

    uint16_t *bayer = (uint16_t *)malloc((size_t)kCamW * kCamH * sizeof(uint16_t));
    float gainR = 1.65f, gainB = 1.55f;
    uint64_t lastSeq = 0;

    while (atomic_load(&_running)) {
        uint64_t inArgs[2] = { lastSeq, 500 };
        uint64_t outArgs[8] = {0}; uint32_t outCnt = 8;
        kr = IOConnectCallScalarMethod(conn, 2, inArgs, 2, outArgs, &outCnt);
        if (kr != KERN_SUCCESS || outArgs[0] <= lastSeq || outArgs[1] >= nbufs) continue;
        lastSeq = outArgs[0];
        const size_t frameStride = (outCnt >= 5 && outArgs[4] >= 2040 && outArgs[4] <= 4096) ? (size_t)outArgs[4] : stride;
        const uint8_t *raw = (const uint8_t *)(uintptr_t)(mapAddr + outArgs[1] * bufBytes);

        CVPixelBufferRef pb = NULL;
        if (CVPixelBufferPoolCreatePixelBuffer(kCFAllocatorDefault, _pool, &pb) != kCVReturnSuccess || !pb) continue;
        CVPixelBufferLockBaseAddress(pb, 0);
        debayerRAW10ToNV12(raw, frameStride, bayer,
                           (uint8_t *)CVPixelBufferGetBaseAddressOfPlane(pb, 0), CVPixelBufferGetBytesPerRowOfPlane(pb, 0),
                           (uint8_t *)CVPixelBufferGetBaseAddressOfPlane(pb, 1), CVPixelBufferGetBytesPerRowOfPlane(pb, 1),
                           &gainR, &gainB);
        CVPixelBufferUnlockBaseAddress(pb, 0);

        uint64_t nowNs = clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
        CMSampleTimingInfo timing = {
            .duration = CMTimeMake(1, kCamFPS),
            .presentationTimeStamp = CMTimeMake((int64_t)nowNs, 1000000000),
            .decodeTimeStamp = kCMTimeInvalid,
        };
        CMSampleBufferRef sb = NULL;
        if (CMSampleBufferCreateForImageBuffer(kCFAllocatorDefault, pb, true, NULL, NULL, _fmtDesc, &timing, &sb) == noErr && sb) {
            [self.stream sendSampleBuffer:sb discontinuity:CMIOExtensionStreamDiscontinuityFlagNone hostTimeInNanoseconds:nowNs];
            CFRelease(sb);
        }
        CFRelease(pb);
    }

    free(bayer);
    IOConnectCallScalarMethod(conn, 1, NULL, 0, NULL, NULL);
    IOConnectUnmapMemory64(conn, 0, mach_task_self(), mapAddr);
    IOServiceClose(conn);
}

@end

@interface IcelandDeviceSource : NSObject <CMIOExtensionDeviceSource>
@property (nonatomic, strong) CMIOExtensionDevice *device;
@property (nonatomic, strong) IcelandStreamSource *streamSource;
@end

@implementation IcelandDeviceSource
- (instancetype)initWithLocalizedName:(NSString *)name {
    if ((self = [super init])) {
        NSUUID *devID = [[NSUUID alloc] initWithUUIDString:@"A8401C3E-2511-4000-8000-000000000001"];
        NSUUID *strID = [[NSUUID alloc] initWithUUIDString:@"A8401C3E-2511-4000-8000-000000000002"];
        _device = [[CMIOExtensionDevice alloc] initWithLocalizedName:name deviceID:devID legacyDeviceID:@"IcelandFrontCam" source:self];
        _streamSource = [[IcelandStreamSource alloc] initWithLocalizedName:@"Front Video" streamID:strID];
        NSError *err = nil;
        [_device addStream:_streamSource.stream error:&err];
    }
    return self;
}
- (NSSet<CMIOExtensionProperty> *)availableProperties {
    return [NSSet setWithObjects:CMIOExtensionPropertyDeviceTransportType, CMIOExtensionPropertyDeviceModel, nil];
}
- (CMIOExtensionDeviceProperties *)devicePropertiesForProperties:(NSSet<CMIOExtensionProperty> *)properties error:(NSError **)outError {
    CMIOExtensionDeviceProperties *p = [CMIOExtensionDeviceProperties devicePropertiesWithDictionary:@{}];
    if ([properties containsObject:CMIOExtensionPropertyDeviceTransportType]) p.transportType = @(0x626c746e); // 'bltn' kIOAudioDeviceTransportTypeBuiltIn
    if ([properties containsObject:CMIOExtensionPropertyDeviceModel]) p.model = @"OPPO Pad 5 Pro Front Camera";
    return p;
}
- (BOOL)setDeviceProperties:(CMIOExtensionDeviceProperties *)deviceProperties error:(NSError **)outError { return YES; }
@end

@interface IcelandProviderSource : NSObject <CMIOExtensionProviderSource>
@property (nonatomic, strong) CMIOExtensionProvider *provider;
@property (nonatomic, strong) IcelandDeviceSource *deviceSource;
@end

@implementation IcelandProviderSource
- (instancetype)initWithClientQueue:(dispatch_queue_t)q {
    if ((self = [super init])) {
        _provider = [[CMIOExtensionProvider alloc] initWithSource:self clientQueue:q];
        _deviceSource = [[IcelandDeviceSource alloc] initWithLocalizedName:@"OPPO Pad Front Camera"];
        NSError *err = nil;
        [_provider addDevice:_deviceSource.device error:&err];
    }
    return self;
}
- (BOOL)connectClient:(CMIOExtensionClient *)client error:(NSError **)outError { return YES; }
- (void)disconnectClient:(CMIOExtensionClient *)client {}
- (NSSet<CMIOExtensionProperty> *)availableProperties { return [NSSet setWithObject:CMIOExtensionPropertyProviderManufacturer]; }
- (CMIOExtensionProviderProperties *)providerPropertiesForProperties:(NSSet<CMIOExtensionProperty> *)properties error:(NSError **)outError {
    CMIOExtensionProviderProperties *p = [CMIOExtensionProviderProperties providerPropertiesWithDictionary:@{}];
    if ([properties containsObject:CMIOExtensionPropertyProviderManufacturer]) p.manufacturer = @"UniXNU OPD2511";
    return p;
}
- (BOOL)setProviderProperties:(CMIOExtensionProviderProperties *)providerProperties error:(NSError **)outError { return YES; }
@end

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        IcelandProviderSource *src = [[IcelandProviderSource alloc] initWithClientQueue:nil];
        [CMIOExtensionProvider startServiceWithProvider:src.provider];
        CFRunLoopRun();
    }
    return 0;
}
