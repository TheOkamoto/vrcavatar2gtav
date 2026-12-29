"""Compiles and runs one C++ test of the plugin (enhanced/vtoon/<name>.cpp) with Visual Studio, for the tests of the suite that prove code of the plugin offline.
Skips (unittest.SkipTest) when this machine cannot: not Windows, or no Visual Studio. The warnings of /W4 are failures: the plugin build prints them but these tests stay clean."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

VTOON = Path(__file__).resolve().parent / "vtoon"


def find_vcvars():
    for root in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if root:
            found = sorted(Path(root, "Microsoft Visual Studio").glob("*/*/VC/Auxiliary/Build/vcvars64.bat"))
            if found:
                return found[-1]
    return None


def compile_and_run(name, libs=("user32.lib",), timeout=300):
    """(build output, run output, run exit code) of vtoon/<name>.cpp; SkipTest when the machine has no way to build it."""
    if os.environ.get("VRC2GTAV_MUTATIONS_RUNNING") == "1":  # every case of the mutation check would compile the same file again: the texts pinned by the other tests carry the mutations
        raise unittest.SkipTest("the mutation check does not compile the C++ tests again and again")
    if os.name != "nt":
        raise unittest.SkipTest("the plugin is Windows code (windows.h, SEH): it is built with Visual Studio")
    vcvars = find_vcvars()
    if vcvars is None:
        raise unittest.SkipTest("no Visual Studio on this machine: the wiring tests still run")
    with tempfile.TemporaryDirectory() as folder:
        script = Path(folder) / "build.bat"
        script.write_text(f'@echo off\r\ncall "{vcvars}" > NUL\r\ncl.exe /nologo /O2 /EHsc /std:c++17 /MT /W4 /utf-8 /I"{VTOON}" "{VTOON / (name + ".cpp")}" '
                          f'{" ".join(libs)} /Fe:"{folder}\\test.exe" /Fo:"{folder}\\\\"\r\n', encoding="utf-8")
        built = subprocess.run(["cmd", "/c", str(script)], stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=timeout)
        if built.returncode != 0:
            return built.stdout + built.stderr, "", built.returncode or 1
        done = subprocess.run([str(Path(folder) / "test.exe")], capture_output=True, text=True, errors="replace", timeout=timeout)
    return built.stdout + built.stderr, done.stdout + done.stderr, done.returncode
