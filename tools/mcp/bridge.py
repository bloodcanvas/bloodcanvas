"""Local HTTP for the editor. Loopback only, and closed to web pages. See docs/v1-chat.md."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import subprocess
import sys
import threading
import webbrowser
from urllib.parse import parse_qs, urlsplit

import edit
import health
import links
import looks
import proof
import runtime
import setup
import team
import tools
from runs import clip
from store import STATUSES, encode

LIMIT = 64 << 10
# A sentence, and a reference picture.
CHAT_LIMIT = LIMIT + looks.MOST
SYNC_LIMIT = 40 << 20
PROJECT_LIMIT = 16 << 20


class Reject(Exception):
    def __init__(self, status, error):
        self.status, self.error = status, error


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version, sys_version = "BloodCanvas", ""
    timeout = 15

    def log_message(self, *args):
        pass

    def answer(self, status, value):
        data = encode(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if status >= 400:
            # The request body may be unread, so this connection cannot be reused.
            self.close_connection = True
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)

    def guard(self):
        hosts = self.headers.get_all("Host") or []
        port = self.server.server_port
        if len(hosts) != 1 or hosts[0].lower() not in {
                "127.0.0.1", "localhost", f"127.0.0.1:{port}", f"localhost:{port}"}:
            raise Reject(403, "只接受本机请求")
        if "Origin" in self.headers:
            raise Reject(403, "不接受网页请求")
        if self.headers.get_all("X-Canvas") != ["1"]:
            raise Reject(403, "缺少 X-Canvas 请求头")

    def body(self, limit=LIMIT):
        lengths = self.headers.get_all("Content-Length") or []
        if "Transfer-Encoding" in self.headers or len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,12}", lengths[0]):
            raise Reject(411, "需要 Content-Length")
        size = int(lengths[0])
        if size > limit:
            raise Reject(413, "请求体过大")
        try:
            value = json.loads(self.rfile.read(size))
        except (ValueError, RecursionError):
            raise Reject(400, "请求体不是有效的 JSON") from None
        if not isinstance(value, dict):
            raise Reject(400, "请求体需为 JSON 对象")
        return value

    def dispatch(self, routes):
        url = urlsplit(self.path)
        # Waiting for news of a team changes nothing and may take half a minute.
        if url.path == "/v1/team":
            self.serve(routes, url)
        elif self.server.begin():
            try:
                self.serve(routes, url)
            finally:
                self.server.end()
        else:
            # This server ends. For the editor it is gone, and it asks again elsewhere.
            self.close_connection = True

    def serve(self, routes, url):
        try:
            self.guard()
            if url.path not in ROUTES:
                raise Reject(404, "没有这个接口")
            if url.path not in routes:
                raise Reject(405, "请求方法不正确")
            self.answer(200, routes[url.path](self, url.query))
        except Reject as error:
            self.answer(error.status, dict(ok=False, error=error.error))
        except tools.Refused as error:
            self.answer(200, dict(ok=False, error=error.payload["message"]))
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except (OSError, RuntimeError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
            print(f"bridge: {type(error).__name__}: {error}", file=sys.stderr)
            self.answer(500, dict(ok=False, error="本机桥出错，请查看终端日志"))

    def do_GET(self):
        self.dispatch(GET)

    def do_POST(self):
        self.dispatch(POST)

    def do_OPTIONS(self):
        # No CORS answer: a browser preflight must fail.
        self.dispatch({})

    do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS

    def state(self, query):
        store, chat = self.server.store, self.server.chat
        # Somebody has the list of assistants open and may be signing in right now.
        helpers, need = chat.helpers(parse_qs(query).get("watch") == ["1"]), chat.need()
        ready = any(h["id"] == "codex" and h["ready"] and h["state"] in ("ready", "limited") for h in helpers)
        return dict(api=1, workspace=store.workspace.name, folder=store.folder, agent=chat.available(), seq=store.seq(), busy=chat.busy(),
                    runs=chat.runs.open(), agents=helpers, sessions=chat.sessions(),
                    style=True, check=proof.possible(), reference=max((h["reference"] for h in helpers), default=0),
                    **(dict(need=need) if need else {}), **(dict(setup=setup.HERE.state(ready)) if setup.HERE else {}),
                    **(dict(builtin=runtime.HERE.state()) if runtime.HERE else {}))

    def inbox(self, query):
        values = parse_qs(query, keep_blank_values=True).get("after", ["0"])
        if len(values) != 1 or not re.fullmatch(r"[0-9]{1,16}", values[0]):
            raise Reject(400, "after 需为非负整数")
        seq, items = self.server.store.after(int(values[0]))
        return dict(seq=seq, items=items)

    def sync(self, _):
        value = self.body(SYNC_LIMIT)
        project, selection = value.get("project"), value.get("selection", "")
        if not isinstance(project, str) or not isinstance(selection, str):
            raise Reject(400, "project 与 selection 需为文本")
        if len(project.encode(errors="replace")) > PROJECT_LIMIT:
            return dict(ok=False, error="项目超过 16 MiB")
        # The editor takes a 500 for a lost bridge. This is only about this project, or the checker.
        try:
            data = tools.check_project(project)
            if selection:
                tools.check_selection(selection, data)
        except subprocess.TimeoutExpired:
            return self.unsynced("检查项目超时，请重试")
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
            return self.unsynced(f"无法检查项目：{error}", error)
        try:
            self.server.store.sync(project, selection)
            edit.keep_target(self.server.store, value.get("target"))
            links.settle(self.server.store)
        except (OSError, RuntimeError, ValueError) as error:
            return self.unsynced(f"无法保存到 .canvas：{getattr(error, 'strerror', None) or error}", error)
        return dict(ok=True)

    @staticmethod
    def unsynced(why, error=None):
        print(f"bridge: sync: {type(error).__name__}: {error}" if error else f"bridge: sync: {why}", file=sys.stderr)
        return dict(ok=False, error=why[:300])

    def result(self, _):
        value = self.body()
        seq, id_, status, note = value.get("seq"), value.get("id"), value.get("status"), value.get("note", "")
        if seq is not None and (type(seq) is not int or not 0 <= seq < 1 << 53) \
                or not isinstance(id_, str) or len(id_.encode()) > 128 or status not in STATUSES \
                or not isinstance(note, str) or len(note.encode()) > 2000:
            raise Reject(400, "seq、id、status 或 note 无效")
        self.server.store.result(id_, status, note, seq)
        if status == "accepted":
            links.accepted(self.server.store, seq)
            links.settle(self.server.store)
        return dict(ok=True)

    def chat(self, _):
        value = self.body(CHAT_LIMIT)
        error, runs, session = self.server.chat.start(value.get("text"), value.get("directions", 1), value.get("agent", ""),
                                                      value.get("with") or (),
                                                      # An older editor knows of one conversation and does not name it.
                                                      value.get("session"), value.get("style"), value.get("reference"), value.get("check"))
        return dict(ok=False, error=error) if error else dict(ok=True, runs=runs, session=session, directions=len(runs))

    def talk(self, _):
        value = self.body()
        id_, title, gone = value.get("id"), value.get("title"), value.get("gone")
        if not isinstance(id_, str) or title is not None and not isinstance(title, str) or gone not in (None, True, False):
            raise Reject(400, "id、title 或 gone 无效")
        if title is not None and not clip(title, 120):
            raise Reject(400, "title 不能为空")

        def act(talk):
            if title is not None:
                talk["title"] = clip(title, 120)
            if gone is not None:
                talk["gone"] = gone
        return dict(ok=True) if self.server.chat.talks.change(id_, act) else dict(ok=False, error="找不到这个对话")

    def stop(self, _):
        run = self.body().get("run")
        if not isinstance(run, str):
            raise Reject(400, "run 需为文本")
        return dict(ok=True) if self.server.chat.halt(run) else dict(ok=False, error="这次运行已经结束")

    def again(self, _):
        value = self.body()
        run, key = value.get("run"), value.get("key")
        if not isinstance(run, str) or not isinstance(key, str):
            raise Reject(400, "run 与 key 需为文本")
        error = self.server.chat.again(run, key)
        return dict(ok=False, error=error) if error else dict(ok=True)

    def look(self, _):
        self.body()
        self.server.chat.catalog.look()
        return dict(ok=True)

    def guide(self, _):
        value = self.body()
        if "service" in value:
            # Where one gets a key for the built-in assistant. Only an address from the list, never one from the request.
            page = next((one["page"] for one in runtime.SERVICES if one["id"] == value["service"]), None) if runtime.HERE else None
        else:
            page = health.GUIDES.get(str(value.get("agent")))
        if not page:
            raise Reject(400, "没有这个服务的密钥网页" if "service" in value else "没有这个助手的安装说明")
        return dict(ok=True) if webbrowser.open(page) else dict(ok=False, error=f"打不开浏览器，请自己打开 {page}")

    def codex(self, _):
        """Installs Codex or signs in to it. The words are a choice among these, never a command."""
        do = self.body().get("do")
        if do not in ("install", "login", "cancel", "remove"):
            raise Reject(400, "do 需为 install、login、cancel 或 remove")
        if not setup.HERE:
            return dict(ok=False, error="请在 Blood Canvas 应用里安装")
        setup.HERE.changed = self.server.chat.catalog.look
        error = getattr(setup.HERE, do)()
        return dict(ok=False, error=error) if error else dict(ok=True)

    def key(self, _):
        """The key of the built-in assistant, or that it is to be forgotten. No answer repeats anything of it."""
        value = self.body()
        do, service, key, check = (value.get(k) for k in ("do", "service", "key", "check"))
        if do not in ("set", "forget"):
            raise Reject(400, "do 需为 set 或 forget")
        if not runtime.HERE:
            return dict(ok=False, error="请在 Blood Canvas 应用里填写")
        if do == "forget":
            self.server.chat.forget_key()
            return dict(ok=True)
        if service not in [one["id"] for one in runtime.SERVICES]:
            raise Reject(400, "没有这个服务")
        if not isinstance(key, str) or not runtime.KEY.fullmatch(key) or type(check) is not bool:
            raise Reject(400, "key 需为一行密钥，check 需为 true 或 false")
        self.server.chat.catalog.heard("builtin")  # What was wrong with the last key says nothing about this one.
        runtime.HERE.set(service, key, check)
        return dict(ok=True)

    def handoff(self, _):
        html = self.body(SYNC_LIMIT).get("html")
        if not isinstance(html, str) or not html.startswith("<!doctype html>"):
            raise Reject(400, "html 需为导出的演示网页")
        try:
            return dict(ok=True, path=str(self.server.store.handoff(html)))
        except (OSError, RuntimeError, ValueError) as error:
            return self.unsynced(f"无法保存到 .canvas：{getattr(error, 'strerror', None) or error}", error)


GET = {"/v1/state": Handler.state, "/v1/inbox": Handler.inbox}
POST = {"/v1/sync": Handler.sync, "/v1/result": Handler.result, "/v1/chat": Handler.chat, "/v1/stop": Handler.stop,
        "/v1/retry": Handler.again, "/v1/session": Handler.talk,
        "/v1/look": Handler.look, "/v1/guide": Handler.guide, "/v1/setup": Handler.codex, "/v1/key": Handler.key, "/v1/handoff": Handler.handoff}
GET |= team.GET
POST |= team.POST
ROUTES = {**GET, **POST}


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows this option would let a second process share the port.
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, *args):
        self.busy, self.ending, self.quiet = 0, False, threading.Condition()
        super().__init__(*args)

    def begin(self):
        """Whether a request may still be served. Every one that began is waited for."""
        with self.quiet:
            self.busy += not self.ending
            return not self.ending

    def end(self):
        with self.quiet:
            self.busy -= 1
            self.quiet.notify_all()

    def finish(self, seconds):
        """Takes nothing new and waits for what is under way: it writes to a folder that may be gone a moment later."""
        with self.quiet:
            self.ending = True
            self.quiet.wait_for(lambda: not self.busy, seconds)

    def handle_error(self, request, client_address):
        print(f"bridge: {sys.exc_info()[1]}", file=sys.stderr)


class Bridge(threading.Thread):
    """Serve when the port is free. Otherwise wait to take over from its owner."""

    def __init__(self, store, chat, port, retry=1.0):
        super().__init__(daemon=True)
        self.store, self.chat, self.port, self.retry = store, chat, port, retry
        self.halt = threading.Event()
        self.guard = threading.Lock()
        self.server, self.serving = None, False

    def run(self):
        waiting = False
        while not self.halt.is_set():
            try:
                self.server = Server(("127.0.0.1", self.port), Handler)
            except OSError as error:
                if not waiting:
                    print(f"bridge: 端口 {self.port} 正被使用，等待接管（{error.strerror}）", file=sys.stderr)
                    waiting = True
                self.halt.wait(self.retry)
                continue
            self.server.store, self.server.chat = self.store, self.chat
            print(f"bridge: http://127.0.0.1:{self.server.server_port} · {self.store.workspace.name}", file=sys.stderr)
            try:
                if self.chat:
                    self.chat.runs.open()
                    self.chat.prepare()
            except (OSError, RuntimeError, ValueError) as error:
                print(f"bridge: {error}", file=sys.stderr)
            with self.server:
                with self.guard:
                    self.serving = not self.halt.is_set()
                if self.serving:
                    self.server.serve_forever(poll_interval=.2)
            return

    def close(self, patience=3):
        with self.guard:
            self.halt.set()
        # shutdown() waits for a loop to end, forever if none was started.
        if self.serving:
            self.server.shutdown()
            self.server.finish(patience)
        if self.is_alive():
            self.join(patience)
