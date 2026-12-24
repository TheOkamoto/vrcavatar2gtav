"""Run-time files of the Enhanced mod: the data the plugins read from the game folder, brought up to date after the archives are installed.

The Legacy deploy does this in `sync_gtav_runtime_mods` (plugins, ini files that are never overwritten, profiles). The Enhanced version has
the same rules with its own files:
- the six `VToonTrace_*.bin` data files, rebuilt from the package of EVERY installed avatar (the data of all avatars lives in the same files);
- `VToonTrace.txt` (draw filter) and `GTAVPhysBones.ini` (chains), each the union of the packages;
- `VToonTrace.ini`: the defaults it lacks are added, a value the user set is never touched;
- `VToonTrace.asi` and `GTAVPhysBones.asi`: copied when they differ (compiled by `vtoon/build_trace.bat`, not built here).
Everything is produced in a scratch folder first and published at the end, so a failed run leaves the game folder as it was.
"""
import hashlib
import os
import re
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
SIDE_FILES = ("VToonTrace.txt", "VToonTrace.ini", "GTAVPhysBones.ini")
PLUGINS = ("VToonTrace.asi", "GTAVPhysBones.asi")
MAX_AVATARS = 16  # banks of the profile data (vtoon_gen9_profiles.MAX_PROFILE_BANKS)


def installed_names():
    """Every name of the game folder this module writes (the plugins excepted: they are copies of compiled files)."""
    return [*DATA_FILES.values(), FUR_FILE[1], *SIDE_FILES]


def runtime_files(root):
    """The run-time files that exist now in `root`: they are saved before they are replaced."""
    return [Path(root) / name for name in installed_names() if (Path(root) / name).is_file()]


PROTAGONISTS = ("player_zero", "player_one", "player_two")  # Michael, Franklin, Trevor


def avatar_order(ped):
    """The protagonists in the game's order, then the story peds by name: the same order on every run."""
    return (PROTAGONISTS.index(ped) if ped in PROTAGONISTS else len(PROTAGONISTS), ped)


def merge_draw_filters(texts):
    """The draw filter of the avatars together: every triangle count, the trace mode, every geometry (`count stride bytes`)."""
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
    lines = [str(count) for count in sorted(counts)] + ([mode] if mode else []) + sorted(geometries)
    return "\n".join(lines) + "\n"


def merge_physbones(texts):
    """The chains, blinks, mouths and constraints of every avatar in one file, renumbered; `target_ped_model` lists the peds."""
    kinds = ("Chain", "Blink", "Mouth", "Constraint")
    body = {kind: [] for kind in kinds}
    models, general, header = [], None, ""
    for text in texts:
        parts = re.split(r"(?m)^(?=\[)", text.replace("\r\n", "\n"))
        header = header or parts[0]
        for part in parts[1:]:
            name = re.match(r"\[([^\]]+)\]", part).group(1)
            if name == "General":
                general = general or part
                found = re.search(r"(?m)^target_ped_model\s*=\s*(\S+)", part)
                if found:
                    models.append(found.group(1))
                continue
            kind = re.sub(r"_\d+$", "", name)
            if kind in body:
                body[kind].append(part.rstrip("\n") + "\n")
    if general is None:
        raise ValueError("no [General] section in any GTAVPhysBones.ini")
    general = re.sub(r"(?m)^target_ped_model\s*=.*$", "target_ped_model = " + ",".join(models), general)
    for kind, key in (("Chain", "chain_count"), ("Blink", "blink_count"), ("Mouth", "mouth_count"), ("Constraint", "constraint_count")):
        general = re.sub(rf"(?m)^{key}\s*=.*$", f"{key} = {len(body[kind])}", general)
    out = header.rstrip("\n") + "\n\n" + general.rstrip("\n") + "\n\n"
    for kind in kinds:
        for index, part in enumerate(body[kind]):
            out += re.sub(r"^\[[^\]]+\]", f"[{kind}_{index}]", part).rstrip("\n") + "\n\n"
    return out


