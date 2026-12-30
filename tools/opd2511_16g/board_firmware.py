"""Assemble verified OPD2511 firmware on the host. This module never opens a device."""
import hashlib
import json
import struct
import subprocess
import sys
from pathlib import Path

import board_io
import build
import dma_map
import metal_scanout as metal
from prepare import BUILD, require

WIFI = ("amss20.bin", "phy_ucode20.elf", "aux_ucode20.elf", "qdss_trace_config_v2.cfg",
        "bdwlan.elf", "regdb.bin")
BT = ("brhbtfw20.tlv", "brhbtnv20.bin")
DSP = {"adsp": (0xa1400000, 0x5000000), "adsp_dtb": (0xa1380000, 0x80000)}
INVENTORY = "09562741e10880206f38c0c8797a4226660dee6d5e41599f897c3f9b85ff3fd4"
HAL = metal.WORK.parent / "board/limited-hal/ShengAudio.driver"
HAL_DEST = "Library/Audio/Plug-Ins/HAL/ShengAudio.driver/Contents/"
HAL_ID = "c4f2167c1a5dd5443e6162f693aee03432a59d60"
HAL_FILES = {
    "Info.plist": "997f97c8b6f30092bad7364827465517ff906f3c9add4475378585d3dbc41fb3",
    "MacOS/ShengAudio": "aa993114aee0b0243dc9ff7adb1ac368981673bc4c9697111a96ede1fae3c8f3",
    "_CodeSignature/CodeResources": "6686de10a28a2fe11b36cbb86dcbacc827cfc4ea116b4dabf1845e5aee629e9b",
}


def records():
    raw = (build.INPUTS / "firmware-OPD2511.json").read_bytes()
    require(hashlib.sha256(raw).hexdigest() == INVENTORY, "firmware inventory changed")
    manifest = json.loads(raw)
    require(manifest["source"] == BUILD, "unexpected ColorOS version")
    rows = {r["dst"].removeprefix("inputs/"): r for r in manifest["files"]}
    require(len(rows) == len(manifest["files"]), "duplicate firmware file")
    return rows


def validate(rows, path, raw):
    require(path in rows and rows[path]["device_bytes"] == len(raw) and
            rows[path]["device_sha256"] == hashlib.sha256(raw).hexdigest(),
            "unexpected OPD2511 firmware: " + path)
    return raw


def load(rows, path):
    src = build.INPUTS / path
    require(path in rows and not src.is_symlink() and src.resolve() == src, "unsafe firmware path")
    return validate(rows, path, src.read_bytes())


def assemble(name, *, limit=None):
    """Rejoin only this tablet's ELF32 MDT segments, preserving all signature bytes."""
    require(name in DSP, "unexpected DSP name")
    base, extent = DSP[name]
    require((base, base+extent) in dma_map.reserved_fdt(), "unreserved DSP")
    if limit is not None:
        extent = min(extent, limit)
    rows = records()
    prefix = "adsp-fw/" + name
    mdt = load(rows, prefix + ".mdt")
    require(mdt[:6] == b"\177ELF\1\1" and struct.unpack_from("<I", mdt, 28)[0] == 52,
            "unexpected ELF header")
    stride, count = struct.unpack_from("<HH", mdt, 42)
    require(stride == 32 and 0 < count <= 64 and 52 + count*stride <= len(mdt), "bad DSP headers")
    pieces = []
    ranges = []
    meta = []
    end = 0
    for i in range(count):
        typ, off, _, addr, size, mem, flags, _ = struct.unpack_from("<8I", mdt, 52+i*32)
        is_hash = (flags & (7 << 24)) == (2 << 24)
        if typ == 1 and not is_hash and mem:
            require(flags & (1 << 27) and size <= mem, "expected relocatable DSP segment")
            ranges.append((addr, addr+mem))
        if size:
            part = load(rows, prefix + f".b{i:02}")
            require(len(part) == size and end <= off <= extent-size, "overlap or oversized DSP piece")
            end = off + size
            pieces.append((off, part))
            if not i or is_hash:
                meta.append(part)
    require(len(meta) == 2 and b"".join(meta) == mdt and pieces[0][0] == 0, "DSP metadata mismatch")
    require(ranges and ((max(b for _, b in ranges)+4095) & ~4095) - min(a for a, _ in ranges) <= extent,
            "DSP outside reserved RAM")
    image = bytearray(end)
    for off, data in pieces:
        image[off:off+len(data)] = data
    return bytes(image)


