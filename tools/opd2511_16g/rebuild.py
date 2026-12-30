"""Reconstruct clean source trees from local Git objects. Only writes under a fresh output."""
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import firmware
import prepare
from prepare import ROOT, require

REVISIONS = {
    "uefi": "85b8a990a15efc904090d615d40ceeb607f965fd",
    "DarwinBoot": "f4fda8138f421dad6c85c7911505c74f37c83478",
    "edk2": "ad3f405e2391e4a9cde3756738e56e4c8f56855b",
    "UniXNU": "5bb44887521c316c5a902a720c4595838be56db2",
    "UniXNU-sheng": "632d260efe314b07a481d260367b4d4984a2c4b2",
    "iceland": "4600ec2a65bd16abdb7c97958afa62559ac1cc14",
    "IONetworkingFamily-188": "bb910e2b458939f6b1f53c0fa6907f258b431ea4",
}
TARGET = Path("out/iceland/macos-27.3-26C5035r/iceland_macos")
KERNELCACHE = "d1003b5143ffd88439b4d45b6017f587171cfe6855660bed05370a2ea5db9fe9"


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()


def checkout(repo, dst, rev, modules=()):
    """Copy committed sources only, including exact gitlinks for selected submodules."""
    require((repo / ".git").exists(), f"missing local repository {repo}")
    subprocess.run(["git", "clone", "-q", "--no-hardlinks", "--no-checkout",
                    "--no-recurse-submodules", repo, dst], check=True)
    git(dst, "checkout", "-q", "--detach", rev)
    require(git(dst, "rev-parse", "HEAD") == rev, "unexpected commit " + dst.name)
    if modules is None:
        modules = [row.split("\t", 1)[1] for row in git(dst, "ls-tree", "-r", "HEAD").splitlines()
                   if row.startswith("160000 ")]
    for name in modules:
        checkout(repo / name, dst / name, git(dst, "rev-parse", "HEAD:" + name))


def ensure_tools(cache):
    edk = cache / "refs/edk2"
    require(git(edk, "rev-parse", "HEAD") == REVISIONS["edk2"]
            and not git(edk, "diff", "--name-only", "HEAD"), "unexpected EDK II source")
    for path in ("clt-bin/xcrun", "host-bin/iig", "host-bin/python3",
                 "refs/edk2/BaseTools/Source/C/bin/GenFv"):
        require(os.access(cache / path, os.X_OK), f"missing tool {path}")
    wifi = cache / "ath12k-wifi-macos27"
    objects = {p.name: digest(p) for p in wifi.glob("*.o")}
    require(hashlib.sha256(json.dumps(objects, sort_keys=True).encode()).hexdigest() ==
            "8e7ecdd889d2ee7e53919f6d2064d62b84ea49f875b91ce8c8d7840663e8412c",
            "Ath12kWifi objects do not match the 61c3fac build")
    return edk


