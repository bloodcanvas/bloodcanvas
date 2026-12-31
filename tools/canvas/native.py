"""Compile a read-only copy of the current application. No document text in code or argv."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PACKAGE = b"""Package {
    name: "canvascli"
    entry: "canvascli.main"
    caps: [.Stdio]
    deps: [
        Dep { name: "app" }
        Dep { name: "ui.android", source: .Blood, allow_ffi: true }
        Dep { name: "ui.app", source: .Blood, allow_ffi: true }
        Dep { name: "ui.web", source: .Blood, allow_ffi: true }
    ]
}
"""
WORKSPACE = b'Workspace { toolchain: "0.0.26", members: ["app","fast","engine","diagram","canvascli"] }\n'


def compiler():
    blood = shutil.which("blood") or str(Path.home() / ".blood/bin/blood")
    if not Path(blood).is_file():
        raise RuntimeError("找不到 Blood 编译器，无法校验设计稿。请用户从 https://blood-lang.org 安装 Blood 0.0.26，"
                           "确认终端里 blood --version 能运行，再重试")
    if not (ROOT / ".fastblood/fast/package.blood").is_file():
        raise RuntimeError("缺少 FastBlood 源码，请先在仓库根目录执行 fastblood check")
    return blood


def binary():
    shipped = HERE / "checker"  # The macOS app brings its own.
    if shipped.is_file():
        return shipped
    files = {"canvascli/package.blood": PACKAGE, "workspace.blood": WORKSPACE,
             "canvascli/main.blood": (HERE / "main.blood").read_bytes(),
             "package.lock": (ROOT / "package.lock").read_bytes()}
    for package in (ROOT / "app", ROOT / ".fastblood/fast", ROOT / "engine", ROOT / "product/diagram"):
        for path in package.glob("*.blood"):
            if not path.name.endswith(("_tests.blood", "_bench.blood")):
                files[f"{package.name}/{path.name}"] = path.read_bytes()
    files["app/cli_bridge.blood"] = (HERE / "bridge.blood").read_bytes()
    key = hashlib.sha256()
    for name in sorted(files):
        key.update(name.encode())
        key.update(hashlib.sha256(files[name]).digest())
    cache = HERE / ".build"
    cache.mkdir(mode=0o700, exist_ok=True)
    if cache.is_symlink():
        raise RuntimeError("请移除工具缓存目录的符号链接")
    exe = cache / ("canvas-" + key.hexdigest() + (".exe" if os.name == "nt" else ""))
    if exe.is_file() and not exe.is_symlink():
        return exe
    blood = compiler()  # Not needed when this version has been compiled before.
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        work = Path(tmp)
        for name, content in files.items():
            dest = work / name
            dest.parent.mkdir(exist_ok=True)
            dest.write_bytes(content)
        out = work / "canvas"
        result = subprocess.run([blood, "build", "canvascli.main", "--offline", "-o", out],
                                cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        if result.returncode:
            print(result.stdout.decode(errors="replace")[:2000], file=sys.stderr)
            raise RuntimeError("校验组件编译失败，需要 Blood 0.0.26。请用户检查 blood --version")
        os.replace(out, exe)
    return exe


def encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def invoke(exe, op, body, **kwargs):
    request = encode(dict(op=op, body=encode(body), **kwargs)).encode()
    result = subprocess.run([exe], input=request, capture_output=True, timeout=30)
    if result.returncode:
        raise RuntimeError("Blood 无法完成此次校验")
    response = json.loads(result.stdout)
    if "error" not in response:
        raise RuntimeError("Blood 未能解析请求")
    return response
