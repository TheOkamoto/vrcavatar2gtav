"""The cases of the mutation check (`mutation_cases.py`) match the code they break, and the check tells a protection the tests notice from one they do not."""

import contextlib
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from enhanced import mutation_check
from enhanced import mutation_cases

REPO = Path(__file__).resolve().parents[1]


class CasesMatchTheCodeTest(unittest.TestCase):
    def test_every_case_breaks_the_code_in_exactly_one_place(self):
        for case in mutation_cases.CASES:
            with self.subTest(case=case.english):
                text = (REPO / case.path).read_text("utf-8")
                self.assertEqual(text.count(case.old), 1, "the protection was rewritten: rewrite its case in enhanced/mutation_cases.py")
                self.assertNotEqual(case.old, case.new)

    def test_names_are_told_apart_and_some_cases_are_critical(self):
        names = [case.english for case in mutation_cases.CASES]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len({case.portuguese for case in mutation_cases.CASES}), len(names))
        critical = [case for case in mutation_cases.CASES if case.critical]
        self.assertTrue(0 < len(critical) < len(names))

    def test_the_tests_that_run_are_the_ones_that_talk_about_the_code_and_not_this_one(self):
        modules = mutation_check.related_modules()
        self.assertIn("enhanced.test_runtime_interruptions", modules)
        self.assertIn("enhanced.test_runtime_audit59b", modules)
        self.assertNotIn("enhanced.test_mutation_cases", modules)  # it would notice every mutation by itself


class NoRecursionTest(unittest.TestCase):
    """The first version of the check started itself again from the tests its workers ran: hundreds of processes and 22 GB of memory in a minute."""

    def test_the_tests_worker_runs_have_the_mutations_switched_off_and_say_they_run_inside_the_check(self):
        seen = {}

        def capture(command, **keywords):
            seen.update(keywords["env"])
            return type("Done", (), {"returncode": 0, "stderr": ""})()

        with patch.object(mutation_check.subprocess, "run", capture):
            mutation_check.run_tests(REPO, ["enhanced.test_mutation_cases"])
        self.assertEqual(seen["VRC2GTAV_MUTATIONS"], "off")
        self.assertEqual(seen["VRC2GTAV_MUTATIONS_RUNNING"], "1")

    def test_check_started_from_inside_check_is_refused_before_the_copying_anything(self):
        with patch.dict("os.environ", {"VRC2GTAV_MUTATIONS_RUNNING": "1"}), patch.object(mutation_check.shutil, "copytree", side_effect=AssertionError("copied")):
            fine, summary, wrong = mutation_check.check("full", "en")
        self.assertFalse(fine)
        self.assertIn("already running", summary)

    def test_the_layer_of_the_suite_does_not_run_the_check_when_this_is_turned_off(self):
        import test_suite_enhanced_layer as layer
        self.assertEqual(layer.mutation_mode({"VRC2GTAV_MUTATIONS": "off", "VRC2GTAV_RUN_COUNT": "6", "VRC2GTAV_RUN_INDEX": "0"}), "off")


