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
   files that do not belong together and then draws no VToon for anybody, so a failure in the middle puts the old files back.
"""
import configparser
import hashlib
import importlib.util
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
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


def is_usable(folder):
    """The package has what the sync needs from it: the manifest, the package folder and a draw filter."""
    folder = Path(folder)
    return ((folder / "3_textures_gtav" / "atlas_manifest.json").is_file() and (folder / "5_rpf_package").is_dir()
            and (folder / "5_rpf_package" / "VToonTrace.txt").is_file())


def package_fingerprint(folder):
    """What an avatar is made of for the run-time data: the profile ini and masks, the manifest, the draw filter, chains and view.
    Recorded when the avatar is installed; a package that no longer matches is not the one that is installed."""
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

def installed_runtime(root):
    """The avatars the installed data speaks of: {"ids": char ids of the profile banks, "models": peds named by the chains, "unreadable": bool}."""
    root = Path(root)
    ids, models, unreadable = set(), set(), False
    profiles = root / "VToonTrace_profiles.bin"
    if profiles.is_file():
        try:
            head = profiles.read_bytes()[:64 + 4 * MAX_AVATARS]
            banks = struct.unpack_from("<I", head, 4)[0]
            if not 1 <= banks <= MAX_AVATARS:
                raise ValueError(banks)
            ids = set(struct.unpack_from(f"<{banks}I", head, 64))
        except (struct.error, ValueError):
            unreadable = True
    physbones = root / "GTAVPhysBones.ini"
    if physbones.is_file():
        text = physbones.read_text("utf-8-sig", errors="replace")
        for found in re.finditer(r"(?m)^[ \t]*(?:target_ped_model|model)[ \t]*=[ \t]*(.+?)[ \t]*$", text):
            models.update(name.strip() for name in found.group(1).split(",") if name.strip() and name.strip().lower() != "all")
    return {"ids": ids, "models": models, "unreadable": unreadable}


def check_covered(root, names, ids=None, dropping=()):
    """Refuses a build whose data would leave out an avatar the installed data still speaks of (it would lose its VToon and chains).

    `names` are the peds the new data will hold; `ids` (optional) their character ids, used when the installed data names no models.
    `dropping` are avatars that are leaving on purpose (they were just restored): the data may stop speaking of them."""
    installed = installed_runtime(root)
    if installed["unreadable"]:
        raise RuntimeRefused("runtime_invalid", reason=f"{Path(root) / 'VToonTrace_profiles.bin'} is not a profile file this builder can read")
    unknown = sorted(installed["models"] - set(names) - set(dropping))
    if not installed["models"] and ids is not None and not dropping:
        unknown = [f"char id {char_id}" for char_id in sorted(installed["ids"] - set(ids.values()))]
    if unknown:
        raise RuntimeRefused("runtime_unknown_installed", names=", ".join(unknown), path=Path(root))


# ---- merges ---------------------------------------------------------------------------------------------------------------------------------

def merge_draw_filters(texts):
    """The draw filter of the avatars together: every triangle count, the trace mode, every geometry (`count stride bytes`).

    The plugin keeps 64 numbers and 256 geometries: more than that is refused here (it would read a number as the trace mode and draw no VToon)."""
    counts, geometries, mode = set(), set(), ""
    for text in texts:
        for line in text.splitlines():
            token = line.strip()
            if re.fullmatch(r"\d+", token):
                counts.add(int(token))
            elif re.fullmatch(r"\d+\s+\d+\s+\d+", token):
                geometries.add(token)
            elif token and not mode:
                mode = token
    if not mode:
        raise RuntimeRefused("runtime_invalid", reason="no draw filter has a trace mode line (vtoon-forward)")
    if len(counts) > MAX_COUNTS:
        raise RuntimeRefused("runtime_invalid", reason=f"the draw filters together have {len(counts)} distinct index counts (the plugin takes {MAX_COUNTS})")
    if len(geometries) > MAX_GEOMETRIES:
        raise RuntimeRefused("runtime_invalid", reason=f"the draw filters together have {len(geometries)} geometries (the plugin takes {MAX_GEOMETRIES})")
    lines = [str(count) for count in sorted(counts)] + [mode] + sorted(geometries)
    return "\n".join(lines) + "\n"


KINDS = ("Chain", "Blink", "Mouth", "Constraint")
COUNT_KEYS = {"Chain": "chain_count", "Blink": "blink_count", "Mouth": "mouth_count", "Constraint": "constraint_count"}


def split_physbones(text):
    """(header, [General] section, {kind: [sections]}) of a GTAVPhysBones.ini."""
    parts = re.split(r"(?m)^(?=\[)", text.replace("\r\n", "\n"))
    body, general = {kind: [] for kind in KINDS}, None
    for part in parts[1:]:
        name = re.match(r"\[([^\]]+)\]", part).group(1)
        if name == "General":
            general = general or part
            continue
        kind = re.sub(r"_\d+$", "", name)
        if kind in body:
            body[kind].append(part.rstrip("\n") + "\n")
    return parts[0], general, body


def section_model(section):
    found = re.search(r"(?m)^[ \t]*model[ \t]*=[ \t]*(\S+)", section)
    return found.group(1) if found else None


def join_physbones(header, general, models, body):
    """A GTAVPhysBones.ini of the sections of `body`, renumbered; the counts and the list of peds follow what is in it."""
    if general is None:
        raise RuntimeRefused("runtime_invalid", reason="no [General] section in any GTAVPhysBones.ini")
    general = general.rstrip("\n") + "\n"
    general = re.sub(r"(?m)^target_ped_model[ \t]*=.*$", "target_ped_model = " + ",".join(models), general)
    for kind, key in COUNT_KEYS.items():
        if re.search(rf"(?m)^{key}[ \t]*=", general):
            general = re.sub(rf"(?m)^{key}[ \t]*=.*$", f"{key} = {len(body[kind])}", general)
        else:
            general = general.rstrip("\n") + f"\n{key} = {len(body[kind])}\n"
    out = header.rstrip("\n") + "\n\n" + general.rstrip("\n") + "\n\n"
    for kind in KINDS:
        for index, part in enumerate(body[kind]):
            out += re.sub(r"^\[[^\]]+\]", f"[{kind}_{index}]", part).rstrip("\n") + "\n\n"
    return out


def merge_physbones(texts, installed=None):
    """The chains, blinks, mouths and constraints of every avatar in one file, renumbered; `target_ped_model` lists the peds.

    The options of the [General] section the user may have tuned (collisions, velocity, debug...) come from the file that is installed;
    only the list of peds and the counts follow the new content."""
    models, general, header = [], None, ""
    body = {kind: [] for kind in KINDS}
    for text in texts:
        part_header, part_general, part_body = split_physbones(text)
        header = header or part_header
        if part_general is not None:
            general = general or part_general
            found = re.search(r"(?m)^target_ped_model[ \t]*=[ \t]*(\S+)", part_general)
            if found:
                models.extend(name for name in found.group(1).split(",") if name and name not in models)
        for kind in KINDS:
            body[kind].extend(part_body[kind])
    if installed:
        _installed_header, installed_general, _installed_body = split_physbones(installed)
        general = installed_general or general
    return join_physbones(header, general, models, body)


def strip_physbones(text, peds):
    """The same file without the sections of `peds` (the avatars that were restored)."""
    header, general, body = split_physbones(text)
    kept = {kind: [part for part in parts if section_model(part) not in peds] for kind, parts in body.items()}
    models = []
    found = re.search(r"(?m)^target_ped_model[ \t]*=[ \t]*(\S+)", general or "")
    if found:
        models = [name for name in found.group(1).split(",") if name and name not in peds]
    return join_physbones(header, general, models, kept)


def split_view(text):
    """[(ped, section text)] of a GTAVView.ini."""
    return [(re.match(r"\[([^\]]+)\]", part).group(1), part.rstrip("\n") + "\n")
            for part in re.split(r"(?m)^(?=\[)", text.replace("\r\n", "\n"))[1:]]


def merge_view(texts):
    """One [ped] section per avatar (the later package wins); None when no package has a point of view."""
    sections = {}
    for text in texts:
        for ped, part in split_view(text):
            sections[ped] = part
    return "\n".join(sections.values()) if sections else None


def strip_view(text, peds):
    kept = [part for ped, part in split_view(text) if ped not in peds]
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

def read_package_texts(entries):
    """(draw filters, chains, views) of the packages of `entries`, as text."""
    filters, chains, views = [], [], []
    for _ped, folder in entries:
        package = Path(folder) / "5_rpf_package"
        filters.append((package / "VToonTrace.txt").read_text("utf-8-sig"))
        if (package / "GTAVPhysBones.ini").is_file():
            chains.append((package / "GTAVPhysBones.ini").read_text("utf-8-sig"))
        if (package / "GTAVView.ini").is_file():
            views.append((package / "GTAVView.ini").read_text("utf-8-sig"))
    return filters, chains, views


def validate(root, entries, ids_of=entry_char_ids, dropping=()):
    """Refuses, before anything is written, what the run-time data cannot represent. `entries` is [(ped, folder)] of EVERY avatar that is
    installed (or will be) and must have a usable package; raises RuntimeRefused with the reason."""
    if not 1 <= len(entries) <= MAX_AVATARS:
        raise RuntimeRefused("runtime_invalid", reason=f"{len(entries)} avatars (the data files hold 1 to {MAX_AVATARS})")
    ids = ids_of(entries)
    check_covered(root, [ped for ped, _folder in entries], ids, dropping)
    filters, chains, _views = read_package_texts(entries)
    merge_draw_filters(filters)
    if chains:
        merge_physbones(chains)
    return ids


# ---- generation and publication ---------------------------------------------------------------------------------------------------------------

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


def publish_all(pairs, replace=os.replace):
    """Puts every `source` at its `target`, all or nothing; returns the names changed. `pairs` is in the order of the swaps.

    Every new file is first copied beside its target (`.new`), then the swaps go one by one, the old file kept beside it (`.old`) until the end.
    When one swap fails the ones already done are put back and the error is raised again."""
    todo = [(Path(source), Path(target)) for source, target in pairs if not same_bytes(source, target)]
    staged, swapped, finished = [], [], False
    try:
        for source, target in todo:
            new = target.with_name(target.name + ".new")
            shutil.copyfile(source, new)
            staged.append((target, new))
        for target, new in staged:
            old = None
            if target.is_file():
                old = target.with_name(target.name + ".old")
                replace(target, old)
            try:
                replace(new, target)
            except BaseException:
                if old is not None:
                    replace(old, target)
                raise
            swapped.append((target, old))
        finished = True
    except BaseException:
        for target, old in reversed(swapped):
            try:
                if old is not None:
                    replace(old, target)
                else:
                    target.unlink()
            except OSError:
                pass  # the .old file stays beside the target: it is the way back by hand
        raise
    finally:
        for _target, new in staged:
            new.unlink(missing_ok=True)
        if finished:
            for _target, old in swapped:
                if old is not None:
                    old.unlink(missing_ok=True)
    return [target.name for target, _old in swapped]


def sync_runtime(root, entries, plugin_dir, generate=generate_data, replace=os.replace, ids_of=entry_char_ids, dropping=(), progress=None):
    """Updates the run-time files of `root`; `entries` is [(ped name, avatar folder)] of every installed avatar.

    Returns {"changed": [names], "missing_plugins": [names]}. Raises RuntimeRefused before generating anything when the data cannot
    represent the avatars, and leaves the files as they were when the generation or a swap fails.

    `progress(fraction, step)` is told where the work is: "generate" (the data files are being built, the long part), "publish" (the swaps)."""
    step = progress or (lambda _fraction, _name: None)
    root = Path(root)
    validate(root, entries, ids_of, dropping)
    root.mkdir(parents=True, exist_ok=True)
    step(0.0, "generate")
    with tempfile.TemporaryDirectory(dir=root, prefix=".runtime_") as scratch_name:
        scratch = Path(scratch_name)
        outputs = dict(generate(entries, scratch))
        step(0.8, "publish")
        filters, chains, views = read_package_texts(entries)
        installed_chains = root / "GTAVPhysBones.ini"
        side = {"VToonTrace.txt": merge_draw_filters(filters)}
        if chains:
            side["GTAVPhysBones.ini"] = merge_physbones(
                chains, installed_chains.read_text("utf-8-sig", errors="replace") if installed_chains.is_file() else None)
        view = merge_view(views)
        if view is not None:
            side["GTAVView.ini"] = view
        current = root / "VToonTrace.ini"
        before = current.read_bytes().decode("latin-1") if current.is_file() else None
        merged = merge_ini_defaults(before, DEFAULTS_INI.read_text("utf-8"))
        if merged != before:  # nothing to add: the file the user has stays byte for byte as it is
            side["VToonTrace.ini"] = merged
        for name, text in side.items():
            path = scratch / name
            path.write_bytes(text.encode("latin-1" if name == "VToonTrace.ini" else "utf-8"))
            outputs[name] = path
        order = [name for name in DATA_FILES.values() if name != "VToonTrace_profiles.bin"]
        order += [FUR_FILE[1], "VToonTrace_profiles.bin", *side]  # the file that describes the data goes after the data it describes
        pairs = [(outputs[name], root / name) for name in order if name in outputs]
        missing_plugins = []
        for name in PLUGINS:
            source = Path(plugin_dir) / name
            if source.is_file():
                pairs.append((source, root / name))  # the plugins go last
            elif not (root / name).is_file():
                missing_plugins.append(name)
        changed = publish_all(pairs, replace)
    if FUR_FILE[1] not in outputs and (root / FUR_FILE[1]).is_file():
        (root / FUR_FILE[1]).unlink()  # a stale file of an earlier build would not match the profile header
        changed.append(FUR_FILE[1] + " (removed)")
    return {"changed": changed, "missing_plugins": missing_plugins}


# ---- when an avatar is restored ---------------------------------------------------------------------------------------------------------------

def strip_peds(root, peds):
    """Takes the chains and the point of view of `peds` out of the installed files; returns the names changed."""
    root, changed = Path(root), []
    for name, strip in (("GTAVPhysBones.ini", strip_physbones), ("GTAVView.ini", strip_view)):
        path = root / name
        if not path.is_file():
            continue
        text = path.read_text("utf-8-sig", errors="replace")
        new = strip(text, set(peds))
        if new == text:
            continue
        if new is None:
            path.unlink()
        else:
            path.write_text(new, encoding="utf-8", newline="\n")
        changed.append(name)
    return changed


def remove_runtime_data(root):
    """No avatar of the builder is installed any more: the data files go (the user's ini and the plugins stay); returns the names removed."""
    removed = []
    for name in (*DATA_FILES.values(), FUR_FILE[1], *OWNED_DATA):
        path = Path(root) / name
        if path.is_file():
            path.unlink()
            removed.append(name)
    return removed
