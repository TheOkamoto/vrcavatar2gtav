"""Replace GTA V Enhanced peds using builder outputs and the game's own component names.

    python replace_avatar.py ig_davenorton player_zero player_one player_two [--dry-run] [--lang auto|pt|en|ja]

Read gen8 assets from <npcs>/<ped> and write OpenRPF archives under <Enhanced>/mods.
Override paths with VRC2GTAV_NPCS_DIR, VRC2GTAV_ENHANCED_DIR, VRC2GTAV_ENHANCED_MODS_DIR,
VRC2GTAV_BLENDER_DIR, VRC2GTAV_RAGE and VRC2GTAV_WORK_DIR.
"""
from __future__ import annotations

import argparse
import base64
import configparser
import contextlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ROOT = REPO.parent  # the work folder: tools/, staging/ and BlenderTools/ live next to the repo
sys.path.insert(0, str(REPO / "scripts" / "common_tools"))

import deploy_safety_helper  # noqa: E402
import terminal_progress  # noqa: E402
try:
    from . import runtime_sync  # noqa: E402
except ImportError:  # run as a script, not as the package
    import runtime_sync  # noqa: E402
import vrc2gtav_i18n as project_i18n  # noqa: E402
from npc_registry_helper import build_rpf7_open_streaming  # noqa: E402

NPCS = Path(os.environ.get("VRC2GTAV_NPCS_DIR", ROOT / "npcs"))
ENHANCED = Path(os.environ.get("VRC2GTAV_ENHANCED_DIR", r"E:\GTAVEnhanced"))
MODS = Path(os.environ.get("VRC2GTAV_ENHANCED_MODS_DIR", ENHANCED / "mods"))
PLUGIN_DIR = Path(os.environ.get("VRC2GTAV_ENHANCED_ASI_DIR") or REPO / "enhanced" / "runtime")  # the compiled plugins that go with this code
ENHANCED_EXE = ENHANCED / "GTA5_Enhanced.exe"
BODY = "uppr_000_u.ydd"
ATLAS = "uppr_diff_000_a_uni.ytd"
UPPER_BODY = re.compile(r"^uppr_\d+_[a-z]+(_\d+)?\.ydd$", re.IGNORECASE)
UPPER_ATLAS = re.compile(r"^uppr_diff_\d+_[a-z]_[a-z]+\.ytd$", re.IGNORECASE)
BLENDER = Path(os.environ.get("VRC2GTAV_BLENDER_DIR") or next(
    (candidate for candidate in (ROOT / "BlenderTools" / "blender-4.0.2-windows-x64", ROOT.parent / "BlenderTools" / "blender-4.0.2-windows-x64")
     if (candidate / "4.0" / "python" / "bin" / "python.exe").is_file()),
    ROOT / "BlenderTools" / "blender-4.0.2-windows-x64"))
RAGE = Path(os.environ.get("VRC2GTAV_RAGE", ROOT / "tools" / "rage.exe"))
WORK = Path(os.environ.get("VRC2GTAV_WORK_DIR", ROOT / "staging" / "enhanced_work"))
# Largest atlas side written (0 keeps the original size). Michael's 8192 atlas is suspected to be refused by Enhanced.
MAX_ATLAS_SIDE = int(os.environ.get("VRC2GTAV_MAX_ATLAS", "4096"))

# ped prefix -> (outer archive, nested archive holding the ped folders)
KINDS = {
    "ig_": ("x64e.rpf", "models/cdimages/streamedpeds_ig.rpf"),
    "player_": ("x64v.rpf", "models/cdimages/streamedpeds_players.rpf"),
}


def message(key, **values):
    return project_i18n.translate("enhanced." + key, **values)


def say(percent: float, text: str) -> None:
    print(f"[PROGRESS pct={percent:.1f}] {text}", flush=True)


def rage(*args) -> None:
    env = dict(os.environ, RAGE_NO_UPDATE_CHECK="1")
    terminal_progress.run_child([str(RAGE), "--exe", str(ENHANCED_EXE), *map(str, args)], env=env, check=True)


def build_dummy_texture(target: Path) -> None:
    """Use the builder's black 16x16 RGB PNG without requiring Pillow in the CLI."""
    image = target.with_name("vrc2gtav_dummy_blank.png")
    image.write_bytes(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAEElEQVR4nGNgGAWjYBTAAAADEAABPywr7AAAAABJRU5ErkJggg=="
    ))
    rage("textures", "build", "--mips", "1", "-o", target, image)


def package_dir(ped: str, packages=None) -> Path:
    return packages[ped][0] if packages is not None else NPCS / ped / "5_rpf_package"


def body_name(ped: str, packages=None) -> str:
    """The torso drawable the avatar was built as: ig_davenorton and ig_molly use uppr_000_u, ig_amandatownley uppr_000_r. The Legacy
    package holds exactly the primary drawable, so its name is the game's own component name for this ped."""
    names = sorted(path.name for path in package_dir(ped, packages).glob("uppr_*.ydd") if UPPER_BODY.match(path.name))
    if len(names) > 1:
        # a leftover drawable from another build would silently become the body (pose, draw filter and every outfit copy follow it)
        raise ValueError(f"{ped}: the package holds more than one torso drawable ({', '.join(names)}); keep only the one the builder exported")
    return names[0] if names else BODY


def atlas_name(ped: str, enhanced_files: Path = None) -> str:
    """The first torso atlas of the ped in the game (uppr_diff_000_a_uni for most, uppr_diff_000_a_whi for ig_amandatownley and ig_wade)."""
    if enhanced_files is not None and (enhanced_files / ped).is_dir():
        found = sorted(path.name for path in (enhanced_files / ped).glob("uppr_diff_000_a_*.ytd"))
        if found:
            return found[0]
    return ATLAS


