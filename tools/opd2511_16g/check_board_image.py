"""Offline readback for the silent OPD2511 panel, key and radio trials."""
import argparse
import hashlib
import json
import lzma
import re
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

import board_firmware as firmware
import board_io
import handoff
import launch
import metal_scanout as metal
import native
import simulate
import storage_read
from prepare import require

SILENT_MODES = tuple(name for name in board_io.BOARD_MODES if not board_io.profile(name)["sound"])


def check_radio():
    read = board_io.read
    wlan = "/soc/qcom,cnss-peach@b0000000"
    pcie = "/soc/pcie@1c00000"
    require(read(wlan, "compatible", "s") == "qcom,cnss-peach" and
            read(wlan, "qcom,wlan-rc-num") == [0] and
            read(pcie, "iommu-map") == [0, 0x6a, 0x1400, 1, 0x100, 0x6a, 0x1401, 1] and
            read(pcie, "reg")[:12] == [0, 0x1c00000, 0, 0x3000, 0, 0x1c06000, 0, 0x2000,
                                       4, 0, 0, 0x10000000] and
            read(pcie, "ranges")[7:14] == [0x2000000, 0, 0x40300000, 0, 0x40300000, 0, 0x3d00000],
            "different radio, PCIe window or stream IDs")
    for node, key, gpio in ((wlan, "wlan-en-gpio", 16), (wlan, "qcom,sw-ctrl-gpio", 18),
                            (wlan, "qcom,wlan-sw-ctrl-gpio", 19), (wlan, "wlan-host-sol-gpio", 204),
                            (wlan, "wlan-dev-sol-gpio", 205), (pcie, "perst-gpio", 102),
                            (pcie, "wake-gpio", 104)):
        require(read(node, key) == [0x30, gpio, 0], "wrong GPIO for "+key)


def arguments(package):
    return json.loads((package/"device/payload.h").read_text().split("#define XNU_ARGS ")[1].splitlines()[0])


