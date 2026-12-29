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
import errno
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import sys
import threading
import time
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
DEFAULT_PLUGIN_DIR = REPO / "enhanced" / "runtime"  # where the builder is distributed with its plugins (and their manifest)
PLUGIN_DIR = Path(os.environ.get("VRC2GTAV_ENHANCED_ASI_DIR") or DEFAULT_PLUGIN_DIR)  # the compiled plugins that go with this code
ENHANCED_EXE = ENHANCED / "GTA5_Enhanced.exe"
IS_WINDOWS = os.name == "nt"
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
    "cs_": ("x64g.rpf", "levels/gta5/generic/cutspeds.rpf"),  # the cutscene version of a character: the same avatar as the in-game one
}
# ped prefix -> (outer archive, nested archive holding single-piece flat componentpeds)
COMPONENT_KINDS = {
    "ig_": ("x64e.rpf", "models/cdimages/componentpeds_ig.rpf"),
}
KNOWN_COMPONENT_PEDS = frozenset({"ig_maude", "ig_tanisha", "ig_chef"})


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


def is_component_ped(ped: str, packages=None) -> bool:
    """True when `ped` uses the flat componentpeds layout (<ped>.ydd/.ytd/.yft) instead of <ped>/uppr_*."""
    folder = package_dir(ped, packages)
    if folder.is_dir():
        if any(UPPER_BODY.match(path.name) for path in folder.glob("uppr_*.ydd")):
            return False
        if (folder / f"{ped}.ydd").is_file():
            return True
    return ped in KNOWN_COMPONENT_PEDS


def body_name(ped: str, packages=None) -> str:
    """The torso drawable the avatar was built as: ig_davenorton and ig_molly use uppr_000_u, ig_amandatownley uppr_000_r,
    and single-piece componentpeds (ig_maude, ig_tanisha, ig_chef) use <ped>.ydd."""
    folder = package_dir(ped, packages)
    names = sorted(path.name for path in folder.glob("uppr_*.ydd") if UPPER_BODY.match(path.name))
    if len(names) > 1:
        # a leftover drawable from another build would silently become the body (pose, draw filter and every outfit copy follow it)
        raise ValueError(f"{ped}: the package holds more than one torso drawable ({', '.join(names)}); keep only the one the builder exported")
    if names:
        return names[0]
    if (folder / f"{ped}.ydd").is_file() or ped in KNOWN_COMPONENT_PEDS:
        return f"{ped}.ydd"
    return BODY


def atlas_name(ped: str, enhanced_files: Path = None, packages=None) -> str:
    """The first torso atlas of the ped in the game (uppr_diff_000_a_uni for most, uppr_diff_000_a_whi for ig_amandatownley and ig_wade,
    or <ped>.ytd for single-piece componentpeds)."""
    if enhanced_files is not None:
        if (enhanced_files / ped).is_dir():
            found = sorted(path.name for path in (enhanced_files / ped).glob("uppr_diff_000_a_*.ytd"))
            if found:
                return found[0]
        elif (enhanced_files / f"{ped}.ytd").is_file():
            return f"{ped}.ytd"
    if is_component_ped(ped, packages):
        return f"{ped}.ytd"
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
    if body.lower() == f"{ped}.ydd".lower():
        return {
            f"{ped}.yft": package / f"{ped}.yft",
            f"{ped}.ydd": package / body,
            atlas_slot or f"{ped}.ytd": atlas,
        }
    return {
        f"{ped}.yft": package / f"{ped}.yft",
        f"{ped}/{body}": package / body,
        f"{ped}/{atlas_slot or ATLAS}": atlas,
    }


def replacement_sources(ped: str, enhanced_files: Path, dummies: dict, packages=None) -> dict:
    """Only replace slots present in the Enhanced archive. Preserve metadata and cloth."""
    body, atlas_slot = body_name(ped, packages), atlas_name(ped, enhanced_files, packages)
    sources = avatar_inputs(ped, packages, atlas_slot)
    for rel in sources:
        if not (enhanced_files / rel).is_file():
            raise SystemExit(f"missing Enhanced slot: {rel}")
    if body.lower() == f"{ped}.ydd".lower():
        return sources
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


def find_dlc_overrides(peds: list, packages=None) -> dict:
    """Online DLC packs hold their own copies of some ped files (Trevor's head and ig_tanisha are in mpPatchesNG; some packs use dlc1.rpf)
    and win over the base archive. Returns {dlc*.rpf path: {nested archive: [ped file path inside it]}}. A search the RAGE could not make is
    an error, not "no overrides"."""
    packs = sorted((ENHANCED / "update" / "x64" / "dlcpacks").glob("*/dlc*.rpf"))
    ped_modes = tuple(sorted((ped, is_component_ped(ped, packages)) for ped in peds))
    key = (str(ENHANCED), str(RAGE), ped_modes, tuple((str(pack), pack.stat().st_size, pack.stat().st_mtime_ns) for pack in packs))
    if key not in _dlc_cache:
        found: dict = {}
        env = dict(os.environ, RAGE_NO_UPDATE_CHECK="1")
        for dlc in packs:
            marker = f"{dlc.name}:{dlc.name}/"
            for ped in peds:
                flat = is_component_ped(ped, packages)
                # A streamed fragment is next to the ped folder, outside the folder search.
                patterns = (f"{ped}.*",) if flat else (f"{ped}/", f"{ped}.yft")
                for pattern in patterns:
                    result = subprocess.run([str(RAGE), "--exe", str(ENHANCED_EXE), "search", str(dlc), pattern],
                                            env=env, capture_output=True, text=True, errors="replace")
                    if result.returncode != 0:
                        print(message("dlc_search_failed", path=dlc, ped=ped, error=(result.stderr or result.stdout).strip()[:300]), flush=True)
                        raise SystemExit(1)
                    for line in result.stdout.splitlines():
                        start = line.lower().find(marker.lower())
                        if start < 0:
                            continue
                        entry_path = line[start + len(marker):].strip()
                        nested, sep, relative = entry_path.lower().rpartition(".rpf/")
                        if not sep:
                            continue
                        if "pedprops" in nested or "/anim/" in nested or "/audio/" in nested:
                            continue
                        if not flat and relative.startswith(f"{ped.lower()}/"):
                            if not relative.endswith((".ydd", ".ytd")):
                                continue
                        elif relative != f"{ped.lower()}.yft" and not (flat and relative in (f"{ped.lower()}.ydd", f"{ped.lower()}.ytd")):
                            continue
                        # Preserve archive and file spelling for extraction and restore.
                        archive = entry_path[:len(nested) + 4]
                        item = entry_path[len(archive) + 1:]
                        bucket = found.setdefault(dlc, {}).setdefault(archive, [])
                        if item not in bucket:
                            bucket.append(item)
        _dlc_cache[key] = found
    return {dlc: {nested: list(files) for nested, files in nested_map.items()} for dlc, nested_map in _dlc_cache[key].items()}


def build_dlc_packs(peds: list, samples: dict, report=say, overrides=None, low=88.0, high=92.0) -> list:
    """Builds, in the work folder, mods/update/x64/dlcpacks/<pack>/dlc*.rpf for every pack that overrides one of the peds, with those files
    updated or emptied. Nothing is written to the game folder: returns [(target, folder to pack, work folder)] for `publish_dlc_packs`."""
    if overrides is None:
        overrides = find_dlc_overrides(peds)
    built = []
    for index, (dlc, nested_map) in enumerate(overrides.items()):
        pack = dlc.parent.name
        report(low + (high - low) * index / len(overrides), f"{pack}: " + message("dlc", count=sum(map(len, nested_map.values()))))
        work_name = f"dlc_{pack}" if dlc.name.lower() == "dlc.rpf" else f"dlc_{pack}_{dlc.stem}"
        work = WORK / work_name
        shutil.rmtree(work, ignore_errors=True)
        outer_dir = work / "outer"
        existing = MODS / dlc.relative_to(ENHANCED)
        rage("extract", "-o", outer_dir, existing if existing.is_file() else dlc)
        for nested, files in nested_map.items():
            nested_file = outer_dir / nested
            nested_dir = work / "nested"
            rage("extract", "-o", nested_dir, nested_file)
            blank = work / "blank"
            job = {"ped": work_name, "blank": True, "out": str(blank), "files": files,
                   "dummies": samples}
            run_worker(job)
            for rel in files:
                shutil.copyfile(blank / rel, nested_dir / rel)
            build_rpf7_open_streaming(nested_file, nested_dir)
            shutil.rmtree(nested_dir, ignore_errors=True)
        built.append((MODS / dlc.relative_to(ENHANCED), outer_dir, work))
    return built


def stage_dlc_packs(built: list, stack) -> list:
    """Packs the DLC packs `build_dlc_packs` made, beside their targets, without installing any: [(target, packed archive, work folder)]."""
    return [(target, stage_archive(target, outer_dir, stack), work) for target, outer_dir, work in built]


def install_dlc_packs(staged: list, report=say, low=95.0, high=99.0) -> None:
    """Installs the packs `stage_dlc_packs` packed."""
    for index, (target, archive, work) in enumerate(staged):
        pack = target.relative_to(MODS).as_posix()
        renew_pack_marks(pack, f"{file_identity(target)}|{file_identity(archive)}")  # the file that is there and the one that will be: whichever the process dies on
        install_staged(target, archive)
        renew_pack_marks(pack, file_identity(target))
        report(low + (high - low) * (index + 1) / len(staged), message("write", size=round(target.stat().st_size / 1e6), path=target))
        shutil.rmtree(work, ignore_errors=True)


def override_dlc_packs(peds: list, samples: dict, report=say, overrides=None) -> None:
    """All of it at once (the builder keeps the steps apart: the packs are made and packed before the first archive is written)."""
    with contextlib.ExitStack() as stack:
        staged = stage_dlc_packs(build_dlc_packs(peds, samples, report, overrides, 95.0, 97.0), stack)
        for target, _archive, _work in staged:
            save_previous_mod(target)
        install_dlc_packs(staged, report, 97.0, 99.0)


EDITION_BACKUPS = "enhanced"  # the Legacy and the Enhanced name the same archive `mods/x64v.rpf`: their backups never share a folder
GIB = 1 << 30
EXTRACTION_FACTOR = 2.0  # what the extractions of the work folder take, as a multiple of the archives (outer, inner, converted: about 1.9 of x64v.rpf)


def backups_base():
    """The `backups` folder of vrc2gtav.cfg (`<work>/backups` without a config)."""
    try:
        import vrc2gtav_paths
        return vrc2gtav_paths.get_backups_dir()
    except (ImportError, KeyError, OSError, ValueError, RuntimeError, configparser.Error):
        base = WORK.parent if re.fullmatch(r"run_\d+(_\d+)?", WORK.name) else WORK  # inside an operation WORK is a folder of the work folder
        return base.parent / "backups"


def backups_dir():
    """Where the mod archives a publish replaces are saved: always in a subfolder of the Enhanced, so the retention of one edition never
    prunes the copies of the other."""
    return backups_base() / EDITION_BACKUPS


