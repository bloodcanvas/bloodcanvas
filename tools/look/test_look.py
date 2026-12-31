"""The comparison itself, with small pictures made here. Run: python3 -B tools/look/test_look.py"""
import json, struct, subprocess, tempfile, unittest, zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAPER, INK, RIM = (242, 242, 240), (30, 30, 30), (200, 200, 196)


def png(path, w, h, boxes):
    """Paper with filled boxes (x, y, wide, high, colour), later ones on top."""
    rows = [bytearray(bytes(PAPER) * w) for _ in range(h)]
    for x, y, bw, bh, c in boxes:
        for r in rows[y:y + bh]:
            r[x * 3:(x + bw) * 3] = bytes(c) * bw
    part = lambda kind, data: struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    raw = b''.join(b'\0' + bytes(r) for r in rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'\x89PNG\r\n\x1a\n' + part(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + part(b'IDAT', zlib.compress(raw)) + part(b'IEND', b''))


class Look(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory()
        cls.tool = f'{cls.build.name}/compare'
        subprocess.run(['xcrun', 'swiftc', str(HERE / 'compare.swift'), '-o', cls.tool], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.build.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)
        self.draw('100-start', [])
        self.draw('100-menu', [(20, 20, 60, 40, INK)])

    def tearDown(self):
        self.temp.cleanup()

    def draw(self, name, boxes):
        png(self.dir / 'now' / f'{name}.png', 200, 160, boxes)

    def run_tool(self, *args):
        r = subprocess.run([self.tool, *map(str, args)], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout + r.stderr

    def check(self):
        return self.run_tool('check', self.dir / 'now', self.dir / 'kept', self.dir / 'changed')

    def keep(self, *names):
        return self.run_tool('keep', self.dir / 'now', self.dir / 'kept', *names)

    def test_a_new_picture_is_a_fault_until_it_is_kept(self):
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn('100-start: is new and not kept yet', out)
        self.assertFalse((self.dir / 'kept').exists())
        self.assertEqual(self.keep('100-start', '100-menu')[0], 0)
        self.assertEqual(self.check(), (0, '2 pictures look as kept\n'))

    def test_a_change_is_named_with_its_place_and_marked_and_the_kept_picture_stays(self):
        self.keep('100-start', '100-menu')
        old = (self.dir / 'kept/100-menu.png').read_bytes()
        self.draw('100-menu', [(20, 20, 62, 40, INK)])
        for _ in range(2):
            code, out = self.check()
            self.assertEqual(code, 1)
            self.assertIn('100-menu: 20 pixels in 1 places (40,8 8x24)', out)
            self.assertNotIn('100-start:', out)
        self.assertEqual((self.dir / 'kept/100-menu.png').read_bytes(), old)
        self.assertEqual([p.name for p in (self.dir / 'changed').iterdir()], ['100-menu.png'])

    def test_one_pixel_and_a_pale_shade_are_seen(self):
        self.keep('100-start', '100-menu')
        self.draw('100-start', [(100, 100, 2, 2, (232, 232, 230))])
        self.assertIn('100-start: 1 pixels in 1 places', self.check()[1])

    def test_a_state_that_did_not_open_is_a_fault_even_when_it_is_kept(self):
        self.draw('100-menu', [])
        self.keep('100-start', '100-menu')
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn('looks the same as', out)

    def test_a_picture_that_is_no_longer_drawn_and_another_size_are_faults(self):
        self.keep('100-start', '100-menu')
        (self.dir / 'now/100-start.png').unlink()
        png(self.dir / 'now/100-menu.png', 220, 160, [])
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn('100-start: is kept, but was not drawn', out)
        self.assertIn('100-menu: 100x80 became 110x80', out)

    def test_nothing_is_kept_when_one_name_is_wrong(self):
        self.assertEqual(self.keep('100-start', '100-nothing')[0], 2)
        self.assertEqual(list((self.dir / 'kept').iterdir()), [])

    def test_a_box_is_measured_past_its_words_and_rim(self):
        boxes = [(18, 18, 124, 64, RIM), (20, 20, 120, 60, (255, 255, 255)), (40, 40, 30, 8, INK)]
        png(self.dir / 'other/100-start.png', 200, 160, boxes)
        code, out = self.run_tool('measure', self.dir / 'other/100-start.png', 12, 12)
        self.assertEqual((code, out), (0, 'left 10.0  top 10.0  wide 60.0  high 30.0\n'))
        (self.dir / 'other/100-start.json').write_text(json.dumps({'box': [12, 12], 'by hand': [0, 0, 50, 20], 'gone': [5, 5]}))
        (self.dir / 'now/100-start.json').write_text(json.dumps({'box': [8, 12, 64, 30], 'by hand': [0, 0, 50, 21]}))
        code, out = self.run_tool('reference', self.dir / 'now', self.dir / 'other')
        self.assertEqual(code, 0)
        self.assertRegex(out, r'box +60\.0 64\.0 \+4\.0 +30\.0 30\.0 \+0\.0 +10\.0 8\.0 -2\.0 +10\.0 12\.0 \+2\.0')
        self.assertRegex(out, r'by hand +50\.0 50\.0 \+0\.0 +20\.0 21\.0 \+1\.0')
        self.assertRegex(out, r'gone +not in our picture')

    def test_no_reference_pictures_is_no_fault(self):
        code, out = self.run_tool('reference', self.dir / 'now', self.dir / 'none')
        self.assertEqual(code, 0)
        self.assertIn('No reference pictures', out)


if __name__ == '__main__':
    unittest.main()