def board():
    dma_map.reserved_fdt()
    read = board_io.read
    require(read("/soc/wcn786x", "compatible", "s") == "qcom,wcn786x", "wrong radio")
    for bus, base, channels, pins in ((0, 0xa80000, (1, 4, 16), (160, 116, 117)),
                                     (22, 0x1a8c000, (2, 8, 32), (2, 114, 115))):
        controller = read("/aliases", "i2c"+str(bus), "s")
        require(read(controller, "reg") == [base, 0x4000] and read(controller, "status", "s") == "ok",
                "speaker bus mismatch")
        for addr, mask, gpio in zip((0x34, 0x36, 0x37), channels, pins):
            amp = controller + f"/tfa98xx-v6@{addr:x}"
            require(read(amp, "compatible", "s") == "tfa,tfa98xx-v6" and
                    read(amp, "status", "s") == "okay" and read(amp, "reg") == [addr] and
                    read(amp, "channel-config") == [mask] and read(amp, "reset-gpio") == [0x30, gpio, 0],
                    "speaker routing mismatch")


def hal_files():
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", HAL], check=True)
    sig = subprocess.run(["/usr/bin/codesign", "-dvvv", HAL], check=True, capture_output=True, text=True)
    require("CDHash="+HAL_ID in sig.stderr.splitlines(), "unexpected HAL signature")
    out = {}
    for key, sha in HAL_FILES.items():
        file = HAL/"Contents"/key
        data = file.read_bytes()
        require(file.resolve() == file and hashlib.sha256(data).hexdigest() == sha, "unexpected HAL file")
        out[HAL_DEST+key] = (0o755 if key.startswith("MacOS/") else 0o644, data)
    return out


def overlay(base, work, *, radio=False, audio=False):
    """Keep the signed GPU runtime. Only the verified HAL needs an extra trust entry."""
    require((radio or audio) and set(base) == {"GpuAddon", "TrustCache"}, "wrong runtime")
    board()
    rows = records()
    files = metal.unpack(base["GpuAddon"])
    trust = base["TrustCache"]
    metal.check_trust((metal.RUNTIME/"owner-trust.bundle").read_bytes(), trust, cached=True)
    additions = {}
    if radio:
        for folder, source, names in (("wifi/peach", "wifi-fw", WIFI), ("bt", "bt-fw", BT)):
            for name in names:
                additions[f"firmware/{folder}/{name}"] = (0o444, load(rows, f"{source}/{name}"))
    if audio:
        for name in DSP:
            additions["firmware/audio/"+name+".mbn"] = (0o444, assemble(name))
        additions.update(hal_files())
        tool = metal.WORK/"UniXNU/scripts/trust-append-module.py"
        require(build.digest(tool) == "5de6c87ea926e2c9b6eefba8ecf643dec656e693d24aa51d7c06f7fb0e57fa4d",
                "unexpected runtime tool")
        src, dst = work/"metal.trust", work/"audio.trust"
        require(not dst.exists() and not dst.is_symlink(), "fresh workspace required")
        with src.open("xb") as f:
            f.write(trust)
        subprocess.run([sys.executable, "-B", tool, src, dst, HAL_ID], check=True, stdout=subprocess.PIPE)
        updated = dst.read_bytes()
        parts = metal.modules(updated)
        require(parts[:-1] == metal.modules(trust) and parts[-1][:4] == struct.pack("<I", 2)
                and parts[-1][20:] == struct.pack("<I", 1)+bytes.fromhex(HAL_ID)+bytes([2, 0, 0, 0]),
                "invalid audio trust entry")
        trust = updated
    require(not (files.keys() & additions.keys()), "would overwrite existing files")
    files.update(additions)
    addon = metal.pack(files)
    require(metal.unpack(addon) == files, "incorrect firmware archive")
    return {"GpuAddon": addon, "TrustCache": trust}


