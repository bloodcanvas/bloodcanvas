"""End-to-end tests, including the native Blood bridge, with disposable documents."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SAMPLE = HERE.parents[1] / "examples/night-run.json"


def store(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


class CLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.path = self.root / "project.canvas.json"
        self.data = json.loads(SAMPLE.read_text(encoding="utf-8"))
        self.board = next(f["board"] for f in self.data["frames"] if f["id"] == 1)
        self.board["layers"][0].update(hidden=True, text="PRIVATE-LAYER")
        self.data["notes"] = [{"text": "PRIVATE-NOTE"}]
        self.data["comments"] = [dict(id="r", text="PRIVATE-REVIEW", frame=1, node=1, x=0, y=0)]
        self.data["frames"].append(dict(id=4, x=0, y=0, board=dict(name="PRIVATE-DRAFT", paper=0, layers=[])))
        self.data["next_id"] = 5
        store(self.path, self.data)
        self.scope = self.root / "selection.json"
        self.packet = dict(schema=1, project="night-run", frame=1, revision=self.data["revision"],
                           id="edit-1-0-1", scope=[36], intent="按钮改色",
                           changes=[dict(node=36, field="ink", before="15", after="15")])
        store(self.scope, self.packet)

    def cli(self, op, *args, ok=True):
        before = self.path.read_bytes()
        p = subprocess.run([sys.executable, HERE / "canvas.py", op, self.path, *args],
                           capture_output=True, text=True, timeout=150)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertNotIn("PRIVATE-", p.stdout + p.stderr)
        self.assertEqual(p.returncode == 0, ok, p.stdout + p.stderr)
        reply = json.loads(p.stdout)
        self.assertEqual(reply["ok"], ok)
        return reply

    def test_read_and_scope(self):
        result = self.cli("read")
        self.assertEqual([x["id"] for x in result["frames"]], [1, 2, 3])
        self.assertNotIn("立即报名", str(result))
        result = self.cli("read", "--selection", self.scope)
        self.assertEqual([node["id"] for node in result["nodes"]], [36])
        self.assertNotIn("沿江夜跑", str(result))
        self.cli("read", "--frame", "4", ok=False)
        self.cli("read", "--frame", "1", "--node", "1", ok=False)
        spec = self.cli("spec", "--frame", "1", "--node", "36")
        self.assertIn("立即报名", str(spec))
        self.assertIn("#b4fa53", str(spec))

    def test_diagnostics(self):
        self.assertIn("UNREACHABLE", str(self.cli("check")))
        self.board["layers"][-1]["target"] = 55
        store(self.path, self.data)
        self.assertIn("BROKEN_LINK", str(self.cli("check", ok=False)))
        self.board["layers"][-1]["x"] = 10000
        store(self.path, self.data)
        self.assertIn("INVALID_PROJECT", str(self.cli("check", ok=False)))

    def test_render_uses_actual_exporter_without_overwriting_files(self):
        for suffix, prefix in [("html", "<!doctype html>"), ("svg", "<svg")]:
            output = self.root / ("output." + suffix)
            self.cli("render", "-o", output)
            raw = output.read_text(encoding="utf-8")
            self.assertTrue(raw.startswith(prefix))
            self.assertIn("立即报名", raw)
            self.assertNotIn("PRIVATE-", raw)
            self.cli("render", "-o", output, ok=False)
            self.assertEqual(output.read_text(encoding="utf-8"), raw)
        self.cli("render", "-o", self.path, ok=False)
        link = self.root / "link.svg"
        link.symlink_to(self.path)
        self.cli("render", "-o", link, ok=False)

    def test_propose_diff_check_and_render(self):
        args = ["--selection", self.scope]
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(self.cli, "propose", *args, "--set", edit, "--intent", intent)
                    for edit, intent in (("36.ink=2", "蓝色"), ("36.ink=4", "橙色"))]
            one, two = [job.result() for job in jobs]
        output = Path(one["path"])
        self.assertEqual(output.parent, self.root / ".canvas" / "proposals")
        self.assertNotEqual(output, Path(two["path"]))
        candidate = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(candidate["id"], self.packet["id"])
        self.assertEqual(candidate["changes"][0]["after"], "2")
        args += ["--proposal", output]
        self.cli("check", *args)
        diff = self.cli("diff", *args)
        self.assertEqual(diff["changes"][0]["before"], "15")
        self.assertFalse(diff["stale"])
        proof = self.root / "selected.svg"
        self.cli("render", *args, "-o", proof)
        svg = proof.read_text(encoding="utf-8")
        self.assertIn("#354bff", svg)
        self.assertNotIn("沿江夜跑", svg)
        self.cli("render", *args, "-o", self.root / "all.html", ok=False)
        self.data["revision"] += 1
        store(self.path, self.data)
        self.assertTrue(self.cli("diff", *args, ok=False)["stale"])

    def test_no_proposal_written_for_invalid_request(self):
        for edit in ["36.ink=16", "36.ink=04", "36.x=9", "1.ink=4", "36.ink=15"]:
            self.cli("propose", "--selection", self.scope, "--set", edit,
                     "--intent", "invalid", ok=False)
        self.board["layers"][-1]["locked"] = True
        store(self.path, self.data)
        self.cli("propose", "--selection", self.scope, "--set", "36.ink=2",
                 "--intent", "locked", ok=False)
        self.assertFalse((self.root / ".canvas").exists())

    def test_scope_alone_never_reads_an_adjacent_project(self):
        self.path.write_text("invalid project", encoding="utf-8")
        p = subprocess.run([sys.executable, HERE / "canvas.py", "propose", self.scope,
                            "--intent", "提亮", "--set", "36.ink=7"],
                           capture_output=True, text=True, check=True)
        reply = json.loads(p.stdout)
        self.assertFalse(reply["projectChecked"])
        self.assertEqual(self.path.read_text(), "invalid project")
        self.assertEqual(json.loads(Path(reply["path"]).read_text())["changes"][0]["after"], "7")

    def test_proposal_render_can_hide_its_target_without_unmasking_neighbors(self):
        args = ["--selection", self.scope]
        self.packet["changes"].append(dict(node=36, field="opacity", before="100", after="100"))
        store(self.scope, self.packet)
        output = self.cli("propose", *args, "--set", "36.opacity=0", "--intent", "淡出")
        proof = self.root / "opacity.svg"
        self.cli("render", *args, "--proposal", output["path"], "-o", proof)
        self.assertNotIn("立即报名", proof.read_text())
        self.assertNotIn("沿江夜跑", proof.read_text())

    def test_scope_is_verified_against_editor_fields_and_ancestors(self):
        self.packet["changes"][0]["before"] = self.packet["changes"][0]["after"] = "9"
        store(self.scope, self.packet)
        args = ["--selection", self.scope, "--set", "36.ink=2", "--intent", "blue"]
        self.assertTrue(self.cli("propose", *args, ok=False)["stale"])
        self.packet["changes"][0]["before"] = self.packet["changes"][0]["after"] = "15"
        store(self.scope, self.packet)
        self.board["layers"][0].update(kind="group", hidden=False, locked=True)
        self.board["layers"][-1]["parent"] = 1
        store(self.path, self.data)
        self.cli("propose", *args, ok=False)
        self.assertFalse((self.root / ".canvas").exists())

    def test_reject_symlink_proposal_directory(self):
        elsewhere = self.root / "other"
        elsewhere.mkdir()
        (self.root / ".canvas").symlink_to(elsewhere, target_is_directory=True)
        self.cli("propose", "--selection", self.scope, "--set", "36.ink=2",
                 "--intent", "blue", ok=False)
        self.assertFalse(list(elsewhere.iterdir()))


if __name__ == "__main__":
    unittest.main()
