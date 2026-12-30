"""Build and read back a partition-independent SHNGROOT v1 image on the Mac."""
import argparse
import hashlib
import json
import os
import plistlib
import shutil
import struct
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

import build
from prepare import ROOT, require

MIB = 1 << 20
CHUNK = 8 * MIB
BLOCK = 4096
OUT = ROOT / "out/opd2511-install"
IPSW = ROOT / "inputs/ipsw/26C5035r"
PROFILE = (ROOT / "out/opd2511-bsd-check/checkouts/UniXNU/profiles/os"
           / "macos-27.3-26C5035r/profile.toml")
DATA_UUID = "0D5A03BA-A045-4978-B6C0-F38FEBD8EC96"
RUNTIME_SUMS = "499a8afe82c71a76ac6ed5100c8eefc64c0c3b64a67f2b6b5b6664a034ad1d17"


@dataclass(frozen=True)
class Volume:
    name: str
    path: Path
    uuid: str
    sha256: str
    sha384: str


def local_volumes():
    profile = tomllib.loads(PROFILE.read_text())
    pins = profile["root"]
    with (IPSW / "BuildManifest.plist").open("rb") as f:
        apple = plistlib.load(f)
    require(apple["ProductBuildVersion"] == profile["ipsw"]["build"] == "26C5035r", "wrong IPSW")
    manifests = [i["Manifest"] for i in apple["BuildIdentities"]
                 if i["Info"]["DeviceClass"] == "k114cap"]
    volumes = []
    for item in profile["userdata"]["windows"]:
        name, component = item["name"], item["component"]
        identities = {(m[component]["Info"]["Path"], m[component]["Digest"]) for m in manifests}
        require(len(identities) == 1, "missing or inconsistent k114cap identity")
        filename, digest = identities.pop()
        require(Path(filename).name == filename, "expected plain filename")
        path = (OUT / "volumes" / filename.removesuffix(".aea")
                if filename.endswith(".aea") else IPSW / filename)
        volumes.append(Volume(name, path, pins[name.lower() + "_volume_uuid"],
                              pins[name.lower() + "_image_sha256"], digest.hex()))
    return volumes


def volume_ids(chunk):
    # Only accept block-aligned APFS volume superblocks in these pinned raw images.
    return {UUID(bytes=chunk[i+240:i+256]) for i in range(0, len(chunk), BLOCK)
            if chunk[i+32:i+36] == b"APSB"}


def layout(volumes):
    require([v.name for v in volumes] == ["OS", "SystemOS", "App"], "wrong volume order")
    cursor = MIB
    header = bytearray(BLOCK)
    entries = []
    for i, vol in enumerate(volumes):
        require(vol.path.is_file(), f"missing disk {vol.name}")
        size = vol.path.stat().st_size
        require(size > 0 and size % BLOCK == 0, "invalid disk length")
        struct.pack_into("<32sQQII32s40s", header, 24 + 128*i, vol.name.encode(),
                         cursor, size, 512, 1, bytes.fromhex(vol.sha256), bytes(40))
        entries.append(dict(name=vol.name, offset=cursor, size=size, uuid=vol.uuid,
                            sha256=vol.sha256, sha384=vol.sha384))
        cursor += (size + MIB - 1) // MIB * MIB
    struct.pack_into("<8sIIQ", header, 0, b"SHNGROOT", 1, 3, cursor)
    header[4064:] = hashlib.sha256(header[:4064]).digest()
    return header, entries, cursor


