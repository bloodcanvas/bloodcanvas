"""What a change may look like, and what an assistant may not overwrite. See docs/v1-collab.md."""
import re

SAFE = 1 << 53
SMALL = 1 << 31
OPS = ("set", "add", "remove", "order", "frame", "note")
OP = dict(op="", frame=0, layer=0, field="", layers=[], frames=[], notes=[])
OP["from"] = OP["to"] = ""
# Every field with a value of its kind. `ink2` may be missing.
LAYER = dict(kind="", x=-1, y=-1, w=-1, h=-1, ink=0, text="", id=0, action="", target=0, radius=-1, hidden=False, locked=False, image="",
             preview=[0], parent=0, flow="", width_mode="", fixed_w=-1, fixed_offset=-1, gap=-1, padding=-1, opacity=-1, stroke=-1,
             stroke_ink=0, weight=-1, align="", lines=-1, fit="", points=[-1], dash=False, head="", tail="", icon="", shadow=-1, ink2=None,
             smooth=False, area=False)
BOARD = dict(paper=0, layers=[], w=-1, h=-1, name="", next_id=0, source="")

# A remark about a page or a layer, or about another remark. Who and when are read from the change, never from here.
NOTE = dict(id="", frame=0, node=0, x=-1, y=-1, text="", done=False, settled="", by="", at=0, about="", home="")


def words(text, most):
    text = text.strip() if isinstance(text, str) else ""
    return text if len(text) <= most and text.isprintable() else ""


def fits(value, like):
    """Whether every editor can read `value`. A 0 stands for an unsigned number, a -1 for a signed one."""
    if like is None:
        return value is None or fits(value, 0)
    if isinstance(like, list):
        return isinstance(value, list) and (not like or all(fits(v, like[0]) for v in value))
    if type(value) is not type(like):
        return False
    return not isinstance(value, int) or isinstance(value, bool) or (0 <= value < SAFE if like == 0 else -SMALL <= value < SMALL)


def shaped(value, form, need):
    return isinstance(value, dict) and set(need) <= set(value) <= set(form) and all(fits(v, form[k]) for k, v in value.items())


def good_layer(layer):
    return shaped(layer, LAYER, ("kind", "x", "y", "w", "h", "ink", "id"))


def good_frame(frame):
    return isinstance(frame, dict) and set(frame) == {"id", "x", "y", "board"} and fits(frame["id"], 0) and fits(frame["x"], -1) \
        and fits(frame["y"], -1) and shaped(frame["board"], BOARD, ("paper", "layers")) and all(map(good_layer, frame["board"]["layers"]))


def good_note(note):
    return shaped(note, NOTE, ("id", "frame", "node", "x", "y", "text")) and re.fullmatch(r"s[0-9]{1,7}-[0-9a-z-]{1,40}", note["id"]) is not None \
        and 0 < len(note["text"].encode()) <= 1000 and all(0 <= note[k] <= 4096 for k in "xy") and all(len(note.get(k, "")) <= 128 for k in ("about", "by", "settled", "home"))


def good_op(op):
    return shaped(op, OP, ("op", "frame")) and op["op"] in OPS \
        and (op["op"] != "add" or len(op.get("layers", [])) == 1 and op["layers"][0].get("id") == op.get("layer")) \
        and (op["op"] != "frame" or op.get("field") in ("add", "remove") and len(op.get("frames", [])) == 1) \
        and (op["op"] != "note" or op.get("field") == "settle" and op.get("to") in ("true", "false") and bool(op.get("from"))
             or op.get("field") == "write" and len(op.get("notes", [])) == 1) \
        and all(map(good_note, op.get("notes", []))) and all(map(good_layer, op.get("layers", []))) and all(map(good_frame, op.get("frames", [])))


def problem(change, seat):
    """Why a change can't be kept, or nothing."""
    if type(seat) is not int or not isinstance(change, dict):
        return "修改的格式不对"
    by = change.get("by")
    if not isinstance(change.get("id"), str) or not re.fullmatch(rf"s{seat}-[0-9a-z-]{{1,40}}", change["id"]):
        return "修改的编号不对"
    if not fits(change.get("base"), 0) or not isinstance(change.get("label"), str) or len(change["label"].encode()) > 2000:
        return "修改的格式不对"
    if not isinstance(by, dict) or by.get("kind") not in ("user", "ai") or not set(by) <= {"kind", "id", "name", "for", "run"} \
            or not all(isinstance(v, str) and len(v.encode()) <= 200 for v in by.values()):
        return "缺少作者"
    ops = change.get("ops")
    if not isinstance(ops, list) or not 0 < len(ops) <= 60000 or not all(map(good_op, ops)):
        return "修改的内容不对，请更新编辑器或服务器"
    return ""


# An assistant at work for somebody who is there.
HELPER = dict(agent="", name="", frame=0, layers=[0])


def no_place(value):
    """Why this can't say where somebody is, or nothing."""
    if value.get("gone") is True:
        return ""
    if set(value) != {"frame", "layers", "helpers"} or not fits(value["frame"], 0) or not fits(value["layers"], [0]) or len(value["layers"]) > 256 \
            or not isinstance(value["helpers"], list) or len(value["helpers"]) > 12 or not all(shaped(h, HELPER, HELPER) for h in value["helpers"]) \
            or not all(len(h["layers"]) <= 256 and len((h["agent"] + h["name"]).encode()) <= 200 for h in value["helpers"]):
        return "位置的格式不对"
    return ""


def key(op):
    if op["op"] == "set":
        return op["frame"], op.get("layer", 0), op["field"]
    return op["frame"], op.get("layer", 0), op["op"]


def number(text):
    return int(text) if re.fullmatch(r"[0-9]{1,16}", text) else 0


class Touched:
    """What was changed, and when last. Read once, it answers for any number of changes, however old their base is."""

    def __init__(self):
        self.keys, self.layers, self.frames = {}, {}, {}

    def add(self, seq, ops):
        """In the order of `seq`."""
        for op in ops:
            self.keys[key(op)] = seq
            self.layers[op["frame"], op.get("layer", 0)] = seq
            self.frames[op["frame"]] = seq
            # Something was put into a group, or leads to a page: both are in use now.
            if op.get("field") == "parent":
                self.layers[op["frame"], number(op.get("to", ""))] = seq
            elif op.get("field") in ("target", "start"):
                self.frames[number(op.get("to", ""))] = seq

    def held(self, ops, base):
        """The places in `ops` that would take back what was changed after `base`."""
        out = []
        for i, op in enumerate(ops):
            frame, at = op["frame"], 0
            if op["op"] in ("set", "order"):
                at = self.keys.get(key(op), 0)
            elif op["op"] == "remove":
                at = self.layers.get((frame, op.get("layer", 0)), 0)
            elif op["op"] == "frame" and op["field"] == "remove":
                at = self.frames.get(frame, 0)
            if at > base:
                out.append(i)
        return out


def held(ops, by_people):
    """The places in `ops`, made by an assistant or an undo, that would take back what a person did in the meantime."""
    touched = Touched()
    touched.add(1, by_people)
    return touched.held(ops, 0)
