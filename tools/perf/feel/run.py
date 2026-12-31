"""How the whole app feels with a project of some size: start, typing, dragging, panning, zooming, looking at directions.

  run.py build DIR [COMMIT]                     the app of this folder, or of a commit, with the steps built in
  run.py project FROM.json[,MORE.json] TIMES STATE.json   a saved state with those pages, several times
  run.py measure DIR STATE.json [WORKSPACE]     one run; WORKSPACE is a folder with .canvas/, served by the app's own bridge
  run.py sum REPORT.jsonl ...

The window is a headless one: nothing opens on the screen, every frame is drawn whole through Metal and waited for,
and no screen's refresh rate rounds the times."""
import json
import os
import pathlib
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[3]
HERE = pathlib.Path(__file__).resolve().parent
MEMBERS = '["app", "engine", "product/project", "product/diagram", ".fastblood/*"]'


def patched(text):
    """The desktop host with a stopwatch in it. A part that is no longer there stops the build."""
    def put(old, new):
        nonlocal text
        if text.count(old) != 1:
            raise SystemExit(f'the desktop host changed, look at: {old}')
        text = text.replace(old, new)
    put('ui.app.Runner.open<ui.app.Main, app.Msg>()', 'ui.app.Runner.open_headless<ui.app.Main, app.Msg>()\n        r.set_idle_wait_ms(1)\n        let b = Bench {}')
    put('provide { ui.WindowHost, std.sys.Host, NetSys, SafeSys } {', 'provide { ui.WindowHost, std.sys.Host, NetSys, SafeSys, std.sys.HostTelemetry.Live } {\n        say("{\\"began\\":${std.perf.now_ns()}}")')
    put('        while r.next(mut m,', '        let turn = std.perf.now_ns()\n        let draw_ns:u64 = 0\n        let on_ns:u64 = 0\n        let heard:u64 = 0\n        while r.next(mut m,')
    put('{ _, m, mut v => runtime.draw(m, mut v) },', '{ _, m, mut v => { let t = std.perf.now_ns(); runtime.draw(m, mut v); draw_ns += std.perf.now_ns()-t } },')
    put('{ mut m, move x, mut c => on(mut m, move x, mut c) },\n        ) {',
        '{ mut m, move x, mut c => { let t = std.perf.now_ns(); if x is .Ui(_) { heard += 1 }; on(mut m, move x, mut c); on_ns += std.perf.now_ns()-t } },\n        ) {\n'
        '            b.turned(std.perf.now_ns()-turn,draw_ns,on_ns,heard > 0)\n            draw_ns = 0\n            on_ns = 0\n            heard = 0\n')
    put('                woken = true\n', '                woken = true\n                say("{\\"first\\":${std.perf.now_ns()}}")\n')
    put('                keep(d, m.state)\n            }\n', '                let t = std.perf.now_ns()\n                keep(d, m.state)\n                b.keep_ns += std.perf.now_ns()-t\n'
        '                say("{\\"kept\\":${std.perf.now_ns()-t}}")\n            }\n'
        '            if b.at == 0 && std.perf.now_ns()-turn > 16000000 && b.act != "click" { say("{\\"between\\":${std.perf.now_ns()-turn},\\"on\\":${b.on_ns},\\"act\\":\\"${b.act}\\"}") }\n'
        '            if b.at == 0 { b.on_ns = 0; b.keep_ns = 0 }\n'
        '            if !b.step(mut r,mut m) { return 0 }\n            if b.at > 0 { r.wake_now() }\n            turn = std.perf.now_ns()\n')
    text, n = re.subn(r'r\.set_idle_wait_ms\(if m\.dirty.*\n', 'r.set_idle_wait_ms(1)\n', text)
    assert n == 1
    return text


def build(to, commit=''):
    to = pathlib.Path(to)
    to.mkdir(parents=True, exist_ok=True)
    parts = ['app', 'engine', 'product', '.fastblood']
    if commit:
        subprocess.run(f'git archive {commit} app engine product | tar -x -C "{to.resolve()}"', shell=True, check=True, cwd=ROOT)
        parts = ['.fastblood']
    for part in parts:
        shutil.copytree(ROOT / part, to / part, dirs_exist_ok=True)
    shutil.copy(ROOT / 'package.lock', to)
    host = to / '.fastblood/desktop'
    (host / 'main.blood').write_text(patched((ROOT / '.fastblood/desktop/main.blood').read_text()))
    shutil.copy(HERE / 'bench.blood.txt', host / 'bench.blood')
    (to / 'workspace.blood').write_text('Workspace { toolchain: "0.0.26", members: ' + MEMBERS + ' }\n')
    subprocess.run(['blood', 'build', 'desktop.main', '--release', '-o', 'feel'], cwd=to, check=True)


