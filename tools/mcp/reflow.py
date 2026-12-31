"""Give a finished board its layout back, change parts of it, and lay it out again.

The editor keeps absolute positions only. Here siblings are read as columns and rows with the gaps they have, boxes with the
space they leave around their contents, and lines of one paragraph. What nobody touches keeps its size, its place in the row
and its gap, so an untouched board comes out exactly as it was.
"""
from design import UNIT, wrap
from lint import text_width

SHAPES = ("rect", "ellipse", "circle", "image", "button")
ROOM = "NO_ROOM"


class Cannot(Exception):
    """Why a change is impossible, and what to do instead."""

    def __init__(self, code, message, fix):
        super().__init__(message)
        self.code, self.message, self.fix = code, message, fix


def style(l, key):
    return l.get(key, dict(weight=700, align="left", lines=120, opacity=100, gap=8, padding=12, radius=0, stroke=0, stroke_ink=0,
                           icon="", shadow=0, text="", hidden=False, locked=False, parent=0, flow="", width_mode="fixed").get(key))


class Part:
    dirty = fresh = even = cells = at_end = loose = fill = disc = False
    fixed_w = fixed_h = None
    L = R = T = B = 0

    def __init__(self, kind, layer=None, children=(), gaps=(), old=None):
        self.kind, self.layer, self.children, self.gaps, self.up = kind, layer, list(children), list(gaps), None
        self.ox, self.oy, self.ow, self.oh = old or (layer["x"], layer["y"], layer["w"], layer["h"])
        self.x, self.y, self.w, self.h = 0, 0, self.ow, self.oh
        for c in self.children:
            self.hold(c)

    def hold(self, c):
        c.up = self
        c.L, c.T = c.ox - self.ox, c.oy - self.oy
        c.R, c.B = self.ow - c.L - c.ow, self.oh - c.T - c.oh

    def touch(self):
        n = self
        while n:
            n.dirty, n = True, n.up

    @property
    def body(self):
        return self.children[0] if self.children else None

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()

    def layers(self):
        """Its own layers, without those of hidden or locked ones inside."""
        for n in self.walk():
            if n.layer:
                yield n.layer
            yield from getattr(n, "rows", ())
            yield from getattr(n, "bits", ())


# -- reading ------------------------------------------------------------------

def union(parts):
    x, y = min(p.ox for p in parts), min(p.oy for p in parts)
    return x, y, max(p.ox + p.ow for p in parts) - x, max(p.oy + p.oh for p in parts) - y


def joined(lines):
    text = lines[0] if lines else ""
    for line in lines[1:]:
        text += (" " if text[-1:] < "⺀" and line[:1] < "⺀" else "") + line
    return text


def paragraph(group, kids):
    """The Part of several lines that are one text, or None."""
    if len(kids) < 2 or any(k["kind"] != "text" for k in kids):
        return None
    first = kids[0]
    look = [(k["x"], k["h"], k["ink"], style(k, "weight"), style(k, "align")) for k in kids]
    step = kids[1]["y"] - first["y"]
    if len(set(look)) > 1 or not first["h"] <= step <= 2 * first["h"] or any(b["y"] - a["y"] != step for a, b in zip(kids, kids[1:])):
        return None
    lines, size, weight = [k["text"] for k in kids], first["h"], style(first, "weight")
    one = wrap(joined(lines), size, group["w"], weight) == lines
    full = all(text_width(t, size, weight) > .8 * group["w"] for t in lines[:-1])
    if not (one or full or style(first, "lines") != 120):
        return None
    p = Part("para", group)
    p.rows, p.lines, p.lead, p.size, p.weight = kids, lines, step - size, size, weight
    p.text = joined(lines) if one or full else "\n".join(lines)
    p.was = p.text, size, p.weight
    return p


