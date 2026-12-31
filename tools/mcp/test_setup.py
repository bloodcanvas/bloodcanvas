"""Installing Codex and signing in to it from the app. The download, Apple's tools and Codex itself are stand-ins."""
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import threading
import types
import unittest
import urllib.error
import urllib.request

import bridge
import setup
from test_server import alive, until

NAME = "codex-package-aarch64-apple-darwin.tar.gz"
# Serves files from a folder like curl, and notes what it was asked.
CURL = """#!%s
import json, os, sys, time
here = os.path.dirname(os.path.abspath(sys.argv[0])); args = sys.argv[1:]
say = json.load(open(here + "/net.json"))
with open(here + "/curl.log", "a") as log: log.write(json.dumps(args) + "\\n")
name = args[-1].rpartition("/")[2]
if say.get("code"): print(say.get("http", "000"), end=""); sys.exit(say["code"])
data = open(here + "/" + name, "rb").read()
if "-I" in args: print("HTTP/1.1 200 Connection established\\r\\n\\r\\nHTTP/2 200\\r\\ncontent-length: %%d\\r\\n\\r\\n" %% len(data)); sys.exit(0)
to = args[args.index("-o") + 1]
if to == "-": sys.stdout.buffer.write(data); sys.exit(0)
at = os.path.getsize(to) if os.path.exists(to) else 0
with open(to, "ab") as out:
    if say.get("breaks") and at < say["breaks"]: out.write(data[at:say["breaks"]]); out.flush(); print("206", end=""); sys.exit(18)
    if say.get("hangs"): out.write(data[at:at + 1000]); out.flush(); time.sleep(60)
    out.write(data[at:])
print("200", end="")
""" % sys.executable
SIGN = """#!/bin/sh
echo "$@" >> "$(dirname "$0")/sign.log"
[ ! -e "$(dirname "$0")/unsigned" ]
"""
# How it is stands in a file beside the stand-in tools, so that it can change.
CODEX = """#!%s
import os, sys, time
at = %%r; args = sys.argv[1:]
mode = open(at + "/codex.mode").read()
with open(at + "/codex.log", "a") as log: log.write(" ".join(args) + "\\n")
def end(text="", code=1): print(text, file=sys.stderr, flush=True); sys.exit(code)
if args == ["--version"]:
    if mode == "dead": end()
    print("codex-cli 9.1.0"); sys.exit(0)
if args == ["login", "status"]:
    if mode == "in": end("Logged in using ChatGPT", 0)
    if mode == "odd": end("Error checking login status: keychain")
    end("Not logged in")
if args == ["login"]:
    print("navigate to https://auth.example.test/?state=SECRET", file=sys.stderr, flush=True)
    if mode == "port": end("Error logging in: Port 127.0.0.1:1457 is already in use")
    if mode == "company": end("ChatGPT login is disabled. Use API key login instead.")
    if mode == "closed": end("Error logging in: Login cancelled")
    if mode == "offline": end("Error logging in: error sending request for url")
    open(at + "/pid", "w").write(str(os.getpid()))
    while open(at + "/codex.mode").read() == "out": time.sleep(.03)
    end("Successfully logged in", 0)
""" % sys.executable


