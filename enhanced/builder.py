"""Build with the common Unity/Blender pipeline and deploy only to Enhanced."""
from pathlib import Path
import sys
import os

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


def enter_enhanced_mode():
    """The common builder reads the edition from VRC2GTAV_BUILD_GEN9: it is set here, so an import of main() works like the script, and
    the processes the builder starts (parallel slots, Blender) inherit it."""
    os.environ["VRC2GTAV_BUILD_GEN9"] = str(gen9.ENHANCED.resolve())
    import vrc2gtav_paths
    vrc2gtav_paths.invalidate_config_cache()


def main():
    enter_enhanced_mode()
    verbose = apply_verbosity()
    with gen9.terminal_progress.progress_bar(lambda: gen9.project_i18n.translate("progress.bar_label")):
        # inside the bar: the notice then reaches the mirrored log file too
        if verbose and not {"-h", "--help"} & set(sys.argv):
            print(gen9.project_i18n.translate("builder.verbosity_notice"), flush=True)
        # PipelineLogger appends stage diagnostics to the same path otherwise,
        # corrupting the live console mirror when the next progress line arrives.
        mirror = os.environ.pop("VRC2GTAV_LOG_FILE", None) if gen9.terminal_progress._active else None
        try:
            if not {"-h", "--help"} & set(sys.argv):
                gen9.early_preflight(sys.argv[1:])  # what already tells the install would be refused, before the long build
            return universal_gtav_cli.main(universal_gtav_builder, destination=destination)
        except Exception:
            # Record the traceback before the progress context closes its mirror.
            import traceback
            traceback.print_exc(file=sys.stdout)
            return 1
        finally:
            if mirror is not None:
                os.environ["VRC2GTAV_LOG_FILE"] = mirror


if __name__ == "__main__":
    sys.exit(main())

