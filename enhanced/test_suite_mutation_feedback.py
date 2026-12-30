"""The mutation step of the suite must show life (29/12/2026: the bar sat at 99% and nothing moved for the whole minutes of the full mutation check)."""

import os
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parent.parent
TOOLS = REPO / "scripts" / "common_tools"
sys.path.insert(0, str(TOOLS))
import terminal_progress  # noqa: E402
import test_suite_enhanced_layer as layer  # noqa: E402

sys.path.insert(0, str(REPO))
from enhanced import mutation_check  # noqa: E402

WORKFLOW = REPO / ".github" / "workflows" / "ci-release.yml"

LAYER_TEXT = (TOOLS / "test_suite_enhanced_layer.py").read_text(encoding="utf-8")


class FakeBar:
    def __init__(self):
        self.lines = []

    def update(self, line):
        self.lines.append(line)
        return True


class MutationFeedbackTest(unittest.TestCase):
    def test_the_mutation_check_has_the_finest_share_of_the_bar(self):
        self.assertEqual(layer.GUARD_STEPS, 500)
        self.assertGreater(layer.GUARD_STEPS, layer.UNIT_STEPS)

    def test_the_heartbeat_says_how_far_the_check_is_and_how_long_the_run_is(self):
        self.assertEqual(layer.heartbeat_text(37, 320, 245), "      mutations: still running, 37/320 cases done, 4 min 05 s")
        self.assertIn("starting", layer.heartbeat_text(0, 0, 12))

    def test_the_guard_prints_the_heartbeat_from_its_own_thread_and_stops_that_thread(self):
        text = re.sub(r"\s+", " ", LAYER_TEXT)
        self.assertIn("while not stop_beat.wait(HEARTBEAT_SECONDS):", text)
        self.assertIn("print(heartbeat_text(progress[\"done\"], progress[\"total\"], time.monotonic() - started), flush=True)", text)
        self.assertIn("finally: stop_beat.set() beat.join()", text)
        self.assertIn("print_lock = threading.Lock()", text)

    def test_the_suite_shows_each_case_of_the_mutation_check_when_the_case_ends(self):
        text = re.sub(r"\s+", " ", LAYER_TEXT)
        self.assertIn('print(f" {line.strip()}", flush=True) # the same line the check prints', text.replace("      ", " "))
        found = layer.PROGRESS_OF_MUTATIONS.match("[ 3/27] [OK]       o teste percebeu  -> test_x")
        self.assertIsNotNone(found)
        self.assertEqual((found.group(1), found.group(2)), ("3", "27"))

    def test_old_copies_of_the_mutation_check_are_cleared_and_recent_ones_stay(self):
        import os
        import tempfile
        import time

        sys.path.insert(0, str(REPO / "enhanced"))
        import mutation_check

        with tempfile.TemporaryDirectory() as fake_temp:
            saved = tempfile.tempdir
            tempfile.tempdir = fake_temp
            try:
                old = Path(fake_temp) / "vrc2gtav_mutations_old"
                recent = Path(fake_temp) / "vrc2gtav_mutations_recent"
                alive = Path(fake_temp) / "vrc2gtav_mutations_alive"
                other = Path(fake_temp) / "someone_elses_folder"
                for folder in (old, recent, alive, other):
                    folder.mkdir()
                long_ago = time.time() - 7 * 3600
                os.utime(old, (long_ago, long_ago))
                os.utime(other, (long_ago, long_ago))
                near_the_limit = time.time() - 3.5 * 3600  # past the limit of the suite (3 hours): the copies of a run that took longer by hand are still not touched
                os.utime(alive, (near_the_limit, near_the_limit))
                mutation_check.clear_old_copies()
                self.assertFalse(old.exists())
                self.assertTrue(recent.exists())  # a run that is still alive
                self.assertTrue(alive.exists())
                self.assertTrue(other.exists())  # only the folders of this tool
            finally:
                tempfile.tempdir = saved

    def test_the_clean_up_of_old_copies_runs_in_main_and_never_in_check(self):
        text = (REPO / "enhanced" / "mutation_check.py").read_text(encoding="utf-8")
        check_part = text[text.index("def check("):text.index("def main(")]
        main_part = text[text.index("def main("):]
        self.assertIn("clear_old_copies()", main_part)
        self.assertIn('if not os.environ.get("VRC2GTAV_MUTATIONS_RUNNING"):', main_part)  # a nested run started by a test of a worker never cleans
        self.assertNotIn("clear_old_copies()", check_part)  # check() is also called inside the workers: it would find the live copies of its parent

    def test_the_mutation_check_has_its_own_longer_time_limit(self):
        self.assertEqual(layer.MUTATION_TIMEOUT_SECONDS, 10800)
        self.assertGreater(layer.MUTATION_TIMEOUT_SECONDS, layer.TEST_TIMEOUT_SECONDS)
        self.assertIn("timeout: int = MUTATION_TIMEOUT_SECONDS", LAYER_TEXT)

    def test_github_runner_works_with_every_core(self):
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}), patch.object(mutation_check.os, "cpu_count", return_value=4):
            self.assertEqual(mutation_check.default_workers(), 4)
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}), patch.object(mutation_check.os, "cpu_count", return_value=None):
            self.assertEqual(mutation_check.default_workers(), 4)  # a runner that does not say its cores counts as four

    def test_machine_somebody_works_at_keeps_two_cores_free(self):
        with patch.dict(os.environ):
            os.environ.pop("GITHUB_ACTIONS", None)
            with patch.object(mutation_check.os, "cpu_count", return_value=16):
                self.assertEqual(mutation_check.default_workers(), 14)
            with patch.object(mutation_check.os, "cpu_count", return_value=2):
                self.assertEqual(mutation_check.default_workers(), 2)  # never under two
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "false"}), patch.object(mutation_check.os, "cpu_count", return_value=8):
            self.assertEqual(mutation_check.default_workers(), 6)

    def test_check_asks_for_the_default_workers_when_none_is_given(self):
        text = (REPO / "enhanced" / "mutation_check.py").read_text(encoding="utf-8")
        self.assertEqual(text.count("workers = max(1, min(workers or default_workers(), 12, len(cases) + 1))"), 1)  # a count: a failed assertIn would print the whole file

    def test_copies_are_kept_for_twice_the_limit_of_the_mutation_check(self):
        self.assertGreaterEqual(mutation_check.clear_old_copies.__defaults__[0], 2 * layer.MUTATION_TIMEOUT_SECONDS)

    @unittest.skipIf(os.environ.get("VRC2GTAV_MUTATIONS_RUNNING") == "1" and not WORKFLOW.is_file(), "the copies of the mutation check do not carry the workflow")
    def test_validation_job_of_the_workflow_has_explicit_limit_above_the_mutation_one(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        job = text[text.index("  validate:"):text.index("  release:")]
        found = re.search(r"^    timeout-minutes: (\d+)$", job, re.MULTILINE)
        self.assertIsNotNone(found)
        minutes = int(found.group(1))
        self.assertGreaterEqual(minutes * 60, layer.MUTATION_TIMEOUT_SECONDS + 600)  # the inner limit speaks first, with a clear message, and the other layers fit after it
        self.assertLessEqual(minutes, 360)  # GitHub allows no more than six hours

    def test_the_progress_label_of_the_deploy_test_stays_out_of_the_bar_of_the_suite(self):
        share = (TOOLS / "test_suite_rpf7_share_layer.py").read_text(encoding="utf-8")
        self.assertEqual(share.count("restore_vanilla_helper.repack_and_deploy_built_peds("), 1)  # only inside the quiet wrapper
        self.assertIn("with contextlib.redirect_stdout(io.StringIO()):", share)
        self.assertEqual(share.count("_quiet_repack("), 5)

    def test_the_bar_does_not_sit_at_the_end_when_the_run_is_longer_than_the_last_one(self):
        bar, saved, saved_runs = FakeBar(), terminal_progress._active, terminal_progress._overall
        try:
            terminal_progress._active = bar
            terminal_progress._overall = (0, 1)  # a single run: other tests may have left another position
            terminal_progress.expect_steps(10)
            for _ in range(60):
                terminal_progress.step()
        finally:
            terminal_progress._active = saved
            terminal_progress._overall = saved_runs
            terminal_progress.expect_steps(0)
        percents = [float(re.search(r"pct=([0-9.]+)", line).group(1)) for line in bar.lines]
        self.assertLess(percents[-1], 99.0)
        self.assertTrue(all(later > earlier for earlier, later in zip(percents[10:], percents[11:])), "the bar must keep moving with every step, never freeze at a fixed share")


if __name__ == "__main__":
    unittest.main()
