"""What a person is told when no assistant can work, with stand-ins that print what the real programs print."""
import json
import os
from pathlib import Path
import subprocess
import threading
import unittest
from unittest import mock

import health
import sessions
import test_server
from test_server import Case, until
import models

# A stand-in for either program. A file beside it says how it is, so that this can change while the server runs.
PROGRAM = """#!%s
import json, os, sys, time
name, args = os.path.basename(sys.argv[0]), sys.argv[1:]
mode = open(sys.argv[0] + ".mode").read()
with open(sys.argv[0] + ".asked", "a") as asked: asked.write(" ".join(args[:2]) + "\\n")
while mode == "slow":
    time.sleep(.05)
    mode = open(sys.argv[0] + ".mode").read()
def end(text="", code=1, out=""):
    if out: print(out, flush=True)
    if text: print(text, file=sys.stderr, flush=True)
    sys.exit(code)
def say(**event): print(json.dumps(event), flush=True)
# Killed, not a fault of its own: a segmentation fault makes macOS show "Python quit unexpectedly" on the screen.
if mode == "crash": os.kill(os.getpid(), 9)
if args == ["--version"]: end(code=0, out="1.0.0")
if name == "codex":
    if args == ["login", "status"]: end("Not logged in") if mode in ("out", "key") else end("Logged in using ChatGPT", 0)
    if args == ["debug", "models"]:
        end(code=0, out=json.dumps(dict(models=[dict(slug="gpt-a", display_name="GPT A", visibility="list", supported_reasoning_levels=[dict(effort="low")])])))
    if mode in ("out", "stale"): end(out=json.dumps(dict(type="turn.failed", error=dict(message="401 Unauthorized: Missing bearer"))))
    if mode == "old": end("error: unexpected argument '--strict-config' found", 2)
    if mode == "mute": time.sleep(60)
    say(type="thread.started", thread_id="t")
    if mode == "limit": end(out=json.dumps(dict(type="turn.failed", error=dict(message="You've hit your usage limit. Upgrade to Pro, or try again in 3 hours 12 minutes."))))
    if mode == "offline":
        say(type="error", message="Reconnecting... waiting for network (Connection failed: error sending request)")
        while open(sys.argv[0] + ".mode").read() == "offline": time.sleep(.05)
    say(type="item.completed", item=dict(type="agent_message", text="hello"))
    end(code=0)
if args == ["models"]:
    print("Fetching available models...")
    if mode == "out": end("Error: Please sign in to view available models. Launch the CLI without arguments to sign in.")
    if mode == "offline": end("Error: failed to fetch models: dial tcp: lookup example.test: no such host")
    if mode == "old": end("Error: unknown command \\"models\\" for \\"agy\\"")
    end(code=0, out="gemini-4-neon-low\\tGemini Neon (Low)\\ngemini-4-hydrogen-low\\tGemini Hydrogen (Low)")
if mode == "out": end("Error: authentication required. Run 'agy login' or 'agy' to log in, then retry.")
if mode == "mute": time.sleep(60)
say(event="init", init={})
for line in sys.stdin:
    mode = open(sys.argv[0] + ".mode").read()
    if mode == "limit": end(out=json.dumps(dict(event="result", result=dict(status="ERROR", error="You have exhausted your capacity on this model. Your quota will reset after 3h12m5s."))))
    answer = json.dumps(dict(reply="hello"))
    say(event="step_update", step_update=dict(text_delta=answer))
    say(event="result", result=dict(status="SUCCESS", response=answer))
""" % test_server.sys.executable
NO_NETWORK = "#!/bin/sh\nprintf 'Network information\\n\\nIPv4 network interface information\\n   No IPv4 states found\\n\\nNetwork interfaces:\\n'\n"


