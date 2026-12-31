"""What the matching test hides, and what it leaves to see."""
import unittest

import match


class Blind(unittest.TestCase):
    def test_words_and_icons_go_and_the_look_stays(self):
        board = ('<section aria-label="今晚"><p class="item text" style="color:#112233;font-size:26px;">今晚 Tide ¥35</p>'
                 '<div data-node="1" class="item icon" style="left:1px;"><svg width=\'20\' height=\'20\'><path d=\'M1 1\' stroke=\'#5b677e\'/></svg></div>'
                 '<button class="item button" style="background:#167b3f;">上船<svg width=\'9\'><path d=\'M2 2\'/></svg></button>'
                 '<div class="item path"><svg width=\'90\'><path d=\'M3 3\'/></svg></div></section>')
        seen = match.blind(board)
        for word in ("今", "Tide", "¥35", "M1 1", "M2 2", "上船"):
            self.assertNotIn(word, seen)
        for kept in ("口口 xxxx 000", "font-size:26px", "#112233", "#5b677e", "#167b3f", "M3 3"):
            self.assertIn(kept, seen)


if __name__ == "__main__":
    unittest.main()
