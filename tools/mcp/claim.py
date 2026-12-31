"""What an assistant says it changed, held against what it did change. A person decides by these words, so they promise nothing that is not there."""
import re

# What a clause can claim about the look, the fields that show it, and its name in an answer.
LOOKS = {
    "阴影": (re.compile(r"阴影|投影|浮起"), {"shadow"}),
    "边框": (re.compile(r"描边|边框|描线"), {"stroke", "stroke_ink"}),
    "圆角": (re.compile(r"圆角|胶囊"), {"radius"}),
    "渐变": (re.compile(r"渐变"), {"ink2"}),
    "字重": (re.compile(r"加粗|字重|粗体"), {"weight"}),
    "字号": (re.compile(r"字号|(放大|缩小|加大|调大|调小)(?=[^，；。]*(标题|文字|金额|数字|价格|字))"), {"h", "w", "size"}),
    "间距": (re.compile(r"间距|行距|边距|留白"), {"gap", "padding", "x", "y", "h"}),
    "颜色": (re.compile(r"颜色|配色|[^\s，；]色|白字|色调|底色"), {"ink", "ink2", "stroke_ink", "opacity", "paper"}),
}
# Other things a clause may tell of. Then it is not left out as a whole.
MORE = re.compile(r"大|小|高|宽|窄|字号|间距|留白|拉开|收紧|边距|行距|舒展|对齐|移|调换|排[在到成列]|新增|增加|添加|加入|插入|补|删|去掉|移除|换|改|突出|强化|弱化|区分|统一|层次|重点|醒目|写")
# Words that only say that a look was added.
GIVES = re.compile(r"加上|加了|增加|添加|加入|换成|换上|改成|改用|改为|统一|拉开|放大|加大|调大|增大|更大|加大|更?柔和|轻微?|大(?=圆角|阴影)|细(?=描边|边框)")
# Only what a clause names by itself. A size or a weight is mostly told of something else than the part that had it.
KEYS = {"shadow": "阴影", "stroke": "边框", "stroke_width": "边框"}


def wished(op):
    """The looks an operation gives. Taking away what was not there is no promise."""
    return {k for k in KEYS if op.get(k) not in (None, 0, "", "none")}


def changed(difference):
    """The fields that differ anywhere on a page."""
    return {k for fields in difference["changed"].values() for k in fields} | set(difference["page"]) | ({"x", "y", "w", "h"} if difference["moved"] else set())


def bare(rest):
    """Whether nothing else is told in a clause whose looks were taken out."""
    return not MORE.search(GIVES.sub("", rest))


def honest(intent, words, differences, wishes=()):
    """The words of a change without what it does not hold. `words` is the request, `differences` what became of every page, `wishes` what
    was asked for a part of a page and left it as it was: (what it is called, the field)."""
    fields, new = set().union(*map(changed, differences)), any(d["added"] for d in differences)
    # Something new brings its own look along.
    empty = [] if new else [name for name, (look, own) in LOOKS.items() if look.search(intent) and not own & fields]
    parts, same = re.split(r"([，；。])", intent), []
    kept = []
    for clause, mark in zip(parts[::2], [*parts[1::2], ""]):
        told = [name for name in empty if LOOKS[name][0].search(clause)]
        others = [name for name, (look, _) in LOOKS.items() if look.search(clause) and name not in told]
        rest = clause
        for name in told:
            rest = LOOKS[name][0].sub("", rest)
        if told and not others and bare(rest) and not any(LOOKS[name][0].search(words) for name in told):
            continue
        same += [name for name in told if name not in same]
        kept.append((clause, mark))
    if not kept:
        kept, same = [(intent, "")], empty
    text = "".join(c + m for c, m in kept).rstrip("，；。")
    notes = [f"{'、'.join(same)}和原来一样，没有改"] if same else []
    for called, key in wishes:
        name = KEYS.get(key)
        note = f"{called}的{name}原来就是这样，没有改"
        if name and name not in empty and LOOKS[name][0].search(text) and note not in notes and len(notes) < 2:
            notes.append(note)
    return text + (f"（{'；'.join(notes)}）" if notes else "")


def this_page(intent):
    """The words of a change that was kept to the open page."""
    return re.sub(r"(?:所有|全部|每个|各个?|整个|\d+\s*[个块张]?)(?:页面?|画板|网站|产品|应用|项目|小程序)(?:上|里|中)?的?", "这一页的", intent)
