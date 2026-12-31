#!/usr/bin/env python3
"""Have Codex judge pictures of drafts, and nothing but the pictures.

python3 tools/eval/judge.py --out DIR RESULTS...      RESULTS are folders that drafts.py has written

The drafts of all folders are shuffled and numbered. Wide pages get a picture each. Each draft is judged up to three times, each time by a new
session in an empty folder that sees neither prompts, versions, the key nor other judgements. The majority counts.
It is asked three things, never in one session: whether the layout can be handed over (judge.txt), whether the
values agree with each other (judge-content.txt), and whether a developer without a designer would build it as it is
(judge-use.txt). A draft is right if the first two majorities say so; the third is counted on its own. This uses the user's own allowance. DIR must be outside the repository.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import random
import subprocess
import tempfile

import drafts

HERE = Path(__file__).resolve().parent


ASKED = dict(layout=("judge.txt", ""), content=("judge-content.txt", "content."), use=("judge-use.txt", "use."))


ONE = "The attached picture shows every page of one generated app design side by side."
WIDE = 2200  # Wider pictures are made smaller before the judge sees them, until small words look cut off.


def parted(boards):
    """The pages in as few pictures as can still be read."""
    groups, width = [], 0
    for board in boards:
        if not groups or width + board[1] > WIDE:
            groups.append([])
            width = 0
        groups[-1].append(board)
        width += board[1]
    return groups


def asking(about, count):
    words = (HERE / ASKED[about][0]).read_text(encoding="utf-8")
    assert ONE in words
    return words if count == 1 else words.replace(ONE, f"The {count} attached pictures show the pages of one generated app design, in their order.")


def verdict(picture, turn, about):
    mark = ASKED[about][1]
    pictures = [picture, *sorted(picture.parent.glob(f"{picture.stem}-*.png"))]
    words = asking(about, len(pictures))
    saved = picture.with_suffix(f".{mark}{turn}.json")
    if saved.is_file():
        return json.loads(saved.read_text(encoding="utf-8"))
    for _ in range(3):
        with tempfile.TemporaryDirectory(prefix="blood-canvas-judge-") as tmp:
            answer = Path(tmp, "answer")
            subprocess.run(["codex", "exec", "--skip-git-repo-check", "-s", "read-only", "-C", tmp, *(w for p in pictures for w in ("-i", str(p))), "-o", str(answer), "-"],
                           input=words, text=True, capture_output=True, timeout=400)
            text = answer.read_text(encoding="utf-8") if answer.is_file() else ""
        try:
            said = json.loads(text[text.index("{"):text.rindex("}") + 1])
            if said["usable"] in ("yes", "no"):
                saved.write_text(json.dumps(said, ensure_ascii=False), encoding="utf-8")
                return said
        except (ValueError, KeyError, TypeError):
            pass
    raise RuntimeError(f"{picture.name}: 没有评出来")


def verdicts(picture, about, times):
    """As many judgements as the majority needs: a third one cannot change what two agree on."""
    said = []
    for turn in range(times):
        said.append(verdict(picture, turn, about))
        yes = sum(s["usable"] == "yes" for s in said)
        if max(yes, len(said) - yes) * 2 > times:
            break
    return said


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("results", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--times", type=int, default=3)
    parser.add_argument("--jobs", type=int, default=6)
    args = parser.parse_args()
    out = args.out.resolve()
    if out == drafts.ROOT or drafts.ROOT in out.parents:
        parser.error("--out must be outside the repository")
    out.mkdir(parents=True, exist_ok=True)
    listed = out / "key.json"
    if not listed.is_file():
        cases = [str(p.parent.resolve()) for folder in args.results for p in sorted(folder.glob("*/candidate.json"))]
        same = {}  # A draft that did not change is judged once, for both folders.
        for case in cases:
            same.setdefault(json.dumps(json.loads(Path(case, "candidate.json").read_text(encoding="utf-8"))["frames"]), []).append(case)
        cases = list(same.values())
        random.SystemRandom().shuffle(cases)
        for n, case in enumerate(cases, 1):
            style, found = drafts.boards(Path(case[0]))
            for i, group in enumerate(parted(found)):
                page, w, h = drafts.sheet(style, [(f"{n:02}", group)])
                drafts.shoot(page, out / (f"{n:02}-{i:02}.png" if i else f"{n:02}.png"), w, h)
        listed.write_text(json.dumps(cases), encoding="utf-8")
    cases = json.loads(listed.read_text(encoding="utf-8"))
    with ThreadPoolExecutor(args.jobs) as pool:
        asked = {(n, about): pool.submit(verdicts, out / f"{n:02}.png", about, args.times) for n in range(1, len(cases) + 1) for about in ASKED}
    totals = {}
    for case, n in sorted((c, n) for n, group in enumerate(cases, 1) for c in ([group] if isinstance(group, str) else group)):
        folder, name = Path(case).parts[-2:]
        good, line = {}, []
        for about in ASKED:
            said = asked[n, about].result()
            yes = sum(s["usable"] == "yes" for s in said)
            good[about] = yes * 2 > len(said)
            faults = [] if yes == len(said) else [f for s in said for f in s.get("faults", [])]
            line.append(f"{about} {yes}/{len(said)}{' ' + ' | '.join(faults) if faults else ''}")
        totals.setdefault(folder, []).append(dict(good, both=good["layout"] and good["content"]))
        print(f"{folder} {name}: {'可直接用' if good['layout'] and good['content'] else '要改'}; {'; '.join(line)}")
    for folder, found in totals.items():
        print(f"{folder}: " + ", ".join(f"{k} {sum(f[k] for f in found)} / {len(found)}" for k in (*ASKED, "both")))


if __name__ == "__main__":
    main()
