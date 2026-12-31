"""The first seconds of a run: what is known before there is a plan, and the first page in the same answer as the plan.

A second question costs several seconds before its first word. Going on writing costs none. So the planner, when it is a
quick model, draws the first page itself, right behind the plan. The Painter checks and mends that page like any other.
"""
import json
import queue
import re
import threading

import pages
from runs import WISH
from sessions import Failed, Stopped

# Names, colours and pages first, so that they can be shown while the rest is being written.
ORDER = "第一行的键按这个顺序写：title、why、colors、pages、tabs、header、style、facts、records，其余的跟在后面。"
MARK = "\n\n用户要架构图"
MOST = 12
WIDE = re.compile(r"桌面|网页|网站|官网|后台|\bweb\b|desktop", re.I)
LISTED = re.compile(r"(?:页面?|屏|界面|画面|pages?|screens?)\s*[:：]\s*([^。！？!?；;\n]+)", re.I)


# The four lines about the first page matter: without them the quick model's page lost every blind comparison with the painter's
# (10 of 10), with them it won 13 of 24.
def rule():
    return f"""{ORDER}
每页一行都写完以后，紧接着由你亲自画 pages 里的第一页，不要停，再写最后一行：
{{"page":"它的 key","title":"标题栏里的几个字","active":"桌面网页写当前所在的导航项","background":"#rrggbb","padding":0,"gap":0,"children":[节点…]}}
它也要遵守上面的整体设计。标题栏、顶栏和底部导航由系统画，children 从它们之间的内容开始，不要再画，也不要重复页标题。
要求：{pages.CRAFT}{pages.RECORDED}
这是用户最先看到的一页，要画得最完整：
- 开头有一块这个产品特有的重点（此刻的状态、倒计时、今天的概况、一条要紧的提醒，选最贴切的一种），不是口号。
- 每一项都带上用户做决定要看的具体信息，选贴合这个产品的三四种：时长、余量、单位、截止时间、地点、条件、评价。能选的与不能选的分开放，内部编号不要抢眼。
- 内容多时用紧凑的行或两列小卡，方便比较，不用一长列大图；插图用四个以上的图形画成认得出的东西。
- 主要内容之后，再放一块用得上的说明或下一步，例如地址与时间、规则、费用。
link 只能写别的页的 key；返回用 "action":"back"。不要先推算尺寸，边想边写。
{pages.FORMAT}"""


def opening(prompt, page=True):
    """The first question of a run (pages.opening) with the keys in the order they are shown, and asking for the first page too."""
    head, mark, tail = prompt.partition(MARK)
    return head + "\n" + (rule() if page else ORDER) + mark + tail


def wished(text):
    """The pages that the user listed by name, as screens that wait. Nothing when the words leave any doubt."""
    found = LISTED.findall(text)
    before = text[:text.index(found[0])] if len(found) == 1 else ""
    if not before or re.search("改|删|调整|优化", before) or re.search("[改换]成|改为", text):
        return []
    count, names = pages.named(before), re.split("[、，,]", found[0])
    if count == len(names) + 1:
        names += re.split("以及|和", names.pop(), maxsplit=1)
    names = [re.sub("^(?:以及|还有|和|点进去是?)", "", n.strip(" 　\"“”「」")) for n in names]
    if len(names) != (count or max(2, len(names))) or len(names) > MOST or len(set(names)) < len(names) or not all(0 < len(n) <= 16 for n in names):
        return []
    w, h = (1440, 900) if WIDE.search(text) else (390, 844)
    return [dict(key=f"{WISH}{i}", name=n, w=w, h=h, state="waiting") for i, n in enumerate(names, 1)]


def so_far(text):
    """The keys of an unfinished JSON object whose values are complete."""
    found, at, read = {}, text.find("{") + 1, json.JSONDecoder(strict=False).raw_decode
    space = re.compile(r"[\s,]*")
    try:
        while at:
            key, at = read(text, space.match(text, at).end())
            at = re.compile(r"\s*:\s*").match(text, at).end()
            value, at = read(text, at)
            if not isinstance(key, str) or not isinstance(value, (str, list, dict)):
                break  # Half a number looks like a whole one.
            found[key] = value
    except (ValueError, AttributeError, IndexError):
        pass
    return found


class Handed:
    """The first page of the planner's answer, as a session for the Painter. Its first question is answered by what the planner
    writes anyway, and corrections go to the planner too. When no page comes, a painter of its own is asked instead."""

    def __init__(self, session, make):
        self.session, self.make, self.other = session, make, None
        # The key of the page in the plan, and as the planner wrote it.
        self.key, self.said, self.news, self.sent = "", "", queue.Queue(), 0
        self.asked = self.whole = False
        self.lock, self.free, self.closed = threading.Lock(), threading.Event(), False

    # -- what the planner's side says ----------------------------------------

    def begins(self, rest):
        """Pass on what is new of an unfinished line. True once it is the page that was asked for."""
        if self.whole or not self.sent and not re.match(r'\s*\{\s*"page"\s*:\s*' + re.escape(json.dumps(self.said, ensure_ascii=False)), rest):
            return False
        self.news.put((rest[self.sent:], False))
        self.sent = len(rest)
        return True

    def finish(self, page):
        self.whole = True
        self.news.put((json.dumps(page, ensure_ascii=False), True))

    def release(self):
        """The planner has said everything, or has broken off."""
        with self.lock:
            self.free.set()
            closed = self.closed
        self.news.put((None, True))
        if closed:
            self.session.close()

    # -- what the Painter's side asks ----------------------------------------

    @property
    def drew(self):
        """Whether the page is by the planner alone."""
        return self.whole and not self.other

    @property
    def last(self):
        return getattr(self.other or self.session, "last", "")

    def ask(self, text, stop, seconds, hear=lambda text: None):
        if not self.asked:
            self.asked, heard = True, False
            while True:
                if stop.is_set():
                    raise Stopped()
                try:
                    piece, last = self.news.get(timeout=.1)
                except queue.Empty:
                    continue  # The planner has a time limit of its own.
                if last:
                    if piece is not None:
                        return piece
                    break
                heard = True
                hear(piece)
            # The picture of the half that came is not mixed with what comes now.
            return self.painter().ask(text, stop, seconds, (lambda text: None) if heard else hear)
        while not self.free.wait(.1):
            if stop.is_set():
                raise Stopped()
        if self.whole and not self.other:
            try:
                return self.session.ask(text, stop, seconds, hear)
            except Stopped:
                raise
            except Failed:
                pass  # It has drawn the page. Somebody else can put it right.
        return self.painter().ask(text, stop, seconds, hear)

    def painter(self):
        with self.lock:
            if self.closed:
                raise Stopped()
            self.other = self.other or self.make()
        return self.other

    def close(self):
        with self.lock:
            again, self.closed = self.closed, True
            free = self.free.is_set()
        if again:
            return
        if self.other:
            self.other.close()
        if free:
            self.session.close()
