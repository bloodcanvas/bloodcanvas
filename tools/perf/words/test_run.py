"""Tests of how the words bench is read. Run: python3 -B tools/perf/words/test_run.py"""
import unittest

import run


def trace(glyphs, sync=0):
    return (f'ui metal trace: win=1 seq=1 offscreen=0 n=2 drops=0 present_us=1/1/1/1 glyph_us=1/1/1/4000 '
            f'drawable_us=1/1/1/9000 ov_drawable_us=0/0/0/0 emitted_glyphs={glyphs} line_builds=0 sync_tx={sync} sync_flush=0')


def case(*glyphs):
    lines = [(1.0, 'bench arrive 6x600')]
    lines += [(1.0 + i / 10, trace(g)) for i, g in enumerate(glyphs, 1)]
    lines += [(5.0, 'bench again 6x600'), (5.1, trace(800)), (5.2, 'bench frames []'), (5.3, 'bench end 6x600')]
    return run.read(lines)[0]


class Judge(unittest.TestCase):
    def test_frames_with_part_of_the_words_count(self):
        full, late, part = run.judge(case(300, 500, 700, 800))
        self.assertEqual((full, part), (800, 4))
        self.assertAlmostEqual(late, 0.3)

    # The first line holds the empty canvas and the first frame with the pages.
    def test_a_page_that_comes_whole_is_well(self):
        self.assertEqual(run.judge(case(500))[1:], (0.0, 0))
        self.assertEqual(run.judge(case(500, 800))[1:], (0.0, 0))


if __name__ == '__main__':
    unittest.main()
