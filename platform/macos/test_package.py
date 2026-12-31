"""What package.py refuses to pack. Uses a small app made here."""
from pathlib import Path
import plistlib
import subprocess
import tempfile
import unittest

import package


class Faults(unittest.TestCase):
    def setUp(self):
        room = tempfile.TemporaryDirectory(prefix="canvas-package-")
        self.addCleanup(room.cleanup)
        self.room = Path(room.name)
        self.app = self.room / "Small.app"
        self.python = self.app / "Contents/Resources/server/python/bin/python3"
        self.python.parent.mkdir(parents=True)
        (self.app / "Contents/MacOS").mkdir()
        self.about(LSMinimumSystemVersion="15.0", LSArchitecturePriority=["arm64"])
        self.program(self.app / "Contents/MacOS/app")
        self.program(self.python)
        self.runtime = self.app / "Contents/Resources/runtime/pi"
        self.runtime.parent.mkdir()
        self.program(self.runtime)

    def about(self, **facts):
        (self.app / "Contents/Info.plist").write_bytes(plistlib.dumps(facts))

    def program(self, to, *words, oldest="15.0", processor="arm64"):
        source = self.room / "main.c"
        source.write_text("int main(void) { return 0; }\n")
        subprocess.run(["xcrun", "clang", "-target", f"{processor}-apple-macos{oldest}", source, *words, "-o", to], check=True)

    def test_an_app_that_needs_only_the_system(self):
        self.assertEqual(package.faults(self.app), [])

    def test_a_library_of_this_mac(self):
        library = self.room / "libmine.dylib"
        self.program(library, "-dynamiclib", "-install_name", "/opt/homebrew/lib/libmine.dylib")
        self.program(self.app / "Contents/MacOS/app", library)
        self.assertEqual(package.faults(self.app), ["Contents/MacOS/app needs /opt/homebrew/lib/libmine.dylib"])

    def test_a_folder_of_this_mac(self):
        (self.app / "Contents/Resources/notes.txt").write_text(f"{Path.home()}/project")
        self.assertEqual(package.faults(self.app), ["Contents/Resources/notes.txt names a folder of this Mac"])

    def test_a_program_newer_than_promised(self):
        self.program(self.python, oldest="26.0")
        self.assertEqual(package.faults(self.app),
                         ["Contents/Resources/server/python/bin/python3 needs a newer macOS than Info.plist says"])

    def test_another_processor(self):
        self.program(self.python, processor="x86_64")
        self.assertEqual(package.faults(self.app), ["Contents/Resources/server/python/bin/python3 is not for Apple silicon"])

    def test_what_is_not_said_or_missing(self):
        self.about()
        self.python.unlink()
        self.runtime.unlink()
        self.assertEqual(package.faults(self.app), ["Info.plist does not say which macOS it needs",
                                                    "Info.plist does not say that it needs Apple silicon",
                                                    "it has no Python of its own", "it has no runtime of its own"])


if __name__ == "__main__":
    unittest.main()
