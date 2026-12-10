#!/usr/bin/env python3
"""
animator_manifest_layer.py
==========================
Offline extractor that reads a VRChat avatar from a Unity `.unity` scene or
`.prefab` (including nested `PrefabInstance` overrides and Modular Avatar
components) and compiles a portable per-avatar JSON manifest containing:
  - `VRCAvatarDescriptor` metadata (playable layers, eye look, lip sync)
  - Merged parameters (`VRCExpressionParameters`, `MA Parameters`, implicit
    `MA Menu Item` parameters, controller parameters, and referenced built-ins)
  - 8-sector paginated Expressions Menu graph (`VRCExpressionsMenu`,
    `MA Menu Installer`, `MA Menu Item`, `MA Menu Group`)
  - Normalized state machines for `Base`, `Additive`, `Gesture`, `Action`, `FX`
    (with `Base` disabled by default and auto-yielding to GTA V poses, and
    `Additive` enabled by default), plus `MA Merge Animator` / `MA Merge BlendTree`
"""

from __future__ import annotations

import argparse
import copy
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

MODULE_DIR = Path(__file__).resolve().parent
COMMON_TOOLS_DIR = MODULE_DIR.parent
for _path_entry in (MODULE_DIR, COMMON_TOOLS_DIR):
    if str(_path_entry) not in sys.path:
        sys.path.insert(0, str(_path_entry))

import animator_controller_layer as ctrl_layer
import animator_menu_layer as menu_layer
import ndmf_bake_layer
import fx_default_layer as base_yaml
import vrc2gtav_i18n as project_i18n


MANIFEST_SCHEMA_VERSION = 1
KEYFRAME_FORMAT_VERSION = "compact_array_v1"
MAX_PREFAB_DEPTH = 6

# Modular Avatar script GUIDs verified from Packages/nadena.dev.modular-avatar/Runtime/
MA_MERGE_ANIMATOR_GUID = "1bb122659f724ebf85fe095ac02dc339"
MA_PARAMETERS_GUID = "71a96d4ea0c344f39e277d82035bf9bd"
MA_MERGE_BLENDTREE_GUID = "229dd561ca024a6588e388160921a70f"
MA_MENU_INSTALLER_GUID = menu_layer.MA_MENU_INSTALLER_GUID
MA_MENU_ITEM_GUID = menu_layer.MA_MENU_ITEM_GUID
MA_MENU_GROUP_GUID = menu_layer.MA_MENU_GROUP_GUID
MA_MENU_INSTALL_TARGET_GUID = menu_layer.MA_MENU_INSTALL_TARGET_GUID

MA_PARAM_SYNC_TYPES: Dict[int, str] = {
    0: "not_synced",
    1: "int",
    2: "float",
    3: "bool",
}

VRC_EXP_PARAM_TYPES: Dict[int, str] = {
    0: "int",
    1: "float",
    2: "bool",
}

PHYSBONE_PARAM_SUFFIXES: Tuple[str, ...] = (
    "_IsGrabbed",
    "_IsPosed",
    "_Angle",
    "_Stretch",
    "_Squish",
)

ANIMATION_EXTRA_SUFFIXES: Tuple[str, ...] = (
    ".mask.meta",
    ".fbx.meta",
)

ICON_EXTRA_SUFFIXES: Tuple[str, ...] = (
    ".png.meta",
    ".jpg.meta",
    ".jpeg.meta",
    ".tga.meta",
    ".webp.meta",
    ".psd.meta",
)

EYELID_TYPE_NAMES: Dict[int, str] = {
    0: "none",
    1: "bones",
    2: "blendshapes",
    3: "face_tracking",
}

LIP_SYNC_STYLE_NAMES: Dict[int, str] = {
    0: "default",
    1: "jaw_flap_bone",
    2: "jaw_flap_blendshape",
    3: "viseme_blendshape",
    4: "viseme_parameter_only",
    5: "viseme_blendshape_face_tracking",
}

# Playable Layer execution order and GTA V runtime policy per user decisions.
PLAYABLE_SLOT_SPECS: Tuple[Dict[str, Any], ...] = (
    {
        "slot_name": "base",
        "anim_layer_type": 0,
        "enabled_by_default": False,
        "optional": True,
        "auto_yield_to_gta": True,
        "yield_contexts": ["aiming", "vehicle", "ragdoll", "combat", "climbing", "swimming"],
        "blending_mode": "override",
        "default_weight": 1.0,
        "default_mask_policy": "full_body",
    },
    {
        "slot_name": "additive",
        "anim_layer_type": 2,
        "enabled_by_default": True,
        "optional": True,
        "auto_yield_to_gta": False,
        "yield_contexts": [],
        "blending_mode": "additive",
        "default_weight": 1.0,
        "default_mask_policy": "muscles_only",
    },
    {
        "slot_name": "gesture",
        "anim_layer_type": 3,
        "enabled_by_default": True,
        "optional": False,
        "auto_yield_to_gta": False,
        "yield_contexts": [],
        "blending_mode": "override",
        "default_weight": 1.0,
        "default_mask_policy": "hands_only",
    },
    {
        "slot_name": "action",
        "anim_layer_type": 4,
        "enabled_by_default": True,
        "optional": False,
        "auto_yield_to_gta": False,
        "yield_contexts": [],
        "blending_mode": "override",
        "default_weight": 0.0,
        "default_mask_policy": "full_body",
    },
    {
        "slot_name": "fx",
        "anim_layer_type": 5,
        "enabled_by_default": True,
        "optional": False,
        "auto_yield_to_gta": False,
        "yield_contexts": [],
        "blending_mode": "override",
        "default_weight": 1.0,
        "default_mask_policy": "fx_no_muscles",
    },
)

SPECIAL_SLOT_SPECS: Tuple[Tuple[int, str], ...] = (
    (6, "sitting"),
    (7, "tpose"),
    (8, "ikpose"),
)

# VRChat SDK 3.x built-in Animator parameters: name -> (type, default_value, gtav_runtime_fed)
BUILTIN_VRCHAT_PARAMETERS: Dict[str, Tuple[str, Any, bool]] = {
    "IsLocal": ("bool", True, True),
    "PreviewMode": ("int", 0, False),
    "IsAnimatorEnabled": ("bool", True, True),
    "Viseme": ("int", 0, False),
    "Voice": ("float", 0.0, False),
    "MuteSelf": ("bool", False, False),
    "Earmuffs": ("bool", False, False),
    "GestureLeft": ("int", 0, True),
    "GestureRight": ("int", 0, True),
    "GestureLeftWeight": ("float", 0.0, True),
    "GestureRightWeight": ("float", 0.0, True),
    "VelocityX": ("float", 0.0, True),
    "VelocityY": ("float", 0.0, True),
    "VelocityZ": ("float", 0.0, True),
    "VelocityMagnitude": ("float", 0.0, True),
    "AngularY": ("float", 0.0, True),
    "Upright": ("float", 1.0, True),
    "Grounded": ("bool", True, True),
    "Seated": ("bool", False, True),
    "InStation": ("bool", False, True),
    "AFK": ("bool", False, True),
    "TrackingType": ("int", 3, True),
    "VRMode": ("int", 0, True),
    "AvatarVersion": ("int", 3, True),
    "IsOnFriendsList": ("bool", False, False),
    "ScaleModified": ("bool", False, False),
    "ScaleFactor": ("float", 1.0, True),
    "ScaleFactorInverse": ("float", 1.0, True),
    "EyeHeightAsMeters": ("float", 1.6, False),
    "EyeHeightAsPercent": ("float", 0.5, False),
}

_RELEVANT_SCENE_TOKENS: Tuple[str, ...] = (
    "baseAnimationLayers",
    "expressionsMenu",
    "expressionParameters",
    "menuToAppend",
    "installTargetMenu",
    "layerType:",
    "nameOrPrefix",
    "MenuSource:",
    "targetObject:",
    "BlendTree:",
    "installer:",
    "m_Elasticity:",  # Dynamic Bone, so u2r_dynamic_bone_check can refuse it
    MA_MERGE_ANIMATOR_GUID,
    MA_PARAMETERS_GUID,
    MA_MENU_INSTALLER_GUID,
    MA_MENU_ITEM_GUID,
    MA_MENU_GROUP_GUID,
    MA_MERGE_BLENDTREE_GUID,
    MA_MENU_INSTALL_TARGET_GUID,
)

_ARRAY_INDEX_RE = re.compile(r"^Array\.data\[(\d+)\]$")


@dataclass
class _SceneNode:
    """Flattened active GameObject node under the avatar (combining scene + PrefabInstances)."""

    node_key: str
    name: str
    path: str
    order: int
    active: bool
    source_doc_path: Path
    source_game_obj_fid: str
    components: List[Tuple[str, Dict[str, Any]]] = field(default_factory=list)
    children: List["_SceneNode"] = field(default_factory=list)
    param_remap: Dict[str, str] = field(default_factory=dict)
    prefix_remap: Dict[str, str] = field(default_factory=dict)


def _find_project_root(source_path: Path) -> Path:
    resolved = Path(source_path).resolve()
    for ancestor in resolved.parents:
        if ancestor.name.lower() == "assets":
            return ancestor.parent
    return resolved.parent


def _load_relevant_docs(asset_path: Path) -> Dict[str, Tuple[str, Dict[str, Any]]]:
    """Load GameObject, Transform, RectTransform, SkinnedMeshRenderer, PrefabInstance, and VRC/MA MonoBehaviours."""
    return base_yaml.load_unity_docs(
        asset_path,
        lambda cls_id, body: cls_id in ("1", "4", "224", "137", "1001")
        or (cls_id == "114" and any(token in body for token in _RELEVANT_SCENE_TOKENS)),
    )


