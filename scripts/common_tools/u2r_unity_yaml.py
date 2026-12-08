#!/usr/bin/env python3
"""Text of Unity YAML files with the wrapped strings put back on one line.

Unity breaks long scalars at a space (plain or quoted) and continues them on a deeper-indented line.
Every reader here is line- or regex-based, so an unjoined `path: .../Braid` + `Short Cut` silently
becomes the object "Braid". All of them must read Unity text through this module.
"""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import List, Optional, Union

# A line whose double-quoted value does not close on it
_OPEN_QUOTE_RE = re.compile(r"""^ *(?=[^ ])(?:- )*(?:[^:"']*: |(?<=- ))"(?:[^"\\]|\\.)*\\?$""")
_CLOSING_QUOTE_RE = re.compile(r'(?<!\\)(?:\\\\)*"')


def plain_scalar_column(line_text: str) -> int:
    """Column a following line must be indented past to continue this line's plain scalar; -1 when it cannot."""
    body = line_text.lstrip(" ")
    column = len(line_text) - len(body)
    is_item = False
    while body.startswith("- "):
        body, column, is_item = body[2:], column + 2, True
    colon = body.find(": ")
    if colon > 0:
        value = body[colon + 2:].strip()
    elif is_item and not body.endswith(":"):
        value, column = body.strip(), column - 2
    else:
        return -1
    return column if value and value[0] not in '{["|>' else -1


def _absorb_quoted(lines: List[Optional[str]], first: int) -> None:
    """Folded double-quoted scalar: a line break is a space, unless the line ends with a backslash."""
    value = str(lines[first]).rstrip("\r")
    for num in range(first + 1, len(lines)):
        segment = str(lines[num]).strip()
        if segment.startswith("--- !u!"):
            return
        trailing = len(value) - len(value.rstrip("\\"))
        if trailing % 2 == 1:
            value = value[:-1] + (segment[1:] if segment.startswith("\\ ") else segment)
        else:
            value = value.rstrip() + " " + segment
        if _CLOSING_QUOTE_RE.search(segment) is not None:
            lines[first] = value
            lines[first + 1:num + 1] = [None] * (num - first)
            return


def unfold_yaml(text: str) -> str:
    """`text` with wrapped plain and quoted scalars joined (flow maps `{...}` are left as Unity wrote them)."""
    lines: List[Optional[str]] = list(text.split("\n"))
    # Only a quoted line, or an indented line holding no `key: value` / `key:`, can take part in a wrap
    suspects = [num for num, line in enumerate(lines) if '"' in line or (": " not in line and line[:1] == " " and line[-1:] != ":")]
    owner = -1
    changed = False
    for num in suspects:
        line = lines[num]
        if line is None:
            continue
        if '"' in line and _OPEN_QUOTE_RE.match(line.rstrip("\r")):
            _absorb_quoted(lines, num)
            changed = changed or lines[num] != line
            continue
        segment = line.strip()
        if not segment or line[:1] != " " or ": " in line or segment.endswith(":"):
            continue
        previous = owner if num and lines[num - 1] is None else num - 1
        if previous < 0 or lines[previous] is None:
            continue
        column = plain_scalar_column(str(lines[previous]).rstrip())
        if not 0 <= column < len(line) - len(line.lstrip(" ")):
            continue
        lines[previous] = str(lines[previous]).rstrip() + " " + segment
        lines[num] = None
        owner = previous
        changed = True
    return "\n".join(line for line in lines if line is not None) if changed else text


def read_unity_text(source: Union[str, Path], errors: str = "ignore") -> str:
    """Whole Unity YAML / .meta file, unfolded. Raises OSError like `Path.read_text`."""
    return unfold_yaml(Path(source).read_text(encoding="utf-8", errors=errors))


def open_unity_text(source: Union[str, Path], errors: str = "ignore") -> io.StringIO:
    """Same as `read_unity_text` for readers that walk the file line by line."""
    return io.StringIO(read_unity_text(source, errors))