class Told(Case):
    def put(self, **modes):
        for name, mode in modes.items():
            path = self.bin / name
            fresh = path.with_name(f".{name}")
            fresh.write_text(mode)
            os.replace(fresh, f"{path}.mode")
            if not path.exists():
                fresh.write_text(PROGRAM)
                fresh.chmod(0o755)
                os.replace(fresh, path)

    def network(self, on):
        path = self.bin / "scutil"
        path.write_text(NO_NETWORK if not on else "#!/bin/sh\nprintf 'Network information\\nNetwork interfaces: en0\\n'\n")
        path.chmod(0o755)

    def state(self):
        return self.http("GET", "/v1/state")[1]

    def need(self, state):
        return until(lambda: (n := self.state().get("need")) and n["state"] == state and n)

    def settled(self):
        """The first look at every program is over."""
        return until(lambda: (s := self.state()) and all(h["models"][0]["id"] for h in s["agents"] if h["ready"]) and s)

    def say(self, text="hi", **more):
        return self.http("POST", "/v1/chat", dict(text=text, session="", **more))[1]

    def runs(self):
        items = self.http("GET", "/v1/inbox?after=0")[1]["items"]
        return {b["run"]: b for b in (json.loads(i["body"]) for i in items if i["kind"] == "run")}

    def last(self, state):
        return until(lambda: (r := list(self.runs().values())) and all(b["state"] == state for b in r) and r, 30)

    def test_nothing_installed(self):
        self.bridge()
        need = self.need("missing")
        self.assertIn("没有找到", need["say"])
        self.assertIn("反重力", need["say"])
        self.assertIn("Codex", need["say"])
        self.assertEqual(need["command"], "curl -fsSL https://antigravity.google/cli/install.sh | bash")
        said = self.say()
        self.assertEqual((said["ok"], said["error"], self.messages()), (False, need["say"], []))
        self.put(agy="ok")
        until(lambda: "need" not in self.state())

    def test_signed_out_and_noticed_when_that_is_over(self):
        for name, words, command in (("agy", "反重力", "agy login"), ("codex", "Codex", "codex login")):
            with self.subTest(name):
                self.put(**{name: "out"})
                p = self.bridge()
                need = self.need("out")
                self.assertIn(words, need["say"])
                self.assertIn("登录", need["say"])
                self.assertEqual(need["command"], command)
                helper = next(h for h in self.state()["agents"] if h["id"] == name)
                self.assertEqual((helper["ready"], helper["why"]), (False, "还没有登录"))
                # Nothing is begun, so the words stay in the box.
                self.assertEqual(self.say(), dict(ok=False, error=need["say"]))
                self.assertEqual(self.say(**{"with": [dict(agent=name, model="", level="")]}), dict(ok=False, error=need["say"]))
                self.assertEqual(self.runs(), {})
                self.put(**{name: "ok"})
                until(lambda: "need" not in self.state())
                self.assertTrue(self.say()["ok"])
                self.last("done")
                p.terminate()
                p.wait(10)
                (self.bin / name).unlink()
                test_server.shutil.rmtree(self.space / ".canvas")

    def test_codex_with_a_key_needs_no_login(self):
        # "codex login status" does not count such a key, and "codex exec" takes it.
        os.environ["CODEX_API_KEY"] = "not-a-key"
        self.addCleanup(os.environ.pop, "CODEX_API_KEY")
        self.put(codex="key")
        self.bridge()
        self.settled()
        self.assertNotIn("need", self.state())
        self.assertTrue(self.say()["ok"])
        self.last("done")

    def test_one_that_works_is_enough(self):
        self.put(agy="out", codex="ok")
        self.bridge()
        until(lambda: not self.state()["agents"][0]["ready"])
        state = self.settled()
        self.assertNotIn("need", state)
        self.assertEqual(state["agent"], "codex")
        self.assertTrue(self.say()["ok"])
        self.assertEqual(self.last("done")[0]["by"]["agent"], "codex")
        # The one that was chosen by hand is not, and the way on is to choose the other.
        said = self.say(**{"with": [dict(agent="agy", model="", level="")]})
        self.assertEqual((said["ok"], said["error"]), (False, "反重力还没有登录。换成 Codex 的模型就能画。"))

    def test_out_of_quota(self):
        for name, words, other, command in (("agy", "反重力", "codex", "codex login"), ("codex", "Codex", "agy", "agy login")):
            with self.subTest(name):
                self.put(**{name: "limit"})
                p = self.bridge()
                self.settled()
                self.assertTrue(self.say(directions=3)["ok"])
                spaced = words + " " * (words == "Codex")
                error, = {r["error"] for r in self.last("failed")}
                self.assertIn(f"{spaced}的额度用完了，约 3 小时后恢复", error)
                self.assertIn("重试", error)
                # Three directions met the same wall. It is said once, on the runs, and not again below them.
                self.assertEqual([m["role"] for m in self.messages()], ["user"])
                need = self.need("limited")
                self.assertIn("约 3 小时后恢复", need["say"])
                self.assertEqual(need["command"], "")
                # The other program is there, only not signed in: that is the quicker way on.
                self.put(**{other: "out"})
                until(lambda: self.state().get("need", {}).get("command") == command)
                # With another one that works, the same request goes there.
                self.put(**{other: "ok"})
                until(lambda: "need" not in self.state())
                run = next(iter(self.runs()))
                self.assertEqual(self.http("POST", "/v1/retry", dict(run=run, key=""))[1], dict(ok=True))
                until(lambda: self.runs()[run]["state"] == "done")
                self.assertEqual(self.runs()[run]["by"]["agent"], other)
                p.terminate()
                p.wait(10)
                (self.bin / "agy").unlink()
                (self.bin / "codex").unlink()
                test_server.shutil.rmtree(self.space / ".canvas")

    def test_offline_at_the_start(self):
        self.put(agy="ok")
        self.network(False)
        self.bridge()
        need = self.need("offline")
        self.assertIn("没有网络", need["say"])
        self.assertEqual(need["command"], "")
        self.network(True)
        until(lambda: "need" not in self.state())

    def test_offline_while_it_works(self):
        self.put(codex="offline")
        self.bridge()
        self.settled()
        self.assertTrue(self.say()["ok"])
        held = until(lambda: next((r for r in self.runs().values() if r.get("hold")), None))
        self.assertEqual((held["state"], held["hold"]), ("working", "没有网络，连上后自动继续"))
        self.put(codex="ok")
        self.assertFalse(self.last("done")[0].get("hold"))

    def test_signed_out_in_the_middle(self):
        self.put(codex="ok")
        self.bridge()
        self.settled()
        self.put(codex="out")
        self.assertTrue(self.say()["ok"])
        self.assertIn("Codex 还没有登录", self.last("failed")[0]["error"])
        # How the program is stands on the run. It is not said a second time.
        self.assertEqual([m["role"] for m in self.messages()], ["user"])
        self.assertEqual(self.need("out")["command"], "codex login")

    def one(self, name, path="/v1/state"):
        return next((h for h in self.http("GET", path)[1]["agents"] if h["id"] == name), None)

    def look(self):
        self.assertEqual(self.http("POST", "/v1/look", {}), (200, dict(ok=True)))

    def test_every_assistant_says_how_it_is_and_what_mends_it(self):
        self.put(codex="slow")
        self.bridge()
        codex = self.one("codex")
        self.assertEqual((codex["state"], codex["fix"], codex["ready"]), ("looking", "", True))
        # The editor takes a number or nothing, no null.
        self.assertNotIn("looked", codex)
        agy = self.one("agy")
        self.assertEqual((agy["state"], agy["fix"], agy["ready"], agy["why"]), ("missing", health.INSTALL, False, "没有安装"))
        self.assertIsNone(self.one("pi"))
        for mode, state, fix, ready in (("out", "out", "codex login", False), ("ok", "ready", "", True)):
            self.put(codex=mode)
            codex = until(lambda: (h := self.one("codex"))["state"] == state and h)
            self.assertEqual((codex["fix"], codex["ready"]), (fix, ready))
            self.assertIs(type(codex["looked"]), int)
            self.assertLess(codex["looked"], 10)
        self.put(agy="old")
        self.assertEqual(until(lambda: (h := self.one("agy"))["state"] == "old" and h)["fix"], "agy update")

    def test_a_look_that_is_asked_for_is_taken_at_once_and_only_once(self):
        self.put(codex="ok")
        self.bridge()
        listed = until(lambda: (h := self.one("codex"))["state"] == "ready" and h["models"][0]["id"] and h["models"])
        # Well since a moment ago: by itself this is looked at in an hour.
        asked = self.bin / "codex.asked"
        asked.unlink()
        self.put(codex="slow")
        self.look()
        self.look()
        codex = self.one("codex")
        self.assertEqual((codex["state"], codex["ready"], codex["models"]), ("looking", True, listed))
        until(asked.exists)
        self.look()
        self.put(codex="ok")
        until(lambda: self.one("codex")["state"] == "ready")
        self.assertEqual(asked.read_text().splitlines(), ["login status", "debug models"])
        self.put(codex="out")
        self.look()
        until(lambda: self.one("codex")["state"] == "out")

    def test_a_run_that_finds_nobody_signed_in_says_so_at_once(self):
        self.put(codex="ok")
        self.bridge()
        self.settled()
        # "login status" still believes in it, only the service does not.
        self.put(codex="stale")
        self.assertTrue(self.say()["ok"])
        self.last("failed")
        codex = self.one("codex")
        self.assertEqual((codex["state"], codex["fix"], codex["ready"]), ("out", "codex login", False))
        # Nobody is locked out by it for long.
        until(lambda: self.one("codex")["state"] == "ready")
        self.assertTrue(self.say()["ok"])

    def test_who_waits_at_the_list_sees_soon_that_somebody_signed_in(self):
        with mock.patch.object(models.time, "monotonic", lambda: 10000.0):
            seen = models.Look()
            seen.state, seen.since = "out", 100.0
            self.assertEqual((models.pause(seen, True, False), models.pause(seen, True, True)), (models.RARE, models.SOON))
            seen.state = ""
            self.assertEqual((models.pause(seen, True, True), models.pause(seen, False, True)), (models.SELDOM, models.LATER))
        self.put(codex="out")
        self.bridge()
        until(lambda: self.one("codex", "/v1/state?watch=1")["state"] == "out")
        self.put(codex="ok")
        until(lambda: self.one("codex", "/v1/state?watch=1")["state"] == "ready", 15)

    def test_too_old(self):
        self.put(agy="old")
        self.bridge()
        need = self.need("old")
        self.assertIn("反重力的版本太旧", need["say"])
        self.assertEqual(need["command"], "agy update")

    def test_too_old_is_only_found_out_by_a_run(self):
        self.put(codex="old")
        self.bridge()
        self.settled()
        self.assertTrue(self.say()["ok"])
        self.assertIn("Codex 的版本太旧", self.last("failed")[0]["error"])
        self.assertEqual(self.need("old")["command"], "codex update")
        # Another program under the same name is a new chance.
        (self.bin / "codex").unlink()
        self.put(codex="ok")
        until(lambda: "need" not in self.state())

    def test_codex_without_node(self):
        path = self.bin / "codex"
        path.write_text("#!/usr/bin/env node\n")
        path.chmod(0o755)
        self.bridge()
        need = self.need("node")
        self.assertIn("Node.js", need["say"])
        self.assertIn("nodejs.org", need["step"])
        self.assertFalse(self.say()["ok"])

    def test_it_crashes(self):
        for name, words in (("agy", "反重力"), ("codex", "Codex")):
            with self.subTest(name):
                self.put(**{name: "crash"})
                p = self.bridge()
                need = self.need("broken")
                self.assertIn(words, need["say"])
                self.assertIn("打不开", need["say"])
                self.assertEqual(need["command"], name)
                self.put(**{name: "ok"})
                until(lambda: "need" not in self.state())
                p.terminate()
                p.wait(10)
                (self.bin / name).unlink()

    def test_it_never_says_a_word(self):
        self.put(agy="mute", codex="mute")
        path = f"{self.bin}:/usr/bin:/bin"
        with mock.patch.dict(os.environ, PATH=path, TMPDIR=str(self.tmp)), mock.patch.object(sessions, "MUTE", .5):
            for words, one in (("反重力", lambda: sessions.Sure(lambda: sessions.Agy("gemini-4-neon-low"))), ("Codex", sessions.Codex)):
                with self.subTest(words), self.assertRaises(sessions.Mute) as told:
                    session = one()
                    try:
                        session.ask("x", threading.Event(), 20)
                    finally:
                        session.close()
                self.assertIn(f"{words}没有回应".replace("Codex", "Codex "), str(told.exception))
                self.assertIn("重试", str(told.exception))


