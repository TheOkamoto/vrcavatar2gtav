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
import tempfile
import threading
import time
from pathlib import Path

try:
    import test_suite_core_layer as core_layer
    from test_suite_core_layer import print_status_result
except ImportError:
    from common_tools import test_suite_core_layer as core_layer
    from common_tools.test_suite_core_layer import print_status_result

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent if SCRIPT_DIR.name == "_deploy_tools" else SCRIPT_DIR.parent.parent
SUITE_LABEL = "Enhanced edition unit tests"
FAILURE_LINES_SHOWN = 24
TEST_TIMEOUT_SECONDS = 1800  # a test that hangs must not hang the whole suite
MUTATION_TIMEOUT_SECONDS = 10800  # the full mutation check breaks about 460 protections one at a time in copies (about 44 minutes with the machine free; the reduced one of the CI took 50 with two workers and grows about 10 minutes a push): it has its own limit, 3 hours
MUTATION_MODES = ("off", "reduced", "full")
UNIT_STEPS = 10   # the bar of the suite moves when a step finishes: the unit tests are cut into ten, whatever their number
GUARD_STEPS = 500  # the mutation check is the longest part of a full run (about 44 minutes): its share of the bar is cut finer so that the bar visibly moves with it
HEARTBEAT_SECONDS = 20  # while the mutation check runs the suite says that it is alive and how far it is, even when no case ends in that time
STATUS_END = re.compile(r"\.\.\. (ok|FAIL|ERROR|skipped\b.*|expected failure|unexpected success)$")
PROGRESS_OF_MUTATIONS = re.compile(r"^\[ *(\d+)/(\d+)\] ")
GUESS_OF_TESTS = 650


class Steps:
    """Takes the steps of a long check one by one, as it goes (`reach(fraction)`), and the rest at its end (`finish()`): the suite's bar moves
    (`terminal_progress.step`) and the total of steps of a run does not depend on how many tests or mutations ran."""

    def __init__(self, total):
        self.total, self.taken = total, 0

    def reach(self, fraction):
        self.take(int(self.total * max(0.0, min(1.0, fraction))))

    def finish(self):
        self.take(self.total)

    def take(self, target):
        try:
            import terminal_progress
        except ImportError:
            terminal_progress = None
        while self.taken < min(target, self.total):
            if terminal_progress is not None:
                terminal_progress.step()
            self.taken += 1


def run_streaming(command, cwd, environment, timeout, on_line):
    """Runs the command and hands every line of its output (the error output joined) to `on_line` as it comes. Returns (exit code, lines), the
    exit code None when it ran out of time and was killed."""
    process = subprocess.Popen(command, cwd=cwd, env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                               errors="replace", bufsize=1, start_new_session=os.name != "nt")

    def kill_tree():
        """The process and everything it started (the workers of a mutation check, the children of a test): killing only the process leaves them running."""
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
        else:
            import signal
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except OSError:
                process.kill()
        process.kill()

    expired = []
    timer = threading.Timer(timeout, lambda: (expired.append(True), kill_tree()))
    timer.start()
    lines = []
    try:
        for line in process.stdout:
            lines.append(line.rstrip("\r\n"))
            on_line(lines[-1])
        process.wait()
    finally:
        timer.cancel()
        process.stdout.close()
    return (None if expired else process.returncode), lines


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


def run_enhanced_unit_tests(project_root: Path = PROJECT_ROOT, timeout: int = TEST_TIMEOUT_SECONDS, steps: "Steps" = None):
    """Run `python -m unittest discover` on enhanced/ from the project root; returns (passed, summary line, failure lines). `steps` hears how far
    the tests are (against how many the last run had), for the bar of the suite."""
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    count_file = Path(tempfile.gettempdir()) / "vrc2gtav_enhanced_tests_count.txt"
    try:
        expected = max(1, int(count_file.read_text().strip()))
    except (OSError, ValueError):
        expected = GUESS_OF_TESTS
    finished = []

    def heard(line):
        if steps is not None and STATUS_END.search(line):
            finished.append(line)
            steps.reach(len(finished) / expected)

    code, report = run_streaming([sys.executable, "-u", "-X", "utf8", "-B", "-m", "unittest", "discover", "-v", "-s", "enhanced", "-p", "test_*.py"],
                                 str(project_root), environment, timeout, heard)
    if code is None:
        return False, f"no result after {timeout} s (a test is stuck)", []
    completed = subprocess.CompletedProcess([], code)
    summary = next((line for line in reversed(report) if line.startswith(("OK", "FAILED"))), "")
    ran = next((line for line in reversed(report) if line.startswith("Ran ")), "")
    if not ran:  # the run did not get to the end (an import that fails, a crash): say why instead of "no result"
        return False, "the tests did not run: " + (report[-1] if report else f"exit code {completed.returncode}"), report[-6:]
    if re.fullmatch(r"Ran 0 tests? in .*", ran):  # a folder of empty test files is not a folder of passing tests
        return False, "the test files hold no tests (Ran 0 tests)", []
    found = re.match(r"Ran (\d+) tests?", ran)
    if found:
        try:
            count_file.write_text(found.group(1))  # the next run's bar is measured against this one
        except OSError:
            pass
    return completed.returncode == 0, f"{ran}; {summary}".strip("; "), failure_details(report)


