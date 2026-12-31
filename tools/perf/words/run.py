"""How long are words missing after pages arrive? Runs the words bench and reads the renderer's own trace.

  run.py PROGRAM [--cover COVER] [--starve] CASE ...

The renderer reports the glyphs it drew, two frames at a time. When all is quiet the bench draws everything again:
that number is "complete". Frames before it with fewer glyphs showed a page with part of its words."""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time

TRACE = re.compile(r'offscreen=0 n=(\d+) drops=(\d+) .* glyph_us=\d+/\d+/\d+/(\d+) drawable_us=\d+/\d+/\d+/(\d+) .*emitted_glyphs=(\d+)'
                   r'.*? sync_tx=(\d+)')

# How many endless loops an app that is put back shares its few cores with.
RIVALS = 24


def record(program, cases, cover=None, starve=False):
    """The bench's lines and the renderer's, each with the second it came."""
    with tempfile.TemporaryDirectory() as data:
        env = dict(os.environ, BLOOD_UI_METAL_TRACE='2', FASTBLOOD_DATA=data)
        hide = subprocess.Popen([cover, '600']) if cover else None
        # They run at background priority like the app then, so nothing else on the Mac is slowed down much.
        rivals = [subprocess.Popen(['taskpolicy', '-b', '/bin/sh', '-c', 'while :; do :; done']) for _ in range(RIVALS if starve else 0)]
        app = subprocess.Popen([program, os.environ.get('WATCH', '4'), *cases], env=env, stderr=subprocess.PIPE, text=True)
        stop = threading.Timer(50 if starve else 10 + 25 * len(cases), app.kill)
        stop.start()
        try:
            lines = []
            for line in app.stderr:
                lines.append((time.monotonic(), line.rstrip()))
                if starve and line.startswith('bench arrive'):
                    subprocess.run(['taskpolicy', '-b', '-p', str(app.pid)], check=True)
                if starve and line.startswith('bench end'):
                    subprocess.run(['taskpolicy', '-B', '-p', str(app.pid)], check=True)
        finally:
            stop.cancel()
            for r in rivals:
                r.kill()
            if hide:
                hide.kill()
        return app.wait(), lines


def read(lines):
    """For each case: frames as (seconds since the pages came, glyphs in two frames, dropped, glyph ms, wait ms), and complete."""
    out, now = [], None
    for at, line in lines:
        if line.startswith('bench arrive'):
            now = {'case': line.split()[-1], 'at': at, 'frames': [], 'again': []}
            to = now['frames']
        elif line.startswith('bench moved') and now:
            now['first'], now['frames'] = now['frames'], []
            to = now['frames']
        elif line.startswith('bench again') and now:
            to = now['again']
        elif line.startswith('bench frames') and now:
            now['times'] = sorted(json.loads(line.split(' ', 2)[2]))
        elif line.startswith('bench end') and now:
            out.append(now)
            now = None
        elif now and (m := TRACE.search(line)):
            n, drops, glyph, wait, glyphs, sync = map(int, m.groups())
            to.append((at - now['at'], glyphs, drops, glyph / 1e3, wait / 1e3, sync))
    return out


def judge(case):
    """(complete, seconds until all words were there, frames that had only part of them)"""
    full = max((f[1] for f in case['again']), default=0)
    part = [f for f in case['frames'][1:] if f[1] < full]
    return full, part[-1][0] if part else 0.0, len(part) * 2


def moving(case):
    """Letters drawn in the first round against the second, and the time from one frame to the next in the first."""
    # The frame in which the pages came is before the first round, so the second is one line behind.
    t, first, second = case['times'], case['first'][1:], case['frames'][:len(case['first']) - 1]
    drawn = min(1.0, sum(x[1] for x in first) / max(1, sum(x[1] for x in second)))
    print(f"  {case['case']:12} moving: {drawn:4.0%} of the letters drawn; frames median {t[len(t) // 2] / 1e6:.1f} ms, "
          f"95th {t[len(t) * 95 // 100] / 1e6:.1f} ms, worst {t[-1] / 1e6:.0f} ms, "
          f"longest wait for a picture {max((x[4] for x in first), default=0):.0f} ms")


def main(args):
    cover = None
    if '--cover' in args:
        i = args.index('--cover')
        cover = args[i + 1]
        del args[i:i + 2]
    starve = '--starve' in args
    if starve:
        args.remove('--starve')
    code, lines = record(args[0], args[1:], cover, starve)
    print(f"load {os.getloadavg()[0]:.0f}, window {'hidden' if cover else 'visible'}{f', process at background priority beside {RIVALS} endless loops' if starve else ''}")
    bad = 0
    cases = read(lines)
    for case in cases:
        f = case['frames']
        if 'first' in case:
            moving(case)
            continue
        full, late, part = judge(case)
        bad += part
        print(f"  {case['case']:12} complete {full // 2:5} glyphs, words missing for {late:5.2f} s in about {part} frames; "
              f"frames {2 * len(f)}, dropped {sum(x[2] for x in f)}, longest glyph work {max([x[3] for x in f], default=0):.1f} ms, "
              f"longest wait for a picture {max([x[4] for x in f], default=0):.0f} ms")
        if os.environ.get('EACH'):
            for x in f[:40]:
                print('     at %6.2f  glyphs %5d  dropped %d  glyph work %6.1f ms  wait %6.0f ms  sync %d' % x)
    if len(cases) < sum(1 for a in args[1:] if 'x' in a):
        print('not every case came to its end:', *(t[:200] for _, t in lines[-5:]), sep='\n')
        return 1
    return code or int(bad > 0)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
