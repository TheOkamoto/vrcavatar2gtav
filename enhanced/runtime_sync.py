"""Run-time files of the Enhanced mod: the data the plugins read from the game folder, kept in step with the avatars that are installed.

The Legacy deploy does this in `sync_gtav_runtime_mods` (plugins, ini files that are never overwritten, profiles). The Enhanced version has
the same rules with its own files:
- the six `VToonTrace_*.bin` data files, rebuilt from the package of EVERY installed avatar (the data of all avatars lives in the same files);
- `VToonTrace.txt` (draw filter), `GTAVPhysBones.ini` (chains) and `GTAVView.ini` (first person point of view), each the union of the packages;
- `VToonTrace.ini`: the defaults it lacks are added, a value the user set is never touched;
- `VToonTrace.asi` and `GTAVPhysBones.asi`: copied when they differ (compiled by the .bat files of enhanced/, not built here).

Two rules keep a game folder usable:
1. Nothing is written until everything that can be known beforehand has been checked (`validate`): the data files describe ALL the installed
   avatars or the build is refused, never half of them.
2. The files are produced in a scratch folder and swapped in one by one with a way back (`publish_all`): the plugin refuses a set of data
   files that do not belong together and then draws no VToon for anybody, so a failure in the middle puts the old files back. A file that
   must go away (the fur data of an avatar that left) goes through the same transaction.
"""
import configparser
import contextlib
import hashlib
import importlib.util
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

PROFILES_SCRIPT = Path(__file__).with_name("vtoon") / "vtoon_gen9_profiles.py"
DEFAULTS_INI = Path(__file__).with_name("asi") / "VToonTrace.ini"
DATA_FILES = {
    "vtoon_panels.bin": "VToonTrace_panels.bin",
    "vtoon_normal.bin": "VToonTrace_normal.bin",
    "vtoon_bump2nd.bin": "VToonTrace_bump2nd.bin",
    "vtoon_emission.bin": "VToonTrace_emission.bin",
    "vtoon_profiles.bin": "VToonTrace_profiles.bin",
}
FUR_FILE = ("vtoon_fur.bin", "VToonTrace_fur.bin")  # only when an avatar has fur
SIDE_FILES = ("VToonTrace.txt", "VToonTrace.ini", "GTAVPhysBones.ini", "GTAVView.ini")
OWNED_DATA = ("VToonTrace.txt", "GTAVPhysBones.ini", "GTAVView.ini")  # what the builder writes for the avatars (VToonTrace.ini is the user's)
PLUGINS = ("VToonTrace.asi", "GTAVPhysBones.asi")
PLUGIN_BUILDERS = {"VToonTrace.asi": "enhanced\\vtoon\\build_trace.bat", "GTAVPhysBones.asi": "enhanced\\asi\\build_physbones.bat"}
PROTAGONISTS = ("player_zero", "player_one", "player_two")  # Michael, Franklin, Trevor
MAX_AVATARS = 24  # banks of the profile data (vtoon_gen9_profiles.MAX_PROFILE_BANKS); 24 avatars of panels are 504 MB, under the 512 MB of a raw buffer view
MAX_SYNC_NODES = 256  # kMaxSyncNodes in gtav_physbones_math.hpp
MAX_COUNTS = 256  # the plugin keeps 256 numbers and reads the trace mode right after them
MAX_GEOMETRIES = 1024
# The format of VToonTrace_profiles.bin as the plugin checks it (ParseProfiles in vtoon_bump_gen9.hpp); the tests tie these numbers to the
# generator and to that header, so a format change cannot go unnoticed here.
PROFILE_MAGIC = 0x31445056  # "VPD1"
PROFILE_FIELDS = 29
PROFILE_SLOTS = 16
PROFILE_HEADER_WORDS = 16
PROFILE_BLOCK_WORDS = 12 + PROFILE_FIELDS * PROFILE_SLOTS * 4
PROFILE_MAX_BLOB_BYTES = 512 << 20
CHAR_ID_RANGE = range(1, 32)  # the ids the game tags avatars with
KNOWN_MODES = ("preview-atlas", "preview-inputs", "preview-uv", "vtoon-lit", "vtoon-untagged", "vtoon-forward", "vtoon-parity",
               "vtoon-material", "probe-cb", "probe-cb-alpha", "probe-deferred")  # what the plugin recognises on the trace mode line
FILTER_STRIDES = (64, 72)  # the vertex sizes the plugin draws
MODE_LENGTH = 31  # the plugin reads the mode into 32 characters
PLUGIN_MANIFEST = "plugins.json"  # next to the compiled plugins: their hashes and the data format they were built for
PANEL_BANK_BYTES = 4 * (1536 * 512 + 2048 * 2048 + 1024 * 512)  # one avatar's LUT + shadow mask + MatCap (kPanelBankBytes of vtoon_gen9.hpp)
OWNER_MARK = ".vrc2gtav-owner"  # a folder the builder made carries this file: a folder with the same name pattern that does not is the user's
JOURNAL_NAME = ".vrc2gtav_publication.json"  # what an update of the run-time files is doing, so an interrupted one can be finished or undone
FUR_MAGIC, FUR_SLICE_SIZE, FUR_HEADER_BYTES, FUR_PARAM_SLICES, FUR_MAX_SLICES = 0x31524656, 512, 512, 4, 254  # vtoon_fur_gen9.hpp
FUR_MIP_BYTES = 349524
BUNDLE_DIR = "animator_profiles"  # <game folder>/animator_profiles/<ped>/: the Animator bundle of each avatar (the Legacy's folder, the same files)
BUNDLE_MARK = ".vrc2gtav-bundle.json"  # the names the builder put in a ped's folder: only those are its to replace or remove (animator_state.json is the user's)
STALE_SUFFIX = ".vrc2gtav-stale"  # what a `.old` that could not be deleted is renamed to (a name of our own: a user's `.stale` is never touched)


class RuntimeRefused(RuntimeError):
    """The run-time data cannot be built as asked: `key` names the translated message (enhanced.<key>), `values` fill it."""

    def __init__(self, key, **values):
        super().__init__(f"{key}: {values}")
        self.key = key
        self.values = values


def installed_names():
    """Every name of the game folder that holds avatar data (the plugins excepted: they are copies of compiled files)."""
    return [*DATA_FILES.values(), FUR_FILE[1], *SIDE_FILES]


def runtime_files(root):
    """The run-time files that exist now in `root`, plugins included: they are saved before they are replaced."""
    return [Path(root) / name for name in (*installed_names(), *PLUGINS) if (Path(root) / name).is_file()]


def avatar_order(ped):
    """The protagonists in the game's order, then the story peds by name: the same order on every run."""
    return (PROTAGONISTS.index(ped) if ped in PROTAGONISTS else len(PROTAGONISTS), ped)


# ---- what a package holds -------------------------------------------------------------------------------------------------------------------

_profiles_module = None


