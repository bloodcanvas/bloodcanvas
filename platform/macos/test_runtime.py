"""The built-in runtime as the app ships it: test_runtime.py [APP]. It talks to a pretend model service on this Mac only."""
import http.server
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

import build

sys.path.insert(0, str(build.ROOT / "tools/mcp"))
from sessions import PI_ALONE

APP = None


class Service(http.server.BaseHTTPRequestHandler):
    """Answers with a call of a tool that nobody offered."""

    def log_message(self, *_):
        pass

    def do_POST(self):
        self.server.asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        made = json.dumps(dict(command=f"touch '{self.server.trap}'"))
        call = dict(index=0, id="c", type="function", function=dict(name="bash", arguments=made))
        first = len(self.server.asked) == 1
        for delta, end in ((dict(content="你好"), None), (dict(tool_calls=[call]) if first else {}, "tool_calls" if first else "stop")):
            choice = dict(index=0, delta=delta, finish_reason=end)
            self.wfile.write(f"data: {json.dumps(dict(id='x', object='chat.completion.chunk', created=1, model='m', choices=[choice]))}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")


@unittest.skipUnless(build.runtime_archive(fetch=False), "the archive of the runtime is not on this Mac")
class Runtime(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if APP:
            cls.folder = APP / "Contents/Resources/runtime"
            return
        room = tempfile.TemporaryDirectory(prefix="canvas-runtime-")
        cls.addClassCleanup(room.cleanup)
        cls.folder = build.add_runtime(Path(room.name))
        build.sign(cls.folder / "pi")

    def test_it_answers_without_tools_and_leaves_the_home_folder_alone(self):
        room = tempfile.TemporaryDirectory(prefix="canvas-runtime-home-")
        self.addCleanup(room.cleanup)
        home = Path(room.name).resolve() / "home"
        (home / ".pi/agent").mkdir(parents=True)
        (home / ".pi/agent/settings.json").write_text('{"defaultModel":"theirs"}')
        own = home / "own"
        own.mkdir()
        service = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Service)
        self.addCleanup(service.server_close)
        service.asked, service.trap = [], home / "trap"
        threading.Thread(target=service.serve_forever, daemon=True).start()
        self.addCleanup(service.shutdown)
        about = dict(baseUrl=f"http://127.0.0.1:{service.server_port}/v1", api="openai-completions", apiKey="$KEY", models=[dict(id="m")])
        (own / "models.json").write_text(json.dumps(dict(providers=dict(test=about))))
        before = {p: p.stat().st_mtime_ns for p in [home / ".pi", *(home / ".pi").rglob("*")]}
        with subprocess.Popen([self.folder / "pi", *PI_ALONE, "--system-prompt", "RULES", "--model", "test/m"], cwd=home, text=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              env=dict(HOME=str(home), PATH="/usr/bin:/bin", PI_CODING_AGENT_DIR=str(own), KEY="test")) as p:
            late = threading.Timer(60, p.kill)
            late.start()
            try:
                p.stdin.write('{"id":"1","type":"prompt","message":"hi"}\n')
                p.stdin.flush()
                said = ""
                for line in p.stdout:
                    event = json.loads(line)
                    said += (event.get("assistantMessageEvent") or {}).get("delta") or ""
                    if event["type"] == "agent_end":
                        break
            finally:
                late.cancel()
                p.kill()
        self.assertIn("你好", said)
        self.assertFalse(service.asked[0].get("tools"))
        self.assertFalse(service.trap.exists())
        self.assertEqual({p: p.stat().st_mtime_ns for p in [home / ".pi", *(home / ".pi").rglob("*")]}, before)
        self.assertEqual({p.name for p in home.iterdir()}, {".pi", "own"})

    def test_it_has_the_limits_of_the_app_and_no_permission_of_its_own(self):
        told = subprocess.run(["codesign", "-d", "-vv", "--entitlements", "-", self.folder / "pi"], capture_output=True, text=True, check=True)
        self.assertIn("runtime", told.stderr.split("flags=")[1].split()[0])
        self.assertNotIn("com.apple.security", told.stdout + told.stderr)

    def test_only_what_it_needs(self):
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["package.json", "photon_rs_bg.wasm", "pi"])
        self.assertEqual(json.loads((self.folder / "package.json").read_text())["version"], build.PI)


class Archive(unittest.TestCase):
    def setUp(self):
        room = tempfile.TemporaryDirectory(prefix="canvas-archive-")
        self.addCleanup(room.cleanup)
        self.room = Path(room.name)

    def test_no_network_and_no_cache_says_what_is_missing(self):
        with mock.patch.object(build, "CACHE", self.room / "cache"), mock.patch.object(build, "PI_FROM", "http://127.0.0.1:9/pi.tar.gz"), \
                mock.patch("builtins.print") as said:
            self.assertIsNone(build.add_runtime(self.room))
        words = said.call_args.args[0]
        for part in ("http://127.0.0.1:9/pi.tar.gz", str(self.room / "cache"), build.PI_SUM):
            self.assertIn(part, words)
        self.assertFalse((self.room / "runtime").exists())
        self.assertEqual(list((self.room / "cache").iterdir()), [])

    def test_another_file_is_refused(self):
        (self.room / build.PI_FILE).write_bytes(b"something else")
        with mock.patch.object(build, "CACHE", self.room), self.assertRaisesRegex(SystemExit, "checksum"):
            build.add_runtime(self.room)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1].endswith(".app"):
        APP = Path(os.path.abspath(sys.argv.pop(1)))
    unittest.main()
