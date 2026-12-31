"""Pi as one more assistant, with a stand-in that speaks its RPC protocol. The real one is never started."""
import json
import os
from pathlib import Path
import sys
import threading
import unittest
from unittest import mock

from test_server import PAGES, Case, until  # First: it finds the other modules.
import health
import models
import sessions
from store import Store

PI = "#!%s" % sys.executable + PAGES + """
args = sys.argv[1:]
mode = open(sys.argv[0] + ".mode").read()
if args == ["--version"]: print("1.7.0"); sys.exit()
def say(**event): print(json.dumps(event, ensure_ascii=False), flush=True)
def log(**row):
    with open(os.environ["FAKE_LOG"], "a") as out: out.write(json.dumps(dict(row, name="pi", args=args, cwd=os.getcwd())) + "\\n")
HELP = "Use /login to log into a provider via OAuth or API key."
if mode == "out": print("Warning: No models available. " + HELP, file=sys.stderr, flush=True)
if mode == "old": print("Error: Unknown option: --no-mcp", file=sys.stderr); sys.exit(1)
for line in sys.stdin:
    asked = json.loads(line)
    if asked["type"] == "get_available_models":
        found = [dict(id="gpt-5", name="GPT-5", provider="openai", reasoning=True, baseUrl="https://x.test", headers=dict(key="SECRET")),
                 dict(id="deep/v4:free", name="Deep V4", provider="openrouter", reasoning=False),
                 dict(id="big", name="Big", provider="lab", reasoning=True, thinkingLevelMap=dict(low=None, max="max")),
                 dict(id="--approve", name="Bad", provider="")]
        say(id=asked["id"], type="response", command=asked["type"], success=True, data=dict(models=[] if mode == "out" else found))
        continue
    prompt = asked["message"]
    log(prompt=prompt)
    if mode == "out":
        say(id=asked["id"], type="response", command="prompt", success=False, error="No API key found for the selected model.\\n\\n" + HELP)
        continue
    say(id=asked["id"], type="response", command="prompt", success=True, data=dict(disposition="started"))
    say(type="agent_start")
    say(type="message_end", message=dict(role="user", content=prompt))
    def failed(text):
        say(type="message_end", message=dict(role="assistant", content=[], stopReason="error", errorMessage=text))
        say(type="agent_end", messages=[], willRetry=True)
        time.sleep(60)
    if "LIMIT" in prompt: failed("You have hit your usage limit. Try again in 3 hours.")
    if "TOOL" in prompt:
        say(type="tool_execution_start", toolCallId="c", toolName="bash", args={})
        time.sleep(60)
    if "DIE" in prompt: sys.exit(3)
    if "负责其中一页" in prompt or "没有通过检查" in prompt: answer = json.dumps(PAGES(prompt), ensure_ascii=False)
    elif "DRAW" in prompt: answer = "\\n".join(json.dumps(x, ensure_ascii=False) for x in (
        *(dict(key=k, name=n, brief="放" + n) for k, n in (("list", "附近"), ("detail", "详情"))),
        dict(title="清爽", why="突出报名", style="大字", colors=dict(main="#112233"), facts="f", tabs=["list"])))
    else: answer = json.dumps(dict(reply="echo\\u2028" + prompt.rsplit("\\n\\n", 1)[-1]), ensure_ascii=False)
    say(type="message_update", assistantMessageEvent=dict(type="thinking_delta", contentIndex=0, delta="SECRET THOUGHT"))
    for piece in (answer[:9], answer[9:]):
        say(type="message_update", assistantMessageEvent=dict(type="text_delta", contentIndex=1, delta=piece))
    say(type="message_end", message=dict(role="assistant", stopReason="stop", content=[dict(type="thinking", thinking="SECRET THOUGHT"), dict(type="text", text=answer)]))
    say(type="agent_end", messages=[], willRetry=False)
    say(type="agent_settled", aborted=False)
"""


