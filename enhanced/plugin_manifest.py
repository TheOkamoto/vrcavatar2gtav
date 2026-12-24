"""plugins.json, kept beside the compiled plugins in enhanced/runtime: what the builder checks before it installs them.

The manifest holds the SHA-256 of each plugin and the format of the profile data they were built to read (the numbers of the header of
VToonTrace_profiles.bin). The builder refuses a plugin that is not the file described here, or that reads another data format than the one it
writes: a plugin that does not recognise the data files refuses them and draws no VToon for anybody.

    python plugin_manifest.py write [folder] [--allow-dirty]    (run by update_plugins.bat after the plugins are copied)
    python plugin_manifest.py check [folder]
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

try:
    from . import runtime_sync
except ImportError:  # run as a script
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import runtime_sync

REPO = Path(__file__).resolve().parents[1]
SOURCES = ("enhanced/vtoon", "enhanced/asi")  # what the plugins are compiled from


def data_format():
    return {"magic": runtime_sync.PROFILE_MAGIC, "fields": runtime_sync.PROFILE_FIELDS, "slots": runtime_sync.PROFILE_SLOTS,
            "max_banks": runtime_sync.MAX_AVATARS}


def dirty_sources(repo=REPO):
    """The changes not committed in the folders the plugins are compiled from ([] when there are none, or git cannot tell)."""
    try:
        result = subprocess.run(["git", "-C", str(repo), "status", "--porcelain", "--", *SOURCES], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return []
    return result.stdout.splitlines() if result.returncode == 0 else []


def source_trees(repo=REPO):
    """{folder: git tree id at HEAD}: which commit of the sources the plugins belong to."""
    trees = {}
    for folder in SOURCES:
        try:
            result = subprocess.run(["git", "-C", str(repo), "rev-parse", f"HEAD:{folder}"], capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            continue
        if result.returncode == 0:
            trees[folder] = result.stdout.strip()
    return trees


def build(folder):
    files = {}
    for name in runtime_sync.PLUGINS:
        path = Path(folder) / name
        if not path.is_file():
            raise FileNotFoundError(f"{name} is not in {folder}")
        files[name] = {"sha256": runtime_sync.digest(path), "size": path.stat().st_size}
    return {"format": data_format(), "files": files, "sources": source_trees()}


def write(folder, allow_dirty=False):
    dirty = [] if allow_dirty else dirty_sources()
    if dirty:
        raise SystemExit("the plugin sources have changes that are not committed (the plugins must come from a commit):\n  " + "\n  ".join(dirty))
    manifest = build(folder)
    (Path(folder) / runtime_sync.PLUGIN_MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf8", newline="\n")
    return manifest


def check(folder):
    """RuntimeRefused when the plugins in `folder` are not what its manifest describes."""
    runtime_sync.check_plugins(folder)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("write", "check"))
    parser.add_argument("folder", nargs="?", default=str(Path(__file__).with_name("runtime")))
    parser.add_argument("--allow-dirty", action="store_true")
    options = parser.parse_args(argv)
    if options.command == "write":
        manifest = write(options.folder, options.allow_dirty)
        print(f"{runtime_sync.PLUGIN_MANIFEST} written: " + ", ".join(f"{name} {entry['sha256'][:12]}" for name, entry in manifest["files"].items()))
    else:
        check(options.folder)
        print("plugins match their manifest")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