def avatar_inputs(ped: str, packages=None, atlas_slot: str = None) -> dict:
    avatar = NPCS / ped
    package = avatar / "5_rpf_package"
    # Prefer the builder's live atlas over a potentially older copy in an exported package.
    atlas = avatar / "3_textures_gtav" / f"{ped}_atlas.ytd"
    if packages is not None:
        package, atlas = packages[ped]
    if not atlas.is_file():
        packed = package / atlas.name
        if not packed.is_file():
            raise SystemExit(f"missing build input: {atlas} or {packed}")
        atlas = packed
    body = body_name(ped, packages)
    return {
        f"{ped}.yft": package / f"{ped}.yft",
        f"{ped}/{body}": package / body,
        f"{ped}/{atlas_slot or ATLAS}": atlas,
    }


def replacement_sources(ped: str, enhanced_files: Path, dummies: dict, packages=None) -> dict:
    """Only replace slots present in the Enhanced archive. Preserve metadata and cloth."""
    body, atlas_slot = body_name(ped, packages), atlas_name(ped, enhanced_files)
    sources = avatar_inputs(ped, packages, atlas_slot)
    for rel in sources:
        if not (enhanced_files / rel).is_file():
            raise SystemExit(f"missing Enhanced slot: {rel}")
    for component in sorted((enhanced_files / ped).iterdir()):
        suffix = component.suffix.lower()
        if not (suffix in dummies and component.is_file()):
            continue
        # Every torso slot (alternate outfits too) shows the avatar, as the Legacy mod does; everything else is emptied.
        if UPPER_BODY.match(component.name):
            sources[f"{ped}/{component.name}"] = sources[f"{ped}/{body}"]
        elif UPPER_ATLAS.match(component.name):
            sources[f"{ped}/{component.name}"] = sources[f"{ped}/{atlas_slot}"]
        else:
            sources.setdefault(f"{ped}/{component.name}", dummies[suffix])
    return sources


def run_worker(job: dict) -> None:
    job_file = WORK / f"job_{job['ped']}.json"
    job_file.write_text(json.dumps(job), encoding="utf-8")
    env = dict(os.environ, VRC2GTAV_GEN9_SITE=str(BLENDER / "4.0" / "config" / "sollumz" / "data" / "lib" / "python3.10" / "site-packages"))
    command = [str(BLENDER / "4.0" / "python" / "bin" / "python.exe"), "-I", "-B", str(Path(__file__).with_name("gen9_worker.py")), str(job_file)]
    terminal_progress.run_child(command, env=env, check=True)


_dlc_cache = {}  # the overrides of one operation: the search runs the RAGE over every pack, the early check and the build share it


def find_dlc_overrides(peds: list) -> dict:
    """Online DLC packs hold their own copies of some ped files (Trevor's head is in mpPatchesNG) and win over the base archive.
    Returns {dlc.rpf path: {nested archive: [ped file path inside it]}}. A search the RAGE could not make is an error, not "no overrides"."""
    packs = sorted((ENHANCED / "update" / "x64" / "dlcpacks").glob("*/dlc.rpf"))
    key = (str(ENHANCED), str(RAGE), tuple(sorted(peds)), tuple((str(pack), pack.stat().st_size, pack.stat().st_mtime_ns) for pack in packs))
    if key not in _dlc_cache:
        found: dict = {}
        env = dict(os.environ, RAGE_NO_UPDATE_CHECK="1")
        for dlc in packs:
            for ped in peds:
                result = subprocess.run([str(RAGE), "--exe", str(ENHANCED_EXE), "search", str(dlc), f"{ped}/"],
                                        env=env, capture_output=True, text=True, errors="replace")
                if result.returncode != 0:  # no match is code 0; a pack the RAGE cannot read is not
                    print(message("dlc_search_failed", path=dlc, ped=ped, error=(result.stderr or result.stdout).strip()[:300]), flush=True)
                    raise SystemExit(1)
                for line in result.stdout.splitlines():
                    inside = line.split("dlc.rpf:dlc.rpf/", 1)
                    if len(inside) != 2 or f"/{ped}/" not in inside[1] or not inside[1].lower().endswith((".ydd", ".ytd")):
                        continue
                    nested, _, rel = inside[1].partition(f".rpf/{ped}/")
                    found.setdefault(dlc, {}).setdefault(nested + ".rpf", []).append(f"{ped}/{rel}")
        _dlc_cache[key] = found
    return {dlc: {nested: list(files) for nested, files in nested_map.items()} for dlc, nested_map in _dlc_cache[key].items()}


def override_dlc_packs(peds: list, samples: dict, report=say, overrides=None) -> None:
    """Write mods/update/x64/dlcpacks/<pack>/dlc.rpf for every pack that overrides one of the peds, with those files emptied."""
    if overrides is None:
        overrides = find_dlc_overrides(peds)
    if not overrides:
        return
    for index, (dlc, nested_map) in enumerate(overrides.items()):
        pack = dlc.parent.name
        report(95.0 + 4 * index / len(overrides), f"{pack}: " + message("dlc", count=sum(map(len, nested_map.values()))))
        work = WORK / f"dlc_{pack}"
        outer_dir = work / "outer"
        existing = MODS / dlc.relative_to(ENHANCED)
        rage("extract", "-o", outer_dir, existing if existing.is_file() else dlc)
        for nested, files in nested_map.items():
            nested_file = outer_dir / nested
            nested_dir = work / "nested"
            rage("extract", "-o", nested_dir, nested_file)
            blank = work / "blank"
            job = {"ped": f"dlc_{pack}", "blank": True, "out": str(blank), "files": files,
                   "dummies": samples}
            run_worker(job)
            for rel in files:
                shutil.copyfile(blank / rel, nested_dir / rel)
            build_rpf7_open_streaming(nested_file, nested_dir)
            shutil.rmtree(nested_dir, ignore_errors=True)
        target = MODS / "update" / "x64" / "dlcpacks" / pack / "dlc.rpf"
        target.parent.mkdir(parents=True, exist_ok=True)
        publish(target, outer_dir)
        report(95.0 + 4 * (index + 1) / len(overrides), message("write", size=round(target.stat().st_size / 1e6), path=target))
        shutil.rmtree(work, ignore_errors=True)