def _apply_property_override(target_fields: Dict[str, Any], prop_path: str, value: Any, obj_ref: Any) -> None:
    """Apply one Unity `PrefabInstance` `m_Modifications` entry onto a cloned component/GameObject dict."""
    if not prop_path:
        return
    use_obj_ref = isinstance(obj_ref, dict) and (
        base_yaml._ref_id(obj_ref) != "0" or (base_yaml._ref_guid(obj_ref) not in ("", "0" * 32))
    )
    assigned_val = copy.deepcopy(obj_ref) if use_obj_ref else value

    raw_parts = prop_path.split(".")
    tokens: List[Any] = []
    part_idx = 0
    while part_idx < len(raw_parts):
        if part_idx + 1 < len(raw_parts) and raw_parts[part_idx] == "Array":
            arr_match = _ARRAY_INDEX_RE.match(f"Array.{raw_parts[part_idx + 1]}")
            if arr_match:
                tokens.append(int(arr_match.group(1)))
                part_idx += 2
                continue
        tokens.append(raw_parts[part_idx])
        part_idx += 1

    cursor: Any = target_fields
    for token_idx, token in enumerate(tokens[:-1]):
        next_token = tokens[token_idx + 1]
        if isinstance(token, int):
            if not isinstance(cursor, list):
                return
            while len(cursor) <= token:
                cursor.append([] if isinstance(next_token, int) else {})
            if cursor[token] is None or not isinstance(cursor[token], (dict, list)):
                cursor[token] = [] if isinstance(next_token, int) else {}
            cursor = cursor[token]
        else:
            if not isinstance(cursor, dict):
                return
            existing = cursor.get(token)
            if isinstance(next_token, int):
                if not isinstance(existing, list):
                    cursor[token] = []
            elif not isinstance(existing, dict):
                cursor[token] = {}
            cursor = cursor[token]

    last_token = tokens[-1]
    if isinstance(last_token, int):
        if isinstance(cursor, list):
            while len(cursor) <= last_token:
                cursor.append(None)
            cursor[last_token] = assigned_val
    elif isinstance(cursor, dict):
        cursor[last_token] = assigned_val


def _index_prefab_modifications(
    prefab_inst_fields: Dict[str, Any],
) -> Tuple[Dict[str, List[Tuple[str, Any, Any]]], Set[str], Set[str]]:
    """Return `(mods_by_target_fid, removed_comp_fids, removed_obj_fids)` for one `PrefabInstance`."""
    mod_block = prefab_inst_fields.get("m_Modification")
    mod_dict = mod_block if isinstance(mod_block, dict) else {}
    mods_by_fid: Dict[str, List[Tuple[str, Any, Any]]] = {}
    for mod_entry in base_yaml._as_list(mod_dict.get("m_Modifications")):
        if not isinstance(mod_entry, dict):
            continue
        target_fid = base_yaml._ref_id(mod_entry.get("target"))
        if target_fid == "0":
            continue
        mods_by_fid.setdefault(target_fid, []).append(
            (
                str(mod_entry.get("propertyPath", "") or ""),
                mod_entry.get("value", ""),
                mod_entry.get("objectReference"),
            )
        )
    removed_comps = {
        base_yaml._ref_id(ref)
        for ref in base_yaml._as_list(mod_dict.get("m_RemovedComponents"))
        if base_yaml._ref_id(ref) != "0"
    }
    removed_objs = {
        base_yaml._ref_id(ref)
        for ref in base_yaml._as_list(mod_dict.get("m_RemovedGameObjects"))
        if base_yaml._ref_id(ref) != "0"
    }
    return mods_by_fid, removed_comps, removed_objs


