"""Build and verify the OPD2511 NativeMetalV2 overlay. The stock runtime stays read-only."""
import hashlib
import io
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import tarfile
import zlib

import build
import root_image
from prepare import ROOT, require

RUNTIME = build.INPUTS / "phase7-runtime"
WORK = ROOT / "out/opd2511-install/evidence/screen/performance/scanout-repro"
BUNDLE = WORK / "bundle/NativeAdrenoMetal.bundle"
PREFIX = "GPUBundles/NativeAdrenoMetal.bundle/Contents/"
CACHE = PREFIX + "Resources/air-cache/"
EXE = "MacOS/NativeAdrenoMetal"
PLUGIN_SHA = "59ee919c3beecf6dd55b378b75ada1d00ed090541aa41c4d904bb687ef70c093"
EXPECTED = {
    EXE: PLUGIN_SHA,
    "Resources/gpu-build.json": "4217d8bf30d5731cd7291e6c3dccc676d0a648ea4377eb2574399ee5b46436ad",
    "_CodeSignature/CodeResources": "9b2240ed70003e2b3772bae3fac887b4346baf9c2c4e817906ae55cb52d5b4db",
}
CDHASH = "c7205da26685c07cf636a1e14c045349c8c483b1"


CACHED_SHA = "d638ebbf7ec26ab0d7fbf2f5422e7df73368bc586f4dc60344104cefd02476aa"
CACHED_CDHASH = "2bbec9ef8b7113c5ee4f4820791ac0a535329cf4"
CACHED_EXPECTED = {
    EXE: CACHED_SHA,
    "Resources/gpu-build.json": "a9d04cbe04317d85edbda5874d1cdb89389e49475eab1add0dde01b444f39b24",
    "_CodeSignature/CodeResources": "28eaa3a64a124cab8f9223c78f0cf92ff3435615e440653be0bba730080d69f0",
}


def unpack(raw):
    require(len(raw) >= 24, "short GPU addon header")
    magic, n, flags, size = struct.unpack_from("<8sIIQ", raw)
    require(magic == b"NGPUADD2" and size == len(raw) and not flags, "wrong addon header")
    offset = 24
    files = {}
    for _ in range(n):
        require(offset + 24 <= size, "truncated GPU entry")
        length, mode, count, zsize = struct.unpack_from("<IIQQ", raw, offset)
        offset += 24
        end = offset + length
        require(1 < length <= 160 and end <= size and not raw[end-1], "invalid GPU name")
        name = raw[offset:end-1].decode()
        require(not name.startswith("/") and ".." not in name.split("/") and
                "\0" not in name and name not in files, "unsafe or duplicate GPU name")
        offset = (end + 7) & ~7
        require(count <= (48 if name == "firmware/audio/adsp.mbn" else 32) << 20 and offset + zsize <= size, "bad GPU file size")
        d = zlib.decompressobj()
        content = d.decompress(raw[offset:offset+zsize], count+1)
        require(d.eof and not d.unused_data and len(content) == count, "invalid GPU data")
        files[name] = (mode, content)
        offset = (offset + zsize + 7) & ~7
    require(offset == size, "extra GPU data")
    return files


def pack(files):
    raw = bytearray(24)
    for path, (mode, content) in files.items():
        name = path.encode() + b"\0"
        # Audio is compressed by the outer EFI LZMA stream. Preserve the zlib framing
        # expected by XNU without compressing the large ELF twice.
        compressed = zlib.compress(content, 0 if path.startswith("firmware/audio/") else 9)
        raw.extend(struct.pack("<IIQQ", len(name), mode, len(content), len(compressed)))
        for part in (name, compressed):
            raw.extend(part)
            raw.extend(bytes(-len(part) % 8))
    struct.pack_into("<8sIIQ", raw, 0, b"NGPUADD2", len(files), 0, len(raw))
    return bytes(raw)


def export_cache(target):
    """Reuse the exact desktop shader cache with build-native-metal-plugin.py --air-cache-tar."""
    root_image.runtime()
    files = unpack((RUNTIME / "desktop-addon.bin").read_bytes())
    with tarfile.open(target, "x") as archive:
        for path, (_, content) in files.items():
            if path.startswith(CACHE):
                name = path[len(CACHE):]
                require(name.endswith(".nmir3") and not name.startswith("/"), "unexpected shader file")
                entry = tarfile.TarInfo(name)
                entry.size = len(content)
                archive.addfile(entry, io.BytesIO(content))
        require(len(archive.members) == 996, "incomplete desktop shader cache")