EDITION_BACKUPS = "enhanced"  # the Legacy and the Enhanced name the same archive `mods/x64v.rpf`: their backups never share a folder
GIB = 1 << 30


def backups_base():
    """The `backups` folder of vrc2gtav.cfg (`<work>/backups` without a config)."""
    try:
        import vrc2gtav_paths
        return vrc2gtav_paths.get_backups_dir()
    except (ImportError, KeyError, OSError, ValueError, RuntimeError, configparser.Error):
        return WORK.parent / "backups"


def backups_dir():
    """Where the mod archives a publish replaces are saved: always in a subfolder of the Enhanced, so the retention of one edition never
    prunes the copies of the other."""
    return backups_base() / EDITION_BACKUPS


def runtime_backups_dir():
    """The run-time files have a backup root of their own: the retention of the helper keeps a whole set alive for as long as it holds the
    newest copy of ANY file, so a small file that rarely changes would keep the sets with the multi-GB archives alive."""
    return backups_base() / (EDITION_BACKUPS + "_runtime")


def copy_with_progress(source, copy, label):
    """The copy of the Legacy deploy: a temporary name, progress bar and speed, clean-up when it fails."""
    import repack_and_deploy_everything as legacy_deploy
    legacy_deploy.copy_file_with_progress(source, copy, label)


def replace_with_retry(temporary, target):
    """os.replace that waits out a short lock on the target (antivirus, the game), like the Legacy deploy."""
    import repack_and_deploy_everything as legacy_deploy
    legacy_deploy.replace_file_with_retry(temporary, target)


@contextlib.contextmanager
def own_backup_set():
    """The helper keeps ONE backup set per process, whatever the root. The run-time files have a root of their own (their retention must
    not keep the sets of the archives alive), so while they are saved the helper starts from no set, and gets its set back afterwards."""
    saved = deploy_safety_helper._session_dir
    deploy_safety_helper._session_dir = None
    try:
        yield
    finally:
        deploy_safety_helper._session_dir = saved


def save_previous_mod(target):
    """Same safety net as the Legacy deploy (deploy_safety_helper): the archive about to be replaced goes into this operation's backup
    set (manifest with SHA-256, `--no-backup` / VRC2GTAV_NO_BACKUP turn it off). A refusal raises before the old mod is touched."""
    deploy_safety_helper.backup_before_install(target, backups_dir(), ENHANCED, copy_with_progress)


def runtime_root():
    """The folder the plugins and their data live in: the folder that holds the mods folder, or VRC2GTAV_ENHANCED_RUNTIME_DIR."""
    explicit = os.environ.get("VRC2GTAV_ENHANCED_RUNTIME_DIR", "").strip()
    return Path(explicit) if explicit else MODS.parent


def refuse(key, **values):
    print(message(key, **values), flush=True)
    raise SystemExit(1)


def check_runtime_root():
    """A mods folder that is not named `mods` (a test copy beside the real one) would send the run-time files to the folder it shares with
    other mods folders, the game's own among them: it must say where they go."""
    if not os.environ.get("VRC2GTAV_ENHANCED_RUNTIME_DIR", "").strip() and MODS.name.lower() != "mods":
        refuse("runtime_root_ambiguous", mods=MODS, parent=MODS.parent)


def exe_is_locked():
    """A running exe cannot be opened for writing: the answer when the process list is not available."""
    try:
        with open(ENHANCED_EXE, "r+b"):
            return False
    except FileNotFoundError:
        return False
    except OSError:
        return True


def game_is_running():
    """GTA5_Enhanced.exe locks the archives and the plugins: nothing is replaced while it runs. When the process list cannot be read
    (a policy, a missing tasklist) the lock on the exe answers, so a failed query never reads as "closed"."""
    if os.name != "nt":
        return False
    try:
        result = subprocess.run(["tasklist", "/FI", "IMAGENAME eq GTA5_Enhanced.exe", "/NH"], capture_output=True, text=True,
                                errors="replace", timeout=30)
        if result.returncode == 0:
            return "gta5_enhanced.exe" in result.stdout.lower()
    except (OSError, subprocess.SubprocessError):
        pass
    return exe_is_locked()


def check_game_closed():
    if game_is_running():
        refuse("game_running")


def disk_free(path):
    """Free bytes of the disk `path` is (or would be) on."""
    probe = Path(path)
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    return shutil.disk_usage(probe).free


def volume_of(path):
    """Which disk `path` is (or would be) on: what two paths must share to compete for the same free space."""
    probe = Path(path)
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    return os.stat(probe).st_dev


class Room:
    """What a batch needs, disk by disk: every part is added first and the disks are judged once, so two parts that live on the same disk
    (the game, the backups and the work folder often are) are never each compared with the whole free space."""

    def __init__(self):
        self.disks = {}

    def add(self, path, amount, what):
        if amount > 0:
            disk = self.disks.setdefault(volume_of(path), {"path": Path(path), "parts": {}})
            disk["parts"][what] = disk["parts"].get(what, 0) + int(amount)

    def check(self):
        for disk in self.disks.values():
            needed = sum(disk["parts"].values()) + GIB
            free = disk_free(disk["path"])
            if free < needed:
                refuse("no_room", what=", ".join(disk["parts"]), path=disk["path"], need=f"{needed / GIB:.1f}", free=f"{free / GIB:.1f}")


def check_room(path, needed, what):
    """`needed` bytes (and a margin) on the disk of `path`, or the build is refused before it changes anything."""
    room = Room()
    room.add(path, needed, what)
    room.check()


def pending_backup(path, base, game_root):
    """The file has no copy in the current backup set yet (a backup is skipped for a file that was already saved)."""
    return not (str(Path(path).resolve()) in getattr(deploy_safety_helper, "_session_backed_up", ())
                or deploy_safety_helper._already_saved(Path(path), base, game_root))