def runtime_backups_dir():
    """The run-time files have a backup root of their own, apart from the archives: the retention of the helper is per file (the newest
    copies and the user's first one stay), so the root is for order and for the clean-up: the small files are found, counted and put back
    on their own, and never share a set (or a manifest) with the multi-GB archives."""
    return backups_base() / (EDITION_BACKUPS + "_runtime")


def install_bar_position(percent):
    """Where the bar of the deployment stretch is (0 to 100) for the percent the installer reports (0 to 100, the backups at 92 to 93): the
    conversions and the packing take the first 55, the backups (several GB) the next 25 and the writes, the DLC packs and the data files the last 20."""
    if percent <= 92.0:
        return percent * 55.0 / 92.0
    if percent <= 93.0:
        return 55.0 + (percent - 92.0) * 25.0
    return 80.0 + (percent - 93.0) * 20.0 / 7.0


class CopyMeter:
    """The bar of the backups of one batch, weighted by bytes: the backups are several GB copied while the bar of the whole build used to sit
    at its last percent. `update(extra)` is told how much of the file being copied is there already."""

    def __init__(self, total, report):
        self.total, self.done, self.report, self.last = max(1, int(total)), 0, report, -1.0
        self.lock = threading.Lock()  # the thread that watches the temporary file and the one that finishes a copy both report: their lines must not interleave

    def finished(self, size):
        """A file is copied: its bytes are done and the bar moves."""
        with self.lock:
            self.done += size
        self.update()

    def update(self, extra=0):
        with self.lock:
            fraction = min(1.0, (self.done + extra) / self.total)
            percent = BACKUP_LOW + (BACKUP_HIGH - BACKUP_LOW) * fraction
            if percent - self.last >= 0.005 or fraction >= 1.0:
                self.last = percent
                self.report(percent, message("backup", done=round((self.done + extra) / 1e6), total=round(self.total / 1e6)))


_copy_meter = None  # the CopyMeter of the backups being made, or None


def copy_with_progress(source, copy, label):
    """The copy of the Legacy deploy: a temporary name, progress bar and speed, clean-up when it fails. With a meter running, a thread reads the
    size of the temporary file the copy writes (`.<name>.tmp.<pid>`, as the deploy names it) and moves the bar of the build."""
    import repack_and_deploy_everything as legacy_deploy
    meter = _copy_meter
    if meter is None:
        legacy_deploy.copy_file_with_progress(source, copy, label)
        return
    temporary = Path(copy).with_name(f".{Path(copy).name}.tmp.{os.getpid()}")
    stop = threading.Event()

    def watch():
        while not stop.wait(0.5):
            try:
                meter.update(temporary.stat().st_size)
            except OSError:
                pass  # the copy has not created it yet, or has renamed it already

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        legacy_deploy.copy_file_with_progress(source, copy, label)
    finally:
        stop.set()
        watcher.join(timeout=2)
    meter.finished(Path(source).stat().st_size)


def replace_with_retry(temporary, target):
    """os.replace that waits out a short lock on the target (antivirus, the game), like the Legacy deploy."""
    import repack_and_deploy_everything as legacy_deploy
    legacy_deploy.replace_file_with_retry(temporary, target)


@contextlib.contextmanager
def own_backup_set():
    """The helper keeps ONE backup set per process, whatever the root. The run-time files have a root of their own (their retention must
    not share a set with the archives), so while they are saved the helper starts from no set, and gets its set back afterwards."""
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
    if not IS_WINDOWS:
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
    drive = os.path.splitdrive(os.path.abspath(probe))[0].lower()
    try:
        return os.stat(probe).st_dev or drive or "0"  # st_dev can be 0 on some Windows setups
    except OSError:
        return drive or "0"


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


def pending_backup_total(archives, runtime=()):
    """The bytes `save_backups` will really copy: each archive and run-time file not saved yet in this set, asked against the folder and the root its own copy uses (the run-time
    files have a backup folder of their own). Nothing when the backups are off, and then no backup set is even looked at (audit round 3: Codex N7 and N8, Opus 7, agy 3)."""
    if not deploy_safety_helper.backup_enabled():
        return 0
    total = 0
    for path in dict.fromkeys(archives):
        if Path(path).is_file() and pending_backup(path, backups_dir(), ENHANCED):
            total += Path(path).stat().st_size
    for path in dict.fromkeys(runtime):
        if Path(path).is_file() and pending_backup(path, runtime_backups_dir(), runtime_root()):
            total += Path(path).stat().st_size
    return total


def kind_of(ped):
    return next((KINDS[prefix] for prefix in KINDS if ped.startswith(prefix)), None)


def check_room_for_batch(existing, new_ones, staging, runtime, regenerate=0, scratch=None, one_by_one=False):
    """Before anything is written, the room for the whole batch, disk by disk and in one account:
    - the backups of every archive and run-time file about to be replaced (when the backup is on);
    - the extractions in `staging` (about twice the archives, those that do not exist yet counted as the originals; `one_by_one`: the
      largest only, for a restore that extracts an archive, packs it and drops the extraction before the next);
    - the new archives, all packed before any is installed (about as big as the originals), beside the targets;
    - the run-time data files: made in `scratch` (the staging folder by default), copied beside the installed ones (`regenerate` bytes each)."""
    room = Room()
    sizes = {archive: archive.stat().st_size for archive in existing}
    originals = {archive: ENHANCED / archive.relative_to(MODS) for archive in new_ones}
    newcomers = sum(original.stat().st_size for original in originals.values() if original.is_file())
    if deploy_safety_helper.backup_enabled():
        room.add(backups_dir(), backup_bytes(existing, backups_dir(), ENHANCED), "the backups")
        room.add(runtime_backups_dir(), backup_bytes(runtime, runtime_backups_dir(), runtime_root()), "the run-time backups")
    extracted = max(sizes.values(), default=0) if one_by_one else sum(sizes.values()) + newcomers
    room.add(staging, int(extracted * EXTRACTION_FACTOR), "the work folder")
    room.add(MODS, sum(sizes.values()) + newcomers, "the mods folder")
    room.add(runtime_root(), regenerate, "the run-time files")
    room.add(scratch or staging, regenerate, "the run-time files being built")
    room.check()


def save_backups(archives, runtime=()):
    """The backup of every archive and run-time file the batch is about to replace (one set for the operation), made right before the
    first write: a build that is refused after its conversion leaves no backups behind."""
    existing = [archive for archive in dict.fromkeys(archives) if archive.is_file()]
    present = [path for path in dict.fromkeys(runtime) if path.is_file()]
    if not deploy_safety_helper.backup_enabled():
        return
    keep_name = deploy_safety_helper.BACKUP_KEEP_ENV
    keep, saved_before, set_before = os.environ.get(keep_name), set(deploy_safety_helper._session_backed_up), deploy_safety_helper._session_dir
    made = []  # (backup root, set) of this call: complete, or not there at all
    os.environ[keep_name] = str(1 << 30)  # the helper prunes after every file: the retention waits until everything is saved
    try:
        try:
            for archive in existing:
                save_previous_mod(archive)
        finally:
            made.append((backups_dir(), deploy_safety_helper._session_dir))
        with own_backup_set():
            try:
                for path in present:
                    deploy_safety_helper.backup_before_install(path, runtime_backups_dir(), runtime_root(), copy_with_progress)
            finally:
                made.append((runtime_backups_dir(), deploy_safety_helper._session_dir))
    except BaseException:
        for _root, folder in made:
            if folder is not None and folder != set_before:
                shutil.rmtree(folder, ignore_errors=True)
        deploy_safety_helper._session_dir = set_before
        deploy_safety_helper._session_backed_up.intersection_update(saved_before)
        raise
    finally:
        if keep is None:
            os.environ.pop(keep_name, None)
        else:
            os.environ[keep_name] = keep
    for root, folder in made:
        if folder is not None:
            deploy_safety_helper._prune_old_sets(root, folder)


def protect_batch(archives, runtime=(), staging=None, regenerate=0, scratch=None, one_by_one=False):
    """The room for the whole batch and the backup of every file it will replace (archives and run-time files), before anything is built
    or written. A refusal then comes before the first change, never between two archives of the same batch."""
    archives = list(dict.fromkeys(archives))
    runtime = [path for path in dict.fromkeys(runtime) if path.is_file()]
    existing = [archive for archive in archives if archive.is_file()]
    check_room_for_batch(existing, [archive for archive in archives if not archive.is_file()], staging or WORK, runtime, regenerate, scratch,
                         one_by_one)
    save_backups(archives, runtime)


def backup_bytes(paths, base, game_root):
    """What the backups of `paths` (the ones not saved yet) need where `base` is: the copies, and, when that disk is also the one of the files,
    room for one more of the largest (the helper asks for it before every copy: the install writes a temporary copy of about that size)."""
    sizes = [Path(path).stat().st_size for path in paths if Path(path).is_file() and pending_backup(path, base, game_root)]
    sharing = any(deploy_safety_helper._same_volume(Path(path), Path(base)) for path in paths if Path(path).is_file())
    return sum(sizes) + (max(sizes) if sizes and sharing else 0)


def check_room_before_writing(prepared, archives, runtime, regenerate=0):
    """The second look at the room, with what is known by now: the run-time files are made (their real size; `regenerate` bytes when they are
    made after the archives, as a restore does), the new archives are packed (they take their room already), and what is left is the backups
    (with the room the helper asks for) and the copies the swaps make beside the installed files."""
    room = Room()
    if deploy_safety_helper.backup_enabled():
        room.add(backups_dir(), backup_bytes(archives, backups_dir(), ENHANCED), "the backups")
        room.add(runtime_backups_dir(), backup_bytes(runtime, runtime_backups_dir(), runtime_root()), "the run-time backups")
    if prepared is not None:
        room.add(runtime_root(), sum(source.stat().st_size for source, target in prepared.pairs if not runtime_sync.same_bytes(source, target)),
                 "the run-time files")
    room.add(runtime_root(), regenerate, "the run-time files")
    room.add(WORK, regenerate, "the run-time files being built")
    room.check()


def process_alive(pid):
    """Whether a process with this id is running (when it cannot be told, yes: a refusal is safer than taking over a live operation)."""
    if os.name == "nt":
        try:
            import ctypes
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)  # `windll` may lose the error code between two calls
            handle = kernel.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return ctypes.get_last_error() == 5  # access denied: it exists
            code = ctypes.c_ulong()
            kernel.GetExitCodeProcess(handle, ctypes.byref(code))
            kernel.CloseHandle(handle)
            return code.value == 259  # STILL_ACTIVE
        except (OSError, AttributeError, ValueError):
            return True
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def clear_work():
    """The work folders of operations that are over (their process is gone) are removed, before the room is counted (they would count as used).
    The folder of an operation that is running, and anything that is not a run folder of ours, is never touched. VRC2GTAV_KEEP_WORK=1 keeps
    them all for a look."""
    if os.environ.get("VRC2GTAV_KEEP_WORK") or not WORK.is_dir():
        return
    for folder in WORK.glob("run_*"):
        pid = folder.name[4:].split("_")[0]  # run_<pid> (and run_<pid>_<n> when a folder of that name was not ours)
        if pid.isdigit() and folder.is_dir() and (folder / runtime_sync.OWNER_MARK).is_file() and not process_alive(int(pid)):
            runtime_sync.remove_owned_folder(folder)


