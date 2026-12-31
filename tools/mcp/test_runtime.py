"""The assistant that comes with the app, with a stand-in program and a stand-in model service. No real key and no real service."""
import http.server
import json
import os
from pathlib import Path
import sys
import threading
import time
from unittest import mock

import test_pi
from test_server import HERE, Case, until  # Finds the other modules.
import health
import models
import runtime
import sessions

KEY = "sk-StandInKey0123456789abcdef"
PROGRAM = test_pi.PI.replace('os.environ["FAKE_LOG"]', 'sys.argv[0] + ".log"').replace("cwd=os.getcwd()", "cwd=os.getcwd(), env=dict(os.environ)").replace(
    '    if "LIMIT" in prompt:', """    key = next((v for k, v in os.environ.items() if k.endswith("_API_KEY")), "")
    if "REFUSED" in prompt: failed("401: Incorrect API key provided: " + key)
    if "FUNDS" in prompt: failed('402: {"error":{"message":"Insufficient Balance"}} ' + key)
    if "REGION" in prompt: failed("403 Country, region, or territory not supported")
    if "ODD" in prompt: print("noise " + key, file=sys.stderr, flush=True); failed("something odd about " + key + " and sk-Stand***cdef")
    if "SLOW" in prompt:
        for _ in range(12): say(type="message_update", assistantMessageEvent=dict(type="text_delta", contentIndex=1, delta="x")); time.sleep(.25)
    if "HANG" in prompt: time.sleep(60)
    if "LIMIT" in prompt:""", 1)
CURL = """#!%s
import json, os, sys
with open(sys.argv[0] + ".log", "a") as out: out.write(json.dumps(sys.argv[1:]) + "\\n")
os.execv("/usr/bin/curl", ["curl"] + sys.argv[1:])
""" % sys.executable
# What serve.py does for the app, with the services at another address.
START = """import os, sys
sys.path.insert(0, %r)
import runtime, server
runtime.begin(%r, curl=%r, at=%r)
sys.stderr = server.Log()
server.main()
"""


class Service(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.asked.append((self.path, dict(self.headers)))
        self.server.hold.wait(20)
        status, body = self.server.answer
        data = json.dumps(body).encode()
        self.send_response(status)
        if status == 302:
            self.send_header("Location", "/elsewhere")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class Alone(Case):
    def setUp(self):
        super().setUp()
        self.service = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Service)
        self.service.daemon_threads = True
        self.service.asked, self.service.hold, self.service.answer = [], threading.Event(), (200, dict(is_available=True, data=[]))
        self.service.hold.set()
        threading.Thread(target=self.service.serve_forever, args=(.05,), daemon=True).start()
        self.addCleanup(self.service.server_close)
        self.addCleanup(self.service.shutdown)
        self.addCleanup(self.service.hold.set)
        self.at = f"http://127.0.0.1:{self.service.server_port}"
        self.app = self.tmp / "app"
        self.app.mkdir()
        self.program, self.curl, self.data = self.app / "program", self.app / "curl", self.tmp / "data"
        for path, text in ((self.program, PROGRAM), (self.curl, CURL)):
            path.write_text(text)
            path.chmod(0o755)
        Path(f"{self.program}.mode").write_text("ok")
        (self.app / "server.py").write_text(START % (str(HERE), str(self.data), str(self.curl), self.at))
        env = mock.patch.dict(os.environ, BC_RUNTIME=str(self.program), OPENAI_API_KEY="PERSONS", DEEPSEEK_API_KEY="PERSONS", AWS_PROFILE="PERSONS",
                              PI_CODING_AGENT_DIR=str(self.tmp / "persons"))
        env.start()
        self.addCleanup(env.stop)
        self.answers = []

    def http(self, *args, **more):
        answer = super().http(*args, **more)
        self.answers.append(answer)
        return answer

    def bridge(self, *args):
        self.server = self.spawn("--bridge-only", *args, tools=self.app)
        self.ready()
        return self.server

    def state(self):
        return self.http("GET", "/v1/state")[1]

    def own(self):
        return self.state()["builtin"]

    def helper(self):
        return next((h for h in self.state()["agents"] if h["id"] == "builtin"), None)

    def key(self, **body):
        return self.http("POST", "/v1/key", body)

    def fill(self, service="deepseek", key=KEY, check=False):
        self.assertEqual(self.key(do="set", service=service, key=key, check=check), (200, dict(ok=True)))

    def checked(self):
        return until(lambda: not (o := self.own())["checking"] and o)

    def say(self, text, chosen=True):
        return self.http("POST", "/v1/chat", dict(text=text, session="", **({"with": [dict(agent="builtin", model="", level="")]} if chosen else {})))[1]

    def runs(self):
        items = self.http("GET", "/v1/inbox?after=0")[1]["items"]
        return list({b["run"]: b for b in (json.loads(i["body"]) for i in items if i["kind"] == "run")}.values())

    def last(self, state):
        return until(lambda: (r := self.runs()) and all(b["state"] == state for b in r) and r, 30)

    def ended(self, text):
        """The run of a new request, once it is over."""
        before = {b["run"] for b in self.runs()}
        self.assertTrue(self.say(text)["ok"], text)
        return until(lambda: next((b for b in self.runs() if b["run"] not in before and b["state"] in ("done", "failed")), None), 30)

    def rows(self):
        path = Path(f"{self.program}.log")
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