def read(board):
    """The whole page as one Part, and a map from layer ids to Parts."""
    seen = [l for l in board["layers"] if not style(l, "hidden") and not style(l, "locked")]
    ids = {l["id"] for l in seen}
    kids = {}
    for l in seen:
        parent = style(l, "parent")
        kids.setdefault(parent if parent in ids else 0, []).append(l)

    def under(l):
        return [d for k in kids.get(l["id"], []) for d in [k, *under(k)]]

    def make(l):
        if l["kind"] == "group":
            own = kids.get(l["id"], [])
            if not own:
                return Part("leaf", l)
            if found := paragraph(l, own):
                return found
            everything = under(l)
            if len(everything) > 2 and all(d["kind"] in ("rect", "ellipse", "circle", "line", "path", "group") for d in everything):
                # A drawing. Its pieces only make sense together.
                p = Part("art", l)
                p.bits = everything
                return p
            return Part("box", l, [arrange([make(k) for k in own])])
        if l["kind"] == "text":
            p = Part("text", l)
            p.text, p.size, p.weight, p.lines, p.lead = l["text"], l["h"], style(l, "weight"), [l["text"]], 0
            p.was = p.text, p.size, p.weight
            return p
        p = Part("leaf", l)
        p.old_text = l["text"]
        return p

    root = Part("box", None, [arrange([make(l) for l in kids.get(0, [])])] if kids.get(0) else [], old=(0, 0, board["w"], board["h"]))
    where = {}
    for n in root.walk():
        for l in ([n.layer] if n.layer else []) + getattr(n, "rows", []) + getattr(n, "bits", []):
            where[l["id"]] = n
    return root, where


def inside(a, b):
    return a.ox >= b.ox - 1 and a.oy >= b.oy - 1 and a.ox + a.ow <= b.ox + b.ow + 1 and a.oy + a.oh <= b.oy + b.oh + 1


def arrange(parts):
    """Siblings as nested columns and rows."""
    if len(parts) == 1:
        return parts[0]
    for i, s in sorted(enumerate(parts), key=lambda p: -p[1].ow * p[1].oh):
        if s.kind == "leaf" and s.layer["kind"] in SHAPES:
            held = [p for p in parts[i + 1:] if inside(p, s)]
            if held:
                s.kind, s.children = "box", [arrange(held)]
                s.hold(s.children[0])
                return arrange([p for p in parts if p not in held])
    for kind, at, size in ("col", "oy", "oh"), ("row", "ox", "ow"):
        bands, end = [], None
        for p in sorted(parts, key=lambda p: getattr(p, at)):
            start, stop = getattr(p, at), getattr(p, at) + getattr(p, size)
            if end is None or start < end - (2 if min(getattr(p, size), end - low) > 8 else 0):
                if end is None:
                    bands, low = [[p]], start
                else:
                    bands[-1].append(p)
                end = max(end or stop, stop)
            else:
                bands.append([p])
                low, end = start, stop
        if len(bands) > 1:
            made = [arrange([p for p in parts if p in band]) for band in bands]
            gaps = [0] + [getattr(b, at) - getattr(a, at) - getattr(a, size) for a, b in zip(made, made[1:])]
            return Part(kind, None, made, gaps, union(parts))
    return Part("over", None, parts, (), union(parts))


# -- widths -------------------------------------------------------------------

def need(n):
    return max(text_width(t, n.size, n.weight) for t in n.text.split("\n"))


def tight(n):
    """A text whose box is just as wide as its words."""
    if n.kind != "text":
        return False
    return n.ow <= text_width(n.layer["text"], n.layer["h"], style(n.layer, "weight")) + 2


def label(n):
    """A short text such as a price, a time or a tag. In two lines it would look broken."""
    return n.kind == "text" and not n.loose and len(n.lines) == 1 and "\n" not in n.text and text_width(n.text, n.size, n.weight) <= 8.5 * n.size


def loosen(root, least=5):
    """Let short texts of `least` signs and more break after all, except in a tag: better than no change."""
    for n in root.walk():
        n.loose = not (n.up and chip(n.up)) and len(n.text if n.kind == "text" else "") >= least