def package(files):
    """An archive with these files, and links where the content is a text."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, content in files.items():
            item = tarfile.TarInfo(name)
            if isinstance(content, str):
                item.type, item.linkname = tarfile.SYMTYPE, content
                tar.addfile(item)
            else:
                item.size, item.mode = len(content), 0o644
                tar.addfile(item, io.BytesIO(content))
    return out.getvalue()


class Case(unittest.TestCase):
    def setUp(self):
        room = tempfile.TemporaryDirectory()
        self.addCleanup(room.cleanup)
        self.room = Path(room.name).resolve()
        self.net, self.bin = self.room / "net", self.room / "bin"
        self.net.mkdir()
        self.bin.mkdir()
        self.program(self.net / "curl", CURL)
        self.program(self.net / "codesign", SIGN)
        self.mode("out")
        self.behave()
        path = os.environ["PATH"]
        self.addCleanup(os.environ.__setitem__, "PATH", path)
        os.environ["PATH"] = f"{self.bin}:/usr/bin:/bin"
        self.offer()
        self.free = 10 << 30
        self.about = dict(system="darwin", macos="14.1", arm=True)
        self.looked = []
        self.it = self.make()

    def make(self):
        it = setup.Setup(self.room / "codex", curl=str(self.net / "curl"), codesign=str(self.net / "codesign"), proxy=lambda: "127.0.0.1:7",
                         machine=lambda: self.about, free=lambda _: self.free, rest=.01, patience=20)
        it.changed = lambda: self.looked.append(1)
        self.addCleanup(it.close)
        return it

    @staticmethod
    def program(path, text):
        path.write_text(text)
        path.chmod(0o755)

    def mode(self, how):
        fresh = self.net / "codex.new"
        fresh.write_text(how)
        os.replace(fresh, self.net / "codex.mode")

    def behave(self, **how):
        (self.net / "net.json").write_text(json.dumps(how))

    def offer(self, more=None, digest="", version="9.1.0"):
        code = (CODEX % str(self.net)).encode()
        data = package({"bin/codex": code, "bin/codex-code-mode-host": code, "codex-path/rg": code, "codex-package.json": os.urandom(9000), **(more or {})})
        (self.net / NAME).write_bytes(data)
        digest = digest or hashlib.sha256(data).hexdigest()
        (self.net / "latest").write_text(json.dumps(dict(tag_name=f"rust-v{version}", assets=[
            dict(name=NAME, digest=f"sha256:{digest}", browser_download_url="https://evil.example/x")])))
        return data

    def asked(self, name="codex.log"):
        path = self.net / name
        return path.read_text().splitlines() if path.exists() else []

    def ended(self):
        return until(lambda: not (s := self.it.state())["doing"] and s, 30)

    def own(self):
        self.program(self.bin / "codex", CODEX % str(self.net))

    def installed(self):
        self.assertEqual(self.it.install(), "")
        state = self.ended()
        self.assertEqual((state["failed"], state["have"]), ("", "ours"), state)
        os.environ["PATH"] = self.it.join(os.environ["PATH"])


class Installing(Case):
    def test_from_nothing_to_a_program_that_starts(self):
        first = self.it.state()
        self.assertEqual((first["have"], first["source"], first["mb"]), ("", "releases.openai.com", 178))
        self.assertEqual(self.asked("curl.log"), [])  # Nothing is asked of anybody before the press.
        self.installed()
        exe = self.room / "codex/current/bin/codex"
        self.assertEqual(setup.shutil.which("codex"), str(exe))
        self.assertTrue(os.access(exe, os.X_OK))
        self.assertEqual(self.looked, [1])
        self.assertEqual([p.name for p in (self.room / "codex").iterdir() if p.name.endswith(".part")], [])
        for args in map(json.loads, self.asked("curl.log")):
            # First, so that the person's own .curlrc changes nothing.
            self.assertEqual(args[0], "-q")
            self.assertEqual(args[args.index("--proto") + 1], "=https")
            self.assertEqual(args[args.index("-x") + 1], "127.0.0.1:7")
            self.assertTrue(args[-1].startswith("https://releases.openai.com/codex/"), args[-1])

    def test_everything_is_checked_before_the_first_run(self):
        (self.net / "unsigned").touch()
        self.it.install()
        state = self.ended()
        self.assertEqual((state["failed"], state["have"]), ("untrusted", ""))
        self.assertEqual(self.asked(), [])
        self.assertIn('leaf[subject.OU] = "2DC432GLL2"', self.asked("sign.log")[0])
        (self.net / "unsigned").unlink()
        self.offer(digest="0" * 64)
        self.it.install()
        self.assertEqual(self.ended()["failed"], "damaged")
        self.assertEqual(self.asked(), [])
        self.assertEqual(list((self.room / "codex").glob("*.part")), [])

    def test_only_machine_code_may_run_and_all_of_it_is_checked(self):
        self.offer({"codex-resources/lib.dylib": b"\xcf\xfa\xed\xfe....", "codex-resources/note": b"#!/bin/sh"})
        self.installed()
        checked = " ".join(self.asked("sign.log"))
        self.assertIn("lib.dylib", checked)
        for name in ("bin/codex", "bin/codex-code-mode-host", "codex-path/rg"):
            self.assertIn(name, checked)
        self.assertFalse(os.access(self.room / "codex/current/codex-resources/note", os.X_OK))

    def test_an_archive_never_writes_outside(self):
        for name, content in (("../out", b"x"), ("/tmp/blood-canvas-out", b"x"), ("bin/link", "/etc"), ("a/../../out", b"x")):
            with self.subTest(name):
                self.offer({name: content})
                self.it.install()
                self.assertEqual(self.ended()["failed"], "damaged")
                self.assertFalse((self.room / "out").exists())
                self.assertEqual(self.asked(), [])

    def test_a_broken_download_goes_on(self):
        self.behave(breaks=4000)
        self.installed()
        loads = [a for a in map(json.loads, self.asked("curl.log")) if a[-1].endswith(NAME) and "-I" not in a]
        self.assertEqual(len(loads), 2)

    def test_what_was_loaded_stays_after_a_failure_and_goes_after_a_cancel(self):
        self.behave(hangs=1)
        self.it.install()
        until(lambda: self.it.state()["got"] >= 1000)
        state = self.it.state()
        self.assertEqual((state["doing"], state["phase"]), ("install", "download"))
        self.assertGreater(state["size"], 9000)
        self.assertIn("正在", self.it.install())
        self.it.cancel()
        state = self.ended()
        self.assertEqual((state["failed"], state["got"], list((self.room / "codex").glob("*.part"))), ("", 0, []))
        # The app is closed meanwhile: the next one goes on from there.
        self.it.install()
        until(lambda: self.it.state()["got"] >= 1000)
        self.it.close()
        self.assertEqual([p.stat().st_size for p in (self.room / "codex").glob("*.part")], [1000])
        self.behave()
        self.it = self.make()
        self.installed()

    def test_every_failure_is_a_sentence_and_a_step(self):
        for how, failed in ((dict(code=6), "offline"), (dict(code=22, http="403"), "blocked"), (dict(code=22, http="503"), "service"), (dict(code=60), "blocked"),
                            (dict(code=23), "space")):
            with self.subTest(how):
                self.behave(**how)
                self.it.install()
                state = self.ended()
                self.assertEqual(state["failed"], failed)
                self.assertTrue(state["say"].endswith("。") and state["step"].endswith("。"), state)
        self.behave()
        loads = len(self.asked("curl.log"))
        for change, failed in ((lambda: setattr(self, "free", 100 << 20), "space"), (lambda: self.about.update(macos="11.7"), "macos"),
                               (lambda: self.about.update(system="linux"), "macos")):
            change()
            self.it.install()
            self.assertEqual(self.ended()["failed"], failed)
            self.free = 10 << 30
        self.assertEqual(len(self.asked("curl.log")), loads)
        self.about = dict(system="darwin", macos="14.1", arm=True)
        self.mode("dead")
        self.it.install()
        state = self.ended()
        self.assertEqual((state["failed"], state["have"]), ("dead", ""))

    def test_a_copy_of_their_own_is_left_alone_and_goes_first(self):
        self.own()
        self.assertEqual(self.it.state()["have"], "own")
        self.assertTrue(self.it.install())
        self.assertEqual(self.asked("curl.log"), [])
        (self.bin / "codex").unlink()
        self.installed()
        self.own()
        path = until(lambda: self.it.join(os.environ["PATH"]))
        self.assertTrue(path.endswith("/codex/current/bin"))
        # One that does not start is no use: ours goes before it, and both stay where they are.
        self.program(self.bin / "codex", "#!/bin/sh\nexit 1\n")
        until(lambda: self.it.join(os.environ["PATH"]).startswith(str(self.room / "codex/current/bin")))
        self.assertTrue((self.bin / "codex").exists())

    def test_a_new_version_takes_the_place_of_the_old_one_and_all_can_go(self):
        self.installed()
        self.offer(version="9.2.0")
        self.installed()
        self.assertEqual(os.readlink(self.room / "codex/current"), "9.2.0")
        self.make()
        self.assertEqual(sorted(p.name for p in (self.room / "codex").iterdir()), ["9.2.0", "current"])
        self.assertEqual(self.it.remove(), "")
        self.assertEqual((self.it.state()["have"], (self.room / "codex").exists()), ("", False))


class SigningIn(Case):
    def setUp(self):
        super().setUp()
        self.own()

    def test_the_browser_does_it_and_the_app_goes_on(self):
        self.assertEqual(self.it.login(), "")
        until(lambda: (self.net / "pid").exists())
        state = self.it.state()
        self.assertEqual(state["doing"], "login")
        self.assertIn("自动继续", state["say"])
        self.assertIn("正在", self.it.login())
        self.mode("in")
        self.assertEqual(self.ended()["failed"], "")
        self.assertEqual(self.looked, [1])
        self.assertNotIn("SECRET", json.dumps(self.it.state()) + json.dumps(self.it.now))

    def test_whoever_is_signed_in_is_never_signed_out(self):
        # "codex login" begins by revoking the sign-in that is there.
        for how, failed in (("in", ""), ("odd", "unsure")):
            self.mode(how)
            self.it.login()
            self.assertEqual(self.ended()["failed"], failed)
        self.assertNotIn("login", self.asked())

    def test_cancelled_it_leaves_no_program_behind(self):
        self.it.login()
        pid = int(until(lambda: (self.net / "pid").exists() and (self.net / "pid").read_text()))
        self.it.cancel()
        self.assertEqual(self.ended()["failed"], "")
        until(lambda: not alive(pid))

    def test_every_failure_is_a_sentence_and_a_step(self):
        for how in ("port", "company", "closed", "offline"):
            with self.subTest(how):
                self.mode(how)
                self.it.login()
                state = self.ended()
                self.assertEqual(state["failed"], how)
                self.assertTrue(state["say"].endswith("。") and state["step"].endswith("。"), state)
        self.mode("out")
        self.it.patience = .3
        self.it.login()
        self.assertEqual(self.ended()["failed"], "closed")
        (self.bin / "codex").unlink()
        self.assertTrue(self.it.login())


class Later(Case):
    def test_a_failure_is_over_once_codex_is_ready(self):
        self.own()
        self.mode("port")
        self.it.login()
        self.assertEqual(self.ended()["failed"], "port")
        self.assertEqual(self.it.state(ready=False)["failed"], "port")
        self.assertEqual(self.it.state(ready=True)["failed"], "")
        # Signed out again later, the old failure does not come back.
        self.assertEqual(self.it.state(ready=False)["say"], "")

    def test_the_server_says_when_codex_is_ready(self):
        ready = []
        handler = types.SimpleNamespace(server=types.SimpleNamespace(
            store=types.SimpleNamespace(workspace=self.room, folder="", seq=lambda: 0),
            chat=types.SimpleNamespace(helpers=lambda _: [dict(id="codex", ready=True, state=self.how, reference=0)], need=lambda: None, available=lambda: "", busy=lambda: False,
                                       runs=types.SimpleNamespace(open=lambda: []), sessions=lambda: [])))
        self.addCleanup(setattr, setup, "HERE", None)
        setup.HERE = types.SimpleNamespace(state=lambda ready_now: ready.append(ready_now) or {})
        for self.how in ("ready", "limited", "looking", "out"):
            bridge.Handler.state(handler, "")
        # While it is looked at again nobody knows yet.
        self.assertEqual(ready, [True, True, False, False])


class Asked(Case):
    """Over HTTP, as the app does it."""

    def setUp(self):
        super().setUp()
        self.server = bridge.Server(("127.0.0.1", 0), bridge.Handler)
        self.server.store, self.server.chat = None, types.SimpleNamespace(catalog=types.SimpleNamespace(look=lambda: self.looked.append(1)))
        threading.Thread(target=self.server.serve_forever, kwargs=dict(poll_interval=.02), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(setattr, setup, "HERE", None)
        setup.HERE = self.it

    def post(self, body, **headers):
        ask = urllib.request.Request(f"http://127.0.0.1:{self.server.server_port}/v1/setup", json.dumps(body).encode(), {"X-Canvas": "1", **headers})
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(ask, timeout=10) as answer:
                return answer.status, json.loads(answer.read())
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.loads(error.read())

    def test_only_known_words_from_the_app_itself(self):
        for body in (dict(do="rm -rf /"), dict(do=["install"]), dict(), dict(do="close"), dict(do="__init__")):
            self.assertEqual(self.post(body)[0], 400, body)
        self.assertEqual(self.post(dict(do="install"), Origin="https://example.test")[0], 403)
        self.assertEqual(self.post(dict(do="install"), **{"X-Canvas": "0"})[0], 403)
        self.assertEqual(self.it.state()["doing"], "")
        self.assertEqual(self.post(dict(do="install", url="https://evil.example"))[1], dict(ok=True))
        self.assertEqual(self.ended()["have"], "ours")
        self.assertEqual(self.looked, [1])
        setup.HERE = None
        self.assertEqual(self.post(dict(do="install"))[1]["ok"], False)


if __name__ == "__main__":
    unittest.main()
