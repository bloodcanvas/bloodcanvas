"""Print median, 95th percentile and worst frame of each case in a run.sh report (milliseconds), and what each stall waited for."""
import json
import re
import sys

WAIT = re.compile(r' drawable_us=\d+/\d+/\d+/(\d+)')


def stalls(lines):
    """Each stall with its longest wait for a picture to draw into: the trace line before it or after it has that frame."""
    for i, line in enumerate(lines):
        if not line.startswith('{"stall"'):
            continue
        near = [WAIT.search(t) for t in lines[max(0, i - 1):i + 2]]
        yield json.loads(line), max([int(m[1]) / 1e3 for m in near if m], default=None)


def screens(lines, start, end):
    """Where the window was while a case ran: '60 Hz', 'not seen' when it was on another desktop, both when it changed."""
    seen, before = [], None
    for w in (json.loads(t) for t in lines if t.startswith('{"where"')):
        name = f"{w['hz']} Hz" if w['seen'] else 'not seen'
        if w['where'] <= start:
            before = name
        elif w['where'] < end:
            seen.append(name)
    return ' then '.join(([before] if before else []) + seen)


def main(paths):
    q = lambda v, p: sorted(v)[min(len(v) - 1, int(len(v) * p))] / 1e6
    for path in paths:
        print(path)
        lines = open(path).read().splitlines()
        controls = [json.loads(t) for t in lines if t.startswith('{"control"')]
        switched = [json.loads(t)['switched'] for t in lines if t.startswith('{"switched"')]
        waiting = list(stalls(lines))
        for line in lines:
            if line.startswith('{"boards"'):
                r = json.loads(line)
                name = f"{r['boards']}x{r['layers']}@{r['zoom']} {r['mode']}"
                print(f"  {name:20} median {q(r['frame'], .5):6.2f}  p95 {q(r['frame'], .95):6.2f}  worst {q(r['frame'], 1):6.2f}"
                      f"  | draw {q(r['draw'], .5):6.3f}  nodes {r['nodes']}"
                      + (f"  cpu {q(r['cpu'], .5):5.2f} / {q(r['cpu'], .95):5.2f}" if 'cpu' in r else '')
                      + (f"  | {screens(lines, r['from'], r['to'])}" if 'from' in r else ''))
        for s, wait in waiting:
            own = (s['send'] + s['on'] + s['draw']) / 1e6
            text = f"  stall {s['total'] / 1e6:7.1f}  app {own:5.2f}  cpu {s['cpu'] / 1e6:5.2f}"
            if wait is not None:
                text += f"  waiting for the window server {wait:7.1f}"
            if controls:
                near = min(abs(c['at'] - s['at']) for c in controls) / 1e6
                text += f"  | the window without the app stalled {near:.1f} apart" if near < 50 else '  | the window without the app did not stall'
            # macOS hands out pictures again when the desktop comes to rest, and reports the switch up to 160 ms after that.
            if any(abs(t - s['at']) < 250e6 for t in switched):
                text += '  | the desktop was being switched'
            print(text)


if __name__ == '__main__':
    main(sys.argv[1:])
