#!/usr/bin/env python3
"""Compile every library file with the app's own rules, then check style, contrast, overflow and links.

python3 library/check.py              check only
python3 library/check.py --svg DIR    also write every board as SVG, plus DIR/index.html showing them all
python3 library/check.py --png FILE   also draw everything into one picture with Chrome, as preview.png
"""
import argparse
import html
import json
from pathlib import Path
import re
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools/mcp"))
from design import compile_screens  # noqa: E402
from lint import backdrop, painted  # noqa: E402
from palette import _linear, code, color, contrast  # noqa: E402
from tools import canvas, drafted, native  # noqa: E402

STYLE = json.loads((HERE / "style.json").read_text(encoding="utf-8"))
SIZES = {t["size"] for t in STYLE["type"]}
SPACE = set(STYLE["space"]["scale"])
SHADES = {v for theme in ("light", "dark") for v in STYLE["color"][theme].values()}
RADII = set(STYLE["radius"]["scale"])
COMPONENTS = {"button", "text-field", "checkbox", "switch", "list-row", "card", "nav-bar", "tab-bar", "dialog", "table",
              "badge", "empty-state", "toast"}


def walk(node):
    yield node
    for child in node.get("children", []):
        yield from walk(child)


def specimens(part):
    """A component's states as boards the compiler accepts, one per theme."""
    boards = []
    for theme in ("light", "dark"):
        states = [s for s in part["states"] if s.get("theme", "light") == theme]
        if states:
            boards.append(dict(name=f"{part['id']} {theme}", width=part["width"] + 48, height="hug", background=STYLE["color"][theme]["background"], gap=24,
                               children=[dict(type="column", gap=12, children=[
                                   dict(type="text", text=s["name"], size=13, color="muted"),
                                   dict(type="column", align="start", children=[s["node"]])]) for s in states]))
    return boards


