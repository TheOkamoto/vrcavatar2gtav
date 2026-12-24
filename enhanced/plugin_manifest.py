"""plugins.json, kept beside the compiled plugins in enhanced/runtime: what the builder checks before it installs them.

The manifest holds the SHA-256 of each plugin and the format of the profile data they were built to read (the numbers of the header of
VToonTrace_profiles.bin). The builder refuses a plugin that is not the file described here, or that reads another data format than the one it
writes: a plugin that does not recognise the data files refuses them and draws no VToon for anybody.

Where the plugins come from is vouched for at BUILD time: build_trace.bat and asi\\build_physbones.bat run `stamp` right after compiling, which
writes <plugin>.build.json beside the plugin (its SHA-256, the data format of that builder, the git tree of every source folder and whatever
was not committed in them). `update` copies the plugins into enhanced/runtime only when each stamp is clean, belongs to the file and names the
sources the checkout has now, so a plugin built from uncommitted changes (a diagnostic probe, say) can never be committed as the release.

    python plugin_manifest.py stamp <plugin>                      (run by the build scripts)
    python plugin_manifest.py update [from-folder] [to-folder]    (run by update_plugins.bat)
    python plugin_manifest.py check [folder]
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

try:
    from . import runtime_sync
except ImportError:  # run as a script
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import runtime_sync

REPO = Path(__file__).resolve().parents[1]
# what the plugins are compiled from: the shaders and the ASI of the VToon, the PhysBones ASI and the shared headers they include
SOURCES = ("enhanced/vtoon", "enhanced/asi", "scripts/vtoon_asi", "scripts/physbones_asi")
STAMP_SUFFIX = ".build.json"


def run_git(*arguments, repo=REPO):
    """The output of a git command. A git that cannot answer is an error, never "nothing changed"."""
    try:
        result = subprocess.run(["git", "-C", str(repo), *arguments], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as problem:
        raise SystemExit(f"git could not be run ({problem}): the sources of the plugins cannot be checked")
    if result.returncode != 0:
        raise SystemExit(f"git {' '.join(arguments[:2])} failed ({result.stderr.strip()[:200]}): the sources of the plugins cannot be checked")
    return result.stdout


def present_sources(repo=REPO):
    return [folder for folder in SOURCES if (Path(repo) / folder).is_dir()]


def data_format():
    return {"magic": runtime_sync.PROFILE_MAGIC, "fields": runtime_sync.PROFILE_FIELDS, "slots": runtime_sync.PROFILE_SLOTS,
            "max_banks": runtime_sync.MAX_AVATARS}


def dirty_sources(repo=REPO):
    """The changes not committed in the folders the plugins are compiled from ([] when there are none)."""
    return run_git("status", "--porcelain", "--", *present_sources(repo), repo=repo).splitlines()


def source_trees(repo=REPO):
    """{folder: git tree id at HEAD}: which commit of the sources a plugin belongs to."""
    return {folder: run_git("rev-parse", f"HEAD:{folder}", repo=repo).strip() for folder in present_sources(repo)}


def stamp_path(plugin):
    plugin = Path(plugin)
    return plugin.with_name(plugin.name + STAMP_SUFFIX)


def stamp(plugin, repo=REPO):
    """Writes the build stamp of a plugin that has just been compiled."""
    plugin = Path(plugin)
    record = {"sha256": runtime_sync.digest(plugin), "size": plugin.stat().st_size, "format": data_format(),
              "trees": source_trees(repo), "dirty": dirty_sources(repo)}
    stamp_path(plugin).write_text(json.dumps(record, indent=2) + "\n", encoding="utf8", newline="\n")
    return record


def read_stamp(plugin):
    path = stamp_path(plugin)
    if not path.is_file():
        raise SystemExit(f"{Path(plugin).name} has no build stamp ({path.name}): build it again with its build script")
    try:
        return json.loads(path.read_text("utf-8-sig"))
    except ValueError as problem:
        raise SystemExit(f"{path.name} is not readable ({problem})")


def vouch(plugin, trees):
    """SystemExit unless the stamp of `plugin` says it was built, from the sources `trees` names, with nothing uncommitted in them."""
    record = read_stamp(plugin)
    name = Path(plugin).name
    if record.get("sha256") != runtime_sync.digest(plugin):
        raise SystemExit(f"{name} is not the file its build stamp describes: build it again")
    if record.get("dirty"):
        raise SystemExit(f"{name} was built from sources with changes that were not committed:\n  " + "\n  ".join(record["dirty"])
                         + "\ncommit them (or take them out), build the plugin again and run this again")
    if record.get("trees") != trees:
        raise SystemExit(f"{name} was built from other sources than the ones this checkout has now: build it again")
    if record.get("format") != data_format():
        raise SystemExit(f"{name} reads another data format than this builder writes ({record.get('format')} against {data_format()}): build it again")
    return record


def update(source, folder, repo=REPO):
    """Copies the plugins the stamps vouch for into `folder` and writes plugins.json there."""
    trees = source_trees(repo)
    if dirty_sources(repo):  # the sources the stamps name must be what is committed now
        raise SystemExit("the plugin sources have changes that are not committed")
    for name in runtime_sync.PLUGINS:
        if not (Path(source) / name).is_file():
            raise SystemExit(f"{name} not found in {source}: build it first")
        vouch(Path(source) / name, trees)
    files = {}
    for name in runtime_sync.PLUGINS:
        shutil.copyfile(Path(source) / name, Path(folder) / name)
        files[name] = {"sha256": runtime_sync.digest(Path(folder) / name), "size": (Path(folder) / name).stat().st_size}
    manifest = {"format": data_format(), "files": files, "sources": trees}
    (Path(folder) / runtime_sync.PLUGIN_MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf8", newline="\n")
    return manifest


def check(folder):
    """RuntimeRefused when the plugins in `folder` are not what its manifest describes (both must be there)."""
    if not (Path(folder) / runtime_sync.PLUGIN_MANIFEST).is_file():
        raise SystemExit(f"{runtime_sync.PLUGIN_MANIFEST} is not in {folder}")
    runtime_sync.check_plugins(folder)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("stamp", "update", "check"))
    parser.add_argument("paths", nargs="*")
    options = parser.parse_args(argv)
    default_to = Path(__file__).with_name("runtime")
    default_from = REPO.parent / "staging" / "enhanced_vtoon"
    if options.command == "stamp":
        record = stamp(options.paths[0])
        print(f"{Path(options.paths[0]).name} stamped" + (f" (NOT clean: {len(record['dirty'])} uncommitted changes in its sources)" if record["dirty"] else ""))
    elif options.command == "update":
        source = Path(options.paths[0]) if options.paths else default_from
        manifest = update(source, Path(options.paths[1]) if len(options.paths) > 1 else default_to)
        print(f"{runtime_sync.PLUGIN_MANIFEST} written: " + ", ".join(f"{name} {entry['sha256'][:12]}" for name, entry in manifest["files"].items()))
    else:
        check(options.paths[0] if options.paths else default_to)
        print("plugins match their manifest")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
