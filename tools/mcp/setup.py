"""Installs Codex and signs in to it when a person presses a button in the app. See docs/v1-setup.md.

Only OpenAI's own package is taken, over https, and its digest and Apple signature are checked before it runs for the first time.
It stays in the folder of the app: no other copy, no start file of a shell and no setting is touched.
Signing in is Codex's own command, which opens the browser. What it prints is only searched for the reason of a failure and never kept,
because the address of the sign-in is in it.
"""
import atexit
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time

import health
from models import identity
from sessions import environment, kill, private

SOURCE = "releases.openai.com"
BASE = f"https://{SOURCE}/codex"
# Whose signature the programs must have: "Developer ID Application: OpenAI OpCo, LLC".
SIGNED = ('=anchor apple generic and certificate 1[field.1.2.840.113635.100.6.2.6] exists'
          ' and certificate leaf[field.1.2.840.113635.100.6.1.13] exists and certificate leaf[subject.OU] = "2DC432GLL2"')
PROGRAMS = ("bin/codex", "bin/codex-code-mode-host", "codex-path/rg")
MACHO = (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe")
# What is said before anybody asked the network, in MB.
ABOUT = {"aarch64": 178, "x86_64": 192}
OLDEST = 12
ROOM = 900 << 20
MOST, UNPACKED = 600 << 20, 2 << 30
# How curl ends when the network is the reason, and when somebody stands between.
LOST = (5, 6, 7, 16, 18, 28, 35, 52, 55, 56, 92)
WATCHED = (51, 58, 60, 77, 83, 90, 91)

SAY = {
    "offline": ("连不上 OpenAI 的服务。", "检查网络或代理，然后再点一次，已下载的部分会留着。"),
    "blocked": ("当前网络不允许连接 OpenAI。", "换一个网络再试。公司的电脑请问管理员。"),
    "service": ("OpenAI 的下载服务暂时没有回应。", "过几分钟再点一次，已下载的部分会留着。"),
    "space": ("磁盘空间不够，安装 Codex 需要约 1 GB。", "腾出空间后再点一次。"),
    "folder": ("应用的数据文件夹不能写入，没有装上 Codex。", "看看磁盘是不是满了，然后再点一次。"),
    "macos": ("Codex 需要 macOS 12 或更新的版本。", "先在系统设置里更新 macOS，或者改用反重力。"),
    "damaged": ("下载的文件不完整，已经删除，没有运行。", "再点一次会重新下载。"),
    "untrusted": ("下载的文件没有 OpenAI 的有效签名，已经删除，没有运行。", "换一个网络再试。"),
    "dead": ("装好的 Codex 打不开，已经删除。", "再点一次会重新下载，或者改用反重力。"),
    "port": ("登录要用的端口被别的程序占着。", "关掉其他正在登录 Codex 的窗口，然后再点一次。"),
    "company": ("公司的设置不允许这样登录 Codex。", "请问管理员该用哪个账号或方式。"),
    "closed": ("登录没有完成。", "再点一次会重新打开登录页面。"),
    "unsure": ("看不出 Codex 有没有登录，所以没有开始登录。", "再点一次。一直这样的话，在终端运行 codex login status 看它提示什么。"),
}
PHASES = {"download": "正在下载 Codex。", "check": "正在检查下载的文件。", "unpack": "正在安装 Codex。", "browser": "在浏览器里登录后会自动继续。"}
COMPANY = re.compile(r"login is disabled|not allowed|not permitted|workspace|administrator|managed", re.I)

# The one of this app. A server that an assistant started has none.
HERE = None


class Failed(Exception):
    pass


class Cancelled(Exception):
    pass


def machine():
    """platform.mac_ver() may tell an old number to be compatible, and platform.machine() the one that Rosetta plays."""
    def ask(*words):
        try:
            return subprocess.run(words, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""
    mac = platform.system() == "Darwin"
    return dict(system=platform.system().lower(), macos=ask("/usr/bin/sw_vers", "-productVersion") if mac else "",
                arm=mac and ask("/usr/sbin/sysctl", "-n", "hw.optional.arm64") == "1")


def system_proxy():
    """The proxy of the system settings, which curl does not look at. Empty when there is none, or the environment names one."""
    if any(os.environ.get(k) for k in ("https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY")):
        return ""
    try:
        told = subprocess.run(["/usr/sbin/scutil", "--proxy"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    found = dict(re.findall(r"^\s*(HTTPS\w+) : (\S+)$", told, re.M))
    return f"{found['HTTPSProxy']}:{found.get('HTTPSPort', '443')}" if found.get("HTTPSEnable") == "1" and found.get("HTTPSProxy") else ""


def begin(folder):
    global HERE
    HERE = Setup(folder)
    return HERE


class Setup:
    def __init__(self, root, curl="/usr/bin/curl", codesign="/usr/bin/codesign", proxy=system_proxy, machine=machine,
                 free=lambda folder: shutil.disk_usage(folder).free, rest=2, patience=600):
        self.root, self.curl, self.codesign, self.proxy = Path(root), curl, codesign, proxy
        self.machine, self.free, self.rest, self.patience = machine, free, rest, patience
        self.bin = self.root / "current/bin"
        self.guard, self.task, self.process = threading.Lock(), None, None
        # `halt` ends the work under way, `keep` says that its download is still wanted.
        self.halt, self.keep, self.closed = threading.Event(), False, False
        self.now, self.known, self.about = self.idle(), {}, None
        # Called when something may have changed for the list of assistants.
        self.changed = lambda: None
        self.tidy()
        atexit.register(self.close)

    @staticmethod
    def idle(failed=""):
        return dict(doing="", phase="", got=0, size=0, failed=failed)

    # ---- what is there ----

    def own(self):
        """The person's own copy, or None."""
        parts = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p and p != str(self.bin)]
        return shutil.which("codex", path=os.pathsep.join(parts))

    def ours(self):
        return (self.bin / "codex").is_file()

    def works(self, exe):
        """Whether a program starts, asked once for each version of it."""
        me = identity(exe)
        if me not in self.known:
            self.known[me] = not health.lacks_node(exe) and health.starts(exe, cwd=private("page"), env=environment())
        return self.known[me]

    def join(self, path):
        """PATH with our copy: behind the person's own one, or before it when that does not start."""
        parts = [p for p in path.split(os.pathsep) if p and p != str(self.bin)]
        if self.ours():
            theirs = shutil.which("codex", path=os.pathsep.join(parts))
            bad = False
            if theirs:
                bad = self.known.get(identity(theirs)) is False
                if identity(theirs) not in self.known:
                    # It may take seconds, and the app waits for an answer.
                    threading.Thread(target=self.works, args=(theirs,), daemon=True).start()
            parts.insert(0 if bad else len(parts), str(self.bin))
        return os.pathsep.join(parts)

    def state(self, ready=False):
        """`ready`: Codex can be asked now, so what went wrong before is over."""
        with self.guard:
            if ready and self.now["failed"]:
                self.now = self.idle()
            now = dict(self.now)
        say, step = SAY.get(now["failed"], (PHASES.get(now["phase"], ""), ""))
        self.about = self.about or self.machine()
        return dict(now, have="own" if self.own() else "ours" if self.ours() else "", say=say, step=step, source=SOURCE, mb=ABOUT[self.target()])

    def target(self):
        return "aarch64" if self.about["arm"] else "x86_64"

    # ---- what a person asks for ----

    def install(self):
        """Also brings a newer version. Returns why it can't begin, or ""."""
        theirs = self.own()
        if theirs and self.works(theirs):
            return "这台 Mac 上已经有 Codex，不用再装。"
        return self.start("install", self.fetch)

    def login(self):
        exe = shutil.which("codex", path=self.join(os.environ.get("PATH", "")))
        return self.start("login", lambda: self.sign_in(exe)) if exe else "还没有安装 Codex。"

    def cancel(self):
        self.keep = False
        self.halt.set()
        return ""

    def remove(self):
        """Takes away our copy. Being signed in belongs to the person's own settings of Codex and stays."""
        with self.guard:
            if self.task and self.task.is_alive():
                return "正在安装或登录，请先取消。"
            shutil.rmtree(self.root, ignore_errors=True)
            self.now = self.idle()
        self.changed()
        return "" if not self.root.exists() else SAY["folder"][0]

    def start(self, doing, work):
        with self.guard:
            if self.closed or self.task and self.task.is_alive():
                return "正在安装或登录，请等它结束。"
            self.halt.clear()
            self.keep = True
            self.now = dict(self.idle(), doing=doing)
            self.task = threading.Thread(target=self.run, args=(work,), daemon=True)
            self.task.start()
        return ""

    def run(self, work):
        failed = ""
        try:
            work()
        except Cancelled:
            if not self.keep:
                self.drop_parts()
        except Failed as failure:
            failed = str(failure)
        except (OSError, EOFError, tarfile.TarError, subprocess.SubprocessError, RuntimeError, ValueError) as error:
            # Only the kind: the text could name folders of the person.
            print(f"setup: {type(error).__name__}", file=sys.stderr)
            failed = "space" if getattr(error, "errno", 0) == 28 else "folder" if isinstance(error, OSError) else "damaged"
        self.now = self.idle(failed)
        if not self.closed:
            self.changed()

    def close(self):
        """The app ends. A download that was begun goes on next time."""
        self.closed = True
        self.halt.set()
        if self.task and self.task is not threading.current_thread():
            self.task.join(5)

    # ---- installing ----

    def tidy(self):
        """What an earlier start left: old versions, and archives that were being unpacked."""
        try:
            used = os.readlink(self.root / "current") if (self.root / "current").is_symlink() else ""
            for path in self.root.iterdir():
                if path.name not in ("current", used) and not path.name.endswith(".part"):
                    shutil.rmtree(path, ignore_errors=True) if path.is_dir() and not path.is_symlink() else path.unlink()
        except OSError:
            pass

    def drop_parts(self, but=None):
        for path in self.root.glob("*.part"):
            if path != but:
                path.unlink()

    def load(self, url, to, *more):
        """One request of curl, which knows the certificates of this Mac. Returns its exit code, the HTTP status and what it printed."""
        proxy = self.proxy()
        words = [self.curl, "-q", "-sSf", "--proto", "=https", "--tlsv1.2", "--connect-timeout", "20", "--speed-limit", "1000", "--speed-time", "60",
                 "--max-filesize", str(MOST), *(["-x", proxy] if proxy else []), *more, "-o", str(to), url]
        process = subprocess.Popen(words, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
        try:
            while True:
                try:
                    out, _ = process.communicate(timeout=.1)
                    return process.returncode, out
                except subprocess.TimeoutExpired:
                    if self.halt.is_set():
                        raise Cancelled() from None
                    if to != "-" and Path(to).exists():
                        self.now["got"] = Path(to).stat().st_size
        finally:
            if process.poll() is None:
                kill(process)
            process.stdout.close()

    def ask(self, url, to, *more):
        """The same, and again after a moment when the network was lost."""
        for left in range(4, -1, -1):
            code, out = self.load(url, to, *more)
            if not code:
                return out
            if code in LOST and left:
                if self.halt.wait(self.rest):
                    raise Cancelled()
                continue
            status = out[-3:].decode(errors="replace")
            raise Failed("offline" if code in LOST else "blocked" if code in WATCHED or status in ("401", "403", "407", "451") else "space" if code == 23 else "service")

    def fetch(self):
        self.about = self.machine()
        number = re.match(r"\d+", self.about["macos"])
        if self.about["system"] != "darwin" or not number or int(number[0]) < OLDEST:
            raise Failed("macos")
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.free(self.root) < ROOM:
            raise Failed("space")
        self.now["phase"] = "download"
        name = f"codex-package-{self.target()}-apple-darwin.tar.gz"
        try:
            index = json.loads(self.ask(f"{BASE}/channels/latest", "-", "-w", ""))
            version = re.fullmatch(r"rust-v(\d+\.\d+\.\d+)", index["tag_name"])[1]
            digest = re.fullmatch(r"sha256:([0-9a-f]{64})", next(a["digest"] for a in index["assets"] if a["name"] == name))[1]
        except (ValueError, KeyError, TypeError, StopIteration):
            raise Failed("service") from None
        url, part = f"{BASE}/releases/{version}/{name}", self.root / f"{version}-{digest[:16]}.part"
        sizes = re.findall(rb"(?im)^content-length:\s*(\d+)", self.ask(url, "-", "-I"))
        size = self.now["size"] = int(sizes[-1]) if sizes else 0
        if not 0 < size <= MOST:
            raise Failed("service")
        self.drop_parts(part)
        if not part.exists() or part.stat().st_size != size:
            if part.exists() and part.stat().st_size > size:
                part.unlink()
            self.ask(url, part, "-C", "-", "-w", "%{http_code}")
        self.now.update(got=size, phase="check")
        try:
            self.check(part, digest)
            self.now["phase"] = "unpack"
            self.unpack(part, version)
        finally:
            # What did not pass is of no use, and what did is installed. Only an app that closes wants it again.
            if not self.halt.is_set():
                part.unlink()

    def check(self, part, digest):
        found = hashlib.sha256()
        with open(part, "rb") as data:
            while piece := data.read(1 << 20):
                found.update(piece)
                self.pause()
        if found.hexdigest() != digest:
            raise Failed("damaged")

    def pause(self):
        if self.halt.is_set():
            raise Cancelled()

    def unpack(self, part, version):
        stage, there = self.root / ".new", self.root / version
        shutil.rmtree(stage, ignore_errors=True)
        stage.mkdir(mode=0o700)
        try:
            programs = self.spread(part, stage)
            if not set(PROGRAMS) <= {str(p.relative_to(stage)) for p in stage.rglob("*") if p.is_file()}:
                raise Failed("damaged")
            for path in {*programs, *(stage / p for p in PROGRAMS)}:
                self.pause()
                signed = subprocess.run([self.codesign, "--verify", "--strict", "-R", SIGNED, str(path)], stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
                if signed.returncode:
                    raise Failed("untrusted")
                path.chmod(0o755)
            if not health.starts(str(stage / "bin/codex"), cwd=private("page"), env=environment()):
                raise Failed("dead")
            self.pause()
            shutil.rmtree(there, ignore_errors=True)
            stage.rename(there)
            link = self.root / ".link"
            link.unlink(missing_ok=True)
            link.symlink_to(version)
            link.replace(self.root / "current")
        finally:
            shutil.rmtree(stage, ignore_errors=True)

    def spread(self, part, stage):
        """Writes the files of the archive, plain files only and all of them inside. Returns those with machine code."""
        found, whole = [], 0
        with tarfile.open(part, "r|gz") as tar:
            for item in tar:
                path = Path(item.name)
                if path.is_absolute() or ".." in path.parts or not (item.isreg() or item.isdir()):
                    raise Failed("damaged")
                to = stage / path
                if item.isdir():
                    to.mkdir(mode=0o700, parents=True, exist_ok=True)
                    continue
                whole += item.size
                if whole > UNPACKED:
                    raise Failed("damaged")
                to.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                source, first = tar.extractfile(item), b""
                with open(to, "xb") as out:
                    while piece := source.read(1 << 20):
                        first = first or piece[:4]
                        out.write(piece)
                        self.pause()
                if first in MACHO:
                    found.append(to)
        return found

    # ---- signing in ----

    def signed_in(self, exe):
        """True or False as Codex says it, None when it says neither."""
        told = subprocess.run([exe, "login", "status"], cwd=private("page"), env=environment(), stdin=subprocess.DEVNULL, capture_output=True, timeout=40)
        text = (told.stdout + told.stderr).decode(errors="replace")
        return True if not told.returncode else False if re.search(r"\bnot logged in\b", text, re.I) else None

    def sign_in(self, exe):
        # "codex login" begins by signing out whoever is signed in, so it only starts when Codex says that nobody is.
        there = self.signed_in(exe)
        if there is None:
            raise Failed("unsure")
        if there:
            return
        self.pause()
        self.now["phase"] = "browser"
        process = subprocess.Popen([exe, "login"], cwd=private("page"), env=environment(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.PIPE, start_new_session=True)
        why = []

        def listen():
            # Never kept or shown: the address of the sign-in is in these lines.
            for line in process.stderr:
                text = line.decode(errors="replace")
                if "://" in text and "error" not in text.lower():
                    continue
                for state, words in (("port", re.compile(r"already in use", re.I)), ("closed", re.compile(r"cancelled", re.I)), ("company", COMPANY),
                                     ("offline", health.OFFLINE)):
                    if words.search(text):
                        why.append(state)
                        break
        ear = threading.Thread(target=listen, daemon=True)
        ear.start()
        end = time.monotonic() + self.patience
        try:
            while process.poll() is None:
                if self.halt.wait(.1):
                    raise Cancelled()
                if time.monotonic() > end:
                    raise Failed("closed")
        finally:
            if process.poll() is None:
                kill(process)
            ear.join(2)
            process.stderr.close()
        if process.returncode:
            raise Failed(why[0] if why else "closed")
