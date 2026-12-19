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


def main():
    with gen9.terminal_progress.progress_bar(lambda: gen9.project_i18n.translate("progress.bar_label")):
        # PipelineLogger appends stage diagnostics to the same path otherwise,
        # corrupting the live console mirror when the next progress line arrives.
        mirror = os.environ.pop("VRC2GTAV_LOG_FILE", None) if gen9.terminal_progress._active else None
        try:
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
    # Propagate the edition to Blender and parallel slot workers too.
    os.environ["VRC2GTAV_BUILD_GEN9"] = str(gen9.ENHANCED.resolve())
    import vrc2gtav_paths
    vrc2gtav_paths.invalidate_config_cache()
    sys.exit(main())

