"""The team server with real editors: the app's own code without a window, each behind its own bridge. Loopback only.

    python3 tools/team/test_team.py          TEAM_SECONDS=300 for the long run, TEAM_SEED=7 for the dice of an earlier one

The editors really run at the same time, so a seed gives the same work again but not the same moments. That is why
a failure says what every editor did last, and leaves the whole record in a folder that it names.
"""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import functools
import json
import os
from pathlib import Path
import random
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
import urllib.parse
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT / "tools/mcp"), str(ROOT / "tools/canvas")]
import bridge as bridges  # noqa: E402
from agent import Chat  # noqa: E402
import native  # noqa: E402
import rules  # noqa: E402
import server as servers  # noqa: E402
import team as hop  # noqa: E402
from store import Store  # noqa: E402

SECONDS = float(os.environ.get("TEAM_SECONDS", 60))
CLIENTS = 20
SEED = int(os.environ.get("TEAM_SEED") or random.randrange(1, 10 ** 6))


def change(seat, n, ops, base=0, kind="user", name="谁"):
    return dict(id=f"s{seat}-{n}", base=base, by=dict(kind=kind, name=name), label="改", ops=ops)


def put(layer, field, to, frame=1):
    return dict(op="set", frame=frame, layer=layer, field=field, **{"from": "", "to": to})


def until(check, seconds=30):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(.05)
    raise AssertionError("timed out")


class Served(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.port = 0
        self.serve()
        self.addCleanup(lambda: self.halt())

    def serve(self):
        self.team = servers.Team(self.tmp / "data")
        self.server = servers.Server(("127.0.0.1", self.port), self.team)
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, args=(.05,), daemon=True).start()

    def halt(self):
        self.server.shutdown()
        self.server.server_close()

    def rows(self, sql):
        with self.team.open() as db:
            return db.execute(sql).fetchall()

    def member(self, name, project="订单 App"):
        token = self.team.invite(project, name)
        return token, self.call(token, "/v1/enter", {})[1]["seat"]

    def call(self, token, path, body=None, **headers):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data, {"Authorization": f"Bearer {token}", **headers})
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=30) as answer:
                return answer.status, json.loads(answer.read())
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.loads(error.read())

    def send(self, who, *changes):
        return self.call(who[0], "/v1/changes", dict(seat=who[1], changes=changes))

    def news(self, who, after=0, wait=0):
        return self.call(who[0], f"/v1/changes?after={after}&seat={who[1]}&wait={wait}")[1]


    def report(self):
        """The seed and the last events in words, and a folder with all of them and with all the server has."""
        kept = Path(tempfile.mkdtemp(prefix=f"blood-canvas-team-{SEED}-"))
        lines = [f"TEAM_SEED={SEED}, load {os.getloadavg()[0]:.0f}, everything is in {kept}"]
        changes = [b for (b,) in self.rows("select body from changes order by seq")]
        (kept / "changes.jsonl").write_text("".join(b + "\n" for b in changes))
        lines.append(f"server: {len(changes)} changes; the last: " + " | ".join(b[:200] for b in changes[-3:]))
        for e in self.editors:
            events = [f"{at - self.began:7.2f} {what}" for at, what in list(e.events)]
            (kept / f"editor-{e.number}.log").write_text("\n".join(events))
            (kept / f"editor-{e.number}.json").write_text(json.dumps(e.last, ensure_ascii=False))
            lines += [f"editor {e.number}, {'assistant' if e.ai else 'person'}:", *(f"  {line[:300]}" for line in events[-4 if len(self.editors) > 2 else -30:])]
        return "\n".join(lines)


