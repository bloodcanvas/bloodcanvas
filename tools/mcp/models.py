"""The assistants on this computer, their models and levels, as their own commands list them."""
import atexit
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

import health
import looks
import runtime
from health import NAMES
from sessions import PI_ALONE, environment, private

ORDER = ("low", "medium", "high", "xhigh", "max")
# What a page is drawn with when nobody chose.
FIRST = {"agy": "gemini-4-neon"}
SAFE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
# Of Pi: the service, a stroke, and the model's name there.
SERVED = re.compile(r"(?=.{3,64}$)[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._:/@-]*")


def codex_models(text):
    found = []
    for m in json.loads(text)["models"]:
        # "ultra" hands work to helpers, which these sessions do not have.
        levels = [x["effort"] for x in m.get("supported_reasoning_levels") or []]
        if m.get("visibility") == "list" and SAFE.fullmatch(m["slug"]):
            found.append(dict(id=m["slug"], name=m.get("display_name") or m["slug"], levels=[x for x in ORDER if x in levels]))
    return found


def agy_models(text):
    """Lines like "gemini-4-neon-low<tab>Gemini Neon (Low)": one model for each level."""
    found = {}
    for line in text.splitlines():
        id_, _, name = line.strip().partition("\t")
        # An orchestrator sends out other agents.
        if not name or not SAFE.fullmatch(id_) or "orchestrator" in id_:
            continue
        stem, _, level = id_.rpartition("-")
        if level not in ORDER:
            stem, level = id_, ""
        m = found.setdefault(stem, dict(id=stem, name=re.sub(r"\s*\([^()]*\)$", "", name.strip()) or stem, levels=[]))
        if level:
            m["levels"].append(level)
    for m in found.values():
        m["levels"].sort(key=ORDER.index)
    return list(found.values())


def pi_models(text):
    """The answer to PI_LIST. Of a model only what is shown is kept: its entry may hold addresses and headers with keys."""
    answers = [json.loads(line) for line in text.split("\n") if line.startswith("{")]
    listed = next((a["data"]["models"] for a in answers if a.get("type") == "response" and a.get("success")), None)
    if listed is None:
        raise ValueError("no list of models")
    found = []
    for m in listed:
        id_ = f"{m.get('provider')}/{m['id']}"
        # Pi leaves out what a model maps to null, and has the two highest only when they are mapped.
        ways = m.get("thinkingLevelMap") or {}
        levels = [x for x in ORDER if (ways.get(x) if x in ways or x in ("xhigh", "max") else True)] if m.get("reasoning") else []
        if m.get("provider") and SERVED.fullmatch(id_):
            found.append(dict(id=id_, name=str(m.get("name") or m["id"])[:64], levels=levels))
    return found


# Asked through its protocol, because the list for people is a table. The program ends with its input.
PI_LIST = b'{"id":"models","type":"get_available_models"}\n'
COMMANDS = {"agy": (["models"], agy_models), "codex": (["debug", "models"], codex_models), "pi": (PI_ALONE, pi_models)}
INPUT = {"pi": PI_LIST}
# Codex lists its models to anybody, so it is asked first whether somebody is signed in. The list of agy needs that itself.
SIGNED_IN = {"codex": ["login", "status"]}
# States in which there is no use in asking an assistant for a design.
UNFIT = ("missing", "out", "offline", "old", "node", "broken", "key")
# Seconds until a look is taken again: at something that is wrong, at a list that could not be read, and at what is well.
SOON, LATER, SELDOM = 4, 60, 3600
# The lists of models from last time, in the folder of the project.
KEPT = "models.json"
# What stays wrong is looked at less and less, down to this.
RARE = 30
# So long a run that was refused counts more than a program that still believes to be signed in. Not longer: nobody can try again meanwhile.
REFUSED = 8


def identity(exe):
    """Another version of the program is another file."""
    try:
        real = os.path.realpath(exe)
        about = os.stat(real)
        return real, about.st_mtime_ns, about.st_size, about.st_ino
    except OSError:
        return None


class Look:
    """What was last seen of one program."""

    def __init__(self):
        self.state, self.at, self.exe, self.thread = "?", None, None, None
        # When it went wrong, and whether a person asked for a look that is not over yet.
        self.since, self.asked = 0, False


def pause(seen, fresh, watched):
    """Seconds between two looks at a program that did not change. `watched`: somebody has the list open."""
    if seen.state in UNFIT:
        return SOON if watched else min(RARE, max(SOON, (time.monotonic() - seen.since) / 30))
    return SELDOM if fresh else LATER


def paths():
    """Learns where programs are now. The app for the Mac asks the login shell here, see platform/macos/serve.py."""


def searching():
    """Whether it is not known yet where all programs are. The app for the Mac says so while its login shell has not answered."""
    return False