def check(mode):
    require(mode in SILENT_MODES, "only silent board profiles")
    launch.validate(adreno=True, performance=mode)
    d = launch.profile(True, False, performance=mode)[0]
    k = d.parent/storage_read.RELATIVE_KERNEL
    firmware.check_kernel(k, mode)
    board_io.inputs(k, mode)
    if mode in board_io.RADIO_MODES:
        check_radio()
    if mode in board_io.SPLIT_RADIO:
        import radio_memory
        for folder in (d/"virtual", d/"device", d.parent/"checkouts/iceland/package/wifi"):
            require((folder/"OpdWifiRanges.h").read_text() == radio_memory.header(), "wrong Wi-Fi regions")
    report = json.loads((d/"report.json").read_text())
    app = (d/"device/esp/EFI/BOOT/BOOTAA64.EFI").read_bytes()
    img = (d/"device/temporary.img").read_bytes()
    require(struct.unpack_from("<8sIIII", img) == (b"ANDROID!",len(app),0,0,1584) and
            img[4096:] == app+bytes(-len(app)%4096) and hashlib.sha256(app).hexdigest() == report["efi"],
            "physical image and EFI mismatch")
    args = arguments(d)
    ref = arguments(launch.PACED_BASE/"gpu-meter")
    require(args == " ".join(board_io.configure(ref.split(), mode)) and
            len(args) < 1024 and app.count(args.encode()+b"\0") == 1 and
            not {"adsp", "audio", "bt", "battery"} & {w.partition("=")[0] for w in args.split()},
            "unverified options")
    dt = (d/"device.adt").read_bytes()
    runtime = (d/"runtime/payload.bin").read_bytes()
    require(handoff.check_smp_tree(dt) == 8 and runtime[:len(dt)] == dt and app.count(dt) == 1
            and (d/"virtual.adt").read_bytes() == simulate.virtual_smp_adt(dt), "wrong hardware handoff")
    hdr = (d/"device/payload.h").read_text()
    if mode in board_io.INTERACTIVE_MODES:
        import dma_map
        require(hdr.splitlines()[-1] == dma_map.survey_define() and report["board_dma"] is None,
                "survey does not match reserved memory")
    sizes = {key: int(x,16) for key,x in re.findall(r"#define (\w+) (0x\w+?)ULL",hdr)}
    sys.path.insert(0,str(native.UDIR/"scripts"))
    from unixnu import ramdisk
    compact = board_io.compression(mode) == "lzma"
    marker = struct.pack("<BIQ", 0x5d, 8<<20, sizes["IMAGE_BYTES"]) if compact else ramdisk.MAGIC
    start = app.index(marker)
    end = start+sizes["PACKED_BYTES"]
    packed = app[start:end]
    require(app.count(marker)==1 and app.index(dt)==(end+15)&~15 and not any(app[end:app.index(dt)])
            and zlib.crc32(packed)==sizes["PACKED_CRC"] and zlib.crc32(dt)==sizes["ADT_CRC"],
            "invalid compressed stream")
    if compact:
        decoder = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE, memlimit=64<<20)
        stream = decoder.decompress(packed, max_length=sizes["IMAGE_BYTES"]+1)
        require(decoder.eof and not decoder.unused_data, "incomplete or trailing LZMA data")
    else:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path/"packed").write_bytes(packed)
            ramdisk.decode(path/"packed", path/"decoded", native.EDK)
            stream = (path/"decoded").read_bytes()
    kernel, pc = native.map_kernel(k.read_bytes(), wake=True, system=True)
    require(len(stream)==sizes["IMAGE_BYTES"] and zlib.crc32(stream)==sizes["IMAGE_CRC"]
            and stream==kernel+bytes(49152)+runtime[32768:] and pc==sizes["ENTRY_PA"], "kernel or runtime changed")
    if mode in board_io.SPLIT_RADIO:
        symbols = subprocess.check_output(["llvm-nm", "--defined-only", k], text=True)
        arena = [int(row.split()[0], 16) for row in symbols.splitlines()
                 if row.endswith(" __ZN12_GLOBAL__N_16gArenaE")]
        require(len(arena) == 1, "missing or ambiguous Wi-Fi arena")
        radio_memory.check_mapped(kernel, arena[0] - native.VA)
        if mode in board_io.PEACH_MODES:
            import peach
            peach.check_kernel(k, stream[:len(kernel)], native.VA)
    table = json.loads((d/"runtime/layout.json").read_text())
    require(table["board_mode"] == mode and table["head_bytes"] == len(stream)+(96 << 20)
            and table["head_bytes"] == report["head"], "wrong memory contract")
    parts = {}
    for record in table["mappings"]:
        name, addr, n = record["name"], record["address"], record["size"]
        require(name not in parts and dt.count(struct.pack("<32sIQQ",name.encode(),16,addr,n)) == 1,
                "wrong mapping "+name)
        part = stream[addr-native.BASE:addr-native.BASE+n]
        require(hashlib.sha256(part).hexdigest()==record["sha256"], "corrupt "+name)
        parts[name]=part
    require(set(parts)=={"TrustCache","PackedRAMDisk","GpuAddon"} and
            parts["PackedRAMDisk"]==(metal.RUNTIME/"data.dbr").read_bytes(), "different Data seed")
    files = metal.unpack(parts["GpuAddon"])
    if mode in board_io.RADIO_MODES:
        import board_wifi
        board_wifi.check(parts)
    else:
        metal.check_trust((metal.RUNTIME/"owner-trust.bundle").read_bytes(), parts["TrustCache"], cached=True)
        metal.check_delta(metal.unpack((metal.RUNTIME/"desktop-addon.bin").read_bytes()),files,cached=True)
    require(not any(key.startswith(("firmware/audio/", "Library/Audio/")) for key in files),
            "unexpected audio file")
    if mode in board_io.DESKTOP_MODES:
        import board_wifi
        require(not any(k.startswith(("firmware/bt/", "firmware/wifi/")) for k in files)
                and not set(files).intersection((board_wifi.EXE, board_wifi.JOB, board_wifi.CONFIG))
                and not {"wifi", "bt"} & {w.partition("=")[0] for w in args.split()},
                "desktop isolation contains a wireless runtime")
    print(mode, report["temporary"], len(img), len(args), report["controls"], "validated")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=SILENT_MODES)
    check(parser.parse_args().profile)