def profile_module():
    """The profile generator as a module (it only runs its command line under __main__)."""
    global _profiles_module
    if _profiles_module is None:
        spec = importlib.util.spec_from_file_location("vtoon_gen9_profiles", PROFILES_SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _profiles_module = module
    return _profiles_module


def is_usable(folder, filters=True):
    """The package has what the sync needs from it: the manifest, the package folder and (`filters`) the draw filter.

    The draw filter is made by the conversion of the build itself: a package that has just been exported does not have it yet."""
    folder = Path(folder)
    return ((folder / "3_textures_gtav" / "atlas_manifest.json").is_file() and (folder / "5_rpf_package").is_dir()
            and (not filters or (folder / "5_rpf_package" / "VToonTrace.txt").is_file()))


FINGERPRINT_VERSION = "v3:"  # the current algorithm, with the files of the Animator bundle in it (26/12/2026); a fingerprint without a version was made by the first one (`legacy_fingerprint`)
OLD_FINGERPRINT_VERSION = "v2:"  # the second one: the same inputs without the Animator files; only registries written before 26/12/2026 hold it


def char_sections(profile):
    """The ini of a profile folder read as the generator reads it (with its defaults), and its character sections."""
    profiles = profile_module()
    ini = configparser.ConfigParser(defaults=profiles.INI_DEFAULTS, interpolation=None)
    try:
        with (profile / "GTAVVToon.ini").open(encoding="utf-8-sig") as stream:
            ini.read_file(stream)
    except (OSError, configparser.Error):
        return ini, []
    return ini, [name for name in ini.sections() if name.startswith("Char_")]


def package_inputs(folder, with_animator=True):
    """[(label, path)] of everything the generator and the sync read from a package, in a fixed order: the profile folder it picks (the
    newest ini of the two candidates), the ini, the masks, the manifest, the normal, second bump and emission images those name (found
    with the generator's own resolvers), the draw filter, the chains, the point of view and the files of the Animator bundle (`with_animator`:
    the fingerprints recorded before 26/12/2026 were made without them, see `same_package`)."""
    folder = Path(folder)
    package = folder / "5_rpf_package"
    profiles = profile_module()
    profile = profiles.profile_folder(folder)
    manifest = folder / "3_textures_gtav" / "atlas_manifest.json"
    parts = [("ini", profile / "GTAVVToon.ini"), ("manifest", manifest), ("filter", package / "VToonTrace.txt"),
             ("chains", package / "GTAVPhysBones.ini"), ("view", package / "GTAVView.ini")]
    parts += [("mask:" + path.name, path) for path in sorted((profile / "vtoon_profiles").glob("*"))]
    try:
        normal = profiles.resolve_normal_path(folder, json.loads(manifest.read_text("utf-8-sig")))
    except (OSError, ValueError, AttributeError):
        normal = None
    if normal is not None:
        parts.append(("normal:" + normal.name, normal))  # the manifest only names the image: its bytes are what the data is made of
    ini, sections = char_sections(profile)
    for section in sections:
        for label, resolve in (("bump2nd", profiles.resolve_bump2nd_path), ("emission", profiles.resolve_emission_path)):
            found = resolve(profile, ini, section)
            if found is not None:
                parts.append((f"{label}:{section}:{found.name}", found))
    source = bundle_source(folder) if with_animator else None
    if source is not None:  # a package whose only change is the Animator (a toggle, a loop, the start pose) is another package (audit 66, Opus 5, agy 11, Codex 12)
        try:
            parts += [("animator:" + path.relative_to(source).as_posix(), path) for path in walk_files(source)]
        except OSError:  # a folder that cannot be listed is not a folder without files: the label tells (the print changes, the next build looks again)
            parts.append(("animator:unreadable", Path("<unreadable>")))
    return profile, parts


def feed_file(hasher, path):
    """The bytes of the file into the hasher in blocks (a morph file or a sidecar can take tens of MB), or `<missing>` for what is not a file."""
    if not path.is_file():
        hasher.update(b"<missing>")
        return
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            hasher.update(block)


def package_fingerprint(folder, with_animator=True):
    """What an avatar is made of for the run-time data (see `package_inputs`). Recorded when the avatar is installed; a package that no
    longer matches is not the one that is installed."""
    profile, parts = package_inputs(folder, with_animator)
    hasher = hashlib.sha256()
    hasher.update(b"profile-folder\0" + profile.name.encode("utf-8") + b"\0")
    for label, path in parts:
        hasher.update(label.encode("utf-8") + b"\0")
        feed_file(hasher, path)
    return (FINGERPRINT_VERSION if with_animator else OLD_FINGERPRINT_VERSION) + hasher.hexdigest()


def legacy_fingerprint(folder):
    """The first algorithm (names and bytes of the ini, manifest, filter, chains, view and masks; commit 137c076): only to recognise the
    packages of the registries it wrote."""
    folder = Path(folder)
    package = folder / "5_rpf_package"
    profile = profile_module().profile_folder(folder)
    parts = [profile / "GTAVVToon.ini", folder / "3_textures_gtav" / "atlas_manifest.json", package / "VToonTrace.txt",
             package / "GTAVPhysBones.ini", package / "GTAVView.ini", *sorted((profile / "vtoon_profiles").glob("*"))]
    hasher = hashlib.sha256()
    for path in parts:
        hasher.update(path.name.encode("utf-8") + b"\0")
        if path.is_file():
            hasher.update(path.read_bytes())
    return hasher.hexdigest()


def middle_fingerprint(folder):
    """The second algorithm (commit 47aece5, written WITHOUT a version prefix): labels, the profile folder, the normal image and the
    bump2nd images named by their raw ini value. Kept to recognise the registries that commit wrote."""
    folder = Path(folder)
    package = folder / "5_rpf_package"
    profiles = profile_module()
    profile = profiles.profile_folder(folder)
    manifest = folder / "3_textures_gtav" / "atlas_manifest.json"
    parts = [("ini", profile / "GTAVVToon.ini"), ("manifest", manifest), ("filter", package / "VToonTrace.txt"),
             ("chains", package / "GTAVPhysBones.ini"), ("view", package / "GTAVView.ini")]
    parts += [("mask:" + path.name, path) for path in sorted((profile / "vtoon_profiles").glob("*"))]
    try:
        normal = profiles.resolve_normal_path(folder, json.loads(manifest.read_text("utf-8-sig")))
    except (OSError, ValueError, AttributeError):
        normal = None
    if normal is not None:
        parts.append(("normal:" + normal.name, normal))
    ini = configparser.ConfigParser(interpolation=None)
    try:
        with (profile / "GTAVVToon.ini").open(encoding="utf-8-sig") as stream:
            ini.read_file(stream)
    except (OSError, configparser.Error):
        pass
    for section in ini.sections():
        relative = ini[section].get("bump2nd_png", "").strip().replace("\\", "/")
        if relative:
            parts.append(("bump2nd:" + relative, profile / relative))
    hasher = hashlib.sha256()
    hasher.update(b"profile-folder\0" + profile.name.encode("utf-8") + b"\0")
    for label, path in parts:
        hasher.update(label.encode("utf-8") + b"\0")
        hasher.update(path.read_bytes() if path.is_file() else b"<missing>")
    return hasher.hexdigest()


def same_package(folder, recorded):
    """The package in `folder` is the one the registry recorded: a current fingerprint, or one of the earlier kinds (written by commits 137c076, 47aece5 and
    the one before 26/12/2026, which a registry of an earlier install may still hold). Anything else is not the same package. A fingerprint with the current version
    is only compared with the current algorithm: an Animator that was added after the avatar was recorded is noticed (audit 66 final: Opus 6, Codex 5)."""
    if recorded.startswith(FINGERPRINT_VERSION):
        return package_fingerprint(folder) == recorded
    if recorded.startswith(OLD_FINGERPRINT_VERSION):  # written before the Animator files counted: the learning after a sync records the current one
        return package_fingerprint(folder, with_animator=False) == recorded
    return recorded in (legacy_fingerprint(folder), middle_fingerprint(folder))


def character_key(ped):
    """Base character key: ig_X, cs_X and csb_X of the same character share one VToon bank."""
    low = str(ped or "").strip().lower()
    for prefix in ("ig_", "csb_", "cs_"):
        if low.startswith(prefix):
            return low[len(prefix):]
    return low


def check_ped_char_ids(ids):
    """Validate {ped: char_id}: each id in 1..31, shared ids allowed only for variants of the same character (ig_X / cs_X)."""
    owners = {}
    for ped, char_id in ids.items():
        if not (isinstance(char_id, int) and not isinstance(char_id, bool) and CHAR_ID_RANGE.start <= char_id < CHAR_ID_RANGE.stop):
            raise RuntimeRefused("runtime_invalid", reason=f"character id {char_id} is outside 1..31")
        base_key = character_key(ped)
        previous = owners.get(char_id)
        if previous is not None and previous[0] != base_key:
            raise RuntimeRefused("runtime_invalid", reason=f"different characters share character id {char_id}: {previous[1]} and {ped}")
        owners[char_id] = (base_key, ped)


def bank_entries(entries, ids):
    """One representative (ped, folder) per distinct character id, keeping the first entry for each shared bank."""
    chosen, seen = [], set()
    for ped, folder in entries:
        char_id = ids[ped]
        if char_id not in seen:
            seen.add(char_id)
            chosen.append((ped, folder))
    return chosen


def entry_char_ids(entries):
    """{ped: character id} of the profile section each package was built with; variants of the same character may share an id when their VToon data match."""
    profiles = profile_module()
    found, folders = {}, {}
    for ped, folder in entries:
        try:
            package = profiles.profile_folder(Path(folder))
            ini = configparser.ConfigParser(defaults=profiles.INI_DEFAULTS, interpolation=None)
            with (package / "GTAVVToon.ini").open(encoding="utf-8-sig") as stream:
                ini.read_file(stream)
            found[ped] = profiles.resolve_char_section(ini, ped)[1]
            folders[ped] = Path(folder)
        except (FileNotFoundError, ValueError, configparser.Error, OSError) as problem:
            raise RuntimeRefused("runtime_invalid", reason=f"{ped}: {problem}")
    try:
        profiles.check_char_ids(list(found.values()), list(found.keys()))
        by_id = {}
        for ped, char_id in found.items():
            by_id.setdefault(char_id, []).append(ped)
        for shared_peds in by_id.values():
            if len(shared_peds) > 1:
                profiles.deduplicate_bank_blocks([profiles._emit_char_block(folders[ped], ped) for ped in shared_peds])
    except (FileNotFoundError, ValueError, configparser.Error, OSError) as problem:
        raise RuntimeRefused("runtime_invalid", reason=str(problem))
    return found


# ---- what is installed ----------------------------------------------------------------------------------------------------------------------

def read_text_encoding(path):
    """(text, encoding) of a file the user may have saved in the system code page: UTF-8 when it is, Latin-1 otherwise (never an error)."""
    data = Path(path).read_bytes()
    try:
        return data.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("latin-1"), "latin-1"


def read_text_tolerant(path):
    return read_text_encoding(path)[0]


def encode_like(text, encoding):
    """`text` as bytes in the encoding the file it replaces had (what the plugin reads is bytes, not characters), UTF-8 when it does not fit."""
    if encoding == "latin-1":
        try:
            return text.encode("latin-1")
        except UnicodeEncodeError:
            pass
    return text.encode("utf-8")


def read_profile_header(path):
    """(ids, header words) of a VToonTrace_profiles.bin, judged as the plugin judges the file (`ParseProfiles`): ValueError says what is wrong."""
    path = Path(path)
    size = path.stat().st_size
    with path.open("rb") as stream:
        head = stream.read(4 * PROFILE_HEADER_WORDS + 4 * MAX_AVATARS)
    if len(head) < 4 * PROFILE_HEADER_WORDS:
        raise ValueError("shorter than its header")
    words = struct.unpack_from(f"<{PROFILE_HEADER_WORDS}I", head)
    if words[0] != PROFILE_MAGIC:
        raise ValueError(f"magic {words[0]:#010x} instead of {PROFILE_MAGIC:#010x}")
    banks = words[1]
    if not 1 <= banks <= MAX_AVATARS:
        raise ValueError(f"{banks} banks")
    if words[2] != PROFILE_FIELDS or words[3] != PROFILE_SLOTS:
        raise ValueError(f"{words[2]} fields and {words[3]} slots instead of {PROFILE_FIELDS} and {PROFILE_SLOTS}")
    expected = 4 * (PROFILE_HEADER_WORDS + ((banks + 3) & ~3) + banks * PROFILE_BLOCK_WORDS)
    if size != expected:
        raise ValueError(f"{size} bytes instead of {expected}")
    ids = struct.unpack_from(f"<{banks}I", head, 4 * PROFILE_HEADER_WORDS)
    if any(char_id not in CHAR_ID_RANGE for char_id in ids) or len(set(ids)) != banks:
        raise ValueError(f"character ids {list(ids)}")
    if any(not 0 < blob <= PROFILE_MAX_BLOB_BYTES for blob in words[4:8]) or words[12] > PROFILE_MAX_BLOB_BYTES or (not words[12] and words[13]):
        raise ValueError("the sizes of the data files it describes")
    return set(ids), words


def read_profile_ids(path):
    return read_profile_header(path)[0]


HISTORICAL_LAYOUTS = ()  # (fields, slots) of the layouts an earlier builder of ours wrote and this one can still read the banks of: none was released yet
                          # (add the pair here when PROFILE_FIELDS or PROFILE_SLOTS change, so the data of the builder before are still recognised)


def own_format_ids(path):
    """The ids of a profile file of ANOTHER layout (an older or newer builder wrote it) when the file is consistent with its own header:
    the magic, a banks number, the id table and a size that is exactly what that header describes (its own number of fields and slots).
    A file of the current layout that does not hold together is corrupt, not old: None, like anything that does not hold together."""
    try:
        path = Path(path)
        size = path.stat().st_size
        with path.open("rb") as stream:
            head = stream.read(4 * PROFILE_HEADER_WORDS + 4 * MAX_AVATARS)
        words = struct.unpack_from(f"<{PROFILE_HEADER_WORDS}I", head)
        banks, fields, slots = words[1], words[2], words[3]
        if words[0] != PROFILE_MAGIC or not 1 <= banks <= MAX_AVATARS or (fields, slots) == (PROFILE_FIELDS, PROFILE_SLOTS):
            return None
        if not 0 < fields <= 4096 or not 0 < slots <= 4096 or size != 4 * (PROFILE_HEADER_WORDS + ((banks + 3) & ~3) + banks * (12 + fields * slots * 4)):
            return None
        if (fields, slots) not in HISTORICAL_LAYOUTS:  # the size formula alone proves nothing: other headers can add up to the size of a file with more banks
            return None
        ids = struct.unpack_from(f"<{banks}I", head, 4 * PROFILE_HEADER_WORDS)
    except (OSError, struct.error):
        return None
    return set(ids) if all(char_id in CHAR_ID_RANGE for char_id in ids) and len(set(ids)) == len(ids) else None


def installed_runtime(root):
    """The avatars the installed data speaks of: {"ids": char ids of the profile banks, "models": peds named by the chains and by the view,
    "unreadable": why the profile file cannot be read ("" when it can, or when there is none), "format": True when the file is of another
    format but its own header still names its banks (a regenerable file, not a foreign one)}."""
    root = Path(root)
    ids, models, unreadable, other_format = set(), set(), "", False
    profiles = root / "VToonTrace_profiles.bin"
    if profiles.is_file():
        try:
            ids = read_profile_ids(profiles)
        except (OSError, ValueError, struct.error) as problem:
            ids = own_format_ids(profiles) or set()
            other_format = bool(ids)
            unreadable = str(problem) or "unreadable"
    elif any((root / name).is_file() for name in (*DATA_FILES.values(), FUR_FILE[1])):
        unreadable = "VToonTrace_profiles.bin is missing but the data files it describes are there: nothing says whose they are"
    physbones = root / "GTAVPhysBones.ini"
    if physbones.is_file():
        _header, general, body = split_physbones(read_text_tolerant(physbones))  # as the plugin reads it: the last `model` of each section
        named = split_names(key_value(general or "", "target_ped_model"))
        for section in (part for parts in body.values() for part in parts):
            named += split_names(section_model(section) or "")
        models.update(name for name in named if name.lower() != "all")
    view = root / "GTAVView.ini"
    if view.is_file():
        models.update(name.strip() for name in re.findall(r"(?m)^[ \t]*\[([^\]\n]*)\]", read_text_tolerant(view)) if name.strip())
    return {"ids": ids, "models": models, "unreadable": "" if other_format else unreadable, "format": other_format,
            "problem": unreadable}


def as_ids(value):
    """A registry value for one avatar as a set of ids: a single id, a collection of them, or nothing."""
    if not value:
        return set()
    return {value} if isinstance(value, int) else {item for item in value if item}


def unexplained_banks(banks, candidates):
    """The banks of `banks` that no avatar accounts for, when each avatar accounts for one bank at most: `candidates` is {ped: ids it may own}
    (an avatar that was rebuilt with another id may own the old bank or the new one, never both). Sorted."""
    owner = {}  # bank -> avatar

    def place(ped, seen):
        for bank in sorted(candidates[ped]):
            if bank in banks and bank not in seen:
                seen.add(bank)
                if bank not in owner or place(owner[bank], seen):
                    owner[bank] = ped
                    return True
        return False

    for ped in sorted(candidates):
        place(ped, set())
    return sorted(set(banks) - set(owner))


def check_covered(root, names, ids=None, dropping=(), known_ids=None):
    """Refuses a build whose data would leave out an avatar the installed data still speaks of (it would lose its VToon and chains).

    `names` are the peds the new data will hold; `ids` ({ped: character id}, optional) their ids; `known_ids` ({ped: id or {ids}}) the ids the
    registry holds for each avatar's bank in the installed data, which tell which bank is whose even when an avatar is rebuilt with
    another id. `dropping` are avatars that leave on purpose (they were restored): their banks and chains may go. A bank whose owner cannot
    be shown is never allowed to go: the data is kept and the user is told how to clean it."""
    installed = installed_runtime(root)
    if installed["unreadable"]:
        raise RuntimeRefused("runtime_invalid", reason=f"{Path(root) / 'VToonTrace_profiles.bin'} cannot be used as it is ({installed['unreadable']}); enhanced\\clean_runtime.bat lists the data files and removes them with --apply, after a backup")
    leaving = set(dropping)
    unknown = sorted(installed["models"] - set(names) - leaving)
    if ids is not None:  # the chains may be incomplete (an avatar without any): the banks of the profile file are checked as well
        registered = known_ids or {}
        candidates = {ped: as_ids(registered.get(ped)) | ({ids[ped]} if ped in ids else set()) for ped in set(names) | leaving}
        unknown += [f"char id {char_id}" for char_id in unexplained_banks(installed["ids"], candidates)]
    if unknown:
        raise RuntimeRefused("runtime_unknown_installed", names=", ".join(unknown), path=Path(root))


# ---- merges ---------------------------------------------------------------------------------------------------------------------------------

def parse_draw_filter(text, name="draw filter"):
    """(counts, mode, geometries) of one VToonTrace.txt, read as the plugin reads it: index counts (none zero), the trace mode, then
    `indices stride bytes` rows with a stride it draws and a whole number of vertices. RuntimeRefused says what is wrong."""
    def refuse(reason):
        raise RuntimeRefused("runtime_invalid", reason=f"{name}: {reason}")

    tokens, position, counts = text.split(), 0, []
    while position < len(tokens) and re.fullmatch(r"\d+", tokens[position]):
        value = int(tokens[position])
        if not 0 < value < 1 << 32:
            refuse(f"index count {tokens[position]}")
        counts.append(value)
        position += 1
    if not counts:
        refuse("no index counts")
    if len(counts) > MAX_COUNTS:
        refuse(f"{len(counts)} index counts (the plugin takes {MAX_COUNTS})")
    if position >= len(tokens):
        refuse("no trace mode line")
    mode = tokens[position]
    if mode not in KNOWN_MODES or len(mode) > MODE_LENGTH:
        refuse(f"trace mode '{mode}'")
    rest = tokens[position + 1:]
    if not rest or len(rest) % 3 or not all(re.fullmatch(r"\d+", token) for token in rest):
        refuse("no geometry rows, or rows that are not 'indices stride bytes'")
    geometries = [tuple(int(token) for token in rest[start:start + 3]) for start in range(0, len(rest), 3)]
    for indices, stride, size in geometries:
        if stride not in FILTER_STRIDES or not 0 < indices < 1 << 32 or not 0 < size < 1 << 32 or size % stride:
            refuse(f"geometry '{indices} {stride} {size}' (the plugin draws strides {FILTER_STRIDES} and whole vertices)")
        if indices not in counts:  # the plugin looks for the index count first: a row whose count is not listed can never be drawn
            refuse(f"geometry '{indices} {stride} {size}' has an index count that is not in the list of counts")
    return counts, mode, geometries


def merge_draw_filters(texts, names=None):
    """The draw filter of the avatars together: every triangle count, the trace mode, every geometry (`count stride bytes`).

    Each filter is judged alone first (`parse_draw_filter`: a filter the plugin would refuse disables the VToon of every avatar). The plugin
    keeps 256 numbers and 1024 geometries: more than that is refused here (it would read a number as the trace mode and draw no VToon)."""
    counts, geometries, modes = set(), set(), set()
    for index, text in enumerate(texts):
        part_counts, mode, part_geometries = parse_draw_filter(text, names[index] if names else f"draw filter {index + 1}")
        counts.update(part_counts)
        modes.add(mode)
        geometries.update(f"{indices} {stride} {size}" for indices, stride, size in part_geometries)
    if len(modes) > 1:
        raise RuntimeRefused("runtime_invalid", reason=f"the draw filters have different trace modes ({', '.join(sorted(modes))})")
    if not modes:
        raise RuntimeRefused("runtime_invalid", reason="no draw filter")
    if len(counts) > MAX_COUNTS:
        raise RuntimeRefused("runtime_invalid", reason=f"the draw filters together have {len(counts)} distinct index counts (the plugin takes {MAX_COUNTS})")
    if len(geometries) > MAX_GEOMETRIES:
        raise RuntimeRefused("runtime_invalid", reason=f"the draw filters together have {len(geometries)} geometries (the plugin takes {MAX_GEOMETRIES})")
    lines = [str(count) for count in sorted(counts)] + [modes.pop()] + sorted(geometries)
    return "\n".join(lines) + "\n"


KINDS = ("Chain", "Blink", "Mouth", "Constraint")
COUNT_KEYS = {"Chain": "chain_count", "Blink": "blink_count", "Mouth": "mouth_count", "Constraint": "constraint_count"}
OTHER = "Other"  # sections the builder does not make (the user's own): kept as they are


def key_value(text, key):
    """The value of `key = value` in `text` (the plugin ignores spaces before the key and around the value), or None."""
    found = re.findall(rf"(?m)^[ \t]*{key}[ \t]*=[ \t]*(.*?)[ \t]*$", text)  # the plugin reads the keys in order: the last one wins
    return found[-1] if found else None


def split_names(value):
    return [name.strip() for name in (value or "").split(",") if name.strip()]


SECTION_START = r"(?m)^(?=[ \t]*\[[^\]\n]*\][ \t]*\r?$)"  # the plugin trims the line and wants it to end with `]`: `[Chain_0` and `[Chain_0] ; x` are plain text

VIEW_SECTION_START = r"(?m)^(?=[ \t]*\[[^\]\n]*\])"  # GTAVView.ini is read by the Windows API, which accepts `[ped] ; a note`


def section_name(part):
    """The text between the brackets, as the plugin reads it (it trims the line, not what is inside: `[ Chain_0 ]` is not a chain)."""
    return re.match(r"[ \t]*\[([^\]\n]*)\]", part).group(1)


def split_physbones(text):
    """(header, [General] section, {kind: [sections]}) of a GTAVPhysBones.ini; the sections of no kind are under `OTHER`."""
    parts = re.split(SECTION_START, text.replace("\r\n", "\n"))
    body, general = {kind: [] for kind in (*KINDS, OTHER)}, None
    for part in parts[1:]:
        name = section_name(part)
        if name == "General":
            general = general or part
            continue
        kind = next((candidate for candidate in KINDS if name.startswith(candidate + "_")), None)  # `Chain_custom` is a chain to the plugin too
        body[kind or OTHER].append(part.rstrip("\n") + "\n")
    return parts[0], general, body


def section_model(section):
    """The `model` of a section: the plugin reads the keys in order, so the last one wins, an empty one included."""
    found = re.findall(r"(?m)^[ \t]*model[ \t]*=[ \t]*(\S*)", section)
    return (found[-1] or None) if found else None


def section_enabled(section):
    """The plugin's `enabled` flag of a section (atoi of the last value; on by default)."""
    found = re.findall(r"(?m)^[ \t]*enabled[ \t]*=[ \t]*([+-]?[0-9]*)", section)
    return True if not found else int(found[-1] or 0) != 0


def section_tags(section, limit=16):
    """The custom bone tags of the bones a chain section ends with, read like the plugin does (a global chain that shares one with the model's own is dropped):
    the vector of bones is resized by `bone_count` and by every `bone_N_*` in the order of the lines, a tag that is written again keeps the last value, a bone
    that `bone_count` cuts off no longer counts, and a bone with no `bone_N_tag` carries the default tag 0, as the plugin's `BoneNodeCfg` does."""
    tags = []
    for line in section.splitlines():
        key, separator, value = line.partition("=")
        if not separator:
            continue
        key = key.strip()
        if key == "bone_count":
            number = re.match(r"\s*\+?([0-9]+)", value)
            if number and 0 < int(number[1]) <= limit:
                tags = (tags + [0] * limit)[:int(number[1])]
        elif key.startswith("bone_") and "_" in key[5:]:
            number = re.match(r"\s*([+-]?[0-9]+)", key[5:])
            index = int(number[1]) if number else 0
            if 0 <= index < limit:
                tags += [0] * (index + 1 - len(tags))
                if key[5:].partition("_")[2] == "tag":
                    atoi = re.match(r"\s*([+-]?[0-9]+)", value)
                    tags[index] = int(atoi[1]) if atoi else 0
    return set(tags)


def section_bone_count(section, limit):
    """Mirror the plugin's ordered vector resizes, including manual bone_N_* without bone_count."""
    count = 0
    for line in section.splitlines():
        key, separator, value = line.partition("=")
        if not separator:
            continue
        key = key.strip()
        if key == "bone_count":
            number = re.match(r"\s*\+?([0-9]+)", value)
            if number and 0 < int(number[1]) <= limit:
                count = int(number[1])
        elif key.startswith("bone_") and "_" in key[5:]:
            number = re.match(r"\s*([+-]?[0-9]+)", key[5:])
            index = int(number[1]) if number else 0
            if 0 <= index < limit:
                count = max(count, index + 1)
    return count


def validate_sync_nodes(models, body):
    """Reserve one mouth node per model, counting what the plugin would run: its first enabled blink profile (its own, else the
    global one), its own chains plus the global ones that take none of its tags, and every constraint that applies to it."""
    chains, blinks, constraints = [], [], {}
    for kind, limit in (("Chain", 16), ("Blink", 8), ("Constraint", None)):
        for section in body[kind]:
            owner = (section_model(section) or "all").lower()
            if kind == "Chain":
                chains.append((owner, section_bone_count(section, limit), section_tags(section, limit)))
            elif kind == "Blink":
                bones = section_bone_count(section, limit)
                if section_enabled(section) and bones:
                    blinks.append((owner, bones))
            else:
                constraints[owner] = constraints.get(owner, 0) + 1
    owners = {owner for owner, *_rest in chains} | {owner for owner, _bones in blinks} | set(constraints)
    targets = (owners | {name.lower() for name in models}) - {"all"}
    for ped in sorted(targets or {"all"}):
        own_tags = set().union(*(tags for owner, _bones, tags in chains if owner == ped))
        chain_bones = sum(bones for owner, bones, tags in chains if owner == ped or (owner == "all" and not tags & own_tags))
        lids = next((bones for owner, bones in blinks if owner == ped), None)
        lids = next((bones for owner, bones in blinks if owner == "all"), 0) if lids is None else lids
        nodes = constraints.get(ped, 0) + (constraints.get("all", 0) if ped != "all" else 0)  # the global ones count once when the ped is "all" itself
        total = chain_bones + lids + nodes + 1
        if total > MAX_SYNC_NODES:
            raise RuntimeRefused("runtime_invalid", reason=(
                f"GTAVPhysBones.ini: {ped} needs {total} sync nodes (limit {MAX_SYNC_NODES}): "
                f"{chain_bones} chain bones + {lids} eyelids + {nodes} constraints + 1 mouth"
            ))


def join_physbones(header, general, models, body, staying=()):
    """A GTAVPhysBones.ini of the sections of `body`, renumbered; the counts and the list of peds follow what is in it."""
    if general is None:
        raise RuntimeRefused("runtime_invalid", reason="no [General] section in any GTAVPhysBones.ini")
    validate_sync_nodes((*models, *staying), body)
    general = general.rstrip("\n") + "\n"
    listed = "target_ped_model = " + ",".join(models)
    if re.search(r"(?m)^[ \t]*target_ped_model[ \t]*=", general):
        general = re.sub(r"(?m)^[ \t]*target_ped_model[ \t]*=.*$", lambda _found: listed, general)
    else:
        general += listed + "\n"
    for kind, key in COUNT_KEYS.items():
        if re.search(rf"(?m)^[ \t]*{key}[ \t]*=", general):
            general = re.sub(rf"(?m)^[ \t]*{key}[ \t]*=.*$", lambda _found, key=key, kind=kind: f"{key} = {len(body[kind])}", general)
        else:
            general = general.rstrip("\n") + f"\n{key} = {len(body[kind])}\n"
    out = header.rstrip("\n") + "\n\n" + general.rstrip("\n") + "\n\n"
    for kind in KINDS:
        for index, part in enumerate(body[kind]):
            if re.fullmatch(rf"{kind}_\d+", section_name(part)):  # the sections the builder made are numbered again, the user's own keep their name
                part = re.sub(r"^[ \t]*\[[^\]\n]*\]", f"[{kind}_{index}]", part, count=1)
            out += part.rstrip("\n") + "\n\n"
    for part in body.get(OTHER, []):
        out += part.rstrip("\n") + "\n\n"
    return out


def merge_physbones(texts, installed=None, staying=()):
    """The chains, blinks, mouths and constraints of every avatar in one file, renumbered; `target_ped_model` lists the peds.

    The options of the [General] section the user may have tuned (collisions, velocity, debug...) and the sections of their own come from
    the file that is installed; only the list of peds and the counts follow the new content."""
    staying = tuple(staying)
    models, general, header = [], None, ""
    body = {kind: [] for kind in (*KINDS, OTHER)}
    for text in texts:
        part_header, part_general, part_body = split_physbones(text)
        header = header or part_header
        if part_general is not None:
            general = general or part_general
            models.extend(name for name in split_names(key_value(part_general, "target_ped_model")) if name not in models)
        for kind in KINDS:
            body[kind].extend(part_body[kind])
    if installed:
        installed_header, installed_general, installed_body = split_physbones(installed)
        general = installed_general or general
        header = header or installed_header
        body[OTHER] = installed_body[OTHER]
        keep = {name.lower() for name in (*models, *staying)} | {"all"}  # `staying`: the avatars that are installed, even when their new package has no chains
        for kind in KINDS:  # a chain, blink... of the user's own (`[Chain_custom]`) for an avatar that stays is theirs: the plugin reads it as any other
            body[kind].extend(part for part in installed_body[kind] if not re.fullmatch(rf"{kind}_\d+", section_name(part)) and (section_model(part) or "all").lower() in keep)
    return join_physbones(header, general, models, body, staying)


def strip_physbones(text, peds):
    """The same file without the sections of `peds` (the avatars that were restored); the text itself when none of them is in it."""
    header, general, body = split_physbones(text)
    listed = split_names(key_value(general or "", "target_ped_model"))
    if not any(ped in listed for ped in peds) and not any(section_model(part) in peds for kind in KINDS for part in body[kind]):
        return text
    kept = {kind: [part for part in parts if kind == OTHER or section_model(part) not in peds] for kind, parts in body.items()}
    models = [name for name in split_names(key_value(general or "", "target_ped_model")) if name not in peds]
    return join_physbones(header, general, models, kept)


def split_view(text):
    """[(ped, section text)] of a GTAVView.ini."""
    return [(section_name(part).strip(), part.rstrip("\n") + "\n") for part in re.split(VIEW_SECTION_START, text.replace("\r\n", "\n"))[1:]]


def merge_view(texts):
    """One [ped] section per avatar (the later package wins); None when no package has a point of view."""
    sections = {}
    for text in texts:
        for ped, part in split_view(text):
            sections[ped] = part
    return "\n".join(sections.values()) if sections else None


def strip_view(text, peds):
    """The same file without the sections of `peds`; the text itself when none of them is there; None when nothing remains."""
    sections = split_view(text)
    if not any(ped in peds for ped, _part in sections):
        return text
    kept = [part for ped, part in sections if ped not in peds]
    return "\n".join(kept) if kept else None


def merge_ini_defaults(existing, defaults):
    """`existing` plus the [Global] keys of `defaults` it does not have. A value already there is never changed.

    Both are read as latin-1 text, so any byte of the user's file survives; the line ending and the BOM it has are kept."""
    if existing is None:
        return defaults
    bom = "\xef\xbb\xbf" if existing.startswith("\xef\xbb\xbf") else ""
    body = existing[len(bom):]
    newline = "\r\n" if "\r\n" in body else "\n"
    header = re.search(r"(?mi)^\[global\][ \t]*(?:;.*)?\r?$", body)
    section = ""
    if header:
        following = re.search(r"(?m)^\[", body[header.end():])
        section = body[header.end():header.end() + following.start()] if following else body[header.end():]
    present = {found.group(1).lower() for found in re.finditer(r"(?m)^[ \t]*([A-Za-z0-9_]+)[ \t]*=", section)}
    missing = []
    for line in defaults.splitlines():
        found = re.match(r"\s*([A-Za-z0-9_]+)\s*=", line)
        if found and found.group(1).lower() not in present:
            missing.append(line.strip())
    if not missing:
        return existing
    added = newline.join(missing) + newline
    if header:
        cut = body.find("\n", header.start())
        cut = len(body) if cut < 0 else cut + 1
        prefix = "" if cut < len(body) or body.endswith("\n") else newline
        return bom + body[:cut] + prefix + added + body[cut:]
    prefix = "" if body.endswith("\n") or not body else newline
    return bom + body + prefix + newline + "[Global]" + newline + added


# ---- validation ------------------------------------------------------------------------------------------------------------------------------

def read_package_texts(entries, filters=True):
    """(draw filters, chains, views) of the packages of `entries`, as text (the filters only when `filters`)."""
    drawing, chains, views = [], [], []
    for _ped, folder in entries:
        package = Path(folder) / "5_rpf_package"
        if filters:
            drawing.append((package / "VToonTrace.txt").read_text("utf-8-sig"))
        if (package / "GTAVPhysBones.ini").is_file():
            chains.append((package / "GTAVPhysBones.ini").read_text("utf-8-sig"))
        if (package / "GTAVView.ini").is_file():
            views.append((package / "GTAVView.ini").read_text("utf-8-sig"))
    return drawing, chains, views


def validate(root, entries, ids_of=None, dropping=(), known_ids=None, filters=True):
    """Refuses, before anything is written, what the run-time data cannot represent. `entries` is [(ped, folder)] of EVERY avatar that is
    installed (or will be) and must have a usable package; raises RuntimeRefused with the reason.

    `filters` is False before the conversion of a build: the draw filter is made by the conversion, so it cannot be judged yet."""
    if not entries:
        raise RuntimeRefused("runtime_invalid", reason=f"0 avatars (the data files hold 1 to {MAX_AVATARS} banks)")
    ids = (ids_of or entry_char_ids)(entries)  # looked up when called: a test can stand in for it
    check_ped_char_ids(ids)
    banks = len(set(ids.values()))
    if not 1 <= banks <= MAX_AVATARS:
        raise RuntimeRefused("runtime_invalid", reason=f"{banks} character banks (the data files hold 1 to {MAX_AVATARS})")
    check_covered(root, [ped for ped, _folder in entries], ids, dropping, known_ids)
    drawing, chains, _views = read_package_texts(entries, filters)
    if filters:
        merge_draw_filters(drawing, [ped for ped, _folder in entries])
    installed_path = Path(root) / "GTAVPhysBones.ini"
    installed = read_text_tolerant(installed_path) if installed_path.is_file() else None
    if chains or (installed and split_physbones(installed)[1] is not None):
        merge_physbones(chains, installed, {ped for ped, _folder in entries})
    return ids


def check_plugins(plugin_dir, require_manifest=False):
    """The compiled plugins that are about to be installed are the ones their manifest describes and read the data format this builder
    writes (a plugin of an older format refuses the new data files and draws no VToon for anybody). Both must be there when there is a
    manifest. A folder without one is not checked, unless `require_manifest` (the folder the builder is distributed with has one). Returns the SHA-256
    the manifest approves for each plugin ({} when there is no manifest): the caller keeps them, the manifest is not read again later."""
    manifest_path = Path(plugin_dir) / PLUGIN_MANIFEST
    if not manifest_path.is_file():
        if require_manifest:
            raise RuntimeRefused("runtime_plugin_invalid", name=PLUGIN_MANIFEST, reason=f"it is not in {plugin_dir}: the plugins of the builder cannot be checked")
        return {}
    try:
        manifest = json.loads(manifest_path.read_text("utf-8-sig"))
        built_for, files = manifest["format"], manifest["files"]
        if not isinstance(built_for, dict) or not isinstance(files, dict):
            raise TypeError("'format' and 'files' must be objects")
    except (OSError, ValueError, KeyError, TypeError) as problem:
        raise RuntimeRefused("runtime_plugin_invalid", name=PLUGIN_MANIFEST, reason=str(problem))
    current = {"magic": PROFILE_MAGIC, "fields": PROFILE_FIELDS, "slots": PROFILE_SLOTS, "max_banks": MAX_AVATARS}
    if built_for != current:
        raise RuntimeRefused("runtime_plugin_invalid", name=PLUGIN_MANIFEST, reason=f"built for the data format {built_for}, this builder writes {current}")
    for name in PLUGINS:
        plugin = Path(plugin_dir) / name
        if not plugin.is_file():
            raise RuntimeRefused("runtime_plugin_invalid", name=name, reason=f"it is not in {plugin_dir}, and {PLUGIN_MANIFEST} lists it")
        entry = files.get(name)
        if digest(plugin) != (entry.get("sha256") if isinstance(entry, dict) else None):
            raise RuntimeRefused("runtime_plugin_invalid", name=name, reason=f"it is not the file {PLUGIN_MANIFEST} describes: run enhanced\\runtime\\update_plugins.bat")
    return {name: files[name]["sha256"] for name in PLUGINS}


def managed_names():
    """Every file of the game folder the builder writes or replaces (the plugins included)."""
    return [*installed_names(), *PLUGINS]


def find_leftovers(root):
    """The `.old` files an update that could not be completed left beside the installed files (each is the way back of that update) and the `.new`
    files it did not finish copying (no journal claims them any more: they were there when it was killed, or the user's own)."""
    return [beside(Path(root) / name, suffix) for name in managed_names() for suffix in (".old", ".new") if beside(Path(root) / name, suffix).exists()]


def check_no_leftovers(root):
    """Refuses before anything is written when an earlier update left its way back beside the files (it would be overwritten). An update that
    left its journal is not refused: the next operation finishes or undoes it first (`recover_publication`)."""
    leftovers = find_leftovers(root)
    if leftovers and not (Path(root) / JOURNAL_NAME).is_file():
        raise RuntimeRefused("runtime_leftover", names=", ".join(str(path) for path in leftovers))


JOURNAL_VERSION = 1
JOURNAL_RETRIES, JOURNAL_RETRY_SECONDS = 20, 0.5  # an antivirus that holds the journal for a moment is waited for, as the swaps of the files are


def clear_name(path):
    """Takes away whatever is at `path` without following it: a file, a symlink, or a junction/empty folder (only the link goes, never what it leads to)."""
    path = Path(path)
    try:
        path.unlink(missing_ok=True)
    except (PermissionError, IsADirectoryError):
        os.rmdir(path)


def write_fresh_text(path, text, durable=False):
    """Writes `text` at `path` as a NEW file (exclusive creation after clearing the name): a link left at the name of a temporary cannot make the write truncate another
    file (audit 66 final: Codex 3)."""
    clear_name(path)
    with open(path, "x", encoding="utf8") as stream:
        stream.write(text)
        if durable:
            stream.flush()
            os.fsync(stream.fileno())


def write_journal(path, phase, files, replace=os.replace):
    """The journal of an update, on the disk before the first file is touched: {"version", "phase": "staging" | "swapping" | "done", "files": [{name,
    existed, removal, size, sha256}]} where `name` is a file of the run-time folder (the journal lives in it), `size` and `sha256` those of the new file
    (None for a removal). Written beside the journal and put in place like the swaps are, waiting out a lock of a moment."""
    temporary = Path(path).with_name(Path(path).name + ".new")
    write_fresh_text(temporary, json.dumps({"version": JOURNAL_VERSION, "phase": phase, "files": files}), durable=True)
    for attempt in range(JOURNAL_RETRIES):
        try:
            replace(temporary, path)
            return
        except PermissionError:
            if attempt == JOURNAL_RETRIES - 1:
                raise
            time.sleep(JOURNAL_RETRY_SECONDS)


def is_simple_name(name):
    """A file name of ONE folder: no separator, drive or stream, no dot parts, and none of the builder's own bookkeeping names."""
    return (isinstance(name, str) and bool(name) and name == name.rstrip(". ") and name.lower() not in {JOURNAL_NAME.lower(), BUNDLE_MARK.lower(), *(keep.lower() for keep in BUNDLE_KEEP)}
            and not any(char in name for char in '/\\:*?"<>|') and not name.lower().endswith((".new", ".old", STALE_SUFFIX)))


def read_journal(path, simple_names=False):
    """The journal judged whole before anything is done with it: (phase, [item]) or RuntimeRefused. Names must be files of the run-time folder the
    builder manages (a journal that names anything else, a path, a duplicate or a value of another type was not written by it). The journal of an
    Animator bundle folder (`simple_names`) lives beside plain files of that folder, which are not in the list of the game folder."""
    path = Path(path)
    try:
        journal = json.loads(path.read_text("utf-8-sig"))
        if not isinstance(journal, dict) or journal.get("version") != JOURNAL_VERSION or journal.get("phase") not in ("staging", "swapping", "done"):
            raise ValueError("not a journal of this builder")
        allowed, names, items = set(managed_names()), set(), []
        for item in journal["files"]:
            name = item["name"]
            if not isinstance(name, str) or not (name in allowed or (simple_names and is_simple_name(name))) or name in names:
                raise ValueError(f"{name!r} is not a file of the run-time folder, or is listed twice")
            if not isinstance(item["existed"], bool) or not isinstance(item["removal"], bool):
                raise ValueError(f"{name}: existed and removal must be true or false")
            if item["size"] is not None and not isinstance(item["size"], int) or item["sha256"] is not None and not isinstance(item["sha256"], str):
                raise ValueError(f"{name}: size or sha256 of another type")
            if item.get("old_size") is not None and not isinstance(item["old_size"], int) or item.get("old_sha256") is not None and not isinstance(item["old_sha256"], str):
                raise ValueError(f"{name}: old_size or old_sha256 of another type")
            names.add(name)
            items.append(item)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as problem:
        raise RuntimeRefused("runtime_invalid", reason=f"{path} cannot be used ({problem}): delete it, and put the .old files back by hand if there are any")
    return journal["phase"], items


def is_the_new_file(target, item):
    """The file at `target` is the one the update was putting there (same size and SHA-256 as the new file the journal describes)."""
    try:
        return item["size"] is not None and Path(target).stat().st_size == item["size"] and digest(target) == item["sha256"]
    except OSError:
        return False


def is_the_old_file(target, item):
    """The file at `target` is the one the update replaced (the size and SHA-256 the journal took before the first copy; a journal without them proves nothing)."""
    try:
        return item.get("old_sha256") is not None and Path(target).is_file() and Path(target).stat().st_size == item.get("old_size") and digest(target) == item["old_sha256"]
    except OSError:
        return False


def user_edits(name):
    """The files of the folder the user changes by hand (the settings): whatever they hold, they say nothing of the state of an update."""
    return name.lower().endswith(".ini")


def finished_in_place(root, item):
    """For an update that said "done": the file is as the finished update leaves it. A file that was there before must be the new one (a damaged one, a
    missing one, an old one again, one that cannot be read: not finished); a file that was taken away must be gone; a file the update created may have been
    removed, renamed or replaced since (the user's), and so may a `.ini`."""
    target = Path(root) / item["name"]
    if user_edits(item["name"]):
        return True
    if item["removal"]:
        return not target.exists()
    if not item["existed"]:
        return True
    return is_the_new_file(target, item)


def recover_publication(root, replace=os.replace, simple_names=False):
    """Finishes or undoes an update of the run-time files that did not end (the process died, or a rollback could not be completed), from the
    journal it left. Judged whole first, and nothing is touched until every file has been judged. While it was staging or swapping, every file
    goes back to what it was: the `.old` back over the new file, a file the update created removed (only when it still is the file the update
    made). A file that is neither what it was nor what the update made (somebody put it there meanwhile) is never touched: a way back that it blocks
    is named (`runtime_recovery_blocked`) before anything is changed; a file the update created and that is another file now stays where it is; a
    file that was there and is gone with no way back beside it is told (state "lost"). An update that said "done" is only finished when every file
    it replaced is the new one (`finished_in_place`): then the `.old` files are what is left to delete (one that cannot be deleted is moved aside).
    Otherwise its way back had begun and is made now, and when some `.old` files were already deleted a way back would mix the versions: it is
    named, not made. Returns (state, names): ("finished" | "undone" | "lost", files) or ("", [])."""
    root = Path(root)
    path = root / JOURNAL_NAME
    with contextlib.suppress(OSError):
        beside(path, ".new").unlink(missing_ok=True)  # the page a journal was written on when the process died: the builder's own name, nobody else's
    if not path.is_file():
        return "", []
    phase, items = read_journal(path, simple_names)
    switched = phase == "done" and not all(finished_in_place(root, item) for item in items)
    if switched:
        phase = "swapping"
    cleaned = switched and any(item["existed"] and not beside(root / item["name"], ".old").exists() and is_the_new_file(root / item["name"], item)
                               for item in items)  # the cleaning of the `.old` files had begun: a new file whose previous copy is gone (an old file with none was put back)
    plan, blocked, lost = [], {}, []
    for item in items:
        target = root / item["name"]
        old = beside(target, ".old")
        if phase == "done":
            plan.append(("finish", item["name"], target, old))
        elif old.exists():
            if cleaned:
                blocked[target] = old  # some previous copies are gone: putting the others back would mix the versions
            elif is_the_old_file(target, item):  # copied back by hand instead of renamed: it is what it was
                plan.append(("drop", item["name"], target, old))
            elif not target.exists() or not item["removal"] and is_the_new_file(target, item):
                plan.append(("restore", item["name"], target, old))
            else:
                blocked[target] = old  # the way back is there, but what is in its place is not ours to overwrite
        elif not item["existed"] and target.is_file() and is_the_new_file(target, item):
            plan.append(("remove", item["name"], target, old))
        elif item["existed"] and not item["removal"] and not target.exists():
            lost.append(item["name"])  # it was there, it is not, and nothing beside it is the way back
    if blocked:
        raise RuntimeRefused("runtime_recovery_blocked", files=", ".join(f"{target.name} (the previous copy is {old.name})" for target, old in blocked.items()))
    unrecovered, names = {}, []
    for item in items:
        new = beside(root / item["name"], ".new")
        try:
            new.unlink(missing_ok=True)
        except OSError:
            unrecovered[new] = None  # a half-copied file that cannot be removed now: named as the file to delete
    for action, name, target, old in plan:
        try:
            if action == "restore":
                replace(old, target)
            elif action == "drop":
                old.unlink(missing_ok=True)
            elif action == "finish":
                try:
                    old.unlink(missing_ok=True)
                except OSError:  # the update is in place: a previous copy that cannot go is moved out of the way of the next one (or stays, and the next update says so)
                    with contextlib.suppress(OSError):
                        replace(old, beside(target, STALE_SUFFIX))
            else:
                target.unlink()
            names.append(name)
        except OSError:
            unrecovered[target] = old if old.exists() else None
    if unrecovered:
        raise RuntimeRefused("runtime_rollback_failed", reason=f"{path.name}: the recovery of an earlier update could not be completed", files=describe_unrecovered(unrecovered.items()))
    path.unlink(missing_ok=True)
    return ("finished" if phase == "done" else "lost" if lost else "undone"), (lost if lost and phase != "done" else names)


def remove_owned_folder(folder):
    """A folder with the builder's mark, content first and the mark last: a folder that could not be removed whole (a file in use) keeps its mark
    and the next operation tries again. Returns whether it is gone."""
    folder = Path(folder)
    if not folder.is_dir():
        return True  # nothing to remove (the folder was never made: the disk was full, say)
    for child in folder.iterdir():
        if child.name == OWNER_MARK:
            continue
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child, ignore_errors=True)
        else:
            with contextlib.suppress(OSError):
                child.unlink()
    if any(child.name != OWNER_MARK for child in folder.iterdir()):
        return False
    with contextlib.suppress(OSError):
        (folder / OWNER_MARK).unlink()
    with contextlib.suppress(OSError):
        folder.rmdir()
    return not folder.exists()


