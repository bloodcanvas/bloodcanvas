"""Runs the local server for the app. Server.m starts it; see there for descriptors 3 and 4."""
import os
from pathlib import Path
import pwd
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

LOCK, ALIVE = 3, 4
MARK = "__canvas_path__"


def places(home):
    """Where command line tools live. An app started from Finder does not get the shell's PATH."""
    nodes = sorted((home / ".nvm/versions/node").glob("v*/bin"),
                   key=lambda p: [int(n) if n.isdigit() else 0 for n in p.parent.name[1:].split(".")], reverse=True)
    return [Path("/opt/homebrew/bin"), Path("/usr/local/bin"), home / ".local/bin", home / "bin", home / ".npm-global/bin",
            home / "Library/pnpm", home / ".bun/bin", home / ".volta/bin", home / ".opencode/bin", home / ".asdf/shims",
            home / ".local/share/mise/shims", home / ".nodenv/shims", home / ".cargo/bin",
            home / ".local/share/fnm/aliases/default/bin", home / "Library/Application Support/fnm/aliases/default/bin", *nodes,
            Path("/Applications/Codex.app/Contents/Resources")]


def search_path(path, home, shell=""):
    # What the user set comes first. A folder that appears later, with a new assistant, counts too.
    parts = [p for p in (path + os.pathsep + shell).split(os.pathsep) if p]
    return os.pathsep.join(dict.fromkeys(parts + [str(p) for p in places(home)]))


def launchd_path():
    try:
        return subprocess.run(["/bin/launchctl", "getenv", "PATH"], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              errors="replace", timeout=2).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def without_stubs():
    """Words that run a program without Apple's stubs. On a Mac without developer tools they open an install window."""
    try:
        stub = os.stat("/usr/bin/python3")
        names = [f.name for f in os.scandir("/usr/bin") if f.inode() == stub.st_ino]
    except OSError:
        return []
    rules = "".join(f'(literal "/usr/bin/{n}")' for n in names)
    return ["/usr/bin/sandbox-exec", "-p", f"(version 1)(allow default)(deny process-exec* {rules})"]


class Shell:
    """The PATH of the login shell, for tools in folders that only the user's start files name. They may hang or print."""

    def __init__(self, env, limit=5):
        self.env, self.limit = env, limit
        self.path, self.process, self.closed = "", None, False
        self.lock, self.done, self.turn = threading.Lock(), threading.Event(), threading.Lock()

    def ask(self):
        # One at a time: only the last process is known and could be stopped.
        with self.turn:
            try:
                self.path = self.read() or launchd_path() or self.path
            finally:
                self.done.set()

    def read(self):
        shell = self.env.get("SHELL") or pwd.getpwuid(os.getuid()).pw_shell
        words = [*without_stubs(), shell, "-ilc", f"echo; echo {MARK}; /usr/bin/printenv PATH; echo {MARK}"]
        # A file, because a job that the start files leave behind would keep a pipe open.
        with tempfile.TemporaryFile() as out:
            try:
                with self.lock:
                    if self.closed:
                        return ""
                    # A session of its own: no terminal to wait for, and one group to stop.
                    self.process = subprocess.Popen(words, cwd=self.env.get("HOME", "/"), env=self.env, start_new_session=True,
                                                    stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.DEVNULL)
                self.process.wait(self.limit)
            except subprocess.TimeoutExpired:
                self.stop()
            except OSError:
                return ""
            out.seek(0)
            told = out.read().decode(errors="replace").split(f"\n{MARK}\n")
        return told[1].strip() if len(told) == 3 else ""

    def stop(self):
        with self.lock:
            if self.process and self.process.poll() is None:
                os.killpg(self.process.pid, signal.SIGKILL)
                self.process.wait()

    def close(self):
        self.closed = True
        self.stop()


def follow():
    """Stop when the last window is gone."""
    os.set_blocking(ALIVE, True)
    while os.read(ALIVE, 1024):
        pass
    # The main thread itself: a signal that another thread gets would not wake it.
    signal.pthread_kill(threading.main_thread().ident, signal.SIGTERM)
    time.sleep(10)
    os._exit(1)


def tell_runtime(here):
    """The runtime inside the app goes before one that the environment names. A build without one can be given one."""
    runtime = here.parent / "runtime/pi"
    if runtime.is_file():
        os.environ["BC_RUNTIME"] = str(runtime)


def main():
    for fd in (LOCK, ALIVE):
        os.set_inheritable(fd, False)
    path = os.environ.get("PATH", "")
    shell = Shell(dict(os.environ))

    def look():
        found = search_path(path, Path.home(), shell.path)
        # Codex that a person had this app install.
        os.environ["PATH"] = setup.HERE.join(found) if setup.HERE else found

    def ask():
        shell.ask()
        look()

    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    os.umask(0o077)
    here = Path(__file__).resolve().parent
    tell_runtime(here)
    sys.path.insert(0, str(here / "tools/mcp"))
    import bridge
    import models
    import runtime
    import server
    import setup
    # Beside the workspace, in the data folder of the app.
    setup.begin(Path(sys.argv[sys.argv.index("--workspace") + 1]).parent / "codex")
    # The assistant that comes with the app, when BC_RUNTIME names its program.
    runtime.begin(Path(sys.argv[sys.argv.index("--workspace") + 1]).parent / "runtime")
    look()
    threading.Thread(target=ask, daemon=True).start()
    # Somebody asked for another look, perhaps after installing something: the start files may name a new folder now.
    models.paths = ask
    models.searching = lambda: not shell.done.is_set()
    plain = bridge.GET["/v1/state"]

    def state(handler, query):
        # An assistant that is installed while the app is open may bring a folder of its own.
        look()
        if not shell.done.is_set() and not (shutil.which("agy") or shutil.which("codex") and shutil.which("node")):
            # Better a moment later than telling a person to install what is there.
            shell.done.wait(2)
            look()
        return plain(handler, query)

    bridge.GET["/v1/state"] = state
    sys.argv.append("--bridge-only")
    sys.stderr = server.Log()
    threading.Thread(target=follow, daemon=True).start()
    try:
        server.main()
    finally:
        shell.close()


if __name__ == "__main__":
    main()