def kind_of(ped):
    return next((KINDS[prefix] for prefix in KINDS if ped.startswith(prefix)), None)


def check_room_for_batch(existing, new_ones, staging, runtime, regenerate=0):
    """Before anything is written, the room for the whole batch, disk by disk and in one account:
    - the backups of every archive and run-time file about to be replaced (when the backup is on);
    - the extractions of the work folder (about one and a half times the archives, those that do not exist yet counted as the originals);
    - one temporary new archive beside the largest target, and the archives that do not exist yet (about as big as the originals);
    - the run-time data files: made in the work folder, copied beside the installed ones (`regenerate` bytes, both places)."""
    room = Room()
    sizes = {archive: archive.stat().st_size for archive in existing}
    originals = {archive: ENHANCED / archive.relative_to(MODS) for archive in new_ones}
    newcomers = sum(original.stat().st_size for original in originals.values() if original.is_file())
    if deploy_safety_helper.backup_enabled():
        room.add(backups_dir(), sum(size for archive, size in sizes.items() if pending_backup(archive, backups_dir(), ENHANCED)), "the backups")
        room.add(runtime_backups_dir(), sum(path.stat().st_size for path in runtime if pending_backup(path, runtime_backups_dir(), runtime_root())),
                 "the run-time backups")
    room.add(staging, int((sum(sizes.values()) + newcomers) * 1.5), "the work folder")
    room.add(MODS, max(sizes.values(), default=0) + newcomers, "the mods folder")
    room.add(runtime_root(), regenerate, "the run-time files")
    room.add(staging, regenerate, "the run-time files being built")
    room.check()


def protect_batch(archives, runtime=(), staging=None, regenerate=0):
    """Before anything is built or written: the room for the whole batch and a backup of every file it will replace (archives and run-time
    files). A refusal then comes before the first change, never between two archives of the same batch."""
    archives = list(dict.fromkeys(archives))
    runtime = [path for path in dict.fromkeys(runtime) if path.is_file()]
    existing = [archive for archive in archives if archive.is_file()]
    check_room_for_batch(existing, [archive for archive in archives if not archive.is_file()], staging or WORK, runtime, regenerate)
    if deploy_safety_helper.backup_enabled():
        for archive in existing:
            save_previous_mod(archive)
        with own_backup_set():
            for path in runtime:
                deploy_safety_helper.backup_before_install(path, runtime_backups_dir(), runtime_root(), copy_with_progress)


# ---- the registry of what the builder installed ---------------------------------------------------------------------------------------------

REGISTRY_NAME = "vrc2gtav_peds.json"
RESTORE_SHARE = 88.0  # the archives take the first part of the bar of a restore, the run-time files the rest


def registry_entries():
    """{ped: {"fingerprint": str or None, "char_id": int or None}} of what the builder installed. Older files hold a list of peds, or
    {ped: fingerprint}; a file that cannot be read is refused (reading it as "nothing installed" would let a restore wipe the data)."""
    path = MODS / REGISTRY_NAME
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text("utf-8-sig"))
        if isinstance(data, list):
            return {str(ped): {"fingerprint": None, "char_id": None} for ped in data}
        entries = {}
        for ped, value in dict(data).items():
            value = value if isinstance(value, dict) else {"fingerprint": value}
            entries[str(ped)] = {"fingerprint": value.get("fingerprint"), "char_id": value.get("char_id")}
        return entries
    except (OSError, ValueError, TypeError, AttributeError) as problem:
        refuse("registry_unreadable", path=path, reason=str(problem))


def registry():
    """{ped: fingerprint of the package it was installed from (None for a ped registered before fingerprints existed)}."""
    return {ped: entry["fingerprint"] for ped, entry in registry_entries().items()}


def registered_ids():
    """{ped: character id the avatar was installed with} (only the ones that were recorded)."""
    return {ped: entry["char_id"] for ped, entry in registry_entries().items() if entry["char_id"]}


def tracked():
    return set(registry())


def installed_registry():
    """The registry without the avatars whose archive is not in the mods folder any more (deleted by hand): they are not installed, and
    keeping them would ask for their packages and rebuild the data of avatars that are gone."""
    entries = registry_entries()
    gone = {ped for ped in entries if kind_of(ped) and not (MODS / kind_of(ped)[0]).is_file()}
    if gone:
        print(message("registry_forgotten", peds=", ".join(sorted(gone)), archive=", ".join(sorted({kind_of(ped)[0] for ped in gone}))), flush=True)
    return {ped: entry["fingerprint"] for ped, entry in entries.items() if ped not in gone}


def remember(peds, remove=False, fingerprints=None, ids=None):
    """Writes the registry (a new file renamed over the old one: an interrupted write leaves the old registry). A ped given without a
    fingerprint keeps the one it had, unless `fingerprints` names it (None: installed without a package)."""
    entries = registry_entries()
    for ped in peds:
        if remove:
            entries.pop(ped, None)
        else:
            entry = entries.get(ped, {"fingerprint": None, "char_id": None})
            if fingerprints is not None or ids is not None:
                entry = {"fingerprint": (fingerprints or {}).get(ped, entry["fingerprint"]), "char_id": (ids or {}).get(ped, entry["char_id"])}
            entries[ped] = entry
    MODS.mkdir(parents=True, exist_ok=True)  # restoring before any install has no mods folder
    path = MODS / REGISTRY_NAME
    temporary = path.with_name(path.name + ".new")
    temporary.write_text(json.dumps(dict(sorted(entries.items()))), encoding="utf8")
    replace_with_retry(temporary, path)


def project_npcs_dir():
    """Where the builder keeps the package of every avatar it made: `<project root>/npcs` (the Enhanced project root in the Enhanced mode)."""
    import vrc2gtav_paths
    return Path(vrc2gtav_paths.get_project_root()) / "npcs"


