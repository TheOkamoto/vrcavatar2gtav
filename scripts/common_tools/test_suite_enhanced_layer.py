"""
test_suite_enhanced_layer.py
============================
Layer of the validation suite that runs the unit tests of the Enhanced edition (`enhanced/test_*.py`) when the checkout has them.

The Legacy checkout has no `enhanced/` folder (and neither has the copy of the toolchain installed in Unity): there the layer reports that it
has nothing to run and passes. Where the folder exists the tests run in a child process, so the suite keeps its own modules, environment and
working folder; a machine without Pillow skips the test modules that need it (they raise SkipTest on import) instead of failing.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

try:
    from test_suite_core_layer import print_status_result
except ImportError:
    from common_tools.test_suite_core_layer import print_status_result

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent if SCRIPT_DIR.name == "_deploy_tools" else SCRIPT_DIR.parent.parent
SUITE_LABEL = "Enhanced edition unit tests"
FAILURE_LINES_SHOWN = 12


def enhanced_tests_folder(project_root: Path = PROJECT_ROOT) -> Path:
    return Path(project_root) / "enhanced"


def run_enhanced_unit_tests(project_root: Path = PROJECT_ROOT):
    """Run `python -m unittest discover` on enhanced/ from the project root; returns (passed, summary line, failure lines)."""
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    completed = subprocess.run(
        [sys.executable, "-X", "utf8", "-B", "-m", "unittest", "discover", "-s", "enhanced", "-p", "test_*.py"],
        cwd=str(project_root), capture_output=True, text=True, errors="replace", env=environment,
    )
    report = completed.stderr.strip().splitlines()
    summary = next((line for line in reversed(report) if line.startswith(("OK", "FAILED"))), "")
    ran = next((line for line in reversed(report) if line.startswith("Ran ")), "no result")
    failures = [line for line in report if re.match(r"^(ERROR|FAIL): ", line)]
    return completed.returncode == 0, f"{ran}; {summary}".strip("; "), failures


def test_enhanced_unit_tests() -> bool:
    """Layer entry point: the unit tests of enhanced/ pass (or there are none in this checkout)."""
    folder = enhanced_tests_folder()
    if not folder.is_dir() or not any(folder.glob("test_*.py")):
        return print_status_result(SUITE_LABEL, True, "no enhanced/ folder in this checkout: nothing to run")
    passed, summary, failures = run_enhanced_unit_tests()
    for line in failures[:FAILURE_LINES_SHOWN]:
        print(f"      {line}")
    if len(failures) > FAILURE_LINES_SHOWN:
        print(f"      ... and {len(failures) - FAILURE_LINES_SHOWN} more")
    return print_status_result(SUITE_LABEL, passed, summary)
