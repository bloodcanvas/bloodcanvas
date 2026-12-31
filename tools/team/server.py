#!/usr/bin/env python3
"""Blood Canvas for a team: puts everyone's changes in one order and keeps them. Standard library only.

    server.py invite Lin --project "订单 App" --url http://192.168.1.5:47900
    server.py serve
"""
import argparse
import asyncio
from collections import defaultdict, deque
from contextlib import contextmanager, nullcontext
import hashlib
from http import HTTPStatus
import json
import os
from pathlib import Path
import random
import re
import secrets
import socket
import sqlite3
import sys
import threading
import time
from urllib.parse import parse_qs, urlsplit

import rules

PORT = 47900
BODY = 24 << 20
PAGE = 8 << 20
WAIT = 20
# So many changes are read in one go. One row of SQLite ends at 1 GB.
AT_ONCE = 100
# An editor says every two seconds that it is still there. After this long without a word it is gone.
HERE_FOR = 8
# A clock that rings later than this means that the server stood still, not the editors.
LATE = .5
# The latest changes of a project stay in memory, up to so many bytes, and everyone who waits gets them from there.
KEPT = 8 << 20
# News is gathered for a moment before it goes out: a thousandth of a second for every editor there, at most this long.
# Two people see each other at once, and five hundred don't ask the server for every single change.
GATHER = .8
# Answers to those who only wait for where the others are.
MOVES = .5
# An invitation is looked up again after so many seconds: `server.py remove` runs beside the server and can't tell it.
TRUST = 1
LAST_SEAT = (1 << 20) - 2
SCHEMA = """
create table if not exists rooms (id text primary key, title text not null unique, seats integer not null default 0);
create table if not exists members (token text primary key, room text not null, name text not null, gone integer not null default 0,
    unique (room, name));
create table if not exists seats (room text, seat integer, name text not null, primary key (room, seat));
create table if not exists changes (room text, seq integer, id text not null, seat integer not null, kind text not null, body text not null,
    primary key (room, seq), unique (room, id));
"""


class Reject(Exception):
    def __init__(self, status, error):
        self.status, self.error = status, error


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(token):
    """Only this is kept, so that a copy of the database lets nobody in."""
    return hashlib.sha256(token.encode()).hexdigest()


class Room:
    """What only lives in memory of one project: who is there, its latest changes, and those who wait for news."""

    def __init__(self):
        self.guard = threading.RLock()
        # Those who wait, on `loop`. Changes wake all of them, moves only those who don't know yet that somebody moved.
        self.loop, self.waiting, self.know = None, set(), set()
        # Starts elsewhere after a restart, so that nobody takes the old number for the new one.
        self.turn = int(time.time() * 1000)
        self.here = {}
        self.swept = 0
        # Until when standing still is already forgiven.
        self.awake = 0
        self.told = None, b""
        # Everything after `start` without a gap, as (seq, seat, kind, ops, text). None before the first look at the disk.
        self.start = self.last = None
        self.kept, self.size = [], 0

    def sweep(self):
        """Those who fell silent are gone."""
        now = time.monotonic()
        if now - self.swept < .5:
            return
        self.swept = now
        for seat in [seat for seat, (_, _, at) in self.here.items() if now - at > HERE_FOR]:
            del self.here[seat]
            self.turn += 1

    def forgive(self, seconds):
        """This program itself stood still for so long. What the editors said meanwhile is still at the door, so it was no silence."""
        now = time.monotonic()
        with self.guard:
            # Everybody who waits notices it. It counts once.
            seconds, self.awake = now - max(now - seconds, self.awake), now
            self.here = {seat: (who, text, min(now, at + seconds)) for seat, (who, text, at) in self.here.items()}

    def put(self, seat, who):
        with self.guard:
            before = self.here.pop(seat, (None, b"", 0))
            if who:
                self.here[seat] = (who, encode(who).encode() if before[0] != who else before[1], time.monotonic())
            if before[0] != who:
                self.turn += 1
                self.wake(self.waiting)

    def people(self):
        """Who is here, ready to send."""
        if self.told[0] != self.turn:
            here = [one for _, one in sorted(self.here.items())]
            online = encode(sorted({who["name"] for who, _, _ in here})).encode()
            self.told = self.turn, b'"turn":%d,"here":[%s],"online":%s' % (self.turn, b",".join(text for _, text, _ in here), online)
        return self.told[1]

    def begin(self, last):
        """The disk ends at `last`. What is in memory counts only if it ends there too. Call it with the guard held."""
        if self.last != last:
            self.start = self.last = last
            self.kept, self.size = [], 0

    def keep(self, new):
        """Changes that are safely on disk. Wakes everybody who waits for them."""
        with self.guard:
            self.kept += new
            self.last += len(new)
            self.size += sum(len(one[4]) for one in new)
            drop = 0
            while self.size > KEPT:
                self.size -= len(self.kept[drop][4])
                drop += 1
            del self.kept[:drop]
            self.start += drop
        # Changes are kept by a thread of their own.
        if self.loop:
            self.loop.call_soon_threadsafe(self.wake, self.waiting, self.know)

    @staticmethod
    def wake(*groups):
        for group in groups:
            for one in group:
                if not one.done():
                    one.set_result(None)
            group.clear()

    async def sleep(self, group, seconds):
        """Until somebody wakes the group, or time is up."""
        mine = self.loop.create_future()
        group.add(mine)
        clock = self.loop.call_later(max(0, seconds), self.wake, {mine})
        due = time.monotonic() + max(0, seconds)
        try:
            await mine
        finally:
            clock.cancel()
            group.discard(mine)
        late = time.monotonic() - due
        if late > LATE:
            self.forgive(late)

    def since(self, seq):
        """What came after `seq`, or None if that is longer ago than memory goes."""
        with self.guard:
            return self.kept[max(0, seq - self.start):] if self.start is not None and seq >= self.start else None