def runtime_plan(npcs_dir, batch, building=False, filters=True, recorded=None):
    """The avatars the run-time data must describe: every one the registry knows plus the batch, each with its package folder.

    Returns (entries, problems); problems is {"missing": [no package], "changed": [package no longer the one that was installed],
    "unusable": [batch avatars without a draw filter]}. `building` is the check before the build: the packages of the batch do not exist
    yet. `filters` False is the check right after the export, before the conversion has made the draw filter of the batch (the avatars
    that are installed already have theirs and are always judged with it). `recorded` is the registry to use (default: what is installed)."""
    recorded = installed_registry() if recorded is None else recorded
    entries, problems = [], {"missing": [], "changed": [], "unusable": []}
    for ped in sorted(set(recorded) | set(batch), key=runtime_sync.avatar_order):
        folder = Path(npcs_dir) / ped
        if building and ped in batch:
            continue
        in_batch = ped in batch
        if not runtime_sync.is_usable(folder, filters=False):
            problems["missing"].append(ped)
            continue
        if (filters or not in_batch) and not runtime_sync.is_usable(folder):
            problems["unusable" if in_batch else "missing"].append(ped)
            continue
        if not in_batch and recorded.get(ped):
            try:
                same = runtime_sync.package_fingerprint(folder) == recorded[ped]
            except (OSError, ValueError):
                same = False
            if not same:
                problems["changed"].append(ped)
                continue
        entries.append((ped, folder))
    return entries, problems


def describe_problems(problems):
    pieces = [message("runtime_problem_" + kind, peds=", ".join(peds)) for kind, peds in problems.items() if peds]
    return "; ".join(pieces)


def check_registered_archives(groups, batch):
    """The registry lists avatars of an archive the mods folder no longer has: building another one alone would start from the original
    archive and send them back to the originals without a word."""
    recorded = set(registry())
    for (outer, _nested), group in groups.items():
        if not (MODS / outer).is_file():
            lost = sorted(ped for ped in recorded - set(batch) if kind_of(ped) == kind_of(group[0]))
            if lost:
                refuse("installed_archive_missing", archive=MODS / outer, peds=", ".join(lost), batch=", ".join(group))


def fingerprints_of(peds, packages):
    """{ped: fingerprint} of the packages the batch is installed from (what `runtime_plan` compares later). A package whose fingerprint
    cannot be made is refused: installing it would keep the fingerprint of the avatar it replaces."""
    found = {}
    for ped in peds:
        try:
            found[ped] = runtime_sync.package_fingerprint(packages[ped][0].parent)
        except (KeyError, OSError, ValueError) as problem:
            refuse("runtime_invalid", reason=f"{ped}: {problem}")
    return found


def refuse_runtime(refusal):
    refuse(refusal.key, **refusal.values)


def precheck_runtime(packages, batch, stage="final"):
    """Everything about the run-time data that can be known before a byte is written: the packages, the limits, the avatars the installed
    data speaks of. The stages: "early" is the start of the builder, before the packages of the batch exist; "start" is right after the
    export, before the conversion has made their draw filters; "final" is after the conversion, with the filters the plugin will read."""
    root = runtime_root()
    npcs_dir = project_npcs_dir() if packages is None else next(iter(packages.values()))[0].parent.parent
    recorded = installed_registry()
    entries, problems = runtime_plan(npcs_dir, set(batch), building=stage == "early", filters=stage == "final", recorded=recorded)
    if any(problems.values()):
        refuse("runtime_incomplete", problems=describe_problems(problems), path=npcs_dir)
    try:
        if stage == "early":
            names = set(recorded) | set(batch)
            if len(names) > runtime_sync.MAX_AVATARS:
                raise runtime_sync.RuntimeRefused("runtime_invalid", reason=f"{len(names)} avatars (the data files hold 1 to {runtime_sync.MAX_AVATARS})")
            runtime_sync.check_covered(root, names, known_ids=registered_ids())
        elif entries:
            runtime_sync.validate(root, entries, known_ids=registered_ids(), filters=stage == "final")
    except runtime_sync.RuntimeRefused as refusal:
        refuse_runtime(refusal)
    return entries


def runtime_generator(entries, scratch):
    return runtime_sync.generate_data(entries, scratch, run=terminal_progress.run_child)


def report_sync(result):
    print(message("runtime_done", files=", ".join(result["changed"])) if result["changed"] else message("runtime_nothing"), flush=True)
    for name in result["missing_plugins"]:
        print(message("runtime_plugin_missing", name=name, path=PLUGIN_DIR, builder=runtime_sync.PLUGIN_BUILDERS[name]), flush=True)
    for name, error in result.get("warnings", ()):
        print(message("runtime_cleanup_warning", name=name, error=error), flush=True)


def regenerate_bytes(count):
    """About how many bytes the data files of `count` avatars take (made in the work folder, copied into the game folder)."""
    return runtime_sync.estimate_data_bytes(count, runtime_root()) if count else 0


def learn_registry(entries):
    """After a successful sync the avatars registered without a fingerprint or a character id (older registries) get them: from then on a
    package that no longer matches is noticed."""
    known = registry_entries()
    missing = [ped for ped, _folder in entries if ped in known and (not known[ped]["fingerprint"] or not known[ped]["char_id"])]
    if not missing:
        return
    folders = dict(entries)
    try:
        ids = runtime_sync.entry_char_ids([(ped, folders[ped]) for ped in missing])
        prints = {ped: runtime_sync.package_fingerprint(folders[ped]) for ped in missing}
    except (OSError, ValueError, runtime_sync.RuntimeRefused):
        return  # nothing to learn from: the next build tries again
    remember(missing, fingerprints=prints, ids=ids)


