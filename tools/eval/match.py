#!/usr/bin/env python3
"""Can a draft be told from its look alone? Pictures without readable words or icons are matched to their products.

python3 tools/eval/match.py --out DIR --set fresh15 RESULTS...      RESULTS are folders that drafts.py has written

The drafts of one folder are matched together: one picture each, in a random order, with a letter. Every Chinese character is drawn as 「口」, every
letter as x, every digit as 0, so size, weight and colour of the type stay and the meaning goes. Icons become dots; drawn
pictures stay. Codex gets the pictures and the list of products, in an empty folder, and names one product for each letter.
Guessing gets one right on average, whatever the number of drafts. This uses the user's own allowance.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import random
import re
import subprocess
import tempfile

import drafts

LETTERS = "ABCDEFGHIJKLMNOP"
ASK = """The {n} pictures show {n} generated app designs, each with its letter at the top left. All words were made unreadable (口, x and 0 stand for characters) and icons are dots, on purpose.
Each design was made for exactly one of these products:
{products}
Match every design to its product by its look alone: colours, type, composition, shapes and pictures. Use every product once. Guess if you have to.
Do not run commands and do not read any files. Answer with exactly one line of JSON from letter to product number: {{"A": 3, "B": 1, ...}}"""


def blind(section):
    """The same board without anything that can be read."""
    def words(found):
        text = re.sub(r"&\w+;|&#\d+;", "x", found[2])
        text = re.sub(r"[^\W\d_a-zA-Z]", "口", re.sub(r"[\d¥$€]", "0", re.sub(r"[a-zA-Z]", "x", text)))
        return found[1] + text + found[3]
    def dot(found):
        """The icon as a dot of its size and colour."""
        size, ink = (re.search(p, found[2]) for p in (r"width='([\d.]+)'", r"stroke='(#\w+)'"))
        side = float(size[1]) if size else 16
        return (f'{found[1]}<div style="flex:none;width:{side * .6}px;height:{side * .6}px;margin:{side * .2}px;border-radius:50%;'
                f'background:{ink[1] if ink else "#888"}"></div>')
    section = re.sub(r'(<(?:div|button) [^>]*class="item icon"[^>]*>)(<svg.*?</svg>)', dot, section, flags=re.S)
    section = re.sub(r'(<button [^>]*class="item button"[^>]*>[^<]*)<svg.*?</svg>', r"\1", section, flags=re.S)
    return re.sub(r"(>)([^<>]+)(<)", words, re.sub(r' (?:aria-label|title)="[^"]*"', "", section))


def matched(pictures, products, turn, tries=3):
    """{letter: place in products}. The list is in another order each time."""
    saved = pictures[0].parent.with_name(f"{pictures[0].parent.name}.{turn}.json")
    if saved.is_file():
        return json.loads(saved.read_text(encoding="utf-8"))
    order = list(range(len(products)))
    random.Random(saved.name).shuffle(order)
    ask = ASK.format(n=len(products), products="\n".join(f"{i}. {products[p]}" for i, p in enumerate(order, 1)))
    for _ in range(tries):
        with tempfile.TemporaryDirectory(prefix="blood-canvas-match-") as tmp:
            answer = Path(tmp, "answer")
            subprocess.run(["codex", "exec", "--skip-git-repo-check", "-s", "read-only", "-C", tmp, *(w for p in pictures for w in ("-i", str(p))), "-o", str(answer), "-"],
                           input=ask, text=True, capture_output=True, timeout=400)
            text = answer.read_text(encoding="utf-8") if answer.is_file() else ""
        try:
            said = {k: order[int(v) - 1] for k, v in json.loads(text[text.index("{"):text.rindex("}") + 1]).items()}
            if len(said) == len(products):
                saved.write_text(json.dumps(said), encoding="utf-8")
                return said
        except (ValueError, KeyError, TypeError, IndexError, AttributeError):
            pass
    raise RuntimeError(f"{saved.name}: 没有配出来")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("results", nargs="+", type=Path)
    parser.add_argument("--set", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--times", type=int, default=3)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    out = args.out.resolve()
    if out == drafts.ROOT or drafts.ROOT in out.parents:
        parser.error("--out must be outside the repository")
    out.mkdir(parents=True, exist_ok=True)
    prompts = {c["id"]: c["prompt"] for c in json.loads((drafts.HERE / "prompts.json").read_text(encoding="utf-8"))[args.set]}
    sheets = []
    for folder in args.results:
        there = [i for i in prompts if (folder / i / "candidate.json").is_file()]
        shown = random.Random(folder.name).sample(there, len(there))
        (out / folder.name).mkdir(exist_ok=True)
        pictures = [out / folder.name / f"{letter}.png" for letter, _ in zip(LETTERS, shown)]
        for picture, name in zip(pictures, shown):
            if not picture.is_file():
                style, found = drafts.boards(folder / name)
                page, w, h = drafts.sheet(style, [(picture.stem, [(n, w, h, blind(section)) for n, w, h, section in found])])
                drafts.shoot(page, picture, w, h)
        sheets.append((folder.name, pictures, there, shown))
    with ThreadPoolExecutor(args.jobs) as pool:
        asked = {(name, t): pool.submit(matched, pictures, [prompts[i] for i in there], t)
                 for name, pictures, there, _ in sheets for t in range(args.times)}
    for name, _, there, shown in sheets:
        hits = [sum(there[asked[name, t].result()[letter]] == right for letter, right in zip(LETTERS, shown)) for t in range(args.times)]
        known = {right: sum(there[asked[name, t].result()[letter]] == right for t in range(args.times)) for letter, right in zip(LETTERS, shown)}
        print(f"{name}: {hits} of {len(shown)} right; {known}")


if __name__ == "__main__":
    main()