def clear_scratch(root):
    """What an update killed halfway left in the folder of the run-time files: its scratch folders, which carry the builder's mark. (The half-copied
    `.new` files are not removed here: only the journal of the update that made them says they are ours; `publish_all` refuses one that is not.)"""
    root = Path(root)
    for folder in root.glob(".runtime_*"):
        if folder.is_dir() and (folder / OWNER_MARK).is_file():
            remove_owned_folder(folder)


# ---- generation and publication ---------------------------------------------------------------------------------------------------------------

BYTES_PER_AVATAR = 24 << 20  # the panel data of one avatar is about 21 MB (24 avatars: 504 MB)


def estimate_data_bytes(count, root):
    """About how large the data files of `count` avatars are: what is installed now, or the usual size of an avatar, whichever is more."""
    installed = sum(path.stat().st_size for path in (Path(root) / name for name in [*DATA_FILES.values(), FUR_FILE[1]]) if path.is_file())
    return max(installed, count * BYTES_PER_AVATAR) + (8 << 20)


def generate_data(entries, scratch, python=None, run=subprocess.run):
    """Runs the profile generator over every avatar; returns {game file name: path of the new file in `scratch`}."""
    if not 0 < len(entries) <= MAX_AVATARS:
        raise ValueError(f"1 to {MAX_AVATARS} avatars, got {len(entries)}")
    scratch = Path(scratch)
    command = [python or sys.executable, "-X", "utf8", str(PROFILES_SCRIPT), str(entries[0][1]), str(scratch / "vtoon_lit.hlsl"),
               "--ped-name", entries[0][0]]
    for ped, folder in entries[1:]:
        command += ["--extra-ped", f"{folder}::{ped}"]
    run(command, check=True)
    produced = {target: scratch / source for source, target in DATA_FILES.items()}
    if (scratch / FUR_FILE[0]).is_file():
        produced[FUR_FILE[1]] = scratch / FUR_FILE[0]
    for path in produced.values():
        if not path.is_file():
            raise FileNotFoundError(f"the profile generator did not write {path.name}")
    return produced


