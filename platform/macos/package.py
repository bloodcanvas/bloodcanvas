"""Make the disk image for trial users from the app that build.py made: package.py [--app APP] [--out FOLDER]."""
import argparse
import hashlib
import json
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile

from build import BUNDLE, HERE, OUT

SYSTEM = ("/usr/lib/", "/System/Library/")
MACHO = b"\xcf\xfa\xed\xfe"
FAT = (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf")
PAGE = "使用说明.html"


def said(*words):
    return subprocess.run([str(w) for w in words], check=True, capture_output=True, text=True).stdout


def number(version):
    return tuple(int(n) for n in version.split("."))


def faults(app):
    """What would stop this app on a Mac without our tools."""
    found = []
    about = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    oldest = about.get("LSMinimumSystemVersion")
    if not oldest:
        found.append("Info.plist does not say which macOS it needs")
    if about.get("LSArchitecturePriority") != ["arm64"]:
        found.append("Info.plist does not say that it needs Apple silicon")
    if not (app / "Contents/Resources/server/python/bin/python3").is_file():
        found.append("it has no Python of its own")
    if not (app / "Contents/Resources/runtime/pi").is_file():
        found.append("it has no runtime of its own")
    home = str(Path.home()).encode()
    for path in sorted(p for p in app.rglob("*") if p.is_file()):
        name, data = path.relative_to(app), path.read_bytes()
        if home in data:
            found.append(f"{name} names a folder of this Mac")
        if data[:4] in FAT:
            found.append(f"{name} is for several processors")
        if data[:4] != MACHO:
            continue
        for line in said("otool", "-L", path).splitlines()[1:]:
            library = line.split(" (")[0].strip()
            if not library.startswith(SYSTEM):
                found.append(f"{name} needs {library}")
        told = said("otool", "-l", path).split()
        if oldest and number(told[told.index("minos") + 1]) > number(oldest):
            found.append(f"{name} needs a newer macOS than Info.plist says")
        if said("lipo", "-archs", path).split() != ["arm64"]:
            found.append(f"{name} is not for Apple silicon")
    return found


def pack(app, out):
    if wrong := faults(app):
        raise SystemExit("Not packed:\n" + "\n".join(wrong))
    said("codesign", "--verify", "--strict", "--deep", app)
    about = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    version = f"{about['CFBundleShortVersionString']}-{about['CFBundleVersion']}"
    image = out / f"BloodCanvas-{version}-arm64.dmg"
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="canvas-image-", dir=out) as tmp:
        room = Path(tmp, "Blood Canvas")
        room.mkdir()
        # Copies that keep signatures and links.
        said("ditto", app, room / BUNDLE)
        (room / "Applications").symlink_to("/Applications")
        shutil.copy(HERE / "trial.html", room / PAGE)
        said("hdiutil", "create", "-quiet", "-volname", "Blood Canvas", "-srcfolder", room, "-fs", "HFS+", "-format", "UDZO",
             "-ov", image)
    said("hdiutil", "verify", "-quiet", image)
    facts = dict(file=image.name, version=version, bytes=image.stat().st_size,
                 sha256=hashlib.sha256(image.read_bytes()).hexdigest(), macos=about["LSMinimumSystemVersion"], processor="arm64")
    image.with_suffix(".json").write_text(json.dumps(facts, indent=2) + "\n")
    return facts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, default=OUT / BUNDLE)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    print(json.dumps(pack(args.app.resolve(), args.out.resolve()), indent=2))
