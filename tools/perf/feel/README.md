# How the whole app feels with a large project

`run.py` puts a stopwatch into a copy of the real desktop host, with its real saving, bridge and event loop, and does what a person does: 60 letters into the conversation box, a dragged layer, 120 steps of panning and of zooming, stepping through the directions, taking one. A step ends with the frame that shows it. The window is headless: nothing opens on the screen, and no screen's refresh rate rounds the times.

```bash
python3 -B tools/perf/feel/run.py build BASE HEAD
python3 -B tools/perf/feel/run.py build NEW
python3 -B tools/perf/feel/run.py project .canvas/inbox/7.json,.canvas/inbox/9.json 3 x3.json
python3 -B tools/perf/feel/run.py measure NEW x3.json WORKSPACE > new.jsonl
python3 -B tools/perf/feel/run.py sum new.jsonl
```

- `project` takes the pages of directions as the bridge keeps them, or of a saved state, and repeats them. WORKSPACE holds a `.canvas/`; it is copied, never written.
- Compare two versions by runs that took turns, and by `cpu` when the Mac is busy: median / 95th percentile / worst, in milliseconds. Other work stretches the wall time, not that.
- `kept` is one save of the whole state, which the host does between frames. `between` counts turns over 16 ms outside of any step.
- The first letters of a run meet cold caches, so one slow step alone says nothing.

`python3 -B tools/perf/feel/test_run.py` tests the script itself.
