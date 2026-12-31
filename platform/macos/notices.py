"""Collects the licences of what is inside the built-in runtime: notices.py. Run it for a new version of Pi, then read what it says.

Writes licenses/pi.txt from the packages in Pi's lock file and from the parts that Bun, which Pi is built with, names itself.
"""
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import re
import subprocess
import tarfile

from build import PI, ROOT

RELEASE = f"https://github.com/earendil-works/pi/releases/download/v{PI}"
LOCK = "723aded789de275b7270d54bd36f651275f070aa0f063001518df7536c740b85"
BUN = "1.4.4"
RAW = "https://raw.githubusercontent.com/"
PARTS = {  # Those in Bun, as its LICENSE.md lists them.
    "JavaScriptCore and WebKit": ("WebKit/WebKit/main/Source/JavaScriptCore/COPYING.LIB", "WebKit/WebKit/main/Source/WebCore/LICENSE-APPLE"),
    "TinyCC": ("TinyCC/tinycc/mob/COPYING",),
    "BoringSSL": ("google/boringssl/main/LICENSE",),
    "Brotli": ("google/brotli/master/LICENSE",),
    "libarchive": ("libarchive/libarchive/master/COPYING",),
    "lol-html": ("cloudflare/lol-html/main/LICENSE",),
    "ls-hpack": ("litespeedtech/ls-hpack/master/LICENSE",),
    "ls-qpack": ("litespeedtech/ls-qpack/master/LICENSE",),
    "lsquic": ("litespeedtech/lsquic/master/LICENSE", "litespeedtech/lsquic/master/LICENSE.chrome"),
    "mimalloc": ("microsoft/mimalloc/main/LICENSE",),
    "Zstandard": ("facebook/zstd/dev/LICENSE",),
    "simdutf": ("simdutf/simdutf/master/LICENSE-MIT",),
    "uSockets": ("uNetworking/uSockets/master/LICENSE",),
    "uWebSockets": ("uNetworking/uWebSockets/master/LICENSE",),
    "zlib-ng": ("zlib-ng/zlib-ng/develop/LICENSE.md",),
    "c-ares": ("c-ares/c-ares/main/LICENSE.md",),
    "ICU": ("unicode-org/icu/main/LICENSE",),
    "base64": ("aklomp/base64/master/LICENSE",),
    "libdeflate": ("ebiggers/libdeflate/master/COPYING",),
    "libjpeg-turbo": ("libjpeg-turbo/libjpeg-turbo/main/LICENSE.md",),
    "libspng": ("randy408/libspng/master/LICENSE",),
    "libwebp": ("webmproject/libwebp/main/COPYING",),
    "Highway": ("google/highway/master/LICENSE",),
    "uucode": ("jacobsandlund/uucode/main/LICENSE.md",),
    "picohttpparser": ("h2o/picohttpparser/master/picohttpparser.h",),
    "typescript-go": ("microsoft/typescript-go/main/LICENSE",),
    "ESLint": ("eslint/eslint/main/LICENSE",),
    "typescript-eslint": ("typescript-eslint/typescript-eslint/main/LICENSE",),
    "oxc": ("oxc-project/oxc/main/LICENSE",),
}
HEAD = f"""The built-in runtime of Blood Canvas is Pi {PI}, unchanged but for its signature and without the files it does not need here.
https://github.com/earendil-works/pi

It is made with Bun {BUN}, which contains JavaScriptCore and WebKit (GNU Library General Public License 2) and TinyCC (GNU Lesser
General Public License 2.1). Their source, and how to build Bun again with a changed copy of them:
https://github.com/oven-sh/bun/tree/bun-v{BUN}
https://github.com/oven-sh/WebKit
https://github.com/oven-sh/bun/blob/bun-v{BUN}/LICENSE.md
https://github.com/earendil-works/pi/tree/v{PI}
"""


def get(url):
    return subprocess.run(["curl", "-fsSL", "--retry", "3", "-m", "120", url], check=True, capture_output=True).stdout


def packed(entry):
    """The licence and notice files of one npm package. Nothing is unpacked to disk."""
    data = get(entry["resolved"])
    kind, want = entry["integrity"].split()[0].split("-", 1)
    if base64.b64encode(hashlib.new(kind, data).digest()).decode() != want:
        raise SystemExit(f"{entry['resolved']} is not what the lock file says")
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        return [tar.extractfile(m).read().decode(errors="replace") for m in tar.getmembers()
                if m.isfile() and re.fullmatch(r"[^/]+/(licen[sc]e|copying|notice|third.?party)[^/]*", m.name, re.I)]


def main():
    lock = get(f"{RELEASE}/pi-coding-agent-install-package-lock.json")
    if hashlib.sha256(lock).hexdigest() != LOCK:
        raise SystemExit("The lock file of Pi has another checksum")
    found = {}
    for path, entry in json.loads(lock)["packages"].items():
        name = path.split("node_modules/")[-1]
        if name and not name.startswith("@earendil-works/"):
            found[f"{name} {entry['version']}"] = entry
    texts, without = {}, []

    def add(name, text):
        texts.setdefault("\n".join(line.rstrip() for line in text.strip().splitlines()), []).append(name)

    add(f"Pi {PI}", get(f"{RAW}earendil-works/pi/v{PI}/LICENSE").decode())
    add("MCP TypeScript SDK", get(f"{RAW}earendil-works/pi/v{PI}/packages/mcp/THIRD_PARTY_NOTICES/modelcontextprotocol-typescript-sdk.txt").decode())
    add(f"Bun {BUN}", get(f"{RAW}oven-sh/bun/bun-v{BUN}/LICENSE.md").decode())
    with ThreadPoolExecutor(8) as pool:
        for (part, urls), files in zip(PARTS.items(), pool.map(lambda urls: [get(RAW + u).decode(errors="replace") for u in urls], PARTS.values())):
            for text in files:
                # This one has its licence only at the top of its source.
                add(part, text.split("*/")[0] if part == "picohttpparser" else text)
        for (name, entry), files in zip(found.items(), pool.map(packed, found.values())):
            for text in files:
                add(name, text)
            if not files:
                without.append(f"{name}: {entry.get('license', 'not said')}")
    out = [HEAD]
    if without:
        out.append("These packages name their licence but bring no text of it:\n" + "\n".join(sorted(without)) + "\n")
    for text, names in texts.items():
        out.append("=" * 80 + "\n" + ", ".join(dict.fromkeys(names)) + "\n\n" + text + "\n")
    (ROOT / "licenses/pi.txt").write_text("\n".join(out))
    print(f"{len(found)} packages, {len(PARTS)} parts of Bun, {len(texts)} different texts. No text: {without}")


if __name__ == "__main__":
    main()