class _SceneTreeBuilder:
    """Builds a unified active GameObject hierarchy expanding nested `PrefabInstance` assets."""

    def __init__(
        self,
        source_path: Path,
        resolve_guid: Callable[[str, Path], Optional[Path]],
        *,
        include_inactive_ma: bool = False,
        warnings: Optional[List[str]] = None,
    ) -> None:
        self.source_path = Path(source_path)
        self.resolve_guid = resolve_guid
        self.include_inactive_ma = include_inactive_ma
        self.warnings = warnings if warnings is not None else []
        self.doc_cache: Dict[str, Dict[str, Tuple[str, Dict[str, Any]]]] = {}
        self.node_counter = 0
        self.expanded_prefabs = 0
        self.node_by_doc_obj: Dict[Tuple[str, str], _SceneNode] = {}
        self.smr_game_obj_name: Dict[Tuple[str, str], str] = {}

    def _get_docs(self, asset_path: Path) -> Dict[str, Tuple[str, Dict[str, Any]]]:
        cache_key = str(Path(asset_path)).lower()
        if cache_key not in self.doc_cache:
            self.doc_cache[cache_key] = _load_relevant_docs(asset_path)
        return self.doc_cache[cache_key]

    def _index_doc_structure(
        self,
        docs: Dict[str, Tuple[str, Dict[str, Any]]],
        doc_path: Path,
    ) -> Dict[str, Any]:
        game_objs: Dict[str, Dict[str, Any]] = {}
        xforms: Dict[str, Dict[str, Any]] = {}
        xform_of_obj: Dict[str, str] = {}
        comps_of_obj: Dict[str, List[Tuple[str, Dict[str, Any]]]] = {}
        smr_of_obj: Dict[str, List[str]] = {}
        prefab_insts_by_fid: Dict[str, Dict[str, Any]] = {}
        prefab_insts_by_father: Dict[str, List[Tuple[str, Dict[str, Any]]]] = {}
        added_comps_by_inst: Dict[str, Dict[str, List[Tuple[str, Dict[str, Any]]]]] = {}
        added_xforms_by_inst: Dict[str, Dict[str, List[str]]] = {}
        added_prefabs_by_inst: Dict[str, Dict[str, List[Tuple[str, Dict[str, Any]]]]] = {}
        stripped_obj_map: Dict[str, Tuple[str, str]] = {}
        stripped_xform_map: Dict[str, Tuple[str, str]] = {}

        for fid, (cls_id, fields) in docs.items():
            if cls_id == "1":
                inst_fid = base_yaml._ref_id(fields.get("m_PrefabInstance"))
                orig_fid = base_yaml._ref_id(fields.get("m_CorrespondingSourceObject"))
                if inst_fid != "0" and orig_fid != "0" and "m_Name" not in fields:
                    stripped_obj_map[fid] = (inst_fid, orig_fid)
                else:
                    game_objs[fid] = fields
            elif cls_id in ("4", "224"):
                inst_fid = base_yaml._ref_id(fields.get("m_PrefabInstance"))
                orig_fid = base_yaml._ref_id(fields.get("m_CorrespondingSourceObject"))
                if inst_fid != "0" and orig_fid != "0" and "m_LocalPosition" not in fields:
                    stripped_xform_map[fid] = (inst_fid, orig_fid)
                else:
                    xforms[fid] = fields
                    obj_fid = base_yaml._ref_id(fields.get("m_GameObject"))
                    if obj_fid != "0":
                        xform_of_obj[obj_fid] = fid
            elif cls_id == "1001":
                prefab_insts_by_fid[fid] = fields

        for inst_fid, fields in prefab_insts_by_fid.items():
            mod_block = fields.get("m_Modification")
            father_fid = (
                base_yaml._ref_id(mod_block.get("m_TransformParent"))
                if isinstance(mod_block, dict)
                else "0"
            )
            if father_fid in stripped_xform_map:
                parent_inst_fid, orig_xform_fid = stripped_xform_map[father_fid]
                added_prefabs_by_inst.setdefault(parent_inst_fid, {}).setdefault(orig_xform_fid, []).append(
                    (inst_fid, fields)
                )
            else:
                prefab_insts_by_father.setdefault(father_fid, []).append((inst_fid, fields))

        for xform_fid, xform_fields in xforms.items():
            father_fid = base_yaml._ref_id(xform_fields.get("m_Father"))
            if father_fid in stripped_xform_map:
                parent_inst_fid, orig_xform_fid = stripped_xform_map[father_fid]
                added_xforms_by_inst.setdefault(parent_inst_fid, {}).setdefault(orig_xform_fid, []).append(xform_fid)

        doc_key = str(doc_path).lower()
        for fid, (cls_id, fields) in docs.items():
            if cls_id == "114":
                obj_fid = base_yaml._ref_id(fields.get("m_GameObject"))
                if obj_fid in stripped_obj_map:
                    inst_fid, orig_fid = stripped_obj_map[obj_fid]
                    added_comps_by_inst.setdefault(inst_fid, {}).setdefault(orig_fid, []).append((fid, fields))
                elif obj_fid != "0":
                    comps_of_obj.setdefault(obj_fid, []).append((fid, fields))
            elif cls_id == "137":
                obj_fid = base_yaml._ref_id(fields.get("m_GameObject"))
                if obj_fid != "0":
                    smr_of_obj.setdefault(obj_fid, []).append(fid)
                    if obj_fid in game_objs:
                        obj_name = str(game_objs[obj_fid].get("m_Name", "") or "")
                        if obj_name:
                            self.smr_game_obj_name[(doc_key, fid)] = obj_name

        return {
            "game_objs": game_objs,
            "xforms": xforms,
            "xform_of_obj": xform_of_obj,
            "comps_of_obj": comps_of_obj,
            "smr_of_obj": smr_of_obj,
            "prefab_insts_by_fid": prefab_insts_by_fid,
            "prefab_insts_by_father": prefab_insts_by_father,
            "added_comps_by_inst": added_comps_by_inst,
            "added_xforms_by_inst": added_xforms_by_inst,
            "added_prefabs_by_inst": added_prefabs_by_inst,
            "stripped_xform_map": stripped_xform_map,
        }

    def _find_prefab_root_xform(self, struct_info: Dict[str, Any]) -> str:
        for xform_fid, xform_fields in struct_info["xforms"].items():
            if base_yaml._ref_id(xform_fields.get("m_Father")) == "0":
                obj_fid = base_yaml._ref_id(xform_fields.get("m_GameObject"))
                if obj_fid in struct_info["game_objs"]:
                    return xform_fid
        return next(iter(struct_info["xforms"].keys()), "")

    def _expand_prefab_instance(
        self,
        parent_doc_path: Path,
        parent_struct: Dict[str, Any],
        inst_fid: str,
        inst_fields: Dict[str, Any],
        parent_path: str,
        *,
        is_avatar_root: bool = False,
        depth: int = 0,
    ) -> Optional[_SceneNode]:
        prefab_guid = base_yaml._ref_guid(inst_fields.get("m_SourcePrefab")).lower()
        if not prefab_guid or prefab_guid == "0" * 32:
            return None
        prefab_path = self.resolve_guid(prefab_guid, parent_doc_path)
        if not prefab_path or not prefab_path.is_file() or prefab_path.suffix.lower() != ".prefab":
            return None
        child_mods, child_removed_comps, child_removed_objs = _index_prefab_modifications(inst_fields)
        child_added_comps = parent_struct["added_comps_by_inst"].get(inst_fid, {})
        child_added_xforms = parent_struct["added_xforms_by_inst"].get(inst_fid, {})
        child_added_prefabs = parent_struct["added_prefabs_by_inst"].get(inst_fid, {})
        prefab_docs = self._get_docs(prefab_path)
        prefab_struct = self._index_doc_structure(prefab_docs, prefab_path)
        prefab_root_xform = self._find_prefab_root_xform(prefab_struct)
        if not prefab_root_xform:
            return None
        self.expanded_prefabs += 1
        return self._expand_transform(
            prefab_path,
            prefab_struct,
            prefab_root_xform,
            parent_path,
            is_avatar_root=is_avatar_root,
            mods_by_fid=child_mods,
            removed_comps=child_removed_comps,
            removed_objs=child_removed_objs,
            added_comps_lookup=child_added_comps,
            host_doc_path=parent_doc_path,
            host_struct=parent_struct,
            added_xforms_lookup=child_added_xforms,
            added_prefabs_lookup=child_added_prefabs,
            depth=depth + 1,
        )

    def _expand_transform(
        self,
        doc_path: Path,
        struct_info: Dict[str, Any],
        xform_fid: str,
        parent_path: str,
        *,
        is_avatar_root: bool = False,
        mods_by_fid: Optional[Dict[str, List[Tuple[str, Any, Any]]]] = None,
        removed_comps: Optional[Set[str]] = None,
        removed_objs: Optional[Set[str]] = None,
        added_comps_lookup: Optional[Dict[str, List[Tuple[str, Dict[str, Any]]]]] = None,
        host_doc_path: Optional[Path] = None,
        host_struct: Optional[Dict[str, Any]] = None,
        added_xforms_lookup: Optional[Dict[str, List[str]]] = None,
        added_prefabs_lookup: Optional[Dict[str, List[Tuple[str, Dict[str, Any]]]]] = None,
        depth: int = 0,
    ) -> Optional[_SceneNode]:
        if depth > MAX_PREFAB_DEPTH or xform_fid not in struct_info["xforms"]:
            return None
        xform_fields = struct_info["xforms"][xform_fid]
        obj_fid = base_yaml._ref_id(xform_fields.get("m_GameObject"))
        if obj_fid not in struct_info["game_objs"]:
            return None
        if removed_objs and obj_fid in removed_objs:
            return None

        obj_fields = copy.deepcopy(struct_info["game_objs"][obj_fid])
        if mods_by_fid and obj_fid in mods_by_fid:
            for prop_path, mod_val, obj_ref in mods_by_fid[obj_fid]:
                _apply_property_override(obj_fields, prop_path, mod_val, obj_ref)

        tag_str = str(obj_fields.get("m_TagString", "") or "")
        if tag_str == "EditorOnly":
            return None
        is_active = str(obj_fields.get("m_IsActive", "1")) != "0"
        if not is_avatar_root and not is_active and not self.include_inactive_ma:
            return None

        node_name = str(obj_fields.get("m_Name", "") or "").strip()
        node_path = "" if is_avatar_root else (f"{parent_path}/{node_name}" if parent_path else node_name)
        node_order = self.node_counter
        self.node_counter += 1

        resolved_comps: List[Tuple[str, Dict[str, Any]]] = []
        for comp_fid, comp_fields in struct_info["comps_of_obj"].get(obj_fid, []):
            if removed_comps and comp_fid in removed_comps:
                continue
            cloned_comp = copy.deepcopy(comp_fields)
            if mods_by_fid and comp_fid in mods_by_fid:
                for prop_path, mod_val, obj_ref in mods_by_fid[comp_fid]:
                    _apply_property_override(cloned_comp, prop_path, mod_val, obj_ref)
            resolved_comps.append((comp_fid, cloned_comp))

        if added_comps_lookup and obj_fid in added_comps_lookup:
            for extra_fid, extra_fields in added_comps_lookup[obj_fid]:
                resolved_comps.append((extra_fid, copy.deepcopy(extra_fields)))

        doc_key = str(doc_path).lower()
        node = _SceneNode(
            node_key=f"{doc_key}:{obj_fid}:{node_order}",
            name=node_name,
            path=node_path,
            order=node_order,
            active=is_active,
            source_doc_path=doc_path,
            source_game_obj_fid=obj_fid,
            components=resolved_comps,
        )
        self.node_by_doc_obj[(doc_key, obj_fid)] = node

        # Record SMR name mappings inside expanded prefabs in O(1).
        for smr_fid in struct_info["smr_of_obj"].get(obj_fid, []):
            self.smr_game_obj_name[(doc_key, smr_fid)] = node_name

        # Expand regular children and stripped PrefabInstances in exact Unity `m_Children` sibling order.
        expanded_inst_fids: Set[str] = set()
        stripped_xforms = struct_info["stripped_xform_map"]
        inst_by_fid = struct_info["prefab_insts_by_fid"]
        for child_ref in base_yaml._as_list(xform_fields.get("m_Children")):
            child_fid = base_yaml._ref_id(child_ref)
            if child_fid in struct_info["xforms"]:
                child_node = self._expand_transform(
                    doc_path,
                    struct_info,
                    child_fid,
                    node_path,
                    mods_by_fid=mods_by_fid,
                    removed_comps=removed_comps,
                    removed_objs=removed_objs,
                    added_comps_lookup=added_comps_lookup,
                    host_doc_path=host_doc_path,
                    host_struct=host_struct,
                    added_xforms_lookup=added_xforms_lookup,
                    added_prefabs_lookup=added_prefabs_lookup,
                    depth=depth,
                )
                if child_node is not None:
                    node.children.append(child_node)
            elif child_fid in stripped_xforms:
                child_inst_fid = stripped_xforms[child_fid][0]
                if child_inst_fid not in expanded_inst_fids and child_inst_fid in inst_by_fid:
                    expanded_inst_fids.add(child_inst_fid)
                    prefab_node = self._expand_prefab_instance(
                        doc_path,
                        struct_info,
                        child_inst_fid,
                        inst_by_fid[child_inst_fid],
                        node_path,
                        depth=depth,
                    )
                    if prefab_node is not None:
                        node.children.append(prefab_node)

        # Fallback for PrefabInstances parented via m_TransformParent without a stripped child entry.
        for inst_fid, inst_fields in struct_info["prefab_insts_by_father"].get(xform_fid, []):
            if inst_fid in expanded_inst_fids:
                continue
            expanded_inst_fids.add(inst_fid)
            prefab_node = self._expand_prefab_instance(
                doc_path,
                struct_info,
                inst_fid,
                inst_fields,
                node_path,
                depth=depth,
            )
            if prefab_node is not None:
                node.children.append(prefab_node)

        # Expand scene GameObjects and PrefabInstances added under this node's stripped Transform.
        if host_doc_path is not None and host_struct is not None:
            if added_xforms_lookup and xform_fid in added_xforms_lookup:
                for extra_xform_fid in added_xforms_lookup[xform_fid]:
                    extra_node = self._expand_transform(
                        host_doc_path,
                        host_struct,
                        extra_xform_fid,
                        node_path,
                        depth=depth,
                    )
                    if extra_node is not None:
                        node.children.append(extra_node)
            if added_prefabs_lookup and xform_fid in added_prefabs_lookup:
                for extra_inst_fid, extra_inst_fields in added_prefabs_lookup[xform_fid]:
                    extra_prefab = self._expand_prefab_instance(
                        host_doc_path,
                        host_struct,
                        extra_inst_fid,
                        extra_inst_fields,
                        node_path,
                        depth=depth,
                    )
                    if extra_prefab is not None:
                        node.children.append(extra_prefab)

        return node

    def build_avatar_tree(self, avatar_name: str) -> Optional[_SceneNode]:
        """Locate `avatar_name` (or first active VRCAvatarDescriptor) in `.unity` or `.prefab` and build its tree."""
        docs = self._get_docs(self.source_path)
        struct_info = self._index_doc_structure(docs, self.source_path)
        wanted_name = str(avatar_name or "").strip()

        # Direct `.prefab` source
        if self.source_path.suffix.lower() == ".prefab":
            root_xform = self._find_prefab_root_xform(struct_info)
            if not root_xform:
                return None
            return self._expand_transform(self.source_path, struct_info, root_xform, "", is_avatar_root=True)

        # 1. Exact GameObject name match in scene (preferring one with VRCAvatarDescriptor)
        if wanted_name:
            direct_matches = [
                obj_fid
                for obj_fid, obj_fields in struct_info["game_objs"].items()
                if str(obj_fields.get("m_Name", "") or "").strip() == wanted_name
            ]
            if direct_matches:
                def _match_rank(obj_fid: str) -> Tuple[int, int]:
                    has_desc = any(
                        "baseAnimationLayers" in comp_fields
                        for _cfid, comp_fields in struct_info["comps_of_obj"].get(obj_fid, [])
                    )
                    is_active = str(struct_info["game_objs"][obj_fid].get("m_IsActive", "1")) != "0"
                    return (0 if has_desc else 1, 0 if is_active else 1)

                chosen_obj = sorted(direct_matches, key=_match_rank)[0]
                root_xform = struct_info["xform_of_obj"].get(chosen_obj, "")
                if root_xform:
                    return self._expand_transform(
                        self.source_path, struct_info, root_xform, "", is_avatar_root=True
                    )

            # 2. Root PrefabInstance match in scene (by overridden m_Name or source prefab root m_Name)
            for inst_fid, inst_fields in struct_info["prefab_insts_by_father"].get("0", []):
                prefab_guid = base_yaml._ref_guid(inst_fields.get("m_SourcePrefab")).lower()
                prefab_path = self.resolve_guid(prefab_guid, self.source_path) if prefab_guid else None
                if not prefab_path or not prefab_path.is_file() or prefab_path.suffix.lower() != ".prefab":
                    continue
                child_mods, _removed_comps, _removed_objs = _index_prefab_modifications(inst_fields)
                prefab_docs = self._get_docs(prefab_path)
                prefab_struct = self._index_doc_structure(prefab_docs, prefab_path)
                prefab_root_xform = self._find_prefab_root_xform(prefab_struct)
                if not prefab_root_xform:
                    continue
                prefab_root_obj = base_yaml._ref_id(prefab_struct["xforms"][prefab_root_xform].get("m_GameObject"))
                cand_fields = copy.deepcopy(prefab_struct["game_objs"].get(prefab_root_obj, {}))
                for prop_path, mod_val, obj_ref in child_mods.get(prefab_root_obj, []):
                    _apply_property_override(cand_fields, prop_path, mod_val, obj_ref)
                if str(cand_fields.get("m_Name", "") or "").strip() == wanted_name:
                    return self._expand_prefab_instance(
                        self.source_path,
                        struct_info,
                        inst_fid,
                        inst_fields,
                        "",
                        is_avatar_root=True,
                        depth=0,
                    )
            return None

        # 3. No avatar_name provided: select the first active object holding a VRCAvatarDescriptor.
        for obj_fid, comp_list in struct_info["comps_of_obj"].items():
            if any("baseAnimationLayers" in comp_fields for _cfid, comp_fields in comp_list):
                if str(struct_info["game_objs"].get(obj_fid, {}).get("m_IsActive", "1")) != "0":
                    root_xform = struct_info["xform_of_obj"].get(obj_fid, "")
                    if root_xform:
                        return self._expand_transform(
                            self.source_path, struct_info, root_xform, "", is_avatar_root=True
                        )
        return None