def check_delta(original, updated, *, cached=False):
    hashes = CACHED_EXPECTED if cached else EXPECTED
    require(original.keys() == updated.keys(), "addon file list changed")
    changed = {key for key in original if original[key] != updated[key]}
    require(changed == {PREFIX + rel for rel in hashes}, "unexpected addon changes")
    for rel, digest in hashes.items():
        mode, body = updated[PREFIX+rel]
        require(mode == original[PREFIX+rel][0] and hashlib.sha256(body).hexdigest() == digest,
                "unexpected GPU overlay: " + rel)
    binary = updated[PREFIX+EXE][1]
    require(struct.unpack_from("<4I", binary) == (0xfeedfacf, 0x100000c, 0x80000002, 8)
            and all(tag in binary for tag in (b"opd_scanout_half", b"opd_scanout_bgra",
                                              b"nm-gop-scanout", b"ca-triple-buffer=1",
                                              b"ca-free-wakeup=1", b"fb-gpu")), "wrong GPU client")
    if cached:
        require(b"opd_meter" in binary and b"opgm" in binary, "missing GPU meter")
    meta = json.loads(updated[PREFIX+"Resources/gpu-build.json"][1])
    require(meta["target"] == "macos27" and meta["page_size"] == 4096 and meta["air_cache_entries"] == 996
            and meta["driver_rev"] == "7b8620cbd28a257d87d67d1ce3298dd4ad7f8911"
            and meta["mesa_compiler_commit"] == "85fda3b36405bcaea8bffc64aa4f2651dc90770d",
            "mismatched NativeMetal build")


def modules(data):
    n, = struct.unpack_from("<I", data)
    require(0 < n <= 128, "invalid trust module count")
    offsets = list(struct.unpack_from(f"<{n}I", data, 4)) + [len(data)]
    require(offsets[0] == 4 + 4*n and all(a+24 <= b for a, b in zip(offsets, offsets[1:])),
            "bad trust module boundaries")
    return [data[a:b] for a, b in zip(offsets, offsets[1:])]


def check_trust(original, updated, *, cached=False):
    parts = modules(updated)
    require(parts[:-1] == modules(original), "existing trust modules changed")
    last = parts[-1]
    require(last[:4] == struct.pack("<I", 2) and
            last[20:] == struct.pack("<I", 1) + bytes.fromhex(CACHED_CDHASH if cached else CDHASH) + bytes([2, 0, 0, 0]),
            "wrong driver trust entry")


def runtime_parts(work, *, cached=False):
    bundle = WORK / "cache-bundle/NativeAdrenoMetal.bundle" if cached else BUNDLE
    cdhash = CACHED_CDHASH if cached else CDHASH
    root_image.runtime()
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", bundle], check=True)
    signature = subprocess.run(["/usr/bin/codesign", "--display", "-vvv", bundle],
                               capture_output=True, text=True, check=True).stderr
    require(re.search(r"^CDHash=" + cdhash + "$", signature, re.M), "wrong plugin signature")
    original = unpack((RUNTIME / "desktop-addon.bin").read_bytes())
    contents = bundle / "Contents"
    bundled = {PREFIX + file.relative_to(contents).as_posix(): file.read_bytes()
               for file in contents.rglob("*") if file.is_file() and not file.is_symlink()}
    require(bundled.keys() == {k for k in original if k.startswith(PREFIX)}, "incomplete bundle")
    files = dict(original)
    for name, data in bundled.items():
        files[name] = (original[name][0], data)
    addon = pack(files)
    check_delta(original, unpack(addon), cached=cached)
    # Use the same owner module builder as the project's boot runtime.
    tool = WORK / "UniXNU/scripts/trust-append-module.py"
    require(build.digest(tool) == "5de6c87ea926e2c9b6eefba8ecf643dec656e693d24aa51d7c06f7fb0e57fa4d",
            "unexpected runtime tool")
    src = RUNTIME / "owner-trust.bundle"
    dst = work / "owner-trust.bundle"
    require(not dst.exists() and not dst.is_symlink(), "expected fresh staging directory")
    subprocess.run([sys.executable, "-B", tool, src, dst, cdhash], check=True, stdout=subprocess.PIPE)
    updated = dst.read_bytes()
    check_trust(src.read_bytes(), updated, cached=cached)
    return {"GpuAddon": addon, "TrustCache": updated}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: metal_scanout.py NEW_CACHE.tar")
    export_cache(Path(sys.argv[1]))
