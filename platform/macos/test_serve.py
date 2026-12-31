"""The server's life with real processes: test_serve.py PROGRAM, built from ServerTests.m. Uses no assistant and no quota."""
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
import urllib.request

import build
import serve

WINDOW = ""
# On a Mac without developer tools these are stubs of Apple that open a window to install them.
STUBS = ("git", "python3", "xcrun", "swift", "clang", "cc", "make", "strip")
FAKE = '#!/bin/sh\necho $$ >> "$FAKE_PIDS"\nexec /bin/sleep 600\n'


def free():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def until(check, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if found := check():
            return found
        time.sleep(.1)
    raise AssertionError("waited in vain")


class Life(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kept = tempfile.TemporaryDirectory(prefix="canvas-serve-")
        cls.tree = build.add_server(Path(cls.kept.name))
        # Only the assistants of the test, never the real ones on this Mac.
        script = cls.tree / "serve.py"
        text = script.read_text()
        assert text.count("for p in places(home)") == 1
        script.write_text(text.replace("for p in places(home)", "for p in ()"))
        cls.files = sorted(cls.tree.rglob("*"))

    @classmethod
    def tearDownClass(cls):
        cls.kept.cleanup()

    def setUp(self):
        room = tempfile.TemporaryDirectory(prefix="canvas-life-")
        self.addCleanup(room.cleanup)
        self.room = Path(room.name)
        self.data = self.room / "数据 folder"
        self.pids = self.room / "pids"
        self.bin = self.room / "bin"
        self.bin.mkdir()
        self.asked = self.room / "asked"
        for name in STUBS:
            (self.bin / name).write_text(f'#!/bin/sh\necho {name} "$@" >> "{self.asked}"\nexit 1\n')
            (self.bin / name).chmod(0o755)
        self.windows = []
        self.addCleanup(self.shut)
        # The login shell of this Mac would tell where its real assistants are.
        self.shell = Path("/usr/bin/false")
        self.port = free()

    def shut(self):
        for w in self.windows:
            if w.poll() is None:
                w.kill()
            w.wait()
            w.stdin.close()
            w.stdout.close()
        until(lambda: not self.server())
        self.assertFalse(self.asked.exists() and self.asked.read_text(), "a stub of Apple was called")
        # A server that was killed can't stop its assistants. Real ones end when their input does, these don't.
        for pid in filter(alive, self.helpers()):
            os.kill(pid, signal.SIGKILL)

    def assistant(self):
        (self.bin / "agy").write_text(FAKE)
        (self.bin / "agy").chmod(0o755)

    def window(self, python=sys.executable, tree=None, **more):
        own = {"BLOODCANVAS_PYTHON": str(python)} if python else {}
        w = subprocess.Popen([WINDOW, self.data, (tree or self.tree) / "serve.py", str(self.port)], text=True, cwd="/",
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             env=dict(PATH=f"{self.bin}:/usr/bin:/bin", HOME=str(self.room), TMPDIR=str(self.room),
                                      FAKE_PIDS=str(self.pids), SHELL=str(self.shell), **own, **more))
        self.windows.append(w)
        return w, int(w.stdout.readline())

    def says(self, w):
        w.stdin.write("\n")
        w.stdin.flush()
        return json.loads(w.stdout.readline().strip() or "null")

    def server(self):
        out = subprocess.run(["pgrep", "-f", f"serve.py --workspace {self.data}"], capture_output=True, text=True).stdout
        return [int(p) for p in out.split()]

    def state(self, port):
        def ask():
            try:
                call = urllib.request.Request(f"http://127.0.0.1:{port}/v1/state", headers={"X-Canvas": "1"})
                with urllib.request.urlopen(call, timeout=5) as r:
                    return json.load(r)
            except OSError:
                return None
        return until(ask)

    def helpers(self):
        return [int(p) for p in self.pids.read_text().split()] if self.pids.exists() else []

    def test_quitting_stops_the_server_and_its_assistants(self):
        self.assistant()
        w, port = self.window()
        self.assertEqual(port, self.port)
        found = self.state(port)
        self.assertEqual((found["agent"], found["workspace"]), ("agy", "workspace"))
        self.assertNotIn("trouble", found)
        self.assertIsNone(self.says(w))
        helpers = until(self.helpers)
        w.stdin.close()
        self.assertEqual(w.wait(5), 0)
        until(lambda: not self.server() and not any(map(alive, helpers)))

    def test_a_crash_leaves_nothing_behind(self):
        self.assistant()
        w, port = self.window()
        self.state(port)
        helpers = until(self.helpers)
        w.kill()
        until(lambda: not self.server() and not any(map(alive, helpers)))

    def test_two_windows_share_one_server_until_the_last_is_gone(self):
        self.assistant()
        a, port = self.window()
        b, same = self.window()
        self.assertEqual(port, same)
        folder = self.state(port)["folder"]
        time.sleep(2.5)
        only = self.server()
        self.assertEqual(len(only), 1)
        a.kill()
        time.sleep(2.5)
        self.assertEqual(self.server(), only)
        self.assertEqual(self.state(port)["folder"], folder)
        b.kill()
        until(lambda: not self.server())

    def test_a_dead_server_comes_back_at_the_same_place(self):
        self.assistant()
        _, port = self.window()
        self.state(port)
        old, = self.server()
        os.kill(old, signal.SIGKILL)
        until(lambda: self.server() and self.server() != [old])
        self.assertEqual(self.state(port)["agent"], "agy")

    def test_a_taken_port_means_another_one(self):
        self.assistant()
        with socket.socket() as other:
            other.bind(("127.0.0.1", 0))
            other.listen()
            self.port = other.getsockname()[1]
            _, port = self.window()
            self.assertNotEqual(port, self.port)
            self.state(port)
            _, same = self.window()
            self.assertEqual(port, same)

    def test_no_python_is_said(self):
        old = self.room / "python3"
        old.write_text("#!/bin/sh\nexit 1\n")
        old.chmod(0o755)
        w, _ = self.window(old)
        found = until(lambda: self.says(w))
        self.assertEqual(found["api"], 1)
        self.assertIn("Python 3.9", found["trouble"])
        self.assertFalse(self.server())

    @unittest.skipUnless(build.python_home(), "no Python to ship on this Mac")
    def test_the_python_of_the_app_is_enough(self):
        self.assistant()
        w, port = self.window(None)
        self.assertEqual(self.state(port)["agent"], "agy")
        self.assertIsNone(self.says(w))
        pid, = self.server()
        runs = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout
        self.assertTrue(runs.startswith(str(self.tree / "python/bin/python3")), runs)

    def test_the_server_is_told_where_the_runtime_of_the_app_is(self):
        runtime = self.tree.parent / "runtime/pi"
        with mock.patch.dict(os.environ, {"BC_RUNTIME": "/somebody/else"}):
            serve.tell_runtime(self.tree)
            self.assertEqual(os.environ["BC_RUNTIME"], "/somebody/else")
            runtime.parent.mkdir()
            runtime.touch()
            self.addCleanup(shutil.rmtree, runtime.parent)
            serve.tell_runtime(self.tree)
            self.assertEqual(os.environ["BC_RUNTIME"], str(runtime))

    def test_a_damaged_app_is_said(self):
        tree = self.room / "server"
        (tree / "python/bin").mkdir(parents=True)
        (tree / "serve.py").write_text("")
        w, _ = self.window(None, tree)
        found = until(lambda: self.says(w))
        self.assertIn("重新下载", found["trouble"])
        self.assertFalse(self.server())

    def test_codex_without_node_is_said(self):
        codex = self.bin / "codex"
        codex.write_text("#!/usr/bin/env node\n")
        codex.chmod(0o755)
        _, port = self.window()
        for _ in range(100):
            if self.state(port).get("need", {}).get("state") == "node":
                break
            time.sleep(.1)
        else:
            self.fail("nothing about Node.js")
        self.assistant()
        self.assertNotIn("need", self.state(port))

    def test_no_assistant_is_said_until_there_is_one(self):
        _, port = self.window()
        found = self.state(port)
        self.assertEqual(found["need"]["state"], "missing")
        self.assertNotIn("trouble", found)
        self.assistant()
        for _ in range(100):
            if "need" not in self.state(port):
                return
            time.sleep(.1)
        self.fail("still missing")

    def test_codex_that_the_app_installed_is_used(self):
        there = self.data / "codex/9.1.0/bin"
        there.mkdir(parents=True)
        (there / "codex").write_text('#!/bin/sh\n[ "$1" = login ] && { echo "Not logged in" >&2; exit 1; }\nexit 0\n')
        (there / "codex").chmod(0o755)
        (self.data / "codex/current").symlink_to("9.1.0")
        _, port = self.window()
        found = until(lambda: (s := self.state(port)).get("need", {}).get("state") == "out" and s)
        self.assertIn("codex login", found["need"]["command"])
        self.assertEqual((found["setup"]["have"], found["setup"]["doing"]), ("ours", ""))

    def test_the_assistant_of_the_app_is_there_when_its_program_is_named(self):
        _, port = self.window(BC_RUNTIME="/usr/bin/true")
        state = self.state(port)
        self.assertEqual([h["state"] for h in state["agents"] if h["id"] == "builtin"], ["key"])
        self.assertTrue((self.data / "runtime/models.json").is_file())
        self.assertFalse(state["builtin"]["ready"])

    def test_an_assistant_that_only_the_login_shell_knows_is_found(self):
        self.assistant()
        away = self.room / "away"
        away.mkdir()
        (self.bin / "agy").rename(away / "agy")
        self.shell = Path("/bin/zsh")
        (self.room / ".zshrc").write_text(f'sleep .5\nexport PATH="{away}:$PATH"\n')
        _, port = self.window()
        found = self.state(port)
        # Not even at first: a person would go and install what is there.
        self.assertNotIn("need", found)
        self.assertEqual(found["agent"], "agy")

    def test_a_folder_that_the_start_files_name_later_is_found_when_asked(self):
        self.assistant()
        away = self.room / "away"
        away.mkdir()
        (self.bin / "agy").rename(away / "agy")
        self.shell = Path("/bin/zsh")
        _, port = self.window()
        until(lambda: self.state(port).get("need"))
        (self.room / ".zshrc").write_text(f'export PATH="{away}:$PATH"\n')
        call = urllib.request.Request(f"http://127.0.0.1:{port}/v1/look", b"{}", {"X-Canvas": "1"})
        with urllib.request.urlopen(call, timeout=5) as r:
            self.assertEqual(json.load(r), dict(ok=True))
        until(lambda: "need" not in self.state(port))

    def test_a_shell_that_hangs_is_not_left_behind(self):
        self.assistant()
        self.shell = Path("/bin/zsh")
        note = self.room / "shell"
        (self.room / ".zshrc").write_text(f'echo $$ > "{note}"\nsleep 600\n')
        w, port = self.window()
        self.assertEqual(self.state(port)["agent"], "agy")
        pid = int(until(lambda: note.exists() and note.read_text().strip()))
        w.stdin.close()
        self.assertEqual(w.wait(5), 0)
        until(lambda: not self.server() and not alive(pid), 4)

    def test_the_checker_works_without_blood(self):
        self.assistant()
        _, port = self.window()
        self.state(port)
        project = (build.ROOT / "examples/night-run.json").read_text()
        call = urllib.request.Request(f"http://127.0.0.1:{port}/v1/sync", json.dumps(dict(project=project, selection="")).encode(),
                                      headers={"X-Canvas": "1"})
        with urllib.request.urlopen(call, timeout=20) as r:
            self.assertEqual(json.load(r), {"ok": True})
        # A signed app must stay as it was.
        self.assertEqual(sorted(self.tree.rglob("*")), self.files)


class Places(unittest.TestCase):
    def test_usual_places_follow_what_the_user_set(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            for v in ("v9.1.0", "v22.3.1"):
                (home / ".nvm/versions/node" / v / "bin").mkdir(parents=True)
            fnm = home / ".local/share/fnm/aliases/default/bin"
            fnm.mkdir(parents=True)
            parts = serve.search_path("/mine:/opt/homebrew/bin:/mine", home).split(":")
        self.assertEqual(parts[:3], ["/mine", "/opt/homebrew/bin", "/usr/local/bin"])
        self.assertIn(f"{tmp}/.local/bin", parts)
        self.assertIn(f"{tmp}/.opencode/bin", parts)
        self.assertIn(str(fnm), parts)
        self.assertLess(parts.index(f"{tmp}/.nvm/versions/node/v22.3.1/bin"), parts.index(f"{tmp}/.nvm/versions/node/v9.1.0/bin"))

    def test_the_shell_comes_after_the_app_and_before_the_usual_places(self):
        parts = serve.search_path("/mine", Path("/me"), "/shell:/mine:/opt/homebrew/bin").split(":")
        self.assertEqual(parts[:4], ["/mine", "/shell", "/opt/homebrew/bin", "/usr/local/bin"])


class LoginShell(unittest.TestCase):
    def setUp(self):
        room = tempfile.TemporaryDirectory(prefix="canvas-shell-")
        self.addCleanup(room.cleanup)
        self.home = Path(room.name).resolve()

    def ask(self, shell="/bin/zsh", limit=20):
        asked = serve.Shell(dict(SHELL=shell, HOME=str(self.home), PATH="/usr/bin:/bin"), limit)
        asked.ask()
        return asked.path.split(":")

    def test_folders_of_the_start_files_are_found(self):
        for shell, files in (("/bin/zsh", (".zprofile", ".zshrc")), ("/bin/bash", (".bash_profile",))):
            for name in files:
                (self.home / name).write_text(f'echo "Welcome PATH=/wrong"\nexport PATH="$HOME/from {name}:$PATH"\nprintf "no line end"\n')
            parts = self.ask(shell)
            for name in files:
                self.assertIn(f"{self.home}/from {name}", parts)
            self.assertFalse([p for p in parts if "Welcome" in p or "wrong" in p])

    def test_a_shell_that_hangs_is_stopped(self):
        (self.home / ".zshrc").write_text('echo $$ > "$HOME/pid"\n/bin/sleep 600\n')
        began = time.monotonic()
        with mock.patch.object(serve, "launchd_path", return_value="/from/launchd"):
            self.assertEqual(self.ask(limit=3), ["/from/launchd"])
        self.assertLess(time.monotonic() - began, 10)
        pid = int((self.home / "pid").read_text())
        until(lambda: not alive(pid))
        self.assertEqual(subprocess.run(["pgrep", "-g", str(pid)], capture_output=True).stdout, b"")

    def test_a_background_job_does_not_hold_it_up(self):
        (self.home / ".zshrc").write_text('export PATH="/far:$PATH"\n/bin/sleep 15 &\n')
        began = time.monotonic()
        self.assertIn("/far", self.ask())
        self.assertLess(time.monotonic() - began, 10)

    def test_no_shell_falls_back_to_launchd(self):
        with mock.patch.object(serve, "launchd_path", return_value="/from/launchd"):
            for shell in ("/nowhere/zsh", "/usr/bin/false"):
                self.assertEqual(self.ask(shell), ["/from/launchd"])

    def test_the_start_files_cannot_open_the_install_window(self):
        # On this Mac git is real. It has to be out of reach all the same, as its stub opens a window elsewhere.
        (self.home / ".zshrc").write_text('/usr/bin/git --version && touch "$HOME/ran"\nexport PATH="/after:$PATH"\n')
        self.assertIn("/after", self.ask())
        self.assertFalse((self.home / "ran").exists())


if __name__ == "__main__":
    WINDOW = os.path.abspath(sys.argv.pop(1))
    unittest.main()