def _is_enabled_comp(comp_fields: Dict[str, Any]) -> bool:
    return menu_layer.is_enabled_component(comp_fields)


def _is_ma_merge_animator(comp_fields: Dict[str, Any]) -> bool:
    script_guid = base_yaml._ref_guid(comp_fields.get("m_Script")).lower()
    return script_guid == MA_MERGE_ANIMATOR_GUID or (
        "layerType" in comp_fields and "animator" in comp_fields
    )


def _is_ma_parameters(comp_fields: Dict[str, Any]) -> bool:
    script_guid = base_yaml._ref_guid(comp_fields.get("m_Script")).lower()
    if script_guid == MA_PARAMETERS_GUID:
        return True
    raw_params = comp_fields.get("parameters")
    return isinstance(raw_params, list) and any(
        isinstance(item, dict) and "nameOrPrefix" in item for item in raw_params
    )


def _is_ma_merge_blendtree(comp_fields: Dict[str, Any]) -> bool:
    script_guid = base_yaml._ref_guid(comp_fields.get("m_Script")).lower()
    return script_guid == MA_MERGE_BLENDTREE_GUID or (
        "BlendTree" in comp_fields and "PathMode" in comp_fields
    )


def _iter_nodes_preorder(root_node: _SceneNode) -> List[_SceneNode]:
    ordered: List[_SceneNode] = []
    stack = [root_node]
    while stack:
        current = stack.pop()
        ordered.append(current)
        stack.extend(reversed(current.children))
    return ordered


def _decode_eyelids_blendshapes(raw_val: Any) -> List[int]:
    """Decode `customEyeLookSettings.eyelidsBlendshapes` (`int[3]` hex 12-byte little-endian or list)."""
    if isinstance(raw_val, list):
        return [int(base_yaml._as_float(item, -1)) for item in raw_val[:3]]
    hex_text = str(raw_val or "").strip()
    if len(hex_text) >= 24:
        try:
            raw_bytes = bytes.fromhex(hex_text[:24])
            return list(struct.unpack("<3i", raw_bytes))
        except (ValueError, struct.error):
            pass
    return [-1, -1, -1]


def _extract_descriptor_metadata(
    root_node: _SceneNode,
    tree_builder: _SceneTreeBuilder,
    resolve_guid: Callable[[str, Path], Optional[Path]],
    project_root: Path,
) -> Tuple[Dict[str, Any], Dict[int, Dict[str, Any]], Dict[int, Dict[str, Any]], str, str]:
    """Extract `VRCAvatarDescriptor` settings, base/special layer specs, menu GUID, and params GUID."""
    desc_fields: Dict[str, Any] = {}
    for _comp_fid, comp_fields in root_node.components:
        if "baseAnimationLayers" in comp_fields and _is_enabled_comp(comp_fields):
            desc_fields = comp_fields
            break

    base_slots: Dict[int, Dict[str, Any]] = {}
    special_slots: Dict[int, Dict[str, Any]] = {}
    customize_layers = str(desc_fields.get("customizeAnimationLayers", "0")) == "1" if desc_fields else False
    custom_expressions = str(desc_fields.get("customExpressions", "0")) == "1" if desc_fields else False

    if desc_fields:
        # Per VRChat SDK builder rules, duplicate entries for the same AnimLayerType keep the last one.
        for layer_entry in base_yaml._as_list(desc_fields.get("baseAnimationLayers")):
            if not isinstance(layer_entry, dict):
                continue
            layer_type_id = int(base_yaml._as_float(layer_entry.get("type"), -1))
            if layer_type_id in (0, 2, 3, 4, 5):
                base_slots[layer_type_id] = layer_entry
        for layer_entry in base_yaml._as_list(desc_fields.get("specialAnimationLayers")):
            if not isinstance(layer_entry, dict):
                continue
            layer_type_id = int(base_yaml._as_float(layer_entry.get("type"), -1))
            if layer_type_id in (6, 7, 8):
                special_slots[layer_type_id] = layer_entry

    exp_menu_guid = (
        base_yaml._ref_guid(desc_fields.get("expressionsMenu")).lower()
        if desc_fields and custom_expressions
        else ""
    )
    exp_params_guid = (
        base_yaml._ref_guid(desc_fields.get("expressionParameters")).lower()
        if desc_fields and custom_expressions
        else ""
    )

    view_raw = desc_fields.get("ViewPosition") if isinstance(desc_fields.get("ViewPosition"), dict) else {}
    view_pos = [
        base_yaml._as_float(view_raw.get("x"), 0.0),
        base_yaml._as_float(view_raw.get("y"), 1.6),
        base_yaml._as_float(view_raw.get("z"), 0.0),
    ]

    doc_key = str(root_node.source_doc_path).lower()
    eye_raw = (
        desc_fields.get("customEyeLookSettings")
        if isinstance(desc_fields.get("customEyeLookSettings"), dict)
        else {}
    )
    eyelid_type_id = int(base_yaml._as_float(eye_raw.get("eyelidType"), 0))
    eyelids_smr_fid = base_yaml._ref_id(eye_raw.get("eyelidsSkinnedMesh"))
    eyelids_indices = _decode_eyelids_blendshapes(eye_raw.get("eyelidsBlendshapes"))

    lip_style_id = int(base_yaml._as_float(desc_fields.get("lipSync"), 0))
    viseme_smr_fid = base_yaml._ref_id(desc_fields.get("VisemeSkinnedMesh"))
    viseme_shapes = [str(item) for item in base_yaml._as_list(desc_fields.get("VisemeBlendShapes"))]

    menu_path = resolve_guid(exp_menu_guid, root_node.source_doc_path) if exp_menu_guid else None
    params_path = resolve_guid(exp_params_guid, root_node.source_doc_path) if exp_params_guid else None

    descriptor_meta = {
        "found": bool(desc_fields),
        "customize_animation_layers": customize_layers,
        "custom_expressions": custom_expressions,
        "auto_footsteps": str(desc_fields.get("autoFootsteps", "1")) == "1",
        "auto_locomotion": str(desc_fields.get("autoLocomotion", "1")) == "1",
        "view_position": view_pos,
        "expressions_menu_guid": exp_menu_guid,
        "expressions_menu_asset": ctrl_layer.make_portable_asset_path(menu_path, project_root),
        "expression_parameters_guid": exp_params_guid,
        "expression_parameters_asset": ctrl_layer.make_portable_asset_path(params_path, project_root),
        "eye_look": {
            "enabled": str(desc_fields.get("enableEyeLook", "0")) == "1",
            "eyelid_type": EYELID_TYPE_NAMES.get(eyelid_type_id, f"unknown_{eyelid_type_id}"),
            "eyelid_type_id": eyelid_type_id,
            "eyelids_mesh": tree_builder.smr_game_obj_name.get((doc_key, eyelids_smr_fid), ""),
            "eyelids_blendshapes": {
                "blink": eyelids_indices[0] if len(eyelids_indices) > 0 else -1,
                "looking_up": eyelids_indices[1] if len(eyelids_indices) > 1 else -1,
                "looking_down": eyelids_indices[2] if len(eyelids_indices) > 2 else -1,
            },
        },
        "lip_sync": {
            "style": LIP_SYNC_STYLE_NAMES.get(lip_style_id, f"unknown_{lip_style_id}"),
            "style_id": lip_style_id,
            "viseme_mesh": tree_builder.smr_game_obj_name.get((doc_key, viseme_smr_fid), ""),
            "mouth_open_blendshape": str(desc_fields.get("MouthOpenBlendShapeName", "") or ""),
            "viseme_blendshapes": viseme_shapes,
        },
    }
    return descriptor_meta, base_slots, special_slots, exp_menu_guid, exp_params_guid


