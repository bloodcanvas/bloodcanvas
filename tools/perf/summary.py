"""Summarize run.sh output. p95 uses the nearest rank, computed per round."""
from collections import defaultdict
import json
from math import ceil
from statistics import median
import sys

from check import check


rows = [json.loads(line) for line in sys.stdin]
check(rows)
cases = defaultdict(list)
for row in rows:
    cases[row["boards"], row["layers"], row["zoom"]].append(row)
print("| 画板 × 图层 | 倍率 | 声明节点 | 合并中位数 ms | 三轮 p95 ms | 最慢一次 ms |")
print("| --- | --- | --- | --- | --- | --- |")
for (boards, layers, zoom), runs in sorted(cases.items()):
    runs.sort(key=lambda r: r["round"])
    samples = [v / 1e6 for r in runs for v in r["samples_ns"]]
    tails = [sorted(r["samples_ns"])[ceil(len(r["samples_ns"]) * .95) - 1] / 1e6 for r in runs]
    low = min(r["nodes_min"] for r in runs)
    high = max(r["nodes_max"] for r in runs)
    nodes = str(low) if low == high else f"{low}–{high}"
    print(f"| {boards} × {layers} | {zoom}% | {nodes} | {median(samples):.3f} | "
          + " / ".join(f"{p:.3f}" for p in tails) + f" | {max(samples):.3f} |")