LOCK_NAME = ".vrc2gtav_enhanced.lock"
RUNTIME_LOCK_NAME = ".vrc2gtav_enhanced_runtime.lock"  # in the run-time folder: two mods folders that share it are not two operations that may overlap
_lock_files = {}  # handle -> the lock file it holds
LOCK_POSITION = 1 << 20  # the byte that is locked: far from the text, which stays readable while the lock is held
LOCK_WAIT_SECONDS = 3600  # how long a build whose packages are ready waits for another operation before it gives up
LOCK_POLL_SECONDS = 2.0
LOCK_REMIND_SECONDS = 60.0  # while it waits it says so again every minute
LOCK_DENIED_SECONDS = 10.0  # how long a lock file that cannot be opened is waited for (one that is being deleted opens again at once)
CONTENTION = {errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, errno.EDEADLK}  # what a lock held by another process answers
TEMPORARY_PREFIX = ".vrc2gtav_tmp_"  # the folders made inside the mods folder: a killed operation leaves them, the next one removes them


def try_lock(handle):
    """Locks the open lock file; False when another operation holds it, OSError for any other answer (a folder that takes no locks must not look
    like a busy one). The system frees the lock when the process ends, however it ends, so there is no stale lock to judge."""
    try:
        if os.name == "nt":
            import msvcrt
            os.lseek(handle, LOCK_POSITION, os.SEEK_SET)
            msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as problem:
        if problem.errno in CONTENTION:
            return False
        raise
    return True


def read_holder(path):
    """Who the lock file names, only for the message (the lock itself says whether it is held)."""
    try:
        holder = json.loads(path.read_text("utf-8"))
        return {"pid": holder["pid"], "since": holder["since"]}
    except (OSError, ValueError, KeyError, TypeError):
        return {"pid": "?", "since": "?"}


def take_lock(wait=0, path=None):
    """One operation at a time on this mods folder (or on `path`). Returns the handle for `release_lock`; waits up to `wait` seconds, then refuses."""
    path = Path(path) if path else MODS / LOCK_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    limit, told, denied = time.monotonic() + wait, None, None
    while True:
        handle, busy = None, False
        try:
            handle = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0))
        except PermissionError as problem:  # the file of an operation that has just ended is being deleted: a moment. One that stays closed is not that
            denied = denied if denied is not None else time.monotonic()
            if time.monotonic() - denied >= LOCK_DENIED_SECONDS:
                refuse("lock_unusable", path=path, reason=str(problem))
        except OSError as problem:
            refuse("lock_unusable", path=path, reason=str(problem))
        if handle is not None:
            denied = None
            try:
                if try_lock(handle):
                    break
                busy = True
            except OSError as problem:
                os.close(handle)
                refuse("lock_unusable", path=path, reason=str(problem))
            os.close(handle)
        if busy and time.monotonic() >= limit:
            refuse("operation_running", path=path, **read_holder(path))
        if busy and (told is None or time.monotonic() - told >= LOCK_REMIND_SECONDS):
            print(message("operation_waiting", path=path, **read_holder(path)), flush=True)
            told = time.monotonic()
        time.sleep(LOCK_POLL_SECONDS)
    with contextlib.suppress(OSError):  # who holds it is only for the message of the next one: the lock is held either way
        os.ftruncate(handle, 0)
        os.lseek(handle, 0, os.SEEK_SET)
        os.write(handle, json.dumps({"pid": os.getpid(), "since": time.strftime("%Y-%m-%dT%H:%M:%S")}).encode("utf-8"))
    _lock_files[handle] = path
    return handle


def release_lock(handle):
    path = _lock_files.pop(handle, MODS / LOCK_NAME)
    os.close(handle)
    if os.name == "nt":  # Windows refuses to delete a file another operation has open; elsewhere the file stays (deleting it would split the lock)
        with contextlib.suppress(OSError):
            path.unlink()


@contextlib.contextmanager
def locked(wait=0):
    """The two locks of an operation: the one of the mods folder and the one of the run-time folder (two mods folders may share the latter)."""
    handles = [take_lock(wait)]
    try:
        check_runtime_root()
        if runtime_root() != MODS:
            handles.append(take_lock(wait, runtime_root() / RUNTIME_LOCK_NAME))
        yield
    finally:
        for handle in reversed(handles):
            release_lock(handle)


@contextlib.contextmanager
def owned_folder(parent):
    """A temporary folder of this builder inside `parent`, gone when the block ends. It carries the builder's mark: if the process dies, a later
    operation knows the folder is its own to remove (a folder of the user with the same prefix is never touched)."""
    Path(parent).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent, prefix=TEMPORARY_PREFIX) as name:
        (Path(name) / runtime_sync.OWNER_MARK).write_text(str(os.getpid()), encoding="utf8")
        yield Path(name)


def recover_runtime():
    """An update of the run-time files that an earlier operation did not finish is finished (when its files were all in place) or undone
    before anything else is done: the journal it left says which. Called with the lock held."""
    root = runtime_root()
    if root.is_dir():
        try:
            state, files = runtime_sync.recover_publication(root, replace_with_retry)
        except runtime_sync.RuntimeRefused as refusal:
            refuse_runtime(refusal)
        if state:
            print(message("runtime_recovered_" + state, files=", ".join(files)), flush=True)
    settle_registry()


def settle_registry():
    """An avatar whose installation began and whose archive was never put in place (the process died before the first swap) and that never held a bank
    was never installed: it is not in the registry. One whose archive is there, or that held a bank (its id in the registry or its bank in the data),
    stays, marked `installing`, until it is built again or restored (the data of an avatar are looked for by its id and by its name; when they cannot be read, or
    the id is not known, nobody is forgotten). A restore that swapped the archive and died before saying so is finished here
    (`restored`)."""
    entries = registry_entries()
    away = restored(entries)
    try:
        installed = runtime_sync.installed_runtime(runtime_root())
        banks, models = (None, set()) if installed["unreadable"] else (set(installed["ids"]), set(installed["models"]))
    except (OSError, ValueError, KeyError, runtime_sync.RuntimeRefused):
        banks, models = None, set()  # the data cannot be read: nobody is forgotten on a guess
    # An installed sibling (ig_/cs_) explains its shared bank even if this install never swapped an archive.
    owners = {
        (runtime_sync.character_key(name), record["runtime_id"] if record["runtime_id"] is not None else record["char_id"])
        for name, record in entries.items() if not record["installing"] and not record["leaving"]
    }
    installed_banks = banks
    never, finished = [], []
    for ped, entry in entries.items():
        if not entry["installing"]:
            continue
        banks = installed_banks
        if banks is not None and (runtime_sync.character_key(ped), entry["char_id"]) in owners:
            banks = banks - {entry["char_id"]}
        if ped in away:  # the restore swapped its archive and died before the note that says so: it is restored
            finished.append(ped)
        elif kind_of(ped) and not (MODS / kind_of(ped)[0]).is_file() and banks is not None \
                and not entry["runtime_id"] and not entry["earlier_ids"] and entry["char_id"] and entry["char_id"] not in banks and ped not in models:
            never.append(ped)  # never held a bank (not in the registry, not in the data): there is nothing of it anywhere
    if never:
        remember(never, remove=True)
    if finished:
        remember(finished, installing=False)


def clear_temporaries():
    """What a killed operation left in the game folders: the folders of its packings (copies of multi-GB archives), the scratch folders of
    the run-time files. Only the builder's own (its mark, its names); called with the lock held. (The half-copied `.new` files of an update are the
    business of its journal: `recover_publication`.)"""
    parents = [MODS, *(MODS / "update" / "x64" / "dlcpacks").glob("*")]
    for parent in parents:
        for folder in parent.glob(TEMPORARY_PREFIX + "*"):
            if (folder / runtime_sync.OWNER_MARK).is_file():
                runtime_sync.remove_owned_folder(folder)  # content first, the mark last: a folder that stays is still recognised next time
    with contextlib.suppress(OSError):
        runtime_sync.clear_scratch(runtime_root())


@contextlib.contextmanager
def operation(wait=0):
    """A builder operation (a build or a restore): alone on this mods folder, with a work folder of its own (`WORK` is that folder inside the
    block, so another operation's extractions are never touched), a registry told about avatars of an earlier operation once, and the work
    folder removed at the end whatever happens."""
    global WORK
    base = WORK
    with locked(wait):
        check_game_closed()  # before anything is recovered or removed: a refusal changes nothing
        _told_forgotten.clear()
        try:
            clear_temporaries()
            recover_runtime()
            clear_work()
            WORK = base / f"run_{os.getpid()}"
            number = 1
            while WORK.exists() and not (WORK / runtime_sync.OWNER_MARK).is_file():  # a folder of that name that is not ours is never removed
                number += 1
                WORK = base / f"run_{os.getpid()}_{number}"
            shutil.rmtree(WORK, ignore_errors=True)
            WORK.mkdir(parents=True, exist_ok=True)
            (WORK / runtime_sync.OWNER_MARK).write_text(str(os.getpid()), encoding="utf8")  # the mark that tells a later operation the folder is ours
            yield WORK
        finally:
            if WORK != base and not os.environ.get("VRC2GTAV_KEEP_WORK"):
                runtime_sync.remove_owned_folder(WORK)
            WORK = base


# ---- the registry of what the builder installed ---------------------------------------------------------------------------------------------

REGISTRY_NAME = "vrc2gtav_peds.json"
RESTORE_SHARE = 88.0  # the archives take the first part of the bar of a restore, the run-time files the rest
BACKUP_LOW, BACKUP_HIGH = 92.0, 92.95  # the window of the bar (in the percent of `replace_peds`) for the backups, before the first archive is written
RUNTIME_LOW, RUNTIME_HIGH = 80.0, 88.0  # where the bar of a build is while the run-time data files are made (after the conversions)
_told_forgotten = set()


def blank_entry():
    return {"fingerprint": None, "char_id": None, "runtime_id": None, "leaving": False, "restored_with": None, "installing": False,
            "restored_packs": {}, "earlier_ids": []}


def valid_ped_name(ped):
    """The names the builder installs (the rule of `group_peds`): a registry entry under any other name was not written by the builder."""
    return kind_of(ped) is not None and ped.replace("_", "").isalnum()