def round_(n):
    """A circle with something in it, which keeps its size."""
    if n.disc:
        return True
    if n.kind != "box" or not n.layer or n.layer["kind"] != "rect":
        return n.kind == "box" and bool(n.layer) and n.layer["kind"] == "circle"
    # A square with full corners is a circle too, as long as its word fits. A longer one makes it a pill.
    if n.ow != n.oh or n.ow > 96 or 2 * style(n.layer, "radius") < n.ow or n.fixed_w or n.fixed_h or n.fixed_pad:
        return False
    b = n.body
    while b and b.kind == "box" and b.layer and b.layer["kind"] == "group":
        b = b.body
    return bool(b) and b.kind == "text" and need(b) <= n.ow - 4 and b.size <= n.ow - 4


def chip(n):
    """A small box around its words that is as wide as they need."""
    body = n.body
    return bool(n.kind == "box" and body and not round_(n) and abs(n.L_in - n.R_in) <= 2 and n.L_in <= 28 and not stretchy(body))


Part.L_in = property(lambda n: n.body.L if n.body else 0)
Part.R_in = property(lambda n: n.body.R if n.body else 0)


def picture(n):
    """A small group of things drawn over each other, such as a book cover with its title."""
    while n.kind == "box" and n.body and n.layer and n.layer["kind"] == "group":
        n = n.body
    return n.kind == "over" and n.ow <= 200


def backdrop(n):
    """Whether a drawing stands on a ground that covers all of it. Such a drawing can be made wider."""
    return n.kind == "art" and any(b["kind"] == "rect" and b["w"] >= n.ow - 4 and b["h"] >= n.oh - 4 for b in n.bits)


def stretchy(n):
    """Whether it is meant to become wider with the space it stands in."""
    if n.kind == "text":
        return not tight(n)
    if picture(n):
        return False
    if n.kind == "leaf":
        return n.layer["kind"] in ("rect", "button", "ellipse", "path")
    if n.kind == "box":
        return not round_(n) and (n.cells or not n.children or not chip(n))
    if n.kind == "row":
        return elastic(n) is not None or any(map(stretchy, n.children))
    return n.kind == "para" or n.kind in ("col", "over") and any(map(stretchy, n.children))


def elastic(n):
    """The gap of a row that takes up what is left, or None."""
    if n.fresh or len(n.gaps) < 2:
        return None
    i = max(range(1, len(n.gaps)), key=lambda i: n.gaps[i])
    rest = [g for k, g in enumerate(n.gaps) if k not in (0, i)]
    return i if n.gaps[i] > 24 and n.gaps[i] >= 2 * max(rest or [0]) else None


def prefer(n):
    """The width it wants after the changes inside it."""
    if n.fixed_w:
        return n.fixed_w
    if not n.dirty:
        return n.ow
    if n.kind == "text":
        return max(need(n), n.ow + need(n) - text_width(n.layer["text"], n.layer["h"], style(n.layer, "weight"))) if tight(n) else max(n.ow, need(n))
    if n.kind == "leaf":
        return button_width(n)
    if n.kind == "box" and n.body:
        if chip(n) or n.layer and n.layer["kind"] == "group" and n.L_in + n.R_in <= 2:
            return prefer(n.body) + n.L_in + n.R_in
        return max(n.ow, prefer(n.body) + n.L_in + min(n.L_in, n.R_in)) if n.layer and n.layer["kind"] == "group" else n.ow
    if n.kind == "row":
        wide = sum(map(prefer, n.children)) + sum(12 if i == elastic(n) else g for i, g in enumerate(n.gaps))
        return max(n.ow, wide) if elastic(n) is not None else wide
    if n.kind == "over":
        # Words on a drawing: the drawing keeps its size, so nothing beside it moves.
        return max([n.ow] + [c.L + prefer(c) for c in n.children])
    if n.kind == "col" and n.children:
        return max(prefer(c) + (c.L if c.R > 1 and abs(c.L - c.R) > 2 else 0) for c in n.children)
    return n.ow