def sync_runtime_files(packages, batch, report=say, expected=None, known_ids=None):
    """After the archives: the data files, draw filter, chains, point of view, ini and plugins of the game folder, for EVERY installed avatar.

    The data of all avatars is in the same files, so they are rebuilt from the package of each one in the builder folder. The start of the
    operation already refused what it could (`precheck_runtime`); what still fails here fails with a message, the files as they were.
    `expected` is {ped: fingerprint} of the batch as it was judged before the archives were written: a package that changed since is refused."""
    if packages is None:  # the Gen8 conversion and the direct script have no packages
        print(message("runtime_direct"), flush=True)
        return
    root = runtime_root()
    npcs_dir = next(iter(packages.values()))[0].parent.parent
    try:
        entries, problems = runtime_plan(npcs_dir, set(batch))
        if any(problems.values()):
            raise runtime_sync.RuntimeRefused("runtime_incomplete", problems=describe_problems(problems), path=npcs_dir)
        if expected:
            now = {ped: runtime_sync.package_fingerprint(Path(npcs_dir) / ped) for ped in expected}
            changed = sorted(ped for ped in expected if now[ped] != expected[ped])
            if changed:
                raise runtime_sync.RuntimeRefused("runtime_changed", peds=", ".join(changed))
        print(message("runtime_sync", count=len(entries), path=root), flush=True)
        steps = {"generate": message("runtime_step_generate", count=len(entries)), "publish": message("runtime_step_publish")}

        def progress(fraction, step_name):
            report(99.0 + 0.9 * fraction, steps[step_name])  # the last part of the bar: the data files are the long part of it

        result = runtime_sync.sync_runtime(root, entries, PLUGIN_DIR, generate=runtime_generator, replace=replace_with_retry, progress=progress,
                                           known_ids=known_ids, scratch_parent=WORK / "runtime_data")
    except runtime_sync.RuntimeRefused as refusal:
        refuse("runtime_failed", reason=message(refusal.key, **refusal.values), path=root)
    except (OSError, ValueError, subprocess.CalledProcessError) as failure:
        refuse("runtime_failed", reason=str(failure), path=root)
    report_sync(result)
    learn_registry(entries)


def runtime_after_restore(removed, before, ids_before, report=None):
    """A restored avatar leaves the run-time data. `before` is the registry as it was when the restore began (a registry that was empty
    proves nothing about the data files: nothing is removed on its word) and `ids_before` the ids it recorded.

    The files are made again from the avatars that remain; taken away only when the registry did list avatars, none remains and the
    installed data speaks of nothing but them. When that cannot be done the chains and the point of view of the restored peds are at
    least taken out, together or not at all, and the reason is told. Returns 0, or 1 when even that failed.
    `report(percent, text)` moves the bar through the last part of the restore (RESTORE_SHARE to 100)."""
    root = runtime_root()
    remaining = installed_registry()
    reason = ""
    tell = report or (lambda _percent, _text: None)
    try:
        if not before:
            reason = message("runtime_reason_unregistered")
        else:
            try:  # does the installed data speak of anything beyond the avatars that were just restored?
                runtime_sync.check_covered(root, [], {}, dropping=set(before), known_ids=ids_before)
            except runtime_sync.RuntimeRefused as refusal:
                reason = message("runtime_reason_unmanaged", names=refusal.values.get("names", ""))
        if not reason and not remaining:
            tell(RESTORE_SHARE + 4, message("runtime_step_publish"))
            gone = runtime_sync.remove_runtime_data(root, replace=replace_with_retry)
            if gone:
                print(message("runtime_removed", files=", ".join(gone)), flush=True)
            return 0
        if not reason:
            entries, problems = runtime_plan(project_npcs_dir(), set(), recorded=remaining)
            if any(problems.values()):
                reason = describe_problems(problems)
            else:
                steps = {"generate": message("runtime_step_generate", count=len(entries)), "publish": message("runtime_step_publish")}

                def progress(fraction, step_name):
                    tell(RESTORE_SHARE + (99.5 - RESTORE_SHARE) * fraction, steps[step_name])

                report_sync(runtime_sync.sync_runtime(root, entries, PLUGIN_DIR, generate=runtime_generator, replace=replace_with_retry,
                                                      dropping=set(removed), known_ids=ids_before, scratch_parent=WORK / "runtime_data",
                                                      progress=progress))
                return 0
    except runtime_sync.RuntimeRefused as refusal:
        reason = message(refusal.key, **refusal.values)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as failure:
        reason = str(failure) or type(failure).__name__
    tell(RESTORE_SHARE + 4, message("runtime_step_publish"))
    try:
        changed = runtime_sync.strip_peds(root, set(removed), replace=replace_with_retry)
    except (OSError, ValueError, runtime_sync.RuntimeRefused) as failure:
        print(message("runtime_restore_failed", peds=", ".join(removed), path=root, reason=f"{reason}; {failure}"), flush=True)
        return 1
    print(message("runtime_stripped", peds=", ".join(removed), files=", ".join(changed) or "-", reason=reason), flush=True)
    return 0


def early_preflight(options, peds):
    """At the start of the builder, before the (long) build, with the peds the common builder resolved from its own arguments: what already
    tells that the install would be refused. The same checks run again when the packages exist (`precheck_runtime`) and before every
    write (`protect_batch`), but a refusal here costs no build."""
    if not peds:
        return
    say(0.2, message("preflight_check", count=len(peds)))  # the bar starts moving before the checks that take a while
    check_game_closed()
    check_runtime_root()
    groups = group_peds(peds)
    check_registered_archives(groups, peds)
    precheck_runtime(None, peds, "early")
    say(0.6, message("preflight_dlc"))
    overrides = find_dlc_overrides(peds)
    archives = list(dict.fromkeys([MODS / outer for outer, _nested in groups] + [MODS / dlc.relative_to(ENHANCED) for dlc in overrides]))
    count = len(set(installed_registry()) | set(peds))
    check_room_for_batch([archive for archive in archives if archive.is_file()], [archive for archive in archives if not archive.is_file()], WORK,
                         runtime_sync.runtime_files(runtime_root()), regenerate_bytes(count))


