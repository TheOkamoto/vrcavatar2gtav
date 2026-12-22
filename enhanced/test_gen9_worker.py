"""Source checks for the Gen9 conversion worker, which only runs under Blender's Python."""
from pathlib import Path
import unittest

WORKER = Path(__file__).resolve().parent / "gen9_worker.py"


class OutputFolderTest(unittest.TestCase):
    def test_conversion_folder_is_recreated_when_rebuild_finds_stale_output(self):
        # A rebuild into the same work folder crashed with FileExistsError at out.mkdir(parents=True)
        text = WORKER.read_text(encoding="utf-8")
        self.assertIn("shutil.rmtree(out, ignore_errors=True)", text)
        self.assertLess(text.index("shutil.rmtree(out, ignore_errors=True)"), text.index("out.mkdir(parents=True)"))


if __name__ == "__main__":
    unittest.main()
