#!/usr/bin/env python3
"""
physbone_helper.py
==================
Layer 5 of 5 (Public Facade & Budget Packer / Blender Chain Builder).

Provides high-level VRCPhysBone packing within the caller's bone budget
(128 by default, 255 skinning matrices per drawable), Blender armature chain injection,
and unified backward-compatible re-exports of the four underlying PhysBone
architectural layers:
  - `physbone_presets_layer`: constants, priority tiers, bone maps, tag hashes
  - `physbone_cfg_ini_layer`: `.cfg` & `GTAVPhysBones.ini` I/O, curve math, sim
  - `physbone_unity_fbx_layer`: FBX weight inspection, prefab/orphan pruning
  - `physbone_scene_extractor_layer`: full Unity scene PhysBone extraction
"""

from configparser import ConfigParser
import collections as collections_module
import math
import os as operating_system
from pathlib import Path
import re as regex_module
import struct
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple, Union
import zlib

import u2r_chain_variants
import u2r_hanging_pieces

try:
    from physbone_presets_layer import (
        _FBX_WEIGHTED_BONES_CACHE,
    SKEL_HEAD_TAG,
    SKEL_NECK_1_TAG,
    SKEL_SPINE0_TAG,
    SKEL_SPINE1_TAG,
    SKEL_SPINE2_TAG,
    SKEL_SPINE3_TAG,
    SKEL_PELVIS_TAG,
    SKEL_L_THIGH_TAG,
    SKEL_R_THIGH_TAG,
    SKEL_L_CALF_TAG,
    SKEL_R_CALF_TAG,
    SKEL_L_FOOT_TAG,
    SKEL_R_FOOT_TAG,
    SKEL_L_CLAVICLE_TAG,
    SKEL_R_CLAVICLE_TAG,
    SKEL_L_UPPERARM_TAG,
    SKEL_R_UPPERARM_TAG,
    SKEL_L_FOREARM_TAG,
    SKEL_R_FOREARM_TAG,
    SKEL_L_HAND_TAG,
    SKEL_R_HAND_TAG,
    MAX_CUSTOM_PHYSBONES_PER_PED,
    PHYSBONE_PRIORITY_TIERS,
    _PHYSBONE_TIER_BY_KEY,
    _GARMENT_MODIFIER_TOKENS,
    _KEEP_FINAL_S_TOKENS,
    _tokenize_physbone_name,
    _match_tier_tokens,
    score_physbone_chain_priority,
    build_physbone_priority_report_from_chains,
    format_physbone_priority_summary,
    PARENT_BONE_TAGS,
    UNITY_ANCESTOR_TO_GTAV_PARENT,
    resolve_parent_bone_from_unity_chain,
    _chain_parent_map,
    NEKO_MIMI_HALO_WEIGHT_SPLIT,
    PLAYER_ZERO_MICHAEL_BONE_MAP,
    PLAYER_ZERO_MICHAEL_CHAIN_SPECS,
    PLAYER_ZERO_MICHAEL_ROOT_PARENTS,
    PLAYER_ZERO_MICHAEL_CUSTOM_BONES,
    PLAYER_ZERO_MICHAEL_PARENT_MAP,
    NEKO_MIMI_BONE_MAP,
    NEKO_MIMI_CHAIN_SPECS,
    NEKO_MIMI_CUSTOM_BONES,
    NEKO_MIMI_PARENT_MAP,
    PLAYER_ONE_FRANKLIN_BONE_MAP,
    PLAYER_ONE_FRANKLIN_CHAIN_SPECS,
    PLAYER_ONE_FRANKLIN_ROOT_PARENTS,
    PLAYER_ONE_FRANKLIN_CUSTOM_BONES,
    PLAYER_ONE_FRANKLIN_PARENT_MAP,
    PLAYER_TWO_TREVOR_BONE_MAP,
    PLAYER_TWO_TREVOR_CHAIN_SPECS,
    PLAYER_TWO_TREVOR_ROOT_PARENTS,
    PLAYER_TWO_TREVOR_CUSTOM_BONES,
    PLAYER_TWO_TREVOR_PARENT_MAP,
    MILTINA_MARSHMALLOW_ONLY_CHAINS,
    CUSTOM_BONE_FLAGS,
    VRCHAT_PHYSBONE_SCRIPT_GUID,
    VRCHAT_PHYSBONE_CLASS_FILE_ID,
    VALID_PHYSBONE_SOURCES,
    DEFAULT_PHYSBONE_PRESET_RELATIVE_PATHS,
    parse_bool_flag,
    _build_marshmallow_pair_presets,
    MARSHMALLOW_PB_AVATAR_PRESETS,
    apply_marshmallow_pb_presets,
    compute_gtav_bone_tag,
    VANILLA_RESERVED_BONE_TAGS,
    resolve_bone_from_mapping,
    resolve_player_zero_michael_gtav_bone,
    resolve_neko_mimi_gtav_bone,
    resolve_player_one_franklin_gtav_bone,
    resolve_player_two_trevor_gtav_bone,
    )
except ImportError:
    from common_tools.physbone_presets_layer import (
        _FBX_WEIGHTED_BONES_CACHE,
    SKEL_HEAD_TAG,
    SKEL_NECK_1_TAG,
    SKEL_SPINE0_TAG,
    SKEL_SPINE1_TAG,
    SKEL_SPINE2_TAG,
    SKEL_SPINE3_TAG,
    SKEL_PELVIS_TAG,
    SKEL_L_THIGH_TAG,
    SKEL_R_THIGH_TAG,
    SKEL_L_CALF_TAG,
    SKEL_R_CALF_TAG,
    SKEL_L_FOOT_TAG,
    SKEL_R_FOOT_TAG,
    SKEL_L_CLAVICLE_TAG,
    SKEL_R_CLAVICLE_TAG,
    SKEL_L_UPPERARM_TAG,
    SKEL_R_UPPERARM_TAG,
    SKEL_L_FOREARM_TAG,
    SKEL_R_FOREARM_TAG,
    SKEL_L_HAND_TAG,
    SKEL_R_HAND_TAG,
    MAX_CUSTOM_PHYSBONES_PER_PED,
    PHYSBONE_PRIORITY_TIERS,
    _PHYSBONE_TIER_BY_KEY,
    _GARMENT_MODIFIER_TOKENS,
    _KEEP_FINAL_S_TOKENS,
    _tokenize_physbone_name,
    _match_tier_tokens,
    score_physbone_chain_priority,
    build_physbone_priority_report_from_chains,
    format_physbone_priority_summary,
    PARENT_BONE_TAGS,
    UNITY_ANCESTOR_TO_GTAV_PARENT,
    resolve_parent_bone_from_unity_chain,
    _chain_parent_map,
    NEKO_MIMI_HALO_WEIGHT_SPLIT,
    PLAYER_ZERO_MICHAEL_BONE_MAP,
    PLAYER_ZERO_MICHAEL_CHAIN_SPECS,
    PLAYER_ZERO_MICHAEL_ROOT_PARENTS,
    PLAYER_ZERO_MICHAEL_CUSTOM_BONES,
    PLAYER_ZERO_MICHAEL_PARENT_MAP,
    NEKO_MIMI_BONE_MAP,
    NEKO_MIMI_CHAIN_SPECS,
    NEKO_MIMI_CUSTOM_BONES,
    NEKO_MIMI_PARENT_MAP,
    PLAYER_ONE_FRANKLIN_BONE_MAP,
    PLAYER_ONE_FRANKLIN_CHAIN_SPECS,
    PLAYER_ONE_FRANKLIN_ROOT_PARENTS,
    PLAYER_ONE_FRANKLIN_CUSTOM_BONES,
    PLAYER_ONE_FRANKLIN_PARENT_MAP,
    PLAYER_TWO_TREVOR_BONE_MAP,
    PLAYER_TWO_TREVOR_CHAIN_SPECS,
    PLAYER_TWO_TREVOR_ROOT_PARENTS,
    PLAYER_TWO_TREVOR_CUSTOM_BONES,
    PLAYER_TWO_TREVOR_PARENT_MAP,
    MILTINA_MARSHMALLOW_ONLY_CHAINS,
    CUSTOM_BONE_FLAGS,
    VRCHAT_PHYSBONE_SCRIPT_GUID,
    VRCHAT_PHYSBONE_CLASS_FILE_ID,
    VALID_PHYSBONE_SOURCES,
    DEFAULT_PHYSBONE_PRESET_RELATIVE_PATHS,
    parse_bool_flag,
    _build_marshmallow_pair_presets,
    MARSHMALLOW_PB_AVATAR_PRESETS,
    apply_marshmallow_pb_presets,
    compute_gtav_bone_tag,
    VANILLA_RESERVED_BONE_TAGS,
    resolve_bone_from_mapping,
    resolve_player_zero_michael_gtav_bone,
    resolve_neko_mimi_gtav_bone,
    resolve_player_one_franklin_gtav_bone,
    resolve_player_two_trevor_gtav_bone,
    )

try:
    from physbone_cfg_ini_layer import (
        parse_vec3_string,
    parse_curve_string,
    format_curve_string,
    evaluate_curve,
    _normalize_gtav_chain_name,
    load_physbone_config,
    build_chain_specs_from_config,
    save_physbone_config,
    _parse_yaml_scalar_vec3,
    _parse_yaml_curve,
    _parse_quat_string,
    _load_ini_chain_records,
    _load_ini_blink_profiles,
    _load_ini_mouth_profiles,
    merge_physbone_asi_ini,
    remove_ped_from_physbone_ini,
    export_physbone_asi_ini,
    sync_ped_runtime_ini,
    _vec_add,
    _vec_sub,
    _vec_scale,
    _vec_dot,
    _vec_len,
    _vec_norm,
    _quat_rotate_vec,
    _quat_mul,
    _quat_from_two_vectors,
    PhysBoneChainSimulator,
    )
except ImportError:
    from common_tools.physbone_cfg_ini_layer import (
        parse_vec3_string,
    parse_curve_string,
    format_curve_string,
    evaluate_curve,
    _normalize_gtav_chain_name,
    load_physbone_config,
    build_chain_specs_from_config,
    save_physbone_config,
    _parse_yaml_scalar_vec3,
    _parse_yaml_curve,
    _parse_quat_string,
    _load_ini_chain_records,
    _load_ini_blink_profiles,
    _load_ini_mouth_profiles,
    merge_physbone_asi_ini,
    remove_ped_from_physbone_ini,
    export_physbone_asi_ini,
    sync_ped_runtime_ini,
    _vec_add,
    _vec_sub,
    _vec_scale,
    _vec_dot,
    _vec_len,
    _vec_norm,
    _quat_rotate_vec,
    _quat_mul,
    _quat_from_two_vectors,
    PhysBoneChainSimulator,
    )

