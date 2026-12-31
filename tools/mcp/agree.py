"""Finds values that two pages of one design, or two places of one page, give differently for the same thing.

A value belongs to the names in the smallest box around it: a label ("应付合计"), a thing ("林间细雨") or a number
of its own ("B-04"). It is compared only with the same name, in the same unit, about the same order and day.
"""
from collections import namedtuple
import re

Said = namedtuple("Said", "name unit value text node place about days part")

AMOUNT = r"[+-]?\d[\d,]*(?:\.\d+)?"
DATE = r"20\d\d[-./年]\d{1,2}[-./月]\d{1,2}日?"
CLOCK = r"\d{1,2}:\d{2}"
COUNTS = ("单", "笔", "条", "张", "件", "块", "个", "人", "位", "份")
UNITS = r"kWh|kW|W|kg|km/h|km|cm|ml|°C|℃|V|bpm|kcal|千卡|公里|分钟|小时|课时|天|岁|次|晚|步|节|针|%|" + "|".join(COUNTS)
VALUE = re.compile(rf"(?P<date>{DATE})(?:\s*(?:周.)?\s*(?P<at>{CLOCK}))?|(?P<phone>1\d\d[- ]\d{{4}}[- ]\d{{4}})|(?P<clock>{CLOCK}(?::\d\d)?)"
                   rf"|¥\s*(?P<money>{AMOUNT})|(?P<number>{AMOUNT})\s*(?P<unit>{UNITS})(?![A-Za-z])")
OWN = re.compile(r"(?<![A-Za-z0-9-])[A-Z]{1,6}-?[A-Z]?\d[\d-]*(?![A-Za-z0-9])")  # An order, a panel, a seat.
STREET = re.compile(r"([\u4e00-\u9fff]{2,8}(?:路|街道|大街|街|大道|巷|道))\s*(\d+)\s*号")
WHEN = re.compile(r"^(?:今日|今天|当前|本次)")
ONLY_SOME = re.compile(r"其中|较|比|新增|超过|低于|高于|不足|平均|均值|约(?=\s*[\d¥])|每|满|限|起$|剩|还|最|第|占|目标|上限|原价|立减|优惠|\d\s*[-~–至]\s*\d|[/／×xX*]")
VAGUE = {"全部", "共", "数量", "金额", "价格", "单价", "小计", "状态", "时间", "日期", "备注", "类型", "更多", "查看", "详情"}


def read(match):
    """The unit and the value of what was matched."""
    got = match.groupdict()
    if got["date"]:
        day = tuple(int(n) for n in re.findall(r"\d+", got["date"]))
        return ("time", (day, got["at"])) if got["at"] else ("date", day)
    if got["phone"]:
        return "phone", re.sub(r"\D", "", got["phone"])
    if got["clock"]:
        return "clock", got["clock"].zfill(5)
    if got["money"]:
        return "¥", float(got["money"].replace(",", ""))
    unit = {"℃": "°C"}.get(got["unit"], got["unit"])
    return "count" if unit in COUNTS else unit, float(got["number"].replace(",", ""))


def clean(name):
    return WHEN.sub("", re.sub(r"[\s：:（(].*$|[·,，。]", "", re.sub(r"\s+", "", name)))


def road(name):
    """The street without the town before it."""
    return re.sub(r"^.*(?:[省市县镇]|(?<![\u5c0f\u793e])区)(?=[\u4e00-\u9fff]{2})", "", name)


def texts(node):
    """The texts below a node with the way to each."""
    if isinstance(node.get("text"), str) and node["text"].strip() and node.get("type") in ("text", "button", None):
        yield node
    for child in node.get("children") or ():
        if isinstance(child, dict):
            yield from texts(child)


def boxes(node, way=()):
    if node.get("children"):
        yield node, way
        for child in node["children"]:
            if isinstance(child, dict):
                yield from boxes(child, (*way, node))


def around(box, way):
    """The orders and days that what is in a box is about: those of the smallest row or card that names any."""
    about, days = set(), set()
    for outer in (box, *reversed(way)):
        inside = [n["text"] for n in texts(outer)]
        if len(inside) > 12:
            break
        for text in inside:
            about |= {o for o in OWN.findall(text) if len(o) > 7}
            days |= {read(m)[1] if m["at"] is None else read(m)[1][0] for m in VALUE.finditer(text) if m["date"]}
        if about or days:
            break
    return frozenset(about), frozenset(days)


