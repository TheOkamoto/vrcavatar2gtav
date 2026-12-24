"""The progress bars of the new checks: the bar of the suite moves tenth by tenth while the unit tests and the mutation check run, and the windows of
`run_tests.py` and `mutation_check.py` move theirs as the tests and the mutations finish."""

import contextlib
import re
import sys
import tempfile
import time
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from enhanced import mutation_check
from enhanced import replace_avatar  # noqa: F401  (puts scripts/common_tools on sys.path)
from enhanced import run_tests
import test_suite_enhanced_layer as layer


class Recorder:
    """Stands in for `terminal_progress`: what the bars were told."""

    def __init__(self):
        self.steps, self.fed = 0, []

    def step(self):
        self.steps += 1

    def feed(self, line):
        self.fed.append(line)

    def progress_bar(self, label, stream_children=True):
        return contextlib.nullcontext()


class StepsTest(unittest.TestCase):
    def setUp(self):
        self.recorder = Recorder()
        patcher = patch.dict(sys.modules, {"terminal_progress": self.recorder})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_check_moves_the_bar_by_tenths_and_never_goes_back(self):
        steps = layer.Steps(10)
        steps.reach(0.35)
        self.assertEqual(self.recorder.steps, 3)
        steps.reach(0.2)
        self.assertEqual(self.recorder.steps, 3)
        steps.reach(2.0)
        self.assertEqual(self.recorder.steps, 10)

    def test_the_rest_is_taken_at_the_end_thus_the_total_of_the_run_does_not_depend_on_what_ran(self):
        for fraction in (0.0, 0.5, 1.0):
            self.recorder.steps = 0
            steps = layer.Steps(10)
            steps.reach(fraction)
            steps.finish()
            self.assertEqual(self.recorder.steps, 10)


class StreamingTest(unittest.TestCase):
    def test_every_line_is_handed_over_as_the_line_comes_and_the_error_output_is_in_the_lines(self):
        heard = []
        code, lines = layer.run_streaming([sys.executable, "-c", "import sys; print('one', flush=True); print('two', file=sys.stderr, flush=True)"], None,
                                          None, 30, heard.append)
        self.assertEqual((code, sorted(lines), sorted(heard)), (0, ["one", "two"], ["one", "two"]))

    def test_command_that_runs_out_of_time_is_killed_and_says_what_happened(self):
        code, lines = layer.run_streaming([sys.executable, "-c", "import time; print('before', flush=True); time.sleep(60)"], None, None, 1.5, lambda line: None)
        self.assertIsNone(code)
        self.assertEqual(lines, ["before"])


class KillTreeTest(unittest.TestCase):
    def test_a_command_that_runs_out_of_time_takes_what_it_started_with_it(self):
        """Codex 60 (22): only the process was killed and its children kept running (the workers of a mutation check, say)."""
        code = ("import subprocess, sys, time\nchild = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                "print(child.pid, flush=True)\ntime.sleep(60)\n")
        result, lines = layer.run_streaming([sys.executable, "-c", code], None, None, 3, lambda line: None)
        self.assertIsNone(result)
        child = int(lines[0])
        for _attempt in range(20):
            if not replace_avatar.process_alive(child):
                break
            time.sleep(0.25)
        self.assertFalse(replace_avatar.process_alive(child))


class SuiteLayerTest(unittest.TestCase):
    def fake_project(self, tests, with_check=""):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / "enhanced").mkdir()
        (root / "enhanced" / "__init__.py").write_text("")
        body = "".join(f"    def test_number_{index}(self):\n        self.assertTrue(True)\n" for index in range(tests))
        (root / "enhanced" / "test_tiny.py").write_text(f"import unittest\n\n\nclass TinyTest(unittest.TestCase):\n{body}", encoding="utf8")
        if with_check:
            (root / "enhanced" / "mutation_check.py").write_text(with_check, encoding="utf8")
        return root

    def test_the_unit_tests_tell_how_far_they_are_against_the_last_run_and_leave_the_count_for_the_next(self):
        root = self.fake_project(8)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        heard = []

        class Steps:
            def reach(self, fraction):
                heard.append(round(fraction, 2))

        with patch.object(layer.tempfile, "gettempdir", lambda: folder.name):
            (Path(folder.name) / "vrc2gtav_enhanced_tests_count.txt").write_text("16")  # the last run had twice as many
            passed, summary, failures = layer.run_enhanced_unit_tests(root, steps=Steps())
            self.assertTrue(passed, summary)
            self.assertEqual(heard, [round(index / 16, 2) for index in range(1, 9)])
            self.assertEqual((Path(folder.name) / "vrc2gtav_enhanced_tests_count.txt").read_text(), "8")

    def test_the_mutation_check_moves_the_bar_with_the_mutations_that_finish_and_the_summary_comes_back(self):
        check = ("import sys\nprint(' [ 1/4] [OK]       one')\nprint(' [ 2/4] [OK]       two')\nprint(' [ 3/4] [PROBLEM]  three  -> NO test noticed it')\n"
                 "print(' [ 4/4] [OK]       four')\nprint('\\n RESULT: 3 protections covered, 1 without a test, 0 cases (1 s)')\nsys.exit(1)\n")
        root = self.fake_project(1, check)
        heard = []

        class Steps:
            def reach(self, fraction):
                heard.append(fraction)

        passed, summary, wrong = layer.run_mutation_guard("reduced", root, steps=Steps())
        self.assertFalse(passed)
        self.assertEqual(heard, [0.25, 0.5, 0.75, 1.0])
        self.assertIn("RESULT: 3 protections covered", summary)
        self.assertEqual(wrong, ["[PROBLEM]  three  -> NO test noticed it"])

    def test_the_layer_takes_the_same_number_of_steps_whether_the_mutations_run_or_not(self):
        taken = []
        for mode in ("off", "reduced"):
            recorder = Recorder()
            root = self.fake_project(2, "print(' [ 1/1] [OK]       one')\nprint(' RESULT: 1 protections covered, 0 without a test, 0 cases (1 s)')\n")
            with patch.dict(sys.modules, {"terminal_progress": recorder}), patch.object(layer, "PROJECT_ROOT", root), patch.object(layer, "mutation_mode", lambda chosen=mode: chosen), \
                    patch.object(layer, "enhanced_tests_folder", lambda project_root=root: Path(project_root) / "enhanced"), contextlib.redirect_stdout(StringIO()), \
                    patch.object(layer, "run_enhanced_unit_tests", lambda steps=None, **extra: (True, "Ran 2 tests", [])), \
                    patch.object(layer, "run_mutation_guard", lambda mode, **extra: (True, "RESULT: nothing was run here", [])), \
                    patch.object(layer, "print_status_result", lambda label, fine, detail="": fine):
                layer.test_enhanced_unit_tests()
            taken.append(recorder.steps)
        self.assertEqual(taken[0], taken[1])
        self.assertEqual(taken[0], layer.UNIT_STEPS + layer.GUARD_STEPS)


