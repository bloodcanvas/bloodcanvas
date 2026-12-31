#!/usr/bin/env python3
"""Read-only project inspection, review rendering, and scoped candidate creation."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys

import native

MIB = 1024 * 1024
FIELDS = {"ink", "text", "opacity", "radius", "stroke", "stroke_ink"}
PACKET_KEYS = {"schema", "project", "frame", "revision", "scope", "id", "intent", "changes"}
ROW_KEYS = {"node", "field", "before", "after"}


class Refused(Exception):
    def __init__(self, code, message, **details):
        self.payload = dict(ok=False, error=code, message=message, **details)


def strict_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise Refused("DUPLICATE_KEY", "请移除重复的 JSON 字段")
    return obj


def load(path, limit):
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise Refused("TOO_LARGE", f"文件上限为 {limit // MIB} MiB")
    value = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=strict_object)
    if not isinstance(value, dict):
        raise Refused("INVALID_JSON", "请输入 JSON 对象")
    return value


def invoke(exe, op, data, **args):
    response = native.invoke(exe, op, data, **args)
    if response["error"]:
        raise Refused(response["error"], response["message"])
    return response


def write_new(path, data):
    try:
        # O_EXCL also rejects symlinks, including dangling links.
        with path.open("xb") as file:
            file.write(data)
    except FileExistsError:
        raise Refused("EXISTS", "输出路径已存在，请使用新文件名") from None


def write_proposal(project_path, candidate):
    data = native.encode(candidate).encode()
    if len(data) > MIB:
        raise Refused("TOO_LARGE", "候选超过 1 MiB")
    folder = project_path.resolve().parent
    for part in (".canvas", "proposals"):
        folder /= part
        if folder.is_symlink():
            raise Refused("UNSAFE_PATH", "候选目录不能使用符号链接")
        folder.mkdir(exist_ok=True, mode=0o700)
    # The application id is never used as a path. Multiple models can submit
    # candidates for the same scope without clobbering one another.
    path = folder / (secrets.token_hex(16) + ".json")
    write_new(path, data)
    return path


def positive(value):
    return type(value) is int and 0 < value <= 9007199254740991


def rows(packet, original=False):
    if (set(packet) != PACKET_KEYS or type(packet["schema"]) is not int or packet["schema"] != 1
            or not positive(packet["frame"]) or type(packet["revision"]) is not int
            or not 0 <= packet["revision"] <= 9007199254740991
            or not all(isinstance(packet[k], str) and packet[k].strip() for k in ("project", "id", "intent"))
            or not isinstance(packet["scope"], list) or not 1 <= len(packet["scope"]) <= 256
            or not all(map(positive, packet["scope"])) or len(set(packet["scope"])) != len(packet["scope"])
            or not isinstance(packet["changes"], list) or not 1 <= len(packet["changes"]) <= 1536):
        raise Refused("INVALID_PACKET", "需要应用导出的第一版选区或候选 JSON")
    result = {}
    for row in packet["changes"]:
        if (not isinstance(row, dict) or set(row) != ROW_KEYS or not positive(row["node"])
                or row["node"] not in packet["scope"]
                or not all(isinstance(row[k], str) for k in ("field", "before", "after"))
                or row["field"] not in FIELDS or (original and row["before"] != row["after"])):
            raise Refused("INVALID_CHANGE", "修改项字段、节点或值格式不合法")
        key = row["node"], row["field"]
        if key in result:
            raise Refused("DUPLICATE_CHANGE", "同一属性只能修改一次")
        result[key] = row
    if original and {key[0] for key in result} != set(packet["scope"]):
        raise Refused("INVALID_PACKET", "选区内的每个对象都需要导出的原值")
    return result


def make_candidate(scope, edits, intent):
    allowed = rows(scope, True)
    changes = []
    for edit in edits:
        match = re.fullmatch(r"([1-9][0-9]{0,15})\.([a-z_]+)=(.*)", edit)
        if not match:
            raise Refused("BAD_SET", "请使用 --set 36.ink=2")
        node, field, after = match.groups()
        key = int(node), field
        if key not in allowed:
            raise Refused("OUT_OF_SCOPE", "属性不在导出的选区内", node=key[0], field=field)
        changes.append(dict(allowed[key], after=after))
    return dict(scope, intent=intent, changes=changes)


def validate_scope(exe, data, scope, **options):
    allowed = rows(scope, True)
    if scope["project"] != data["project"] or scope["revision"] != data["revision"]:
        raise Refused("STALE", "项目或版本已变化，请重新导出选区", stale=True)
    current = invoke(exe, "scope", data, frame=scope["frame"], nodes=scope["scope"], **options)
    exported = rows(json.loads(current["art"]), True)
    for (node_id, field), old in allowed.items():
        row = exported.get((node_id, field))
        if row is None:
            raise Refused("OUT_OF_SCOPE", "图层不可改稿或属性不在范围内", node=node_id, field=field)
        if row["before"] != old["before"]:
            raise Refused("STALE", "选区原值与项目不一致", node=node_id, field=field, stale=True)


def css(palette, ink):
    """Colours above the palette are 16777216 + 0xRRGGBB."""
    return palette[ink] if ink < len(palette) else f"#{ink - 16777216:06x}"


def page_details(page, palette, spec):
    for node in page["nodes"]:
        for name in ("image", "preview", "hidden"):
            node.pop(name)
        if spec:
            node["color"] = css(palette, node["ink"])
            node["strokeColor"] = css(palette, node["stroke_ink"])
            if node["ink2"] is not None:
                node["fillTo"] = css(palette, node["ink2"])
            if node["kind"] == "text":
                node["fontSize"] = node["h"]
                node["fontWeight"], node["textAlign"] = node["weight"], node["align"]
            elif node["kind"] == "button":
                node["fontSize"] = 16
                node["textColor"] = node["strokeColor"]
    if spec:
        page["background"] = css(palette, page["paper"])
        page["units"] = "board-local px"
    return page


def diagnostics(pages):
    warnings = []
    for page in pages:
        nodes = page["nodes"]
        for i, n in enumerate(nodes):
            if n["kind"] in ("text", "button"):
                size = n["h"] if n["kind"] == "text" else 16
                # A width estimate is a warning, not a blocking font measurement.
                width = sum(1 if ord(c) >= 0x800 or c in "MW" else .8 if "A" <= c <= "Z" else .62
                            for c in n["text"]) * size
                if width > n["w"]:
                    warnings.append(dict(code="TEXT_OVERFLOW", frame=page["id"], node=n["id"]))
            if n["action"]:
                for top in nodes[i + 1:]:
                    if (top["action"] and top["x"] <= n["x"] and top["y"] <= n["y"]
                            and top["x"] + top["w"] >= n["x"] + n["w"]
                            and top["y"] + top["h"] >= n["y"] + n["h"]):
                        warnings.append(dict(code="COVERED_HOTSPOT", frame=page["id"], node=n["id"]))
                        break
    return warnings


def execute(args):
    data = load(args.project, 16 * MIB)
    cmd = args.cmd
    # A model may receive only selection.json, with no access to the project.
    standalone = "scope" in data and "frames" not in data
    if standalone and (args.selection or args.frame or args.node or cmd in ("render", "spec")):
        raise Refused("NEEDS_PROJECT", "单独选区仅支持 read、check、propose 和 diff")
    if args.selection and (args.frame or args.node):
        raise Refused("OUT_OF_SCOPE", "传入选区时不能另行指定画板或节点")
    scope = data if standalone else (load(args.selection, MIB) if args.selection else None)
    if standalone and args.project.stat().st_size > MIB:
        raise Refused("TOO_LARGE", "选区超过 1 MiB")
    if not standalone and not {"project", "revision", "frames", "start"} <= set(data):
        raise Refused("INVALID_PROJECT", "请提供应用导出的完整项目")
    if (cmd in ("propose", "diff") or args.proposal) and scope is None:
        raise Refused("NEEDS_SCOPE", "需要应用导出的选区 JSON")
    exe = native.binary()
    frame = args.frame or 0
    nodes = [args.node] if args.node else []
    changes = []
    candidate = None
    if scope is not None:
        rows(scope, True)
        if not standalone:
            validate_scope(exe, data, scope)
        frame, nodes = scope["frame"], scope["scope"]
        if cmd == "propose":
            candidate = make_candidate(scope, args.set, args.intent)
        elif args.proposal:
            candidate = load(args.proposal, MIB)
        if candidate is not None:
            rows(candidate)
            invoke(exe, "validate", scope, candidate=native.encode(candidate))
            changes = [r for r in candidate["changes"] if r["before"] != r["after"]]
    base = dict(ok=True, project=data["project"], revision=data["revision"])
    if cmd == "propose":
        path = write_proposal(args.project, candidate)
        return dict(base, id=candidate["id"], path=str(path), changed=len(changes), projectChecked=not standalone)
    if cmd == "diff":
        return dict(base, changes=changes, frame=frame, stale=None if standalone else False)
    if standalone:
        return dict(base, projectChecked=False, scope=nodes, frame=frame,
                    changes=changes if candidate else scope["changes"])
    if nodes and not frame:
        raise Refused("NEEDS_FRAME", "图层编号需要配合 --frame")
    projection = dict(nodes=nodes, candidate=native.encode(candidate) if candidate else "")
    if cmd == "render":
        fmt = args.output.suffix.lower().lstrip(".")
        if fmt not in ("svg", "html") or (fmt == "html" and (nodes or frame)):
            raise Refused("OUTPUT_FORMAT", "全流程使用 .html，指定画板或选区请使用 .svg")
        if fmt == "svg" and not frame:
            frame = data["start"]
        art = invoke(exe, fmt, data, frame=frame, **projection)["art"]
        if not art:
            raise Refused("EMPTY_RENDER", "没有可渲染内容")
        write_new(args.output, art.encode())
        return dict(base, path=str(args.output), format=fmt)
    op = "overview" if cmd == "read" and not frame else "nodes"
    result = invoke(exe, op, data, frame=frame, **projection)
    frames = result["frames"]
    if cmd == "check":
        warnings = diagnostics(frames)
        if not frame and len(frames) < len(data["frames"]):
            warnings.append(dict(code="UNREACHABLE", count=len(data["frames"]) - len(frames)))
        return dict(base, checked=len(frames), warnings=warnings)
    if op == "overview":
        for page in frames:
            del page["nodes"]
    else:
        for page in frames:
            page_details(page, result["palette"], cmd == "spec")
    if frame:
        return dict(base, **frames[0])
    return dict(base, start=data["start"], frames=frames)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refused("ARGUMENTS", message)


def number(value):
    n = int(value)
    if not positive(n):
        raise argparse.ArgumentTypeError("编号必须为正整数")
    return n


def arguments():
    parser = Parser(description=__doc__)
    commands = parser.add_subparsers(dest="cmd", required=True)
    defaults = dict(frame=None, node=None, selection=None, proposal=None)
    for name in ("read", "check", "render", "spec", "diff", "propose"):
        p = commands.add_parser(name)
        p.set_defaults(**defaults)
        p.add_argument("project", type=Path)
        p.add_argument("--selection", type=Path)
        if name not in ("diff", "propose"):
            p.add_argument("--frame", type=number)
            p.add_argument("--node", type=number)
        if name in ("check", "diff", "render", "spec"):
            p.add_argument("--proposal", type=Path, required=name == "diff")
        if name == "render":
            p.add_argument("-o", "--output", type=Path, required=True)
        if name == "propose":
            p.add_argument("--intent", required=True)
            p.add_argument("--set", action="append", required=True, metavar="NODE.FIELD=VALUE")
    return parser.parse_args()


if __name__ == "__main__":
    try:
        reply = execute(arguments())
    except Refused as error:
        reply = error.payload
    except (ValueError, RecursionError, UnicodeError):
        reply = dict(ok=False, error="INVALID_JSON", message="无法解析 UTF-8 JSON")
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        reply = dict(ok=False, error="TOOL_ERROR", message=str(error))
    print(native.encode(reply))
    sys.exit(0 if reply["ok"] else 1)