def publish(target, folder):
    """Keep the existing mod intact on a failed repack, and save it before the new one replaces it (already done for a batch)."""
    if target.resolve() == (ENHANCED / target.relative_to(MODS)).resolve():
        raise ValueError("Enhanced mods must be separate from the game archives")
    with tempfile.TemporaryDirectory(dir=target.parent) as scratch:
        output = Path(scratch) / target.name
        build_rpf7_open_streaming(output, folder)  # a failed repack costs no backup and leaves the old mod alone
        save_previous_mod(target)
        replace_with_retry(output, target)
    deploy_safety_helper.mark_installed(target)


def restore(all_peds, names, dry):
    """One operation: its backups share a set, and a refusal for lack of room comes before the first archive is touched."""
    deploy_safety_helper.begin_operation()
    try:
        return restore_peds(all_peds, names, dry)
    finally:
        _dlc_cache.clear()
        deploy_safety_helper.end_operation()


def restore_peds(all_peds, names, dry):
    peds = sorted(tracked()) if all_peds else [ped.strip() for ped in names.split(",") if ped.strip()]
    groups = group_peds(peds)
    if not groups or dry:
        return 0
    check_game_closed()
    check_runtime_root()  # a mods folder that is a copy would send the run-time files of the restore to the folder of the real game
    before, ids_before = set(installed_registry()), registered_ids()
    # Only touch the requested components. Keep other characters in the same RPF.
    changes = {}
    for (outer, nested), group in groups.items():
        changes[ENHANCED / outer] = {nested: [pattern for ped in group
                                            for pattern in (ped + ".yft", ped + "/*.ydd", ped + "/*.ytd")]}
    changes.update(find_dlc_overrides(peds))
    targets = {original: MODS / original.relative_to(ENHANCED) for original in changes}
    for original, target in targets.items():
        if not target.is_file():
            print(message("restore_skipped", archive=target, peds=", ".join(peds)), flush=True)
    # the extractions of a restore are made inside the mods folder: that is the disk whose room matters; an archive that is not installed
    # is skipped below, so it costs nothing
    protect_batch([target for target in targets.values() if target.is_file()], runtime_sync.runtime_files(runtime_root()), staging=MODS,
                  regenerate=regenerate_bytes(len(before - set(peds))))
    existing = [original for original in changes if targets[original].is_file()]
    steps_total, steps_done = max(1, 3 * len(existing)), 0

    def tick(target, text):
        nonlocal steps_done
        say(RESTORE_SHARE * steps_done / steps_total, f"{target.name}: {message(text)}")
        steps_done += 1

    for original in existing:
        archives, target = changes[original], targets[original]
        with tempfile.TemporaryDirectory(dir=MODS) as temp:
            outer = Path(temp) / "outer"
            vanilla = Path(temp) / "vanilla"
            tick(target, "read")
            rage("extract", "-o", outer, target)
            tick(target, "replace")
            for index, (nested, patterns) in enumerate(archives.items()):
                rage("extract", "-o", vanilla, original, nested)
                directory = Path(temp) / str(index)
                rage("extract", "-o", directory, outer / nested)
                clean = Path(temp) / f"clean{index}"
                for pattern in patterns:
                    rage("extract", "-o", clean, vanilla / nested, pattern)
                shutil.copytree(clean, directory, dirs_exist_ok=True)
                build_rpf7_open_streaming(outer / nested, directory)
            tick(target, "pack")
            publish(target, outer)
    remember(peds, remove=True)
    code = runtime_after_restore(peds, before, ids_before, say)
    if code == 0:
        say(100.0, message("done"))  # only now: the run-time files are the last thing a restore does
    return code


def main(argv: list) -> int:
    project_i18n.set_active_language(cli_args=argv)
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--lang", choices=("auto", *project_i18n.SUPPORTED_LANGUAGES),
                        help=project_i18n.translate("common.language_option_help"))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-backup", action="store_true",
                        help="Do not copy the mod archives into backups/ before they are replaced (same switch as the builder).")
    parser.add_argument("peds", nargs="*")
    options = parser.parse_intermixed_args(argv)
    if options.no_backup:
        deploy_safety_helper.disable_backup()
    dry = options.dry_run
    peds = list(dict.fromkeys(options.peds))
    if not peds:
        print(__doc__)
        return 2
    try:
        with terminal_progress.progress_bar(lambda: project_i18n.translate("progress.bar_label")):
            return replace(peds, dry=dry)
    except deploy_safety_helper.BackupSpaceError as refusal:
        print(refusal, flush=True)  # a refusal of the backup is a message, not a traceback
        return 1


def group_peds(peds):
    groups: dict = {}
    for ped in peds:
        kind = next((kind_prefix for kind_prefix in KINDS if ped.startswith(kind_prefix)), None)
        if kind is None or not ped.replace("_", "").isalnum():
            raise SystemExit(f"unsupported ped '{ped}' (supported prefixes: {', '.join(KINDS)})")
        groups.setdefault(KINDS[kind], []).append(ped)

    return groups


def replace(peds, *, dry=False, packages=None, loose=False):
    """One operation: its backups share a set, and a refusal for lack of room comes before the first archive is touched."""
    deploy_safety_helper.begin_operation()
    try:
        return replace_peds(peds, dry=dry, packages=packages, loose=loose)
    finally:
        _dlc_cache.clear()
        deploy_safety_helper.end_operation()


