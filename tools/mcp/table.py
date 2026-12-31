"""Rows that stand under each other with the same columns. When one of them gets something more, its columns stay in line with the others."""
from collections import Counter

import reflow
from lint import text_width
from reflow import Part

NEAR = 2  # Pixels by which two edges may differ and still be the same edge.
AIR = 8  # The least room between two columns.

Part.table = Part.slot = Part.spot = None


class Table:
    """The columns of some rows: where each begins and ends, measured from the left of the row, and which stand at their right edge."""

    def __init__(self, rows):
        self.rows = rows
        self.starts, self.ends, self.right = [], [], []
        for column in zip(*(r.children for r in rows)):
            starts = Counter(c.L for c in column)
            self.right.append(max(starts) - min(starts) > NEAR or all(map(right_words, column)))
            self.starts.append(starts.most_common(1)[0][0])
            self.ends.append(Counter(c.L + c.ow for c in column).most_common(1)[0][0])


def right_words(n):
    """Whether what stands in a cell is at its right side. Words as wide as their box say nothing about it."""
    held = n
    while held.kind == "box" and held.body and held.body.kind in ("box", "text"):
        held = held.body
    return held.kind == "text" and held.layer.get("align") == "right" or at_right(n)


def at_right(n):
    return n.kind == "box" and bool(n.body) and (n.R_in <= NEAR < n.L_in or abs(n.L_in) <= NEAR and at_right(n.body))


def alike(a, b):
    """Whether two rows have the same columns."""
    return len(a.children) == len(b.children) and all(abs(c.L - d.L) <= NEAR or abs(c.R - d.R) <= NEAR for c, d in zip(a.children, b.children))


def mark(root):
    """Find the tables of a page that was just read."""
    lines = [n for n in root.walk() if n.kind == "row" and len(n.children) >= 3]
    groups = {}
    for n in lines:
        groups.setdefault((round(n.ox / 4), round(n.ow / 4)), []).append(n)
    for some in groups.values():
        rest = list(some)
        while len(rest) > 2:
            same = [n for n in rest if alike(n, rest[0])]
            rest = [n for n in rest[1:] if n not in same]
            if len(same) < 3:
                continue
            table = Table(same)
            for n in same:
                n.table = table
                for k, c in enumerate(n.children):
                    c.slot = k
            # A row with one thing more than the others, whose columns may be out of line already.
            top, low = min(n.oy for n in same), max(n.oy for n in same)
            for n in [n for n in lines if not n.table and abs(n.ox - same[0].ox) <= NEAR and top <= n.oy <= low and len(table.starts) < len(n.children) <= len(table.starts) + 2]:
                more = len(n.children) - len(table.starts)
                extra = [c for c in n.children[1:] if c.kind == "leaf" and c.layer["kind"] in ("button", "icon")][-more:]
                if len(extra) < more:
                    continue
                n.table = table
                table.rows.append(n)
                for k, c in enumerate(c for c in n.children if c not in extra):
                    c.slot = k


def whole(n):
    """The width at which nothing in it breaks."""
    if n.fixed_w:
        return n.fixed_w
    if n.kind == "text":
        return min(max(n.ow, reflow.prefer(n)), max(text_width(t, n.size, n.weight) for t in n.text.split("\n")) + 1)
    if n.kind == "box" and n.body:
        inner = whole(n.body)
        if reflow.chip(n) or n.layer and n.layer["kind"] != "group":
            return n.L_in + inner + min(n.L_in, n.R_in)
        return inner + (0 if at_right(n) else n.L_in)
    if n.kind == "row" and not n.even:
        return sum(map(whole, n.children)) + sum(g if g <= 24 else 12 for g in n.gaps)
    if n.kind == "col" and n.children:
        return max(map(whole, n.children))
    return reflow.prefer(n)


def cells(row):
    """The things of a row with the gaps before them, by column. Something new belongs to what it was put beside."""
    found, k = [[] for _ in row.table.starts], 0
    for c, g in zip(row.children, row.gaps):
        k = c.slot if c.slot is not None else k
        found[k].append((c, min(max(g, 4), 12) if found[k] else 0))
    return found


def wide(cell):
    return sum(whole(c) + g for c, g in cell)


def line_up(root, free=True):
    """Give the changed rows of a table the columns of the others. When a column needs more room, all rows get it, if that is allowed (`free`)."""
    there = {id(n): n for n in root.walk()}
    for table in {id(n.table): n.table for n in there.values() if n.table}.values():
        rows = [r for r in table.rows if id(r) in there]
        changed = [r for r in rows if r.dirty]
        if len(rows) < 3 or not changed or any(r.fresh for r in rows):
            continue
        inner, size = {id(r): cells(r) for r in rows}, range(len(table.starts))
        if any(not any(inner[id(r)][k] for r in rows) for k in size):
            continue  # A column was taken out: the others share its room.
        need = {i: list(map(wide, some)) for i, some in inner.items()}

        def spans(row, starts, ends):
            """From where to where the cells of a row need room, or None when they do not fit."""
            found = [(ends[k] - n, ends[k]) if table.right[k] else (starts[k], starts[k] + n) for k, n in enumerate(need[id(row)])]
            clear = found[0][0] >= 0 and found[-1][1] <= row.ow + 1 and all(a[1] + AIR <= b[0] + 1 for a, b in zip(found, found[1:]))
            return found if clear else None
        starts, ends = list(table.starts), list(table.ends)
        if not all(spans(r, starts, ends) for r in changed):
            if not free:
                continue
            edge = min(r.ow for r in rows) + AIR
            for k in reversed(size):
                most = max(n[k] for n in need.values())
                if table.right[k]:
                    ends[k] = min(ends[k], edge - AIR)
                    edge = ends[k] - most
                else:
                    edge = starts[k] = min(starts[k], edge - AIR - most)
            if not table.right[0] and starts[0] < table.starts[0] or not all(spans(r, starts, ends) for r in rows):
                continue
            changed = rows
        for r in changed:
            found, low = spans(r, starts, ends), 0
            for k in size:
                high = found[k + 1][0] - AIR if k + 1 < len(found) else r.ow
                low = place(inner[id(r)][k], found[k], low, high, table.right[k]) + AIR
            r.touch()


def place(cell, span, low, high, right):
    """Give the things of one cell their left edge and width. Return where the cell ends."""
    if len(cell) == 1:
        # Alone in its cell it stays as wide as it was, if the neighbours leave that room.
        c = cell[0][0]
        w = span[1] - span[0]
        if c.dirty and at_right(c):
            inner = c
            while inner.kind == "box" and inner.body:
                inner.body.L, inner = 0, inner.body
        else:
            w = max(w, min(reflow.prefer(c) if c.dirty else c.ow, span[1] - low if right else high - span[0]))
        c.spot = (span[1] - w if right else span[0]), w
        return sum(c.spot)
    x = span[0]
    for c, g in cell:
        c.spot = x + g, whole(c)
        x += g + c.spot[1]
    return x


def lay(row):
    """Put a row where `line_up` said."""
    for c in row.children:
        x, w = c.spot
        reflow.lay(c, w, exact=w if w != reflow.prefer(c) or c.kind != "text" else None)
        c.rx = x
    row.w, row.new_gaps = row.ow, [0] * len(row.children)
