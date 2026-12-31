"""Build with the common Unity/Blender pipeline and deploy only to Enhanced."""
from pathlib import Path
import sys
import os
import time

if __package__:
    from . import replace_avatar as gen9
else:
    import replace_avatar as gen9

import universal_gtav_builder
import universal_gtav_cli


def destination(options, results):
    if options.restore_all or options.restore_peds:
        return gen9.restore(options.restore_all, options.restore_peds, options.no_deploy or options.atlas_only)
    packages = {}
    for manifest in results:
        ped = manifest["ped_name"]
        packages[ped] = (Path(manifest["exported_models_dir"]), Path(manifest["ytd_file"]))
    if packages:
        return gen9.replace(list(packages), packages=packages, loose=options.no_repack)
    return 0


def apply_verbosity():
    """Verbose by default, like the Legacy manager and the Unity window: the pipeline logger prints every detail.
    `--quiet` (or VRC2GTAV_VERBOSE=0) silences the detail and wins over `--verbose`, which overrides the environment. The
    progress bar stays either way: it already prints every line above the pinned bar and only turns itself off when stdout
    is not a terminal."""
    quiet = "--quiet" in sys.argv
    forced = "--verbose" in sys.argv
    sys.argv[:] = [arg for arg in sys.argv if arg not in ("--quiet", "--verbose")]
    setting = os.environ.get("VRC2GTAV_VERBOSE", "").strip().lower()
    verbose = not quiet and (forced or setting not in ("0", "false", "no"))
    os.environ["VRC2GTAV_VERBOSE"] = "1" if verbose else "0"
    return verbose


EDITION_VARIABLE = "VRC2GTAV_BUILD_GEN9"
GAME_VARIABLE = "VRC2GTAV_ENHANCED_DIR"
BACKUP_VARIABLE = "VRC2GTAV_NO_BACKUP"  # `--no-backup` sets it for the process and the common code never puts it back


def enter_enhanced_mode():
    """The common builder reads the edition from VRC2GTAV_BUILD_GEN9: it is set here, so an import of main() works like the script, and
    the processes the builder starts (parallel slots, Blender) inherit it. Returns what the variables of the run held, for `leave_enhanced_mode`."""
    previous = {name: os.environ.get(name) for name in (EDITION_VARIABLE, GAME_VARIABLE, BACKUP_VARIABLE)}
    os.environ[GAME_VARIABLE] = str(gen9.ENHANCED.resolve())
    os.environ[EDITION_VARIABLE] = "1"
    import vrc2gtav_paths
    vrc2gtav_paths.invalidate_config_cache()
    return previous


def leave_enhanced_mode(previous):
    """Puts the edition (and the `--no-backup` switch) back as they were, so a Legacy operation, or another build, of the same process is not
    taken for an Enhanced one (the guard of the protagonists is skipped, and the project root is the Enhanced one, while the first is set) nor
    run without its backups."""
    for name, value in previous.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value
    import vrc2gtav_paths
    vrc2gtav_paths.invalidate_config_cache()
    gen9._dlc_cache.clear()  # a search of the DLC packs belongs to one run


def main():
    previous_edition = enter_enhanced_mode()
    try:
        return run_builder()
    finally:
        leave_enhanced_mode(previous_edition)


def run_builder():
    verbose = apply_verbosity()
    with gen9.terminal_progress.progress_bar(lambda: gen9.project_i18n.translate("progress.bar_label")):
        # inside the bar: the notice then reaches the mirrored log file too
        if verbose and not {"-h", "--help"} & set(sys.argv):
            print(gen9.project_i18n.translate("builder.verbosity_notice"), flush=True)
        # PipelineLogger appends stage diagnostics to the same path otherwise,
        # corrupting the live console mirror when the next progress line arrives.
        started = time.monotonic()  # before the variable of the log is taken away: nothing can leave it missing between the two
        mirror = os.environ.pop("VRC2GTAV_LOG_FILE", None) if gen9.terminal_progress._active else None
        leaving = None  # a refusal of the installer (`refuse` in replace_avatar) leaves through SystemExit(1): it is the most common way for a run to end badly
        try:
            # the common builder asks `early_preflight` once it knows the peds of the run: before the (long) build, nothing built or written
            code = universal_gtav_cli.main(universal_gtav_builder, destination=destination, preflight=gen9.early_preflight)
        except SystemExit as request:
            leaving, code = request, None
        except Exception:
            # Record the traceback before the progress context closes its mirror.
            import traceback
            traceback.print_exc(file=sys.stdout)
            code = 1
        finally:
            if mirror is not None:
                os.environ["VRC2GTAV_LOG_FILE"] = mirror
        # the last line of the run, with the bar still pinned (so the mirrored log file gets it): how long the builder took, whatever the outcome.
        # Only `--help` (0), an error of the arguments (2) and Ctrl+C leave without it: nothing was built.
        if leaving is None or leaving.code not in (None, 0, 2):
            if leaving is not None and isinstance(leaving.code, str):  # a refusal with a text: the reason is printed here (the mirrored log gets it), then the time stays the last line
                print(leaving.code, flush=True)
                leaving = SystemExit(1)
            print(gen9.project_i18n.translate("builder.finished_in", seconds=f"{time.monotonic() - started:.1f}"), flush=True)
        if leaving is not None:
            raise leaving
        return code


if __name__ == "__main__":
    sys.exit(main())