class WindowsTest(unittest.TestCase):
    def test_the_window_of_the_tests_speaks_portuguese_and_moves_its_bar_as_each_test_finishes(self):
        class Fine(unittest.TestCase):
            def test_first_thing(self):
                self.assertTrue(True)

            def test_second_thing(self):
                self.assertTrue(True)

            def test_third_thing(self):
                self.assertTrue(True)

        recorder, printed = Recorder(), StringIO()
        with patch.object(run_tests, "terminal_progress", recorder), patch.object(run_tests, "load", lambda modules: unittest.defaultTestLoader.loadTestsFromTestCase(Fine)), \
                contextlib.redirect_stdout(printed):
            code = run_tests.main(["x"])
        text = printed.getvalue()
        self.assertEqual(code, 0)
        self.assertEqual(len(recorder.fed), 3 + 1)  # the three tests, then the end
        self.assertEqual(recorder.fed[-1], "[PROGRESS pct=100.0]")
        self.assertEqual(sorted(float(re.search(r"=([\d.]+)", line).group(1)) for line in recorder.fed[:-1]), [33.3, 66.7, 99.5])
        self.assertRegex(text, r"\[  1/3\] OK +Fine › first thing")
        self.assertIn("RESULTADO: 3 testes", text)
        self.assertIn("TUDO CERTO.", text)
        self.assertNotIn("ResourceWarning", text)

    def test_test_that_breaks_is_told_in_portuguese_with_its_cause(self):
        class Broken(unittest.TestCase):
            def test_this_one_fails(self):
                self.assertEqual(1, 2)

        printed = StringIO()
        with patch.object(run_tests, "load", lambda modules: unittest.defaultTestLoader.loadTestsFromTestCase(Broken)), contextlib.redirect_stdout(printed):
            code = run_tests.main(["x"])
        self.assertEqual(code, 1)
        self.assertRegex(printed.getvalue(), r"FALHOU +Broken › this one fails")
        self.assertIn("AssertionError: 1 != 2", printed.getvalue())
        self.assertIn("TEM TESTE QUEBRADO.", printed.getvalue())

    def test_the_window_of_the_mutations_moves_its_bar_with_every_one_that_finishes(self):
        recorder = Recorder()
        outcomes = []
        with patch.object(mutation_check, "terminal_progress", recorder):
            mutation_check.report(10)
            mutation_check.report(100)
        self.assertEqual(recorder.fed, ["[PROGRESS pct=10.0]", "[PROGRESS pct=100.0]"])
        self.assertEqual(outcomes, [])


if __name__ == "__main__":
    unittest.main()