class Catalog:
    """What the assistants are and can do. Read in the background, because asking takes seconds."""

    def __init__(self, store):
        self.lock = threading.Lock()
        self.store = store
        self.models, self.seen = {}, {name: Look() for name in COMMANDS}
        # Those whose list was read by this program. The others have the one from last time.
        self.fresh = set()
        self.recall()
        # What only a run finds out: a quota that is used up, until when, and programs too old to be asked.
        self.spent, self.old, self.refused = {}, {}, {}
        self.wire, self.again = Look(), None
        self.running, self.closed = set(), False
        # A command that hangs must not outlive the server.
        atexit.register(self.close)

    def close(self, patience=3):
        with self.lock:
            self.closed = True
            for p in self.running:
                p.kill()
        end = time.monotonic() + patience
        for thread in [self.again, self.wire.thread] + [seen.thread for seen in self.seen.values()]:
            if thread:
                thread.join(max(0, end - time.monotonic()))

    def ask(self, words, given=b""):
        """What a program prints, its complaints, and how it ended. Raises TimeoutExpired."""
        with self.lock:
            if self.closed:
                raise OSError("closing")
            p = subprocess.Popen(words, cwd=private("page"), env=environment(), stdin=subprocess.PIPE if given else subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.running.add(p)
        try:
            out, noise = p.communicate(given or None, timeout=40)
            return out.decode(errors="replace"), noise.decode(errors="replace"), p.returncode
        finally:
            with self.lock:
                self.running.discard(p)
            p.kill()
            p.wait()

    def look(self):
        """Look at everything again because a person asks for it. Whoever asks meanwhile gets the same look."""
        with self.lock:
            if self.closed or self.again and self.again.is_alive():
                return
            for seen in self.seen.values():
                seen.asked = True
            self.again = threading.Thread(target=self.look_now, daemon=True)
            self.again.start()

    def look_now(self):
        try:
            paths()
            # One that is under way may have begun before the person changed something.
            for seen in (self.wire, *self.seen.values()):
                if seen.thread:
                    seen.thread.join()
                seen.at = None
            self.refused.clear()
            self.refresh()
            for seen in self.seen.values():
                if seen.thread:
                    seen.thread.join()
                seen.asked = False
        finally:
            for seen in self.seen.values():
                seen.asked = False

    def refresh(self, watched=False):
        """Look again at whatever is due."""
        self.begin(self.wire, 0 if self.wire.at is None else SOON, self.plug)
        for name, seen in self.seen.items():
            exe = shutil.which(name)
            if not exe:
                seen.state, seen.at = "?", None
                continue
            wait = 0 if seen.at is None or seen.exe != identity(exe) else pause(seen, name in self.fresh, watched)
            self.begin(seen, wait, self.read, name, exe)

    def begin(self, seen, wait, look, *more):
        with self.lock:
            if self.closed or seen.thread and seen.thread.is_alive() or seen.at is not None and time.monotonic() - seen.at < wait:
                return
            seen.thread = threading.Thread(target=look, args=(seen, *more), daemon=True)
            seen.thread.start()

    def plug(self, seen):
        seen.state, seen.at = "" if health.network() else "offline", time.monotonic()

    def read(self, seen, name, exe):
        me = identity(exe)
        words, parse = COMMANDS[name]
        state = "node" if health.lacks_node(exe) else "?"
        try:
            # "codex exec" takes a key from here, and "login status" does not count it.
            asks = None if name == "codex" and os.environ.get("CODEX_API_KEY") else SIGNED_IN.get(name)
            for one in filter(None, (asks, words)) if state == "?" else ():
                out, noise, code = self.ask([exe, *one], INPUT.get(name, b""))
                state = health.meaning(noise + out if code else "", code)
                if state:
                    break
            if not state:
                found = parse(out)[:60]
                if name == "pi" and not found:
                    state = "out"  # It lists the models of the services that somebody signed in to.
                self.learn(name, found)
                if not state:
                    self.keep(name)
        except subprocess.TimeoutExpired:
            pass
        except OSError as error:
            print(f"{name}: {type(error).__name__}: {error}", file=sys.stderr)
            state = "broken"
        except (RuntimeError, ValueError, KeyError, TypeError) as error:
            print(f"{name} models: {type(error).__name__}: {error}", file=sys.stderr)
        if state == "?" and not health.starts(exe, cwd=private("page"), env=environment()):
            state = "broken"
        if self.closed:
            return
        if state != seen.state:
            seen.since = time.monotonic()
        if state == "out":
            self.refused.pop(name, None)  # From here on the program itself says when that is over.
        seen.state, seen.exe, seen.at, seen.asked = state, me, time.monotonic(), False

    def learn(self, name, found):
        if found:
            for m in found:
                m["level"] = "low" if "low" in m["levels"] else next(iter(m["levels"]), "")
            # The default comes first.
            found.sort(key=lambda m: m["id"] != FIRST.get(name))
            self.models[name] = found

    def keep(self, name):
        """For the next start, which then does not wait for the programs."""
        self.fresh.add(name)
        with self.lock:
            if self.closed:
                return
            try:
                self.store.write(self.store.root / KEPT, json.dumps(dict(self.models), ensure_ascii=False))
            except OSError as error:
                print(f"{KEPT}: {type(error).__name__}: {error}", file=sys.stderr)

    def recall(self):
        """The lists from last time. The folder may come from anybody, so only what a program could have said is taken."""
        try:
            for name, listed in json.loads(self.store.text(KEPT) or "{}").items():
                found = [dict(id=m["id"], name=m["name"], levels=[x for x in ORDER if x in m["levels"]]) for m in listed[:60]]
                if name in COMMANDS and all((SERVED if name == "pi" else SAFE).fullmatch(m["id"]) and isinstance(m["name"], str) and len(m["name"]) <= 120 for m in found):
                    self.learn(name, found)
        except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError) as error:
            print(f"{KEPT}: {type(error).__name__}: {error}", file=sys.stderr)

    def heard(self, agent, failure=None):
        """A run says how the program is: what went wrong, or nothing when it answered."""
        if failure is None:
            self.spent.pop(agent, None)
            self.old.pop(agent, None)
            self.refused.pop(agent, None)
        elif failure.state == "limited":
            # Without a time it is tried again after a while.
            self.spent[agent] = failure.until, failure.until or time.time() + 600
        elif failure.state == "old" and shutil.which(agent):
            self.old[agent] = identity(shutil.which(agent))
        elif failure.state:
            if failure.state == "out":
                self.refused[agent] = time.monotonic() + REFUSED
            if agent in self.seen:
                self.seen[agent].at = None

    def state(self, agent):
        """One of the states in health.py. "" and "?" mean that it can be asked."""
        if agent == "builtin":
            state = runtime.HERE.health() if runtime.HERE else "missing"
            return state or ("limited" if self.spent.get(agent, (0, 0))[1] > time.time() else "")
        exe = shutil.which(agent)
        if not exe:
            return "missing"
        if agent in self.old and self.old[agent] == identity(exe):
            return "old"
        if self.refused.get(agent, 0) > time.monotonic():
            return "out"
        state = self.seen[agent].state if agent in self.seen else ""
        return "limited" if state not in UNFIT and self.spent.get(agent, (0, 0))[1] > time.time() else state

    def fit(self, agents):
        """Those that can be asked, the ones with a quota left first."""
        states = {a: self.state(a) for a in agents}
        return sorted((a for a in agents if states[a] not in UNFIT), key=lambda a: states[a] == "limited")

    def need(self, agents):
        """What to tell a person when nobody can draw now, or None."""
        states = {a: self.state(a) for a in agents}
        if all(s == "missing" for s in states.values()):
            return health.words("missing", "agy")
        if self.wire.state == "offline":
            return health.unplugged()
        if any(s in ("", "?") for s in states.values()):
            return None
        state, agent = next((state, a) for state in ("limited", "out", "offline", "old", "node", "broken") for a in agents if states[a] == state)
        return health.words(state, agent, self.spent.get(agent, (None,))[0], states)

    def failed_now(self, agents):
        """Whether one of them was refused by its service a moment ago."""
        return any(self.refused.get(a, 0) > time.monotonic() for a in agents)

    def of(self, agent):
        if agent == "builtin" and runtime.HERE and (own := runtime.HERE.models()):
            return own
        return self.models.get(agent) or [dict(id="", name="默认", levels=[], level="")]

    def shown(self, agent, state):
        """The state in a word for the list, and how many seconds ago somebody looked."""
        seen = self.seen.get(agent)
        looked = 0 if state == "missing" else None if not seen or seen.at is None else int(time.monotonic() - seen.at)
        looking = seen and (seen.asked or state == "?" and seen.exe is None)
        return dict(state="looking" if looking else "ready" if state in ("", "?") else state, fix=health.mend(state, agent),
                    **({} if looked is None else dict(looked=looked)))

    def listing(self, agents, watched=False):
        self.refresh(watched)
        found = []
        for a in agents:
            state = self.state(a)
            if a in health.EXTRA and state == "missing":
                continue
            ready = state not in UNFIT
            found.append(dict(id=a, name=NAMES[a], ready=ready, why=health.brief(state, a), **self.shown(a, state), models=self.of(a) if ready else [],
                              reference=looks.MOST if a in looks.SEES and ready else 0))
        return found

    def settle(self, choice):
        """A choice made of listed values only, with a name to show, or None."""
        agent, model, level = (choice.get(k) or "" for k in ("agent", "model", "level"))
        if not all(isinstance(v, str) for v in (agent, model, level)):
            return None
        if model and agent in COMMANDS and agent not in self.models:
            # Only just started: the list may be on its way.
            self.refresh()
            if agent in self.seen and self.seen[agent].thread:
                # Answered before the editor stops waiting, which is after 15 seconds.
                self.seen[agent].thread.join(12)
        listed = self.of(agent)
        found = next((m for m in listed if m["id"] == model), None) if model else listed[0]
        if not found or level and level not in found["levels"]:
            return None
        return dict(agent=agent, model=found["id"], level=level or found["level"], name=found["name"] if found["id"] else "")
