"""Compile a nested screen description into Blood Canvas boards.

The editor stores absolutely positioned single-line layers. This module does the
layout a language model is bad at: wrapping, sizing, spacing and link resolution.
The app's own Blood code stays the final judge of what is valid.
"""
import difflib
import math
import re

import icons
from lint import Report, flow, review, text_width
from palette import between, contrast, legible, muted, readable, tint
from segments import breaks

LOOK = {"fill", "radius", "stroke", "stroke_width"}
DEPTH = {"shadow", "fill_to"}
CURVE = {"color", "stroke", "stroke_width", "smooth", "fill", "dots"}
COMMON = {"type", "name", "at", "x", "y", "width", "height", "opacity", "link", "action"}
FIELDS = {
    "frame": COMMON | LOOK | DEPTH | {"range", "children", "direction", "gap", "padding", "align", "justify"},
    "text": (COMMON | {"text", "size", "color", "line_height", "weight", "align"}) - {"height"},
    "button": COMMON | LOOK | DEPTH | {"text", "color", "icon"},
    "icon": {"type", "name", "x", "y", "opacity", "link", "action", "icon", "size", "color"},
    "rect": COMMON | LOOK | DEPTH,
    "ellipse": (COMMON | LOOK) - {"radius"},
    "circle": (COMMON | LOOK | DEPTH | {"size"}) - {"radius"},
    "line": COMMON | {"fill"},
    "path": COMMON | CURVE | {"points"},
    "sparkline": COMMON | CURVE | {"values", "min", "max", "text", "limits"},
    "ring": (COMMON | {"value", "size", "color", "stroke_width", "fill", "text", "label"}),
    "input": COMMON | LOOK | {"label", "value", "placeholder", "color", "icon"},
    "list_row": COMMON | LOOK | DEPTH | {"title", "subtitle", "trailing", "color", "icon"},
    "spacer": {"type", "name", "height", "width"},
}
SCREEN = {"name", "width", "height", "background", "children", "gap", "padding", "align", "justify"}
TYPE_ALIASES = {"row": ("frame", "row"), "column": ("frame", "column"), "stack": ("frame", "column"),
                "chart line": ("sparkline", None), "chart_line": ("sparkline", None), "line_chart": ("sparkline", None),
                "polyline": ("path", None), "curve": ("path", None), "divider": ("line", None), "rectangle": ("rect", None)}
MAX_LAYERS, MAX_NODES, MAX_DEPTH = 256, 4000, 24
MAX_POINTS = 200
GROWS = ("rect", "line", "ellipse", "path", "sparkline")  # As wide as their column unless they say otherwise.

CLOSING = re.escape("，。！？、；：）」』】》〉”’…,.!?;:)]}%")
OPENING = "（「『【《〈“‘"
UNIT = re.compile(rf"[{OPENING}]*(?:[^\s\u2e80-\uffef]+|\S)[{CLOSING}]*|\s+")