class Turns:
    """Writers go one after the other, in the order they came. SQLite alone has no queue: those who wait try again
    ever more rarely, so under load one of them could be passed over until its time was up."""

    def __init__(self):
        self.guard, self.busy, self.queue = threading.Lock(), False, deque()

    def __enter__(self):
        with self.guard:
            if not self.busy:
                self.busy = True
                return
            mine = threading.Lock()
            mine.acquire()
            self.queue.append(mine)
        # Only the next one wakes, not everybody in the queue.
        mine.acquire()

    def __exit__(self, *_):
        with self.guard:
            if self.queue:
                self.queue.popleft().release()
            else:
                self.busy = False


class Team:
    def __init__(self, folder):
        folder = Path(folder)
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = folder / "team.db"
        os.close(os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600))
        self.rooms = defaultdict(Room)
        self.guard = threading.Lock()
        self.writers = Turns()
        self.idle, self.closed = [], False
        self.known, self.seated = {}, set()
        db = sqlite3.connect(self.path, timeout=30)
        db.execute("pragma journal_mode=wal")
        db.executescript(SCHEMA)
        db.close()

    @contextmanager
    def open(self, write=False):
        with self.writers if write else nullcontext(), self.connected(write) as db:
            yield db

    @contextmanager
    def connected(self, write):
        with self.guard:
            db = self.idle.pop() if self.idle else None
        if not db:
            db = sqlite3.connect(self.path, timeout=30, isolation_level=None, check_same_thread=False)
            db.execute("pragma synchronous=full")
        try:
            db.execute("begin immediate" if write else "begin")
            yield db
            if db.in_transaction:
                db.execute("commit")
        except BaseException:
            if db.in_transaction:
                db.execute("rollback")
            raise
        finally:
            # Opening the file again for every question took longer than the question.
            with self.guard:
                keep = not self.closed and len(self.idle) < 8
                if keep:
                    self.idle.append(db)
            if not keep:
                db.close()

    def close(self):
        with self.guard:
            self.closed, idle, self.idle = True, self.idle, []
        for db in idle:
            db.close()

    # -- people ------------------------------------------------------------

    def invite(self, title, name):
        title, name = rules.words(title, 64), rules.words(name, 32)
        if not title or not name:
            raise Reject(400, "项目名和姓名不能为空，也不能太长")
        token = secrets.token_urlsafe(24)
        with self.open(True) as db:
            row = db.execute("select id from rooms where title=?", (title,)).fetchone()
            room = row[0] if row else "t-" + secrets.token_hex(8)
            if not row:
                db.execute("insert into rooms (id, title) values (?, ?)", (room, title))
            # A new invitation for the same person replaces the old one.
            db.execute("insert into members (token, room, name) values (?, ?, ?) on conflict (room, name) do update set token=excluded.token, gone=0",
                       (digest(token), room, name))
        self.known.clear()
        return token

    def remove(self, title, name):
        with self.open(True) as db:
            found = db.execute("update members set gone=1 where name=? and room in (select id from rooms where title=?)", (name, title)).rowcount > 0
        self.known.clear()
        return found

    def people(self):
        with self.open() as db:
            return db.execute("select r.title, m.name, m.gone, (select count(*) from changes c where c.room=r.id) "
                              "from members m join rooms r on r.id=m.room order by r.title, m.name").fetchall()

    def who(self, token):
        key, now = digest(token), time.monotonic()
        row, until = self.known.get(key, (None, 0))
        if now >= until:
            self.known.pop(key, None)
            with self.open() as db:
                row = db.execute("select m.room, m.name, r.title from members m join rooms r on r.id=m.room where m.token=? and m.gone=0", (key,)).fetchone()
            if not row:
                raise Reject(401, "邀请已失效，请找管理员要一份新的")
            self.known[key] = row, now + TRUST
        return dict(room=row[0], name=row[1], title=row[2])

    def enter(self, me):
        """A seat is one copy of the editor. New ids start with its number, so no two copies make the same one."""
        with self.open(True) as db:
            seat = db.execute("update rooms set seats=seats+1 where id=? returning seats", (me["room"],)).fetchone()[0]
            if seat > LAST_SEAT:
                raise Reject(409, "加入次数已到上限，请新建项目")
            db.execute("insert into seats values (?, ?, ?)", (me["room"], seat, me["name"]))
            return dict(me, seat=seat, seq=self.last(db, me["room"]))

    @staticmethod
    def last(db, room):
        return db.execute("select coalesce(max(seq), 0) from changes where room=?", (room,)).fetchone()[0]

    # -- changes -----------------------------------------------------------

    def add(self, me, seat, changes):
        """All of them or none. One that is already here is not added twice, so sending again after a lost answer is safe."""
        if not isinstance(changes, list) or not 0 < len(changes) <= 200:
            raise Reject(400, "一次需要 1–200 条修改")
        for change in changes:
            why = rules.problem(change, seat)
            if why:
                raise Reject(400, why)
        now, room, new = int(time.time() * 1000), self.room(me), []
        with self.writers:
            with self.connected(True) as db:
                last = self.write(db, me, room, seat, changes, now, new)
            # Still in turn, so that memory has them in the order of the disk.
            if new:
                room.keep(new)
        return dict(seq=last)

    def write(self, db, me, room, seat, changes, now, new):
        if type(seat) is not int or db.execute("select name from seats where room=? and seat=?", (me["room"], seat)).fetchone() != (me["name"],):
            raise Reject(403, "座位不属于你，请重新加入")
        last = self.last(db, me["room"])
        with room.guard:
            room.begin(last)
        people = everyone = None
        for change in changes:
            if db.execute("select 1 from changes where room=? and id=?", (me["room"], change["id"])).fetchone():
                continue
            if change.get("first") and last:
                raise Reject(409, "NOT_EMPTY")
            if change["base"] > last:
                raise Reject(400, "修改所依据的版本不存在")
            by = dict(change["by"], id=me["name"])
            # Nobody can write as somebody else, and work of an assistant always names who took it.
            by["for" if by["kind"] == "ai" else "name"] = me["name"]
            held = []
            undo = change.get("undo") is True
            if by["kind"] == "ai" or undo:
                if not people:
                    people, everyone = self.by_others(db, me["room"], room, min(c["base"] for c in changes), seat)
                held = (everyone if undo else people).held(change["ops"], change["base"])
            last += 1
            body = dict(id=change["id"], seq=last, base=change["base"], at=now, by=by, label=change["label"], ops=change["ops"], held=held, undo=undo)
            text = encode(body)
            db.execute("insert into changes values (?, ?, ?, ?, ?, ?)", (me["room"], last, change["id"], seat, by["kind"], text))
            new.append((last, seat, by["kind"], change["ops"], text.encode()))
        return last

    @staticmethod
    def by_others(db, title, room, base, seat):
        """What people, and what people and assistants, did elsewhere after `base`. What was done in the same copy, the assistant had before it."""
        people, everyone = rules.Touched(), rules.Touched()
        kept = room.since(base)
        if kept is not None:
            for seq, whose, kind, ops, _ in kept:
                if whose != seat:
                    everyone.add(seq, ops)
                    if kind == "user":
                        people.add(seq, ops)
            return people, everyone
        while True:
            # Many in one row: after every row Python lets its other threads run first, and all writers wait for this.
            text = db.execute("select json_group_array(json_array(seq, kind, json_extract(body, '$.ops'))) from "
                              "(select seq, kind, body from changes where room=? and seq>? and seat<>? order by seq limit ?)", (title, base, seat, AT_ONCE)).fetchone()[0]
            part = sorted(json.loads(text), key=lambda row: row[0])
            for seq, kind, ops in part:
                everyone.add(seq, ops)
                if kind == "user":
                    people.add(seq, ops)
            if len(part) < AT_ONCE:
                return people, everyone
            base = part[-1][0]

    def after(self, me, seat, seq):
        """The last number, and what came after `seq`: from memory, or from the disk for those who were away for long."""
        room = self.room(me)
        with room.guard:
            last, kept = room.last, room.since(seq)
        if kept is None:
            with self.open() as db:
                last = self.last(db, me["room"])
                with room.guard:
                    if room.last is None:
                        room.begin(last)
                kept = ((0, 0, "", (), body.encode()) for (body,) in db.execute("select body from changes where room=? and seq>? order by seq", (me["room"], seq)))
                return last, self.page(kept)
        return last, self.page(kept)

    @staticmethod
    def page(changes):
        size, found = 0, []
        for *_, text in changes:
            size += len(text)
            if found and size > PAGE:
                break
            found.append(text)
        return found

    def room(self, me):
        with self.guard:
            return self.rooms[me["room"]]

    def here(self, me, seat, value):
        """Where somebody is. Nothing of it is kept."""
        self.own(me, seat)
        why = rules.no_place(value)
        if why:
            raise Reject(400, why)
        self.room(me).put(seat, None if value.get("gone") else dict(seat=seat, name=me["name"], **{k: value[k] for k in ("frame", "layers", "helpers")}))
        return {}

    def own(self, me, seat):
        mine = me["room"], seat, me["name"]
        # A seat never changes hands.
        if type(seat) is int and mine in self.seated:
            return
        with self.open() as db:
            if type(seat) is not int or db.execute("select name from seats where room=? and seat=?", mine[:2]).fetchone() != mine[2:]:
                raise Reject(403, "座位不属于你，请重新加入")
        self.seated.add(mine)

    async def look(self, room, me, seat, seq):
        # The disk may take its time. Nobody else has to wait for it.
        return self.after(me, seat, seq) if room.since(seq) is not None else await asyncio.to_thread(self.after, me, seat, seq)

    async def wait(self, me, seat, seq, turn, seconds):
        """Answers as soon as there are changes, or somebody came, left or moved. `turn` says which of these moves
        the editor knows, 0 for none. An editor that doesn't say only waits for changes."""
        room, start, gathered = self.room(me), time.monotonic(), False
        room.loop = asyncio.get_running_loop()
        last, found = await self.look(room, me, seat, seq)
        while True:
            room.sweep()
            past = time.monotonic() - start
            if found or room.last == last:
                # Moves come in bursts. Half a second of them goes in one answer.
                moved = turn is not None and room.turn != turn
                if found or moved and (turn == 0 or past > MOVES) or past >= seconds:
                    break
                if moved:
                    await room.sleep(room.know, min(seconds, MOVES + .01) - past)
                else:
                    await room.sleep(room.waiting, min(seconds - past, 1))
            if room.last != last:
                if not gathered:
                    # Not all at the same time: they ask again at once, and a system lets only so many wait at the door (128 on a Mac).
                    # Those it turns away come back seconds later.
                    await asyncio.sleep(min(GATHER, len(room.here) / 1000) * random.random())
                    gathered = True
                last, found = await self.look(room, me, seat, seq)
        here = room.people()
        # The changes are JSON already.
        return b'{"room":%s,"title":%s,"last":%d,%s,"changes":[%s]}' % (
            encode(me["room"]).encode(), encode(me["title"]).encode(), last, here, b",".join(found))