try:
    from physbone_unity_fbx_layer import (
        extract_unity_physbones_from_prefab,
    _parse_unity_yaml_ref,
    _read_unity_meta_guid,
    _inspect_fbx_weights_detailed,
    collect_fbx_weighted_bones,
    prune_orphaned_physbone_chains,
    _UNITY_GUID_CACHE,
    _UNITY_GUID_SCAN_STATE,
    _index_unity_asset_guids,
    _STREAM_PHYSBONE_DOC_CACHE,
    _stream_parse_unity_physbone_doc,
    _parse_marshmallow_asset_file,
    _collect_marshmallow_pb_overrides,
    _collect_linear_spokes,
    )
except ImportError:
    from common_tools.physbone_unity_fbx_layer import (
        extract_unity_physbones_from_prefab,
    _parse_unity_yaml_ref,
    _read_unity_meta_guid,
    _inspect_fbx_weights_detailed,
    collect_fbx_weighted_bones,
    prune_orphaned_physbone_chains,
    _UNITY_GUID_CACHE,
    _UNITY_GUID_SCAN_STATE,
    _index_unity_asset_guids,
    _STREAM_PHYSBONE_DOC_CACHE,
    _stream_parse_unity_physbone_doc,
    _parse_marshmallow_asset_file,
    _collect_marshmallow_pb_overrides,
    _collect_linear_spokes,
    )

try:
    from physbone_scene_extractor_layer import (
        extract_unity_scene_physbones,
    _match_extracted_unity_params,
    )
except ImportError:
    from common_tools.physbone_scene_extractor_layer import (
        extract_unity_scene_physbones,
    _match_extracted_unity_params,
    )

try:
    from physbone_branch_layer import fold_branch_records, mirrored_parent_key, nest_hanging_chains, pivot_tier
except ImportError:
    from common_tools.physbone_branch_layer import fold_branch_records, mirrored_parent_key, nest_hanging_chains, pivot_tier

