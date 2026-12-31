"""The conversations of a workspace: .canvas/sessions.json. What was said is in chat.jsonl and the inbox."""
import json
import re
import time

from runs import clip, new_id
from store import encode

TALK = re.compile(r"s-[0-9a-f]{12}")
SHOWN, KEPT = 50, 300


class Talks:
    def __init__(self, store):
        self.store = store

    def load(self):
        try:
            found = json.loads(self.store.text("sessions.json"))
            return {k: v for k, v in found.items() if TALK.fullmatch(k) and isinstance(v, dict)}
        except (ValueError, AttributeError):
            return {}

    def change(self, id_, act):
        """Apply act(talk) to a conversation that exists. False when there is none."""
        with self.store.locked():
            talks = self.load()
            if id_ not in talks:
                return False
            act(talks[id_])
            self.save(talks)
            return True

    def save(self, talks):
        kept = sorted(talks.items(), key=lambda t: t[1]["at"], reverse=True)[:KEPT]
        self.store.write(self.store.root / "sessions.json", encode(dict(kept)))

    def enter(self, id_, text, agents):
        """The conversation a message belongs to: None is the latest one, as an older editor means it, "" a new one."""
        with self.store.locked():
            talks = self.load()
            if id_ is None:
                id_ = max((k for k, t in talks.items() if not t.get("gone")), key=lambda k: talks[k]["at"], default="")
            if not isinstance(id_, str) or id_ and id_ not in talks:
                return ""
            if not id_:
                id_ = new_id("s")
                talks[id_] = dict(title=clip(text, 72), agents=[], at=0)
            talk = talks[id_]
            talk.pop("gone", None)
            talk["at"] = max(round(time.time() * 1000), max(t["at"] for t in talks.values()) + 1)
            talk["agents"] = list(dict.fromkeys([*talk["agents"], *agents]))
            self.save(talks)
            return id_

    def listing(self, busy):
        talks = sorted(((k, t) for k, t in self.load().items() if not t.get("gone")), key=lambda t: t[1]["at"], reverse=True)
        return [dict(id=k, title=t["title"], agents=t["agents"], busy=k in busy, at=t["at"]) for k, t in talks[:SHOWN]]

    def memory(self, id_, agent, session=None):
        """The assistant's own number for this conversation: read it, or keep a new one."""
        if session is not None:
            self.change(id_, lambda talk: talk.setdefault("own", {}).update({agent: session}))
            return session
        own = str(self.load().get(id_, {}).get("own", {}).get(agent, ""))
        return own if re.fullmatch(r"[A-Za-z0-9_-]{8,128}", own) else ""
