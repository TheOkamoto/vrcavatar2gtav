#!/usr/bin/env python3
"""
universal_gtav_builder.py
=========================
Layer 2 of 2 (Blender Execution, RPF Packaging & CLI Entrypoint).

Compiles arbitrary VRChat / Unity avatars into GTA V `.ydd`, `.yft`, `.ytd`,
and `GTAVPhysBones.ini` across protagonists, `streamed` story/cutscene NPCs,
and `componentpeds` street pedestrians, while re-exporting all rigging/prep
helpers from `universal_gtav_rigging_layer`.
"""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

_MODULE_DIR = Path(__file__).resolve().parent
if str(_MODULE_DIR) not in sys.path:
    sys.path.insert(0, str(_MODULE_DIR))
if str(_MODULE_DIR / "animator") not in sys.path:
    sys.path.insert(0, str(_MODULE_DIR / "animator"))


try:
    from universal_gtav_rigging_layer import (
        _MODULE_DIR,
    _resolve_repo_root,
    _resolve_source_path,
    _select_scene_or_prefab,
    _select_main_fbx,
    _pick_default_face_anim,
    prepare_universal_npc_build,
    compute_overall_progress_pct,
    emit_progress_status,
    emit_slot_progress,
    resolve_progress_text,
    _find_humanoid_bone,
    _compute_target_yft_pose_metrics,
    _pose_avatar_arms_to_gtav_apose,
    _pose_avatar_legs_to_gtav_stance,
    _compute_universal_scale_and_offset,
    _strip_object_base_name,
    _resolve_universal_target_bone,
    _compute_soft_skirt_weights,
    _extract_case_insensitive_jaw_weights,
    _inspect_componentped_drawable_keys,
    conform_tight_torso_clothing_weights,
    )
except ImportError:
    from common_tools.universal_gtav_rigging_layer import (
        _MODULE_DIR,
    _resolve_repo_root,
    _resolve_source_path,
    _select_scene_or_prefab,
    _select_main_fbx,
    _pick_default_face_anim,
    prepare_universal_npc_build,
    compute_overall_progress_pct,
    emit_progress_status,
    emit_slot_progress,
    resolve_progress_text,
    _find_humanoid_bone,
    _compute_target_yft_pose_metrics,
    _pose_avatar_arms_to_gtav_apose,
    _pose_avatar_legs_to_gtav_stance,
    _compute_universal_scale_and_offset,
    _strip_object_base_name,
    _resolve_universal_target_bone,
    _compute_soft_skirt_weights,
    _extract_case_insensitive_jaw_weights,
    _inspect_componentped_drawable_keys,
    conform_tight_torso_clothing_weights,
    )

def map_blender_slots_to_unity_submeshes(
    poly_material_indices: Sequence[int],
    slot_count: int,
) -> Dict[int, int]:
    """
    Map Blender FBX material slot indices onto Unity Mesh submesh order.

    Unity's FBX importer orders `Mesh` submeshes and `m_Materials` entries by
    first-polygon encounter order, whereas Blender `io_scene_fbx` preserves
    FBX `Model->Material` link order.
    """
    first_poly_order: List[int] = []
    seen_slots = set()
    for poly_mat_idx in poly_material_indices:
        slot_val = int(poly_mat_idx)
        if 0 <= slot_val < slot_count and slot_val not in seen_slots:
            seen_slots.add(slot_val)
            first_poly_order.append(slot_val)
    for slot_val in range(max(0, int(slot_count))):
        if slot_val not in seen_slots:
            seen_slots.add(slot_val)
            first_poly_order.append(slot_val)
    return {
        blender_slot: unity_submesh_idx
        for unity_submesh_idx, blender_slot in enumerate(first_poly_order)
    }


