#!/usr/bin/env python3
"""How many can edit one project at once. Starts its own server on this computer, with simulated editors that speak
its protocol as the bridge does: always one call that waits for news, and one every two seconds to say where they are. Half of them edit as assistants.

    python3 tools/team/load.py 500                         every editor changes something about every 5 seconds
    python3 tools/team/load.py 500 --seconds 30 --every 5 --within 1000
"""
import argparse
import asyncio
import hashlib
import json
from multiprocessing import get_context
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
JOIN = 3
TURN, CHANGE = re.compile(rb'"turn":(\d+)'), re.compile(rb'"id":"s\d+-\d+","seq":(\d+),.*?"label":"([\d.]+)"')


async def call(lines, port, token, method, path, body=None, tries=None):
    """One call, on a connection that is free or a new one, as the bridge does. A lost one is sent again, as the editor does."""
    data = b"" if body is None else json.dumps(body, ensure_ascii=False).encode()
    head = f"{method} {path} HTTP/1.1\r\nHost: team\r\nAuthorization: Bearer {token}\r\nContent-Length: {len(data)}\r\n\r\n"
    for _ in range(40):
        line = None
        try:
            line = lines.pop() if lines else await asyncio.open_connection("127.0.0.1", port, limit=1 << 25)
            reader, writer = line
            writer.write(head.encode() + data)
            await writer.drain()
            top = await reader.readuntil(b"\r\n\r\n")
            text = await reader.readexactly(int(re.search(rb"(?i)content-length: (\d+)", top)[1]))
            if b" 200 " not in top.split(b"\r\n", 1)[0]:
                raise RuntimeError(top.split(b"\r\n", 1)[0].decode() + " " + text.decode())
            lines.append(line)
            return text
        except (OSError, asyncio.IncompleteReadError):
            if line:
                line[1].close()
            if tries is not None:
                tries.append(1)
            await asyncio.sleep(random.uniform(.05, .3))
    raise RuntimeError("the server can't be reached")


class Editor:
    def __init__(self, port, number, token, start, end, every):
        self.port, self.number, self.token, self.start, self.end, self.every = port, number, token, start, end, every
        self.after = self.made = self.most = self.bytes = self.answers = 0
        self.lines, self.seen, self.saved, self.tries, self.order, self.sum = [], [], [], [], True, hashlib.sha256()

    async def join(self):
        await asyncio.sleep(random.uniform(0, JOIN))
        self.seat = json.loads(await call(self.lines, self.port, self.token, "POST", "/v1/enter", {}, self.tries))["seat"]

    async def edit(self):
        await asyncio.sleep(max(0, self.start - time.monotonic()) + random.uniform(0, self.every))
        while time.monotonic() < self.end:
            self.made += 1
            now = time.monotonic()
            op = dict(op="set", frame=random.randint(1, 20), layer=random.randint(1, 100), field="x", to=str(random.randint(0, 390)))
            op["from"] = "0"
            # The label says when, so that everybody who gets the change knows how long it took.
            change = dict(id=f"s{self.seat}-{self.made}", base=self.after, by=dict(kind="ai" if self.number % 2 else "user", name="x"), label=repr(now), ops=[op])
            await call(self.lines, self.port, self.token, "POST", "/v1/changes", dict(seat=self.seat, changes=[change]), self.tries)
            self.saved.append(time.monotonic() - now)
            await asyncio.sleep(random.uniform(.5, 1.5) * self.every)

    async def tell(self):
        while time.monotonic() < self.end:
            place = dict(seat=self.seat, frame=random.randint(1, 20), layers=[random.randint(1, 100)], helpers=[])
            await call(self.lines, self.port, self.token, "POST", "/v1/here", place, self.tries)
            await asyncio.sleep(2)

    async def listen(self, total):
        turn = 0
        while total.value < 0 or self.after < total.value:
            news = await call(self.lines, self.port, self.token, "GET", f"/v1/changes?after={self.after}&seat={self.seat}&wait=2&turn={turn}", tries=self.tries)
            now = time.monotonic()
            if self.answers % 20 == 0:
                json.loads(news)
            self.answers += 1
            # Five hundred editors have five hundred computers to read this. Here one does it for all, so it only looks for what it needs.
            people, _, changes = news.partition(b',"changes":[')
            turn = int(TURN.search(people)[1])
            self.most = max(self.most, people.count(b'"seat":'))
            self.bytes += len(news)
            for seq, sent in CHANGE.findall(changes):
                self.order &= int(seq) == self.after + 1
                self.after = int(seq)
                self.seen.append(now - float(sent))
            if changes != b"]}":
                self.sum.update(changes[:-2] + b",")