def mutation_mode(environment=None) -> str:
    """off | reduced | full. VRC2GTAV_MUTATIONS says. Otherwise a suite of one language checks the critical protections (321 of 417 on 30/12/2026; 50 minutes at the CI with two workers), and the run
    of every combination (tools/suite_all.bat) checks all of them once, in its first combination: the code is the same in the others."""
    environment = os.environ if environment is None else environment
    chosen = environment.get("VRC2GTAV_MUTATIONS", "").strip().lower()
    if chosen in MUTATION_MODES:
        return chosen
    if environment.get("VRC2GTAV_RUN_COUNT"):
        return "full" if environment.get("VRC2GTAV_RUN_INDEX", "0") == "0" else "off"
    return "reduced"


def heartbeat_text(done: int, total: int, seconds: float) -> str:
    """The line the suite prints now and then while the mutation check runs (it ends no case for a while at the start: it proves its own copy first)."""
    where = f"{done}/{total} cases done" if total else "starting (it proves its own copy first)"
    return f"      mutations: still running, {where}, {int(seconds // 60)} min {int(seconds % 60):02d} s"


def run_mutation_guard(mode: str, project_root: Path = PROJECT_ROOT, timeout: int = MUTATION_TIMEOUT_SECONDS, steps: "Steps" = None):
    """Breaks, one at a time and in copies, the protections the audits asked for (`enhanced/mutation_check.py`) and checks that the unit tests
    notice. Returns (passed, summary line, the lines of what is wrong)."""
    script = Path(project_root) / "enhanced" / "mutation_check.py"
    if not script.is_file():
        return True, "no mutation check in this checkout", []
    language = "pt" if getattr(core_layer, "_SUITE_LANGUAGE", None) == "pt" else "en"
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    progress = {"done": 0, "total": 0}
    print_lock = threading.Lock()  # the line of a case and the heartbeat come from two threads: one line at a time
    started = time.monotonic()

    def heard(line):
        found = PROGRESS_OF_MUTATIONS.match(line.strip())
        if found:
            with print_lock:  # the two numbers and the line together: the heartbeat never reads half of them
                progress["done"], progress["total"] = int(found.group(1)), int(found.group(2))
                print(f"      {line.strip()}", flush=True)  # the same line the check prints, [OK] / [PROBLEMA] / [ROTEIRO] and the test that noticed, as each case ends
            if steps is not None:
                steps.reach(progress["done"] / max(1, progress["total"]))

    stop_beat = threading.Event()

    def heartbeat():
        while not stop_beat.wait(HEARTBEAT_SECONDS):
            with print_lock:
                print(heartbeat_text(progress["done"], progress["total"], time.monotonic() - started), flush=True)

    beat = threading.Thread(target=heartbeat, daemon=True)
    beat.start()
    try:
        code, output = run_streaming([sys.executable, "-u", "-X", "utf8", "-B", str(script), "--mode", mode, "--lang", language], str(project_root),
                                     environment, timeout, heard)  # the check proves its own copy first: the tests that just passed here say nothing of the copies
    finally:
        stop_beat.set()
        beat.join()  # the heartbeat never prints after the check ended (it wakes up at once when the event is set)
    if code is None:
        return False, f"no result after {timeout} s (a test is stuck; {progress['done']}/{progress['total']} mutation cases had ended)", []
    completed = subprocess.CompletedProcess([], code, stdout="\n".join(output), stderr="")
    lines = [line.strip() for line in output if line.strip()]
    summary = next((line for line in reversed(lines) if line.startswith(("RESULT", "RESULTADO", "the tests do not pass", "the tests did not end"))), "")
    wrong = [re.sub(r"^\[ *\d+/\d+\] ", "", line) for line in lines if re.match(r"\[ *\d+/\d+\] \[(PROBLEM|PROBLEMA|SCRIPT|ROTEIRO|INFRA)\]", line)]
    if not summary:
        return False, "the mutation check did not finish: " + (completed.stderr.strip().splitlines() or [f"exit code {completed.returncode}"])[-1], wrong
    return completed.returncode == 0, summary, wrong


def test_enhanced_unit_tests() -> bool:
    """Layer entry point: the unit tests of enhanced/ pass (or there are none in this checkout)."""
    folder = enhanced_tests_folder()
    if not folder.is_dir():
        return print_status_result(SUITE_LABEL, True, "no enhanced/ folder in this checkout: nothing to run")
    if not any(folder.glob("test_*.py")):
        return print_status_result(SUITE_LABEL, False, "enhanced/ has no test_*.py: the tests of the edition are missing")
    unit_steps, guard_steps = Steps(UNIT_STEPS), Steps(GUARD_STEPS)
    passed, summary, failures = run_enhanced_unit_tests(steps=unit_steps)
    unit_steps.finish()
    mode = mutation_mode()
    if passed and mode != "off":
        print(f"      mutations ({mode}): breaking the protections one at a time, in copies, to see the tests notice...", flush=True)
        guarded, mutations, wrong = run_mutation_guard(mode, steps=guard_steps)
        passed = passed and guarded
        summary = f"{summary}; mutations ({mode}): {mutations}"
        failures = [*failures, *wrong]
    elif passed:
        summary = f"{summary}; mutations: not run here"
    guard_steps.finish()
    for line in failures[:FAILURE_LINES_SHOWN]:
        print(f"      {line}")
    if len(failures) > FAILURE_LINES_SHOWN:
        print(f"      ... and {len(failures) - FAILURE_LINES_SHOWN} more")
    return print_status_result(SUITE_LABEL, passed, summary)
