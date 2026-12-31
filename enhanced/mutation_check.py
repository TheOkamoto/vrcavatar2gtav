"""Breaks, one at a time, the protections of the Enhanced builder that earlier audits asked for, and checks that the unit tests notice.

    python enhanced/mutation_check.py [--mode reduced|full] [--lang en|pt] [--workers N] [--only INDEX ...]

Every worker has a COPY of the folders the tests need (`enhanced`, `scripts`, `_deploy_tools` and the two mirrors of the toolchain) in the system's temporary folder: the mutated code is
written there, the unit tests that talk about it run there, and the checkout is never touched, so the mutations run side by side. A protection the
tests do not notice is a protection nobody would notice losing: the run fails (exit code 1) and says which. `reduced` is the critical cases (about three quarters
of them on 30/12/2026), `full` all of them. Run by the suite (`test_suite_enhanced_layer.py`) and by hand."""

import argparse
import contextlib
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "scripts" / "common_tools"))
from mutation_cases import CASES, CONTROL, Case  # noqa: E402

try:
    import terminal_progress  # the apt-style bar of the project's tools (not there in a checkout without them: no bar)
except ImportError:
    terminal_progress = None

TOOLCHAIN = "unity_plugin/Assets/VRCAvatar2GTAV/Toolchain"
DIRECTORIES = ("enhanced", "scripts", "_deploy_tools", "unity_plugin/Assets/VRCAvatar2GTAV/Editor", TOOLCHAIN + "/_deploy_tools", TOOLCHAIN + "/scripts/common_tools", TOOLCHAIN + "/scripts/physbones_asi", TOOLCHAIN + "/scripts/vtoon_asi/u2r")  # what the tests read, the mirrors included
MENTIONS = ("replace_avatar", "runtime_sync", "clean_runtime", "plugin_manifest", "animator_gen9", "u2r_morph_gen9_runtime",
            "u2r_pool_writer_gen9", "u2r_host_gen9", "u2r_menu_test_gen9", "gtav_physbones_parent_guard", "gtav_physbones_precision", "gtav_physbones_hook_owner", "u2r_action_gen9", "u2r_pose_job_hook_gen9", "u2r_radial_overlay_gen9", "u2r_particle_overlay_gen9", "blender_sheer_garment_layer", "vtoon_core_export", "vtoon_material", "test_suite_enhanced_layer", "terminal_progress",
            "u2r_radial_draw_gen9", "u2r_animator_skeleton", "u2r_animator_apply", "vtoon_live_m2", "vtoon_main_layers", "vtoon_slot_variants", "vtoon_sl_gate", "vtoon_live_attach", "vtoon_deferred", "vtoon_damage_gen9", "vtoon_mask_pipeline", "vtoon_gen9_profiles", "vtoon_opacity", "physbone_cfg_ini_layer", "vtoon_fur_validate", "Vrc2GtavMarshmallowInit", "u2r_chain_variants", "unity_hair_bake_layer", "gen9_worker")  # the code the cases change: only the tests that talk about it can notice
