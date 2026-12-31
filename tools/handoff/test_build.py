#!/usr/bin/env python3
"""What build.py asks of each assistant. Runs none of them."""
import json
from pathlib import Path
import unittest

import build


class Commands(unittest.TestCase):
    def test_no_assistant_may_act_without_limits(self):
        for engine in ("codex", "agy"):
            line = " ".join(build.command(Path("/a/site"), [], engine, "做出网页"))
            self.assertNotIn("dangerously", line)
            self.assertNotIn("app-server", line)
            self.assertIn("workspace-write" if engine == "codex" else "--sandbox", line)

    def test_agy_gets_the_words_and_starts_a_project_of_its_own(self):
        line = build.command(Path("/a/site"), [], "agy", "做出网页")
        self.assertEqual(line[line.index("--print")+1], "做出网页")
        self.assertIn("--new-project", line)
        self.assertEqual(line[line.index("--mode")+1], "accept-edits")
        # Nobody is there to be asked: a refused question ends its turn, a rule known from the start does not.
        self.assertEqual(json.loads(line[line.index("--settings")+1]), {"permissions": {"deny": ["command(*)"]}})

    def test_tokens_of_both_are_counted(self):
        codex = '{"type":"turn.completed","usage":{"input_tokens":5}}\nnoise\n' * 2
        self.assertEqual(build.usage(codex), {"input_tokens": 10})
        agy = '{"event":"init"}\n{"event":"result","result":{"num_turns":1,"usage":{"input_tokens":7,"output_tokens":2}}}\n'
        self.assertEqual(build.usage(agy), {"input_tokens": 7, "output_tokens": 2})


if __name__ == "__main__":
    unittest.main()