def _resolve_ma_parameter_scoping(
    root_node: _SceneNode,
) -> Tuple[List[Dict[str, Any]], int]:
    """Walk the avatar tree top-down, computing MA Parameters remaps and collecting parameter configs."""
    used_internal_names: Set[str] = set()
    collected_configs: List[Dict[str, Any]] = []
    component_count = 0

    def _allocate_internal_name(base_name: str, node_path: str) -> str:
        path_hash = hashlib.sha256(node_path.encode("utf-8")).hexdigest()[:12]
        candidate = f"{base_name}${path_hash}"
        suffix_idx = 0
        while candidate in used_internal_names:
            candidate = f"{base_name}${path_hash}.{suffix_idx}"
            suffix_idx += 1
        used_internal_names.add(candidate)
        return candidate

    def _walk_scope(
        node: _SceneNode,
        inherited_remap: Dict[str, str],
        inherited_prefix: Dict[str, str],
    ) -> None:
        nonlocal component_count
        local_remap = dict(inherited_remap)
        local_prefix = dict(inherited_prefix)

        for _comp_fid, comp_fields in node.components:
            if not _is_enabled_comp(comp_fields) or not _is_ma_parameters(comp_fields):
                continue
            component_count += 1
            for raw_item in base_yaml._as_list(comp_fields.get("parameters")):
                if not isinstance(raw_item, dict):
                    continue
                raw_name = str(raw_item.get("nameOrPrefix", "") or "")
                if not raw_name:
                    continue
                is_prefix = str(raw_item.get("isPrefix", "0")) == "1"
                is_internal = str(raw_item.get("internalParameter", "0")) == "1"
                remap_target = str(raw_item.get("remapTo", "") or "").strip()

                if is_internal:
                    effective_name = _allocate_internal_name(raw_name, node.path or node.name)
                elif remap_target:
                    if is_prefix:
                        effective_name = inherited_prefix.get(remap_target, remap_target)
                    else:
                        effective_name = inherited_remap.get(remap_target, remap_target)
                else:
                    if is_prefix:
                        effective_name = inherited_prefix.get(raw_name, raw_name)
                    else:
                        effective_name = inherited_remap.get(raw_name, raw_name)

                if is_prefix:
                    if effective_name != raw_name:
                        local_prefix[raw_name] = effective_name
                        for pb_suffix in PHYSBONE_PARAM_SUFFIXES:
                            local_remap[raw_name + pb_suffix] = effective_name + pb_suffix
                        local_remap[raw_name] = effective_name
                    continue

                if effective_name != raw_name:
                    local_remap[raw_name] = effective_name

                raw_sync = int(base_yaml._as_float(raw_item.get("syncType"), 0))
                sync_type_name = MA_PARAM_SYNC_TYPES.get(raw_sync, "not_synced")
                default_val = base_yaml._as_float(raw_item.get("defaultValue"), 0.0)
                has_explicit = str(raw_item.get("hasExplicitDefaultValue", "0")) == "1" or abs(default_val) > 1e-6
                collected_configs.append(
                    {
                        "name": effective_name,
                        "original_name": raw_name,
                        "sync_type": sync_type_name,
                        "local_only": str(raw_item.get("localOnly", "0")) == "1",
                        "saved": str(raw_item.get("saved", "0")) == "1",
                        "default_value": default_val,
                        "has_explicit_default": has_explicit,
                        "override_animator_defaults": str(raw_item.get("m_overrideAnimatorDefaults", "0")) == "1",
                        "bit_width": int(base_yaml._as_float(raw_item.get("bitWidth"), 0)),
                        "representation": int(base_yaml._as_float(raw_item.get("representation"), 0)),
                        "use_custom_lerp": str(raw_item.get("useCustomLerpDuration", "0")) == "1",
                        "custom_lerp_duration": base_yaml._as_float(raw_item.get("customLerpDuration"), 0.0),
                        "node_path": node.path,
                    }
                )

        node.param_remap = local_remap
        node.prefix_remap = local_prefix
        for child_node in node.children:
            _walk_scope(child_node, local_remap, local_prefix)

    _walk_scope(root_node, {}, {})
    return collected_configs, component_count


def _collect_referenced_param_names(
    playable_layers: Dict[str, Dict[str, Any]],
    menus_payload: Dict[str, Any],
    clip_registry: Dict[str, Dict[str, Any]],
) -> Set[str]:
    """Collect every parameter name referenced by transitions, states, blend trees, drivers, clips, or menus."""
    refs: Set[str] = set()

    def _scan_motion(motion_obj: Any) -> None:
        if not isinstance(motion_obj, dict):
            return
        if motion_obj.get("kind") == "blend_tree":
            if motion_obj.get("blend_parameter"):
                refs.add(str(motion_obj["blend_parameter"]))
            if motion_obj.get("blend_parameter_y"):
                refs.add(str(motion_obj["blend_parameter_y"]))
            for child in motion_obj.get("children", []):
                if child.get("direct_blend_parameter"):
                    refs.add(str(child["direct_blend_parameter"]))
                _scan_motion(child.get("motion"))

    def _scan_transitions(trans_list: Sequence[Dict[str, Any]]) -> None:
        for trans in trans_list:
            for cond in trans.get("conditions", []):
                if cond.get("parameter"):
                    refs.add(str(cond["parameter"]))

    def _scan_behaviours(behav_list: Sequence[Dict[str, Any]]) -> None:
        for behav in behav_list:
            if behav.get("kind") == "parameter_driver":
                for driver_entry in behav.get("parameters", []):
                    if driver_entry.get("name"):
                        refs.add(str(driver_entry["name"]))
                    if driver_entry.get("source"):
                        refs.add(str(driver_entry["source"]))
            elif behav.get("kind") == "play_audio" and behav.get("parameter_name"):
                refs.add(str(behav["parameter_name"]))

    for slot_data in playable_layers.values():
        for layer_obj in slot_data.get("layers", []):
            _scan_transitions(layer_obj.get("entry_transitions", []))
            _scan_transitions(layer_obj.get("any_state_transitions", []))
            for sub_machine in layer_obj.get("sub_machines", {}).values():
                _scan_transitions(sub_machine.get("entry_transitions", []))
                for machine_trans_list in sub_machine.get("state_machine_transitions", {}).values():
                    _scan_transitions(machine_trans_list)
                _scan_behaviours(sub_machine.get("behaviours", []))
            for state_obj in layer_obj.get("states", []):
                for field_name in ("time_parameter", "speed_parameter", "cycle_offset_parameter", "mirror_parameter"):
                    if state_obj.get(field_name):
                        refs.add(str(state_obj[field_name]))
                _scan_motion(state_obj.get("motion"))
                _scan_transitions(state_obj.get("transitions", []))
                _scan_behaviours(state_obj.get("behaviours", []))

    for clip_obj in clip_registry.values():
        for anim_param in clip_obj.get("animator_params", []):
            if anim_param.get("parameter"):
                refs.add(str(anim_param["parameter"]))

    for menu_node in menus_payload.get("nodes", {}).values():
        for ctrl_item in menu_node.get("controls", []):
            if ctrl_item.get("parameter"):
                refs.add(str(ctrl_item["parameter"]))
            for sub_name in ctrl_item.get("sub_parameters", []):
                if sub_name:
                    refs.add(str(sub_name))

    refs.discard("")
    return refs


def _coerce_param_default(param_type: str, raw_val: Any) -> Any:
    if param_type == "bool":
        if isinstance(raw_val, bool):
            return raw_val
        return base_yaml._as_float(raw_val, 0.0) != 0.0
    if param_type == "int":
        return int(round(base_yaml._as_float(raw_val, 0.0)))
    if param_type == "trigger":
        return False
    return base_yaml._as_float(raw_val, 0.0)


def _merge_all_parameters(
    controller_params: Sequence[Dict[str, Any]],
    exp_params_path: Optional[Path],
    ma_param_configs: Sequence[Dict[str, Any]],
    implicit_menu_params: Dict[str, Dict[str, Any]],
    referenced_names: Set[str],
) -> List[Dict[str, Any]]:
    """Merge controller defaults, VRCExpressionParameters, MA Parameters, menu params, and built-ins."""
    merged: Dict[str, Dict[str, Any]] = {}

    # 1. Controller m_AnimatorParameters
    for ctrl_param in controller_params:
        param_name = str(ctrl_param.get("name", "") or "")
        if not param_name:
            continue
        param_type = str(ctrl_param.get("type", "float"))
        if param_name not in merged:
            merged[param_name] = {
                "name": param_name,
                "type": param_type,
                "default_value": _coerce_param_default(param_type, ctrl_param.get("default_value", 0.0)),
                "saved": False,
                "synced": False,
                "source": "builtin" if param_name in BUILTIN_VRCHAT_PARAMETERS else "animator",
                "is_builtin": param_name in BUILTIN_VRCHAT_PARAMETERS,
                "runtime_fed_by_gtav": bool(BUILTIN_VRCHAT_PARAMETERS.get(param_name, ("", 0, False))[2]),
            }
        elif merged[param_name]["type"] != param_type:
            # Mirror MA type promotion to float on mixed types.
            merged[param_name]["type"] = "float"
            merged[param_name]["default_value"] = base_yaml._as_float(merged[param_name]["default_value"], 0.0)

    # 2. VRCExpressionParameters
    if exp_params_path and exp_params_path.is_file():
        param_docs = base_yaml.load_unity_docs(exp_params_path, lambda cls_id, _body: cls_id == "114")
        for _fid, (_cls_id, fields) in param_docs.items():
            for raw_item in base_yaml._as_list(fields.get("parameters")):
                if not isinstance(raw_item, dict) or not raw_item.get("name"):
                    continue
                param_name = str(raw_item["name"])
                raw_vtype = int(base_yaml._as_float(raw_item.get("valueType"), 1))
                param_type = VRC_EXP_PARAM_TYPES.get(raw_vtype, "float")
                entry = {
                    "name": param_name,
                    "type": param_type,
                    "default_value": _coerce_param_default(param_type, raw_item.get("defaultValue", 0.0)),
                    "saved": str(raw_item.get("saved", "0")) == "1",
                    "synced": str(raw_item.get("networkSynced", "1")) == "1",
                    "source": "expression_parameters",
                    "is_builtin": param_name in BUILTIN_VRCHAT_PARAMETERS,
                    "runtime_fed_by_gtav": bool(BUILTIN_VRCHAT_PARAMETERS.get(param_name, ("", 0, False))[2]),
                }
                if "bitWidth" in raw_item:
                    entry["bit_width"] = int(base_yaml._as_float(raw_item.get("bitWidth"), 8))
                if "flippedRepresentation" in raw_item:
                    entry["flipped_representation"] = str(raw_item.get("flippedRepresentation", "0")) == "1"
                if str(raw_item.get("useCustomLerpDuration", "0")) == "1":
                    entry["custom_lerp_duration"] = base_yaml._as_float(raw_item.get("customLerpDuration"), 0.0)
                merged[param_name] = entry

    # 3. MA Parameters
    for ma_cfg in ma_param_configs:
        param_name = ma_cfg["name"]
        sync_type = ma_cfg["sync_type"]
        existing = merged.get(param_name)
        if existing is not None:
            if ma_cfg["has_explicit_default"]:
                existing["default_value"] = _coerce_param_default(existing["type"], ma_cfg["default_value"])
            existing["saved"] = bool(existing["saved"] or ma_cfg["saved"])
            if sync_type != "not_synced":
                existing["synced"] = bool(existing["synced"] or (not ma_cfg["local_only"]))
                if existing["source"] == "animator":
                    existing["source"] = "ma_parameters"
            if ma_cfg["bit_width"] > 0:
                existing["bit_width"] = ma_cfg["bit_width"]
            if ma_cfg["use_custom_lerp"]:
                existing["custom_lerp_duration"] = ma_cfg["custom_lerp_duration"]
        else:
            resolved_type = sync_type if sync_type != "not_synced" else "float"
            merged[param_name] = {
                "name": param_name,
                "type": resolved_type,
                "default_value": _coerce_param_default(resolved_type, ma_cfg["default_value"]),
                "saved": bool(ma_cfg["saved"]),
                "synced": sync_type != "not_synced" and not ma_cfg["local_only"],
                "source": "ma_parameters",
                "is_builtin": param_name in BUILTIN_VRCHAT_PARAMETERS,
                "runtime_fed_by_gtav": bool(BUILTIN_VRCHAT_PARAMETERS.get(param_name, ("", 0, False))[2]),
            }

    # 4. Implicit parameters introduced by MA Menu Item
    for param_name, imp_cfg in implicit_menu_params.items():
        if param_name not in merged:
            param_type = imp_cfg["type"]
            merged[param_name] = {
                "name": param_name,
                "type": param_type,
                "default_value": _coerce_param_default(param_type, imp_cfg["default_value"]),
                "saved": bool(imp_cfg["saved"]),
                "synced": bool(imp_cfg["synced"]),
                "source": "ma_menu_item",
                "is_builtin": param_name in BUILTIN_VRCHAT_PARAMETERS,
                "runtime_fed_by_gtav": bool(BUILTIN_VRCHAT_PARAMETERS.get(param_name, ("", 0, False))[2]),
            }

    # 5. Referenced VRChat built-ins (ensure accurate canonical defaults & runtime_fed_by_gtav flags)
    for builtin_name, (btype, bdefault, bfed) in BUILTIN_VRCHAT_PARAMETERS.items():
        if builtin_name in merged or builtin_name in referenced_names:
            merged[builtin_name] = {
                "name": builtin_name,
                "type": btype,
                "default_value": bdefault,
                "saved": False,
                "synced": False,
                "source": "builtin",
                "is_builtin": True,
                "runtime_fed_by_gtav": bfed,
            }

    return [merged[key] for key in sorted(merged.keys())]


