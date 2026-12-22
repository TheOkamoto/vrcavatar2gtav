"""Source checks for the Gen9 conversion worker, which only runs under Blender's Python."""
from pathlib import Path
import re
import unittest

WORKER = Path(__file__).resolve().parent / "gen9_worker.py"


class OutputFolderTest(unittest.TestCase):
    def test_conversion_folder_is_recreated_and_locked_files_are_not_hidden(self):
        # A rebuild into the same work folder crashed with FileExistsError at out.mkdir(parents=True); hiding the delete
        # errors would bring the same crash back for a file locked by an antivirus, with the real cause lost.
        text = WORKER.read_text(encoding="utf-8")
        body = re.sub(r"#[^\n]*", "", text[text.index("def main(job_path"):])
        self.assertIn("if out.exists():\n        shutil.rmtree(out)", body)
        self.assertNotIn("ignore_errors", body)
        self.assertLess(body.index("shutil.rmtree(out)"), body.index("out.mkdir(parents=True)"))


if __name__ == "__main__":
    unittest.main()
