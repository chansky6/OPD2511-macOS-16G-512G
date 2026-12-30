"""Stage the pinned native macOS supplicant with the local Peach files in the volatile Data overlay."""
import json
import os
from pathlib import Path
import plistlib
import struct
import subprocess
import sys

import board_firmware as fw
import build
import metal_scanout as metal
from prepare import ROOT, require

DRIVER = ROOT/"out/opd2511-storage-read/system-board/checkouts/UniXNU-sheng/drivers/Ath12kWifi"
PRODUCT = metal.WORK.parent/"board/wireless/unixnu-wpa_supplicant"
DIGEST = "7748bd420b771f7044b43494311940a9903397a227c02240e30c627ec0ca9a1f"
CDHASH = "4f65f8389aeedc046ce4c1d32770b4a62ecb6f1a"
ID = "org.unixnu.wifi.supplicant"
EXE = "bin/unixnu-wpa_supplicant"
CONFIG = "etc/wifi/wpa_supplicant.conf"
JOB = "Library/LaunchDaemons/"+ID+".plist"
PREFIX = "/private/var/ngpu/"


def build_client():
    """Build in the board's disposable checkout against verified local inputs only."""
    require(not PRODUCT.parent.exists(), "preserve existing Wi-Fi client")
    git = ["git", "-C", DRIVER]
    require(subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip() ==
            "61c3fac122ccfdc54c4adc70eae93c545918928c", "wrong Ath12kWifi")
    subprocess.run([*git, "diff", "--exit-code", "HEAD", "--", "src", "userspace", "tools", "include"], check=True)
    deps = DRIVER/"deps"
    cache = ROOT.parent/"pad5mac/work/checkouts/UniXNU-sheng/drivers/Ath12kWifi/deps"
    deps.mkdir(exist_ok=True)
    for name in ("linux", "freebsd", "wpa_supplicant-2.12", "wpa_supplicant-2.12.tar.gz"):
        src = cache/name
        require(src.exists(), "missing input "+name)
        if not (deps/name).exists():
            (deps/name).symlink_to(src)
    env = dict(os.environ, GIT_ALLOW_PROTOCOL="file", PYTHONDONTWRITEBYTECODE="1")
    subprocess.run([sys.executable,"-B",DRIVER/"tools/build-supplicant.py","--target","macos"], env=env, check=True)
    out = DRIVER/"out/wpa-macos"
    report = json.loads((out/"report.json").read_text())
    require(report["target"]=="macos" and report["built"] and report["authentication_algorithms_modified"] is False
            and report["binary_sha256"]==build.digest(out/"bin/wpa_supplicant"), "unexpected client")
    PRODUCT.parent.mkdir(mode=0o700, parents=True)
    entitlements = PRODUCT.parent/"empty.plist"
    entitlements.write_bytes(plistlib.dumps({}))
    subprocess.run(["xcrun", "strip", "-S", "-x", "-o", PRODUCT, out/"bin/wpa_supplicant"], check=True)
    subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", "--pagesize", "4096", "--identifier",
                    ID, "--entitlements", entitlements, PRODUCT], check=True)
    files()


def files():
    require(PRODUCT.resolve() == PRODUCT and build.digest(PRODUCT) == DIGEST, "unexpected wireless executable")
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", PRODUCT], check=True)
    info = subprocess.run(["/usr/bin/codesign", "-dvvv", PRODUCT], check=True, text=True, capture_output=True)
    require({"CDHash="+CDHASH, "Identifier="+ID, "Format=Mach-O thin (arm64e)"} <= set(info.stderr.splitlines()),
            "unexpected network service signature")
    job = dict(Label=ID, ProgramArguments=[PREFIX+EXE, "-Dsheng", "-ien0", "-c"+PREFIX+CONFIG, "-q", "-s"],
               RunAtLoad=True, KeepAlive=True, ThrottleInterval=3, UserName="root", Umask=0o77, ProcessType="Interactive")
    parts = {EXE: (0o755, PRODUCT.read_bytes()), CONFIG: (0o600, b"ap_scan=1\n"),
             JOB: (0o644, plistlib.dumps(job))}
    records = fw.records()
    for name in fw.WIFI:
        parts["firmware/wifi/peach/"+name] = (0o444, fw.load(records, "wifi-fw/"+name))
    return parts


def check(parts):
    trust = metal.modules(parts["TrustCache"])
    require(len(trust)>1 and trust[-1][:4] == struct.pack("<I",2) and
            trust[-1][20:] == struct.pack("<I",1)+bytes.fromhex(CDHASH)+bytes([2,0,0,0]),
            "unexpected Wi-Fi trust entry")
    require(trust[:-2] == metal.modules((metal.RUNTIME/"owner-trust.bundle").read_bytes()) and
            trust[-2][:4] == struct.pack("<I",2) and trust[-2][20:] ==
            struct.pack("<I",1)+bytes.fromhex(metal.CACHED_CDHASH)+bytes([2,0,0,0]), "wrong GPU trust")
    addon = metal.unpack(parts["GpuAddon"])
    for path, item in files().items():
        require(addon.pop(path, None)==item, "missing or altered wireless file "+path)
    metal.check_delta(metal.unpack((metal.RUNTIME/"desktop-addon.bin").read_bytes()),addon,cached=True)


def overlay(base, work):
    metal.check_trust((metal.RUNTIME/"owner-trust.bundle").read_bytes(),base["TrustCache"],cached=True)
    original = metal.unpack(base["GpuAddon"])
    extras = files()
    require(not extras.keys() & original.keys(), "wireless files already present")
    tool = metal.WORK/"UniXNU/scripts/trust-append-module.py"
    require(build.digest(tool) == "5de6c87ea926e2c9b6eefba8ecf643dec656e693d24aa51d7c06f7fb0e57fa4d",
            "unexpected owner trust builder")
    src, dst = work/"gpu.trust", work/"wifi.trust"
    require(not os.path.lexists(dst), "use a fresh staging directory")
    with src.open("xb") as f:
        f.write(base["TrustCache"])
    subprocess.run([sys.executable, "-B", tool, src, dst, CDHASH], check=True, stdout=subprocess.PIPE)
    result = {"GpuAddon":metal.pack(original|extras), "TrustCache":dst.read_bytes()}
    require(metal.modules(result["TrustCache"])[:-1]==metal.modules(base["TrustCache"]), "trust modules changed")
    check(result)
    return result


if __name__ == "__main__":
    os.umask(0o077)
    build_client()
