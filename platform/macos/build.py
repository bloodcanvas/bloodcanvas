"""Build the macOS adapter from a private copy of the desktop host."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "build/macos"
BUNDLE = "BloodCanvas.app"
PYTHON = "3.12.13"
# The built-in runtime, as its makers publish it. For another version run notices.py too.
PI = "1.12.0"
PI_FILE = f"pi-{PI}-darwin-arm64.tar.gz"
PI_FROM = f"https://github.com/earendil-works/pi/releases/download/v{PI}/pi-darwin-arm64.tar.gz"
PI_SUM = "fbf4a8baf545d3f020c75f69bc4a4222ccad5c30a526c17d54716d7c7069f208"
# Without a terminal it needs no themes, no clipboard and no pages. The last file makes large pictures smaller.
PI_KEPT = ("pi", "package.json", "photon_rs_bg.wasm")
CACHE = Path(os.environ.get("BLOODCANVAS_CACHE") or Path.home() / "Library/Caches/bloodcanvas")
# Of Python's own library, what a server without a window, a console or packages never opens.
UNUSED = ("__pycache__", "test", "tests", "site-packages", "idlelib", "tkinter", "turtledemo", "turtle.py", "ensurepip",
          "lib2to3", "pydoc_data", "config-*", "lib-dynload", "venv", "_sysconfigdata*")
ENV = dict(os.environ)
ENV["PATH"] = f"{Path.home()}/.blood/bin:{ROOT.parent}/fastblood/bin:{ENV['PATH']}"


def replace(path, changes):
    text = path.read_text()
    for before, after in changes:
        if text.count(before) != 1:
            raise SystemExit(f"FastBlood adapter mismatch in {path.name}: expected one {before!r}")
        text = text.replace(before, after)
    path.write_text(text)


def inject(host):
    for file in ("files.blood", "server.blood"):
        shutil.copy(HERE / file, host)
    for file in ("Files.m", "Pointer.m", "Server.m"):
        shutil.copy(HERE / file, host / "native")
    replace(host / "package.blood", [
        ('"fast_safe_*"', '"fast_safe_*", "bc_files_*", "bc_pointer_*", "bc_server_*"'),
        ("common: Link {", """macos: Link {
            c_sources: ["native/Files.m", "native/Pointer.m", "native/Server.m"]
            c_flags: ["-fobjc-arc"]
            frameworks: ["AppKit", "CoreGraphics", "ImageIO", "UniformTypeIdentifiers"]
        }
        common: Link {"""),
    ])
    replace(host / "main.blood", [
        ("NetSys, SafeSys }", "NetSys, SafeSys, CanvasFiles, CanvasServer }"),
        ("let m = runtime.Model.open(.Desktop, saved.view_of(), std.os.args())",
         """let args = std.os.args()
        args.push("--canvas-files")
        canvas_server(dir, mut args)
        let m = runtime.Model.open(.Desktop, saved.view_of(), args)"""),
        ("woken = true", "woken = true\n                CanvasFiles.wear([])"),
        ("if net.start(call) is .Some(no)", "if canvas_call(mut net, call) is .Some(no)"),
        ("read_asset(assets, name)", "canvas_asset(assets, name)"),
        (".Clip { text } => { let _ = ui.WindowHost.clipboard_write(r.window_handle(ui.app.MAIN), std.bytes.of_str(text)) }",
         """.Clip { text } => {
                        if canvas_clip(text) is .Some(answer) {
                            let _ = r.send(mut m, ui.app.MAIN, app.Msg.Device(answer.clone()), { mut m, move x, mut c => on(mut m, move x, mut c) })
                        } else {
                            let _ = ui.WindowHost.clipboard_write(r.window_handle(ui.app.MAIN), std.bytes.of_str(text))
                        }
                    }"""),
    ])


def python_home():
    """A Python that runs from any folder and needs only the system: python-build-standalone, as uv installs it."""
    own = os.environ.get("BLOODCANVAS_PYTHON_HOME")
    home = Path(own) if own else Path.home() / f".local/share/uv/python/cpython-{PYTHON}-macos-aarch64-none"
    return home if (home / "bin/python3.12").is_file() else None


def compile_all(exe, folder, *how):
    # Without `-s` every compiled file names the folder of this Mac it was made in.
    subprocess.run([exe, "-I", "-B", "-m", "compileall", "-q", "--invalidation-mode", "unchecked-hash", "-s", str(folder), *how,
                    str(folder)], check=True)


def add_python(home, to):
    """The user's Mac may have no Python. Compiled files only: a signed app can't keep what Python compiles later."""
    exe, kept = to / "bin/python3", to / "lib/python3.12"
    exe.parent.mkdir(parents=True)
    shutil.copy(home / "bin/python3.12", exe)
    subprocess.run(["strip", "-S", "-x", str(exe)], check=True, stderr=subprocess.DEVNULL)
    sign(exe)  # A changed program does not start before it is signed again.
    shutil.copytree(home / "lib/python3.12", kept, ignore=shutil.ignore_patterns(*UNUSED))
    (kept / "lib-dynload").mkdir()  # Python looks for this folder, even an empty one.
    compile_all(exe, kept, "-b")
    for source in kept.rglob("*.py"):
        source.unlink()


def add_server(resources):
    """Everything the local server needs, so that the user's Mac needs neither this repository nor Blood."""
    sys.path.insert(0, str(ROOT / "tools/canvas"))
    import native
    os.environ["PATH"] = ENV["PATH"]
    to = resources / "server"
    for folder in ("tools/mcp", "tools/canvas"):
        (to / folder).mkdir(parents=True)
        for file in (ROOT / folder).glob("*.py"):
            if not file.name.startswith("test_") and file.name != "bench.py":
                shutil.copy(file, to / folder)
    shutil.copytree(ROOT / "library", to / "library", ignore=shutil.ignore_patterns("*.py", "__pycache__", "*.png"))
    (to / "app").mkdir()
    shutil.copy(ROOT / "app/glyph.blood", to / "app")
    shutil.copy(HERE / "serve.py", to)
    shutil.copy(native.binary(), to / "tools/canvas/checker")
    if home := python_home():
        add_python(home, to / "python")
        compile_all(to / "python/bin/python3", to / "tools")
    else:
        print(f"No Python {PYTHON} to ship: this app needs one on the user's Mac. See platform/macos/README.md")
    return to


def runtime_archive(fetch=True):
    """The checked archive of the runtime, fetched once. None when it is not here."""
    kept = CACHE / PI_FILE
    if not kept.is_file():
        if not fetch:
            return None
        CACHE.mkdir(parents=True, exist_ok=True)
        part = CACHE / f"{PI_FILE}.{os.getpid()}"
        try:
            if subprocess.run(["curl", "-fsSL", "-m", "900", "-o", str(part), PI_FROM]).returncode:
                return None
            part.rename(kept)
        finally:
            part.unlink(missing_ok=True)
    if hashlib.sha256(kept.read_bytes()).hexdigest() != PI_SUM:
        raise SystemExit(f"{kept} has another checksum than {PI_SUM}. Look at it, then delete it and build again.")
    return kept


def add_runtime(resources):
    """What draws with a person's own key, when neither Codex nor Antigravity is there."""
    archive, to = runtime_archive(), resources / "runtime"
    if not archive:
        print(f"No runtime to ship: Pi {PI} could not be fetched. Put {PI_FROM} into {CACHE} as {PI_FILE}, SHA-256 {PI_SUM}")
        return None
    to.mkdir()
    with tarfile.open(archive) as tar:
        for name in PI_KEPT:
            with tar.extractfile(f"pi/{name}") as inside, (to / name).open("wb") as out:
                shutil.copyfileobj(inside, out)
    (to / "pi").chmod(0o755)
    return to


def sign(path, identity="-"):
    """With the limits that notarization asks for, so that every build shows whether the app lives with them."""
    stamp = ["--timestamp"] if identity != "-" else []
    subprocess.run(["codesign", "--force", "--options", "runtime", *stamp, "--sign", identity, str(path)], check=True)


def sign_all(bundle, identity="-"):
    """Code inside is signed before what holds it."""
    inside = bundle / "Contents/Resources"
    for path in (inside / "server/tools/canvas/checker", inside / "server/python/bin/python3", inside / "runtime/pi", bundle):
        if path.exists():
            sign(path, identity)
    subprocess.run(["codesign", "--verify", "--strict", "--deep", str(bundle)], check=True)


def oldest_macos(binary):
    """The version the linker wrote into the program."""
    told = subprocess.run(["otool", "-l", str(binary)], check=True, capture_output=True, text=True).stdout.split()
    return told[told.index("minos") + 1]


def describe(bundle):
    """What the Mac reads before it starts the app: a Mac that can't run it says so instead of failing."""
    path = bundle / "Contents/Info.plist"
    about = plistlib.loads(path.read_bytes())
    count = subprocess.run(["git", "rev-list", "--count", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    about.update(LSMinimumSystemVersion=oldest_macos(bundle / "Contents/MacOS/app"), LSArchitecturePriority=["arm64"],
                 CFBundleVersion=count.stdout.strip() or about["CFBundleVersion"])
    path.write_bytes(plistlib.dumps(about))


def build(out=OUT, id_="", identity="-"):
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="canvas-mac-", dir=out) as tmp:
        root = Path(tmp)
        for file in ("fastblood.json", "package.lock", "workspace.blood"):
            shutil.copy(ROOT / file, root)
        if id_:
            about = json.loads((root / "fastblood.json").read_text())
            (root / "fastblood.json").write_text(json.dumps(dict(about, id=id_)))
        for folder in ("app", "assets", "engine", "product"):
            if (ROOT / folder).is_dir():
                shutil.copytree(ROOT / folder, root / folder)
        subprocess.run(["fastblood", "build"], cwd=root, env=ENV, check=True)
        bundle, = (root / "build/desktop").glob("*.app")
        # Generated files stay untouched. Only the private vendor copy is patched.
        shutil.copytree(root / ".fastblood", root / "vendor")
        replace(root / "workspace.blood", [(".fastblood/*", "vendor/*")])
        inject(root / "vendor/desktop")
        binary = bundle / "Contents/MacOS/app"
        subprocess.run(["blood", "build", "desktop.main", "-o", str(binary)], cwd=root, env=ENV, check=True)
        add_server(bundle / "Contents/Resources")
        add_runtime(bundle / "Contents/Resources")
        shutil.copytree(ROOT / "licenses", bundle / "Contents/Resources/licenses")
        describe(bundle)
        sign_all(bundle, identity)
        target = out / BUNDLE
        if target.is_dir():
            target.rename(root / "previous.app")
        bundle.rename(target)
    print(f"Built {target}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT, help="where the app goes")
    parser.add_argument("--id", default="", help="another bundle id, for a copy with data of its own")
    parser.add_argument("--sign", default="-", metavar="IDENTITY", help="a Developer ID certificate, for a copy to be notarized")
    args = parser.parse_args()
    build(args.out.resolve(), args.id, args.sign)