def stage(out, sources, cache):
    edk = ensure_tools(cache)
    work = out / "checkouts"
    work.mkdir()
    inputs = ROOT / "inputs"
    cfg = prepare.stage_board(inputs, work)
    checkout(sources / "uefi", work / "uefi", REVISIONS["uefi"], cfg["firmware"]["submodules"])
    firmware.stage_platform(inputs, work / "uefi")
    checkout(cache / "UniXNU-sheng", work / "UniXNU-sheng", REVISIONS["UniXNU-sheng"],
             ["drivers/" + x for x in ("Ath12kWifi", "QcaBluetooth", "QcomDwc3", "ShengHidInput")])
    base = sources / "UniXNU"
    unixnu = work / "UniXNU"
    checkout(base, unixnu, REVISIONS["UniXNU"], modules=None)
    require(git(unixnu / "drivers/DarwinBoot", "rev-parse", "HEAD") == REVISIONS["DarwinBoot"],
            "unexpected DarwinBoot revision")
    prepare.apply_patch(unixnu, "opd2511-16g/clt.patch")
    shutil.copytree(ROOT / "UniXNU-sm8850-common", work / "UniXNU-sm8850-common")
    (work / "iceland/local.toml").write_text(
        '[[source]]\nkind = "refer"\nname = "edk2"\nlocal = ' + json.dumps(str(edk)) + '\n')
    shutil.copytree(inputs / "touch-fw", out / "inputs/touch-fw")
    shutil.copytree(base / "out/feeds", unixnu / "out/feeds", symlinks=True)
    ipsw = Path("out/ipsw/26C5035r")
    shutil.copytree(base / ipsw, unixnu / ipsw)
    require(digest(unixnu / ipsw / "kernelcache.decompressed") == KERNELCACHE, "wrong kernelcache")

    # Use cached public Apple headers, retaining the upstream Git blob verification.
    original = base / TARGET / "tree/.cache"
    headers = unixnu / TARGET / "tree/.cache/sources"
    headers.mkdir(parents=True)
    network = "IONetworkingFamily-188"
    checkout(original / network, headers.parent / network, REVISIONS[network])
    for name, subdir in (("driverkit-12377.121.6", "iokit/DriverKit"),
                         ("driverkit-crypto-12377.121.6", "iokit/DriverKit/crypto"),
                         ("trustcache-8796.101.5", "EXTERNAL_HEADERS/TrustCache")):
        index = "xnu-" + name + ".json"
        entries = json.loads((original / "sources" / index).read_text())
        for entry in entries:
            entry["download_url"] = (original / "xnu-work" / subdir / entry["name"]).as_uri()
        (headers / index).write_text(json.dumps(entries))

    clang = out / "toolchain"
    clang.mkdir()
    for tool in ("clang", "lld-link", "llvm-lib", "llvm-rc"):
        target = shutil.which(tool)
        require(target, "missing " + tool)
        (clang / tool).symlink_to(target)
    return work, edk, clang


def compile_kernel(work, cache, edk, *, peach_radio=False):
    wifi = cache / "ath12k-wifi-macos27"
    if peach_radio:
        import peach
        wifi = peach.stage(work, cache)
    repo = work / "UniXNU"
    sdk = subprocess.check_output(["/usr/bin/xcrun", "--sdk", "macosx", "--show-sdk-path"],
                                  text=True).strip()
    libexec = subprocess.check_output(["xcode-select", "-p"], text=True).strip() + "/usr/libexec"
    env = dict(os.environ, PATH=f"{cache}/clt-bin:{libexec}:" + os.environ["PATH"],
               ICELAND_MACOS_SDK=sdk, XNU_SDKROOT=sdk, PLATFORM="iPhoneOS",
               ICELAND_GPU_FW_DIR=str(ROOT / "inputs/gpu-fw"),
               ICELAND_ATH12K_OBJS_DIR=str(wifi),
               UNIXNU_EDK2=str(edk), UNIXNU_UEFI=str(work / "uefi"),
               IIG=str(cache / "host-bin/iig"), MIGCOM=libexec + "/migcom",
               PAD5_CLT="1", TIGHTBEAMC="tightbeamc-not-supported", BUILD_DSYM="0",
               UNIXNU_KERNELCACHE=str(repo / "out/ipsw/26C5035r/kernelcache.decompressed"),
               GIT_CEILING_DIRECTORIES=str(work), LOCAL_OUT=str(repo / TARGET))
    log = work / "kernel.log"
    with log.open("w") as output:
        for command in ("defconfig", "tree", "kernel"):
            args = ["./unixnu", command, "-D", "../iceland"]
            if command == "defconfig":
                args.append("iceland_macos_defconfig")
            run = subprocess.run(args, cwd=repo, env=env, stdout=output, stderr=subprocess.STDOUT)
            if run.returncode:
                raise SystemExit(f"{command} failed, see {log}\n" + log.read_text(errors="replace")[-1600:])
    return repo / TARGET / "kernel/kernel.macho"