def many_files():
    """Every editor has two connections open. A Mac allows 256 files unless asked for more."""
    try:
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        most = 8192 if hard == resource.RLIM_INFINITY else min(8192, hard)
        if soft != resource.RLIM_INFINITY and soft < most:
            resource.setrlimit(resource.RLIMIT_NOFILE, (most, hard))
    except (ImportError, OSError, ValueError):
        pass


class Server:
    """HTTP for hundreds who mostly wait. One thread talks to all of them; only writing and long reads have others."""
    HEAD = 32 << 10
    PATIENCE = 30

    def __init__(self, address, team):
        self.team = team
        self.socket = socket.socket()
        if sys.platform != "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            self.socket.bind(address)
            self.socket.listen(1024)
        except BaseException:
            self.socket.close()
            raise
        self.server_port = self.socket.getsockname()[1]
        self.ready, self.over = threading.Event(), threading.Event()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.server_close()

    def serve_forever(self, _=None):
        try:
            asyncio.run(self.serve())
        finally:
            self.ready.set()
            self.over.set()

    async def serve(self):
        self.loop, self.stop = asyncio.get_running_loop(), asyncio.Event()
        server = await asyncio.start_server(self.talk, sock=self.socket, limit=self.HEAD, backlog=1024)
        self.ready.set()
        await self.stop.wait()
        server.close()

    def shutdown(self):
        self.ready.wait()
        if not self.over.is_set():
            self.loop.call_soon_threadsafe(self.stop.set)
            self.over.wait()

    def server_close(self):
        self.socket.close()
        self.team.close()

    async def talk(self, reader, writer):
        try:
            while await self.exchange(reader, writer):
                pass
        except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError):
            pass
        except asyncio.CancelledError:
            # The server stops. Whoever waited asks again.
            pass
        finally:
            writer.close()

    async def exchange(self, reader, writer):
        """One question and its answer. Says whether the connection stays open."""
        stay = False
        try:
            try:
                head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), self.PATIENCE)
            except asyncio.LimitOverrunError:
                raise Reject(431, "请求头太长") from None
            first, *lines = head.decode("latin-1").split("\r\n")[:-2]
            part = first.split(" ")
            if len(part) != 3 or part[2] not in ("HTTP/1.0", "HTTP/1.1"):
                raise Reject(400, "请求无效")
            headers = {}
            for line in lines:
                name, colon, value = line.partition(":")
                name = name.lower()
                # Two lengths, or a folded line, are read differently by different programs in between.
                if not colon or name != name.strip() or name in headers and name in ("content-length", "authorization"):
                    raise Reject(400, "请求无效")
                headers[name] = value.strip()
            stay = part[2] == "HTTP/1.1" and headers.get("connection", "").lower() != "close"
            status, data = 200, await self.reply(part[0], part[1], headers, reader, writer)
        except Reject as error:
            status, data, stay = error.status, encode(dict(error=error.error)).encode(), False
        except (ValueError, KeyError, TypeError, sqlite3.Error) as error:
            print(f"team: {type(error).__name__}: {error}", file=sys.stderr)
            status, data, stay = 500, encode(dict(error="团队服务器出错，请查看它的日志")).encode(), False
        writer.write(b"HTTP/1.1 %d %s\r\nContent-Type: application/json; charset=utf-8\r\nContent-Length: %d\r\nCache-Control: no-store\r\n"
                     b"X-Content-Type-Options: nosniff\r\nConnection: %s\r\n\r\n" % (status, HTTPStatus(status).phrase.encode(), len(data), b"keep-alive" if stay else b"close"))
        writer.write(data)
        await asyncio.wait_for(writer.drain(), self.PATIENCE)
        return stay

    async def body(self, headers, reader, writer):
        length = headers.get("content-length", "")
        if "transfer-encoding" in headers or not re.fullmatch(r"[0-9]{1,12}", length):
            raise Reject(411, "需要 Content-Length")
        if int(length) > BODY:
            raise Reject(413, "这次修改太大，无法同步")
        if headers.get("expect", "").lower() == "100-continue":
            writer.write(b"HTTP/1.1 100 Continue\r\n\r\n")
        parts, left = [], int(length)
        while left:
            part = await asyncio.wait_for(reader.read(min(left, 1 << 20)), self.PATIENCE)
            if not part:
                raise ConnectionResetError
            parts.append(part)
            left -= len(part)
        data = b"".join(parts)
        try:
            value = json.loads(data) if len(data) < 1 << 16 else await asyncio.to_thread(json.loads, data)
        except (ValueError, RecursionError):
            raise Reject(400, "请求体不是有效的 JSON") from None
        if not isinstance(value, dict):
            raise Reject(400, "请求体需为 JSON 对象")
        return value

    async def reply(self, method, target, headers, reader, writer):
        url = urlsplit(target)
        if "origin" in headers:
            raise Reject(403, "不接受网页请求")
        kind, _, token = headers.get("authorization", "").partition(" ")
        if kind != "Bearer" or not token:
            raise Reject(401, "缺少邀请")
        team = self.team
        me = team.who(token)
        match (method, url.path):
            case ("POST", "/v1/enter"):
                await self.body(headers, reader, writer)
                return encode(await asyncio.to_thread(team.enter, me)).encode()
            case ("POST", "/v1/changes"):
                value = await self.body(headers, reader, writer)
                return encode(await asyncio.to_thread(team.add, me, value.get("seat"), value.get("changes"))).encode()
            case ("POST", "/v1/here"):
                value = await self.body(headers, reader, writer)
                return encode(team.here(me, value.pop("seat", None), value)).encode()
            case ("GET", "/v1/changes"):
                ask = {k: v[0] for k, v in parse_qs(url.query).items()}
                if not all(re.fullmatch(r"[0-9]{1,15}", ask.get(k, "")) for k in ("after", "seat", "wait")):
                    raise Reject(400, "after、seat 与 wait 需为非负整数")
                turn = ask.get("turn", "")
                return await team.wait(me, int(ask["seat"]), int(ask["after"]), int(turn) if re.fullmatch(r"[0-9]{1,16}", turn) else None, min(int(ask["wait"]), WAIT))
        raise Reject(404, "没有这个接口")


