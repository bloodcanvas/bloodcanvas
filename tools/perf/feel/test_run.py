import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import run


def page(n, target=0):
    return dict(id=n, x=0, y=0, board=dict(w=390, h=844, layers=[dict(id=1, target=target)]))


class ProjectTest(unittest.TestCase):
    def test_links_lead_to_the_page_of_the_same_copy(self):
        with tempfile.TemporaryDirectory() as d:
            source = pathlib.Path(d, '7.json')
            source.write_text(json.dumps(dict(body=json.dumps(dict(frames=[page(4, 9), page(9, 4), page(12, 99)])))))
            s = run.project([source], 2)
        self.assertEqual([1, *[f['id'] for f in s['others']]], [1, 2, 3, 4, 5, 6])
        self.assertEqual(s['doc']['layers'][0]['target'], 2)
        # A link to a page that is not there leads nowhere.
        self.assertEqual([f['board']['layers'][0]['target'] for f in s['others']], [1, 0, 5, 4, 0])
        self.assertEqual(s['next_id'], 7)


class HostTest(unittest.TestCase):
    def test_a_host_that_changed_stops_the_build(self):
        with self.assertRaises(SystemExit):
            run.patched('pub fn main() -> u8 { 0 }')


class SummaryTest(unittest.TestCase):
    def test_start_counts_from_the_launch_and_steps_by_kind(self):
        step = dict(on=0, draw=0, next=0, keep=0)
        rows = [dict(load=1, launched=1_000_000), dict(first=101_000_000)]
        rows += [dict(act='zoom', n=i, ns=(i + 1) * 1_000_000, cpu=500_000, **step) for i in range(20)]
        out = run.summary([json.dumps(r) for r in rows] + ['another line'])
        self.assertEqual(out[0][:3], ('start', 1, 100.0))
        self.assertEqual(out[1][:5], ('zoom', 20, 11.0, 20.0, 20.0))
        self.assertIn('cpu 0.5 / 0.5 / 0.5', out[1][5])


if __name__ == '__main__':
    unittest.main()
