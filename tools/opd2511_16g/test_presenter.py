"""Run the vendored GPU frame handoff in memory, with failed and late mappings."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import prepare
import system_ro


GOP = system_ro.PERFORMANCE / "checkouts/UniXNU/drivers/GopFramebuffer"


@unittest.skipUnless((GOP / "NativeGOPPresenter.cpp").is_file(), "needs the SMP display sources")
class PresenterTests(unittest.TestCase):
    def test_display_released_after_unsuccessful_mapping(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            src = dest / "NativeGOPPresenter.cpp"
            shutil.copyfile(GOP / src.name, src)
            prepare.apply_patch(dest, "opd2511-16g/gop-map-fallback.patch")
            code = src.read_text()
            # Compile real queue methods. Replace only the IOKit service and OS primitives.
            fields = code[code.index("    bool online="):code.index("public:\n    void setMemorySource")]
            methods = code[code.index("bool NativeGOPPresenter::offer("):
                           code.index('extern "C" void native_gop_presenter_set_source')]
            (dest / "presenter.inc").write_text(
                "struct NativeGOPPresenter { IOLock *gate = &lock;\n" + fields +
                "bool offer(void *,IOMemoryDescriptor *,uint64_t,uint32_t,uint32_t,uint32_t);\n};\n" +
                methods)
            subprocess.run(["clang++", "-std=c++17", "-O1", "-fsanitize=address,undefined",
                            "-I", dest, "-I", GOP, Path(__file__).with_suffix(".cpp"),
                            "-o", dest / "test"], check=True)
            subprocess.run([dest / "test"], cwd=dest, check=True)
