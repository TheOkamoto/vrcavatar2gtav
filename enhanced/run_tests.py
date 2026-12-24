"""Roda os testes da edição Enhanced mostrando cada teste que termina, em português, com a barra de progresso das ferramentas do projeto.

    python enhanced/run_tests.py [módulo ...]        (um módulo é enhanced.test_algo; nenhum: todos os test_*.py de enhanced/)

A barra conta os testes que terminaram contra os que a última rodada teve (guardado na pasta temporária; na primeira vez é um palpite). Sem um
terminal que aceite a barra (um arquivo de log) as linhas saem como estão. O código de saída é 0 quando tudo passou."""

import contextlib
import re
import sys
import tempfile
import time
import unittest
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts" / "common_tools"))
try:
    import terminal_progress
except ImportError:
    terminal_progress = None

GUESS = 650
COUNT_FILE = Path(tempfile.gettempdir()) / "vrc2gtav_enhanced_tests_count.txt"
WORDS = {"ok": "OK        ", "fail": "FALHOU    ", "error": "ERRO      ", "skip": "PULADO    ", "expected": "ESPERADO  ", "unexpected": "INESPERADO"}


def readable(test):
    """`Classe › o que o teste confere`: the name of a test the way it reads."""
    name = test.id().split(".")
    method = re.sub(r"^test_", "", name[-1]).replace("_", " ")
    return f"{name[-2]} › {method}" if len(name) > 1 else method


class PortugueseResult(unittest.TextTestResult):
    """The result of the run: a line per test in Portuguese, the bar moving with each one that finishes."""

    def __init__(self, stream, descriptions, verbosity, expected):
        super().__init__(stream, descriptions, verbosity)
        self.expected, self.finished = expected, 0

    def say(self, test, kind, detail=""):
        self.finished += 1
        print(f" [{self.finished:3d}/{max(self.expected, self.finished)}] {WORDS[kind]} {readable(test)}{detail}", flush=True)
        if terminal_progress is not None:
            terminal_progress.feed(f"[PROGRESS pct={min(99.5, 100 * self.finished / self.expected):.1f}]")

    def addSuccess(self, test):
        super().addSuccess(test)
        self.say(test, "ok")

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.say(test, "fail")

    def addError(self, test, err):
        super().addError(test, err)
        self.say(test, "error")

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self.say(test, "skip", f"  ({reason})")

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self.say(test, "expected")

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self.say(test, "unexpected")

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:  # a failing case inside a test: the test itself says it when it ends
            print(f"            ↳ caso que falhou: {subtest}", flush=True)


def expected_tests(suite):
    try:
        return max(1, int(COUNT_FILE.read_text().strip())) if suite is None else max(1, suite.countTestCases())
    except (OSError, ValueError):
        return GUESS


def load(modules):
    loader = unittest.defaultTestLoader
    if modules:
        return loader.loadTestsFromNames(modules)
    return loader.discover(str(ROOT / "enhanced"), pattern="test_*.py", top_level_dir=str(ROOT / "enhanced"))


def bar():
    if terminal_progress is None:
        return contextlib.nullcontext()
    return terminal_progress.progress_bar(lambda: "Testes do Enhanced")


def main(argv=None):
    modules = list(sys.argv[1:] if argv is None else argv)
    print("\n Testes da edição Enhanced. Cada linha é um teste que terminou: OK = passou, FALHOU/ERRO = quebrou, PULADO = não se aplica a esta máquina.\n", flush=True)
    started = time.time()
    with contextlib.suppress(AttributeError):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    with bar(), warnings.catch_warnings():
        suite = load(modules)
        expected = expected_tests(None if not modules else suite)
        warnings.simplefilter("ignore", ResourceWarning)  # a test that leaves a file open is not what this window is about
        with open(Path(tempfile.gettempdir()) / "vrc2gtav_run_tests_report.txt", "w", encoding="utf-8") as report:
            runner = unittest.TextTestRunner(stream=report, verbosity=0,
                                             resultclass=lambda stream, descriptions, verbosity: PortugueseResult(stream, descriptions, verbosity, expected))
            result = runner.run(suite)
        for kind, entries in (("FALHOU", result.failures), ("ERRO", result.errors)):
            for test, trace in entries:
                print(f"\n {kind}: {readable(test)}\n{trace}", flush=True)
        if terminal_progress is not None:
            terminal_progress.feed("[PROGRESS pct=100.0]")
        passed = result.wasSuccessful()
        print(f"\n RESULTADO: {result.testsRun} testes em {time.time() - started:.0f} s, {len(result.failures)} falharam, {len(result.errors)} com erro, "
              f"{len(result.skipped)} pulados. {'TUDO CERTO.' if passed else 'TEM TESTE QUEBRADO.'}", flush=True)
    if not modules and result.testsRun:
        with contextlib.suppress(OSError):
            COUNT_FILE.write_text(str(result.testsRun))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
