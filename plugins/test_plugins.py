#!/usr/bin/env python3
"""Packs the plugin and starts its server the way each manifest says, from a folder with spaces and Chinese in its path."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from pack import pack  # noqa: E402

SAMPLE = json.loads((HERE.parent / "tools/mcp/sample.json").read_text(encoding="utf-8"))
BLOOD = shutil.which("blood") or str(Path.home() / ".blood/bin/blood")


def load(path):
    return json.loads((HERE / path).read_text(encoding="utf-8"))


class Plugins(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.top = Path(cls.tmp.name).resolve() / "设计 tests"
        cls.plugin = pack(cls.top / "插件 folder") / "blood-canvas"
        # Codex runs its own copy, in this place.
        cls.codex = cls.top / "codex home"
        cls.copy = cls.codex / "plugins/cache/blood-canvas/blood-canvas/0.1.0"
        shutil.copytree(cls.plugin, cls.copy)
        # The manifests use the normal port. While a test runs, an open editor must not find a test's folder there.
        cls.hold = socket.socket()
        cls.addClassCleanup(cls.hold.close)
        try:
            cls.hold.bind(("127.0.0.1", 47831))
        except OSError:
            pass  # A real bridge has it already.

    def launch(self, host, project):
        """What the host does with its manifest. Codex passes on only a few variables."""
        env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "LANG") if k in os.environ}
        env["PATH"] = f"{Path(BLOOD).parent}{os.pathsep}{env['PATH']}"
        if host == "claude":
            server = load("blood-canvas/.claude-plugin/plugin.json")["mcpServers"]["blood_canvas"]
            known = {"${CLAUDE_PLUGIN_ROOT}": str(self.plugin), "${CLAUDE_PROJECT_DIR}": str(project)}
            args = server["args"]
            for name, value in known.items():
                args = [a.replace(name, value) for a in args]
        else:
            path = load("blood-canvas/.codex-plugin/plugin.json")["mcpServers"]
            server = load(f"blood-canvas/{path}")["mcpServers"]["blood_canvas"]
            args = server["args"]
            self.assertEqual(server["env_vars"], ["CODEX_HOME"])
            env["CODEX_HOME"] = str(self.codex)
        return [server["command"], *args], env

    def ask(self, host, project, calls, **env):
        command, base = self.launch(host, project)
        lines = [dict(jsonrpc="2.0", id=0, method="initialize", params=dict(protocolVersion="2025-06-18", capabilities={}))]
        lines += [dict(jsonrpc="2.0", id=i, method=m, params=p) for i, (m, p) in enumerate(calls, 1)]
        done = subprocess.run(command, cwd=project, env=dict(base, **env), timeout=120, capture_output=True,
                              input="".join(json.dumps(x) + "\n" for x in lines).encode())
        self.assertEqual(done.returncode, 0, done.stderr.decode())
        return [json.loads(x)["result"] for x in done.stdout.splitlines()][1:]

    def tool(self, host, project, name, args=None, **env):
        result = self.ask(host, project, [("tools/call", dict(name=name, arguments=args or {}))], **env)[0]
        return json.loads(result["content"][0]["text"])

    def project(self, name):
        path = self.top / f"{self._testMethodName} {name} 项目"
        path.mkdir()
        return path

    def test_each_host_designs_in_the_project_that_is_open(self):
        for host in ("claude", "codex"):
            with self.subTest(host):
                project = self.project(host)
                tools = self.ask(host, project, [("tools/list", {})])[0]["tools"]
                self.assertEqual(len(tools), 11)
                self.assertEqual(list(project.iterdir()), [], "an unused plugin leaves no trace")
                self.assertIn("button", str(self.tool(host, project, "canvas_library")["components"]))
                self.assertTrue(self.tool(host, project, "canvas_library", dict(name="mobile-shop"))["screens"])
                made = self.tool(host, project, "canvas_create_screens", SAMPLE)
                self.assertTrue(made["ok"], made)
                self.assertTrue((project / ".canvas/inbox/1.json").is_file())
                self.assertEqual((project / ".canvas/.gitignore").read_text(), "*\n")
        self.assertFalse(list(self.top.glob("**/server/**/.canvas")))

    def test_without_blood_the_user_is_told_what_is_missing(self):
        for host, root in (("claude", self.plugin), ("codex", self.copy)):
            with self.subTest(host):
                built = root / "server/tools/canvas/.build"
                shutil.rmtree(built, ignore_errors=True)
                project = self.project(host)
                bare = dict(PATH="/usr/bin:/bin", HOME=str(self.top))
                self.assertTrue(self.tool(host, project, "canvas_status", **bare)["ok"])
                failed = self.tool(host, project, "canvas_create_screens", SAMPLE, **bare)
                self.assertEqual(failed["error"], "TOOL_ERROR")
                self.assertIn("blood-lang.org", failed["message"])
                self.assertIn("不要反复重试", failed["next"])
                # A validator that is already there needs no compiler.
                self.assertTrue(self.tool(host, project, "canvas_create_screens", SAMPLE)["ok"])
                self.assertTrue(self.tool(host, project, "canvas_create_screens", SAMPLE, **bare)["ok"])

    def test_a_home_folder_or_the_plugin_itself_is_not_a_project(self):
        project = self.project("home")
        self.assertEqual(self.tool("codex", project, "canvas_status", HOME=str(project))["error"], "NO_WORKSPACE")
        self.assertEqual(self.tool("codex", self.copy, "canvas_status")["error"], "NO_WORKSPACE")
        self.assertFalse((project / ".canvas").exists() or (self.copy / ".canvas").exists())

    def test_a_file_in_the_project_cannot_replace_a_python_module(self):
        project = self.project("shadow")
        for name in ("glob", "runpy", "json", "tools"):
            (project / f"{name}.py").write_text("raise SystemExit('project code ran')")
        for host in ("claude", "codex"):
            self.assertTrue(self.tool(host, project, "canvas_status")["ok"])

    def test_the_manifests_agree(self):
        claude, codex = load("blood-canvas/.claude-plugin/plugin.json"), load("blood-canvas/.codex-plugin/plugin.json")
        for field in ("name", "version", "description", "author", "keywords"):
            self.assertEqual(claude[field], codex[field])
        for catalog in (".claude-plugin/marketplace.json", ".agents/plugins/marketplace.json"):
            self.assertEqual([p["name"] for p in load(catalog)["plugins"]], [claude["name"]])
        skill = (HERE / "blood-canvas/skills/design-screens/SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(skill.startswith("---\nname: design-screens\ndescription: "))
        self.assertFalse([p for p in self.plugin.rglob("*") if p.is_symlink() or p.name.startswith("test_") or "_tests" in p.name])

    def test_packing_never_removes_a_folder_it_did_not_make(self):
        other = self.project("other")
        (other / "keep").touch()
        with self.assertRaises(SystemExit):
            pack(other)
        self.assertTrue((other / "keep").exists())


if __name__ == "__main__":
    unittest.main()
