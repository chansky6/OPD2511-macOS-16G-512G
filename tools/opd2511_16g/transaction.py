"""Exercise the exact OPD2511 GPT transition with a local in-memory block device."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

import rehearsal
from prepare import require
from ram_probe import compile_app

HERE = Path(__file__).resolve().parent


def header(folder):
    with (folder/"states.h").open("x") as f:
        for name, blocks in zip(("stock", "proposed"), rehearsal.verified_layouts()):
            f.write("static const unsigned char " + name + "[45056] = {\n")
            for k in sorted(blocks):
                for start in range(0,4096,64):
                    f.write(",".join(str(b) for b in blocks[k][start:start+64])+",\n")
            f.write("};\n")


def host_check():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        header(folder)
        app = folder / "transaction"
        subprocess.run(["clang","-O2","-Wall","-Werror","-I",folder,
                        HERE / "test_transaction.c","-o",app],check=True)
        return subprocess.check_output([app],text=True)


def _boot(folder, image, readonly):
    mode = "on" if readonly else "off"
    run = ["qemu-system-aarch64", "-M", "virt", "-cpu", "cortex-a72", "-m", "1024",
           "-nographic", "-monitor", "none", "-nic", "none", "-no-reboot",
           "-bios", "/opt/homebrew/share/qemu/edk2-aarch64-code.fd",
           "-drive", f"if=none,id=esp,format=raw,readonly=on,file=fat:ro:{folder}/esp",
           "-device", "virtio-blk-pci,drive=esp,bootindex=2",
           "-drive", f"if=none,id=test,format=qcow2,readonly={mode},file={image}",
           "-device", "virtio-scsi-pci,id=scsi",
           "-device", "scsi-hd,bus=scsi.0,drive=test,logical_block_size=4096,physical_block_size=4096,bootindex=1"]
    with subprocess.Popen(run, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as vm:
        try:
            log = vm.communicate(timeout=10)[0]
        except subprocess.TimeoutExpired:
            vm.terminate()
            log = vm.communicate(timeout=8)[0]
    result = re.search(rb"GPT (REFUSED|SPLIT VERIFIED|RESTORED|UNCERTAIN)\r\nReturning to firmware", log)
    require(result, "no EFI result: " + repr(log[:1300]))
    return result.group(1).decode()


def _readback(disk):
    chunks = {}
    for start, size in [(0,6),(124444667,5)]:
        cmd = f"read -v {start*4096} {size*4096}"
        text = subprocess.check_output(["qemu-io","-r","-f","qcow2","-c",cmd,disk],text=True)
        data = bytes.fromhex(" ".join(line.split(":  ",1)[1][:47] for line in text.splitlines()
                                      if re.match("^[0-9a-f]+:  ",line)))
        require(len(data)==size*4096,"short readback")
        for i in range(size):
            chunks[start+i] = data[i*4096:(i+1)*4096]
    return chunks


def rehearse(destination):
    require(not os.path.lexists(destination), "use fresh output directory")
    old, new = rehearsal.verified_layouts()
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        folder = Path(tmp)
        header(folder)
        bundle = folder / "tested"
        bundle.mkdir(mode=0o700)
        report = {"host":host_check(), "hardware_tested":False}
        for operation in ["restore", "split"]:
            options = ["-I",folder,"-mgeneral-regs-only"]
            if operation=="restore":
                options.append("-DRESTORE_ONLY=1")
            compile_app(bundle / operation,HERE/"transaction.c",options)
            path = bundle/operation/"probe.img"
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            path.rename(bundle/operation/(operation+"-GPT.img"))
            report[operation] = digest
        image = folder / "test.qcow2"
        subprocess.run(["qemu-img","create","-q","-f","qcow2",image,str(124444672*4096)],check=True)
        for key, offset in [("primary",0),("backup",124444667)]:
            data = b"".join(old[i] for i in sorted(old) if (i<6)==(offset==0))
            path = folder / key
            path.write_bytes(data)
            subprocess.run(["qemu-io","-f","qcow2","-c",
                            f"write -q -s {path} {offset*4096} {len(data)}",image],check=True)
        require(_readback(image)==old, "invalid virtual disk")
        for op, ro, expected, after in [("split",True,"REFUSED",old),
                ("split",False,"SPLIT VERIFIED",new), ("split",False,"REFUSED",new),
                ("restore",False,"RESTORED",old)]:
            result = _boot(bundle/op,image,ro)
            print(op, "RO" if ro else "RW", result, flush=True)
            require(_readback(image)==after, "GPT differs from the rehearsed state")
            if ro:
                # The SCSI driver may discover write protection at the first
                # failed command. The firmware then verifies both original copies.
                require(result in ("REFUSED","RESTORED"), "read-only media accepted")
                report["read_only_result"] = result
            else:
                require(result==expected, "unexpected UEFI result: " + result)
        report.update(gpt_round_trip=True, read_only_unchanged=True,
                      changed_lbas=[k for k in sorted(old) if old[k]!=new[k]])
        (bundle/"report.json").write_text(json.dumps(report,indent=2))
        bundle.rename(destination)
    return report


if __name__ == "__main__":
    print(host_check())
