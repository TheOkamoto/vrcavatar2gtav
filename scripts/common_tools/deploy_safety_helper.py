#!/usr/bin/env python3
"""
deploy_safety_helper.py
=======================
Two safety nets in front of every archive the deploy copies into `GTAV/mods`:

1. Protagonist guard. The protagonists only live in `staging/streamedpeds_players_extracted`, and the `x64v.rpf`
   that gets installed is rebuilt from `staging/x64v_extracted`. When a game that already has a mod-installed
   `mods/x64v.rpf` meets a staging folder without the player folders, the deploy would put the vanilla
   protagonists back without a word. The guard stops that before any repack work starts. A clean game (no
   `mods/x64v.rpf` yet) is never blocked: the First-Run extraction creates the folders from the vanilla archive.

2. Backup. The archive that is about to be overwritten is copied into `backups/deploy_<stamp>/` first, with its
   SHA-256 in a manifest. It is on by default; `--no-backup` (or `VRC2GTAV_NO_BACKUP=1`, which child processes
   inherit) turns it off. A file whose size and timestamp match the newest earlier backup (and whose backup copy is
   still there) is not copied again. Only the newest sets are kept (`VRC2GTAV_BACKUP_KEEP`, default 3) plus any
   older set that still holds the newest copy of some file, so the disk does not fill up and no sole copy is lost.
   Only the archives the deploy overwrites are covered, not the runtime .asi/.ini files it synchronises.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

try:
    import vrc2gtav_i18n as project_i18n
except ImportError:  # pragma: no cover - package-style import
    from common_tools import vrc2gtav_i18n as project_i18n

SPACE_CHECKED_ENV = "VRC2GTAV_SPACE_CHECKED"
NO_BACKUP_ENV = "VRC2GTAV_NO_BACKUP"
BACKUP_KEEP_ENV = "VRC2GTAV_BACKUP_KEEP"
DEFAULT_BACKUP_KEEP = 3
PROTAGONIST_SLOTS = ("player_zero", "player_one", "player_two")
BACKUP_SET_PREFIX = "deploy_"
BACKUP_SET_PATTERN = re.compile(r"^deploy_\d{8}_\d{6}(_\d+)?$")
MANIFEST_NAME = "manifest.json"
FREE_SPACE_MARGIN_BYTES = 1024 ** 3
HASH_CHUNK_BYTES = 8 * 1024 * 1024

_session_dir: Optional[Path] = None
_session_backed_up: set = set()
_session_installed: set = set()
_operation_pinned = False
SET_MARKER_NAME = ".vrc2gtav_backup_set"
SET_MARKER_TEXT = "vrc2gtav deploy backup set v1"


class ProtagonistRevertError(RuntimeError):
    """The deploy would replace the installed protagonists with the vanilla ones."""


class BackupSpaceError(RuntimeError):
    """The disks cannot hold the backup (or the new archives) this deploy needs; nothing has been changed."""


class IncompleteStagingError(RuntimeError):
    """The staging folder an archive is rebuilt from lacks archives every such archive carries (an interrupted extraction)."""


def assert_props_staging_ready(props_dir: Path) -> None:
    """Raise `IncompleteStagingError` when the props staging a deploy repacks into the x64v is absent or empty."""
    if not (Path(props_dir).is_dir() and any(Path(props_dir).iterdir())):
        raise IncompleteStagingError(project_i18n.translate("deploy.x64v_folder_incomplete", folder=props_dir, missing="streamedpedprops"))


def assert_x64v_folder_whole(x64v_extracted_dir: Path, missing_archives: List[str]) -> None:
    """Raise `IncompleteStagingError` when the folder the x64v is rebuilt from lacks nested archives (`missing_archives`)."""
    if missing_archives:
        raise IncompleteStagingError(
            project_i18n.translate("deploy.x64v_folder_incomplete", folder=x64v_extracted_dir, missing=", ".join(missing_archives))
        )


def backup_enabled() -> bool:
    """Backups are on unless `--no-backup` (or the environment variable) turned them off."""
    return os.environ.get(NO_BACKUP_ENV, "").strip().lower() not in ("1", "true", "yes")


def disable_backup() -> None:
    """Turn the backup off for this process and for every child process it starts."""
    os.environ[NO_BACKUP_ENV] = "1"


def _backup_keep_count() -> int:
    try:
        return max(1, int(os.environ.get(BACKUP_KEEP_ENV, DEFAULT_BACKUP_KEEP)))
    except ValueError:
        return DEFAULT_BACKUP_KEEP


def missing_player_folders(players_dir: Path) -> List[str]:
    """Player slots without a complete extraction in the `streamedpeds_players` staging directory (skeleton and a filled folder)."""
    incomplete = []
    for slot in PROTAGONIST_SLOTS:
        slot_dir = Path(players_dir) / slot
        has_content = slot_dir.is_dir() and any(slot_dir.iterdir())
        if not (has_content and (Path(players_dir) / f"{slot}.yft").is_file()):
            incomplete.append(slot)
    return incomplete


def assert_protagonists_safe(
    game_x64v_rpf: Path,
    players_dir: Path,
    x64v_extracted_dir: Path,
    rage_cli: str = "",
    repairing: bool = False,
) -> None:
    """Raise `ProtagonistRevertError` when installing x64v would bring the vanilla protagonists back."""
    game_x64v_rpf = Path(game_x64v_rpf)
    if not game_x64v_rpf.is_file():
        if not repairing and Path(players_dir).is_dir() and missing_player_folders(players_dir):
            # clean game, but an extraction that died halfway: packing it would put broken protagonists in the first x64v
            raise ProtagonistRevertError(
                project_i18n.translate(
                    "deploy.guard_incomplete_clean", folder=players_dir, missing=", ".join(missing_player_folders(players_dir))
                )
            )
        return
    if str(game_x64v_rpf.resolve()) in _session_installed:
        return  # this run created or replaced it after the guard already passed: it is our own output, not an earlier mod
    absent_slots = missing_player_folders(players_dir)
    if not absent_slots:
        return
    nested_players = Path(x64v_extracted_dir) / "models" / "cdimages" / "streamedpeds_players.rpf"
    rage_tool = rage_cli or "rage"
    rage_launch = f'wsl "{rage_tool[4:].strip()}"' if rage_tool.startswith("wsl ") else f'"{rage_tool}"'
    extract_commands = (
        f'  1. {rage_launch} extract -o "{x64v_extracted_dir}" "{game_x64v_rpf}"\n'
        f'  2. {rage_launch} extract -o "{players_dir}" "{nested_players}"'
    )
    raise ProtagonistRevertError(
        project_i18n.translate(
            "deploy.guard_protagonists",
            game=game_x64v_rpf,
            folder=players_dir,
            missing=", ".join(absent_slots),
            commands=extract_commands,
        )
    )


def _file_sha256(file_path: Path) -> str:
    digest = hashlib.sha256()
    with open(file_path, "rb") as handle:
        for chunk in iter(lambda: handle.read(HASH_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _list_backup_sets(backups_root: Path) -> List[Path]:
    """Backup sets made by this tool, newest first. Other folders are not ours."""
    root_dir = Path(backups_root)
    if not root_dir.is_dir():
        return []
    sets = [
        item for item in root_dir.iterdir()
        if item.is_dir() and BACKUP_SET_PATTERN.match(item.name) and (item / SET_MARKER_NAME).is_file()
    ]

    def _age_key(set_dir: Path) -> tuple:
        # by when the set was last written, not by name: a name is reused after its set was pruned within the same second
        stamp_path = set_dir / MANIFEST_NAME if (set_dir / MANIFEST_NAME).exists() else set_dir
        return (stamp_path.stat().st_mtime_ns, set_dir.name)

    return sorted(sets, key=_age_key, reverse=True)


def _read_manifest(set_dir: Path) -> Optional[Dict[str, Dict[str, object]]]:
    """The files of a set, or None when there is no readable manifest (such a folder is never touched: it may be the user's)."""
    manifest_path = Path(set_dir) / MANIFEST_NAME
    if not manifest_path.exists():
        return None
    try:
        document = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(document, dict):
        return None
    files_map = document.get("files")
    if not isinstance(document.get("created"), str) or not isinstance(files_map, dict) or not files_map:
        return None  # not the manifest this tool writes (it always has a stamp and at least one file)
    if not all(isinstance(entry, dict) and entry.get("sha256") and "size" in entry for entry in files_map.values()):
        return None
    return dict(files_map)


def _write_manifest(set_dir: Path, files_map: Dict[str, Dict[str, object]]) -> None:
    """Write through a temporary file so a crash never leaves a half-written manifest."""
    payload = {"created": time.strftime("%Y-%m-%d %H:%M:%S"), "files": files_map}
    temp_path = Path(set_dir) / (MANIFEST_NAME + ".tmp")
    temp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(temp_path, Path(set_dir) / MANIFEST_NAME)


def _relative_key(game_file: Path, gtav_root: Path) -> str:
    """Path of the archive inside the game folder; archives outside it get a flat, unique name under `external/`."""
    try:
        relative = Path(os.path.relpath(game_file, gtav_root))
        if not relative.is_absolute() and ".." not in relative.parts:
            return relative.as_posix()
    except ValueError:  # another drive
        pass
    full_path = str(Path(game_file).resolve())
    flat_name = re.sub(r"[^A-Za-z0-9._-]+", "_", full_path.strip("\\/"))
    return f"external/{flat_name}_{hashlib.sha1(full_path.encode('utf-8')).hexdigest()[:8]}"  # the hash keeps look-alike paths apart


def _disk_key(path: Path) -> str:
    """Identity of the disk a path is (or would be) on: the device id when the system gives one, else the drive anchor."""
    probe = _existing_ancestor(Path(path).resolve())
    try:
        device_id = os.stat(probe).st_dev
    except OSError:
        device_id = 0
    return f"dev{device_id}" if device_id else Path(path).resolve().anchor.lower()


def _same_volume(first: Path, second: Path) -> bool:
    return _disk_key(first) == _disk_key(second)


def _existing_ancestor(path: Path) -> Path:
    current = Path(path)
    while not current.exists() and current != current.parent:
        current = current.parent
    return current


def _holds_copy(set_dir: Path, file_key: str, expected_size: object = None) -> bool:
    """The set really has the copy (and, when the manifest says how big it is, a copy of that size)."""
    copy_path = Path(set_dir) / file_key
    if not copy_path.is_file():
        return False
    return expected_size is None or copy_path.stat().st_size == expected_size


def _prune_old_sets(backups_root: Path, current_set: Path) -> None:
    keep_count = _backup_keep_count()
    all_sets = _list_backup_sets(backups_root)
    # a set that is the newest holder of some file stays: later sets skip unchanged files instead of copying them again
    protected_names = {current_set.name}
    newest_holder: Dict[str, str] = {}
    for set_dir in all_sets:
        files_map = _read_manifest(set_dir)
        if files_map is None:
            protected_names.add(set_dir.name)  # unreadable manifest: do not guess what it holds
            continue
        for file_key, file_entry in files_map.items():
            if _holds_copy(set_dir, file_key, (file_entry or {}).get("size")):
                newest_holder.setdefault(file_key, set_dir.name)
    protected_names.update(newest_holder.values())
    for stale_set in all_sets[keep_count:]:
        if stale_set.name in protected_names:
            continue
        shutil.rmtree(stale_set, ignore_errors=True)
        if not stale_set.exists():
            print(project_i18n.translate("deploy.backup_pruned", path=stale_set), flush=True)


def _claim_new_set(backups_root: Path) -> Path:
    """Create this run's backup set; two runs in the same second get different folders."""
    base_dir = Path(backups_root) / f"{BACKUP_SET_PREFIX}{time.strftime('%Y%m%d_%H%M%S')}"
    Path(backups_root).mkdir(parents=True, exist_ok=True)
    suffix_number = 1
    candidate = base_dir
    while True:
        try:
            candidate.mkdir()
            (candidate / SET_MARKER_NAME).write_text(SET_MARKER_TEXT, encoding="utf-8")
            return candidate
        except FileExistsError:
            suffix_number += 1
            candidate = base_dir.with_name(f"{base_dir.name}_{suffix_number}")


def mark_installed(game_file: Path) -> None:
    """The file now holds what this run installed: later installs of it in the same run need no backup."""
    resolved_key = str(Path(game_file).resolve())
    _session_backed_up.add(resolved_key)
    _session_installed.add(resolved_key)


def _already_saved(game_file: Path, backups_root: Path, gtav_root: Path) -> bool:
    """The newest backup of this file is the file as it is now (same size and time) and its copy is still there."""
    file_stat = Path(game_file).stat()
    rel_key = _relative_key(Path(game_file), gtav_root)
    for earlier_set in _list_backup_sets(backups_root):
        earlier = (_read_manifest(earlier_set) or {}).get(rel_key)
        if not earlier:
            continue
        copy_there = earlier_set / rel_key
        return bool(
            earlier.get("size") == file_stat.st_size
            and earlier.get("mtime_ns") == file_stat.st_mtime_ns
            and copy_there.is_file()
            and copy_there.stat().st_size == file_stat.st_size
        )
    return False


def assert_backup_space(
    game_files: List[Path],
    backups_root: Path,
    gtav_root: Optional[Path] = None,
    staging_dir: Optional[Path] = None,
    staging_outputs: Optional[Dict[Path, Optional[Path]]] = None,
    staging_extra_bytes: int = 0,
) -> None:
    """Refuse up front when the disks cannot hold what the deploy is about to write (nothing is changed yet).

    Counted per disk, because the game, the staging folder and the backups may all be on different ones:
    - the backups: every archive that has no current backup yet (on the backups disk);
    - the new archives the repacks leave in staging: one per archive, backed up or not (on the staging disk), minus the
      file already there for it, which the repack deletes before it builds the new one;
    - the extractions the batch still has to make into staging (`staging_extra_bytes`, on the staging disk);
    - one temporary copy at a time next to each target (on the game disk), about as big as the largest archive there.
    Every new archive is taken to be about as big as the one it replaces. Each disk also keeps a 1 GiB margin."""
    if not backup_enabled():
        return
    existing_files = [Path(item) for item in set(map(Path, game_files)) if Path(item).is_file()]
    if not existing_files:
        return
    sizes = {item: item.stat().st_size for item in existing_files}
    pending_backup = [
        item for item in existing_files
        if gtav_root is None
        or (str(item.resolve()) not in _session_backed_up and not _already_saved(item, backups_root, gtav_root))
    ]
    need_by_disk: Dict[str, int] = {}
    sample_by_disk: Dict[str, Path] = {}

    def _add(path: Path, amount: int) -> None:
        disk_key = _disk_key(Path(path))
        need_by_disk[disk_key] = need_by_disk.get(disk_key, 0) + amount
        sample_by_disk.setdefault(disk_key, Path(path))

    _add(Path(backups_root), sum(sizes[item] for item in pending_backup))
    def _staging_need(archive: Path) -> int:
        previous = (staging_outputs or {}).get(archive)
        return max(0, sizes[archive] - (previous.stat().st_size if previous is not None and Path(previous).is_file() else 0))

    _add(
        Path(staging_dir) if staging_dir is not None else Path(backups_root),
        sum(_staging_need(item) for item in sizes) + max(0, int(staging_extra_bytes)),
    )
    largest_by_disk: Dict[str, int] = {}
    for item, item_size in sizes.items():
        disk_key = _disk_key(item)
        largest_by_disk[disk_key] = max(largest_by_disk.get(disk_key, 0), item_size)
        sample_by_disk.setdefault(disk_key, item)
    for disk_key, largest_size in largest_by_disk.items():
        need_by_disk[disk_key] = need_by_disk.get(disk_key, 0) + largest_size
    for disk_key, needed_without_margin in need_by_disk.items():
        if needed_without_margin == 0:
            continue
        needed_bytes = needed_without_margin + FREE_SPACE_MARGIN_BYTES
        sample_path = sample_by_disk[disk_key]
        free_bytes = shutil.disk_usage(_existing_ancestor(sample_path)).free
        if free_bytes < needed_bytes:
            raise BackupSpaceError(
                project_i18n.translate(
                    "deploy.backup_no_space",
                    name=", ".join(sorted({item.name for item in existing_files})),
                    need=f"{needed_bytes / 1024 ** 3:.2f}",
                    free=f"{free_bytes / 1024 ** 3:.2f}",
                    path=sample_path,
                )
            )


def backup_before_install(
    game_file: Path,
    backups_root: Path,
    gtav_root: Path,
    copier: Callable[[Path, Path, str], None],
) -> Optional[Path]:
    """Copy `game_file` into the backup set of this run before it is overwritten; returns the copy (or None)."""
    global _session_dir
    game_file = Path(game_file)
    if not game_file.is_file():
        return None
    if not backup_enabled():
        print(project_i18n.translate("deploy.backup_disabled", name=game_file.name), flush=True)
        return None
    resolved_key = str(game_file.resolve())
    if resolved_key in _session_backed_up:
        return None  # the first copy of this run already holds the original
    file_stat = game_file.stat()
    rel_key = _relative_key(game_file, gtav_root)

    for earlier_set in _list_backup_sets(backups_root):
        earlier_files = _read_manifest(earlier_set)
        earlier = (earlier_files or {}).get(rel_key)
        if not earlier:
            continue
        copy_there = earlier_set / rel_key
        if (
            earlier.get("size") == file_stat.st_size
            and earlier.get("mtime_ns") == file_stat.st_mtime_ns
            and copy_there.is_file()
            and copy_there.stat().st_size == file_stat.st_size
        ):
            print(project_i18n.translate("deploy.backup_skip_same", name=rel_key, path=earlier_set.name), flush=True)
            _session_backed_up.add(resolved_key)
            return None
        break  # only the newest backup of this file counts

    free_bytes = shutil.disk_usage(_existing_ancestor(Path(backups_root))).free
    needed_bytes = file_stat.st_size + FREE_SPACE_MARGIN_BYTES
    if _same_volume(game_file, backups_root):
        needed_bytes += file_stat.st_size  # the install then writes a temporary copy of about the same size on this volume
    if free_bytes < needed_bytes:
        raise BackupSpaceError(
            project_i18n.translate(
                "deploy.backup_no_space",
                name=game_file.name,
                need=f"{needed_bytes / 1024 ** 3:.2f}",
                free=f"{free_bytes / 1024 ** 3:.2f}",
                path=backups_root,
            )
        )
    if _session_dir is None:
        _session_dir = _claim_new_set(backups_root)
    backup_file = _session_dir / rel_key
    backup_file.parent.mkdir(parents=True, exist_ok=True)
    print(project_i18n.translate("deploy.backup_start", name=rel_key, path=backup_file), flush=True)
    copier(game_file, backup_file, project_i18n.translate("deploy.backup_label", name=game_file.name))
    if backup_file.stat().st_size != file_stat.st_size:
        raise RuntimeError(project_i18n.translate("deploy.backup_size_mismatch", name=game_file.name, path=backup_file))
    manifest_files = _read_manifest(_session_dir) or {}
    manifest_files[rel_key] = {
        "size": file_stat.st_size,
        "mtime_ns": file_stat.st_mtime_ns,
        "sha256": _file_sha256(backup_file),
    }
    _write_manifest(_session_dir, manifest_files)
    _session_backed_up.add(resolved_key)
    _prune_old_sets(backups_root, _session_dir)
    return backup_file


def space_already_checked() -> bool:
    """True inside a batch whose parent already checked the room for all of it (the slots must not refuse halfway through)."""
    return os.environ.get(SPACE_CHECKED_ENV, "").strip() == "1"


def mark_space_checked() -> None:
    """The batch-wide space check passed: this process and every process it starts (parallel slots) skip their own."""
    os.environ[SPACE_CHECKED_ENV] = "1"


def is_operation_pinned() -> bool:
    return _operation_pinned


def begin_operation() -> None:
    """Start of a command-line run: its batch shares one backup set and one 'installed by this run' memory until the process ends."""
    global _operation_pinned
    reset_session_for_tests()
    os.environ.pop(SPACE_CHECKED_ENV, None)
    _operation_pinned = True


def end_operation() -> None:
    """End of a pinned command-line run (before it hands over to the interactive menu): later operations start clean."""
    global _operation_pinned
    _operation_pinned = False
    os.environ.pop(SPACE_CHECKED_ENV, None)
    reset_session_for_tests()


def start_independent_operation() -> None:
    """Called by every deploy preflight: outside a pinned command-line run (the interactive menu calls builders one after the
    other in one process) each operation starts clean, so a file installed by an earlier one is guarded and backed up again."""
    if not _operation_pinned:
        reset_session_for_tests()


def reset_session_for_tests() -> None:
    """Forget the backup set and the files already copied in this process (used by the regression tests)."""
    global _session_dir
    _session_dir = None
    _session_backed_up.clear()
    _session_installed.clear()
