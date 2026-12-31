"""The official style, components and templates in library/, in pieces an assistant can read."""
import difflib
import json
from pathlib import Path

from canvas import Refused

HERE = Path(__file__).resolve().parents[2] / "library"
PART = 6000


def load(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        raise RuntimeError("缺少官方素材目录 library/，请重新安装") from None


def items():
    return {kind: [load(path) for path in sorted((HERE / kind).glob("*.json"))] for kind in ("components", "templates")}


def listing():
    lines = {kind: [f"{i['id']} {i['title']}：{i['when']}" for i in found] for kind, found in items().items()}
    return dict(ok=True, style="style 字号、间距、圆角和颜色用途：出稿前先读", **lines,
                next="用 name 读取 style 和一两份最接近的。学结构和节奏，内容与风格按用户的需求重写")


def split(entries):
    """As many whole entries in each part as fit, and at least one."""
    parts, size = [], PART
    for entry in entries:
        more = len(json.dumps(entry, ensure_ascii=False, separators=(",", ":")))
        if size + more > PART:
            parts.append([])
            size = 0
        parts[-1].append(entry)
        size += more
    return parts


def item(name, part):
    if name == "style":
        entries, about = None, load(HERE / "style.json")
    else:
        found = {i["id"]: i for group in items().values() for i in group}
        if name not in found:
            available = ["style", *found]
            similar = difflib.get_close_matches(name, available, 3, 0.5)
            raise Refused("UNKNOWN_ITEM", f"没有名为 {name[:60]!r} 的素材", **(dict(similar=similar) if similar else {}),
                          available=available, next="从 available 里选一个名称")
        about = dict(found[name])
        key = "screens" if "submit" in about else "states"
        entries = about.pop("submit")["screens"] if key == "screens" else about.pop("states")
    parts = split(entries) if entries else [[]]
    if not 1 <= part <= len(parts):
        raise Refused("INVALID_ARGUMENTS", f"没有第 {part} 部分", next=f"part 可以是 1–{len(parts)}")
    if not entries:
        return dict(ok=True, **about)
    if part > 1:
        about = {k: about[k] for k in ("id", "when")}
    reply = dict(ok=True, **about)
    if key == "screens":
        reply["names"] = [s["name"] for s in entries]
        advice = "screens 可直接作为 canvas_create_screens 的参数格式。link 指向 names 里的页面，只用其中几屏时要改掉"
    else:
        advice = "node 可直接放进页面或容器的 children，再按需要加 link。width 是它需要的内容宽度"
    if len(parts) > 1:
        reply.update(part=part, parts=len(parts))
        if part < len(parts):
            advice = f'其余内容用 {{"name":"{name}","part":{part + 1}}} 读取。{advice}'
    return dict(reply, **{key: parts[part - 1]}, next=advice)