def style_errors(nodes, palette):
    """Values outside style.json. Free frames are drawings and choose their own shapes."""
    drawn = {id(c) for n in nodes if n.get("direction") == "free" for c in n["children"]}
    for n in nodes:
        label = n.get("name") or n.get("text") or n.get("type", "screen")
        if n.get("type") == "text" and n.get("size", 16) not in SIZES:
            yield f"{label}: 字号 {n['size']} 不在 style.json"
        padding = n.get("padding", 0)
        for value in [n.get("gap", 0), *(padding if isinstance(padding, list) else [padding])]:
            if value not in SPACE:
                yield f"{label}: 间距 {value} 不在 style.json"
        radius, height = n.get("radius", 0), n.get("height")
        if id(n) not in drawn and radius not in RADII and not (isinstance(height, int) and radius == height // 2):
            yield f"{label}: 圆角 {radius} 不在 style.json"
        for key in ("fill", "fill_to", "stroke", "color", "background"):
            if n.get(key) not in (None, "muted", *palette):
                yield f"{label}: {key}={n[key]} 不在 palette 里"
        if n.get("type") == "text" and any(sign in n.get("text", "") for sign in "‹›✓✕←→↑↓★"):
            yield f"{label}: 用 icon，不用文字符号"
        if n.get("opacity", 100) == STYLE["disabled"]["opacity"] and any("link" in c or "action" in c for c in walk(n)):
            yield f"{label}: 停用的对象仍可点击"


def faded_errors(frame):
    """The app's lint ignores opacity. Only a disabled control may drop below the contrast floor."""
    board = frame["board"]
    by_id = {l["id"]: l for l in board["layers"]}
    shown = [l for l in board["layers"] if l["kind"] != "group"]
    for i, l in enumerate(shown):
        steps, at = [], l
        while at:
            steps.append(at["opacity"])
            at = by_id.get(at["parent"])
        if l["kind"] != "text" or min(steps) in (100, STYLE["disabled"]["opacity"]):
            continue
        back = backdrop(board["paper"], shown, i, painted(l))
        if back is None:
            continue
        alpha = 1.0
        for value in steps:
            alpha *= value / 100
        mix = "".join(f"{round(int(code(l['ink'])[k:k + 2], 16) * alpha + int(code(back)[k:k + 2], 16) * (1 - alpha)):02x}"
                      for k in (0, 2, 4))
        high, low = sorted((sum(k * c for k, c in zip((.2126, .7152, .0722), _linear(v))) for v in (mix, code(back))),
                           reverse=True)
        if (high + .05) / (low + .05) < (3 if l["h"] >= 19 else 4.5):
            yield f"{l['text']}: 透明度 {min(steps)} 使文字对比度不足"


def judge(screens, start, expected, component, palette):
    """Return (frames, errors, explained warnings)."""
    frames, first, report = compile_screens(screens, start)
    errors = [f"{p['screen']} · {p['node']}: {p['message']}。{p['fix']}" for p in report.problems if p["level"] == "error"]
    errors += [e for s in screens for e in style_errors(list(walk(s)), palette)]
    if report.failed():
        return [], errors, []
    try:
        canvas.invoke(native.binary(), "overview", drafted(frames, first), drafts=True)
    except canvas.Refused as refused:
        return [], errors + [f"应用拒绝：{refused.payload['message']}"], []
    explained, used = [], set()
    for p in report.problems:
        if component and p["code"] == "UNREACHABLE":
            continue  # Light and dark specimens are not a flow.
        why = [i for i, e in enumerate(expected) if e["code"] == p["code"] and e["node"] in p["node"]]
        used.update(why)
        if why:
            explained.append(f"{p['code']} {p['screen']} · {p['node']}: {expected[why[0]]['why']}")
        else:
            errors.append(f"未说明的提醒 {p['code']} {p['screen']} · {p['node']}: {p['message']}")
    errors += [f"多余的说明 {e['code']} {e['node']}" for i, e in enumerate(expected) if i not in used]
    for f in frames:
        errors += [f"{f['board']['name']} · {e}" for e in faded_errors(f)]
        if not component and not any(l["action"] for l in f["board"]["layers"]):
            errors.append(f"{f['board']['name']}: 没有可点的出口")
    return frames, errors, explained


def looks_errors():
    """The styles a person can choose: real library colours that can be read, and the same table in the app."""
    keys = ("background", "card", "text", "muted", "line", "main", "accent")
    ours = {}
    for item in json.loads((HERE / "styles.json").read_text(encoding="utf-8"), object_pairs_hook=canvas.strict_object)["styles"]:
        colors = item["colors"]
        source = SHADES if item["from"] == "style.json" else set(json.loads(
            (HERE / "templates" / f"{item['from']}.json").read_text(encoding="utf-8"))["palette"])
        if tuple(colors) != keys or not set(colors.values()) <= source:
            yield f"{item['id']}: 颜色不全，或不在 {item['from']} 里"
            continue
        for a, b in (("text", "background"), ("text", "card"), ("muted", "background")):
            if contrast(color(colors[a]), color(colors[b])) < 4.5:
                yield f"{item['id']}: {a} 在 {b} 上对比度不足"
        ours[item["id"]] = (item["name"], item["say"], *(int(colors[k][1:], 16) for k in keys))
    app = HERE.parent / "app/looks.blood"
    if app.exists():  # Not in the packed app.
        found = re.findall(r'Look \{ id:"(.*?)",name:"(.*?)",say:"(.*?)",(.*?) \}', app.read_text(encoding="utf-8"))
        theirs = {id_: (name, say, *(int(v, 16) for v in re.findall(r"0x([0-9a-f]{6})", rest))) for id_, name, say, rest in found}
        if theirs != ours:
            yield "app/looks.blood 里的表与 styles.json 不同"


def picture(drawn, path):
    """Templates one to a row, then components side by side."""
    sys.path.insert(0, str(HERE.parent / "tools/eval"))
    import drafts
    rows, style, line, wide = [], "", [], 0
    with tempfile.TemporaryDirectory() as tmp:
        def boards(frames):
            Path(tmp, "candidate.json").write_text(json.dumps(dict(frames=frames)), encoding="utf-8")
            return drafts.boards(Path(tmp))
        for title, component, frames in sorted(drawn, key=lambda d: (d[1], d[2][0]["board"]["w"])):
            style, found = boards(frames)
            if not component:
                rows.append((title, found))
                continue
            line += found
            wide += sum(w + 32 for _, w, _, _ in found)
            if wide > 3600:
                rows.append(("组件", line))
                line, wide = [], 0
    if line:
        rows.append(("组件", line))
    page, width, height = drafts.sheet(style, rows)
    drafts.shoot(page, path, width, height, .5)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--svg", type=Path, metavar="DIR")
    parser.add_argument("--png", type=Path, metavar="FILE")
    args = parser.parse_args()
    out = args.svg
    failed, sheet, drawn = 0, [], []
    problems = [f"{theme}: {a} 在 {b} 上对比度不足" for theme in ("light", "dark") for a, b in STYLE["color"]["pairs"]
                if contrast(*(color(STYLE["color"][theme][k]) for k in (a, b))) < 4.5]
    found = {p.stem for p in (HERE / "components").glob("*.json")}
    problems += [f"缺少组件 {name}" for name in sorted(COMPONENTS - found)]
    print("失败" if problems else "通过", "style.json", *problems, sep="\n  " if problems else " ")
    looks = list(looks_errors())
    print("失败" if looks else "通过", "styles.json", *looks, sep="\n  " if looks else " ")
    failed += len(problems) + len(looks)
    for path in [*sorted((HERE / "components").glob("*.json")), *sorted((HERE / "templates").glob("*.json"))]:
        item = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=canvas.strict_object)
        component = path.parent.name == "components"
        missing = [k for k in (("id", "title", "when", "avoid", "width", "states") if component else
                               ("id", "title", "when", "character", "palette", "submit")) if not item.get(k)]
        if missing:
            errors, explained, frames = [f"缺少 {', '.join(missing)}"], [], []
        else:
            screens = specimens(item) if component else item["submit"]["screens"]
            frames, errors, explained = judge(screens, item["submit"].get("start") if not component else None,
                                              item.get("expected", []), component, SHADES if component else item["palette"])
            if not component and not 2 <= len(screens) <= 4:
                errors.append("模板需要 2–4 个页面")
        failed += len(errors)
        print("失败" if errors else "通过", path.relative_to(HERE),
              f"（{len(frames)} 块画板，最多 {max([len(f['board']['layers']) for f in frames] or [0])} 个图层）")
        for line in errors + [f"已说明 {e}" for e in explained]:
            print("  " + line)
        if frames:
            drawn.append((item["title"], component, frames))
        if out and frames:
            out.mkdir(parents=True, exist_ok=True)
            row = []
            for f in frames:
                art = canvas.invoke(native.binary(), "svg", drafted(frames, 1), frame=f["id"], drafts=True)["art"]
                name = f"{path.stem}-{f['id']}.svg"
                (out / name).write_text(art, encoding="utf-8")
                row.append(f'<img src="{html.escape(name)}">')
            sheet.append(f'<section id="{path.stem}" class="{path.parent.name}"><h2>{html.escape(item["title"])}</h2>'
                         f'<div>{"".join(row)}</div></section>')
    if out:
        (out / "index.html").write_text(
            "<!doctype html><meta charset=utf-8><style>body{margin:24px;background:#c9ced8;font:600 22px sans-serif}"
            "section{break-inside:avoid}h2{font-size:22px;margin:16px 0 8px}div{display:flex;gap:24px;align-items:flex-start}"
            "</style>" + "\n".join(sheet), encoding="utf-8")
    if args.png and not failed:
        picture(drawn, args.png.resolve())
    print("全部通过" if not failed else f"{failed} 个问题")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