class Pi(Case):
    def put(self, mode="ok"):
        path = self.bin / "pi"
        path.write_text(PI)
        path.chmod(0o755)
        Path(f"{path}.mode").write_text(mode)

    def state(self):
        return self.http("GET", "/v1/state")[1]

    def helper(self):
        return next((h for h in self.state()["agents"] if h["id"] == "pi"), None)

    def say(self, text, **more):
        return self.http("POST", "/v1/chat", dict(text=text, **more))[1]

    def runs(self):
        items = self.http("GET", "/v1/inbox?after=0")[1]["items"]
        return list({b["run"]: b for b in (json.loads(i["body"]) for i in items if i["kind"] == "run")}.values())

    def last(self, state):
        return until(lambda: (r := self.runs()) and all(b["state"] == state for b in r) and r, 30)

    def test_it_is_found_with_its_models_and_is_never_the_default(self):
        self.put()
        self.install("codex")
        self.bridge()
        found = until(lambda: (h := self.helper()) and h["models"] and h["models"][0]["id"] and h)
        self.assertEqual(found, dict(id="pi", name="Pi", ready=True, why="", state="ready", fix="", looked=found["looked"], reference=0, models=[
            dict(id="openai/gpt-5", name="GPT-5", levels=["low", "medium", "high"], level="low"),
            dict(id="openrouter/deep/v4:free", name="Deep V4", levels=[], level=""),
            dict(id="lab/big", name="Big", levels=["medium", "high", "max"], level="medium")]))
        self.assertEqual(self.state()["agent"], "codex")
        (self.bin / "codex").unlink()
        # Kept for the next start like every other list, and nothing else of what Pi said.
        kept = (self.space / ".canvas/models.json").read_text()
        self.assertNotIn("SECRET", kept)
        again = models.Catalog(Store(self.space))
        self.assertEqual([m["id"] for m in again.of("pi")], ["openai/gpt-5", "openrouter/deep/v4:free", "lab/big"])
        # Alone it still waits to be chosen, and that is what is said.
        until(lambda: self.state()["agent"] == "")
        self.assertNotIn("need", self.state())
        said = self.say("hi")
        self.assertEqual((said["ok"], said["error"]), (False, "这台 Mac 上能用的只有 Pi，它不会自动使用。请在模型菜单里选一个 Pi 的模型。"))

    def test_it_draws_when_it_is_chosen(self):
        self.put()
        self.bridge()
        until(lambda: (h := self.helper()) and h["models"][0]["id"])
        self.assertTrue(self.say("DRAW", **{"with": [dict(agent="pi", model="openai/gpt-5", level="high")]})["ok"])
        run, = self.last("done")
        self.assertEqual((run["by"]["agent"], run["by"]["model"], [s["state"] for s in run["screens"]]), ("pi", "GPT-5", ["ready"] * 2))
        rows = [json.loads(line) for line in self.log.read_text().splitlines()]
        self.assertEqual(len(rows), 3)
        for row in rows:
            args = row["args"]
            for off in ("--no-session", "--no-tools", "--no-extensions", "--no-mcp", "--no-skills", "--no-prompt-templates",
                        "--no-context-files", "--no-approve", "--offline"):
                self.assertIn(off, args)
            self.assertEqual([args[args.index(k) + 1] for k in ("--mode", "--model", "--thinking")], ["rpc", "openai/gpt-5", "high"])
            self.assertNotIn("--approve", args)
            self.assertNotIn(str(self.space), row["cwd"])

    def test_signed_out_is_said_with_the_step_and_does_not_stand_in_the_way(self):
        self.put("out")
        self.bridge()
        helper = until(lambda: (h := self.helper()) and not h["ready"] and h)
        self.assertEqual(helper["why"], "未登录：终端运行 pi，输入 /login")
        # It is the only one here, so what is in the way names it, and what else could be used.
        need = self.state()["need"]
        self.assertEqual(need["state"], "missing")
        self.assertEqual(need["say"], "Pi 还没有登录。在终端运行 pi，再输入 /login。也可以装反重力或 Codex 来画。")
        # Beside one that is usually used, nobody is told to sign in to Pi for a first drawing.
        self.install("codex")
        until(lambda: "need" not in self.state())
        (self.bin / "codex").unlink()
        said = self.say("hi", **{"with": [dict(agent="pi", model="", level="")]})
        self.assertFalse(said["ok"])
        self.assertIn("Pi 还没有登录。在终端运行 pi，再输入 /login。", said["error"])
        self.put()
        until(lambda: self.helper()["ready"])
        self.assertTrue(self.say("hi", **{"with": [dict(agent="pi", model="", level="")]})["ok"])
        self.last("done")

    def test_it_hides_no_missing_network(self):
        self.put()
        self.install("codex")
        scutil = self.bin / "scutil"
        scutil.write_text("#!/bin/sh\nprintf 'Network information\\n\\nNetwork interfaces:\\n'\n")
        scutil.chmod(0o755)
        self.bridge()
        until(lambda: self.state().get("need", {}).get("state") == "offline")

    def test_without_it_nothing_is_said_about_it(self):
        self.bridge()
        self.assertIsNone(self.helper())
        self.assertNotIn("Pi", self.state()["need"]["say"])

    def test_too_old(self):
        self.put("old")
        self.bridge()
        self.assertEqual(until(lambda: (h := self.helper()) and not h["ready"] and h)["why"], "版本太旧")
        self.assertEqual(self.state()["need"]["say"], "Pi 的版本太旧，画不了图。在终端运行 pi update。也可以装反重力或 Codex 来画。")

    def ask(self, *texts):
        with mock.patch.dict(os.environ, PATH=f"{self.bin}:/usr/bin:/bin", TMPDIR=str(self.tmp), FAKE_LOG=str(self.log)):
            session, heard = sessions.Pi("openai/gpt-5", "low"), []
            try:
                return [session.ask(t, threading.Event(), 20, heard.append) for t in texts], heard
            finally:
                session.close()
                self.assertIsNotNone(session.process.poll())

    def test_one_program_answers_several_questions_and_thoughts_are_not_heard(self):
        self.put()
        answers, heard = self.ask("one", "two")
        # A line separator inside a string ends no record.
        self.assertEqual([json.loads(a)["reply"] for a in answers], ["echo\u2028one", "echo\u2028two"])
        self.assertEqual("".join(heard), "".join(answers))

    def test_what_goes_wrong_is_known_at_once(self):
        self.put()
        for text, kind, words in (("LIMIT", sessions.Spent, "约 3 小时后恢复"), ("TOOL", sessions.Failed, "试图使用工具"), ("DIE", sessions.Gone, "Pi ")):
            with self.subTest(text), self.assertRaises(kind) as told:
                self.ask(text)
            self.assertIn(words if text != "LIMIT" else "Pi 的额度用完了", str(told.exception))
        self.put("out")
        with self.assertRaises(sessions.Failed) as told:
            self.ask("x")
        self.assertEqual(told.exception.state, "out")


class Lists(unittest.TestCase):
    def test_only_what_is_shown_is_kept_of_a_model(self):
        # Pi's own list may hold addresses and headers with keys.
        line = json.dumps(dict(type="response", success=True, data=dict(models=[dict(id="m", name="M", provider="p", headers=dict(a="KEY"))])))
        self.assertEqual(models.pi_models("noise\n" + line), [dict(id="p/m", name="M", levels=[])])
        with self.assertRaises(ValueError):
            models.pi_models("noise")

    def test_the_words(self):
        self.assertEqual(health.words("out", "pi")["command"], "pi")
        self.assertIn("/login", health.words("out", "pi")["step"])


if __name__ == "__main__":
    unittest.main()