SKIPPED_TESTS = ("test_mutation_cases", "test_progress_bars", "test_runtime_death")  # they test this tooling: the first reads the text of the cases from the mutated copy, it would "notice" every mutation by itself; the last starts dozens of processes per run (it is for the suite)
TEXT = {
    "en": {"ok": "[OK]       ", "problem": "[PROBLEM]  ", "script": "[SCRIPT]   ", "infra": "[INFRA]    ", "problem_why": "NO test noticed it",
           "script_why": "the text of the case is not in the code", "infra_why": "the run did not end as it should", "control_why": "the neutral control was noticed: the tests compare the text of the code, not what it does",
           "result": "RESULT: {ok} protections covered, {problem} without a test, {script} cases that no longer match the code, {infra} runs that failed by themselves ({seconds} s)",
           "head": "Each item breaks ONE protection of the code in a copy of the repository and runs the tests that talk about it.\n"
                   " A test that complains is GOOD: it means the tests protect that part. [PROBLEM] = nobody noticed (a test is missing); [SCRIPT] = the case must be rewritten;\n"
                   " [INFRA] = the run itself failed (import error, timeout, a crash). The last items are neutral changes (a space, a comment at the end of each file): they must NOT be noticed."},
    "pt": {"ok": "[OK]       ", "problem": "[PROBLEMA] ", "script": "[ROTEIRO]  ", "infra": "[INFRA]    ", "problem_why": "NENHUM teste percebeu",
           "script_why": "o texto do caso não está no código", "infra_why": "a execução não terminou como devia",
           "control_why": "o controle neutro foi percebido: os testes comparam o texto do código, não o que ele faz",
           "result": "RESULTADO: {ok} proteções cobertas, {problem} sem teste, {script} casos que não batem mais com o código, {infra} execuções que falharam sozinhas ({seconds} s)",
           "head": "Cada item estraga UMA proteção do código numa cópia do repositório e roda os testes que falam dela.\n"
                   " Se um teste reclamar, isso é BOM: quer dizer que os testes protegem aquela parte. [PROBLEMA] = nenhum teste percebeu (falta teste); [ROTEIRO] = o caso precisa ser reescrito;\n"
                   " [INFRA] = a própria execução falhou (erro de importação, tempo esgotado, queda). Os últimos itens são mudanças neutras (um espaço, um comentário no fim de cada arquivo): ELES NÃO PODEM ser percebidos."},
}
lock = threading.Lock()
BAR_LABEL = {"en": "Mutations", "pt": "Mutações"}
FIRST_FAILURE = re.compile(r"(?m)^(?:FAIL|ERROR): (\S+) \((.+)\)$")
ENVIRONMENT_ERRORS = re.compile(r"Errno 28|No space left|WinError 112|not enough space|MemoryError|Too many open files|Errno 24")  # the room and the memory of the machine, not the code (a file held by another process may be the very protection under test)
NEUTRAL_TAIL = "\n# neutral control: a comment at the end of the file changes nothing\n"
NEUTRAL_TAIL_CPP = "\n// neutral control: a comment at the end of the file changes nothing\n"  # a "#" line in C++ is a (bad) preprocessor directive: the test that compiles the file would notice


NEUTRAL_TAIL_BAT = "\r\nrem neutral control: a comment at the end of the file changes nothing\r\n"  # a "#" line in a batch file is a command (audit of 29/12/2026, agy)


def neutral_tail(path):
    if str(path).endswith(".bat"):
        return NEUTRAL_TAIL_BAT
    return NEUTRAL_TAIL_CPP if str(path).endswith((".hpp", ".cpp", ".h", ".hlsl", ".hlsli", ".cs")) else NEUTRAL_TAIL


def controls(cases):
    """The changes that do nothing: one in the file of the control and one at the end of every other file the cases change (each of them must NOT be noticed)."""
    return [CONTROL] + [Case(f"neutral control (end of {path})", f"controle neutro (fim de {path})", path, None, neutral_tail(path), False)
                        for path in sorted({case.path for case in cases} - {CONTROL.path})]


def report(percent):
    """Moves the bar of the window (nothing when there is none: the suite reads the `[n/total]` of each line instead)."""
    if terminal_progress is not None:
        terminal_progress.feed(f"[PROGRESS pct={percent:.1f}]")


def bar(lang):
    if terminal_progress is None:
        return contextlib.nullcontext()
    return terminal_progress.progress_bar(lambda: BAR_LABEL.get(lang, BAR_LABEL["en"]))


def related_modules():
    found = []
    for path in sorted((ROOT / "enhanced").glob("test_*.py")):
        if path.stem not in SKIPPED_TESTS and any(name in path.read_text("utf-8") for name in MENTIONS):
            found.append("enhanced." + path.stem)
    return found


