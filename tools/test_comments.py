import unittest

import comments


class CommentTests(unittest.TestCase):
    def test_every_comment_in_the_repository_is_in_english(self):
        found = [f"{path.relative_to(comments.ROOT)}:{line}: {text}"
                 for path in comments.tracked()
                 if (path.suffix in comments.KINDS or path.suffix == ".py") and path.is_file()
                 for line, text in comments.findings(path.read_text(encoding="utf-8"), path.suffix)]
        self.assertEqual(found, [], "CONTRIBUTING.md: comments are in English")

    def test_finds_comments_in_each_language(self):
        for suffix, text in (
                (".blood", 'let a = "x"\n/// 说明\n'),
                (".js", "let a = `x`\n/* one\n说明 */\n"),
                (".sh", "echo a\n# 说明\n"),
                (".html", "<p>It's</p>\n<!-- 说明 -->\n"),
                (".py", "a = 1\n# 说明\n"),
                (".py", 'def f():\n    """说明"""\n')):
            with self.subTest(suffix=suffix, text=text):
                self.assertEqual(len(comments.findings(text, suffix)), 1)

    def test_gives_the_line(self):
        self.assertEqual(comments.findings("a\n/* one\n说明 */", ".js"), [(3, "说明 */")])

    def test_words_for_people_and_quotes_are_fine(self):
        for suffix, text in (
                (".blood", 'let a = "保存 // 说明"\n'),
                (".blood", "// The button 「保存」, or `另存`, or \"导出\".\n"),
                (".py", 'a = "说明"\nb = ["# 说明"]\n'),
                (".py", 'def f():\n    """"说明" is a quote at the start."""\n'),
                (".sh", 'echo "# 说明"\n'),
                (".html", "<p>说明</p>\n")):
            with self.subTest(suffix=suffix, text=text):
                self.assertEqual(comments.findings(text, suffix), [])


if __name__ == "__main__":
    unittest.main()
