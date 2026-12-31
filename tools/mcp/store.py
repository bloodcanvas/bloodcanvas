"""The .canvas/ folder: the only shared state between assistants, bridges and the editor."""
from contextlib import contextmanager
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import time

try:
    import fcntl
except ImportError:
    fcntl = None
    import msvcrt

KEEP = 1000
PAGE = 8 << 20
LOG = 1 << 20
RENDERS = 200
PLANS = 60
RENDER_BYTES = 256 << 20
CANDIDATES = ("screens", "proposal", "revision")
FINAL = ("accepted", "partial", "rejected")
STATUSES = (*FINAL, "stale", "invalid")
# A project may come from someone else, with links in .canvas/ that lead out of it.
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def direct(path, flags):
    """An opener that never follows a link."""
    return os.open(path, flags | NOFOLLOW, 0o600)


def refuse_link(path):
    if path.is_symlink():
        raise RuntimeError(f"{path.name} 不能是符号链接")


def acquire(path, wait=True):
    """An exclusive cross-process lock, or None. The system drops it if the holder dies."""
    stream = open(path, "a+b", opener=direct)
    try:
        if fcntl:
            fcntl.flock(stream, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        else:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK if wait else msvcrt.LK_NBLCK, 1)
        return stream
    except OSError:
        stream.close()
        if wait:
            raise
        return None


