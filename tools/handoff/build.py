#!/usr/bin/env python3
"""Give an exported design to a coding assistant as a person would, and keep what it builds.

python3 tools/handoff/build.py DESIGN.html --out DIR            with the exported file
python3 tools/handoff/build.py DESIGN.html --out DIR --pictures A.png B.png    with pictures only, to compare
python3 tools/handoff/build.py DESIGN.html --out DIR --engine agy    with Antigravity in place of Codex

DIR must be new and outside the repository. It becomes an empty web project with the design in it.
This uses the user's own allowance: one run for each call. measure.cjs then compares the result.
"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/mcp"))

# Nothing of the person's own setup, but the tools a coding assistant normally has.
OFF = ("apps", "hooks", "plugins", "multi_agent", "image_generation", "browser_use", "browser_use_external",
       "computer_use", "in_app_browser", "goals", "skill_search", "tool_suggest", "memories")
REQUEST = "按 {name} 这个稿子做出网页，从 index.html 打开。"
LIMIT = 1500


def command(folder, pictures, engine, say):
    if engine == "agy":
        # The person's own model and plugins. Without someone to ask, a shell command would end the turn, so it gets
        # none and works with its file tools alone. The rule is for this run and never saved.
        return ["agy", "--new-project", "--no-server", "--sandbox", "--mode", "accept-edits", "--disable-slash-commands",
                "--settings", json.dumps(dict(permissions=dict(deny=["command(*)"]))), "--output-format", "stream-json", "--print", say]
    args = ["codex", "exec", "--json", "--ephemeral", "--strict-config", "--ignore-user-config", "--ignore-rules",
            "--skip-git-repo-check", "-s", "workspace-write", "-C", str(folder)]
    for feature in OFF:
        args += ["--disable", feature]
    args += ["-c", 'approval_policy="never"', "-c", 'web_search="disabled"',
             "-c", "skills.include_instructions=false", "-c", "skills.bundled.enabled=false"]
    args += [f"--image={p}" for p in pictures]
    return args + ["-"]


def usage(lines):
    """Tokens of all turns together, from the event lines."""
    total = {}
    for line in lines.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("event") == "result":  # agy's own shape
            event = dict(event.get("result") or {}, type="turn.completed")
        if event.get("type") == "turn.completed":
            for key, value in (event.get("usage") or {}).items():
                total[key] = total.get(key, 0) + value
    return total


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("design", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--pictures", type=Path, nargs="+", default=[])
    parser.add_argument("--say", default=REQUEST, help="{name} stands for the file")
    parser.add_argument("--engine", choices=("codex", "agy"), default="codex")
    args = parser.parse_args()
    if args.pictures and args.engine == "agy":
        parser.error("--pictures works with codex only")
    out = args.out.resolve()
    if out == ROOT or ROOT in out.parents:
        parser.error("--out must be outside the repository")
    site = out / "site"
    site.mkdir(parents=True)
    given = args.pictures or [args.design]
    for path in given:
        shutil.copy(path, site / path.name)
    say = args.say.format(name="、".join(p.name for p in given))
    began = time.monotonic()
    with open(out / "events.jsonl", "wb") as events, open(out / "errors.txt", "wb") as errors:
        done = subprocess.run(command(site, [site / p.name for p in args.pictures], args.engine, say), cwd=site,
                              input=say.encode() if args.engine == "codex" else b"", stdout=events, stderr=errors, timeout=LIMIT)
    row = dict(say=say, seconds=round(time.monotonic() - began), exit=done.returncode,
               usage=usage((out / "events.jsonl").read_text(encoding="utf-8")),
               files=sorted(str(p.relative_to(site)) for p in site.rglob("*") if p.is_file()))
    (out / "run.json").write_text(json.dumps(row, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(row, ensure_ascii=False))
    return done.returncode


if __name__ == "__main__":
    sys.exit(main())
