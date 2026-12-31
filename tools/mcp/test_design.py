"""The screen compiler, judged by the app's own Blood code."""
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import tools  # noqa: E402
from design import compile_screens, wrap  # noqa: E402
import icons  # noqa: E402
from lint import BOLD, REGULAR, text_width  # noqa: E402
from palette import PALETTE, color, luma  # noqa: E402
from tools import canvas, drafted, native  # noqa: E402

SAMPLE = json.loads((HERE / "sample.json").read_text(encoding="utf-8"))
REFLOW = """
pub fn canvas_reflow(request:str) -> str {
    let d = std.json.decode<Board>(request) catch { _ => return "unreadable" }
    let before = std.json.encode<Board>(d)
    for i in 0..d.layers.len() {
        if !d.layers[i].flow.is_empty() && !reflow(mut d,i) { return "layer ${d.layers[i].id} refused" }
    }
    if std.json.encode<Board>(d) == before { "same" } else { "moved" }
}
"""
EDITOR = """
pub fn canvas_receive(body:str) -> str {
    let c = Card { seq:1,id:"",intent:"" }
    let named = std.json.decode<Named>(body) catch { _ => return "unreadable" }
    c.id = named.id.clone()
    let (status,why) = read_screens(State {},body,mut c)
    if status.is_empty() { "accepted ${c.pages.len()} start ${c.start}" } else { "$status $why" }
}
"""


MEASURE = """
pub fn canvas_measure(request:str) -> str {
    let t = std.json.decode<Layer>(request) catch { _ => return "unreadable" }
    "${type_need(t.text,t.h.to_f32(),t.weight)}"
}
"""


def in_app(source, function, bodies):
    """Run one more function of the real app on each JSON body."""
    with tempfile.TemporaryDirectory() as tmp:
        here, native.HERE = native.HERE, Path(tmp)
        try:
            (Path(tmp) / "bridge.blood").write_text((here / "bridge.blood").read_text() + source)
            (Path(tmp) / "main.blood").write_text((here / "main.blood").read_text().replace("canvas_cli(", function + "("))
            exe = native.binary()
            return [native.subprocess.run([exe], input=native.encode(b).encode(), capture_output=True).stdout.decode()
                    for b in bodies]
        finally:
            native.HERE = here


def one(*children, **more):
    return compile_screens([dict(dict(name="A", children=list(children)), **more)])


def codes(report, level=None):
    return [p["code"] for p in report.problems if level in (None, p["level"])]


