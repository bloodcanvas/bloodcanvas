"""Where the pages of a design are on the canvas, and links between them and pages that are added later.

A candidate has its own page numbers; the editor gives new ones when it is taken. The next project it sends shows them."""
import json
import re
import sys

import edit
from canvas import Refused
from store import encode
from tools import Tools

KEPT, PATIENCE = 60, 8


def load(store):
    try:
        found = json.loads(store.text("taken.json"))
        return found if isinstance(found.get("runs"), dict) and isinstance(found.get("waiting"), list) else dict(runs={}, waiting=[])
    except (ValueError, AttributeError):
        return dict(runs={}, waiting=[])


def canvas_of(store):
    """(project, frames) as the editor last sent them."""
    text = store.synced()[0]
    data = json.loads(text) if text else dict(project="", frames=[])
    return data["project"], data["frames"]


def accepted(store, seq):
    """The user took a candidate. Its pages are looked for from now on."""
    item = store.item(seq) if seq else None
    if not item or item["kind"] != "screens" or not json.loads(item["body"]).get("run"):
        return
    with store.locked():
        known = load(store)
        if seq not in [w["seq"] for w in known["waiting"]]:
            known["waiting"].append(dict(seq=seq, tries=0))
            store.write(store.root / "taken.json", encode(known))


def settle(store):
    """Find the pages of what was taken, and offer the links into them."""
    if not load(store)["waiting"]:
        return
    (project, frames), ready = canvas_of(store), []
    with store.locked():
        known = load(store)
        still = []
        # The latest candidate has the highest numbers.
        for w in reversed(known["waiting"]):
            item = store.item(w["seq"])
            body = json.loads(item["body"]) if item else None
            plan = (store.plan(body["run"]) or {}).get("plan") if body else None
            if not plan:
                continue
            claimed = {i for t in known["runs"].values() if t["project"] == project for i in t["pages"].values()}
            found = locate(frames, body["frames"], claimed)
            if found:
                known["runs"][body["run"]] = dict(project=project, pages={
                    plan["screens"][f["id"] - 1]["key"]: found[f["id"]] for f in body["frames"]})
                ready.append((body["run"], plan))
            elif w["tries"] < PATIENCE:
                still.insert(0, dict(w, tries=w["tries"] + 1))
        known["waiting"] = still
        known["runs"] = dict(list(known["runs"].items())[-KEPT:])
        store.write(store.root / "taken.json", encode(known))
    for run, plan in ready:
        try:
            offer(store, run, plan, known["runs"][run]["pages"])
        except (Refused, OSError, RuntimeError, ValueError, KeyError) as error:
            print(f"links: {error}", file=sys.stderr)


def locate(frames, given, claimed):
    """{number in the candidate: number on the canvas}: the editor numbers its pages one after another, in order."""
    boards = {f["id"]: f["board"] for f in frames}

    def same(a, b):
        return b and (a.get("name"), a["w"], len(a["layers"])) == (b.get("name"), b["w"], len(b["layers"]))
    for base in sorted(boards, reverse=True):
        if all(base + i not in claimed and same(f["board"], boards.get(base + i)) for i, f in enumerate(given)):
            return {f["id"]: base + i for i, f in enumerate(given)}
    return None


def boards(store, saved):
    """{key: number on the canvas} for the screens of an earlier design that are still there."""
    project, frames = canvas_of(store)
    taken = load(store)["runs"].get(saved.get("run"), dict(project=project, pages={}))
    if taken["project"] != project:
        return {}
    taken = taken["pages"]
    there, names, found = {f["id"] for f in frames}, {}, {}
    for f in frames:
        names.setdefault((f["board"].get("name"), f["board"]["w"]), []).append(f["id"])
    for s in saved["plan"]["screens"]:
        id_ = taken.get(s["key"]) or s.get("board")
        if id_ not in there:
            # Taken before this was noted down. A name that occurs twice says nothing.
            same = names.get((s["name"], s["w"]), [])
            id_ = same[0] if len(same) == 1 else 0
        if id_:
            found[s["key"]] = id_
    return found


def entries(board):
    """[(words, layer to set, page they open now or 0)] for the short words of a page."""
    taps, found = [l for l in board["layers"] if l.get("action")], []
    for l in board["layers"]:
        words = l["text"].strip()
        if not 1 < len(words) <= 12 or "\n" in words or re.fullmatch(r"[\d.,:¥%+/ -]+", words):
            continue
        # A card that opens a page is a shape with an action behind its words. The smallest one is meant.
        x, y = l["x"] + l["w"] / 2, l["y"] + l["h"] / 2
        under = [t for t in taps if t["x"] <= x <= t["x"] + t["w"] and t["y"] <= y <= t["y"] + t["h"]]
        tap = min(under, key=lambda t: t["w"] * t["h"], default=None)
        if not tap or tap["action"] == "navigate":
            found.append((words, tap["id"] if tap else l["id"], tap["target"] if tap else 0))
    return found


def openings(store, saved):
    """What on the earlier pages could lead to a new one, for the planner."""
    at, frames = boards(store, saved), {f["id"]: f["board"] for f in canvas_of(store)[1]}
    names, lines = {id_: s["name"] for s in saved["plan"]["screens"] if (id_ := at.get(s["key"]))}, []
    tabs = {b.get("text") for b in saved["plan"].get("bar", {}).values()}
    for s in saved["plan"]["screens"]:
        words = list(dict.fromkeys(w + (f"（现在打开{names[to]}）" if to in names else "") for w, _, to in entries(frames[at[s["key"]]])
                                   if not to or w not in tabs | {names.get(to)}))[:30] if s["key"] in at else []
        if words:
            lines.append(f"{s['key']}：{'、'.join(words)}")
    return "\n".join(lines)[:3000]


def release(store, run):
    """What comes after a run is not bound to what was selected when it was asked for."""
    with store.locked():
        held = edit.kept(store, "targets.json")
        held[run] = dict(page=0, layers=[])
        store.write(store.root / "targets.json", encode(held))


def offer(store, run, plan, taken):
    """Propose that existing words open the page that was just taken."""
    frames, known, ops, said = {f["id"]: f["board"] for f in canvas_of(store)[1]}, {s["key"]: s for s in plan["screens"]}, [], []
    for key, id_ in taken.items():
        source = known[key].get("from") or {}
        old = known.get(source.get("page"), {})
        layer = next((i for words, i, _ in entries(frames[old["board"]]) if words == source.get("text")), 0) if old.get("board") in frames else 0
        if layer:
            ops.append(dict(op="set", page=old["board"], node=layer, link=str(id_)))
            said.append(f"「{old['name']}」的“{source['text']}”打开「{known[key]['name']}」")
    if not ops:
        return
    # What the user has selected by now has nothing to do with this.
    release(store, run)
    edit.edit(Tools(store, run), dict(intent=("让" + "，".join(said))[:80], ops=ops))
    body = store.plan(run) or {}
    store.message("agent", f"可以让{'，'.join(said)}，等你采用。", **({"session": body["session"]} if body.get("session") else {}))
