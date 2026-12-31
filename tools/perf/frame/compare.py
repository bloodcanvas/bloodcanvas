"""Compare two folders of screenshots pixel by pixel. Needs macOS sips, no Python packages."""
import os, struct, subprocess, sys, tempfile
def load(path):
    with tempfile.TemporaryDirectory() as t:
        out = os.path.join(t, 'a.bmp')
        subprocess.run(['sips', '-s', 'format', 'bmp', path, '--out', out], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        b = open(out, 'rb').read()
    at = struct.unpack_from('<I', b, 10)[0]; w, h = struct.unpack_from('<ii', b, 18); bits = struct.unpack_from('<H', b, 28)[0] // 8
    stride = (w * bits + 3) // 4 * 4
    rows = [b[at + r * stride:at + r * stride + w * bits] for r in range(abs(h))]
    return w, bits, rows[::-1] if h > 0 else rows
a, b = sys.argv[1:3]
for f in sorted(os.listdir(a)):
    w, n, x = load(os.path.join(a, f)); w2, _, y = load(os.path.join(b, f))
    assert (w, len(x)) == (w2, len(y)), f
    count = big = top = 0; box = [w, len(x), 0, 0]
    for r, (p, q) in enumerate(zip(x, y)):
        if p == q: continue
        for c in range(w):
            i = c * n
            if p[i:i + 3] == q[i:i + 3]: continue
            d = max(abs(p[i + k] - q[i + k]) for k in range(3))
            count += 1; big += d > 2; top = max(top, d)
            box = [min(box[0], c), min(box[1], r), max(box[2], c), max(box[3], r)]
    print(f, 'different', count, 'by more than 2/255', big, 'largest', top, 'box', box if count else '-')