def check_entry(ped, entry):
    """The reason a registry entry cannot be trusted ("" when it can): the file may have been edited by hand, and a value of the wrong kind
    (the text "false" is true in Python) must not authorise a removal."""
    def whole(value):
        return isinstance(value, int) and not isinstance(value, bool)

    if entry["fingerprint"] is not None and not isinstance(entry["fingerprint"], str):
        return f"{ped}: fingerprint is not text"
    if entry["char_id"] is not None and not (whole(entry["char_id"]) and runtime_sync.CHAR_ID_RANGE.start <= entry["char_id"] < runtime_sync.CHAR_ID_RANGE.stop):
        return f"{ped}: char_id is not a character id (1 to 31)"
    if entry["runtime_id"] is not None and not (whole(entry["runtime_id"]) and 0 <= entry["runtime_id"] < runtime_sync.CHAR_ID_RANGE.stop):
        return f"{ped}: runtime_id is not a character id (1 to 31, or 0 for none)"
    if not isinstance(entry["leaving"], bool):
        return f"{ped}: leaving must be true or false"
    if entry["restored_with"] is not None and not isinstance(entry["restored_with"], str):
        return f"{ped}: restored_with is not text"
    if not isinstance(entry["installing"], bool):
        return f"{ped}: installing must be true or false"
    if not (isinstance(entry["restored_packs"], dict) and all(isinstance(key, str) and isinstance(value, str) for key, value in entry["restored_packs"].items())):
        return f"{ped}: restored_packs is not a list of archives with their identity"
    if not (isinstance(entry["earlier_ids"], list) and all(whole(value) and runtime_sync.CHAR_ID_RANGE.start <= value < runtime_sync.CHAR_ID_RANGE.stop
                                                        for value in entry["earlier_ids"])):
        return f"{ped}: earlier_ids is not a list of character ids (1 to 31)"
    return ""


def registry_entries():
    """{ped: {"fingerprint", "char_id", "runtime_id", "leaving", "restored_with"}} of what the builder installed.

    `char_id` is the id of the package the archives were made from, `runtime_id` the id of the bank the CONFIRMED run-time data holds for the
    avatar (it changes only when a sync has succeeded; 0 means that none is held), `leaving` marks an avatar whose archives were restored but
    whose bank may still be in the data files (the cleanup is pending) and `restored_with` identifies the archive it was restored in. Older
    files hold a list of peds, or {ped: fingerprint}. A file that cannot be read, or whose values are not what they should be, is refused
    (reading it as "nothing installed" would let a restore wipe the data)."""
    path = MODS / REGISTRY_NAME
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text("utf-8-sig"))
        if isinstance(data, list):
            data = {ped: {} for ped in data}
        entries = {}
        for ped, value in dict(data).items():
            if not (isinstance(ped, str) and valid_ped_name(ped)):
                raise ValueError(f"{ped!r} is not the name of an avatar the builder installs")
            value = value if isinstance(value, dict) else {"fingerprint": value}
            entry = blank_entry()
            for key in entry:  # a value that is missing or null is the blank one, except where None means "not known"
                if key in value and (value[key] is not None or entry[key] is None):
                    entry[key] = value[key]
            problem = check_entry(ped, entry)
            if problem:
                raise ValueError(problem)
            entries[ped] = entry
        return entries
    except (OSError, ValueError, TypeError, AttributeError) as problem:
        refuse("registry_unreadable", path=path, reason=str(problem))


def write_entries(entries):
    """The registry as a new file renamed over the old one: an interrupted write leaves the old registry."""
    MODS.mkdir(parents=True, exist_ok=True)  # restoring before any install has no mods folder
    path = MODS / REGISTRY_NAME
    temporary = path.with_name(path.name + ".new")
    temporary.write_text(json.dumps(dict(sorted(entries.items()))), encoding="utf8")
    replace_with_retry(temporary, path)


def registry():
    """{ped: fingerprint of the package it was installed from (None for a ped registered before fingerprints existed)}, every ped there is."""
    return {ped: entry["fingerprint"] for ped, entry in registry_entries().items()}


def registered_ids():
    """{ped: character id of the package the avatar was installed from} (only the ones that were recorded)."""
    return {ped: entry["char_id"] for ped, entry in registry_entries().items() if entry["char_id"]}


def known_runtime_ids():
    """{ped: {ids}}: the banks of the installed data that belong to each registered avatar. Both the id of the bank the data were last
    confirmed to hold and the id of the package count (an update that stopped between the files and the registry leaves either one in
    the data); an avatar whose data were removed (runtime_id 0) owns none."""
    found = {}
    for ped, entry in registry_entries().items():
        ids = {entry["runtime_id"]} if entry["runtime_id"] else set()
        if entry["char_id"] and entry["runtime_id"] != 0:
            ids.add(entry["char_id"])
            ids.update(entry["earlier_ids"])  # ids of updates that were never confirmed: the data may hold any of them
        if ids:
            found[ped] = ids
    return found


def tracked():
    return set(registry())


def vanished(entries):
    """The avatars of `entries` whose archive is not in the mods folder any more (deleted by hand, or moved away for a while): they are
    not installed. Their entries are kept: the archive may come back."""
    return {ped for ped in entries if kind_of(ped) and not (MODS / kind_of(ped)[0]).is_file()}


def restored(entries):
    """The avatars of `entries` that are marked as leaving AND whose archive is still the file the restore left (or is gone). When the archive
    is another file the mod may be back in it: such an avatar counts as installed until a restore proves otherwise. `restored_with` names
    the files the archive may be (`old|new` while another build swaps the archive an avatar was restored in). A DLC pack the restore left that is another
    file now (a mod put back by hand) makes it installed as well."""
    return {ped for ped, entry in entries.items()
            if entry["leaving"] and (archive_identity(ped) is None or same_identity(archive_identity(ped), entry["restored_with"])) and not packs_changed(entry)}


def unfinished_peds():
    """The avatars an installation was started for and did not finish (the process died, or a pack could not be written): what their
    archives hold is not known, so nothing is built on them until they are built again or restored."""
    return {ped for ped, entry in registry_entries().items() if entry["installing"]}


def put_back(snapshot, peds):
    """The registry as `snapshot` says it was for `peds` (an installation that stopped before it replaced their archives)."""
    entries = registry_entries()
    for ped in peds:
        if snapshot.get(ped) is None:
            entries.pop(ped, None)
        else:
            entries[ped] = snapshot[ped]
    write_entries(entries)


def leaving_peds():
    """The avatars whose banks may leave the run-time data: restored ones whose cleanup is pending, and those whose archive vanished."""
    entries = registry_entries()
    return restored(entries) | vanished(entries)


def file_identity(path):
    """Which file it is now (size, time of change and file index), or None when there is none: what tells a file from another of the same name."""
    try:
        status = Path(path).stat()
    except FileNotFoundError:
        return None
    except OSError as problem:  # a file that cannot be read is not a file that is not there: it is never taken for one (nor for any file it was)
        return f"unreadable:{problem.errno}"
    return f"{status.st_size}:{status.st_mtime_ns}:{status.st_ino}" if stat.S_ISREG(status.st_mode) else None  # the file index: a moved file keeps it, a copy has its own


def archive_identity(ped):
    """Which archive file the avatar's archive is now, to tell a restore that was done from one that was undone."""
    return file_identity(MODS / kind_of(ped)[0]) if kind_of(ped) else None


def installed_registry():
    """{ped: fingerprint} of the avatars that are installed: not restored, and with their archive in the mods folder. An avatar whose
    archive was deleted by hand is not asked for (its package, its data): it leaves the run-time data with the next sync."""
    entries = registry_entries()
    away, missing = restored(entries), vanished(entries)
    gone = missing - away
    if gone and not gone <= _told_forgotten:
        _told_forgotten.update(gone)
        print(message("registry_forgotten", peds=", ".join(sorted(gone)), archive=", ".join(sorted({kind_of(ped)[0] for ped in gone}))), flush=True)
    unsure = {ped for ped, entry in entries.items() if entry["leaving"] and entry["restored_with"] is None and ped not in missing}
    if unsure and not {"unsure:" + ped for ped in unsure} <= _told_forgotten:
        _told_forgotten.update("unsure:" + ped for ped in unsure)  # a registry of an earlier version: it does not say which archive the restore left
        print(message("registry_pending_unverified", peds=", ".join(sorted(unsure))), flush=True)
    return {ped: entry["fingerprint"] for ped, entry in entries.items() if ped not in away | missing}


def remember(peds, remove=False, fingerprints=None, ids=None, leaving=None, runtime_ids=None, installing=None, restored_with=None, restored_packs=None):
    """Writes the registry. A ped given without a fingerprint or id keeps the one it had, unless `fingerprints` / `ids` name it (None:
    installed without a package, nothing is known of it). `leaving` sets the cleanup-pending mark (and the identity of the archive it was
    restored in, or `restored_with` when the file it will be is known beforehand), `restored_packs` the DLC packs the restore left,
    `runtime_ids` the confirmed banks, `installing` the mark of an installation that has not finished."""
    entries = registry_entries()
    for ped in peds:
        if remove:
            entries.pop(ped, None)
            continue
        entry = entries.get(ped, blank_entry())
        if fingerprints is not None:
            entry["fingerprint"] = fingerprints.get(ped, entry["fingerprint"])
        if ids is not None:
            if ped in ids and ids[ped] != entry["char_id"] and entry["char_id"]:
                if entry["runtime_id"] is None:
                    entry["runtime_id"] = entry["char_id"]  # the id changes: what the data files hold is still the old one until a sync says otherwise
                elif entry["runtime_id"] and entry["runtime_id"] != entry["char_id"]:  # a change that was never confirmed: the data may hold the old id or that one
                    entry["earlier_ids"] = sorted({*entry["earlier_ids"], entry["char_id"]})
            entry["char_id"] = ids.get(ped, entry["char_id"])
        if runtime_ids is not None and ped in runtime_ids:
            entry["runtime_id"] = runtime_ids[ped]
        if leaving is not None:
            entry["leaving"] = bool(leaving)
            entry["restored_with"] = (restored_with or archive_identity(ped)) if leaving else None
            if not leaving:
                entry["restored_packs"] = {}
        if installing is not None:
            entry["installing"] = bool(installing)
        if restored_packs is not None:
            entry["restored_packs"] = dict(restored_packs)
        entries[ped] = entry
    write_entries(entries)


def announce_runtime(ids):
    """Right before the data of `ids` ({ped: id}) are swapped in: an avatar the registry says holds no bank (runtime_id 0), or whose id it does
    not know, may hold one from now on. If the process dies before `confirm_runtime`, the bank still has an owner."""
    entries, changed = registry_entries(), False
    for ped, char_id in ids.items():
        entry = entries.get(ped)
        if entry is None:
            continue
        before = json.dumps(entry, sort_keys=True)
        if entry["char_id"] and entry["char_id"] != char_id and entry["runtime_id"] != 0 and entry["char_id"] != entry["runtime_id"]:
            entry["earlier_ids"] = sorted({*entry["earlier_ids"], entry["char_id"]})  # that id may still be in the data
        entry["char_id"] = char_id
        entry["runtime_id"] = entry["runtime_id"] or None
        changed = changed or json.dumps(entry, sort_keys=True) != before
    if changed:
        write_entries(entries)