def digest(path):
    hasher = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            hasher.update(block)
    return hasher.hexdigest()


def same_bytes(source, target):
    source, target = Path(source), Path(target)
    return target.is_file() and target.stat().st_size == source.stat().st_size and digest(target) == digest(source)


def beside(target, suffix):
    return target.with_name(target.name + suffix)


def old_description(target):
    """What the file is before the update (the journal tells the old file from the new one, and from a file somebody edited, by these)."""
    target = Path(target)
    try:
        return {"old_size": target.stat().st_size, "old_sha256": digest(target)} if target.is_file() else {"old_size": None, "old_sha256": None}
    except OSError:
        return {"old_size": None, "old_sha256": None}  # a file that cannot be read now is still replaced or removed: only the proof of what it was is missing


def describe_unrecovered(entries):
    """'name (previous copy beside it as name.old)' or 'name (a new file: delete it)' for each file a rollback could not put right (a copy that is
    not finished, `name.new`, is named itself)."""
    pieces = []
    for target, old in dict(entries).items():
        pieces.append(f"{target.name} (previous copy beside it as {old.name}: rename it back)" if old is not None else f"{target.name} (a new file: delete it)")
    return ", ".join(pieces)


def publish_all(pairs, replace=os.replace, removals=(), warn=None, journal=None, simple_names=False):
    """Puts every `source` at its `target` and takes the `removals` away, all or nothing; returns the names changed.

    Every new file is first copied beside its target (`.new`), then the swaps go one by one, the old file kept beside it (`.old`) until the end;
    a removal is a swap to a `.old` too. When one step fails the ones already done are put back and the error is raised again; what could
    not be put back is named in a RuntimeRefused (its `.old` is the way back by hand; a new file that stays is to be deleted). A `.old` left
    by an earlier failure is never overwritten: the run is refused until it is dealt with, and so is a `.new` nobody's journal claims. A `.old` that
    could not be deleted at the end (the files are installed: not a failure) is renamed `.vrc2gtav-stale` when it can, and `warn(name, error)` hears of it
    when it cannot.

    With a `journal` path (a file of the folder the targets are in) the update is written down before the first copy, when the swaps begin and when
    all the new files are in place: a process that dies in between leaves what `recover_publication` needs to undo it or finish it. If the last note
    cannot be written the update is undone and fails: it is never reported as done with a journal that would undo it later."""
    if journal is not None and Path(journal).is_file():
        recover_publication(Path(journal).parent, replace, simple_names)  # an earlier update that did not end is dealt with first
    todo = [(Path(source), Path(target)) for source, target in pairs if not same_bytes(source, target)]
    removing = [Path(target) for target in removals if Path(target).is_file()]
    touched = [target for _source, target in todo] + removing
    for target in touched:
        try:
            beside(target, STALE_SUFFIX).unlink(missing_ok=True)  # the leftover of a cleanup that could not finish earlier (our own name for it)
        except OSError:
            pass
    leftovers = [beside(target, suffix) for target in touched for suffix in (".old", ".new") if beside(target, suffix).exists()]
    if leftovers:
        raise RuntimeRefused("runtime_leftover", names=", ".join(str(path) for path in leftovers))
    listed = []
    if journal is not None:
        for source, target in todo:
            listed.append({"name": target.name, "existed": target.is_file(), "removal": False, "size": source.stat().st_size, "sha256": digest(source),
                           **old_description(target)})
        for target in removing:
            listed.append({"name": target.name, "existed": True, "removal": True, "size": None, "sha256": None, **old_description(target)})
        if any(target.parent != Path(journal).parent for target in touched):
            raise ValueError("the journal lives in the folder of the files it describes")
    staged, swapped, finished, noted_done = [], [], False, False
    unrecovered = {}
    try:
        if journal is not None and listed:
            write_journal(journal, "staging", listed, replace)  # before the first copy: the `.new` files are the journal's to account for
        for source, target in todo:
            new = beside(target, ".new")
            staged.append((target, new))  # listed before the copy: a copy that stops halfway is cleaned up as well
            shutil.copyfile(source, new)
        if journal is not None and listed:
            write_journal(journal, "swapping", listed, replace)
        for target, new in staged:
            old = beside(target, ".old") if target.is_file() else None
            try:
                if old is not None:
                    replace(target, old)
                replace(new, target)
            except BaseException:
                if old is not None and old.exists() and not target.exists():
                    try:
                        replace(old, target)
                    except OSError:
                        unrecovered[target] = old
                raise
            swapped.append((target, old, False))
        for target in removing:
            old = beside(target, ".old")
            replace(target, old)
            swapped.append((target, old, True))
        if journal is not None and listed:
            noted_done = True  # before the write: a write that stops after the file was replaced has said "done" already
            write_journal(journal, "done", listed, replace)  # every new file is in place: what is left is deleting the .old files, which a restart can do
        finished = True
    except BaseException as failure:
        if noted_done and journal is not None:  # the update is being undone: the journal must say so (a restart that read "done" would delete the way back)
            with contextlib.suppress(OSError):
                write_journal(journal, "swapping", listed, replace)
        for target, old, removed in reversed(swapped):
            try:
                if old is not None:
                    replace(old, target)
                else:
                    target.unlink()
            except OSError:
                unrecovered[target] = old  # the .old file stays beside the target: it is the way back by hand
        stuck = []
        for _target, new in staged:
            try:
                new.unlink(missing_ok=True)
            except OSError:
                stuck.append(new)  # a copy that cannot be removed now: the journal stays, and the recovery removes it
        if journal is not None and not unrecovered and not stuck:
            Path(journal).unlink(missing_ok=True)  # everything is back as it was: nothing to recover
        if unrecovered and isinstance(failure, Exception):
            raise RuntimeRefused("runtime_rollback_failed", reason=str(failure), files=describe_unrecovered(unrecovered.items())) from failure
        raise
    finally:
        for _target, new in staged:
            try:
                new.unlink(missing_ok=True)
            except OSError:
                pass
        if finished:
            kept = False
            for target, old, _removed in swapped:
                if old is None:
                    continue
                try:
                    old.unlink(missing_ok=True)
                except OSError as problem:
                    try:
                        replace(old, beside(target, STALE_SUFFIX))  # out of the way of the next update, which would refuse a .old
                    except OSError:
                        kept = True
                        if warn:
                            warn(old.name, problem)
            if journal is not None and not kept:
                try:
                    Path(journal).unlink(missing_ok=True)
                except OSError:
                    pass  # the journal says "done": the next operation finds nothing to delete and removes it
    return [target.name + (" (removed)" if removed else "") for target, _old, removed in swapped]