def clear_old_copies(max_age_seconds=21600):
    """The copies of a run that ran out of time stay in the temp folder (about 30 MB each): the ones of runs older than six hours (twice the limit of a run in the suite, three hours,
    so that a run that is still alive is never touched) go before a new run starts."""
    for folder in Path(tempfile.gettempdir()).glob("vrc2gtav_mutations_*"):
        try:
            if folder.is_dir() and time.time() - folder.stat().st_mtime > max_age_seconds:
                shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            pass


def make_copy(base, index):
    target = base / f"worker_{index}"
    for directory in DIRECTORIES:
        shutil.copytree(ROOT / directory, target / directory, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return target


def run_tests(copy, modules, timeout=600):
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", VRC2GTAV_MUTATIONS="off", VRC2GTAV_MUTATIONS_RUNNING="1")  # a test that reaches the suite's layer must not start the check again
    return subprocess.run([sys.executable, "-X", "utf8", "-B", "-m", "unittest", "-f", *modules], cwd=copy, capture_output=True, text=True, errors="replace",
                          env=environment, timeout=timeout)


def classify(run):
    """What a run of the tests says about a mutation: ("quiet", "") nobody noticed; ("noticed", the first test that failed); ("infra", why) the run itself failed
    (the mutated code does not even import, the tests crashed or did not start): that is not a protection doing its job."""
    if run.returncode == 0:
        return "quiet", ""
    found = FIRST_FAILURE.search(run.stderr)
    if found is None or "_FailedTest" in found.group(2):
        last = [line for line in run.stderr.splitlines() if line.strip()][-1:] or ["no output"]
        return "infra", last[0][:120]
    block = run.stderr[found.end():].split("\n======", 1)[0]
    if found.group(1) in ("setUpClass", "setUpModule", "tearDownClass", "tearDownModule") or ENVIRONMENT_ERRORS.search(block):
        return "infra", f"{found.group(1)}: {block.strip().splitlines()[-1][:100] if block.strip() else ''}"  # a test that could not even start, or the disk/memory of the machine
    return "noticed", found.group(1)


def judge(case, control, copy, modules, words):
    """(result, detail) of one case in the copy: "ok" | "problem" | "script" | "infra"."""
    path = copy / case.path
    original = path.read_text(encoding="utf8")
    if case.old is not None and original.count(case.old) != 1:
        return "script", words["script_why"]
    path.write_text(original + case.new if case.old is None else original.replace(case.old, case.new), encoding="utf8", newline="\n")
    try:
        run = run_tests(copy, modules)
    except subprocess.TimeoutExpired:
        return "infra", "timeout"
    finally:
        path.write_text(original, encoding="utf8", newline="\n")
    kind, detail = classify(run)
    if kind == "infra":
        return "infra", f"{words['infra_why']}: {detail}"
    if control:  # a change that does nothing: if a test notices it, the tests are reading the text of the code
        return ("problem", words["control_why"]) if kind == "noticed" else ("ok", "control")
    return ("ok", detail) if kind == "noticed" else ("problem", words["problem_why"])


def worker(copy, jobs, modules, outcomes, total, words, log):
    while True:
        try:
            case, control = jobs.get_nowait()
        except queue.Empty:
            return
        name = case.portuguese if words is TEXT["pt"] else case.english
        try:
            result, detail = judge(case, control, copy, modules, words)
        except Exception as problem:  # a worker that dies must not make the check look finished
            result, detail = "infra", f"{words['infra_why']}: {type(problem).__name__}: {problem}"
        with lock:  # the count, the line and the print in one go: two workers never print [2/2] before [1/2]
            outcomes.append((result, name))
            line = f" [{len(outcomes):2d}/{total}] {words[result]}{name}" + (f"  -> {detail}" if detail else "")
            print(line, flush=True)
            report(15 + 85 * len(outcomes) / total)
            if log:
                log.write(line + "\n")
                log.flush()


def default_workers():
    """The workers of a run that did not say how many: every core on a GitHub runner (nothing else works there and the check is the longest part of the CI),
    two less than the cores on a machine somebody works at (the check must not freeze it)."""
    cores = os.cpu_count() or 4
    return cores if os.environ.get("GITHUB_ACTIONS") == "true" else max(2, cores - 2)


def check(mode="full", lang="en", workers=None, only=(), log_path=None, baseline=True):
    """Returns (fine, summary line, the lines of what is wrong). `fine` is False when a protection is not noticed, a case no longer matches the code, a run
    failed by itself, the neutral control was noticed or the check did not judge every case it was asked to."""
    words = TEXT.get(lang, TEXT["en"])
    if os.environ.get("VRC2GTAV_MUTATIONS_RUNNING"):  # a test of a worker started it again: every level would start a dozen more
        return False, "the mutation check is already running: a test must not start it again", ["nested run refused"]
    cases = [case for index, case in enumerate(CASES) if (not only or index in only) and (mode == "full" or case.critical or only)]
    if not cases:
        return False, "no case to run (the numbers given are not cases)", ["no cases"]
    modules = related_modules()
    if not modules:
        return False, "no test module talks about the code the cases change", ["no tests"]
    started = time.time()
    workers = max(1, min(workers or default_workers(), 12, len(cases) + 1))
    base = Path(tempfile.mkdtemp(prefix="vrc2gtav_mutations_"))
    log = open(log_path, "a", encoding="utf8") if log_path else None
    jobs, outcomes = queue.Queue(), []
    try:
        print(" " + words["head"], flush=True)
        every_control = controls(cases)
        print(f" {len(cases) + len(every_control)} / {len(modules)} / {workers}\n", flush=True)
        copies = []
        for index in range(workers):
            copies.append(make_copy(base, index))
            report(10 * (index + 1) / workers)
        if baseline:  # the tests must pass in the copy before anything is broken: a copy that lacks what a test reads would "notice" every mutation
            try:
                first = run_tests(copies[0], modules)
            except subprocess.TimeoutExpired:
                return False, "the tests did not end before the mutations began (timeout)", ["baseline: timeout"]
            if first.returncode != 0:
                last = [line for line in first.stderr.splitlines() if line.strip()][-1:] or ["?"]
                return False, f"the tests do not pass before the mutations: {last[0]}", [f"baseline: {last[0]}"]
        report(15)
        for case in cases:
            jobs.put((case, False))
        for control in every_control:
            jobs.put((control, True))
        threads = [threading.Thread(target=worker, args=(copy, jobs, modules, outcomes, len(cases) + len(every_control), words, log)) for copy in copies]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    finally:
        shutil.rmtree(base, ignore_errors=True)
        if log:
            log.close()
    count = {kind: sum(1 for result, _name in outcomes if result == kind) for kind in ("ok", "problem", "script", "infra")}
    summary = words["result"].format(seconds=f"{time.time() - started:.0f}", **count)
    wrong = [f"{words[result].strip()} {name}" for result, name in outcomes if result != "ok"]
    if len(outcomes) != len(cases) + len(every_control):  # a worker died with its case: the check did not judge everything it was asked to
        wrong.append(f"{words['infra'].strip()} {len(cases) + len(every_control) - len(outcomes)}")
    return not wrong, summary, wrong


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mode", choices=("reduced", "full"), default="full")
    parser.add_argument("--lang", choices=("en", "pt"), default="en")
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--log", default=None)
    parser.add_argument("--no-baseline", action="store_true", help="do not run the tests once before the mutations (the caller has just done it)")
    parser.add_argument("--only", type=int, nargs="*", default=())
    options = parser.parse_args(argv)
    if not os.environ.get("VRC2GTAV_MUTATIONS_RUNNING"):  # only the run of the user, never a nested one started by a test of a worker (it would find the live copies of its parent)
        clear_old_copies()
    with bar(options.lang):
        fine, summary, wrong = check(options.mode, options.lang, options.workers, set(options.only), options.log, not options.no_baseline)
        report(100)
        print("\n " + summary, flush=True)
    return 0 if fine else 1


if __name__ == "__main__":
    raise SystemExit(main())
