"""
universal_gtav_cli.py
=====================
Command line entrypoint of `universal_gtav_builder` (direct call or `--in-blender --manifest ...`).

It lives in its own module so the builder stays under the project file-size limit; the builder keeps a
thin `_cli_main()` that passes itself to `main`, so `python universal_gtav_builder.py ...` and
`universal_atlas_builder` keep working unchanged.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional


def main(builder, *, destination=None, preflight=None) -> int:
    """Run the builder CLI; `builder` is the universal_gtav_builder module that owns the build functions.

    `preflight(parsed_arguments, target_peds)`, with a `destination`, is called once the peds of the run are known and before the long build:
    the destination can refuse (and say why) while nothing has been built or written. A refusal that is a SystemExit or one of the
    deploy-protection errors ends the run with its message."""
    import deploy_safety_helper

    try:
        return _run(builder, destination, preflight)
    except (
        deploy_safety_helper.ProtagonistRevertError, deploy_safety_helper.BackupSpaceError, deploy_safety_helper.IncompleteStagingError,
    ) as refusal:
        print(refusal, flush=True)  # a refusal of the deploy protection is a message, not a traceback
        return 1


def _run(builder, destination=None, preflight=None) -> int:
    """Body of `main`."""
    build_and_deploy_npc_from_source = builder.build_and_deploy_npc_from_source
    run_in_blender_build = builder.run_in_blender_build
    emit_progress_status = builder.emit_progress_status
    emit_slot_progress = builder.emit_slot_progress
    if "--in-blender" in sys.argv:
        import vrc2gtav_paths as project_paths
        custom_args = project_paths.extract_custom_blender_args()
        parser = argparse.ArgumentParser(add_help=False)
        parser.add_argument("--in-blender", action="store_true")
        parser.add_argument("--manifest", required=True)
        parsed = parser.parse_args(custom_args)
        run_in_blender_build(project_paths.to_host_path(parsed.manifest))
        return 0

    parser = argparse.ArgumentParser(
        description="Build and deploy any Unity/VRChat avatar onto GTA V protagonist/NPC slots."
    )
    parser.add_argument("--source", default="", help="Path to .zip/.unitypackage/.prefab/.unity or folder")
    parser.add_argument(
        "--target-ped",
        default="",
        help="GTA V ped/protagonist name or comma-separated list (e.g. player_zero,player_one or ig_lamardavis)",
    )
    parser.add_argument(
        "--target-character",
        default="",
        help="Configured protagonist alias (michael, franklin, trevor) resolving source & target ped from vrc2gtav.cfg",
    )
    parser.add_argument("--avatar-name", default="", help="Avatar root GameObject to build when --source is a .unity scene or a prefab holding several avatars")
    parser.add_argument("--no-deploy", action="store_true", help="Build into the work folder only; leave the game files untouched")
    parser.add_argument("--no-repack", action="store_true", help="Deploy loose files but skip repacking the RPF7 archive")
    parser.add_argument("--no-backup", action="store_true", help="Do not copy the game archives into backups/ before the deploy overwrites them (backup is on by default)")
    parser.add_argument("--atlas-only", action="store_true", help="Only build the texture atlas (.dds/.ytd), no Blender export")
    parser.add_argument("--skip-atlas", action="store_true", help="Reuse the atlas from the previous build and only redo the Blender export")
    parser.add_argument("--force-reextract", action="store_true", help="Re-extract the .zip/.unitypackage even if a previous extraction exists")
    parser.add_argument("--blood-decals", action=argparse.BooleanOptionalAction, default=None, help="GTA V blood and wound decals on the avatar (default: on)")
    parser.add_argument("--physbone-colliders", action=argparse.BooleanOptionalAction, default=None, help="Let the hair and cloth PhysBones collide with the avatar's own colliders (default: on)")
    parser.add_argument("--outline-hull", type=float, default=None, help="Optional lilToon inverted hull: 0 = off (default), 1 = lilToon width; adds polygons")
    parser.add_argument("--eye-blink", action=argparse.BooleanOptionalAction, default=None, help="Natural eye blinking through GTAVPhysBones.asi (default: auto, off for avatars with their own closed-eye expression)")
    parser.add_argument("--eye-blink-strength", type=float, default=None, help="Eyelid travel of the blink, 0..1")
    parser.add_argument("--force-blink", action="store_true", default=None, help="Exception: keep the procedural blink on even when the avatar animator (FaceEmo) switches its blink off. By default the avatar decides, like VRChat")
    parser.add_argument("--mouth-open-strength", type=float, default=None, help="Lip sync jaw opening ceiling (default 0.70)")
    parser.add_argument("--disable-idle-mouth-open", action=argparse.BooleanOptionalAction, default=None, help="Disable ambient idle mouth opening while keeping speech, phone calls, and cutscenes working (default: on for protagonists)")
    parser.add_argument("--physbones-marshmallow", action=argparse.BooleanOptionalAction, default=None, help="Port Marshmallow breast PhysBones (--no-physbones-marshmallow forces them off; auto-detected in the scene when omitted)")
    parser.add_argument("--import-face-blendshapes", action=argparse.BooleanOptionalAction, default=None, help="Apply the scene's face blendshape weights")
    parser.add_argument("--import-body-blendshapes", action=argparse.BooleanOptionalAction, default=None, help="Apply the scene's body/outfit blendshape weights (MA ShapeChanger, BlendshapeSync and the VRChat FX starting state included)")
    parser.add_argument("--blendshapes-source", choices=["auto", "unity", "cfg"], default=None, help="Where blendshape weights come from: the Unity scene, a .cfg preset, or auto")
    parser.add_argument("--physbones-source", choices=["auto", "unity", "cfg"], default=None, help="Where PhysBones come from: the Unity scene, a .cfg preset, or auto")
    parser.add_argument("--blendshapes-cfg", default=None, help="Blendshape preset .cfg to use with --blendshapes-source cfg")
    parser.add_argument("--face-anim", default=None, help="Face .anim clip whose weights override the scene's face expression")
    parser.add_argument("--physbones-cfg", default=None, help="PhysBones preset .cfg to use with --physbones-source cfg")
    parser.add_argument("--vtoon-char-id", type=int, default=None, help="GTAVVToon.asi character slot for this avatar's lilToon settings (default: picked per target ped)")
    parser.add_argument("--atlas-size", type=int, default=None, help="Main texture atlas size in pixels, 256 to 8192 (default 2048)")
    parser.add_argument("--normal-size", type=int, default=None, help="Normal map atlas size in pixels (0 = default, 64 or less = flat normals)")
    parser.add_argument("--secondary-atlas-size", type=int, default=None, help="Texture size of the other outfit slots, used only when x64v.rpf would not fit (0 = default)")
    parser.add_argument("--texture-overrides", default=None, help="JSON file mapping material names to replacement texture paths")
    parser.add_argument("--texture-override", action="append", default=[], help="One MATERIAL=TEXTURE replacement; repeat the flag for more")
    parser.add_argument("--animator-export", action=argparse.BooleanOptionalAction, default=None, help="Extract and pack VRChat Animator layers, binary clips, and Expressions Menu bundle during build")
    parser.add_argument("--animator-fx-controller", default=None, help="Manual override path for the VRChat FX AnimatorController")
    parser.add_argument("--animator-gesture-controller", default=None, help="Manual override path for the VRChat Gesture AnimatorController")
    parser.add_argument("--animator-action-controller", default=None, help="Manual override path for the VRChat Action AnimatorController")
    parser.add_argument("--animator-base-controller", default=None, help="Manual override path for the VRChat Base (Locomotion) AnimatorController")
    parser.add_argument("--animator-additive-controller", default=None, help="Manual override path for the VRChat Additive AnimatorController")
    parser.add_argument("--animator-menu-asset", default=None, help="Manual override path for the VRChat VRCExpressionsMenu .asset")
    parser.add_argument("--animator-params-asset", default=None, help="Manual override path for the VRChat VRCExpressionParameters .asset")
    parser.add_argument("--animator-ndmf-bake", default=None, help="JSON written by the Unity exporter after running NDMF on the avatar (controllers/menu/parameters of every NDMF plugin)")
    parser.add_argument("--animator-enable-fx", action=argparse.BooleanOptionalAction, default=None, help="Enable or disable the FX playable layer in the exported manifest (default: on)")
    parser.add_argument("--animator-enable-gesture", action=argparse.BooleanOptionalAction, default=None, help="Enable or disable the Gesture playable layer in the exported manifest (default: on)")
    parser.add_argument("--animator-enable-action", action=argparse.BooleanOptionalAction, default=None, help="Enable or disable the Action playable layer in the exported manifest (default: on)")
    parser.add_argument("--animator-enable-base", action=argparse.BooleanOptionalAction, default=None, help="Enable or disable the Base locomotion layer (default: off, auto-yields to GTA V poses)")
    parser.add_argument("--animator-enable-additive", action=argparse.BooleanOptionalAction, default=None, help="Enable or disable the Additive playable layer in the exported manifest (default: on)")
    parser.add_argument("--slots-json", default=None, help="JSON file/payload defining multiple ped->avatar slots")
    parser.add_argument("--restore-peds", default=None, help="Comma-separated peds to restore to vanilla")
    parser.add_argument("--restore-all", action="store_true", help="Restore all modded peds to Rockstar vanilla")
    parser.add_argument("--lang", choices=["auto", "en", "ja", "pt"], default="auto", help="Message language (auto follows the system)")
    parsed = parser.parse_args()
    if parsed.no_backup:
        import deploy_safety_helper

        deploy_safety_helper.disable_backup()

    resolved_tex_overrides: Dict[str, str] = {}
    if parsed.texture_overrides:
        import vrc2gtav_paths as project_paths_cfg

        json_path = project_paths_cfg.to_host_path(parsed.texture_overrides)
        if json_path.is_file():
            loaded_ovr = json.loads(json_path.read_text(encoding="utf-8"))
            if isinstance(loaded_ovr, dict):
                resolved_tex_overrides.update(
                    {
                        str(mat_key): str(tex_val)
                        for mat_key, tex_val in loaded_ovr.items()
                        if str(tex_val).strip()
                    }
                )
    for pair_raw in parsed.texture_override or ():
        if "=" in str(pair_raw):
            mat_key_tok, tex_val_tok = str(pair_raw).split("=", 1)
            if mat_key_tok.strip() and tex_val_tok.strip():
                resolved_tex_overrides[mat_key_tok.strip()] = tex_val_tok.strip()

    try:
        import vrc2gtav_i18n as project_i18n
        project_i18n.set_active_language(parsed.lang)
    except Exception:
        pass

    resolved_blood_decals = True if parsed.blood_decals is None else bool(parsed.blood_decals)
    resolved_physbone_colliders = True if parsed.physbone_colliders is None else bool(parsed.physbone_colliders)
    resolved_atlas_size = 2048 if parsed.atlas_size is None else int(parsed.atlas_size)
    resolved_normal_size = 0 if parsed.normal_size is None else int(parsed.normal_size)
    resolved_secondary_atlas_size = (
        0 if parsed.secondary_atlas_size is None else int(parsed.secondary_atlas_size)
    )

    resolved_anim_overrides = {
        slot_key: str(raw_val).strip()
        for slot_key, raw_val in (
            ("fx", parsed.animator_fx_controller),
            ("gesture", parsed.animator_gesture_controller),
            ("action", parsed.animator_action_controller),
            ("base", parsed.animator_base_controller),
            ("additive", parsed.animator_additive_controller),
            ("expressions_menu", parsed.animator_menu_asset),
            ("expression_parameters", parsed.animator_params_asset),
            ("ndmf_bake", parsed.animator_ndmf_bake),
        )
        if raw_val and str(raw_val).strip()
    }
    resolved_anim_enabled = {
        slot_key: bool(raw_flag)
        for slot_key, raw_flag in (
            ("fx", parsed.animator_enable_fx),
            ("gesture", parsed.animator_enable_gesture),
            ("action", parsed.animator_enable_action),
            ("base", parsed.animator_enable_base),
            ("additive", parsed.animator_enable_additive),
        )
        if raw_flag is not None
    }
    resolved_animator_options: Optional[Dict[str, Any]] = None
    if parsed.animator_export is not None or resolved_anim_overrides or resolved_anim_enabled:
        resolved_animator_options = {
            "export": bool(parsed.animator_export) if parsed.animator_export is not None else bool(resolved_anim_overrides),
            "layer_overrides": resolved_anim_overrides,
            "layer_enabled": resolved_anim_enabled,
        }

    should_deploy = not parsed.no_deploy and not parsed.atlas_only
    should_repack = should_deploy and (not parsed.no_repack)

    # A custom destination owns all writes to game files, including restoration.
    local_deploy = should_deploy and destination is None

    def ask_destination_preflight(target_peds) -> None:
        """What the destination can already tell about the peds of this run (a copy of the build only, no loose files)."""
        if destination is not None and preflight is not None and should_repack:
            preflight(parsed, [ped for ped in dict.fromkeys(target_peds) if ped])
    if local_deploy:
        # once, up front: nothing (registry, ini files, staging) is touched by a run whose deploy would be refused halfway
        import deploy_safety_helper
        import repack_and_deploy_everything as repack_guard

        deploy_safety_helper.begin_operation()  # one command-line run = one operation, whatever the number of peds
        try:
            repack_guard.preflight_deploy(defer_space_without_backup=True)  # the slots and builds that follow name their peds to their own checks
        except (deploy_safety_helper.ProtagonistRevertError, RuntimeError) as guard_error:
            print(guard_error, flush=True)
            return 1

    if parsed.restore_all or parsed.restore_peds:
        if destination is not None:
            return destination(parsed, [])
        import restore_vanilla_helper

        restore_targets = [
            tok.strip() for tok in str(parsed.restore_peds or "").split(",") if tok.strip()
        ]
        restore_vanilla_helper.restore_peds_to_vanilla(
            restore_targets,
            restore_all=bool(parsed.restore_all),
            deploy=should_deploy,
        )
        return 0

    if parsed.slots_json:
        import restore_vanilla_helper
        import vrc2gtav_paths as project_paths_cfg

        slots_path = project_paths_cfg.to_host_path(parsed.slots_json)
        if destination is not None and preflight is not None and should_repack:
            import npc_registry_helper

            try:
                slot_list, _slot_defaults = restore_vanilla_helper._load_slots_payload(slots_path if slots_path.is_file() else parsed.slots_json)
            except (OSError, ValueError):
                slot_list = []  # the slots that cannot be read are refused, with their own message, by the build that follows
            ask_destination_preflight([npc_registry_helper.normalize_ped_model_name(str(item.get("target_ped") or "")) for item in slot_list])
        shared_defaults = {
            "source": parsed.source,
            "force_reextract": True if parsed.force_reextract else None,
            "blood_decals": parsed.blood_decals,
            "physbone_colliders": parsed.physbone_colliders,
            "outline_hull": parsed.outline_hull,
            "eye_blink": parsed.eye_blink,
            "eye_blink_strength": parsed.eye_blink_strength,
            "force_blink": parsed.force_blink,
            "mouth_open_strength": parsed.mouth_open_strength,
            "disable_idle_mouth_open": parsed.disable_idle_mouth_open,
            "physbones_marshmallow": parsed.physbones_marshmallow,
            "import_face_blendshapes": parsed.import_face_blendshapes,
            "import_body_blendshapes": parsed.import_body_blendshapes,
            "blendshapes_source": parsed.blendshapes_source,
            "physbones_source": parsed.physbones_source,
            "blendshapes_cfg": parsed.blendshapes_cfg,
            "face_anim": parsed.face_anim,
            "physbones_cfg": parsed.physbones_cfg,
            "atlas_size": parsed.atlas_size,
            "normal_size": parsed.normal_size,
            "secondary_atlas_size": parsed.secondary_atlas_size,
            "texture_overrides": resolved_tex_overrides or None,
            "animator_options": resolved_animator_options,
        }
        results = restore_vanilla_helper.run_multi_slot_builds(
            slots_path if slots_path.is_file() else parsed.slots_json,
            shared_defaults=shared_defaults,
            atlas_only=parsed.atlas_only,
            deploy=local_deploy,
            repack_and_deploy=local_deploy and should_repack,
            reserve_deploy_progress=destination is not None and should_deploy,
            secondary_atlas_size=resolved_secondary_atlas_size,
        )
        if destination is not None and should_deploy:
            return destination(parsed, results)
        return 0

    resolved_source = str(parsed.source or "").strip()
    resolved_target_ped = str(parsed.target_ped or "").strip()
    if parsed.target_character:
        import vrc2gtav_paths as project_paths_cfg

        char_cfg = project_paths_cfg.get_character_paths(parsed.target_character)
        parsed.physbones_marshmallow = project_paths_cfg.character_marshmallow_choice(char_cfg, parsed.physbones_marshmallow)
        if not resolved_target_ped:
            resolved_target_ped = str(char_cfg.get("ped_name") or "").strip()
        if not resolved_source:
            for key_name in ("unity_scene", "source_fbx", "avatar_dir"):
                cand_val = str(char_cfg.get(key_name) or "").strip()
                if cand_val and Path(cand_val).exists():
                    resolved_source = cand_val
                    break

    if not resolved_source:
        raise ValueError("--source is required unless --slots-json, --restore-peds, or --restore-all is used")

    ped_targets = [
        tok.strip() for tok in resolved_target_ped.split(",") if tok.strip()
    ]
    if not ped_targets:
        raise ValueError("--target-ped must specify at least one target")

    if destination is not None and preflight is not None:
        import npc_registry_helper

        ask_destination_preflight([npc_registry_helper.normalize_ped_model_name(ped) for ped in ped_targets])
    results = []
    if local_deploy:  # the peds of this run are known now: their archives enter the space check before anything is written
        import repack_and_deploy_everything as repack_guard_peds

        try:
            repack_guard_peds.preflight_deploy(ped_targets, ped_targets[:1] if parsed.force_reextract else None)
        except RuntimeError as guard_error:
            print(guard_error, flush=True)
            return 1

    built_peds: List[str] = []
    ped_total = max(1, len(ped_targets))
    cli_build_share = 0.82 if should_repack or (destination is not None and should_deploy) else 0.98
    for idx_ped, ped_slot in enumerate(ped_targets):
        result = build_and_deploy_npc_from_source(
            source_spec=resolved_source,
            target_ped=ped_slot,
            avatar_name=parsed.avatar_name,
            deploy=local_deploy,
            repack_archives=False,
            force_reextract=(parsed.force_reextract if idx_ped == 0 else False),
            skip_atlas=bool(parsed.skip_atlas),
            atlas_only=bool(parsed.atlas_only),
            blood_decals=resolved_blood_decals,
            physbone_colliders=resolved_physbone_colliders,
            outline_hull=float(parsed.outline_hull or 0.0),
            eye_blink=parsed.eye_blink,
            eye_blink_strength=parsed.eye_blink_strength,
            force_blink=parsed.force_blink,
            mouth_open_strength=parsed.mouth_open_strength,
            disable_idle_mouth_open=parsed.disable_idle_mouth_open,
            physbones_marshmallow=parsed.physbones_marshmallow,
            import_face_blendshapes=parsed.import_face_blendshapes,
            import_body_blendshapes=parsed.import_body_blendshapes,
            blendshapes_source=parsed.blendshapes_source,
            physbones_source=parsed.physbones_source,
            blendshapes_cfg=parsed.blendshapes_cfg,
            face_anim=parsed.face_anim,
            physbones_cfg=parsed.physbones_cfg,
            vtoon_char_id=parsed.vtoon_char_id if len(ped_targets) == 1 else None,
            atlas_size=resolved_atlas_size,
            normal_size=resolved_normal_size,
            secondary_atlas_size=resolved_secondary_atlas_size,
            texture_overrides=resolved_tex_overrides or None,
            animator_options=resolved_animator_options,
            slot_index=idx_ped,
            slot_total=ped_total,
            build_share=cli_build_share,
        )
        built_peds.append(str(result["ped_name"]))
        if destination is not None:
            results.append(result)
        elif parsed.target_character and not parsed.atlas_only:
            import shutil as shutil_mod
            import error_handler_helper as err_helper_mod
            import vrc2gtav_paths as project_paths_cfg

            proj_root_dir = project_paths_cfg.get_project_root()
            if err_helper_mod.resolve_workspace_root(proj_root_dir) == proj_root_dir:
                char_paths = project_paths_cfg.get_character_paths(parsed.target_character)
                ped_dir_src = proj_root_dir / "npcs" / str(result["ped_name"])
                src_ytd = Path(str(result.get("ytd_file") or (ped_dir_src / "3_textures_gtav" / f"{result['ped_name']}_atlas.ytd")))
                dst_ytd = char_paths.get("ytd_file")
                if src_ytd.is_file() and isinstance(dst_ytd, Path) and src_ytd.resolve() != dst_ytd.resolve():
                    dst_ytd.parent.mkdir(parents=True, exist_ok=True)
                    shutil_mod.copy2(src_ytd, dst_ytd)
                exported_src = ped_dir_src / "4_exported_models"
                src_yft = exported_src / f"{result['ped_name']}.yft"
                dst_yft = char_paths.get("target_yft")
                if src_yft.is_file() and isinstance(dst_yft, Path) and src_yft.resolve() != dst_yft.resolve():
                    dst_yft.parent.mkdir(parents=True, exist_ok=True)
                    shutil_mod.copy2(src_yft, dst_yft)
                src_ydd = exported_src / "uppr_000_u.ydd"
                for ydd_target in [char_paths.get("target_model_ydd"), *(char_paths.get("extra_model_ydds") or [])]:
                    if src_ydd.is_file() and isinstance(ydd_target, Path) and src_ydd.resolve() != ydd_target.resolve():
                        ydd_target.parent.mkdir(parents=True, exist_ok=True)
                        shutil_mod.copy2(src_ydd, ydd_target)
        print(f"[DONE] Build complete: {result['ped_name']} -> {result['avatar_name']}", flush=True)
        emit_slot_progress(
            0.98,
            "slot_done",
            slot_index=idx_ped,
            slot_total=ped_total,
            build_share=cli_build_share,
            ped_name=str(result["ped_name"]),
        )

    if destination is not None and should_deploy:
        return destination(parsed, results)
    if should_repack and built_peds:
        import restore_vanilla_helper

        emit_progress_status(82.5, "rpf_deploy")
        restore_vanilla_helper.repack_and_deploy_built_peds(
            built_peds,
            secondary_atlas_size=resolved_secondary_atlas_size,
        )
        emit_progress_status(99.5, "rpf_done")
    return 0