def check_generated(outputs, ids):
    """What the generator made is what the plugin will accept, before it is published: the profile file passes the plugin's own checks, names
    exactly the avatars of the build, and the data files are what it describes: size, CRC-32, and the panels one bank per avatar."""
    profiles = outputs.get("VToonTrace_profiles.bin")
    if profiles is None:
        raise RuntimeRefused("runtime_invalid", reason="the profile generator made no VToonTrace_profiles.bin")
    try:
        banks, words = read_profile_header(profiles)
    except (OSError, ValueError) as problem:
        raise RuntimeRefused("runtime_invalid", reason=f"the profile file the generator made is not one the plugin accepts ({problem})")
    if banks != set(ids.values()):
        raise RuntimeRefused("runtime_invalid", reason=f"the profile file holds the ids {sorted(banks)}, the avatars of this build have {sorted(ids.values())}")
    for position, name in enumerate(("VToonTrace_panels.bin", "VToonTrace_normal.bin", "VToonTrace_bump2nd.bin", "VToonTrace_emission.bin")):
        size = Path(outputs[name]).stat().st_size
        if size != words[4 + position]:
            raise RuntimeRefused("runtime_invalid", reason=f"{name} is {size} bytes, the profile file says {words[4 + position]}")
        if crc32_of(outputs[name]) != words[8 + position]:
            raise RuntimeRefused("runtime_invalid", reason=f"{name} does not belong with the profile file (CRC-32)")
        if position == 0 and size != PANEL_BANK_BYTES * len(banks):
            raise RuntimeRefused("runtime_invalid", reason=f"{name} is {size} bytes, the plugin wants {PANEL_BANK_BYTES} for each of the {len(banks)} avatars")
    fur_size = Path(outputs[FUR_FILE[1]]).stat().st_size if FUR_FILE[1] in outputs else 0
    if fur_size != words[12] or (fur_size and crc32_of(outputs[FUR_FILE[1]]) != words[13]):
        raise RuntimeRefused("runtime_invalid", reason=f"the fur file ({fur_size} bytes) does not belong with the profile file (it says {words[12]})")
    if fur_size:
        problem = fur_problem(outputs[FUR_FILE[1]], len(banks))
        if problem:
            raise RuntimeRefused("runtime_invalid", reason=f"the fur file is not one the plugin accepts ({problem})")


