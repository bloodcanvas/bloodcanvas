#!/usr/bin/env python3
"""Peak memory and time per edit of the undo history. Prints one JSON line for each run.

APP_REF=<commit> measures the app of that commit. Needs Blood 0.0.26 and a generated .fastblood.
"""
import json, os, resource, shutil, statistics, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
# name: boards, layers of each, bytes of the picture on each, project steps
CASES = {
    "20x100 project": (20, 100, 0, 1),
    "100x100 project": (100, 100, 0, 1),
    "300x250 project": (300, 250, 0, 1),
    "3x40 + 1 MB picture": (3, 40, 1_000_000, 0),
    "3x40 + 1 MB picture, project": (3, 40, 1_000_000, 1),
}

def peak(command):
    """KB of the child alone: a fresh interpreter for each, as RUSAGE_CHILDREN keeps the largest ever."""
    code = ("import resource,subprocess,sys,json;"
            "r=subprocess.run(sys.argv[1:],capture_output=True,text=True,check=True);"
            "k=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss;"
            "print(json.dumps([k//1024 if sys.platform=='darwin' else k,json.loads(r.stdout)]))")
    return json.loads(subprocess.run([sys.executable, "-c", code, *command], capture_output=True, text=True, check=True).stdout)

def main():
    work = Path(tempfile.mkdtemp())
    try:
        for name in ("app", "engine", "product", ".fastblood"):
            shutil.copytree(ROOT / name, work / name)
        if ref := os.environ.get("APP_REF"):
            shutil.rmtree(work / "app")
            pack = subprocess.run(["git", "-C", ROOT, "archive", ref, "app"], capture_output=True, check=True).stdout
            subprocess.run(["tar", "-x", "-C", work], input=pack, check=True)
        shutil.copytree(ROOT / "tools/perf/history", work / "historybench")
        shutil.copy(ROOT / "package.lock", work)
        (work / "workspace.blood").write_text('Workspace { toolchain: "0.0.26", members: ["app", "engine", "product/diagram", ".fastblood/*", "historybench"] }\n')
        subprocess.run(["blood", "build", "historybench.main", "--release", "-o", "run_bench"], cwd=work, check=True, stdout=sys.stderr)
        for name, (boards, layers, picture, project) in CASES.items():
            base = peak([work / "run_bench", *map(str, (boards, layers, picture, project, 0, 0))])[0]
            for round in range(3):
                kb, r = peak([work / "run_bench", *map(str, (boards, layers, picture, project, 60, 40))])
                edit, undo = sorted(r["edit_ns"][10:]), sorted(r["undo_ns"])
                print(json.dumps({"case": name, "round": round, "project_mb": round_mb(base), "peak_mb": round_mb(kb),
                    "edit_ms": [ms(statistics.median(edit)), ms(edit[int(len(edit) * .95)])],
                    "undo_ms": [ms(statistics.median(undo)), ms(undo[int(len(undo) * .95)])]}), flush=True)
    finally:
        shutil.rmtree(work)

def round_mb(kb): return round(kb / 1024, 1)
def ms(ns): return round(ns / 1e6, 2)

if __name__ == "__main__":
    main()
