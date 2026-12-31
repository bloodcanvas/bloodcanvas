"""Exercise Blood → native host → Blood without opening a desktop window."""
import shutil
import subprocess
import tempfile
from pathlib import Path

from build import ENV, HERE, ROOT, inject, replace


def main():
    with tempfile.TemporaryDirectory(prefix="bloodcanvas-ffi-") as tmp:
        root = Path(tmp)
        for file in ("workspace.blood", "package.lock"):
            shutil.copy(ROOT / file, root)
        for folder in ("app", "engine", "product"):
            shutil.copytree(ROOT / folder, root / folder)
        shutil.copytree(ROOT / ".fastblood", root / "vendor")
        replace(root / "workspace.blood", [(".fastblood/*", "vendor/*")])
        host = root / "vendor/desktop"
        inject(host)
        shutil.copy(HERE / "Probe.blood", host / "main.blood")
        # Replace only the interactive path choice in this disposable source.
        path = host / "native/Files.m"
        source = path.read_text()
        start = source.index("        NSOpenPanel *panel")
        end = source.index("        if (!pending.length)", start)
        source = source[:start] + """
        if ([kind isEqual:@"bc-import/reviews"]) return 1;
        pending = BCRead([NSURL fileURLWithPath:@"project.json"],kind);
""" + source[end:]
        start = source.index("        NSSavePanel *panel")
        end = source.index("        NSData *data =", start)
        source = source[:start] + source[end:]
        path.write_text(source.replace("BCWrite(panel.URL,data)", "BCWrite([NSURL fileURLWithPath:filename],data)"))
        subprocess.run(["blood", "build", "desktop.main", "-o", "probe"], cwd=root, env=ENV, check=True)
        subprocess.run([root / "probe"], cwd=root, check=True)
        for name, expected in {
            "project.json": "项目内容", "board.json": "画板内容", "board.svg": "<svg/>",
            "prototype.html": "<!doctype html><title>测试</title>",
            "登录-注册.html": '<!doctype html>\n<html lang="zh-CN" data-file="登录-注册.html"><head>',
            "里面.html": '<!doctype html>\n<html lang="zh-CN" data-file="../外面/里面.html"><head>',
        }.items():
            if (root / name).read_bytes() != expected.encode("utf-8"):
                raise SystemExit(f"Unexpected output in {name}")
        print("Blood file bridge: OK")


if __name__ == "__main__":
    main()
