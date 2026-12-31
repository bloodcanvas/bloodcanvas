"""Validate the benchmark matrix and sample counts without per-machine speed limits."""
import json
import sys


def check(rows):
    expected = {(b, l, z, r) for b, l in [(20, 100), (100, 64)]
                for z in [1, 25, 100, 200] for r in range(1, 4)}
    for row in rows:
        key = tuple(row[k] for k in ("boards", "layers", "zoom", "round"))
        if key not in expected:
            raise ValueError(f"duplicate or unexpected case {key}")
        expected.remove(key)
        if not (row["nodes_min"] > 0 and row["nodes_max"] >= row["nodes_min"]
                and len(row["samples_ns"]) == 120 and min(row["samples_ns"]) > 0):
            raise ValueError(f"incomplete samples for {key}")
    if expected:
        raise ValueError(f"missing {len(expected)} cases")
    print("24 complete cases, 2880 timed draw calls", file=sys.stderr)


if __name__ == "__main__":
    check(json.loads(line) for line in sys.stdin)