class ServerTest(Served):
    def test_one_order_and_nothing_twice(self):
        a, b = self.member("小林"), self.member("小周")
        one = change(a[1], 1, [put(1, "text", "甲")])
        self.assertEqual(self.send(a, one), (200, dict(seq=1)))
        self.assertEqual(self.send(a, one, change(a[1], 2, [put(1, "x", "4")])), (200, dict(seq=2)))
        self.assertEqual(self.send(b, change(b[1], 1, [put(1, "text", "乙")], 2))[1]["seq"], 3)
        seen = self.news(b)["changes"]
        self.assertEqual([c["id"] for c in seen], [f"s{a[1]}-1", f"s{a[1]}-2", f"s{b[1]}-1"])
        self.assertEqual([c["by"]["name"] for c in seen], ["小林", "小林", "小周"])
        self.assertTrue(all(c["at"] > 0 for c in seen))

    def test_waits_for_news(self):
        a, b = self.member("小林"), self.member("小周")
        with ThreadPoolExecutor() as pool:
            start = time.monotonic()
            later = pool.submit(self.news, b, 0, 10)
            time.sleep(.3)
            self.send(a, change(a[1], 1, [put(1, "x", "1")]))
            self.assertEqual(len(later.result()["changes"]), 1)
            self.assertLess(time.monotonic() - start, 5)

    def test_nobody_who_writes_is_passed_over(self):
        """SQLite lets waiting writers try again now and then, whoever comes first. Under load one of them
        missed every turn for 30 seconds, and its editor got an error."""
        waits, real, end = [], rules.Touched.held, time.monotonic() + 4

        def write(who):
            n = 0
            while time.monotonic() < end:
                n += 1
                start = time.monotonic()
                self.assertEqual(self.send(who, change(who[1], n, [put(1, "x", "1")], kind="ai"))[0], 200)
                waits.append(time.monotonic() - start)
        who = [self.member(f"同事{i}") for i in range(10)]
        with unittest.mock.patch.object(rules.Touched, "held", lambda *a: time.sleep(.03) or real(*a)), ThreadPoolExecutor(10) as pool:
            [w.result() for w in [pool.submit(write, w) for w in who]]
        self.assertLess(max(waits), 2)

    def test_a_long_absence_does_not_hold_up_the_others(self):
        """Somebody comes back with many changes made long ago. Everything since then was read again for each of them,
        while all other writers waited: twenty editors fell behind by minutes and never sent faster than they worked."""
        a, b = self.member("小林"), self.member("小周")
        for n in range(3):
            self.send(a, *[change(a[1], 100 * n + i, [put(i, "x", str(n))]) for i in range(100)])
        read, real = [], json.loads
        late = [dict(change(b[1], i, [put(i, "x", "9"), put(i, "y", "9")], base=i, kind="ai" if i % 2 else "user"), undo=not i % 2) for i in range(100)]
        with unittest.mock.patch.object(servers.json, "loads", lambda *a, **k: read.append(1) or real(*a, **k)):
            self.assertEqual(self.send(b, *late)[0], 200)
        self.assertEqual([c["held"] for c in self.news(b, 300)["changes"]], [[0]] * 100)
        self.assertLess(len(read), 400)

    def test_a_change_wakes_only_its_own_project(self):
        a, b, c = self.member("小林"), self.member("小周"), self.member("小陈", "另一个项目")
        looked, look = [], self.team.after
        self.team.after = lambda me, seat, seq: looked.append(me["name"]) or look(me, seat, seq)
        with ThreadPoolExecutor() as pool:
            here, there = pool.submit(self.news, b, 0, 10), pool.submit(self.news, c, 0, 2)
            until(lambda: {"小周", "小陈"} <= set(looked))
            time.sleep(.2)
            self.send(a, change(a[1], 1, [put(1, "x", "1")]))
            self.assertEqual(len(here.result()["changes"]), 1)
            self.assertEqual(there.result()["changes"], [])
        self.assertEqual(looked.count("小陈"), 1)

    def test_a_change_is_read_once_however_many_wait(self):
        """Everybody who waited looked it up for themselves: with 500 editors the server did little else."""
        looked, connect = [], servers.sqlite3.connect

        def watched(*args, **more):
            db = connect(*args, **more)
            db.set_trace_callback(lambda text: looked.append(text) if text.startswith("select body from changes") else None)
            return db
        with unittest.mock.patch.object(servers.sqlite3, "connect", watched):
            # Again from the start, so that every connection is watched.
            self.halt()
            self.serve()
            a, *others = [self.member(f"同事{i}") for i in range(30)]
            self.send(a, change(a[1], 1, [put(1, "x", "1")]))
            with ThreadPoolExecutor(len(others)) as pool:
                waiting = [pool.submit(self.news, who, 1, 10) for who in others]
                time.sleep(1)
                del looked[:]
                self.send(a, change(a[1], 2, [put(1, "x", "2")]))
                for one in waiting:
                    self.assertEqual([c["seq"] for c in one.result()["changes"]], [2])
        self.assertLessEqual(len(looked), 1)

    def test_removed_from_another_program(self):
        """`server.py remove` runs beside the server."""
        a = self.member("小林")
        self.assertEqual(self.send(a, change(a[1], 1, [put(1, "x", "1")]))[0], 200)
        done = subprocess.run([sys.executable, "-B", HERE / "server.py", "--data", self.tmp / "data", "remove", "小林", "--project", "订单 App"], capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        time.sleep(servers.TRUST)
        self.assertEqual(self.send(a, change(a[1], 2, [put(1, "x", "2")]))[0], 401)
        self.assertEqual(self.call(a[0], f"/v1/changes?after=0&seat={a[1]}&wait=0")[0], 401)

    def test_requests_that_make_no_sense(self):
        """The server reads HTTP itself, so it also has to refuse it itself."""
        a = self.member("小林")
        key = f"Authorization: Bearer {a[0]}\r\n"

        def raw(text):
            with socket.create_connection(("127.0.0.1", self.port), timeout=10) as line:
                line.sendall(text.encode())
                line.shutdown(socket.SHUT_WR)
                return b"".join(iter(lambda: line.recv(65536), b""))
        for text, status in (("zap\r\n\r\n", 400), (f"GET /v1/zap HTTP/1.1\r\n{key}\r\n", 404), ("GET /v1/changes HTTP/1.1\r\n\r\n", 401),
                             (f"POST /v1/here HTTP/1.1\r\n{key}\r\n", 411), (f"POST /v1/here HTTP/1.1\r\n{key}Content-Length: 99999999\r\n\r\n", 413),
                             (f"POST /v1/here HTTP/1.1\r\n{key}Content-Length: 2\r\nContent-Length: 3\r\n\r\n{{}}", 400),
                             (f"POST /v1/here HTTP/1.1\r\n{key}Transfer-Encoding: chunked\r\n\r\n0\r\n\r\n", 411),
                             (f"POST /v1/here HTTP/1.1\r\n{key}Content-Length: 2\r\n\r\n[]", 400), (f"POST /v1/here HTTP/1.1\r\n{key}Content-Length: 1\r\n\r\n{{", 400),
                             ("GET / HTTP/1.1\r\nX: " + "x" * 40000 + "\r\n\r\n", 431)):
            self.assertIn(f"HTTP/1.1 {status} ".encode(), raw(text)[:16], text[:80])
        # Cut off in the middle: no answer, and the next one is served as ever.
        self.assertEqual(raw(f"POST /v1/here HTTP/1.1\r\n{key}Content-Length: 50\r\n\r\n{{"), b"")
        self.assertEqual(raw(f"GET /v1/changes?after=0&seat={a[1]}&wait=0 HTTP/1.1\r\n{key}\r\n" * 2).count(b"HTTP/1.1 200 OK"), 2)

    def test_what_is_no_longer_in_memory_is_read_from_disk(self):
        with unittest.mock.patch.object(servers, "KEPT", 700):
            a, b = self.member("小林"), self.member("小周")
            for n in range(1, 13):
                self.send(a, change(a[1], n, [put(1, "x", str(n))]))
            for after in (0, 5, 11):
                self.assertEqual([c["seq"] for c in self.news(b, after)["changes"]], list(range(after + 1, 13)))
            # The rule for assistants also reaches back that far.
            self.send(b, change(b[1], 1, [put(1, "x", "9")], 1, "ai"))
            self.assertEqual(self.news(a, 12)["changes"][0]["held"], [0])

    def test_a_restart_goes_on_where_it_was(self):
        a, b = self.member("小林"), self.member("小周")
        self.send(a, change(a[1], 1, [put(1, "x", "1")]))
        self.halt()
        self.serve()
        self.assertEqual(self.send(a, change(a[1], 2, [put(1, "x", "2")]))[1]["seq"], 2)
        self.assertEqual([c["seq"] for c in self.news(b)["changes"]], [1, 2])

    def at(self, who, frame=1, layers=(), helpers=()):
        return self.call(who[0], "/v1/here", dict(seat=who[1], frame=frame, layers=list(layers), helpers=list(helpers)))

    def test_who_is_here_where_and_with_which_assistants(self):
        a, b = self.member("小林"), self.member("小周")
        helper = dict(agent="codex", name="GPT", frame=2, layers=[5])
        self.assertEqual(self.at(a, 1, [3], [helper])[0], 200)
        seen = self.news(b)
        self.assertEqual(seen["here"], [dict(seat=a[1], name="小林", frame=1, layers=[3], helpers=[helper])])
        self.assertEqual(seen["online"], ["小林"])
        with ThreadPoolExecutor() as pool:
            start = time.monotonic()
            later = pool.submit(lambda: self.call(b[0], f"/v1/changes?after=0&seat={b[1]}&wait=10&turn={seen['turn']}")[1])
            time.sleep(.2)
            self.at(a, 1, [3], [helper])  # Still the same.
            time.sleep(.8)
            self.assertFalse(later.done())
            self.at(a, 2)
            self.assertEqual(later.result()["here"][0]["frame"], 2)
            self.assertLess(time.monotonic() - start, 4)

    def test_somebody_who_leaves_or_falls_silent_is_gone_in_seconds(self):
        a, b, c = self.member("小林"), self.member("小周"), self.member("小陈")
        self.at(a)
        self.at(c)
        self.call(a[0], "/v1/here", dict(seat=a[1], gone=True))
        seen = self.news(b)
        self.assertEqual(seen["online"], ["小陈"])
        with unittest.mock.patch.object(servers, "HERE_FOR", 1):
            start = time.monotonic()
            after = self.call(b[0], f"/v1/changes?after=0&seat={b[1]}&wait=15&turn={seen['turn']}")[1]
        self.assertEqual(after["online"], [])
        self.assertLess(time.monotonic() - start, 5)

    def test_a_server_that_stood_still_takes_nobody_for_gone(self):
        """On a busy computer the server may stand still for seconds. What the editors said meanwhile waits at its door."""
        a, b = self.member("小林"), self.member("小周")
        here = lambda who: self.call(who[0], "/v1/here", dict(seat=who[1], frame=1, layers=[], helpers=[]))  # noqa: E731
        here(a), here(b)
        turn = self.news(b)["turn"]
        room, = self.team.rooms.values()
        with unittest.mock.patch.object(servers, "HERE_FOR", 2), ThreadPoolExecutor(1) as pool:
            waits = pool.submit(self.call, b[0], f"/v1/changes?after=0&seat={b[1]}&wait=5&turn={turn}")
            until(lambda: room.waiting)
            room.loop.call_soon_threadsafe(time.sleep, 4)
            time.sleep(.2)
            here(a), here(b)
            for _ in range(8):
                here(a), here(b)
                time.sleep(.2)
            self.assertEqual(waits.result()[1]["online"], ["小周", "小林"])
            self.assertEqual(room.turn, turn, "somebody left and came back")

    def test_standing_still_is_forgiven_once_however_many_notice_it(self):
        a = self.member("小林")
        self.call(a[0], "/v1/here", dict(seat=a[1], frame=1, layers=[], helpers=[]))
        room, = self.team.rooms.values()
        seat, (who, text, _) = next(iter(room.here.items()))
        now = time.monotonic()
        room.here = {seat: (who, text, now - 7)}
        for _ in range(3):
            room.forgive(2)
        self.assertAlmostEqual(now - room.here[seat][2], 5, delta=.5)

    def test_places_that_make_no_sense_are_refused(self):
        a, b = self.member("小林"), self.member("小周")
        self.assertEqual(self.call(a[0], "/v1/here", dict(seat=b[1], frame=1, layers=[], helpers=[]))[0], 403)
        for bad in (dict(frame=-1), dict(layers=["x"]), dict(layers=[1] * 300), dict(helpers=[dict(name="x")]), dict(extra=1)):
            self.assertEqual(self.call(a[0], "/v1/here", {**dict(seat=a[1], frame=1, layers=[], helpers=[]), **bad})[0], 400, bad)

    def test_nobody_writes_as_somebody_else(self):
        a, b = self.member("小林"), self.member("小周")
        self.send(a, change(a[1], 1, [put(1, "x", "1")], name="小周"), change(a[1], 2, [put(1, "x", "2")], kind="ai", name="Codex"))
        one, two = (c["by"] for c in self.news(b)["changes"])
        self.assertEqual((one["name"], two["name"], two["for"]), ("小林", "Codex", "小林"))
        self.assertEqual(self.send((a[0], b[1]), change(b[1], 1, [put(1, "x", "1")]))[0], 403)
        self.assertEqual(self.send(a, change(b[1], 1, [put(1, "x", "1")]))[0], 400)

    def test_invitations(self):
        a, b = self.member("小林"), self.member("小周", "另一个项目")
        self.send(a, change(a[1], 1, [put(1, "x", "1")]))
        self.assertEqual(self.news(b)["changes"], [])
        self.assertEqual(self.call("wrong" * 6, "/v1/enter", {})[0], 401)
        self.assertEqual(self.call(a[0], "/v1/enter", {}, Origin="https://example.com")[0], 403)
        self.assertNotIn(a[0].encode(), (self.tmp / "data/team.db").read_bytes())
        self.assertTrue(self.team.remove("订单 App", "小林"))
        self.assertEqual(self.send(a, change(a[1], 2, [put(1, "x", "1")]))[0], 401)

    def test_the_server_knows_every_field_of_a_layer(self):
        """A field the editor gained and the server does not know would refuse every shared project."""
        source = (ROOT / "app/history.blood").read_text(encoding="utf-8")
        listed = re.search(r"fn layer_fields\(\).*?\{(.*?)\n\}", source, re.S)
        self.assertEqual(set(re.findall(r'"(\w+)"', listed[1])) | {"id"}, set(rules.LAYER))

    def test_the_server_knows_every_field_of_a_change_and_a_remark(self):
        for name, struct, known in (("history", "Op", rules.OP), ("project", "Comment", rules.NOTE)):
            source = (ROOT / f"app/{name}.blood").read_text(encoding="utf-8")
            body = re.search(r"pub struct %s \{(.*?)\n\}" % struct, source, re.S)[1]
            self.assertEqual(set(re.findall(r"^    pub (\w+):", body, re.M)), set(known), struct)

    def test_remarks_that_nobody_could_read_are_refused(self):
        a = self.member("小林")
        note = dict(id=f"s{a[1]}-n1", frame=1, node=2, x=0, y=0, text="太小了")
        write = dict(op="note", frame=1, layer=2, field="write", notes=[note])
        for bad in (dict(write, notes=[]), dict(write, field="zap"), dict(write, notes=[dict(note, text="")]), dict(write, notes=[dict(note, text="长" * 400)]),
                    dict(write, notes=[dict(note, x=-1)]), dict(write, notes=[dict(note, id="x")]), dict(op="note", frame=1, field="settle", to="maybe")):
            self.assertEqual(self.send(a, change(a[1], 1, [bad]))[0], 400, bad)
        self.assertEqual(self.send(a, change(a[1], 1, [write]))[0], 200)

    def test_what_no_editor_can_read_is_refused(self):
        a = self.member("小林")
        good = put(1, "x", "1")
        for bad in ([], [dict(good, op="zap")], [dict(good, frame=-1)], [dict(good, to=5)], [dict(good, extra=1)],
                    [dict(op="add", frame=1, layer=2, layers=[])], [dict(op="frame", frame=1, field="add", frames=[dict(id=1)])]):
            self.assertEqual(self.send(a, change(a[1], 1, bad))[0], 400, bad)
        self.assertEqual(self.send(a, change(a[1], 1, [good], base=5))[0], 400)
        self.assertEqual(self.news(a)["last"], 0)

    def test_only_one_can_share_first(self):
        a, b = self.member("小林"), self.member("小周")
        self.assertEqual(self.send(a, dict(change(a[1], 1, [put(1, "x", "1")]), first=True))[0], 200)
        self.assertEqual(self.send(b, dict(change(b[1], 1, [put(1, "x", "2")]), first=True)), (409, dict(error="NOT_EMPTY")))


class AssistantNeverOverwritesAPerson(Served):
    """Rule 4 of docs/v1-collab.md."""

    def held(self, theirs, ops, base=0, kind="user"):
        a, b = self.member("小林"), self.member("小周")
        self.send(a, change(a[1], 1, theirs, kind=kind))
        self.send(b, change(b[1], 1, ops, base, "ai", "Codex"))
        return self.news(a)["changes"][-1]["held"]

    def test_same_field(self):
        self.assertEqual(self.held([put(1, "text", "人")], [put(1, "text", "AI"), put(1, "ink", "3"), put(2, "text", "AI")]), [0])

    def test_after_it_saw_the_persons_work(self):
        self.assertEqual(self.held([put(1, "text", "人")], [put(1, "text", "AI")], base=1), [])

    def test_a_layer_somebody_just_wrote_about_stays(self):
        note = dict(op="note", frame=1, layer=1, field="write", notes=[dict(id="s1-n1", frame=1, node=1, x=0, y=0, text="这里再大一点")])
        self.assertEqual(self.held([note], [dict(op="remove", frame=1, layer=1), put(1, "h", "40")]), [0])

    def test_two_assistants(self):
        self.assertEqual(self.held([put(1, "text", "AI 1")], [put(1, "text", "AI 2")], kind="ai"), [])

    def test_removing_what_a_person_works_on(self):
        self.assertEqual(self.held([put(1, "text", "人")], [dict(op="remove", frame=1, layer=1), dict(op="remove", frame=1, layer=2)]), [0])
        self.assertEqual(rules.held([dict(op="frame", frame=1, field="remove", frames=[]), dict(op="frame", frame=2, field="remove", frames=[])],
                                    [put(1, "text", "人")]), [0])

    def test_a_person_still_can(self):
        a, b = self.member("小林"), self.member("小周")
        self.send(a, change(a[1], 1, [put(1, "text", "先")]))
        self.send(b, change(b[1], 1, [put(1, "text", "后")]))
        self.assertEqual(self.news(a)["changes"][-1]["held"], [])

    def test_own_earlier_work_is_what_the_assistant_started_from(self):
        a = self.member("小林")
        self.send(a, change(a[1], 1, [put(1, "text", "人")]), change(a[1], 2, [put(1, "text", "AI")], kind="ai"))
        self.assertEqual(self.news(a)["changes"][-1]["held"], [])


class UndoNeverTakesBackSomebodyElse(Served):
    """Rule 6 of docs/v1-collab.md, for what crosses on the way."""

    def held(self, theirs, ops, base=0, kind="user", undo=True):
        a, b = self.member("小林"), self.member("小周")
        self.send(a, change(a[1], 1, theirs, kind=kind))
        self.assertEqual(self.send(b, dict(change(b[1], 1, ops, base), undo=undo))[0], 200)
        return self.news(a)["changes"][-1]["held"]

    def test_what_a_person_did_meanwhile_stays(self):
        self.assertEqual(self.held([put(1, "text", "新")], [put(1, "text", "旧"), put(1, "x", "1")]), [0])

    def test_what_an_assistant_did_meanwhile_stays(self):
        self.assertEqual(self.held([put(1, "text", "新")], [put(1, "text", "旧"), put(1, "x", "1")], kind="ai"), [0])

    def test_what_it_saw_is_its_own_business(self):
        self.assertEqual(self.held([put(1, "text", "新")], [put(1, "text", "旧")], base=1), [])

    def test_a_plain_change_still_wins(self):
        self.assertEqual(self.held([put(1, "text", "新")], [put(1, "text", "旧")], undo=False), [])

    def test_a_group_or_page_somebody_put_something_in_stays(self):
        self.assertEqual(self.held([put(2, "parent", "7")], [dict(op="remove", frame=1, layer=7)]), [0])
        self.assertEqual(rules.held([dict(op="frame", frame=4, field="remove")], [put(2, "target", "4")]), [0])


class InviteTest(unittest.TestCase):
    def test_reads_only_whole_and_safe_ones(self):
        token = "a" * 32
        self.assertEqual(hop.read_invite(f" http://192.168.1.5:47900/j/{token}\n"), ("http://192.168.1.5:47900", token))
        self.assertEqual(hop.read_invite(f"https://design.example.com/team/j/{token}")[0], "https://design.example.com/team")
        for bad in ("", "x", f"http://design.example.com/j/{token}", f"ftp://10.0.0.1/j/{token}", "http://10.0.0.1/j/", f"http://a@10.0.0.1/j/{token}"):
            with self.assertRaises(hop.Lost):
                hop.read_invite(bad)


class BridgeTest(Served):
    """The bridge's side of the connection."""

    def setUp(self):
        super().setUp()
        self.opened, talk = [], servers.Server.talk

        async def counted(server, reader, writer):
            self.opened.append(1)
            await talk(server, reader, writer)
        patch = unittest.mock.patch.object(servers.Server, "talk", counted)
        patch.start()
        self.addCleanup(patch.stop)
        self.halt()
        self.serve()
        self.addCleanup(lambda: hop.LINES.close())
        self.who = self.member("小林")
        del self.opened[:]

    def ask(self, wait=0, token=None):
        return hop.call(f"http://127.0.0.1:{self.port}", token or self.who[0], f"/v1/changes?after=0&seat={self.who[1]}&wait={wait}")

    def test_connections_are_used_again(self):
        """A new one for every call: with 500 editors most of the time went into waiting at the door."""
        for _ in range(5):
            self.assertEqual(self.ask()["last"], 0)
        self.assertEqual(len(self.opened), 1)

    def test_a_connection_that_went_away_is_replaced(self):
        self.ask()
        self.halt()
        self.serve()
        self.assertEqual(self.ask()["last"], 0)
        self.halt()
        with self.assertRaisesRegex(hop.Lost, "连不上"):
            self.ask()
        self.serve()
        self.assertEqual(self.ask()["last"], 0)

    def test_what_the_server_says_no_to(self):
        with self.assertRaisesRegex(hop.Lost, "邀请已失效"):
            self.ask(token="wrong" * 6)
        self.assertEqual(self.ask()["last"], 0)

    def test_an_invitation_never_follows_a_redirect(self):
        with socket.create_server(("127.0.0.1", 0)) as other:
            def once():
                line, _ = other.accept()
                with line:
                    line.recv(65536)
                    line.sendall(f"HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1:{self.port}/v1/enter\r\nContent-Length: 0\r\n\r\n".encode())
            thread = threading.Thread(target=once)
            thread.start()
            with self.assertRaisesRegex(hop.Lost, "302"):
                hop.call(f"http://127.0.0.1:{other.getsockname()[1]}", self.who[0], "/v1/enter", {})
            thread.join(5)
        self.assertEqual(self.opened, [])


# -- twenty editors ------------------------------------------------------------

def build(folder):
    """The app as it is now, with robot.blood in place of the window."""
    work = folder / "robot"
    for package in (ROOT / "app", ROOT / ".fastblood/fast", ROOT / "engine", ROOT / "product/diagram"):
        (work / package.name).mkdir(parents=True)
        for path in package.glob("*.blood"):
            if not path.name.endswith(("_tests.blood", "_bench.blood")):
                (work / package.name / path.name).write_bytes(path.read_bytes())
    (work / "canvascli").mkdir()
    (work / "canvascli/package.blood").write_bytes(native.PACKAGE)
    (work / "canvascli/main.blood").write_bytes((HERE / "robot_main.blood").read_bytes())
    (work / "app/robot.blood").write_bytes((HERE / "robot.blood").read_bytes())
    (work / "workspace.blood").write_bytes(native.WORKSPACE)
    (work / "package.lock").write_bytes((ROOT / "package.lock").read_bytes())
    result = subprocess.run([native.compiler(), "build", "canvascli.main", "--offline", "-o", work / "robot"], cwd=work,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600)
    if result.returncode:
        raise AssertionError(result.stdout.decode()[:3000])
    return work / "robot"


def told(test):
    """A failure among editors says its seed and what each of them did last. Everything else about it is kept on disk."""
    @functools.wraps(test)
    def run(self):
        self.editors, self.began = [], time.monotonic()
        try:
            test(self)
        except Exception as error:
            raise AssertionError(f"{type(error).__name__}: {str(error)[:6000]}\n{self.report()}") from error
    return run


class Editor:
    """One editor, its bridge, and a network that can fail."""

    def __init__(self, exe, folder, number, ai):
        self.number, self.ai, self.cut = number, ai, False
        self.random = random.Random(f"{SEED}-{number}")
        self.events, self.shown = deque(maxlen=5000), None
        folder.mkdir()
        store = Store(folder)
        self.bridge = bridges.Bridge(store, Chat(store, ""), 0)
        self.bridge.start()
        until(lambda: self.bridge.server and self.bridge.serving)
        self.port = self.bridge.server.server_port
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(12)
        self.robot = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.made = self.drops = 0
        self.life = 0
        self.last = self.order("begin", n=SEED * 100 + number, body=str(self.port))

    def order(self, do, life=None, **more):
        with self.lock:
            if life is not None and life != self.life:
                return self.last
            self.robot.stdin.write(json.dumps(dict(do=do, **more), ensure_ascii=False).encode() + b"\n")
            self.robot.stdin.flush()
            self.last = json.loads(self.robot.stdout.readline())
            self.note(do, more)
            for call in self.last["calls"]:
                self.pool.submit(self.carry, call, self.life)
            return self.last

    def note(self, do, more):
        """Every order but the beats that changed nothing."""
        now = {k: self.last.get(k) for k in ("seq", "waiting", "words", "trouble", "note", "online")}
        if do != "beat" or now != self.shown:
            calls = " ".join(f"{c['id']}:{urllib.parse.urlsplit(c['url']).path}" for c in self.last.get("calls", ()))
            # An invitation is not for a log.
            what = "" if do in ("join", "begin", "reopen") else str(more.get("body", ""))[:300]
            self.events.append((time.monotonic(), f"{do} {more.get('id', '')} {what} -> {now} {calls}{' CUT' if self.cut else ''}"))
        self.shown = now

    def carry(self, call, life):
        # Half of the lost calls did arrive, and only their answer is gone.
        lost = self.cut
        body = None
        if not lost or self.random.random() < .5:
            request = urllib.request.Request(call["url"], call["body"].encode() if call["method"] == "POST" else None, {"X-Canvas": "1"})
            try:
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=60) as answer:
                    status, body = answer.status, answer.read().decode()
            except urllib.error.HTTPError as error:
                with error:
                    status, body = error.code, error.read().decode()
            except OSError:
                pass
        if body is None or lost or self.cut:
            self.order("lost", life, id=call["id"])
        else:
            self.order("answer", life, id=call["id"], status=status, body=body)

    def reopen(self):
        with self.lock:
            self.life += 1
        self.order("reopen", body=str(self.port))

    def work(self, end):
        while time.monotonic() < end:
            for _ in range(self.random.randrange(1, 4)):
                self.made += self.order("machine" if self.ai else "person")["mine"]
                time.sleep(self.random.uniform(.05, .3))
            self.order("beat")
            time.sleep(.1)
            self.order("beat")
            dice = self.random.random()
            if self.cut:
                self.cut = dice > .25
            elif dice < .04:
                self.cut = True
                self.drops += 1
            elif dice < .06:
                self.reopen()
        self.cut = False

    def rest(self, seq):
        self.order("beat")
        time.sleep(.1)
        return self.order("beat")["waiting"] == 0 and self.last["seq"] == seq()

    def close(self):
        self.robot.stdin.close()
        self.robot.wait(10)
        self.robot.stdout.close()
        self.pool.shutdown(wait=False, cancel_futures=True)
        # Until nothing writes to the folder any more: the test removes it next.
        self.bridge.close(30)
        self.bridge.chat.close()


