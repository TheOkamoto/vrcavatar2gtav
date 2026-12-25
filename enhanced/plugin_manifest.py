"""plugins.json, kept beside the compiled plugins in enhanced/runtime: what the builder checks before it installs them.

The manifest holds the SHA-256 of each plugin and the format of the profile data they were built to read (the numbers of the header of
VToonTrace_profiles.bin). The builder refuses a plugin that is not the file described here, or that reads another data format than the one it
writes: a plugin that does not recognise the data files refuses them and draws no VToon for anybody.

Where the plugins come from is vouched for by the BUILD: build_trace.bat and asi\\build_physbones.bat run `begin` before compiling (the git
tree of every source folder, whatever was not committed in them and the variables that change what is compiled are read THEN) and `stamp` once
the plugin is compiled (and its own tests, where its script has them, have passed), which writes <plugin>.build.json beside it (the plugin's
name, SHA-256, the data format of that builder and what `begin` read). `stamp` refuses when the plugin is the very file that was there at
`begin`, when another build of it began meanwhile (the build id the script gives both) or when the sources or the parameters changed in
between. What no tool can see is a source edited and put back between the two: the stamp says what the checkout was at both ends. `update` copies the plugins into enhanced/runtime only when each stamp is complete, names that plugin,
is clean, belongs to the file and names the sources the checkout has now, so a plugin built from uncommitted changes (a diagnostic probe, say)
or with parameters of a particular avatar can never be committed as the release.

    python plugin_manifest.py begin <plugin>                      (run by the build scripts, before compiling)
    python plugin_manifest.py stamp <plugin>                      (run by the build scripts, when the plugin is done)
    python plugin_manifest.py update [from-folder] [to-folder]    (run by update_plugins.bat)
    python plugin_manifest.py check [folder]
"""
import argparse
import contextlib
import hashlib
import json
import os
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
BEGIN_SUFFIX = ".build-begin.json"
# what the build scripts read from the environment: any of them set means the plugin is not the neutral one the repository describes
BAT_OWNED = ("VTOON_PACKAGE", "VTOON_PED_NAME")  # build_trace.bat sets these itself, after `begin`, when they are not set: they never differ for that reason
BUILD_VARIABLES = ("VTOON_PACKAGE", "VTOON_PED_NAME", "VTOON_EXTRA_PED", "VTOON_EXTRA_PED2", "VTOON_EXTRA_PED3", "VTOON_EXTRA_PED4",
                   "VTOON_XFER_DEFS", "CL", "_CL_", "LINK", "_LINK_")  # the options the compiler and the linker themselves take from the environment
# what of the source folders enters a plugin: the code, the scripts that compile it and the generators whose output is compiled in
COMPILED_SUFFIXES = (".cpp", ".hpp", ".h", ".hlsl", ".hlsli", ".bat")
COMPILED_NAMES = ("vtoon_gen9_profiles.py", "neutral_package.py")
# the folders above also hold the test tools: the ASI that switches the model and takes the photos, its build script and its watcher. No plugin is
# made of them, so changing one of them leaves the plugins up to date (before, it forced two rebuilds of 6 MB of binaries for nothing)
TEST_TOOLS = ("enhanced_model_switch.cpp", "build_model_switch.bat", "watch_enhanced.bat")
STAMP_FIELDS = ("name", "sha256", "size", "format", "trees", "dirty", "environment")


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


def begin_path(plugin):
    plugin = Path(plugin)
    return plugin.with_name(plugin.name + BEGIN_SUFFIX)


def build_state(repo=REPO):
    """What a build starts from: the sources (git trees), what is not committed in them, and the variables it was given. A git that cannot
    answer is recorded as such (the build goes on; the update will refuse it)."""
    environment = {name: os.environ[name] for name in BUILD_VARIABLES if os.environ.get(name)}
    try:
        return {"trees": source_trees(repo), "dirty": dirty_sources(repo), "environment": environment}
    except SystemExit as problem:
        return {"trees": None, "dirty": None, "environment": environment, "unverified": str(problem)}


def file_signature(path):
    try:
        status = Path(path).stat()
    except OSError:
        return None
    return {"size": status.st_size, "mtime_ns": status.st_mtime_ns}


def begin(plugin, repo=REPO, build_id=None):
    """Before compiling: reads the state the build starts from and drops the stamp of an earlier build of the plugin (a build that fails
    halfway never keeps the previous one). The file the plugin is now and the build id are kept: `stamp` wants a plugin that was compiled since,
    by this build."""
    stamp_path(plugin).unlink(missing_ok=True)
    state = {**build_state(repo), "build_id": build_id, "previous": file_signature(plugin)}
    begin_path(plugin).write_text(json.dumps(state, indent=2) + "\n", encoding="utf8", newline="\n")
    return state