def confirm_or_tell(ids, finished):
    """`confirm_runtime`; False, with the reason told, when the registry cannot be written (the data ARE updated: the next run finishes)."""
    try:
        confirm_runtime(ids, finished)
        return True
    except OSError as failure:
        print(message("runtime_registry_failed", reason=str(failure)), flush=True)
        return False


def confirm_runtime(ids, finished):
    """The run-time data now describe the avatars of `ids` ({ped: id}) and no longer hold the banks of `finished` (the avatars that were
    leaving when the data were prepared): the registry says so. An avatar that was restored is forgotten; one whose archive is only missing
    is kept (the archive may come back), with no bank."""
    entries = registry_entries()
    for ped, char_id in ids.items():
        if ped in entries:
            entries[ped]["runtime_id"], entries[ped]["earlier_ids"] = char_id, []
            if entries[ped]["leaving"]:  # the data are made for it: it is installed (its archive is not the one the restore left)
                entries[ped].update(leaving=False, restored_with=None, restored_packs={})
    for ped in finished:
        if ped not in entries:
            continue
        if entries[ped]["leaving"]:
            entries.pop(ped)
        else:
            entries[ped]["runtime_id"], entries[ped]["earlier_ids"] = 0, []  # no bank: no id the data may still hold either
    write_entries(entries)


def project_npcs_dir():
    """Where the builder keeps the package of every avatar it made: `<project root>/npcs` (the Enhanced project root in the Enhanced mode)."""
    import vrc2gtav_paths
    return Path(vrc2gtav_paths.get_project_root()) / "npcs"


def runtime_plan(npcs_dir, batch, building=False, filters=True, recorded=None):
    """The avatars the run-time data must describe: every one the registry knows is installed, plus the batch, each with its package folder.

    Returns (entries, problems); problems is {"missing": [no package], "changed": [package no longer the one that was installed],
    "unusable": [batch avatars without a draw filter], "unfinished": [installed avatars an installation did not finish]}. `building` is the check before the build: the packages of the batch do not exist
    yet. `filters` False is the check right after the export, before the conversion has made the draw filter of the batch (the avatars
    that are installed already have theirs and are always judged with it). `recorded` is the registry to use (default: what is installed)."""
    recorded = installed_registry() if recorded is None else recorded
    entries, problems = [], {"missing": [], "changed": [], "unusable": [], "unfinished": []}
    unfinished = sorted(unfinished_peds() - set(batch))  # what its archives hold is not known: it is built again or restored, nothing is built on it
    problems["unfinished"].extend(unfinished)  # (whatever else the registry says of them: an avatar can be unfinished and marked as restored at once)
    for ped in sorted(set(recorded) | set(batch), key=runtime_sync.avatar_order):
        folder = Path(npcs_dir) / ped
        if building and ped in batch:
            continue
        in_batch = ped in batch
        if ped in unfinished:
            continue
        if not runtime_sync.is_usable(folder, filters=False):
            problems["missing"].append(ped)
            continue
        if (filters or not in_batch) and not runtime_sync.is_usable(folder):
            problems["unusable" if in_batch else "missing"].append(ped)
            continue
        if not in_batch and recorded.get(ped):
            try:
                same = runtime_sync.same_package(folder, recorded[ped])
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
    """The registry lists installed avatars of an archive the mods folder no longer has: building another one alone would start from the
    original archive and send them back to the originals without a word."""
    entries = registry_entries()
    away = restored(entries)
    recorded = {ped for ped in entries if ped not in away}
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


def check_banks_early(root, batch, known, leaving, entries=()):
    """Before the long build: the banks of the installed data that no registered avatar explains cannot all belong to the avatars of the
    batch whose id is not known yet (a new one, or one registered without an id: an avatar installed by hand may own a bank of its own).
    The ids of the registered avatars' packages, which are here already, count as known."""
    candidates = {ped: runtime_sync.as_ids(known.get(ped)) for ped in set(registry()) | set(batch) | set(leaving)}
    try:
        for ped, char_id in runtime_sync.entry_char_ids([(ped, folder) for ped, folder in entries if ped not in batch]).items():
            candidates[ped] = candidates.get(ped, set()) | {char_id}
    except (OSError, ValueError, runtime_sync.RuntimeRefused):
        pass  # a package that cannot be read is refused by the stages that follow, with its own reason
    foreign = runtime_sync.unexplained_banks(runtime_sync.installed_runtime(root)["ids"], candidates)  # an avatar owns one bank, not two
    unknown_identity = [ped for ped in batch if not known.get(ped)]
    if len(foreign) > len(unknown_identity):
        raise runtime_sync.RuntimeRefused("runtime_unknown_installed", names=", ".join(f"char id {char_id}" for char_id in foreign), path=root)


def warn_taken_over(root, ids, known):
    """A bank of the installed data that no registered avatar owns and that a new avatar takes with its id (an avatar installed by hand with
    the same id): the new one replaces it. That is what a rebuild of the harness's own avatars looks like, so it is told, not refused."""
    installed, registered = runtime_sync.installed_runtime(root)["ids"], registry()
    for ped, char_id in sorted(ids.items()):
        if ped in registered and not known.get(ped):
            continue  # registered without an id (an older registry): the bank is most likely its own
        if char_id in installed and char_id not in runtime_sync.as_ids(known.get(ped)) and not any(char_id in runtime_sync.as_ids(other) for other in known.values()):
            print(message("runtime_bank_replaced", ped=ped, char_id=char_id), flush=True)


def precheck_runtime(packages, batch, stage="final"):
    """Everything about the run-time data that can be known before a byte is written: the packages, the limits, the avatars the installed
    data speaks of, the plugins and the leftovers of an earlier update. The stages: "early" is the start of the builder, before the packages
    of the batch exist; "start" is right after the export, before the conversion has made their draw filters; "final" is after the
    conversion, with the filters the plugin will read."""
    root = runtime_root()
    npcs_dir = project_npcs_dir() if packages is None else next(iter(packages.values()))[0].parent.parent
    recorded = installed_registry()
    leaving = leaving_peds() - set(batch)  # an avatar that is rebuilt is not leaving
    known = known_runtime_ids()
    entries, problems = runtime_plan(npcs_dir, set(batch), building=stage == "early", filters=stage == "final", recorded=recorded)
    if any(problems.values()):
        refuse("runtime_incomplete", problems=describe_problems(problems), path=npcs_dir)
    try:
        runtime_sync.check_plugins(PLUGIN_DIR, PLUGIN_DIR == DEFAULT_PLUGIN_DIR)
        runtime_sync.check_no_leftovers(root)
        if stage == "early":
            names = set(recorded) | set(batch)
            characters = {runtime_sync.character_key(ped) for ped in names}
            if len(characters) > runtime_sync.MAX_AVATARS:
                raise runtime_sync.RuntimeRefused(
                    "runtime_invalid",
                    reason=f"{len(characters)} distinct characters ({len(names)} peds; the data files hold 1 to {runtime_sync.MAX_AVATARS} banks)",
                )
            runtime_sync.check_covered(root, names, known_ids=known, dropping=leaving)
            check_banks_early(root, batch, known, leaving, entries)
        elif entries:
            ids = runtime_sync.validate(root, entries, known_ids=known, dropping=leaving, filters=stage == "final")
            if stage == "final":
                warn_taken_over(root, {ped: char_id for ped, char_id in ids.items() if ped in batch}, known)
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
    """After a successful sync the avatars registered without a fingerprint or a character id (older registries), or with a fingerprint of
    the first algorithm, get the current ones: from then on a package that no longer matches is noticed."""
    known = registry_entries()
    missing = [ped for ped, _folder in entries if ped in known and not known[ped]["installing"]
               and (not (known[ped]["fingerprint"] or "").startswith(runtime_sync.FINGERPRINT_VERSION) or not known[ped]["char_id"])]
    if not missing:
        return
    folders = dict(entries)
    try:
        ids = runtime_sync.entry_char_ids([(ped, folders[ped]) for ped in missing])
        prints = {ped: runtime_sync.package_fingerprint(folders[ped]) for ped in missing}
    except (OSError, ValueError, runtime_sync.RuntimeRefused):
        return  # nothing to learn from: the next build tries again
    remember(missing, fingerprints=prints, ids=ids)


def fingerprint_entries(entries):
    """{ped: fingerprint} of the package of every avatar the run-time data are made from (not only the batch)."""
    found = {}
    for ped, folder in entries:
        try:
            found[ped] = runtime_sync.package_fingerprint(folder)
        except (OSError, ValueError) as problem:
            refuse("runtime_invalid", reason=f"{ped}: {problem}")
    return found


def check_entries_unchanged(entries, judged):
    """The packages of every avatar of the data are still the ones that were judged (nothing touched them while the build ran)."""
    now = {}
    for ped, folder in entries:
        try:
            now[ped] = runtime_sync.package_fingerprint(folder)
        except (OSError, ValueError):
            now[ped] = None
    changed = sorted(ped for ped, fingerprint in judged.items() if now.get(ped) != fingerprint)
    if changed:
        refuse("runtime_changed", peds=", ".join(changed))


def check_plan_unchanged(prepared, batch):
    """What the data were prepared for is still so: the packages of every avatar (`check_entries_unchanged`) and which avatars leave them (an
    avatar that was reinstalled, or restored, by hand since is not the one the plan described)."""
    check_entries_unchanged(prepared.entries, prepared.fingerprints)
    changed = {*((leaving_peds() - set(batch)) ^ set(prepared.leaving)), *(f"char id {bank}" for bank in runtime_sync.installed_runtime(runtime_root())["ids"] ^ prepared.banks)}
    if changed:
        refuse("runtime_state_changed", peds=", ".join(sorted(changed)))


def prepare_runtime(packages, batch, report=say, expected=None):
    """The run-time files of the build, made and checked in the work folder with nothing written to the game folder (`runtime_sync.prepare`):
    the plan of every installed avatar, the plugins (copied here: what was checked is what is installed), the leftovers, the generator and
    what it made. Returns (prepared, entries); `prepared.fingerprints` is what the packages of every avatar were when they were judged and
    `prepared.leaving` the avatars whose banks the data no longer hold. A refusal here costs nothing: it comes before the first archive.
    `expected` is {ped: fingerprint} as the batch was judged: a package that changed since is refused."""
    root = runtime_root()
    npcs_dir = next(iter(packages.values()))[0].parent.parent
    leaving = leaving_peds() - set(batch)
    banks = set(runtime_sync.installed_runtime(root)["ids"])  # the banks of the data the plan is judged against: before the data are made, not after
    try:
        entries, problems = runtime_plan(npcs_dir, set(batch))
        if any(problems.values()):
            raise runtime_sync.RuntimeRefused("runtime_incomplete", problems=describe_problems(problems), path=npcs_dir)
        fingerprints = fingerprint_entries(entries)
        if expected:
            changed = sorted(ped for ped in expected if fingerprints.get(ped) != expected[ped])
            if changed:
                raise runtime_sync.RuntimeRefused("runtime_changed", peds=", ".join(changed))
        print(message("runtime_sync", count=len(entries), path=root), flush=True)
        steps = {"generate": message("runtime_step_generate", count=len(entries))}

        def progress(fraction, step_name):
            report(RUNTIME_LOW + (RUNTIME_HIGH - RUNTIME_LOW) * fraction, steps[step_name])

        prepared = runtime_sync.prepare(root, entries, PLUGIN_DIR, generate=runtime_generator, dropping=leaving, known_ids=known_runtime_ids(),
                                        progress=progress, scratch_parent=WORK / "runtime_data", require_manifest=PLUGIN_DIR == DEFAULT_PLUGIN_DIR)
    except runtime_sync.RuntimeRefused as refusal:
        refuse_runtime(refusal)
    except (OSError, ValueError, subprocess.CalledProcessError) as failure:
        refuse("runtime_invalid", reason=str(failure))
    prepared.fingerprints, prepared.leaving, prepared.entries = fingerprints, set(leaving), entries
    prepared.banks = banks
    return prepared, entries