def run_in_blender_build(manifest_path: Path) -> None:
    """Execute the full Sollumz `.ydd` / `.yft` / `GTAVPhysBones.ini` build inside Blender."""
    import addon_utils
    import bmesh
    import bpy
    import mathutils

    import blender_alpha_seam_layer
    import blender_hair_helper, blender_ped_lod  # blender_ped_lod: the low model of every exported drawable
    import blendshape_helper
    import eye_blink_helper
    import hand_skeleton_helper
    import modular_avatar_helper
    import ped_damage_helper
    import error_handler_helper as err_helper
    import physbone_helper
    import unity_hair_helper
    import vrc2gtav_paths as project_paths

    addon_utils.enable("sollumz")
    from sollumz.sollumz_properties import SollumType
    from sollumz.tools.blenderhelper import create_empty_object
    from sollumz.tools.drawablehelper import (
        convert_obj_to_model,
        set_recommended_bone_properties,
    )
    from sollumz.ydr.shader_materials import create_shader

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    prog_meta = manifest.get("progress") if isinstance(manifest.get("progress"), dict) else {}
    prog_slot_idx = int(prog_meta.get("slot_index", 0) or 0)
    prog_slot_total = max(1, int(prog_meta.get("slot_total", 1) or 1))
    prog_build_share = float(prog_meta.get("build_share", 0.82 if manifest.get("deploy", True) else 0.98) or 0.82)
    prog_lang = str(prog_meta.get("lang") or "")

    def _emit_blender(slot_frac: float, stage_key: str, extra: str = "") -> None:
        emit_slot_progress(
            slot_frac,
            stage_key,
            slot_index=prog_slot_idx,
            slot_total=prog_slot_total,
            build_share=prog_build_share,
            ped_name=ped_name,
            lang=prog_lang,
            extra=extra,
        )

    ped_name = str(manifest["ped_name"])
    ped_format = str(manifest["ped_format"])
    skeleton_yft_path = project_paths.to_host_path(manifest["skeleton_yft"])
    atlas_manifest = json.loads(project_paths.to_host_path(manifest["atlas_manifest"]).read_text(encoding="utf-8"))
    ma_plan_path = project_paths.to_host_path(manifest["ma_plan_path"]) if manifest.get("ma_plan_path") else None
    ma_plan = (
        json.loads(ma_plan_path.read_text(encoding="utf-8"))
        if ma_plan_path and ma_plan_path.is_file()
        else {"loaded": False}
    )
    if isinstance(ma_plan, dict):
        for list_key in ("base_fbx_paths", "extra_fbx_paths"):
            if isinstance(ma_plan.get(list_key), list):
                ma_plan[list_key] = [str(project_paths.to_host_path(item)) for item in ma_plan[list_key]]
        for inst_item in ma_plan.get("fbx_instances", ()) or ():
            if isinstance(inst_item, dict) and inst_item.get("fbx_path"):
                inst_item["fbx_path"] = str(project_paths.to_host_path(inst_item["fbx_path"]))
        for item_key in ("scene_path", "assets_root"):
            if ma_plan.get(item_key):
                ma_plan[item_key] = str(project_paths.to_host_path(ma_plan[item_key]))

    def _clear_scene() -> None:
        for obj_item in list(bpy.data.objects):
            bpy.data.objects.remove(obj_item, do_unlink=True)
        for mesh_blk in list(bpy.data.meshes):
            bpy.data.meshes.remove(mesh_blk)
        for arm_blk in list(bpy.data.armatures):
            bpy.data.armatures.remove(arm_blk)
        for mat_blk in list(bpy.data.materials):
            bpy.data.materials.remove(mat_blk)

    _clear_scene()

    comp_all_keys: List[str] = []
    comp_primary_keys: List[str] = []
    if ped_format == "componentpeds" and manifest.get("vanilla_ped_ydd"):
        comp_all_keys, comp_primary_keys = _inspect_componentped_drawable_keys(
            project_paths.to_host_path(manifest["vanilla_ped_ydd"]),
            str(manifest.get("primary_component") or "uppr"),
        )

    # 1. Import target GTA V ped .yft skeleton
    bpy.ops.sollumz.import_assets(
        directory=str(skeleton_yft_path.parent) + os.sep,
        files=[{"name": skeleton_yft_path.name}],
    )
    ped_armature = (
        bpy.data.objects.get(skeleton_yft_path.stem)
        or bpy.data.objects.get(ped_name)
        or next((arm_cand for arm_cand in bpy.data.objects if arm_cand.type == "ARMATURE"), None)
    )
    if ped_armature is None:
        raise RuntimeError(f"Failed importing skeleton .yft: {skeleton_yft_path}")

    for temp_name in (f"{skeleton_yft_path.stem}.mesh", f"{ped_name}.mesh", "SKEL_ROOT"):
        temp_obj = bpy.data.objects.get(temp_name)
        if temp_obj is not None:
            bpy.data.objects.remove(temp_obj, do_unlink=True)

    yft_metrics = _compute_target_yft_pose_metrics(ped_armature)

    target_bones = {
        "SKEL_ROOT",
        "SKEL_Pelvis",
        "SKEL_Spine_Root",
        "SKEL_Spine0",
        "SKEL_Spine1",
        "SKEL_Spine2",
        "SKEL_Spine3",
        "SKEL_Neck_1",
        "SKEL_Head",
        "SKEL_L_Clavicle",
        "SKEL_L_UpperArm",
        "SKEL_L_Forearm",
        "SKEL_L_Hand",
        "SKEL_R_Clavicle",
        "SKEL_R_UpperArm",
        "SKEL_R_Forearm",
        "SKEL_R_Hand",
        "SKEL_L_Thigh",
        "SKEL_L_Calf",
        "SKEL_L_Foot",
        "SKEL_L_Toe0",
        "SKEL_R_Thigh",
        "SKEL_R_Calf",
        "SKEL_R_Foot",
        "SKEL_R_Toe0",
        "FACIAL_facialRoot",
    }
    jaw_bone_name = next(
        (
            cand_jaw
            for cand_jaw in ("FACIAL_jaw", "FACIAL_C_Jaw", "FB_Jaw_000")
            if cand_jaw in ped_armature.data.bones
        ),
        None,
    )
    if jaw_bone_name is not None:
        target_bones.add(jaw_bone_name)
    for side_code in ("L", "R"):
        for finger_idx in range(5):
            for seg_idx in range(3):
                target_bones.add(f"SKEL_{side_code}_Finger{finger_idx}{seg_idx}")
    target_bones.update(hand_skeleton_helper.EXTRA_ARM_HELPER_BONES)
    target_bones.update(thigh_bone for thigh_bone in hand_skeleton_helper.EXTRA_THIGH_HELPER_BONES if thigh_bone in ped_armature.data.bones)

    eye_blink_mode = str(manifest.get("eye_blink", "auto")).lower()
    eye_blink_strength = float(manifest.get("eye_blink_strength", 0.80))
    mouth_open_strength = eye_blink_helper.parse_mouth_open_strength(
        manifest.get("mouth_open_strength"),
        default=eye_blink_helper.DEFAULT_MOUTH_OPEN_STRENGTH,
    )
    blink_anchors = (
        eye_blink_helper.capture_eyelid_blink_anchors(ped_armature)
        if eye_blink_mode != "off"
        else {}
    )
    target_bones, stripped_leaves = eye_blink_helper.prepare_ydd_blink_bone_set(
        target_bones,
        enable_eye_blink=(eye_blink_mode != "off"),
        custom_bone_count=physbone_helper.MAX_CUSTOM_PHYSBONES_PER_PED,
    )
    if ped_format == "componentpeds":
        # Street peds skin by the vanilla bone indices: keep every vanilla bone, custom bones go after them.
        target_bones = {bone_item.name for bone_item in ped_armature.data.bones}
        stripped_leaves = 0
    if stripped_leaves > 0:
        print(f"[EyeBlink] Trimmed {stripped_leaves} unskinned hand leaf bones for <=128 bone limit", flush=True)

    bpy.context.view_layer.objects.active = ped_armature
    bpy.ops.object.mode_set(mode="EDIT")
    for edit_bone in list(ped_armature.data.edit_bones):
        if edit_bone.name not in target_bones:
            ped_armature.data.edit_bones.remove(edit_bone)
    bpy.ops.object.mode_set(mode="OBJECT")

    # 2. Import VRChat avatar FBX and bake Modular Avatar + blendshapes
    source_fbx = str(project_paths.to_host_path(manifest["source_fbx"]))
    before_objs = {obj_item.name for obj_item in bpy.data.objects}
    err_helper.import_fbx_safely(bpy, filepath=source_fbx)
    src_armature = next(
        (
            obj_item
            for obj_item in bpy.data.objects
            if obj_item.name not in before_objs and obj_item.type == "ARMATURE"
        ),
        None,
    )
    if src_armature is None:
        src_armature = next(
            (obj_item for obj_item in bpy.data.objects if obj_item.type == "ARMATURE" and obj_item != ped_armature),
            None,
        )
    if src_armature is None:
        raise RuntimeError(f"Could not find imported avatar armature in {source_fbx}")

    _emit_blender(0.45, "blender_import")
    ma_summary: Dict[str, Any] = {}
    if ma_plan.get("loaded"):
        ma_summary = modular_avatar_helper.apply_modular_avatar_plan_in_blender(
            bpy,
            src_armature,
            ma_plan,
            import_extra_fbx=True,
            primary_base_fbx=source_fbx,
        )

    disabled_lower = {str(name).strip().lower() for name in (manifest.get("disabled_meshes") or ())}
    active_meshes: List[Any] = []
    for obj_item in bpy.data.objects:
        if obj_item.type != "MESH" or obj_item == ped_armature:
            continue
        clean_low = _strip_object_base_name(obj_item.name).lower()
        if clean_low in disabled_lower:
            continue
        active_meshes.append(obj_item)

    if not active_meshes:
        raise RuntimeError(f"No active meshes remained in {source_fbx}")

    blendshape_weights = dict(manifest.get("blendshape_weights") or {})
    if blendshape_weights:
        blendshape_helper.apply_blendshapes_to_blender_scene(bpy, blendshape_weights)
    if ma_plan.get("loaded"):
        ma_sync_res = blendshape_helper.apply_ma_shape_changers_and_syncs(bpy, ma_plan)
        if ma_sync_res["set_applied"] or ma_sync_res["synced_blendshapes"]:
            print(
                f"[MA Blendshapes] Applied {ma_sync_res['set_applied']} ShapeChanger Set key(s) "
                f"and synced {ma_sync_res['synced_blendshapes']} BlendshapeSync target(s).",
                flush=True,
            )

    import u2r_morph_export  # menu items that load hidden are exported but must not count for height
    import u2r_particle_export
    import u2r_collider_export
    import u2r_view_point
    import u2r_blink_source

    anim_info = manifest.get("animator_runtime") if isinstance(manifest.get("animator_runtime"), dict) else {}
    anim_manifest_file = str(anim_info.get("manifest_path") or "")
    anim_shapes = u2r_morph_export.load_animated_shapes(project_paths.to_host_path(anim_manifest_file)) if anim_manifest_file else {}
    import u2r_pose_shapes  # the Unity-baked starting state of meshes moved by bones the game has not
    pose_bake = anim_info.get("ndmf_bake") or anim_info.get("collider_bake")  # none for an avatar given as a ZIP
    u2r_pose_shapes.apply_pose_shapes(mathutils, project_paths.to_host_path(pose_bake) if pose_bake else None,
                                      active_meshes, bpy, src_armature)
    has_toggle_items = any(bool(obj_item.get(u2r_morph_export.TOGGLE_PROP)) for obj_item in active_meshes)
    if has_toggle_items:
        reset_shrink = 0
        for skin_obj in active_meshes:
            if not blendshape_helper.is_body_or_face_skin_mesh(skin_obj):
                continue
            skin_keys = getattr(skin_obj.data, "shape_keys", None)
            if not skin_keys:
                continue
            animated_for_mesh = {name.lower() for name in (anim_shapes.get(_strip_object_base_name(skin_obj.name).lower()) or ())}
            for key_block in skin_keys.key_blocks[1:]:
                if (
                    blendshape_helper.is_manual_shrink_shape_key(key_block.name)
                    and key_block.name.lower() not in animated_for_mesh
                    and float(key_block.value) > 0.001
                ):
                    key_block.value = 0.0
                    reset_shrink += 1
        if reset_shrink:
            bpy.context.view_layer.update()
            print(
                f"[Body] Preserved skin under toggleable clothing: reset {reset_shrink} Shrink key(s) and skipped Shrink face cull.",
                flush=True,
            )

    _pose_avatar_arms_to_gtav_apose(
        bpy, mathutils, src_armature, target_drop_deg=float(yft_metrics["arm_drop_deg"])
    )
    leg_turn_deg = _pose_avatar_legs_to_gtav_stance(bpy, mathutils, src_armature, yft_metrics.get("leg_splay_deg"))

    scale_factor, z_offset = _compute_universal_scale_and_offset(
        bpy, src_armature, [obj for obj in active_meshes if not u2r_morph_export.loads_hidden(obj)], yft_metrics
    )
    print(
        f"[Scale] Computed scale={scale_factor:.4f}, z_offset={z_offset:.4f} "
        f"(ground={yft_metrics['ground_z']:.4f}, head={yft_metrics['head_z']:.4f}, arm={yft_metrics['arm_drop_deg']:.1f}deg, leg_turn={leg_turn_deg:.1f}deg)",
        flush=True,
    )

    body_obj, blink_candidates = eye_blink_helper.select_jaw_and_blink_candidates(
        active_meshes
    )
    body_jaw_mask = _extract_case_insensitive_jaw_weights(body_obj)
    body_jaw_weights = (
        body_jaw_mask
        if abs(mouth_open_strength - eye_blink_helper.DEFAULT_MOUTH_OPEN_STRENGTH) < 1e-6
        else _extract_case_insensitive_jaw_weights(
            body_obj, mouth_open_strength=mouth_open_strength
        )
    )

    blink_body_obj = body_obj
    blink_rig_data: Dict[str, Any] = {"enabled": False, "reason": "no_candidates"}
    for cand_idx, cand_obj in enumerate(blink_candidates):
        cand_jaw = body_jaw_mask if cand_obj == body_obj else _extract_case_insensitive_jaw_weights(cand_obj)
        cand_weights = (
            blendshape_weights.get(cand_obj.name)
            or blendshape_weights.get(_strip_object_base_name(cand_obj.name))
            or blendshape_weights.get("Body", {})
        )
        cand_res = eye_blink_helper.extract_body_eyelid_blink_rig_data(
            bpy,
            cand_obj,
            eye_blink_mode=eye_blink_mode,
            shape_weights=cand_weights,
            exclude_vert_indices=cand_jaw.keys(),
        )
        if cand_idx == 0:
            blink_rig_data = cand_res
        if cand_res.get("enabled"):
            blink_body_obj = cand_obj
            blink_rig_data = cand_res
            print(
                f"[EyeBlink] Extracted eyelid rig from '{cand_obj.name}' (key={cand_res.get('shape_key')})",
                flush=True,
            )
            break
    if not blink_rig_data.get("enabled") and eye_blink_mode != "off":
        print(
            f"[EyeBlink] Skipped eyelid rig ({blink_rig_data.get('reason', 'unknown')})",
            flush=True,
        )

    # 3. Load resolved PhysBones config and resolve chains against current armature
    pb_cfg = physbone_helper.load_physbone_config(project_paths.to_host_path(manifest["physbones_cfg"]))
    pb_chain_specs, pb_parent_map, _pb_custom_names, pb_bone_map_lower = (
        physbone_helper.build_chain_specs_from_config(pb_cfg)
    )
    import u2r_chain_joints
    import u2r_rider_reach  # a borrowed chain only carries what lies within its reach

    posed = {pose_item.name.lower(): pose_item for pose_item in src_armature.pose.bones}

    def _rest_place(bone_name: str):
        found = u2r_chain_joints.find_source_bone(posed, bone_name)
        return None if found is None else tuple(src_armature.matrix_world @ found.head)

    verified_bones = u2r_rider_reach.release_and_reparent(
        pb_bone_map_lower, pb_cfg, pb_chain_specs, _rest_place, src_armature, ped_armature, scale_factor, z_offset, physbone_helper.PARENT_BONE_TAGS)
    import u2r_hanging_pieces  # an arm strap left without bones hangs with the lowered arm

    u2r_hanging_pieces.hang_loose_pieces(
        bpy, mathutils, src_armature, pb_cfg.get("hanging"),
        lambda name: u2r_chain_joints.find_source_bone(posed, name), _find_humanoid_bone,
    )

    import u2r_constraints_layer
    constraint_plan = u2r_constraints_layer.prepare_blender_constraint_plan(
        manifest, project_paths, src_armature, ped_armature, pb_bone_map_lower, pb_chain_specs, target_bones, eye_blink_mode, ped_format,
        lambda bname: _resolve_universal_target_bone(bname, "", pb_bone_map_lower, src_parent_lookup=None, verified_bones=verified_bones),
    )
    con_weight_splits = constraint_plan.get("weight_splits") or {}
    con_alloc_map = constraint_plan.get("allocated_map_lower") or {}

    # 4. Evaluate meshes, strip face alpha overlays, remap UVs/weights into GTA V space
    depsgraph_eval = bpy.context.evaluated_depsgraph_get()
    processed_objs: List[Any] = []
    parsed_mats = atlas_manifest.get("all_parsed_materials") or {}
    parsed_mats_by_path = {
        str(info.get("mat_path", "") or "").replace("\\", "/").lower(): info
        for info in parsed_mats.values()
        if isinstance(info, dict) and info.get("mat_path")
    }
    uv_regions_by_mat = atlas_manifest.get("materials") or {}
    uv_regions_by_mat_path = {
        str(key).replace("\\", "/").lower(): val
        for key, val in (atlas_manifest.get("materials_by_path") or {}).items()
    }
    uv_regions_by_stem = atlas_manifest.get("textures_by_stem") or {}
    default_region = (
        next(iter(uv_regions_by_mat.values()), None)
        or next(iter(uv_regions_by_stem.values()), None)
        or {"u_offset": 0.0, "v_offset": 0.0, "u_scale": 1.0, "v_scale": 1.0}
    )
    ma_mesh_mats_map = ma_plan.get("mesh_materials") or {}
    ma_mesh_mats_lower = {str(mesh_key).strip().lower(): val for mesh_key, val in ma_mesh_mats_map.items() if mesh_key}
    tagged_mat_cache: Dict[Tuple[str, str], Any] = {}

    def _get_tagged_unity_mat(u_spec: Dict[str, Any], fallback_label: str) -> Any:
        u_path = str(u_spec.get("mat_path", "") or "").strip()
        u_name = str(u_spec.get("name", "") or "").strip() or fallback_label
        cache_key = (u_path.replace("\\", "/").lower(), u_name)
        cached_mat = tagged_mat_cache.get(cache_key)
        if cached_mat is not None:
            return cached_mat
        blender_mat = bpy.data.materials.new(name=f"vrc_{u_name[:40]}")
        blender_mat["vrc2gtav_mat_path"] = u_path
        blender_mat["vrc2gtav_mat_name"] = u_name
        tagged_mat_cache[cache_key] = blender_mat
        return blender_mat

    import u2r_loose_verts

    morph_capture = u2r_morph_export.U2RMorphCapture(bpy, anim_shapes)

    for src_obj in active_meshes:
        eval_obj = src_obj.evaluated_get(depsgraph_eval)
        new_mesh = bpy.data.meshes.new_from_object(eval_obj)

        unity_mats_list: List[Dict[str, Any]] = []
        raw_mats_json = src_obj.get("vrc2gtav_unity_mats_json")
        if raw_mats_json:
            try:
                loaded_mats = json.loads(str(raw_mats_json))
                if isinstance(loaded_mats, list):
                    unity_mats_list = [item for item in loaded_mats if isinstance(item, dict)]
            except ValueError:
                pass
        if not unity_mats_list:
            base_obj_name = _strip_object_base_name(src_obj.name)
            fallback_list = ma_mesh_mats_map.get(base_obj_name) or ma_mesh_mats_lower.get(base_obj_name.lower()) or []
            unity_mats_list = [item for item in fallback_list if isinstance(item, dict)]

        bmesh_data = bmesh.new()
        bmesh_data.from_mesh(new_mesh)
        orig_vert_layer = bmesh_data.verts.layers.int.new("orig_vert_idx")
        for vert_counter, vert_elem in enumerate(bmesh_data.verts):
            vert_elem[orig_vert_layer] = vert_counter
        is_face_source = blender_hair_helper.is_face_mesh_or_material_candidate(src_obj, strip_suffix_func=_strip_object_base_name)
        artist_normals = blender_hair_helper.remember_corner_normals(new_mesh, bmesh_data) if is_face_source else {}

        blender_to_unity_slot = map_blender_slots_to_unity_submeshes(
            [poly_elem.material_index for poly_elem in bmesh_data.faces],
            len(src_obj.data.materials),
        )
        strip_indices = []
        for mat_idx, mat_slot in enumerate(src_obj.data.materials):
            unity_slot_idx = blender_to_unity_slot.get(mat_idx, mat_idx)
            u_spec = unity_mats_list[unity_slot_idx] if unity_slot_idx < len(unity_mats_list) else {}
            u_path_norm = str(u_spec.get("mat_path", "") or "").replace("\\", "/").lower()
            u_name = str(u_spec.get("name", "") or "").strip()
            mat_name_check = u_name or (mat_slot.name if mat_slot is not None else "")
            if not mat_name_check:
                continue
            mat_key = _strip_object_base_name(mat_name_check)
            mat_meta = (
                parsed_mats_by_path.get(u_path_norm)
                or parsed_mats.get(mat_key)
                or parsed_mats.get(mat_name_check)
                or {}
            )
            if blender_alpha_seam_layer.is_overlay_only_material(mat_meta) or (
                blendshape_helper.is_body_or_face_skin_mesh(src_obj)
                and "alpha" in mat_name_check.lower()
                and "hair" not in mat_name_check.lower()
            ):
                strip_indices.append(mat_idx)

        del_faces_set: set = set()
        if strip_indices:
            del_faces_set.update(
                face_elem for face_elem in bmesh_data.faces if face_elem.material_index in strip_indices
            )
        del_rules = blendshape_helper.collect_shape_deleted_vertex_rules(
            src_obj, ma_plan, allow_manual_shrink=not has_toggle_items
        )
        any_del_verts = del_rules["any_verts"]
        all_del_verts = del_rules["all_verts"]
        shape_culled_count = 0
        if len(bmesh_data.verts) == len(src_obj.data.vertices) and (any_del_verts or all_del_verts):
            for face_elem in bmesh_data.faces:
                if (any_del_verts and any(group_vert_elem[orig_vert_layer] in any_del_verts for group_vert_elem in face_elem.verts)) or (
                    all_del_verts and all(group_vert_elem[orig_vert_layer] in all_del_verts for group_vert_elem in face_elem.verts)
                ):
                    if face_elem not in del_faces_set:
                        shape_culled_count += 1
                    del_faces_set.add(face_elem)
        if shape_culled_count:
            print(
                f"[ShapeCull] '{src_obj.name}': culled {shape_culled_count} hidden/deleted face(s) "
                f"(MA Delete={len(any_del_verts)} verts, Shrink={len(all_del_verts)} verts).",
                flush=True,
            )
        if del_faces_set:
            bmesh.ops.delete(bmesh_data, geom=list(del_faces_set), context="FACES")
            del_verts = [vert_elem for vert_elem in bmesh_data.verts if not vert_elem.link_faces]
            if del_verts:
                bmesh.ops.delete(bmesh_data, geom=del_verts, context="VERTS")

        blender_alpha_seam_layer.tag_draw_order(bmesh_data)
        bmesh.ops.triangulate(bmesh_data, faces=bmesh_data.faces)
        for face_elem in bmesh_data.faces:
            face_elem.smooth = True
        bmesh_data.verts.ensure_lookup_table()
        kept_orig_indices = [vert_elem[orig_vert_layer] for vert_elem in bmesh_data.verts]
        bmesh_data.to_mesh(new_mesh)
        bmesh_data.free()
        new_mesh.update()

        if len(new_mesh.vertices) == 0:
            bpy.data.meshes.remove(new_mesh)
            continue

        blender_hair_helper.restore_corner_normals(new_mesh, artist_normals, kept_orig_indices)
        eval_world_mat = eval_obj.matrix_world
        for vert_item in new_mesh.vertices:
            world_coord = eval_world_mat @ vert_item.co
            vert_item.co.x = world_coord.x * scale_factor
            vert_item.co.y = world_coord.y * scale_factor
            vert_item.co.z = world_coord.z * scale_factor + z_offset
        new_mesh.update()
        morph_capture.capture(src_obj, new_mesh, kept_orig_indices, scale_factor)

        new_obj = bpy.data.objects.new(f"proc_{src_obj.name}", new_mesh)
        u2r_morph_export.carry_tag(src_obj, new_obj)
        bpy.context.collection.objects.link(new_obj)
        if is_face_source:
            blender_hair_helper.mark_face_source_polygons(new_mesh)
        elif new_mesh.has_custom_normals:
            bpy.context.view_layer.objects.active = new_obj
            bpy.ops.mesh.customdata_custom_splitnormals_clear()

        # Preserve Unity material assignments so every mesh/slot maps to its exact atlas tile
        kept_slots_map: Dict[int, int] = {}
        orig_poly_mats = [poly_elem.material_index for poly_elem in new_obj.data.polygons]
        src_is_skin_mesh = blendshape_helper.is_body_or_face_skin_mesh(src_obj)
        src_obj_label = _strip_object_base_name(src_obj.name)
        if src_obj.data.materials:
            new_obj.data.materials.clear()
            for old_idx, mat_item in enumerate(src_obj.data.materials):
                if old_idx in strip_indices:
                    continue
                kept_slots_map[old_idx] = len(new_obj.data.materials)
                if unity_mats_list:
                    unity_slot_idx = blender_to_unity_slot.get(old_idx, old_idx)
                    u_spec = unity_mats_list[min(unity_slot_idx, len(unity_mats_list) - 1)]
                    default_mat_label = mat_item.name if mat_item is not None else src_obj.name
                    tagged_mat = _get_tagged_unity_mat(u_spec, default_mat_label)
                    tagged_mat["vrc2gtav_src_skin"] = bool(tagged_mat.get("vrc2gtav_src_skin")) or src_is_skin_mesh
                    if not tagged_mat.get("vrc2gtav_src_obj_name"):
                        tagged_mat["vrc2gtav_src_obj_name"] = src_obj_label
                    new_obj.data.materials.append(tagged_mat)
                else:
                    if mat_item is not None:
                        mat_item["vrc2gtav_src_skin"] = bool(mat_item.get("vrc2gtav_src_skin")) or src_is_skin_mesh
                        if not mat_item.get("vrc2gtav_src_obj_name"):
                            mat_item["vrc2gtav_src_obj_name"] = src_obj_label
                    new_obj.data.materials.append(mat_item)
            for poly_elem, old_slot_idx in zip(new_obj.data.polygons, orig_poly_mats):
                poly_elem.material_index = kept_slots_map.get(old_slot_idx, 0)
        elif unity_mats_list:
            new_obj.data.materials.clear()
            tagged_mat = _get_tagged_unity_mat(unity_mats_list[0], src_obj.name)
            tagged_mat["vrc2gtav_src_skin"] = bool(tagged_mat.get("vrc2gtav_src_skin")) or src_is_skin_mesh
            tagged_mat["vrc2gtav_src_obj_name"] = src_obj_label
            new_obj.data.materials.append(tagged_mat)
            for poly_elem in new_obj.data.polygons:
                poly_elem.material_index = 0

        src_parent_lookup = {
            bone_item.name.lower(): bone_item.parent.name
            for bone_item in src_armature.data.bones
            if bone_item.parent is not None
        }
        vgroup_names_by_idx = {vgrp.index: vgrp.name for vgrp in src_obj.vertex_groups}
        vgroup_target_names = {
            vgrp.index: (con_alloc_map.get(vgrp.name.strip().lower()) or _resolve_universal_target_bone(
                vgrp.name, src_obj.name, pb_bone_map_lower,
                src_parent_lookup=src_parent_lookup, verified_bones=verified_bones))
            for vgrp in src_obj.vertex_groups
        }

        is_skirt_mesh = "skirt" in src_obj.name.lower() or "dress" in src_obj.name.lower()
        lower_source_name = src_obj.name.lower()
        is_head_mesh = src_obj == body_obj or any(
            tok in lower_source_name
            for tok in (
                "hair", "back", "side", "bang", "beret", "halo", "ear",
                "glasses", "pocky", "horn", "face", "head", "eyelash", "eyebrow",
            )
        )
        src_mesh_verts = src_obj.data.vertices
        src_vert_count = len(src_mesh_verts)
        new_mesh_verts = new_mesh.vertices
        new_vert_count = len(new_mesh_verts)
        pending_vgroup_batches: Dict[str, Dict[float, List[int]]] = {}
        weighted_rows: Dict[int, Dict[str, float]] = {}
        loose_rows: List[int] = []

        for new_idx, orig_idx in enumerate(kept_orig_indices):
            if is_skirt_mesh:
                vert_weight = _compute_soft_skirt_weights(
                    src_obj, orig_idx, new_mesh_verts[new_idx].co, vgroup_names_by_idx, vgroup_target_names, weight_splits=con_weight_splits,
                )
            else:
                vert_weight = {}
                if orig_idx < src_vert_count:
                    for grp_elem in src_mesh_verts[orig_idx].groups:
                        if grp_elem.weight > 0.001 and grp_elem.group in vgroup_target_names:
                            u2r_constraints_layer.accumulate_group_weight(
                                vert_weight, vgroup_names_by_idx.get(grp_elem.group, "").strip().lower(),
                                vgroup_target_names[grp_elem.group], grp_elem.weight, con_weight_splits,
                            )

            total_weight = sum(vert_weight.values())
            if total_weight > 0.0:
                inv_total_weight = 1.0 / total_weight
                weighted_rows[new_idx] = {name: weight_val * inv_total_weight for name, weight_val in vert_weight.items()}
            else:
                loose_rows.append(new_idx)

        # a vertex the artist left without weights follows its neighbour, not the pelvis (it stretched from the shoe)
        borrowed = u2r_loose_verts.borrow_weights(
            [tuple(vert.co) for vert in new_mesh_verts] if loose_rows else [], loose_rows, weighted_rows)
        for new_idx in loose_rows:
            if new_idx not in borrowed:  # nothing in this mesh has weights at all
                high = new_idx < new_vert_count and float(new_mesh_verts[new_idx].co.z) >= 0.45
                borrowed[new_idx] = {"SKEL_Head" if (is_head_mesh or high) else "SKEL_Pelvis": 1.0}
        for new_idx, row in (*weighted_rows.items(), *borrowed.items()):
            for tgt_name, weight_val in row.items():
                quant_weight = round(weight_val, 5)
                if quant_weight > 0.0:
                    pending_vgroup_batches.setdefault(tgt_name, {}).setdefault(quant_weight, []).append(new_idx)

        for tgt_name, weight_buckets in pending_vgroup_batches.items():
            vgroup = new_obj.vertex_groups.get(tgt_name) or new_obj.vertex_groups.new(name=tgt_name)
            for quant_weight, vert_indices in weight_buckets.items():
                vgroup.add(vert_indices, quant_weight, "REPLACE")

        if src_obj == body_obj and body_jaw_weights and jaw_bone_name is not None:
            jaw_grp = new_obj.vertex_groups.get(jaw_bone_name) or new_obj.vertex_groups.new(name=jaw_bone_name)
            head_grp = new_obj.vertex_groups.get("SKEL_Head") or new_obj.vertex_groups.new(name="SKEL_Head")
            jaw_batches: Dict[float, List[int]] = {}
            head_jaw_batches: Dict[float, List[int]] = {}
            for new_idx, orig_idx in enumerate(kept_orig_indices):
                if orig_idx in body_jaw_weights:
                    jaw_val = round(float(body_jaw_weights[orig_idx]), 5)
                    jaw_batches.setdefault(jaw_val, []).append(new_idx)
                    head_jaw_batches.setdefault(round(max(0.0, 1.0 - jaw_val), 5), []).append(new_idx)
            for quant_weight, vert_indices in jaw_batches.items():
                jaw_grp.add(vert_indices, quant_weight, "REPLACE")
            for quant_weight, vert_indices in head_jaw_batches.items():
                head_grp.add(vert_indices, quant_weight, "REPLACE")

        if src_obj == blink_body_obj and blink_rig_data.get("enabled"):
            eye_blink_helper.apply_eyelid_blink_weights_to_mesh(
                new_obj,
                blink_rig_data["weights_by_orig_vert"],
                kept_orig_vert_indices=kept_orig_indices,
            )

        processed_objs.append(new_obj)

    # 5. Relocate arm/hand/finger/leg bones + inject custom PhysBones & Blink bones
    hand_targets = hand_skeleton_helper.extract_avatar_arm_hand_targets(
        src_armature, scale_factor, z_offset,
        humanoid_names=hand_skeleton_helper.load_unity_humanoid_names(source_fbx),
    )
    hand_skeleton_helper.vet_neck_target(ped_armature, hand_targets)
    relocated_arms = hand_skeleton_helper.relocate_blender_armature_bones(
        ped_armature, hand_targets
    )
    print(f"[Skeleton] Relocated {relocated_arms} limb bones onto {ped_name}", flush=True)

    bpy.context.view_layer.update()
    source_bones_lower = {pose_item.name.lower(): pose_item for pose_item in src_armature.pose.bones}
    ped_world_mats = {
        bone_item.name: (ped_armature.matrix_world @ bone_item.matrix_local).copy()
        for bone_item in ped_armature.data.bones
    }

    def _map_world_mat(src_mat):
        loc = src_mat.translation
        tgt_loc = mathutils.Vector(
            (loc.x * scale_factor, loc.y * scale_factor, loc.z * scale_factor + z_offset)
        )
        return mathutils.Matrix.Translation(tgt_loc) @ src_mat.to_quaternion().to_matrix().to_4x4()

    def _resolve_pb_mat(src_bone_name: str):
        import u2r_chain_joints

        pose_item = u2r_chain_joints.find_source_bone(source_bones_lower, src_bone_name)
        if pose_item is None:
            return None
        return _map_world_mat(src_armature.matrix_world @ pose_item.matrix)

    bake_file = anim_info.get("ndmf_bake")
    particle_emitters = u2r_particle_export.place_on_blender_rig(
        project_paths.to_host_path(bake_file) if bake_file else None,
        src_armature, source_bones_lower, ped_armature, scale_factor, z_offset,
    )
    cloth_bake = bake_file or anim_info.get("collider_bake")
    morph_capture.cloth.place(project_paths.to_host_path(cloth_bake) if cloth_bake else None,
                              src_armature, source_bones_lower, ped_armature, scale_factor, z_offset)
    morph_capture.cloth.tag(processed_objs)

    # Prune any PhysBone chain whose mapped GTAV bones deform 0 vertices on the active Blender meshes
    # (catches forgotten loose dress PhysBones or outfits removed via alpha/transparent mesh strips).
    active_pb_vgroups_lower: set = set()
    for proc_obj in processed_objs:
        proc_vgroup_names_by_idx = {vgrp_obj.index: vgrp_obj.name.lower() for vgrp_obj in proc_obj.vertex_groups}
        for vert_item in proc_obj.data.vertices:
            for grp_elem in vert_item.groups:
                if grp_elem.weight > 0.001:
                    vgroup_name = proc_vgroup_names_by_idx.get(grp_elem.group, "")
                    if vgroup_name.startswith("pb_"):
                        active_pb_vgroups_lower.add(vgroup_name)
    kept_pb_specs = []
    skipped_unweighted_chains: List[str] = []
    for spec_item in pb_chain_specs:
        if any(bone_name.lower() in active_pb_vgroups_lower for bone_name in spec_item[3]):
            kept_pb_specs.append(spec_item)
        else:
            skipped_unweighted_chains.append(spec_item[0])
    if skipped_unweighted_chains:
        pb_chain_specs = kept_pb_specs
        skip_lower = {tok.lower() for tok in skipped_unweighted_chains}
        pb_cfg["chains"] = {
            chain_key: chain_cfg for chain_key, chain_cfg in pb_cfg.get("chains", {}).items() if chain_key.lower() not in skip_lower
        }
        print(
            f"[PhysBones] Pruned {len(skipped_unweighted_chains)} unweighted/loose chain(s) in Blender: "
            + ", ".join(skipped_unweighted_chains[:10])
            + (f", +{len(skipped_unweighted_chains) - 10} more" if len(skipped_unweighted_chains) > 10 else ""),
            flush=True,
        )

    custom_physbones, physbone_chain_records = physbone_helper.build_dynamic_physbone_chains(
        ped_armature=ped_armature,
        chain_specs=pb_chain_specs,
        parent_map=pb_parent_map,
        chain_cfgs=pb_cfg.get("chains", {}),
        source_world_mat_func=_resolve_pb_mat,
        ped_world_matrices=ped_world_mats,
    )

    for spec_item in pb_chain_specs:
        # how many Unity joints every game bone of the chain replaces (the runtime bends it accordingly)
        for chain_rec in (rec for rec in physbone_chain_records if rec["name"] == spec_item[1]):
            for bone_rec, upper, lower in zip(chain_rec["bones"], spec_item[2], spec_item[2][1:]):
                bone_rec["joints"] = u2r_chain_joints.count_joints(source_bones_lower, upper, lower)
    for chain_rec in physbone_chain_records:
        chain_rec["model"] = ped_name
    import fitted_garment_helper
    neck_meshes = [obj for obj in processed_objs if getattr(obj, "type", None) == "MESH" and getattr(obj, "data", None) is not None]
    fitted_garment_helper.hold_neck_hugging_chains(
        physbone_chain_records, physbone_helper.PARENT_BONE_TAGS["SKEL_Neck_1"],
        lambda names: fitted_garment_helper.neck_hug(neck_meshes, blendshape_helper.is_body_or_face_skin_mesh, names))
    import u2r_chain_variants
    swapped = u2r_chain_variants.attach_variant_lines(
        physbone_chain_records, pb_chain_specs, pb_cfg.get("chains", {}),
        lambda specs, cfgs: physbone_helper.build_dynamic_physbone_chains(
            ped_armature=ped_armature, chain_specs=specs, parent_map=pb_parent_map, chain_cfgs=cfgs,
            source_world_mat_func=_resolve_pb_mat, ped_world_matrices=ped_world_mats))
    if swapped:
        print(f"[PhysBones] {swapped} chain(s) swap their physics when the menu shows another hairstyle.", flush=True)
    if physbone_chain_records and bool(manifest.get("physbone_colliders", True)):
        try:
            collider_bake = bake_file or anim_info.get("collider_bake")
            placed_colliders, collider_links = u2r_collider_export.place_on_blender_rig(
                project_paths.to_host_path(collider_bake) if collider_bake else None,
                src_armature, source_bones_lower, ped_armature, scale_factor, z_offset,
            )
            colliding = u2r_collider_export.attach_to_chains(physbone_chain_records, pb_chain_specs, placed_colliders, collider_links)
            if colliding:
                print(f"[Colliders] {colliding} of {len(physbone_chain_records)} PhysBone chain(s) collide with the avatar's colliders.", flush=True)
        except Exception as collider_error:  # colliders are an extra: the chains keep working without them
            print(f"[Colliders] Skipped: {collider_error}", flush=True)

    # First-person viewpoint of the Avatar Descriptor, in the frame of the ped's head bone (GTAVView.ini)
    view_profile = None
    try:
        view_unity = u2r_view_point.resolve_view_position(manifest)
        if view_unity is not None:
            view_profile = u2r_view_point.compute_for_blender_rig(
                view_unity, src_armature, ped_armature, scale_factor, z_offset, _find_humanoid_bone, ma_summary.get("scene_fit"),
            )
        if view_profile is not None:
            print(f"[View] First-person viewpoint {view_profile['view']} in the head frame (descriptor {list(view_unity)}).", flush=True)
        else:
            print("[View] No usable Avatar Descriptor viewpoint: the game's own first-person camera stays.", flush=True)
    except Exception as view_error:  # an extra as well: the avatar works without it
        print(f"[View] Skipped: {view_error}", flush=True)

    if custom_physbones:
        hand_skeleton_helper.inject_custom_bones_into_blender_armature(
            ped_armature,
            custom_physbones,
            bone_tag_func=physbone_helper.compute_gtav_bone_tag,
        )
        target_bones.update(item["name"] for item in custom_physbones)
        print(
            f"[PhysBones] Injected {len(custom_physbones)} bones ({len(physbone_chain_records)} chains) for {ped_name}",
            flush=True,
        )

    # Guarantee no remapped vertex group references a skipped/missing PB_* bone.
    target_bones_lower = {bname.lower(): bname for bname in target_bones}
    pb_fallback_parents: Dict[str, str] = {}
    for _chain_key, _chain_gtav, _chain_source_bones, _chain_gtav_bones in pb_chain_specs:
        par_cand = pb_parent_map.get(_chain_gtav_bones[0], "SKEL_Pelvis") if _chain_gtav_bones else "SKEL_Pelvis"
        resolved_par = target_bones_lower.get(par_cand.lower(), "SKEL_Pelvis")
        for gtav_bone_name in _chain_gtav_bones:
            pb_fallback_parents[gtav_bone_name.lower()] = resolved_par
    # The eyelid blink bones are injected right below: their weights must survive this pass (street peds start from
    # the armature's bones, which do not hold them yet, and the fallback would bind the eyelids to the pelvis)
    pending_blink_bones = (
        {name.lower() for name in eye_blink_helper.EYELID_BLINK_BONES} if blink_rig_data.get("enabled") else set()
    )
    for proc_obj in processed_objs:
        missing_vgrps = [
            vgrp for vgrp in list(proc_obj.vertex_groups)
            if vgrp.name.lower() not in target_bones_lower and vgrp.name.lower() not in pending_blink_bones
            and vgrp.name.startswith("PB_")
        ]
        if not missing_vgrps:
            continue
        miss_idx_to_fallback = {
            missing_vgroup.index: pb_fallback_parents.get(missing_vgroup.name.lower(), "SKEL_Pelvis")
            for missing_vgroup in missing_vgrps
        }
        fallback_sums: Dict[str, Dict[int, float]] = {}
        for vert_elem in proc_obj.data.vertices:
            vert_idx = vert_elem.index
            for grp_elem in vert_elem.groups:
                fallback_bone_name = miss_idx_to_fallback.get(grp_elem.group)
                if fallback_bone_name is not None and grp_elem.weight > 0.0:
                    bone_vert_map = fallback_sums.setdefault(fallback_bone_name, {})
                    bone_vert_map[vert_idx] = bone_vert_map.get(vert_idx, 0.0) + float(grp_elem.weight)
        for fallback_bone_name, bone_vert_map in fallback_sums.items():
            fallback_vgroup = proc_obj.vertex_groups.get(fallback_bone_name) or proc_obj.vertex_groups.new(name=fallback_bone_name)
            weight_buckets: Dict[float, List[int]] = {}
            for vert_idx, weight_sum in bone_vert_map.items():
                quant_weight = round(weight_sum, 5)
                if quant_weight > 0.0:
                    weight_buckets.setdefault(quant_weight, []).append(vert_idx)
            for quant_weight, vert_indices in weight_buckets.items():
                fallback_vgroup.add(vert_indices, quant_weight, "ADD")
        for missing_vgroup in missing_vgrps:
            proc_obj.vertex_groups.remove(missing_vgroup)

    custom_blink_bones = []
    blink_profiles_to_merge = []
    if blink_rig_data.get("enabled"):
        custom_blink_bones = eye_blink_helper.build_blink_custom_bone_specs(
            ped_armature,
            blink_anchors=blink_anchors,
            blink_rig_data=blink_rig_data,
            world_scale=scale_factor,
            world_z_offset=z_offset,
        )
        if custom_blink_bones:
            hand_skeleton_helper.inject_custom_bones_into_blender_armature(
                ped_armature,
                custom_blink_bones,
                bone_tag_func=physbone_helper.compute_gtav_bone_tag,
            )
            target_bones.update(item["name"] for item in custom_blink_bones)
        bpy.context.view_layer.update()
        scaled_blink_deltas = eye_blink_helper.scale_eye_blink_deltas(
            blink_rig_data, scale_factor
        )
        # Who blinks at idle is read from the avatar like VRChat does it: the animator settled from its parameter defaults
        # (FaceEmo's blink, or a blink the avatar disables on purpose) or else the Avatar Descriptor's own auto blink
        procedural_blink = u2r_blink_source.procedural_blink_enabled(
            project_paths.to_host_path(anim_manifest_file) if anim_manifest_file else "",
            str(blink_rig_data.get("shape_key") or ""), bool(manifest.get("force_blink")), lambda line: print(line, flush=True))
        blink_prof = eye_blink_helper.build_blink_profile_for_ped(
            ped_armature,
            ped_name,
            scaled_blink_deltas,
            delta_rotations_world=blink_rig_data.get("rot_quats_world"),
            enabled=procedural_blink,
            max_blink=eye_blink_strength,
        )
        if blink_prof is not None:
            blink_profiles_to_merge.append(blink_prof)

    custom_constraint_bones, constraint_records = u2r_constraints_layer.finalize_in_blender_build(
        constraint_plan, ped_name, src_armature, ped_armature, processed_objs, pb_bone_map_lower, physbone_chain_records,
        lambda bname: _resolve_universal_target_bone(bname, "", pb_bone_map_lower, verified_bones=verified_bones), target_bones, scale_factor, z_offset,
    )
    if ped_format == "componentpeds" and not hand_skeleton_helper.bones_follow_yft_order(
        ped_armature, list(custom_physbones or ()) + list(custom_blink_bones) + list(custom_constraint_bones)
    ):
        # Street peds skin by bone index: a .ydd numbered differently from the .yft puts every custom weight on another bone
        raise RuntimeError("[Rigging] The .ydd bones are not in the order of the .yft skeleton: this street ped would skin the wrong bones.")

    # Remove source objects before joining
    for obj_item in list(bpy.data.objects):
        if obj_item != ped_armature and obj_item not in processed_objs:
            bpy.data.objects.remove(obj_item, do_unlink=True)

    uv_regions_lower = {key.lower(): val for key, val in uv_regions_by_mat.items()}
    resolved_mat_paths: Dict[str, str] = {}  # Path.resolve() hits the disk, and it ran for every polygon of every material

    def _resolve_mat_region(mat_obj: Any) -> Dict[str, Any]:
        if mat_obj is not None:
            u_path = str(mat_obj.get("vrc2gtav_mat_path", "") or "").replace("\\", "/").lower()
            if u_path:
                found_path = uv_regions_by_mat_path.get(u_path)
                if found_path is not None:
                    return found_path
                resolved_u = resolved_mat_paths.get(u_path)
                if resolved_u is None:
                    try:
                        resolved_u = str(Path(u_path).resolve()).replace("\\", "/").lower()
                    except (OSError, ValueError):  # ValueError: embedded NUL or an invalid path on Windows
                        resolved_u = ""
                    resolved_mat_paths[u_path] = resolved_u
                if resolved_u and resolved_u in uv_regions_by_mat_path:
                    return uv_regions_by_mat_path[resolved_u]
            u_name = str(mat_obj.get("vrc2gtav_mat_name", "") or "").strip()
            if u_name:
                found_u = uv_regions_by_mat.get(u_name) or uv_regions_lower.get(u_name.lower())
                if found_u is not None:
                    return found_u
        mat_name_raw = _strip_object_base_name(mat_obj.name) if mat_obj else ""
        low_name = mat_name_raw.lower()
        found = uv_regions_by_mat.get(mat_name_raw) or uv_regions_lower.get(low_name)
        if found is None:
            for key_tok, reg_val in uv_regions_by_stem.items():
                if key_tok in low_name or low_name in key_tok:
                    found = reg_val
                    break
        return found or default_region

    import outline_hull_layer  # optional lilToon inverted hull, counted by the poly budget below

    outline_hull_layer.add_outline_hull_faces(bpy, processed_objs, atlas_manifest.get("outline_hull") or {}, lambda mat_ref: str(mat_ref.get("vrc2gtav_mat_name", "") or "").strip() or _strip_object_base_name(mat_ref.name))
    # Mark objects containing double-sided materials BEFORE decimation so RPF7 poly
    # budget accounts for the 2x backface duplication performed below.
    for proc_obj in processed_objs:
        if getattr(proc_obj, "type", None) != "MESH" or getattr(proc_obj, "data", None) is None:
            continue
        obj_mats = list(proc_obj.data.materials)
        double_sided_poly_count = sum(
            1
            for poly_item in proc_obj.data.polygons
            if 0 <= poly_item.material_index < len(obj_mats)
            and bool(_resolve_mat_region(obj_mats[poly_item.material_index]).get("is_double_sided"))
        )
        proc_obj["vtoon_double_sided"] = double_sided_poly_count * 2 >= max(1, len(proc_obj.data.polygons))

    # 6. Join active meshes and map shader + 2x2/NxN Atlas UVs + ped blood decals
    enable_blood_decals = bool(manifest.get("blood_decals", True))

    def _unity_layer_queue(mesh_obj: Any) -> int:
        obj_mats = [mat_item for mat_item in mesh_obj.data.materials if mat_item is not None]
        return max((int(_resolve_mat_region(mat_item).get("render_queue", 2000) or 2000) for mat_item in obj_mats), default=2000)

    import fitted_garment_helper  # Unity's draw order for coinciding fitted cloth layers, as depth

    mesh_objs = [proc_obj for proc_obj in processed_objs if getattr(proc_obj, "type", None) == "MESH" and getattr(proc_obj, "data", None) is not None]
    skin_tight_names = fitted_garment_helper.find_skin_tight_garments(bpy, mesh_objs, blendshape_helper.is_body_or_face_skin_mesh)
    ped_damage_helper.enforce_ped_rpf7_poly_budget(
        bpy, processed_objs, enable_blood_decals=enable_blood_decals, ped_label=ped_name, lang=prog_lang,
        skin_tight_names=skin_tight_names,
    )
    blender_alpha_seam_layer.restore_draw_order(processed_objs)  # ped_alpha is drawn in face order

    # Unify UV layer names before join so Blender merges all UVs into "UVMap 0"
    for proc_obj in processed_objs:
        if getattr(proc_obj, "type", None) != "MESH" or getattr(proc_obj, "data", None) is None:
            continue
        mesh_uvs = proc_obj.data.uv_layers
        if not mesh_uvs:
            mesh_uvs.new(name="UVMap 0")
            continue
        primary_uv = mesh_uvs.active or mesh_uvs[0]
        for extra_uv in list(mesh_uvs):
            if extra_uv != primary_uv:
                mesh_uvs.remove(extra_uv)
        primary_uv.name = "UVMap 0"

    _emit_blender(0.54, "blender_weights")
    conformed_cloth_verts = conform_tight_torso_clothing_weights(
        processed_objs, ped_armature
    )
    if conformed_cloth_verts:
        print(
            f"[Rigging] Conformed {conformed_cloth_verts} upper-chest torso clothing vertices.",
            flush=True,
        )
    # After the chest conform: it lifts every torso garment to the same clearance over the skin
    mesh_objs = [proc_obj for proc_obj in processed_objs if getattr(proc_obj, "type", None) == "MESH" and getattr(proc_obj, "data", None) is not None
                 and not u2r_morph_export.loads_hidden(proc_obj)]
    fitted_garment_helper.separate_fitted_layers(
        bpy, mesh_objs, blendshape_helper.is_body_or_face_skin_mesh, _unity_layer_queue, tight_names=skin_tight_names,
    )

    if not processed_objs:
        raise RuntimeError(
            f"[Rigging] No mesh with geometry is left to export for {ped_name}: every avatar mesh was skipped (zero vertices)."
        )
    bpy.ops.object.select_all(action="DESELECT")
    for proc_obj in processed_objs:
        proc_obj.select_set(True)
    bpy.context.view_layer.objects.active = processed_objs[0]
    bpy.ops.object.join()
    joined_mesh_obj = processed_objs[0]
    joined_mesh_obj.name = "SKEL_ROOT"

    welded_midline_pairs = blender_hair_helper.weld_symmetry_midline_seams(
        joined_mesh_obj, respect_atlas_tiles=False
    )
    if welded_midline_pairs:
        print(
            f"[VToon] Welded {welded_midline_pairs} X=0 symmetry seam vertex pairs.",
            flush=True,
        )

    for poly_face in joined_mesh_obj.data.polygons:
        poly_face.use_smooth = True
    joined_mesh_obj.data.update()

    valid_arm_bones = {bone_item.name for bone_item in ped_armature.data.bones}
    for vgroup in list(joined_mesh_obj.vertex_groups):
        if vgroup.name not in valid_arm_bones:
            joined_mesh_obj.vertex_groups.remove(vgroup)

    fallback_head_vgrp = joined_mesh_obj.vertex_groups.get("SKEL_Head") or joined_mesh_obj.vertex_groups.new(name="SKEL_Head")
    fallback_pelvis_vgrp = joined_mesh_obj.vertex_groups.get("SKEL_Pelvis") or joined_mesh_obj.vertex_groups.new(name="SKEL_Pelvis")
    for vert_item in joined_mesh_obj.data.vertices:
        total_vert_weight = sum(grp_item.weight for grp_item in vert_item.groups)
        if total_vert_weight < 1e-4:
            if float(vert_item.co.z) >= 0.45:
                fallback_head_vgrp.add([vert_item.index], 1.0, "REPLACE")
            else:
                fallback_pelvis_vgrp.add([vert_item.index], 1.0, "REPLACE")

    bpy.context.view_layer.objects.active = joined_mesh_obj
    bpy.ops.object.vertex_group_limit_total(limit=4)
    bpy.ops.object.vertex_group_normalize_all()

    atlas_img = bpy.data.images.load(str(project_paths.to_host_path(manifest["atlas_png"])))
    norm_host_path = project_paths.to_host_path(manifest["normal_png"])
    spec_host_path = project_paths.to_host_path(manifest["spec_png"])
    flat_norm_dds_path = norm_host_path.with_name(f"{ped_name}_alpha_flat_normal.dds")
    flat_spec_dds_path = spec_host_path.with_name(f"{ped_name}_alpha_flat_spec.dds")
    blender_hair_helper.ensure_solid_rgba_dds(
        flat_norm_dds_path, rgba_color=(128, 128, 255, 255), size=32
    )
    blender_hair_helper.ensure_solid_rgba_dds(
        flat_spec_dds_path, rgba_color=(0, 0, 0, 255), size=32
    )
    norm_img = bpy.data.images.load(str(flat_norm_dds_path), check_existing=True)
    spec_img = bpy.data.images.load(str(flat_spec_dds_path), check_existing=True)
    bump_dds_raw = str(manifest.get("bump_dds") or atlas_manifest.get("bump_dds") or "").strip()
    spec_dds_raw = str(manifest.get("spec_dds") or atlas_manifest.get("spec_dds") or "").strip()
    ped_bump_path = project_paths.to_host_path(bump_dds_raw) if bump_dds_raw else flat_norm_dds_path
    ped_spec_path = project_paths.to_host_path(spec_dds_raw) if spec_dds_raw else flat_spec_dds_path
    ped_norm_img = bpy.data.images.load(str(ped_bump_path), check_existing=True) if ped_bump_path.is_file() else norm_img
    ped_spec_img = bpy.data.images.load(str(ped_spec_path), check_existing=True) if ped_spec_path.is_file() else spec_img
    for img_obj in (norm_img, spec_img, ped_norm_img, ped_spec_img):
        if hasattr(img_obj, "colorspace_settings"):
            img_obj.colorspace_settings.name = "Non-Color"
    shader_bumpiness = float(manifest.get("shader_bumpiness") or atlas_manifest.get("shader_bumpiness") or 0.0)
    shader_spec_int = float(manifest.get("shader_specular_intensity") or atlas_manifest.get("shader_specular_intensity") or 0.0)
    shader_spec_falloff = float(manifest.get("shader_specular_falloff") or atlas_manifest.get("shader_specular_falloff") or 1.0)
    print(
        f"[Materials] Ped aux maps: bump={ped_norm_img.name}{list(ped_norm_img.size)} (b={shader_bumpiness:.2f}), "
        f"spec={ped_spec_img.name}{list(ped_spec_img.size)} (s={shader_spec_int:.2f}, f={shader_spec_falloff:.1f})",
        flush=True,
    )

    ped_shader_mat = ped_damage_helper.create_ped_material(
        create_shader,
        f"{ped_name}_atlas",
        enable_blood_decals=enable_blood_decals,
        diffuse_image=atlas_img,
        bump_image=ped_norm_img,
        spec_image=ped_spec_img,
        embed_bump_spec=True,
        bumpiness=shader_bumpiness,
        specular_intensity=shader_spec_int,
        specular_falloff=shader_spec_falloff,
        specular_fresnel=ped_damage_helper.DEFAULT_ANIME_SPECULAR_FRESNEL,
        detail_settings=(0.0, 0.0, 0.0),
        stubble_control=(0.0, 0.0),
        micromovement_global_params=(0.0, 0.0, 0.0, 0.0),
    )
    cutout_shader_mat = None
    alpha_shader_mat = None

    slot_regions: Dict[int, Dict[str, Any]] = {}
    slot_roles: Dict[int, str] = {}
    double_sided_slots: List[int] = []
    transparent_orig_slots: set[int] = set()
    hair_slots: set[int] = set()
    for slot_idx, mat_item in enumerate(joined_mesh_obj.data.materials):
        u_name_slot = str(mat_item.get("vrc2gtav_mat_name", "") or "").strip() if mat_item else ""
        mat_name_raw = u_name_slot or (_strip_object_base_name(mat_item.name) if mat_item else "")
        resolved_reg = _resolve_mat_region(mat_item)
        slot_regions[slot_idx] = resolved_reg
        alpha_mode = str(resolved_reg.get("alpha_mode", "opaque"))
        slot_roles[slot_idx] = blender_hair_helper.classify_skin_material_role(
            mat_name_raw,
            source_obj_name=str(mat_item.get("vrc2gtav_src_obj_name", "") or "") if mat_item else "",
            diffuse_src=str(resolved_reg.get("diffuse_src", "") or ""),
            alpha_mode=alpha_mode,
            is_skin_source_obj=bool(mat_item.get("vrc2gtav_src_skin")) if (mat_item and "vrc2gtav_src_skin" in mat_item) else None,
        )
        if resolved_reg.get("is_double_sided"):
            double_sided_slots.append(slot_idx)
        src_obj_name = str(mat_item.get("vrc2gtav_src_obj_name", "") or "") if mat_item else ""
        if unity_hair_helper.needs_strict_alpha_split(mat_name_raw, str(resolved_reg.get("mat_path", "") or ""), src_obj_name):
            hair_slots.add(slot_idx)
        elif alpha_mode == "transparent":
            print(f"[VToon] Garment alpha split ({blender_hair_helper.GARMENT_TRANSLUCENT_ALPHA}) for '{mat_name_raw}' / '{src_obj_name}'", flush=True)

        if alpha_mode == "transparent" and slot_roles[slot_idx] not in ("face", "body_skin"):
            transparent_orig_slots.add(slot_idx)
            if alpha_shader_mat is None:
                alpha_shader_mat = ped_damage_helper.create_ped_alpha_material(
                    create_shader,
                    f"{ped_name}_hair_alpha",
                    diffuse_image=atlas_img,
                    bump_image=norm_img,
                    spec_image=ped_spec_img,
                    embed_bump_spec=True,
                    bumpiness=0.0,
                    specular_intensity=shader_spec_int,
                    specular_falloff=shader_spec_falloff,
                    specular_fresnel=ped_damage_helper.DEFAULT_ANIME_SPECULAR_FRESNEL,
                )
                if hasattr(alpha_shader_mat, "blend_method"):
                    alpha_shader_mat.blend_method = "BLEND"
                if hasattr(alpha_shader_mat, "shadow_method"):
                    alpha_shader_mat.shadow_method = "NONE"
                if hasattr(alpha_shader_mat, "use_backface_culling"):
                    alpha_shader_mat.use_backface_culling = False
            joined_mesh_obj.data.materials[slot_idx] = ped_shader_mat
        elif alpha_mode == "cutout":
            if cutout_shader_mat is None:
                cutout_shader_mat = ped_damage_helper.create_ped_hair_cutout_material(
                    create_shader,
                    f"{ped_name}_hair_cutout",
                    diffuse_image=atlas_img,
                    bump_image=norm_img,
                    spec_image=spec_img,
                    embed_bump_spec=True,
                )
            joined_mesh_obj.data.materials[slot_idx] = cutout_shader_mat
        else:
            joined_mesh_obj.data.materials[slot_idx] = ped_shader_mat

    poly_roles = blender_hair_helper.apply_atlas_uv_and_alpha_routing(
        joined_mesh_obj,
        slot_regions=slot_regions,
        slot_roles=slot_roles,
        double_sided_slots=double_sided_slots,
        transparent_orig_slots=transparent_orig_slots,
        alpha_shader_mat=alpha_shader_mat,
        atlas_img=atlas_img,
        default_region=default_region,
        hair_slots=hair_slots,
    )

    ped_damage_res = ped_damage_helper.apply_ped_damage_attributes_in_blender(
        bpy,
        joined_mesh_obj,
        ped_armature,
        enable_blood_decals=enable_blood_decals,
    )
    print(f"[PedDamage] {ped_damage_res}", flush=True)

    # Apply spherical anime face normals & smooth neck skin normals dynamically anchored to SKEL_Head / SKEL_Neck_1
    normal_stats = blender_hair_helper.apply_face_and_neck_split_normals(
        joined_mesh_obj,
        ped_armature,
        poly_roles,
    )
    print(
        f"[Normals] Smoothed anime face ({normal_stats['face_loops']}) and neck skin "
        f"({normal_stats['neck_loops']}) loops across {normal_stats['reset_loops']} non-face loops; "
        f"kept the mesh's own head normals on {normal_stats['artist_loops']} face-mesh skin loops.",
        flush=True,
    )

    import sollumz.ydr.ydrexport as ydrexport
    ydrexport.triangulate_mesh = lambda mesh_data: mesh_data
    blender_hair_helper.split_oversized_material_geometries(
        joined_mesh_obj, max_vertices_per_chunk=30000
    )

    # Save debuggable assembled .blend before Sollumz export
    _emit_blender(0.62, "blender_damage")
    assembled_blend = project_paths.to_host_path(manifest["assembled_blend"])
    assembled_blend.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(assembled_blend))

    # 7. Export Sollumz Drawable Dictionary (.ydd)
    all_custom_yft_bones = list(custom_physbones or ()) + list(custom_blink_bones) + list(custom_constraint_bones)
    custom_name_set = {item["name"] for item in all_custom_yft_bones}
    for arm_bone in ped_armature.data.bones:
        if arm_bone.name not in custom_name_set:
            set_recommended_bone_properties(arm_bone)

    exported_dir = os.path.join(str(project_paths.to_host_path(manifest["exported_models_dir"])), "")
    os.makedirs(exported_dir, exist_ok=True)

    def _export_ydd_with_rpf7_guard(
        target_ydd_name: str, dict_empty: Any, mesh_targets: Sequence[Any]
    ) -> None:
        ydd_out = Path(exported_dir) / f"{target_ydd_name}.ydd"
        for attempt_idx in range(3):
            if attempt_idx == 0:
                _emit_blender(0.68, "blender_export")
            else:
                _emit_blender(min(0.86, 0.72 + 0.06 * attempt_idx), "blender_retry")
            bpy.ops.object.select_all(action="DESELECT")
            dict_empty.select_set(True)
            bpy.context.view_layer.objects.active = dict_empty
            export_xml_enabled = bool(manifest.get("export_xml")) or (
                str(os.environ.get("VRC2GTAV_EXPORT_XML", "")).strip().lower() in ("1", "true", "yes")
            )
            bpy.ops.sollumz.export_assets(
                directory=exported_dir,
                direct_export=True,
                use_custom_settings=True,
                target_versions={"GEN8"},
                target_formats=({"NATIVE", "CWXML"} if export_xml_enabled else {"NATIVE"}),
                limit_to_selected=False,
            )
            if not ydd_out.is_file() or ydd_out.stat().st_size <= 16_400_000 or attempt_idx >= 2:
                break
            cur_bytes = ydd_out.stat().st_size
            trim_ratio = max(0.35, min(0.88, (15_000_000.0 / float(cur_bytes)) * 0.90))
            print(
                f"[RPF7 Guard] {ydd_out.name} is {cur_bytes / 1048576.0:.2f} MiB (> 16 MiB); decimating by {trim_ratio:.2f} (attempt {attempt_idx + 1}/2)...",
                flush=True,
            )
            import bmesh

            for mesh_tgt in mesh_targets:
                if mesh_tgt is None or getattr(mesh_tgt.data, "shape_keys", None):
                    continue
                bpy.context.view_layer.objects.active = mesh_tgt
                dec_mod = mesh_tgt.modifiers.new("Rpf7SizeGuardDecimate", "DECIMATE")
                blender_hair_helper.configure_rpf7_decimate_modifier(
                    dec_mod, mesh_tgt, trim_ratio
                )
                bpy.ops.object.modifier_move_to_index(modifier=dec_mod.name, index=0)
                bpy.ops.object.modifier_apply(modifier=dec_mod.name)
                if any(len(poly.vertices) != 3 for poly in mesh_tgt.data.polygons):
                    bmesh_temp = bmesh.new()
                    bmesh_temp.from_mesh(mesh_tgt.data)
                    bmesh.ops.triangulate(bmesh_temp, faces=bmesh_temp.faces)
                    bmesh_temp.to_mesh(mesh_tgt.data)
                    bmesh_temp.free()
                mesh_tgt.data.update()
        if ydd_out.is_file() and ydd_out.stat().st_size > ped_damage_helper.RPF7_MAX_RESOURCE_BYTES:
            import vrc2gtav_i18n as project_i18n

            raise RuntimeError(project_i18n.translate(
                "poly.too_heavy_error", ped=ped_name, file=ydd_out.name, mib=ydd_out.stat().st_size / 1048576.0
            ))
        ped_damage_helper.validate_rpf7_resource_file(ydd_out)

    if ped_format == "componentpeds":
        drawable_dict_empty = create_empty_object(SollumType.DRAWABLE_DICTIONARY)
        drawable_dict_empty.name = ped_name
        primary_set = set(comp_primary_keys)
        if not comp_primary_keys and not comp_all_keys:
            raise RuntimeError(
                f"[ComponentPed] No drawable key found for {ped_name}: the vanilla ped has no 'vanilla_ped_ydd' drawable list to mirror."
            )
        first_primary = comp_primary_keys[0] if comp_primary_keys else comp_all_keys[0]
        exported_primary_meshes: List[Any] = []

        for slot_key in comp_all_keys:
            if slot_key == first_primary:
                arm_slot = ped_armature
                mesh_slot = joined_mesh_obj
                exported_primary_meshes.append(mesh_slot)
            elif slot_key in primary_set:
                arm_slot = ped_armature.copy()
                arm_slot.data = ped_armature.data.copy()
                bpy.context.collection.objects.link(arm_slot)
                mesh_slot = joined_mesh_obj.copy()
                mesh_slot.data = joined_mesh_obj.data.copy()
                bpy.context.collection.objects.link(mesh_slot)
                exported_primary_meshes.append(mesh_slot)
            else:
                arm_slot = ped_armature.copy()
                arm_slot.data = ped_armature.data.copy()
                bpy.context.collection.objects.link(arm_slot)
                dummy_mesh = bpy.data.meshes.new(f"{slot_key}_dummy_mesh")
                dummy_mesh.from_pydata(
                    [(0.0, 0.0, 0.0), (0.0001, 0.0, 0.0), (0.0, 0.0001, 0.0)],
                    [],
                    [(0, 1, 2)],
                )
                dummy_mesh.uv_layers.new(name="UVMap 0")
                if enable_blood_decals:
                    dummy_mesh.uv_layers.new(name="UVMap 1")
                for color_idx, color_rgba in ((1, (1.0, 0.5, 0.0, 1.0)), (2, (0.0, 0.0, 0.0, 1.0))):
                    col_attr = dummy_mesh.color_attributes.new(
                        name=f"Color {color_idx}",
                        type="BYTE_COLOR",
                        domain="CORNER",
                    )
                    for corner_item in col_attr.data:
                        corner_item.color = color_rgba
                dummy_mesh.materials.append(ped_shader_mat)
                mesh_slot = bpy.data.objects.new(f"SKEL_ROOT_{slot_key}", dummy_mesh)
                bpy.context.collection.objects.link(mesh_slot)
                vgrp = mesh_slot.vertex_groups.new(name="SKEL_ROOT")
                vgrp.add([0, 1, 2], 1.0, "REPLACE")

            arm_slot.sollum_type = SollumType.DRAWABLE
            arm_slot.name = slot_key
            arm_slot.parent = drawable_dict_empty
            arm_slot.drawable_properties.lod_dist_high = 9998.0
            arm_slot.drawable_properties.lod_dist_med = 9998.0
            arm_slot.drawable_properties.lod_dist_low = 9998.0
            arm_slot.drawable_properties.lod_dist_vlow = 9998.0

            blender_ped_lod.convert_with_low_lod(bpy, convert_obj_to_model, mesh_slot, f"{ped_name}/{slot_key}")
            mesh_slot.parent = arm_slot
            mod_arm = next((mod for mod in mesh_slot.modifiers if mod.type == "ARMATURE"), None)
            if mod_arm is None:
                mod_arm = mesh_slot.modifiers.new("Armature", "ARMATURE")
            mod_arm.object = arm_slot

        _export_ydd_with_rpf7_guard(ped_name, drawable_dict_empty, exported_primary_meshes)
    else:
        export_drawables = [str(item) for item in (manifest.get("export_drawables") or ["uppr_000_u"])]
        drawable_dict_empty = create_empty_object(SollumType.DRAWABLE_DICTIONARY)
        drawable_dict_empty.name = export_drawables[0]
        ped_armature.sollum_type = SollumType.DRAWABLE
        ped_armature.name = export_drawables[0]
        ped_armature.parent = drawable_dict_empty
        ped_armature.drawable_properties.lod_dist_high = 9998.0
        ped_armature.drawable_properties.lod_dist_med = 9998.0
        ped_armature.drawable_properties.lod_dist_low = 9998.0
        ped_armature.drawable_properties.lod_dist_vlow = 9998.0

        blender_ped_lod.convert_with_low_lod(bpy, convert_obj_to_model, joined_mesh_obj, f"{ped_name}/{export_drawables[0]}")
        joined_mesh_obj.parent = ped_armature
        arm_mod = joined_mesh_obj.modifiers.new("Armature", "ARMATURE")
        arm_mod.object = ped_armature

        primary_slot = export_drawables[0]
        drawable_dict_empty.name = primary_slot
        ped_armature.name = primary_slot
        _export_ydd_with_rpf7_guard(primary_slot, drawable_dict_empty, [joined_mesh_obj])

    if anim_info.get("bundle_dir"):
        u2r_particle_export.write_particle_bundle(bpy, particle_emitters, project_paths.to_host_path(anim_info["bundle_dir"]))
        morph_stats = morph_capture.write([joined_mesh_obj], project_paths.to_host_path(anim_info["bundle_dir"]))
        print(f"[Morph] {morph_stats['shapes']} animated BlendShape(s) and {morph_stats['toggles']} item switch(es), {morph_stats['loops']} looping part(s), {morph_stats['cloths']} cloth(s) over "
              f"{morph_stats['vertices']} vertices for the game.", flush=True)

    # 8. Patch .yft skeleton with PyMateria
    yft_output_path = project_paths.to_host_path(manifest["target_yft"])
    updated_cnt, total_cnt, max_delta = hand_skeleton_helper.patch_yft_skeleton(
        skeleton_yft_path,
        yft_output_path,
        hand_targets,
        custom_child_bones=all_custom_yft_bones or None,
    )
    ped_damage_helper.validate_rpf7_resource_file(yft_output_path)
    _emit_blender(0.90, "yft_patch")
    print(
        f"[YFT] Exported {yft_output_path.name}: {updated_cnt}/{total_cnt} bones, max delta {max_delta:.6f}m",
        flush=True,
    )

    # 9. Export & merge GTAVPhysBones.ini scoped by `model = <ped_name>`
    should_deploy_ini = bool(manifest.get("deploy", True))
    disable_idle_mouth = eye_blink_helper.resolve_disable_idle_mouth_open(
        manifest.get("disable_idle_mouth_open"),
        ped_name,
    )
    mouth_profiles_to_merge = [
        eye_blink_helper.build_mouth_profile_for_ped(ped_name, disable_idle_mouth)
    ]
    physbone_helper.sync_ped_runtime_ini(
        exported_dir,
        ped_name,
        physbone_chain_records,
        blink_profiles_to_merge,
        mouth_profiles_to_merge,
        eye_blink_mode=eye_blink_mode,
        should_deploy=should_deploy_ini,
        constraint_records=constraint_records,
    )

    # 9b. First-person viewpoint (GTAVView.ini, read by GTAVPhysBones.asi); a build without one clears the old entry
    local_view_ini = Path(exported_dir) / u2r_view_point.VIEW_INI_NAME
    local_view_ini.unlink(missing_ok=True)
    if view_profile is not None:
        u2r_view_point.write_view_profile(local_view_ini, ped_name, view_profile)
    if should_deploy_ini:
        import u2r_parallel_build

        with u2r_parallel_build.shared_files_lock():
            gtav_view_root = project_paths.get_gtav_root_dir()
            if gtav_view_root.is_dir():
                if view_profile is not None:
                    u2r_view_point.write_view_profile(gtav_view_root / u2r_view_point.VIEW_INI_NAME, ped_name, view_profile)
                else:
                    u2r_view_point.remove_view_profile(gtav_view_root / u2r_view_point.VIEW_INI_NAME, ped_name)

    # 10. Link Phase 2 Animator manifest targets (m_IsActive & blendShape.*) to exported meshes/morphs
    anim_runtime = manifest.get("animator_runtime") if isinstance(manifest.get("animator_runtime"), dict) else {}
    if anim_runtime.get("manifest_path") and anim_runtime.get("links_path"):
        try:
            import animator_pack_layer as anim_pack_mod

            runtime_manifest_path = project_paths.to_host_path(anim_runtime["manifest_path"])
            runtime_links_path = project_paths.to_host_path(anim_runtime["links_path"])
            if runtime_manifest_path.is_file():
                runtime_manifest = json.loads(runtime_manifest_path.read_text(encoding="utf-8"))
                exported_objects: Dict[str, Dict[str, Any]] = {}
                exported_blendshapes: Dict[str, Dict[str, int]] = {}
                primary_drawable = str((manifest.get("export_drawables") or ["uppr_000_u"])[0])
                for obj_idx, mesh_name_str in enumerate(manifest.get("active_meshes") or ()):
                    exported_objects[str(mesh_name_str)] = {
                        "drawable": primary_drawable,
                        "submesh_index": obj_idx,
                        "mask_bit": obj_idx,
                    }
                for mesh_key, shape_dict in (manifest.get("blendshape_weights") or {}).items():
                    if isinstance(shape_dict, dict):
                        exported_blendshapes[str(mesh_key)] = {
                            str(shape_key): shp_idx
                            for shp_idx, shape_key in enumerate(sorted(shape_dict.keys()))
                        }
                link_warnings: List[str] = []
                linked_table = anim_pack_mod.link_animator_targets_to_export(
                    runtime_manifest,
                    {
                        "exported_objects": exported_objects,
                        "exported_blendshapes": exported_blendshapes,
                    },
                    warnings=link_warnings,
                )
                anim_pack_mod._atomic_write_json(runtime_links_path, linked_table)
                for link_warn in link_warnings[:20]:
                    print(f"[Animator Link Warning] {link_warn}", flush=True)
        except Exception as link_exc:
            print(f"[Animator] Skipped export target linking: {link_exc}", flush=True)
            # A links file left by an older build points at meshes and morphs of that build: drop it so the runtime never trusts it.
            try:
                stale_links = project_paths.to_host_path(anim_runtime["links_path"])
                if stale_links.is_file():
                    stale_links.unlink()
                    print("[Animator] Removed the stale animator_links.json (targets will not resolve until the link step succeeds).", flush=True)
            except Exception as stale_exc:  # best effort only: the build itself must not fail here
                print(f"[Animator] Could not remove the stale links file: {stale_exc}", flush=True)


