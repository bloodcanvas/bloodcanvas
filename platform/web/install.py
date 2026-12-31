"""Add file pickers, HTML downloads, keys, gestures and field styles to the generated Web build."""
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TARGET = ROOT / "build/web/window.js"
HOST = ROOT / "build/web/host.js"
OPEN = "const app = await open(...args)"
OPEN_WITH = "const app = canvasControls(await open(...args))"
READY = "    teardown.announce = announcer.announce"
SENDS = "    ui.send = send // for the Blood Canvas Web adapter"
BEGIN = "// BEGIN Blood Canvas Web adapter"
END = "// END Blood Canvas Web adapter"


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise SystemExit("Unexpected FastBlood host or transfer helper. No files written.")
    return text.replace(old, new, 1)


def install():
    if not TARGET.is_file():
        raise SystemExit("No build/web/window.js. Build with platform/web/build.sh first.")
    existing = TARGET.read_text(encoding="utf-8")
    # Use the pristine host to avoid accumulating patches. Refuse to overwrite
    # local customizations outside our own marked additions.
    host = (ROOT / ".fastblood/web/window.js").read_text(encoding="utf-8")
    transfer = (ROOT / "tools/transfer.html").read_text(encoding="utf-8")
    begin = "// BEGIN shared raster conversion"
    end = "// END shared raster conversion"
    if transfer.count(begin) != 1 or transfer.count(end) != 1:
        raise SystemExit("Missing shared PNG converter. No files written.")
    raster = transfer.split(begin)[1].split(end)[0]
    adapter = (HERE / "adapter.js").read_text(encoding="utf-8")
    clip = """      if (kind === 'clip') navigator.clipboard?.writeText(rest).catch(e => console.warn("Can't copy", e))"""
    asset = """      const path = name.split('/').map(encodeURIComponent).join('/')
      const answer = app.good(name) && await fetch(`assets/${path}`)
      if (answer.ok) { bytes = new Uint8Array(await answer.arrayBuffer()); ok = true }"""
    dispatch = """      if (canvasImports.has(name)) {
        const selected = await canvasImport(name)
        if (selected) { bytes = selected; ok = true }
      } else {
""" + "\n".join("  " + line for line in asset.splitlines()) + "\n      }"
    html = """      if (kind === 'clip' && rest.startsWith('<!doctype html>')) canvasDownload(rest)"""
    patched = replace_once(host, asset, dispatch)
    patched = replace_once(patched, clip, html + "\n" + clip)
    plain = existing.split(BEGIN, 1)[0].rstrip()
    if BEGIN in existing:
        if existing.count(BEGIN) != 1 or not existing.rstrip().endswith(END):
            raise SystemExit("Unexpected existing adapter. No files written.")
        plain = replace_once(plain, dispatch, asset)
        plain = replace_once(plain, html + "\n" + clip, clip)
        plain = plain.replace(OPEN_WITH, OPEN)
    if plain != host.rstrip():
        raise SystemExit("Web host differs from FastBlood. Rebuild before installing.")
    patched = replace_once(patched, OPEN, OPEN_WITH)
    output = patched.rstrip() + "\n\n" + BEGIN + raster + adapter + END + "\n"
    # The adapter needs the page's own way to send an event and draw what follows.
    page = HOST.read_text(encoding="utf-8")
    if page.count(SENDS) != 1:
        page = replace_once(page, READY, READY + "\n" + SENDS)
    HOST.write_text(page, encoding="utf-8")
    if output != existing:
        TARGET.write_text(output, encoding="utf-8")
    print("Web adapter ready in build/web/window.js")


if __name__ == "__main__":
    install()