def driver_sources(pkg):
    """Only modify pinned files in a fresh offline kernel build, never the working image."""
    pins = {
        "audio/IcelandAdspFirmware.c": "447fb1f8cc08b6f5a5fb8d84161bf9dff760ea8b8c9b0bdabf7e7cb6083170ea",
        "audio/IcelandAdspProbe.cpp": "de75625fcb1819b8647b24135e6c40c625f30f232b74c287e106615360e892bd",
        "audio/IcelandAudioProbe.cpp": "7ae8b1a40809e1965e63073d4c02a89952d7ffde423a5c198f9f50a7edb71ab4",
        "wifi/IcelandWifiRuntime.cpp": "34142528b76d5c9f86c1590ef1d7ed78b5d9b448eb847d390e47f49c872c55af",
    }
    for path, digest in pins.items():
        require(build.digest(pkg/path) == digest, "unexpected firmware driver " + path)
    loader, dsp, audio, radio = pins
    sources = {path: (pkg/path).read_text() for path in pins}
    raw = sources[loader]
    # Only regular files with these exact names and lengths on the transient Data volume.
    sizes = {"audio/"+n+".mbn": len(assemble(n)) for n in DSP}
    rows = records()
    sizes.update({"wifi/peach/"+n: len(load(rows, "wifi-fw/"+n)) for n in WIFI})
    files = "".join(f'        {{ "/private/var/ngpu/firmware/{key}", {value}u }},\n'
                    for key, value in sizes.items())
    read = raw[raw.index("int sheng_fw_read(void *handle", raw.index("    *handle = fw;")):]
    read = read[:read.index("    if (fw->modem)")] + """
    if (offset > fw->size || length > fw->size-offset || (!to && length)) return EINVAL;
""" + read[read.index("    vfs_context_t ctx = vfs_context_kernel();"):]
    read = read.replace("    if (fw->modem) IOFree(fw->modem, sizeof(struct iceland_modem_image));\n", "")
    sources[loader] = raw[:raw.index("// Read-only")] + raw[raw.index("#include <sys/"):raw.index('#include "FatVolume.h"')] + """
extern void *IOMalloc(size_t);
extern void IOFree(void *, size_t);
struct iceland_fw_handle { vnode_t vnode; uint64_t size; };
int sheng_fw_read(void *handle, uint64_t offset, void *to, size_t length);
void sheng_fw_close(void *handle);
int sheng_fw_open(const char *path, void **handle, uint64_t *size);
int sheng_fw_open(const char *path, void **handle, uint64_t *size)
{
    static const struct { const char *path; uint64_t bytes; } files[] = {
""" + files + """
    };
    if (!path || !handle || !size) return EINVAL;
    *handle = NULL;
    *size = 0;
    uint64_t expected = 0;
    for (unsigned i = 0; i < sizeof(files)/sizeof(files[0]); ++i) {
        if (!strcmp(path, files[i].path)) { expected = files[i].bytes; break; }
    }
    if (!expected) return ENOENT;
    struct iceland_fw_handle *fw = IOMalloc(sizeof(*fw));
    if (!fw) return ENOMEM;
    fw->vnode = NULLVP;
    fw->size = expected;
    vfs_context_t ctx = vfs_context_kernel();
    int rc = vnode_open(path, FREAD | O_NOFOLLOW, 0, 0, &fw->vnode, ctx);
    if (rc) { IOFree(fw, sizeof(*fw)); return rc; }
    struct vnode_attr va;
    VATTR_INIT(&va);
    VATTR_WANTED(&va, va_data_size);
    rc = vnode_getattr(fw->vnode, &va, ctx);
    if (rc || !vnode_isreg(fw->vnode) || !VATTR_IS_SUPPORTED(&va, va_data_size) ||
        va.va_data_size != expected) {
        sheng_fw_close(fw);
        return rc ? rc : EFTYPE;
    }
    *size = expected;
    *handle = fw;
    return 0;
}

""" + read
    raw = sources[dsp]
    sources[dsp] = raw[:raw.index("int openPair(")] + """
int openFirmware(Image &dtb, Image &adsp, char *path, size_t size) {
    const char *root = "/private/var/ngpu/firmware/audio";
    snprintf(path, size, "%s/adsp_dtb.mbn", root);
    int rc = openImage(dtb, path);
    if (rc) return rc;
    snprintf(path, size, "%s/adsp.mbn", root);
    if ((rc = openImage(adsp, path))) release(dtb);
    return rc;
}

""" + raw[raw.index("void shutdownDsp("):]
    raw = sources[audio]
    start = raw.index("                    // Log factory POR registers")
    end = raw.index("                    if (a->outSamples) memset", start)
    # The first output must be requested by CoreAudio. Never play the factory test signal.
    sources[audio] = raw[:start] + raw[end:]
    sources[radio] = sources[radio].replace("modemraw:image/peach/", "/private/var/ngpu/firmware/wifi/peach/")
    # Do not start DMA, rails or power sequencing until the local runtime files are present.
    for path, fn in ((dsp, "adspWorker"), (audio, "audioWorker"), (radio, "wifiWorker")):
        raw = sources[path]
        if path != radio:
            raw = raw.replace('extern "C" {', 'extern "C" {\nextern volatile int native_gpu_addon_stage;', 1)
        else:
            raw = raw.replace("    while (__atomic_load_n(&native_gpu_addon_stage, __ATOMIC_ACQUIRE) < 1) IOSleep(100);", "")
        marker = "void "+fn+"(void *arg, wait_result_t) {"
        require(raw.count(marker) == 1, "unexpected worker")
        after = marker if path != audio else "    a->glinkCh = sheng_adsp_channel(\"adsp_apps\", 512u, 20u, 1, &cli, a);"
        require(raw.count(after) == 1, "missing worker gate")
        sources[path] = raw.replace(after, after+"""
    for (unsigned poll = 0; poll < 1200 && __atomic_load_n(&native_gpu_addon_stage, __ATOMIC_ACQUIRE) < 1; ++poll)
        IOSleep(100);
    if (__atomic_load_n(&native_gpu_addon_stage, __ATOMIC_ACQUIRE) < 1) {
        thread_terminate(current_thread());
        return;
    }""")
    return sources


