"""One colour of a page exchanged for another: `红色都换成蓝色`. Every shade of it goes, also one that nobody listed."""
import math
import re

from palette import _linear, code, color

SIGNS = "红橙黄绿青蓝紫粉"
# The start of a clause or a word for the whole page comes first: `按钮红色换成蓝色` speaks of the buttons.
WHOLE = re.compile(r"(?:^|[，。；！、,;\s]|把|将|所有的?|全部的?|(?:[页屏]面?|画板|网站|产品|应用|小程序|项目)(?:里|上|中)?的?)"
                   rf"([{SIGNS}])色?(?:系|调)?(?:都|全|也|统一|一律)*(?:换成|改成|变成|改为|换为|换|改)\s*[浅深淡暗亮]?([{SIGNS}])")
KEEPS = re.compile(r"除了|除外|以外|之外|保留|不要动|不动|别动|别改|留着|留下")


def wanted(words):
    """(old, new) when a request exchanges one colour on whole pages, else None."""
    found = WHOLE.search(words)
    return found.groups() if found and found[1] != found[2] and not KEEPS.search(words) else None


ALL = re.compile(r"都|全部|全都|所有|一律|统一|[每各]一?[个张块]?[页屏]|整个?(?:产品|网站|应用|小程序|项目|app)", re.I)
OTHERS = re.compile(r"(?:别的|其[他它]的?|另外的?|剩下的?)(?:几|两)?[个张块]?(?:页|屏|画板)")


def everywhere(words):
    """Whether an exchanged colour is meant for every page. Without a word for it, it is the open one."""
    return bool(ALL.search(words) or OTHERS.search(words)) and not re.search(r"只|这一?[个张块]?[页屏]|当前[页屏]|本页", words)


def lch(ink):
    """Lightness, strength and angle, the way they look."""
    r, g, b = _linear(code(ink))
    l, m, s = (math.cbrt(x) for x in (.4122214708 * r + .5363325363 * g + .0514459929 * b, .2119034982 * r + .6806995451 * g + .1073969566 * b,
                                      .0883024619 * r + .2817188376 * g + .6299787005 * b))
    a, b = 1.9779984951 * l - 2.4285922050 * m + .4505937099 * s, .0259040371 * l + .7827717662 * m - .8086757660 * s
    return .2104542553 * l + .7936177850 * m - .0040720468 * s, math.hypot(a, b), math.degrees(math.atan2(b, a)) % 360


def ink_of(light, strong, angle):
    """The nearest colour a screen can show, weaker where it must be."""
    while True:
        a, b = strong * math.cos(math.radians(angle)), strong * math.sin(math.radians(angle))
        l, m, s = (x ** 3 for x in (light + .3963377774 * a + .2158037573 * b, light - .1055613458 * a - .0638541728 * b, light - .0894841775 * a - 1.2914855480 * b))
        rgb = (4.0767416621 * l - 3.3077115913 * m + .2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - .3413193965 * s,
               -.0041960863 * l - .7034186147 * m + 1.7076147010 * s)
        if strong < .002 or all(-.0005 <= c <= 1.0005 for c in rgb):
            return color("#" + "".join(f"{round(255 * min(1, max(0, 12.92 * c if c <= .0031308 else 1.055 * max(c, 0) ** (1 / 2.4) - .055))):02x}" for c in rgb))
        strong *= .95


def apart(a, b):
    return abs((a - b + 180) % 360 - 180)


ANGLES = dict(红=27, 橙=55, 黄=95, 绿=145, 青=200, 蓝=262, 紫=305, 粉=0)
# How far a strong shade may be from what was exchanged. Greens stay green for long, beside red the browns begin at once.
WIDE = dict(绿=24, 蓝=20, 青=16, 紫=16)
FIELDS = ("ink", "ink2", "stroke_ink")


def seen(l, field):
    """Whether this colour of a layer shows."""
    if l["kind"] in ("group", "image") or l.get("locked") or l.get("hidden") or l.get(field) is None:
        return False
    return field != "stroke_ink" or l["kind"] in ("button", "path") or bool(l.get("stroke"))


def turned(before, after, old, new):
    """{old colour: new colour} of what a change exchanged already."""
    was, found = {l["id"]: l for l in before["layers"]}, {}
    both = [(was[l["id"]].get(f), l.get(f)) for l in after["layers"] if l["id"] in was for f in FIELDS if seen(l, f)]
    for a, b in [*both, (before["paper"], after["paper"])]:
        if a is None or b is None or a == b:
            continue
        (_, c, h), (_, d, k) = lch(a), lch(b)
        if c > .04 and d > .04 and apart(h, ANGLES[old]) < 28 and apart(k, ANGLES[new]) < 40:
            found.setdefault(a, b)
    return found


def shows(board, name):
    """Whether a page has this colour at all."""
    inks = [l[f] for l in board["layers"] for f in FIELDS if seen(l, f)] + [board["paper"]]
    return any(strong > .05 and apart(angle, ANGLES[name]) < 28 for _, strong, angle in map(lch, inks))


def left(board, turn):
    """What is strong must be nearly the same colour: beside a red the brown of a picture is another one. A pale one drifts further.
    Greys and dark inks with a breath of it are nobody's green or red.
    [(layer or None for the page, field, colour)] that still have a shade of what was exchanged."""
    angles = [(h, next((w for n, w in WIDE.items() if apart(h, ANGLES[n]) < 28), 12)) for h in (lch(a)[2] for a in turn)]

    def same(ink):
        light, strong, angle = lch(ink)
        pale = light > .86
        near = 26 if strong > .025 else 14
        return ink in turn or (pale and strong > .014 or strong > .05) and any(apart(angle, a) < (max(near, wide) if pale else wide) for a, wide in angles)
    return [(l, f, l[f]) for l in board["layers"] for f in FIELDS if seen(l, f) and same(l[f])] \
        + ([(None, "paper", board["paper"])] if same(board["paper"]) else [])


def answer(ink, turn):
    """What a shade becomes: as light as it was, in the new colour."""
    if ink in turn:
        return turn[ink]
    light, strong, angle = lch(ink)
    near = min(turn, key=lambda a: abs(lch(a)[0] - light))
    return ink_of(light, strong, lch(turn[near])[2])