class TwoEditors(Served):
    @told
    def test_each_sees_the_other_and_soon_that_they_are_gone(self):
        exe = build(self.tmp)
        a, b = editors = self.editors = [Editor(exe, self.tmp / f"space{i}", i + 1, False) for i in range(2)]
        self.addCleanup(lambda: [e.close() for e in editors])
        for e, name in zip(editors, ("小林", "小周")):
            until(lambda: e.order("beat")["online"])
            until(lambda: not e.order("join", body=f"http://127.0.0.1:{self.port}/j/{self.team.invite('订单 App', name)}")["note"].startswith("请先"))

        def words():
            time.sleep(.5)
            b.order("beat")
            return a.order("beat")["words"]
        try:
            until(lambda: words() == "小周、小林在线 · 已同步", 15)
        except AssertionError:
            self.fail("\n".join(str({k: e.last[k] for k in ("words", "note", "trouble", "seq")}) for e in editors))
        # Nobody comes and goes in the picture while both are there.
        self.assertEqual({words() for _ in range(24)}, {"小周、小林在线 · 已同步"})
        # Counted in looks, two a second: on a computer that stands still for a while nobody's time runs out meanwhile.
        looks = 0
        while a.order("beat")["words"] != "小林在线 · 已同步":
            looks += 1
            self.assertLess(looks, 24, a.last["words"])
            time.sleep(.5)

    @told
    def test_two_who_join_before_either_has_shared(self):
        exe = build(self.tmp)
        editors = self.editors = [Editor(exe, self.tmp / f"space{i}", i + 1, False) for i in range(2)]
        self.addCleanup(lambda: [e.close() for e in editors])
        # Nothing is taken until both have been told that the project is empty.
        both, add = threading.Event(), self.team.add
        self.team.add = lambda *a: both.wait(20) and add(*a)
        for e, name in zip(editors, ("小林", "小周")):
            until(lambda: e.order("beat")["online"])
            e.order("join", body=f"http://127.0.0.1:{self.port}/j/{self.team.invite('订单 App', name)}")
        until(lambda: self.rows("select max(seat) from seats")[0][0] == 2)
        both.set()

        def words():
            time.sleep(.5)
            return [e.order("beat")["words"] for e in editors]
        try:
            until(lambda: words() == ["小周、小林在线 · 已同步"] * 2, 25)
        except AssertionError:
            self.fail("\n".join(str({k: e.last[k] for k in ("words", "note", "trouble", "seq")}) for e in editors))
        self.assertEqual(self.rows("select count(*) from changes")[0][0], 1)
        self.assertEqual(len({e.order("show")["art"] for e in editors}), 1)


