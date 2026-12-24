"""The compiled plugins that go with the code: where the builder takes them from, and that what is there is a plugin."""

import os
import unittest
from pathlib import Path

from enhanced import replace_avatar as replacement
from enhanced import runtime_sync as sync

FOLDER = Path(__file__).resolve().parent / "runtime"


class RuntimePluginsTest(unittest.TestCase):
    @unittest.skipIf(os.environ.get("VRC2GTAV_ENHANCED_ASI_DIR"), "the plugins are taken from the folder this machine names")
    def test_the_builder_takes_the_plugins_from_the_folder_committed_with_the_code(self):
        self.assertEqual(replacement.PLUGIN_DIR.resolve(), FOLDER.resolve())

    def test_both_plugins_are_there_and_are_windows_libraries(self):
        for name in sync.PLUGINS:
            data = (FOLDER / name).read_bytes()
            self.assertGreater(len(data), 100_000, name)
            self.assertEqual(data[:2], b"MZ", name)  # a DLL, not an error page or an empty file
            header_offset = int.from_bytes(data[0x3C:0x40], "little")
            self.assertEqual(data[header_offset:header_offset + 4], b"PE\0\0", name)

    def test_the_script_that_refreshes_them_runs_the_checked_update_and_the_build_scripts_stamp_what_they_build(self):
        script = (FOLDER / "update_plugins.bat").read_text("ascii")
        self.assertIn("plugin_manifest.py", script)
        self.assertIn(" update", script)
        for name, relative in sync.PLUGIN_BUILDERS.items():
            build = (FOLDER.parent / relative.split("\\", 1)[1].replace("\\", "/")).read_text("ascii", errors="replace")
            self.assertIn("plugin_manifest.py", build, name)
            self.assertIn(" stamp ", build, name)

    def test_each_plugin_has_its_build_script(self):
        enhanced = FOLDER.parent
        for name, relative in sync.PLUGIN_BUILDERS.items():
            self.assertTrue((enhanced / relative.split("\\", 1)[1].replace("\\", "/")).is_file(), name)


if __name__ == "__main__":
    unittest.main()