class Keys(Alone):
    def test_without_a_key_it_is_listed_and_says_so(self):
        self.bridge()
        self.assertEqual(self.helper(), dict(id="builtin", name="内置", ready=False, why="未填密钥", state="key", fix="", models=[], reference=0))
        own = self.own()
        self.assertEqual({k: v for k, v in own.items() if k != "services"}, dict(service="", ready=False, checking=False, failed="", say=""))
        self.assertEqual([s["name"] for s in own["services"]], ["DeepSeek", "Kimi", "通义千问", "智谱", "MiniMax", "OpenAI", "Gemini", "OpenRouter"])
        self.assertEqual(own["services"][0], dict(id="deepseek", name="DeepSeek", page="https://platform.deepseek.com/api_keys"))
        self.assertEqual(self.state()["need"]["state"], "missing")
        said = self.say("hi")
        self.assertEqual((said["ok"], said["error"]), (False, "内置还没有填密钥。在模型菜单里选「内置」，填入一家服务的密钥。"))
        self.assertEqual(self.service.asked, [])

    def test_a_key_is_checked_only_when_it_is_saved(self):
        self.bridge()
        self.fill()
        self.assertTrue(self.own()["ready"])
        self.assertEqual(self.service.asked, [])
        self.service.hold.clear()
        self.fill(check=True)
        self.assertTrue(self.own()["checking"])
        self.service.hold.set()
        self.assertEqual({k: v for k, v in self.checked().items() if k != "services"}, dict(service="deepseek", ready=True, checking=False, failed="", say=""))
        (path, headers), = self.service.asked
        self.assertEqual((path, headers["Authorization"]), ("/user/balance", f"Bearer {KEY}"))
        helper = self.helper()
        self.assertEqual((helper["ready"], helper["state"], helper["models"][0]["id"]), (True, "ready", "deepseek/deepseek-flash"))

    def test_what_is_wrong_with_a_key_is_told_and_the_old_one_stays(self):
        self.bridge()
        self.fill()
        for service, answer, failed in (
                ("deepseek", (401, dict(error=dict(message=f"Your api key {KEY} is invalid"))), "refused"),
                ("deepseek", (200, dict(is_available=False)), "funds"),
                ("kimi", (200, dict(data=dict(available_balance=0))), "funds"),
                ("kimi", (429, dict(error=dict(type="exceeded_current_quota_error"))), "funds"),
                ("openai", (403, dict(error=dict(message="Country, region, or territory not supported"))), "region"),
                ("gemini", (400, dict(error=dict(message="User location is not supported for the API use."))), "region"),
                ("gemini", (400, dict(error=dict(message="API key not valid", details=[dict(reason="API_KEY_INVALID")]))), "refused"),
                ("openrouter", (200, dict(data=dict(limit_remaining=0))), "funds"),
                ("minimax", (302, {}), "service"),
                ("qwen", (404, {}), "service"),
                ("openai", (500, {}), "service")):
            with self.subTest(service=service, failed=failed):
                self.service.answer = answer
                self.fill(service, "sk-another", True)
                own = self.checked()
                self.assertEqual((own["failed"], own["service"], own["ready"]), (failed, "deepseek", True))
                self.assertTrue(own["say"])
        self.assertNotIn("/elsewhere", [path for path, _ in self.service.asked])

    def test_a_key_that_the_service_let_in_is_good(self):
        self.bridge()
        # Where no list of models is documented, being let in is the answer. A key may also be allowed to ask models but not to list them.
        for service, answer in (("zhipu", (404, {})), ("openai", (403, dict(error=dict(message="Missing scopes: api.model.read"))))):
            self.service.answer = answer
            self.fill(service, check=True)
            own = self.checked()
            self.assertEqual((own["service"], own["ready"], own["failed"]), (service, True, ""))

    def test_no_connection(self):
        self.bridge()
        self.service.shutdown()
        self.service.server_close()
        self.fill(check=True)
        self.assertEqual(self.checked()["failed"], "offline")
        self.assertFalse(self.own()["ready"])

    def test_requests_that_are_not_right(self):
        self.bridge()
        for body in (dict(do="set", service="nobody", key=KEY, check=True), dict(do="set", service="deepseek", key="", check=True), dict(do="other"),
                     dict(do="set", service="deepseek", key="two\nlines", check=True), dict(do="set", service="deepseek", key='a"b', check=True),
                     dict(do="set", service="deepseek", key="k" * 600, check=True), dict(do="set", service="deepseek", key=KEY)):
            status, answer = self.key(**body)
            self.assertEqual((status, answer["ok"]), (400, False))
            self.assertNotIn(KEY, json.dumps(answer))
        self.assertEqual(self.http("POST", "/v1/key", dict(do="forget"), {"Origin": "https://x.test"})[0], 403)

    def test_the_page_for_a_key_opens_from_the_list_only(self):
        page, browser = self.tmp / "page", self.bin / "browser"
        browser.write_text(f"#!/bin/sh\necho \"$1\" >> '{page}'\n")
        browser.chmod(0o755)
        with mock.patch.dict(os.environ, BROWSER=str(browser)):
            self.bridge()
        for bad in ("nobody", "https://example.com", "", 3, None):
            self.assertEqual(self.http("POST", "/v1/guide", dict(service=bad))[0], 400, bad)
        self.assertEqual(self.http("POST", "/v1/guide", dict(service="kimi")), (200, dict(ok=True)))
        self.assertEqual(page.read_text().split(), ["https://platform.kimi.com/console/api-keys"])

    def test_only_a_server_of_the_app_takes_one(self):
        self.spawn("--bridge-only")
        self.ready()
        self.assertFalse(self.key(do="set", service="deepseek", key=KEY, check=False)[1]["ok"])
        self.assertNotIn("builtin", self.state())
        self.assertIsNone(self.helper())

    def test_forgetting_stops_the_work(self):
        self.bridge()
        self.fill()
        self.assertTrue(self.say("HANG")["ok"])
        until(lambda: self.rows())
        self.assertEqual(self.key(do="forget"), (200, dict(ok=True)))
        self.last("stopped")
        self.assertEqual((self.helper()["state"], self.own()["service"]), ("key", ""))

    def test_the_key_is_nowhere_but_in_the_one_variable(self):
        self.bridge()
        self.service.answer = (401, dict(error=dict(message=f"Incorrect API key provided: {KEY}")))
        self.fill(check=True)
        self.checked()
        self.service.answer = (200, dict(is_available=True))
        self.fill(check=True)
        self.checked()
        for text, state in (("DRAW", "done"), ("ODD", "failed"), ("FUNDS", "failed"), ("REFUSED", "failed")):
            self.assertEqual(self.ended(text)["state"], state)
        rows = self.rows()
        self.assertTrue(rows)
        for row in rows:
            self.assertEqual([k for k, v in row["env"].items() if KEY in v], ["DEEPSEEK_API_KEY"])
            self.assertNotIn("PERSONS", json.dumps(row["env"]))
            self.assertEqual(row["env"]["PI_CODING_AGENT_DIR"], str(self.data))
            self.assertNotEqual(row["env"]["HOME"], os.environ["HOME"])
            self.assertNotIn(KEY, " ".join(row["args"]))
            for off in sessions.PI_ALONE:
                self.assertIn(off, row["args"])
        self.server.terminate()
        self.server.wait(10)
        noise = self.server.stderr.read().decode()
        everything = [noise, json.dumps(self.answers), Path(f"{self.curl}.log").read_text()]
        everything += [p.read_text(errors="replace") for p in self.tmp.rglob("*") if p.is_file() and self.program.name not in p.name]
        for text in everything:
            # Nor a part that a service left in its complaint.
            self.assertNotIn(KEY, text)
            self.assertNotIn("sk-Stand***", text)


