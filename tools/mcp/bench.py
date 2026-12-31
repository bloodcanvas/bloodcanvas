"""Warm latency of the MCP tools over stdio, in milliseconds. Usage: python3 tools/mcp/bench.py [calls]"""
import json
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from store import Store  # noqa: E402

count = int(sys.argv[1]) if len(sys.argv) > 1 else 50
sample = json.loads((HERE / "sample.json").read_text(encoding="utf-8"))
with tempfile.TemporaryDirectory() as tmp:
    Store(tmp).sync((HERE.parents[1] / "examples/night-run.json").read_text(encoding="utf-8"), "")
    p = subprocess.Popen([sys.executable, HERE / "server.py", "--workspace", tmp, "--no-bridge"],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def call(name, args):
        start = time.perf_counter()
        p.stdin.write(json.dumps(dict(jsonrpc="2.0", id=1, method="tools/call", params=dict(name=name, arguments=args))).encode() + b"\n")
        p.stdin.flush()
        line = p.stdout.readline()
        assert not json.loads(line)["result"]["isError"], line
        return (time.perf_counter() - start) * 1000, len(line)

    print("工具 | 次数 | 中位数 ms | p95 ms | 回复字节\n---|---:|---:|---:|---:")
    for name, args in (("canvas_status", {}), ("canvas_read", {}), ("canvas_read", dict(frame=1)),
                       ("canvas_create_screens", sample), ("canvas_check", {}), ("canvas_render", dict(frame=1))):
        for _ in range(3):
            call(name, args)
        times, sizes = zip(*(call(name, args) for _ in range(count)))
        label = name + (" frame" if name == "canvas_read" and args else "")
        print(f"{label} | {count} | {statistics.median(times):.1f} | {statistics.quantiles(times, n=20)[18]:.1f} | {sizes[-1]}")
    p.stdin.close()
    p.wait()