def pages_of(path):
    """The pages of a project file, or of an item with directions as the bridge keeps it."""
    data = json.loads(pathlib.Path(path).read_text())
    if 'body' in data:
        data = json.loads(data['body'])
    if 'frames' in data:
        return data['frames']
    return [dict(id=data['active'], x=data['bx'], y=data['by'], board=data['doc']), *data['others']]


def project(sources, times):
    """All pages of the sources, several times, each with its own number and links that still lead where they led."""
    frames = []
    for turn in range(times):
        for row, source in enumerate(sources):
            pages = pages_of(source)
            first = len(frames) + 1
            ids = {p['id']: first + i for i, p in enumerate(pages)}
            for i, p in enumerate(pages):
                board = json.loads(json.dumps(p['board']))
                for layer in board['layers']:
                    layer['target'] = ids.get(layer.get('target', 0), 0)
                frames.append(dict(id=ids[p['id']], x=i * 1520, y=(turn * len(sources) + row) * 1500, board=board))
    one = frames[0]
    return dict(project='local', revision=1, start_id=1, doc=one['board'], pick=2, active=1, next_id=len(frames) + 1, others=frames[1:],
                bx=one['x'], by=one['y'], cx=2240.0, cy=600.0, zoom=47)


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def measure(where, state, workspace=''):
    with tempfile.TemporaryDirectory() as work:
        data = pathlib.Path(work, 'data')
        data.mkdir()
        shutil.copy(state, data / 'state.json')
        bridge, args = None, []
        if workspace:
            shutil.copytree(workspace, pathlib.Path(work, 'ws'))
            port = free_port()
            bridge = subprocess.Popen([sys.executable, '-B', ROOT / 'tools/mcp/server.py', '--bridge-only', '--workspace', f'{work}/ws', '--port', str(port)],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            args = [f'--canvas-bridge={port}']
            time.sleep(1.5)
        try:
            print(json.dumps(dict(load=os.getloadavg()[0], launched=time.clock_gettime_ns(time.CLOCK_UPTIME_RAW))), flush=True)
            app = subprocess.run([pathlib.Path(where, 'feel').resolve(), *args], env=dict(os.environ, FASTBLOOD_DATA=str(data)),
                                 stderr=subprocess.PIPE, text=True, timeout=120)
        finally:
            if bridge:
                bridge.kill()
        print(app.stderr, end='')
        print(json.dumps(dict(ended=app.returncode, saved=(data / 'state.json').stat().st_size)))
        return app.returncode


def summary(lines):
    """For each kind of step: how many, median, 95th percentile and slowest; the same of the CPU's time, which a busy Mac
    does not stretch; and what the slowest one was made of."""
    rows = [json.loads(t) for t in lines if t.startswith('{')]
    out = []
    began, first = (next((r[k] for r in rows if k in r), 0) for k in ('launched', 'first'))
    if first:
        out.append(('start', 1, (first - began) / 1e6, (first - began) / 1e6, (first - began) / 1e6, ''))
    kinds = []
    for r in rows:
        if 'ns' in r and r['act'] not in kinds:
            kinds.append(r['act'])
    at = lambda v, p: v[min(len(v) - 1, int(len(v) * p))]
    for kind in kinds:
        steps = sorted((r for r in rows if 'ns' in r and r['act'] == kind), key=lambda r: r['ns'])
        t = [r['ns'] / 1e6 for r in steps]
        worst = steps[-1]
        cpu = sorted(r['cpu'] / 1e6 for r in steps)
        out.append((kind, len(t), at(t, .5), at(t, .95), t[-1], f'cpu {at(cpu, .5):.1f} / {at(cpu, .95):.1f} / {cpu[-1]:.1f}  slowest: ' + ' '.join(f"{k} {worst[k] / 1e6:.1f}" for k in ('on', 'draw', 'keep'))))
    for name in ('kept', 'between'):
        t = sorted(r[name] / 1e6 for r in rows if name in r)
        if t:
            out.append((name, len(t), at(t, .5), at(t, .95), t[-1], ''))
    return out


def main(args):
    if args[0] == 'build':
        build(*args[1:])
    elif args[0] == 'project':
        pathlib.Path(args[3]).write_text(json.dumps(project(args[1].split(','), int(args[2])), ensure_ascii=False))
    elif args[0] == 'measure':
        return measure(*args[1:])
    elif args[0] == 'sum':
        for path in args[1:]:
            lines = pathlib.Path(path).read_text().splitlines()
            print(path, *[t for t in lines if '"load"' in t or '"pages"' in t or '"typed"' in t or '"ended"' in t])
            for kind, n, mid, high, worst, why in summary(lines):
                print(f'  {kind:8} {n:4}  median {mid:7.1f}  p95 {high:7.1f}  worst {worst:7.1f}  {why}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
