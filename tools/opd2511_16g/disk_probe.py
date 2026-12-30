"""Build a returnable EFI reader with the two exact stock GPT copies embedded."""
import argparse
import os
from pathlib import Path
import tempfile

import rehearsal
from prepare import require
from ram_probe import compile_app

def build_probe(out):
    primary, backup = rehearsal.stock()
    rehearsal.simulate(primary, backup, 86187708416)
    with tempfile.TemporaryDirectory() as tmp:
        ref = Path(tmp) / "reference.h"
        ref.write_text("static const UINT8 reference[] = {" +
                       ",".join(map(str, primary + backup)) + "};\n")
        compile_app(out, Path(__file__).with_suffix(".c"),
                    ["-mgeneral-regs-only", "-I", Path(tmp)])
    image = (out / "probe.img").read_bytes()
    require(image.count(primary + backup) == 1 and len(image) <= 128*1024, "wrong GPT probe")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    build_probe(parser.parse_args().out.resolve())