def publish_runtime(prepared, entries, batch, report=say):
    """Swaps the prepared run-time files into the game folder (all or nothing) and confirms them in the registry: the banks they hold are
    now the ones of the packages, and the avatars that were leaving when they were prepared are gone from them. A failure leaves the previous
    files, and the registry still says what they hold, so the build can simply be repeated. Returns False when the data are published and the
    registry could not be told (the next operation finishes: the build is not called done)."""
    root = runtime_root()
    steps = {"publish": message("runtime_step_publish")}
    try:
        announce_runtime(prepared.ids)
        result = prepared.publish(replace_with_retry, lambda fraction, step_name: report(99.0 + 0.9 * fraction, steps[step_name]))
    except runtime_sync.RuntimeRefused as refusal:
        refuse("runtime_failed", reason=message(refusal.key, **refusal.values), path=root)
    except (OSError, ValueError) as failure:
        refuse("runtime_failed", reason=str(failure), path=root)
    # The Animator bundle of every installed avatar goes to animator_profiles/<ped>/ (what the runtime in the plugin reads): the build already
    # exported it next to the package. An avatar whose bundle cannot be put there still plays, so a problem is a warning, never a failed build.
    def note(text):
        print(f"[Animator] {text}", flush=True)

    try:
        installed = set(installed_registry())  # the avatars that are installed now: not the ones that leave in this very build
    except (OSError, ValueError):
        installed = None
    bundles, bundle_problems = runtime_sync.publish_bundles(root, entries, replace_with_retry,
                                                            warn=lambda name, error: print(message("runtime_cleanup_warning", name=name, error=error), flush=True),
                                                            notes=note, installed=installed)
    for name, error in bundle_problems:  # a bundle that could not be put there: its own words, NOT the cleanup warning (that one tells the user to delete files by hand; audit 66 final: Codex 4, fourth round)
        note(f"{name}: the bundle could not be installed ({error}); the avatar plays as converted, the Animator is missing: build again")
    result = {**result, "changed": [*result["changed"], *(f"{runtime_sync.BUNDLE_DIR}/{ped}" for ped in bundles)]}
    report_sync(result)
    if not confirm_or_tell(prepared.ids, prepared.leaving):
        return False
    with contextlib.suppress(OSError):  # only what makes the next check stricter: the next build learns it
        learn_registry(entries)
    return True


def sync_runtime_files(packages, batch, report=say, expected=None, known_ids=None):
    """Prepares and publishes the run-time files in one go (see `prepare_runtime` and `publish_runtime`, which the build keeps apart)."""
    if packages is None:  # the Gen8 conversion and the direct script have no packages
        print(message("runtime_direct"), flush=True)
        return
    prepared, entries = prepare_runtime(packages, batch, report, expected)
    with prepared:
        return publish_runtime(prepared, entries, batch, report)


def runtime_after_restore(removed, report=None):
    """The avatars that were restored (`removed`) and those whose cleanup an earlier restore left pending leave the run-time data. They are
    marked `leaving` in the registry, which keeps the id of their banks: whatever happens here, the next restore or build can finish.

    The files are made again from the avatars that remain; taken away when none remains. Both only when the installed data speaks of
    nothing but registered avatars (a bank whose owner cannot be shown is never let go: the cleanup tool is for that). When that cannot be
    done, the chains and the point of view of the leaving avatars are at least taken out, together or not at all, the pending marks stay and
    the reason is told. Returns 0, or 1 when even that failed. `report(percent, text)` moves the bar from RESTORE_SHARE to the end."""
    root = runtime_root()
    entries_all = registry_entries()
    leaving = leaving_peds()
    banks = set(runtime_sync.installed_runtime(root)["ids"])
    known = known_runtime_ids()
    remaining = installed_registry()
    reason = ""
    tell = report or (lambda _percent, _text: None)

    def warn(name, error):
        print(message("runtime_cleanup_warning", name=name, error=error), flush=True)

    try:  # the Animator bundles of the avatars that leave go first: without their avatar they mean nothing, and a restore that stops later leaves them gone
        runtime_sync.remove_bundles(root, sorted(set(removed) | leaving), replace_with_retry, warn, notes=lambda text: print(f"[Animator] {text}", flush=True))
    except (OSError, ValueError, runtime_sync.RuntimeRefused) as failure:
        print(f"[Animator] {runtime_sync.BUNDLE_DIR}: the bundles could not be taken away ({failure}); the restore can be run again", flush=True)  # not the cleanup warning: that one says to delete the folder by hand
    try:
        if not entries_all:
            reason = message("runtime_reason_unregistered")
        else:
            try:  # does the installed data speak of anything beyond the avatars the registry knows?
                runtime_sync.check_covered(root, [], {}, dropping=set(entries_all), known_ids=known)
            except runtime_sync.RuntimeRefused as refusal:
                reason = message("runtime_reason_unmanaged", names=refusal.values["names"]) if refusal.key == "runtime_unknown_installed" \
                    else message(refusal.key, **refusal.values)
        if not reason and not remaining:
            tell(RESTORE_SHARE + 4, message("runtime_step_publish"))
            runtime_sync.check_no_leftovers(root)
            gone = runtime_sync.remove_runtime_data(root, replace=replace_with_retry, warn=warn)
            if gone:
                print(message("runtime_removed", files=", ".join(gone)), flush=True)
            return 0 if confirm_or_tell({}, leaving) else 1
        if not reason:
            entries, problems = runtime_plan(project_npcs_dir(), set(), recorded=remaining)
            if any(problems.values()):
                reason = describe_problems(problems)
            else:
                steps = {"generate": message("runtime_step_generate", count=len(entries)), "publish": message("runtime_step_publish")}

                def progress(fraction, step_name):
                    tell(RESTORE_SHARE + (99.5 - RESTORE_SHARE) * fraction, steps[step_name])

                with runtime_sync.prepare(root, entries, PLUGIN_DIR, generate=runtime_generator, dropping=leaving, known_ids=known,
                                          progress=progress, scratch_parent=WORK / "runtime_data",
                                          require_manifest=PLUGIN_DIR == DEFAULT_PLUGIN_DIR) as prepared:
                    if leaving_peds() != leaving or runtime_sync.installed_runtime(root)["ids"] != banks:  # somebody put an avatar back, or touched the data, meanwhile
                        print(message("runtime_state_changed", peds=", ".join(sorted(leaving_peds() ^ leaving)) or "-"), flush=True)
                        return 1
                    announce_runtime(prepared.ids)
                    result = prepared.publish(replace_with_retry, progress)
                report_sync(result)
                return 0 if confirm_or_tell(prepared.ids, leaving) else 1
    except runtime_sync.RuntimeRefused as refusal:
        if refusal.key == "runtime_rollback_failed":  # the files are half-way between two states: nothing else is done on top of that
            print(message(refusal.key, **refusal.values), flush=True)
            return 1
        reason = message(refusal.key, **refusal.values)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as failure:
        reason = str(failure) or type(failure).__name__
    tell(RESTORE_SHARE + 4, message("runtime_step_publish"))
    names = sorted(set(removed) | leaving)
    try:
        changed = runtime_sync.strip_peds(root, set(names), replace=replace_with_retry, warn=warn)
    except runtime_sync.RuntimeRefused as failure:
        print(message(failure.key, **failure.values) if failure.key == "runtime_rollback_failed"
              else message("runtime_restore_failed", peds=", ".join(names), path=root, reason=f"{reason}; {message(failure.key, **failure.values)}"), flush=True)
        return 1
    except (OSError, ValueError) as failure:
        print(message("runtime_restore_failed", peds=", ".join(names), path=root, reason=f"{reason}; {failure}"), flush=True)
        return 1
    print(message("runtime_stripped", peds=", ".join(names), files=", ".join(changed) or "-", reason=reason), flush=True)
    return 0


def early_preflight(options, peds):
    """At the start of the builder, before the (long) build, with the peds the common builder resolved from its own arguments: what already
    tells that the install would be refused. The same checks run again when the packages exist (`precheck_runtime`) and before every
    write (`protect_batch`), but a refusal here costs no build."""
    if not peds:
        return
    say(0.2, message("preflight_check", count=len(peds)))  # the bar starts moving before the checks that take a while
    _told_forgotten.clear()
    deploy_safety_helper.begin_operation()  # the backups it counts are those of this run, not of a session an earlier run in this process left
    try:
        check_game_closed()
        check_runtime_root()
        with locked(LOCK_WAIT_SECONDS):  # what a killed operation left is dealt with BEFORE the checks that read the installed data: they would refuse the very state it left
            check_game_closed()  # the wait for the lock may have been long: the game may have been opened meanwhile
            clear_temporaries()
            recover_runtime()
        groups = group_peds(peds)
        check_registered_archives(groups, peds)
        precheck_runtime(None, peds, "early")
        clear_work()  # an earlier run's leftovers would count as room that is not free
        say(0.6, message("preflight_dlc"))
        overrides = find_dlc_overrides(peds)
        archives = list(dict.fromkeys([MODS / outer for outer, _nested in groups] + [MODS / dlc.relative_to(ENHANCED) for dlc in overrides]))
        count = len({runtime_sync.character_key(ped) for ped in set(installed_registry()) | set(peds)})
        check_room_for_batch([archive for archive in archives if archive.is_file()], [archive for archive in archives if not archive.is_file()], WORK,
                             runtime_sync.runtime_files(runtime_root()), regenerate_bytes(count))
    finally:
        deploy_safety_helper.end_operation()


def install_everything(peds, staged, staged_dlc, fingerprints, char_ids, report):
    """Swaps in the archives and the DLC packs that are packed. The registry says first that the installation of every avatar of the batch has
    begun (their ids, and `installing`: what an archive holds is not known until the whole is done); an avatar whose archive was not replaced
    when something fails is put back as it was, the others stay marked, and nothing is built on them until they are built again or restored."""
    snapshot = registry_entries()
    remember(peds, ids=char_ids, installing=True, leaving=False)  # an avatar that was restored and is built again is no longer waiting for its cleanup
    swapped = set()
    try:
        for group, archive, new in staged:
            before = file_identity(archive)
            try:
                install_main_archive(archive, new, group)
            finally:
                if file_identity(archive) != before:
                    swapped.update(group)
            report(93.0, message("write", size=round(archive.stat().st_size / 1e6), path=archive))
        install_dlc_packs(staged_dlc, report, 95.0, 99.0)
    except BaseException:
        with contextlib.suppress(OSError):
            put_back(snapshot, [ped for ped in peds if ped not in swapped])
        raise
    remember(peds, fingerprints=fingerprints, ids=char_ids, leaving=False, installing=False)