def some(port, people, start, end, every, made, total, results):
    """A part of the editors, in a process of its own."""
    from server import many_files
    many_files()

    async def run():
        editors, late = [Editor(port, n, token, start, end, every) for n, token in people], []

        async def watch():
            while True:
                now = time.monotonic()
                await asyncio.sleep(.02)
                late.append(time.monotonic() - now - .02)
        clock = asyncio.create_task(watch())
        await asyncio.gather(*[e.join() for e in editors])
        listening = [asyncio.create_task(e.listen(total)) for e in editors]
        await asyncio.gather(*[work() for e in editors for work in (e.edit, e.tell)])
        with made.get_lock():
            made.value += sum(e.made for e in editors)
        results.put(None)
        await asyncio.wait_for(asyncio.gather(*listening), 60)
        clock.cancel()
        results.put([late] + [dict(after=e.after, order=e.order, sum=e.sum.hexdigest(), most=e.most, seen=e.seen, saved=e.saved, tries=len(e.tries), bytes=e.bytes) for e in editors])
    asyncio.run(run())


def at(values, part):
    return round(sorted(values)[min(len(values) - 1, int(len(values) * part))] * 1000)


def measure(count, seconds, every, processes=6):
    from server import Team, many_files
    many_files()
    context = get_context("spawn")
    with tempfile.TemporaryDirectory() as folder:
        team = Team(folder)
        people = [(n, team.invite("订单 App", f"同事{n}")) for n in range(count)]
        server = subprocess.Popen([sys.executable, "-B", str(HERE / "server.py"), "--data", folder, "serve", "--port", "0"], stdout=subprocess.PIPE, text=True)
        workers = []
        try:
            port = int(server.stdout.readline().split("，")[0].rsplit(":", 1)[1])
            made, total, results = context.Value("i", 0), context.Value("i", -1), context.Queue()
            # Everybody is there before the first edit.
            start = time.monotonic() + JOIN + 3
            workers = [context.Process(target=some, args=(port, people[i::processes], start, start + seconds, every, made, total, results)) for i in range(processes)]
            for worker in workers:
                worker.start()
            for _ in workers:
                assert results.get(timeout=seconds + 40) is None
            total.value = made.value
            every_one, late = [], []
            for _ in workers:
                more, *editors = results.get(timeout=65)
                late += more
                every_one += editors
            used = subprocess.run(["ps", "-o", "time=", "-p", str(server.pid)], capture_output=True, text=True).stdout.strip()
        finally:
            for worker in workers:
                worker.join(5)
                if worker.is_alive():
                    worker.terminate()
            server.terminate()
            server.wait(10)
            server.stdout.close()
    seen, saved = ([t for e in every_one for t in e[k]] for k in ("seen", "saved"))
    return dict(editors=count, changes=made.value, everyone_has_all={e["after"] for e in every_one} == {made.value}, in_order=all(e["order"] for e in every_one),
                same=len({e["sum"] for e in every_one}) == 1, seen_together=max(e["most"] for e in every_one),
                seen_ms=dict(median=at(seen, .5), p95=at(seen, .95), p99=at(seen, .99), slowest=at(seen, 1)), saved_ms=dict(median=at(saved, .5), p95=at(saved, .95)),
                editors_late_ms=dict(median=at(late, .5), p95=at(late, .95)), server_cpu=used, megabytes=round(sum(e["bytes"] for e in every_one) / 1e6), tries_again=sum(e["tries"] for e in every_one), load=round(os.getloadavg()[0]))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("editors", type=int)
    parser.add_argument("--seconds", type=float, default=20)
    parser.add_argument("--every", type=float, default=5, help="seconds between two changes of one editor, on average")
    parser.add_argument("--within", type=int, help="fail if 95 of 100 changes take longer than so many ms to reach the others")
    args = parser.parse_args()
    result = measure(args.editors, args.seconds, args.every)
    print(json.dumps(result))
    if not (result["everyone_has_all"] and result["in_order"] and result["same"]):
        sys.exit("changes were lost or mixed up")
    if args.within and result["seen_ms"]["p95"] > args.within:
        sys.exit(f"too slow: 95 of 100 within {result['seen_ms']['p95']} ms")


if __name__ == "__main__":
    main()