def button_width(n):
    l = n.layer
    if l["kind"] != "button" or not l["text"]:
        return n.ow
    wide = text_width(l["text"], 16, 600) + 40 + 26 * bool(style(l, "icon"))
    was = text_width(n.old_text, 16, 600) + 40 + 26 * bool(style(l, "icon"))
    return n.ow + wide - was if n.ow <= was + 8 else max(n.ow, wide)


def least(n):
    """The width below which a word or a fixed thing would not fit."""
    if n.fixed_w:
        return n.fixed_w
    if label(n):
        return min(prefer(n), need(n))
    if n.kind in ("text", "para"):
        return min(prefer(n), max((text_width(u.rstrip(), n.size, n.weight) for u in UNIT.findall(n.text)), default=1))
    if n.kind == "box" and n.body:
        return n.L_in + least(n.body) + min(n.L_in, n.R_in)
    if n.kind == "row":
        return sum(map(least, n.children)) + sum(min(g, 12) for g in n.gaps)
    if n.kind in ("col", "over") and n.children:
        return max(map(least, n.children))
    if n.kind == "leaf" and n.layer["kind"] in ("rect", "button", "ellipse", "path"):
        return text_width(n.layer["text"], 16, 600) + 16 if n.layer["text"] else min(n.ow, 8)
    return n.ow


def still(n):
    """As it was."""
    n.w, n.h, n.same = n.ow, n.oh, True
    for c in n.children:
        c.rx, c.ry = c.L, c.T
        still(c)


def lay(n, room, more=0, exact=None):
    """Set widths inside `room`. `more` is how much wider the space became; `exact` leaves no choice."""
    if not n.dirty and not more and exact in (None, n.ow) and n.ow <= room and not n.fresh:
        return still(n)
    n.same = False
    if n.fixed_w:
        exact = n.fixed_w
    exact = min(exact, room) if exact and not n.fixed_w else exact
    dict(text=lay_text, para=lay_text, box=lay_box, col=lay_col, row=lay_row, over=lay_col).get(n.kind, lay_leaf)(n, room, more, exact)
    if n.w > room + 1:
        raise Cannot(ROOM, f"{called(n)}需要宽 {n.w}，这里只有 {room}", "缩短文字、减小字号，或换个位置（place 用 below）")


def called(n):
    for l in n.layers():
        if l["text"]:
            return f"“{l['text'][:16]}”"
    l = next(n.layers(), None)
    return f"图层 {l['id']}" if l else "这部分"


def flat(n):
    """A drawing of bars and lines only, which may become narrower without looking wrong."""
    return n.oh <= 24 and n.ow > 4 * n.oh and all(b["kind"] in ("rect", "group") for b in n.bits)


def lay_leaf(n, room, more, exact):
    kind = n.layer["kind"] if n.layer else ""
    if n.kind == "art" and room < n.ow and 5 * room >= 3 * n.ow and flat(n):
        # A progress bar or its marks give way with the card around them.
        n.w = room
        return
    grows = kind in ("rect", "button", "ellipse", "path") or n.kind == "art" and exact and exact > n.ow
    n.w = exact if exact and grows else min(prefer(n) + (more if grows else 0), room) if grows else prefer(n)
    n.w = max(1, n.w)
    if kind == "button" and n.layer["text"] and text_width(n.layer["text"], 16, 600) > n.w - 8:
        raise Cannot(ROOM, f"按钮“{n.layer['text'][:16]}”放不下，只有宽 {n.w}", "缩短按钮文字")


def lay_text(n, room, more, exact):
    wide = exact or (min(room, prefer(n) if tight(n) else max(n.ow + more, need(n) if n.dirty and n.kind == "text" else 1)))
    n.w = max(1, wide)
    if n.w != n.ow and (n.kind == "para" or n.w < n.ow) or n.was != (n.text, n.size, n.weight):
        n.lines = [t for t in wrap(n.text, n.size, n.w, n.weight) if t] or [n.text]
    if len(n.lines) > 1 and n.kind == "text":
        n.lead = round(n.size * (.25 if n.size >= 20 else .4))