def stamp(plugin, repo=REPO, build_id=None):
    """When the plugin is compiled (and tested, where its script tests it): writes its build stamp from the state `begin` read, provided the
    plugin was compiled since, by this build, and the sources and the parameters did not change while it was built."""
    plugin = Path(plugin)
    try:
        started = json.loads(begin_path(plugin).read_text("utf-8-sig"))
    except (OSError, ValueError):
        raise SystemExit(f"{plugin.name} was not started with `begin`: its build script must call it before compiling")
    if started.get("build_id") != build_id:
        raise SystemExit(f"another build of {plugin.name} began after this one ({started.get('build_id')} instead of {build_id}): build it again, one at a time")
    now = build_state(repo)
    if any(now.get(field) != started.get(field) for field in ("trees", "dirty", "unverified")):
        raise SystemExit(f"the sources of {plugin.name} changed while it was being built: build it again")
    given = {name: value for name, value in now["environment"].items() if name not in BAT_OWNED}
    if given != {name: value for name, value in started["environment"].items() if name not in BAT_OWNED}:
        raise SystemExit(f"the parameters of the build of {plugin.name} changed while it was being built: build it again")
    if not plugin.is_file():
        raise SystemExit(f"{plugin.name} was not produced: the build did not end")
    if started.get("previous") is not None and file_signature(plugin) == started["previous"]:
        raise SystemExit(f"{plugin.name} is the very file that was there when the build began: it was not compiled, build it")
    kept = {name: value for name, value in started.items() if name not in ("previous", "build_id")}
    record = {"name": plugin.name, "sha256": runtime_sync.digest(plugin), "size": plugin.stat().st_size, "format": data_format(), **kept}
    stamp_path(plugin).write_text(json.dumps(record, indent=2) + "\n", encoding="utf8", newline="\n")
    begin_path(plugin).unlink(missing_ok=True)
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
    """SystemExit unless the stamp of `plugin` is complete and says it is this plugin, built from the sources `trees` names, with nothing
    uncommitted in them and none of the variables that change what is compiled."""
    record = read_stamp(plugin)
    name = Path(plugin).name
    missing = [field for field in STAMP_FIELDS if field not in record]
    if missing or record.get("unverified"):
        raise SystemExit(f"the build stamp of {name} is incomplete ({', '.join(missing) or record.get('unverified')}): build it again")
    if record["name"] != name:
        raise SystemExit(f"the build stamp of {name} is the stamp of {record['name']}")
    if record["sha256"] != runtime_sync.digest(plugin):
        raise SystemExit(f"{name} is not the file its build stamp describes: build it again")
    if record["dirty"] != []:
        raise SystemExit(f"{name} was built from sources with changes that were not committed:\n  " + "\n  ".join(record["dirty"] or ["(it could not be told)"])
                         + "\ncommit them (or take them out), build the plugin again and run this again")
    if record["environment"] != {}:
        raise SystemExit(f"{name} was built with parameters of a particular avatar or a diagnostic ({', '.join(record['environment'])}): build it without them")
    if record["trees"] != trees:
        raise SystemExit(f"{name} was built from other sources than the ones this checkout has now: build it again")
    if record["format"] != data_format():
        raise SystemExit(f"{name} reads another data format than this builder writes ({record['format']} against {data_format()}): build it again")
    return record


def update(source, folder, repo=REPO):
    """Copies the plugins the stamps vouch for into `folder` and writes plugins.json there. Not while a build of the plugins runs in `source` (the lock the
    build scripts take): the plugin being compiled is not the one the stamp describes."""
    lock = Path(source) / ".build.lock"
    try:
        lock.mkdir()
    except FileExistsError:
        raise SystemExit(f"a build of the plugins is running in {source}. If none is, delete the folder {lock} and run this again.")
    except OSError:
        lock = None  # a folder that cannot hold a lock (it is read-only): there is no build writing there either
    try:
        return update_locked(source, folder, repo)
    finally:
        if lock is not None:
            with contextlib.suppress(OSError):
                lock.rmdir()


