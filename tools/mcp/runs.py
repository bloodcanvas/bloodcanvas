"""Live progress of assistants. A file in .canvas/runs/ is a run that has not ended; its lock is held by whoever answers for it."""
import json
import re
import secrets
import threading

from store import acquire, encode

LAST = ("done", "failed", "stopped")
# Nobody asked for this, so it is a failure and not a stop.
GONE = "程序中途退出，画好的页都还在，可以重试"
# The keys of pages that are known by name before there is a plan.
WISH = "wish-"
RUN = re.compile(r"r-[0-9a-f]{12}")


def new_id(kind):
    return f"{kind}-{secrets.token_hex(6)}"


def clip(text, size):
    """One line of at most `size` bytes."""
    text = " ".join(str(text).split())
    if len(text.encode()) <= size:
        return text
    return text.encode()[:size - 3].decode(errors="ignore") + "…"


class Runs:
    def __init__(self, store):
        self.store = store
        self.held, self.guard = {}, threading.Lock()

    @property
    def root(self):
        return self.store.runs

    def path(self, id_):
        return self.root / f"{id_}.json"

    def load(self, id_):
        try:
            return json.loads(self.store.text(f"runs/{id_}.json"))
        except ValueError:
            return None

    def publish(self, saved):
        """The caller holds the store. Only the newest state is kept, except where a sketch refers to an older one."""
        body = saved["body"]
        seq = self.store.add("run", body)
        if saved["last"]:
            self.store.drop([saved["last"]])
        saved["last"] = seq
        if body["state"] in LAST:
            self.path(body["run"]).unlink(missing_ok=True)
            (self.root / f"{body['run']}.lock").unlink(missing_ok=True)
        else:
            self.store.write(self.path(body["run"]), encode(saved))

    def create(self, batch, direction=1, of=1, title="", state="queued", step="", screens=(), id_="", **more):
        """A new run, or an ended one that goes on under its own number."""
        id_ = id_ or new_id("r")
        lock = acquire(self.root / f"{id_}.lock")
        with self.guard:
            self.held[id_] = lock
        body = dict(run=id_, batch=batch, direction=direction, of=of, state=state, title=title, step=step,
                    screens=list(screens), error="", **more)
        with self.store.locked():
            self.publish(dict(body=body, last=0, drawn=[]))
        return id_

    def update(self, id_, change):
        """Apply change(body) and tell the editor. False when the run has ended."""
        with self.store.locked():
            saved = self.load(id_)
            if saved is None:
                return False
            before = encode(saved["body"])
            change(saved["body"])
            if encode(saved["body"]) != before:
                self.publish(saved)
            return True

    def propose(self, id_, plan):
        """Leave a plan for the program that draws it."""
        with self.store.locked():
            saved = self.load(id_)
            if saved:
                self.store.write(self.path(id_), encode(dict(saved, plan=plan)))
            return bool(saved)

    def step(self, id_, text):
        return self.update(id_, lambda body: body.update(step=clip(text, 120)))

    def sketch(self, id_, key, frame, change, part=False):
        with self.store.locked():
            saved = self.load(id_)
            if saved is None:
                return False
            # A redrawn screen replaces its older sketch.
            old = [d for d in saved["drawn"] if d[0] == key]
            seq = self.store.add("sketch", dict(run=id_, key=key, frame=frame, **(dict(part=True) if part else {})))
            self.store.drop([d[1] for d in old])
            # The state before the first sketch stays, so nobody reads a sketch of a run they never heard of.
            before, saved["last"] = saved["last"], 0
            saved.setdefault("first", before)
            if before != saved["first"]:
                self.store.drop([before])
            saved["drawn"] = [d for d in saved["drawn"] if d[0] != key] + [[key, seq]]
            change(saved["body"])
            self.publish(saved)
            return True

    def forget(self, id_):
        """The candidate has taken the place of the sketches."""
        with self.store.locked():
            saved = self.load(id_)
            if saved:
                self.store.drop([d[1] for d in saved["drawn"]] + [saved.pop("first", 0)])
                saved["drawn"] = []
                self.store.write(self.path(id_), encode(saved))

    def end(self, id_, state, error="", step=""):
        def change(body):
            body.update(state=state, error=clip(error, 300), step=step)
            body.pop("hold", None)
            for screen in body["screens"]:
                if screen["state"] == "drawing":
                    screen["state"] = "waiting"
            # Pages that only the user has named, and no plan took up.
            body["screens"] = [s for s in body["screens"] if not s["key"].startswith(WISH)]
        try:
            return self.update(id_, change)
        finally:
            with self.guard:
                lock = self.held.pop(id_, None)
            if lock:
                lock.close()

    def lose(self, id_, told):
        """The program ends in the middle of a run. `told` has the conversations that heard of it."""
        saved = self.load(id_)
        session = saved and saved["body"].get("session")
        if session and session not in told:
            told.add(session)
            self.store.message("status", GONE, session=session)
        return self.end(id_, "failed", GONE)

    def ended(self):
        """The last word on every run that is no longer open."""
        found = {}
        for seq in self.store.ids():
            item = self.store.item(seq)
            if item and item["kind"] == "run":
                body = json.loads(item["body"])
                found[body["run"]] = body
        return [b for b in found.values() if b["state"] in LAST]

    def amend(self, id_, **more):
        """Say something more about a run that has ended."""
        with self.store.locked():
            if self.load(id_):
                return
            for seq in reversed(self.store.ids()):
                item = self.store.item(seq)
                body = json.loads(item["body"]) if item and item["kind"] == "run" else {}
                if body.get("run") == id_:
                    if body["state"] in LAST:
                        self.store.add("run", dict(body, **more))
                        self.store.drop([seq])
                    return

    def open(self):
        """Runs that have not ended. Those whose program is gone are reported as failed."""
        found, told = [], set()
        for path in sorted(self.root.glob("r-*.json")):
            id_ = path.stem
            if not RUN.fullmatch(id_):
                continue
            with self.guard:
                mine = id_ in self.held
            lock = None if mine else acquire(self.root / f"{id_}.lock", wait=False)
            if lock:
                self.lose(id_, told)
                (self.root / f"{id_}.lock").unlink(missing_ok=True)
                lock.close()
            else:
                found.append(id_)
        return found