class RunnerTest(unittest.TestCase):
    """The check on a project of its own: a thing, a test that covers one of its protections, one it forgot, and a neutral control."""

    def fake_project(self, test_text=None):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        fake = Path(folder.name)
        (fake / "enhanced").mkdir()
        (fake / "enhanced" / "__init__.py").write_text("")
        (fake / "enhanced" / "thing.py").write_text("def covered():\n    return 1\n\n\ndef forgotten():\n    return 3\n", encoding="utf8")
        (fake / "enhanced" / "test_thing.py").write_text(
            test_text or "import unittest\nfrom enhanced import thing  # about replace_avatar\n\n\nclass ThingTest(unittest.TestCase):\n"
                         "    def test_covered(self):\n        self.assertEqual(thing.covered(), 1)\n", encoding="utf8")
        return fake

    def run_check(self, fake, cases, control=None, workers=2):
        control = control or mutation_cases.Case("control", "controle", "enhanced/thing.py", "def covered():", "def covered( ):", False)
        with patch.object(mutation_check, "ROOT", fake), patch.object(mutation_check, "CASES", cases), patch.object(mutation_check, "CONTROL", control), \
                patch.object(mutation_check, "DIRECTORIES", ("enhanced",)), contextlib.redirect_stdout(StringIO()):
            return mutation_check.check("full", "en", workers=workers)

    def test_protection_the_tests_notice_is_told_from_one_they_do_not(self):
        cases = [mutation_cases.Case("covered", "coberto", "enhanced/thing.py", "return 1", "return 2", True),
                 mutation_cases.Case("forgotten", "esquecido", "enhanced/thing.py", "return 3", "return 4", True),
                 mutation_cases.Case("moved", "movido", "enhanced/thing.py", "return 99", "return 98", True)]
        fine, summary, wrong = self.run_check(self.fake_project(), cases)
        self.assertFalse(fine)
        self.assertEqual(sorted(wrong), ["[PROBLEM] forgotten", "[SCRIPT] moved"])
        self.assertIn("2 protections covered, 1 without a test, 1 cases", summary)  # the covered one and the neutral control
        self.assertEqual(summary.count("0 runs"), 1)

    def test_neutral_change_that_test_notices_means_the_tests_read_the_text(self):
        reading = ("import unittest\nfrom pathlib import Path\n# about replace_avatar\n\n\nclass ThingTest(unittest.TestCase):\n    def test_text(self):\n"
                   "        self.assertIn('def covered():', (Path(__file__).parent / 'thing.py').read_text())\n")
        cases = [mutation_cases.Case("covered", "coberto", "enhanced/thing.py", "return 1", "return 2", True)]
        fine, summary, wrong = self.run_check(self.fake_project(reading), cases)
        self.assertFalse(fine)
        self.assertEqual(sorted(wrong), ["[PROBLEM] control", "[PROBLEM] covered"])  # the test reads text: it noticed the neutral change and missed the real one

    def test_mutation_that_makes_the_code_not_import_is_the_run_failing_not_protection_noticing_item(self):
        cases = [mutation_cases.Case("broken", "quebrado", "enhanced/thing.py", "return 1", "return (", True)]
        fine, summary, wrong = self.run_check(self.fake_project(), cases)
        self.assertFalse(fine)
        self.assertIn("[INFRA] broken", wrong)

    def test_worker_that_dies_does_not_make_the_check_look_finished(self):
        cases = [mutation_cases.Case("covered", "coberto", "enhanced/thing.py", "return 1", "return 2", True)]
        with patch.object(mutation_check, "judge", side_effect=OSError("disk full")):
            fine, summary, wrong = self.run_check(self.fake_project(), cases, workers=1)
        self.assertFalse(fine)
        self.assertEqual(sum(line.startswith("[INFRA]") for line in wrong), 2)  # the case and the control: both failed by themselves

    def test_no_case_to_run_is_failure_and_not_green(self):
        fine, summary, wrong = self.run_check(self.fake_project(), [])
        self.assertFalse(fine)
        self.assertEqual(wrong, ["no cases"])

    def test_the_tests_that_do_not_pass_before_the_mutations_stop_the_check(self):
        fake = self.fake_project("import unittest\n# replace_avatar\n\n\nclass ThingTest(unittest.TestCase):\n    def test_broken(self):\n        self.fail('already broken')\n")
        cases = [mutation_cases.Case("covered", "coberto", "enhanced/thing.py", "return 1", "return 2", True)]
        fine, summary, wrong = self.run_check(fake, cases, workers=1)
        self.assertFalse(fine)
        self.assertIn("do not pass before", summary)

    def test_the_first_test_that_noticed_is_told(self):
        printed = StringIO()
        cases = [mutation_cases.Case("covered", "coberto", "enhanced/thing.py", "return 1", "return 2", True)]
        fake = self.fake_project()
        control = mutation_cases.Case("control", "controle", "enhanced/thing.py", "def covered():", "def covered( ):", False)
        with patch.object(mutation_check, "ROOT", fake), patch.object(mutation_check, "CASES", cases), patch.object(mutation_check, "CONTROL", control), \
                patch.object(mutation_check, "DIRECTORIES", ("enhanced",)), contextlib.redirect_stdout(printed):
            mutation_check.check("full", "en", workers=1)
        self.assertIn("covered  -> test_covered", printed.getvalue())


if __name__ == "__main__":
    unittest.main()
