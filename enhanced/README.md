# GTA V Enhanced

Replace story NPCs (`ig_*`) and protagonists (`player_*`) with avatars from the builder.
Only GTA V Enhanced is required. OpenRPF loads the generated archives in game.

    enhanced\replace_avatar.bat ig_davenorton player_two --dry-run
    enhanced\replace_avatar.bat ig_davenorton player_two

Run from the repository root. The batch launcher keeps the console attached for the apt-style
`terminal_progress.py` bar. Redirected output includes `[PROGRESS pct=...]` lines.
A dry run checks the inputs and lists base archive replacements without converting or writing mods.

## Inputs

By default, `npcs` is next to the repository. For each ped, keep these builder outputs in place.

| Under `npcs/<ped>/` | Enhanced destination |
| --- | --- |
| `5_rpf_package/<ped>.yft` | `<ped>.yft` |
| `5_rpf_package/uppr_000_u.ydd` | `<ped>/uppr_000_u.ydd` |
| `3_textures_gtav/<ped>_atlas.ytd` | `<ped>/uppr_diff_000_a_uni.ytd` |

The atlas keeps its internal texture name. All other `.ydd` and `.ytd` slots in the Enhanced ped folder,
including alternate outfits, receive empty components. Metadata and cloth files stay in place.
The drawable comes from `common_assets.dummy_ydd` in the project configuration or
`_deploy_tools/head_000_r.ydd` without a config. RAGE builds a 16x16 placeholder texture.

`gen9_worker.py` uses Blender's Python with szio and pymateria. It converts each distinct gen8
input once per ped, restores fragment fields, handles the two skeleton layouts and keys each
drawable by the JOAAT of its filename without the extension.

## Output and configuration

`replace_avatar.py` rebuilds `x64e.rpf` for story NPCs and `x64v.rpf` for protagonists.
It also empties conflicting slots under `update/x64/dlcpacks/<pack>/dlc.rpf`.
Each archive starts from the original Enhanced installation. Pass all peds you want in the same
archive together, including peds that share a DLC.

| Variable | Default |
| --- | --- |
| `VRC2GTAV_NPCS_DIR` | `<work folder>/npcs` |
| `VRC2GTAV_ENHANCED_DIR` | `E:\GTAVEnhanced` |
| `VRC2GTAV_ENHANCED_MODS_DIR` | `<Enhanced>/mods` for both base and DLC archives |
| `VRC2GTAV_WORK_DIR` | `<work folder>/staging/enhanced_work` |
| `VRC2GTAV_RAGE` | `<work folder>/tools/rage.exe` |
| `VRC2GTAV_BLENDER_DIR` | `BlenderTools/blender-4.0.2-windows-x64` in the work folder or its parent |

Use a fresh temporary work path separate from the inputs and output. The command removes
its work directory on success and leaves it for diagnosis on failure.

The VToon shader, PhysBones and related ASI features are still unavailable in Enhanced.
Hidden accessories may show, and avatar cloth and physics are unavailable.