def _mark_stiff_stubs(extracted_spokes: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    A short PhysBone that snaps back to rest (no gravity, near-full pull) next to a looser chain of the same name
    must not ride that chain: grouped together it would hang and swing with it. Such stubs are marked so that
    they get a chain of their own.
    """
    def is_stub(rec_item: Dict[str, Any]) -> bool:
        return (
            len(rec_item.get("spoke_bones") or ()) <= 2
            and float(rec_item.get("pull", 0.0)) >= 0.9
            and abs(float(rec_item.get("gravity", 0.0))) <= 0.05
        )

    def family(rec_item: Dict[str, Any]) -> Tuple[str, str]:
        first = str((rec_item.get("spoke_bones") or [rec_item.get("root_bone")])[0]).strip().lower()
        return regex_module.sub(r"(?:[._ ]\d+)+$", "", first), str(rec_item.get("parent_bone"))

    loose = {
        family(rec_item) for rec_item in extracted_spokes
        if len(rec_item.get("spoke_bones") or ()) >= 3 and float(rec_item.get("pull", 0.0)) < 0.9
    }
    return [
        dict(rec_item, stiff_stub=True) if is_stub(rec_item) and family(rec_item) in loose else rec_item
        for rec_item in extracted_spokes
    ]

def _is_head_strand(entry: Dict[str, Any]) -> bool:
    """Hair, in practice: whatever swings from the head or neck and is not jewelry, a chain, a soft cheek or a prop.

    A glasses chain that rode the bangs swung with the hair and came off the glasses; it follows its parent instead.
    """
    return entry["parent_bone"] in ("SKEL_Head", "SKEL_Neck_1") and entry["score_info"]["tier_key"] not in (
        "optional_micro_jiggle_and_jewelry", "optional_straps_chains_and_belts", "discardable_props_and_micro_decor"
    )


def _keep_one_head_strand(
    kept_units: List[List[Dict[str, Any]]], discarded: List[Tuple[Dict[str, Any], str]]
) -> None:
    """Strands without bones of their own ride a kept one, so a hair must never lose all of them to the budget."""
    if any(_is_head_strand(item) for unit in kept_units for item in unit):
        return
    spare = next((pair for pair in discarded if _is_head_strand(pair[0]) and not pair[0]["menu_hidden"]), None)
    if spare is None or not kept_units:
        return
    discarded.remove(spare)
    discarded.extend((item, "rage_budget_overflow") for item in kept_units.pop())
    spare[0]["seg_slots"] = 2
    kept_units.append([spare[0]])


def pack_physbone_chains_to_gtav_budget(
    extracted_spokes: Sequence[Dict[str, Any]],
    gtav_prefix: str = "PB_Auto",
    max_custom_bones: int = MAX_CUSTOM_PHYSBONES_PER_PED,
    template_chain_specs: Optional[Tuple[Tuple[str, str, Tuple[str, ...], Tuple[str, ...]], ...]] = None,
    template_root_parents: Optional[Dict[str, str]] = None,
    template_bone_map: Optional[Dict[str, str]] = None,
    include_marshmallow_pb: bool = False,
    marshmallow_only_chains: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """
    Pack extracted VRChat Unity PhysBone chains within the ped's custom-bone budget.

    When a curated template matches (`>= 4` matching active source bones), populates each chain's
    exact physics parameters directly from Unity (plus optional Marshmallow PB when enabled) while
    preserving the grouped hierarchy. For arbitrary avatars, clusters spoke chains automatically
    within `<= max_custom_bones` with `>= 2` bones per chain and zero ELF tag collisions.
    """
    marsh_only_set = set(marshmallow_only_chains or ())
    if template_chain_specs and template_root_parents and template_bone_map and str(gtav_prefix or "") != "PB_Auto":
        extracted_bone_lows = {
            bone_str.strip().lower()
            for rec in extracted_spokes
            for bone_str in ([rec["root_bone"]] + list(rec.get("spoke_bones", ())) + list(rec.get("all_descendants", ())))
        }
        overlap_count = sum(1 for key_name in template_bone_map if key_name in extracted_bone_lows)
        min_required_overlap = max(8, len(template_bone_map) // 2)
        if overlap_count >= min_required_overlap:
            chains_out: Dict[str, Dict[str, object]] = {}
            included_gtav_bones: List[str] = []
            excluded_gtav_bones: Set[str] = set()
            for chain_key, gtav_name, src_bones, gtav_bones in template_chain_specs:
                matched = _match_extracted_unity_params(chain_key, src_bones, extracted_spokes)
                if not include_marshmallow_pb and matched is None and (
                    chain_key in marsh_only_set or chain_key.lower().startswith("breast")
                ):
                    excluded_gtav_bones.update(gtav_bones)
                    continue
                parent_bone_name = template_root_parents.get(chain_key, "SKEL_Pelvis")
                parent_bone_tag = PARENT_BONE_TAGS.get(parent_bone_name, SKEL_PELVIS_TAG)
                base_params = matched or {}
                chains_out[chain_key] = {
                    "source_key": chain_key,
                    "gtav_chain_name": gtav_name,
                    "root_bone": gtav_bones[0],
                    "chain_bones": list(gtav_bones),
                    "source_bones": list(src_bones),
                    "parent_bone": parent_bone_name,
                    "parent_bone_tag": int(base_params.get("parent_bone_tag", parent_bone_tag)) if base_params.get("parent_bone") == parent_bone_name else parent_bone_tag,
                    "version": int(base_params.get("version", 1)),
                    "integration_type": int(base_params.get("integration_type", 0)),
                    "multi_child_type": int(base_params.get("multi_child_type", 0)),
                    "endpoint_position": tuple(base_params.get("endpoint_position", (0.0, 0.05, 0.0))),
                    "pull": float(base_params.get("pull", 0.2)),
                    "spring": float(base_params.get("spring", 0.35)),
                    "stiffness": float(base_params.get("stiffness", 0.2)),
                    "gravity": float(base_params.get("gravity", 0.1)),
                    "gravity_falloff": float(base_params.get("gravity_falloff", 0.0)),
                    "immobile_type": int(base_params.get("immobile_type", 0)),
                    "immobile": float(base_params.get("immobile", 0.3)),
                    "allow_collision": int(base_params.get("allow_collision", 1)),
                    "radius": float(base_params.get("radius", 0.025)),
                    "radius_curve": list(base_params.get("radius_curve", [])),
                    "limit_type": int(base_params.get("limit_type", 1)),
                    "max_angle_x": float(base_params.get("max_angle_x", 45.0)),
                    "max_angle_x_curve": list(base_params.get("max_angle_x_curve", [])),
                    "max_angle_z": float(base_params.get("max_angle_z", 45.0)),
                    "limit_rotation": tuple(base_params.get("limit_rotation", (0.0, 0.0, 0.0))),
                    "allow_grabbing": int(base_params.get("allow_grabbing", 1)),
                    "allow_posing": int(base_params.get("allow_posing", 1)),
                    "grab_movement": float(base_params.get("grab_movement", 0.5)),
                    "max_stretch": float(base_params.get("max_stretch", 0.0)),
                    "max_squish": float(base_params.get("max_squish", 0.0)),
                    "stretch_motion": float(base_params.get("stretch_motion", 0.0)),
                    "is_animated": int(base_params.get("is_animated", 1)),
                }
                included_gtav_bones.extend(gtav_bones)
            # Preserve exact casing for bone_mapping keys where available while dropping skipped chains
            bone_map_out = {
                source_key: dst_v
                for source_key, dst_v in template_bone_map.items()
                if dst_v not in excluded_gtav_bones
            }
            priority_report = build_physbone_priority_report_from_chains(
                chains_out,
                discarded_chains=(),
                max_custom_bones=max_custom_bones,
                strategy="unity_template_synced",
            )
            return {
                "chains": chains_out,
                "bone_mapping": bone_map_out,
                "custom_bones": included_gtav_bones,
                "strategy": "unity_template_synced",
                "kept_chains": priority_report["kept_chains"],
                "discarded_chains": [],
                "priority_report": priority_report,
            }

    # General automatic clustering + prioritized RAGE budget packing for arbitrary Unity avatars
    extracted_spokes = _mark_stiff_stubs(extracted_spokes)
    extracted_spokes = fold_branch_records(extracted_spokes)
    grouped: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for rec_item in extracted_spokes:
        spokes = rec_item.get("spoke_bones") or [rec_item["root_bone"]]
        root_tok = str(spokes[0]).strip()
        low_tok = root_tok.lower()
        if (
            low_tok.endswith((".l", "_l", " l"))
            or "_l." in low_tok
            or regex_module.search(r"[._ ](?:l|left)(?:[._]\d+)+$", low_tok)
        ):
            side_suf = "_L"
        elif (
            low_tok.endswith((".r", "_r", " r"))
            or "_r." in low_tok
            or regex_module.search(r"[._ ](?:r|right)(?:[._]\d+)+$", low_tok)
        ):
            side_suf = "_R"
        else:
            side_suf = ""
        if side_suf:
            stem_tok = regex_module.sub(r"(?:[._]\d+)+$", "", root_tok)
            stem_tok = regex_module.sub(
                r"[._ ](?:[lLrR]|left|right)$", "", stem_tok, flags=regex_module.IGNORECASE
            ).strip("._ ")
        else:
            stem_tok = regex_module.sub(r"[._]?\d+(?:\.\d+)*$", "", root_tok).strip("._ ")
        if not stem_tok:
            stem_tok = root_tok
        if rec_item.get("stiff_stub"):
            stem_tok = f"{stem_tok} base"
        if rec_item.get("menu_hidden"):
            stem_tok = f"{stem_tok} alt"  # never share a group with the visible namesake
        group_key = (f"{stem_tok}{side_suf}", rec_item["parent_bone"])
        grouped.setdefault(group_key, []).append(rec_item)

    # Split unsided indexed ring spokes (e.g. Skirt_0 vs Skirt_8) so opposing panels do not merge
    split_grouped: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for (group_stem, parent_bone_name), rec_list in grouped.items():
        if len(rec_list) >= 2 and not group_stem.endswith(("_L", "_R")):
            root_names = [
                str((item_rec.get("spoke_bones") or [item_rec["root_bone"]])[0]).strip()
                for item_rec in rec_list
            ]
            has_zero_ring = any(
                regex_module.search(r"[._]0$", root_name) is not None for root_name in root_names
            )
            if has_zero_ring and len(set(root_names)) == len(root_names):
                for item_rec, root_name in zip(rec_list, root_names):
                    split_grouped[(root_name, parent_bone_name)] = [item_rec]
                continue
        # branching strips get a chain each: they swing apart, one shared chain would drag them together
        trees = sorted(
            (item_rec for item_rec in rec_list if item_rec.get("pivot_bones")),
            key=lambda item_rec: str(item_rec["spoke_bones"][0]).lower(),
        )
        if len(trees) >= 2:
            side_part = group_stem[-2:] if group_stem.endswith(("_L", "_R")) else ""
            for tree_idx, item_rec in enumerate(trees):
                tree_stem = f"{group_stem[: len(group_stem) - len(side_part)]} {tree_idx + 1}{side_part}"
                split_grouped[(tree_stem, parent_bone_name)] = [item_rec]
            rec_list = [item_rec for item_rec in rec_list if not item_rec.get("pivot_bones")]
            if not rec_list:
                continue
        split_grouped[(group_stem, parent_bone_name)] = rec_list
    grouped = split_grouped

    raw_entries: List[Dict[str, Any]] = []
    pair_lookup: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for (group_stem, parent_bone_name), rec_list in grouped.items():
        # the middle spoke stands for the group, but never a stub less than half as long as the longest one
        longest = max(len(item_rec.get("spoke_bones") or ()) for item_rec in rec_list)
        candidates = [item_rec for item_rec in rec_list if len(item_rec.get("spoke_bones") or ()) * 2 > longest] or rec_list
        rep_rec = candidates[len(candidates) // 2]
        rep_spokes = list(rep_rec.get("spoke_bones") or [rep_rec["root_bone"]])
        if group_stem.endswith("_L") or group_stem.endswith("_R"):
            side_tag = group_stem[-1]
            base_stem = group_stem[:-2] or group_stem
        else:
            side_tag = ""
            base_stem = group_stem
        score_info = score_physbone_chain_priority(
            chain_name=group_stem,
            parent_bone_name=parent_bone_name,
            spoke_bones=rep_spokes,
            object_name=str(rep_rec.get("object_name") or ""),
        )
        entry_rec: Dict[str, Any] = {
            "group_stem": group_stem,
            "base_stem": base_stem,
            "side_tag": side_tag,
            "side_order": 0 if side_tag == "L" else (1 if side_tag == "R" else 2),
            "parent_bone": parent_bone_name,
            "rec_list": rec_list,
            "rep_rec": rep_rec,
            "rep_spokes": rep_spokes,
            "score_info": score_info,
            "seg_slots": 2,
            "menu_hidden": bool(rep_rec.get("menu_hidden")),
        }
        raw_entries.append(entry_rec)
        pair_lookup.setdefault((base_stem.lower(), mirrored_parent_key(parent_bone_name)), []).append(entry_rec)

    for entry_rec in raw_entries:
        siblings = pair_lookup.get(
            (entry_rec["base_stem"].lower(), mirrored_parent_key(entry_rec["parent_bone"])), []
        )
        sib_sides = {sib["side_tag"] for sib in siblings if sib["side_tag"] in ("L", "R")}
        entry_rec["has_bilateral_pair"] = len(sib_sides) == 2 and entry_rec["side_tag"] in ("L", "R")
        entry_rec["pair_priority"] = max(sib["score_info"]["priority"] for sib in siblings)
        entry_rec["pair_tier"] = min(sib["score_info"]["tier"] for sib in siblings)
        entry_rec["pair_spoke_len"] = max(len(sib["rep_spokes"]) for sib in siblings)
        entry_rec["pair_count"] = max(len(sib["rec_list"]) for sib in siblings)

    sorted_entries = sorted(
        raw_entries,
        key=lambda item_entry: (
            -int(item_entry["pair_priority"]),
            -min(8, int(item_entry["pair_spoke_len"])),
            -int(item_entry["pair_count"]),
            0 if item_entry["parent_bone"] in ("SKEL_Head", "SKEL_Neck_1", "SKEL_Pelvis") else 1,
            item_entry["base_stem"].lower(),
            int(item_entry["side_order"]),
            item_entry["group_stem"].lower(),
        ),
    )

    # Pass 1: Keep essential/highest-priority chains first (pairing .L/.R twins together)
    kept_units: List[List[Dict[str, Any]]] = []
    discarded_entries: List[Tuple[Dict[str, Any], str]] = []
    allocated_bones = 0
    cursor_idx = 0
    hidden_entries = [item_entry for item_entry in sorted_entries if item_entry["menu_hidden"]]
    sorted_entries = [item_entry for item_entry in sorted_entries if not item_entry["menu_hidden"]]
    total_entries = len(sorted_entries)
    while cursor_idx < total_entries:
        cur_entry = sorted_entries[cursor_idx]
        nxt_entry = sorted_entries[cursor_idx + 1] if (cursor_idx + 1) < total_entries else None
        is_pair_unit = (
            nxt_entry is not None
            and cur_entry["base_stem"].lower() == nxt_entry["base_stem"].lower()
            and mirrored_parent_key(cur_entry["parent_bone"]) == mirrored_parent_key(nxt_entry["parent_bone"])
            and {cur_entry["side_tag"], nxt_entry["side_tag"]} == {"L", "R"}
        )
        is_long_essential = (
            cur_entry["score_info"]["essential"]
            and int(cur_entry["pair_tier"]) <= 1
            and int(cur_entry["pair_spoke_len"]) >= 5
        )
        preferred_slots = 3 if is_long_essential else 2
        if is_pair_unit and nxt_entry is not None:
            pair_min_cost = preferred_slots * 2
            if allocated_bones + pair_min_cost <= max_custom_bones:
                cur_entry["seg_slots"] = preferred_slots
                nxt_entry["seg_slots"] = preferred_slots
                kept_units.append([cur_entry, nxt_entry])
                allocated_bones += pair_min_cost
            elif preferred_slots > 2 and allocated_bones + 4 <= max_custom_bones:
                kept_units.append([cur_entry, nxt_entry])
                allocated_bones += 4
            else:
                discarded_entries.append((cur_entry, "rage_budget_pair_overflow"))
                discarded_entries.append((nxt_entry, "rage_budget_pair_overflow"))
            cursor_idx += 2
        else:
            single_min_cost = preferred_slots
            if allocated_bones + single_min_cost <= max_custom_bones and (
                not discarded_entries or cur_entry["score_info"]["tier"] <= 5
            ):
                cur_entry["seg_slots"] = preferred_slots
                kept_units.append([cur_entry])
                allocated_bones += single_min_cost
            elif (
                preferred_slots > 2
                and allocated_bones + 2 <= max_custom_bones
                and (not discarded_entries or cur_entry["score_info"]["tier"] <= 5)
            ):
                kept_units.append([cur_entry])
                allocated_bones += 2
            else:
                discarded_entries.append((cur_entry, "rage_budget_overflow"))
            cursor_idx += 1

    _keep_one_head_strand(kept_units, discarded_entries)
    allocated_bones = sum(int(item["seg_slots"]) for unit in kept_units for item in unit)

    # Pass 2: Upgrade long high-priority kept chains (up to 4 bones for >=5-spoke chains) with leftover slack
    slack_bones = max(0, int(max_custom_bones) - allocated_bones)
    for max_tier_slots in (3, 4):
        if slack_bones <= 0:
            break
        for unit_items in kept_units:
            if slack_bones <= 0:
                break
            extra_needed = len(unit_items)
            if slack_bones >= extra_needed and all(
                int(item_rec["seg_slots"]) == max_tier_slots - 1
                and (max_tier_slots <= 3 or not item_rec["rep_rec"].get("pivot_bones"))
                and len(item_rec["rep_spokes"]) >= (max_tier_slots if max_tier_slots <= 3 else 5)
                for item_rec in unit_items
            ):
                for item_rec in unit_items:
                    item_rec["seg_slots"] = max_tier_slots
                slack_bones -= extra_needed

    for hidden_entry in hidden_entries:
        if slack_bones >= 2 and (not discarded_entries or hidden_entry["score_info"]["tier"] <= 5):
            hidden_entry["seg_slots"] = 2
            kept_units.append([hidden_entry])
            slack_bones -= 2
        else:
            discarded_entries.append((hidden_entry, "rage_budget_overflow"))
    kept_flat = [item_rec for unit_items in kept_units for item_rec in unit_items]
    used_tags: Set[int] = set(PARENT_BONE_TAGS.values()) | set(VANILLA_RESERVED_BONE_TAGS)
    chains_out = {}
    bone_map_out: Dict[str, str] = {}
    custom_bones_out: List[str] = []

    for grp_idx, entry_rec in enumerate(kept_flat):
        group_stem = entry_rec["group_stem"]
        parent_bone_name = entry_rec["parent_bone"]
        rec_list = entry_rec["rec_list"]
        rep_rec = entry_rec["rep_rec"]
        rep_spokes = entry_rec["rep_spokes"]
        target_slots = int(entry_rec["seg_slots"])

        pivots = list(rep_rec.get("pivot_bones") or ())
        if pivots:
            sampled_src = pivots if target_slots >= len(pivots) else [pivots[0], pivots[-1]]
        elif target_slots >= 3 and len(rep_spokes) >= 3:
            sample_count = min(target_slots, len(rep_spokes))
            sampled_src = [
                rep_spokes[round(slot_pos * (len(rep_spokes) - 1) / (sample_count - 1))]
                for slot_pos in range(sample_count)
            ]
        elif len(rep_spokes) >= 2:
            sampled_src = [rep_spokes[0], rep_spokes[-1]]
        else:
            sampled_src = [rep_spokes[0]]

        seg_slots = max(2, len(sampled_src))
        clean_stem = regex_module.sub(r"[^A-Za-z0-9_]+", "", group_stem)[:18] or f"Ch{grp_idx}"
        gtav_chain_name = f"{gtav_prefix}_{clean_stem}"
        candidate_bones = [f"{gtav_chain_name}_{bone_idx}" for bone_idx in range(seg_slots)]
        # Guarantee zero ELF uint16 hash collisions
        suffix_num = 1
        while any(compute_gtav_bone_tag(bone_name) in used_tags or bone_name in custom_bones_out for bone_name in candidate_bones):
            gtav_chain_name = f"{gtav_prefix}_{clean_stem}_{suffix_num}"
            candidate_bones = [f"{gtav_chain_name}_{bone_idx}" for bone_idx in range(seg_slots)]
            suffix_num += 1
        for bone_name in candidate_bones:
            used_tags.add(compute_gtav_bone_tag(bone_name))
            custom_bones_out.append(bone_name)

        entry_rec["gtav_bones"] = candidate_bones
        chain_key = group_stem.lower()
        key_suffix = grp_idx
        while chain_key in chains_out:
            chain_key = f"{group_stem.lower()}_{key_suffix}"
            key_suffix += 1

        chains_out[chain_key] = {
            "source_key": chain_key,
            "gtav_chain_name": gtav_chain_name,
            "root_bone": candidate_bones[0],
            "chain_bones": candidate_bones,
            "source_bones": sampled_src,
            "parent_bone": parent_bone_name,
            "parent_bone_tag": int(rep_rec.get("parent_bone_tag", PARENT_BONE_TAGS.get(parent_bone_name, SKEL_PELVIS_TAG))),
            "version": int(rep_rec.get("version", 1)),
            "integration_type": int(rep_rec.get("integration_type", 0)),
            "multi_child_type": int(rep_rec.get("multi_child_type", 0)),
            "endpoint_position": tuple(rep_rec.get("endpoint_position", (0.0, 0.05, 0.0))),
            "pull": float(rep_rec.get("pull", 0.2)),
            "spring": float(rep_rec.get("spring", 0.35)),
            "stiffness": float(rep_rec.get("stiffness", 0.2)),
            "gravity": float(rep_rec.get("gravity", 0.1)),
            "gravity_falloff": float(rep_rec.get("gravity_falloff", 0.0)),
            "immobile_type": int(rep_rec.get("immobile_type", 0)),
            "immobile": float(rep_rec.get("immobile", 0.3)),
            "allow_collision": int(rep_rec.get("allow_collision", 1)),
            "radius": float(rep_rec.get("radius", 0.025)),
            "radius_curve": list(rep_rec.get("radius_curve", [])),
            "limit_type": int(rep_rec.get("limit_type", 1)),
            "max_angle_x": float(rep_rec.get("max_angle_x", 45.0)),
            "max_angle_x_curve": list(rep_rec.get("max_angle_x_curve", [])),
            "max_angle_z": float(rep_rec.get("max_angle_z", 45.0)),
            "limit_rotation": tuple(rep_rec.get("limit_rotation", (0.0, 0.0, 0.0))),
            "allow_grabbing": int(rep_rec.get("allow_grabbing", 1)),
            "allow_posing": int(rep_rec.get("allow_posing", 1)),
            "grab_movement": float(rep_rec.get("grab_movement", 0.5)),
            "max_stretch": float(rep_rec.get("max_stretch", 0.0)),
            "max_squish": float(rep_rec.get("max_squish", 0.0)),
            "stretch_motion": float(rep_rec.get("stretch_motion", 0.0)),
            "is_animated": int(rep_rec.get("is_animated", 1)),
        }

        for rec_item in rec_list:
            spoke_list = list(rec_item.get("spoke_bones") or [rec_item["root_bone"]])
            for spoke_idx, bone_item in enumerate(spoke_list):
                mapped_tier = min(
                    seg_slots - 1,
                    int((spoke_idx / max(1, len(spoke_list) - 1)) * (seg_slots - 1) + 0.5)
                    if len(spoke_list) > 1
                    else 0,
                )
                if rec_item is rep_rec and pivots:
                    mapped_tier = pivot_tier(spoke_idx, spoke_list, sampled_src)
                bone_map_out[bone_item.lower()] = candidate_bones[mapped_tier]
            for side_bone, anchor_bone in (rec_item.get("side_bones") or {}).items():
                bone_map_out[side_bone] = bone_map_out[anchor_bone]

    for entry, chain in zip(kept_flat, chains_out.values()):
        entry["chain_out"] = chain
    # Bind discarded non-essential PhysBone vertices statically onto their rigid parent_bone
    discarded_report: List[Dict[str, Any]] = []
    riders: Dict[str, str] = {}  # borrower -> "parent bone|start of its strand", checked for reach once positions are known
    hanging: Dict[str, str] = {}  # first bone of a loose arm strand without bones -> the arm bone it sits on
    for disc_entry, drop_reason in discarded_entries:
        parent_bone_name = disc_entry["parent_bone"]
        score_info = disc_entry["score_info"]
        rec_list = disc_entry["rec_list"]
        rep_rec = disc_entry["rep_rec"]
        rep_spokes = disc_entry["rep_spokes"]
        borrowed: Dict[str, str] = {}
        starts: Dict[str, str] = {}
        strand = _is_head_strand(disc_entry)
        donors = [
            item for item in kept_flat if not item.get("menu_hidden")
            and (_is_head_strand(item) if strand else item["parent_bone"] == parent_bone_name)
        ]
        if (strand or disc_entry.get("menu_hidden")) and donors:
            # the most alike one: same side, then the longest shared name, then the longest chain
            donor = max(donors, key=lambda item: (
                item["side_tag"] == disc_entry["side_tag"],
                # a hidden hairstyle swaps in on its host: `layer back` belongs on the back chain, not just the longest
                u2r_chain_variants.shared_words(item["base_stem"], disc_entry["base_stem"]) if disc_entry.get("menu_hidden") else 0,
                len(operating_system.path.commonprefix([item["base_stem"].lower(), disc_entry["base_stem"].lower()])),
                len(item["rep_spokes"]),
            ))
            if disc_entry.get("menu_hidden"):
                u2r_chain_variants.add_variant(donor["chain_out"], donor["rep_rec"], rep_rec, rep_spokes)
            donor_bones = donor["rep_spokes"]
            donor_last = len(donor_bones) - 1  # a one-bone strand carries every bone of the rider
            for rec_item in rec_list:
                spokes = list(rec_item.get("spoke_bones") or [rec_item["root_bone"]])
                spokes_last = max(1, len(spokes) - 1)
                for pos_idx, bone_name in enumerate(spokes):
                    src_donor = donor_bones[round(pos_idx * donor_last / spokes_last)]
                    borrowed[str(bone_name).strip().lower()] = bone_map_out.get(str(src_donor).strip().lower(), parent_bone_name)
                    starts[str(bone_name).strip().lower()] = str(spokes[0])
                tail_donor = bone_map_out.get(str(donor_bones[-1]).strip().lower(), parent_bone_name)
                head_donor = bone_map_out.get(str(donor_bones[0]).strip().lower(), parent_bone_name)
                for child_bone in rec_item.get("all_descendants") or ():
                    borrowed.setdefault(str(child_bone).strip().lower(), tail_donor)
                    starts.setdefault(str(child_bone).strip().lower(), str(spokes[0]))
                for side_bone, anchor_bone in (rec_item.get("side_bones") or {}).items():
                    borrowed[side_bone] = borrowed.get(anchor_bone, head_donor)
                    starts[side_bone] = starts.get(anchor_bone, str(spokes[0]))
        for bone_low, donor_bone in borrowed.items():
            if bone_low not in bone_map_out:
                bone_map_out[bone_low] = donor_bone
                if donor_bone != parent_bone_name and not disc_entry.get("menu_hidden"):
                    riders[bone_low] = f"{parent_bone_name}|{starts.get(bone_low, bone_low)}"
        if not borrowed and not disc_entry.get("menu_hidden"):
            u2r_hanging_pieces.note_hanging(hanging, rec_list, parent_bone_name)
        for rec_item in rec_list:
            bone_names_to_anchor = list(rec_item.get("spoke_bones") or [rec_item["root_bone"]]) + list(
                rec_item.get("all_descendants") or ()
            ) + list(rec_item.get("side_bones") or ())
            for bone_item in bone_names_to_anchor:
                bone_low = str(bone_item).strip().lower()
                if bone_low:
                    bone_map_out.setdefault(bone_low, parent_bone_name)
        discarded_report.append(
            {
                "chain_key": disc_entry["group_stem"].lower(),
                "root_bone": str(rep_rec.get("root_bone") or rep_spokes[0]),
                "parent_bone": parent_bone_name,
                "fallback_bone": next(iter(borrowed.values()), parent_bone_name),
                "tier": int(score_info["tier"]),
                "tier_key": str(score_info["tier_key"]),
                "priority": int(score_info["priority"]),
                "essential": bool(score_info["essential"]),
                "reason": str(score_info["reason"]),
                "source_bones_count": len(rep_spokes),
                "drop_reason": drop_reason,
            }
        )

    chains_out = nest_hanging_chains(
        chains_out, bone_map_out, extracted_spokes, UNITY_ANCESTOR_TO_GTAV_PARENT, compute_gtav_bone_tag
    )
    custom_bones_out = [bone_name for chain in chains_out.values() for bone_name in chain["chain_bones"]]
    priority_report = build_physbone_priority_report_from_chains(
        chains_out,
        discarded_chains=discarded_report,
        max_custom_bones=max_custom_bones,
        strategy="unity_auto_packed",
    )
    return {
        "chains": chains_out,
        "bone_mapping": bone_map_out,
        "riders": riders,
        "hanging": hanging,
        "custom_bones": custom_bones_out,
        "strategy": "unity_auto_packed",
        "kept_chains": priority_report["kept_chains"],
        "discarded_chains": priority_report["discarded_chains"],
        "priority_report": priority_report,
    }


def _select_character_physbone_template(
    avatar_id_or_char: str,
) -> Tuple[
    str,
    Optional[Tuple[Tuple[str, str, Tuple[str, ...], Tuple[str, ...]], ...]],
    Optional[Dict[str, str]],
    Optional[Dict[str, str]],
]:
    """Return `(prefix, chain_specs, root_parents, bone_map)` for built-in presets."""
    low_id = str(avatar_id_or_char).strip().lower()
    if low_id in ("player_zero_michael", "michael", "player_zero"):
        return "PB_ER", PLAYER_ZERO_MICHAEL_CHAIN_SPECS, PLAYER_ZERO_MICHAEL_ROOT_PARENTS, PLAYER_ZERO_MICHAEL_BONE_MAP
    if low_id in ("player_one_franklin", "franklin", "player_one"):
        return "PB_SC", PLAYER_ONE_FRANKLIN_CHAIN_SPECS, PLAYER_ONE_FRANKLIN_ROOT_PARENTS, PLAYER_ONE_FRANKLIN_BONE_MAP
    if low_id in ("player_two_trevor", "trevor", "player_two"):
        return "PB_MT", PLAYER_TWO_TREVOR_CHAIN_SPECS, PLAYER_TWO_TREVOR_ROOT_PARENTS, PLAYER_TWO_TREVOR_BONE_MAP
    return "PB_Auto", None, None, None


def resolve_character_physbones(
    char_cfg: Dict[str, Any],
    fbx_paths: Sequence[Union[str, Path]] = (),
    character_hints: Sequence[str] = (),
    unity_assets_root: Optional[Union[str, Path]] = None,
    override_source: Optional[str] = None,
    override_cfg_path: Optional[Union[str, Path]] = None,
    override_unity_scene: Optional[Union[str, Path]] = None,
    override_avatar_name: Optional[str] = None,
    override_marshmallow: Optional[bool] = None,
    save_cfg_path: Optional[Union[str, Path]] = None,
    max_custom_bones: int = MAX_CUSTOM_PHYSBONES_PER_PED,
    header_comments: Optional[Sequence[str]] = None,
    override_excluded_meshes: Sequence[str] = (),
    override_active_meshes: Sequence[str] = (),
    prune_orphaned: Optional[bool] = None,
    precomputed_ma_plan: Optional[Dict[str, Any]] = None,
    verbose: bool = False,
    save_empty_cfg: bool = True,
) -> Dict[str, Any]:
    """
    Resolve active character PhysBones from `physbones_source` (`auto | unity | cfg`).

    - `cfg`: load directly from `physbones_cfg` (or fallback built-in template).
    - `unity`: extract directly from `unity_scene` + FBXs and pack up to max_custom_bones.
    - `auto`: extract from `unity_scene` when configured and present on disk; else load `cfg`.

    Marshmallow PB breast overrides/additions are disabled by default and enabled only when
    `override_marshmallow=True` or `physbones_marshmallow = true` is configured, or when none is set and the
    scene has an active Marshmallow PB (`physbones_marshmallow = auto`).
    """
    try:
        import vrc2gtav_paths as project_paths
    except ImportError:
        project_paths = None

    requested_source = (
        override_source
        or str(char_cfg.get("physbones_source", "auto") or "auto")
    ).strip().lower()
    if requested_source not in VALID_PHYSBONE_SOURCES:
        raise ValueError(
            f"Unsupported physbones_source {requested_source!r}; expected one of {VALID_PHYSBONE_SOURCES}"
        )

    use_marshmallow = (
        bool(override_marshmallow)
        if override_marshmallow is not None
        else parse_bool_flag(char_cfg.get("physbones_marshmallow", False), default=False)
    )
    # No explicit choice (flag unset, cfg missing or "auto"): enabled when the avatar scene carries an active Marshmallow PB
    raw_marshmallow = char_cfg.get("physbones_marshmallow")  # a plain False must not read as "unset"
    detect_marshmallow = override_marshmallow is None and ("" if raw_marshmallow is None else str(raw_marshmallow)).strip().lower() in ("", "auto")

    effective_cfg = (
        str(override_cfg_path)
        if override_cfg_path
        else str(char_cfg.get("physbones_cfg", "") or "")
    ).strip()
    effective_scene = (
        str(override_unity_scene)
        if override_unity_scene is not None
        else str(char_cfg.get("unity_scene", "") or "")
    ).strip()
    effective_avatar = (
        str(override_avatar_name)
        if override_avatar_name is not None
        else str(char_cfg.get("unity_avatar_name", "") or "")
    ).strip()

    if project_paths is not None:
        if effective_cfg:
            effective_cfg = str(project_paths.to_host_path(effective_cfg))
        if effective_scene:
            effective_scene = str(project_paths.to_host_path(effective_scene))
        if save_cfg_path:
            save_cfg_path = project_paths.to_host_path(str(save_cfg_path))
        if not unity_assets_root:
            try:
                unity_assets_root = project_paths.get_vrc_assets_dir()
            except Exception:
                unity_assets_root = None

    scene_exists = bool(effective_scene) and Path(effective_scene).is_file()
    cfg_exists = bool(effective_cfg) and Path(effective_cfg).is_file()

    avatar_id = str(char_cfg.get("avatar_id") or char_cfg.get("protagonist") or "player_zero_michael")
    prefix_tok, tmpl_specs, tmpl_parents, tmpl_bmap = _select_character_physbone_template(avatar_id)

    fallback_prefabs: List[Path] = []
    custom_hair_mode = str(char_cfg.get("custom_hair", "") or "").strip().lower()
    if unity_assets_root and custom_hair_mode == "default":
        shin_pref = Path(unity_assets_root) / "Shinano" / "Prefab" / "Shinano.prefab"
        if shin_pref.is_file():
            fallback_prefabs.append(shin_pref)

    candidate_fbxs = list(fbx_paths)
    if not candidate_fbxs:
        for fbx_key in ("source_fbx", "fbx_base", "fbx_outfit", "fbx_watch", "fbx_hair"):
            fbx_val = char_cfg.get(fbx_key)
            if fbx_val and fbx_val not in candidate_fbxs:
                candidate_fbxs.append(fbx_val)

    use_unity = requested_source == "unity" or (requested_source == "auto" and scene_exists)
    marsh_only_set = MILTINA_MARSHMALLOW_ONLY_CHAINS if prefix_tok == "PB_MT" else set()
    loaded_data: Dict[str, Any] = {}
    packed_priority_report: Optional[Dict[str, Any]] = None
    orphaned_physbones: List[Dict[str, Any]] = []
    excluded_meshes_used: List[str] = [
        str(mesh_item).strip() for mesh_item in override_excluded_meshes if str(mesh_item).strip()
    ]
    source_used = "builtin"

    cfg_carries_marshmallow = False  # a cfg source keeps whatever chains it was exported with
    if use_unity and scene_exists:
        extracted = extract_unity_scene_physbones(
            effective_scene,
            avatar_name=effective_avatar or None,
            unity_assets_root=unity_assets_root,
            fbx_paths=candidate_fbxs,
            fallback_prefab_paths=fallback_prefabs,
            include_marshmallow_pb=use_marshmallow or detect_marshmallow,
            character_hints=character_hints,
            excluded_meshes=override_excluded_meshes,
            active_meshes=override_active_meshes,
            prune_orphaned=(True if prune_orphaned is None else bool(prune_orphaned)),
            precomputed_ma_plan=precomputed_ma_plan,
            verbose=verbose,
        )
        if not extracted.get("loaded"):
            reason = ", ".join(extracted.get("warnings") or ["unknown error"])
            print(f"[PhysBones] extraction failed for {effective_scene}: {reason}; using the fallback configuration", flush=True)
        if detect_marshmallow:
            use_marshmallow = bool(extracted.get("marshmallow_breasts"))
        orphaned_physbones = list(extracted.get("orphaned_physbones") or ())
        if extracted.get("excluded_meshes"):
            excluded_meshes_used = list(extracted["excluded_meshes"])
        if extracted.get("loaded"):
            packed = pack_physbone_chains_to_gtav_budget(
                extracted["chains"],
                gtav_prefix=prefix_tok,
                max_custom_bones=max_custom_bones,
                template_chain_specs=tmpl_specs,
                template_root_parents=tmpl_parents,
                template_bone_map=tmpl_bmap,
                include_marshmallow_pb=use_marshmallow,
                marshmallow_only_chains=marsh_only_set,
            )
            packed_priority_report = packed.get("priority_report")
            discarded_list = list(packed.get("discarded_chains") or ())
            source_used = "unity"
            default_slot_by_avatar = {
                "player_zero_michael": "player_zero",
                "player_one_franklin": "player_one",
                "player_two_trevor": "player_two",
            }
            loaded_data = {
                "metadata": {
                    "avatar": extracted.get("root_name") or effective_avatar or avatar_id,
                    "character": str(char_cfg.get("protagonist") or avatar_id),
                    "slot": str(
                        char_cfg.get("ped_name")
                        or default_slot_by_avatar.get(avatar_id, "player_zero")
                    ),
                    "source": packed.get("strategy", "unity_scene"),
                    "unity_scene": Path(effective_scene).name,
                    "marshmallow_pb": "true" if use_marshmallow else "false",
                    "custom_bones": len(packed["custom_bones"]),
                    "custom_bones_limit": max_custom_bones,
                    "chain_count": len(packed["chains"]),
                    "discarded_non_essential_chains": len(discarded_list),
                    "orphaned_physbones_removed": len(orphaned_physbones),
                },
                "bone_mapping": packed["bone_mapping"],
                "riders": packed.get("riders") or {},
                "hanging": packed.get("hanging") or {},
                "chains": packed["chains"],
            }
            if discarded_list:
                print(f"[PHYSBONES] {format_physbone_priority_summary(packed_priority_report)}")
                if verbose:
                    for disc_item in discarded_list:
                        print(
                            f"  [DROP] {disc_item['chain_key']} -> {disc_item['fallback_bone']} "
                            f"(Tier {disc_item['tier']}, score={disc_item['priority']}, {disc_item['reason']})"
                        )

    if source_used != "unity" and cfg_exists:
        loaded_data = load_physbone_config(effective_cfg)
        source_used = "cfg"
        cfg_carries_marshmallow = parse_bool_flag((loaded_data.get("metadata") or {}).get("marshmallow_pb"), default=False)
        if not use_marshmallow and not detect_marshmallow and cfg_carries_marshmallow:
            # the cfg keeps no trace of which chains came from the Marshmallow PB, so forcing it off cannot remove them
            print(f"[PhysBones] {effective_cfg} was exported with marshmallow_pb=true; its chains are used as they are (export the cfg again without it to remove them)", flush=True)
    elif source_used != "unity" and tmpl_specs and tmpl_parents and tmpl_bmap:
        # Keep explicit fallback from builtin template when scene and cfg are both absent
        fallback_chains: Dict[str, Dict[str, object]] = {}
        excluded_fallback_bones: Set[str] = set()
        for chain_key_str, gtav_name_str, source_bones_tuple, gtav_bones_tuple in tmpl_specs:
            if not use_marshmallow and chain_key_str in marsh_only_set:
                excluded_fallback_bones.update(gtav_bones_tuple)
                continue
            parent_bone_str = tmpl_parents[chain_key_str]
            fallback_chains[chain_key_str] = {
                "source_key": chain_key_str,
                "gtav_chain_name": gtav_name_str,
                "root_bone": gtav_bones_tuple[0],
                "chain_bones": list(gtav_bones_tuple),
                "source_bones": list(source_bones_tuple),
                "parent_bone": parent_bone_str,
                "parent_bone_tag": PARENT_BONE_TAGS.get(parent_bone_str, SKEL_PELVIS_TAG),
            }
        loaded_data = {
            "metadata": {
                "avatar": effective_avatar or avatar_id,
                "source": "builtin",
                "marshmallow_pb": "true" if use_marshmallow else "false",
            },
            "bone_mapping": {
                source_key: dst_v for source_key, dst_v in tmpl_bmap.items() if dst_v not in excluded_fallback_bones
            },
            "chains": fallback_chains,
        }
        source_used = "builtin"

    if source_used != "unity" and use_marshmallow and loaded_data.get("chains") is not None:
        apply_marshmallow_pb_presets(loaded_data, avatar_id)
        loaded_data.setdefault("metadata", {})["marshmallow_pb"] = "true"

    if (
        source_used != "unity"
        and loaded_data.get("chains")
        and candidate_fbxs
        and (prune_orphaned is True or bool(override_excluded_meshes) or bool(override_active_meshes))
    ):
        excluded_lower = {
            str(mesh_item).strip().lower()
            for mesh_item in override_excluded_meshes
            if str(mesh_item).strip()
        }
        active_override_lower = {
            str(mesh_item).strip().lower()
            for mesh_item in override_active_meshes
            if str(mesh_item).strip()
        }
        _all_fbx_bones, _weighted_fbx_bones, _par_fbx, mesh_weights_by_file_map, fbx_has_skin = _inspect_fbx_weights_detailed(
            candidate_fbxs, excluded_meshes=sorted(excluded_lower)
        )
        if fbx_has_skin:
            active_weighted_bones: Set[str] = set()
            disabled_weighted_bones: Set[str] = set()
            for file_mesh_map in mesh_weights_by_file_map.values():
                for mesh_low, weight_set in file_mesh_map.items():
                    is_excluded_mesh = mesh_low in excluded_lower or (
                        bool(active_override_lower) and mesh_low not in active_override_lower
                    )
                    if is_excluded_mesh:
                        disabled_weighted_bones.update(weight_set)
                    else:
                        active_weighted_bones.update(weight_set)
            prune_res = prune_orphaned_physbone_chains(
                loaded_data["chains"],
                active_weighted_bones_lower=active_weighted_bones,
                bone_mapping=loaded_data.get("bone_mapping"),
                disabled_mesh_bones_lower=(disabled_weighted_bones - active_weighted_bones),
            )
            if prune_res["orphaned_physbones"]:
                loaded_data["chains"] = prune_res["chains"]
                loaded_data["bone_mapping"] = prune_res["bone_mapping"]
                loaded_data.pop("bone_mapping_ci", None)
                orphaned_physbones.extend(prune_res["orphaned_physbones"])
                if loaded_data.get("metadata") is not None:
                    loaded_data["metadata"]["orphaned_physbones_removed"] = len(orphaned_physbones)

    chain_specs, parent_map, custom_bones, bone_mapping_lower = build_chain_specs_from_config(loaded_data)
    if operating_system.environ.get("VRC2GTAV_BUILD_GEN9") == "1":
        # Explicit configs and curated templates bypass the automatic packer. Never silently trim them.
        if len(custom_bones) > max_custom_bones:
            raise ValueError(f"Gen9 {avatar_id}: {len(custom_bones)} PhysBone bones exceed the budget of {max_custom_bones} ({source_used})")
        for chain_key, _chain_name, _sources, chain_bones in chain_specs:
            if len(chain_bones) > 16:  # kMaxBonesPerChain in gtav_physbones_math.hpp
                raise ValueError(f"Gen9 {avatar_id}: chain {chain_key!r} exceeds the runtime limit of 16 bones")
    if loaded_data.get("metadata") is not None:
        loaded_data["metadata"]["marshmallow_pb"] = "true" if use_marshmallow or cfg_carries_marshmallow else "false"
        loaded_data["metadata"]["chain_count"] = len(chain_specs)
        loaded_data["metadata"]["custom_bones"] = len(custom_bones)
        loaded_data["metadata"]["orphaned_physbones_removed"] = len(orphaned_physbones)
    effective_priority_report = packed_priority_report or build_physbone_priority_report_from_chains(
        loaded_data.get("chains") or {},
        discarded_chains=(),
        max_custom_bones=max_custom_bones,
        strategy=str((loaded_data.get("metadata") or {}).get("source") or source_used),
    )
    base_headers: Optional[List[str]] = (
        list(header_comments) if header_comments is not None else None
    )
    if effective_priority_report.get("discarded_chains") or orphaned_physbones:
        if base_headers is None:
            base_headers = [
                "# VRC2GTAV PhysBone Preset - Auto-prioritized & orphan-filtered for RAGE skeleton budget",
            ]
        base_headers.append(f"# {format_physbone_priority_summary(effective_priority_report)}")
        for orphan_item in orphaned_physbones:
            base_headers.append(
                f"#   ORPHANED REMOVED: {orphan_item['root_bone']} ({orphan_item['reason']})"
            )
        for disc_item in effective_priority_report.get("discarded_chains", ()):
            base_headers.append(
                f"#   DISCARDED [Tier {disc_item['tier']} / {disc_item['priority']}]: "
                f"{disc_item['chain_key']} -> rigid parent {disc_item['fallback_bone']} ({disc_item['reason']})"
            )
    effective_headers = tuple(base_headers) if base_headers is not None else None
    saved_path_str = ""
    # A resolved empty build must replace a previous avatar's cfg. Preset exports opt out.
    if save_cfg_path and "chains" in loaded_data and (loaded_data["chains"] or save_empty_cfg):
        written = save_physbone_config(
            save_cfg_path,
            loaded_data["chains"],
            metadata=loaded_data.get("metadata"),
            bone_mapping=loaded_data.get("bone_mapping"),
            header_comments=effective_headers,
            riders=loaded_data.get("riders"),
            hanging=loaded_data.get("hanging"),
        )
        saved_path_str = str(written)

    return {
        "source_used": source_used,
        "mode_requested": requested_source,
        "marshmallow_pb": use_marshmallow or cfg_carries_marshmallow,
        "chains": loaded_data.get("chains") or {},
        "metadata": loaded_data.get("metadata") or {},
        "bone_mapping": loaded_data.get("bone_mapping") or {},
        "bone_mapping_ci": bone_mapping_lower,
        "chain_specs": chain_specs,
        "parent_map": parent_map,
        "custom_bones": custom_bones,
        "priority_report": effective_priority_report,
        "kept_chains": effective_priority_report["kept_chains"],
        "discarded_chains": effective_priority_report["discarded_chains"],
        "orphaned_physbones": orphaned_physbones,
        "excluded_meshes": excluded_meshes_used,
        "cfg_path": effective_cfg,
        "unity_scene": effective_scene,
        "saved_cfg_path": saved_path_str,
    }


def export_character_physbones_to_cfg(
    character_section: str,
    output_cfg_path: Optional[Union[str, Path]] = None,
    unity_scene_override: Optional[Union[str, Path]] = None,
    avatar_name_override: Optional[str] = None,
    override_marshmallow: Optional[bool] = None,
    preserve_existing_cfg: bool = True,
) -> Optional[Path]:
    """
    Export or synchronize PhysBone chains & bone mappings for a protagonist or avatar preset
    into its `configs/*_physbones.cfg` preset file.
    """
    import vrc2gtav_paths as project_paths

    resolved_avatar_id: Optional[str] = None
    try:
        resolved_avatar_id = project_paths.normalize_avatar_id(character_section)
    except KeyError:
        resolved_avatar_id = None

    if resolved_avatar_id is not None:
        char_cfg = project_paths.get_avatar_paths(resolved_avatar_id)
        avatar_id = resolved_avatar_id
    else:
        char_cfg = project_paths.get_character_paths(character_section)
        avatar_id = str(char_cfg.get("avatar_id") or character_section)

    candidate_fbxs: List[Union[str, Path]] = []
    for fbx_key in ("source_fbx", "fbx_base", "fbx_outfit", "fbx_watch", "fbx_hair"):
        fbx_val = char_cfg.get(fbx_key)
        if fbx_val and fbx_val not in candidate_fbxs:
            candidate_fbxs.append(fbx_val)

    target_out = output_cfg_path or char_cfg.get("physbones_cfg")
    if not target_out:
        rel_default = DEFAULT_PHYSBONE_PRESET_RELATIVE_PATHS.get(
            avatar_id
        ) or DEFAULT_PHYSBONE_PRESET_RELATIVE_PATHS.get(character_section)
        if rel_default:
            target_out = project_paths.get_project_root() / rel_default
    if not target_out:
        raise ValueError(f"No physbones_cfg output path configured for {character_section}")

    target_path_obj = Path(project_paths.to_host_path(str(target_out)))
    should_preserve = (
        preserve_existing_cfg
        and target_path_obj.is_file()
        and unity_scene_override is None
    )

    import blendshape_helper

    existing_comments = blendshape_helper._read_leading_cfg_comments(target_path_obj)
    resolved_scene = unity_scene_override or char_cfg.get("unity_scene") or ""
    export_headers = blendshape_helper.build_cfg_header_comments(
        cfg_kind="PhysBone Preset",
        project_path=project_paths.get_project_root(),
        scene_path=resolved_scene,
        fbx_paths=candidate_fbxs,
        extra_comments=existing_comments,
    )

    hints_by_avatar = {
        "player_one_franklin": ("shinano",),
        "player_zero_michael": ("shinano", "reunion"),
        "player_two_trevor": ("milltina", "miltina"),
        "franklin": ("shinano",),
        "michael": ("shinano", "reunion"),
        "trevor": ("milltina", "miltina"),
    }
    resolved = resolve_character_physbones(
        char_cfg,
        fbx_paths=candidate_fbxs,
        character_hints=hints_by_avatar.get(avatar_id, (character_section,)),
        override_source="cfg" if should_preserve else "unity",
        override_cfg_path=target_path_obj if should_preserve else None,
        override_unity_scene=unity_scene_override,
        override_avatar_name=avatar_name_override,
        override_marshmallow=override_marshmallow,
        save_cfg_path=target_path_obj,
        save_empty_cfg=False,
        header_comments=export_headers,
    )
    return Path(resolved["saved_cfg_path"]) if resolved["saved_cfg_path"] else None


def compute_safe_local_limit_axis(
    cur_world_mat: Any,
    next_world_mat: Optional[Any],
    limit_rotation: Tuple[float, float, float],
    limit_type: int,
    node_max_angle_deg: float,
) -> Tuple[float, float, float]:
    """
    Compute `limit_axis_local` aligned to the actual child bone rest direction
    and clamped inside the node's cone limit so idle poses never flare outward.
    """
    import mathutils

    up_vec = mathutils.Vector((0.0, 1.0, 0.0))
    if next_world_mat is not None:
        local_child_vec = cur_world_mat.inverted() @ next_world_mat.translation
        local_child_dir = (
            local_child_vec.normalized()
            if local_child_vec.length > 1e-6
            else up_vec.copy()
        )
    else:
        local_child_dir = up_vec.copy()

    align_quat = up_vec.rotation_difference(local_child_dir)
    limit_euler = mathutils.Euler(
        (
            math.radians(float(limit_rotation[0])),
            math.radians(float(limit_rotation[1])),
            math.radians(float(limit_rotation[2])),
        ),
        "XYZ",
    ).to_quaternion()
    raw_axis = (align_quat @ (limit_euler @ up_vec)).normalized()

    if limit_type > 0 and next_world_mat is not None:
        if node_max_angle_deg <= 2.0:
            max_tilt_deg = 0.0
        else:
            max_tilt_deg = min(
                node_max_angle_deg * 0.78,
                max(0.0, node_max_angle_deg - 5.0),
            )
        ang_rad = local_child_dir.angle(raw_axis, 0.0)
        max_tilt_rad = math.radians(max_tilt_deg)
        if ang_rad > max_tilt_rad and ang_rad > 1e-6:
            if max_tilt_rad <= 1e-6:
                raw_axis = local_child_dir.copy()
            else:
                rot_delta = local_child_dir.rotation_difference(raw_axis)
                clamped_quat = mathutils.Quaternion(rot_delta.axis, max_tilt_rad)
                raw_axis = (clamped_quat @ local_child_dir).normalized()

    return (float(raw_axis.x), float(raw_axis.y), float(raw_axis.z))


FAR_PARENT_DISTANCE = 0.5


def nearest_ped_parent_bone(
    root_pos: Tuple[float, float, float],
    parent_name: str,
    candidate_worlds: Dict[str, Tuple[float, float, float]],
    chain_positions: Sequence[Tuple[float, float, float]] = (),
) -> str:
    """The ped bone a chain root should hang from: the resolved parent, unless it is farther than 0.5 m from the root
    and another ped bone is less than half as far (names do not always say which joint an accessory follows).
    `chain_positions` are the other real bones of the chain: if one of them is within that distance of an explicit
    parent the chain does reach it, so the avatar's hierarchy is trusted (as VRChat does) and the parent is kept. A
    pocket cord whose root bone was left at the head but whose cord hangs at the thigh keeps the thigh. The pelvis is
    also what an unmapped hierarchy falls back to, so for it only the root counts (long hair that reaches the waist
    must still move to the head). A chain that sits away from its parent along its whole length is still moved."""
    def dist_to(name: str, from_pos: Tuple[float, float, float] = root_pos) -> float:
        pos = candidate_worlds[name]
        return sum((pos[axis] - from_pos[axis]) ** 2 for axis in range(3)) ** 0.5

    if parent_name not in candidate_worlds:
        return parent_name
    current = min([dist_to(parent_name)] + [dist_to(parent_name, chain_pos) for chain_pos in chain_positions if parent_name != "SKEL_Pelvis"])
    if current <= FAR_PARENT_DISTANCE:
        return parent_name
    best = min(candidate_worlds, key=dist_to)
    return best if dist_to(best) < current * 0.5 else parent_name


def rigid_root_anchor(
    chain_bones: Sequence[str],
    root_pos: Tuple[float, float, float],
    parent_name: str,
    candidate_worlds: Dict[str, Tuple[float, float, float]],
    vertex_counts: Optional[Dict[str, int]],
) -> str:
    """The ped bone for a chain root's own mesh when it sits far from the parent the rest of the chain hangs from.

    One Unity chain can hold two things: a butterfly on the root (kept at the head by a constraint) and a pocket cord
    further down, at the thigh. The chain keeps the thigh for the cord; the root's mesh, when it is most of the chain,
    is bound to the bone it really sits on. "" when nothing has to move.
    """
    if not vertex_counts:
        return ""
    root_count = vertex_counts.get(chain_bones[0].lower(), 0)
    if root_count <= sum(vertex_counts.get(name.lower(), 0) for name in chain_bones[1:]):
        return ""
    anchor = nearest_ped_parent_bone(root_pos, parent_name, candidate_worlds)
    return "" if anchor == parent_name else anchor


def bind_rigid_root_meshes(mesh_objs: Sequence[Any], chain_records: Sequence[Dict[str, object]]) -> int:
    """Move each flagged chain root's weights onto the ped bone it sits on; returns the vertices moved."""
    moved = 0
    for record in chain_records:
        anchor = str(record.get("rigid_root_bone") or "")
        if not anchor:
            continue
        root_name = str(record["bones"][0]["name"])
        for mesh_obj in mesh_objs:
            source = mesh_obj.vertex_groups.get(root_name)
            if source is None:
                continue
            weights = [(vert.index, elem.weight) for vert in mesh_obj.data.vertices for elem in vert.groups
                       if elem.group == source.index and elem.weight > 0.0]
            if not weights:
                continue
            target = mesh_obj.vertex_groups.get(anchor) or mesh_obj.vertex_groups.new(name=anchor)
            for vert_index, weight in weights:
                target.add([vert_index], weight, "ADD")
                source.remove([vert_index])
            moved += len(weights)
        print(f"[PhysBones] {record['name']}: the root mesh follows {anchor}, the chain keeps its parent", flush=True)
    return moved


def build_dynamic_physbone_chains(
    ped_armature: Any,
    chain_specs: Sequence[Tuple[str, str, Tuple[str, ...], Tuple[str, ...]]],
    parent_map: Dict[str, str],
    chain_cfgs: Dict[str, Dict[str, object]],
    source_world_mat_func: Callable[[str], Optional[Any]],
    ped_world_matrices: Optional[Dict[str, Any]] = None,
    default_limit_rotation: Tuple[float, float, float] = (0.0, 0.0, 0.0),
    bone_vertex_counts: Optional[Dict[str, int]] = None,
) -> Tuple[List[Dict[str, object]], List[Dict[str, object]]]:
    """
    Build articulated PB_* bone injection descriptors and runtime chain records
    supporting multi-armature lookup and automatic 1-bone endpoint synthesis.
    """
    import mathutils

    custom_bones_out: List[Dict[str, object]] = []
    chain_records_out: List[Dict[str, object]] = []

    for chain_key, gtav_chain_name, src_chain_bones, gtav_chain_bones in chain_specs:
        if len(gtav_chain_bones) < 2 or not src_chain_bones:
            continue

        mapped_mats = []
        missing_flag = False
        for src_name in src_chain_bones:
            world_mat = source_world_mat_func(src_name)
            if world_mat is None:
                missing_flag = True
                break
            mapped_mats.append(world_mat.copy())

        if missing_flag or not mapped_mats:
            continue

        cfg_entry = dict(chain_cfgs.get(chain_key, {}))
        real_bone_count = len(mapped_mats)  # the tip synthesized below is not a real bone
        # Synthesize virtual tip matrix when Unity chain has only 1 bone (e.g. Butt.L/R, UN_Bag_Ring)
        while len(mapped_mats) < len(gtav_chain_bones):
            last_mat = mapped_mats[-1]
            end_point = cfg_entry.get("endpoint_position", (0.0, 0.04, 0.0))
            end_vec = mathutils.Vector(
                (float(end_point[0]), float(end_point[1]), float(end_point[2]))
            )
            if end_vec.length < 0.015:
                end_vec = mathutils.Vector((0.0, 0.035, 0.0))
            # Respect previous world scale (~1.1x) roughly via normalized orientation offset
            world_tip_pos = last_mat.translation + (last_mat.to_3x3().normalized() @ end_vec)
            tip_mat = last_mat.to_3x3().to_4x4()
            tip_mat.translation = world_tip_pos
            mapped_mats.append(tip_mat)

        lim_rot = cfg_entry.get("limit_rotation", default_limit_rotation)
        limit_type = int(cfg_entry.get("limit_type", 1))
        max_angle_curve = cfg_entry.get("max_angle_x_curve", [])
        base_angle_x = float(cfg_entry.get("max_angle_x", 50.0))

        seg_lengths = [
            float((mapped_mats[idx + 1].translation - mapped_mats[idx].translation).length)
            for idx in range(len(mapped_mats) - 1)
        ]
        total_len = sum(seg_lengths) or 1e-6

        root_parent_name = parent_map.get(gtav_chain_bones[0], "SKEL_Pelvis")
        # a chain hanging from another chain sits on a bone built just above, not yet in the armature
        built_worlds = {item["name"]: item["world_matrix"] for item in custom_bones_out}
        while root_parent_name.startswith("PB_") and root_parent_name not in built_worlds and root_parent_name in parent_map:
            root_parent_name = parent_map[root_parent_name]  # the host chain was pruned: climb to what remains
        if root_parent_name in built_worlds:
            root_parent_world = built_worlds[root_parent_name]
        elif ped_world_matrices and root_parent_name in ped_world_matrices:
            root_parent_world = ped_world_matrices[root_parent_name]
        else:
            parent_pose = ped_armature.pose.bones.get(root_parent_name)
            root_parent_world = (
                (ped_armature.matrix_world @ parent_pose.matrix)
                if parent_pose is not None
                else mathutils.Matrix.Identity(4)
            )

        rigid_anchor = ""
        if not root_parent_name.startswith("PB_"):
            # The avatar's own hierarchy can hang a chain from a joint far from where it sits (a constraint follows the
            # foot while the bone is parented to the hips): the chain then follows the wrong joint at runtime.
            candidate_worlds: Dict[str, Tuple[float, float, float]] = {}
            for cand_name in PARENT_BONE_TAGS:
                cand_mat = (ped_world_matrices or {}).get(cand_name)
                if cand_mat is None:
                    cand_pose = ped_armature.pose.bones.get(cand_name)
                    cand_mat = (ped_armature.matrix_world @ cand_pose.matrix) if cand_pose is not None else None
                if cand_mat is not None:
                    cand_pos = cand_mat.translation
                    candidate_worlds[cand_name] = (float(cand_pos.x), float(cand_pos.y), float(cand_pos.z))
            root_pos = mapped_mats[0].translation
            nearest_parent = nearest_ped_parent_bone(
                (float(root_pos.x), float(root_pos.y), float(root_pos.z)), root_parent_name, candidate_worlds,
                tuple((float(bone_mat.translation.x), float(bone_mat.translation.y), float(bone_mat.translation.z)) for bone_mat in mapped_mats[1:real_bone_count]),
            )
            if nearest_parent == root_parent_name:
                rigid_anchor = rigid_root_anchor(
                    gtav_chain_bones, (float(root_pos.x), float(root_pos.y), float(root_pos.z)), root_parent_name,
                    candidate_worlds, bone_vertex_counts)
            if nearest_parent != root_parent_name:
                print(f"[PhysBones] {gtav_chain_name}: parent {root_parent_name} is far from the chain, using {nearest_parent}", flush=True)
                root_parent_name = nearest_parent
                parent_pose_near = ped_armature.pose.bones.get(root_parent_name)
                root_parent_world = (
                    ped_world_matrices[root_parent_name] if ped_world_matrices and root_parent_name in ped_world_matrices
                    else (ped_armature.matrix_world @ parent_pose_near.matrix) if parent_pose_near is not None else root_parent_world
                )

        parent_world_mat = root_parent_world
        chain_bone_records: List[Dict[str, object]] = []
        cum_len = 0.0
        for node_idx, gtav_bone_name in enumerate(gtav_chain_bones):
            cur_world_mat = mapped_mats[node_idx]
            next_world_mat = (
                mapped_mats[node_idx + 1]
                if node_idx + 1 < len(mapped_mats)
                else None
            )
            parent_name = root_parent_name if node_idx == 0 else parent_map.get(gtav_bone_name, gtav_chain_bones[node_idx - 1])
            bone_tag = compute_gtav_bone_tag(gtav_bone_name)
            if node_idx < len(seg_lengths):
                seg_len = seg_lengths[node_idx]
            else:
                seg_len = 0.025

            chain_time = min(1.0, max(0.0, cum_len / total_len))
            angle_scale = evaluate_curve(max_angle_curve, chain_time, default_val=1.0)
            node_max_angle = base_angle_x * angle_scale
            lim_axis_vec = compute_safe_local_limit_axis(
                cur_world_mat,
                next_world_mat,
                lim_rot,
                limit_type,
                node_max_angle,
            )

            custom_bones_out.append(
                {
                    "name": gtav_bone_name,
                    "parent_name": parent_name,
                    "tag": bone_tag,
                    "world_matrix": cur_world_mat,
                    "length": max(0.015, float(seg_len)),
                }
            )

            local_mat = parent_world_mat.inverted() @ cur_world_mat
            loc_pos, loc_rot, _unused_scale = local_mat.decompose()
            chain_bone_records.append(
                {
                    "name": gtav_bone_name,
                    "tag": bone_tag,
                    "local_pos": (float(loc_pos.x), float(loc_pos.y), float(loc_pos.z)),
                    "local_rot": (
                        float(loc_rot.x),
                        float(loc_rot.y),
                        float(loc_rot.z),
                        float(loc_rot.w),
                    ),
                    "limit_axis_local": lim_axis_vec,
                }
            )
            if node_idx < len(seg_lengths):
                cum_len += seg_lengths[node_idx]
            parent_world_mat = cur_world_mat

        chain_records_out.append(
            {
                "rigid_root_bone": rigid_anchor,  # where the root's own mesh goes ("" = stays in the chain)
                "name": gtav_chain_name,
                "parent_bone_tag": (
                    compute_gtav_bone_tag(root_parent_name) if root_parent_name.startswith("PB_")
                    else int(cfg_entry.get("parent_bone_tag", PARENT_BONE_TAGS.get(root_parent_name, SKEL_PELVIS_TAG)))
                    if root_parent_name == parent_map.get(gtav_chain_bones[0], "SKEL_Pelvis")
                    else PARENT_BONE_TAGS.get(root_parent_name, SKEL_PELVIS_TAG)
                ),
                "config": cfg_entry,
                "bones": chain_bone_records,
            }
        )

    return custom_bones_out, chain_records_out


def build_avatar_physbone_chains(
    ped_armature,
    vrc_armature,
    chain_specs: Sequence[Tuple[str, str, Tuple[str, ...], Tuple[str, ...]]],
    parent_map: Dict[str, str],
    cfg_path: Optional[str | Path] = None,
    world_transform_func: Optional[Callable[[object], object]] = None,
    default_limit_rotation: Tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> Tuple[List[Dict[str, object]], List[Dict[str, object]]]:
    """
    Build articulated PB_* bone injection descriptors and runtime chain records
    for a posed source armature mapped onto ped_armature.
    """
    import mathutils

    loaded_cfg = (
        load_physbone_config(cfg_path)
        if cfg_path and Path(cfg_path).is_file()
        else {"chains": {}}
    )
    chain_cfgs = loaded_cfg.get("chains", {})
    vrc_bones_lower = {pbone.name.lower(): pbone for pbone in vrc_armature.pose.bones}
    identity_mat = mathutils.Matrix.Identity(4)

    custom_bones: List[Dict[str, object]] = []
    chain_records: List[Dict[str, object]] = []

    for chain_key, gtav_chain_name, src_chain_bones, gtav_chain_bones in chain_specs:
        if any(src_name.lower() not in vrc_bones_lower for src_name in src_chain_bones):
            continue
        if len(gtav_chain_bones) < 2:
            continue

        mapped_world_mats: List[mathutils.Matrix] = []
        for src_name in src_chain_bones:
            pose_bone = vrc_bones_lower[src_name.lower()]
            src_world = vrc_armature.matrix_world @ pose_bone.matrix
            tgt_world = world_transform_func(src_world) if world_transform_func else src_world.copy()
            mapped_world_mats.append(tgt_world)

        cfg_entry = dict(chain_cfgs.get(chain_key, {}))
        lim_rot = cfg_entry.get("limit_rotation", default_limit_rotation)
        limit_type = int(cfg_entry.get("limit_type", 1))
        max_angle_curve = cfg_entry.get("max_angle_x_curve", [])
        base_angle_x = float(cfg_entry.get("max_angle_x", 50.0))
        seg_lengths = [
            float((mapped_world_mats[idx + 1].translation - mapped_world_mats[idx].translation).length)
            for idx in range(len(mapped_world_mats) - 1)
        ]
        total_len = sum(seg_lengths) or 1e-6

        root_parent_name = parent_map[gtav_chain_bones[0]]
        root_parent_tag = int(
            cfg_entry.get("parent_bone_tag")
            or PARENT_BONE_TAGS.get(root_parent_name, SKEL_HEAD_TAG)
        )
        parent_pose = ped_armature.pose.bones.get(root_parent_name)
        parent_world_mat = (
            (ped_armature.matrix_world @ parent_pose.matrix)
            if parent_pose is not None
            else identity_mat
        )

        chain_bone_records: List[Dict[str, object]] = []
        cur_parent_world = parent_world_mat
        cum_len = 0.0
        for node_idx, gtav_bone_name in enumerate(gtav_chain_bones):
            cur_world_mat = mapped_world_mats[node_idx]
            next_world_mat = (
                mapped_world_mats[node_idx + 1]
                if node_idx + 1 < len(mapped_world_mats)
                else None
            )
            parent_name = parent_map[gtav_bone_name]
            bone_tag = compute_gtav_bone_tag(gtav_bone_name)
            if node_idx < len(seg_lengths):
                seg_len = max(0.015, seg_lengths[node_idx])
            else:
                seg_len = 0.025

            chain_time = min(1.0, max(0.0, cum_len / total_len))
            angle_scale = evaluate_curve(max_angle_curve, chain_time, default_val=1.0)
            node_max_angle = base_angle_x * angle_scale
            lim_axis_tuple = compute_safe_local_limit_axis(
                cur_world_mat,
                next_world_mat,
                lim_rot,
                limit_type,
                node_max_angle,
            )

            custom_bones.append(
                {
                    "name": gtav_bone_name,
                    "parent_name": parent_name,
                    "tag": bone_tag,
                    "world_matrix": cur_world_mat,
                    "length": seg_len,
                }
            )

            local_mat = cur_parent_world.inverted() @ cur_world_mat
            loc_pos, loc_rot, _unused_scale = local_mat.decompose()
            chain_bone_records.append(
                {
                    "name": gtav_bone_name,
                    "tag": bone_tag,
                    "local_pos": (float(loc_pos.x), float(loc_pos.y), float(loc_pos.z)),
                    "local_rot": (float(loc_rot.x), float(loc_rot.y), float(loc_rot.z), float(loc_rot.w)),
                    "limit_axis_local": lim_axis_tuple,
                }
            )
            if node_idx < len(seg_lengths):
                cum_len += seg_lengths[node_idx]
            cur_parent_world = cur_world_mat

        chain_records.append(
            {
                "name": gtav_chain_name,
                "parent_bone_tag": root_parent_tag,
                "config": cfg_entry,
                "bones": chain_bone_records,
            }
        )

    return custom_bones, chain_records
