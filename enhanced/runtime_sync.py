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
MAX_AVATARS = 16  # banks of the profile data (vtoon_gen9_profiles.MAX_PROFILE_BANKS)
MAX_COUNTS = 63  # the plugin keeps 64 numbers and reads the trace mode right after them
MAX_GEOMETRIES = 256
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


FINGERPRINT_VERSION = "v2:"  # a fingerprint without it was made by the first algorithm (`legacy_fingerprint`)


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


def package_inputs(folder):
    """[(label, path)] of everything the generator and the sync read from a package, in a fixed order: the profile folder it picks (the
    newest ini of the two candidates), the ini, the masks, the manifest, the normal, second bump and emission images those name (found
    with the generator's own resolvers), the draw filter, the chains and the point of view."""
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
    return profile, parts


def package_fingerprint(folder):
    """What an avatar is made of for the run-time data (see `package_inputs`). Recorded when the avatar is installed; a package that no
    longer matches is not the one that is installed."""
    profile, parts = package_inputs(folder)
    hasher = hashlib.sha256()
    hasher.update(b"profile-folder\0" + profile.name.encode("utf-8") + b"\0")
    for label, path in parts:
        hasher.update(label.encode("utf-8") + b"\0")
        hasher.update(path.read_bytes() if path.is_file() else b"<missing>")
    return FINGERPRINT_VERSION + hasher.hexdigest()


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
    """The package in `folder` is the one the registry recorded: a current fingerprint, or one of the two earlier kinds (written by commits
    137c076 and 47aece5, which a registry of an earlier install may still hold). Anything else is not the same package."""
    if recorded.startswith(FINGERPRINT_VERSION):
        return package_fingerprint(folder) == recorded
    return recorded in (legacy_fingerprint(folder), middle_fingerprint(folder))


