"""How many judgements a majority takes."""
from unittest import TestCase, main, mock

import judge


class Majority(TestCase):
    def test_a_third_is_asked_only_when_two_disagree(self):
        for answers, asked in ((["yes", "yes", "no"], 2), (["no", "no", "yes"], 2), (["yes", "no", "yes"], 3)):
            with mock.patch.object(judge, "verdict", lambda picture, turn, about: dict(usable=answers[turn])):
                self.assertEqual(len(judge.verdicts(None, "layout", 3)), asked)

    def test_a_wide_page_is_a_picture_of_its_own(self):
        """Three desktop pages in one picture were made so small that judges saw words cut off that were not."""
        page = lambda w: ("名", w, 900, "")
        self.assertEqual([len(g) for g in judge.parted([page(1440)] * 3)], [1, 1, 1])
        self.assertEqual([len(g) for g in judge.parted([page(390)] * 5)], [5])
        self.assertEqual([len(g) for g in judge.parted([page(1440), page(390), page(390)])], [2, 1])
        for about in judge.ASKED:
            words = judge.asking(about, 3)
            self.assertIn("The 3 attached pictures show the pages of one generated app design", words)
            self.assertIn("The attached picture shows every page", judge.asking(about, 1))


if __name__ == "__main__":
    main()