class Ending(unittest.TestCase):
    """What is written after the end would land in a folder that somebody may be moving, copying or removing."""

    def setUp(self):
        tmp = test_server.tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = test_server.Store(tmp.name)

    def bridge(self):
        served = test_server.bridges.Bridge(self.store, None, 0)
        served.start()
        until(lambda: served.server and served.serving)
        line = test_server.http.client.HTTPConnection("127.0.0.1", served.server.server_port, timeout=10)
        self.addCleanup(line.close)
        self.addCleanup(served.close)
        return served, line

    def post(self, line):
        line.request("POST", "/v1/result", json.dumps(dict(seq=1, id="a", status="accepted")), {"X-Canvas": "1"})
        return line.getresponse()

    def test_a_bridge_ends_after_the_request_it_is_at(self):
        served, line = self.bridge()
        begun, written = threading.Event(), []

        def slow(*_):
            begun.set()
            threading.Event().wait(1)
            written.append(1)
        with mock.patch.object(self.store, "result", slow), mock.patch.object(test_server.bridges.links, "accepted"), \
                mock.patch.object(test_server.bridges.links, "settle"):
            asks = threading.Thread(target=lambda: self.post(line).read())
            asks.start()
            begun.wait(10)
            served.close()
            self.assertEqual(written, [1])
            asks.join(10)

    def test_a_connection_that_is_still_open_changes_nothing_any_more(self):
        served, line = self.bridge()
        with mock.patch.object(self.store, "result") as result, mock.patch.object(test_server.bridges.links, "accepted"), \
                mock.patch.object(test_server.bridges.links, "settle"):
            self.assertEqual(self.post(line).read(), b'{"ok":true}')
            served.close()
            with self.assertRaises((OSError, test_server.http.client.HTTPException)):
                self.post(line)
            self.assertEqual(result.call_count, 1)

    def test_a_list_of_models_that_comes_too_late_is_not_kept(self):
        catalog, begun, go = models.Catalog(self.store), threading.Event(), threading.Event()

        def ask(*_):
            begun.set()
            go.wait(10)
            return "gemini-4-neon-low\tGemini Neon (Low)", "", 0
        with mock.patch.object(models.shutil, "which", lambda name: "/bin/echo" if name == "agy" else None), mock.patch.object(catalog, "ask", ask):
            catalog.refresh()
            begun.wait(10)
            threading.Timer(.5, go.set).start()
            catalog.close()
            self.assertFalse(catalog.seen["agy"].thread.is_alive())
        self.assertFalse((self.store.root / models.KEPT).exists())


