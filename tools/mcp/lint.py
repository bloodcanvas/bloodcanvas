"""Findings with a location and a concrete fix, for new screens and for the synced project."""
import math

from palette import NAMES, color, contrast, readable, swatch


# Widths of the letters from space to ~, in thousandths of the size. The same as in app/typeface.blood.
REGULAR = (
    262, 292, 459, 611, 611, 906, 692, 278, 363, 363, 453, 611, 278, 453, 278, 286, 611, 445, 584, 608, 625,
    599, 618, 550, 620, 618, 278, 278, 611, 611, 611, 494, 899, 655, 638, 697, 708, 577, 553, 728, 723, 249,
    519, 640, 549, 855, 723, 752, 616, 752, 634, 618, 615, 718, 655, 949, 660, 636, 643, 363, 286, 363, 611,
    564, 481, 533, 595, 541, 595, 552, 343, 590, 569, 228, 228, 524, 234, 851, 564, 572, 591, 590, 362, 504,
    344, 564, 523, 755, 505, 524, 520, 363, 240, 363, 611)
BOLD = (
    239, 337, 550, 652, 652, 1017, 725, 329, 410, 410, 465, 652, 329, 465, 329, 315, 666, 493, 624, 650, 668,
    644, 665, 585, 675, 665, 329, 329, 652, 652, 652, 538, 908, 713, 674, 722, 728, 603, 578, 741, 764, 299,
    582, 690, 576, 887, 749, 767, 655, 767, 675, 656, 641, 741, 702, 990, 710, 689, 657, 410, 315, 410, 652,
    608, 481, 571, 632, 568, 632, 582, 389, 626, 613, 268, 268, 582, 276, 913, 608, 601, 628, 628, 416, 547,
    394, 608, 564, 828, 562, 578, 547, 410, 280, 410, 652)


def text_width(text, size, weight=700):
    """The width one line needs in the system font, a little generous."""
    bold, loose = (weight - 400) / 300, 25 if size < 16 else 0
    n = 0
    for c in text:
        if " " <= c <= "~":
            k = ord(c) - 32
            n += (REGULAR[k] * (1 - bold) + BOLD[k] * bold + loose) * 1.02
        else:
            # Stars and other signs come from a font that draws them a little wider.
            n += 1080 if 0x2600 <= ord(c) < 0x27c0 else 1000 if ord(c) >= 0x800 else 700
    return math.ceil(n * size / 1000 + 1)


class Report:
    def __init__(self):
        self.problems, self.colors, self.seen = [], {}, set()  # colors: always empty since any colour is kept as given.
        self.screen = ""

    def add(self, level, code, node, message, fix):
        key = code, self.screen, node, message
        if key not in self.seen:
            self.seen.add(key)
            self.problems.append(dict(level=level, code=code, screen=self.screen, node=node, message=message, fix=fix))

    def error(self, *args):
        self.add("error", *args)

    def warn(self, *args):
        self.add("warning", *args)

    def color(self, value, node, field):
        try:
            return color(value)
        except ValueError:
            self.error("UNKNOWN_COLOR", node, f"{field} 的颜色 {str(value)[:40]!r} 无法识别",
                       "使用 #rrggbb、色号 0–15 或这些名称：" + ", ".join(NAMES))
            return 0

    def failed(self):
        return any(p["level"] == "error" for p in self.problems)


def flow(report, frames, start):
    """Report links that lead nowhere and boards nobody can reach."""
    names = {f["id"]: f["board"].get("name") or f"画板 {f['id']}" for f in frames}
    out = {}
    for f in frames:
        report.screen = names[f["id"]]
        for l in f["board"]["layers"]:
            if l.get("action") == "navigate":
                target = l.get("target", 0)
                out.setdefault(f["id"], []).append(target)
                if target not in names:
                    report.error("BROKEN_LINK", f"图层 {l['id']} {l.get('text', '')[:16]}".strip(),
                                 f"跳转目标 {target} 不存在", "请把跳转改到现有画板，或取消跳转")
    seen, queue = {start}, [start]
    while queue:
        for target in out.get(queue.pop(), []):
            if target in names and target not in seen:
                seen.add(target)
                queue.append(target)
    for id_, name in names.items():
        if id_ not in seen:
            report.screen = name
            report.warn("UNREACHABLE", name, "从起始页无法到达", "在可到达的页面上添加指向它的 link")
    report.screen = ""
    return seen