class Turns(Alone):
    """Who is asked when nobody was chosen."""

    def test_it_draws_alone_once_it_has_a_key(self):
        self.bridge()
        self.fill()
        state = self.state()
        self.assertEqual(state["agent"], "builtin")
        self.assertNotIn("need", state)
        self.assertTrue(self.say("DRAW", False)["ok"])
        for run in self.last("done"):
            self.assertEqual((run["by"]["agent"], run["by"]["model"]), ("builtin", "DeepSeek V4.1 Flash"))
        args = self.rows()[0]["args"]
        self.assertEqual([args[args.index(k) + 1] for k in ("--model", "--thinking")], ["deepseek/deepseek-flash", "low"])

    def test_another_assistant_that_is_ready_comes_first(self):
        self.install("codex")
        self.bridge()
        self.fill()
        self.assertEqual(self.state()["agent"], "codex")

    def test_it_never_takes_over_by_itself(self):
        import agent
        from store import Store
        with mock.patch.object(runtime, "HERE", runtime.Runtime(self.data, str(self.program))):
            runtime.HERE.set("deepseek", KEY, False)
            chat = agent.Chat(Store(self.space), None)
            self.addCleanup(chat.close)
            how = dict(agy="missing", codex="")
            plain = chat.catalog.state
            chat.catalog.state = lambda a: how.get(a) if a in how else plain(a)
            codex = dict(agent="codex", model="", level="", name="")
            for state, used in (("", "codex"), ("limited", "codex"), ("offline", ""), ("out", "builtin"), ("missing", "builtin")):
                how["codex"] = state
                with self.subTest(state):
                    self.assertEqual(chat.available(), used)
                    # A run of another assistant that is tried again never costs the person's own money.
                    self.assertEqual(chat.now(codex, True), codex)
            how["codex"] = "missing"
            with mock.patch.object(models, "searching", lambda: True):  # Perhaps it is only not found yet.
                self.assertEqual(chat.available(), "")
            how["codex"] = "out"
            chat.catalog.refused["codex"] = time.monotonic() + 60  # It failed a moment ago.
            self.assertEqual(chat.available(), "")
            how["codex"] = "offline"
            error, _, _ = chat.start("hi")
            self.assertEqual(error, "Codex 连不上它的服务。内置用的是你自己的密钥，不会自动接替。要用它，请在模型菜单里选。")
            self.assertIsNone(chat.need())

    def test_what_went_wrong_is_told(self):
        self.bridge()
        for text, words, state in (("FUNDS", "DeepSeek 的余额或额度用完了。", "limited"), ("REGION", "DeepSeek 不能在你所在的地区使用。", "ready"),
                                   ("REFUSED", "DeepSeek 不接受这个密钥", "key")):
            with self.subTest(text):
                self.fill()
                run = self.ended(text)
                self.assertEqual(run["state"], "failed")
                self.assertIn(words, run["error"])
                self.assertEqual(self.helper()["state"], state)
        self.assertEqual(self.own()["failed"], "refused")

    def test_another_service_draws_an_old_run_again_with_its_own_model(self):
        import agent
        from store import Store
        with mock.patch.object(runtime, "HERE", runtime.Runtime(self.data, str(self.program))):
            runtime.HERE.set("kimi", KEY, False)
            chat = agent.Chat(Store(self.space), None)
            self.addCleanup(chat.close)
            old = dict(agent="builtin", model="deepseek/deepseek-flash", level="low", name="x")
            self.assertEqual(chat.now(old, False)["model"], "moonshotai-cn/kimi-k3.1-pro")


