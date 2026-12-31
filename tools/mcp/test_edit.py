"""canvas_edit: what is asked for changes, the page closes up or makes room, and the rest stays exactly the same."""
import copy
import json
import re
import sys
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import design  # noqa: E402
import edit  # noqa: E402
import reflow  # noqa: E402
from store import Store, encode  # noqa: E402
from test_server import AGY, NIGHT, SAMPLE, Case, until  # noqa: E402
from tools import Tools  # noqa: E402


def text(words, size=16, **more):
    return dict(type="text", text=words, size=size, **more)


def row(*children, **more):
    return dict(type="row", children=list(children), **more)


def card(title, price, **more):
    return dict(type="frame", name=title, fill="white", radius=16, padding=16, gap=10, children=[
        row(text(title, 20), text(price, weight=600), justify="between"), text("星河羽毛球馆", 14, color="slate")], **more)


HOME = dict(name="首页", background="snow", children=[
    row(text("附近的球局", 32), dict(type="icon", icon="heart")),
    text("今天 12 月 30 日", 14, color="slate"),
    dict(type="frame", name="list", gap=14, children=[card("下班后", "¥35"), card("混双", "¥40"), card("晚练", "¥28")]),
    dict(type="spacer"),
    dict(type="button", text="发起球局", fill="lime", link="详情")])
DETAIL = dict(name="详情", children=[
    text("下班后，来场双打", 28), dict(type="frame", fill="lime", padding=16, radius=12, children=[text("还差 2 人")]),
    text("19:20 在 3 号场集合，先热身再轮换搭档。球我来带，记得带球拍、穿室内运动鞋。"), dict(type="button", text="返回", action="back")])


