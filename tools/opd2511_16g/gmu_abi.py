"""Replay the arm64e C/C++ GMU adapter handoff in QEMU virt, without hardware."""
from pathlib import Path
import subprocess
import tempfile

import storage_read


def fixture(base):
    src = base / 'checkouts/UniXNU'
    tree = (base / storage_read.RELATIVE_KERNEL).parents[1] / 'tree'
    return src / 'kits/ArmSmmu4K', tree / 'build/adreno740/objs/ArmSmmu4KMmio.o'


def exercise(base):
    """Use the real C object in a guest built with a kernel-mode C++ caller."""

    include, obj = fixture(base)
    archive = obj.parents[1] / 'libAdreno740.a'
    if subprocess.check_output(['llvm-ar', 'p', archive, obj.name]) != obj.read_bytes():
        raise ValueError("GMU object does not match the linked driver archive")
    with tempfile.TemporaryDirectory() as temp:
        t = Path(temp)
        clang = subprocess.check_output(['xcrun', '--find', 'clang'], text=True).strip()
        inc = subprocess.check_output([clang, '-print-resource-dir'], text=True).strip()
        subprocess.run([clang, '-target', 'arm64e-apple-ios27.0.0', '-mkernel', '-O2',
                        '-ffreestanding', '-nostdinc', '-isystem', Path(inc)/'include',
                        '-I', include, '-c', Path(__file__).with_name('test_gmu.cpp'), '-o', t/'caller.o'],
                       check=True)
        subprocess.run(['xcrun', 'ld', '-arch', 'arm64e', '-static', '-platform_version', 'ios',
                        '27.0', '27.0', '-e', '_start', '-pagezero_size', '0', '-segaddr', '__TEXT', '0x41000000',
                        '-o', t/'guest', t/'caller.o', obj], check=True)
        syms = subprocess.check_output(['llvm-nm', t/'guest'], text=True)
        start = next(int(s.split()[0],16) for s in syms.splitlines() if s.endswith(' _start'))
        if not 0x41000000 <= start < 0x41100000:
            raise ValueError("unexpected virtual guest address")
        cmd = ['qemu-system-aarch64', '-M','virt,virtualization=off,secure=off', '-cpu','max',
               '-smp','1', '-m','128M', '-accel','tcg', '-nodefaults', '-no-reboot', '-nic','none',
               '-display','none', '-serial','stdio', '-device',
               f'loader,file={t / "guest"},addr=0x41000000,force-raw=on',
               '-device', f'loader,addr={start:#x},cpu-num=0']
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=3)
            if r.returncode:
                raise AssertionError((r.stdout, r.stderr[:430]))
            return r.stdout
        except subprocess.TimeoutExpired as exc:
            raise AssertionError(f"GMU callback did not return, serial={exc.stdout!r}") from exc