def read_descriptor_view_position(source_path: Path, avatar_name: str = "") -> Optional[List[float]]:
    """`ViewPosition` of the Avatar Descriptor of the named avatar (the first avatar of the source when unnamed).

    A scene often holds several avatars with different viewpoints, so the descriptor is looked up on the avatar's own root
    exactly like the animator manifest does. None when the source has no such avatar or its descriptor is missing."""
    resolved_source = Path(source_path)
    if not resolved_source.is_file():
        return None
    guid_resolver = base_yaml.make_guid_resolver(resolved_source, extra_suffixes=(), include_packages=True)
    tree_builder = _SceneTreeBuilder(resolved_source, guid_resolver, include_inactive_ma=False, warnings=[])
    root_node = tree_builder.build_avatar_tree(avatar_name)
    if root_node is None:
        return None
    descriptor_meta = _extract_descriptor_metadata(root_node, tree_builder, guid_resolver, _find_project_root(resolved_source))[0]
    return list(descriptor_meta["view_position"]) if descriptor_meta.get("found") else None


def extract_avatar_animator_manifest(
    source_path: Path,
    avatar_name: str = "",
    *,
    resolve_guid: Optional[Callable[[str, Path], Optional[Path]]] = None,
    icons_output_dir: Optional[Path] = None,
    resolve_icons: bool = False,
    include_inactive_ma: bool = False,
    layer_overrides: Optional[Dict[str, Any]] = None,
    layer_enabled: Optional[Dict[str, bool]] = None,
) -> Dict[str, Any]:
    """Extract a complete, portable Animator/Menu/Parameters manifest for one VRChat avatar."""
    resolved_source = Path(source_path)
    if not resolved_source.is_file():
        raise FileNotFoundError(project_i18n.translate("animator.source_missing", source=resolved_source))

    project_root = _find_project_root(resolved_source)
    want_icons = bool(resolve_icons or icons_output_dir is not None)
    extra_suffixes = ANIMATION_EXTRA_SUFFIXES + (ICON_EXTRA_SUFFIXES if want_icons else ())
    guid_resolver = resolve_guid or base_yaml.make_guid_resolver(
        resolved_source,
        extra_suffixes=extra_suffixes,
        include_packages=True,
    )
    warnings: List[str] = []
    norm_overrides: Dict[str, Path] = {}
    for ovr_key, ovr_val in (layer_overrides or {}).items():
        if ovr_val and str(ovr_val).strip():
            norm_overrides[str(ovr_key).strip().lower()] = Path(str(ovr_val).strip())
    # NDMF bake (Unity side): controllers/menu/parameters already merged by every NDMF plugin; explicit overrides still win
    bake_info = ndmf_bake_layer.load_bake_info(norm_overrides.pop(ndmf_bake_layer.BAKE_OVERRIDE_KEY, None), project_root, warnings)
    ndmf_baked = bake_info is not None
    if bake_info is not None:
        for bake_key, bake_path in bake_info["overrides"].items():
            norm_overrides.setdefault(bake_key, bake_path)
    norm_enabled: Dict[str, bool] = {
        str(slot_key).strip().lower(): bool(flag_val)
        for slot_key, flag_val in (layer_enabled or {}).items()
        if flag_val is not None
    }

    tree_builder = _SceneTreeBuilder(
        resolved_source,
        guid_resolver,
        include_inactive_ma=include_inactive_ma,
        warnings=warnings,
    )
    root_node = tree_builder.build_avatar_tree(avatar_name)
    if root_node is None:
        raise ValueError(
            project_i18n.translate("animator.avatar_not_found", avatar=avatar_name or "<auto>", source=resolved_source)
        )

    ordered_nodes = _iter_nodes_preorder(root_node)
    descriptor_meta, base_slots, special_slots, exp_menu_guid, exp_params_guid = _extract_descriptor_metadata(
        root_node, tree_builder, guid_resolver, project_root
    )
    # A baked avatar has no Modular Avatar left to emulate (parameters renamed, animators and menus already merged)
    ma_param_configs, ma_param_comp_count = ({}, 0) if ndmf_baked else _resolve_ma_parameter_scoping(root_node)

    # Collect MA Merge Animator and MA Merge BlendTree components across active avatar nodes.
    merges_by_layer_type: Dict[int, List[Dict[str, Any]]] = {}
    merge_blendtrees: List[Dict[str, Any]] = []
    ma_merge_animator_count = 0

    for node in ([] if ndmf_baked else ordered_nodes):
        for _comp_fid, comp_fields in node.components:
            if not _is_enabled_comp(comp_fields):
                continue
            if _is_ma_merge_animator(comp_fields):
                ctrl_guid = base_yaml._ref_guid(comp_fields.get("animator")).lower()
                if not ctrl_guid or ctrl_guid == "0" * 32:
                    continue
                ma_merge_animator_count += 1
                layer_type_id = int(base_yaml._as_float(comp_fields.get("layerType"), 5))
                root_ref = comp_fields.get("relativePathRoot")
                ref_path = str(root_ref.get("referencePath", "") or "") if isinstance(root_ref, dict) else ""
                is_absolute = str(comp_fields.get("pathMode", "0")) == "1"
                path_prefix = "" if is_absolute else (ref_path or node.path)
                merges_by_layer_type.setdefault(layer_type_id, []).append(
                    {
                        "node": node,
                        "ctrl_guid": ctrl_guid,
                        "layer_priority": int(base_yaml._as_float(comp_fields.get("layerPriority"), 0)),
                        "order": node.order,
                        "merge_mode": int(base_yaml._as_float(comp_fields.get("mergeAnimatorMode"), 0)),
                        "match_avatar_write_defaults": str(comp_fields.get("matchAvatarWriteDefaults", "0")) == "1",
                        "path_prefix": path_prefix,
                        "param_remap": node.param_remap,
                    }
                )
            elif _is_ma_merge_blendtree(comp_fields):
                motion_guid = base_yaml._ref_guid(comp_fields.get("BlendTree")).lower()
                if not motion_guid or motion_guid == "0" * 32:
                    continue
                root_ref = comp_fields.get("RelativePathRoot")
                ref_path = str(root_ref.get("referencePath", "") or "") if isinstance(root_ref, dict) else ""
                is_absolute = str(comp_fields.get("PathMode", "0")) == "1"
                merge_blendtrees.append(
                    {
                        "node": node,
                        "motion_guid": motion_guid,
                        "path_prefix": "" if is_absolute else (ref_path or node.path),
                        "param_remap": node.param_remap,
                    }
                )

    clip_registry: Dict[str, Dict[str, Any]] = {}
    all_controller_params: List[Dict[str, Any]] = []
    playable_layers_out: Dict[str, Dict[str, Any]] = {}

    for slot_order, spec in enumerate(PLAYABLE_SLOT_SPECS):
        slot_name = spec["slot_name"]
        layer_type_id = spec["anim_layer_type"]
        desc_entry = base_slots.get(layer_type_id, {})
        is_default_flag = str(desc_entry.get("isDefault", "1")) == "1" if desc_entry else True
        desc_ctrl_guid = (
            base_yaml._ref_guid(desc_entry.get("animatorController")).lower()
            if descriptor_meta["customize_animation_layers"] and desc_entry and not is_default_flag
            else ""
        )
        desc_mask_guid = base_yaml._ref_guid(desc_entry.get("mask")).lower() if desc_entry else ""

        slot_merges = merges_by_layer_type.get(layer_type_id, [])
        replace_merges = sorted(
            (item for item in slot_merges if item["merge_mode"] == 1),
            key=lambda item: (item["layer_priority"], item["order"]),
        )
        append_merges = sorted(
            (item for item in slot_merges if item["merge_mode"] != 1),
            key=lambda item: (item["layer_priority"], item["order"]),
        )
        if len(replace_merges) > 1:
            warnings.append(f"Multiple MA Merge Animator Replace components targeting slot '{slot_name}'")

        slot_layers: List[Dict[str, Any]] = []
        source_controllers: List[str] = []
        layer_zero_mask_guid = ""

        pre_merges = [item for item in append_merges if item["layer_priority"] < 0]
        post_merges = [item for item in append_merges if item["layer_priority"] >= 0]
        deferred_pre_defaults_matches: List[List[Dict[str, Any]]] = []

        # 1. Negative-priority MA Merge Animator layers run BEFORE the base controller (per MA semantics).
        for pre_item in pre_merges:
            pre_path = guid_resolver(pre_item["ctrl_guid"], pre_item["node"].source_doc_path)
            if not pre_path:
                warnings.append(
                    f"Missing MA Merge Animator controller guid={pre_item['ctrl_guid']} for slot '{slot_name}'"
                )
                continue
            params_found, extracted_layers, mask_zero = ctrl_layer.extract_controller_layers(
                pre_path,
                guid_resolver,
                clip_registry=clip_registry,
                path_prefix=pre_item["path_prefix"],
                param_remap=pre_item["param_remap"],
                source_origin="ma_merge_animator",
                layer_priority=pre_item["layer_priority"],
                layer_offset=len(slot_layers),
                target_slot=slot_name,
                project_root=project_root,
                warnings=warnings,
            )
            if pre_item["match_avatar_write_defaults"]:
                deferred_pre_defaults_matches.append(extracted_layers)
            all_controller_params.extend(params_found)
            slot_layers.extend(extracted_layers)
            source_controllers.append(ctrl_layer.make_portable_asset_path(pre_path, project_root))
            if not layer_zero_mask_guid and mask_zero:
                layer_zero_mask_guid = mask_zero

        # 2. Base controller for this slot (manual UI/CLI override > MA Replace > VRCAvatarDescriptor)
        base_layers_only: List[Dict[str, Any]] = []
        manual_ctrl_path = norm_overrides.get(slot_name)
        if manual_ctrl_path is not None:
            if manual_ctrl_path.is_file():
                params_found, extracted_layers, mask_zero = ctrl_layer.extract_controller_layers(
                    manual_ctrl_path,
                    guid_resolver,
                    clip_registry=clip_registry,
                    path_prefix="",
                    param_remap={},
                    source_origin="manual_override",
                    layer_priority=0,
                    layer_offset=len(slot_layers),
                    target_slot=slot_name,
                    project_root=project_root,
                    warnings=warnings,
                )
                all_controller_params.extend(params_found)
                base_layers_only = extracted_layers
                slot_layers.extend(extracted_layers)
                source_controllers.append(ctrl_layer.make_portable_asset_path(manual_ctrl_path, project_root))
                if not layer_zero_mask_guid and mask_zero:
                    layer_zero_mask_guid = mask_zero
            else:
                warnings.append(f"Manual override controller not found for slot '{slot_name}': {manual_ctrl_path.name}")
        elif replace_merges:
            rep_item = replace_merges[-1]
            rep_path = guid_resolver(rep_item["ctrl_guid"], rep_item["node"].source_doc_path)
            if rep_path:
                params_found, extracted_layers, mask_zero = ctrl_layer.extract_controller_layers(
                    rep_path,
                    guid_resolver,
                    clip_registry=clip_registry,
                    path_prefix=rep_item["path_prefix"],
                    param_remap=rep_item["param_remap"],
                    source_origin="ma_merge_animator_replace",
                    layer_priority=rep_item["layer_priority"],
                    layer_offset=len(slot_layers),
                    target_slot=slot_name,
                    project_root=project_root,
                    warnings=warnings,
                )
                all_controller_params.extend(params_found)
                base_layers_only = extracted_layers
                slot_layers.extend(extracted_layers)
                source_controllers.append(ctrl_layer.make_portable_asset_path(rep_path, project_root))
                if not layer_zero_mask_guid and mask_zero:
                    layer_zero_mask_guid = mask_zero
            else:
                warnings.append(f"Missing MA Replace controller guid={rep_item['ctrl_guid']} for slot '{slot_name}'")
        elif desc_ctrl_guid and desc_ctrl_guid != "0" * 32:
            desc_ctrl_path = guid_resolver(desc_ctrl_guid, root_node.source_doc_path)
            if desc_ctrl_path:
                params_found, extracted_layers, mask_zero = ctrl_layer.extract_controller_layers(
                    desc_ctrl_path,
                    guid_resolver,
                    clip_registry=clip_registry,
                    path_prefix="",
                    param_remap={},
                    source_origin="descriptor",
                    layer_priority=0,
                    layer_offset=len(slot_layers),
                    target_slot=slot_name,
                    project_root=project_root,
                    warnings=warnings,
                )
                all_controller_params.extend(params_found)
                base_layers_only = extracted_layers
                slot_layers.extend(extracted_layers)
                source_controllers.append(ctrl_layer.make_portable_asset_path(desc_ctrl_path, project_root))
                if not layer_zero_mask_guid and mask_zero:
                    layer_zero_mask_guid = mask_zero
            else:
                warnings.append(f"Missing descriptor controller guid={desc_ctrl_guid} for slot '{slot_name}'")

        avatar_uniform_defaults = ctrl_layer.analyze_uniform_write_defaults(base_layers_only)
        for pre_layers_group in deferred_pre_defaults_matches:
            ctrl_layer.apply_match_avatar_write_defaults(pre_layers_group, avatar_uniform_defaults)

        # 3. Non-negative-priority MA Merge Animator controllers sorted by (layerPriority, hierarchy order)
        for app_item in post_merges:
            app_path = guid_resolver(app_item["ctrl_guid"], app_item["node"].source_doc_path)
            if not app_path:
                warnings.append(f"Missing MA Merge Animator controller guid={app_item['ctrl_guid']} for slot '{slot_name}'")
                continue
            params_found, extracted_layers, mask_zero = ctrl_layer.extract_controller_layers(
                app_path,
                guid_resolver,
                clip_registry=clip_registry,
                path_prefix=app_item["path_prefix"],
                param_remap=app_item["param_remap"],
                source_origin="ma_merge_animator",
                layer_priority=app_item["layer_priority"],
                layer_offset=len(slot_layers),
                target_slot=slot_name,
                project_root=project_root,
                warnings=warnings,
            )
            if app_item["match_avatar_write_defaults"]:
                ctrl_layer.apply_match_avatar_write_defaults(extracted_layers, avatar_uniform_defaults)
            all_controller_params.extend(params_found)
            slot_layers.extend(extracted_layers)
            source_controllers.append(ctrl_layer.make_portable_asset_path(app_path, project_root))
            if not layer_zero_mask_guid and mask_zero:
                layer_zero_mask_guid = mask_zero

        # 4. MA Merge BlendTree injects into FX
        if slot_name == "fx":
            for tree_item in merge_blendtrees:
                motion_path = guid_resolver(tree_item["motion_guid"], tree_item["node"].source_doc_path)
                if not motion_path:
                    warnings.append(f"Missing MA Merge BlendTree asset guid={tree_item['motion_guid']}")
                    continue
                synth_layer = ctrl_layer.build_synthetic_blendtree_layer(
                    motion_path,
                    tree_item["motion_guid"],
                    guid_resolver,
                    clip_registry=clip_registry,
                    layer_name=tree_item["node"].name,
                    layer_index=len(slot_layers),
                    path_prefix=tree_item["path_prefix"],
                    param_remap=tree_item["param_remap"],
                    project_root=project_root,
                    warnings=warnings,
                )
                if synth_layer is not None:
                    slot_layers.append(synth_layer)
                    source_controllers.append(ctrl_layer.make_portable_asset_path(motion_path, project_root))

        # Per SDK rules, Gesture and FX propagate layer 0's mask to the playable layer slot when descriptor mask is null.
        effective_mask_guid = desc_mask_guid
        if slot_name in ("gesture", "fx") and (not effective_mask_guid or effective_mask_guid == "0" * 32):
            effective_mask_guid = layer_zero_mask_guid
        mask_path = (
            guid_resolver(effective_mask_guid, root_node.source_doc_path)
            if effective_mask_guid and effective_mask_guid != "0" * 32
            else None
        )
        slot_mask_data = ctrl_layer.parse_avatar_mask(
            mask_path, mask_guid=effective_mask_guid, project_root=project_root
        )

        slot_enabled_val = norm_enabled.get(slot_name, spec["enabled_by_default"])
        playable_layers_out[slot_name] = {
            "order": slot_order,
            "anim_layer_type": layer_type_id,
            "enabled_by_default": slot_enabled_val,
            "manual_override_applied": manual_ctrl_path is not None,
            "optional": spec["optional"],
            "auto_yield_to_gta": spec["auto_yield_to_gta"],
            "yield_contexts": list(spec["yield_contexts"]),
            "blending_mode": spec["blending_mode"],
            "default_weight": spec["default_weight"],
            "default_mask_policy": spec["default_mask_policy"],
            "uses_sdk_default": (
                is_default_flag and manual_ctrl_path is None and not replace_merges and not append_merges
            ),
            "avatar_mask": slot_mask_data,
            "source_controllers": source_controllers,
            "layers": slot_layers,
        }

    special_layers_out: Dict[str, Dict[str, Any]] = {}
    for special_type_id, special_name in SPECIAL_SLOT_SPECS:
        special_entry = special_slots.get(special_type_id, {})
        ctrl_guid = base_yaml._ref_guid(special_entry.get("animatorController")).lower() if special_entry else ""
        ctrl_path = guid_resolver(ctrl_guid, root_node.source_doc_path) if ctrl_guid and ctrl_guid != "0" * 32 else None
        special_layers_out[special_name] = {
            "anim_layer_type": special_type_id,
            "enabled_by_default": False,
            "is_default": str(special_entry.get("isDefault", "1")) == "1" if special_entry else True,
            "controller_guid": ctrl_guid,
            "controller_asset": ctrl_layer.make_portable_asset_path(ctrl_path, project_root),
        }

    manual_menu_path = norm_overrides.get("expressions_menu")
    if manual_menu_path is not None and not manual_menu_path.is_file():
        warnings.append(f"Manual override ExpressionsMenu not found: {manual_menu_path.name}")
        manual_menu_path = None
    menu_builder = menu_layer.MenuGraphBuilder(
        root_node,
        [] if ndmf_baked else ordered_nodes,
        tree_builder.node_by_doc_obj,
        exp_menu_guid,
        guid_resolver,
        project_root,
        icons_output_dir=icons_output_dir,
        warnings=warnings,
        root_menu_path_override=manual_menu_path,
    )
    menus_payload = menu_builder.build()

    manual_params_path = norm_overrides.get("expression_parameters")
    if manual_params_path is not None:
        if manual_params_path.is_file():
            exp_params_path: Optional[Path] = manual_params_path
        else:
            warnings.append(f"Manual override ExpressionParameters not found: {manual_params_path.name}")
            exp_params_path = None
    else:
        exp_params_path = (
            guid_resolver(exp_params_guid, root_node.source_doc_path)
            if exp_params_guid and exp_params_guid != "0" * 32
            else None
        )
    referenced_names = _collect_referenced_param_names(playable_layers_out, menus_payload, clip_registry)
    parameters_out = _merge_all_parameters(
        all_controller_params,
        exp_params_path,
        ma_param_configs,
        menu_builder.implicit_menu_params,
        referenced_names,
    )

    total_layers = sum(len(slot["layers"]) for slot in playable_layers_out.values())
    total_states = sum(
        len(layer["states"]) for slot in playable_layers_out.values() for layer in slot["layers"]
    )
    total_transitions = sum(
        len(layer["entry_transitions"])
        + len(layer["any_state_transitions"])
        + sum(len(state["transitions"]) for state in layer["states"])
        for slot in playable_layers_out.values()
        for layer in slot["layers"]
    )
    total_menu_controls = sum(len(node["controls"]) for node in menus_payload["nodes"].values())
    toggle_paths = sorted(
        {
            curve["path"]
            for clip in clip_registry.values()
            for curve in clip.get("object_toggles", [])
            if curve.get("path")
        }
    )
    blendshape_targets = sorted(
        {
            f"{curve['mesh_name']}.{curve['shape']}" if curve.get("mesh_name") else curve["shape"]
            for clip in clip_registry.values()
            for curve in clip.get("blendshapes", [])
            if curve.get("shape")
        }
    )
    humanoid_muscle_targets = sorted(
        {
            curve["muscle"]
            for clip in clip_registry.values()
            for curve in clip.get("humanoid_muscles", [])
            if curve.get("muscle")
        }
    )

    return {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "keyframe_format": KEYFRAME_FORMAT_VERSION,
        "avatar_name": root_node.name or avatar_name,
        "source_asset": ctrl_layer.make_portable_asset_path(resolved_source, project_root),
        "descriptor": descriptor_meta,
        "parameters": parameters_out,
        "menus": menus_payload,
        "playable_layers": playable_layers_out,
        "special_layers": special_layers_out,
        "clips": clip_registry,
        "modular_avatar_summary": {
            "expanded_prefabs": tree_builder.expanded_prefabs,
            "merge_animators": ma_merge_animator_count,
            "merge_blendtrees": len(merge_blendtrees),
            "parameter_components": ma_param_comp_count,
            "menu_installers": menu_builder.installer_count,
            "menu_items": menu_builder.menu_item_count,
            "menu_groups": menu_builder.menu_group_count,
            "ndmf_baked": ndmf_baked,
        },
        **({"pose_source": bake_info["poses"]} if bake_info is not None and bake_info["poses"] else {}),
        **({"audio": bake_info["audio"]} if bake_info is not None and (bake_info["audio"]["sources"] or bake_info["audio"]["files"]) else {}),
        "summary": {
            "playable_layer_count": total_layers,
            "state_count": total_states,
            "transition_count": total_transitions,
            "clip_count": len(clip_registry),
            "parameter_count": len(parameters_out),
            "menu_page_count": len(menus_payload["nodes"]),
            "menu_control_count": total_menu_controls,
            "toggle_object_count": len(toggle_paths),
            "blendshape_target_count": len(blendshape_targets),
            "humanoid_muscle_count": len(humanoid_muscle_targets),
        },
        "warnings": warnings,
    }