class Editing(Case):
    def setUp(self):
        super().setUp()
        self.store = Store(self.space)
        frames, start, report = design.compile_screens([HOME, DETAIL])
        self.assertFalse(report.failed(), report.problems)
        self.data = dict(reserve=1, schema=1, project="p", revision=1, start=start, active=1, next_id=3, frames=frames, notes=[], comments=[])
        self.tools = Tools(self.store)
        self.point()

    def point(self, page=1, layers=()):
        self.store.sync(encode(self.data), "")
        edit.keep_target(self.store, dict(page=page, layers=list(layers)))

    def board(self, page=1):
        return next(f["board"] for f in self.data["frames"] if f["id"] == page)

    def find(self, words, page=1):
        return next(l for l in self.board(page)["layers"] if words in l["text"])

    def card(self, words):
        """The outermost group of a card."""
        by_id = {l["id"]: l for l in self.board()["layers"]}
        l = self.find(words)
        while not any(k["kind"] == "rect" and k["parent"] == l["id"] for k in by_id.values()):
            l = by_id[l["parent"]]
        return l

    def ask(self, *ops, ok=True, **more):
        reply, failed = self.tools.call("canvas_edit", dict(dict(intent="改一改", ops=list(ops)), **more))
        self.assertEqual(ok, not failed, reply)
        if not ok:
            self.assertTrue(reply["next"])
            return reply
        item = self.store.item(reply["seq"])
        self.assertEqual(item["kind"], "revision")
        body = json.loads(item["body"])
        for p in body["pages"]:
            self.assertEqual(p["before"], self.board(p["frame"]))
            self.clean(p["after"])
        return body

    def clean(self, board):
        ids = [l["id"] for l in board["layers"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreater(board["next_id"], max(ids))
        self.assertTrue(all(l["parent"] == 0 or l["parent"] in ids for l in board["layers"]))

    def one(self, *ops):
        body = self.ask(*ops)
        page, = body["pages"]
        return page["after"], edit.difference(page["before"], page["after"])

    @staticmethod
    def at(board, id_):
        return next(l for l in board["layers"] if l["id"] == id_)

    def test_a_path_changes_colour_and_width_and_is_filled(self):
        self.data["frames"], self.data["start"], report = design.compile_screens([dict(name="首页", children=[
            text("本周", 24), dict(type="sparkline", values=[3, 5, 4], color="blue"),
            dict(type="path", height=100, points=[[0, 0], [1, .5], [.2, 1]], color="blue")])])
        self.assertFalse(report.failed(), report.problems)
        self.point()
        spark, loop = (l for l in self.board()["layers"] if l["kind"] == "path")
        after, _ = self.one(dict(op="set", node=spark["id"], color="coral"))
        now = next(l for l in after["layers"] if l["id"] == spark["id"])
        self.assertEqual((now["stroke_ink"], now["points"]), (4, spark["points"]))
        after, _ = self.one(dict(op="set", node=spark["id"], fill="sky", stroke_width=5))
        now = next(l for l in after["layers"] if l["id"] == spark["id"])
        self.assertEqual((now["area"], now["ink"], now["stroke_ink"], now["stroke"]), (True, 7, 2, 5))
        after, _ = self.one(dict(op="recolor", colors=[{"from": "blue", "to": "green"}]))
        self.assertEqual({l["stroke_ink"] for l in after["layers"] if l["kind"] == "path"}, {6})
        after, _ = self.one(dict(op="set", node=spark["id"], width=200))
        self.assertEqual(next(l["w"] for l in after["layers"] if l["id"] == spark["id"]), 200)

    def test_an_untouched_page_reads_back_exactly(self):
        boards = [f["board"] for f in self.data["frames"] + json.loads(NIGHT)["frames"] + SAMPLE.get("frames", [])]
        for board in boards:
            for touched in (False, True):
                root, _ = reflow.read(board)
                for n in root.walk():
                    n.dirty = touched and n.kind in ("box", "col", "row", "over")
                self.assertEqual(reflow.settle(root, 844), board["h"])
                for n in root.walk():
                    self.assertEqual((n.x, n.y, n.w, n.h), (n.ox, n.oy, n.ow, n.oh))

    def test_a_bigger_title_pushes_the_rest_down(self):
        title, date, button = self.find("附近的球局"), self.find("今天"), self.find("发起球局")
        self.point(layers=[title["id"]])
        after, d = self.one(dict(op="set", node=title["id"], size=44))
        self.assertEqual(self.at(after, title["id"])["h"], 44)
        self.assertEqual(self.at(after, date["id"])["y"], date["y"] + 12)
        # The button at the bottom stays there, and the page keeps its height.
        self.assertEqual(self.at(after, button["id"])["y"], button["y"])
        self.assertEqual((after["h"], list(d["changed"]), d["added"], d["removed"]), (844, [title["id"]], [], []))

    def test_a_title_that_no_longer_fits_wraps(self):
        title = self.find("下班后，来场双打", 2)
        self.point(2, [title["id"]])
        after, d = self.one(dict(op="set", node=title["id"], text="下班后，来一场痛快的羽毛球双打吧", size=40))
        lines = [l for l in after["layers"] if l["kind"] == "text" and l["h"] == 40]
        self.assertGreater(len(lines), 1)
        self.assertEqual("".join(l["text"] for l in lines), "下班后，来一场痛快的羽毛球双打吧")
        self.assertEqual(lines[0]["id"], title["id"])
        self.assertEqual(self.at(after, lines[0]["parent"])["kind"], "group")
        self.assertGreaterEqual(self.find("还差", 2)["y"] + 1, 0)
        self.assertGreater(self.at(after, self.find("还差", 2)["id"])["y"], lines[-1]["y"] + 40)
        self.assertEqual(list(d["changed"]), [title["id"]])

    def test_a_removed_block_leaves_no_gap(self):
        first, gone, last = (self.card(w) for w in ("下班后", "混双", "晚练"))
        self.point(layers=[gone["id"]])
        after, d = self.one(dict(op="remove", node=gone["id"]))
        self.assertEqual(self.at(after, last["id"])["y"], gone["y"])
        self.assertEqual(self.at(after, first["id"]), first)
        self.assertEqual((d["changed"], d["added"]), ({}, []))
        self.assertEqual(set(d["removed"]), edit.below(self.board()["layers"], [gone["id"]]))

    def test_cards_become_columns_and_columns_become_cards(self):
        cards = [self.card(w) for w in ("下班后", "混双", "晚练")]
        ids = [c["id"] for c in cards]
        self.point(layers=ids)
        after, d = self.one(dict(op="arrange", nodes=ids, columns=2))
        a, b, c = (self.at(after, i) for i in ids)
        self.assertEqual((a["y"], a["w"], a["h"]), (b["y"], b["w"], b["h"]))
        self.assertEqual((a["x"], b["x"] + b["w"], c["x"]), (cards[0]["x"], cards[0]["x"] + cards[0]["w"], a["x"]))
        self.assertEqual(c["y"], a["y"] + a["h"] + 12)
        self.assertEqual((c["w"], d["removed"]), (a["w"], []))
        self.assertTrue(all(i in edit.below(self.board()["layers"], ids) for i in d["changed"]))
        # And back.
        self.data["frames"][0]["board"] = after
        self.point(layers=ids)
        back, _ = self.one(dict(op="arrange", nodes=ids, columns=1))
        self.assertEqual({self.at(back, i)["w"] for i in ids}, {cards[0]["w"]})
        self.assertEqual(sorted({self.at(back, i)["y"] for i in ids}), [self.at(back, i)["y"] for i in ids])

    def test_new_things_make_room_and_take_the_look_they_are_given(self):
        title = self.find("附近的球局")
        date, button = self.find("今天"), self.find("发起球局")
        after, d = self.one(dict(op="insert", node=title["id"], place="below", content=row(*(
            dict(type="frame", fill=f, radius=16, padding=[8, 14], children=[text(w, 13)]) for w, f in (("全部", "lime"), ("双打", "white"))))))
        chip = next(l for l in after["layers"] if l["text"] == "双打")
        self.assertGreater(chip["y"], title["y"] + title["h"])
        self.assertGreater(self.at(after, date["id"])["y"], chip["y"] + chip["h"])
        self.assertEqual((self.at(after, button["id"])["y"], d["changed"], d["removed"]), (button["y"], {}, []))
        self.assertTrue(all(i >= self.board()["next_id"] for i in d["added"]))
        # Beside something, in its line.
        price = self.find("¥40")
        after, d = self.one(dict(op="insert", node=price["id"], place="right", content=dict(type="icon", icon="heart", size=20)))
        heart = self.at(after, d["added"][0])
        self.assertGreaterEqual(heart["x"], self.at(after, price["id"])["x"] + price["w"])
        self.assertLess(abs(heart["y"] + 10 - price["y"] - 8), 6)

    def test_a_narrow_row_goes_on_in_the_next_line_and_tags_stay_whole(self):
        """A price, a time or a tag in two lines looks broken."""
        for f in self.data["frames"][:1]:
            f["board"] = design.compile_screens([dict(name="首页", children=[dict(type="frame", gap=12, padding=20, children=[
                dict(type="frame", name=str(i), fill="white", radius=12, padding=12, gap=8, children=[
                    text(f"第 {i} 场", 20), row(dict(type="frame", fill="lime", radius=12, padding=[4, 10], children=[text("新手友好", 12)]),
                                             text("已报 6/8 人", 12), text("看详情 →", 12, id=f"more{i}"))]) for i in (1, 2)])])])[0][0]["board"]
        self.point()
        after, _ = self.one(dict(op="arrange", nodes=[self.card(f"第 {i} 场")["id"] for i in (1, 2)], columns=2))
        words = [l["text"] for l in after["layers"]]
        for whole in "新手友好", "已报 6/8 人", "看详情 →":
            self.assertEqual(words.count(whole), 2, words)
        tag, more = (next(l for l in after["layers"] if l["text"] == t) for t in ("新手友好", "看详情 →"))
        self.assertGreater(more["y"], tag["y"])

    def test_a_new_tag_is_as_wide_as_its_words(self):
        first = self.card("下班后")["id"]
        after, _ = self.one(dict(op="insert", node=first, place="end", content=dict(
            type="frame", fill="orange", radius=10, padding=[4, 10], children=[text("快满了", 12)])))
        l = next(l for l in after["layers"] if l["text"] == "快满了")
        back = max((b for b in after["layers"] if b["kind"] == "rect" and b["x"] <= l["x"] and b["y"] <= l["y"] < b["y"] + b["h"]),
                   key=lambda b: b["id"])
        self.assertLess(back["w"], 80)

    def test_the_end_of_a_line_is_its_right_side(self):
        line = next(l["parent"] for l in self.board()["layers"] if l["kind"] == "icon")
        after, _ = self.one(dict(op="insert", node=line, place="end", content=dict(type="icon", icon="search", size=24)))
        heart, new = (next(l for l in after["layers"] if l["icon"] == i) for i in ("heart", "search"))
        self.assertGreater(new["x"], heart["x"])
        self.assertLess(new["y"], heart["y"] + heart["h"])
        # The line grows with what comes in, and the rest makes room.
        after, _ = self.one(dict(op="insert", node=line, place="end", content=dict(type="button", text="发起", width=90, height=64)))
        button, date = next(l for l in after["layers"] if l["text"] == "发起"), next(l for l in after["layers"] if "今天" in l["text"])
        self.assertGreaterEqual(date["y"], button["y"] + button["h"])

        # A line that does not reach the right side: the new thing still stands there.
        self.data["frames"][0]["board"] = design.compile_screens([dict(name="首页", children=[dict(type="frame", padding=20, children=[
            dict(type="frame", fill="white", radius=12, padding=16, children=[text("混双", 20), row(text("中级", 12), text("已报 9/12 人", 12))])])])])[0][0]["board"]
        self.point()
        line = self.find("中级")["parent"]
        after, _ = self.one(dict(op="insert", node=line, place="end", content=dict(type="text", text="快满了", size=12)))
        new, back = next(l for l in after["layers"] if l["text"] == "快满了"), next(l for l in after["layers"] if l["kind"] == "rect")
        self.assertLessEqual(abs(back["x"] + back["w"] - 16 - new["x"] - new["w"]), 2)

        # "Bottom right" settles it when only the words before it were named.
        op = dict(op="insert", node=self.find("已报")["id"], place="right", content=dict(type="text", text="快满了", size=12))
        for words, there in ("右下角加一个快满了", True), ("已报 9/12 人后面加上快满了", False):
            with unittest.mock.patch.object(edit, "asked", lambda tools: words):
                after, _ = self.one(op)
            new = next(l for l in after["layers"] if l["text"] == "快满了")
            self.assertEqual(there, abs(back["x"] + back["w"] - 16 - new["x"] - new["w"]) <= 2, words)
        # So does content that wants the right side itself, whatever distance to the words came with it.
        after, _ = self.one(dict(op="insert", node=line, place="end", gap=8, content=row(text("快满了", 12), justify="end", width="fill")))
        new = next(l for l in after["layers"] if l["text"] == "快满了")
        self.assertLessEqual(abs(back["x"] + back["w"] - 16 - new["x"] - new["w"]), 2)

    def test_cards_whose_lines_were_stacked_still_become_columns(self):
        ids = [self.card(w)["id"] for w in ("下班后", "混双")]
        lines = [self.find(w)["parent"] for w in ("下班后", "混双")]
        after, _ = self.one(*[dict(op="arrange", node=i, columns=1, gap=6) for i in lines], dict(op="arrange", nodes=ids, columns=2))
        one, two = (next(l for l in after["layers"] if l["id"] == i) for i in ids)
        self.assertEqual((one["y"], one["w"]), (two["y"], two["w"]))
        self.assertLess(one["w"], 190)

    def test_a_drawing_or_icon_does_not_disappear_in_the_background(self):
        icon = next(l for l in self.board()["layers"] if l["kind"] == "icon")
        after, _ = self.one(dict(op="set", node=0, fill="ink"))
        self.assertGreater(edit.contrast(self.at(after, icon["id"])["ink"], after["paper"]), 4.5)
        self.assertGreater(edit.contrast(self.at(after, self.find("附近的球局")["id"])["ink"], after["paper"]), 4.5)

    def test_a_group_without_a_background_gets_one(self):
        line = self.at(self.board(), self.find("混双")["parent"])
        self.assertEqual(line["kind"], "group")
        self.point(layers=[line["id"]])
        after, d = self.one(dict(op="set", node=line["id"], fill="#fde8e8", radius=8))
        new, = [self.at(after, i) for i in d["added"]]
        group = self.at(after, line["id"])
        self.assertEqual([new[k] for k in "xywh"], [group[k] for k in "xywh"])
        self.assertEqual((new["kind"], new["radius"], new["parent"]), ("rect", 8, line["id"]))
        self.assertGreaterEqual(self.at(after, self.find("混双")["id"])["x"], new["x"] + 12)
        self.assertEqual(after["layers"].index(new), after["layers"].index(group) + 1)
        self.assertEqual({i for i in d["changed"] if self.at(after, i)["kind"] != "group"}, set())

    def test_a_bar_in_the_colour_of_the_page_changes_with_it(self):
        bar = dict(self.at(self.board(), self.find("发起球局")["id"]), id=self.board()["next_id"], ink=self.board()["paper"], text="", action="",
                   kind="rect", y=0, h=20, x=0, w=390, parent=0)
        self.board()["layers"].insert(0, bar)
        self.board()["next_id"] += 1
        self.point()
        after, d = self.one(dict(op="set", node=0, fill="#fff4e0"))
        self.assertEqual((set(d["changed"]), self.at(after, bar["id"])["ink"]), ({bar["id"]}, after["paper"]))

    def test_round_means_half_the_height_at_most(self):
        button = self.find("发起球局")
        after, _ = self.one(dict(op="set", node=button["id"], radius=999))
        self.assertEqual(self.at(after, button["id"])["radius"], (button["h"] + 1) // 2)

    def test_named_things_are_arranged_in_the_order_they_are_named(self):
        a, b, c = (self.card(w)["id"] for w in ("下班后", "混双", "晚练"))
        after, _ = self.one(dict(op="arrange", nodes=[c, a, b], columns=2))
        x = {i: (self.at(after, i)["y"], self.at(after, i)["x"]) for i in (a, b, c)}
        self.assertEqual(sorted(x, key=x.get), [c, a, b])

    def test_moving_and_background(self):
        a, b = self.card("下班后"), self.card("晚练")
        after, d = self.one(dict(op="move", node=b["id"], place="above", to=a["id"]))
        self.assertEqual(self.at(after, b["id"])["y"], a["y"])
        self.assertGreater(self.at(after, a["id"])["y"], a["y"])
        self.assertEqual((d["changed"], d["added"], d["removed"]), ({}, [], []))
        after, d = self.one(dict(op="set", node=0, fill="#fafafa"))
        self.assertEqual((d["page"], d["changed"], d["moved"]), (["paper"], {}, []))

    def test_colours_change_on_several_pages_at_once(self):
        body = self.ask(dict(op="recolor", pages=[1, "详情"], colors=[{"from": "lime", "to": "#ff7a00"}]))
        self.assertEqual([p["frame"] for p in body["pages"]], [1, 2])
        for p in body["pages"]:
            d = edit.difference(p["before"], p["after"])
            self.assertTrue(d["changed"])
            self.assertEqual({f for fields in d["changed"].values() for f in fields}, {"ink"})
            self.assertEqual((d["moved"], d["added"], d["removed"], d["page"]), ([], [], [], []))

    def test_several_selected_pages_belong_to_one_request(self):
        self.data["frames"].append(dict(json.loads(encode(self.data["frames"][1])), id=3, x=2000))
        self.data["frames"][2]["board"]["name"] = "别的"
        self.data["next_id"] = 4
        self.point(2)
        edit.keep_target(self.store, dict(page=2, layers=[], pages=[1, 2, 99]))
        text = edit.seen(self.tools)
        self.assertIn("画板 1「", text)
        self.assertIn("画板 2「详情」", text)
        self.assertIn("附近的球局", text)
        self.assertIn("没选中的画板：3 别的", text)
        body = self.ask(dict(op="set", node=0, page=1, fill="#fafafa"), dict(op="set", node=0, page=2, fill="#fafafa"))
        self.assertEqual(([p["frame"] for p in body["pages"]], body["scope"]), ([2, 1], []))
        self.assertIn("OUT_OF_SCOPE", str(self.ask(dict(op="set", node=0, page=3, fill="#fafafa"), ok=False)["problems"]))
        # The same id stands for something else on each page, so none is assumed.
        self.assertIn("NO_PAGE", str(self.ask(dict(op="set", node=1, opacity=50), ok=False)["problems"]))
        # One page, or things on it, is as before.
        for target in (dict(page=1, layers=[], pages=[1]), dict(page=1, layers=[], pages="x"), dict(page=1, layers=[5], pages=[1, 2])):
            self.assertNotIn("pages", edit.target_of(target))

    def test_words_stay_readable_on_a_new_background(self):
        card = self.card("混双")
        self.point(layers=[card["id"]])
        after, d = self.one(dict(op="set", node=card["id"], fill="ink"))
        mine = edit.below(self.board()["layers"], [card["id"]])
        self.assertTrue(set(d["changed"]) <= mine)
        self.assertEqual({f for fields in d["changed"].values() for f in fields}, {"ink"})
        for l in after["layers"]:
            if l["id"] in mine and l["kind"] == "text":
                self.assertGreater(edit.contrast(l["ink"], 0), 4.5)
        # A colour somebody asked for is not replaced by another one.
        title = self.find("混双")["id"]
        after, d = self.one(dict(op="set", node=title, color="silver"))
        self.assertEqual((set(d["changed"]), self.at(after, title)["ink"]), ({title}, 13))
        # Words on a button cannot be left unreadable: that is refused.
        self.point()
        button = self.find("发起球局")["id"]
        self.assertIn("LOW_CONTRAST", str(self.ask(dict(op="set", node=button, color="white"), ok=False)["problems"]))

    def test_the_same_change_may_be_written_in_several_ways(self):
        title, card = self.find("附近的球局")["id"], self.card("混双")["id"]
        for op in ({"set": {"node": title, "size": 40}}, {"type": "set", "node": title, "size": 40}, {"node": title, "size": "40px"},
                   {"node": title, "set": {"size": 40.0}}, {"op": "set", "nodes": [title], "size": 40}, {"op": "set", "node": [title], "size": 40}):
            after, d = self.one(op)
            self.assertEqual((self.at(after, title)["h"], set(d["changed"])), (40, {title}), op)
        for op in ({"remove": card}, {"remove": [card]}, {"remove": {"nodes": [card]}}, {"action": "remove", "node": card}):
            self.assertIn(card, self.one(op)[1]["removed"], op)
        self.assertTrue(self.one({"node": title, "content": dict(type="input", icon="search", placeholder="搜索", size=14, weight=500)})[1]["added"])
        # What could mean two things is asked again.
        self.assertIn("BAD_OP", str(self.ask({"node": card}, ok=False)["problems"]))

    def test_one_kind_of_thing_changes_on_all_pages(self):
        body = self.ask(dict(op="set", match=dict(kind="button"), pages="all", radius=2))
        self.assertEqual([p["frame"] for p in body["pages"]], [1, 2])
        for p in body["pages"]:
            d = edit.difference(p["before"], p["after"])
            kinds = {l["id"]: l["kind"] for l in p["before"]["layers"]}
            self.assertEqual({kinds[i] for i in d["changed"]}, {"button"})
            self.assertEqual(set(d["changed"]), {i for i, k in kinds.items() if k == "button"})
            self.assertEqual((d["added"], d["removed"], d["moved"], d["page"]), ([], [], [], []))
        self.ask(dict(op="set", node=0, pages="all", fill="#fafafa"))
        self.assertIn("NO_MATCH", str(self.ask(dict(op="set", match=dict(kind="text", size=99), pages="all", weight=400), ok=False)["problems"]))
        self.assertIn("BAD_NODE", str(self.ask(dict(op="set", node=3, pages="all", radius=2), ok=False)["problems"]))
        # With a selection, only what is selected.
        card = self.card("混双")
        self.point(layers=[card["id"]])
        d = self.one(dict(op="set", match=dict(kind="text"), pages="all", weight=400))[1]
        self.assertTrue(d["changed"] and set(d["changed"]) <= edit.below(self.board()["layers"], [card["id"]]))

    def test_other_pages_are_shown_when_the_words_are_about_them(self):
        self.assertNotIn("还差 2 人", edit.seen(self.tools, "标题大一点"))
        for words in "所有页面的按钮都改成圆角 8", "把详情的标题缩小", "两页的背景都换掉":
            self.assertIn("还差 2 人", edit.seen(self.tools, words), words)

    def test_directions_that_wait_are_named_while_the_canvas_is_empty(self):
        ways = [self.store.add("screens", dict(run=f"r-{n}"), id=f"w-{n}", intent=f"方向{n}") for n in (1, 2)]
        self.assertTrue(ways)
        self.assertNotIn("用这个方向", edit.seen(self.tools))
        for f in self.data["frames"]:
            f["board"].update(layers=[], name="")
        self.point()
        told = edit.seen(self.tools, "把首页的主按钮改成深绿色")
        self.assertIn("2 个方向", told)
        self.assertIn("「用这个方向」", told)
        self.store.result("w-1", "rejected")
        self.assertIn("「采用」", edit.seen(self.tools))
        self.store.result("w-2", "rejected")
        self.assertNotIn("采用", edit.seen(self.tools))

    def take(self, body, status="accepted"):
        """The user decides about the last change."""
        self.store.result(body["id"], status)
        if status == "accepted":
            for p in body["pages"]:
                next(f for f in self.data["frames"] if f["id"] == p["frame"])["board"] = p["after"]
            self.point()

    def test_a_bit_more_and_the_one_before(self):
        title = self.find("附近的球局")["id"]
        first = self.board()
        a = self.ask(dict(op="set", node=title, size=38), dict(op="remove", node=self.card("晚练")["id"]))
        self.assertIn(a["id"], edit.seen(self.tools))
        self.assertIn("size 32→38", edit.seen(self.tools))
        self.assertIn("还没采用", edit.seen(self.tools))

        def means(words):
            """What the prompt says these words stand for."""
            line = next(l for l in edit.seen(self.tools).splitlines() if words in l)
            return json.loads(line[line.index("{"):line.rindex("}") + 1]) if "{" in line else None
        self.assertEqual(means("再大一点"), dict(op="restore", revision=a["id"], version="after"))
        self.assertIsNone(means("还是刚才那个好"))
        # Nobody has taken it yet: going on keeps the rest of it.
        b = self.ask(dict(op="restore", revision=a["id"], version="after"), dict(op="set", node=title, size=44))
        after = b["pages"][0]["after"]
        self.assertEqual((b["pages"][0]["before"], self.at(after, title)["h"]), (first, 44))
        self.assertNotIn("晚练", [l["text"] for l in after["layers"]])
        # The earlier one was better.
        self.assertEqual(means("还是刚才那个好"), dict(op="restore", revision=a["id"], version="after"))
        self.assertIsNone(means("改回去"))
        self.assertEqual(self.ask(dict(op="restore", revision=a["id"], version="after"))["pages"][0]["after"], a["pages"][0]["after"])
        self.take(b)
        self.assertEqual(self.ask(dict(op="restore", revision=a["id"], version="after"))["pages"][0]["after"], a["pages"][0]["after"])
        self.assertEqual(self.ask(dict(op="restore", revision=b["id"]))["pages"][0]["after"], first)
        # What the user did by hand since then stays.
        other = self.find("今天")
        other["ink"] = 5
        self.point()
        back = self.ask(dict(op="restore", revision=b["id"], version="before"))["pages"][0]["after"]
        self.assertEqual((self.at(back, title)["h"], self.at(back, other["id"])["ink"]), (32, 5))
        self.assertEqual(set(edit.difference(first, back)["changed"]), {other["id"]})
        self.assertIn("UNKNOWN_REVISION", str(self.ask(dict(op="restore", revision="rev-0"), ok=False)["problems"]))

    def test_one_question_answers_an_edit(self):
        title = self.find("附近的球局")["id"]
        asked = []

        def quick(words, *answers):
            """What the user is told when these are the answers, one for each question."""
            rest = list(answers)
            del asked[:]

            def ask(prompt):
                asked.append(prompt)
                return rest.pop(0)
            return edit.quick(self.tools, words, ask)

        def change(node, size):
            return json.dumps(dict(edit=dict(page=1, intent="放大标题", ops=[dict(op="set", node=node, size=size)])))
        self.assertEqual(quick("标题大一点", change(title, 38)), "放大标题。等你采用。")
        self.assertEqual(len(asked), 1)
        self.assertEqual(quick("感觉不对", '{"reply":"想改哪里？"}'), "想改哪里？")
        self.assertIsNone(quick("加一页设置", '{"other":true}'))
        # What was wrong is said, and the next answer counts.
        self.assertEqual(quick("标题大一点", change(9999, 38), change(title, 38)), "放大标题。等你采用。")
        self.assertIn("没有通过检查", asked[1])
        self.assertEqual(quick("标题大一点", "好的", change(title, 38)), "放大标题。等你采用。")
        # A new design is not asked about at all.
        self.assertIsNone(quick("设计一个记账 App"))
        self.assertEqual(asked, [])

    def test_words_about_an_earlier_one_after_it_was_taken(self):
        title = self.find("附近的球局")["id"]

        def lines():
            """The last two lines of the prompt: the one before, and as it was."""
            return edit.seen(self.tools).splitlines()[-2:]
        a = self.ask(dict(op="set", node=title, size=38))
        self.take(a)
        for line in lines():
            self.assertIn(f'"revision":"{a["id"]}","version":"before"', line.replace(" ", ""))
        b = self.ask(dict(op="set", node=title, size=44))
        self.take(b)
        for line in lines():
            self.assertIn(f'"revision":"{b["id"]}","version":"before"', line.replace(" ", ""))

    def test_nothing_outside_the_selection_changes(self):
        mine, other = self.card("混双"), self.card("晚练")
        self.point(layers=[mine["id"]])
        for op in (dict(op="set", node=other["id"], fill="lime"), dict(op="remove", node=other["id"]), dict(op="set", node=0, fill="ink"),
                   dict(op="set", node=self.find("还差", 2)["id"], page=2, text="x"), dict(op="move", node=other["id"], place="above", to=mine["id"]),
                   dict(op="recolor", pages=[2], colors=[{"from": "lime", "to": "coral"}])):
            self.assertEqual(self.ask(op, ok=False)["problems"][0]["code"], "OUT_OF_SCOPE", op)
        after, d = self.one(dict(op="recolor", colors=[{"from": "white", "to": "cream"}]))
        self.assertTrue(set(d["changed"]) <= edit.below(self.board()["layers"], [mine["id"]]))
        self.assertEqual(self.ask(dict(op="insert", node=mine["id"], place="below", content=text("新的一行")))["scope"], [mine["id"]])

    def test_what_is_taken_out_and_written_again_is_still_the_same_layer(self):
        title, day = self.find("附近的球局"), self.find("今天 12 月")
        after, d = self.one(dict(op="remove", node=day["id"]), dict(op="insert", node=title["id"], place="above", content=dict(
            type="column", children=[text("今天 12 月 30 日", 14, color="slate"), text("新的一行", 14)])))
        self.assertEqual(self.at(after, day["id"])["text"], day["text"])
        self.assertEqual((d["removed"], [self.at(after, i)["text"] for i in d["added"] if self.at(after, i)["kind"] == "text"]), ([], ["新的一行"]))
        # Two that read the same could be either: nothing is guessed when their number differs.
        venues = [l["id"] for l in self.board()["layers"] if l["text"] == "星河羽毛球馆"]
        after, d = self.one(dict(op="remove", nodes=venues[:2]), dict(op="insert", node=day["id"], place="below", content=text("星河羽毛球馆", 14)))
        self.assertEqual((sorted(d["removed"]), len(d["added"])), (sorted(venues[:2]), 1))

    def test_larger_words_leave_round_pictures_round(self):
        face = lambda words: dict(type="frame", fill="sky", width=32, height=32, radius=16, align="center", justify="center", children=[text(words, 13)])
        self.data["frames"], self.data["start"], report = design.compile_screens([dict(name="首页", children=[
            row(face("林"), face("周"), face("+2"), text("含本人（林小满）", 13), gap=8)])])
        self.assertFalse(report.failed(), report.problems)
        self.point()
        after, _ = self.one(dict(op="set", match=dict(kind="text", size=13), size=14))
        self.assertEqual([(l["w"], l["h"]) for l in after["layers"] if l["kind"] in ("rect", "circle")], [(32, 32)] * 3)
        self.assertIn("+2", [l["text"] for l in after["layers"]])
        # A word that no longer fits makes it wider.
        after, _ = self.one(dict(op="set", node=self.find("+2")["id"], text="+128"))
        self.assertGreater(max(l["w"] for l in after["layers"] if l["kind"] in ("rect", "circle")), 32)

    def test_a_filled_label_grows_with_its_words_while_there_is_room(self):
        command = lambda: dict(type="frame", fill="ink", radius=10, padding=[12, 20], children=[text("brew install csvplot", 15, color="white")])
        for name, more in (("centre", dict(justify="center")), ("end", dict(justify="end")), ("start", {})):
            self.data["frames"], self.data["start"], report = design.compile_screens([dict(name="首页", width=1440, height=900, children=[
                dict(type="frame", padding=80, gap=20, children=[text("csvplot", 40), row(command(), dict(type="button", text="查看文档", width=130), gap=12, **more)])])])
            self.assertFalse(report.failed(), report.problems)
            self.point()
            back, button = (next(l for l in self.board()["layers"] if l["kind"] == k) for k in ("rect", "button"))
            after, d = self.one(dict(op="set", node=self.find("brew")["id"], text="npm install -g csvplot"))
            self.assertEqual([l["text"] for l in after["layers"] if "npm" in l["text"]], ["npm install -g csvplot"], name)
            now, other = self.at(after, back["id"]), self.at(after, button["id"])
            self.assertEqual((now["h"], other["x"] - now["x"] - now["w"], other["w"]), (back["h"], 12, 130), name)
            # The line stays in the middle, or at its end.
            was, new = ((a["x"], 1440 - b["x"] - b["w"]) for a, b in ((back, button), (now, other)))
            if name == "centre":
                self.assertLessEqual(abs(new[0] - new[1]), 3)
            elif name == "end":
                self.assertLessEqual(abs(new[1] - was[1]), 2)

    def test_the_name_of_a_tab_never_breaks(self):
        tab = lambda icon, name: dict(type="frame", width="fill", height=44, fill="white", align="center", justify="center", gap=6, children=[
            dict(type="icon", icon=icon, size=22), text(name, 12, align="center")])
        self.data["frames"], self.data["start"], report = design.compile_screens([dict(name="首页", children=[
            row(tab("house", "首页"), tab("camera", "详情"), tab("user", "我的"), gap=8)])])
        self.assertFalse(report.failed(), report.problems)
        self.point()
        after, _ = self.one(dict(op="set", match=dict(kind="text", size=12), size=15))
        self.assertEqual([l["text"] for l in after["layers"] if l["kind"] == "text"], ["首页", "详情", "我的"])

    def test_a_fact_on_several_pages_is_shown_and_never_left_behind_in_silence(self):
        self.data["frames"], self.data["start"], report = design.compile_screens([
            dict(name="首页", children=[text("csvplot", 40), text("v1.4.2", 13), dict(type="button", text="brew install csvplot", link="文档"), text("晚练 19:30")]),
            dict(name="文档", children=[text("安装", 28), text("当前版本 v1.4.2，运行 brew install csvplot 即可安装。"), text("晚练")])])
        self.assertFalse(report.failed(), report.problems)
        self.data["next_id"] = 3
        self.point()
        seen = edit.seen(self.tools, "把安装命令改一下")
        self.assertRegex(seen, "- v1.4.2：画板 2 #[0-9]+「当前版本 v1.4.2，运行 brew install csvplot")
        there = int(re.search("- v1.4.2：画板 2 #([0-9]+)", seen).group(1))
        self.assertIn("- brew install csvplot：画板 2", seen)
        self.assertNotIn("- 19:30", seen)

        def said(*ops):
            reply, failed = self.tools.call("canvas_edit", dict(intent="改安装命令", ops=list(ops)))
            self.assertFalse(failed, reply)
            return reply["said"]
        command = dict(op="set", node=self.find("brew")["id"], text="npm install -g csvplot")
        version = dict(op="remove", node=self.find("v1.4.2")["id"])
        only_here = said(command, version)
        self.assertIn("「文档」还写着 v1.4.2", only_here)
        self.assertIn("「文档」还写着 brew install csvplot", only_here)
        self.assertIn("别的页也改", only_here)
        both = said(command, version, dict(op="set", page=2, node=there, text="运行 npm install -g csvplot 即可安装。"))
        self.assertEqual(both, "改安装命令")
        self.assertEqual(said(dict(op="set", node=self.find("晚练 19:30")["id"], size=20)), "改安装命令")

    def test_what_only_went_along_is_named_as_lost_and_not_offered_for_removal(self):
        phone = "客服专线 400-820-9012"
        card = lambda *lines: dict(type="frame", fill="sky", radius=12, padding=16, gap=8, children=[text(t) for t in lines])
        self.data["frames"], self.data["start"], report = design.compile_screens([
            dict(name="日志", children=[text("日志", 28), card("账户余额", "¥1,286", phone), text("今天 12 条")]),
            dict(name="首页", children=[text("首页", 28), text("技术支持：400-820-9012")])])
        self.assertFalse(report.failed(), report.problems)
        self.data["next_id"] = 3
        self.point()

        def said(words, *ops):
            with unittest.mock.patch.object(edit, "asked", return_value=words):
                reply, failed = self.tools.call("canvas_edit", dict(intent="去掉余额", ops=list(ops)))
            self.assertFalse(failed, reply)
            return reply["said"]
        words = "我们是包月的，把单价和余额都去掉"
        whole = dict(op="remove", node=self.card("账户余额")["id"])
        for ops in ([whole], [dict(op="remove", node=self.find(t)["id"]) for t in ("账户余额", "¥1,286", phone)]):
            answer = said(words, *ops)
            self.assertIn("「日志」里的 400-820-9012 也跟着去掉了", answer)
            self.assertNotIn("还写着", answer)
            self.assertNotIn("别的页也改", answer)
        self.assertEqual(said(words, *(dict(op="remove", node=self.find(t)["id"]) for t in ("账户余额", "¥1,286"))), "去掉余额")
        # Another page that says a part of the word is about something else.
        self.board(2)["layers"][0]["text"] = "账户"
        self.point()
        self.assertNotIn("还写着", said("把账户余额那张卡片删掉", whole))
        # Asked for by itself, it is offered.
        self.assertIn("「首页」还写着 400-820-9012", said("把 400-820-9012 去掉", dict(op="remove", node=self.find(phone)["id"])))

    def test_a_contact_that_was_sent_away_is_not_offered_back(self):
        card = lambda *lines: dict(type="frame", fill="sky", radius=12, padding=16, gap=8, children=[text(t) for t in lines])
        self.data["frames"], self.data["start"], report = design.compile_screens([
            dict(name="物流", children=[text("物流", 28), card("顺丰速运客服", "400-811-1111", "帮助 help@myapp.dev"), text("快递到了提醒我")]),
            dict(name="提醒", children=[text("提醒", 28), text("快递客服电话 400-811-1111")])])
        self.assertFalse(report.failed(), report.problems)
        self.data["next_id"] = 3
        self.point()

        def said(words):
            with unittest.mock.patch.object(edit, "asked", return_value=words):
                reply, failed = self.tools.call("canvas_edit", dict(intent="去掉卡片", ops=[dict(op="remove", node=self.card("顺丰速运客服")["id"])]))
            self.assertFalse(failed, reply)
            return reply["said"]
        answer = said("不要快递公司的客服电话，标题改短")
        self.assertNotIn("400-811-1111 也跟着", answer)
        self.assertIn("「提醒」还写着 400-811-1111", answer)
        self.assertEqual(answer.count("还写着"), 1)
        # Another kind of contact in the same card, or a number that was to stay, is named as before.
        self.assertIn("help@myapp.dev 也跟着去掉了", said("不要电话号码"))
        self.assertIn("400-811-1111 也跟着去掉了", said("去掉这张卡片，客服电话要留着"))

    RED = "#d9412b", "#f5e3dd", "#e8ad7c", "#b9724a"

    def red_pages(self):
        """Two pages with a red, a pale shade of it and two browns. Returns what makes a change: words and operations in, the answer and the colours of each changed page out."""
        red, light, sand, rock = self.RED
        box = lambda fill, *inside, **more: dict(type="frame", fill=fill, radius=8, padding=12, children=list(inside), **more)
        page = lambda name: dict(name=name, background="#faf8f3", children=[
            text("录屏工具", 28), dict(type="button", text="下载", fill=red), box("white", box(light, text("选区", 14), stroke=red)), box(sand, text("沙漠", 14)), box(rock, text("山", 14)), text("说明", 14, color=red)])
        self.data["frames"], self.data["start"], report = design.compile_screens([page("首页"), page("记录")])
        self.assertFalse(report.failed(), report.problems)
        self.data["next_id"] = 3
        self.point()

        def turn(words, *ops, intent="红色换成蓝色"):
            with unittest.mock.patch.object(edit, "asked", return_value=words):
                reply, failed = self.tools.call("canvas_edit", dict(intent=intent, ops=list(ops)))
            self.assertFalse(failed, reply)
            body = json.loads(self.store.item(reply["seq"])["body"])
            return reply["said"], [{edit.short(l["ink"]) for l in p["after"]["layers"] if l["kind"] != "group"} for p in body["pages"]]
        return turn, dict(op="recolor", pages=[1], colors=[{"from": red, "to": "#3560e0"}])

    def test_the_other_pages_follow_with_the_colour_of_the_sentence_before(self):
        turn, first = self.red_pages()
        light = self.RED[1]
        turn("把红色换成蓝色", first)
        self.data["frames"][0]["board"] = json.loads(self.store.item(self.store.ids()[-1])["body"])["pages"][0]["after"]
        third = copy.deepcopy(self.data["frames"][1])
        third["id"], third["board"]["name"] = 3, "设置"
        self.data["frames"].append(third)
        self.data["next_id"] = 4
        self.point()
        with unittest.mock.patch.object(edit, "talk_of", return_value="t"):
            for before, pages, left in (("把红色换成蓝色", 2, False), ("标题大一点", 1, True)):
                self.store.message("user", before, session="t")
                self.store.message("agent", "好了", session="t")
                self.store.message("user", "别的页也改", session="t")
                said, changed = turn("别的页也改", dict(first, pages=[2]))
                self.assertEqual((len(changed), any(light in inks for inks in changed)), (pages, left), before)
                self.assertEqual("「设置」也一起换了" in said, not left)

    def test_another_design_of_the_project_is_neither_changed_nor_offered(self):
        turn, first = self.red_pages()
        red = self.RED[0]

        def page(id_, name, to):
            f = dict(copy.deepcopy(self.data["frames"][0]), id=id_)
            f["board"]["name"] = name
            next(l for l in f["board"]["layers"] if l["kind"] == "button").update(action="navigate" if to else "", target=to)
            return f
        # A recorder of two pages, and the service of somebody's tasks, where red is a task that failed.
        self.data.update(frames=[page(1, "首页", 2), page(2, "记录", 0), page(3, "任务列表", 4), page(4, "任务详情", 0)], next_id=5)
        self.point()
        every = dict(first, pages="all")
        answer, changed = turn("把红色换成蓝色", first)
        self.assertIn("「记录」还有红色", answer)
        self.assertNotIn("任务", answer)
        for ops in (first, every, dict(first, pages=[1, 2, 3, 4])):
            answer, changed = turn("红色都换成蓝色", ops)
            self.assertEqual(len(changed), 2)
            self.assertNotIn("任务", answer)
        # Whoever names a page of the other one means it too.
        self.assertEqual(len(turn("红色都换成蓝色，任务列表也换", first)[1]), 4)
        self.data["frames"][2]["board"]["name"] = "首页"
        self.point()
        self.assertEqual(len(turn("首页的红色都换成蓝色", first)[1]), 2)
        self.data["frames"][2]["board"]["name"] = "任务列表"
        self.point()
        # What the assistant sees says the same, and so does a fact that both designs hold.
        shown = edit.look(self.tools, "把所有页的标题改大")
        self.assertIn("另外的设计", shown)
        self.assertNotIn("画板 3「", shown)
        self.assertIn("画板 2「", shown)
        self.data["frames"][2]["board"]["layers"][-1]["text"] = self.data["frames"][0]["board"]["layers"][-1]["text"] = "v1.2.0"
        self.point()
        self.assertNotIn("任务", turn("版本改成 v1.3.0", dict(op="set", node=self.data["frames"][0]["board"]["layers"][-1]["id"], text="v1.3.0"))[0])
        # Without links, pages that were taken together are one design, also after one got another name.
        for f in self.data["frames"]:
            for l in f["board"]["layers"]:
                l.update(action="", target=0)
        self.point()
        self.assertEqual(edit.designs(self.store, self.data), [])
        for n, names in enumerate((("首页", "更新", "记录"), ("任务列表", "任务详情"))):
            self.store.publish("screens", dict(run=f"r-{n}", frames=[dict(id=k, board=dict(name=name, layers=[])) for k, name in enumerate(names, 1)]), id=f"w-{n}", intent="画")
            self.store.result(f"w-{n}", "accepted")
        self.data["frames"].insert(2, page(5, "记录", 0))
        for f, id_, name in zip(self.data["frames"], (1, 2, 3, 4, 5), ("首页", "更新记录", "记录", "任务列表", "任务详情")):
            f["id"], f["board"]["name"] = id_, name
        self.data["next_id"] = 6
        self.point()
        self.assertEqual(edit.designs(self.store, self.data), [[1, 2, 3], [4, 5]])
        # A page that belongs to none may belong to the only design there is.
        self.assertEqual(edit.meant(self.store, dict(self.data, frames=self.data["frames"][:3] + [page(9, "草稿", 0)]), 1, ""), {1, 2, 3, 9})

    def test_an_exchanged_colour_goes_in_every_shade(self):
        turn, first = self.red_pages()
        red, light, sand, rock = self.RED
        answer, (inks,) = turn("把红色换成蓝色", first)
        self.assertNotIn(light, inks)
        self.assertLess({sand, rock}, inks)
        pale = next(i for i in inks if i not in (sand, rock, "#3560e0", "#ffffff") and int(i[1:3], 16) > 100 and int(i[5:], 16) > int(i[1:3], 16) + 8)
        self.assertGreater(int(pale[1:3], 16), 200)
        self.assertIn("「记录」还有红色", answer)
        self.assertIn("别的页也改", answer)
        # Without a word for its pages it is the open one, with one it is all of them, whatever the assistant took.
        every = dict(first, pages="all")
        said, changed = turn("把红色换成蓝色", every, intent="把所有页面上的红色换成蓝色")
        self.assertEqual((len(changed), said), (1, "把这一页的红色换成蓝色。「记录」还有红色。要一起改，就说“别的页也改”"))
        for ops in (first, every):
            for words in ("红色都换成蓝色", "所有页的红色换成蓝色"):
                said, changed = turn(words, ops)
                self.assertEqual(len(changed), 2, words)
                self.assertFalse({red, light} & set.union(*changed))
                self.assertNotIn("还有红色", said)
                self.assertEqual("「记录」也一起换了" in said, ops is first)
        # A page that is spoken of, and other changes in the same sentence, go where they were meant.
        self.assertEqual(len(turn("把记录的红色换成蓝色", dict(first, pages=[2]))[1]), 1)
        name = dict(op="set", match=dict(size="28"), pages="all", text="FrameCap")
        self.assertEqual([red in inks for inks in turn("名字改成 FrameCap，红色换成蓝色", name, every)[1]], [False, True])
        self.assertNotIn("还有红色", turn("这一页的红色换成蓝色", first)[0])
        # A grey with a breath of the colour is nobody's green.
        turn_ = {edit.hues.color("#14634d"): edit.hues.color("#3560e0")}
        for ink, goes in (("#62716c", False), ("#192d27", False), ("#e8f4ec", True), ("#28775d", True), ("#396343", True), ("#8a7a5c", False)):
            self.assertEqual(bool(edit.hues.left(dict(paper=edit.hues.color(ink), layers=[]), turn_)), goes, ink)
        # A part that is spoken of by itself, or one that stays, is left alone.
        for words in ("按钮的红色换成蓝色", "红色都换成蓝色，浅色的底保留"):
            self.assertIn(light, turn(words, first)[1][0])

    def test_a_contact_that_leaves_with_a_deleted_card_is_named(self):
        card = lambda *lines: dict(type="frame", fill="sky", radius=12, padding=16, gap=8, children=[text(t) for t in lines])
        self.data["frames"], self.data["start"], report = design.compile_screens([dict(name="日志", children=[
            text("日志", 28), card("套餐说明", "2026-12-31 到期", "客服专线 400-820-9012"), card("周明", "138-0013-8899"), card("帮助", "联系 help@myapp.dev"), text("今天 12 条")])])
        self.assertFalse(report.failed(), report.problems)
        self.data["next_id"] = 2

        def said(words, *nodes, picked=()):
            self.point(layers=picked)
            with unittest.mock.patch.object(edit, "asked", return_value=words):
                reply, failed = self.tools.call("canvas_edit", dict(intent="删掉卡片", ops=[dict(op="remove", nodes=list(nodes))]))
            self.assertFalse(failed, reply)
            return reply["said"]
        plan, person, help_ = (self.card(w)["id"] for w in ("套餐说明", "周明", "联系"))
        phone = self.find("400-820")["id"]
        lost = "删掉卡片。「日志」里的 400-820-9012 也跟着去掉了，要留着就说“把 400-820-9012 留下”"
        self.assertEqual(said("把这张卡片删掉", plan), lost)
        self.assertEqual(said("把这张卡片删掉", plan, picked=[plan]), lost)
        self.assertIn("help@myapp.dev 也跟着去掉了", said("把最下面的卡片删掉", help_))
        # The number of a person in a list, a line by itself, and what the words name are what was asked for.
        self.assertEqual(said("把这张卡片删掉", person), "删掉卡片")
        self.assertEqual(said("把这行字删掉", phone), "删掉卡片")
        self.assertEqual(said("把客服那张卡片删掉", plan), "删掉卡片")

    def test_the_letter_in_the_round_picture_follows_the_name(self):
        round_ = lambda letter: dict(type="frame", fill="ink", radius=16, width=32, height=32, align="center", justify="center", children=[text(letter, 14, color="white", align="center")])
        self.data["frames"], self.data["start"], report = design.compile_screens([dict(name="首页", width=1440, height=900, children=[
            row(text("概览"), row(round_("周"), text("周明远", 14), gap=10), justify="between"),
            row(round_("陈"), dict(type="column", children=[text("陈默"), text("信用极好", 12)]), gap=10),
            row(round_("3"), text("第三步", 14), gap=10)])])
        self.assertFalse(report.failed(), report.problems)
        self.point()
        name, letter = self.find("周明远")["id"], next(l["id"] for l in self.board()["layers"] if l["text"] == "周")
        change = dict(op="set", node=name, text="admin@myapp.dev")
        after, _ = self.one(change)
        self.assertEqual([l["text"] for l in after["layers"] if len(l["text"]) == 1], ["A", "陈", "3"])
        box = lambda board: next((l["w"], l["h"]) for l in board["layers"] if l["kind"] == "rect")
        self.assertEqual(box(after), (32, 32))
        # A letter the change names itself, or one outside the selection, stays as it is.
        after, _ = self.one(change, dict(op="set", node=letter, text="M"))
        self.assertEqual(self.at(after, letter)["text"], "M")
        self.point(layers=[name])
        after, _ = self.one(change)
        self.assertEqual(self.at(after, letter)["text"], "周")
        self.point()
        after, _ = self.one(dict(op="set", node=self.find("陈默")["id"], text="林小满"), dict(op="set", node=self.find("第三步")["id"], text="第四步"))
        self.assertEqual([l["text"] for l in after["layers"] if len(l["text"]) == 1], ["周", "林", "3"])

    def test_a_request_about_how_it_feels_gets_no_new_words(self):
        for words in ("下面太空了，看着像没做完", "感觉像半成品，帮我弄完整点", "主按钮不明显", "不像个真的产品", "别人看了不知道该点哪里", "能不能高级一点", "空荡荡的，感觉没内容"):
            self.assertTrue(edit.about_looks(words), words)
        for words in ("太空了，加一段说明", "标题改成周末打球", "可以", "感觉缺个联系方式", "看着累，把介绍写短一点", "加一行查看全部", "这句太长了", "时间错了，是 19:30"):
            self.assertFalse(edit.about_looks(words), words)
        title = self.find("附近的球局")["id"]
        note = dict(op="insert", node=title, place="below", content=text("场馆提供免费饮水与更衣室", 13))
        bigger = dict(op="set", node=title, size=40)
        with unittest.mock.patch.object(edit, "asked", return_value="下面太空了"):
            reply = self.ask(bigger, note, ok=False)
            self.assertIn("NEW_WORDS", str(reply))
            self.assertIn("场馆提供免费饮水与更衣室", str(reply))
            self.assertIn("NEW_WORDS", str(self.ask(dict(op="set", node=self.find("发起球局")["id"], text="马上开打"), ok=False)))
            # What a page says already may stand there again, and the look is free.
            self.ask(bigger, dict(note, content=text("附近的球局", 13)))
        with unittest.mock.patch.object(edit, "asked", return_value="太空了，加一段说明"):
            self.ask(bigger, note)

    def test_an_answer_promises_only_what_was_changed(self):
        self.data["frames"], self.data["start"], report = design.compile_screens([dict(name="统计", children=[
            dict(type="frame", fill="white", radius=12, padding=16, children=[text("总支出", 14), text("¥524", 24)]),
            dict(type="frame", fill="white", radius=12, padding=16, shadow=1, children=[text("支出排行", 16)]),
            dict(type="frame", fill="white", radius=12, padding=16, shadow=1, children=[text("说明", 16)]),
            dict(type="button", text="返回", fill="white", stroke="slate", color="black")])])
        self.assertFalse(report.failed(), report.problems)
        self.point()
        # What is there already is told, so that nobody gives it once more.
        outline = edit.seen(self.tools)
        self.assertEqual(outline.count("shadow=1"), 2)
        self.assertIn("stroke_width=1", next(l for l in outline.splitlines() if '"返回"' in l))
        amount, back = self.find("¥524")["id"], self.find("返回")["id"]
        cards = [self.card(w)["id"] for w in ("支出排行", "说明")]
        top = self.card("总支出")["id"]
        ops = [dict(op="set", node=amount, size=32), dict(op="set", nodes=cards, shadow=1), dict(op="set", node=back, stroke_width=1)]

        def told(words, intent, *ops):
            with unittest.mock.patch.object(edit, "asked", return_value=words):
                reply, failed = self.tools.call("canvas_edit", dict(intent=intent, ops=list(ops)))
            self.assertFalse(failed, reply)
            return reply["said"]
        vague, intent = "这页看着太普通了", "放大总支出金额，给排行和说明卡片加上阴影，底部返回按钮加上描边"
        self.assertEqual(told(vague, intent, *ops), "放大总支出金额")
        # Whoever asked for it is told that it was there.
        self.assertEqual(told("金额放大，返回按钮加描边", intent, *ops), "放大总支出金额，底部返回按钮加上描边（边框和原来一样，没有改）")
        # In one breath with something true it is named, not cut out.
        self.assertEqual(told(vague, "放大总支出金额并给卡片加上阴影", *ops), "放大总支出金额并给卡片加上阴影（阴影和原来一样，没有改）")
        # One card got it, the others had it.
        ops.append(dict(op="set", node=top, shadow=1))
        self.assertEqual(told(vague, "放大金额，给所有卡片加上阴影", *ops), "放大金额，给所有卡片加上阴影（“支出排行”的阴影原来就是这样，没有改）")
        # A part that was to stay flat is not one that already had it.
        self.assertEqual(told(vague, "放大金额，统一卡片阴影", ops[0], dict(op="set", nodes=[top, *cards], shadow=2), dict(op="set", node=back, shadow=0)),
                         "放大金额，统一卡片阴影")
        ops[1] = dict(op="set", nodes=cards, shadow=2)
        ops[2] = dict(op="set", node=back, stroke_width=2)
        self.assertEqual(told(vague, intent, *ops), intent)
        # Sizes and gaps are held against the change like everything else.
        fill = dict(op="set", node=back, fill="#eeeeee")
        self.assertEqual(told(vague, "按钮换成浅灰底，拉开卡片间距，放大标题字号", fill), "按钮换成浅灰底")
        self.assertEqual(told("标题字号大一点，按钮浅灰", "按钮换成浅灰底，放大标题字号", fill), "按钮换成浅灰底，放大标题字号（字号和原来一样，没有改）")

    def jobs(self, last):
        """A page with a table: a head and four rows, the state at the right."""
        def line(*words):
            return row(*(dict(text(t, 13), width=w) for t, w in zip(words, (90, 260, 130, 150))), dict(text(words[4], 13, align="right"), width=last), gap=12)
        rows = [("编号", "任务名称", "表达式", "上次结果", "状态"), ("JOB-101", "每日订单对账", "0 2 * * *", "成功", "运行中"), ("JOB-102", "缓存预热", "*/15 * * *", "成功", "运行中"),
                ("JOB-103", "账单归档", "0 4 * * 1", "失败 (超时)", "异常"), ("JOB-104", "会话清理", "30 3 * *", "成功", "运行中")]
        self.data["frames"], self.data["start"], report = design.compile_screens([dict(name="任务", width=1000, children=[
            dict(type="frame", fill="white", radius=12, padding=24, gap=16, children=[line(*r) for r in rows])])])
        self.assertFalse(report.failed(), report.problems)
        self.point()

    def in_line(self, board):
        """How far the columns before the last one are out of line."""
        found = [[next(l for l in board["layers"] if l["text"] == t)["x"] for t in (a, b)] for a, b in
                 (("编号", "JOB-103"), ("任务名称", "账单归档"), ("表达式", "0 4 * * 1"), ("上次结果", "失败 (超时)"), ("编号", "JOB-102"), ("任务名称", "缓存预热"), ("表达式", "*/15 * * *"))]
        return max(abs(a - b) for a, b in found)

    def test_a_row_that_gets_a_button_keeps_the_columns_of_its_table(self):
        for last in (80, 180):
            self.jobs(last)
            line = next(l for l in self.board()["layers"] if l["id"] == self.find("JOB-103")["parent"])
            first = next(l for l in self.board()["layers"] if l["id"] == self.find("JOB-101")["parent"])
            after, _ = self.one(dict(op="move", node=line["id"], to=first["id"], place="above"),
                                dict(op="insert", node=self.find("异常")["id"], place="right", content=dict(type="button", text="重新运行")))
            self.assertLess(self.in_line(after), 3)
            by = {l["text"]: l for l in after["layers"] if l["text"]}
            self.assertLess(by["JOB-103"]["y"], by["JOB-101"]["y"])
            self.assertLessEqual(by["异常"]["x"] + by["异常"]["w"], by["重新运行"]["x"])
            self.assertLessEqual(by["重新运行"]["x"] + by["重新运行"]["w"], 1000 - 24)

    def test_a_row_out_of_line_goes_back_into_its_table(self):
        self.jobs(180)
        with unittest.mock.patch.object(edit.table, "line_up"):
            after, _ = self.one(dict(op="insert", node=self.find("异常")["id"], place="right", content=dict(type="button", text="重新运行")))
        self.assertGreater(self.in_line(after), 10)
        self.data["frames"][0]["board"] = after
        self.point()
        after, _ = self.one(dict(op="set", node=self.find("重新运行")["id"], text="重跑"))
        self.assertLess(self.in_line(after), 3)

    def test_what_holds_an_earlier_change_takes_its_place(self):
        title = self.find("附近的球局")["id"]
        a = self.ask(dict(op="set", node=title, size=38))
        self.assertNotIn("replaces", a)
        after = dict(op="restore", revision=a["id"], version="after")
        b = self.ask(after, dict(op="set", node=title, size=44))
        self.assertEqual(b["replaces"], [a["id"]])
        self.store.result(a["id"], "stale")
        self.assertIn("已并进后面的修改", edit.seen(self.tools))
        # Back to the first one: the second, which went on from it, has nothing left to decide either.
        self.assertEqual(self.ask(after)["replaces"], [a["id"], b["id"]])
        self.assertNotIn("replaces", self.ask(dict(op="set", node=title, size=30)))

    def test_small_slips_of_a_change_are_mended_and_not_sent_back(self):
        bar = dict(type="rect", fill="sky", height=8, radius=4)
        self.data["frames"], self.data["start"], report = design.compile_screens([dict(name="首页", children=[
            dict(type="frame", fill="white", stroke="slate", radius=12, padding=16, gap=12, children=[text("库存", 18), bar, dict(type="circle", size=40, fill="green")]),
            dict(type="frame", fill="white", radius=12, padding=16, children=[row(dict(type="button", text="减少很多库存", width=150), dict(type="button", text="增加很多库存", width=150), gap=8)])])])
        self.assertFalse(report.failed(), report.problems)
        self.point()
        cards = [l["parent"] for l in self.board()["layers"] if l["kind"] == "rect" and l["w"] == 342]
        card, circle = cards[0], next(l["id"] for l in self.board()["layers"] if l["kind"] == "circle")
        after, _ = self.one(dict(op="set", node=card, padding=[24, 20], stroke_width=1.5), dict(op="set", node=circle, radius=20, fill="red"))
        back = next(l for l in after["layers"] if l["kind"] == "rect" and l["w"] == 342)
        words = next(l for l in after["layers"] if l["text"] == "库存")
        self.assertEqual((words["x"] - back["x"], words["y"] - back["y"], back["stroke"]), (20, 24, 2))
        # The page has one colour. The rest is done, and the answer says what is not.
        body = self.ask(dict(op="set", node=0, fill="sky", fill_to="blue"))
        self.assertIn("没有做渐变", body["intent"])
        # Two buttons fill the card: only above and below there is room for more padding.
        body = self.ask(dict(op="set", node=cards[1], padding=40))
        self.assertIn("只加了上下", body["intent"])

    def test_bigger_words_keep_short_labels_on_one_line_when_only_the_look_was_asked_for(self):
        def card(price, place):
            return dict(type="frame", width=165, fill="white", radius=12, padding=12, children=[text("时间", 13), text("09:00-21:00", 20, weight=700),
                        row(text(price, 16, weight=700), text(place, 12), justify="between")])
        self.data["frames"], self.data["start"], report = design.compile_screens([dict(name="首页", children=[
            row(card("¥8,600", "上海静安"), card("¥28,900", "北京朝阳"), gap=12)])])
        self.assertFalse(report.failed(), report.problems)
        self.point()
        times = [l["id"] for l in self.board()["layers"] if l["text"] == "09:00-21:00"]
        prices = [l["id"] for l in self.board()["layers"] if l["text"].startswith("¥")]
        bigger = dict(op="set", nodes=times, size=29), dict(op="set", nodes=prices, size=24)
        with unittest.mock.patch.object(edit, "asked", return_value="看着没人想点进去"):
            after, _ = self.one(*bigger)
        shown = {l["text"]: l["h"] for l in after["layers"] if l["kind"] == "text"}
        self.assertLessEqual({"09:00-21:00", "上海静安", "北京朝阳", "¥8,600", "¥28,900"}, set(shown))
        self.assertGreater(shown["09:00-21:00"], 20)
        # All prices stay as big as each other.
        self.assertEqual(shown["¥8,600"], shown["¥28,900"])
        # A size that was asked for by itself is kept, and a time on two lines is still the same time.
        with unittest.mock.patch.object(edit, "asked", return_value="时间改成 29 号字"):
            body = self.ask(bigger[0])
        self.assertIn(29, {l["h"] for l in body["pages"][0]["after"]["layers"]})
        self.assertNotIn("还写着", body["intent"])

    def test_words_on_a_drawing_leave_what_stands_beside_it_alone(self):
        self.data["frames"], self.data["start"], report = design.compile_screens([dict(name="首页", children=[
            dict(type="frame", fill="slate", radius=16, padding=0, height=196, children=[text("赫尔曼·黑塞", 15, color="white")])])])
        self.assertFalse(report.failed(), report.problems)
        # A cover of a book beside words that stand on two circles, drawn with free places.
        words, layers = self.find("赫尔曼")["id"], self.board()["layers"]
        like = next(l for l in layers if l["kind"] == "rect")
        at_x, at_y, under = like["x"], like["y"], layers.index(self.find("赫尔曼"))
        for i, (kind, x, y, w, h) in enumerate([("rect", 28, 36, 96, 124), ("circle", 194, 0, 148, 148), ("circle", 268, 28, 56, 56)]):
            layers.insert(under + i, dict(like, id=900 + i, parent=self.find("赫尔曼")["parent"], kind=kind, x=at_x + x, y=at_y + y, w=w, h=h, radius=0, ink=self.find("赫尔曼")["ink"] if not i else like["ink"]))
        self.find("赫尔曼").update(x=at_x + 148, y=at_y + 78, w=87)
        self.board()["next_id"] = 910
        self.point()
        book = next(l for l in self.board()["layers"] if l["kind"] == "rect" and l["w"] == 96)
        after, _ = self.one(dict(op="set", node=words, size=18, weight=700))
        self.assertEqual(self.at(after, book["id"])["w"], 96)

    def test_a_long_page_gets_shorter_with_its_rows_and_keeps_one_bar_at_the_bottom(self):
        bar = dict(type="frame", direction="row", fill="white", justify="between", padding=[12, 24], children=[text("账本", 12), text("记一笔", 12)])
        rows = [row(text(f"第{i}笔"), text("-¥9"), justify="between") for i in range(20)]
        self.data["frames"], self.data["start"], report = design.compile_screens([dict(name="本月账本", padding=0, children=[
            dict(type="frame", padding=20, gap=16, children=[text("本月", 28), dict(type="frame", fill="sky", radius=16, padding=16, gap=20, children=rows)]),
            dict(type="spacer"), bar])])
        self.assertFalse(report.failed(), report.problems)
        self.point()
        old = self.board()
        lines = [self.find(f"第{i}笔")["parent"] for i in range(20)]
        after, _ = self.one(dict(op="remove", nodes=lines[3:]), dict(op="insert", node=lines[2], place="below", content=text("查看全部", align="center")))
        self.assertGreater(old["h"], 844)
        # It shrinks, but not below one screen.
        self.assertEqual(after["h"], 844)
        was, = [l for l in old["layers"] if l["text"] == "记一笔"]
        now, = [l for l in after["layers"] if l["text"] == "记一笔"]
        self.assertEqual(after["h"] - now["y"], old["h"] - was["y"])

    def test_a_word_of_the_request_is_followed_to_the_other_pages(self):
        price = lambda title, value: dict(type="frame", fill="sky", radius=12, padding=16, gap=8, children=[text(title), text(value, 28)])
        self.data["frames"], self.data["start"], report = design.compile_screens([
            dict(name="概览", children=[text("概览", 28), price("单价", "每条 4 分"), price("账户余额", "¥86")]),
            dict(name="记录", children=[text("记录", 28), text("余额低于 ¥50 时自动触发邮件预警。"), text("保留 30 天")]),
            dict(name="模板", children=[text("模板", 28), price("当前计费单价", "¥0.045")])])
        self.assertFalse(report.failed(), report.problems)
        self.data["next_id"] = 4
        self.point(page=2)
        self.point()
        words = "我们是包月的，把单价和余额都去掉"
        seen = edit.seen(self.tools, words)
        self.assertRegex(seen, "- 单价：画板 3 #[0-9]+「当前计费单价」")
        self.assertRegex(seen, "- 余额：画板 2 #[0-9]+「余额低于")
        self.assertIn("画板 3「模板」，宽高", seen)
        # A word about how something looks brings no other page along.
        self.assertNotIn("画板 3「模板」，宽高", edit.seen(self.tools, "单价大一点"))

        def change(words, *ops):
            with unittest.mock.patch.object(edit, "asked", return_value=words):
                reply, failed = self.tools.call("canvas_edit", dict(intent="去掉单价和余额", ops=list(ops)))
            self.assertFalse(failed, reply)
            return reply["said"], [p["frame"] for p in json.loads(self.store.item(reply["seq"])["body"])["pages"]]
        here = [dict(op="remove", node=self.card(w)["id"]) for w in ("单价", "账户余额")]
        there = dict(op="remove", page=2, node=self.find("余额", 2)["id"])
        said, _ = change(words, *here)
        self.assertIn("「模板」还写着 单价", said)
        self.assertIn("「记录」还写着 余额", said)
        said, frames = change(words, there, *here)
        self.assertNotIn("余额。", said.replace("去掉单价和余额", ""))
        self.assertIn("「模板」还写着 单价", said)
        # The page the person looks at comes first: the app opens that one.
        self.assertEqual(frames, [1, 2])
        self.assertEqual(change("只把这页的单价和余额去掉", *here)[0], "去掉单价和余额")

    def test_a_line_that_is_a_few_pixels_short_takes_them_from_its_gaps(self):
        chips = [dict(type="frame", fill="sky", radius=14, padding=[6, 12], children=[text(w, 13)]) for w in ("全部 (3)", "已报名 (1)", "已结束 (1)", "已取消 (1)")]
        self.data["frames"], self.data["start"], report = design.compile_screens([dict(name="首页", width=390, children=[row(*chips, gap=8)])])
        self.assertFalse(report.failed(), report.problems)
        self.point()
        first, last = self.find("全部"), self.find("已取消")
        end = last["x"] + last["w"]
        after, _ = self.one(dict(op="set", match=dict(kind="text", size=13), size=14))
        backs = [l for l in after["layers"] if l["kind"] == "rect"]
        self.assertTrue(all(4 <= b["x"] - a["x"] - a["w"] <= 8 for a, b in zip(backs, backs[1:])), backs)

    def test_what_a_button_cannot_do_does_not_stop_the_rest(self):
        button = self.find("发起球局")["id"]
        body = self.ask(dict(op="set", node=button, size=18, weight=700, radius=24, shadow=2), intent="按钮更醒目")
        after = self.at(body["pages"][0]["after"], button)
        self.assertEqual((after["radius"], after["shadow"]), (24, 2))
        self.assertEqual(body["intent"], "按钮更醒目（按钮文字大小固定，没有改）")
        body = self.ask(dict(op="set", node=button, weight=700, radius=24), intent="按钮更醒目")
        self.assertEqual(body["intent"], "按钮更醒目")
        both = self.ask(dict(op="set", node=button, size=18), dict(op="set", node=self.find("附近的球局")["id"], size=36), intent="更大")
        self.assertIn("没有改", both["intent"])
        self.assertIn("不能改字号", str(self.ask(dict(op="set", node=button, size=18), ok=False)["problems"]))

    def test_a_selection_that_grows_too_wide_for_the_words_beside_it_says_why(self):
        self.data["frames"], self.data["start"], report = design.compile_screens([dict(name="首页", children=[row(
            dict(type="column", width="fill", children=[text("先热身再轮换搭档，记得带球拍和水，穿室内运动鞋，到场以后找前台")]), text("¥18,800", 24))])])
        self.assertFalse(report.failed(), report.problems)
        price = self.find("18,800")["id"]
        self.point(layers=[price])
        reply = self.ask(dict(op="set", node=price, size=40), ok=False)
        self.assertEqual(reply["error"], "NO_ROOM")
        self.assertIn("没有选中的文字", edit.reason(reply))

    def test_what_is_selected_can_go_anywhere_on_its_page(self):
        first, last = self.card("下班后"), self.card("晚练")
        self.point(layers=[last["id"]])
        body = self.ask(dict(op="move", node=last["id"], place="above", to=first["id"]))
        page, = body["pages"]
        self.assertLess(self.at(page["after"], last["id"])["y"], self.at(page["after"], first["id"])["y"])
        d = edit.difference(page["before"], page["after"])
        self.assertTrue(set(d["changed"]) <= edit.below(self.board()["layers"], [last["id"]]))
        self.assertEqual((d["added"], d["removed"], body["scope"]), ([], [], [last["id"]]))

    def grid(self):
        """A page with four cards in two lines, each with a picture across its top, and two buttons side by side."""
        def tile(title):
            picture = dict(type="frame", width="fill", height=90, fill="mist", children=[
                row(*[dict(type="rect", width=20, height=40, fill="blue") for _ in range(3)], gap=0)], align="center", justify="center")
            return dict(type="frame", name=title, width="fill", fill="white", radius=16, children=[picture, dict(
                type="frame", padding=12, children=[text(title, 16)])])
        frames, _, report = design.compile_screens([dict(name="商店", background="snow", children=[
            text("陶器", 28), row(tile("茶杯"), tile("浅盘"), gap=12), row(tile("饭碗"), tile("花器"), gap=12),
            row(dict(type="button", text="加购", width="fill"), dict(type="button", text="购买", width="fill"), gap=12)])])
        self.assertFalse(report.failed(), report.problems)
        self.data.update(frames=frames, next_id=2, start=1)
        self.point()

    def test_cards_in_two_lines_become_one_column(self):
        self.grid()
        cards = [self.card(t)["id"] for t in ("茶杯", "浅盘", "饭碗", "花器")]
        after, d = self.one(dict(op="arrange", nodes=cards, columns=1))
        self.assertEqual(d["changed"].keys() - set(edit.below(after["layers"], cards)), set())
        found = [self.at(after, i) for i in cards]
        self.assertEqual({c["x"] for c in found}, {found[0]["x"]})
        self.assertEqual([c["y"] for c in found], sorted({c["y"] for c in found}))
        # The picture still reaches both sides of its card, and what it shows stands in the middle.
        inside = [l for l in after["layers"] if l["id"] in edit.below(after["layers"], cards[:1])]
        ground = next(l for l in inside if l["kind"] == "rect" and l["h"] == 90)
        self.assertEqual((ground["x"], ground["w"]), (found[0]["x"], found[0]["w"]))
        shapes = [l for l in inside if l["kind"] == "rect" and l["w"] == 20]
        self.assertEqual(len(shapes), 3)
        self.assertLessEqual(abs(shapes[0]["x"] + shapes[2]["x"] + 20 - 2 * ground["x"] - ground["w"]), 2)
        # Only some of a line cannot be taken out like that.
        self.assertIn("NOT_SIBLINGS", str(self.ask(dict(op="arrange", nodes=[cards[0], cards[2]], columns=2), ok=False)["problems"]))

    def test_buttons_that_shared_a_line_fill_a_line_of_their_own(self):
        self.grid()
        add, buy = self.find("加购"), self.find("购买")
        for op in (dict(op="arrange", nodes=[buy["id"], add["id"]], columns=1), dict(op="move", node=buy["id"], place="above", to=add["id"]),
                   dict(op="move", node=add["id"], place="below", to=buy["id"])):
            after, _ = self.one(op)
            a, b = self.at(after, add["id"]), self.at(after, buy["id"])
            self.assertLess(b["y"], a["y"])
            self.assertEqual((a["x"], a["w"], b["w"]), (add["x"], buy["x"] + buy["w"] - add["x"], a["w"]), op)

    def test_a_line_at_the_end_of_a_card_is_as_wide_as_what_stands_there(self):
        card, title = self.card("混双"), self.find("混双")
        label = dict(type="frame", fill="coral", radius=8, padding=[4, 10], children=[text("可议价", 13)])
        after, d = self.one(dict(op="insert", node=card["id"], place="end", content=row(label, justify="end")))
        said = next(l for l in after["layers"] if l["text"] == "可议价")
        self.assertEqual(card["x"] + card["w"] - said["x"] - said["w"], title["x"] - card["x"] + 10)
        self.assertGreater(said["y"], title["y"])

    def test_borders_are_found_by_their_colour(self):
        cards = [self.card(t)["id"] for t in ("下班后", "混双")]
        self.take(self.ask(dict(op="set", nodes=cards, stroke="#dddddd", stroke_width=1)))
        after, d = self.one(dict(op="set", match=dict(kind="block", stroke="#dddddd"), pages="all", stroke_width=0))
        self.assertEqual({(l["stroke"]) for l in after["layers"] if l["id"] in d["changed"]}, {0})
        self.assertEqual(len(d["changed"]), 2)

    def test_mistakes_submit_nothing(self):
        title, before = self.find("附近的球局")["id"], self.store.seq()
        for op, code in ((dict(op="paint", node=title), "BAD_OP"), (dict(op="set", node=999, size=20), "UNKNOWN_NODE"),
                         (dict(op="set", node=title, colour="red"), "UNKNOWN_FIELD"), (dict(op="set", node=title, color="nope"), "UNKNOWN_COLOR"),
                         (dict(op="set", node=title, size=900), "BAD_VALUE"), (dict(op="set", node=title, opacity=0), "USE_REMOVE"),
                         (dict(op="insert", node=title, content=dict(type="hologram")), "UNKNOWN_TYPE"),
                         (dict(op="insert", node=title, content=dict(type="button", text="去", link="没有这页")), "BROKEN_LINK"),
                         (dict(op="arrange", node=title, columns=2), "NOT_A_GROUP"), (dict(op="set", node=title, width="wide"), "BAD_VALUE"),
                         ({"op": "set"}, "BAD_NODE"), (dict(op="recolor", colors="red"), "BAD_VALUE"), ("x", "BAD_OP")):
            self.assertIn(code, str(self.ask(op, ok=False)["problems"]), op)
        self.assertEqual(self.ask(dict(op="set", node=title, size=32), ok=False)["error"], "NOTHING_CHANGED")
        self.assertEqual(self.store.seq(), before)
        locked = copy.deepcopy(self.data)
        self.find("附近的球局")["locked"] = True
        self.point()
        self.assertIn("LOCKED", str(self.ask(dict(op="remove", node=title), ok=False)["problems"]))
        self.data = locked
        self.board()["source"] = "flowchart TD\nA-->B"
        self.point()
        self.assertIn("DIAGRAM", str(self.ask(dict(op="remove", node=title), ok=False)["problems"]))
        self.ask(dict(op="set", node=title, color="blue"))

    def test_a_run_keeps_the_selection_it_was_asked_with(self):
        a, b = self.find("附近的球局"), self.find("今天")
        self.point(layers=[a["id"]])
        edit.hold(self.store, ["r-000000000001"])
        self.point(layers=[b["id"]])
        run = self.tools.runs.create("b", id_="r-000000000001", state="working")
        self.addCleanup(self.tools.runs.end, run, "done")
        tools = Tools(self.store, run)
        self.assertIn("附近的球局", next(l for l in edit.seen(tools).splitlines() if "←选中" in l and l.lstrip().startswith("#")))
        reply, failed = tools.call("canvas_edit", dict(intent="x", ops=[dict(op="set", node=b["id"], color="blue")]))
        self.assertTrue(failed)
        reply, failed = tools.call("canvas_edit", dict(intent="x", ops=[dict(op="set", node=a["id"], color="blue")]))
        self.assertFalse(failed, reply)
        self.assertEqual(json.loads(self.store.item(reply["seq"])["body"])["run"], run)

    def test_a_selected_page_too_large_to_show_says_so(self):
        """Every selected page is in the prompt. One that does not fit ends with how to read the rest."""
        many = [text(f"第 {i} 条说明，写得长一些好占地方", 12) for i in range(200)]
        self.data["frames"], self.data["start"], report = design.compile_screens(
            [HOME, DETAIL, *(dict(name=name, gap=4, children=many) for name in ("长页", "另一长页"))])
        self.assertFalse(report.failed(), report.problems)
        self.data["next_id"] = 5
        self.point()
        edit.keep_target(self.store, dict(page=1, layers=[], pages=[1, 2, 3, 4]))
        shown = edit.seen(self.tools)
        self.assertLess(len(shown), 26000)
        for words in "发起球局", "还差 2 人", "第 100 条", "用 view 读取画板 3", "用 view 读取画板 4":
            self.assertIn(words, shown)

    def test_a_bad_list_of_pages_keeps_the_rest_of_the_target(self):
        self.assertEqual(edit.target_of(dict(page=2, layers=[7], pages="x")), dict(page=2, layers=[7]))
        self.assertEqual(edit.target_of(dict(page=2, layers=[], pages=["x", 2, 2, 1, -4])), dict(page=2, layers=[], pages=[2, 1]))
        self.assertEqual(edit.target_of(dict(page=0, layers=[], pages=[1, 2]))["page"], 1)

    def test_the_view_names_everything_that_can_change(self):
        reply, _ = self.tools.call("canvas_edit", dict(view=True, page="首页"))
        for words in ("附近的球局", "¥35", "发起球局"):
            self.assertIn(f"#{self.find(words)['id']} ", reply["tree"])
        self.assertIn(f"#{self.card('混双')['id']} block", reply["tree"])

    def test_words_in_the_chat_box_become_a_revision(self):
        """Antigravity has no tools: it answers with the change, and hears about its mistakes."""
        title = self.find("附近的球局")["id"]
        self.install("agy")
        # First a layer that does not exist, then the right one.
        (self.bin / "agy").write_text(AGY.replace('    elif (need :=', """    elif "EDIT" in prompt or "没有通过检查" in prompt:
        answer = json.dumps(dict(edit=dict(intent="标题加大", ops=[dict(op="set", node=%d if "没有通过检查" in prompt else 999, size=40)])))
    elif (need :=""" % title).replace('if "负责其中一页" in prompt or "没有通过检查" in prompt:', 'if "负责其中一页" in prompt:'))
        self.bridge()
        self.assertEqual(self.http("POST", "/v1/sync", dict(project=encode(self.data), selection="", target=dict(page=1, layers=[title])))[1], dict(ok=True))
        run, = self.http("POST", "/v1/chat", dict(text="EDIT 标题大一点"))[1]["runs"]
        until(lambda: any(m["role"] == "agent" for m in self.messages()))
        items = self.http("GET", "/v1/inbox?after=0")[1]["items"]
        body, = [json.loads(i["body"]) for i in items if i["kind"] == "revision"]
        self.assertEqual((body["run"], body["scope"], body["pages"][0]["frame"]), (run, [title], 1))
        prompts = [json.loads(line)["prompt"] for line in self.log.read_text().splitlines()]
        self.assertIn(f"#{title} text", prompts[0])
        self.assertIn("UNKNOWN_NODE", prompts[1])


if __name__ == "__main__":
    unittest.main()
