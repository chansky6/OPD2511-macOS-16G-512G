"""Build a returnable EFI board check in a separate Android v4 container."""
import argparse
import hashlib
import os
import struct
import subprocess
from pathlib import Path

from prepare import FD, HEAP, HIGH, LOAD, PAYLOAD, ROOT, require


def reservation_flags():
    # The full SEC workspace starts 1 MiB before the FD and ends after UEFI_RESV.
    regions = {"HEAP": HEAP, "XNU": HIGH, "WORK": (FD[0] - (1 << 20), 16 << 20),
               "LOAD": LOAD, "DISK": PAYLOAD}
    options = ["-mgeneral-regs-only"]
    for name, (start, length) in regions.items():
        options.extend([f"-D{name}_BASE={start:#x}ULL", f"-D{name}_SIZE={length:#x}ULL"])
    return options


def assemble(out, windows=False, reserve=False):
    require(not (windows and reserve), "select one check")
    source = Path(__file__).with_suffix(".c")
    options = ["-DOPD_WINDOW_BARS=1", "-mgeneral-regs-only"] if windows else []
    if reserve:
        source = source.with_name("reserve.c")
        options = reservation_flags()
    compile_app(out, source, options)


def compile_app(out, source, options):
    out.mkdir(parents=True)
    include = ROOT.parent / "pad5mac/work/refs/edk2/MdePkg/Include"
    obj = out / "app.obj"
    efi = out / "esp/EFI/BOOT/BOOTAA64.EFI"
    efi.parent.mkdir(parents=True)
    subprocess.run(["/opt/homebrew/opt/llvm/bin/clang", "-target", "aarch64-windows-msvc",
                    "-Oz", "-ffreestanding", "-fshort-wchar", "-fno-stack-protector",
                    "-nostdinc", "-I", include, "-I", include / "AArch64", "-Wall", "-Werror",
                    *options, "-c", source, "-o", obj], check=True)
    subprocess.run(["/opt/homebrew/opt/lld/bin/lld-link", "/machine:arm64", "/nodefaultlib",
                    "/subsystem:efi_application", "/entry:ProbeMain", "/timestamp:0",
                    "/out:" + str(efi), obj], check=True)
    data = efi.read_bytes()
    pe = struct.unpack_from("<I", data, 60)[0]
    require(data[:2] == b"MZ" and data[pe:pe+6] == b"PE\0\0\x64\xaa"
            and struct.unpack_from("<H", data, pe + 24 + 68)[0] == 10, "expected ARM64 EFI app")
    header = bytearray(4096)
    struct.pack_into("<8sIIII", header, 0, b"ANDROID!", len(data), 0, 0, 1584)
    struct.pack_into("<I", header, 40, 4)
    image = header + data + bytes(-len(data) % 4096)
    (out / "probe.img").write_bytes(image)
    print(hashlib.sha256(image).hexdigest(), " probe.img")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--windows", action="store_true")
    mode.add_argument("--reserve", action="store_true", help="temporarily reserve and release EFI pages")
    args = parser.parse_args()
    assemble(args.out.resolve(), args.windows, args.reserve)
