"""Lists the run-time data files of the Enhanced mod in the game folder and, with --apply, removes them after a backup.

    python clean_runtime.py [--apply] [--no-backup] [--lang auto|pt|en|ja]

For a game folder whose avatars were installed by hand (no registry), which `--restore-peds` and `--restore-all` cannot clean because they
never remove data whose owner they cannot show. Only the data files go (the six VToonTrace_*.bin, VToonTrace.txt, GTAVPhysBones.ini and
GTAVView.ini); the plugins, VToonTrace.ini and the archives of the avatars stay. The registry forgets what these files held: the next build
makes them again from the packages of the avatars it builds and of the installed ones.
"""
import argparse
import os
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


def reconcile_registry(entries):
    """The registry after the data are gone: no bank is held (runtime_id 0), and the avatars that were only waiting for their cleanup go (the
    ones the builder itself counts as restored: an avatar marked so whose archive was put back by hand is installed, and stays)."""
    away = gen9.restored(entries)
    return {ped: {**entry, "runtime_id": 0, "earlier_ids": [], "leaving": False, "restored_with": None, "restored_packs": {}}
            for ped, entry in entries.items() if ped not in away}


def main(argv):
    gen9.project_i18n.set_active_language(cli_args=argv)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    parser.add_argument("--apply", action="store_true", help="remove the files (without it they are only listed)")
    parser.add_argument("--no-backup", action="store_true", help="do not save the files in backups/enhanced_runtime first")
    parser.add_argument("--lang", choices=("auto", *gen9.project_i18n.SUPPORTED_LANGUAGES))
    options = parser.parse_args(argv)
    previous = os.environ.get("VRC2GTAV_NO_BACKUP")
    try:
        if options.no_backup and options.apply:
            gen9.deploy_safety_helper.disable_backup()  # for this removal only: the variable is put back below
        return run(options)
    except SystemExit:
        raise
    except (runtime_sync.RuntimeRefused, gen9.deploy_safety_helper.BackupSpaceError, OSError, ValueError) as failure:
        print(gen9.message(failure.key, **failure.values) if isinstance(failure, runtime_sync.RuntimeRefused) else str(failure), flush=True)
        return 1
    finally:
        if previous is None:
            os.environ.pop("VRC2GTAV_NO_BACKUP", None)
        else:
            os.environ["VRC2GTAV_NO_BACKUP"] = previous


def run(options):
    gen9.check_runtime_root()
    if not options.apply:
        return clean(options)
    gen9.check_game_closed()
    with gen9.operation():  # everything is read under the lock: what is listed, saved, removed and written back is one state
        return clean(options)


def clean(options):
    root = gen9.runtime_root()
    entries = gen9.registry_entries()  # read (and judged) first: a registry that cannot be trusted stops everything before a file is touched
    files = data_files(root)
    listed = {path: gen9.file_identity(path) for path in files}  # what was listed is what is saved and what is removed
    leftovers = runtime_sync.find_leftovers(root)
    if files:
        found = runtime_sync.installed_runtime(root)
        print(gen9.message("clean_listing", path=root, files=", ".join(path.name for path in files),
                           ids=", ".join(map(str, sorted(found["ids"]))) or "-", names=", ".join(sorted(found["models"])) or "-"), flush=True)
    if leftovers:  # also when no data file is left: a removal that was killed keeps everything in the `.old` files
        print(gen9.message("runtime_leftover", names=", ".join(str(path) for path in leftovers)), flush=True)
        return 1 if options.apply else 0
    if not files:
        if options.apply and entries:
            gen9.write_entries(reconcile_registry(entries))  # an earlier run that removed the files and did not finish the registry is finished here
        print(gen9.message("clean_nothing", path=root), flush=True)
        return 0
    if not options.apply:
        print(gen9.message("clean_need_apply"), flush=True)
        return 0
    gen9.deploy_safety_helper.begin_operation()
    try:
        backing_up = gen9.deploy_safety_helper.backup_enabled()
        gen9.check_room_for_batch([], [], gen9.WORK, files)
        gen9.save_backups([], files)
        changed = [path.name for path in files if gen9.file_identity(path) != listed[path]]
        if changed:  # a file that is not the one that was saved must not be removed: it has no backup
            gen9.refuse("clean_changed", files=", ".join(changed))
        removed = runtime_sync.publish_all([], gen9.replace_with_retry, files,  # exactly the files that were listed and saved
                                           lambda name, error: print(gen9.message("runtime_cleanup_warning", name=name, error=error), flush=True),
                                           Path(root) / runtime_sync.JOURNAL_NAME)
    finally:
        gen9.deploy_safety_helper.end_operation()
    try:
        if entries:
            gen9.write_entries(reconcile_registry(entries))
    except OSError as failure:
        print(gen9.message("clean_registry_failed", path=root, reason=str(failure)), flush=True)
        return 1
    names = ", ".join(name.replace(" (removed)", "") for name in removed)
    if backing_up:
        print(gen9.message("clean_done", path=root, files=names, backups=gen9.runtime_backups_dir()), flush=True)
    else:
        print(gen9.message("clean_done_nobackup", path=root, files=names), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
