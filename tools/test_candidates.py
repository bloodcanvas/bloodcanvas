import contextlib
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import candidates


GOOD = {"title": "夜航", "layout": "orbit", "palette": "midnight"}


class CandidateTests(unittest.TestCase):
    def test_strict_direction_and_design_explanation(self):
        item = candidates.validate(GOOD, "alpha:1b")
        self.assertEqual(set(item), {*GOOD, "model", "rationale"})
        self.assertEqual(item["model"], "alpha:1b")
        self.assertIn("圆", item["rationale"])
        self.assertIn("冰蓝", item["rationale"])
        for bad in [{"title": " "}, {"title": "a\nb"}, {"title": "a" * 13},
                    {"title": "🌕" * 10}, {"title": None}, {"layout": "wave"},
                    {"palette": []}, {"model": "forged"}]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                candidates.validate({**GOOD, **bad}, "alpha")

    def test_parallel_runs_keep_input_order_and_isolate_errors(self):
        ready = threading.Barrier(3, timeout=3)

        def fake(brief, model, timeout):
            ready.wait()
            if model == "missing":
                raise OSError("offline")
            if model == "broken":
                return {**GOOD, "layout": "bad"}
            return GOOD

        with tempfile.TemporaryDirectory() as folder, patch.object(candidates, "generate", fake):
            err = io.StringIO()
            args = ["夜航", "missing", "team/model:4b", "broken", "--out", folder]
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(candidates.main(args), 1)
            paths = list(Path(folder).iterdir())
            self.assertEqual(paths, [Path(folder, "02.json")])
            self.assertEqual(json.loads(paths[0].read_text())["model"], "team/model:4b")
            self.assertIn("missing", err.getvalue())
            self.assertIn("broken", err.getvalue())

    @patch.object(candidates, "HTTPConnection")
    def test_local_request_and_response_validation(self, client):
        conn = client.return_value
        response = conn.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps({"response": json.dumps(GOOD)}).encode()
        self.assertEqual(candidates.generate("测试", "alpha", 8), GOOD)
        client.assert_called_once_with("127.0.0.1", 11434, timeout=8)
        method, url, body, _ = conn.request.call_args.args
        self.assertEqual((method, url), ("POST", "/api/generate"))
        request = json.loads(body)
        self.assertEqual(request["format"], candidates.SCHEMA)
        self.assertEqual(request["model"], "alpha")
        self.assertIn("测试", request["prompt"])
        self.assertFalse(request["stream"])
        for bad in [b"{}", b"null", b"x" * 65537, b'{"response":"bad"}']:
            response.read.return_value = bad
            with self.assertRaises(ValueError):
                candidates.generate("brief", "alpha", 8)
        self.assertEqual(conn.close.call_count, 5)

    def test_flow_schema_validates_three_pages_and_preserves_intent(self):
        plan = {"layout": "hero", "palette": "night", "intent": "活动优先", "pages": [
            {"name": name, "title": name, "subtitle": "周五 19:30", "button": "下一步"}
            for name in ["活动详情", "确认报名", "报名成功"]]}
        self.assertEqual(candidates.validate_flow(plan, "alpha")["intent"], "活动优先")
        for bad in [{"layout": "wave"}, {"pages": plan["pages"][:2]}, {"palette": "alert"},
                    {"pages": [{**page, "button": "x" * 50} for page in plan["pages"]]}]:
            with self.assertRaises(ValueError):
                candidates.validate_flow({**plan, **bad}, "alpha")

    def test_existing_file_is_untouched(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(candidates, "generate", return_value=GOOD):
            path = Path(folder, "01.json")
            path.write_text("original")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(candidates.main(["brief", "a", "--out", folder]), 1)
            self.assertEqual(path.read_text(), "original")


if __name__ == "__main__":
    unittest.main()