def build_and_deploy_npc_from_source(
    *,
    source_spec: str,
    target_ped: str,
    avatar_name: str = "",
    deploy: bool = True,
    repack_archives: bool = True,
    force_reextract: bool = False,
    skip_atlas: bool = False,
    atlas_only: bool = False,
    blood_decals: bool = True,
    physbone_colliders: bool = True,
    outline_hull: float = 0.0,
    eye_blink: Optional[bool] = None,
    eye_blink_strength: Optional[float] = None,
    force_blink: Optional[bool] = None,
    mouth_open_strength: Optional[float] = None,
    disable_idle_mouth_open: Optional[bool] = None,
    physbones_marshmallow: Optional[bool] = None,
    import_face_blendshapes: Optional[bool] = None,
    import_body_blendshapes: Optional[bool] = None,
    blendshapes_source: Optional[str] = None,
    physbones_source: Optional[str] = None,
    blendshapes_cfg: Optional[str] = None,
    face_anim: Optional[str] = None,
    physbones_cfg: Optional[str] = None,
    vtoon_char_id: Optional[int] = None,
    atlas_size: int = 2048,
    normal_size: int = 0,
    secondary_atlas_size: int = 0,
    texture_overrides: Optional[Dict[str, str]] = None,
    animator_options: Optional[Dict[str, Any]] = None,
    slot_index: int = 0,
    slot_total: int = 1,
    build_share: Optional[float] = None,
) -> Dict[str, Any]:
    """Full end-to-end build pipeline: Ingest -> Atlas -> Blender -> Apply -> Deploy."""
    import npc_registry_helper
    import u2r_parallel_build
    import vrc2gtav_paths as project_paths

    eff_build_share = float(build_share) if build_share is not None else (0.82 if deploy else 0.98)
    manifest = prepare_universal_npc_build(
        source_spec=source_spec,
        target_ped=target_ped,
        avatar_name=avatar_name,
        force_reextract=force_reextract,
        blood_decals=blood_decals,
        physbone_colliders=physbone_colliders,
        outline_hull=outline_hull,
        eye_blink=eye_blink,
        eye_blink_strength=eye_blink_strength,
        force_blink=force_blink,
        mouth_open_strength=mouth_open_strength,
        disable_idle_mouth_open=disable_idle_mouth_open,
        physbones_marshmallow=physbones_marshmallow,
        import_face_blendshapes=import_face_blendshapes,
        import_body_blendshapes=import_body_blendshapes,
        blendshapes_source=blendshapes_source,
        physbones_source=physbones_source,
        blendshapes_cfg=blendshapes_cfg,
        face_anim=face_anim,
        physbones_cfg=physbones_cfg,
        vtoon_char_id=vtoon_char_id,
        atlas_size=atlas_size,
        normal_size=normal_size,
        secondary_atlas_size=secondary_atlas_size,
        texture_overrides=texture_overrides,
        deploy=deploy,
        skip_atlas=skip_atlas,
        animator_options=animator_options,
        slot_index=slot_index,
        slot_total=slot_total,
        build_share=eff_build_share,
    )
    if atlas_only:
        return manifest

    emit_slot_progress(
        0.40,
        "blender_start",
        slot_index=slot_index,
        slot_total=slot_total,
        build_share=eff_build_share,
        ped_name=manifest["ped_name"],
    )
    print("[4/4] Running Blender 4.0.2 + Sollumz build...", flush=True)
    blender_bin = str(project_paths.to_host_path(project_paths.get_blender_exe()) or "")
    use_win_paths = blender_bin.lower().endswith(".exe") and os.name != "nt"
    manifest_arg = (
        project_paths.to_windows_path(manifest["build_manifest_path"])
        if use_win_paths
        else manifest["build_manifest_path"]
    )
    blender_cmd, blender_env = project_paths.build_blender_command(
        Path(__file__).resolve(),
        [
            "--in-blender",
            "--manifest",
            manifest_arg,
        ],
    )
    subprocess.run(blender_cmd, env=blender_env, stdin=subprocess.DEVNULL, check=True)
    # Blender may bake into the atlas (blender_sheer_garment_layer.bake_see_through); the .ytd is older then.
    atlas_png_path = Path(str(project_paths.to_host_path(manifest["atlas_png"]))) if manifest.get("atlas_png") else Path()
    atlas_ytd_path = Path(str(project_paths.to_host_path(manifest["ytd_file"]))) if manifest.get("ytd_file") else Path()
    if manifest.get("atlas_png") and manifest.get("ytd_file") and atlas_png_path.is_file() and atlas_ytd_path.is_file() and atlas_png_path.stat().st_mtime > atlas_ytd_path.stat().st_mtime:
        import universal_atlas_builder

        print("[4/4] Atlas changed in Blender, rebuilding the .ytd...", flush=True)
        universal_atlas_builder.build_atlas_ytd(atlas_ytd_path, atlas_png_path)

    reg_data = npc_registry_helper.load_npc_registry(project_paths.get_project_root())
    npc_entry = reg_data["npcs"][manifest["ped_name"]]
    if deploy:
        with u2r_parallel_build.shared_files_lock():
            apply_summary = npc_registry_helper.apply_npc_slot_replacement(
                manifest["ped_name"], npc_entry
            )
        manifest["apply_summary"] = apply_summary
        emit_slot_progress(
            0.98,
            "slot_done",
            slot_index=slot_index,
            slot_total=slot_total,
            build_share=eff_build_share,
            ped_name=manifest["ped_name"],
        )
        if repack_archives:
            emit_progress_status(82.5, "rpf_deploy")
            deployed_rpfs = npc_registry_helper.repack_and_deploy_npc_entry(
                manifest["ped_name"],
                npc_entry,
                secondary_atlas_size=secondary_atlas_size,
            )
            manifest["deployed_rpfs"] = [str(pth) for pth in deployed_rpfs]
            emit_progress_status(99.5, "rpf_done")
    else:
        emit_slot_progress(
            0.98,
            "slot_done",
            slot_index=slot_index,
            slot_total=slot_total,
            build_share=eff_build_share,
            ped_name=manifest["ped_name"],
        )
    return manifest


