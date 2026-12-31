#!/usr/bin/env python3
"""Puts the plugin together with the server it runs. Both hosts copy a plugin, so it must hold everything itself."""
import argparse
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SOURCES = ("tools/mcp/*.py", "tools/canvas/canvas.py", "tools/canvas/native.py", "tools/canvas/*.blood", "app/*.blood",
           ".fastblood/fast/*.blood", "engine/*.blood", "product/diagram/*.blood", "library/**/*.json", "package.lock", "licenses/*.txt")
MARK = ".blood-canvas-plugins"


def pack(out):
    if not (ROOT / ".fastblood/fast/package.blood").is_file():
        sys.exit("请先在仓库根目录执行 fastblood check")
    if out.exists() and not (out / MARK).is_file():
        sys.exit(f"{out} 已存在，且不是本脚本生成的目录")
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    (out / MARK).touch()
    for name in (".claude-plugin", ".agents", "blood-canvas"):
        shutil.copytree(HERE / name, out / name, ignore=shutil.ignore_patterns(".DS_Store", "__pycache__"))
    server = out / "blood-canvas/server"
    for pattern in SOURCES:
        for path in ROOT.glob(pattern):
            if path.stem.endswith(("_tests", "_bench")) or path.name.startswith("test_") or path.name == "bench.py":
                continue
            dest = server / path.relative_to(ROOT)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "build/plugins")
    print(pack(parser.parse_args().out.absolute()))
