"""
u2r_cloth_motion.py
===================
Drives the plugin's cloth solver outside the game: builds `u2r_cloth_harness.cpp`, writes bone motions for it and reads
back where the particles went. Used by the regression suite and by offline previews of an exported avatar.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import struct
import subprocess
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy

HARNESS_SOURCE = Path(__file__).resolve().parents[1] / "vtoon_asi" / "u2r_cloth_harness.cpp"
LAST_SOLVE_MS = 0.0  # average solver time per frame of the last run
IDENTITY = ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0))


def _vcvars64() -> Optional[Path]:
    for root in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if not root:
            continue
        for found in Path(root, "Microsoft Visual Studio").glob("*/*/VC/Auxiliary/Build/vcvars64.bat"):
            return found
    return None


def build_harness(out_dir: Any, source: Path = HARNESS_SOURCE, stem: str = "u2r_cloth_harness") -> Optional[Path]:
    """The harness executable in `out_dir`, or None when this machine has no C++ compiler."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    binary = out_dir / (f"{stem}.exe" if os.name == "nt" else stem)
    compiler = shutil.which("g++") or shutil.which("clang++")
    if compiler:
        command: Any = [compiler, "-std=c++17", "-O2", "-pthread", str(source), "-o", str(binary)]
        if os.name == "nt":
            command.append("-static")
        subprocess.run(command, check=True, capture_output=True)
        return binary
    vcvars = _vcvars64() if os.name == "nt" else None
    if vcvars is None:
        return None
    script = out_dir / "build_harness.bat"
    script.write_text(f'@echo off\r\ncall "{vcvars}" > NUL\r\ncl.exe /nologo /O2 /EHsc /std:c++17 "{source}" '
                      f'/Fe:"{binary}" /Fo:"{out_dir}\\\\"\r\n', encoding="utf-8")
    result = subprocess.run(["cmd", "/c", str(script)], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                            errors="replace")
    if result.returncode != 0 or not binary.is_file():
        raise RuntimeError(f"cl.exe failed to build {stem}:\n" + result.stdout[-4000:])
    return binary


def write_motion(path: Any, tags: Sequence[int], frames: Sequence[Tuple[Any, Sequence[Any]]], seconds: float) -> None:
    """`frames` are `(ped 3x4, [bone 3x4 per tag])`."""
    chunks = [struct.pack("<II", len(frames), len(tags)), struct.pack(f"<{len(tags)}I", *tags), struct.pack("<f", seconds)]
    for ped, bones in frames:
        chunks.append(numpy.asarray(ped, dtype="<f4").reshape(12).tobytes())
        chunks.append(numpy.asarray(bones, dtype="<f4").reshape(len(tags), 12).tobytes())
    Path(path).write_bytes(b"".join(chunks))


def read_frames(path: Any, frame_count: int) -> List[Dict[str, Any]]:
    """Per frame: `now` and `skinned` (one N x 3 array per sheet) and `offsets` (V x 3)."""
    data = Path(path).read_bytes()
    sheets, vertices = struct.unpack_from("<II", data, 0)
    particles = struct.unpack_from(f"<{sheets}I", data, 8)
    cursor = 8 + 4 * sheets
    frames: List[Dict[str, Any]] = []

    def _take(count: int) -> Any:
        nonlocal cursor
        block = numpy.frombuffer(data, dtype="<f4", count=count * 3, offset=cursor).reshape(count, 3)
        cursor += count * 12
        return block

    for _frame in range(frame_count):
        now, skinned = [], []
        for count in particles:
            now.append(_take(count))
            skinned.append(_take(count))
        frames.append({"now": now, "skinned": skinned, "offsets": _take(vertices)})
    return frames


def simulate(binary: Any, morph_path: Any, tags: Sequence[int], frames: Sequence[Tuple[Any, Sequence[Any]]], seconds: float,
             work_dir: Any) -> List[Dict[str, Any]]:
    motion, out = Path(work_dir) / "motion.bin", Path(work_dir) / "out.bin"
    write_motion(motion, tags, frames, seconds)
    result = subprocess.run([str(binary), str(morph_path), str(motion), str(out)], capture_output=True, text=True,
                            errors="replace")
    if result.returncode != 0:
        raise RuntimeError(f"cloth harness failed ({result.returncode}): {result.stderr.strip()}")
    global LAST_SOLVE_MS
    LAST_SOLVE_MS = float(result.stdout.rsplit("solve_ms=", 1)[1]) if "solve_ms=" in result.stdout else 0.0
    return read_frames(out, len(frames))