def values(page):
    """Everything a page says about something by name."""
    found, seen = [], set()

    def add(name, match, node, box, way, part):
        unit, value = read(match)
        name = name if OWN.fullmatch(name) else clean(name)
        if len(name) < 2 or name in VAGUE or name.replace(".", "").isdigit() or (name, unit, id(node)) in seen:
            return
        seen.add((name, unit, id(node)))
        found.append(Said(name, unit, value, match[0], node, len(found), *around(box, way), bool(ONLY_SOME.search(re.sub(DATE, "", part)))))

    for box, way in sorted(boxes(page), key=lambda b: -len(b[1])):
        inside = list(texts(box))
        for node in box["children"]:
            if not isinstance(node, dict) or not isinstance(node.get("text"), str) or node.get("type") not in ("text", "button", None):
                continue
            for part in re.split(r"\s+·\s+|[，；、|。]", node["text"]):
                part = part.strip()
                hits = list(VALUE.finditer(part))
                if len(hits) == 1:
                    own = OWN.findall(VALUE.sub(" ", part))
                    if len(own) == 1 and len(own[0]) <= 7:
                        add(own[0], hits[0], node, box, way, part)
                    elif not re.search(r"[，；。]", node["text"]) and (label := re.fullmatch(r"([^\d¥]{2,12}?)[\s：:]*", part[:hits[0].start()])) and not part[hits[0].end():].strip():
                        add(label[1], hits[0], node, box, way, part)
                for street in STREET.finditer(part):
                    found.append(Said(road(street[1]), "号", street[2], street[0], node, len(found), *around(box, way), False))
        # In the row of a table only what has a number of its own is sure to be what the values are about.
        own = [n for n in inside if OWN.fullmatch(n["text"].strip())] if 4 < len(inside) <= 8 else []
        if not 2 <= len(inside) <= 4 and len(own) != 1:
            continue
        full = [(n, m) for n in inside if (m := VALUE.fullmatch(n["text"].strip()))]
        names = own or [n for n in inside if not VALUE.search(n["text"]) and len(n["text"]) <= 20]
        units = [read(m)[0] for _, m in full]
        for node, match in full:
            # A date in a row of three is when that was, not what the label is about.
            if units.count(read(match)[0]) == 1 and (len(inside) == 2 or read(match)[0] not in ("date", "time", "clock")):
                for name in names:
                    add(name["text"], match, node, box, way, node["text"])
    return found


def apart(a, b):
    """Whether two values may well be of two orders or days, or one a part or a multiple of the other."""
    if a.part or b.part or a.about and b.about and not a.about & b.about or a.unit not in ("date", "time") and a.days and b.days and not a.days & b.days:
        return True
    if a.unit in ("¥", "count"):
        low, high = sorted((abs(a.value), abs(b.value)))
        return not low or high % low == 0
    return False


def counted(page):
    """A filter that counts something else than the card of the same name on its page: [(card, filter)]."""
    filters = {}
    for node in texts(page):
        if node.get("type") == "button" and (m := re.fullmatch(r"([\u4e00-\u9fff]{2,6})\s*[(（]?(\d+)[)）]?", node["text"].strip())):
            filters.setdefault(clean(m[1]), []).append((node, m))
    found = []
    for box, _ in boxes(page):
        inside = [n for n in texts(box) if n.get("type") != "button"]
        names = [clean(n["text"]) for n in inside if not VALUE.search(n["text"])]
        if not 2 <= len(inside) <= 4 or len(names) != 1 or len(filters.get(names[0], ())) != 1:
            continue
        button, meant = filters[names[0]][0]
        counts = [(n, m) for n in inside for part in re.split(r"\s+·\s+|[，；、|。]", n["text"]) if not ONLY_SOME.search(part)
                  for m in VALUE.finditer(part) if m["unit"] in COUNTS]
        if len(counts) == 1 and float(counts[0][1]["number"].replace(",", "")) != float(meant[2]):
            node, m = counts[0]
            a, b = (Said(names[0], "count", float(v), t, n, 0, frozenset(), frozenset(), False)
                    for v, t, n in ((m["number"].replace(",", ""), m[0], node), (meant[2], button["text"], button)))
            found.append((a, b, ""))
    return found


def differences(page, others):
    """What a page says otherwise than the pages before it: [(its value, the other value, the other page's name)]."""
    mine, found = values(page), {}

    def one(said):
        """Names with one value of a kind. A name with several stands for several things."""
        kept = {}
        for s in said:
            kept.setdefault((s.name, s.unit), []).append(s)
        return {k: v for k, v in kept.items() if len({s.value for s in v if not s.part}) == 1}

    here = one(mine)
    for title, other in others:
        for key, there in one(values(other)).items():
            for a in here.get(key, ()):
                b = next((b for b in there if not apart(a, b)), None)
                if b and all(b.value != a.value for b in there):
                    found.setdefault(id(a.node), (a, b, title))
    for a, b, _ in counted(page):
        found.setdefault(id(a.node), (a, b, ""))
    return list(found.values())


def rewrite(page, name, text):
    """Give a text other numbers. A bar beside a percentage takes its new length."""
    way = next((way for box, w in boxes(page) for way in [(*w, box)] if any(isinstance(c, dict) and c.get("name") == name for c in box["children"])), None)
    if not way:
        return
    node = next(c for c in way[-1]["children"] if isinstance(c, dict) and c.get("name") == name)
    old, node["text"] = node["text"].strip(), text
    if not (re.fullmatch(r"\d+(?:\.\d+)?%", old) and re.fullmatch(r"\d+(?:\.\d+)?%", text)):
        return
    for box in reversed(way):
        if len(list(texts(box))) > 4:
            return
        bars = [c for b, _ in boxes(box) for c in b["children"] if isinstance(c, dict) and c is not node and c.get("width") == old]
        if bars:
            if len(bars) == 1:
                bars[0]["width"] = text
            return