class Words(unittest.TestCase):
    def test_what_a_program_says_about_itself(self):
        for text, code, state in (("Not logged in", 1, "out"), ("Error: Please sign in to view available models.", 1, "out"),
                                  ("error: unrecognized subcommand 'models'", 2, "old"), ("flags provided but not defined: -no-server", 2, "old"),
                                  ("dial tcp: lookup x: no such host", 1, "offline"), ("", -11, "broken"), ("env: node: No such file or directory", 127, "broken"),
                                  ("something else", 1, "?"), ("", 0, "")):
            self.assertEqual(health.meaning(text, code), state, text)

    def test_quota_is_not_a_short_wait(self):
        for text, kind, words in (("You've hit your usage limit. Try again in 2 days 3 hours.", sessions.Spent, "约 2 天后恢复"),
                                  ("You have exhausted your capacity on this model. Your quota will reset after 41m2s.", sessions.Spent, "约 41 分钟后恢复"),
                                  ("Your quota will reset after 12s.", sessions.Busy, ""), ("429 RESOURCE_EXHAUSTED", sessions.Busy, ""),
                                  ("Quota exceeded. Check your plan and billing details.", sessions.Spent, "额度用完了")):
            told = sessions.explain("agy", text, 1)
            self.assertIs(type(told), kind, text)
            self.assertIn(words, str(told))

    def test_every_sentence_is_whole_and_has_one_step(self):
        for state in ("missing", "out", "limited", "offline", "old", "broken"):
            need = health.words(state, "agy")
            self.assertTrue(need["say"].endswith("。") and need["step"].endswith("。"), need)
            self.assertLess(len(need["say"]), 40)
            self.assertNotRegex(need["say"] + need["step"], r"退出码|MCP|\.py|桥")


if __name__ == "__main__":
    unittest.main()