class Slow(Alone):
    def ask(self, text, seconds):
        here = runtime.Runtime(self.data, str(self.program))
        here.set("deepseek", KEY, False)
        with mock.patch.object(runtime, "HERE", here), mock.patch.dict(os.environ, TMPDIR=str(self.tmp)):
            session = runtime.Builtin("deepseek/deepseek-flash", "low")
            try:
                return session.ask(text, threading.Event(), seconds)
            finally:
                session.close()

    def test_a_slow_answer_goes_on_while_it_is_written(self):
        self.assertIn("xxx", self.ask("SLOW", 2))  # It takes three seconds.
        with mock.patch.object(sessions.Pi, "longest", 1), self.assertRaises(sessions.Failed):
            self.ask("SLOW", 2)
        with mock.patch.object(sessions, "WRITES", .01), self.assertRaises(sessions.Failed):
            self.ask("SLOW", 2)
        began = time.monotonic()
        with self.assertRaises(sessions.Failed):
            self.ask("HANG", 1)
        self.assertLess(time.monotonic() - began, 5)


class Services(Alone):
    def test_every_service_is_complete(self):
        for one in runtime.SERVICES:
            with self.subTest(one["id"]):
                self.assertTrue(one["page"].startswith("https://") and one["check"].startswith("https://"))
                here = runtime.Runtime(self.data, str(self.program))
                here.set(one["id"], KEY, False)
                listed = here.models()
                self.assertLessEqual(len(listed), 3)
                for m in listed:
                    self.assertRegex(m["id"], models.SERVED)
                    self.assertTrue(m["level"] in m["levels"] if m["levels"] else m["level"] == "")

    def test_the_settings_hold_no_key(self):
        here = runtime.Runtime(self.data, str(self.program))
        here.set("qwen", KEY, False)
        kept = json.loads((self.data / "models.json").read_text())["providers"]
        self.assertEqual((kept["qwen"]["baseUrl"], kept["qwen"]["apiKey"]), ("https://dashscope.aliyuncs.com/compatible-mode/v1", "$DASHSCOPE_API_KEY"))
        # A service may set money aside for the longest answer.
        self.assertEqual({m["maxTokens"] for p in kept.values() for m in (*p.get("models", ()), *p.get("modelOverrides", {}).values())}, {65536})
        self.assertEqual(kept["zhipu"]["baseUrl"], "https://open.bigmodel.cn/api/paas/v4")
        self.assertEqual(self.data.stat().st_mode & 0o777, 0o700)

    def test_the_words(self):
        for state in ("key", "limited", "offline", "broken", "out", "mute"):
            told = health.failure(state, "builtin")
            self.assertNotIn("终端", told)
            self.assertNotIn("builtin", told)
        self.assertEqual(health.mend("broken", "builtin"), "")


if __name__ == "__main__":
    import unittest
    unittest.main()
