"""Colours as the app stores them (app/typeface.blood): 0-15 are its palette, CUSTOM + 0xRRGGBB is any other."""
import re

CUSTOM = 1 << 24
PALETTE = ["171822", "fffcf2", "354bff", "d4ff42", "ff5935", "ffb5ca", "00775f", "88dfff",
           "ffffff", "f3f5f9", "dfe4ec", "5b677e", "273344", "aab8ca", "e7ecff", "b4fa53"]
NAMES = ["ink", "cream", "blue", "lime", "coral", "pink", "green", "sky",
         "white", "snow", "mist", "slate", "navy", "silver", "lavender", "neon"]
ALIASES = {"黑": 0, "黑色": 0, "米白": 1, "蓝": 2, "蓝色": 2, "荧光黄": 3, "橙红": 4, "橙": 4, "粉": 5, "粉色": 5,
           "深绿": 6, "绿": 6, "绿色": 6, "冰蓝": 7, "白": 8, "白色": 8, "灰白": 9, "浅灰": 10, "灰": 11, "灰色": 11,
           "深灰": 12, "银灰": 13, "淡蓝": 14, "亮绿": 15}
CSS = {"black": "000000", "red": "ff0000", "orange": "ffa500", "yellow": "ffff00", "purple": "800080",
       "violet": "8b5cf6", "indigo": "4b0082", "teal": "008080", "cyan": "00ffff", "aqua": "00ffff",
       "magenta": "ff00ff", "gray": "808080", "grey": "808080", "lightgray": "d3d3d3", "lightgrey": "d3d3d3",
       "darkgray": "555555", "darkgrey": "555555", "brown": "a52a2a", "gold": "ffd700", "beige": "f5f5dc",
       "maroon": "800000", "olive": "808000", "lightblue": "add8e6", "darkblue": "00008b", "darkgreen": "006400",
       "lightgreen": "90ee90", "salmon": "fa8072", "tomato": "ff6347", "crimson": "dc143c", "ivory": "fffff0"}


def _linear(value):
    rgb = [int(value[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in rgb]


def code(ink):
    """The rrggbb of a stored colour."""
    return f"{ink - CUSTOM:06x}" if ink >= CUSTOM else PALETTE[ink]


def luma(ink):
    return sum(k * c for k, c in zip((.2126, .7152, .0722), _linear(code(ink))))


def contrast(a, b):
    high, low = sorted((luma(a), luma(b)), reverse=True)
    return (high + .05) / (low + .05)


def between(a, b):
    """The colour halfway, for words on a two-colour fill."""
    a, b = code(a), code(b)
    return color("".join(f"{(int(a[i:i + 2], 16) + int(b[i:i + 2], 16)) // 2:02x}" for i in (0, 2, 4)))


def tint(ink, surface, share=.15):
    """A breath of a colour over what is behind it."""
    a, b = code(ink), code(surface)
    return color("".join(f"{round(int(a[i:i + 2], 16) * share + int(b[i:i + 2], 16) * (1 - share)):02x}" for i in (0, 2, 4)))


def readable(surface):
    return max((0, 8), key=lambda i: contrast(i, surface))


def muted(surface):
    best = max((11, 13), key=lambda i: contrast(i, surface))
    return best if contrast(best, surface) >= 4.5 else readable(surface)


def legible(ink, back, least=4.5, most=2.9):
    """A colour that is almost readable on another, a shade further away from it. One below most is far off and stays: it is a mistake to report."""
    if not most <= contrast(ink, back) < least:
        return ink
    a, b = code(ink), code(readable(back))
    for share in range(2, 100, 2):
        found = color("#" + "".join(f"{round((int(a[i:i + 2], 16) * (100 - share) + int(b[i:i + 2], 16) * share) / 100):02x}" for i in (0, 2, 4)))
        if contrast(found, back) >= least:
            return found
    return readable(back)


def color(value):
    """Return the stored colour or raise ValueError. A palette colour keeps its index."""
    if type(value) is int:
        if 0 <= value < 16 or CUSTOM <= value < 2 * CUSTOM:
            return value
        raise ValueError
    if not isinstance(value, str):
        raise ValueError
    key = value.strip().lower().replace(" ", "").replace("-", "").replace("_", "")
    if re.fullmatch(r"[0-9]{1,2}", key) and int(key) < 16:
        return int(key)
    if key in NAMES:
        return NAMES.index(key)
    if key in ALIASES:
        return ALIASES[key]
    rgb = CSS.get(key, key.lstrip("#"))
    if re.fullmatch(r"[0-9a-f]{3,4}", rgb):
        rgb = "".join(c * 2 for c in rgb)
    if not re.fullmatch(r"[0-9a-f]{6}([0-9a-f]{2})?", rgb):
        raise ValueError
    rgb = rgb[:6]
    return PALETTE.index(rgb) if rgb in PALETTE else CUSTOM + int(rgb, 16)


def swatch(ink):
    return f"#{code(ink)}" if ink >= CUSTOM else f"{NAMES[ink]} #{PALETTE[ink]}"
