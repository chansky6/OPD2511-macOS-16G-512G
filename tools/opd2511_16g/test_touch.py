"""Exercise NT36536 packets through the local kernel's HID report builder without hardware."""
from pathlib import Path
import platform
import subprocess
import tempfile
import unittest

import build
import system_ro


CHECKOUTS = system_ro.PERFORMANCE / "checkouts"
TOUCH = CHECKOUTS / "iceland/package/touch"
HID = CHECKOUTS / "UniXNU-sheng/drivers/ShengHidInput/NativeHidInput.cpp"


@unittest.skipUnless(TOUCH.is_dir() and HID.is_file() and platform.machine() == "arm64",
                     "requires the SMP sources on an arm64 host")
class TouchTests(unittest.TestCase):
    def test_spi_packets_to_landscape_hid_and_lift(self):
        probe = (TOUCH / "IcelandTouchProbe.cpp").read_text()
        hid = HID.read_text()

        def between(text, start, end):
            i = text.index(start)
            return text[i:text.index(end, i)]

        with tempfile.TemporaryDirectory() as work:
            d = Path(work)
            # Compile the source routines verbatim up to IOBufferMemoryDescriptor delivery.
            (d / "publish.inc").write_text(
                between(probe, "volatile uint32_t native_touch_seq", "\n}\n\nnamespace {") +
                "\n" + between(probe, "static constexpr uint32_t kNativeHidMaxX", "void touchWorker"))
            (d / "report.inc").write_text(
                between(hid, "#define TOUCH_FINGERS", "\n") + "\n" +
                between(hid, "uint32_t lastSeq=", "// One finger set") +
                between(hid, "void touchSend()", "IOBufferMemoryDescriptor *buffer="))
            flags = ["-fsanitize=address,undefined", "-O1", "-I", TOUCH, "-I", d]
            subprocess.run(["clang", *flags, "-c", TOUCH / "IcelandNvtProtocol.c",
                            "-o", d / "nvt.o"], check=True)
            subprocess.run(["clang++", "-std=c++17", *flags, Path(__file__).with_suffix(".cpp"),
                            d / "nvt.o", "-o", d / "test"], check=True)
            subprocess.run([d / "test", build.INPUTS / "touch-fw/FW_NT36536_HUAXING.img"], check=True)