def inside(l, x, y):
    if not (l["x"] <= x <= l["x"] + l["w"] and l["y"] <= y <= l["y"] + l["h"]):
        return False
    if l["kind"] in ("ellipse", "circle"):
        rx, ry = l["w"] / 2, l["h"] / 2
        return ((x - l["x"] - rx) / rx) ** 2 + ((y - l["y"] - ry) / ry) ** 2 <= 1
    return True


def painted(l):
    """The visible extent, so an oversized text box does not count as an overlap."""
    w = min(l["w"], text_width(l["text"], l["h"], l.get("weight", 700))) if l["kind"] == "text" else l["w"]
    x = l["x"] + round((l["w"] - w) * {"center": .5, "right": 1}.get(l.get("align"), 0))
    return x, l["y"], x + w, l["y"] + l["h"]


def backdrop(paper, layers, i, box):
    """Colour behind a text, or None over an image."""
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    for l in reversed(layers[:i]):
        if l["kind"] in ("rect", "button", "ellipse", "circle", "image") and l["opacity"] >= 60 and inside(l, x, y):
            return None if l["kind"] == "image" else l["ink"]
    return paper


def ragged(texts):
    """Three texts of one style, evenly one below the other, that nearly share a right edge and no left edge."""
    ends = [(b, i, (l["h"], l.get("weight", 700))) for i, l, b in texts if l.get("align", "left") == "left" and l["w"] < b[2] - b[0] + 30
            # Only what ends its row can look ragged.
            and not any(o[0] >= b[2] and o[0] < b[2] + 40 and o[1] < b[3] and o[3] > b[1] for _, _, o in texts)]
    ends.sort(key=lambda t: t[0][1])
    for k, (a, i, look) in enumerate(ends):
        group = [(a, i)]
        for b, j, other in ends[k + 1:]:
            step = b[1] - group[-1][0][1]
            if other == look and abs(b[2] - a[2]) <= 14 and step > 2 and (
                    len(group) == 1 or abs(step - (group[1][0][1] - a[1])) <= 8):
                group.append((b, j))
        left, right = zip(*((b[0], b[2]) for b, _ in group))
        # Two alike at the left is a column that starts there.
        if len(group) > 2 and max(right) - min(right) > 2 and len({round(x / 3) for x in left}) == len(group):
            return [i for _, i in group]
    return []


def off_centre(i, layers, boxes, width, paper):
    """How far a text that means to be in the middle of its shape, or a large number of the page, is from it."""
    l, box = layers[i], boxes[i]
    holder = next((k for k in range(i - 1, -1, -1) if layers[k]["kind"] in ("rect", "circle", "ellipse")
                   and boxes[k][0] <= box[0] and box[2] <= boxes[k][2]
                   and boxes[k][1] <= box[1] and box[3] <= boxes[k][3]), None)
    if holder is None:
        a, alone = (0, 0, width, 0), l["h"] >= 40 and l["text"][:1].isdigit()
    else:
        a, shape = boxes[holder], layers[holder]
        if not shape["stroke"] and shape["ink"] == backdrop(paper, layers, holder, a):
            return 0  # Only a tap area: nobody sees its middle.
        near = [k for k in range(len(layers)) if k not in (i, holder) and boxes[k][0] >= a[0] and boxes[k][2] <= a[2]
                and boxes[k][1] < box[3] and boxes[k][3] > box[1] and boxes[k][1] >= a[1]
                and (k > holder or layers[k]["kind"] != "rect")]
        short = shape["h"] <= 56 and shape["w"] <= 160 and box[3] - box[1] > shape["h"] / 5
        alone = not near and (shape["kind"] in ("circle", "ellipse") or shape["w"] == shape["h"] <= 2 * (shape["radius"] or 0)
                              or short)
    left, right = box[0] - a[0], a[2] - box[2]
    # Far from the middle is a choice. A little off is a mistake.
    off = (left - right) / 2
    return round(off) if alone and 2 < abs(off) <= max(8, l["h"] / 2) and min(left, right) >= 0 else 0


