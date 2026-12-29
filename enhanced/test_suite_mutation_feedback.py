"""The mutation step of the suite must show life (29/12/2026: the bar sat at 99% and nothing moved for the whole minutes of the full mutation check)."""

from pathlib import Path
import re
import sys
import unittest

REPO = Path(__file__).resolve().parent.parent
TOOLS = REPO / "scripts" / "common_tools"
sys.path.insert(0, str(TOOLS))
import terminal_progress  # noqa: E402
import test_suite_enhanced_layer as layer  # noqa: E402

LAYER_TEXT = (TOOLS / "test_suite_enhanced_layer.py").read_text(encoding="utf-8")


class FakeBar:
    def __init__(self):
        self.lines = []

    def update(self, line):
        self.lines.append(line)
        return True


class MutationFeedbackTest(unittest.TestCase):
    def test_the_mutation_check_has_the_finest_share_of_the_bar(self):
        self.assertEqual(layer.GUARD_STEPS, 100)
        self.assertGreater(layer.GUARD_STEPS, layer.UNIT_STEPS)

    def test_the_heartbeat_says_how_far_the_check_is_and_how_long_the_run_is(self):
        self.assertEqual(layer.heartbeat_text(37, 320, 245), "      mutations: still running, 37/320 cases done, 4 min 05 s")
        self.assertIn("starting", layer.heartbeat_text(0, 0, 12))

    def test_the_guard_prints_the_heartbeat_from_its_own_thread_and_stops_that_thread(self):
        text = re.sub(r"\s+", " ", LAYER_TEXT)
        self.assertIn("while not stop_beat.wait(HEARTBEAT_SECONDS):", text)
        self.assertIn("print(heartbeat_text(progress[\"done\"], progress[\"total\"], time.monotonic() - started), flush=True)", text)
        self.assertIn("finally: stop_beat.set()", text)

    def test_the_suite_shows_each_case_of_the_mutation_check_when_the_case_ends(self):
        text = re.sub(r"\s+", " ", LAYER_TEXT)
        self.assertIn('print(f" {line.strip()}", flush=True) # the same line the check prints', text.replace("      ", " "))
        found = layer.PROGRESS_OF_MUTATIONS.match("[ 3/27] [OK]       o teste percebeu  -> test_x")
        self.assertIsNotNone(found)
        self.assertEqual((found.group(1), found.group(2)), ("3", "27"))

    def test_the_bar_does_not_sit_at_the_end_when_the_run_is_longer_than_the_last_one(self):
        bar, saved = FakeBar(), terminal_progress._active
        try:
            terminal_progress._active = bar
            terminal_progress.expect_steps(10)
            for _ in range(60):
                terminal_progress.step()
        finally:
            terminal_progress._active = saved
            terminal_progress.expect_steps(0)
        last = float(re.search(r"pct=([0-9.]+)", bar.lines[-1]).group(1))
        self.assertLess(last, 99.0)


if __name__ == "__main__":
    unittest.main()