def stage(work):
    board()
    package = work/"iceland/package"
    for rel, source in driver_sources(package).items():
        (package/rel).write_text(source)
    buttons = package/"power/IcelandButtonsProbe.cpp"
    hid = work/"UniXNU-sheng/drivers/ShengHidInput/NativeHidInput.cpp"
    require(build.digest(buttons) == "aaa9c2406ec315d10e6ed6d0ca25e94ce5ddda9b5da69520a38757d3272e9b45"
            and build.digest(hid) == "c0964bf7faa0332ce8d6334f2b74a271b269eee14112ae89b4453091604a10f6",
            "unexpected physical input driver")
    code = buttons.read_text().replace("namespace {", '#include "OpdPowerKey.h"\nnamespace {', 1)
    (buttons.parent/"OpdPowerKey.h").write_bytes(Path(__file__).with_name("OpdPowerKey.h").read_bytes())
    code = code.replace("    uint32_t lastMask = 0;", """
    unsigned lockTap = 0;
    (void)PE_parse_boot_argn("oplock", &lockTap, sizeof lockTap);
    OpdPowerKey key{};
    uint64_t threshold = 0;
    nanoseconds_to_absolutetime(350ULL * NSEC_PER_MSEC, &threshold);
    uint32_t lastMask = 0;""")
    code = code.replace("        uint8_t prt = 0;", "        bool sampleOK = false;\n        uint8_t prt = 0;")
    code = code.replace("            rawPower = (prt &", "            sampleOK = true;\n            rawPower = (prt &")
    code = code.replace("        // macOS loginwindow", """
        if (allowSleep && lockTap == 1u)
            mask = (mask & ~kReportPower) | key.report(sampleOK, rawPower, mach_absolute_time(), threshold);
        // macOS loginwindow""")
    buttons.write_text(code)
    keycode = hid.read_text()
    marker = "        unsigned char report[]={2,static_cast<unsigned char>((self->down?1:0)|self->buttons)};"
    require(keycode.count(marker) == 1, "unexpected HID callback")
    # Use the existing keyboard collection. Allocate the release before submitting a press.
    hid.write_text(keycode.replace(marker, """
        if (uintptr_t(mask) & 16u) {
            unsigned char lock[9]={1,0x09,0,0x14}, lift[9]={1};
            IOBufferMemoryDescriptor *press=IOBufferMemoryDescriptor::withBytes(lock,sizeof(lock),kIODirectionNone);
            IOBufferMemoryDescriptor *up=IOBufferMemoryDescriptor::withBytes(lift,sizeof(lift),kIODirectionNone);
            if(press && up) {
                self->submitReport(press);
                if(self->submitReport(up)!=kIOReturnSuccess) self->submitReport(up);
            }
            OSSafeReleaseNULL(press);
            OSSafeReleaseNULL(up);
        }
""" + marker))


def stage_controls(work):
    """Layer the input, panel and radio fixes on the previously verified board sources."""
    from prepare import apply_patch
    files = (
        ("UniXNU-sheng/drivers/ShengHidInput/NativeHidInput.cpp", "timed-lock",
         "4db708b83d4915e1ba85d1b9e4f5d36244e8bb2ec5a968c169e23c331334639c"),
        ("iceland/package/power/IcelandBacklight.cpp", "panel-readback",
         "6594cea39b00ce6da87e5e6f732edc22dbd68e4adfc662a2e76f933cf9171483"),
        ("iceland/package/wifi/IcelandWifiRuntime.cpp", "radio-ready",
         "a19068d649140cc9735da21470f8166185f42d5ab8a60b8d6b6408bb5fa9b7c4"),
    )
    for rel, name, digest in files:
        require(build.digest(work/rel) == digest, "unexpected base for " + name)
        apply_patch(work, "opd2511-16g/" + name + ".patch")
    (work/files[0][0]).with_name("OpdLock.inc").write_bytes(Path(__file__).with_name("OpdLock.inc").read_bytes())


