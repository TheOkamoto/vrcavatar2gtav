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
FAILURE_LINES_SHOWN = 24
TEST_TIMEOUT_SECONDS = 1800  # a test that hangs must not hang the whole suite


def enhanced_tests_folder(project_root: Path = PROJECT_ROOT) -> Path:
    return Path(project_root) / "enhanced"


def failure_details(report):
    """['ERROR: name', 'ValueError: why', ...]: the header of every failing test and the last line of its traceback (the cause)."""
    text = "\n".join(report)
    summary = re.search(r"(?m)^-{20,}\nRan \d+ test", text)  # the unittest footer is not part of the last failure
    details, blocks = [], re.split(r"(?m)^=+$", text[:summary.start()] if summary else text)
    for block in blocks:
        lines = [line for line in block.strip().splitlines() if line.strip()]
        if lines and re.match(r"^(ERROR|FAIL): ", lines[0]):
            details.append(lines[0])
            details.append("  " + lines[-1].strip())
    return details


def run_enhanced_unit_tests(project_root: Path = PROJECT_ROOT, timeout: int = TEST_TIMEOUT_SECONDS):
    """Run `python -m unittest discover` on enhanced/ from the project root; returns (passed, summary line, failure lines)."""
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    try:
        completed = subprocess.run(
            [sys.executable, "-X", "utf8", "-B", "-m", "unittest", "discover", "-s", "enhanced", "-p", "test_*.py"],
            cwd=str(project_root), capture_output=True, text=True, errors="replace", env=environment, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return False, f"no result after {timeout} s (a test is stuck)", []
    report = completed.stderr.strip().splitlines()
    summary = next((line for line in reversed(report) if line.startswith(("OK", "FAILED"))), "")
    ran = next((line for line in reversed(report) if line.startswith("Ran ")), "")
    if not ran:  # the run did not get to the end (an import that fails, a crash): say why instead of "no result"
        return False, "the tests did not run: " + (report[-1] if report else f"exit code {completed.returncode}"), report[-6:]
    if re.fullmatch(r"Ran 0 tests? in .*", ran):  # a folder of empty test files is not a folder of passing tests
        return False, "the test files hold no tests (Ran 0 tests)", []
    return completed.returncode == 0, f"{ran}; {summary}".strip("; "), failure_details(report)


def test_enhanced_unit_tests() -> bool:
    """Layer entry point: the unit tests of enhanced/ pass (or there are none in this checkout)."""
    folder = enhanced_tests_folder()
    if not folder.is_dir():
        return print_status_result(SUITE_LABEL, True, "no enhanced/ folder in this checkout: nothing to run")
    if not any(folder.glob("test_*.py")):
        return print_status_result(SUITE_LABEL, False, "enhanced/ has no test_*.py: the tests of the edition are missing")
    passed, summary, failures = run_enhanced_unit_tests()
    for line in failures[:FAILURE_LINES_SHOWN]:
        print(f"      {line}")
    if len(failures) > FAILURE_LINES_SHOWN:
        print(f"      ... and {len(failures) - FAILURE_LINES_SHOWN} more")
    return print_status_result(SUITE_LABEL, passed, summary)