def write_avatar_animator_manifest(
    source_path: Path,
    output_path: Path,
    avatar_name: str = "",
    *,
    resolve_guid: Optional[Callable[[str, Path], Optional[Path]]] = None,
    icons_output_dir: Optional[Path] = None,
    resolve_icons: bool = False,
    include_inactive_ma: bool = False,
    layer_overrides: Optional[Dict[str, Any]] = None,
    layer_enabled: Optional[Dict[str, bool]] = None,
    pretty: bool = False,
) -> Dict[str, Any]:
    """Extract and atomically write the per-avatar Animator JSON manifest to `output_path`."""
    manifest = extract_avatar_animator_manifest(
        source_path,
        avatar_name=avatar_name,
        resolve_guid=resolve_guid,
        icons_output_dir=icons_output_dir,
        resolve_icons=resolve_icons,
        include_inactive_ma=include_inactive_ma,
        layer_overrides=layer_overrides,
        layer_enabled=layer_enabled,
    )
    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_file = out_file.with_suffix(out_file.suffix + ".tmp")
    if pretty:
        serialized = json.dumps(manifest, indent=2, ensure_ascii=False)
    else:
        serialized = json.dumps(manifest, ensure_ascii=False, separators=(",", ":"))
    tmp_file.write_text(serialized, encoding="utf-8")
    tmp_file.replace(out_file)
    return manifest


