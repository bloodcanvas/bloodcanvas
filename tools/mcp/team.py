"""The editor's way to a team server: keeps the invitation, and passes changes on. See tools/team/README.md."""
import http.client
import ipaddress
import json
import re
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlsplit

from store import encode

FILE = "team.json"
ANSWER = 30 << 20
CHANGES = 24 << 20
# A server or a proxy closes a connection that nobody used for half a minute or more.
IDLE = 20


class Lost(Exception):
    """The server said no, or nothing at all."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    # The invitation must not travel to another address.
    def redirect_request(self, *args):
        return None


def near(host):
    """A computer in the same office. Farther away, anyone on the way could read plain http."""
    try:
        return ipaddress.ip_address(host).is_private
    except ValueError:
        return "." not in host or host.endswith((".local", ".lan", ".internal", ".localhost"))


def read_invite(code):
    url = urlsplit(code.strip())
    match = re.fullmatch(r"(.*)/j/([A-Za-z0-9_-]{20,80})", url.path)
    if url.scheme not in ("http", "https") or not url.hostname or url.username or url.query or url.fragment or not match:
        raise Lost("邀请不完整，请完整粘贴管理员发来的那一行")
    if url.scheme == "http" and not near(url.hostname):
        raise Lost("这个地址在公司网络之外，需要 https")
    return f"{url.scheme}://{url.netloc}{match[1]}", match[2]


class Lines:
    """Connections that stay open for the next call. Hundreds of editors that open a new one each time queue at the server's door."""

    def __init__(self):
        self.guard, self.free = threading.Lock(), []

    def take(self, place):
        now, found, old = time.monotonic(), None, []
        with self.guard:
            for one in self.free[:]:
                if now - one[2] > IDLE:
                    old.append(one)
                elif not found and one[0] == place:
                    found = one
                else:
                    continue
                self.free.remove(one)
        for one in old:
            one[1].close()
        return found and found[1]

    def give(self, place, line):
        with self.guard:
            keep = len(self.free) < 4
            if keep:
                self.free.append((place, line, time.monotonic()))
        if not keep:
            line.close()

    def close(self):
        with self.guard:
            lines, self.free = self.free, []
        for one in lines:
            one[1].close()


LINES = Lines()


def through_proxy(url):
    """Offices often set a proxy for the outside only."""
    parts = urlsplit(url)
    return not near(parts.hostname) and parts.scheme in urllib.request.getproxies() and not urllib.request.proxy_bypass(parts.hostname)


def straight(url, body, headers, timeout):
    """The status and the text of an answer, without following it anywhere else."""
    parts = urlsplit(url)
    place = parts.scheme, parts.netloc
    while True:
        line = LINES.take(place)
        used = line is not None
        if not used:
            line = (http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection)(parts.netloc, timeout=timeout)
        elif line.sock:
            line.sock.settimeout(timeout)
        try:
            line.request("GET" if body is None else "POST", url[len(f"{parts.scheme}://{parts.netloc}"):], body, headers)
            answer = line.getresponse()
            raw = answer.read(ANSWER + 1)
        except BaseException as error:
            line.close()
            # The other side closed it while it was free. Nothing is done twice: the server knows every change by its id.
            if used and isinstance(error, ConnectionError):
                continue
            raise
        if answer.isclosed() and not answer.will_close:
            LINES.give(place, line)
        else:
            line.close()
        return answer.status, raw


def by_proxy(url, body, headers, timeout):
    try:
        with urllib.request.build_opener(NoRedirect).open(urllib.request.Request(url, body, headers), timeout=timeout) as answer:
            return answer.status, answer.read(ANSWER + 1)
    except urllib.error.HTTPError as error:
        with error:
            return error.code, error.read(4000)


def call(url, token, path, body=None, timeout=15):
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    data = encode(body).encode() if body is not None else None
    try:
        status, raw = (by_proxy if through_proxy(url) else straight)(url + path, data, headers, timeout)
        if len(raw) > ANSWER:
            raise Lost("团队服务器的回复太大")
        if status == 200:
            return json.loads(raw)
    except (OSError, ValueError, http.client.HTTPException):
        raise Lost("连不上团队服务器") from None
    try:
        raise Lost(str(json.loads(raw)["error"])[:200])
    except (ValueError, KeyError, TypeError):
        raise Lost(f"团队服务器返回 {status}") from None


def invitation(handler):
    try:
        saved = json.loads(handler.server.store.text(FILE))
        return saved["url"], saved["token"], saved["room"]
    except (ValueError, KeyError, TypeError):
        raise Lost("这个文件夹还没有加入团队") from None


def safely(serve):
    def answer(handler, query):
        try:
            return dict(serve(handler, query), ok=True)
        except Lost as error:
            return dict(ok=False, error=str(error))
    return answer


@safely
def join(handler, _):
    code = handler.body().get("code")
    url, token = read_invite(code if isinstance(code, str) else "")
    me = call(url, token, "/v1/enter", {})
    store = handler.server.store
    with store.locked():
        store.write(store.root / FILE, encode(dict(url=url, token=token, room=me["room"])))
    return {k: me[k] for k in ("room", "title", "name", "seat", "seq")}


@safely
def send(handler, _):
    value = handler.body(CHANGES)
    url, token, room = invitation(handler)
    if value.get("room") != room:
        raise Lost("这个文件夹加入的是另一个团队项目")
    return call(url, token, "/v1/changes", dict(seat=value.get("seat"), changes=value.get("changes")), 60)


@safely
def here(handler, _):
    value = handler.body(1 << 16)
    url, token, room = invitation(handler)
    if value.pop("room", None) != room:
        raise Lost("这个文件夹加入的是另一个团队项目")
    return call(url, token, "/v1/here", value, 5)


@safely
def listen(handler, query):
    ask = {k: v[0] for k, v in parse_qs(query).items()}
    if not all(re.fullmatch(r"[0-9]{1,15}", ask.get(k, "")) for k in ("after", "seat", "wait")):
        raise Lost("请求无效")
    turn = ask.get("turn", "0") if re.fullmatch(r"[0-9]{1,16}", ask.get("turn", "0")) else "0"
    url, token, room = invitation(handler)
    if ask.get("room") != room:
        raise Lost("这个文件夹加入的是另一个团队项目")
    return call(url, token, f"/v1/changes?after={ask['after']}&seat={ask['seat']}&wait={ask['wait']}&turn={turn}", timeout=int(ask["wait"][:2]) + 15)


GET = {"/v1/team": listen}
POST = {"/v1/team/join": join, "/v1/team/send": send, "/v1/team/here": here}
