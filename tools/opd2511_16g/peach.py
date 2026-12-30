"""Build the OPD2511 WCN7860 hardware definitions in an isolated Ath12kWifi tree."""
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess

from prepare import require, apply_patch
from rebuild import digest, git

SOURCE = "0a219a9aed17e3b32013b084bfd4d894508dbd1e6885d1a110fc11f8fc9a7876"
ADAPTED = "8304ef53a21f6efce24e198bcba14b3cd87dc150c3e56138ccda09195083d8c3"
MAPPING = "fc7f5365757f18784bddd345211aba9001a148391c6e3ab60ccce998b202c87d"
CHANGES = {
  "ath12k_qmi.o": "9845e1b6606956a74df66ad6e06e2bf8eb2cc380d7263e8dfee9355601e949bb",
  "w7_hal.o": "ea4519e5a9207b78de5c40f0595173a25d76007e7823a624a74855ea683c79ea",
  "w7_hw.o": "a79826fd18d1644774086cc058c3a0f13131d54185ccaf12b1308c46e2fc497f",
  "w7_pci.o": "c0d86e4781467b9ef61da88f071c285d1b17dfdfa7d07367ab57c0ca5c13c585"
}
UNITS = {"w7_pci": "wifi7/pci.c", "w7_hw": "wifi7/hw.c", "w7_hal": "wifi7/hal.c",
         "ath12k_qmi": "qmi.c"}


def tree(folder):
    files = {p.relative_to(folder).as_posix(): digest(p) for p in folder.rglob("*")
             if p.is_file() and p.suffix in (".c", ".h")}
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def check_ids(kernel, offset):
    # lx_pci.h uses six uint32_t fields followed by unsigned long. A zero vendor ends the table.
    require(offset >= 0 and offset + 5*32 <= len(kernel), "missing Wi-Fi 7 PCI table")
    entries = [struct.unpack_from("<II", kernel, offset + i*32) for i in range(5)]
    require(entries == [(0x17cb, n) for n in (0x1109, 0x1107, 0x110e, 0x1112)] + [(0, 0)],
            "missing WCN7860 or changed Wi-Fi 7 PCI table")


def check_kernel(binary, mapped, va):
    nm = subprocess.check_output(["llvm-nm", "--defined-only", binary], text=True)
    offsets = [int(line.split()[0], 16) - va for line in nm.splitlines()
               if line.endswith(" _ath12k_wifi7_pci_id_table")]
    require(len(offsets) == 1, "ambiguous Wi-Fi 7 PCI table")
    check_ids(mapped, offsets[0])
    require(all(v in mapped for v in (b"wcn7860 hw2.0\0", b"WCN7860/hw2.0\0", b"qdss.cfg\0",
                                      b"Unknown hardware version found for WCN7860",
                                      b"failed to send QDSS download request")),
            "missing WCN7860 hardware or QDSS support")


def compile_units(src, module, mapping, dest):
    dest.mkdir()
    clang = subprocess.check_output(["/usr/bin/xcrun", "-f", "clang"], text=True).strip()
    resource = Path(subprocess.check_output([clang, "-print-resource-dir"], text=True).strip())
    args = [clang, "-c", "-I", src, "-I", src/"wifi7", "-target", "arm64e-apple-ios27.0", "-mkernel",
            "-O2", "-g0", "-ffreestanding", "-fno-builtin", "-fno-common", "-fno-strict-aliasing", "-fwrapv",
            "-fno-stack-protector", "-Wno-incompatible-pointer-types", "-Wno-error", "-fno-delete-null-pointer-checks",
            "-mgeneral-regs-only", "-momit-leaf-frame-pointer", "-std=gnu11",
            f"-fmacro-prefix-map={src}=Ath12kWifi/out/ath12k-src", f"-fmacro-prefix-map={module}=Ath12kWifi",
            "-DCONFIG_ATH12K_DEBUG", "-DCONFIG_CFG80211=1", "-DCONFIG_MAC80211=1",
            "-DCONFIG_MAC80211_STA_HASH_MAX_SIZE=0", '-DCONFIG_MAC80211_RC_DEFAULT=""',
            "-nostdinc", "-isystem", module/"shim/libc", "-isystem", resource/"include", "-include", "lx_pci.h"]
    for rel in ("shim/include", "include", "out/pinned", "src", "out"):
        args.extend(["-I", module/rel])
    for key, file in UNITS.items():
        out = dest/(key+".o")
        subprocess.run([*args, src/file, "-o", out], check=True)
        subprocess.run(["llvm-objcopy", "--redefine-syms="+str(mapping), out], check=True)


def stage(work, cache):
    # The caller has already verified the entire original object set in rebuild.ensure_tools.
    module = (cache/"checkouts/UniXNU-sheng/drivers/Ath12kWifi").resolve()
    old = cache/"ath12k-wifi-macos27"
    mapping = old/"rename.txt"
    require(git(module, "rev-parse", "HEAD") == "61c3fac122ccfdc54c4adc70eae93c545918928c"
            and digest(mapping) == MAPPING, "wrong Ath12kWifi sources or symbol map")
    folder = work/"peach"
    folder.mkdir()
    src = folder/"ath12k-src"
    shutil.copytree(module/"out/ath12k-src", src, symlinks=False)
    require(tree(src) == SOURCE, "wrong Linux ath12k sources")
    base, final = folder/"base", folder/"objects"
    compile_units(src, module, mapping, base)
    for key in UNITS:
        name = key+".o"
        require(digest(base/name) == digest(old/name), "non-reproducible Ath12kWifi object "+name)
    apply_patch(src, "opd2511-16g/wcn7860.patch")
    require(tree(src) == ADAPTED, "wrong Peach hardware port")
    compile_units(src, module, mapping, final)
    for obj in old.glob("*.o"):
        if obj.stem not in UNITS:
            shutil.copyfile(obj, final/obj.name)
    changes = {p.name: digest(p) for p in final.glob("*.o") if digest(p) != digest(old/p.name)}
    require(changes == CHANGES, "unexpected changes to Ath12kWifi")
    (folder/"delta.json").write_text(json.dumps(changes, sort_keys=True, indent=2))
    return final
