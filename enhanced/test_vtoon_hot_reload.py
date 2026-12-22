"""Source checks for the in-game reload hotkey of the Enhanced trace ASI, which cannot run in the unit tests."""
from pathlib import Path
import unittest

ASI = Path(__file__).resolve().parent / "vtoon" / "vtoon_asi.cpp"


class HotReloadTest(unittest.TestCase):
    def test_reload_hotkey_rereads_the_trace_ini_and_writes_the_log(self):
        text = ASI.read_text(encoding="utf-8")
        self.assertIn("VK_F10", text)
        self.assertIn("vtoon_gen9::Opacity::Load(paths->ini)", text)
        self.assertIn("VToonTrace_reload.log", text)
        # a worker thread polls the key: the diagnostics loop ends after five minutes, the hotkey must not
        self.assertIn("CreateThread(nullptr, 0, HotReloadLoop", text)


if __name__ == "__main__":
    unittest.main()