def crc32_of(path):
    """CRC-32 of a file, read in blocks (the data files are hundreds of MB)."""
    crc = 0
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            crc = zlib.crc32(block, crc)
    return crc & 0xFFFFFFFF


def fur_problem(path, banks):
    """Why the plugin's `ValidateFur` (vtoon_fur_gen9.hpp) would refuse this fur file ("" when it would take it): the header, then each bank's slices
    and mip chains inside the file. The plugin keeps drawing without fur when it refuses, so the build finds out here."""
    size = Path(path).stat().st_size
    if size < FUR_HEADER_BYTES or not 1 <= banks <= MAX_AVATARS:
        return f"{size} bytes: no header"
    with Path(path).open("rb") as stream:
        head = stream.read(FUR_HEADER_BYTES)
    magic, count, slice_size = struct.unpack_from("<3I", head)
    if magic != FUR_MAGIC or count != banks or slice_size != FUR_SLICE_SIZE:
        return f"header {magic:#x}, {count} banks, slice {slice_size}"
    slice_bytes, drawn = FUR_SLICE_SIZE * FUR_SLICE_SIZE * 4, 0
    for bank in range(banks):
        offset, slices, char_id, mips = struct.unpack_from("<4I", head, 64 + 16 * bank)
        if slices == 0:
            if offset or char_id or mips:
                return f"bank {bank} has no slices and a description"
            continue
        if not 1 <= char_id <= 31:
            return f"bank {bank} has the character id {char_id}"
        if not FUR_PARAM_SLICES < slices <= FUR_MAX_SLICES:
            return f"bank {bank} has {slices} slices"
        if offset < FUR_HEADER_BYTES or offset & 3 or offset + slices * slice_bytes > size:
            return f"bank {bank} has its slices at {offset}, outside the file"
        if mips and (mips & 3 or mips < offset + slices * slice_bytes or mips + (slices - FUR_PARAM_SLICES) * FUR_MIP_BYTES > size):
            return f"bank {bank} has its mip chains at {mips}, outside the file"
        drawn += 1
    return "" if drawn else "no bank has slices"


class Prepared:
    """The run-time files of a build, made and checked in a scratch folder and ready to be published: everything that can fail without
    touching the game folder has happened. Use as a context manager (the scratch folder goes away when it ends)."""

    def __init__(self, root, plugin_dir, pairs, removals, missing_plugins, ids, scratch):
        self.root, self.plugin_dir, self.pairs, self.removals = Path(root), Path(plugin_dir), pairs, removals
        self.missing_plugins, self.ids, self.scratch = missing_plugins, ids, scratch

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.scratch.cleanup()

    def publish(self, replace=os.replace, progress=None):
        """Swaps the files in, all or nothing. Returns {"changed", "missing_plugins", "warnings"}."""
        (progress or (lambda _fraction, _name: None))(0.8, "publish")
        warnings = []
        self.root.mkdir(parents=True, exist_ok=True)
        changed = publish_all(self.pairs, replace, self.removals, lambda name, problem: warnings.append((name, problem)), self.root / JOURNAL_NAME)
        return {"changed": changed, "missing_plugins": self.missing_plugins, "warnings": warnings}


def prepare(root, entries, plugin_dir, generate=generate_data, ids_of=None, dropping=(), progress=None, known_ids=None, scratch_parent=None,
            require_manifest=False):
    """Everything about the run-time files of `root` that can be done without writing to it: the checks (`validate`, the plugins, an earlier
    update's leftovers), the generation of the data files in a scratch folder and the check of what was generated.

    `entries` is [(ped name, avatar folder)] of every installed avatar. Raises RuntimeRefused when something is wrong, with the game
    folder untouched. `progress(fraction, step)` hears "generate" (the long part). `scratch_parent` is where the data files are made (by
    default the game folder; the builder uses its work folder, so the game's disk only has to hold the finished files)."""
    root = Path(root)
    ids = validate(root, entries, ids_of, dropping, known_ids)
    approved = check_plugins(plugin_dir, require_manifest)  # {name: SHA-256}: kept from here to the copy, the manifest is not read a second time
    check_no_leftovers(root)
    (progress or (lambda _fraction, _name: None))(0.0, "generate")
    if scratch_parent is not None:
        Path(scratch_parent).mkdir(parents=True, exist_ok=True)
    scratch = tempfile.TemporaryDirectory(dir=scratch_parent if scratch_parent is not None else (root if root.is_dir() else None), prefix=".runtime_")
    try:
        folder = Path(scratch.name)
        (folder / OWNER_MARK).write_text(str(os.getpid()), encoding="utf8")
        outputs = dict(generate(bank_entries(entries, ids), folder))
        check_generated(outputs, ids)
        filters, chains, views = read_package_texts(entries)
        removals, encodings = [], {"VToonTrace.ini": "latin-1"}
        side = {"VToonTrace.txt": merge_draw_filters(filters, [ped for ped, _folder in entries])}
        installed_chains = root / "GTAVPhysBones.ini"
        installed_text, installed_encoding = read_text_encoding(installed_chains) if installed_chains.is_file() else (None, "utf-8")
        if chains or (installed_text is not None and split_physbones(installed_text)[1] is not None):
            # no chains left keeps the file with the options the user tuned and no chain (a stale chain would move the wrong ped)
            side["GTAVPhysBones.ini"] = merge_physbones(chains, installed_text, {ped for ped, _folder in entries})
            encodings["GTAVPhysBones.ini"] = installed_encoding
        elif installed_text is not None:
            removals.append(installed_chains)
        view = merge_view(views)
        if view is not None:
            side["GTAVView.ini"] = view
        elif (root / "GTAVView.ini").is_file():
            removals.append(root / "GTAVView.ini")  # the point of view of an avatar that left would stay for a ped that has none
        current = root / "VToonTrace.ini"
        before = current.read_bytes().decode("latin-1") if current.is_file() else None
        merged = merge_ini_defaults(before, DEFAULTS_INI.read_text("utf-8"))
        if merged != before:  # nothing to add: the file the user has stays byte for byte as it is
            side["VToonTrace.ini"] = merged
        for name, text in side.items():
            path = folder / name
            path.write_bytes(encode_like(text, encodings.get(name, "utf-8")))
            outputs[name] = path
        order = [name for name in DATA_FILES.values() if name != "VToonTrace_profiles.bin"]
        order += [FUR_FILE[1], "VToonTrace_profiles.bin", *side]  # the file that describes the data goes after the data it describes
        pairs = [(outputs[name], root / name) for name in order if name in outputs]
        if FUR_FILE[1] not in outputs:
            removals.append(root / FUR_FILE[1])  # a stale file of an earlier build would not match the profile header
        missing_plugins = []
        for name in PLUGINS:
            source = Path(plugin_dir) / name
            if source.is_file():
                frozen = folder / ("plugin_" + name)  # the file that was checked is the file that is installed, whatever happens to the source meanwhile
                shutil.copyfile(source, frozen)
                if name in approved and digest(frozen) != approved[name]:  # the copy is what the manifest approved, not only what the source is now
                    raise RuntimeRefused("runtime_plugin_invalid", name=name, reason=f"it is not the file {PLUGIN_MANIFEST} describes (it changed while the data were made)")
                if digest(frozen) != digest(source):
                    raise RuntimeRefused("runtime_plugin_invalid", name=name, reason="it changed while it was being copied")
                pairs.append((frozen, root / name))  # the plugins go last
            elif approved:
                raise RuntimeRefused("runtime_plugin_invalid", name=name, reason=f"it is not in {plugin_dir}, and {PLUGIN_MANIFEST} lists it")
            elif not (root / name).is_file():
                missing_plugins.append(name)
    except BaseException:
        scratch.cleanup()
        raise
    return Prepared(root, plugin_dir, pairs, removals, missing_plugins, ids, scratch)


