"""Check and summarize run.sh output. p95 is the nearest rank over the samples of all rounds."""
from collections import defaultdict
import json
from math import ceil
from statistics import median
import sys

SCENES = ["20x100", "100x64", "1x10000"]
OPS = ["commit_move", "layout_full", "hit_test", "snap", "display_one_frame", "display_all"]

cases = defaultdict(dict)
for line in sys.stdin:
    row = json.loads(line)
    cases[row["scene"], row["op"]][row["round"]] = row["samples_ns"]
for key in [(s, o) for s in SCENES for o in OPS]:
    if set(cases[key]) != {1, 2, 3} or any(len(v) != 200 for v in cases[key].values()):
        sys.exit(f"incomplete samples for {key}")
print("| 场景 | 操作 | 中位数 µs | p95 µs | 最慢 µs |")
print("| --- | --- | --- | --- | --- |")
for scene in SCENES:
    for op in OPS:
        ns = sorted(v for r in cases[scene, op].values() for v in r)
        print(f"| {scene} | {op} | {median(ns) / 1e3:.2f} | {ns[ceil(len(ns) * .95) - 1] / 1e3:.2f} | {ns[-1] / 1e3:.2f} |")
