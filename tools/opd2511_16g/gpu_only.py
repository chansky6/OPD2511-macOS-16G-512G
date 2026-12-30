"""Build a dedicated GPU-only GOP variant in a disposable checkout."""
import hashlib
import json
from pathlib import Path
import subprocess

from prepare import apply_patch, require
from board_io import MODES as IO_MODES


CACHED_MODES = ("gpu-meter", "gpu-cache", *IO_MODES)
CONVERT_MODES = ("gpu-convert", *CACHED_MODES)
PACED_MODES = ("gpu-paced", *CONVERT_MODES)
GPU_MODES = ("gpu-only", *PACED_MODES)


def display(src):
    require(hashlib.sha256(src.encode()).hexdigest() ==
            "b2acb80739e1d92c8f4a863be67b7f88e36c1816f9eb9a24ec7f870a80672b29",
            "unrecognized display source")

    def replace_range(start, end, new):
        nonlocal src
        i = src.index(start)
        src = src[:i] + new + src[src.index(end, i):]

    # Preserve the original surface, rectangle, stride, allocation and GOP checks.
    replace_range("// One byte per positive half bit pattern", "#if defined(NATIVE_LEGACY_MACOS)", '''
extern "C" {
extern volatile uint64_t native_gop_wait_stats[7];
volatile unsigned opd_gpu_waiting = 0, opd_gpu_error = 0;
}
''')
    replace_range("        if(transferred) {\n            if(gopDirectPipeline", "        const OriginalLegacySwapRequest *request=pendingSwapRequest();",
                  "        if(transferred){stat(2);return;}\n")
    replace_range("        // This bounded first-frame transfer", "        if(!surface->metaCast", '''
        if(opd_gpu_error || directOn) return;
        OSObject *surface=nullptr;
        memcpy(&surface,reinterpret_cast<const unsigned char *>(request)+kRequestSurfaces,sizeof(surface));
        if(!surface) return;
''')
    replace_range("        // The diagnostic renderer repaints", "    // Hands the pending head", '''
        if(!nativeFull) return;
        // Keep the same validated head until the compositor starts serving swaps.
        // Retry on vsync, never spin or signal a placeholder frame.
        opd_gpu_waiting=1;
        if(!native_gop_wait_stats[0] || !native_legacy_prepare_scanout()) {
            timedKickDeferred=true;
            return;
        }
        noteSurface(surface,memory);
        if(!native_legacy_gpu_offer(this,memory,sourceStride,width,height,
                                    half?halfOfferFormat():NGP_BGRX8888)) {
            timedKickDeferred=true;
            return;
        }
        timedKickDeferred=false;
        gpuRequest=request;gpuTraceRequest=traceId(request);gpuLength=length;transferred=true;
        native_legacy_swap_stage(1);countFormat(half?7:6);obsPath(half?3:2);
        opd_gpu_waiting=0;
    }
    // Only a successful client completion retires the pending head.
    void finishGpuSwap(int status) {
        const OriginalLegacySwapRequest *request=gpuRequest;
        if(!request)return;
        gpuRequest=nullptr;
        if(status) {
            opd_gpu_error=(unsigned)status;
            transferred=false;
            native_legacy_transfer_observed(kIOReturnNotReady,request,0);
            return;
        }
        native_legacy_transfer_observed(kIOReturnSuccess,request,gpuLength);
        finishTransfer(request,true,mach_absolute_time());
    }
''')
    replace_range("        if(!accepted && reason==2 && !surface && enabled==1)", "        if(accepted){",
                  "        // No scanout stores for empty or scaled layers in this profile.\n")
    src = src.replace("if(width && height &&\n                   native_legacy_rect_in_bounds(srcRect,16384,16384)",
                      "if(width && height && native_legacy_is_full_rect(srcRect,width,height) &&\n"
                      "                   native_legacy_is_full_rect(dstRect,width,height) &&\n"
                      "                   native_legacy_rect_in_bounds(srcRect,16384,16384)")
    src = src.replace("void *shadow=nullptr;uint64_t shadowBytes=0;bool shadowValid=false;",
                      "bool shadowValid=false;")
    src = src.replace("bool gpuRetired=false;", "").replace("gpuRetired=false;", "")
    require("native_legacy_is_full_rect(dstRect,width,height) &&\n                   native_legacy_rect" in src
            and not any(x in src for x in ("native_legacy_copy_pixels(", "native_legacy_fill_pixels(",
                "native_legacy_blit_scaled(", "native_legacy_copy_diff(", "convertHalfRows(",
                "gpuBypass=true", "gpuRetired=true")), "GPU-only display source mismatch")
    return src