def pokes_out(card, l, box):
    """Whether a corner of something on a rounded card reaches past the card's own corner."""
    x0, y0, x1, y1 = card["x"], card["y"], card["x"] + card["w"], card["y"] + card["h"]
    if box[0] < x0 or box[1] < y0 or box[2] > x1 or box[3] > y1:
        return False
    r = min(card["radius"], card["w"] / 2, card["h"] / 2)
    cut = min(l["radius"], l["w"] / 2, l["h"] / 2) * (1 - math.sqrt(.5))
    for x, cx, dx in ((box[0] + cut, x0 + r, -1), (box[2] - cut, x1 - r, 1)):
        for y, cy, dy in ((box[1] + cut, y0 + r, -1), (box[3] - cut, y1 - r, 1)):
            if (x - cx) * dx > 0 and (y - cy) * dy > 0 and math.hypot(x - cx, y - cy) > r + 1.5:
                return True
    return False


def emptiest(layers, boxes, width, height):
    """The tallest band of a phone screen without anything in it."""
    spans = sorted((b[1], b[3]) for l, b in zip(layers, boxes) if l["kind"] in ("text", "button", "image", "line", "path")
                   or l["h"] < height * .45)
    best, at = (0, 0, 0), 0
    for top, bottom in spans + [(height, height)]:
        # A main action pinned to the bottom of the screen may leave more room above it.
        if top - at > height * (.35 if top == height else .42):
            best = max(best, (top - at, at, top))
        at = max(at, bottom)
    return best