def anchor(c, wide):
    """Where a child stands in a column as wide as `wide`: it keeps the side it was on."""
    if wide == c.up.ow and c.w == c.ow and not c.up.fresh:
        return c.L
    if c.R < c.L - 2 and c.R <= 24:
        return wide - c.R - c.w
    if abs(c.L - c.R) <= 2 and c.L > 1:
        return (wide - c.w) // 2
    return min(c.L, max(0, wide - c.w))


def free_side(n, l, r):
    """How close to the sides something may come that stands in the middle or at the right: the space beside it is room, not padding. None for the rest."""
    if n.fixed_pad:
        return None
    if abs(l - r) <= 2 and l > 28 or r < l - 2 and r <= 24:
        return min(r, 0 if not n.layer or n.layer["kind"] == "group" else 24)
    return None


def lay_box(n, room, more, exact):
    b = n.body
    if not b:
        n.w = exact or min(room, n.ow + more)
        return
    l, r = b.L, b.R
    if round_(n):
        n.w = n.ow
        if b.kind == "box" and b.ow == n.ow and b.oh == n.oh:
            # A group as large as the circle, which puts the word in the middle.
            b.disc = True
            lay(b, n.w)
        else:
            lay(b, n.w - 4)
        b.rx = l if b.w == b.ow else (n.w - b.w) // 2
        return
    group = not n.layer or n.layer["kind"] == "group"
    if not exact and not more and n.dirty:
        if chip(n):
            lay(b, room - l - r)
            n.w = b.w + l + r
        elif group and n.layer:
            side = free_side(n, l, r)
            if side is None:
                lay(b, room - l - min(l, r))
                n.w = b.w + l + r if l + r <= 2 else max(n.ow, b.w + l + min(l, r))
            else:
                lay(b, max(1, room - 2 * side))
                n.w = max(n.ow, b.w + 2 * side)
        else:
            n.w = min(n.ow, room)
            side = free_side(n, l, r)
            lay(b, n.w - l - min(l, r) if side is None else n.w - 2 * side)
    else:
        n.w = exact or min(room, n.ow + more)
        both = r <= l + 2 and stretchy(b)
        side = None if both else free_side(n, l, r)
        inner = n.w - l - min(l, r) if side is None else n.w - 2 * side
        if inner < 1:
            raise Cannot(ROOM, f"{called(n)}只剩宽 {n.w}，放不下", "减少 columns，或减小 padding")
        lay(b, inner, n.w - n.ow if both else 0, n.w - l - r if both and b.kind in ("col", "row", "box") else None)
    b.rx = anchor(b, n.w)


def lay_col(n, room, more, exact):
    wide = exact or (n.ow + more if more else 0)
    limit = min(room, wide or room)
    for c in n.children:
        full = c.L <= 1 and c.R <= 1
        if c.fill:
            w = limit if wide else min(limit, n.ow)
            lay(c, w, 0 if w == c.ow else w - c.ow, w)
        elif wide and full:
            grows = stretchy(c) or limit > c.ow and backdrop(c)
            lay(c, limit, limit - c.ow if grows else 0, limit if grows else None)
        else:
            lay(c, limit - (c.L if c.R > 1 and abs(c.L - c.R) > 2 and c.L > 0 else 0))
    # It is as wide as before while something in it still reaches both sides or stands at the right or in the middle.
    whole = [c for c in n.children if c.L <= 1 and c.R <= 1]
    narrower = whole and all(c.w < c.ow for c in whole) and not any(c.L > 1 and (c.R <= 24 or abs(c.L - c.R) <= 2) for c in n.children)
    n.w = wide or max([1 if narrower else min(n.ow, room)] + [c.w + (max(0, c.L) if c.R > 1 or n.kind == "over" else 0) for c in n.children])
    for c in n.children:
        c.rx = max(0, anchor(c, n.w))