def check_kernel(kernel, mode):
    from prepare import check_memory
    require(mode in board_io.BOARD_MODES and build.digest(kernel) == board_io.kernel_sha(mode),
            "untested peripheral kernel")
    data = kernel.read_bytes()
    require(b"oplock\0" in data and b"modemraw:image/" not in data and
            b"/private/var/ngpu/firmware/audio" in data and b"LIVE PLAYBACK TEST" not in data and
            all(("/private/var/ngpu/firmware/wifi/peach/"+file).encode() in data for file in WIFI),
            "unexpected firmware path")
    board()
    dma_map.audit()
    if mode in board_io.CONTROL_MODES:
        require(all(s in data for s in (b"OPDLockChord", b"_native_gpu_addon_failed", b"_sheng_ethernet_state",
                                        b"initial scan attempt=", b"incomplete addon or network service")),
                "missing input or wireless readiness checks")
    if mode in board_io.DEFERRED:
        require(b"_opd2511_panel_desktop" in data and b"[backlight] preserving firmware state" in data,
                "missing delayed backlight gate")
    if mode in board_io.INTERACTIVE_MODES:
        require(b"gImpersonating" not in data and all(s in data for s in (
            b"[backlight] interactive KTZ8869", b"IcelandBacklight9stepFired", b"_native_touch_seq",
            b"_native_touch_hid_reports", b"_native_touch_ys", b"RAM %.4s+%.3s")),
            "missing interactive brightness controls or survey")
    if mode in board_io.QUEUE_MODES:
        row = b"LOGIN %u/%u SET %u/%u" if mode in board_io.SESSION_RADIO else b"PANEL %u LEVEL %u"
        require(all(s in data for s in (b"_opd_offer_guard", b"_opd2511_queue_poll",
                    b"_opd2511_queue_box", b"ALIVE %u WIN", row)),
                "missing queue observation")
    if mode in board_io.SPLIT_RADIO:
        import radio_memory
        radio_memory.check_local()
        message = b"WIFI %s%s F%u E%d" if mode in board_io.MANUAL_RADIO else b"WIFI %x PAGES %u MISS"
        require(b"OPD2511 three DMA pools ready" in data and message in data,
                "missing disjoint radio buffers or progress counters")
        if mode in board_io.DATA_MODES:
            require(all(s in data for s in (b"OPD2511: reclaimable RAM Data, limit 2048 MiB",
                    b"DATA %u CAP%u OOM%u SW%u FREE%u R%u", b"_opd_ram_peak", b"_opd_ram_cap",
                    b"_opd_ram_oom", b"_opd_ram_reclaim", b"NativeRamBlock7doUnmap")),
                    "missing Data cap, reclaim or allocation counters")
        if mode == "io-reason":
            require(all(s in data for s in (b"RESET XNU PANIC", b"RESET SYSTEM REQUEST",
                    b"RESET GPU STOP", b"TIMER DUE", b"_opd2511_notice",
                    b"DATA%u CAP%u OOM%u FREE%u SW%u E%u")), "wrong reset diagnostics")
        if mode in board_io.PEACH_MODES:
            import native
            import peach
            mapped, _ = native.map_kernel(data, wake=True, system=True)
            peach.check_kernel(kernel, mapped, native.VA)
            require(b"B%u D%x" in data and len(load(records(), "wifi-fw/qdss_trace_config_v2.cfg")) == 6245,
                    "wrong WCN7860 firmware status or configuration")
        if mode in board_io.SESSION_RADIO:
            require(all(s in data for s in (b"Setup Assistant", b"SystemUIServer", b"ControlCenter",
                    b"_native_ram_block_failures", b"_native_ram_block_resident_bytes", b"RET %u P%u R%u W%u")),
                    "missing login or Data counters")
        if mode in board_io.MANUAL_RADIO:
            require(all(s in data for s in (b"or no gesture", b"_opd2511_wifi_preview",
                    b"_opd2511_wifi_tick", b"_opd2511_wifi_row", b"_native_touch_count")),
                    "missing gesture-gated radio or live counters")
        return
    if board_io.dma(mode) is None:
        return
    lo, length = board_io.dma(mode)
    hi = lo+length
    check_memory(json.loads((build.INPUTS/"device-OPD2511-16-512.json").read_text()), [(lo, length)])
    android = json.loads(dma_map.RAM.read_text())
    require(any(a <= lo < hi <= b for a, b in android["system_ram"]) and
            not any(a < hi and b > lo for a, b in android["reserved"] + dma_map.reserved_fdt()) and
            hi <= 0xc5000000, "board DMA overlaps reserved memory")