def main():
    parser = argparse.ArgumentParser(description="Blood Canvas 团队服务器")
    parser.add_argument("--data", type=Path, default=Path("canvas-team"), help="保存数据的文件夹，默认当前目录下的 canvas-team")
    sub = parser.add_subparsers(dest="do", required=True)
    serve = sub.add_parser("serve", help="启动")
    serve.add_argument("--host", default="127.0.0.1", help="让同事连接时用 0.0.0.0")
    serve.add_argument("--port", type=int, default=PORT)
    invite = sub.add_parser("invite", help="给一位同事生成邀请，每人一份")
    remove = sub.add_parser("remove", help="让一份邀请失效，已有的修改保留")
    for one in (invite, remove):
        one.add_argument("name")
        one.add_argument("--project", required=True)
    invite.add_argument("--url", default=f"http://127.0.0.1:{PORT}", help="同事能打开的服务器地址")
    sub.add_parser("people", help="列出项目与成员")
    args = parser.parse_args()
    team = Team(args.data)
    try:
        if args.do == "invite":
            print(f"{args.url.rstrip('/')}/j/{team.invite(args.project, args.name)}")
        elif args.do == "remove":
            print("已移除" if team.remove(args.project, args.name) else "没有这位成员")
        elif args.do == "people":
            for title, name, gone, count in team.people():
                print(f"{title}\t{name}{'（已移除）' if gone else ''}\t共 {count} 次修改")
        else:
            many_files()
            with Server((args.host, args.port), team) as server:
                print(f"团队服务器已启动：http://{args.host}:{server.server_port}，数据在 {team.path}", flush=True)
                server.serve_forever()
    except Reject as error:
        sys.exit(error.error)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
