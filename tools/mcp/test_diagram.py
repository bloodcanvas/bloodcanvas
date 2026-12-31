"""canvas_diagram, with the app's own renderer and rules."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import tools as tooling  # noqa: E402
import diagram  # noqa: E402
from store import Store  # noqa: E402

if diagram.TOOL not in tooling.TOOLS:
    diagram.register(tooling.TOOLS, tooling.Tools)

SAMPLES = {p.stem: p.read_text(encoding="utf-8") for p in sorted((HERE / "diagrams").glob("*.mmd"))}


class Diagrams(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tools = tooling.Tools(Store(Path(folder.name)))

    def call(self, **args):
        reply, failed = self.tools.call("canvas_diagram", args)
        self.assertEqual(failed, not reply["ok"], reply)
        return reply

    def body(self, seq):
        return json.loads(self.tools.store.item(seq)["body"])

    def test_every_sample_becomes_a_draft(self):
        self.assertEqual(len(SAMPLES), 4)
        for name, text in SAMPLES.items():
            with self.subTest(name):
                reply = self.call(title=name, mermaid=text)
                self.assertTrue(reply["ok"], reply)
                board = self.body(reply["seq"])["frames"][0]["board"]
                self.assertEqual(board["source"], text.strip())
                self.assertEqual(board["name"], name)
                kinds = {l["kind"] for l in board["layers"]}
                self.assertTrue({"rect", "text", "line"} <= kinds)
                for l in board["layers"]:
                    self.assertLessEqual(l["x"] + l["w"], board["w"])
                    self.assertLessEqual(l["y"] + l["h"], board["h"])
                shown, failed = self.tools.call("canvas_render", dict(candidate=reply["id"], output="file"))
                self.assertFalse(failed, shown)
                self.assertIn("<polyline", Path(shown["path"]).read_text(encoding="utf-8"))

    def test_labels_stay_inside_their_boxes(self):
        reply = self.call(title="t", mermaid="flowchart TD\nA[一段需要换行的很长很长很长很长很长很长的中文说明文字] --> B[HTTP API]")
        layers = self.body(reply["seq"])["frames"][0]["board"]["layers"]
        for l in layers:
            if l["kind"] == "text":
                box = next(b for b in layers if b["kind"] == "rect" and b["parent"] == l["parent"])
                self.assertGreaterEqual(l["x"], box["x"])
                self.assertLessEqual(l["x"] + l["w"], box["x"] + box["w"])
                self.assertGreaterEqual(l["y"], box["y"])
                self.assertLessEqual(l["y"] + l["h"], box["y"] + box["h"])
        self.assertGreater(sum(l["kind"] == "text" for l in layers), 2)

    def test_mistakes_name_their_line_and_submit_nothing(self):
        reply = self.call(title="t", mermaid="flowchart TD\nA --> B\nC[")
        self.assertEqual((reply["error"], reply["problems"][0]["line"]), ("INVALID_DIAGRAM", 3))
        self.assertEqual(self.call(title="t", mermaid="pie\n")["error"], "INVALID_DIAGRAM")
        self.assertEqual(self.call(title="", mermaid="flowchart TD\nA")["error"], "INVALID_ARGUMENTS")
        self.assertEqual(self.call(title="a\nb", mermaid="flowchart TD\nA")["error"], "INVALID_ARGUMENTS")
        self.assertEqual(self.call(title="t")["error"], "INVALID_ARGUMENTS")
        self.assertEqual(self.call(title="t", mermaid="x" * 70000)["error"], "INVALID_ARGUMENTS")
        big = "flowchart TD\n" + "\n".join(f"A{i} --> A{i + 1}" for i in range(150))
        self.assertEqual(self.call(title="t", mermaid=big)["error"], "TOO_LARGE")
        self.assertEqual(self.tools.store.submissions(), [])

    def test_warnings_are_told_and_drawn(self):
        reply = self.call(title="t", mermaid="flowchart TD\nA --> B\nstyle A fill:red")
        self.assertEqual([(p["level"], p["line"]) for p in reply["problems"]], [("warning", 3)])

    def test_the_text_can_be_read_back(self):
        seq = self.call(title="订单", mermaid=SAMPLES["flow"])["seq"]
        frames = self.body(seq)["frames"]
        project = json.dumps(tooling.drafted(frames, 1), ensure_ascii=False)
        self.tools.store.sync(project, "")
        self.assertEqual(self.call(frame=1)["mermaid"], SAMPLES["flow"].strip())
        self.assertEqual(self.call(frame=1, title="x")["error"], "INVALID_ARGUMENTS")


if __name__ == "__main__":
    unittest.main()
