"""Regenerate the two public examples with the application's actual Blood exporter."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = """Package {
    name: "demo"
    entry: "demo.main"
    caps: [.Stdio]
    deps: [
        Dep { name: "app" }
        Dep { name: "ui.android", source: .Blood, allow_ffi: true }
        Dep { name: "ui.app", source: .Blood, allow_ffi: true }
        Dep { name: "ui.web", source: .Blood, allow_ffi: true }
    ]
}
"""
MAIN = """namespace demo

fn emit(project:str,pages:Vec<app.Board>) needs { std.sys.Stdio } {
    if pages.len() != 3 { return }
    let stride = pages[0].w+80
    let s = app.State {
        project:project.clone(),revision:1,active:1,start_id:1,next_id:4,pick:256,
        doc:pages[0].clone(),
        others:[
            app.Frame { id:2,x:stride,y:0,board:pages[1].clone() },
            app.Frame { id:3,x:2*stride,y:0,board:pages[2].clone() }
        ]
    }
    let error = app.delivery_error(s)
    if !error.is_empty() { std.sys.Stdio.eprintln(error); return }
    let dead = app.dead_links(s)
    if !dead.is_empty() { std.sys.Stdio.eprintln(dead); return }
    let file = app.html(s)
    let data = app.project_data(s)
    std.sys.Stdio.write_out(std.json.encode<app.Project>(data)) catch { _ => return }
    std.sys.Stdio.write_out("\\n") catch { _ => return }
    std.sys.Stdio.write_out(std.json.encode<str>(file)) catch { _ => return }
    std.sys.Stdio.write_out("\\n") catch { _ => return }
}

pub fn main() {
    provide { std.sys.SystemStdio } {
        emit("night-run",app.screens("夜跑报名",false,0,1))
        emit("orders",app.screens("订单管理",true,0,1))
    }
}
"""


def render():
    fast = ROOT / ".fastblood/fast"
    if not fast.is_dir():
        raise SystemExit("Run fastblood check from the repository root first.")
    with tempfile.TemporaryDirectory(prefix="bloodcanvas-demo-") as directory:
        tmp = Path(directory)
        shutil.copytree(ROOT / "app", tmp / "app", ignore=shutil.ignore_patterns("*_tests.blood"))
        shutil.copytree(fast, tmp / "fast")
        for part in ("engine", "product/diagram"):
            shutil.copytree(ROOT / part, tmp / Path(part).name, ignore=shutil.ignore_patterns("*_tests.blood", "*_bench.blood"))
        shutil.copy(ROOT / "package.lock", tmp)
        (tmp / "workspace.blood").write_text(
            'Workspace { toolchain: "0.0.26", members: ["app","fast","engine","diagram","demo"] }\n'
        )
        (tmp / "demo").mkdir()
        (tmp / "demo/package.blood").write_text(PACKAGE)
        (tmp / "demo/main.blood").write_text(MAIN, encoding="utf-8")
        raw = subprocess.check_output(["blood", "run", "demo.main"], cwd=tmp)
    lines = raw.decode("utf-8").strip().split("\n")
    if len(lines) != 4:
        raise SystemExit("Expected two complete demo exports. No examples written.")
    results = {}
    for key, project, encoded in zip(("night-run", "orders"), lines[::2], lines[1::2]):
        data = json.loads(project)
        html = json.loads(encoded)
        if data["project"] != key or len(data["frames"]) != 3 or html.count("<section hidden ") != 3:
            raise SystemExit(f"{key}: incomplete page set")
        script = html.split("<script>", 1)[1].split("</script>", 1)[0].encode("utf-8")
        digest = base64.b64encode(hashlib.sha256(script).digest()).decode()
        if f"script-src 'sha256-{digest}'" not in html:
            raise SystemExit(f"{key}: player script changed. Update its CSP digest to {digest}")
        results[key + ".html"] = html + "\n"
        results[key + ".json"] = project + "\n"
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if generated files differ")
    args = parser.parse_args()
    for name, content in render().items():
        target = ROOT / "examples" / name
        if args.check:
            if not target.is_file() or target.read_text(encoding="utf-8") != content:
                raise SystemExit(f"{name} differs. Run python3 tools/demo.py")
        else:
            target.write_text(content, encoding="utf-8")
        print(name, len(content.encode("utf-8")), "bytes")


if __name__ == "__main__":
    main()
