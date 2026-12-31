#!/usr/bin/env python3
"""Measure real first drafts: each fixed prompt goes to the user's own Codex or Antigravity in its own empty workspace.

python3 tools/eval/drafts.py --out DIR                    the ten fixed prompts, 4 at a time
python3 tools/eval/drafts.py --out DIR --set fresh        prompts kept back to check against tuning
python3 tools/eval/drafts.py --out DIR --rules FILE       try other assistant rules without editing agent.py
python3 tools/eval/drafts.py --out DIR --way chat --engine agy   as the editor's chat box does it, whatever that is by now

This uses the user's own allowance. DIR must be outside the repository. It gets results.json,
one PNG for each draft and contact.png with all of them. With --way chat, DIR-after gets the same drafts as they are
after their text was read once more, for judge.py. A draft already in DIR is not made again.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import html
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "tools/mcp"))
import agent  # noqa: E402
from lint import Report, review  # noqa: E402
import pages  # noqa: E402
import sessions  # noqa: E402
from store import Store  # noqa: E402
from tools import Tools, canvas, drafted, native, new_id  # noqa: E402

CHROME = os.environ.get("CHROMIUM") or shutil.which("google-chrome") or shutil.which("chromium") or \
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
events = threading.local()


def listening(build, parse):
    """Keep Codex's event lines, which the chat itself throws away."""
    def reply(out):
        events.out = out
        return parse(out)
    return build, reply


def listen(cases, out):
    """Keep every question and answer of a draft in asked.jsonl, to prove what each version was told and to count characters."""
    guard = threading.Lock()
    for kind in (sessions.Agy, sessions.Codex):
        def ask(self, text, *rest, _ask=kind.ask, **more):
            case = next((c for c in cases if c["prompt"] in text), None) or getattr(self, "case", None)
            self.case, began, answer = case, time.monotonic(), None
            try:
                answer = _ask(self, text, *rest, **more)
                return answer
            finally:
                if case:
                    line = dict(seconds=round(time.monotonic() - began, 1), asked=text, answer=answer)
                    with guard, open(out / case["id"] / "asked.jsonl", "a", encoding="utf-8") as kept:
                        kept.write(json.dumps(line, ensure_ascii=False) + "\n")
        kind.ask = ask


def calls(out):
    found = []
    for line in out.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        item = event.get("item") if isinstance(event, dict) else None
        if event.get("type") == "item.completed" and isinstance(item, dict) and item.get("type") == "mcp_tool_call":
            args = item.get("arguments")
            found.append(dict(tool=item.get("tool"), arguments=args if isinstance(args, dict) else str(args)))
    return found


def in_session(prompt, store, row, way):
    chat = agent.Chat(store, way.engine)
    job = agent.Job(chat.runs.create(new_id("b"), 1, 1), prompt, 1, 1)
    row["reply"] = "\n".join(chat.converse(job))


def in_chat(prompt, store, row, way):
    """The same call the bridge makes. Also notes when each page was there to see."""
    chat = agent.Chat(store, way.engine)
    began, row["pages"], names = time.monotonic(), {}, []
    error, runs, _ = chat.start(prompt)
    if error:
        raise agent.Failed(error)
    try:
        while chat.busy() and time.monotonic() - began < 600:
            time.sleep(.2)
            body = (chat.runs.load(runs[0]) or {}).get("body") or {}
            for s in body.get("screens", []):
                row.setdefault("planned", round(time.monotonic() - began, 1))
                if s["state"] == "ready":
                    row["pages"].setdefault(s["name"], dict(seconds=round(time.monotonic() - began, 1)))
            row["error"] = body.get("error") or row["error"]
            names = [s["name"] for s in body.get("screens", [])] or names
        for name in names:  # The run closes with its last page.
            row["pages"].setdefault(name, dict(seconds=round(time.monotonic() - began, 1)))
        row["finished"] = round(time.monotonic() - began, 1)
        row["said"] = (store.plan(runs[0]) or {}).get("pages")
        row["plan"] = (store.plan(runs[0]) or {}).get("plan")
        for _, thread in list(chat.looks.values()):  # The design is there. Its text is read once more.
            thread.join(120)
        row["reread"] = round(time.monotonic() - began - row["finished"], 1)
        row["corrected"] = next((b["check"] for b in chat.runs.ended() if b["run"] == runs[0] and b.get("check")), None)
    finally:
        chat.close()


WAYS = dict(session=in_session, chat=in_chat)