def moment(value):
    """A place on a scale: a number, or a time of the day in minutes."""
    if isinstance(value, str) and (m := re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", value)):
        return int(m[1]) * 60 + int(m[2])
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None


SHARE = re.compile(r"(\d{1,3}(?:\.\d+)?)%")
SINK = .1  # How far below the middle of its box a text looks, as a share of its size.


def fits(text, size, width, weight=700):
    return text_width(text, size, weight) <= width and len(text.encode()) <= MAX_LAYERS


CODE = re.compile(r" {2,}[!-~]")


def units(text):
    """The parts of a text that a line may end after: words, with their punctuation, and the spaces between them."""
    found, at, inside = [], 0, breaks(text)
    for unit in UNIT.findall(text):
        if found and (at in inside or unit[0] == "·"):
            # "a · b" and "a·b" break after the dot, never before it.
            space = found.pop() if unit[0] == "·" and len(found) > 1 and found[-1].isspace() else ""
            found[-1] += space + unit
        else:
            found.append(unit)
        at += len(unit)
    return found


def wrap(text, size, width, weight=700):
    """Break into lines that fit, and leave no last line with only a word."""
    lines, least = [], max(2.6, min(4.6, width / size / 6)) * size
    for paragraph in text.split("\n"):
        found = fill_lines(paragraph, size, width, weight)
        if 1 < len(found) and text_width(found[-1], size, weight) < least:
            for narrow in range(width - size // 2, width // 2, -max(1, size // 2)):
                other = fill_lines(paragraph, size, narrow, weight)
                if len(other) != len(found):
                    break
                if text_width(other[-1], size, weight) >= least:
                    found = other
                    break
        lines += found
    return lines


def fill_lines(paragraph, size, width, weight):
    """One paragraph as lines, keeping words together and closing punctuation off line starts."""
    lines, line = [], " " * (len(paragraph) - len(paragraph.lstrip(" ")))
    for unit in units(paragraph.lstrip(" ")):
        if fits(line + unit.rstrip(), size, width, weight):
            line += unit
            continue
        if line.strip():
            lines.append(line.rstrip())
        line = ""
        for c in unit.lstrip():
            if line and not fits(line + c, size, width, weight):
                lines.append(line)
                line = ""
            line += c
    return lines + [line.rstrip()]


class Stop(Exception):
    """A problem was already recorded, and this subtree cannot be laid out."""


class Node:
    root = False
    fill = False
    natural = None
    link = None
    single = False  # Its words never take a second line.
    grows = False  # Its height is the least it has.
    peak = False  # Words for the highest point of the line beside them.
    later = 0  # How much lower it starts, to be level with its like in the card beside it.
    tall = None  # The height it shares with the cards beside it.
    share = ()  # Where on the scale of its frame it begins and ends.
    short = None  # The height a chart was given, while it is drawn higher.

    def __init__(self, raw, label, kind):
        self.raw, self.label, self.kind = raw, label, kind
        self.children, self.lines = [], []
        self.x = self.y = self.w = self.h = 0

    def get(self, key, default=None):
        value = self.raw.get(key)
        return default if value is None else value

    @property
    def absolute(self):
        return self.get("x") is not None or self.get("y") is not None


class Compiler:
    def __init__(self, report):
        self.r = report
        self.count = 0
        self.links = {}
        self.sparing = False
        self.tinted = set()  # Lines whose fill is a layer of its own, below every line.

    # -- reading ---------------------------------------------------------

    def number(self, n, key, default, low=0, high=4096):
        value = n.get(key, default)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
                or not low <= round(value) <= high:
            self.r.error("BAD_VALUE", n.label, f"{key}={str(value)[:40]} 无效", f"{key} 需为 {low}–{high} 的数字")
            return default if isinstance(default, int) else max(1, low)
        return round(value)

    def choice(self, n, key, default, options):
        value = n.get(key, default)
        if value not in options:
            self.r.error("BAD_VALUE", n.label, f"{key}={str(value)[:40]!r} 无效", f"{key} 可选：" + ", ".join(str(o) for o in options if o))
            return default
        return value

    def extent(self, n, key):
        """A number, 'fill', 'hug', or None when not given."""
        value = n.get(key)
        if isinstance(value, str):
            value = {"100%": "fill", "auto": "hug", "stretch": "fill"}.get(value, value)
            if value in ("fill", "hug"):
                return value
            if key == "width" and SHARE.fullmatch(value):
                return None  # Known once its container is. See layout_frame().
            self.r.error("BAD_VALUE", n.label, f"{key}={value[:40]!r} 无效", f'{key} 使用数字、"fill" 或 "hug"')
            return None
        return None if value is None else self.number(n, key, None, 1)

    def string(self, n, key):
        value = n.get(key, "")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            value = str(value)
        if not isinstance(value, str) or len(value) > 4000:
            self.r.error("BAD_VALUE", n.label, f"{key} 需为不超过 4000 字的文本", "改为普通字符串")
            return ""
        value = value.replace("\r\n", "\n").replace("\t", "  ")
        value = "".join(c for c in value if ord(c) >= 32 and ord(c) != 127 or c == "\n")
        # Two spaces before Latin letters or signs are the indentation of code. Any others are a slip.
        return "\n".join(line if CODE.match(line) else line.strip() for line in value.rstrip().split("\n")).strip("\n")

    def fields(self, raw, allowed, label):
        for key in raw:
            if key not in allowed:
                near = difflib.get_close_matches(key, allowed, 1)
                self.r.error("UNKNOWN_FIELD", label, f"不支持字段 {key[:60]!r}",
                             (f"是否想用 {near[0]}？" if near else "") + "可用字段：" + ", ".join(sorted(allowed)))

    def read(self, raw, where, depth=0):
        self.count += 1
        if self.count > MAX_NODES or depth > MAX_DEPTH:
            self.r.error("TOO_COMPLEX", where, "节点过多或嵌套过深", f"每次最多 {MAX_NODES} 个节点、{MAX_DEPTH} 层嵌套")
            raise Stop
        if not isinstance(raw, dict):
            self.r.error("BAD_NODE", where, "节点需为对象", '例如 {"type":"text","text":"标题","size":32}')
            raise Stop
        raw = dict(raw)
        kind = raw.get("type") or ("frame" if "children" in raw else None)
        if isinstance(kind, str) and kind in TYPE_ALIASES:
            kind, direction = TYPE_ALIASES[kind]
            if direction:
                raw.setdefault("direction", direction)
        name = raw.get("name")
        if not isinstance(kind, str) or kind not in FIELDS:
            self.r.error("UNKNOWN_TYPE", str(name or where)[:80], f"不支持的节点类型 {str(raw.get('type'))[:40]!r}",
                         "可用类型：" + ", ".join(FIELDS) + "。图片请先用 rect 占位")
            raise Stop
        shown = next((raw[k] for k in ("text", "title", "label", "placeholder") if isinstance(raw.get(k), str)), "")
        label = name if isinstance(name, str) and name else f"{where} {kind}" + (f" “{shown[:16]}”" if shown else "")
        n = Node(raw, label[:80], kind)
        self.fields(raw, FIELDS[kind], n.label)
        self.read_link(n)
        if kind == "input":
            return self.read_input(n, where, depth)
        if kind == "sparkline" and (raw.get("text") or raw.get("limits")):
            return self.read_marked(n, where, depth)
        if kind == "ring":
            return self.read_ring(n, where, depth)
        if kind == "list_row":
            return self.read_list_row(n, where, depth)
        if kind == "frame":
            self.read_frame(n, where, depth)
        elif kind in ("text", "button"):
            self.read_words(n)
        elif kind == "circle":
            n.raw["size"] = n.get("size", n.get("width", n.get("height")))
            if n.raw["size"] is None:
                self.r.error("MISSING_SIZE", n.label, "圆形缺少尺寸", "添加 size，例如 48")
                raise Stop
            n.side = self.number(n, "size", None, 1)
        elif kind == "icon":
            n.side = self.number(n, "size", 24, 8, 512)
            n.icon = self.icon(n)
        elif kind in ("path", "sparkline"):
            self.read_curve(n)
        return n

    def read_curve(self, n):
        """The points of a path as the app keeps them: ten-thousandths of the box, x and y in turn."""
        def wrong(message, fix):
            self.r.error("BAD_VALUE", n.label, message, fix)
            raise Stop

        def plain(v):
            return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
        if n.kind == "sparkline":
            values = n.get("values")
            if not isinstance(values, list) or not 2 <= len(values) <= MAX_POINTS or not all(map(plain, values)):
                wrong("values 无效", f"values 是 2–{MAX_POINTS} 个数字，从左到右，例如 [12, 18, 15, 24]")
            low, high = (n.get(key, pick(values)) for key, pick in (("min", min), ("max", max)))
            if not plain(low) or not plain(high) or low > min(values) or high < max(values) or low >= high and len(set(values)) > 1:
                wrong("min、max 没有包住 values", "min 不大于最小值，max 不小于最大值；不写就取最小值和最大值")
            points = [(i / (len(values) - 1), .5 if low >= high else 1 - (v - low) / (high - low)) for i, v in enumerate(values)]
        else:
            points = n.get("points")
            if not isinstance(points, list) or not 2 <= len(points) <= MAX_POINTS or not all(
                    isinstance(p, (list, tuple)) and len(p) == 2 and all(plain(v) and 0 <= v <= 1 for v in p) for p in points):
                wrong("points 无效", f"points 是 2–{MAX_POINTS} 个 [x,y]，都在 0–1 之间，0,0 是左上角，例如 [[0,0.8],[0.5,0.3],[1,0]]")
        n.points = [round(v * 10000) for p in points for v in p]
        n.smooth = n.get("smooth", n.kind == "sparkline")
        if not isinstance(n.smooth, bool):
            wrong("smooth 无效", "smooth 使用 true 或 false")
        dots = n.get("dots", "none")
        dots = {True: "both", False: "none"}[dots] if isinstance(dots, bool) else dots
        if dots not in ("none", "start", "end", "both"):
            wrong(f"dots={str(dots)[:40]!r} 无效", 'dots 可选 "start"、"end"、"both"')
        n.dots = dict(tail="dot" if dots in ("start", "both") else "", head="dot" if dots in ("end", "both") else "")
        fill = n.get("fill", False)
        n.area = fill is not False and not (isinstance(fill, str) and fill.strip().lower() in ("none", "transparent"))
        if n.area and any(a > b for a, b in zip(n.points[::2], n.points[2::2])):
            wrong("只有一直向右走的线才能填充下方", "删除 fill，或让 points 的 x 从小到大")
        if n.get("height") is None:
            if n.kind == "path":
                self.r.error("MISSING_SIZE", n.label, "path 缺少高度", "添加 height，例如 160")
                raise Stop
            n.raw["height"] = 48

    def icon(self, n):
        if n.get("icon") is None and n.kind != "icon":
            return ""
        found, near = icons.find(n.get("icon"))
        if not found:
            self.r.error("UNKNOWN_ICON", n.label, f"没有图标 {str(n.get('icon'))[:40]!r}",
                         "改用相近的：" + ", ".join(near) if near else "可用图标：" + ", ".join(icons.NAMES))
        return found

    def read_words(self, n):
        n.text, n.size = self.string(n, "text"), 16
        n.icon = self.icon(n) if n.kind == "button" else ""
        if not n.text and n.get("icon") is not None:
            return
        if not n.text:
            self.r.error("EMPTY_TEXT", n.label, "text 为空", "填写要显示的文字，或删除节点")
            raise Stop
        if n.kind == "button":
            n.text = " ".join(n.text.split())
            if len(n.text.encode()) > 256:
                self.r.error("TEXT_TOO_LONG", n.label, "按钮文字超过 256 字节", "缩短按钮文字")
            return
        n.size = self.number(n, "size", 16, 8, 160)
        spacing = n.get("line_height", 1.4)
        if isinstance(spacing, bool) or not isinstance(spacing, (int, float)) or not 1 <= spacing <= 3:
            self.r.error("BAD_VALUE", n.label, "line_height 无效", "使用 1–3 的倍数，例如 1.4")
            spacing = 1.4
        if n.size >= 24:
            spacing = max(spacing, 1.22)  # Lines of a large title would touch.
        n.lead, n.spacing = round(n.size * (spacing - 1)), round(spacing * 100)
        # Headings are bold and running text is regular unless the design says otherwise.
        n.weight = int(self.choice(n, "weight", 700 if n.size >= 20 else 400, (400, 500, 600, 700)))
        n.side = self.choice(n, "align", None, (None, "left", "center", "right"))

    def read_link(self, n):
        action, link = n.get("action"), n.get("link")
        if action is None and link is None:
            return
        if action is not None and link is not None:
            self.r.error("BAD_VALUE", n.label, "action 与 link 只能选一个", "删除其中一个")
        elif action is not None:
            if action in ("back", "reset"):
                n.link = action, 0
            else:
                self.r.error("BAD_VALUE", n.label, f"action={str(action)[:40]!r} 无效", '使用 "back" 或 "reset"，跳转请用 link')
        elif not isinstance(link, str) or not link.strip():
            self.r.error("BROKEN_LINK", n.label, "link 需为目标页面名称", "填写本次提交的某个 screen.name")
        elif link.strip().lower() in self.links:
            n.link = "navigate", self.links[link.strip().lower()][0]
        elif link.strip().lower() in ("back", "reset"):
            n.link = link.strip().lower(), 0
        else:
            names = [name for _, name in self.links.values()]
            near = difflib.get_close_matches(link.strip(), names, 1, .4)
            self.r.error("BROKEN_LINK", n.label, f"找不到页面 {link[:60]!r}",
                         (f"是否为 {near[0]!r}？" if near else "") + "可用页面：" + "、".join(names))

    def read_frame(self, n, where, depth):
        n.direction = self.choice(n, "direction", "column", ("column", "row", "free"))
        scale = self.scale(n) if n.get("range") is not None else None
        if scale:
            n.direction = "free"
        n.gap = self.number(n, "gap", 12)
        n.pad = self.padding(n)
        n.align = self.choice(n, "align", "center" if n.direction == "row" else "stretch",
                              ("start", "center", "end", "stretch"))
        n.justify = self.choice(n, "justify", "start", ("start", "center", "end", "between"))
        children = n.get("children", [])
        if not isinstance(children, list):
            self.r.error("BAD_VALUE", n.label, "children 需为数组", "使用 [节点, …]")
            return
        for i, child in enumerate(children):
            try:
                n.children.append(self.read(child, f"{where}.{i + 1}" if where else str(i + 1), depth + 1))
            except Stop:
                continue
            if scale and n.children[-1].get("at") is not None:
                self.put(n, n.children[-1], *scale)

    def scale(self, n):
        """The first and the last value of a frame whose children stand at times or values."""
        ends = n.get("range")
        ends = [moment(v) for v in ends] if isinstance(ends, list) and len(ends) == 2 else [None]
        if None not in ends and isinstance(n.raw["range"][0], str) and ends[1] <= ends[0]:
            ends[1] += 24 * 60  # Past midnight.
        if None in ends or ends[1] <= ends[0]:
            self.r.error("BAD_VALUE", n.label, "range 无效", 'range 是刻度的两头，例如 ["08:00","20:00"] 或 [0,100]')
            raise Stop
        n.raw["width"] = n.get("width", "fill")
        return ends

    def put(self, n, c, low, high):
        """Where on the scale a child begins and ends, as shares of the width."""
        given = c.get("at") if isinstance(c.get("at"), list) else [c.get("at")]
        places = [moment(v) for v in given]
        if None in places or len(places) not in (1, 2):
            self.r.error("BAD_VALUE", c.label, "at 无效", 'at 是刻度上的位置 "10:00"，或起止 ["09:00","12:00"]')
            return
        if high > 24 * 60 and isinstance(given[0], str):
            places = [v + 24 * 60 if v < low else v for v in places]
        c.share = [max(0, min(1, (v - low) / (high - low))) for v in places]
        if len(places) == 2:
            if n.get("height") is not None:
                c.raw["height"] = c.get("height", "fill")
            waiting = [c]
            while waiting:
                k = waiting.pop()
                waiting += k.children
                k.single = k.kind == "text" or k.single  # A block is as long as it takes, and its words have to fit.

    def padding(self, n):
        value = n.get("padding", 0)
        values = value if isinstance(value, list) else [value]
        if len(values) not in (1, 2, 4) or any(isinstance(v, bool) or not isinstance(v, (int, float))
                                               or not 0 <= v <= 4096 for v in values):
            self.r.error("BAD_VALUE", n.label, "padding 无效", "使用数字、[上下, 左右] 或 [上, 右, 下, 左]")
            return 0, 0, 0, 0
        return tuple(([round(v) for v in values] * 4)[:4])

    def composite(self, n, raw, where, depth):
        raw.update({k: n.raw[k] for k in ("x", "y", "width", "opacity") if n.get(k) is not None})
        made = self.read(raw, where, depth)
        made.label = n.label
        return made

    def read_input(self, n, where, depth):
        value, hint, label = (self.string(n, k) for k in ("value", "placeholder", "label"))
        field = dict(type="frame", name=n.label, direction="row", padding=[0, 16], width="fill",
                     height=n.get("height", 48), radius=n.get("radius", 10), fill=n.get("fill", "white"),
                     stroke=n.get("stroke", "silver"), stroke_width=n.get("stroke_width", 1), children=[])
        if n.get("icon") is not None:
            field["children"].append(dict(type="icon", name=n.label, icon=n.raw["icon"], size=20, color="muted"))
        if value or hint:
            field["children"] += [dict(type="text", name=n.label, text=value or hint, width="fill",
                                      color=n.get("color", None if value else "muted"))]
        parts = [dict(type="text", name=n.label, text=label, size=14, weight=500)] if label else []
        made = self.composite(n, dict(type="frame", gap=8, width="fill", children=parts + [field]), where, depth)
        made.children[-1].link = n.link
        made.children[-1].grows = True
        if hint and not value and made.children[-1].children:
            made.children[-1].children[-1].single = True
        return made

    def read_marked(self, n, where, depth):
        """A line with words at its highest point."""
        text = " ".join(self.string(n, "text").split())
        height = max(self.number(n, "height", 120, 1), 60)
        line = {k: v for k, v in n.raw.items() if k not in ("text", "limits", "at", "x", "y", "width", "opacity", "link", "action", "height")}
        top = 26 if text else 0
        limits = self.limits(n, line, top, height - top) if n.get("limits") else []
        words = [dict(type="frame", x=0, y=0, children=[dict(type="text", name=n.label, text=text, size=12, weight=600, color=n.get("color"))])] if text else []
        made = self.composite(n, dict(type="frame", direction="free", height=height, children=[
            *limits, dict(line, x=0, y=top, width="fill", height=height - top), *words]), where, depth)
        made.raw.setdefault("width", "fill")
        if text:
            made.children[-1].peak = True
        made.link = n.link
        return made

    def limits(self, n, line, top, height):
        """A line across a chart at each value that matters, with its words on the side where the curve is not."""
        given, values = n.get("limits"), n.get("values")
        given = [given] if isinstance(given, dict) else given
        good = isinstance(given, list) and all(isinstance(g, dict) and type(g.get("value")) in (int, float) and math.isfinite(g["value"]) for g in given)
        if not good or not isinstance(values, list) or not values or not all(type(v) in (int, float) and math.isfinite(v) for v in values):
            self.r.error("BAD_VALUE", n.label, "limits 无效", '例如 "limits":[{"value":8,"text":"报警 8°C","color":"#dc2626"}]')
            raise Stop
        given = given[:3]
        for key, pick in ("min", min), ("max", max):
            # The scale reaches as far as its limits.
            line[key] = pick(([line[key]] if type(line.get(key)) in (int, float) else []) + values + [g["value"] for g in given])
        low, span, made = line["min"], line["max"] - line["min"] or 1, []
        if height > 60 and any(g["value"] >= line["max"] - span * 24 / height and g.get("text") for g in given):
            span = (max(g["value"] for g in given) - low) / (1 - 24 / height) or 1  # Room for the words above it.
            line["max"] = max(line["max"], low + span)
            span = line["max"] - low
        places = {id(g): top + min(height - 1, round(height * (1 - (g["value"] - low) / span))) for g in given}
        for g in given:
            y = places[id(g)]
            # Below its line when there is no room above, or another line is there.
            under = y < 20 or any(0 < y - other < 22 for other in places.values()) and y + 18 <= top + height
            color = g.get("color") or "slate"
            made.append(dict(type="line", x=0, y=y, width="fill", fill=color))
            if (words := " ".join(str(g.get("text") or "").split())) and height >= 80:
                ends = (abs(sum(part) / len(part) - g["value"]) for part in (values[:len(values) // 3 or 1], values[-(len(values) // 3 or 1):]))
                left = next(ends) >= next(ends)
                made.append(dict(type="text", name=n.label, x=0, y=y + 4 if under else y - 20, width="fill", text=words, size=12, weight=600, color=color,
                                 align="left" if left else "right"))
        return made

    def read_ring(self, n, where, depth):
        """A share as part of a circle: a whole circle as the track, an arc on it, and words in the middle."""
        value = n.get("value")
        try:
            share = float(value[:-1]) / 100 if isinstance(value, str) and value.endswith("%") else float(value)
            share = share / 100 if 1 < share <= 100 else share
        except (TypeError, ValueError):
            share = -1
        if not 0 <= share <= 1 or isinstance(value, bool):
            self.r.error("BAD_VALUE", n.label, f"value={str(value)[:40]!r} 无效", "value 是 0–1 的占比，例如 0.68")
            raise Stop
        given = next((n.raw[k] for k in ("size", "width", "height") if isinstance(n.get(k), (int, float))), None)
        if given is None:
            self.r.error("MISSING_SIZE", n.label, "ring 缺少尺寸", "添加 size，例如 96")
            raise Stop
        n.raw["size"] = given
        size = self.number(n, "size", 96, 16, 1024)
        line = min(self.number(n, "stroke_width", max(4, round(size / 11)), 1, 64), size // 3)
        n.raw.pop("width", None)
        color = n.get("color", "blue")

        def arc(part, **more):
            steps, reach = max(2, math.ceil(48 * part)), .5 - line / size / 2
            turns = [2 * math.pi * part * i / steps for i in range(steps + 1)]
            return dict(type="path", name=n.label, x=0, y=0, width=size, height=size, smooth=True, stroke_width=line,
                        points=[[.5 + reach * math.sin(t), .5 - reach * math.cos(t)] for t in turns], **more)
        track = dict(color=n.raw["fill"]) if n.get("fill") is not None else dict(color=color, opacity=16)
        children, room = [arc(1, **track)], round((size - 2 * line) * .84)
        if share:
            children.append(arc(share, color=color))
        lines = []
        for key, most, weight in ("text", round(size * .24), 700), ("label", 13, 400):
            if text := " ".join(self.string(n, key).split()):
                high = max(9, min(most, 40))
                while high > 9 and text_width(text, high, weight) > room:
                    high -= 1
                lines.append(dict(type="text", name=n.label, text=text, size=high, weight=weight, align="center",
                                  **({"color": "muted"} if key == "label" else {})))
        if lines:
            children.append(dict(type="frame", x=0, y=0, width=size, height=size, gap=4, align="center", justify="center", children=lines))
        made = self.composite(n, dict(type="frame", direction="free", children=children), where, depth)
        made.raw.update(width=size, height=size)
        made.link = n.link
        return made

    def read_list_row(self, n, where, depth):
        title, subtitle, trailing = (self.string(n, k) for k in ("title", "subtitle", "trailing"))
        words = [dict(type="text", name=n.label, text=title, weight=500, color=n.get("color"))]
        if subtitle:
            words.append(dict(type="text", name=n.label, text=subtitle, size=13, color=n.get("color", "muted")))
        raw = dict(type="frame", direction="row", padding=[14, 16], width="fill",
                   children=[dict(type="frame", gap=8, width="fill", children=words)])
        raw.update({k: n.raw[k] for k in LOOK | DEPTH | {"height"} if n.get(k) is not None})
        if n.get("icon") is not None:
            raw["children"].insert(0, dict(type="icon", name=n.label, icon=n.raw["icon"], size=22, color=n.get("color")))
        if trailing:
            raw["children"].append(dict(type="text", name=n.label, text=trailing, size=14, align="right", color=n.get("color", "muted")))
        made = self.composite(n, raw, where, depth)
        made.link = n.link
        return made

    # -- layout ----------------------------------------------------------

    def prefer(self, n, words=False):
        """Preferred width when nothing constrains it. Of words alone, whatever width was given."""
        if words:
            return max(text_width(line, n.size, n.weight) for line in n.text.split("\n"))
        if n.natural is not None:
            return n.natural
        given = self.extent(n, "width")
        if n.kind in ("circle", "icon"):
            n.natural = n.side
        elif isinstance(given, int):
            n.natural = given
        elif n.kind == "text":
            n.natural = max(text_width(line, n.size, n.weight) for line in n.text.split("\n"))
        elif n.kind == "button":
            n.natural = text_width(n.text, 16, 600) + 40 + 26 * bool(n.icon) if n.text else 48
        elif n.kind == "frame":
            flowing = [c for c in n.children if not c.absolute]
            if n.direction == "free":
                inner = max([self.number(c, "x", 0, -4096) + self.prefer(c) for c in n.children] or [0])
            elif n.direction == "row":
                inner = sum(map(self.prefer, flowing)) + n.gap * max(0, len(flowing) - 1)
            else:
                inner = max([self.prefer(c) for c in flowing] or [0])
            n.natural = max(1, inner + n.pad[1] + n.pad[3])
        else:
            n.natural = 0 if n.kind == "spacer" else 1
        return n.natural

    def least(self, n):
        """The width below which a number or a word would have to break."""
        if n.kind == "text" and len(n.text) <= 6:
            return self.prefer(n)  # A label is one word.
        if n.kind == "text" and n.single:
            return min(self.prefer(n), 4 * n.size)
        if n.kind == "text":
            return min(self.prefer(n), max((text_width(u.rstrip(), n.size, n.weight) for u in units(n.text)), default=0))
        if n.kind != "frame" or n.direction == "free" or isinstance(self.extent(n, "width"), int):
            return self.prefer(n)
        parts = [self.least(c) for c in n.children if not c.absolute]
        inner = sum(parts) + n.gap * max(0, len(parts) - 1) if n.direction == "row" else max(parts or [0])
        return inner + n.pad[1] + n.pad[3]

    def at_least(self, n):
        """The same for what was given a width: that of its contents."""
        given, natural, n.natural = n.raw.pop("width", None), n.natural, None
        try:
            return self.least(n)
        finally:
            n.natural = natural
            if given is not None:
                n.raw["width"] = given

    def layout(self, n, w, h=None):
        n.w = max(1, w)
        if n.kind == "text":
            if n.single:
                self.one_line(n)
            else:
                self.break_words(n)
            n.h = n.size * len(n.lines) + n.lead * (len(n.lines) - 1)
            return
        if n.kind in ("circle", "icon"):
            n.w = n.h = n.side
            return
        given = self.extent(n, "height")
        h = given if isinstance(given, int) else n.tall if h is None else h
        if n.kind == "frame":
            if n.grows and h is not None and n.children and n.children[-1].kind == "text":
                self.layout_frame(n, None)
                h = max(h, n.h + 24) if n.h > n.children[-1].size * 1.5 else h
            return self.layout_frame(n, h)
        if h is None and n.kind in ("rect", "ellipse"):
            self.r.error("MISSING_SIZE", n.label, f"{n.kind} 缺少高度", "添加 height，例如 120")
        n.h = h if h is not None else {"button": 48, "spacer": 0}.get(n.kind, 1)

    @staticmethod
    def break_words(n):
        """Lines that fit. Short words that nearly fit get a little smaller, and others break where they pause."""
        n.whole = getattr(n, "whole", n.size)
        n.size = n.whole
        n.lines = wrap(n.text, n.size, n.w, n.weight)
        if len(n.lines) < 2 or "\n" in n.text or len(n.text) > 40:
            return
        whole = len(units(n.text)) == 1 or re.fullmatch(r"\d{1,2}:\d{2}\s*[-–—~]\s*\d{1,2}:\d{2}", n.text)
        for size in range(n.size - 1, max(9, round(n.size * (.8 if whole else .92))) - 1, -1):
            if fits(n.text, size, n.w, n.weight):
                n.size, n.lines = size, [n.text]
                return
        parts, lines = n.text.split(" · "), []
        for part in parts if len(parts) > 1 else ():
            if lines and fits(lines[-1] + " · " + part, n.size, n.w, n.weight):
                lines[-1] += " · " + part
            else:
                lines.append(part)
        if len(parts) > 1 and all(fits(line, n.size, n.w, n.weight) for line in lines) and len(lines) <= len(n.lines) + 1:
            n.lines = lines
        elif len(n.lines) == 2:
            for at in reversed(list(re.finditer(r"(?<=[，；：])(?=\S)|(?<=\S)(?=（)|(?<=\S) (?=[\u2e80-\uffef])", n.text))):
                pair = n.text[:at.start()], n.text[at.end():]
                if len(pair[1]) > 2 and not re.search(r"(?<![\d:])\d+$", pair[0]) and all(fits(v, n.size, n.w, n.weight) for v in pair):
                    n.lines = list(pair)
                    return

    @staticmethod
    def one_line(n):
        """Words that do not fit become one step smaller, then end in an ellipsis."""
        n.whole = getattr(n, "whole", n.size)
        n.size, words = n.whole, n.text
        if not fits(words, n.size, n.w, n.weight):
            n.size = max(min(12, n.whole), round(n.whole * .85))
        if not fits(words, n.size, n.w, n.weight):
            while words and not fits(words + "…", n.size, n.w, n.weight):
                words = words[:-1]
            words = words.rstrip(" ·-—，、") + "…"
        n.lines = [words]

    def header(self, root):
        """Mark the names in the bar a page begins with: they stay on one line."""
        n = root
        while n is root or n.kind == "frame" and n.direction == "column" and not n.get("radius"):
            n = next((c for c in n.children if not c.absolute and c.kind != "spacer"), None)
            if n is None:
                return
        if n.kind != "frame" or n.direction != "row" or n.get("radius"):
            return
        words, waiting, tools = [], [n], False
        while waiting:
            c = waiting.pop()
            waiting += c.children
            tools = tools or c.kind in ("icon", "button") or bool(c.link)
            if c.kind == "text":
                words.append(c)
        # Large or long words beside something else are the first section of a page, not its bar.
        if tools and all(c.size <= 32 and len(c.text) <= 60 and "\n" not in c.text for c in words):
            for c in words:
                c.single = True

    def layout_frame(self, n, h):
        top, right, bottom, left = n.pad
        inner = n.w - left - right
        if inner < 1:
            self.r.error("NO_ROOM", n.label, f"宽 {n.w} 容不下左右内边距 {left + right}", "减小 padding 或增大 width")
            inner = 1
        room = None if h is None else max(0, h - top - bottom)
        for c in n.children:
            # A part of the container, as in the fill of a progress bar.
            c.part = getattr(c, "part", None) or isinstance(c.get("width"), str) and SHARE.fullmatch(c.get("width"))
            if c.part:
                c.raw["width"] = max(1, round(inner * min(100, float(c.part[1])) / 100))
        flowing = [c for c in n.children if not c.absolute and n.direction != "free"]
        if len(n.children) == len(flowing) == 1 and left == right > 0 and self.boxed(n) and n.w <= self.prefer(n) \
                and flowing[0].kind == "text" and "\n" not in flowing[0].text and self.prefer(flowing[0]) <= inner:
            self.lean(flowing[0], "center")
        place = self.layout_row if n.direction == "row" else self.layout_column
        content = place(n, flowing, inner, room) + top + bottom
        if n.direction == "free" and self.boxed(n):
            self.keep_inside(n, h)
        for c in n.children:
            if c in flowing:
                continue
            c.x, c.y = self.number(c, "x", 0, -4096), self.number(c, "y", 0, -4096)
            if len(c.share) == 2:
                c.x = round(n.w * c.share[0])
                c.raw["width"] = max(4, round(n.w * c.share[1]) - c.x - 2)
            given = self.extent(c, "width")
            rest = max(1, n.w - c.x)
            stretch = given == "fill" or given is None and c.kind in GROWS
            self.layout(c, given if isinstance(given, int) else rest if stretch else min(self.prefer(c), rest),
                        h - c.y if h is not None and c.get("height") == "fill" else None)
            if len(c.share) == 1:
                c.x = max(0, min(n.w - c.w, round(n.w * c.share[0] - c.w / 2)))
            if n.direction == "free":
                content = max(content, c.y + c.h)
            if n.direction == "column" and self.floats(c) and self.covers(c, flowing):
                self.land(n, c)
                return self.layout_frame(n, h)
        if n.direction == "free":
            self.to_peak(n, h or content)
        n.content = content
        n.h = max(1, content if h is None else h)
        if content > n.h and not n.root:
            self.r.error("FRAME_OVERFLOW", n.label, f"内容高 {content}，容器只有 {n.h}",
                         f"把 height 改为至少 {content}，或删除 height 让容器自适应")

    def to_peak(self, n, h):
        """Words about the highest value of a chart stand right above that point, wherever they were put."""
        lines = [c for c in n.children if c.kind == "sparkline"]
        named = [c for c in n.children if c.peak or c.kind in ("text", "frame") and c.h <= 40 and re.search(r"峰值|最高|\bpeak\b", self.said(c), re.I)
                 and not any(k.kind in ("sparkline", "path") for k in c.children)]
        if not lines or len(named) != 1:
            return
        line, words = next((c for c in lines if c.area), lines[-1]), named[0]
        low = min(range(1, len(line.points), 2), key=lambda i: line.points[i])
        x, y = line.x + line.w * line.points[low - 1] / 10000, line.y + line.h * line.points[low] / 10000
        words.x = max(0, min(n.w - words.w, round(x - words.w / 2)))
        words.y = max(round(y - words.h - 8), min(0, round(y - words.h - 2)))
        if words.y < 0:  # No room above: beside it, where the line falls away.
            words.y = max(0, min(h - words.h, round(y - words.h / 2)))
            words.x = round(x + 12) if x + 12 + words.w <= n.w else max(0, round(x - 12 - words.w))

    def said(self, n):
        return n.text if n.kind == "text" else " ".join(map(self.said, n.children))

    def floats(self, c):
        """A button that hangs above the page."""
        def tapped(k):
            return k.kind == "button" or bool(k.link) or any(map(tapped, k.children))
        return c.kind == "button" or c.kind == "frame" and self.boxed(c) and tapped(c)

    def covers(self, c, flowing):
        def hit(k, x, y):
            x, y = x + k.x, y + k.y
            if k.kind in ("text", "button", "path", "sparkline"):
                return x < c.x + c.w and c.x < x + k.w and y < c.y + c.h and c.y < y + k.h
            return any(hit(m, x, y) for m in k.children)
        return any(hit(k, 0, 0) for k in flowing)

    def land(self, n, c):
        """Below everything else, still at its side, so that it hides no words."""
        middle = c.x + c.w / 2
        raw = {k: v for k, v in c.raw.items() if k not in ("x", "y")}
        raw.update(width=c.w, height=c.h)
        c.raw = raw
        row = self.read(dict(type="row", name=c.label, children=[],
                             justify="start" if middle < n.w * .4 else "end" if middle > n.w * .6 else "center"), "", 1)
        row.children.append(c)
        n.children.remove(c)
        n.children.append(row)

    def keep_inside(self, n, h):
        """The canvas does not cut off a picture at its frame, so lines and large shapes are drawn to end there."""
        for c in list(n.children):
            if c.kind == "path":
                self.cut_path(n, c, h)
                continue
            size = [c.side, c.side] if c.kind == "circle" else [self.extent(c, k) for k in ("width", "height")]
            thin = c.kind == "line" or c.kind == "rect" and any(isinstance(v, int) and v <= 4 for v in size) and max([v for v in size if isinstance(v, int)]) > 20
            if c.link or not thin and (c.kind not in ("ellipse", "circle", "rect") or not all(isinstance(v, int) for v in size) or min(size) <= 20):
                continue
            if thin:
                size = [v if isinstance(v, int) else 1 if k == "y" else 0 for k, v in zip("xy", size)]
                at = [self.number(c, k, 0, -4096) for k in "xy"]
                if at[0] >= n.w or h and at[1] >= h or size[0] and at[0] + size[0] <= 0 or at[1] + size[1] <= 0:
                    n.children.remove(c)
                    continue
            for k, length, limit in ("x", size[0], n.w), ("y", size[1], h):
                at = self.number(c, k, 0, -4096)
                if not limit or not length or at >= limit or at + length <= 0 or at >= 0 and at + length <= limit:
                    continue
                if c.kind == "circle":
                    c.raw[k] = max(0, min(at, limit - length))
                else:
                    c.raw[k], c.raw["width" if k == "x" else "height"] = max(0, at), min(limit, at + length) - max(0, at)

    def cut_path(self, n, c, h):
        """End a path where it leaves the frame. One that comes back goes on as another path."""
        x, y, tall = self.number(c, "x", 0, -4096), self.number(c, "y", 0, -4096), self.extent(c, "height")
        wide = self.extent(c, "width")
        wide = wide if isinstance(wide, int) else max(1, n.w - x)
        if c.link or not isinstance(tall, int) or x >= 0 and y >= 0 and x + wide <= n.w and (not h or y + tall <= h):
            return
        x0, y0, x1, y1 = 0, 0, n.w, h or max(y + tall, 1)
        spots = [(x + wide * a / 10000, y + tall * b / 10000) for a, b in zip(c.points[::2], c.points[1::2])]
        runs = []
        for i, ((ax, ay), (bx, by)) in enumerate(zip(spots, spots[1:])):
            start, end = 0., 1.
            for at, step, low, high in (ax, bx - ax, x0, x1), (ay, by - ay, y0, y1):
                if c.area and low == y0 and at is ay and high == y1:
                    continue  # What is tinted below a line is bounded by the frame's sides; its height is dealt with below.
                if not step:
                    start = start if low <= at <= high else 2
                    continue
                near, far = sorted(((low - at) / step, (high - at) / step))
                start, end = max(start, near), min(end, far)
            if start >= end:
                continue
            piece = [(ax + (bx - ax) * t, ay + (by - ay) * t) for t in (start, end)]
            if runs and runs[-1][0] == i - 1 and start == 0 and runs[-1][1]:
                runs[-1][2].append(piece[1])
                runs[-1][0], runs[-1][1] = i, end == 1
            else:
                runs.append([i, end == 1, piece])
        left, top = max(x, x0), max(y, y0)
        width, height = max(1, min(x + wide, x1) - left), max(1, min(y + tall, y1) - top)
        place, dots = n.children.index(c), c.dots
        made = []
        for _, _, run in runs:
            part = Node(dict(c.raw, x=left, y=top, width=width, height=height), c.label, "path")
            part.points = [max(0, min(10000, round(v * 10000))) for a, b in run for v in ((a - left) / width, (b - top) / height)]
            part.smooth, part.area = c.smooth, c.area
            part.dots = dict(tail=dots["tail"] if run[0] == spots[0] else "", head=dots["head"] if run[-1] == spots[-1] else "")
            made.append(part)
        n.children[place:place + 1] = made

    def match_heading(self, flowing):
        """The headings of a table whose rows end in something without a heading keep to their columns."""
        def parts(row):
            return [c for c in row.children if not c.absolute]

        def first_row(c):
            while c.kind == "frame" and c.direction == "column" and parts(c):
                c = parts(c)[0]
            return c if c.kind == "frame" and c.direction == "row" else None
        rows = [r for r in map(first_row, (c for c in flowing if c.kind != "line")) if r]
        for head, row in zip(rows, rows[1:]):
            self.match_days(head, parts(head), row, parts(row))
        for head, row in zip(rows, rows[1:]):
            a, b = parts(head), parts(row)
            if 2 < len(a) == len(b) and head.gap == row.gap and head.pad[1::2] == row.pad[1::2] \
                    and any(self.extent(p, "width") == self.extent(q, "width") == "fill" for p, q in zip(a, b)):
                for p, q in zip(a, b):
                    # What stands above an arrow or a mark is as wide as it is.
                    if p.kind == "spacer" and self.extent(q, "width") != "fill":
                        p.raw["width"], p.natural = self.prefer(q), None
            if 2 < len(a) < len(b) and all(c.kind == "text" for c in a) and head.gap == row.gap \
                    and all(self.extent(p, "width") == self.extent(q, "width") for p, q in zip(a, b)) \
                    and any(self.extent(p, "width") == "fill" for p in a):
                for c in b[len(a):]:
                    end = Node(dict(type="spacer", width=self.prefer(c)), head.label, "spacer")
                    head.children.append(end)

    def match_days(self, head, names, row, days):
        """Short words above as many cells of one width, as in a calendar, get the columns of those cells."""
        if len(names) != len(days) or len(names) < 5 or not all(c.kind == "text" and len(c.text) <= 4 for c in names) \
                or head.pad[1::2] != row.pad[1::2]:
            return
        spans = {c.side if c.kind in ("circle", "icon") else self.extent(c, "width") for c in days}
        if spans == {None} and all(c.kind == "text" and len(c.text) <= 4 for c in days):
            spans = {"fill"}  # Bare words on both lines have no columns yet.
            for c in days:
                c.raw["width"], c.side = "fill", c.side or "center"
        span = spans.pop()
        if spans or span in (None, "hug"):
            return
        head.gap, head.justify = row.gap, row.justify
        for name, day in zip(names, days):
            name.raw["width"] = span
            name.side = "center" if day.kind != "text" else day.side

    def layout_column(self, n, flowing, inner, room):
        self.match_heading(flowing)
        flexible = []
        if flowing and self.holds(flowing[-1]):
            flowing[-1].tall = None
        used = n.gap * max(0, len(flowing) - 1) + sum(c.later for c in flowing)
        for c in flowing:
            given = self.extent(c, "width")
            c.fill = given == "fill" or given is None and (
                c.kind in GROWS or n.align == "stretch" and c.kind not in ("circle", "icon"))
            self.lean(c, {"center": "center", "end": "right"}.get(n.align))
            width = inner if c.fill else self.prefer(c)
            if width > inner:
                if isinstance(given, int) or c.kind in ("circle", "icon"):
                    self.r.error("TOO_WIDE", c.label, f"宽 {width} 超出容器内宽 {inner}", f'改为 "fill" 或不超过 {inner}')
                width = inner
            if room is not None and c.kind != "text" and (
                    c.get("height") == "fill" or c.kind == "spacer" and c.get("height") is None):
                flexible.append((c, width))
                continue
            self.layout(c, width)
            used += c.h
        for i, (c, width) in enumerate(flexible):
            share = max(0, room - used) // (len(flexible) - i)
            self.layout(c, width, share if c.kind == "spacer" else max(1, share))
            used += c.h
        if n.tall and room is not None and not flexible and n.get("justify") is None:
            self.to_bottom(flowing, room - used)
            used = sum(c.h + c.later for c in flowing) + n.gap * max(0, len(flowing) - 1)
        # Layers have no line height of their own, so a small gap that a browser would show as air is none here.
        air = [max(0, self.air(a, b) - n.gap) for a, b in zip(flowing, flowing[1:])]
        if room is not None and sum(air) and used + sum(air) > room:
            spare = max(0, room - used)
            air = [a * spare // sum(air) for a in air]
        if air and len(set(air)) == 1:
            n.gap += air[0]
            used, air = used + sum(air), []
        used += sum(air)
        y, extra = self.justify(n, len(flowing), max(0, (room or 0) - used))
        if n.tall and room is not None and not flexible and n.get("justify") is None and len(flowing) > 1 \
                and not (self.wording(flowing[-2]) and self.wording(flowing[-1])) and not self.holds(flowing[-1]):
            extra[-1] += max(0, room - used)
        for i in range(1, len(extra) if air else 0):
            extra[i] += sum(air[:i])
        if n.justify == "center" and y > 0 and flowing:
            y = max(0, y - round((self.blank(flowing[0])[0] - self.blank(flowing[-1])[1]) / 2))
        for i, c in enumerate(flowing):
            c.x = n.pad[3] + self.cross(n.align, inner, c.w)
            y += c.later
            c.y = n.pad[0] + y + extra[i]
            y += c.h + n.gap
        return used

    @staticmethod
    def holds(n):
        """A part of a card that has rows of its own, and no look of its own."""
        return n.kind == "frame" and n.direction == "column" and not Compiler.boxed(n) and n.get("height") is None

    def to_bottom(self, flowing, spare):
        """Hand the room below a card's contents to its last part, so that part's last row ends the card."""
        if spare > 0 and flowing and self.holds(flowing[-1]):
            last = flowing[-1]
            last.tall = None
            self.layout(last, last.w)
            last.tall = last.h + spare
            self.layout(last, last.w)

    def abreast(self, flowing):
        """Cards beside each other that have a line across them, as plans with prices do: the lines, and what is above them, at one height."""
        cards = []
        for c in flowing:
            parts = [k for k in c.children if not k.absolute] if c.kind == "frame" and c.direction == "column" and self.boxed(c) else []
            line = next((i for i, k in enumerate(parts) if k.kind == "line"), 0)
            if not line or c.justify != "start":
                return
            cards.append((c, parts[:line + 1][::-1]))
        if len(cards) < 2 or max(c.w for c, _ in cards) - min(c.w for c, _ in cards) > 2:
            return
        for _ in range(3):
            # From the line up, as far as the parts of the cards start at different heights. Titles stay at the top.
            apart = None
            for level in zip(*(parts[:-1] for _, parts in cards)):
                if len({k.y for k in level}) == 1:
                    break
                apart = level
            if not apart or max(k.y for k in apart) - min(k.y for k in apart) > 80:
                return
            low = max(k.y for k in apart)
            for (c, _), k in zip(cards, apart):
                if k.y < low:
                    k.later += low - k.y
                    self.layout(c, c.w)

    def level(self, row):
        """Cards of one width beside each other, also as columns of cards, get the height of the tallest."""
        def card(c):
            return c.kind == "frame" and c.direction != "free" and self.boxed(c) and c.children and c.get("height") is None

        def same(cards, least=0):
            tall = max(c.h for c in cards)
            if len(cards) < 2 or max(c.w for c in cards) - min(c.w for c in cards) > 2 or min(c.h for c in cards) < least * tall:
                return False
            changed = [c for c in cards if c.h < tall]
            for c in changed:
                self.lengthen(c, tall - c.h)
                c.tall = tall
                self.layout(c, c.w)
            return bool(changed)
        if row.get("align") is None:
            cards = [c for c in row.children if not c.absolute and card(c)]
            if cards:
                same(cards)
        columns = [c for c in row.children if not c.absolute and self.holds(c)]
        if len(columns) > 1 and len(columns) == sum(not c.absolute for c in row.children) \
                and all(card(k) for c in columns for k in c.children) and len({(c.gap, c.pad[0]) for c in columns}) == 1:
            if any([same(cards, .6) for cards in zip(*(c.children for c in columns))]):
                for c in columns:
                    self.layout(c, c.w)

    @staticmethod
    def charts(n):
        """The lines in a card that may be drawn higher: what is around them takes its height from them."""
        if n.kind == "sparkline":
            return [n]
        return [k for c in n.children if n.kind == "frame" and (c.kind == "sparkline" or c.get("height") is None or c.children and c.children[-1].peak)
                for k in Compiler.charts(c)]

    def lengthen(self, card, spare):
        """A card that has to be much taller than its contents shows its chart larger instead of an empty end."""
        found = self.charts(card)
        if spare < 32 or len(found) != 1:
            return
        way, line = [found[0]], found[0]
        waiting = [card]
        while waiting:
            c = waiting.pop()
            waiting += c.children
            if line in c.children and c.children[-1].peak:
                way.append(c)  # The box that holds a line and the words at its peak.
        for c in way:
            c.short = c.raw.get("height")
        more = min(spare, *(c.short for c in way if isinstance(c.short, int))) if all(isinstance(c.short, int) for c in way) else 0
        for c in way:
            c.raw["height"] = c.short + more if more else c.short

    def shorten(self, n):
        if n.short is not None:
            n.raw["height"], n.short = n.short, None
        for c in n.children:
            self.shorten(c)

    def figures(self, row, flowing):
        """Columns of a label with a figure below it: their labels stand on one line, and so do their figures."""
        cols = [c for c in flowing if self.holds(c) and len(c.children) > 1 and not any(k.absolute for k in c.children)]
        if row.align not in ("center", "start") or len(cols) < 2 or len({c.pad[0] for c in cols}) > 1:
            return []

        def text(k):
            return k.text if k.kind == "text" else " ".join(map(text, k.children))
        for c in cols:
            label, figure = c.children[:2]
            if not 0 < self.wording(label) <= 16 or self.wording(figure) <= self.wording(label) or not re.search(r"\d", text(figure)) \
                    or any(len(k.lines) > 1 for k in (label, figure)):
                return []
        moved = dict.fromkeys(cols, 0)
        for level in zip(*(c.children for c in cols)):
            if not all(self.wording(k) and len(k.lines) < 2 for k in level):
                break
            feet = [k.y + moved[c] + .85 * k.h for c, k in zip(cols, level)]
            for c, foot in zip(cols, feet):
                down = round(max(feet) - foot)
                moved[c] += down
                for k in c.children[c.children.index(level[cols.index(c)]):] if down else ():
                    k.y += down
        for c in cols:
            c.h += moved[c]
        return cols

    def loosen(self, row):
        """Forget shared heights before a row is laid out at another width."""
        for c in row.children:
            c.tall = None
            self.shorten(c)
            for k in c.children:
                k.later = 0
            for k in c.children if self.holds(c) else ():
                k.tall = None

    def air(self, above, below):
        """The least distance between two pieces of text, by the larger one."""
        sizes = [self.wording(c) for c in (above, below)]
        return max(6, round(.3 * max(sizes))) if all(sizes) else 0

    def wording(self, n):
        """The size of the text a node consists of, or 0 if it is anything else."""
        if n.kind == "text":
            return n.size
        if n.kind != "frame" or n.direction != "row" or self.boxed(n) or n.pad[0] or n.pad[2] or not n.children:
            return 0
        sizes = [c.size for c in n.children if c.kind == "text"]
        return max(sizes) if sizes and all(c.h <= n.h and (c.kind in ("text", "icon", "spacer") or c.h <= 1.5 * max(sizes))
                                           for c in n.children) else 0

    @staticmethod
    def lean(c, side):
        """A text that hugs its words keeps to the edge it is placed at, whatever font shows it."""
        if side and c.kind == "text" and not c.fill and c.side is None and not isinstance(c.get("width"), int):
            c.side = side

    def to_edge(self, n, flowing):
        """A tap area nobody sees at an end of a row: its words, not its box, belong on the margin."""
        if self.boxed(n) or n.pad[1] or n.pad[3] or len(flowing) < 2:
            return
        for c, beside, side in (flowing[0], flowing[1], "start"), (flowing[-1], flowing[-2], "end"):
            seen = any(c.get(k) is not None for k in ("fill", "stroke", "stroke_width"))
            if c.kind == "frame" and not seen and len(c.children) == 1 and c.children[0].kind == "text" \
                    and self.extent(c, "width") != "fill" and not c.pad[1] and not c.pad[3] \
                    and (beside.kind in ("spacer", "text") or beside.get("width") == "fill"):
                if c.direction == "column" and c.align in ("center", "stretch") and c.children[0].side is None:
                    c.align = side
                elif c.direction == "row" and c.justify == "center":
                    c.justify = side

    def layout_row(self, n, flowing, inner, room):
        self.to_edge(n, flowing)
        gaps = n.gap * max(0, len(flowing) - 1)
        widths, fills, soft = {}, [], []
        for c in flowing:
            given = self.extent(c, "width")
            c.fill = given == "fill" or given is None and c.kind in ("spacer", "rect", "ellipse", "path", "sparkline")
            if c.fill:
                fills.append(c)
                continue
            widths[c] = self.prefer(c)
            if n.justify == "center":
                self.lean(c, "center")
            if given is None and c.kind in ("text", "frame"):
                soft.append(c)
        if flowing and (fills or n.justify in ("end", "between")) and flowing[-1] not in fills and len(flowing) > 1:
            self.lean(flowing[-1], "right")
        floor = gaps + 40 * sum(c.kind != "spacer" for c in fills)
        for c in widths:
            # A column that is a little too narrow for a value takes what it needs from what stretches.
            need = -(-self.prefer(c, True) // 8) * 8 if c.kind == "text" and c not in soft and len(c.text) <= 16 and "\n" not in c.text else 0
            if fills and widths[c] < need <= 2 * widths[c] and sum(widths.values()) + need - widths[c] + floor <= inner:
                widths[c] = need
        if len(flowing) > 2 and not fills and len({self.extent(c, "width") for c in flowing}) == 1 and isinstance(self.extent(flowing[0], "width"), int) \
                and sum(widths.values()) + gaps > inner:
            # A grid: the cells move closer together, then all become narrower alike.
            count, wide = len(flowing), self.extent(flowing[0], "width")
            if not flowing[0].part:
                n.gap = max(min(n.gap, 4), min(n.gap, (inner - count * wide) // (count - 1)))
            if (each := (inner - n.gap * (count - 1)) // count) < wide and each >= max(map(self.at_least, flowing)):
                widths = dict.fromkeys(flowing, each)
            gaps = floor = n.gap * (count - 1)
        excess = sum(widths.values()) + floor - inner
        for c in widths:
            # A fixed column gives up what its words do not need before other words have to break.
            if excess > 0 and c.kind == "text" and c not in soft and "\n" not in c.text:
                spare = min(excess, max(0, widths[c] - text_width(c.text, c.size, c.weight)))
                widths[c], excess = widths[c] - spare, excess - spare
        if excess > 0 and soft:
            # Items that can wrap share the shortage: cap them all at one common width.
            room_for_soft = sum(widths[c] for c in soft) - excess
            cap = max(widths[c] for c in soft)
            least = {c: min(widths[c], self.least(c)) for c in soft}
            tight = sum(least.values()) - room_for_soft
            if 0 < tight <= (len(flowing) - 1) * (n.gap - 4):
                # Closer together rather than broken.
                step = -(-tight // (len(flowing) - 1))
                n.gap, given = n.gap - step, step * (len(flowing) - 1)
                gaps, floor, room_for_soft = gaps - given, floor - given, room_for_soft + given
            # Chips are words in a box: too many of them is an error, not a reason to break the words.
            chips = [c for c in soft if c.kind == "frame" and self.boxed(c) and len(c.children) == 1 and c.children[0].kind == "text"]
            if sum(least.values()) > room_for_soft and not 3 <= len(chips) == len(flowing):
                least = dict.fromkeys(soft, 0)
            while cap > 40 and sum(max(least[c], min(widths[c], cap)) for c in soft) > room_for_soft:
                cap -= 1
            widths.update({c: max(least[c], min(widths[c], cap)) for c in soft})
            excess = sum(widths.values()) + floor - inner
        if excess > 0:
            self.r.error("ROW_OVERFLOW", n.label, f"横排内容至少需要宽 {n.w + excess}，只有 {n.w}",
                         "缩短文字、减少子项或 gap，或改用 direction=column")
        rest = max(0, inner - gaps - sum(widths.values()))
        for i, c in enumerate(fills):
            widths[c] = rest // (len(fills) - i)
            rest -= widths[c]
        # A line stands between its neighbours unless it was given a length to lie along.
        bars = [c for c in flowing if c.kind == "line" and (self.extent(c, "height") == "fill" or widths[c] <= 8 and not c.fill
                                                           and c.get("height") is None)]
        self.loosen(n)
        for c in flowing:
            if c not in bars:
                self.layout(c, widths[c])
        self.abreast(flowing)
        self.level(n)
        beside = self.figures(n, flowing)
        tall = max([c.h for c in flowing if c not in bars] or [1])
        height = tall if room is None else room
        for c in flowing:
            stretch = c.get("height") == "fill" or n.align == "stretch" and c.get("height") is None
            if c in bars or stretch and c.kind not in ("text", "circle", "icon", "spacer") and height > c.h:
                if self.boxed(c):
                    self.lengthen(c, height - c.h)
                self.layout(c, widths[c], max(1, height))
        used = sum(widths.values()) + gaps
        x, extra = self.justify(n, len(flowing), max(0, inner - used))
        # Words are centred by how they look. What fills the row stays, and the others line up with it.
        level = height / 2 + max([self.sink(c) for c in flowing if c.h == height] or [0])
        for i, c in enumerate(flowing):
            c.x = n.pad[3] + x + extra[i]
            y = self.cross(n.align, height, c.h)
            if c in beside:
                y = (height - max(k.h for k in beside)) // 2 if n.align == "center" else 0
            elif n.align == "center" and c.h < height:
                y = min(height - c.h, max(0, round(level - self.sink(c) - c.h / 2)))
            elif n.align == "center" and room is None and level - self.sink(c) - c.h / 2 >= 2:
                y = round(level - self.sink(c) - c.h / 2)  # As tall as the words beside it, which sit lower.
            c.y = n.pad[0] + y
            x += widths[c] + n.gap
        return max([tall] + [c.y - n.pad[0] + c.h for c in flowing])

    @staticmethod
    def boxed(n):
        return bool(n.link or n.get("shadow")) or any(n.get(k) is not None for k in ("fill", "fill_to", "stroke", "stroke_width"))

    def blank(self, n):
        """How much emptier than a shape a laid out node looks at its top and at its bottom."""
        if n.kind == "text":
            return 2 * SINK * n.size, 0
        flowing = [c for c in n.children if not c.absolute]
        if n.kind != "frame" or self.boxed(n) or n.direction == "free" or not flowing \
                or any(n.pad) or n.get("height") is not None:
            return 0, 0
        ends = [(c, *self.blank(c)) for c in flowing]
        return min(c.y + top for c, top, _ in ends), min(n.h - c.y - c.h + low for c, _, low in ends)

    def sink(self, n):
        top, low = self.blank(n)
        return (top - low) / 2

    @staticmethod
    def justify(n, count, free):
        if n.justify == "between" and count > 1:
            return 0, [free * i // (count - 1) for i in range(count)]
        return {"center": free // 2, "end": free}.get(n.justify, 0), [0] * count

    @staticmethod
    def cross(align, room, size):
        return {"center": (room - size) // 2, "end": room - size}.get(align, 0)

    # -- layers ----------------------------------------------------------

    def layer(self, n, kind, x, y, w, h, ink, parent, **more):
        item = dict(kind=kind, x=x, y=y, w=w, h=h, ink=ink, text="", id=len(self.layers) + 1, action="", target=0,
                    radius=0, hidden=False, locked=False, image="", preview=[], parent=parent, flow="",
                    width_mode="fixed", fixed_w=0, fixed_offset=0, gap=8, padding=12, opacity=100, stroke=0, stroke_ink=0,
                    weight=700, align="left", lines=120, fit="fit", icon="", shadow=0, ink2=None, points=[], head="", tail="",
                    smooth=False, area=False)
        item.update(more)
        self.layers.append(item)
        self.labels[item["id"]] = n.label
        if x < 0 or y < 0 or x + w > self.width or y + h > self.height:
            self.r.error("OUT_OF_BOUNDS", n.label, f"位置 {x},{y} 尺寸 {w}×{h} 超出画板 {self.width}×{self.height}",
                         "调整 x/y/width/height，使对象完全位于画板内")
        return item

    def paint(self, n, surface, default=None):
        """Fill, stroke width and stroke colour of a box."""
        fill = n.get("fill", default)
        if isinstance(fill, str) and fill.strip().lower() in ("none", "transparent"):
            fill = None
        ink = surface if fill is None else self.r.color(fill, n.label, "fill")
        has_line = n.get("stroke") is not None
        width = self.number(n, "stroke_width", 1 if has_line else 0, 0, 64)
        line = self.r.color(n.raw["stroke"], n.label, "stroke") if has_line else readable(ink)
        return ink, width, line if width else 0

    def depth(self, n, ink):
        """Shadow and second colour as layer fields, and the colour that words on it stand on."""
        found = dict(shadow=self.number(n, "shadow", 0, 0, 3)) if n.get("shadow") else {}
        if n.get("fill_to") is not None:
            found["ink2"] = self.r.color(n.raw["fill_to"], n.label, "fill_to")
            ink = between(ink, found["ink2"])
        return found, ink

    @staticmethod
    def under_white(ink):
        found = ink
        for share in range(2, 100, 2):
            if not 2.9 <= contrast(found, 8) < 4.5:
                break
            found = tint(ink, 0, 1 - share / 100)
        return found

    def words(self, n, surface):
        value = n.get("color")
        if value is None:
            return readable(surface)
        if value == "muted":
            return muted(surface)
        ink = self.r.color(value, n.label, "color")
        return legible(ink, surface) if n.kind in ("text", "button") and n.size < 19 else ink

    def widen(self, n, always=False):
        # Kept only inside auto layout groups, where the editor can use it. See screen().
        return dict(width_mode="fill", fixed_w=max(1, min(n.w, self.prefer(n)))) if always or n.fill else {}

    def emit(self, n, x, y, parent, surface):
        if n.kind == "spacer":
            return
        look = dict(opacity=self.number(n, "opacity", 100, 0, 100))
        if look["opacity"] == 0:
            self.r.warn("INVISIBLE", n.label, "opacity 为 0，画面上看不到", "提高 opacity（0–100）")
        if n.link:
            look.update(action=n.link[0], target=n.link[1])
        if n.kind == "frame":
            self.emit_frame(n, x, y, parent, surface, look)
        elif n.kind == "text":
            self.emit_text(n, x, y, parent, self.words(n, surface), look)
        elif n.kind == "button":
            ink, stroke, line = self.paint(n, surface, "blue" if n.get("stroke") is None and n.get("color") is None else None)
            depth, behind = self.depth(n, ink)
            if n.get("fill") is not None and n.get("fill_to") is None and n.get("color") is not None and self.r.color(n.raw["color"], n.label, "color") == 8:
                ink = behind = self.under_white(ink)  # The fill gives way, so that white words stay white.
            words = self.words(n, behind)
            if stroke and n.get("stroke") is not None and n.get("color") is None:
                words = line
            elif stroke and n.get("stroke") is not None and line != words:
                self.r.warn("BUTTON_STROKE", n.label, "按钮的描边与文字共用一种颜色，已使用文字颜色",
                            "删除 stroke，或让 stroke 与 color 相同")
            self.layer(n, "button", x, y, n.w, n.h, ink, parent, text=n.text, stroke=stroke, stroke_ink=words,
                       radius=self.number(n, "radius", 12), icon=n.icon, **depth, **self.widen(n), **look)
        elif n.kind == "icon":
            self.layer(n, "icon", x, y, n.w, n.h, self.words(n, surface), parent, icon=n.icon, **look)
        elif n.kind in ("path", "sparkline"):
            if n.get("color") is None:
                n.raw["color"] = n.get("stroke")
            line = ink = self.words(n, surface)
            area = n.area and n not in self.tinted
            if area:
                ink = tint(line, surface) if n.raw["fill"] is True else self.r.color(n.raw["fill"], n.label, "fill")
            self.layer(n, "path", x, y, n.w, n.h, ink, parent, points=n.points, smooth=n.smooth, area=area, **n.dots,
                       stroke=self.number(n, "stroke_width", 2, 1, 64), stroke_ink=line, **self.widen(n), **look)
        else:
            ink, stroke, line = self.paint(n, surface, "mist" if n.get("stroke") is None else None)  # An outline alone is hollow.
            look.update(self.depth(n, ink)[0])
            box = self.within(x, y, n.w, n.h) if n.kind == "rect" else (x, y, n.w, n.h)
            self.layer(n, "rect" if n.kind == "line" else n.kind, *box, ink, parent, stroke=stroke,
                       stroke_ink=line, radius=self.number(n, "radius", 0),
                       **({} if n.kind == "circle" else self.widen(n)), **look)

    def emit_text(self, n, x, y, parent, ink, look):
        look.update(weight=n.weight, align=n.side or "left")
        if len(n.lines) == 1:
            self.layer(n, "text", x, y, n.w, n.size, ink, parent, text=n.lines[0], **self.widen(n), **look)
            return
        group = self.layer(n, "group", x, y, n.w, n.h, 0, parent, gap=n.lead, padding=0, opacity=look.pop("opacity"))
        look["lines"] = n.spacing
        for i, line in enumerate(n.lines):
            if line:
                self.layer(n, "text", x, y + i * (n.size + n.lead), n.w, n.size, ink, group["id"], text=line,
                           **self.widen(n, True), **look)
        self.settle(group, "column")

    def within(self, x, y, w, h):
        """A filled box that reaches the border around it stops short of the line instead of painting over it."""
        if not self.border:
            return x, y, w, h
        x0, y0, x1, y1 = self.border
        if x < x0 - 8 or y < y0 - 8 or x + w > x1 + 8 or y + h > y1 + 8:
            return x, y, w, h  # Placed across the border on purpose.
        left, top = max(x, x0), max(y, y0)
        return left, top, max(1, min(x + w, x1) - left), max(1, min(y + h, y1) - top)

    def head(self, n, box, ink, parent, look):
        """A plain fill along one side of a rounded card follows its corners. The app rounds all four corners or none,
        so the box is round and a square covers its other half. Return whether it was drawn."""
        x, y, w, h = box
        if not self.corner or w < 1 or any(n.get(k) is not None for k in ("radius", "stroke", "stroke_width", "shadow", "fill_to")):
            return False
        (x0, y0, x1, y1), r = self.corner
        wide, tall = x == x0 and x + w == x1, y == y0 and y + h == y1
        if wide and tall:
            rest = None
        elif wide and y == y0 and r < h:
            rest = x, y + r, w, h - r
        elif wide and y + h == y1 and r < h:
            rest = x, y, w, h - r
        elif tall and x == x0 and r < w:
            rest = x + r, y, w - r, h
        elif tall and x + w == x1 and r < w:
            rest = x, y, w - r, h
        else:
            return False
        if rest:
            self.layer(n, "rect", *rest, ink, parent, opacity=look.get("opacity", 100))
        self.layer(n, "rect", *box, ink, parent, radius=r, **look)  # On top, so a tap anywhere reaches its link.
        return True

    def emit_frame(self, n, x, y, parent, surface, look):
        border = 0
        if self.boxed(n):
            ink, stroke, line = self.paint(n, surface)
            border = stroke
            depth, behind = self.depth(n, ink)
            unseen = self.sparing and n.children and ink == surface and not stroke and not depth and not n.link
            surface = behind
            if n.children:
                # Background and contents move together, but only the contents auto-arrange.
                parent = self.layer(n, "group", x, y, n.w, n.h, 0, parent, padding=0, opacity=look.pop("opacity"))["id"]
            box = self.within(x, y, n.w, n.h)
            if not unseen and not self.head(n, box, ink, parent, look):
                self.layer(n, "rect", *box, ink, parent, stroke=stroke, stroke_ink=line, **depth,
                           radius=self.number(n, "radius", 0), **look)
            look = {}
        if not n.children:
            return
        even = len(set(n.pad)) == 1
        group = self.layer(n, "group", x, y, n.w, n.h, 0, parent, gap=n.gap, padding=n.pad[0] if even else 0, **look)
        outer = self.border, self.corner
        if self.boxed(n):
            r = self.number(n, "radius", 0) - border
            self.corner = ((x + border, y + border, x + n.w - border, y + n.h - border), r) if r >= 6 and n.w > 2 * r + 2 else None
        if border:
            self.border = x + border, y + border, x + n.w - border, y + n.h - border
        tinted = [c for c in n.children if c.kind in ("path", "sparkline") and c.area] if n.direction == "free" else []
        thin = [c for c in n.children if c.kind in ("path", "sparkline", "line") or c.kind == "rect" and min(c.w, c.h) <= 2]
        self.tinted |= set(tinted) if len(thin) > 1 else set()
        for c in n.children:
            if c is (thin or [None])[0]:
                for k in tinted if len(thin) > 1 else ():
                    ink = self.words(k, surface)
                    ink = tint(ink, surface) if k.raw["fill"] is True else self.r.color(k.raw["fill"], k.label, "fill")
                    self.layer(k, "path", x + k.x, y + k.y, k.w, k.h, ink, group["id"], points=k.points, smooth=k.smooth, area=True,
                               stroke=1, stroke_ink=ink, opacity=self.number(k, "opacity", 100, 0, 100))
            self.emit(c, x + c.x, y + c.y, group["id"], surface)
        self.border, self.corner = outer
        if even and n.direction != "free" and not any(c.absolute or c.kind == "spacer" for c in n.children):
            self.settle(group, n.direction)

    def settle(self, group, direction):
        """Turn on the app's auto layout only when stack_children would keep this exact result."""
        kids = [l for l in self.layers if l["parent"] == group["id"]]
        if not kids:
            return
        row, gap, pad = direction == "row", group["gap"], group["padding"]
        fills = [k for k in kids if k["width_mode"] == "fill"]
        fixed = [k["w"] for k in kids if k["width_mode"] != "fill"]
        gaps = gap * (len(kids) - 1)
        w = (sum(fixed) + gaps if row else max(fixed or [0])) + 2 * pad
        h = (max(k["h"] for k in kids) if row else sum(k["h"] for k in kids) + gaps) + 2 * pad
        if fills:
            rest = group["w"] - (w if row else 2 * pad)
            if w > group["w"] or rest < len(fills):
                return
            w = group["w"]
            for i, k in enumerate(fills):
                share = rest // (len(fills) - i) if row else rest
                if k["w"] != share:
                    return
                rest -= share if row else 0
        x, y = group["x"] + pad, group["y"] + pad
        for k in kids:
            if (k["x"], k["y"]) != (x, y):
                return
            if row:
                x += k["w"] + gap
            else:
                y += k["h"] + gap
        if (w, h) == (group["w"], group["h"]):
            group["flow"] = direction

    def ungroup(self, count):
        """Leave out groups, which nobody sees, until few enough layers are left. The picture stays as it is."""
        by_id = {l["id"]: l for l in self.layers}
        ids = {id_: l["parent"] for id_, l in by_id.items()}

        def depth(id_):
            return 1 + depth(ids[id_]) if id_ else 0
        lines = {l["parent"] for l in self.layers if l["kind"] == "text" and l["lines"] != 120}
        # First those that arrange nothing, deepest first; the lines of one text stay together longest.
        plain = [l for l in self.layers if l["kind"] == "group" and not l["action"] and l["opacity"] == 100]
        plain.sort(key=lambda l: (l["id"] in lines, bool(l["flow"]) or bool(l["parent"] and by_id[l["parent"]]["flow"]), -depth(l["id"])))
        for group in plain[:max(0, count)]:
            above = group["parent"]
            for l in self.layers:
                if l["parent"] == group["id"]:
                    l["parent"] = above
            if above:
                by_id[above]["flow"] = ""
            self.layers.remove(group)
        new = {0: 0} | {l["id"]: i for i, l in enumerate(self.layers, 1)}
        self.labels = {new[k]: v for k, v in self.labels.items() if k in new}
        for l in self.layers:
            l["id"], l["parent"] = new[l["id"]], new[l["parent"]]

    # -- screens ---------------------------------------------------------

    def screen(self, raw):
        name = raw["name"]
        self.r.screen = name
        self.layers, self.labels, self.border, self.corner = [], {}, None, None
        root = Node(dict(dict(gap=20, padding=24), **{k: v for k, v in raw.items() if v is not None}), f"页面 {name}", "frame")
        root.root = True
        self.fields(raw, SCREEN, root.label)
        self.width = self.number(root, "width", 390, 1)
        paper = self.r.color(root.get("background", "white"), root.label, "background")
        height = self.extent(root, "height")
        if height == "fill":
            self.r.error("BAD_VALUE", root.label, "页面 height 无效", '使用数字或 "auto"')
        self.read_frame(root, "", 0)
        if not root.children:
            self.r.error("EMPTY_SCREEN", root.label, "页面没有内容", "在 children 中加入节点")
            return None
        root.raw.pop("height", None)
        self.header(root)
        if isinstance(height, int):
            self.height = height
        else:
            self.layout(root, self.width)
            self.height = root.h if height == "hug" else max(root.h, 844 if self.width <= 600 else 900)
        self.layout(root, self.width, self.height)
        if root.content > self.height or self.height > 4096:
            self.r.error("SCREEN_OVERFLOW", root.label, f"内容高 {root.content}，画板高 {min(self.height, 4096)}",
                         f"把页面 height 改为 {root.content}，或删除 height 自动增高" if root.content <= 4096
                         else "拆成多个页面，单页最高 4096")
            return None
        for c in root.children:
            self.emit(c, c.x, c.y, 0, paper)
        if len(self.layers) > MAX_LAYERS:
            self.sparing, self.layers, self.labels = True, [], {}
            for c in root.children:
                self.emit(c, c.x, c.y, 0, paper)
            self.sparing = False
            self.ungroup(len(self.layers) - MAX_LAYERS)
        if len(self.layers) > MAX_LAYERS:
            self.r.error("TOO_MANY_LAYERS", root.label, f"生成了 {len(self.layers)} 个图层，上限 {MAX_LAYERS}",
                         "减少重复项、嵌套容器或长文字")
            return None
        stacks = {l["id"] for l in self.layers if l["flow"]}
        for l in self.layers:
            if l["parent"] not in stacks:
                l.update(width_mode="fixed", fixed_w=0)
        if not self.r.failed():
            review(self.r, paper, [l for l in self.layers if l["opacity"]], self.labels, (self.width, self.height))
        return dict(paper=paper, layers=self.layers, w=self.width, h=self.height, name=name, next_id=len(self.layers) + 1)


def compile_screens(screens, start=None):
    """Return (frames, start id, report). Frames are only usable when the report has no errors."""
    report = Report()
    if not isinstance(screens, list) or not 1 <= len(screens) <= 12:
        report.error("BAD_SCREENS", "", "screens 需为 1–12 个页面的数组", '例如 [{"name":"首页","children":[…]}]')
        return [], 0, report
    c = Compiler(report)
    ready = []
    for i, raw in enumerate(screens):
        name = raw.get("name") if isinstance(raw, dict) else None
        if not isinstance(name, str) or not name.strip() or len(name.strip().encode()) > 64 \
                or re.search(r"[\x00-\x1f\x7f]", name):
            report.error("BAD_NAME", f"screens[{i}]", "页面需要 1–64 字节的单行 name", "填写简短且不重复的名称")
            continue
        name = name.strip()
        if name.lower() in c.links:
            report.error("DUPLICATE_NAME", name, "页面名称重复", "每个页面使用不同名称，link 依靠名称定位")
            continue
        c.links[name.lower()] = i + 1, name
        ready.append((i + 1, dict(raw, name=name)))
    first = 1
    if start is not None:
        key = start.strip().lower() if isinstance(start, str) else None
        if key in c.links:
            first = c.links[key][0]
        else:
            report.error("BROKEN_LINK", "start", f"起始页 {str(start)[:60]!r} 不存在",
                         "可用页面：" + "、".join(n for _, n in c.links.values()))
    frames, x = [], 0
    for id_, raw in ready:
        try:
            board = c.screen(raw)
        except Stop:
            continue
        if board:
            frames.append(dict(id=id_, x=x, y=0, board=board))
            x += board["w"] + 80
    report.screen = ""
    if not report.failed():
        flow(report, frames, first)
    return frames, first, report