def stage_archive(target, folder, stack):
    """Packs `folder` into a new archive beside `target` (the folder of the new file goes into `stack`, which removes it): the mod that is
    installed is not touched, and whatever the packing refuses (a table too large, a resource too big) is found out before anything is installed."""
    if target.resolve() == (ENHANCED / target.relative_to(MODS)).resolve():
        raise ValueError("Enhanced mods must be separate from the game archives")
    scratch = stack.enter_context(owned_folder(target.parent))  # the folder of a DLC pack does not exist in a mods folder that is new
    output = scratch / target.name
    build_rpf7_open_streaming(output, folder)
    say_rpf7_audit(output, target)
    return output


def say_rpf7_audit(archive, target):
    """The audit of the Legacy deploy on the packed archive (the container of the Enhanced is RPF7 too: what changes is the resources inside it) and its
    line, `[RPF7 PATCH] <name>: enc='OPEN', ... 0 entries`: this packer writes the archive open and already right, so nothing is patched."""
    import ped_damage_helper
    with open(archive, "rb") as handle:
        if handle.read(4) != b"7FPR":  # what the packer writes is always RPF7: anything else is not an archive to audit (a test double)
            return
    audit = ped_damage_helper.inspect_rpf7_archive_limits(archive)
    if audit["resource_overflows"]:
        raise ValueError(f"RPF7 16 MiB resource overflow (f_size=0xFFFFFF) in {target.name}: {audit['resource_overflows'][:5]}")
    if audit["offset_overflows"] or not audit["archive_size_ok"]:
        raise ValueError(f"RPF7 4.00 GiB sector offset overflow in {target.name}: size={audit['total_bytes']:,}, overflows={audit['offset_overflows'][:5]}")
    if audit["compressed_binaries"]:
        raise ValueError(f"RPF7 uncompressed-binary TOC check failed in {target.name}: {audit['compressed_binaries'][:5]}")
    print(project_i18n.translate("repack.rpf7_patched_summary", filename=target.name, count=0), flush=True)


def install_staged(target, staged):
    """Swaps a packed archive in (the one it replaces was saved with the rest of the batch). Says it with the lines of the Legacy deploy."""
    label = f"Deploy {target.name}" if target.parent == MODS else f"Deploy {target.parent.name}/{target.name}"
    print(project_i18n.translate("repack.installing_start", label=label, megabytes=staged.stat().st_size / (1024.0 * 1024.0), dest=target), flush=True)
    replace_with_retry(staged, target)
    deploy_safety_helper.mark_installed(target)
    print(project_i18n.translate("repack.installed_ok", label=label), flush=True)


def install_main_archive(target, staged, installing=()):
    """`install_staged` for an archive that holds avatars: the ones restored in it stay marked (the archive is another file from now on, but
    it was made from the one they were restored in). Not the ones being installed now (`installing`): their archive is the one with their mod."""
    still = [ped for ped in restored(registry_entries()) if ped not in installing and kind_of(ped) and MODS / kind_of(ped)[0] == target and target.is_file()]
    if still:  # the mark names the file that is there and the one that will be: whichever the process dies on, they stay marked
        remember(still, leaving=True, restored_with=f"{file_identity(target)}|{file_identity(staged)}")
    install_staged(target, staged)
    if still:
        remember(still, leaving=True)


def publish(target, folder):
    """Keep the existing mod intact on a failed repack, and save it before the new one replaces it (already done for a batch)."""
    with contextlib.ExitStack() as stack:
        staged = stage_archive(target, folder, stack)  # a failed repack costs no backup and leaves the old mod alone
        save_previous_mod(target)
        install_staged(target, staged)


def owns_file(ped, name):
    """The file of a DLC pack (`name`, a path inside it) is a file of the avatar `ped`."""
    parts = Path(name).parts
    return bool(parts) and (parts[0].lower() == ped.lower() or Path(name).stem.lower() == ped.lower())


def packs_changed(entry):
    """A DLC pack a restore left is another file now (a mod put back by hand). A build that repacks it renews the mark first (`renew_pack_marks`)."""
    return any(file_identity(MODS / name) is not None and not same_identity(file_identity(MODS / name), identity) for name, identity in entry["restored_packs"].items())


def same_identity(current, recorded):
    """The file is one of those the mark names (`a|b`). A mark made before the file index was part of the identity (`size:time`) still counts."""
    return any(current == option or (option.count(":") == 1 and current.rsplit(":", 1)[0] == option) for option in (recorded or "").split("|"))


def renew_pack_marks(pack, identity):
    """The pending avatars that were restored with this DLC pack are restored with the file it is now (`identity`, or `old|new` while it is swapped).
    Only those that count as restored right now (`restored`): a pack somebody put back by hand, or one this operation could not swap, never becomes
    the mark of an avatar again just because the mark is renewed."""
    entries, changed = registry_entries(), False
    eligible = restored(entries)
    for ped, entry in entries.items():
        if ped in eligible and pack in entry["restored_packs"]:
            entry["restored_packs"][pack], changed = identity, True
    if changed:
        write_entries(entries)


def restore(all_peds, names, dry):
    """One operation: alone on the mods folder, its backups share a set, and a refusal for lack of room comes before the first archive is touched."""
    deploy_safety_helper.begin_operation()
    try:
        if dry:
            return restore_peds(all_peds, names, dry)
        with operation():
            return restore_peds(all_peds, names, dry)
    finally:
        _dlc_cache.clear()
        deploy_safety_helper.end_operation()


def restore_peds(all_peds, names, dry):
    """Gives the peds back to the game's own files and takes them out of the run-time data.

    `all_peds` means every avatar the registry knows, those whose cleanup an earlier restore left pending included (their archives are
    already restored: only the run-time part is repeated, unless the archive is another file by now). An avatar whose main archive is not
    installed still leaves the data, and its DLC packs are restored; an avatar the registry does not know and whose archive is not installed
    is skipped and said so. When nothing is installed and nothing is pending nothing at all is touched. Data files of avatars the registry
    does not know are never removed here: `enhanced\\clean_runtime.bat` is for that."""
    entries = registry_entries()
    peds = sorted(entries) if all_peds else [ped.strip() for ped in names.split(",") if ped.strip()]
    group_peds(peds)  # a name the builder cannot place is refused whatever else is asked
    if dry:
        return 0
    if not peds:
        print(message("restore_nothing_registered", path=runtime_root()), flush=True)
        say(100.0, message("restore_nothing_done"))
        return 0
    check_game_closed()
    check_runtime_root()  # a mods folder that is a copy would send the run-time files of the restore to the folder of the real game
    # the archives of the pending ones were restored by the restore that left them so: unless the archive there is another file now
    pending = restored(entries)
    todo = [ped for ped in peds if ped not in pending]
    registered = [ped for ped in todo if ped in entries]
    # Only touch the requested components. Keep other characters in the same RPF.
    changes = {}
    for (outer, nested), group in (group_peds(todo) if todo else {}).items():
        patterns = []
        for ped in group:
            if is_component_ped(ped):
                patterns.extend((ped + ".yft", ped + ".ydd", ped + ".ytd"))
            else:
                patterns.extend((ped + ".yft", ped + "/*.ydd", ped + "/*.ytd"))
        changes.setdefault(ENHANCED / outer, {})[nested] = patterns
    dlc_overrides = find_dlc_overrides(todo) if todo else {}
    changes.update(dlc_overrides)
    targets = {original: MODS / original.relative_to(ENHANCED) for original in changes}
    pack_owners = {targets[original].relative_to(MODS).as_posix(): {ped for ped in todo if any(owns_file(ped, name) for files in nested.values() for name in files)} or set(todo)
                   for original, nested in dlc_overrides.items()}  # which avatars each pack holds (all of them when the files do not say)
    for original, target in targets.items():
        if not target.is_file():
            owners = [ped for ped in todo if (kind_of(ped) or ("",))[0] == target.name]
            print(message("restore_skipped", archive=target, peds=", ".join(owners or todo)), flush=True)
    existing = [original for original in changes if targets[original].is_file()]
    restorable = [ped for (outer, _nested), group in (group_peds(todo) if todo else {}).items() if (MODS / outer).is_file() for ped in group]
    leaves = sorted(set(restorable) | set(registered))  # a registered avatar whose archive is gone leaves the data too
    if not leaves and not existing and not pending:
        print(message("restore_nothing_done"), flush=True)  # nothing was installed to restore, nothing is changed
        say(100.0, message("restore_nothing_done"))
        return 0
    # the extractions of a restore are made one archive at a time inside the mods folder, the run-time data in the work folder: both disks count
    regenerate = regenerate_bytes(len({runtime_sync.character_key(ped) for ped in set(installed_registry()) - set(leaves)}))
    check_room_for_batch([targets[original] for original in existing], [], MODS, runtime_sync.runtime_files(runtime_root()), regenerate, WORK, one_by_one=True)
    steps_total, steps_done = max(1, 3 * len(existing)), 0

    def tick(target, text):
        nonlocal steps_done
        say(RESTORE_SHARE * steps_done / steps_total, f"{target.name}: {message(text)}")
        steps_done += 1

    with contextlib.ExitStack() as stack:
        staged = []
        for original in existing:  # every new archive is packed before any is installed
            archives, target = changes[original], targets[original]
            with owned_folder(MODS) as temp:  # gone before the next one: the room is counted for one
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
                staged.append((target, stage_archive(target, outer, stack)))
        # the DLC packs first: the mark goes with the main archive, and a marked avatar is not looked for in the packs again
        staged.sort(key=lambda item: item[0].parent == MODS)
        check_room_before_writing(None, [target for target, _staged in staged], runtime_sync.runtime_files(runtime_root()), regenerate)
        save_backups([target for target, _staged in staged], runtime_sync.runtime_files(runtime_root()))
        left = sorted(ped for ped in leaves if ped in entries)
        snapshot = registry_entries()
        packs = {target.relative_to(MODS).as_posix(): file_identity(new) for target, new in staged if target.parent != MODS}
        swapped_any = False
        try:
            # said before the first swap: which packs each avatar is restored in (the identity they will have) and that the restore is under way for the avatars
            # whose archive is there: a restore that dies between the packs and the archive does not leave them looking untouched
            remember([ped for ped in left if kind_of(ped) and (MODS / kind_of(ped)[0]).is_file()], installing=True)
            for ped in left:
                remember([ped], restored_packs={pack: identity for pack, identity in packs.items() if ped in pack_owners.get(pack, ())})
            for target, new in staged:
                pack = target.relative_to(MODS).as_posix() if target.parent != MODS else None
                if pack:  # the avatars restored before that are in this pack too keep their mark: it names the file that is there and the one that will be
                    renew_pack_marks(pack, f"{file_identity(target)}|{file_identity(new)}")
                before = file_identity(target)
                done = [ped for ped in leaves if ped in entries and (kind_of(ped) or ("",))[0] == target.name]
                if done:  # said before the swap, naming the file it leaves: a process that dies in between does not leave a restored avatar installed
                    remember(done, leaving=True, restored_with=file_identity(new))
                try:
                    install_main_archive(target, new)
                finally:
                    swapped_any = swapped_any or file_identity(target) != before
                if pack:
                    renew_pack_marks(pack, file_identity(target))
                if done:  # and after each archive: a restore that stops halfway has said what it already did
                    remember(done, leaving=True, installing=False)
        except BaseException:
            if not swapped_any:  # nothing was touched: the registry says what it said
                with contextlib.suppress(OSError):
                    put_back(snapshot, left)
            raise
    remember([ped for ped in leaves if ped in entries], leaving=True, installing=False)  # restored; the bank may still be in the data until the sync says it is not
    remember([ped for ped in pending if ped in entries], installing=False)  # the ones restored before keep the mark they have: only the unfinished note goes
    code = runtime_after_restore(sorted(set(leaves) | pending), say)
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