def retry_queue(src, *, cancel_guard=False):
    """Retry a deferred offer even if there is no longer a vsync subscriber."""
    for old, new in (
        ("if(!vsyncTimer || vsyncArmed || !vsyncWanted())return;",
         "if(!vsyncTimer || vsyncArmed || (!timedKickDeferred && !vsyncWanted()))return;"),
        ("if(!vsyncWanted()){native_legacy_vsync_observed(2,vsyncHz);return;}", """if(!vsyncWanted()){
            // The queue still owns a real, validated request. Do not notify a vsync
            // client, retire the request or synthesize a frame here.
            native_legacy_vsync_observed(2,vsyncHz);
            if(timedKickDeferred){timedKickDeferred=false;kickSwapQueue();}
            return;
        }"""),
        ("        kicking=false;\n    }\n    void kickOnce()",
         "        kicking=false;\n        if(timedKickDeferred && !transferred)armVsync();\n    }\n    void kickOnce()"),
    ):
        require(src.count(old) == 1, "unexpected display timer")
        src = src.replace(old, new)
    if cancel_guard:
        # Only the primary display sets the pending flag in kickOnce(). The
        # family can discard a deferred request before the GPU accepts it.
        # In-flight GPU work is tracked separately by offers vs completions.
        reset = "gpuRequest=nullptr;transferred=false;pendingSwapTime=0;timedKickDeferred=false;"
        require(src.count(reset) == 1 and src.index(reset) > src.index("bool cancelSwapsAfterTimeout()"),
                "unexpected cancelled swap cleanup")
        src = src.replace(reset, reset + "\n        if(primary)opd_gpu_waiting=0;")
    return src


def stage(work, gop, *, retry=False, cancel_guard=False):
    require(not cancel_guard or retry, "cancellation guard requires queue retry")
    source = gop / "NativeLegacyDisplay.cpp"
    code = display(source.read_text())
    source.write_text(retry_queue(code, cancel_guard=cancel_guard) if retry else code)
    header = Path(__file__).with_name("OpdGpuProgress.h")
    (work / "iceland/package" / header.name).write_bytes(header.read_bytes())
    apply_patch(work / "iceland", "opd2511-16g/gpu-only-watch.patch")


def verify(base, kernel, *, paced=False, retry=False, cancel_guard=False):
    require(not cancel_guard or retry, "cancellation guard requires queue retry")
    driver = kernel.parents[1] / "tree/build/native-legacy-display"
    source = (driver / "NativeLegacyDisplay.cpp").read_text()
    reference = base / "checkouts/UniXNU/drivers/GopFramebuffer"
    expected = display(subprocess.check_output(
        ["git", "-C", reference, "show", "HEAD:NativeLegacyDisplay.cpp"], text=True))
    if retry:
        expected = retry_queue(expected, cancel_guard=cancel_guard)
    for start, stop in (("    void armVsync() {", "    void startVsync() {"),
                        ("    void kickSwapQueue() override {", "    void kickOnce() {"),
                        ("    bool cancelSwapsAfterTimeout() override {", "    // macOS: the family calls this slot")):
        require(source[source.index(start):source.index(stop)] ==
                expected[expected.index(start):expected.index(stop)], "wrong GPU retry policy")
    begin, end = "    void kickOnce() {", "    // Hands the pending head"
    require(source[source.index(begin):source.index(end)] ==
            expected[expected.index(begin):expected.index(end)], "wrong GPU queue")
    report = json.loads((driver / "build-report.json").read_text())
    archive = driver / "libNativeLegacyDisplay.late.a"
    obj = driver / "NativeLegacyDisplay.late.o"
    require(hashlib.sha256(source.encode()).hexdigest() ==
            report["source_sha256"]["build/native-legacy-display/NativeLegacyDisplay.cpp"]
            and hashlib.sha256(archive.read_bytes()).hexdigest() == report["archive_sha256"]
            and hashlib.sha256(obj.read_bytes()).hexdigest() == report["late_object_sha256"]
            and subprocess.check_output(["llvm-ar", "p", archive, obj.name]) == obj.read_bytes(),
            "GPU-only source or linked display archive mismatch")
    imports = subprocess.check_output(["llvm-nm", "-u", obj], text=True)
    require("_native_legacy_gpu_offer" in imports and "_native_legacy_copy_timing_observed" not in imports
            and "_native_legacy_gpu_fallback_observed" not in imports, "unexpected CPU copy or fallback")
    raw = kernel.read_bytes()
    require((b"GPU STOP %x" in raw) == paced and (b"_opd2511_gpu_stop_screen" in raw) == paced,
            "wrong GPU stop screen")
    require(all(x in raw for x in (b"GPU ONLY STOP", b"_opd_gpu_waiting", b"_opd_gpu_error",
                                   b"_native_gop_wait_stats", b"_native_legacy_gpu_offer"))
            and b"_opd2511_input_frame" not in raw, "GPU-only kernel mismatch")