def draft(case, out, way):
    folder = out / case["id"]
    saved = folder / "result.json"
    if saved.is_file():
        return json.loads(saved.read_text(encoding="utf-8"))
    folder.mkdir(parents=True, exist_ok=True)
    events.out = ""
    row = dict(id=case["id"], prompt=case["prompt"], error="", reply="")
    with tempfile.TemporaryDirectory(prefix="blood-canvas-eval-", ignore_cleanup_errors=True) as workspace:
        store = Store(workspace)
        started = time.monotonic()
        try:
            WAYS[way.way](case["prompt"], store, row, way)
        except agent.Failed as error:
            row["error"] = str(error)
        row["seconds"] = round(time.monotonic() - started, 1)
        (folder / "events.jsonl").write_text(events.out, encoding="utf-8")
        used = calls(events.out)
        row["tools"] = [c["tool"] for c in used]
        row["read"] = [c["arguments"].get("name") for c in used
                       if c["tool"] == "canvas_library" and isinstance(c["arguments"], dict) and c["arguments"].get("name")]
        row["attempts"] = row["tools"].count("canvas_draw") or row["tools"].count("canvas_create_screens")
        sent = [s for s in store.submissions(50) if s["kind"] == "screens"]
        later = next((s for s in sent if json.loads(s["body"]).get("corrects")), None)
        if later:
            sent = [s for s in sent if s is not later]
        row["candidates"] = len(sent)
        if sent:
            body = json.loads(sent[0]["body"])
            (folder / "candidate.json").write_text(sent[0]["body"], encoding="utf-8")
            if way.way == "chat":  # Beside it, the same draft as it is after the second reading.
                after = out.with_name(out.name + "-after") / case["id"]
                after.mkdir(parents=True, exist_ok=True)
                (after / "candidate.json").write_text((later or sent[0])["body"], encoding="utf-8")
            check, _ = Tools(store).call("canvas_check", dict(candidate=sent[0]["id"]))
            row["findings"] = check.get("problems", [])
            row["lint_errors"], row["lint_warnings"] = check.get("errors"), check.get("warnings")
            # What the tools say while drawing also covers the page as a whole.
            for f in body["frames"]:
                report = Report()
                review(report, f["board"]["paper"], [l for l in f["board"]["layers"] if not l["hidden"]],
                       size=(f["board"]["w"], f["board"]["h"]))
                row["findings"] += [dict(p, screen=f["board"]["name"]) for p in report.problems if p["code"] == "EMPTY_AREA"]
            row["screens"] = [f["board"]["name"] for f in body["frames"]]
            row["links"] = sum(l["action"] == "navigate" for f in body["frames"] for l in f["board"]["layers"])
            row["dead_ends"] = [f["board"]["name"] for f in body["frames"]
                                if not any(l["action"] for l in f["board"]["layers"])]
    saved.write_text(json.dumps(row, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{row['id']}: {row['seconds']} s, {len(row.get('screens', []))} screens, {row['error'] or 'ok'}", flush=True)
    return row


def boards(folder):
    """The boards as the app's own web page draws them. Return (style, [(name, width, height, section)])."""
    body = json.loads((folder / "candidate.json").read_text(encoding="utf-8"))
    style, found = "", []
    for f in body["frames"]:
        # A page holds only what its start leads to, so each board has a turn as the start.
        page = canvas.invoke(native.binary(), "html", drafted(body["frames"], f["id"]))["art"]
        if not page:
            raise RuntimeError(f"{folder.name}: the app did not export this draft")
        style = page.split("<style>", 1)[1].split("</style>", 1)[0]
        section = re.search(r'<section hidden .*?</section>', page, re.S)[0].replace("<section hidden", "<section", 1)
        found.append((f["board"]["name"], f["board"]["w"], f["board"]["h"], section))
    return style, found


def shoot(page, path, width, height, scale=1.0):
    for turn in range(4):  # On a busy machine the browser sometimes gives up.
        with tempfile.TemporaryDirectory(prefix="blood-canvas-chrome-", ignore_cleanup_errors=True) as tmp:
            source = Path(tmp, "page.html")
            source.write_text(page, encoding="utf-8")
            try:
                subprocess.run([CHROME, "--headless=new", f"--user-data-dir={tmp}/profile", "--hide-scrollbars", "--no-first-run",
                                "--disable-gpu", f"--force-device-scale-factor={scale}", f"--window-size={width},{height}",
                                f"--screenshot={path}", source.as_uri()], check=True, capture_output=True, timeout=180)
                return
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                if turn == 3:
                    raise
                time.sleep(3)


def sheet(style, rows):
    """Rows of (title, boards) as one page. Return (page, width, height)."""
    pad, title = 32, 56
    out, y, widest = [], pad, 0
    for name, found in rows:
        out.append(f'<h3 style="left:{pad}px;top:{y}px">{html.escape(name)}</h3>')
        x, y, tall = pad, y + title, 0
        for _, w, h, section in found:
            out.append(f'<div class="board" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px">{section}</div>')
            x, tall = x + w + pad, max(tall, h)
        widest, y = max(widest, x), y + tall + pad
    page = (f"<!doctype html><meta charset=utf-8><style>{style}\nbody{{display:block;height:auto;background:#c9ced8}}"
            f".board{{position:absolute;overflow:hidden}}h3{{position:absolute;margin:0;font:600 32px sans-serif;white-space:nowrap}}"
            f"</style>{''.join(out)}")
    return page, widest, y


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--set", choices=("fixed", "fresh", "fresh2", "fresh3", "fresh4", "fresh5", "fresh6", "fresh7", "fresh8", "fresh9", "fresh10", "fresh11", "fresh12", "fresh13", "fresh14", "fresh15", "fresh16", "fresh17"), default="fixed")
    parser.add_argument("--only", nargs="*", help="ids of single prompts")
    parser.add_argument("--rules", type=Path)
    parser.add_argument("--way", choices=sorted(WAYS), default="session")
    parser.add_argument("--engine", choices=("codex", "agy"), default="codex", help="for --way session and chat")
    parser.add_argument("--words", type=Path, help="JSON with other texts for pages.py, such as PLAN or CRAFT, for --way chat")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    out = args.out.resolve()
    if out == ROOT or ROOT in out.parents:
        parser.error("--out must be outside the repository")
    cases = [c for c in json.loads((HERE / "prompts.json").read_text(encoding="utf-8"))[args.set]
             if not args.only or c["id"] in args.only]
    if args.rules:
        agent.RULES = args.rules.read_text(encoding="utf-8").strip()
    out.mkdir(parents=True, exist_ok=True)
    if args.words:
        for name, text in json.loads(args.words.read_text(encoding="utf-8")).items():
            if not isinstance(getattr(pages, name, None), str):
                parser.error(f"pages.py has no text {name}")
            setattr(pages, name, text)
    listen(cases, out)
    if args.way == "session":
        agent.AGENTS["codex"] = listening(*agent.AGENTS["codex"])
    native.binary()  # Compile once, before four servers ask for it.
    (out / "rules.txt").write_text(agent.RULES, encoding="utf-8")
    started = time.monotonic()
    with ThreadPoolExecutor(args.jobs) as pool:
        rows = list(pool.map(lambda c: draft(c, out, args), cases))
    print(f"all: {time.monotonic() - started:.0f} s")
    (out / "results.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    drawn, style = [], ""
    for row in rows:
        if row.get("screens"):
            style, found = boards(out / row["id"])
            drawn.append((f"{row['id']}  {row['seconds']:.0f} s", found))
            page, w, h = sheet(style, drawn[-1:])
            shoot(page, out / f"{row['id']}.png", w, h)
    if drawn:
        page, w, h = sheet(style, drawn)
        shoot(page, out / "contact.png", w, h, min(1.0, 2400 / w, 8000 / h))
    timed = [r for r in rows if r.get("pages")]
    for r in timed:
        ends = [p["seconds"] for p in r["pages"].values()]
        print(f"{r['id']}: 定稿 {r.get('planned')} 秒，第一页 {min(ends)} 秒，最后一页 {max(ends)} 秒，"
              f"再读 {r.get('reread')} 秒，改了 {[w for c in (r.get('corrected') or {}).get('changed', []) for w in c['what']]}")
    print("| 需求 | 秒 | 画了几次 | 页面 | 跳转 | 检查：错误/提醒 | 结果 |\n|---|---|---|---|---|---|---|")
    for r in rows:
        print(f"| {r['id']} | {r['seconds']:.0f} | {r['attempts']} | {len(r.get('screens', []))} | {r.get('links', 0)} | "
              f"{r.get('lint_errors', '-')}/{r.get('lint_warnings', '-')} | {r['error'] or ('有稿' if r.get('screens') else '没有稿')} |")


if __name__ == "__main__":
    main()