def group_peds(peds, packages=None):
    groups: dict = {}
    for ped in peds:
        kind = next((kind_prefix for kind_prefix in KINDS if ped.startswith(kind_prefix)), None)
        if kind is None or not ped.replace("_", "").isalnum():
            raise SystemExit(f"unsupported ped '{ped}' (supported prefixes: {', '.join(KINDS)})")
        archive_pair = COMPONENT_KINDS[kind] if (kind in COMPONENT_KINDS and is_component_ped(ped, packages)) else KINDS[kind]
        groups.setdefault(archive_pair, []).append(ped)

    return groups


def replace(peds, *, dry=False, packages=None, loose=False):
    """One operation: alone on the mods folder, its backups share a set, and a refusal for lack of room comes before the first archive is touched.
    A mods folder that is a copy (not named `mods`) is refused here as everywhere else (`check_runtime_root`), the direct command included."""
    deploy_safety_helper.begin_operation()
    try:
        if dry:
            return replace_peds(peds, dry=dry, packages=packages, loose=loose)
        with operation(LOCK_WAIT_SECONDS if packages is not None else 0):  # the long build is done: it is not thrown away
            if packages is None and unfinished_peds() - set(peds):
                refuse("runtime_incomplete", problems=describe_problems({"unfinished": sorted(unfinished_peds() - set(peds))}), path=MODS)
            return replace_peds(peds, dry=dry, packages=packages, loose=loose)
    finally:
        _dlc_cache.clear()
        deploy_safety_helper.end_operation()


def replace_peds(peds, *, dry=False, packages=None, loose=False):
    """In two parts, so that a refusal never comes between two archives: first every group is converted and packed in the work folder (the
    draw filters are made by the conversion), the run-time data files and the DLC packs are made there too, every new archive is packed
    and everything is checked (the data against the definitive filters, the plugins, the leftovers of an earlier update, what the generator
    made, the room); only then are the backups saved and the files swapped in."""
    groups = group_peds(peds, packages) if packages is not None else group_peds(peds)

    def report(percent, text):
        # The common builder reserves its final 18 percent for deployment (the bar used to spend 92 percent of it on the conversions and wait
        # at the end for the backups: see install_bar_position).
        if packages is None:
            say(percent, text)
            return
        say(82 + 0.18 * install_bar_position(percent), text)

    # The shared project config can point to a separate Legacy installation.
    dummy_drawable = REPO / "_deploy_tools" / "head_000_r.ydd"
    dummies = {".ydd": dummy_drawable, ".ytd": WORK / "dummy.ytd"}
    required = [dummy_drawable, *(source for ped in peds for source in avatar_inputs(ped, packages).values())]
    for source in required:
        if not source.is_file():
            raise SystemExit(f"missing build input: {source}")

    overrides = {}
    real = not (dry or loose)
    archives = []
    if real:
        check_game_closed()
        if packages is not None:  # the direct command writes no run-time files: where they would go does not matter to it
            check_runtime_root()
        custom_flat = packages is not None and any(is_component_ped(ped, packages) and not is_component_ped(ped) for ped in peds)
        overrides = find_dlc_overrides(peds, packages=packages) if custom_flat else find_dlc_overrides(peds)
        archives = list(dict.fromkeys([MODS / outer for outer, _nested in groups] + [MODS / dlc.relative_to(ENHANCED) for dlc in overrides]))
        if groups:
            check_registered_archives(groups, peds)
            if packages is not None:
                precheck_runtime(packages, peds, "start")  # the export exists, the conversion has not made the draw filters yet
            count = len({runtime_sync.character_key(ped) for ped in set(installed_registry()) | set(peds)})
            check_room_for_batch([archive for archive in archives if archive.is_file()], [archive for archive in archives if not archive.is_file()], WORK,
                                 runtime_sync.runtime_files(runtime_root()) if packages is not None else [],
                                 regenerate_bytes(count) if packages is not None else 0)
    if groups:
        WORK.mkdir(parents=True, exist_ok=True)
        if not dry:
            build_dummy_texture(dummies[".ytd"])
        samples = {}
        converted = []  # (group, archive to write, folder it is packed from) of every outer archive, ready to pack
        by_outer: dict = {}
        for (outer, nested), group in groups.items():
            by_outer.setdefault(outer, []).append((nested, group))
        total_steps = len(groups) * (2 if dry else 4)
        step = 0
        for outer, nested_groups in by_outer.items():
            def tick(text):
                nonlocal step
                report(RUNTIME_LOW * step / total_steps, f"{outer}: {message(text)}")
                step += 1

            base = WORK / outer.replace(".", "_")
            shutil.rmtree(base, ignore_errors=True)
            enhanced_outer = base / "enhanced_outer"
            archive = MODS / outer
            origin = archive if archive.is_file() else ENHANCED / outer
            if real:
                rage("extract", "-o", enhanced_outer, origin)
            outer_peds = []
            for nested_index, (nested, group) in enumerate(nested_groups):
                tick("read")
                if dry or loose:
                    rage("extract", "-o", enhanced_outer, ENHANCED / outer, nested)
                nested_path = enhanced_outer / nested
                template_path = nested_path
                if real and origin != ENHANCED / outer:
                    # an earlier install already rewrote these peds in the mods copy: convert from the game's own files
                    vanilla_outer = base / "vanilla_outer"
                    rage("extract", "-o", vanilla_outer, ENHANCED / outer, nested)
                    template_path = vanilla_outer / nested
                enhanced_files = base / ("enhanced_files" if nested_index == 0 else f"enhanced_files_{nested_index}")
                for ped in group:
                    flat = is_component_ped(ped, packages)
                    rage("extract", "-o", enhanced_files, template_path, f"{ped}.*")
                    if not flat:
                        rage("extract", "-o", enhanced_files, template_path, f"{ped}/*")

                tick("list" if dry else "convert")
                outputs = []
                for ped in group:
                    flat = is_component_ped(ped, packages)
                    sources = replacement_sources(ped, enhanced_files, dummies, packages)
                    print(f"{ped}: " + message("count", count=len(sources)), flush=True)
                    if dry:
                        for rel, source in sources.items():
                            print(f"  {rel} <- {source.name}")
                        continue
                    out = base / "out" / ped
                    body = body_name(ped, packages)
                    body_rel = body if flat else f"{ped}/{body}"
                    atlas_slot = atlas_name(ped, enhanced_files, packages)
                    atlas_rel = atlas_slot if flat else f"{ped}/{atlas_slot}"
                    run_worker({"ped": ped, "out": str(out), "enhanced_dir": str(enhanced_files), "body_name": body,
                                "body_rel": body_rel, "flat": flat,
                                "draw_filter": str(packages[ped][0] / "VToonTrace.txt") if packages else None,
                                "sources": {rel: str(source) for rel, source in sources.items()},
                                "shrink": {"max_side": MAX_ATLAS_SIDE, "python": sys.executable, "rage": str(RAGE), "exe": str(ENHANCED_EXE),
                                           "helper": str(Path(__file__).with_name("shrink_image.py"))} if MAX_ATLAS_SIDE else None})
                    # A DLC must reuse a blank rebound to this ped's own skeleton,
                    # while keeping the converted avatar torso/atlas (or flat files) on DLC overrides.
                    samples[ped] = {
                        "body": str(out / body_rel),
                        "atlas": str(out / atlas_rel),
                        "fragment": str(out / f"{ped}.yft"),
                        "flat": flat,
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
                nested_dir = base / ("enhanced_nested" if nested_index == 0 else f"enhanced_nested_{nested_index}")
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
                outer_peds.extend(group)
            if real and outer_peds:
                converted.append((outer_peds, archive, enhanced_outer))

        if real:
            with contextlib.ExitStack() as stack:
                prepared, entries, fingerprints, char_ids = None, [], {ped: None for ped in peds}, {ped: None for ped in peds}
                if packages is not None:
                    # the conversion made the draw filters: the data are judged with them, and made and checked, before the first write
                    precheck_runtime(packages, peds, "final")
                    fingerprints = fingerprints_of(peds, packages)
                    prepared, entries = prepare_runtime(packages, peds, report, fingerprints)
                    stack.enter_context(prepared)
                    char_ids = dict(prepared.ids)
                dlc_packs = build_dlc_packs(peds, samples, report, overrides, RUNTIME_HIGH, 90.0)
                # every new archive is packed now, beside its target: what the packing refuses (a table too large, a resource too big) is found
                # out before anything is installed
                staged = [(group, archive, stage_archive(archive, enhanced_outer, stack)) for group, archive, enhanced_outer in converted]
                staged_dlc = stage_dlc_packs(dlc_packs, stack)
                report(92.0, message("pack"))
                runtime_files = runtime_sync.runtime_files(runtime_root()) if packages is not None else ()
                if prepared is not None:
                    check_plan_unchanged(prepared, peds)  # every avatar of the data, not only the batch
                check_room_before_writing(prepared, archives, runtime_files)
                global _copy_meter
                # only what the backups will copy: a file already saved in this set is skipped, and counting it kept the bar short of its last percent
                _copy_meter = CopyMeter(pending_backup_total(archives, runtime_files), report)
                try:
                    save_backups(archives, runtime_files)
                finally:
                    _copy_meter = None
                if prepared is not None:
                    check_plan_unchanged(prepared, peds)  # the backups of several GB take a while: the avatars may have been touched meanwhile
                MODS.mkdir(parents=True, exist_ok=True)
                install_everything(peds, staged, staged_dlc, fingerprints, char_ids, report)
                if packages is None:
                    print(message("runtime_direct"), flush=True)
                elif not publish_runtime(prepared, entries, peds, report):
                    return 1  # the data are published and the registry could not be told: the next operation finishes it
        report(100.0, message("done"))
    return 0


