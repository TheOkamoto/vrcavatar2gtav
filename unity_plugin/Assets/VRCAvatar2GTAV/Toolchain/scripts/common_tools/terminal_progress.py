"""
terminal_progress.py
====================
An apt-style progress bar pinned to the last line of an interactive terminal, from the first progress line to the end.

The builders report progress as `[PROGRESS pct=..]` lines. On a terminal those
lines also move the bar, which stays under the scrolling output and is drawn as
one solid bar (block characters, eighth-cell steps), like the current apt.
  - An in-place counter (the archive copy writes `\\r...`) lives on the line above the bar: the bar never leaves.
  - A child process (Blender, rage) goes through `run_child`, so its output scrolls above the bar
    instead of scribbling over it.
  - `VRC2GTAV_LOG_FILE=<path>` keeps a plain-text copy of everything shown, so a visible window needs no pipe
    (a pipe is not a terminal: it would switch the bar off).
Piped output (the Unity window, log files, CI) is left exactly as it was.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
import sys
import threading
import unicodedata
from typing import Any, Callable, Iterator, Optional, Sequence


_PCT_TAG = re.compile(r"\[PROGRESS pct=([0-9]+(?:\.[0-9]+)?)\] ?")
_ERASE_LINE = "\r\x1b[2K"
_LINE_UP = "\x1b[1A"
_HIGHLIGHT, _PLAIN = "\x1b[30;42m", "\x1b[0m"
_BAR_DONE, _BAR_TRACK = "\x1b[32m", "\x1b[90m"
_EIGHTHS = " ▏▎▍▌▋▊▉"  # 0/8 .. 7/8 of a cell, then the full block █
_FULL_BLOCK = "█"
DISABLE_ENV_VAR = "VRC2GTAV_NO_PROGRESS_BAR"
LOG_FILE_ENV_VAR = "VRC2GTAV_LOG_FILE"

_active: Optional["ProgressBarStream"] = None
_stream_children = True  # False under the test suite: its children are fakes patched into subprocess.run
_steps_done, _steps_expected = 0, 0  # real work only: the bar moves when a step finishes, never with the clock
_overall = (0, 1)  # (this run's index, runs in total): one bar can count several runs, e.g. the six suite runs


def _columns_of(text: str) -> int:
    """Terminal columns `text` takes (wide East Asian characters use two)."""
    return sum(2 if unicodedata.east_asian_width(char) in "WF" else 1 for char in text)


def _fit(text: str, limit: int) -> str:
    """`text` cut so it never wraps (a wrapped line would break the cursor arithmetic of the bar)."""
    used = 0
    for index, char in enumerate(text):
        used += _columns_of(char)
        if used > limit:
            return text[:index]
    return text


def render_bar(percent: float, width: int) -> str:
    """One solid bar `width` cells wide: done part green, the rest a dark track, eighth-cell resolution."""
    eighths = int(round(width * 8 * max(0.0, min(100.0, percent)) / 100.0))
    full, part = divmod(eighths, 8)
    done = _FULL_BLOCK * full + (_EIGHTHS[part] if part and full < width else "")
    rest = width - full - (1 if part and full < width else 0)
    return f"{_BAR_DONE}{done}{_BAR_TRACK}{_FULL_BLOCK * rest}{_PLAIN}"


class ProgressBarStream:
    """Stand-in for stdout that redraws the bar under every line written through it."""

    def __init__(self, stream: Any, label: Callable[[], str], mirror: Any = None) -> None:
        self._stream = stream
        self._label = label
        self._mirror = mirror  # plain text copy of what is shown (VRC2GTAV_LOG_FILE)
        self._pct: Optional[float] = None
        self._drawn = False
        self._pending = ""
        self._mid_line = False  # an unfinished line is on screen: the bar waits for its newline
        self._counter_open = False  # an in-place counter sits on the line right above the bar
        self._lock = threading.RLock()  # the atlas tiles print from pool threads
        self._buffer: list = []  # one operation = one write to the screen (no blinking between erase and redraw)
        self._last_frame = ""

    def update(self, line: str) -> bool:
        """Move the bar when `line` reports progress. The bar never goes back."""
        found = _PCT_TAG.search(line)
        if not found:
            return False
        self._pct = max(self._pct or 0.0, min(100.0, float(found.group(1))))
        return True

    def redraw(self) -> None:
        """Bring the bar up to date in place; nothing is written when it looks the same (no blinking)."""
        with self._lock:
            frame = self._frame()
            if frame is None or (self._drawn and frame == self._last_frame):
                return
            self._emit(("\r" if self._drawn else "") + frame)  # over the old bar: no erase step in between
            self._last_frame, self._drawn = frame, True
            self._commit()

    def write(self, text: str) -> int:
        with self._lock:
            return self._write_locked(text)

    def _write_locked(self, text: str) -> int:
        self._pending += text
        while "\n" in self._pending:
            line, self._pending = self._pending.split("\n", 1)
            line = line.rstrip("\r")
            if "\r" in line:  # the last state of an in-place counter: it replaces the counter line
                self._show_counter(line.rsplit("\r", 1)[1].rstrip())
                self._counter_open = False
                continue
            original = line  # the log keeps the progress tag, like a piped run always did
            if self.update(line):
                line = _PCT_TAG.sub("", line, count=1)
            self._erase()
            self._emit(line + "\n")
            self._log(original + "\n")
            self._mid_line = self._counter_open = False
            self._draw()
        if "\r" in self._pending:  # an in-place counter such as the archive copy: above the bar, which stays
            head, _, tail = self._pending.rpartition("\r")
            if tail.strip():
                self._pending = ""
                self._show_counter(tail.rstrip())
        return len(text)

    def flush(self) -> None:
        with self._lock:
            if self._pending:
                self._erase()
                self._emit(self._pending)
                self._log(self._pending)
                self._pending, self._mid_line = "", True
            self._commit()

    def finish(self) -> None:
        """Remove the bar; the next progress line starts a new one from zero."""
        with self._lock:
            self.flush()
            self._erase()
            self._pct = None
            self._counter_open = self._mid_line = False
            self._commit()

    def _show_counter(self, text: str) -> None:
        """Put/replace the counter line directly above the bar (the bar line is erased and drawn again below it)."""
        self._erase()
        if self._counter_open:
            self._emit(_LINE_UP)
        self._emit(_ERASE_LINE + _fit(text, max(1, shutil.get_terminal_size((80, 24)).columns - 1)) + "\n")
        self._log(text + "\n")
        self._counter_open, self._mid_line = True, False
        self._draw()

    def _log(self, text: str) -> None:
        if self._mirror is not None:
            try:
                self._mirror.write(text)
                self._mirror.flush()
            except (OSError, ValueError):  # disk full / closed file: keep building, stop logging
                self._mirror = None

    def _erase(self) -> None:
        if self._drawn:
            self._emit(_ERASE_LINE)
            self._drawn = False

    def _frame(self) -> Optional[str]:
        """The bar line for the current percentage, or None while there is nothing to draw."""
        if self._pct is None or self._mid_line:
            return None
        columns = shutil.get_terminal_size((80, 24)).columns
        head = _fit(f"{self._label()}: [{int(self._pct):3d}%]", max(1, columns - 1))
        # up to the end of the line, like apt; the last column stays free so the line never wraps
        width = columns - _columns_of(head) - 3
        if width < 4:  # too narrow for a bar: the label alone, still on one line
            return f"{_HIGHLIGHT}{head}{_PLAIN}"
        return f"{_HIGHLIGHT}{head}{_PLAIN} {render_bar(self._pct, width)}"

    def _draw(self) -> None:
        frame = self._frame()
        if frame is not None:
            self._emit(frame)
            self._last_frame, self._drawn = frame, True
        self._commit()

    def _emit(self, text: str) -> None:
        self._buffer.append(text)

    def _commit(self) -> None:
        if self._buffer:
            self._stream.write("".join(self._buffer))
            self._buffer.clear()
        self._stream.flush()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)


class _ErrorProxy:
    """stderr of the same console: a traceback scrolls above the bar and reaches the log too."""

    def __init__(self, bar: ProgressBarStream, stream: Any) -> None:
        self._bar, self._stream = bar, stream

    def write(self, text: str) -> int:
        return self._bar.write(text)

    def flush(self) -> None:
        self._bar.flush()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)


def _can_pin_line(stream: Any) -> bool:
    """True on an interactive terminal that understands ANSI sequences."""
    if os.environ.get(DISABLE_ENV_VAR) or not getattr(stream, "isatty", lambda: False)():
        return False
    if os.name != "nt":
        return os.environ.get("TERM", "") != "dumb"
    import ctypes

    kernel32 = ctypes.windll.kernel32
    handle = kernel32.GetStdHandle(-11)  # standard output
    mode = ctypes.c_uint32()
    if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
        return False
    return bool(kernel32.SetConsoleMode(handle, mode.value | 0x0004))  # ANSI sequences


@contextlib.contextmanager
def progress_bar(label: Callable[[], str], stream_children: bool = True) -> Iterator[Optional[ProgressBarStream]]:
    """Pin the bar while the block runs; does nothing when stdout is not a terminal.
    `stream_children=False` keeps `run_child` on plain `subprocess.run` (the test suite patches that)."""
    global _active, _stream_children
    original, original_err = sys.stdout, sys.stderr
    if _active is not None or not _can_pin_line(original):
        yield None
        return
    log_path = os.environ.get(LOG_FILE_ENV_VAR)
    mirror = None
    if log_path:
        try:
            mirror = open(log_path, "w", encoding="utf-8", errors="replace")
        except OSError as error:  # a bad log path must never stop a build
            print(f"[terminal_progress] {LOG_FILE_ENV_VAR} ignored: {error}", file=original_err)
    _active, _stream_children = ProgressBarStream(original, label, mirror), stream_children
    sys.stdout = _active
    if getattr(original_err, "isatty", lambda: False)():
        sys.stderr = _ErrorProxy(_active, original_err)
    try:
        yield _active
    finally:
        try:
            _active.finish()
        finally:
            sys.stdout, sys.stderr, _active, _stream_children = original, original_err, None, True
            if mirror is not None:
                mirror.close()


def expect_steps(total: int) -> None:
    """Start counting finished steps (the suite counts its checks); `total` is what the last run needed."""
    global _steps_done, _steps_expected
    _steps_done, _steps_expected = 0, max(0, int(total))


def set_overall(index: int, count: int) -> None:
    """This process is run number `index` (from 0) of `count`: the bar then shows the progress of all of them."""
    global _overall
    count = max(1, int(count))
    _overall = (min(max(0, int(index)), count - 1), count)


def overall_percent(fraction: float) -> float:
    """Bar percentage when this run is `fraction` (0..1) done, counting the runs before it and after it."""
    index, count = _overall
    return 100.0 * (index + max(0.0, min(1.0, fraction))) / count


def step() -> int:
    """One more step really finished: the bar moves to steps/expected (never past 99.5 %), drawn with the next line."""
    global _steps_done
    _steps_done += 1
    if _active is not None and _steps_expected > 0:
        _active.update(f"[PROGRESS pct={min(99.5, overall_percent(_steps_done / _steps_expected)):.2f}]")
    return _steps_done


def steps_done() -> int:
    return _steps_done


def feed(line: str) -> None:
    """Move the active bar with a child line that is not printed itself."""
    if _active is not None and _active.update(line):
        _active.redraw()


def finish() -> None:
    """Remove the active bar once the task it counts is over."""
    if _active is not None:
        _active.finish()


def run_child(
    command: Sequence[str],
    *,
    env: Optional[dict] = None,
    stdin: Any = None,
    cwd: Optional[str] = None,
    check: bool = False,
) -> "subprocess.CompletedProcess[str]":
    """`subprocess.run` that keeps the bar: with one pinned, the child's output scrolls above it line by line
    (a child on the console handle would write over the bar). Without a bar it is a plain `subprocess.run`."""
    bar = _active
    if bar is None or not _stream_children:
        return subprocess.run(command, env=env, stdin=stdin, cwd=cwd, check=check)
    child_env = dict(os.environ if env is None else env)
    child_env.setdefault("PYTHONUNBUFFERED", "1")
    child_env.setdefault("PYTHONIOENCODING", "utf-8")
    if "WSL_DISTRO_NAME" in child_env:  # a Windows program started from WSL only sees what WSLENV passes on
        child_env["WSLENV"] = ":".join(filter(None, [child_env.get("WSLENV", ""), "PYTHONUNBUFFERED", "PYTHONIOENCODING"]))
    process = subprocess.Popen(
        command, env=child_env, stdin=stdin, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
    )
    assert process.stdout is not None
    try:
        for child_line in process.stdout:
            bar.write(child_line if child_line.endswith("\n") else child_line + "\n")
        code = process.wait()
    except BaseException:  # Ctrl+C or a failure while reading: do not leave Blender / rage running behind us
        process.kill()
        process.wait()
        raise
    if check and code:
        raise subprocess.CalledProcessError(code, list(command))
    return subprocess.CompletedProcess(list(command), code)