def lay_row(n, room, more, exact):
    if n.children[0].spot and exact in (None, n.ow) and not more and n.ow <= room:
        import table  # It needs this module first.
        try:
            return table.lay(n)
        except Cannot:
            pass  # Out of line, but everything is there.
    kids, gaps, at = n.children, list(n.gaps), elastic(n)
    if n.even:
        wide = exact or min(room, n.ow + more)
        rest = wide - sum(gaps)
        for i, c in enumerate(kids):
            share = rest // (len(kids) - i)
            rest -= share
            if folded(c) > share:
                raise Cannot(ROOM, f"{called(c)}放不进宽 {share} 的一列", "减少 columns，或缩短文字")
            lay(c, share, exact=share)
    else:
        widths = [prefer(c) for c in kids]
        grows = [i for i, c in enumerate(kids) if stretchy(c)]
        limit = exact or (n.ow + more if more else n.ow if at is not None or grows else room)
        limit = min(limit, room)

        def spare():
            return limit - sum(widths) - sum(gaps)
        if at is not None and spare() < 0:
            gaps[at] = max(12, gaps[at] + spare())
        if spare() < 0:
            limit = min(room, limit - spare()) if not exact else limit
        if spare() < 0:
            soft = [i for i, c in enumerate(kids) if c.kind in ("text", "para", "box", "col", "row") and least(c) < widths[i]]
            low = {i: least(kids[i]) for i in soft}
            short = -spare() - sum(widths[i] - low[i] for i in soft)
            wide_gaps = [i for i, g in enumerate(gaps) if i and g > 6]
            if 0 < short <= sum(gaps[i] - max(6, gaps[i] * 2 // 3) for i in wide_gaps):
                # A few pixels come from the gaps, evenly, before anything is refused.
                while short > 0:
                    i = max(wide_gaps, key=lambda i: gaps[i])
                    gaps[i] -= 1
                    short -= 1
            if sum(widths[i] - low[i] for i in soft) < -spare():
                if n.dirty and not more and not exact or len(kids) < 2:
                    raise Cannot(ROOM, f"{called(n)}这一行放不下，还差宽 {-spare() - sum(widths[i] - low[i] for i in soft)}",
                                 "缩短文字，减小字号，或把新内容放到这一行下面（place 用 below）")
                return fold(n, room, exact or limit)
            # What changed gives way first; its neighbours only when that is not enough.
            own = [i for i in soft if kids[i].dirty]
            if sum(widths[i] - low[i] for i in own) >= -spare():
                soft = own
            cap = max((widths[i] for i in soft), default=0)
            while spare() < 0:
                cap -= 1
                for i in soft:
                    widths[i] = max(low[i], min(widths[i], cap))
        elif spare() > 0:
            if at is not None:
                gaps[at] += spare()
            elif grows and (more or exact or n.ow == limit):
                for k, i in enumerate(grows):
                    widths[i] += spare() // (len(grows) - k)
        for c, w in zip(kids, widths):
            lay(c, w, exact=w if w != prefer(c) or c.kind != "text" else None)
    x = limit - sum(c.w for c in kids) - sum(gaps) if n.at_end and not n.even else 0
    for c, g in zip(kids, gaps):
        x += g
        c.rx = x
        x += c.w
    n.w = max(x, (exact or 0), min(n.ow + more, room) if more or at is not None else 0)
    n.new_gaps = gaps


def folded(n):
    """The width below which it does not fit even with its rows one below the other."""
    if n.fixed_w or not n.children or n.kind == "row" and n.even or n.kind == "over":
        return least(n) if not label(n) else max(text_width(u.rstrip(), n.size, n.weight) for u in UNIT.findall(n.text))
    if n.kind == "box":
        return n.L_in + folded(n.body) + min(n.L_in, n.R_in)
    return max(map(folded, n.children))


def fold(n, room, wide):
    """A row that no longer fits goes on in the next line."""
    lines, left = [], 0
    for c, g in zip(n.children, n.gaps):
        g = min(g, 12)
        if lines and left >= g + least(c):
            lines[-1].append((c, g))
        else:
            lines.append([(c, 0)])
            left, g = wide, 0
        left -= g + least(c)
    n.kind, n.children, n.gaps, n.fresh = "col", [], [0] + [8] * (len(lines) - 1), True
    for line in lines:
        c = line[0][0]
        if len(line) > 1:
            c = Part("row", None, [c for c, _ in line], [g for _, g in line], union([c for c, _ in line]))
            c.fresh = c.dirty = True
        c.up, c.L, c.R, c.T, c.B = n, 0, 2 + max(3, wide - c.ow), 0, 0
        n.children.append(c)
        lay(c, wide)
        c.rx = 0
    n.w = wide


# -- heights ------------------------------------------------------------------

def single(n):
    while n and n.kind == "box" and n.layer and n.layer["kind"] == "group" and n.T_in + n.B_in <= 2:
        n = n.body
    return bool(n) and n.kind in ("text", "para") or bool(n) and n.kind == "leaf" and n.layer["kind"] == "icon"


Part.T_in = property(lambda n: n.body.T if n.body else 0)
Part.B_in = property(lambda n: n.body.B if n.body else 0)


def high(n):
    """Set heights and the places of children from the inside out."""
    if n.same:
        return
    for c in n.children:
        high(c)
    if n.kind in ("text", "para"):
        n.h = n.size * len(n.lines) + n.lead * (len(n.lines) - 1)
    elif n.kind == "leaf":
        n.h = n.fixed_h or (n.w if n.layer["kind"] in ("icon", "circle") else n.oh)
    elif n.kind == "box":
        high_box(n)
    elif n.kind == "col":
        y = 0
        for c, g in zip(n.children, n.gaps):
            y += g
            c.ry = y
            y += c.h
        n.h = y
    elif n.kind == "row":
        high_row(n)
    elif n.kind == "over":
        pushed = {}
        for c in sorted(n.children, key=lambda c: c.T):
            above = [p for p in pushed if p.T + p.oh <= c.T and p.L < c.L + c.ow and c.L < p.L + p.ow]
            pushed[c] = max([pushed[p] + p.h - p.oh for p in above], default=0)
            c.ry = c.T + pushed[c]
        n.h = max(c.ry + c.h for c in n.children)
        grown = n.h - n.oh
        for c in n.children:
            # A shape that others stand on and that reached the end still does.
            if grown and c.B == 0 and c.kind == "leaf" and c.layer["kind"] == "rect" and any(
                    o is not c and o.L < c.L + c.ow and c.L < o.L + o.ow and o.T < c.T + c.oh and c.T < o.T + o.oh for o in n.children):
                c.h += n.h - c.ry - c.h


def high_box(n):
    b = n.body
    if not b:
        n.h = n.fixed_h or n.oh
        return
    top, low = b.T, b.B
    if round_(n):
        n.h = n.w
        b.ry = top if b.h == b.oh else (n.h - b.h) // 2
        if b.h > n.h - 4 and not b.disc:
            raise Cannot(ROOM, f"{called(n)}放不进直径 {n.w} 的圆", "缩短文字、减小字号，或先把圆改大")
        return
    b.ry = top
    if abs(top - low) <= 3 and single(b) and not n.fixed_pad:
        n.h = n.fixed_h or max(n.oh, b.h + 2 * min(top, low, 10))
        b.ry = top if b.h == b.oh and n.h == n.oh else (n.h - b.h) // 2
        return
    change = b.h - b.oh
    if change > 0 and low > top + 8:
        low = max(max(top, 8), low - change)
    n.h = top + b.h + low
    if n.fixed_h:
        fit(n, n.fixed_h)


Part.fixed_pad = False


def high_row(n):
    kids = n.children
    if not n.fresh and all(c.h == c.oh and c.T + c.h <= n.oh for c in kids):
        n.h = n.oh
        for c in kids:
            c.ry = c.T
        return
    full = [c for c in kids if c.T <= 1 and c.B <= 1 and not round_(c) and (c.kind == "box" and visible(c) or c.kind == "leaf" and c.layer["kind"] == "rect")]
    rest = [c for c in kids if c not in full]
    n.h = max([shortest(c) for c in full if c.kind == "box"] + [
        c.h + (0 if c.T <= 1 or c.B <= 1 else abs(c.T - c.B) if abs(c.T - c.B) <= 6 else c.T) for c in rest] or [n.oh])
    to_top = all(c.T <= 1 for c in kids) and any(c.B > 3 for c in kids)
    for c in kids:
        c.ry = 0
        if c in full:
            fit(c, n.h)
        elif c.B <= 1 < c.T:
            c.ry = n.h - c.h
        elif not to_top and (c.T <= 1 or abs(c.T - c.B) <= 6):
            c.ry = max(0, min(n.h - c.h, (n.h - c.h + (c.T - c.B if c.T > 1 else 0)) // 2))
        elif c.T > 1:
            c.ry = min(c.T, n.h - c.h)


def visible(n):
    """Whether one sees where a box ends."""
    while n and n.kind == "box":
        if n.layer and n.layer["kind"] != "group":
            return True
        n = n.body if n.T_in + n.B_in <= 2 else None
    return False


def shortest(n):
    """The height of a box without space it only has because its neighbour is taller."""
    if n.kind == "box" and n.body:
        if n.T_in + n.B_in <= 2:
            return shortest(n.body) + n.T_in + n.B_in
        if n.B_in > n.T_in + 8 and not n.fixed_h:
            return n.h - n.B_in + max(n.T_in, 8) if n.h == n.oh else n.h
    return n.h


def pinned(n):
    """The gap of a column that keeps its end at the bottom, and the least it may shrink to."""
    if n.kind != "col" or len(n.gaps) < 2:
        return None, 0
    i = max(range(1, len(n.gaps)), key=lambda i: n.gaps[i])
    rest = sorted(g for k, g in enumerate(n.gaps) if k not in (0, i))
    usual = rest[len(rest) // 2] if rest else 0
    return (i, max(16, usual)) if n.gaps[i] >= 40 and n.gaps[i] >= 2 * usual else (None, 0)


def slack(n):
    """How much shorter a box may get without moving anything that matters closer than usual."""
    if n.kind == "col":
        at, low = pinned(n)
        return n.gaps[at] - low if at else 0
    if n.kind != "box" or not n.body:
        return 0
    end = max(0, n.h - n.body.ry - n.body.h - 24)
    return end or slack(n.body)


def fit(n, h):
    """Give a laid out box or column another height."""
    more = h - n.h
    n.h = h
    if not more or not n.children:
        return
    if n.kind == "box":
        b = n.body
        if n.T_in + n.B_in <= 2 or pinned(b)[0] and n.B_in <= 48 and b.kind == "col":
            fit(b, b.h + more)
        elif abs(n.T_in - n.B_in) <= 3 and single(b):
            b.ry = (h - b.h) // 2
        if b.ry + b.h > h:
            raise Cannot("TOO_SHORT", f"{called(n)}的内容高 {b.h}，放不进高 {h}", "增大 height，或不写 height")
    elif n.kind == "col":
        at, _ = pinned(n)
        if at:
            n.gaps[at] += more
            for c in n.children[at:]:
                c.ry += more


def settle(root, usual):
    """Lay out a whole page. Return its height."""
    b = root.body
    room = root.ow - b.L - max(0, min(b.L, b.R))
    lay(b, room)
    b.rx = max(0, anchor(b, root.ow)) if not b.same else b.L
    high(b)
    b.ry = b.T
    root.h = b.T + b.h + b.B
    change = root.h - root.oh
    if change > 0:
        fit(root, max(root.oh, root.h - slack(root)))
    elif change < 0:
        fit(root, max(root.h, min(root.oh, usual)))
    root.x = root.y = 0

    def put(n):
        for c in n.children:
            c.x, c.y = n.x + c.rx, n.y + c.ry
            put(c)
    put(root)
    return root.h