def verify(image, volumes):
    """Re-read every output byte including the alignments between windows."""
    header, entries, size = layout(volumes)
    require(image.is_file() and image.stat().st_size == size, "wrong image size")
    digest = hashlib.sha256()
    with image.open("rb") as f:
        require(f.read(BLOCK) == header, "invalid SHNGROOT header")
        digest.update(header)
        for entry in entries:
            gap = entry["offset"] - f.tell()
            require(f.read(gap) == bytes(gap), "nonzero padding")
            digest.update(bytes(gap))
            part = hashlib.sha256()
            apple = hashlib.sha384()
            identities = set()
            remaining = entry["size"]
            while remaining:
                data = f.read(min(CHUNK, remaining))
                require(len(data) == min(CHUNK, remaining), "truncated disk")
                if remaining == entry["size"]:
                    require(struct.unpack_from("<4sIQ", data, 32) ==
                            (b"NXSB", BLOCK, remaining // BLOCK), "APFS geometry")
                identities.update(volume_ids(data))
                digest.update(data)
                part.update(data)
                apple.update(data)
                remaining -= len(data)
            require(part.hexdigest() == entry["sha256"], "bad " + entry["name"] + " digest")
            require(apple.hexdigest() == entry["sha384"], "IPSW digest mismatch")
            require(identities == {UUID(entry["uuid"])}, "APFS UUID mismatch")
        pad = f.read()
        require(pad == bytes(len(pad)), "nonzero trailing padding")
        digest.update(pad)
    return dict(image_bytes=size, image_sha256=digest.hexdigest(), windows=entries,
                manifest_sha256=hashlib.sha256(header).hexdigest(),
                write_target=None, flash_ready=False)


def assemble(volumes, destination):
    """Publish only a verified new directory. Never open an existing output for writing."""
    require(not os.path.lexists(destination), "output already exists")
    header, entries, size = layout(volumes)
    require(shutil.disk_usage(destination.parent).free >= size + (1 << 30), "disk space")
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        bundle = Path(tmp) / "bundle"
        bundle.mkdir(mode=0o700)
        image = bundle / "root.img"
        with image.open("xb") as out:
            out.write(header)
            for volume, entry in zip(volumes, entries):
                out.seek(entry["offset"])
                with volume.path.open("rb") as f:
                    shutil.copyfileobj(f, out, CHUNK)
                require(out.tell() == entry["offset"] + entry["size"], "disk changed size")
            out.truncate(size)
            out.flush()
            os.fsync(out.fileno())
        report = verify(image, volumes)
        (bundle / "root.json").write_text(json.dumps(report, indent=2) + "\n")
        bundle.rename(destination)
    return report


def check_seed(seed):
    # Same extent rules as drivers/RamBlock/SparseDisk.h, without expanding 64 GiB.
    magic, version, page, size, count = struct.unpack_from("<8sIIQQ", seed)
    require((magic, version, page, size) == (b"DBRDISK1", 1, BLOCK, 64 << 30)
            and 0 < count <= 65536, "unexpected Data seed")
    cursor = 32 + 16 * count
    end = 0
    for i in range(count):
        at, length = struct.unpack_from("<QQ", seed, 32 + i*16)
        require(end <= at < at + length <= size and (at | length) % BLOCK == 0
                and cursor + length <= len(seed), "bad sparse extent")
        if not i:
            require(at == 0 and struct.unpack_from("<4sIQ", seed, cursor+32)
                    == (b"NXSB", BLOCK, size // BLOCK), "bad Data container")
        end = at + length
        cursor += length
    require(cursor == len(seed) and volume_ids(seed[32+16*count:]) == {UUID(DATA_UUID)},
            "Data UUID or size mismatch")
    return size


def runtime():
    base = ROOT / "inputs/phase7-runtime"
    sums = base / "SHA256SUMS.txt"
    require(build.digest(sums) == RUNTIME_SUMS, "wrong runtime artifact")
    hashes = {file: sha for sha, file in (row.split("  ") for row in sums.read_text().splitlines())}
    require(len(hashes) == 23 and all(build.digest(base / k) == v for k,v in hashes.items()),
            "runtime checksum mismatch")
    request = json.loads((base / "request.json").read_text())
    require((request["build"], request["page_size"], request["data_gib"]) ==
            ("26C5035r", BLOCK, 64), "runtime profile mismatch")
    refs = json.loads((base / "inputs.json").read_text())
    require(refs["data_volume_uuid"] == DATA_UUID, "wrong runtime UUID")
    for key, name in (("data_ramdisk", "data.dbr"), ("gpu_addon", "desktop-addon.bin"),
                      ("trust_cache", "owner-trust.bundle")):
        row = refs["inputs"][key]
        require(Path(row["path"]).name == name and row["sha256"] == hashes[name], name)
    size = check_seed((base / "data.dbr").read_bytes())
    pages = size // BLOCK
    overlay = (1 + (pages + 32767)//32768 + pages) * BLOCK
    gpu = (base / "desktop-addon.bin").read_bytes()
    magic, files, reserved, total = struct.unpack_from("<8sIIQ", gpu)
    require(magic == b"NGPUADD2" and files and not reserved and total == len(gpu), "bad addon")
    trust = (base / "owner-trust.bundle").read_bytes()
    n, *offsets = struct.unpack_from("<5I", trust)
    require(n == 4 and offsets[0] == 20 and len(request["trust_modules"]) == 3, "trust bundle")
    for i, (a, b) in enumerate(zip(offsets, offsets[1:] + [len(trust)])):
        ver, _, entries = struct.unpack_from("<I16sI", trust, a)
        require(ver == 2 and entries and b-a == 24+24*entries, "trust module")
        if i < 3:
            original = IPSW / Path(request["trust_modules"][i]).name
            require(trust[a:b] in original.read_bytes(), "trust module mismatch")
    return dict(checked=len(hashes), data_bytes=size, data_uuid=DATA_UUID,
                seed_sha256=hashes["data.dbr"], overlay_bytes=overlay,
                addon_files=files, trust_modules=n, device_tested=False)


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["build", "verify"])
    args = parser.parse_args()
    storage = build.check_profile()
    require(storage["write_target"] is None and not storage["flash_ready"], "storage profile")
    runtime_info = runtime()
    volumes = local_volumes()
    folder = OUT / "shngroot"
    if args.action == "build":
        report = assemble(volumes, folder)
    else:
        report = verify(folder / "root.img", volumes)
        require(report == json.loads((folder / "root.json").read_text()), "report mismatch")
    minimum = report["image_bytes"] + runtime_info["overlay_bytes"]
    require(minimum <= 96 << 30, "root and overlay exceed proposed capacity")
    print(json.dumps(dict(root=report, runtime=runtime_info, required_bytes=minimum,
                          stock_storage=storage), indent=2))