class Store:
    def __init__(self, workspace):
        self.workspace = Path(workspace).resolve()
        if not self.workspace.is_dir():
            raise RuntimeError(f"工作目录不存在：{self.workspace}")
        self.root = self.workspace / ".canvas"
        self.inbox = self.root / "inbox"
        self.renders = self.root / "renders"
        self.runs = self.root / "runs"
        self.plans = self.root / "plans"
        for folder in (self.root, self.inbox, self.renders, self.runs, self.plans):
            refuse_link(folder)
            folder.mkdir(mode=0o700, exist_ok=True)
        for entry in self.root.iterdir():
            refuse_link(entry)
        # The folder holds conversations and drafts, and it often lies in somebody's repository.
        ignore = self.root / ".gitignore"
        if not ignore.is_symlink() and not ignore.exists():
            self.write(ignore, "*\n")
        self.folder = self.identity()

    def identity(self):
        """A random id that tells this folder from others with the same name, and from copies of it."""
        place = self.root.stat().st_ino
        with self.locked():
            try:
                saved = json.loads(self.text("folder"))
                if saved["place"] == place and re.fullmatch(r"[0-9a-f]{32}", saved["id"]):
                    return saved["id"]
            except (ValueError, KeyError, TypeError):
                pass
            id_ = secrets.token_hex(16)
            self.write(self.root / "folder", encode(dict(id=id_, place=place)))
            return id_

    @contextmanager
    def locked(self):
        for folder in (self.root, self.inbox, self.renders, self.runs, self.plans):
            refuse_link(folder)
        stream = acquire(self.root / "lock")
        try:
            yield
        finally:
            stream.close()

    def write(self, path, text):
        """Readers see the old file or the new one, never a part."""
        tmp = path.with_name(f".{path.name}.{secrets.token_hex(6)}")
        try:
            with open(tmp, "x", encoding="utf-8", newline="", opener=lambda p, f: os.open(p, f, 0o600)) as stream:
                stream.write(text)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

    def text(self, name):
        try:
            with open(self.root / name, encoding="utf-8", opener=direct) as stream:
                return stream.read()
        except FileNotFoundError:
            return ""

    def append(self, name, row):
        """Add a line to a log. A full log keeps its newer half. The caller holds the lock."""
        line = encode(dict(row, time=round(time.time(), 3))) + "\n"
        path = self.root / name
        with open(path, "a+b", opener=direct) as stream:
            if stream.tell() + len(line.encode()) <= LOG:
                stream.write(line.encode())
                return
            stream.seek(max(0, stream.tell() - LOG // 2))
            stream.readline()
            kept = stream.read().decode(errors="replace")
        self.write(path, kept + line)

    def keep_plan(self, id_, value):
        """What a run drew, for drawing one page again and for later messages."""
        with self.locked():
            self.write(self.plans / f"{id_}.json", encode(value))
            made = sorted((p for p in self.plans.iterdir() if re.fullmatch(r"r-[0-9a-f]{12}\.json", p.name)),
                          key=lambda p: p.stat().st_mtime_ns, reverse=True)
            for old in made[PLANS:]:
                old.unlink(missing_ok=True)

    def plan(self, id_):
        """The kept plan of a run."""
        try:
            return json.loads(self.text(f"plans/{id_}.json"))
        except (ValueError, OSError):
            return None

    def talk(self, session, most=12):
        """The last lines of a conversation."""
        rows = []
        for line in reversed(self.text("chat.jsonl").splitlines()):
            if len(rows) == most:
                break
            try:
                row = json.loads(line)
                if row.get("session") == session:
                    rows.append((row["role"], str(row["text"])))
            except (ValueError, KeyError, TypeError):
                pass
        return rows[::-1]

    def render(self, art):
        """Keep a drawing and drop the oldest ones. Only files made here are ever removed."""
        path = self.renders / f"{hashlib.sha256(art.encode()).hexdigest()[:24]}.svg"
        with self.locked():
            self.write(path, art)
            made = [(p.stat().st_mtime_ns, p.stat().st_size, p) for p in self.renders.iterdir()
                    if p != path and re.fullmatch(r"[0-9a-f]{24}\.svg|\.[0-9a-f]{24}\.svg\.[0-9a-f]{12}", p.name)]
            size = path.stat().st_size
            for i, (_, bytes_, old) in enumerate(sorted(made, reverse=True), 2):
                size += bytes_
                if i > RENDERS or size > RENDER_BYTES:
                    old.unlink(missing_ok=True)
        return path

    # -- synced from the editor --------------------------------------------

    def sync(self, project, selection):
        with self.locked():
            self.write(self.root / "project.json", project)
            self.write(self.root / "selection.json", selection)

    def handoff(self, html):
        """A design for a coding assistant, as a file of its own. The last ones stay for whoever still reads them."""
        folder = self.root / "handoff"
        with self.locked():
            refuse_link(folder)
            folder.mkdir(mode=0o700, exist_ok=True)
            old = sorted(folder.glob("design-*.html"))
            number = int(old[-1].stem[7:]) + 1 if old else 1
            path = folder / f"design-{number:06}.html"
            self.write(path, html)
            for one in old[:-9]:
                one.unlink(missing_ok=True)
        return path

    def synced(self):
        """Matching (project text, selection text, time)."""
        with self.locked():
            project = self.text("project.json")
            if not project:
                return "", "", 0
            return project, self.text("selection.json"), (self.root / "project.json").stat().st_mtime

    # -- to the editor -----------------------------------------------------

    def ids(self):
        return sorted(int(p.stem) for p in self.inbox.iterdir() if re.fullmatch(r"[1-9][0-9]{0,15}\.json", p.name))

    def seq(self):
        try:
            return int(self.text("seq"))
        except ValueError:
            return max(self.ids(), default=0)

    def publish(self, kind, body, **about):
        with self.locked():
            return self.add(kind, body, **about)

    def add(self, kind, body, **about):
        """Add an inbox item. The number is only visible once its file is complete. The caller holds the lock."""
        body = encode(body)
        if len(body.encode()) > PAGE:
            raise RuntimeError("单条内容超过 8 MiB，请拆开提交")
        ids = self.ids()
        seq = max(self.seq(), max(ids, default=0)) + 1
        self.write(self.inbox / f"{seq}.json",
                   encode(dict(seq=seq, kind=kind, body=body, time=round(time.time(), 3), **about)))
        self.write(self.root / "seq", str(seq))
        self.drop(ids[:-KEEP])
        return seq

    def drop(self, seqs):
        for old in seqs:
            (self.inbox / f"{old}.json").unlink(missing_ok=True)
            (self.inbox / f"{old}.result").unlink(missing_ok=True)

    def item(self, seq, kind="json"):
        try:
            with open(self.inbox / f"{seq}.{kind}", encoding="utf-8", opener=direct) as stream:
                return json.load(stream)
        except (FileNotFoundError, ValueError):
            return None
        except OSError as error:
            if error.errno == errno.ELOOP:
                return None
            raise

    def after(self, seq, limit=50, size=PAGE):
        """One page of items, and the number to continue from."""
        latest = self.seq()
        items = []
        for i in self.ids():
            if not seq < i <= latest:
                continue
            item = self.item(i)
            if item is None:
                continue
            size -= len(item["body"].encode())
            if len(items) == limit or items and size < 0:
                break
            items.append({k: item[k] for k in ("seq", "kind", "body")})
        return items[-1]["seq"] if items else seq, items

    def message(self, role, text, **more):
        with self.locked():
            self.append("chat.jsonl", dict(role=role, text=text, **more))
        return self.publish("message", dict(role=role, text=text, **more))

    def result(self, id_, status, note="", seq=None):
        """Keep what became of a candidate beside it. The user's first decision stands."""
        if not seq and id_:
            # An older editor names no item: it means the latest one with this id.
            seq = next((s["seq"] for s in self.submissions(1, id_)), None)
        with self.locked():
            item = self.item(seq) if seq else None
            # Nothing to decide here, or a candidate of another folder with the same number.
            if not item or item["kind"] not in CANDIDATES or id_ and item.get("id") != id_:
                return
            if (self.item(seq, "result") or {}).get("status") not in FINAL:
                self.write(self.inbox / f"{seq}.result", encode(dict(status=status, note=note, time=round(time.time(), 3))))

    def submissions(self, limit=8, id_=None):
        """Latest candidates first, with what the user did with them."""
        found = []
        for seq in reversed(self.ids()):
            item = self.item(seq)
            if not item or item["kind"] not in CANDIDATES or id_ and item.get("id") != id_:
                continue
            verdict = self.item(seq, "result")
            found.append(dict(id=item["id"], seq=seq, kind=item["kind"], intent=item.get("intent", ""),
                              status=verdict["status"] if verdict else "pending", note=verdict["note"] if verdict else "",
                              body=item["body"]))
            if len(found) == limit:
                break
        return found