def _build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=project_i18n.translate("animator.cli_desc"),
    )
    parser.add_argument("--source", required=True, help="Path to the Unity .unity scene or .prefab containing the VRChat avatar.")
    parser.add_argument("--avatar-name", default="", help="Target avatar root GameObject name inside the scene.")
    parser.add_argument("--output", default="", help="Destination path for a standalone JSON manifest.")
    parser.add_argument("--pack-runtime-dir", default="", help="Optional output directory for Phase 2 runtime bundle (lightweight JSON + binary clip pack + YCD plan).")
    parser.add_argument("--export-icon-atlas", action="store_true", help="Pack radial-menu icons into animator_icons.png when using --pack-runtime-dir.")
    parser.add_argument("--export-icons-dir", default="", help="Optional directory to export individual menu icons as <= 256x256 PNG files.")
    parser.add_argument("--include-inactive-ma", action="store_true", help="Also scan Modular Avatar components inside inactive child GameObjects.")
    parser.add_argument("--fx-controller", default="", help="Manual override path for the FX AnimatorController.")
    parser.add_argument("--gesture-controller", default="", help="Manual override path for the Gesture AnimatorController.")
    parser.add_argument("--action-controller", default="", help="Manual override path for the Action AnimatorController.")
    parser.add_argument("--base-controller", default="", help="Manual override path for the Base (Locomotion) AnimatorController.")
    parser.add_argument("--additive-controller", default="", help="Manual override path for the Additive AnimatorController.")
    parser.add_argument("--menu-asset", default="", help="Manual override path for the root VRCExpressionsMenu .asset.")
    parser.add_argument("--ndmf-bake", default="", help="JSON written by the Unity exporter after running NDMF on the avatar (replaces the offline Modular Avatar emulation).")
    parser.add_argument("--params-asset", default="", help="Manual override path for the VRCExpressionParameters .asset.")
    parser.add_argument("--enable-base", action=argparse.BooleanOptionalAction, default=None, help="Enable or disable Base (Locomotion) layer (default: off, auto-yields to GTA V).")
    parser.add_argument("--enable-additive", action=argparse.BooleanOptionalAction, default=None, help="Enable or disable Additive layer (default: on).")
    parser.add_argument("--enable-fx", action=argparse.BooleanOptionalAction, default=None, help="Enable or disable FX layer (default: on).")
    parser.add_argument("--enable-gesture", action=argparse.BooleanOptionalAction, default=None, help="Enable or disable Gesture layer (default: on).")
    parser.add_argument("--enable-action", action=argparse.BooleanOptionalAction, default=None, help="Enable or disable Action layer (default: on).")
    parser.add_argument("--pretty", action="store_true", help="Write indented human-readable JSON instead of compact runtime JSON.")
    parser.add_argument("--lang", default="", help="Optional UI language override: en, ja, or pt.")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entry point for offline per-avatar VRChat Animator manifest extraction and Phase 2 packing."""
    parser = _build_cli_parser()
    parsed = parser.parse_args(argv)
    if parsed.lang:
        project_i18n.set_active_language(parsed.lang)
    layer_overrides = {
        "fx": parsed.fx_controller,
        "gesture": parsed.gesture_controller,
        "action": parsed.action_controller,
        "base": parsed.base_controller,
        "additive": parsed.additive_controller,
        "expressions_menu": parsed.menu_asset,
        "expression_parameters": parsed.params_asset,
        ndmf_bake_layer.BAKE_OVERRIDE_KEY: parsed.ndmf_bake,
    }
    layer_enabled = {
        "base": parsed.enable_base,
        "additive": parsed.enable_additive,
        "fx": parsed.enable_fx,
        "gesture": parsed.enable_gesture,
        "action": parsed.enable_action,
    }
    icons_dir = Path(parsed.export_icons_dir) if str(parsed.export_icons_dir or "").strip() else None
    pack_dir = Path(parsed.pack_runtime_dir) if str(parsed.pack_runtime_dir or "").strip() else None

    if pack_dir is not None:
        import animator_pack_layer as pack_layer

        src_path = Path(parsed.source)
        proj_root = _find_project_root(src_path)
        want_atlas = bool(parsed.export_icon_atlas)
        extra_suf = ANIMATION_EXTRA_SUFFIXES + (ICON_EXTRA_SUFFIXES if (want_atlas or icons_dir) else ())
        resolver = base_yaml.make_guid_resolver(src_path, extra_suffixes=extra_suf, include_packages=True)
        full_manifest = extract_avatar_animator_manifest(
            src_path,
            avatar_name=str(parsed.avatar_name or ""),
            resolve_guid=resolver,
            icons_output_dir=icons_dir,
            resolve_icons=want_atlas,
            include_inactive_ma=bool(parsed.include_inactive_ma),
            layer_overrides=layer_overrides,
            layer_enabled=layer_enabled,
        )
        bundle = pack_layer.package_animator_runtime_bundle(
            full_manifest,
            pack_dir,
            build_icon_atlas=want_atlas,
            resolve_guid=resolver,
            anchor_path=src_path,
            project_root=proj_root,
            pretty=bool(parsed.pretty),
        )
        manifest = bundle["manifest"]
        out_label = bundle["manifest_path"]
    else:
        if not str(parsed.output or "").strip():
            raise ValueError("Either --output or --pack-runtime-dir is required.")
        manifest = write_avatar_animator_manifest(
            Path(parsed.source),
            Path(parsed.output),
            avatar_name=str(parsed.avatar_name or ""),
            icons_output_dir=icons_dir,
            include_inactive_ma=bool(parsed.include_inactive_ma),
            layer_overrides=layer_overrides,
            layer_enabled=layer_enabled,
            pretty=bool(parsed.pretty),
        )
        out_label = parsed.output

    summary = manifest["summary"]
    print(
        project_i18n.translate(
            "animator.manifest_written",
            avatar=manifest["avatar_name"],
            layers=summary["playable_layer_count"],
            params=summary["parameter_count"],
            menus=summary["menu_page_count"],
            clips=summary["clip_count"],
            output=out_label,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