class TwentyEditors(Served):
    @told
    def test_everyone_ends_with_the_same_bytes_and_nothing_is_lost(self):
        exe = build(self.tmp)
        editors = self.editors
        self.addCleanup(lambda: [e.close() for e in editors])
        for i in range(CLIENTS):
            name = f"{'助手' if i % 2 else '同事'}{i}"
            e = Editor(exe, self.tmp / f"space{i}", i + 1, bool(i % 2))
            editors.append(e)
            until(lambda: e.order("beat")["online"])
            until(lambda: not e.order("join", body=f"http://127.0.0.1:{self.port}/j/{self.team.invite('订单 App', name)}")["note"].startswith("请先"))
            until(lambda: e.order("beat")["words"].endswith("已同步"))
        seq = lambda: self.rows("select max(seq) from changes")[0][0]  # noqa: E731
        end = time.monotonic() + SECONDS
        with ThreadPoolExecutor(CLIENTS) as pool:
            work = [pool.submit(e.work, end) for e in editors]
            # The server itself goes away for a moment, too.
            time.sleep(SECONDS / 2)
            self.halt()
            time.sleep(2)
            self.serve()
            [w.result() for w in work]
            try:
                until(lambda: all(list(pool.map(lambda e: e.rest(seq), editors))), 90)
            except AssertionError:
                self.fail("\n".join(f"{e.number}: {dict(e.last, calls=[c['url'] for c in e.last['calls']])}" for e in editors) + f"\nserver: {seq()}")
            shown = list(pool.map(lambda e: e.order("show"), editors))
        for what in ("art", "remarks"):
            other = [e.number for e, s in zip(editors, shown) if s[what] != shown[0][what]]
            self.assertEqual(other, [], f"other {what} than editor 1")
        changes = [json.loads(b) for (b,) in self.rows("select body from changes order by seq")]
        here = {c["id"] for c in changes}
        written = {n["id"]: c for c in changes for o in c["ops"] for n in o.get("notes", [])}
        remarks = json.loads(shown[0]["remarks"])
        self.assertEqual({r["id"] for r in remarks}, set(written))
        for r in remarks:
            self.assertEqual((r["by"], r["at"]), (written[r["id"]]["by"]["name"], written[r["id"]]["at"]))
        self.assertEqual([c["seq"] for c in changes], list(range(1, len(changes) + 1)))
        for i, one in enumerate(shown):
            own = {e["id"] for e in one["log"] if e["id"].startswith("s")}
            self.assertLessEqual(own, here, "a change is missing on the server")
        for c in changes:
            by = c["by"]
            self.assertTrue(by["name"] and by["id"] and c["at"] and c["label"], c["id"])
            self.assertTrue(by["kind"] == "user" or by["for"])
            self.assertNotEqual(c["label"], "其他修改", json.dumps(dict(id=c["id"], by=by, ops=c["ops"]), ensure_ascii=False)[:2000])
        # The rule again, worked out from the whole record.
        for c in changes:
            theirs = [o for d in changes[c["base"]:c["seq"] - 1] if (c["undo"] or d["by"]["kind"] == "user") and d["id"].split("-")[0] != c["id"].split("-")[0] for o in d["ops"]]
            self.assertEqual(c["held"], rules.held(c["ops"], theirs) if c["by"]["kind"] == "ai" or c["undo"] else [])
        ai = [c for c in changes if c["by"]["kind"] == "ai"]
        rest = sum(c["label"] == "其他修改" for c in changes)
        self.assertGreater(len(remarks), SECONDS / 10)
        print(f"\nseed {SEED}: {len(changes)} changes, {len(remarks)} remarks, {len(ai)} by assistants, {sum(bool(c['held']) for c in ai)} held back in part, "
              f"{sum(e.drops for e in editors)} disconnects, {rest} without words, {len(shown[0]['art'])} bytes each")
        self.assertGreater(len(changes), SECONDS)
        self.assertGreater(len(ai), SECONDS / 4)
        self.assertGreater(sum(e.drops for e in editors), 0)
        self.assertEqual(rest, 0)



if __name__ == "__main__":
    unittest.main()