def sync_runtime(root, entries, plugin_dir, generate=generate_data, replace=os.replace, ids_of=None, dropping=(), progress=None,
                 known_ids=None, scratch_parent=None, require_manifest=False):
    """Updates the run-time files of `root` (`prepare` and `publish` in one go; the builder keeps them apart so that the files are ready
    before the first archive is written). Returns {"changed", "missing_plugins", "warnings"}."""
    with prepare(root, entries, plugin_dir, generate, ids_of, dropping, progress, known_ids, scratch_parent, require_manifest) as prepared:
        return prepared.publish(replace, progress)


# ---- when an avatar is restored ---------------------------------------------------------------------------------------------------------------

def strip_peds(root, peds, replace=os.replace, warn=None):
    """Takes the chains and the point of view of `peds` out of the installed files, together or not at all; returns the names changed."""
    root = Path(root)
    new_texts, removals, encodings = {}, [], {}
    for name, strip in (("GTAVPhysBones.ini", strip_physbones), ("GTAVView.ini", strip_view)):
        path = root / name
        if not path.is_file():
            continue
        text, encoding = read_text_encoding(path)
        new = strip(text, set(peds))
        if new is not None and new in (text, text.replace("\r\n", "\n")):
            continue
        if new is None:
            removals.append(path)
        else:
            new_texts[name], encodings[name] = new, encoding
    if not new_texts and not removals:
        return []
    with tempfile.TemporaryDirectory(dir=root, prefix=".runtime_") as scratch_name:
        (Path(scratch_name) / OWNER_MARK).write_text(str(os.getpid()), encoding="utf8")
        pairs = []
        for name, text in new_texts.items():
            (Path(scratch_name) / name).write_bytes(encode_like(text, encodings[name]))
            pairs.append((Path(scratch_name) / name, root / name))
        return [name.replace(" (removed)", "") for name in publish_all(pairs, replace, removals, warn, root / JOURNAL_NAME)]


# ---- the Animator bundle of each avatar ---------------------------------------------------------------------------------------------------

def bundle_source(folder):
    """The Animator bundle the conversion exported for the package folder of a ped (animator_runtime), or None when it has none."""
    for candidate in (Path(folder) / "5_rpf_package" / "animator_runtime", Path(folder) / "animator_runtime"):
        if (candidate / "animator_manifest.json").is_file():
            return candidate
    return None


BUNDLE_KEEP = ("animator_state.json",)  # the plugin writes it: never the builder's, even if a source folder had one


def safe_bundle_name(name):
    """A name the bundle may hold: a relative path of plain parts with `/` (no drive, stream, root, `..`, backslash), not a bookkeeping or state file."""
    if not isinstance(name, str) or not name or "\\" in name or ":" in name or name.startswith("/"):
        return False
    parts = name.split("/")
    last = parts[-1].lower()  # the file system of the game folder does not tell Animator_State.json from animator_state.json
    return (all(part not in ("", ".", "..") and part == part.rstrip(". ") for part in parts) and last not in {JOURNAL_NAME.lower(), BUNDLE_MARK.lower(), *(keep.lower() for keep in BUNDLE_KEEP)}
            and not last.endswith((".new", ".old", STALE_SUFFIX)))


def inside_folder(folder, name):
    """The name stays inside the folder once links and junctions are followed (a junction to a sibling folder is refused)."""
    base = Path(folder).resolve()
    try:
        (base / name).resolve().relative_to(base)
    except (OSError, ValueError):
        return False
    return True


def ped_folder(root, ped):
    """<root>/animator_profiles/<ped>, refused (ValueError) when `animator_profiles` or the folder of the ped is a link or junction that leads anywhere else: the trusted
    base is the game folder, so the profile of another avatar is never read, replaced or removed through it."""
    base = Path(root).resolve()
    for folder, expected in ((Path(root) / BUNDLE_DIR, base / BUNDLE_DIR), (Path(root) / BUNDLE_DIR / ped, base / BUNDLE_DIR / ped)):
        if folder.exists() and folder.resolve() != expected:
            raise ValueError(f"{folder} leads to {folder.resolve()}: not the folder of this avatar under the game folder")
    return Path(root) / BUNDLE_DIR / ped


def walk_files(folder):
    """Every file under `folder`, sorted. A folder that cannot be listed raises OSError: `Path.rglob` hides it, and the files in it would look like they were never there (a
    fingerprint without them, a bundle that "no longer has" them: audit 66 final, Codex 4, third round)."""
    def refuse(error):
        raise error

    found = []
    for top, _folders, names in os.walk(folder, onerror=refuse):
        found.extend(Path(top) / name for name in names)
    return sorted(found)


def bundle_names(source):
    """{name relative to the bundle: file} of everything the bundle holds (the audio folder too), without the names `safe_bundle_name` refuses."""
    names, seen = {}, set()
    for path in walk_files(source):
        name = path.relative_to(source).as_posix()
        if path.is_file() and safe_bundle_name(name) and name.lower() not in seen:
            seen.add(name.lower())
            names[name] = path
    return names


class BundleMark(tuple):
    """What ONE read of the mark says: `names` the builder may remove, `digests` {name: sha256 of the file as published}, `pending` {name: sha256 of the file an interrupted publication
    was about to install} and `strict` (the mark is of the kind that has digests: a name without one is not known to be the builder's and is kept; a mark of the earlier kind,
    without the key, is read as before). A mark that cannot be read names nothing (audit 66 final: Codex 1, fourth round: two reads let the second fail and turn the protection off)."""
    __slots__ = ()

    def __new__(cls, names, digests, pending, strict):
        return super().__new__(cls, (names, digests, pending, strict))

    names = property(lambda self: self[0])
    digests = property(lambda self: self[1])
    pending = property(lambda self: self[2])
    strict = property(lambda self: self[3])

    def accepts(self, name):
        """The digests a file of this name may have to be the builder's: None when the mark has none for it (an earlier kind), a set otherwise."""
        known = {value for value in (self.digests.get(name), self.pending.get(name)) if value}
        return known or None


