"""Lists the run-time data files of the Enhanced mod in the game folder and, with --apply, removes them after a backup.

    python clean_runtime.py [--apply] [--no-backup] [--lang auto|pt|en|ja]

For a game folder whose avatars were installed by hand (no registry), which `--restore-peds` and `--restore-all` cannot clean because they
never remove data whose owner they cannot show. Only the data files go (the six VToonTrace_*.bin, VToonTrace.txt, GTAVPhysBones.ini and
GTAVView.ini); the plugins, VToonTrace.ini and the archives of the avatars stay. The registry forgets what these files held: the next build
makes them again from the packages of every installed avatar.
"""
import argparse
import sys
from pathlib import Path

if __package__:
    from . import replace_avatar as gen9
    from . import runtime_sync
else:
    import replace_avatar as gen9
    import runtime_sync


def data_files(root):
    """The files of the game folder this tool may remove (the data of the avatars, not the plugins nor the user's ini)."""
    names = (*runtime_sync.DATA_FILES.values(), runtime_sync.FUR_FILE[1], *runtime_sync.OWNED_DATA)
    return [Path(root) / name for name in names if (Path(root) / name).is_file()]


def main(argv):
    gen9.project_i18n.set_active_language(cli_args=argv)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    parser.add_argument("--apply", action="store_true", help="remove the files (without it they are only listed)")
    parser.add_argument("--no-backup", action="store_true", help="do not save the files in backups/enhanced_runtime first")
    parser.add_argument("--lang", choices=("auto", *gen9.project_i18n.SUPPORTED_LANGUAGES))
    options = parser.parse_args(argv)
    if options.no_backup:
        gen9.deploy_safety_helper.disable_backup()
    root = gen9.runtime_root()
    gen9.check_runtime_root()
    files = data_files(root)
    if not files:
        print(gen9.message("clean_nothing", path=root), flush=True)
        return 0
    found = runtime_sync.installed_runtime(root)
    print(gen9.message("clean_listing", path=root, files=", ".join(path.name for path in files),
                       ids=", ".join(map(str, sorted(found["ids"]))) or "-", names=", ".join(sorted(found["models"])) or "-"), flush=True)
    if not options.apply:
        print(gen9.message("clean_need_apply"), flush=True)
        return 0
    gen9.check_game_closed()
    gen9.deploy_safety_helper.begin_operation()
    try:
        gen9.check_room_for_batch([], [], gen9.WORK, files)
        gen9.save_backups([], files)
        runtime_sync.check_no_leftovers(root)
        runtime_sync.remove_runtime_data(root, replace=gen9.replace_with_retry,
                                         warn=lambda name, error: print(gen9.message("runtime_cleanup_warning", name=name, error=error), flush=True))
        entries = gen9.registry_entries()
        for entry in entries.values():
            entry["runtime_id"] = None  # the data is gone: nothing is confirmed any more
        if entries:
            gen9.write_entries({ped: entry for ped, entry in entries.items() if not entry["leaving"]})
    finally:
        gen9.deploy_safety_helper.end_operation()
    print(gen9.message("clean_done", path=root, files=", ".join(path.name for path in files), backups=gen9.runtime_backups_dir()), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