def entry_char_ids(entries):
    """{ped: character id} of the profile section each package was built with; a duplicated or invalid id is refused."""
    profiles = profile_module()
    found = {}
    for ped, folder in entries:
        try:
            package = profiles.profile_folder(Path(folder))
            ini = configparser.ConfigParser(defaults=profiles.INI_DEFAULTS, interpolation=None)
            with (package / "GTAVVToon.ini").open(encoding="utf-8-sig") as stream:
                ini.read_file(stream)
            found[ped] = profiles.resolve_char_section(ini, ped)[1]
        except (FileNotFoundError, ValueError, configparser.Error, OSError) as problem:
            raise RuntimeRefused("runtime_invalid", reason=f"{ped}: {problem}")
    try:
        profiles.check_char_ids(list(found.values()))
    except ValueError as problem:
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
        for found in re.finditer(r"(?m)^[ \t]*(?:target_ped_model|model)[ \t]*=[ \t]*(.+?)[ \t]*$", read_text_tolerant(physbones)):
            models.update(name.strip() for name in found.group(1).split(",") if name.strip() and name.strip().lower() != "all")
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
        covered = set(ids.values())
        for ped in set(names) | leaving:
            covered |= as_ids(registered.get(ped))
        unknown += [f"char id {char_id}" for char_id in sorted(installed["ids"] - covered)]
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
    keeps 64 numbers and 256 geometries: more than that is refused here (it would read a number as the trace mode and draw no VToon)."""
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
    found = re.search(rf"(?m)^[ \t]*{key}[ \t]*=[ \t]*(.*?)[ \t]*$", text)
    return found.group(1) if found else None


def split_names(value):
    return [name.strip() for name in (value or "").split(",") if name.strip()]


SECTION_START = r"(?m)^(?=[ \t]*\[[^\]\n]*\][ \t]*\r?$)"  # the plugin trims the line and wants it to end with `]`: `[Chain_0` and `[Chain_0] ; x` are plain text

VIEW_SECTION_START = r"(?m)^(?=[ \t]*\[[^\]\n]*\])"  # GTAVView.ini is read by the Windows API, which accepts `[ped] ; a note`


def section_name(part):
    return re.match(r"[ \t]*\[([^\]\n]*)\]", part).group(1).strip()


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
    found = re.search(r"(?m)^[ \t]*model[ \t]*=[ \t]*(\S+)", section)
    return found.group(1) if found else None


def join_physbones(header, general, models, body):
    """A GTAVPhysBones.ini of the sections of `body`, renumbered; the counts and the list of peds follow what is in it."""
    if general is None:
        raise RuntimeRefused("runtime_invalid", reason="no [General] section in any GTAVPhysBones.ini")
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
            out += re.sub(r"^[ \t]*\[[^\]\n]*\]", f"[{kind}_{index}]", part, count=1).rstrip("\n") + "\n\n"
    for part in body.get(OTHER, []):
        out += part.rstrip("\n") + "\n\n"
    return out


def merge_physbones(texts, installed=None):
    """The chains, blinks, mouths and constraints of every avatar in one file, renumbered; `target_ped_model` lists the peds.

    The options of the [General] section the user may have tuned (collisions, velocity, debug...) and the sections of their own come from
    the file that is installed; only the list of peds and the counts follow the new content."""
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
    return join_physbones(header, general, models, body)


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
    return [(section_name(part), part.rstrip("\n") + "\n") for part in re.split(VIEW_SECTION_START, text.replace("\r\n", "\n"))[1:]]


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
    if not 1 <= len(entries) <= MAX_AVATARS:
        raise RuntimeRefused("runtime_invalid", reason=f"{len(entries)} avatars (the data files hold 1 to {MAX_AVATARS})")
    ids = (ids_of or entry_char_ids)(entries)  # looked up when called: a test can stand in for it
    check_covered(root, [ped for ped, _folder in entries], ids, dropping, known_ids)
    drawing, chains, _views = read_package_texts(entries, filters)
    if filters:
        merge_draw_filters(drawing, [ped for ped, _folder in entries])
    if chains:
        merge_physbones(chains)
    return ids


def check_plugins(plugin_dir, require_manifest=False):
    """The compiled plugins that are about to be installed are the ones their manifest describes and read the data format this builder
    writes (a plugin of an older format refuses the new data files and draws no VToon for anybody). Both must be there when there is a
    manifest. A folder without one is not checked, unless `require_manifest` (the folder the builder is distributed with has one)."""
    manifest_path = Path(plugin_dir) / PLUGIN_MANIFEST
    if not manifest_path.is_file():
        if require_manifest:
            raise RuntimeRefused("runtime_plugin_invalid", name=PLUGIN_MANIFEST, reason=f"it is not in {plugin_dir}: the plugins of the builder cannot be checked")
        return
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


def managed_names():
    """Every file of the game folder the builder writes or replaces (the plugins included)."""
    return [*installed_names(), *PLUGINS]


def find_leftovers(root):
    """The `.old` files an update that could not be completed left beside the installed files: each is the way back of that update."""
    return [beside(Path(root) / name, ".old") for name in managed_names() if beside(Path(root) / name, ".old").exists()]


def check_no_leftovers(root):
    """Refuses before anything is written when an earlier update left its way back beside the files (it would be overwritten)."""
    leftovers = find_leftovers(root)
    if leftovers:
        raise RuntimeRefused("runtime_leftover", names=", ".join(str(path) for path in leftovers))


# ---- generation and publication ---------------------------------------------------------------------------------------------------------------

BYTES_PER_AVATAR = 24 << 20  # the panel data of one avatar is about 21 MB (16 avatars: 336 MB)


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


def describe_unrecovered(entries):
    """'name (previous copy beside it as name.old)' or 'name (new file: delete it)' for each file a rollback could not put right."""
    pieces = []
    for target, old in dict(entries).items():
        pieces.append(f"{target.name} (previous copy beside it as {old.name}: rename it back)" if old is not None else f"{target.name} (a new file: delete it)")
    return ", ".join(pieces)


def publish_all(pairs, replace=os.replace, removals=(), warn=None):
    """Puts every `source` at its `target` and takes the `removals` away, all or nothing; returns the names changed.

    Every new file is first copied beside its target (`.new`), then the swaps go one by one, the old file kept beside it (`.old`) until the end;
    a removal is a swap to a `.old` too. When one step fails the ones already done are put back and the error is raised again; what could
    not be put back is named in a RuntimeRefused (its `.old` is the way back by hand; a new file that stays is to be deleted). A `.old` left
    by an earlier failure is never overwritten: the run is refused until it is dealt with. A `.old` that could not be deleted at the end
    (the files are installed: not a failure) is renamed `.vrc2gtav-stale` when it can, and `warn(name, error)` hears of it when it cannot."""
    todo = [(Path(source), Path(target)) for source, target in pairs if not same_bytes(source, target)]
    removing = [Path(target) for target in removals if Path(target).is_file()]
    touched = [target for _source, target in todo] + removing
    for target in touched:
        try:
            beside(target, STALE_SUFFIX).unlink(missing_ok=True)  # the leftover of a cleanup that could not finish earlier (our own name for it)
        except OSError:
            pass
    leftovers = [beside(target, ".old") for target in touched if beside(target, ".old").exists()]
    if leftovers:
        raise RuntimeRefused("runtime_leftover", names=", ".join(str(path) for path in leftovers))
    staged, swapped, finished = [], [], False
    unrecovered = {}
    try:
        for source, target in todo:
            new = beside(target, ".new")
            staged.append((target, new))  # listed before the copy: a copy that stops halfway is cleaned up as well
            shutil.copyfile(source, new)
        for target, new in staged:
            old = None
            if target.is_file():
                old = beside(target, ".old")
                replace(target, old)
            try:
                replace(new, target)
            except BaseException:
                if old is not None:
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
        finished = True
    except BaseException as failure:
        for target, old, removed in reversed(swapped):
            try:
                if old is not None:
                    replace(old, target)
                else:
                    target.unlink()
            except OSError:
                unrecovered[target] = old  # the .old file stays beside the target: it is the way back by hand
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
            for target, old, _removed in swapped:
                if old is None:
                    continue
                try:
                    old.unlink(missing_ok=True)
                except OSError as problem:
                    try:
                        replace(old, beside(target, STALE_SUFFIX))  # out of the way of the next update, which would refuse a .old
                    except OSError:
                        if warn:
                            warn(old.name, problem)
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
        data = Path(outputs[name]).read_bytes()
        if len(data) != words[4 + position]:
            raise RuntimeRefused("runtime_invalid", reason=f"{name} is {len(data)} bytes, the profile file says {words[4 + position]}")
        if zlib.crc32(data) & 0xFFFFFFFF != words[8 + position]:
            raise RuntimeRefused("runtime_invalid", reason=f"{name} does not belong with the profile file (CRC-32)")
        if position == 0 and len(data) != PANEL_BANK_BYTES * len(banks):
            raise RuntimeRefused("runtime_invalid", reason=f"{name} is {len(data)} bytes, the plugin wants {PANEL_BANK_BYTES} for each of the {len(banks)} avatars")
    fur = Path(outputs[FUR_FILE[1]]).read_bytes() if FUR_FILE[1] in outputs else b""
    if len(fur) != words[12] or (fur and zlib.crc32(fur) & 0xFFFFFFFF != words[13]):
        raise RuntimeRefused("runtime_invalid", reason=f"the fur file ({len(fur)} bytes) does not belong with the profile file (it says {words[12]})")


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
        changed = publish_all(self.pairs, replace, self.removals, lambda name, problem: warnings.append((name, problem)))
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
    check_plugins(plugin_dir, require_manifest)
    check_no_leftovers(root)
    (progress or (lambda _fraction, _name: None))(0.0, "generate")
    if scratch_parent is not None:
        Path(scratch_parent).mkdir(parents=True, exist_ok=True)
    scratch = tempfile.TemporaryDirectory(dir=scratch_parent if scratch_parent is not None else (root if root.is_dir() else None), prefix=".runtime_")
    try:
        folder = Path(scratch.name)
        outputs = dict(generate(entries, folder))
        check_generated(outputs, ids)
        filters, chains, views = read_package_texts(entries)
        removals, encodings = [], {"VToonTrace.ini": "latin-1"}
        side = {"VToonTrace.txt": merge_draw_filters(filters, [ped for ped, _folder in entries])}
        installed_chains = root / "GTAVPhysBones.ini"
        installed_text, installed_encoding = read_text_encoding(installed_chains) if installed_chains.is_file() else (None, "utf-8")
        if chains or (installed_text is not None and split_physbones(installed_text)[1] is not None):
            # no chains left keeps the file with the options the user tuned and no chain (a stale chain would move the wrong ped)
            side["GTAVPhysBones.ini"] = merge_physbones(chains, installed_text)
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
                if digest(frozen) != digest(source):
                    raise RuntimeRefused("runtime_plugin_invalid", name=name, reason="it changed while it was being copied")
                pairs.append((frozen, root / name))  # the plugins go last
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
        pairs = []
        for name, text in new_texts.items():
            (Path(scratch_name) / name).write_bytes(encode_like(text, encodings[name]))
            pairs.append((Path(scratch_name) / name, root / name))
        return [name.replace(" (removed)", "") for name in publish_all(pairs, replace, removals, warn)]


def remove_runtime_data(root, replace=os.replace, warn=None):
    """No avatar of the builder is installed any more: the data files go (the user's ini and the plugins stay); returns the names removed."""
    targets = [Path(root) / name for name in (*DATA_FILES.values(), FUR_FILE[1], *OWNED_DATA)]
    return [name.replace(" (removed)", "") for name in publish_all([], replace, targets, warn)]
