"""
terminal_progress.py
====================
An apt-style progress bar pinned to the last line of an interactive terminal.

The builders report progress as `[PROGRESS pct=..]` lines. On a terminal those
lines also move the bar, which stays under the scrolling output. Piped output
(the Unity window, log files, CI) is left exactly as it was.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import sys
import unicodedata
from typing import Any, Callable, Iterator, Optional


_PCT_TAG = re.compile(r"\[PROGRESS pct=([0-9]+(?:\.[0-9]+)?)\] ?")
_ERASE_LINE = "\r\x1b[2K"
_HIGHLIGHT, _PLAIN = "\x1b[30;42m", "\x1b[0m"
DISABLE_ENV_VAR = "VRC2GTAV_NO_PROGRESS_BAR"

_active: Optional["ProgressBarStream"] = None


class ProgressBarStream:
    """Stand-in for stdout that redraws the bar under every line written through it."""

    def __init__(self, stream: Any, label: Callable[[], str]) -> None:
        self._stream = stream
        self._label = label
        self._pct: Optional[float] = None
        self._drawn = False
        self._pending = ""
        self._mid_line = False  # an unfinished line is on screen: the bar waits for its newline

    def update(self, line: str) -> bool:
        """Move the bar when `line` reports progress. The bar never goes back."""
        found = _PCT_TAG.search(line)
        if not found:
            return False
        self._pct = max(self._pct or 0.0, min(100.0, float(found.group(1))))
        return True

    def redraw(self) -> None:
        self._erase()
        self._draw()

    def write(self, text: str) -> int:
        self._pending += text
        while "\n" in self._pending:
            line, self._pending = self._pending.split("\n", 1)
            if self.update(line):
                line = _PCT_TAG.sub("", line, count=1)
            self._erase()
            self._stream.write(line + "\n")
            self._mid_line = False
            self._draw()
        if "\r" in self._pending:  # an in-place counter such as the archive copy: show it as it comes
            self.flush()
        return len(text)

    def flush(self) -> None:
        if self._pending:
            self._erase()
            self._stream.write(self._pending)
            self._pending, self._mid_line = "", True
        self._stream.flush()

    def finish(self) -> None:
        """Remove the bar; the next progress line starts a new one from zero."""
        self.flush()
        self._erase()
        self._pct = None
        self._stream.flush()

    def _erase(self) -> None:
        if self._drawn:
            self._stream.write(_ERASE_LINE)
            self._drawn = False

    def _draw(self) -> None:
        if self._pct is not None and not self._mid_line:
            head = f"{self._label()}: [{int(self._pct):3d}%]"
            # up to the end of the line, like apt; the last column stays free so the line never wraps
            wide = sum(1 for char in head if unicodedata.east_asian_width(char) in "WF")  # two columns each
            width = max(10, shutil.get_terminal_size((80, 24)).columns - len(head) - wide - 4)
            done = int(width * self._pct / 100.0)
            self._stream.write(f"{_HIGHLIGHT}{head}{_PLAIN} [{'#' * done}{'.' * (width - done)}]")
            self._drawn = True
        self._stream.flush()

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
def progress_bar(label: Callable[[], str]) -> Iterator[Optional[ProgressBarStream]]:
    """Pin the bar while the block runs; does nothing when stdout is not a terminal."""
    global _active
    original = sys.stdout
    if _active is not None or not _can_pin_line(original):
        yield None
        return
    _active = ProgressBarStream(original, label)
    sys.stdout = _active
    try:
        yield _active
    finally:
        _active.finish()
        sys.stdout, _active = original, None


def feed(line: str) -> None:
    """Move the active bar with a child line that is not printed itself."""
    if _active is not None and _active.update(line):
        _active.redraw()


def finish() -> None:
    """Remove the active bar once the task it counts is over."""
    if _active is not None:
        _active.finish()