def update_locked(source, folder, repo=REPO):
    trees = source_trees(repo)
    if dirty_sources(repo):  # the sources the stamps name must be what is committed now
        raise SystemExit("the plugin sources have changes that are not committed")
    for name in runtime_sync.PLUGINS:
        if not (Path(source) / name).is_file():
            raise SystemExit(f"{name} not found in {source}: build it first")
        vouch(Path(source) / name, trees)
    files, copies = {}, {}
    for name in runtime_sync.PLUGINS:
        record = vouch(Path(source) / name, trees)
        data = (Path(source) / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != record["sha256"]:  # what is copied is what the stamp describes, whatever happens to the source meanwhile
            raise SystemExit(f"{name} changed while it was being copied: build it again")
        copies[name] = data
        files[name] = {"sha256": record["sha256"], "size": len(data)}
    manifest = {"format": data_format(), "files": files, "sources": trees}
    contents = {**copies, runtime_sync.PLUGIN_MANIFEST: (json.dumps(manifest, indent=2) + "\n").encode("utf8")}
    folder = Path(folder)
    leftovers = [folder / (name + suffix) for name in contents for suffix in (".new", ".old") if (folder / (name + suffix)).exists()]
    if leftovers:
        raise SystemExit("an earlier update left " + ", ".join(path.name for path in leftovers) + f" in {folder}: look at them and delete them first")
    done = []
    try:
        for name, data in contents.items():  # all of them are good: written aside, then swapped in with a way back, the manifest last
            (folder / (name + ".new")).write_bytes(data)  # inside the try: a disk that fills on the second leaves no orphan the next update would refuse
        for name in contents:
            target = folder / name
            if target.exists():
                os.replace(target, folder / (name + ".old"))
            os.replace(folder / (name + ".new"), target)
            done.append(name)
    except BaseException:
        for name in contents:  # what was swapped goes back (the plugins and the manifest are one set: a mixed folder is refused by the builder)
            target, old = folder / name, folder / (name + ".old")
            with contextlib.suppress(OSError):  # one that cannot go back does not stop the others: it is left as it is, with its .old beside it
                if old.exists():
                    os.replace(old, target)
                elif name in done:
                    target.unlink(missing_ok=True)
            with contextlib.suppress(OSError):
                (folder / (name + ".new")).unlink(missing_ok=True)
        raise
    for name in contents:
        (folder / (name + ".old")).unlink(missing_ok=True)
    return manifest


def enters_plugin(path):
    name = path.rsplit("/", 1)[-1]
    if name in TEST_TOOLS:
        return False
    return name in COMPILED_NAMES or (name.endswith(COMPILED_SUFFIXES) and "_test." not in name and "_test_" not in name)


def stale_sources(folder, repo=REPO):
    """The files that enter the plugins and were committed after the ones in `folder` were built ([] when the plugins are up to date). A
    source tree this checkout does not have (a shallow clone, another history) is named whole. SystemExit when git cannot answer."""
    try:
        recorded = json.loads((Path(folder) / runtime_sync.PLUGIN_MANIFEST).read_text("utf-8-sig"))["sources"]
    except (OSError, ValueError, KeyError, TypeError) as problem:
        raise SystemExit(f"{runtime_sync.PLUGIN_MANIFEST} does not say what the plugins were built from ({problem})")
    changed = []
    for source, tree in source_trees(repo).items():
        built = recorded.get(source)
        if built == tree:
            continue
        try:
            names = run_git("diff", "--name-only", str(built), tree, repo=repo).splitlines()
        except SystemExit:
            changed.append(source)
            continue
        changed += [f"{source}/{name}" for name in names if enters_plugin(name)]
    return changed


def check(folder):
    """RuntimeRefused when the plugins in `folder` are not what its manifest describes (both must be there)."""
    if not (Path(folder) / runtime_sync.PLUGIN_MANIFEST).is_file():
        raise SystemExit(f"{runtime_sync.PLUGIN_MANIFEST} is not in {folder}")
    runtime_sync.check_plugins(folder)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("begin", "stamp", "update", "check"))
    parser.add_argument("paths", nargs="*")
    parser.add_argument("--id", default=None, help="the id of this build, the same for `begin` and `stamp` (the build scripts make one)")
    options = parser.parse_args(argv)
    if options.command in ("begin", "stamp") and not options.id:
        parser.error(f"`{options.command}` needs --id (the build scripts give begin and stamp the same one)")
    default_to = Path(__file__).with_name("runtime")
    default_from = REPO.parent / "staging" / "enhanced_vtoon"
    if options.command == "begin":
        state = begin(options.paths[0], build_id=options.id)
        print(f"{Path(options.paths[0]).name}: build started" + (f" (NOT clean: {len(state['dirty'])} uncommitted changes in its sources)" if state.get("dirty") else ""))
    elif options.command == "stamp":
        record = stamp(options.paths[0], build_id=options.id)
        print(f"{Path(options.paths[0]).name} stamped" + (f" (NOT clean: {len(record['dirty'])} uncommitted changes in its sources)" if record["dirty"] else ""))
    elif options.command == "update":
        source = Path(options.paths[0]) if options.paths else default_from
        manifest = update(source, Path(options.paths[1]) if len(options.paths) > 1 else default_to)
        print(f"{runtime_sync.PLUGIN_MANIFEST} written: " + ", ".join(f"{name} {entry['sha256'][:12]}" for name, entry in manifest["files"].items()))
    else:
        check(options.paths[0] if options.paths else default_to)
        print("plugins match their manifest")
        stale = stale_sources(options.paths[0] if options.paths else default_to)
        if stale:
            print("but they are older than their sources (build both and run update_plugins.bat):\n  " + "\n  ".join(stale))
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
