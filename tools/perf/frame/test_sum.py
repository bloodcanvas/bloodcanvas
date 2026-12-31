import contextlib
import io
import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import sum as report


class SumTest(unittest.TestCase):
    def shown(self, rows):
        with tempfile.NamedTemporaryFile('w', suffix='.jsonl') as f:
            f.write('\n'.join(json.dumps(r, separators=(',', ':')) for r in rows))
            f.flush()
            with contextlib.redirect_stdout(io.StringIO()) as out:
                report.main([f.name])
        return out.getvalue()

    def case(self, start, end):
        return {'boards': 1, 'layers': 9, 'zoom': 50, 'mode': 'pan', 'from': start, 'to': end, 'nodes': 3,
                'frame': [8000000], 'cpu': [2000000], 'draw': [1000]}

    def test_a_case_says_which_screen_showed_it(self):
        out = self.shown([self.case(100, 200), self.case(200, 300), {'where': 50, 'hz': 60, 'seen': True},
                          {'where': 250, 'hz': 60, 'seen': False}])
        first, second = out.splitlines()[1:3]
        self.assertTrue(first.endswith('| 60 Hz'), first)
        self.assertTrue(second.endswith('| 60 Hz then not seen'), second)

    def test_a_stall_says_when_the_desktop_was_being_switched(self):
        stall = {'stall': 40, 'at': 5_000_000_000, 'total': 350_000_000, 'send': 1, 'on': 1, 'draw': 1, 'cpu': 1}
        self.assertIn('being switched', self.shown([stall, {'switched': 4_984_000_000}]))
        self.assertNotIn('being switched', self.shown([stall, {'switched': 4_000_000_000}]))


if __name__ == '__main__':
    unittest.main()