def merge_ini_defaults(existing, defaults):
    """`existing` plus the [Global] keys of `defaults` it does not have. A value already there is never changed."""
    if existing is None:
        return defaults
    missing = []
    for line in defaults.splitlines():
        found = re.match(r"\s*([A-Za-z0-9_]+)\s*=", line)
        if found and not re.search(rf"(?mi)^\s*{re.escape(found.group(1))}\s*=", existing):
            missing.append(line.strip())
    if not missing:
        return existing
    if re.search(r"(?m)^\[Global\]\s*$", existing):
        return re.sub(r"(?m)^\[Global\]\s*$", lambda match: match.group(0) + "\n" + "\n".join(missing), existing, count=1)
    return existing.rstrip("\n") + "\n\n[Global]\n" + "\n".join(missing) + "\n"


def generate_data(entries, scratch, python=None):
    """Runs the profile generator over every avatar; returns {game file name: path of the new file in `scratch`}."""
    if not 0 < len(entries) <= MAX_AVATARS:
        raise ValueError(f"1 to {MAX_AVATARS} avatars, got {len(entries)}")
    scratch = Path(scratch)
    command = [python or sys.executable, "-X", "utf8", str(PROFILES_SCRIPT), str(entries[0][1]), str(scratch / "vtoon_lit.hlsl"),
               "--ped-name", entries[0][0]]
    for ped, folder in entries[1:]:
        command += ["--extra-ped", f"{folder}::{ped}"]
    subprocess.run(command, check=True)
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


def publish_file(source, target):
    """Put `source` at `target` through a temporary name; returns False when the target already holds the same bytes."""
    source, target = Path(source), Path(target)
    if target.is_file() and target.stat().st_size == source.stat().st_size and digest(target) == digest(source):
        return False
    temporary = target.with_name(target.name + ".new")
    temporary.write_bytes(source.read_bytes())
    os.replace(temporary, target)
    return True


def copy_plugin(name, plugin_dir, root):
    """Copies a compiled plugin when it differs; returns 'copied', 'same' or 'missing' (no source and nothing installed)."""
    source, target = Path(plugin_dir) / name, Path(root) / name
    if not source.is_file():
        return "same" if target.is_file() else "missing"
    return "copied" if publish_file(source, target) else "same"


def sync_plugins(root, plugin_dir):
    """Copies the compiled plugins that differ; returns {"changed": [names], "missing_plugins": [names]}."""
    changed, missing_plugins = [], []
    for name in PLUGINS:
        result = copy_plugin(name, plugin_dir, root)
        if result == "copied":
            changed.append(name)
        elif result == "missing":
            missing_plugins.append(name)
    return {"changed": changed, "missing_plugins": missing_plugins}


def sync_runtime(root, entries, plugin_dir, generate=generate_data):
    """Updates the run-time files of `root`; `entries` is [(ped name, avatar folder)] of every installed avatar.

    Returns {"changed": [names], "missing_plugins": [names]}. Nothing is written when the data cannot be generated."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    changed = []
    with tempfile.TemporaryDirectory(dir=root, prefix=".runtime_") as scratch_name:
        scratch = Path(scratch_name)
        outputs = dict(generate(entries, scratch))
        packages = [Path(folder) / "5_rpf_package" for _ped, folder in entries]
        filters = [(package / "VToonTrace.txt").read_text("utf-8-sig") for package in packages if (package / "VToonTrace.txt").is_file()]
        chains = [(package / "GTAVPhysBones.ini").read_text("utf-8-sig") for package in packages if (package / "GTAVPhysBones.ini").is_file()]
        side = {}
        if filters:
            side["VToonTrace.txt"] = merge_draw_filters(filters)
        if chains:
            side["GTAVPhysBones.ini"] = merge_physbones(chains)
        current = root / "VToonTrace.ini"
        before = current.read_text("utf-8-sig") if current.is_file() else None
        merged = merge_ini_defaults(before, DEFAULTS_INI.read_text("utf-8"))
        if merged != before:  # nothing to add: the file the user has stays byte for byte as it is
            side["VToonTrace.ini"] = merged
        for name, text in side.items():
            path = scratch / name
            path.write_text(text, encoding="ascii" if name == "VToonTrace.txt" else "utf-8", newline="\n")
            outputs[name] = path
        for name, path in outputs.items():
            if publish_file(path, root / name):
                changed.append(name)
        if FUR_FILE[1] not in outputs and (root / FUR_FILE[1]).is_file():
            (root / FUR_FILE[1]).unlink()  # a stale file of an earlier build would not match the profile header
            changed.append(FUR_FILE[1] + " (removed)")
    plugins = sync_plugins(root, plugin_dir)
    return {"changed": changed + plugins["changed"], "missing_plugins": plugins["missing_plugins"]}