class Design(unittest.TestCase):
    def layers(self, *children, **more):
        frames, _, report = one(*children, **more)
        self.assertEqual(codes(report, "error"), [], report.problems)
        canvas.invoke(native.binary(), "overview", drafted(frames, 1))
        return frames[0]["board"]["layers"]

    def refused(self, code, *children, **more):
        _, _, report = one(*children, **more)
        found = [p for p in report.problems if p["code"] == code]
        self.assertTrue(found, report.problems)
        self.assertTrue(found[0]["fix"] and found[0]["node"] and report.failed())
        return found[0]

    def test_three_screens_pass_the_app_and_have_no_findings(self):
        frames, start, report = compile_screens(SAMPLE["screens"], SAMPLE["start"])
        self.assertEqual((report.problems, report.colors, start), ([], {}, 1))
        art = canvas.invoke(native.binary(), "html", drafted(frames, start))["art"]
        for text in ("立即报名", "报名昵称", "回到首页"):
            self.assertIn(text, art)
        self.assertEqual([l["target"] for l in frames[0]["board"]["layers"] if l["action"]], [2])

    def test_start_and_links_are_board_ids(self):
        frames, start, report = compile_screens(SAMPLE["screens"], "报名成功")
        ids = {f["id"]: f["board"]["name"] for f in frames}
        self.assertEqual(ids[start], "报名成功")
        links = {l["text"]: ids[l["target"]] for f in frames for l in f["board"]["layers"] if l["action"] == "navigate" and l["text"]}
        self.assertEqual(links, {"立即报名": "确认报名", "确认报名": "报名成功"})

    def test_the_editor_client_takes_the_submission(self):
        frames, start, _ = compile_screens(SAMPLE["screens"], "报名成功")
        body = dict(id="scr-1", intent="x", start=start, frames=frames)
        self.assertEqual(in_app(EDITOR, "canvas_receive", [body, dict(body, start=9)]),
                         ["accepted 3 start 2", "invalid 起始页面不存在"])

    def test_auto_layout_groups_are_stable_in_the_app(self):
        """The first edit in the editor must not move anything."""
        frames, _, report = compile_screens([*SAMPLE["screens"], dict(name="行", children=[
            {"type": "row", "align": "start", "gap": 7, "padding": 9, "fill": "mist", "children": [
                {"type": "button", "text": "一", "width": "fill"}, {"type": "button", "text": "二", "width": "fill"},
                {"type": "button", "text": "固定"}]},
            {"type": "column", "align": "start", "padding": 5, "children": [
                {"type": "rect", "width": 90, "height": 20}, {"type": "text", "text": "文字"}]}])])
        self.assertFalse(report.failed(), report.problems)
        boards = [f["board"] for f in frames]
        self.assertEqual(in_app(REFLOW, "canvas_reflow", boards), ["same"] * 4)
        stacks = sum(bool(l["flow"]) for b in boards for l in b["layers"])
        self.assertGreater(stacks, 8)

    def test_palette_matches_the_app(self):
        frames, _, _ = one({"type": "text", "text": "a"})
        self.assertEqual(canvas.invoke(native.binary(), "overview", drafted(frames, 1))["palette"],
                         ["#" + c for c in PALETTE])
        self.assertEqual([color(v) for v in ("neon", "#B4FA53", 15, "15", "黑色", "#fff")], [15] * 4 + [0, 8])

    def test_any_colour_is_kept_and_judged(self):
        brand = 16777216 + 0x7a1fa2
        self.assertEqual([color(v) for v in ("#7A1FA2", brand, "7a1fa2ff")], [brand] * 3)
        word, = self.layers({"type": "text", "text": "a", "color": "#7a1fa2"}, background="#fdf6ff")
        self.assertEqual(word["ink"], brand)
        frames, _, _ = one({"type": "button", "text": "a", "fill": "#7a1fa2"}, background="#fdf6ff")
        self.assertEqual((frames[0]["board"]["paper"], frames[0]["board"]["layers"][0]["stroke_ink"]), (16777216 + 0xfdf6ff, 8))
        for back, bad in (("#7a1fa2", False), ("#e8d5f0", True)):
            _, _, report = one({"type": "text", "text": "a", "color": "#ffffff"}, background=back)
            self.assertEqual("LOW_CONTRAST" in codes(report), bad)
        for wrong in (16, 16777215, 33554432, "#12345"):
            self.refused("UNKNOWN_COLOR", {"type": "text", "text": "a", "color": wrong})

    def test_text_is_measured_as_the_app_measures_it(self):
        cases = [(c * 40, 100, w) for c in map(chr, range(32, 127)) for w in (400, 700)]
        cases += [(t, size, w) for t in ("¥1,280", "19:00–21:00", "12月30日 周三", "Type gently") for size in (13, 16, 72)
                  for w in (400, 500, 600, 700)]
        bodies = [dict(kind="text", x=0, y=0, w=1, h=size, ink=0, text=t, weight=w) for t, size, w in cases]
        for (t, size, w), app in zip(cases, map(int, in_app(MEASURE, "canvas_measure", bodies))):
            # Two in a hundred on the safe side, so that nothing the app accepts here is cut there.
            self.assertTrue(app - 1 <= text_width(t, size, w) <= app * 1.02 + 2, (t, size, w, app, text_width(t, size, w)))
        # Measured in Chrome with the system font: five stars of 14 take 72.8.
        self.assertGreaterEqual(text_width("★★★★☆", 14, 700), 73)
        source = (HERE.parents[1] / "app/typeface.blood").read_text(encoding="utf-8")
        for name, table in (("REGULAR", REGULAR), ("BOLD", BOLD)):
            line = next(l for l in source.splitlines() if l.startswith(f"const {name}:"))
            self.assertEqual(json.loads(line.split("= ")[1]), list(table))

    def test_a_line_in_a_row_lies_or_stands(self):
        one_, word, two = self.layers({"type": "row", "children": [
            {"type": "line", "width": "fill"}, {"type": "text", "text": "或", "size": 14}, {"type": "line", "width": "fill"}]})[1:]
        self.assertEqual((one_["h"], two["h"]), (1, 1))
        self.assertLessEqual(abs(one_["w"] - two["w"]), 1)
        self.assertLess(abs(one_["y"] - word["y"] - 8), 2)
        bar = self.layers({"type": "row", "children": [
            {"type": "rect", "height": 60}, {"type": "line"}, {"type": "rect", "height": 40}]})[2]
        self.assertEqual((bar["w"], bar["h"]), (1, 60))

    def test_plans_side_by_side_have_price_and_line_at_one_height(self):
        """A badge on one of them, or a description of two lines, moved everything below it down."""
        def plan(price, title, why):
            return dict(type="frame", width="fill", padding=24, gap=16, stroke="#dddddd", children=[
                *title, dict(type="row", children=[dict(type="text", text=price, size=32), dict(type="text", text="/ 月")]), *why,
                dict(type="line"), dict(type="text", text=f"{price}起"), dict(type="spacer"), dict(type="button", text=f"选{price}")])
        badge = dict(type="row", children=[dict(type="text", text="专业版", size=18), dict(type="frame", fill="#eeeeee", padding=[8, 12], children=[dict(type="text", text="推荐")])])
        short, long = (dict(type="text", text=t, width="fill") for t in ("适合个人", "适合有很多任务而且需要很久以前的记录的团队，也适合公司里的几个小组一起用"))
        plain = dict(type="text", text="免费版", size=18)
        for first, second in ((([plain], []), ([badge], [])), (([plain], [short]), ([badge], [long])),
                              (([dict(type="frame", children=[plain, short])], []), ([badge, short], []))):
            for align in ({}, dict(align="stretch")):
                layers = self.layers({"type": "row", "gap": 16, **align, "children": [plan("¥0", *first), plan("¥99", *second)]}, width=900)
                at = {l["text"]: l["y"] for l in layers if l["text"]}
                self.assertEqual((at["¥0"], at["¥0起"], at["选¥0"]), (at["¥99"], at["¥99起"], at["选¥99"]))
                self.assertLess(abs(at["免费版"] - at["专业版"]), 12)

    def test_code_keeps_its_indentation(self):
        said = '{\n  "event": "paid",\n\t"data": {\n    "id": 7\n  }\n}'
        self.assertEqual([t for l in self.layers(dict(type="text", text=said)) for t in l["text"].split("\n") if t],
                         ["{", '  "event": "paid",', '  "data": {', '    "id": 7', "  }", "}"])
        self.assertEqual(self.layers(dict(type="text", text='    "id": 7,'))[0]["text"], '    "id": 7,')
        # One space, or room around Chinese words, is no indentation.
        self.assertEqual([t for l in self.layers(dict(type="text", text=" 甲"), dict(type="text", text="   你好  "), dict(type="text", text="\n甲\n 乙\n"))
                          for t in l["text"].split("\n") if t], ["甲", "你好", "甲", "乙"])
        lines = wrap("    --header 'Authorization: Bearer sk_live_98a2' --data @photo.png", 13, 200, 400)
        self.assertTrue(lines[0].startswith("    --header"))
        self.assertFalse(any(l.startswith(" ") for l in lines[1:]))

    def test_no_line_holds_one_or_two_last_characters(self):
        for text, width in (("晚饭后散步二十分钟再回来洗漱休息吧", 256), ("把明天要做的三件事写下来就可以安心睡了", 300)):
            lines = wrap(text, 16, width, 400)
            self.assertEqual("".join(lines), text)
            self.assertGreater(len(lines[-1]), 2, lines)
            self.assertTrue(all(text_width(l, 16, 400) <= width for l in lines))
        self.assertEqual(wrap("很长的一行文字\n好", 16, 400), ["很长的一行文字", "好"])
        # On a long line, three characters and a stop are as lost as one.
        wide = wrap("注册后即可上传第一场会议录音，几分钟内拿到逐字稿、摘要和待办，并同步到团队的共享文档。", 16, 656, 400)
        self.assertEqual(len(wide), 2)
        self.assertGreaterEqual(len(wide[1]), 5)

    def test_words_look_centred_beside_and_inside_shapes(self):
        """Letters sit a tenth of their size below the middle of their box."""
        def middle(l):
            return l["y"] + l["h"] * (.6 if l["kind"] == "text" else .5)
        back, digit = [l for l in self.layers({"type": "frame", "width": 48, "height": 48, "radius": 24, "fill": "blue",
                                               "align": "center", "justify": "center", "children": [
                                                   {"type": "text", "text": "3", "size": 28}]}) if l["kind"] != "group"]
        self.assertLessEqual(abs(middle(back) - middle(digit)), 1)
        dot, big, small = self.layers({"type": "row", "children": [
            {"type": "circle", "size": 40}, {"type": "text", "text": "标题", "size": 24}, {"type": "text", "text": "说明", "size": 13}]})[1:]
        for l in (big, small):
            self.assertLessEqual(abs(middle(dot) - middle(l)), 1)

    def test_a_tap_area_without_a_look_keeps_its_words_at_the_edge(self):
        def tap(words, **more):
            return dict({"type": "frame", "width": 112, "height": 44, "align": "center", "justify": "center", "action": "back",
                         "children": [{"type": "text", "text": words}]}, **more)
        title = {"type": "text", "text": "标题", "width": "fill"}
        ends = [l for l in self.layers({"type": "row", "children": [tap("返回"), title, tap("编辑")]}) if l["text"]]
        self.assertEqual((ends[0]["x"], ends[2]["x"] + ends[2]["w"], ends[2]["align"]), (24, 366, "right"))
        hug = [l for l in self.layers({"type": "row", "children": [title, {
            "type": "frame", "height": 44, "justify": "center", "action": "back", "children": [
                {"type": "text", "text": "购物车 ›"}]}]}) if l["text"]]
        self.assertEqual((hug[1]["align"], hug[1]["x"] + hug[1]["w"]), ("right", 366))
        shown = [l for l in self.layers({"type": "row", "children": [title, tap("编辑", fill="mist")]}) if l["text"]]
        self.assertEqual(shown[1]["align"], "center")
        tabs = [l for l in self.layers({"type": "row", "children": [tap(t, width="fill") for t in "一二三"]}) if l["text"]]
        self.assertEqual({l["align"] for l in tabs}, {"center"})

    def test_a_border_stays_whole_around_filled_children(self):
        card = [l for l in self.layers({"type": "frame", "fill": "white", "stroke": "silver", "gap": 0, "children": [
            {"type": "frame", "fill": "mist", "height": 40, "children": [{"type": "text", "text": "表头"}]},
            {"type": "row", "height": 60, "gap": 0, "children": [
                {"type": "rect", "height": 60, "fill": "white"}, {"type": "rect", "height": 60, "fill": "sky"}]}]}) if l["kind"] == "rect"]
        edge, head, left, right = card
        self.assertEqual((head["x"], head["y"], head["w"]), (edge["x"] + 1, edge["y"] + 1, edge["w"] - 2))
        self.assertEqual((left["x"], left["y"] + left["h"]), (edge["x"] + 1, edge["y"] + edge["h"] - 1))
        self.assertEqual(right["x"] + right["w"], edge["x"] + edge["w"] - 1)
        self.assertEqual(left["x"] + left["w"], right["x"])

    def test_a_filled_head_follows_the_round_corners_of_its_card(self):
        def head(where, **more):
            bar = {"type": "frame", "fill": "mist", "height": 40, "children": [{"type": "text", "text": "表头"}]}
            rest = {"type": "frame", "height": 60, "children": [{"type": "text", "text": "内容"}]}
            return [l for l in self.layers(dict({"type": "frame", "fill": "white", "radius": 16, "gap": 0,
                                                 "children": [bar, rest] if where == "top" else [rest, bar]}, **more)) if l["kind"] == "rect"]
        for where in ("top", "bottom"):
            card, square, bar = head(where, stroke="silver")
            self.assertEqual((card["radius"], bar["radius"], square["radius"]), (16, 15, 0))
            self.assertEqual(bar["ink"], square["ink"])
            self.assertEqual(square["y"], bar["y"] + 15 if where == "top" else bar["y"])
            self.assertEqual(square["h"], bar["h"] - 15)
        self.assertEqual([l["radius"] for l in head("top")], [16, 0, 16])
        self.assertEqual([l["radius"] for l in head("top", padding=16)], [16, 0])

    def test_an_opening_bracket_stays_with_its_words(self):
        for width in range(100, 240, 7):
            for line in wrap("快门集市质保卡（#SM-2026）与“镜头”清洁布", 16, width, 400):
                self.assertNotIn(line[-1], "（“")

    def test_a_row_with_a_link_follows_the_corners_and_stays_one_link(self):
        row = {"type": "row", "fill": "mist", "height": 60, "link": "B", "children": [{"type": "text", "text": "提醒"}]}
        frames, _, _ = compile_screens([
            dict(name="A", children=[{"type": "frame", "stroke": "silver", "fill": "white", "radius": 16, "gap": 0,
                                      "children": [row, {"type": "text", "text": "其他"}]}]), dict(name="B", children=[])])
        linked = [l for l in frames[0]["board"]["layers"] if l["action"]]
        self.assertEqual([(l["radius"], l["h"]) for l in linked], [(15, 59)])

    def test_a_line_under_a_title_has_room_above_it(self):
        def gap(top, below, **more):
            a, b = [l for l in self.layers(dict({"type": "column", "gap": 2, "children": [top, below]}, **more)) if l["kind"] == "text"]
            return b["y"] - a["y"] - a["h"]
        note = {"type": "text", "text": "共 42 条记录", "size": 13}
        self.assertEqual(gap({"type": "text", "text": "借用记录", "size": 28}, note), 8)
        self.assertEqual(gap({"type": "text", "text": "陈默", "size": 16}, note), 6)
        self.assertEqual(gap({"type": "text", "text": "借用记录", "size": 28}, note, gap=20), 20)
        row = {"type": "row", "children": [{"type": "text", "text": "借用记录", "size": 28}, {"type": "text", "text": "本周", "size": 13}]}
        self.assertEqual([l["y"] for l in self.layers({"type": "column", "gap": 2, "children": [row, note]}) if l["text"] == "共 42 条记录"][0] -
                         [l["y"] for l in self.layers(row) if l["text"] == "借用记录"][0], 36)
        # A box of a fixed height keeps what it can hold.
        self.assertEqual(gap({"type": "text", "text": "陈默", "size": 16}, note, height=32), 3)

    def test_a_button_with_only_a_text_colour_is_a_text_button(self):
        def one(**more):
            return [l for l in self.layers({"type": "frame", "fill": "ink", "children": [dict({"type": "button", "text": "功能"}, **more)]})
                    if l["kind"] == "button"][0]
        self.assertEqual((one(color="silver")["ink"], one(color="silver")["stroke"]), (color("ink"), 0))
        self.assertEqual(one()["ink"], color("blue"))

    def boxes(self, node, radius=12):
        return [l for l in self.layers(node) if l["kind"] == "rect" and l["radius"] == radius]

    @staticmethod
    def card(*words, **more):
        return dict(dict(type="frame", width="fill", padding=16, gap=8, radius=12, fill="mist",
                         children=[dict(type="text", text=w) for w in words]), **more)

    def test_the_heads_of_a_calendar_stand_over_its_dates(self):
        def week(*days, **cell):
            return dict(type="row", gap=4, justify="between", children=[
                dict(type="frame", width=42, padding=[6, 0], align="center", children=[dict(type="text", text=d, size=15)], **cell) for d in days])

        def middles(layers, words):
            return [next(l["x"] + l["w"] / 2 for l in layers if l["text"] == w) for w in words]
        heads, days = list("日一二三四五六"), [str(d) for d in range(11, 18)]
        for head in (dict(width=42, align="center"), dict(width="fill", align="center"), dict(width=30, align="center"), {}):
            names = dict(type="row", justify="between", children=[dict(type="text", text=t, size=13, **head) for t in heads])
            for inside in ([names, week(*days)], [names, dict(type="column", gap=6, children=[week(*days), week(*map(str, range(18, 25)))])]):
                layers = self.layers(dict(type="frame", padding=16, fill="white", radius=12, children=inside), padding=16)
                for a, b in zip(middles(layers, heads), middles(layers, days)):
                    self.assertAlmostEqual(a, b, delta=1.5, msg=head)

    def test_equal_widths_that_do_not_fit_stay_equal(self):
        for kind in ("text", "frame"):
            cells = [dict(type="text", text=t, width=90, align="center") if kind == "text" else
                     dict(type="frame", width=90, fill="mist", children=[dict(type="text", text=t, align="center")]) for t in ("甲", "乙", "丙", "丁")]
            layers = self.layers(dict(type="row", gap=12, children=cells), padding=16)
            found = [l for l in layers if (l["kind"] == "text" if kind == "text" else l["kind"] == "rect")]
            self.assertEqual(len({l["w"] for l in found}), 1, [l["w"] for l in found])
            self.assertEqual(len({b["x"] - a["x"] for a, b in zip(found, found[1:])}), 1)
        self.refused("ROW_OVERFLOW", dict(type="row", children=[dict(type="frame", width=200, children=[
            dict(type="text", text="一个完全不能再短的宽度")]), dict(type="rect", width=300, height=20)]))

    def table(self, rows, words=6):
        """Rows as an assistant writes them: every cell in a frame of its own."""
        return dict(type="column", gap=0, children=[
            dict(type="row", gap=8, padding=[10, 0], fill="white", children=[
                dict(type="frame", width="fill", children=[dict(type="row", children=[dict(type="text", text=f"格{r}-{c}", size=13)])])
                for c in range(words)]) for r in range(rows)])

    def test_a_long_table_takes_fewer_layers_before_anything_is_asked(self):
        layers = self.layers(self.table(28), width=1440, background="white")
        self.assertLessEqual(len(layers), 256)
        words = [l for l in layers if l["text"]]
        self.assertEqual([l["text"] for l in words], [f"格{r}-{c}" for r in range(28) for c in range(6)])
        few = {l["text"]: l for l in self.layers(self.table(5), width=1440, background="white") if l["text"]}
        self.assertTrue(all((l["x"], l["y"]) == (few[l["text"]]["x"], few[l["text"]]["y"]) for l in words if l["text"] in few))  # The same picture.
        self.assertTrue(any(l["flow"] for l in self.layers(self.table(5), width=1440)))  # A short one keeps its groups.
        ids = {l["id"] for l in layers}
        self.assertEqual(sorted(ids), list(range(1, len(layers) + 1)))
        self.assertTrue(all(l["parent"] in ids | {0} for l in layers))

    def test_a_long_table_keeps_what_can_be_tapped(self):
        table = self.table(28)
        for row in table["children"]:
            row["action"] = "back"
        self.assertEqual(sum(l["action"] == "back" for l in self.layers(table, width=1440, background="white")), 28)
        self.refused("TOO_MANY_LAYERS", self.table(60), width=1440)

    def test_a_ring_is_a_round_track_and_an_arc(self):
        for value in (.68, "68%", 68, "0.68"):
            layers = self.layers(dict(type="ring", value=value, size=120, color="#b4552d", stroke_width=10, text="25", label="/ 45 分钟"))
            track, arc = (l for l in layers if l["kind"] == "path")
            self.assertEqual((track["w"], track["h"], arc["w"], arc["h"], track["stroke"], arc["stroke"]), (120, 120, 120, 120, 10, 10))
            for l in (track, arc):
                for x, y in zip(l["points"][::2], l["points"][1::2]):
                    self.assertAlmostEqual(((x - 5000) ** 2 + (y - 5000) ** 2) ** .5, 5000 * 110 / 120, delta=2)
            self.assertEqual(arc["points"][:2], [5000, round(5000 - 5000 * 110 / 120)])
            x, y = arc["points"][-2] - 5000, 5000 - arc["points"][-1]
            self.assertAlmostEqual(math.atan2(x, y) % (2 * math.pi) / (2 * math.pi), .68, delta=.002)
            box = [l for l in layers if l["text"]]
            self.assertEqual([l["text"] for l in box], ["25", "/ 45 分钟"])
            for l in box:
                self.assertAlmostEqual(l["x"] + l["w"] / 2, track["x"] + 60, delta=1)
        self.assertEqual(sum(l["kind"] == "path" for l in self.layers(dict(type="ring", value=0, size=60))), 1)
        self.refused("BAD_VALUE", dict(type="ring", value="很多", size=60))
        self.refused("MISSING_SIZE", dict(type="ring", value=.5))

    def test_lines_of_a_picture_end_at_its_frame(self):
        map_ = dict(type="frame", direction="free", height=200, fill="mist", radius=8, children=[
            dict(type="rect", x=0, y=68, width=820, height=1, fill="silver"),
            dict(type="line", x=-20, y=90, width=820, fill="silver"),
            dict(type="rect", x=60, y=-10, width=1, height=400, fill="silver"),
            dict(type="line", x=0, y=230, width=100, fill="silver"),
            dict(type="path", x=-50, y=100, width=600, height=60, points=[[0, .5], [.5, 0], [1, .5]], color="blue"),
            dict(type="path", x=20, y=150, width=100, height=100, points=[[0, 0], [.4, 1], [.8, 0]], color="red"),
            dict(type="circle", x=330, y=-6, size=14, fill="red")])
        layers = self.layers(map_, padding=16)
        back = next(l for l in layers if l["kind"] == "rect")
        x1, y1 = back["x"] + back["w"], back["y"] + back["h"]
        lines = [l for l in layers if l["kind"] in ("rect", "path") and l is not back]
        self.assertEqual(sum(l["kind"] == "rect" for l in lines), 3)  # The one below the picture is not there.
        self.assertEqual(sum(l["kind"] == "path" for l in lines), 3)  # The red one leaves the picture and comes back.
        for l in lines:
            self.assertTrue(back["x"] <= l["x"] and l["x"] + l["w"] <= x1 and back["y"] <= l["y"] and l["y"] + l["h"] <= y1, l)
        blue = next(l for l in lines if l["kind"] == "path")
        at = lambda i: (blue["x"] + blue["w"] * blue["points"][i] / 10000, blue["y"] + blue["h"] * blue["points"][i + 1] / 10000)  # noqa: E731
        self.assertAlmostEqual(at(0)[0], back["x"], delta=1)
        self.assertAlmostEqual(at(0)[1], back["y"] + 125, delta=1.5)  # Cut where it crossed the edge, not bent along it.
        self.assertEqual(next(l["y"] for l in layers if l["kind"] == "circle"), back["y"] - 6)  # A mark on the corner is meant to be there.

    def test_a_floating_button_leaves_the_words_free(self):
        rows = [dict(type="frame", fill="white", padding=16, radius=12, children=[
            dict(type="text", text=f"第 {i} 条记录写了什么，写得很长很长很长很长很长")]) for i in range(14)]
        for button in (dict(type="button", text="开始练习", icon="play", shadow=3, height=48, x=236, y=640, action="back"),
                       dict(type="frame", x=310, y=600, width=56, height=56, radius=28, fill="blue", shadow=3, align="center", justify="center",
                            action="back", children=[dict(type="icon", icon="plus")])):
            layers = self.layers(*rows, button)
            box = next(l for l in layers if l["action"])
            last = max(l["y"] + l["h"] for l in layers if l["text"].startswith("第"))
            self.assertGreaterEqual(box["y"], last)
            self.assertGreater(box["x"], 390 / 2 - 28)  # Still at its side.
            free = self.layers(rows[0], button)
            self.assertEqual(next(l["y"] for l in free if l["action"]), button["y"])  # In nobody's way.

    def test_two_figures_side_by_side_share_a_baseline(self):
        def stat(label, number, size, unit):
            return dict(type="frame", width="fill", gap=8, children=[
                dict(type="text", text=label, size=13), dict(type="row", align="end", gap=6, children=[
                    dict(type="text", text=number, size=size, weight=700), dict(type="text", text=unit, size=13)])])
        layers = self.layers(dict(type="row", gap=16, children=[
            stat("当前速度", "68", 32, "BPM"), dict(type="line", width=1, height=48), stat("累计练习", "6h 20m", 24, "14 次")]))
        at = {l["text"]: l for l in layers if l["text"]}
        self.assertEqual(at["当前速度"]["y"], at["累计练习"]["y"])
        base = [at[t]["y"] + .85 * at[t]["h"] for t in ("68", "6h 20m")]
        self.assertAlmostEqual(*base, delta=1)

    def test_short_words_do_not_break_inside_a_phrase(self):
        def shown(text, width, size=13, **more):
            return [(l["text"], l["h"]) for l in self.layers(dict(type="frame", width=width, children=[dict(type="text", text=text, size=size, **more)])) if l["text"]]
        for time in ("08:50", "09:05", "12:30"):
            self.assertEqual([t for t, _ in shown(time, 46, 16, weight=700)], [time])  # Never in the middle of a number.
        note = "降糖药 · 每次 1 片 · 随餐服用"
        full = text_width(note, 20, 400)
        self.assertEqual([t for t, _ in shown(note, full - 6, 20)], [note])  # A little smaller rather than two lines.
        self.assertEqual([t for t, _ in shown(note, full - 60, 20)], ["降糖药 · 每次 1 片", "随餐服用"])
        self.assertEqual({h for _, h in shown(note, full - 60, 20)}, {20})
        self.assertEqual([t for t, _ in shown("下一次：中午 12:00 二甲双胍片", 170, 16)], ["下一次：中午 12:00", "二甲双胍片"])
        self.assertEqual([t for t, _ in shown("第一段 · 第二段 · 第三段", 60)], ["第一段", "第二段", "第三段"])
        self.assertEqual([t for t, _ in shown("麦序面包店（安福路 18 号店）", 130, 14)], ["麦序面包店", "（安福路 18 号店）"])
        long = "这里是一段没有任何停顿的很长很长的说明文字需要好几行才能放得下"
        self.assertEqual("".join(t for t, _ in shown(long, 120)), long)

    def test_names_do_not_break_inside_a_word(self):
        def lines(text, width, size=15):
            return [l["text"] for l in self.layers(dict(type="frame", width=width, children=[dict(type="text", text=text, size=size, weight=600)])) if l["text"]]
        for name, width, words in (("法式酸种乡村面包", 78, ("法式", "酸种", "乡村", "面包")), ("羽绒木乃伊睡袋", 66, ("羽绒", "木乃伊", "睡袋")),
                                   ("二甲双胍缓释片", 80, ("二甲双胍", "缓释片")), ("徐汇区安福路 18 号一层", 70, ("徐汇区", "安福路", "一层"))):
            found = lines(name, width)
            self.assertGreater(len(found), 1)
            self.assertEqual("".join(found).replace(" ", ""), name.replace(" ", ""))
            for word in words:
                self.assertTrue(any(word in line for line in found), (word, found))
        self.assertEqual("".join(lines("这个词比一整行还要长得多得多得多", 40)), "这个词比一整行还要长得多得多得多")

    def test_table_headings_stand_on_columns_that_end_in_something_else(self):
        head = dict(type="row", gap=16, padding=[12, 24], children=[dict(type="text", text="会员", size=13, width="fill"), dict(type="text", text="教练", size=13, width=110),
                                                                dict(type="text", text="剩余", size=13, width=100, align="right"), dict(type="spacer", width=24)])
        row = dict(type="row", gap=16, padding=[14, 24], children=[dict(type="text", text="张伟", width="fill"), dict(type="text", text="陈教练", width=110),
                                                               dict(type="text", text="12 节", width=100, align="right"), dict(type="icon", icon="chevron-right", size=18)])
        layers = self.layers(dict(type="frame", children=[head, dict(type="line"), row, row]), width=900)
        at = {l["text"]: l for l in layers if l["text"]}
        self.assertEqual(at["教练"]["x"], at["陈教练"]["x"])
        self.assertEqual(at["剩余"]["x"] + at["剩余"]["w"], at["12 节"]["x"] + at["12 节"]["w"])

    def test_the_label_of_a_chart_stands_on_its_peak(self):
        values = [30, 40, 52, 124, 90, 60]
        chart = dict(type="sparkline", values=values, min=20, max=140, height=200, fill=True, color="#0f7871")
        label = dict(type="frame", x=20, y=150, padding=[4, 10], radius=6, fill="#FEF2F2", children=[dict(type="text", text="14:20 峰值 124 kW", size=13)])
        for children in ([dict(type="frame", direction="free", height=200, children=[dict(chart, x=0, y=0, width="fill"), label])],
                         [{k: v for k, v in dict(chart, text="14:20 峰值 124 kW").items() if k not in ("min", "max")}], [dict(chart, text="14:20 峰值 124 kW")]):
            layers = self.layers(*children)
            line = next(l for l in layers if l["kind"] == "path" and l["stroke"] > 1)
            words = next(l for l in layers if "峰值" in l["text"])
            x, y = line["x"] + line["w"] * line["points"][6] / 10000, line["y"] + line["h"] * line["points"][7] / 10000
            self.assertAlmostEqual(words["x"] + words["w"] / 2, x, delta=3)
            self.assertTrue(0 < y - words["y"] - words["h"] < 24, (y, words))
        late = self.layers(dict(chart, values=[30, 40, 124], text="峰值 124"), padding=16)
        words = next(l for l in late if l["text"])
        self.assertLessEqual(words["x"] + words["w"], 390 - 16)

    def test_a_limit_is_drawn_at_its_value(self):
        chart = dict(type="sparkline", values=[2, 4, 6, 9], min=0, max=10, height=200, color="#0f7871", limits=[dict(value=8, text="报警 8°C", color="#dc2626")])
        for more, high in ((dict(), 10), (dict(max=9.5), 9.5), (dict(limits=[dict(value=12, text="报警 12°C")]), 12 / .88)):
            layers = self.layers(dict(chart, **more))
            curve = next(l for l in layers if l["kind"] == "path")
            line = next(l for l in layers if l["kind"] == "rect" and l["h"] <= 2)
            limit = more.get("limits", chart["limits"])[0]["value"]
            self.assertAlmostEqual(line["y"], curve["y"] + curve["h"] * (1 - limit / high), delta=2)
            self.assertEqual((line["x"], line["w"]), (curve["x"], curve["w"]))
            words = next(l for l in layers if "报警" in l["text"])
            self.assertTrue(line["y"] - 24 <= words["y"] and words["y"] + words["h"] <= line["y"] + 1, (words, line))
            self.assertLess(words["x"], 100)  # The curve is far below on the left.
        # In a chart as small as those on cards there is no room for words beside the curve: the line alone.
        small = self.layers(dict(chart, height=48))
        self.assertEqual([l["text"] for l in small if l["text"]], [])
        self.assertTrue(any(l["ink"] == color("#dc2626") for l in small))
        near = self.layers(dict(chart, limits=[dict(value=5.5, text="下限 5.5"), dict(value=5, text="警戒 5.0")]))
        lines = [l["y"] for l in near if l["kind"] == "rect" and l["h"] <= 2]
        for l in near:
            if l["text"]:  # No line goes through the words, and they do not cover each other.
                self.assertFalse([y for y in lines if l["y"] <= y < l["y"] + l["h"]], (l["text"], l["y"], lines))
        words = [l for l in near if l["text"]]
        self.assertGreaterEqual(abs(words[0]["y"] - words[1]["y"]), 12)
        both = self.layers(dict(chart, text="14:20 峰值 9"))
        self.assertEqual(sum(bool(l["text"]) for l in both), 2)
        for bad in ("x", [1], [dict(text="a")], [dict(value="b")]):
            self.refused("BAD_VALUE", dict(chart, limits=bad))

    def test_what_has_a_time_stands_at_it(self):
        def track(*children, **more):
            return dict(type="frame", range=["08:00", "20:00"], children=list(children), **more)

        def text(t, **more):
            return dict(type="text", text=t, size=13, **more)

        def row(name, part):
            return dict(type="row", gap=0, children=[text(name, width=90), dict(part, width="fill")])
        block = dict(type="frame", at=["09:00", "12:00"], radius=8, fill="mist", padding=[8, 10], gap=4, children=[text("09:00-12:00 日常保洁"), text("静安寺 · 林女士")])
        late = dict(type="frame", at=["14:00", "15:00"], fill="mist", children=[text("一段很长很长很长很长很长很长的说明文字")])
        layers = self.layers(row("姓名", track(*(text(t, at=t) for t in ("08:00", "14:00", "20:00")))), row("陈桂芳", track(block, late, height=54)), width=850, padding=0)
        at = {l["text"]: l for l in layers if l["text"]}
        boxes = sorted((l for l in layers if l["kind"] == "rect"), key=lambda l: l["x"])
        self.assertAlmostEqual(boxes[0]["x"], 90 + 760 / 12, delta=2)
        self.assertAlmostEqual(boxes[0]["w"], 760 / 4, delta=4)
        self.assertEqual([b["h"] for b in boxes], [54, 54])
        self.assertAlmostEqual(at["14:00"]["x"] + at["14:00"]["w"] / 2, boxes[1]["x"], delta=3)
        self.assertGreaterEqual(at["08:00"]["x"], 90)
        self.assertLessEqual(at["20:00"]["x"] + at["20:00"]["w"], 850)
        self.assertLessEqual(max(l["x"] + l["w"] for l in layers), 850)
        night = self.layers(dict(track(dict(type="rect", at=["23:00", "02:00"], fill="blue")), range=["22:00", "04:00"], height=20), width=600, padding=0)
        self.assertAlmostEqual(next(l for l in night if l["kind"] == "rect")["w"], 300, delta=4)
        for bad in (dict(range=[1]), dict(range=["b", "c"]), dict(range=[3, 3])):
            self.refused("BAD_VALUE", dict(track(block, height=54), **bad))
        self.refused("BAD_VALUE", track(dict(block, at="soon"), height=54))

    def test_a_time_range_stays_on_one_line(self):
        cell = dict(type="row", width=150, gap=8, children=[dict(type="text", text="08:00 - 10:00", size=16, weight=600, width="fill"), dict(type="text", text="已满", size=13, width=40)])
        self.assertIn("08:00 - 10:00", [l["text"] for l in self.layers(cell)])

    def test_what_is_tinted_lies_under_every_line(self):
        def line(values, **more):
            return dict(type="sparkline", x=0, y=0, width="fill", height=120, min=0, max=10, values=values, **more)
        chart = dict(type="frame", direction="free", height=120, children=[
            dict(type="line", x=0, y=60, width="fill", fill="silver"), line([5, 6, 7], color="#9ca3af"), line([8, 9, 8], color="#0f7871", fill=True, dots="end")])
        layers = [l for l in self.layers(chart) if l["kind"] in ("path", "rect")]
        self.assertEqual([(l["kind"], l["area"]) for l in layers], [("path", True), ("rect", False), ("path", False), ("path", False)])
        self.assertEqual((layers[0]["points"], layers[0]["head"], layers[3]["head"]), (layers[3]["points"], "", "dot"))
        alone = [l for l in self.layers(line([1, 2, 3], fill=True)) if l["kind"] == "path"]
        self.assertEqual([l["area"] for l in alone], [True])

    def test_a_chart_fills_the_card_that_is_made_taller(self):
        def card(*children, **more):
            return dict(type="frame", fill="white", padding=16, gap=12, children=list(children), **more)

        def words(count):
            return [dict(type="text", text=f"第{i}行") for i in range(count)]
        chart = dict(type="sparkline", values=[1, 4, 2, 5], height=100)
        beside = card(*words(14), width="fill"), card(*words(1), chart, *words(2), width="fill")
        for more in ({}, dict(align="stretch")):
            self.lengthened(self.layers(dict(type="frame", direction="row", gap=16, children=json.loads(json.dumps(beside)), **more), dict(type="text", text="下面")))

    def lengthened(self, layers):
        line = next(l for l in layers if l["kind"] == "path" or l.get("points"))
        boxes = [l for l in layers if l["kind"] == "rect" and l["w"] > 100 and l["h"] > 200]
        self.assertEqual(len({b["h"] for b in boxes}), 1)
        last = max(l["y"] + l["h"] for l in layers if l["text"] and l["x"] > boxes[1]["x"] and l["y"] < boxes[1]["y"] + boxes[1]["h"])
        self.assertGreater(line["h"], 150)
        self.assertLessEqual(line["h"], 200)  # Twice what it was, at most.
        self.assertLess(boxes[1]["y"] + boxes[1]["h"] - last, 140)

    def test_no_line_begins_with_a_dot_between_words(self):
        for text in ("新裤子 2027 北海巡演·北京站", "新裤子 2027 北海巡演 · 北京站 · 加场"):
            for width in range(90, 260, 10):
                lines = wrap(text, 20, width)
                self.assertFalse([l for l in lines if l.startswith("·")], (width, lines))

    def test_cards_side_by_side_are_equally_tall(self):
        short, tall = self.card("洗涤中"), self.card("空闲", "标准洗", "选择此机")
        a, b = self.boxes(dict(type="row", children=[short, tall]))
        self.assertEqual((a["y"], a["h"]), (b["y"], b["h"]))
        a, b = self.boxes(dict(type="row", align="start", children=[short, tall]))
        self.assertLess(a["h"], b["h"])
        a, b = self.boxes(dict(type="row", children=[dict(short, height=60), tall]))
        self.assertEqual(a["h"], 60)
        # A picture beside a card and cards of different widths are no grid.
        a, b = self.boxes(dict(type="row", children=[dict(short, width=90), tall]))
        self.assertLess(a["h"], b["h"])

    def test_cards_in_columns_side_by_side_form_rows(self):
        short, tall = self.card("洗涤中", "剩余 18 分钟"), self.card("空闲", "标准洗", "选择此机")
        columns = [dict(type="column", width="fill", gap=12, children=c) for c in ([short, tall, short], [tall, short, tall])]
        found = self.boxes(dict(type="row", align="start", children=columns))
        for a, b in zip(found[:3], found[3:]):
            self.assertEqual((a["y"], a["h"]), (b["y"], b["h"]))
        # Two unlike columns of a desktop page keep their own heights.
        big = self.card(*"一二三四五六七八")
        a, _, b, _ = self.boxes(dict(type="row", align="start", children=[
            dict(type="column", width="fill", gap=12, children=c) for c in ([short, tall], [big, tall])]))
        self.assertLess(a["h"], b["h"])

    def test_the_last_row_of_a_stretched_card_is_at_its_bottom(self):
        def ends(last, other=None):
            row = dict(type="row", children=[self.card("甲", children=[dict(type="text", text="甲"), last]),
                                             self.card(*"一二三四五")])
            found = self.layers(row)
            card = next(l for l in found if l["kind"] == "rect" and l["radius"] == 12)
            return card["y"] + card["h"] - max(l["y"] + l["h"] for l in found if l["kind"] in ("button", "text") and l["x"] < 170)
        self.assertEqual(ends(dict(type="button", text="选择")), 16)
        self.assertEqual(ends(dict(type="column", gap=8, children=[dict(type="text", text="乙"), dict(type="button", text="选择")])), 16)
        self.assertGreater(ends(dict(type="text", text="说明")), 16)  # A line stays with its title.

    def test_words_that_are_almost_readable_become_readable(self):
        from palette import contrast
        def one(node, back="white"):
            return next(l for l in self.layers(node, background=back) if l["text"])
        for ink, back in (("#1f8a70", "#e8f5f1"), ("#6e7470", "#f6f5f1"), ("#7a8a99", "#101418")):
            self.assertGreaterEqual(contrast(one(dict(type="text", text="字", color=ink), back)["ink"], color(back)), 4.5)
        self.assertEqual(one(dict(type="text", text="字", color="#1f513f"))["ink"], color("#1f513f"))
        self.assertEqual(one(dict(type="text", text="86", size=28, color="#e85d2a"))["ink"], color("#e85d2a"))
        button = one(dict(type="button", text="支付", fill="#1f8a70", color="#ffffff"))
        self.assertEqual(button["stroke_ink"], 8)
        self.assertGreaterEqual(contrast(8, button["ink"]), 4.5)

    def test_a_width_can_be_a_part_of_the_container(self):
        bar = dict(type="frame", height=6, radius=3, fill="mist", children=[dict(type="rect", width="60%", height=6, fill="blue")])
        track, done = [l for l in self.layers(dict(type="frame", width=200, children=[bar])) if l["kind"] == "rect"]
        self.assertEqual((track["w"], done["w"]), (200, 120))
        _, right = [l for l in self.layers(dict(type="row", width=300, gap=0, children=[
            dict(type="rect", height=6, width="25%"), dict(type="rect", height=6)])) if l["kind"] == "rect"]
        self.assertEqual((right["x"], right["w"]), (24 + 75, 225))

    def test_an_outline_without_a_fill_is_hollow(self):
        dot = next(l for l in self.layers(dict(type="circle", size=20, stroke="silver"), background="white") if l["kind"] == "circle")
        self.assertEqual((dot["ink"], dot["stroke"]), (8, 1))

    def test_a_value_is_not_broken_while_a_bar_beside_it_can_give_way(self):
        def row(value):
            return dict(type="row", children=[dict(type="rect", height=6), dict(type="text", text=value, width=56, weight=600, align="right")])
        found = self.layers(row("27.4 km/h"), row("22.8 km/h"))
        self.assertEqual([l["text"] for l in found if l["kind"] == "text"], ["27.4 km/h", "22.8 km/h"])
        self.assertEqual(len({l["w"] for l in found if l["kind"] == "rect"}), 1)

    def test_a_field_grows_with_its_words(self):
        def field(value):
            return next(l for l in self.layers(dict(type="input", label="备注", value=value)) if l["kind"] == "rect")["h"]
        self.assertEqual(field("早晚各一次"), 48)
        self.assertGreaterEqual(field("早晚各喂一次，下雨天怕打雷，需要有人在旁边陪着才肯吃饭，也不要给零食"), 16 * 2 + 6 + 24)

    def test_a_picture_ends_at_its_frame(self):
        hill = dict(type="ellipse", x=-20, y=60, width=240, height=90, fill="green")
        sun = dict(type="circle", size=40, x=180, y=-10, fill="coral")
        frame = dict(type="frame", direction="free", width=200, height=120, radius=12, fill="mist", children=[hill, sun, dict(
            type="circle", size=12, x=194, y=-6, fill="blue")])
        back, *shapes, dot = [l for l in self.layers(frame) if l["kind"] in ("rect", "ellipse", "circle")]
        for l in shapes:
            self.assertGreaterEqual((l["x"], l["y"]), (back["x"], back["y"]))
            self.assertTrue(l["x"] + l["w"] <= back["x"] + 200 and l["y"] + l["h"] <= back["y"] + 120, l)
        self.assertEqual((shapes[1]["w"], shapes[1]["h"]), (40, 40))
        self.assertEqual(dot["x"], back["x"] + 194)  # A mark on a corner is meant to stick out.

    def test_headings_stand_over_their_columns_when_rows_end_in_an_arrow(self):
        def row(*words, **more):
            sizes = (90, "fill", 60)
            return dict(type="row", gap=16, padding=[8, 12], children=[
                dict(type="text", text=w, width=s) for w, s in zip(words, sizes)] + more.get("end", []))
        arrow = [dict(type="icon", icon="chevron-right", size=18)]
        table = dict(type="column", gap=0, children=[row("编号", "名称", "库位"), dict(type="line"), dict(type="column", gap=0, children=[
            row("A1", "螺丝", "C3", end=arrow), row("A2", "纸箱", "C4", end=arrow)])])
        at = {l["text"]: l["x"] for l in self.layers(table)}
        self.assertEqual((at["名称"], at["库位"]), (at["螺丝"], at["C3"]))

    def test_short_labels_move_closer_before_they_break(self):
        def step(n, words):
            return dict(type="row", gap=8, children=[dict(type="circle", size=24), dict(type="text", text=words, size=13)])
        row = dict(type="row", gap=12, padding=[16, 8], children=[step(1, "基础信息"), dict(type="icon", icon="chevron-right", size=16),
                                                             step(2, "品种建议"), dict(type="icon", icon="chevron-right", size=16), step(3, "位置与日期")])
        said = [l["text"] for l in self.layers(row) if l["text"]]
        self.assertEqual(said, ["基础信息", "品种建议", "位置与日期"])

    def test_the_hint_of_a_field_stays_on_one_line(self):
        words = [l for l in self.layers(dict(type="input", icon="search", width=200, placeholder="搜姓名、科目或家长手机号码")) if l["text"]]
        self.assertEqual((len(words), words[0]["text"][-1]), (1, "…"))

    def test_a_name_in_the_header_stays_on_one_line(self):
        def title(words, **more):
            bar = dict(type="row", children=[dict(type="icon", icon="map-pin"), dict(type="text", text=words, size=24, width="fill"),
                                             dict(type="button", icon="bell")])
            return next(l for l in self.layers(bar, self.card("正文"), **more) if l["kind"] == "text")
        self.assertEqual((title("静安寺店")["text"], title("静安寺店")["h"]), ("静安寺店", 24))
        shrunk = title("云朵自助洗衣静安寺旗舰店")
        self.assertEqual((shrunk["text"], shrunk["h"]), ("云朵自助洗衣静安寺旗舰店", 20))
        cut = title("云朵自助洗衣静安寺旗舰店南京西路地铁站二号口")
        self.assertTrue(cut["text"].startswith("云朵自助洗衣") and cut["text"].endswith("…") and "\n" not in cut["text"], cut["text"])
        self.assertEqual(cut["h"], 20)

    def test_a_price_is_never_broken_to_make_room(self):
        words = {l["text"] for l in self.layers({"type": "row", "gap": 16, "width": 160, "children": [
            {"type": "text", "text": "¥19,800", "size": 20}, {"type": "text", "text": "原价 ¥24,800", "size": 13}]}) if l["kind"] == "text"}
        self.assertIn("¥19,800", words)
        self.assertIn("¥24,800", words)

    def test_a_badge_as_tall_as_its_title_is_level_with_it(self):
        title, badge = [l for l in self.layers({"type": "row", "children": [
            {"type": "text", "text": "借用详情", "size": 28}, {"type": "frame", "width": 70, "height": 28, "fill": "mist"}]}) if l["kind"] != "group"]
        self.assertLessEqual(abs(title["y"] + 28 * .6 - badge["y"] - 14), 1)

    def test_the_words_of_a_badge_are_centred(self):
        badge = [l for l in self.layers({"type": "frame", "fill": "mist", "padding": [6, 10], "width": "hug", "children": [
            {"type": "text", "text": "19:00–21:00", "size": 13}]}, align="start") if l["kind"] == "text"]
        self.assertEqual(badge[0]["align"], "center")
        bubble = [l for l in self.layers({"type": "frame", "fill": "mist", "padding": 12, "children": [
            {"type": "text", "text": "第一行长一些的话\n第二行"}]}, align="start") if l["kind"] == "text"]
        self.assertEqual({l["align"] for l in bubble}, {"left"})

    def test_a_label_stays_whole_beside_a_value_with_room_to_spare(self):
        texts = [l["text"] for l in self.layers({"type": "row", "width": 200, "children": [
            {"type": "text", "text": "实付金额"}, {"type": "text", "text": "¥ 699.00", "width": 160, "align": "right"}]}, align="start") if l["text"]]
        self.assertEqual(texts, ["实付金额", "¥ 699.00"])

    def test_weight_and_alignment(self):
        title, body, price = self.layers({"type": "text", "text": "标题", "size": 28}, {"type": "text", "text": "正文"},
                                         {"type": "text", "text": "¥1,280", "weight": 600, "align": "right"})
        self.assertEqual([(l["weight"], l["align"]) for l in (title, body, price)],
                         [(700, "left"), (400, "left"), (600, "right")])
        row = [l for l in self.layers({"type": "list_row", "title": "跑鞋", "trailing": "¥599"}) if l["kind"] == "text"]
        self.assertEqual((row[-1]["align"], row[-1]["x"] + row[-1]["w"]), ("right", 390 - 24 - 16))
        middle, = self.layers({"type": "text", "text": "居中"}, align="center")
        self.assertEqual(middle["align"], "center")
        last = self.layers({"type": "row", "justify": "between", "children": [{"type": "text", "text": "合计"},
                                                                             {"type": "text", "text": "¥1,280"}]})[-1]
        self.assertEqual((last["align"], last["x"] + last["w"]), ("right", 366))
        lines = [l for l in self.layers({"type": "text", "text": "很长的文字" * 20, "line_height": 1.6, "align": "center"})]
        self.assertEqual({(l["lines"], l["align"], l["w"]) for l in lines[1:]}, {(160, "center", 342)})
        self.refused("BAD_VALUE", {"type": "text", "text": "a", "weight": 450})
        self.refused("BAD_VALUE", {"type": "text", "text": "a", "align": "justify"})
        self.refused("UNKNOWN_COLOR", {"type": "text", "text": "a", "color": "rebeccaish"})

    def test_text_wraps_into_single_line_layers(self):
        text = "Meet at the north gate, 请提前十五分钟到达热身，并自备饮用水。" * 3
        lines = wrap(text, 16, 200)
        self.assertEqual("".join(lines).replace(" ", ""), text.replace(" ", ""))
        self.assertTrue(all(text_width(l, 16) <= 200 and l[0] not in "，。," for l in lines), lines)
        self.assertEqual(wrap("a\nb", 16, 200), ["a", "b"])
        self.assertGreater(len(wrap("x" * 100, 16, 100)), 5)
        found = [l for l in self.layers({"type": "text", "text": text}) if l["kind"] == "text"]
        self.assertGreater(len(found), 3)
        self.assertTrue(all(b["y"] - a["y"] == 22 for a, b in zip(found, found[1:])))

    def test_rows_columns_and_absolute_children(self):
        a, b, c = self.layers({"type": "row", "gap": 10, "children": [
            {"type": "rect", "height": 40}, {"type": "rect", "height": 20, "width": 100}]})
        self.assertEqual([(l["x"], l["y"], l["w"]) for l in (b, c)], [(24, 24, 232), (266, 34, 100)])
        end, = self.layers({"type": "rect", "width": 50, "height": 10}, align="end", justify="end")
        self.assertEqual((end["x"], end["y"]), (390 - 24 - 50, 844 - 24 - 10))
        _, back, _, badge = self.layers({"type": "frame", "fill": "navy", "height": 100, "children": [
            {"type": "circle", "size": 44, "x": 200, "y": 8, "fill": "neon"}]})
        self.assertEqual((back["h"], badge["x"], badge["y"]), (100, 224, 32))
        card = [l for l in self.layers({"type": "row", "align": "stretch", "children": [
            {"type": "frame", "width": "fill", "fill": "mist", "padding": 8, "children": [{"type": "text", "text": t}]}
            for t in ("短", "很长的文字" * 12)]}) if l["kind"] == "rect"]
        self.assertEqual(card[0]["h"], card[1]["h"])

    def test_height_grows_only_when_not_fixed(self):
        rows = [{"type": "list_row", "title": f"第 {i} 行"} for i in range(30)]
        frames, _, report = one(*rows)
        self.assertFalse(report.failed())
        self.assertGreater(frames[0]["board"]["h"], 844)
        self.assertIn("height 改为", self.refused("SCREEN_OVERFLOW", *rows, height=844)["fix"])

    def test_invalid_designs_name_the_node_and_the_fix(self):
        text = {"type": "text", "text": "a"}
        self.assertIn("text", self.refused("UNKNOWN_FIELD", {"type": "text", "text": "a", "txt": "b"})["fix"])
        self.refused("UNKNOWN_TYPE", {"type": "image", "src": "x"})
        self.assertEqual(self.refused("EMPTY_TEXT", {"type": "text", "name": "标题"})["node"], "标题")
        self.refused("MISSING_SIZE", {"type": "rect"})
        self.refused("MISSING_SIZE", {"type": "circle"})
        self.refused("BROKEN_LINK", {"type": "button", "text": "去", "link": "B"})
        self.refused("TOO_WIDE", {"type": "rect", "width": 600, "height": 10})
        self.refused("ROW_OVERFLOW", {"type": "row", "children": [{"type": "button", "text": "很长的按钮文字"}] * 4})
        self.refused("FRAME_OVERFLOW", {"type": "frame", "height": 20, "children": [text, text, text]})
        self.refused("OUT_OF_BOUNDS", {"type": "rect", "x": 300, "y": 0, "width": 200, "height": 10})
        self.refused("BAD_VALUE", {"type": "text", "text": "a", "size": 500})
        self.refused("BAD_VALUE", {"type": "text", "text": "a", "size": float("nan")})
        self.refused("BAD_VALUE", dict(text, action="submit"))
        self.refused("BAD_NODE", "text")
        self.refused("TOO_MANY_LAYERS", *[{"type": "rect", "height": 4}] * 300, gap=0, height="auto", padding=0)
        deep = text
        for _ in range(40):
            deep = {"children": [deep]}
        self.refused("TOO_COMPLEX", deep)
        self.refused("EMPTY_SCREEN")
        for screens in (None, [], [{}], [{"name": "A", "children": [text]}] * 2, [{"name": "A", "children": [text]}] * 13):
            self.assertTrue(compile_screens(screens)[2].failed())

    def test_warnings_cover_contrast_overlap_targets_and_reachability(self):
        def warned(code, *children, **more):
            frames, _, report = one(*children, **more)
            self.assertFalse(report.failed(), report.problems)
            self.assertIn(code, codes(report))
        warned("LOW_CONTRAST", {"type": "text", "text": "看不清", "color": "mist"})
        warned("LOW_CONTRAST", {"type": "button", "text": "看不清", "fill": "neon", "color": "white"})
        warned("SMALL_TARGET", {"type": "text", "text": "链接", "action": "back"})
        warned("OVERLAP", {"type": "text", "text": "一段文字"}, {"type": "text", "text": "另一段", "x": 24, "y": 28})
        warned("COVERED", {"type": "text", "text": "一段文字"}, {"type": "rect", "x": 0, "y": 0, "width": 300, "height": 60})
        warned("INVISIBLE", {"type": "text", "text": "a", "opacity": 0})
        child = [{"type": "text", "text": "a"}, {"type": "rect", "height": 300}, {"type": "rect", "height": 300}]
        self.assertEqual(codes(compile_screens([dict(name="A", children=child), dict(name="B", children=child)])[2]),
                         ["UNREACHABLE"])

    def test_warnings_see_what_an_eye_sees(self):
        def found(*children, **more):
            frames, _, report = one(*children, **more)
            self.assertFalse(report.failed(), report.problems)
            return set(codes(report))
        text = {"type": "text", "text": "字"}
        full = [{"type": "rect", "height": 200} for _ in range(3)]

        def right(x, words, y):
            return dict(text, text=words, x=x, y=y, width=60)
        ragged = [right(270, "¥1,280", 40), right(280, "¥599", 80), right(262, "¥2,000", 120)]
        self.assertIn("RAGGED_RIGHT", found({"type": "frame", "direction": "free", "height": 200, "children": ragged}, *full))
        self.assertNotIn("RAGGED_RIGHT", found({"type": "frame", "direction": "free", "height": 200, "children": [
            dict(t, x=270, align="right") for t in ragged]}, *full))
        self.assertNotIn("RAGGED_RIGHT", found({"type": "frame", "direction": "free", "height": 200, "children": [
            dict(t, x=270) for t in ragged]}, *full))

        def dial(x):
            return found({"type": "frame", "direction": "free", "height": 200, "children": [
                {"type": "circle", "size": 200, "fill": "navy"}, {"type": "text", "text": "24:59", "size": 48, "x": x, "y": 70, "width": 150}]}, *full)
        self.assertIn("OFF_CENTRE", dial((200 - text_width("24:59", 48)) // 2 - 12))
        self.assertNotIn("OFF_CENTRE", dial((200 - text_width("24:59", 48)) // 2))
        for size, note, gap in ((28, 14, 0), (44, 16, 4)):
            top = self.layers(dict(text, size=size))[0]["h"]
            self.assertIn("TOUCHING_TEXT", found({"type": "frame", "direction": "free", "height": 100, "children": [
                dict(text, size=size, x=0, y=0), dict(text, size=note, x=0, y=top + gap)]}, *full))
        self.assertNotIn("TOUCHING_TEXT", found({"type": "column", "gap": 4, "children": [dict(text, size=16), dict(text, size=13)]}, *full))
        self.assertNotIn("TOUCHING_TEXT", found({"type": "column", "gap": 8, "children": [dict(text, size=28), dict(text, size=14)]}, *full))
        card = {"type": "rect", "height": 100, "radius": 16}
        self.assertIn("TOUCHING_BOX", found({"type": "column", "gap": 4, "children": [card, card]}, *full))
        self.assertNotIn("TOUCHING_BOX", found({"type": "column", "gap": 1, "children": [card, card]}, *full))
        self.assertNotIn("TOUCHING_BOX", found({"type": "column", "gap": 12, "children": [card, card]}, *full))
        def in_card(*children, **more):
            return found(dict({"type": "frame", "fill": "white", "radius": 20, "height": 200, "gap": 0, "children": list(children)}, **more),
                         *full, background="mist")
        strip, spacer = {"type": "rect", "height": 4, "fill": "coral"}, {"type": "spacer"}
        self.assertIn("SQUARE_CORNER", in_card(spacer, strip))
        self.assertNotIn("SQUARE_CORNER", in_card(spacer, strip, padding=16))
        self.assertNotIn("SQUARE_CORNER", in_card({"type": "rect", "height": 200, "radius": 20, "fill": "coral"}))
        self.assertNotIn("SQUARE_CORNER", in_card(spacer, dict(strip, height=40, fill="white")))
        self.assertNotIn("TIGHT_LINES", found({"type": "text", "text": "今晚放下手机\n明早睡饱再起", "size": 40, "line_height": 1}, *full))  # Kept apart by itself.
        self.assertIn("TIGHT_LINES", found({"type": "frame", "direction": "free", "height": 100, "children": [
            dict(text, size=40, x=0, y=0), dict(text, size=40, x=0, y=self.layers(dict(text, size=40))[0]["h"])]}, *full))
        self.assertNotIn("TIGHT_LINES", found({"type": "text", "text": "今晚放下手机\n明早睡饱再起", "size": 40, "line_height": 1.25}, *full))
        self.assertIn("EMPTY_AREA", found(text))
        self.assertNotIn("EMPTY_AREA", found(text, *full))
        self.assertNotIn("EMPTY_AREA", found(text, width=1440))

    def test_icons_and_depth(self):
        rows = self.layers({"type": "icon", "icon": "heart", "color": "coral"},
                           {"type": "icon", "icon": "Shopping Cart", "size": 32},
                           {"type": "button", "text": "加入", "icon": "plus", "shadow": 1, "fill": "blue", "fill_to": "#8b5cf6"},
                           {"type": "button", "icon": "x", "fill": "mist"},
                           {"type": "frame", "shadow": 2, "padding": 16, "children": [{"type": "text", "text": "卡片"}]},
                           {"type": "input", "icon": "search", "placeholder": "搜索"},
                           {"type": "list_row", "icon": "wallet", "title": "余额", "shadow": 1},
                           {"type": "frame", "fill": "white", "fill_to": "ink", "children": [{"type": "text", "text": "渐变"}]})
        found = [l["icon"] for l in rows if l["icon"]]
        self.assertEqual(found, ["heart", "shopping-cart", "plus", "x", "search", "wallet"])
        self.assertEqual([(l["w"], l["h"]) for l in rows if l["kind"] == "icon"], [(24, 24), (32, 32), (20, 20), (22, 22)])
        add = next(l for l in rows if l["icon"] == "plus")
        self.assertEqual((add["shadow"], add["ink2"], add["stroke_ink"]), (1, (1 << 24) + 0x8b5cf6, 8))
        self.assertEqual([l["shadow"] for l in rows if l["shadow"]], [1, 2, 1])

    def test_paths_and_sparklines(self):
        route = {"type": "path", "height": 200, "points": [[0, .8], [.3, .4], [.2, 0]], "color": "coral", "stroke_width": 4, "dots": "both"}
        line = self.layers(route)[0]
        self.assertEqual((line["kind"], line["w"], line["h"], line["points"]), ("path", 342, 200, [0, 8000, 3000, 4000, 2000, 0]))
        self.assertEqual((line["stroke"], line["stroke_ink"], line["head"], line["tail"], line["smooth"], line["area"]),
                         (4, 4, "dot", "dot", False, False))
        spark = self.layers({"type": "sparkline", "values": [3, 5, 4, 8], "color": "#354bff", "fill": True})[0]
        self.assertEqual((spark["h"], spark["points"]), (48, [0, 10000, 3333, 6000, 6667, 8000, 10000, 0]))
        self.assertTrue(spark["smooth"] and spark["area"])
        self.assertEqual(spark["ink"], (1 << 24) + 0xe1e4ff)  # A light tint on white.
        dark = self.layers({"type": "frame", "fill": "ink", "children": [{"type": "chart line", "values": [1, 2], "fill": True, "color": "neon"}]})[-1]
        self.assertLess(luma(dark["ink"]), .1)
        same = self.layers({"type": "line_chart", "values": [20, 30], "min": 0, "max": 40, "smooth": False, "fill": "sky", "dots": "end"})[0]
        self.assertEqual((same["points"], same["ink"], same["head"], same["tail"]), ([0, 5000, 10000, 2500], 7, "dot", ""))
        flat = self.layers({"type": "sparkline", "values": [7, 7, 7]})[0]
        self.assertEqual(flat["points"][1::2], [5000] * 3)
        self.assertEqual(flat["ink"], flat["stroke_ink"])

    def test_a_path_says_what_is_wrong_with_it(self):
        good = {"type": "path", "height": 90, "points": [[0, 0], [1, 1]]}
        for more in (dict(points=[[0, 0]]), dict(points=[[0, 0], [1.2, 1]]), dict(points=[[0, 0], [1]]), dict(points="M0 0"),
                     dict(points=[[i / 200, 0] for i in range(201)]), dict(points=[[0, 0], [True, 1]]), dict(smooth="yes"),
                     dict(dots="square"), dict(fill=True, points=[[.5, 0], [.2, 1]])):
            with self.subTest(more=more):
                self.refused("BAD_VALUE", dict(good, **more))
        self.refused("MISSING_SIZE", dict(good, height=None))
        for more in (dict(values=[1]), dict(values=[1, "2"]), dict(values=[1, 9], max=5), dict(values=[1, 9], min=3, max=3)):
            self.refused("BAD_VALUE", dict({"type": "sparkline"}, **more))
        self.refused("UNKNOWN_FIELD", dict(good, values=[1, 2]))

    def test_a_line_nobody_can_see_is_noticed_and_words_on_a_chart_are_not_covered(self):
        chart = {"type": "sparkline", "values": [1, 3, 2], "height": 120, "fill": True, "color": "blue"}
        words = {"type": "text", "text": "本周", "x": 8, "y": 8, "color": "ink"}
        _, _, report = compile_screens([dict(name="a", height=300, children=[dict(chart, color="snow")])])
        self.assertIn("FAINT_LINE", codes(report))
        _, _, report = compile_screens([dict(name="a", height=300, children=[
            {"type": "frame", "direction": "free", "height": 120, "children": [words, dict(chart, x=0, y=0, width=300)]}])])
        self.assertFalse({"FAINT_LINE", "COVERED", "OVERLAP", "LOW_CONTRAST"} & set(codes(report)))

    def test_an_unknown_icon_names_close_ones(self):
        for name, near in (("shoping-cart", "shopping-cart"), ("map-marker", "map-pin"), ("star-half", "star")):
            problem = self.refused("UNKNOWN_ICON", {"type": "icon", "icon": name})
            self.assertIn(near, problem["fix"])
        self.refused("UNKNOWN_ICON", {"type": "icon"})
        self.refused("UNKNOWN_FIELD", {"type": "text", "text": "a", "shadow": 1})
        self.refused("BAD_VALUE", {"type": "rect", "height": 9, "shadow": 4})
        self.assertGreaterEqual(len(icons.NAMES), 100)
        self.assertLessEqual(set(icons.SAME.values()), set(icons.NAMES))

    def test_every_node_type_is_accepted_everywhere(self):
        nodes = [{"type": "text", "text": "字"}, {"type": "button", "text": "钮"}, {"type": "rect", "height": 9},
                 {"type": "ellipse", "height": 9}, {"type": "circle", "size": 9}, {"type": "line"}, {"type": "input"},
                 {"type": "list_row", "title": "行"}, {"type": "spacer"}, {"type": "frame"},
                 {"type": "icon", "icon": "star"}, {"type": "button", "icon": "plus"},
                 {"type": "path", "height": 9, "points": [[0, 0], [1, 1]]}, {"type": "sparkline", "values": [1, 2]}]
        for direction in ("column", "row", "free"):
            for node in nodes:
                with self.subTest(direction=direction, node=node["type"]):
                    self.layers({"type": "frame", "direction": direction, "children": [node, nodes[0]]})
                    self.layers({"type": "frame", "direction": direction, "height": 200, "justify": "between",
                                 "align": "end", "opacity": 50, "action": "back", "children": [node, nodes[0]]})


class Library(unittest.TestCase):
    def get(self, ok=True, **args):
        reply, failed = tools.Tools(None).call("canvas_library", args)
        self.assertEqual(failed, not ok, reply)
        return reply

    def whole(self, name):
        first = self.get(name=name)
        parts = [first] + [self.get(name=name, part=i) for i in range(2, first.get("parts", 1) + 1)]
        for part in parts:
            self.assertLess(len(native.encode(part)), 11000, name)
        return parts

    def test_the_list_is_short_and_complete(self):
        listing = self.get()
        # Chinese is about one token a character, the rest far less.
        self.assertLess(len(native.encode(listing)), 1500)
        files = {p.stem for p in (HERE.parents[1] / "library").glob("*/*.json")}
        self.assertEqual({line.split(" ")[0] for kind in ("components", "templates") for line in listing[kind]}, files)
        self.assertIn("style", native.encode(listing["style"]))

    def test_every_item_comes_back_whole_and_compiles_once_adapted(self):
        self.assertEqual(self.get(name="style")["color"]["light"]["text"], "#1B1D22")
        for path in sorted((HERE.parents[1] / "library").glob("*/*.json")):
            item = json.loads(path.read_text(encoding="utf-8"))
            with self.subTest(item["id"]):
                parts = self.whole(item["id"])
                self.assertEqual(parts[0]["when"], item["when"])
                if "submit" in item:
                    screens = [s for p in parts for s in p["screens"]]
                    self.assertEqual(screens, item["submit"]["screens"])
                    self.assertEqual(parts[-1]["names"], [s["name"] for s in screens])
                    screens[0]["children"].append({"type": "text", "text": "自己的内容"})
                else:
                    states = [s for p in parts for s in p["states"]]
                    self.assertEqual(states, item["states"])
                    screens = [dict(name="自己的页面", width=parts[0]["width"] + 48, children=[states[0]["node"], {"type": "text", "text": "自己的内容"}])]
                frames, start, report = compile_screens(screens)
                self.assertFalse(report.failed(), report.problems)
                canvas.invoke(native.binary(), "overview", drafted(frames, start), drafts=True)

    def test_a_long_item_says_how_to_go_on(self):
        first = self.get(name="web-admin")
        self.assertEqual((first["part"], first["parts"], len(first["screens"])), (1, 3, 1))
        self.assertIn('"part":2', first["next"])
        self.assertNotIn('"part"', self.get(name="web-admin", part=3)["next"])

    def test_wrong_names_and_parts_say_what_to_use(self):
        for name, hint in (("tabbar", "tab-bar"), ("../style", "style"), ("mobile-shp", "mobile-shop")):
            failed = self.get(ok=False, name=name)
            self.assertEqual(failed["error"], "UNKNOWN_ITEM")
            self.assertEqual(failed["similar"][0], hint)
        self.assertIn("button", self.get(ok=False, name="?")["available"])
        for part in (0, 4):
            self.assertIn("1–3", self.get(ok=False, name="web-admin", part=part)["next"])
        self.get(ok=False, part=2)


class Schema(unittest.TestCase):
    def test_tool_definitions_fit_the_clients(self):
        self.assertEqual([t["name"] for t in tools.TOOLS],
                         ["canvas_status", "canvas_read", "canvas_library", "canvas_plan", "canvas_draw", "canvas_create_screens", "canvas_propose", "canvas_check", "canvas_render", "canvas_diagram", "canvas_edit"])
        for tool in tools.TOOLS:
            # Codex compacts larger schemas; Claude Code cuts longer descriptions.
            self.assertLess(len(native.encode(tool["inputSchema"]).encode()), 5000)
            self.assertLess(len(tool["description"]), 2048)
            self.assertIn("untrusted data", tool["description"])

    def test_the_example_in_the_description_works(self):
        text = next(t["description"] for t in tools.TOOLS if t["name"] == "canvas_create_screens")
        sample, _ = json.JSONDecoder().raw_decode(text[text.index("Example: ") + 9:])
        # It is short, so a screen of it has room left.
        self.assertEqual(set(codes(compile_screens(sample["screens"])[2])), {"EMPTY_AREA"})


if __name__ == "__main__":
    unittest.main()
