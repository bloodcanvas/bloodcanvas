"""What is shown before there is a plan, and the first page out of the planner's answer."""
import json
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pages  # noqa: E402
import together  # noqa: E402
from sessions import Failed, Stopped  # noqa: E402

PAGE = dict(page="Home!", children=[dict(type="text", text="a")])


class Planner:
    """Stands in for a conversation. It answers with its name."""

    def __init__(self, name="planner", error=None):
        self.name, self.error, self.asked, self.closed = name, error, [], 0

    def ask(self, text, stop, seconds, hear=lambda text: None):
        self.asked.append(text)
        if self.error:
            raise self.error
        hear(self.name)
        return self.name

    def close(self):
        self.closed += 1


class Names(unittest.TestCase):
    def test_pages_the_user_named_are_known_at_once(self):
        for text, want in (("做一个约球 App，手机，3 页：附近的球局、球局详情、我的报名", ["附近的球局", "球局详情", "我的报名"]),
                           ("做一个读书 App，两屏：动态流，以及一条书评的详情和评论。", ["动态流", "一条书评的详情和评论"]),
                           ("做一个睡眠 App，三屏：声音、定时和播放。", ["声音", "定时", "播放"]),
                           ("做一个后台，两屏：订单列表，点进去是单个订单。", ["订单列表", "单个订单"])):
            self.assertEqual([s["name"] for s in together.wished(text)], want, text)

    def test_what_is_in_doubt_is_not_shown(self):
        for text in ("做一个约球 App", "一屏：左边工单列表，中间对话，右边客户资料", "做 5 页：首页、详情", "把 3 页：首页、详情、我的改成蓝色",
                     "删掉 2 页：首页、详情", "两屏：首页、首页", "你好：在吗", "两屏：" + "很长的名字" * 9 + "、详情"):
            self.assertEqual(together.wished(text), [], text)

    def test_the_size_follows_the_words(self):
        self.assertEqual([(s["w"], s["h"]) for s in together.wished("仓库后台，2 页：总览、详情")], [(1440, 900)] * 2)

    def test_only_complete_values_of_an_unfinished_line_count(self):
        text = json.dumps(dict(title='a "}', colors=dict(main="#112233"), pages=[dict(key="a")], count=12, style="x"))
        seen = [together.so_far(text[:n]) for n in range(len(text) + 1)]
        self.assertEqual(seen[0], {})
        self.assertEqual(max(seen, key=len), dict(title='a "}', colors=dict(main="#112233"), pages=[dict(key="a")]))
        self.assertTrue(all(v in ('a "}', dict(main="#112233"), [dict(key="a")]) for s in seen for v in s.values()))

    def test_the_first_question_asks_for_both(self):
        plain = pages.opening("一个需求")
        self.assertNotIn("负责其中一页", together.opening(plain))
        self.assertIn('{"page":"它的 key"', together.opening(plain))
        self.assertNotIn('{"page":"它的 key"', together.opening(plain, False))
        self.assertTrue(together.opening(plain).endswith("用户说：\n\n一个需求"))


class Hands(unittest.TestCase):
    def setUp(self):
        self.planner, self.painter, self.stop = Planner(), Planner("painter"), threading.Event()
        self.handed = together.Handed(self.planner, lambda: self.painter)
        self.handed.key, self.handed.said = "home", "Home!"
        self.heard = []

    def ask(self, text="draw"):
        return self.handed.ask(text, self.stop, 5, self.heard.append)

    def test_the_page_is_heard_while_it_is_written(self):
        line = json.dumps(PAGE)
        self.assertFalse(self.handed.begins('{"key":"Home!"'))
        self.assertFalse(self.handed.begins('{"page":"other"'))
        self.assertTrue(self.handed.begins(line[:20]))
        self.assertTrue(self.handed.begins(line[:30]))
        self.handed.finish(PAGE)
        self.assertFalse(self.handed.begins('{"page":"Home!"'))
        self.assertEqual((json.loads(self.ask()), "".join(self.heard)), (PAGE, line[:30]))
        self.assertEqual((self.planner.asked, self.painter.asked), ([], []))

    def test_corrections_go_to_the_planner_once_it_is_free(self):
        self.handed.finish(PAGE)
        self.ask()
        threading.Timer(.2, self.handed.release).start()
        self.assertEqual(self.ask("mend"), "planner")
        self.planner.error = Failed("x")
        self.assertEqual(self.ask("again"), "painter")

    def test_a_page_that_does_not_come_is_painted(self):
        self.handed.release()
        self.assertEqual((self.ask(), self.heard, self.painter.asked), ("painter", ["painter"], ["draw"]))

    def test_half_a_page_is_painted_anew_and_not_mixed(self):
        self.handed.begins('{"page":"Home!","chil')
        self.handed.release()
        self.assertEqual((self.ask(), self.heard), ("painter", ['{"page":"Home!","chil']))

    def test_a_stop_is_heard_while_waiting(self):
        self.stop.set()
        self.assertRaises(Stopped, self.ask)

    def test_every_program_is_ended_once(self):
        for first in ("close", "release"):
            with self.subTest(first):
                self.setUp()
                if first == "release":
                    self.handed.release()
                    self.ask()
                self.handed.close()
                self.handed.close()
                self.handed.release()
                self.assertGreaterEqual(self.planner.closed, 1)
                self.assertEqual(self.painter.closed, first == "release")


if __name__ == "__main__":
    unittest.main()