def replace_peds(peds, *, dry=False, packages=None, loose=False):
    """In two parts, so that a refusal never comes between two archives: first every group is converted and packed in the work folder (the
    draw filters are made by the conversion), then the run-time data are judged with those definitive filters, and only then is anything
    written to the game folder."""
    groups = group_peds(peds)

    def report(percent, text):
        # The common builder reserves its final 18 percent for deployment.
        say(82 + 0.18 * percent if packages is not None else percent, text)

    # The shared project config can point to a separate Legacy installation.
    dummy_drawable = REPO / "_deploy_tools" / "head_000_r.ydd"
    dummies = {".ydd": dummy_drawable, ".ytd": WORK / "dummy.ytd"}
    required = [dummy_drawable, *(source for ped in peds for source in avatar_inputs(ped, packages).values())]
    for source in required:
        if not source.is_file():
            raise SystemExit(f"missing build input: {source}")

    overrides = {}
    ids_before = registered_ids()
    if not (dry or loose):
        check_game_closed()
        if packages is not None:  # the direct command writes no run-time files: where they would go does not matter to it
            check_runtime_root()
        overrides = find_dlc_overrides(peds)
        if groups:
            check_registered_archives(groups, peds)
            if packages is not None:
                precheck_runtime(packages, peds, "start")  # the export exists, the conversion has not made the draw filters yet
            count = len(set(installed_registry()) | set(peds))
            protect_batch([MODS / outer for outer, _nested in groups]
                          + [MODS / dlc.relative_to(ENHANCED) for dlc in overrides],
                          runtime_sync.runtime_files(runtime_root()) if packages is not None else (),
                          regenerate=regenerate_bytes(count) if packages is not None else 0)
    if groups:
        # A leftover of a failed run in our own default folder is cleared; a folder the caller supplied is never touched.
        if WORK.exists() and "VRC2GTAV_WORK_DIR" not in os.environ:
            shutil.rmtree(WORK)
        WORK.mkdir(parents=True, exist_ok=True)
        if not dry:
            build_dummy_texture(dummies[".ytd"])
        samples = {}
        converted = []  # (group, archive to write, folder it is packed from) of every group, ready to publish
        total_steps = len(groups) * (2 if dry else 4)
        step = 0
        for (outer, nested), group in groups.items():
            def tick(text):
                nonlocal step
                report(95.0 * step / total_steps, f"{outer}: {message(text)}")
                step += 1

            base = WORK / outer.replace(".", "_")
            tick("read")
            enhanced_outer = base / "enhanced_outer"
            archive = MODS / outer
            origin = archive if archive.is_file() else ENHANCED / outer
            if dry or loose:
                rage("extract", "-o", enhanced_outer, ENHANCED / outer, nested)
            else:
                rage("extract", "-o", enhanced_outer, origin)
            nested_path = enhanced_outer / nested
            template_path = nested_path
            if not (dry or loose) and origin != ENHANCED / outer:
                # an earlier install already rewrote these peds in the mods copy: convert from the game's own files
                vanilla_outer = base / "vanilla_outer"
                rage("extract", "-o", vanilla_outer, ENHANCED / outer, nested)
                template_path = vanilla_outer / nested
            enhanced_files = base / "enhanced_files"
            for ped in group:
                rage("extract", "-o", enhanced_files, template_path, f"{ped}.*")
                rage("extract", "-o", enhanced_files, template_path, f"{ped}/*")

            tick("list" if dry else "convert")
            outputs = []
            for ped in group:
                sources = replacement_sources(ped, enhanced_files, dummies, packages)
                print(f"{ped}: " + message("count", count=len(sources)), flush=True)
                if dry:
                    for rel, source in sources.items():
                        print(f"  {rel} <- {source.name}")
                    continue
                out = base / "out" / ped
                body = body_name(ped, packages)
                run_worker({"ped": ped, "out": str(out), "enhanced_dir": str(enhanced_files), "body_name": body,
                            "draw_filter": str(packages[ped][0] / "VToonTrace.txt") if packages else None,
                            "sources": {rel: str(source) for rel, source in sources.items()},
                            "shrink": {"max_side": MAX_ATLAS_SIDE, "python": sys.executable, "rage": str(RAGE), "exe": str(ENHANCED_EXE),
                                       "helper": str(Path(__file__).with_name("shrink_image.py"))} if MAX_ATLAS_SIDE else None})
                # A DLC must reuse a blank rebound to this ped's own skeleton,
                # while keeping the converted avatar torso/atlas on DLC uppr_* overrides.
                samples[ped] = {
                    "body": str(out / ped / body),
                    "atlas": str(out / ped / atlas_name(ped, enhanced_files)),
                }
                for rel, source in sources.items():
                    if source in dummies.values():
                        samples[ped].setdefault(source.suffix, str(out / rel))
                if loose:
                    shutil.copytree(out, MODS / "loose" / outer / nested, dirs_exist_ok=True)
                outputs.append(out)
            if dry or loose:
                continue

            tick("replace")
            nested_dir = base / "enhanced_nested"
            rage("extract", "-o", nested_dir, nested_path)
            added = replaced = 0
            for out in outputs:
                for source in out.rglob("*"):
                    if source.is_file():
                        target = nested_dir / source.relative_to(out)
                        added += not target.is_file()
                        replaced += target.is_file()
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(source, target)
            print(message("replaced", count=replaced, added=added), flush=True)

            tick("pack")
            build_rpf7_open_streaming(nested_path, nested_dir)
            converted.append((group, archive, enhanced_outer))

        if not dry and not loose:
            fingerprints, char_ids = None, None
            if packages is not None:  # the conversion made the draw filters: the data are judged with them before the first write
                entries = precheck_runtime(packages, peds, "final")
                fingerprints = fingerprints_of(peds, packages)
                try:
                    char_ids = runtime_sync.entry_char_ids(entries)
                except runtime_sync.RuntimeRefused as refusal:
                    refuse_runtime(refusal)
            else:  # installed without a package: nothing is known of what it was made from
                fingerprints, char_ids = {ped: None for ped in peds}, {}
            MODS.mkdir(parents=True, exist_ok=True)
            for group, archive, enhanced_outer in converted:
                publish(archive, enhanced_outer)
                remember(group, fingerprints=fingerprints, ids=char_ids)
                report(95.0, message("write", size=round(archive.stat().st_size / 1e6), path=archive))
            override_dlc_packs(peds, samples, report, overrides)
            sync_runtime_files(packages, peds, report, expected=fingerprints if packages is not None else None, known_ids=ids_before)
        if "VRC2GTAV_WORK_DIR" not in os.environ:
            shutil.rmtree(WORK)
        report(100.0, message("done"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