def _cli_main() -> int:
    """CLI entrypoint supporting direct invocation or `--in-blender --manifest ...`."""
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

    should_deploy = not parsed.no_deploy
    should_repack = should_deploy and (not parsed.no_repack)

    if parsed.restore_all or parsed.restore_peds:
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
        restore_vanilla_helper.run_multi_slot_builds(
            slots_path if slots_path.is_file() else parsed.slots_json,
            shared_defaults=shared_defaults,
            deploy=should_deploy,
            repack_and_deploy=should_repack,
            secondary_atlas_size=resolved_secondary_atlas_size,
        )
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

    built_peds: List[str] = []
    ped_total = max(1, len(ped_targets))
    cli_build_share = 0.82 if should_repack else 0.98
    for idx_ped, ped_slot in enumerate(ped_targets):
        result = build_and_deploy_npc_from_source(
            source_spec=resolved_source,
            target_ped=ped_slot,
            avatar_name=parsed.avatar_name,
            deploy=should_deploy,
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
        if parsed.target_character:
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

    if should_repack and built_peds:
        import restore_vanilla_helper

        emit_progress_status(82.5, "rpf_deploy")
        restore_vanilla_helper.repack_and_deploy_built_peds(
            built_peds,
            secondary_atlas_size=resolved_secondary_atlas_size,
        )
        emit_progress_status(99.5, "rpf_done")
    return 0


if __name__ == "__main__":
    import terminal_progress
    import vrc2gtav_i18n as project_i18n

    with terminal_progress.progress_bar(lambda: project_i18n.translate("progress.bar_label")):
        exit_code = _cli_main()
    raise SystemExit(exit_code)