def review(report, paper, layers, labels=None, size=None):
    """Heuristic review of visible layers in drawing order. Every finding is a warning.
    size is the board's (width, height); without it nothing is said about the page as a whole."""
    labels = labels or {}
    layers = [l for l in layers if l["kind"] != "group"]
    boxes = [painted(l) for l in layers]

    def label(l):
        return labels.get(l["id"]) or f"图层 {l['id']} {l['kind']}" + (f" “{l['text'][:16]}”" if l["text"] else "")

    texts = [(i, l, boxes[i]) for i, l in enumerate(layers) if l["kind"] == "text"]
    column = ragged(texts)
    if column:
        report.warn("RAGGED_RIGHT", label(layers[column[0]]), f"这一列 {len(column)} 个文字的右边没有对齐",
                    "给这一列相同的 width，并设置 align=right")
    for i, l, _ in texts:
        off = off_centre(i, layers, boxes, size[0] if size else 0, paper) if l.get("align", "left") == "left" else 0
        if off:
            report.warn("OFF_CENTRE", label(l), f"文字偏{'右' if off > 0 else '左'}约 {abs(off)}，没有居中",
                        "把文字的 width 设为与底图相同并写 align=center，或让容器 align=center、justify=center")
    for i, card in enumerate(layers):
        if card["kind"] != "rect" or card["radius"] < 8 or card["w"] < 160:
            continue  # Smaller ones are mostly parts of a drawing.
        behind = backdrop(paper, layers, i, boxes[i])
        for k in range(i + 1, len(layers)):
            l = layers[k]
            if l["kind"] in ("rect", "image") and l["opacity"] >= 20 and (l["kind"] == "image" or l["ink"] != card["ink"] and (card["stroke"] or l["ink"] != behind)) \
                    and pokes_out(card, l, boxes[k]):
                report.warn("SQUARE_CORNER", label(l), f"方角伸出了 {label(card)} 的圆角",
                            "给外框 padding，让它离开边缘，或给它相同的 radius")
    for k, (_, l, a) in enumerate(texts):
        for _, m, b in texts[k + 1:]:
            if l["h"] == m["h"] >= 24 and l["h"] <= b[1] - a[1] < l["h"] * 1.14 and min(a[2], b[2]) > max(a[0], b[0]):
                report.warn("TIGHT_LINES", label(l), f"大标题两行只隔 {b[1] - a[1] - l['h']}，看着挤在一起", "line_height 至少 1.2，或给 gap")
    if size and size[0] <= 600:
        tall, top, bottom = emptiest(layers, boxes, *size)
        if tall:
            report.warn("EMPTY_AREA", report.screen, f"从 y={top} 到 {bottom} 有 {tall} 高的空白",
                        "用需求里的真实内容补足，或把内容分布开；有意留白可以保留")
    for i, l in enumerate(layers):
        a = boxes[i]
        words = l["kind"] in ("text", "button")
        if l["kind"] == "path" and l["stroke"]:
            back = backdrop(paper, layers, i, a)
            if back is not None and contrast(l["stroke_ink"], back) < 1.4:
                report.warn("FAINT_LINE", label(l), f"线 {swatch(l['stroke_ink'])} 在 {swatch(back)} 上几乎看不见", "换一个更深或更亮的 color")
        if words:
            size = l["h"] if l["kind"] == "text" else 16
            need = text_width(l["text"], size, l.get("weight", 700) if l["kind"] == "text" else 600)
            if need > l["w"]:
                report.warn("TEXT_OVERFLOW", label(l), f"文字约宽 {need}，只有 {l['w']}", "增大 width、缩短文字或减小字号")
            front, back = (l["stroke_ink"], l["ink"]) if l["kind"] == "button" else \
                (l["ink"], backdrop(paper, layers, i, a))
            floor = 3 if size >= 19 else 4.5
            if back is not None and contrast(front, back) < floor:
                best = readable(back)
                report.warn("LOW_CONTRAST", label(l), f"{swatch(front)} 在 {swatch(back)} 上对比度仅 "
                            f"{contrast(front, back):.1f}，需要 {floor}",
                            f"把文字颜色改为 {NAMES[best]}（{contrast(best, back):.1f}）")
        if l["action"] and (l["w"] < 44 or l["h"] < 44):
            report.warn("SMALL_TARGET", label(l), f"点击区域 {l['w']}×{l['h']} 小于 44×44",
                        "改用 button，或把 link 放到高度至少 44 的 frame 上")
        area = (a[2] - a[0]) * (a[3] - a[1])
        for top, b in zip(layers[i + 1:], boxes[i + 1:]):
            w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
            if l["kind"] == top["kind"] == "text":
                # Letters fill their box down to the last pixel, and start a fifth below its top.
                need = round(max(3, .28 * max(l["h"], top["h"]) - .2 * (top if a[1] < b[1] else l)["h"]))
                above = w > 2 and -need < h <= 2 and l["h"] != top["h"]
                if above or h > 6 and -3 < w <= 2 and min(len(l["text"]), len(top["text"])) > 1:
                    report.warn("TOUCHING_TEXT", label(l), f"与 {label(top)} 几乎贴在一起", f"把两者之间的 gap 改为至少 {max(8, need + 2)}")
            if l["kind"] == top["kind"] == "rect" and w > 200 and -8 < h < -1 and min(l["h"], top["h"]) > 80 \
                    and all(k["stroke"] or k["ink"] != backdrop(paper, layers, layers.index(k), c) for k, c in ((l, a), (top, b))):
                report.warn("TOUCHING_BOX", label(l), f"与 {label(top)} 只隔 {-h}", "两块之间留 12 到 24")
            if w <= 0 or h <= 0:
                continue
            if words and top["kind"] in ("text", "button") and w > 2 and h > 2:
                report.warn("OVERLAP", label(l), f"与 {label(top)} 重叠 {w}×{h}", "移开其中一个，或放进同一个 frame 自动排列")
            elif words and top["kind"] in ("rect", "image") and top["opacity"] >= 60 and w * h > area / 2:
                report.warn("COVERED", label(l), f"被 {label(top)} 遮挡", "把遮挡的形状移到更前的顺序（先画），或移开")
            elif l["action"] and top["action"] and w * h == area:
                report.warn("COVERED_HOTSPOT", label(l), f"点击区域被 {label(top)} 完全覆盖", "移开上层对象或取消其跳转")