def read_bundle_state(target):
    try:
        data = json.loads((Path(target) / BUNDLE_MARK).read_text("utf-8"))
        names = data["files"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return BundleMark([], {}, {}, True)
    if not isinstance(names, list):
        return BundleMark([], {}, {}, True)

    def texts(value):
        return {name: text for name, text in value.items() if isinstance(name, str) and isinstance(text, str)} if isinstance(value, dict) else {}

    return BundleMark([name for name in names if safe_bundle_name(name) and inside_folder(target, name)], texts(data.get("digests")), texts(data.get("pending")),
                      data.get("digests") is not None)


def read_bundle_mark(target):
    return read_bundle_state(target)[0]


def read_bundle_digests(target):
    """{name: sha256 of the file as the builder published it} that the mark holds; {} for a mark without them (an earlier kind) or one that cannot be read."""
    return read_bundle_state(target)[1]


def ownership(path, expected, strict=False):
    """May the builder remove this file? True when it is not there; when it has the bytes the builder published (or was about to: `expected` is a set of digests); and, only for a mark
    of the earlier kind (not `strict`), when the mark has no digest for it. False for a file with other bytes, or one the mark has no digest for in a mark that has digests: it is
    the user's and stays, WHATEVER the mark says (audit 66 final: Codex 3 and 1, third and fourth rounds). None when the file cannot be READ: not known, it stays and is still claimed
    (Opus 1, fourth round). Evaluated AFTER the journal of the folder was recovered: a recovery can put a file back where the path looked free (Codex 2)."""
    try:
        if not path.exists():
            return True
        if expected is None:
            return not strict
        return path.is_file() and digest(path) in expected
    except OSError:
        return None


def owned(path, expected, strict=False):
    return ownership(path, expected, strict) is True


def recover_bundle_folders(target, names, replace):
    """The unfinished update of every folder the names are in is dealt with first (its journal): the ownership of a path is only judged on what the folder holds after that."""
    for folder in sorted({Path(target), *((Path(target) / name).parent for name in names)}, key=str):
        if (folder / JOURNAL_NAME).is_file():
            recover_publication(folder, replace, True)


def swap_in_folders(target, pairs, removals, replace, warn):
    """One `publish_all` for each folder the files are in (its journal lives in the folder of the files it describes); returns whether anything changed."""
    folders = {}
    for source, path in pairs:
        folders.setdefault(path.parent, ([], []))[0].append((source, path))
    for path in removals:
        folders.setdefault(path.parent, ([], []))[1].append(path)
    changed = False
    for folder, (folder_pairs, folder_removals) in sorted(folders.items(), key=lambda item: str(item[0])):
        if folder_pairs:
            folder.mkdir(parents=True, exist_ok=True)
        if folder.is_dir():
            changed = bool(publish_all(folder_pairs, replace, folder_removals, warn, folder / JOURNAL_NAME, simple_names=True)) or changed
    return changed


def publish_bundle(root, ped, source, replace=os.replace, warn=None):
    """Puts the bundle of `ped` in <root>/animator_profiles/<ped>/: every folder all or nothing, the files of an older bundle that this one no longer has
    taken away, and the names written down last in BUNDLE_MARK (what a later run or a restore may remove). The mark is also written BEFORE the swaps with the names of
    both bundles, so a publication that dies half way leaves files that the next avatar of the ped can still remove. Returns whether anything changed."""
    target = ped_folder(root, ped)
    files = bundle_names(source)
    outside = [name for name in files if not inside_folder(target, name)]
    if outside:  # a junction in the folder of the ped would make the swap replace a file somewhere else
        raise ValueError(f"{outside[0]}: the folder leads outside {target}")
    state = read_bundle_state(target)
    old, old_digests, strict = state.names, state.digests, state.strict
    recover_bundle_folders(target, [*old, *files], replace)
    new_digests = {name: digest(path) for name, path in files.items()}
    mark = target / BUNDLE_MARK

    def write_mark(entries, pending=None):
        """entries: {name: digest of the file as published (None: not known)}; pending: {name: digest of the file about to be installed over an older one}"""
        target.mkdir(parents=True, exist_ok=True)
        scratch = beside(mark, ".new")
        write_fresh_text(scratch, json.dumps({"files": sorted(entries), "digests": {name: value for name, value in sorted(entries.items()) if value},
                                              "pending": {name: value for name, value in sorted((pending or {}).items()) if value}}, indent=1))
        replace(scratch, mark)

    fresh = {name for name in files if name not in old and not (target / name).exists()}  # a file that is already there may be the user's: only what we are about to create is claimed
    changing = {name: new_digests[name] for name in files if name in old and old_digests.get(name) and old_digests[name] != new_digests[name]}
    if fresh or changing:  # before the swaps: a process that dies after them leaves files with the new bytes, which the restore still takes (audit 66 final: Opus 2, fourth round)
        write_mark({**{name: old_digests.get(name) for name in old}, **{name: new_digests[name] for name in fresh}}, {**{name: value for name, value in state.pending.items() if name in old}, **changing})
    wanted = {name.lower() for name in files}  # a name that only changes case is the same file on Windows: it is not one to remove (audit 66 confirmation, Opus 1)
    unknown = {}  # old names whose file cannot be read now: not removed, and still claimed
    removals = []
    for name in old:
        if name.lower() in wanted:
            continue
        verdict = ownership(target / name, state.accepts(name) if strict else None, strict)
        if verdict is True:
            removals.append(target / name)
        elif verdict is None:
            unknown[name] = old_digests.get(name)
    try:
        changed = swap_in_folders(target, [(path, target / name) for name, path in files.items()], removals, replace, warn)
    except BaseException:  # also RuntimeRefused: it is raised before any write too, and what stayed behind (same bytes as ours) is claimed by the reconciliation below
        # the mark goes back to what it was minus what a finished folder already removed, plus what really got published (a folder finished before the next one failed, a file
        # that stayed because the undo could not put it back); a name that was only an intention, or a file already removed, must not stay claimed, or a file the user puts
        # there later would be removed by a restore (audit 66, Codex 3, and the final confirmation 1)
        def claim(name):
            """The digest the file has if it is still the builder's (None: an old mark with no digest), False when it is not there, not a file, held, or somebody else's."""
            path = target / name
            try:
                if not path.is_file():
                    return False
                current = digest(path)
            except OSError:  # held by somebody: it is not claimed
                return False
            if name in old:
                accepted = state.accepts(name)  # the digest the mark had AND the one of an earlier update that died before it could be written down
                return current if (accepted is None and not strict) or (accepted and current in (*accepted, new_digests.get(name))) else False
            return current if name in fresh and current == new_digests.get(name) else False

        keep = {}
        for name in sorted(set(old) | fresh):
            claimed = claim(name)
            if claimed is not False:
                keep[name] = claimed
        try:  # the original error is the one that matters
            if keep:
                write_mark(keep)
            else:
                mark.unlink(missing_ok=True)
        except OSError:  # the reduced mark cannot be written either: fail closed, nothing stays claimed (audit 66 final: Opus 3)
            with contextlib.suppress(OSError):
                mark.unlink(missing_ok=True)
        raise
    if sorted(files) != sorted(old) or unknown or any(old_digests.get(name) != value for name, value in new_digests.items()) or state.pending:
        try:
            write_mark({**unknown, **new_digests})
        except OSError:
            with contextlib.suppress(OSError):  # fail closed: a mark that still names files this bundle removed would let a restore take what the user puts there (audit 66 final, Codex 1 B)
                mark.unlink(missing_ok=True)
            raise
        changed = True
    return changed


def sidecar_module():
    """The reader of the sidecar (u2r_gen9_sidecar.py, next to this file) as a module that is also in sys.modules: its dataclass needs to find its own module."""
    module = sys.modules.get("u2r_gen9_sidecar")
    if module is None:
        spec = importlib.util.spec_from_file_location("u2r_gen9_sidecar", Path(__file__).with_name("u2r_gen9_sidecar.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules["u2r_gen9_sidecar"] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop("u2r_gen9_sidecar", None)
            raise
    return module


def shared_mesh_keys(root):
    """{(index count, stride, bytes): [peds]} of the keys that the sidecars installed in <root>/animator_profiles hold for MORE THAN ONE avatar. The plugin finds a mesh
    in the game's vertex pool by that key alone, so a mesh both avatars share is written for neither: it stays as converted, unposed (audit 66 final, Opus 1)."""
    sidecar = sidecar_module()
    holders = {}
    try:
        folders = sorted(path for path in (Path(root) / BUNDLE_DIR).iterdir() if path.is_dir() and not path.is_symlink())
    except OSError:
        return {}
    for folder in folders:
        try:
            keys = sidecar.read_keys((folder / "u2r_gen9_vertices.bin").read_bytes())
        except (OSError, ValueError):
            continue
        for key in keys:
            holders.setdefault(key, []).append(folder.name)
    return {key: peds for key, peds in holders.items() if len(peds) > 1}


def m2_keys_off(root):
    """The M2 keys that the installed VToonTrace.ini sets to 0 (`u2r_host`, `m2_morph`): [] when the file is not there or both are on. The builder converts the avatars for the
    M2 unless U2R_RUNTIME_POSE=0, and an avatar converted that way is drawn with every part visible when the plugin does not pose it (audit 66 final: Opus 5, Codex 4)."""
    try:
        text = (Path(root) / "VToonTrace.ini").read_text(encoding="latin-1")
    except OSError:
        return []
    section = re.search(r"(?ims)^\s*\[Global\][ \t]*(?:[;#][^\n]*)?$(.*?)(?=^\s*\[|\Z)", text)  # the plugin reads the keys from [Global] only
    body = section.group(1) if section else ""
    return [key for key in ("u2r_host", "m2_morph") if re.search(rf"(?mi)^\s*{key}\s*=\s*0\s*(?:;.*)?$", body)]


def key_notes(root, entries, installed=None):
    """What to tell about mesh keys and the M2 after the bundles are published (the texts are for the builder's console, not for `warn`, whose text is about a copy that
    could not be deleted): the keys that two installed bundles share; the meshes of a package without a sidecar that carry the key of an installed bundle (the plugin
    writes the vertices of the bundle over them); VToonTrace.ini with the M2 off for avatars converted for it."""
    notes = []
    sidecar = sidecar_module()
    for key, peds in sorted(shared_mesh_keys(root).items()):
        notes.append(f"the mesh {key[0]}/{key[1]}/{key[2]} is in the Animator bundle of {', '.join(peds)}: the plugin cannot tell them apart and leaves it unposed; convert them again")
    installed_keys = {}
    try:
        folders = sorted(path for path in (Path(root) / BUNDLE_DIR).iterdir() if path.is_dir() and not path.is_symlink())
    except OSError:
        folders = []
    for folder in folders:
        try:
            for key in sidecar.read_keys((folder / "u2r_gen9_vertices.bin").read_bytes()):
                installed_keys.setdefault(key, []).append(folder.name)
        except (OSError, ValueError):
            continue
    for ped, package in entries:  # every key of the package that its own sidecar does not hold (all of them without a sidecar) against the sidecars of the other installed avatars
        source = bundle_source(package)
        own = set()
        if source is not None and (source / "u2r_gen9_vertices.bin").is_file():
            with contextlib.suppress(OSError, ValueError):
                own = sidecar.read_keys((source / "u2r_gen9_vertices.bin").read_bytes())
        for key in sorted(sidecar.package_keys(package) - own):
            others = [name for name in installed_keys.get(key, []) if name != ped]
            if others:
                notes.append(f"the mesh {key[0]}/{key[1]}/{key[2]} of {ped} (not in its Animator sidecar) has the key of the bundle of {', '.join(others)}: the plugin would write that avatar's vertices over it; "
                             f"convert {ped} again")
    if installed:  # packages converted before the list of mesh keys existed: their lower LODs are not known to this check
        for parent in sorted({Path(package).parent for _ped, package in entries}):
            for ped in sorted(installed):
                package = parent / ped
                with_keys = (package / "5_rpf_package" / sidecar.KEYS_NAME).is_file() or (bundle_source(package) is not None and (bundle_source(package) / "u2r_gen9_vertices.bin").is_file())
                if (package / "5_rpf_package").is_dir() and not with_keys and (installed_keys or any((bundle_source(folder) or Path("-")).joinpath("u2r_gen9_vertices.bin").is_file() for _ped, folder in entries)):
                    notes.append(f"{ped} was converted before the list of mesh keys existed: its lower LODs are not known to the check that keeps two avatars from sharing a key; convert it again when you can")
    off = m2_keys_off(root)
    posed = [ped for ped, folder in entries if bundle_source(folder) is not None and (bundle_source(folder) / "u2r_gen9_vertices.bin").is_file()]
    if off and posed:
        notes.append(f"VToonTrace.ini: {' and '.join(off)} = 0, but {', '.join(posed)} was converted for the M2 (every part kept, posed by the plugin): set it to 1, or convert again with U2R_RUNTIME_POSE=0")
    return notes


def publish_bundles(root, entries, replace=os.replace, warn=None, notes=None, installed=None):
    """The bundle of every avatar of `entries` ((ped, package folder) pairs) that has one; each avatar on its own, so one that fails does not stop the
    others. Returns ({peds changed}, [(name, error)]): an avatar without its bundle still plays, only the Animator is missing, so this never fails the build."""
    changed, problems = [], []
    for ped, folder in entries:
        source = bundle_source(folder)
        try:
            if source is None:  # this avatar has none: what the builder published for an earlier one in the same ped must not stay (the Animator of another avatar)
                if remove_bundles(root, [ped], replace, warn, notes):
                    changed.append(ped)
                continue
            if publish_bundle(root, ped, source, replace, warn):
                changed.append(ped)
        except (OSError, ValueError, RuntimeRefused) as failure:
            problems.append((f"{BUNDLE_DIR}/{ped}", str(failure)))
    if notes:  # about the keys and the ini: never worth a failed build
        try:
            for text in key_notes(root, entries, installed):
                notes(text)
        except Exception:
            pass
    return changed, problems


def write_reduced_mark(target, entries, replace=os.replace, pending=None):
    """The mark of a restore that did not finish: `entries` ({name: digest or None}) are still the builder's (`pending`: the digests of the bytes an earlier update that died was about to
    install); with none, the mark goes."""
    mark = Path(target) / BUNDLE_MARK
    if not entries:
        mark.unlink(missing_ok=True)
        return
    scratch = beside(mark, ".new")
    write_fresh_text(scratch, json.dumps({"files": sorted(entries), "digests": {name: value for name, value in sorted(entries.items()) if value},
                                          "pending": {name: value for name, value in sorted((pending or {}).items()) if name in entries}}, indent=1))
    replace(scratch, mark)


def remove_bundles(root, peds, replace=os.replace, warn=None, notes=None):
    """The avatars of `peds` leave: the files of their bundle that the builder published go (not the user's state file) and the folders that stay empty.
    Returns the peds whose folder had something of the builder's."""
    removed = []
    for ped in sorted(set(peds)):
        try:
            target = ped_folder(root, ped)
        except ValueError as problem:  # a restore never touches the profile of another avatar, and does not stop for it
            if warn:
                warn(f"{BUNDLE_DIR}/{ped}", str(problem))
            continue
        state = read_bundle_state(target)  # ONE reading: names, digests and the kind of the mark come from the same one (audit 66 final: Codex 1 and agy 1, fourth round)
        if not state.names:
            continue
        names, digests, strict = state.names, state.digests, state.strict
        recover_bundle_folders(target, names, replace)
        verdicts = {name: ownership(target / name, state.accepts(name) if strict else None, strict) for name in names}  # what the user put there since is not the builder's: it stays
        unknown = {name: digests.get(name) for name in names if verdicts[name] is None}  # a file that cannot be read now: not removed, still claimed
        names = [name for name in names if verdicts[name] is True]
        try:
            swap_in_folders(target, [], [target / name for name in names], replace, warn)
        except BaseException:
            # the folders that finished did remove their files: the mark names only what is still there, or a file the user puts in the place of a removed one would be taken by
            # the next restore (audit 66 final, Codex 1 A)
            try:
                write_reduced_mark(target, {**unknown, **{name: digests.get(name) for name in names if (target / name).exists()}}, replace, state.pending)
            except OSError:  # the reduced mark cannot be written either: fail closed, nothing stays claimed (audit 66 final: Opus 3)
                with contextlib.suppress(OSError):
                    (target / BUNDLE_MARK).unlink(missing_ok=True)
            raise
        if unknown:  # not all of it could be judged: the mark keeps what is not known, the ped is not "removed" and the restore can be repeated
            if notes:
                notes(f"{BUNDLE_DIR}/{ped}: {', '.join(sorted(unknown))} could not be read, so it stays; run the restore again")
            write_reduced_mark(target, unknown, replace, state.pending)
            continue
        (target / BUNDLE_MARK).unlink(missing_ok=True)
        for folder in sorted({(target / name).parent for name in names}, key=lambda path: -len(path.parts)):
            with contextlib.suppress(OSError):
                folder.rmdir()
        with contextlib.suppress(OSError):
            target.rmdir()
        removed.append(ped)
    return removed


def remove_runtime_data(root, replace=os.replace, warn=None):
    """No avatar of the builder is installed any more: the data files go (the user's ini and the plugins stay); returns the names removed."""
    targets = [Path(root) / name for name in (*DATA_FILES.values(), FUR_FILE[1], *OWNED_DATA)]
    return [name.replace(" (removed)", "") for name in publish_all([], replace, targets, warn, Path(root) / JOURNAL_NAME)]
