"""
Build several avatar slots at the same time (U2R), one Python process per slot.

Slots write their own staging folders, so most of a build can overlap. What they share (NPC
registry, the two game INIs, extracted GTA V archives, extracted source packages) is guarded by
`shared_files_lock()`, which also works from inside the Blender child process.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

JOBS_ENV_VAR = "VRC2GTAV_BUILD_JOBS"  # 1 = one slot after another; 0 or unset = automatic
MAX_AUTO_JOBS = 3
RAM_GIB_PER_JOB = 3.0  # measured: three 2K/4K avatars together took about 4 GB
RAM_GIB_PER_8K_JOB = 9.0  # measured: one avatar with an 8192 atlas peaked at 8.8 GB
RAM_GIB_PEAK_PER_JOB = 5.0  # measured: one large avatar (600 blendshapes, 2048 atlas) peaked at 4.9 to 5.4 GB; used only for the warning
LOCK_FILE_NAME = "u2r_shared_files.lock"
_PROGRESS_LINE = re.compile(r"^\[PROGRESS pct=([0-9.]+)\]\s*(.*)$")

_thread_gate = threading.RLock()
_lock_depth = [0]


@contextlib.contextmanager
def shared_files_lock() -> Iterator[None]:
    """Exclusive access to files every slot touches. Re-entrant; released if the process dies."""
    if os.name != "nt":  # parallel slots only run on a Windows host
        yield
        return
    import msvcrt

    with _thread_gate:
        if _lock_depth[0]:
            yield
            return
        with open(Path(tempfile.gettempdir()) / LOCK_FILE_NAME, "a+b") as lock_file:
            lock_file.seek(0)
            while True:
                try:
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(0.05)
            _lock_depth[0] = 1
            try:
                yield
            finally:
                _lock_depth[0] = 0
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)


def _available_ram_gib() -> float:
    import ctypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (field_name, ctypes.c_ulonglong)
            for field_name in ("total_phys", "avail_phys", "total_page", "avail_page", "total_virt", "avail_virt", "extra")
        ]

    status = MemoryStatus()
    status.length = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return 0.0
    return status.avail_phys / float(1 << 30)


def warn_if_ram_short(jobs: int, say: Optional[Any] = None) -> bool:
    """A number the user chose is always honoured; say so when the free RAM is below its peak need. True when it warned."""
    needed = jobs * RAM_GIB_PEAK_PER_JOB
    try:
        free = _available_ram_gib()
    except Exception:  # no Windows memory API: nothing to compare with
        return False
    if free >= needed:
        return False
    message = (
        f"[Parallel] WARNING: {jobs} slots at once may need about {needed:.0f} GB of RAM at the peak and only {free:.1f} GB is free. "
        f"Windows will use the page file (the build gets much slower) and a slot can fail. "
        f"Choose fewer in the Unity window or set {JOBS_ENV_VAR}=1 to avoid it."
    )
    if say is not None:
        say(message)  # a caller's own logger: it may not take print's keyword arguments
    else:
        print(message, flush=True)
    return True


def resolve_job_count(slot_kwargs: List[Dict[str, Any]]) -> int:
    """How many slots to build at once. 1 whenever overlapping them could lose work."""
    slot_count = len(slot_kwargs)
    if os.name != "nt" or slot_count < 2:
        return 1
    # A forced re-extraction rewrites an archive folder that other slots patch.
    if any(kwargs.get("force_reextract") for kwargs in slot_kwargs):
        return 1
    if len({str(kwargs.get("target_ped", "")).lower() for kwargs in slot_kwargs}) != slot_count:
        return 1
    try:
        requested = int(os.environ.get(JOBS_ENV_VAR, "") or 0)
    except ValueError:
        requested = 0
    if requested > 0:
        jobs = min(requested, slot_count)
        if jobs > 1:
            warn_if_ram_short(jobs)
        return jobs
    by_cpu = (os.cpu_count() or 4) // 4
    big_atlas = any(int(kwargs.get("atlas_size") or 0) >= 8192 for kwargs in slot_kwargs)
    by_ram = int(_available_ram_gib() // (RAM_GIB_PER_8K_JOB if big_atlas else RAM_GIB_PER_JOB))
    return max(1, min(slot_count, by_cpu, by_ram, MAX_AUTO_JOBS))


class ProgressBoard:
    """Merge the per-slot `[PROGRESS pct=..]` lines into one bar that only moves forward."""

    def __init__(self, slot_total: int, build_share: float) -> None:
        self.slot_total = max(1, slot_total)
        self.build_share = max(0.10, min(0.99, build_share))
        self.fractions = [0.0] * self.slot_total
        self.gate = threading.Lock()

    def rewrite(self, slot_index: int, label: str, line: str) -> str:
        found = _PROGRESS_LINE.match(line)
        if not found:
            return f"[{label}] {line}"
        # Inverse of universal_gtav_rigging_layer.compute_overall_progress_pct.
        try:
            fraction = float(found.group(1)) / (self.build_share * 100.0) * self.slot_total - slot_index
        except ValueError:  # the pattern also accepts text such as "1.2.3": show the line as it came
            return f"[{label}] {line}"
        with self.gate:
            self.fractions[slot_index] = max(self.fractions[slot_index], min(1.0, max(0.0, fraction)))
            overall = sum(self.fractions) / self.slot_total * self.build_share * 100.0
        return f"[PROGRESS pct={overall:.1f}] {found.group(2)}"


def run_slot_jobs(
    slot_kwargs: List[Dict[str, Any]],
    *,
    jobs: int,
    build_share: float,
    worker_command: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Build every slot in its own process, at most `jobs` at once, and return the manifests in order.

    After a failure no new slot starts; the ones already running are left to finish.
    """
    import vrc2gtav_paths as project_paths

    board = ProgressBoard(len(slot_kwargs), build_share)
    command = worker_command or [sys.executable, "-X", "utf8", "-u", str(Path(__file__).resolve())]
    child_env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    if project_paths.has_project_config_file():
        child_env[project_paths.CONFIG_ENV_VAR_NAME] = str(project_paths.find_project_config_file())
    print_gate = threading.Lock()
    failed = threading.Event()
    results: List[Dict[str, Any]] = [{} for _ in slot_kwargs]
    failures: List[str] = []

    with tempfile.TemporaryDirectory(prefix="u2r_slots_") as job_dir:

        def run_one(slot_index: int) -> None:
            if failed.is_set():
                return
            ped_name = str(slot_kwargs[slot_index].get("target_ped") or slot_index + 1)
            job_file = Path(job_dir) / f"job_{slot_index}.json"
            result_file = Path(job_dir) / f"result_{slot_index}.json"
            job_file.write_text(json.dumps(slot_kwargs[slot_index], default=str), encoding="utf-8")
            started = time.monotonic()
            try:
                with subprocess.Popen(
                    [*command, str(job_file), str(result_file)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    env=child_env,
                    encoding="utf-8",
                    errors="replace",
                ) as child:
                    for raw_line in child.stdout:
                        shown = board.rewrite(slot_index, ped_name, raw_line.rstrip("\r\n"))
                        with print_gate:
                            print(shown, flush=True)
                if child.returncode != 0:
                    raise RuntimeError(f"exit code {child.returncode}")
                results[slot_index] = json.loads(result_file.read_text(encoding="utf-8"))
            except Exception as job_error:  # reported together once every running slot ends
                failed.set()
                with print_gate:
                    failures.append(f"{ped_name}: {job_error}")
                    print(f"[{ped_name}] [FAILED] {job_error}", flush=True)
                return
            with print_gate:
                print(f"[{ped_name}] built in {time.monotonic() - started:.0f}s", flush=True)

        print(f"[Parallel] Building {len(slot_kwargs)} slots, {jobs} at a time ({JOBS_ENV_VAR}=1 to disable)", flush=True)
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            list(pool.map(run_one, range(len(slot_kwargs))))

    if failures:
        raise RuntimeError("Slot build failed -> " + "; ".join(failures))
    return results


def _worker_main(job_file: str, result_file: str) -> int:
    import universal_gtav_builder

    kwargs = json.loads(Path(job_file).read_text(encoding="utf-8"))
    manifest = universal_gtav_builder.build_and_deploy_npc_from_source(**kwargs)
    Path(result_file).write_text(json.dumps(manifest, default=str), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(_worker_main(sys.argv[1], sys.argv[2]))
