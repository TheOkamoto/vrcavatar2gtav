#!/usr/bin/env python3
"""
animator_controller_layer.py
============================
Offline Unity/VRChat Animator Controller, Override Controller, AvatarMask,
StateMachine, BlendTree, StateBehaviour, and AnimationClip extractor.

Reuses the minimal Unity YAML parser in `fx_default_layer.py` so controller
parsing stays consistent with the static FX baker without duplicating YAML code.
"""

from __future__ import annotations

import functools
import hashlib
from pathlib import Path
import struct
import sys
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

MODULE_DIR = Path(__file__).resolve().parent
COMMON_TOOLS_DIR = MODULE_DIR.parent
for _path_entry in (MODULE_DIR, COMMON_TOOLS_DIR):
    if str(_path_entry) not in sys.path:
        sys.path.insert(0, str(_path_entry))

import fx_default_layer as base_yaml
import u2r_unity_cache
import ndmf_bake_layer


ANIM_LAYER_TYPE_NAMES: Dict[int, str] = {
    0: "base",
    2: "additive",
    3: "gesture",
    4: "action",
    5: "fx",
    6: "sitting",
    7: "tpose",
    8: "ikpose",
}

BLENDABLE_LAYER_NAMES: Dict[int, str] = {
    0: "action",
    1: "fx",
    2: "gesture",
    3: "additive",
}

CONDITION_MODE_NAMES: Dict[int, str] = {
    1: "if",
    2: "if_not",
    3: "greater",
    4: "less",
    6: "equals",
    7: "not_equals",
}

ANIMATOR_PARAM_TYPE_NAMES: Dict[int, str] = {
    1: "float",
    3: "int",
    4: "bool",
    9: "trigger",
}

BLEND_TREE_TYPE_NAMES: Dict[int, str] = {
    0: "1d",
    1: "2d_simple",
    2: "2d_freeform_directional",
    3: "2d_freeform_cartesian",
    4: "direct",
}

TRACKING_STATE_NAMES: Dict[int, str] = {
    0: "no_change",
    1: "tracking",
    2: "animation",
}

PARAM_DRIVER_CHANGE_TYPES: Dict[int, str] = {
    0: "set",
    1: "add",
    2: "random",
    3: "copy",
}

AVATAR_MASK_BODY_PARTS: Tuple[str, ...] = (
    "root",
    "body",
    "head",
    "left_leg",
    "right_leg",
    "left_arm",
    "right_arm",
    "left_fingers",
    "right_fingers",
    "left_foot_ik",
    "right_foot_ik",
    "left_hand_ik",
    "right_hand_ik",
)

VRCSDK_SCRIPT_GUIDS: Set[str] = {
    "67cc4cb7839cd3741b63733d5adf0442",
    "661092b4961be7145bfbe56e1e62337b",
}

MAX_STATE_MACHINE_DEPTH = 12
MAX_BLEND_TREE_DEPTH = 12
MAX_OVERRIDE_CHAIN_DEPTH = 6


@functools.lru_cache(maxsize=4096)
def _resolved_folder(folder: str) -> Path:
    """`Path.resolve()` opens the file system on every call; a build asks for the same few folders thousands of times."""
    try:
        return Path(folder).resolve()
    except OSError:
        return Path(folder)


def make_portable_asset_path(asset_path: Optional[Path], project_root: Optional[Path]) -> str:
    """Return a forward-slash path relative to the Unity project root when possible."""
    if not asset_path:
        return ""
    resolved_asset = _resolved_folder(str(Path(asset_path).parent)) / Path(asset_path).name
    if project_root is not None:
        try:
            rel_path = resolved_asset.relative_to(_resolved_folder(str(project_root)))
            return rel_path.as_posix()
        except ValueError:
            pass
    parts_list = list(resolved_asset.parts)
    for idx, part_name in enumerate(parts_list):
        if part_name.lower() in ("assets", "packages"):
            return "/".join(parts_list[idx:])
    return resolved_asset.name


def join_relative_curve_path(path_prefix: str, curve_path: str) -> str:
    """Join an optional Modular Avatar relative path prefix with a curve path."""
    clean_prefix = str(path_prefix or "").strip("/")
    clean_curve = str(curve_path or "").strip("/")
    if clean_prefix and clean_curve:
        return f"{clean_prefix}/{clean_curve}"
    return clean_prefix or clean_curve


def parse_avatar_mask(
    mask_path: Optional[Path],
    mask_guid: str = "",
    project_root: Optional[Path] = None,
) -> Optional[Dict[str, Any]]:
    """Parse a Unity `.mask` (`AvatarMask`, classID 319) into body-part booleans and transform elements."""
    if not mask_path or not Path(mask_path).is_file():
        if mask_guid and mask_guid != "0" * 32:
            return {
                "name": "",
                "guid": mask_guid,
                "asset_path": "",
                "missing": True,
                "body_parts": {},
                "transform_elements": [],
            }
        return None

    docs = base_yaml.load_unity_docs(Path(mask_path))
    mask_fields = next((fields for cls_id, fields in docs.values() if cls_id == "319"), {})
    if not mask_fields:
        return None

    raw_hex = str(mask_fields.get("m_Mask", "") or "").strip()
    body_parts: Dict[str, bool] = {}
    if len(raw_hex) >= len(AVATAR_MASK_BODY_PARTS) * 8:
        try:
            raw_bytes = bytes.fromhex(raw_hex[: len(AVATAR_MASK_BODY_PARTS) * 8])
            unpacked = struct.unpack(f"<{len(AVATAR_MASK_BODY_PARTS)}I", raw_bytes)
            body_parts = {
                part_name: bool(flag_val)
                for part_name, flag_val in zip(AVATAR_MASK_BODY_PARTS, unpacked)
            }
        except (ValueError, struct.error):
            body_parts = {}

    transform_elements: List[Dict[str, Any]] = []
    for elem_item in base_yaml._as_list(mask_fields.get("m_Elements")):
        if not isinstance(elem_item, dict):
            continue
        transform_elements.append(
            {
                "path": str(elem_item.get("m_Path", "") or ""),
                "weight": base_yaml._as_float(elem_item.get("m_Weight"), 0.0),
            }
        )

    return {
        "name": str(mask_fields.get("m_Name", "") or Path(mask_path).stem),
        "guid": mask_guid,
        "asset_path": make_portable_asset_path(Path(mask_path), project_root),
        "missing": False,
        "body_parts": body_parts,
        "transform_elements": transform_elements,
    }


def resolve_override_controller(
    ctrl_path: Path,
    resolve_guid: Callable[[str, Path], Optional[Path]],
) -> Tuple[Optional[Path], Dict[Tuple[str, str], Dict[str, str]]]:
    """Unwrap an `AnimatorOverrideController` chain (classID 221) into `(base_controller_path, clip_overrides)`."""
    current_path: Optional[Path] = Path(ctrl_path)
    merged_overrides: Dict[Tuple[str, str], Dict[str, str]] = {}
    visited_paths: Set[str] = set()

    for _depth in range(MAX_OVERRIDE_CHAIN_DEPTH):
        if not current_path or not current_path.is_file():
            return None, merged_overrides
        norm_key = str(current_path).lower()
        if norm_key in visited_paths:
            return None, merged_overrides
        visited_paths.add(norm_key)

        docs = base_yaml.load_unity_docs(
            current_path,
            lambda cls_id, _body: cls_id in ("91", "221"),
        )
        if any(cls_id == "91" for cls_id, _fields in docs.values()):
            return current_path, merged_overrides

        override_fields = next((fields for cls_id, fields in docs.values() if cls_id == "221"), None)
        if not override_fields:
            return current_path, merged_overrides

        local_overrides: Dict[Tuple[str, str], Dict[str, str]] = {}
        for clip_pair in base_yaml._as_list(override_fields.get("m_Clips")):
            if not isinstance(clip_pair, dict):
                continue
            orig_ref = clip_pair.get("m_OriginalClip")
            over_ref = clip_pair.get("m_OverrideClip")
            orig_guid = base_yaml._ref_guid(orig_ref)
            orig_fid = base_yaml._ref_id(orig_ref)
            over_guid = base_yaml._ref_guid(over_ref)
            over_fid = base_yaml._ref_id(over_ref)
            if orig_guid and over_guid and over_guid != "0" * 32 and over_fid != "0":
                local_overrides[(orig_guid.lower(), orig_fid)] = {
                    "guid": over_guid.lower(),
                    "fileID": over_fid,
                    "type": str(over_ref.get("type", "2")) if isinstance(over_ref, dict) else "2",
                }
        for orig_key, target_ref in local_overrides.items():
            merged_overrides.setdefault(orig_key, target_ref)

        base_guid = base_yaml._ref_guid(override_fields.get("m_Controller"))
        if not base_guid or base_guid == "0" * 32:
            return None, merged_overrides
        current_path = resolve_guid(base_guid, current_path)

    return None, merged_overrides


def _round_time(val: float) -> float:
    return round(val, 6)


def _round_value(val: float) -> float:
    return round(val, 5)


def _collapse_flat_float_keys(keys: List[List[float]]) -> List[List[float]]:
    """Collapse constant zero-slope float curves and drop redundant interior flat keys losslessly."""
    if len(keys) <= 1:
        return keys
    first_val = keys[0][1]
    if all(len(item) == 2 and abs(item[1] - first_val) <= 1e-5 for item in keys):
        return [keys[0]]
    compacted: List[List[float]] = [keys[0]]
    for idx in range(1, len(keys) - 1):
        prev_key = compacted[-1]
        curr_key = keys[idx]
        next_key = keys[idx + 1]
        if (
            len(prev_key) == 2
            and len(curr_key) == 2
            and len(next_key) == 2
            and abs(prev_key[1] - curr_key[1]) <= 1e-5
            and abs(curr_key[1] - next_key[1]) <= 1e-5
        ):
            continue
        compacted.append(curr_key)
    compacted.append(keys[-1])
    return compacted


def _parse_float_keyframes(curve_dict: Any) -> List[List[float]]:
    """Extract sorted compact float keyframes: `[time, value]` or `[time, value, in_slope, out_slope]`."""
    if not isinstance(curve_dict, dict):
        return []
    raw_keys = base_yaml._as_list(curve_dict.get("m_Curve"))
    parsed_tuples: List[Tuple[float, float, float, float]] = []
    for key_item in raw_keys:
        if not isinstance(key_item, dict):
            continue
        parsed_tuples.append(
            (
                _round_time(base_yaml._as_float(key_item.get("time"), 0.0)),
                _round_value(base_yaml._as_float(key_item.get("value"), 0.0)),
                _round_value(base_yaml._as_float(key_item.get("inSlope"), 0.0)),
                _round_value(base_yaml._as_float(key_item.get("outSlope"), 0.0)),
            )
        )
    parsed_tuples.sort(key=lambda item: item[0])
    compact_keys: List[List[float]] = []
    for key_time, key_val, in_slope, out_slope in parsed_tuples:
        if abs(in_slope) <= 1e-5 and abs(out_slope) <= 1e-5:
            compact_keys.append([key_time, key_val])
        else:
            compact_keys.append([key_time, key_val, in_slope, out_slope])
    return _collapse_flat_float_keys(compact_keys)


def _parse_vector_value(raw_val: Any, is_quat: bool) -> List[float]:
    if not isinstance(raw_val, dict):
        return [0.0, 0.0, 0.0, 1.0] if is_quat else [0.0, 0.0, 0.0]
    vec_x = _round_value(base_yaml._as_float(raw_val.get("x"), 0.0))
    vec_y = _round_value(base_yaml._as_float(raw_val.get("y"), 0.0))
    vec_z = _round_value(base_yaml._as_float(raw_val.get("z"), 0.0))
    if is_quat:
        quat_scalar = _round_value(base_yaml._as_float(raw_val.get("w"), 1.0))
        return [vec_x, vec_y, vec_z, quat_scalar]
    return [vec_x, vec_y, vec_z]


def _vectors_close(left_vec: Sequence[float], right_vec: Sequence[float]) -> bool:
    return len(left_vec) == len(right_vec) and all(abs(lhs - rhs) <= 1e-5 for lhs, rhs in zip(left_vec, right_vec))


def _collapse_flat_vector_keys(keys: List[List[Any]]) -> List[List[Any]]:
    """Collapse constant vector curves and redundant interior flat vector keys."""
    if len(keys) <= 1:
        return keys
    first_vec = keys[0][1]
    if all(_vectors_close(item[1], first_vec) for item in keys):
        return [keys[0]]
    compacted: List[List[Any]] = [keys[0]]
    for idx in range(1, len(keys) - 1):
        prev_vec = compacted[-1][1]
        curr_vec = keys[idx][1]
        next_vec = keys[idx + 1][1]
        if _vectors_close(prev_vec, curr_vec) and _vectors_close(curr_vec, next_vec):
            continue
        compacted.append(keys[idx])
    compacted.append(keys[-1])
    return compacted


def _parse_vector_keyframes(curve_dict: Any, is_quat: bool) -> List[List[Any]]:
    """Extract sorted compact vec3/quat keyframes: `[time, [x, y, z(, w)]]`."""
    if not isinstance(curve_dict, dict):
        return []
    parsed_keys: List[List[Any]] = []
    for key_item in base_yaml._as_list(curve_dict.get("m_Curve")):
        if not isinstance(key_item, dict):
            continue
        parsed_keys.append(
            [
                _round_time(base_yaml._as_float(key_item.get("time"), 0.0)),
                _parse_vector_value(key_item.get("value"), is_quat),
            ]
        )
    parsed_keys.sort(key=lambda item: item[0])
    return _collapse_flat_vector_keys(parsed_keys)


def _clip_registry_key(
    guid: str,
    file_id: str,
    path_prefix: str,
    param_remap: Optional[Dict[str, str]],
) -> str:
    """Compute a deterministic compact clip ID for deduplication across states."""
    remap_sig = ""
    if param_remap:
        remap_sig = "|".join(f"{src}={dst}" for src, dst in sorted(param_remap.items()))
    raw_key = f"{guid.lower()}:{file_id}:{path_prefix}:{remap_sig}"
    digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:12]
    return f"clip_{digest}"


def _extract_anim_clip_record(
    clip_path: Path,
    guid: str,
    file_id: str,
    *,
    path_prefix: str,
    controller_param_names: Set[str],
    param_remap: Dict[str, str],
    resolve_guid: Callable[[str, Path], Optional[Path]],
    project_root: Optional[Path],
    preloaded_docs: Optional[Dict[str, Tuple[str, Dict[str, Any]]]] = None,
) -> Dict[str, Any]:
    """Parse a Unity `.anim` file (classID 74) - or a clip document of a multi-object asset - into categorized curves."""
    clip_docs = preloaded_docs or u2r_unity_cache.cached_docs(
        clip_path,
        "cls74",
        base_yaml.__file__,
        lambda: base_yaml.load_unity_docs(clip_path, lambda cls_id, _body: cls_id == "74"),
    )
    # NDMF-generated clips share one container asset: pick the clip by fileID, not whichever comes first
    picked_doc = clip_docs.get(str(file_id))
    clip_fields = picked_doc[1] if picked_doc and picked_doc[0] == "74" else next(
        (fields for cls_id, fields in clip_docs.values() if cls_id == "74"), {}
    )
    clip_name = str(clip_fields.get("m_Name", "") or clip_path.stem)
    settings = clip_fields.get("m_AnimationClipSettings")
    settings_dict = settings if isinstance(settings, dict) else {}
    stop_time = base_yaml._as_float(settings_dict.get("m_StopTime"), 0.0)
    loop_time = str(settings_dict.get("m_LoopTime", "0")) == "1"
    sample_rate = base_yaml._as_float(clip_fields.get("m_SampleRate"), 60.0)

    object_toggles: List[Dict[str, Any]] = []
    blendshapes: List[Dict[str, Any]] = []
    material_properties: List[Dict[str, Any]] = []
    material_swaps: List[Dict[str, Any]] = []
    humanoid_muscles: List[Dict[str, Any]] = []
    animator_params: List[Dict[str, Any]] = []
    transform_curves: List[Dict[str, Any]] = []
    other_float_curves: List[Dict[str, Any]] = []

    for curve_entry in base_yaml._as_list(clip_fields.get("m_FloatCurves")):
        if not isinstance(curve_entry, dict):
            continue
        cls_id = str(curve_entry.get("classID", "") or "")
        attr_name = str(curve_entry.get("attribute", "") or "")
        raw_path = str(curve_entry.get("path", "") or "")
        keyframes = _parse_float_keyframes(curve_entry.get("curve"))

        if cls_id == "95" and not raw_path:
            remapped_attr = param_remap.get(attr_name, attr_name)
            if attr_name in param_remap or remapped_attr in controller_param_names:
                animator_params.append({"parameter": remapped_attr, "keys": keyframes})
            else:
                humanoid_muscles.append({"muscle": attr_name, "keys": keyframes})
            continue

        full_path = join_relative_curve_path(path_prefix, raw_path)
        if cls_id == "1" and attr_name == "m_IsActive":
            object_toggles.append({"path": full_path, "keys": keyframes})
        elif cls_id == "137" and attr_name.startswith("blendShape."):
            shape_name = attr_name[len("blendShape.") :]
            mesh_name = full_path.rsplit("/", 1)[-1] if full_path else ""
            blendshapes.append(
                {
                    "path": full_path,
                    "mesh_name": mesh_name,
                    "shape": shape_name,
                    "keys": keyframes,
                }
            )
        elif attr_name.startswith("material."):
            material_properties.append(
                {
                    "path": full_path,
                    "class_id": cls_id,
                    "property": attr_name[len("material.") :],
                    "keys": keyframes,
                }
            )
        else:
            other_float_curves.append(
                {
                    "path": full_path,
                    "class_id": cls_id,
                    "attribute": f"AudioSource.{attr_name}" if cls_id == "82" else attr_name,
                    "keys": keyframes,
                }
            )

    for pptr_entry in base_yaml._as_list(clip_fields.get("m_PPtrCurves")):
        if not isinstance(pptr_entry, dict):
            continue
        raw_path = str(pptr_entry.get("path", "") or "")
        full_path = join_relative_curve_path(path_prefix, raw_path)
        attr_name = str(pptr_entry.get("attribute", "") or "")
        cls_id = str(pptr_entry.get("classID", "") or "")
        pptr_keys: List[Dict[str, Any]] = []
        for key_item in base_yaml._as_list(pptr_entry.get("curve")):
            if not isinstance(key_item, dict):
                continue
            val_ref = key_item.get("value")
            val_guid = base_yaml._ref_guid(val_ref)
            val_fid = base_yaml._ref_id(val_ref)
            val_path = resolve_guid(val_guid, clip_path) if val_guid and val_guid != "0" * 32 else None
            pptr_keys.append(
                {
                    "time": base_yaml._as_float(key_item.get("time"), 0.0),
                    "guid": val_guid,
                    "file_id": val_fid,
                    "asset_path": make_portable_asset_path(val_path, project_root),
                }
            )
        if "m_Materials" in attr_name or cls_id in ("23", "137"):
            material_swaps.append(
                {
                    "path": full_path,
                    "class_id": cls_id,
                    "attribute": attr_name,
                    "keys": pptr_keys,
                }
            )

    for field_name, channel_name, is_quat in (
        ("m_PositionCurves", "position", False),
        ("m_RotationCurves", "rotation", True),
        ("m_EulerCurves", "euler", False),
        ("m_ScaleCurves", "scale", False),
    ):
        for vec_entry in base_yaml._as_list(clip_fields.get(field_name)):
            if not isinstance(vec_entry, dict):
                continue
            raw_path = str(vec_entry.get("path", "") or "")
            full_path = join_relative_curve_path(path_prefix, raw_path)
            transform_curves.append(
                {
                    "path": full_path,
                    "channel": channel_name,
                    "keys": _parse_vector_keyframes(vec_entry.get("curve"), is_quat),
                }
            )

    compressed_count = len(base_yaml._as_list(clip_fields.get("m_CompressedRotationCurves")))
    total_curves = (
        len(object_toggles)
        + len(blendshapes)
        + len(material_properties)
        + len(material_swaps)
        + len(humanoid_muscles)
        + len(animator_params)
        + len(transform_curves)
        + len(other_float_curves)
        + compressed_count
    )
    return {
        "name": clip_name,
        "guid": guid.lower(),
        "file_id": file_id,
        "asset_path": make_portable_asset_path(clip_path, project_root),
        "source_kind": "anim",
        "length": stop_time,
        "loop_time": loop_time,
        "sample_rate": sample_rate,
        "is_empty": total_curves == 0,
        "compressed_rotation_curves": compressed_count,
        "object_toggles": object_toggles,
        "blendshapes": blendshapes,
        "material_properties": material_properties,
        "material_swaps": material_swaps,
        "humanoid_muscles": humanoid_muscles,
        "animator_params": animator_params,
        "transform_curves": transform_curves,
        "other_float_curves": other_float_curves,
    }


def _remap_param_name(name_text: str, param_remap: Dict[str, str]) -> str:
    clean_name = str(name_text or "")
    if not clean_name:
        return ""
    return param_remap.get(clean_name, clean_name)


def _extract_state_behaviour(
    behav_fields: Dict[str, Any],
    *,
    param_remap: Dict[str, str],
    path_prefix: str,
    layer_offset: int,
    target_slot: str,
    ctrl_path: Path,
    resolve_guid: Callable[[str, Path], Optional[Path]],
    project_root: Optional[Path],
) -> Optional[Dict[str, Any]]:
    """Normalize a Unity StateMachineBehaviour block (VRChat SDK 3.x + legacy GUIDs)."""
    if not behav_fields or str(behav_fields.get("m_Enabled", "1")) == "0":
        return None
    script_ref = behav_fields.get("m_Script")
    script_fid = base_yaml._ref_id(script_ref)
    script_guid = base_yaml._ref_guid(script_ref).lower()
    is_vrc_script = script_guid in VRCSDK_SCRIPT_GUIDS

    # VRCAvatarParameterDriver
    if (is_vrc_script and script_fid == "-706344726") or (
        "localOnly" in behav_fields and isinstance(behav_fields.get("parameters"), list)
    ):
        ops_list: List[Dict[str, Any]] = []
        for entry in base_yaml._as_list(behav_fields.get("parameters")):
            if not isinstance(entry, dict):
                continue
            raw_type = int(base_yaml._as_float(entry.get("type"), 0))
            ops_list.append(
                {
                    "change_type": PARAM_DRIVER_CHANGE_TYPES.get(raw_type, f"unknown_{raw_type}"),
                    "change_type_id": raw_type,
                    "name": _remap_param_name(str(entry.get("name", "") or ""), param_remap),
                    "source": _remap_param_name(str(entry.get("source", "") or ""), param_remap),
                    "value": base_yaml._as_float(entry.get("value"), 0.0),
                    "value_min": base_yaml._as_float(entry.get("valueMin"), 0.0),
                    "value_max": base_yaml._as_float(entry.get("valueMax"), 1.0),
                    "chance": base_yaml._as_float(entry.get("chance"), 1.0),
                    "prevent_repeats": str(entry.get("preventRepeats", "0")) == "1",
                    "convert_range": str(entry.get("convertRange", "0")) == "1",
                    "source_min": base_yaml._as_float(entry.get("sourceMin"), 0.0),
                    "source_max": base_yaml._as_float(entry.get("sourceMax"), 1.0),
                    "dest_min": base_yaml._as_float(entry.get("destMin"), 0.0),
                    "dest_max": base_yaml._as_float(entry.get("destMax"), 1.0),
                }
            )
        return {
            "kind": "parameter_driver",
            "local_only": str(behav_fields.get("localOnly", "0")) == "1",
            "debug_string": str(behav_fields.get("debugString", "") or ""),
            "parameters": ops_list,
        }

    # VRCPlayableLayerControl
    if (is_vrc_script and script_fid in ("1852460640", "-1433667418")) or (
        "outputParamHash" in behav_fields and "goalWeight" in behav_fields and "layer" in behav_fields
    ):
        raw_playable = int(base_yaml._as_float(behav_fields.get("layer"), 0))
        return {
            "kind": "playable_layer_control",
            "target_playable": BLENDABLE_LAYER_NAMES.get(raw_playable, f"unknown_{raw_playable}"),
            "target_playable_id": raw_playable,
            "goal_weight": base_yaml._as_float(behav_fields.get("goalWeight"), 0.0),
            "blend_duration": base_yaml._as_float(behav_fields.get("blendDuration"), 0.0),
            "debug_string": str(behav_fields.get("debugString", "") or ""),
        }

    # VRCAnimatorLayerControl
    if (is_vrc_script and script_fid == "-1936262289") or (
        "playable" in behav_fields and "layer" in behav_fields and "goalWeight" in behav_fields
    ):
        raw_playable = int(base_yaml._as_float(behav_fields.get("playable"), 0))
        playable_name = BLENDABLE_LAYER_NAMES.get(raw_playable, f"unknown_{raw_playable}")
        src_layer_idx = int(base_yaml._as_float(behav_fields.get("layer"), 0))
        resolved_layer_idx = src_layer_idx + layer_offset if playable_name == target_slot else src_layer_idx
        return {
            "kind": "animator_layer_control",
            "target_playable": playable_name,
            "target_playable_id": raw_playable,
            "layer_index": resolved_layer_idx,
            "source_layer_index": src_layer_idx,
            "goal_weight": base_yaml._as_float(behav_fields.get("goalWeight"), 0.0),
            "blend_duration": base_yaml._as_float(behav_fields.get("blendDuration"), 0.0),
            "debug_string": str(behav_fields.get("debugString", "") or ""),
        }

    # VRCAnimatorTrackingControl
    if (is_vrc_script and script_fid in ("-646210727", "292304312")) or (
        "trackingEyes" in behav_fields and "trackingHead" in behav_fields
    ):
        channels: Dict[str, str] = {}
        channel_fields = (
            ("head", "trackingHead"),
            ("left_hand", "trackingLeftHand"),
            ("right_hand", "trackingRightHand"),
            ("hip", "trackingHip"),
            ("left_foot", "trackingLeftFoot"),
            ("right_foot", "trackingRightFoot"),
            ("left_fingers", "trackingLeftFingers"),
            ("right_fingers", "trackingRightFingers"),
            ("eyes", "trackingEyes"),
            ("mouth", "trackingMouth"),
        )
        for key_name, yaml_field in channel_fields:
            raw_mode = int(base_yaml._as_float(behav_fields.get(yaml_field), 0))
            channels[key_name] = TRACKING_STATE_NAMES.get(raw_mode, "no_change")
        return {
            "kind": "tracking_control",
            "channels": channels,
            "debug_string": str(behav_fields.get("debugString", "") or ""),
        }

    # VRCAnimatorLocomotionControl
    if (is_vrc_script and script_fid == "-453519674") or (
        "disableLocomotion" in behav_fields and "disableAutoWalk" not in behav_fields
    ):
        return {
            "kind": "locomotion_control",
            "disable_locomotion": str(behav_fields.get("disableLocomotion", "0")) == "1",
            "debug_string": str(behav_fields.get("debugString", "") or ""),
        }

    # VRCAnimatorPlayAudio
    if (is_vrc_script and script_fid == "1859411423") or (
        "PlayOnEnter" in behav_fields and "SourcePath" in behav_fields
    ):
        raw_source = str(behav_fields.get("SourcePath", "") or "")
        remapped_source = join_relative_curve_path(path_prefix, raw_source) if raw_source else path_prefix
        audio_clips: List[Dict[str, str]] = []
        for clip_ref in base_yaml._as_list(behav_fields.get("Clips")):
            clip_guid = base_yaml._ref_guid(clip_ref)
            if not clip_guid or clip_guid == "0" * 32:
                continue
            clip_asset = resolve_guid(clip_guid, ctrl_path)
            audio_clips.append(
                {
                    "guid": clip_guid.lower(),
                    "asset_path": make_portable_asset_path(clip_asset, project_root),
                }
            )
        vol_dict = behav_fields.get("Volume") if isinstance(behav_fields.get("Volume"), dict) else {}
        pitch_dict = behav_fields.get("Pitch") if isinstance(behav_fields.get("Pitch"), dict) else {}
        return {
            "kind": "play_audio",
            "source_path": remapped_source,
            "clips": audio_clips,
            "play_on_enter": str(behav_fields.get("PlayOnEnter", "0")) == "1",
            "stop_on_enter": str(behav_fields.get("StopOnEnter", "0")) == "1",
            "play_on_exit": str(behav_fields.get("PlayOnExit", "0")) == "1",
            "stop_on_exit": str(behav_fields.get("StopOnExit", "0")) == "1",
            "loop": str(behav_fields.get("Loop", "0")) == "1",
            "parameter_name": _remap_param_name(str(behav_fields.get("ParameterName", "") or ""), param_remap),
            "playback_order": int(base_yaml._as_float(behav_fields.get("PlaybackOrder"), 0)),
            "delay_seconds": base_yaml._as_float(behav_fields.get("DelayInSeconds"), 0.0),
            "volume_range": [
                base_yaml._as_float(vol_dict.get("x"), 1.0),
                base_yaml._as_float(vol_dict.get("y"), 1.0),
            ],
            "pitch_range": [
                base_yaml._as_float(pitch_dict.get("x"), 1.0),
                base_yaml._as_float(pitch_dict.get("y"), 1.0),
            ],
        }

    # VRCAnimatorTemporaryPoseSpace (no-op in GTA V)
    if (is_vrc_script and script_fid == "141706016") or "enterPoseSpace" in behav_fields:
        return {
            "kind": "temporary_pose_space",
            "runtime_policy": "noop",
            "enter_pose_space": str(behav_fields.get("enterPoseSpace", "0")) == "1",
            "fixed_delay": str(behav_fields.get("fixedDelay", "0")) == "1",
            "delay_time": base_yaml._as_float(behav_fields.get("delayTime"), 0.0),
        }

    # VRCAnimatorFaceTrackingBlendshapesSet (no-op in GTA V)
    if "blendSets" in behav_fields:
        return {
            "kind": "face_tracking_blendshapes_set",
            "runtime_policy": "noop",
            "blend_set_count": len(base_yaml._as_list(behav_fields.get("blendSets"))),
        }

    return {
        "kind": "unknown",
        "runtime_policy": "noop",
        "script_file_id": script_fid,
        "script_guid": script_guid,
    }


class _ControllerExtractor:
    """Extracts layers, state machines, blend trees, behaviours, and clips from one AnimatorController."""

    def __init__(
        self,
        ctrl_path: Path,
        resolve_guid: Callable[[str, Path], Optional[Path]],
        *,
        clip_registry: Dict[str, Dict[str, Any]],
        clip_overrides: Optional[Dict[Tuple[str, str], Dict[str, str]]] = None,
        path_prefix: str = "",
        param_remap: Optional[Dict[str, str]] = None,
        source_origin: str = "descriptor",
        layer_priority: int = 0,
        layer_offset: int = 0,
        target_slot: str = "fx",
        project_root: Optional[Path] = None,
        warnings: Optional[List[str]] = None,
    ) -> None:
        self.ctrl_path = Path(ctrl_path)
        self.docs = base_yaml.load_unity_docs(self.ctrl_path)
        self.resolve_guid = resolve_guid
        self.clip_registry = clip_registry
        self.clip_overrides = clip_overrides or {}
        self.path_prefix = str(path_prefix or "").strip("/")
        self.param_remap = dict(param_remap or {})
        self.source_origin = source_origin
        self.layer_priority = int(layer_priority)
        self.layer_offset = int(layer_offset)
        self.target_slot = target_slot
        self.project_root = project_root
        self.warnings = warnings if warnings is not None else []
        self.controller_param_names: Set[str] = set()

    def _doc_fields(self, file_id: str, expected_cls: str = "") -> Dict[str, Any]:
        entry = self.docs.get(str(file_id))
        if entry is None or (expected_cls and entry[0] != expected_cls):
            return {}
        return entry[1]

    def _register_clip(self, motion_ref: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], bool]:
        """Resolve an external clip reference and deduplicate it into `self.clip_registry`."""
        raw_guid = base_yaml._ref_guid(motion_ref).lower()
        raw_fid = base_yaml._ref_id(motion_ref)
        raw_type = str(motion_ref.get("type", "2"))
        # A clip without guid lives in the SAME file as the controller (NDMF bake exports them together)
        no_guid = not raw_guid or raw_guid == "0" * 32
        split_clip = ndmf_bake_layer.local_clip_file(self.ctrl_path, raw_fid) if no_guid and raw_fid != "0" else None
        is_local_clip = no_guid and raw_fid != "0" and (split_clip is not None or self.docs.get(raw_fid, ("",))[0] == "74")
        if is_local_clip:
            raw_guid = f"local-{self.ctrl_path.stem.lower()}"
        if not raw_guid or raw_guid == "0" * 32 or raw_fid == "0":
            return None, True

        override_ref = self.clip_overrides.get((raw_guid, raw_fid))
        if override_ref:
            raw_guid = override_ref["guid"]
            raw_fid = override_ref["fileID"]
            raw_type = override_ref.get("type", raw_type)

        clip_id = _clip_registry_key(raw_guid, raw_fid, self.path_prefix, self.param_remap)
        if clip_id not in self.clip_registry:
            clip_path = (split_clip or self.ctrl_path) if is_local_clip else self.resolve_guid(raw_guid, self.ctrl_path)
            if clip_path and clip_path.is_file():
                if clip_path.suffix.lower() == ".anim" or is_local_clip:
                    record = _extract_anim_clip_record(
                        clip_path,
                        raw_guid,
                        raw_fid,
                        path_prefix=self.path_prefix,
                        controller_param_names=self.controller_param_names,
                        param_remap=self.param_remap,
                        resolve_guid=self.resolve_guid,
                        project_root=self.project_root,
                        preloaded_docs=self.docs if is_local_clip and split_clip is None else None,
                    )
                else:
                    source_kind = (
                        "fbx_clip"
                        if clip_path.suffix.lower() == ".fbx" or raw_type == "3"
                        else "external_clip"
                    )
                    record = {
                        "name": f"{clip_path.stem}#{raw_fid}",
                        "guid": raw_guid,
                        "file_id": raw_fid,
                        "asset_path": make_portable_asset_path(clip_path, self.project_root),
                        "source_kind": source_kind,
                        "length": 0.0,
                        "loop_time": False,
                        "sample_rate": 60.0,
                        "is_empty": False,
                        "compressed_rotation_curves": 0,
                        "object_toggles": [],
                        "blendshapes": [],
                        "material_properties": [],
                        "material_swaps": [],
                        "humanoid_muscles": [],
                        "animator_params": [],
                        "transform_curves": [],
                        "other_float_curves": [],
                    }
            else:
                self.warnings.append(
                    f"Missing clip asset guid={raw_guid} fileID={raw_fid} in {self.ctrl_path.name}"
                )
                record = {
                    "name": "",
                    "guid": raw_guid,
                    "file_id": raw_fid,
                    "asset_path": "",
                    "source_kind": "missing",
                    "length": 0.0,
                    "loop_time": False,
                    "sample_rate": 60.0,
                    "is_empty": True,
                    "compressed_rotation_curves": 0,
                    "object_toggles": [],
                    "blendshapes": [],
                    "material_properties": [],
                    "material_swaps": [],
                    "humanoid_muscles": [],
                    "animator_params": [],
                    "transform_curves": [],
                    "other_float_curves": [],
                }
            self.clip_registry[clip_id] = record

        is_empty = bool(self.clip_registry[clip_id].get("is_empty", False))
        return {"kind": "clip", "clip_id": clip_id}, is_empty

    def _extract_motion(self, motion_ref: Any, depth: int = 0) -> Tuple[Optional[Dict[str, Any]], bool]:
        """Return `(normalized_motion_or_None, has_empty_motion)` for a clip or recursive BlendTree."""
        if depth > MAX_BLEND_TREE_DEPTH or not isinstance(motion_ref, dict):
            return None, True
        file_id = base_yaml._ref_id(motion_ref)
        guid = base_yaml._ref_guid(motion_ref)
        if file_id == "0" and (not guid or guid == "0" * 32):
            return None, True
        if guid and guid != "0" * 32:
            return self._register_clip(motion_ref)

        tree_fields = self._doc_fields(file_id, "206")
        if not tree_fields and (
            self._doc_fields(file_id, "74") or ndmf_bake_layer.local_clip_file(self.ctrl_path, file_id) is not None
        ):
            return self._register_clip(motion_ref)
        if not tree_fields:
            return None, True
        raw_blend_type = int(base_yaml._as_float(tree_fields.get("m_BlendType"), 0))
        children_out: List[Dict[str, Any]] = []
        has_empty_leaf = False
        raw_children = [
            child for child in base_yaml._as_list(tree_fields.get("m_Childs")) if isinstance(child, dict)
        ]
        if not raw_children:
            has_empty_leaf = True
        for child_entry in raw_children:
            child_motion, child_empty = self._extract_motion(child_entry.get("m_Motion"), depth + 1)
            if child_empty:
                has_empty_leaf = True
            pos_dict = child_entry.get("m_Position") if isinstance(child_entry.get("m_Position"), dict) else {}
            children_out.append(
                {
                    "motion": child_motion,
                    "threshold": base_yaml._as_float(child_entry.get("m_Threshold"), 0.0),
                    "position": [
                        base_yaml._as_float(pos_dict.get("x"), 0.0),
                        base_yaml._as_float(pos_dict.get("y"), 0.0),
                    ],
                    "time_scale": base_yaml._as_float(child_entry.get("m_TimeScale"), 1.0),
                    "cycle_offset": base_yaml._as_float(child_entry.get("m_CycleOffset"), 0.0),
                    "direct_blend_parameter": _remap_param_name(
                        str(child_entry.get("m_DirectBlendParameter", "") or ""), self.param_remap
                    ),
                    "mirror": str(child_entry.get("m_Mirror", "0")) == "1",
                }
            )
        return (
            {
                "kind": "blend_tree",
                "name": str(tree_fields.get("m_Name", "") or ""),
                "blend_type": BLEND_TREE_TYPE_NAMES.get(raw_blend_type, f"unknown_{raw_blend_type}"),
                "blend_type_id": raw_blend_type,
                "blend_parameter": _remap_param_name(
                    str(tree_fields.get("m_BlendParameter", "") or ""), self.param_remap
                ),
                "blend_parameter_y": _remap_param_name(
                    str(tree_fields.get("m_BlendParameterY", "") or ""), self.param_remap
                ),
                "use_automatic_thresholds": str(tree_fields.get("m_UseAutomaticThresholds", "0")) == "1",
                "normalized_blend_values": str(tree_fields.get("m_NormalizedBlendValues", "0")) == "1",
                "children": children_out,
            },
            has_empty_leaf,
        )

    def _extract_conditions(self, raw_conditions: Any) -> List[Dict[str, Any]]:
        out_conds: List[Dict[str, Any]] = []
        for cond_item in base_yaml._as_list(raw_conditions):
            if not isinstance(cond_item, dict):
                continue
            raw_mode = int(base_yaml._as_float(cond_item.get("m_ConditionMode"), 0))
            out_conds.append(
                {
                    "mode": CONDITION_MODE_NAMES.get(raw_mode, f"unknown_{raw_mode}"),
                    "mode_id": raw_mode,
                    "parameter": _remap_param_name(
                        str(cond_item.get("m_ConditionEvent", "") or ""), self.param_remap
                    ),
                    "threshold": base_yaml._as_float(cond_item.get("m_EventTreshold"), 0.0),
                }
            )
        return out_conds

    def _extract_transition(
        self,
        trans_fid: str,
        layer_index: int,
        is_state_transition: bool = True,
    ) -> Optional[Dict[str, Any]]:
        trans_fields = self._doc_fields(trans_fid)
        if not trans_fields:
            return None
        dst_state_fid = base_yaml._ref_id(trans_fields.get("m_DstState"))
        dst_machine_fid = base_yaml._ref_id(trans_fields.get("m_DstStateMachine"))
        is_exit = str(trans_fields.get("m_IsExit", "0")) == "1"
        record: Dict[str, Any] = {
            "dst_state_id": f"layer{layer_index}_state_{dst_state_fid}" if dst_state_fid != "0" else None,
            "dst_machine_id": f"layer{layer_index}_machine_{dst_machine_fid}" if dst_machine_fid != "0" else None,
            "is_exit": is_exit,
            "mute": str(trans_fields.get("m_Mute", "0")) == "1",
            "solo": str(trans_fields.get("m_Solo", "0")) == "1",
            "conditions": self._extract_conditions(trans_fields.get("m_Conditions")),
        }
        if is_state_transition:
            record.update(
                {
                    "has_exit_time": str(trans_fields.get("m_HasExitTime", "0")) == "1",
                    "exit_time": base_yaml._as_float(trans_fields.get("m_ExitTime"), 0.75),
                    "has_fixed_duration": str(trans_fields.get("m_HasFixedDuration", "1")) == "1",
                    "transition_duration": base_yaml._as_float(trans_fields.get("m_TransitionDuration"), 0.0),
                    "transition_offset": base_yaml._as_float(trans_fields.get("m_TransitionOffset"), 0.0),
                    "interruption_source": int(base_yaml._as_float(trans_fields.get("m_InterruptionSource"), 0)),
                    "ordered_interruption": str(trans_fields.get("m_OrderedInterruption", "1")) == "1",
                    "can_transition_to_self": str(trans_fields.get("m_CanTransitionToSelf", "1")) == "1",
                }
            )
        return record

    def _extract_behaviours_list(self, raw_refs: Any) -> List[Dict[str, Any]]:
        behaviours_out: List[Dict[str, Any]] = []
        for behav_ref in base_yaml._as_list(raw_refs):
            behav_fid = base_yaml._ref_id(behav_ref)
            if behav_fid == "0":
                continue
            behav_fields = self._doc_fields(behav_fid, "114")
            parsed = _extract_state_behaviour(
                behav_fields,
                param_remap=self.param_remap,
                path_prefix=self.path_prefix,
                layer_offset=self.layer_offset,
                target_slot=self.target_slot,
                ctrl_path=self.ctrl_path,
                resolve_guid=self.resolve_guid,
                project_root=self.project_root,
            )
            if parsed is not None:
                behaviours_out.append(parsed)
        return behaviours_out

    def _walk_state_machine(
        self,
        machine_fid: str,
        layer_index: int,
        machine_path: str,
        states_out: List[Dict[str, Any]],
        sub_machines_out: Dict[str, Dict[str, Any]],
        any_transitions_out: List[Dict[str, Any]],
        depth: int = 0,
    ) -> Optional[str]:
        """Recursively flatten states and index sub-state-machines for one AnimatorLayer."""
        if depth > MAX_STATE_MACHINE_DEPTH or machine_fid == "0":
            return None
        machine_fields = self._doc_fields(machine_fid, "1107")
        if not machine_fields:
            return None

        machine_id = f"layer{layer_index}_machine_{machine_fid}"
        machine_name = str(machine_fields.get("m_Name", "") or "")
        full_machine_path = f"{machine_path}/{machine_name}" if machine_path else machine_name

        for any_ref in base_yaml._as_list(machine_fields.get("m_AnyStateTransitions")):
            trans_obj = self._extract_transition(base_yaml._ref_id(any_ref), layer_index, is_state_transition=True)
            if trans_obj is not None:
                any_transitions_out.append(trans_obj)

        entry_transitions: List[Dict[str, Any]] = []
        for entry_ref in base_yaml._as_list(machine_fields.get("m_EntryTransitions")):
            trans_obj = self._extract_transition(base_yaml._ref_id(entry_ref), layer_index, is_state_transition=False)
            if trans_obj is not None:
                entry_transitions.append(trans_obj)

        machine_transitions_map: Dict[str, List[Dict[str, Any]]] = {}
        raw_machine_trans = machine_fields.get("m_StateMachineTransitions")
        trans_pairs: List[Tuple[Any, Any]] = []
        if isinstance(raw_machine_trans, dict):
            if "first" in raw_machine_trans and "second" in raw_machine_trans:
                trans_pairs.append((raw_machine_trans.get("first"), raw_machine_trans.get("second")))
            else:
                for raw_key, raw_val in raw_machine_trans.items():
                    if isinstance(raw_val, dict) and "first" in raw_val and "second" in raw_val:
                        trans_pairs.append((raw_val.get("first"), raw_val.get("second")))
                    else:
                        trans_pairs.append((raw_key, raw_val))
        elif isinstance(raw_machine_trans, list):
            for pair_entry in raw_machine_trans:
                if isinstance(pair_entry, dict):
                    trans_pairs.append((pair_entry.get("first"), pair_entry.get("second")))

        for raw_key, raw_trans_list in trans_pairs:
            if isinstance(raw_key, dict):
                key_fid = base_yaml._ref_id(raw_key)
            else:
                key_text = str(raw_key or "").strip()
                if key_text.startswith("{") and "fileID" in key_text:
                    key_fid = base_yaml._ref_id(base_yaml._parse_scalar(key_text))
                else:
                    key_fid = key_text
            if not key_fid or key_fid == "0":
                continue
            target_key = f"layer{layer_index}_machine_{key_fid}"
            trans_items: List[Dict[str, Any]] = []
            for trans_ref in base_yaml._as_list(raw_trans_list):
                trans_obj = self._extract_transition(
                    base_yaml._ref_id(trans_ref), layer_index, is_state_transition=False
                )
                if trans_obj is not None:
                    trans_items.append(trans_obj)
            if trans_items:
                machine_transitions_map.setdefault(target_key, []).extend(trans_items)

        for child_entry in base_yaml._as_list(machine_fields.get("m_ChildStates")):
            if not isinstance(child_entry, dict):
                continue
            state_fid = base_yaml._ref_id(child_entry.get("m_State"))
            state_fields = self._doc_fields(state_fid, "1102")
            if not state_fields:
                continue
            state_id = f"layer{layer_index}_state_{state_fid}"
            motion_obj, has_empty_motion = self._extract_motion(state_fields.get("m_Motion"))
            write_defaults_flag = str(state_fields.get("m_WriteDefaultValues", "1")) == "1"
            # Unity treats a WD-Off state with null or curveless motion (or empty blend tree leaf) as WD-On.
            effective_write_defaults = write_defaults_flag or has_empty_motion
            state_transitions: List[Dict[str, Any]] = []
            for trans_ref in base_yaml._as_list(state_fields.get("m_Transitions")):
                trans_obj = self._extract_transition(
                    base_yaml._ref_id(trans_ref), layer_index, is_state_transition=True
                )
                if trans_obj is not None:
                    state_transitions.append(trans_obj)
            states_out.append(
                {
                    "id": state_id,
                    "name": str(state_fields.get("m_Name", "") or ""),
                    "parent_machine_id": machine_id,
                    "sub_machine_path": full_machine_path,
                    "write_default_values": write_defaults_flag,
                    "has_empty_motion": has_empty_motion,
                    "effective_write_defaults": effective_write_defaults,
                    "speed": base_yaml._as_float(state_fields.get("m_Speed"), 1.0),
                    "speed_parameter": _remap_param_name(
                        str(state_fields.get("m_SpeedParameter", "") or ""), self.param_remap
                    ),
                    "speed_parameter_active": str(state_fields.get("m_SpeedParameterActive", "0")) == "1",
                    "cycle_offset": base_yaml._as_float(state_fields.get("m_CycleOffset"), 0.0),
                    "cycle_offset_parameter": _remap_param_name(
                        str(state_fields.get("m_CycleOffsetParameter", "") or ""), self.param_remap
                    ),
                    "cycle_offset_parameter_active": str(state_fields.get("m_CycleOffsetParameterActive", "0")) == "1",
                    "mirror": str(state_fields.get("m_Mirror", "0")) == "1",
                    "mirror_parameter": _remap_param_name(
                        str(state_fields.get("m_MirrorParameter", "") or ""), self.param_remap
                    ),
                    "mirror_parameter_active": str(state_fields.get("m_MirrorParameterActive", "0")) == "1",
                    "time_parameter": _remap_param_name(
                        str(state_fields.get("m_TimeParameter", "") or ""), self.param_remap
                    ),
                    "time_parameter_active": str(state_fields.get("m_TimeParameterActive", "0")) == "1",
                    "motion": motion_obj,
                    "transitions": state_transitions,
                    "behaviours": self._extract_behaviours_list(state_fields.get("m_StateMachineBehaviours")),
                }
            )

        child_machine_ids: List[str] = []
        for sub_entry in base_yaml._as_list(machine_fields.get("m_ChildStateMachines")):
            if not isinstance(sub_entry, dict):
                continue
            sub_fid = base_yaml._ref_id(sub_entry.get("m_StateMachine"))
            sub_id = self._walk_state_machine(
                sub_fid,
                layer_index,
                full_machine_path,
                states_out,
                sub_machines_out,
                any_transitions_out,
                depth + 1,
            )
            if sub_id:
                child_machine_ids.append(sub_id)

        default_state_fid = base_yaml._ref_id(machine_fields.get("m_DefaultState"))
        default_state_id = f"layer{layer_index}_state_{default_state_fid}" if default_state_fid != "0" else None
        sub_machines_out[machine_id] = {
            "id": machine_id,
            "name": machine_name,
            "path": full_machine_path,
            "default_state_id": default_state_id,
            "entry_transitions": entry_transitions,
            "state_machine_transitions": machine_transitions_map,
            "child_machine_ids": child_machine_ids,
            "behaviours": self._extract_behaviours_list(machine_fields.get("m_StateMachineBehaviours")),
        }
        return machine_id

    def extract(self) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], str]:
        """Return `(controller_params, normalized_layers, layer_zero_mask_guid)`."""
        ctrl_fields = next((fields for cls_id, fields in self.docs.values() if cls_id == "91"), {})
        if not ctrl_fields:
            return [], [], ""

        controller_params: List[Dict[str, Any]] = []
        for param_entry in base_yaml._as_list(ctrl_fields.get("m_AnimatorParameters")):
            if not isinstance(param_entry, dict) or not param_entry.get("m_Name"):
                continue
            raw_name = str(param_entry["m_Name"])
            mapped_name = _remap_param_name(raw_name, self.param_remap)
            self.controller_param_names.add(raw_name)
            self.controller_param_names.add(mapped_name)
            raw_kind = int(base_yaml._as_float(param_entry.get("m_Type"), 1))
            param_type = ANIMATOR_PARAM_TYPE_NAMES.get(raw_kind, "float")
            if raw_kind == 1:
                def_val: Any = base_yaml._as_float(param_entry.get("m_DefaultFloat"), 0.0)
            elif raw_kind == 3:
                def_val = int(base_yaml._as_float(param_entry.get("m_DefaultInt"), 0))
            elif raw_kind == 4:
                def_val = str(param_entry.get("m_DefaultBool", "0")) == "1"
            else:
                def_val = False
            controller_params.append(
                {
                    "name": mapped_name,
                    "original_name": raw_name,
                    "type": param_type,
                    "default_value": def_val,
                }
            )

        layers_out: List[Dict[str, Any]] = []
        layer_zero_mask_guid = ""
        portable_ctrl = make_portable_asset_path(self.ctrl_path, self.project_root)

        for local_idx, layer_entry in enumerate(base_yaml._as_list(ctrl_fields.get("m_AnimatorLayers"))):
            if not isinstance(layer_entry, dict):
                continue
            global_idx = self.layer_offset + local_idx
            machine_fid = base_yaml._ref_id(layer_entry.get("m_StateMachine"))
            mask_guid = base_yaml._ref_guid(layer_entry.get("m_Mask")).lower()
            if local_idx == 0 and mask_guid and mask_guid != "0" * 32:
                layer_zero_mask_guid = mask_guid
            mask_path = self.resolve_guid(mask_guid, self.ctrl_path) if mask_guid and mask_guid != "0" * 32 else None
            mask_data = parse_avatar_mask(mask_path, mask_guid=mask_guid, project_root=self.project_root)

            states_list: List[Dict[str, Any]] = []
            sub_machines: Dict[str, Dict[str, Any]] = {}
            any_transitions: List[Dict[str, Any]] = []
            root_machine_id = self._walk_state_machine(
                machine_fid,
                global_idx,
                "",
                states_list,
                sub_machines,
                any_transitions,
            )

            raw_blend_mode = int(base_yaml._as_float(layer_entry.get("m_BlendingMode"), 0))
            raw_synced_idx = int(base_yaml._as_float(layer_entry.get("m_SyncedLayerIndex"), -1))
            resolved_synced_idx = raw_synced_idx + self.layer_offset if raw_synced_idx >= 0 else -1
            # Unity always forces layer 0 of each controller to weight 1.0 regardless of m_DefaultWeight.
            default_weight = 1.0 if local_idx == 0 else base_yaml._as_float(layer_entry.get("m_DefaultWeight"), 0.0)
            root_machine = sub_machines.get(root_machine_id or "", {})

            layers_out.append(
                {
                    "index": global_idx,
                    "name": str(layer_entry.get("m_Name", "") or f"Layer_{global_idx}"),
                    "default_weight": default_weight,
                    "blending_mode": "additive" if raw_blend_mode == 1 else "override",
                    "synced_layer_index": resolved_synced_idx,
                    "synced_layer_affects_timing": str(layer_entry.get("m_SyncedLayerAffectsTiming", "0")) == "1",
                    "avatar_mask": mask_data,
                    "source_origin": self.source_origin,
                    "source_controller": portable_ctrl,
                    "path_prefix": self.path_prefix,
                    "layer_priority": self.layer_priority,
                    "root_machine_id": root_machine_id,
                    "default_state_id": root_machine.get("default_state_id"),
                    "entry_transitions": root_machine.get("entry_transitions", []),
                    "any_state_transitions": any_transitions,
                    "sub_machines": sub_machines,
                    "states": states_list,
                }
            )
        return controller_params, layers_out, layer_zero_mask_guid


def extract_controller_layers(
    ctrl_path: Path,
    resolve_guid: Callable[[str, Path], Optional[Path]],
    *,
    clip_registry: Dict[str, Dict[str, Any]],
    path_prefix: str = "",
    param_remap: Optional[Dict[str, str]] = None,
    source_origin: str = "descriptor",
    layer_priority: int = 0,
    layer_offset: int = 0,
    target_slot: str = "fx",
    project_root: Optional[Path] = None,
    warnings: Optional[List[str]] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], str]:
    """Extract normalized parameters, layers, and layer-0 mask GUID from a `.controller` or `.overrideController`."""
    base_path, clip_overrides = resolve_override_controller(Path(ctrl_path), resolve_guid)
    if base_path is None:
        if warnings is not None:
            warnings.append(f"Could not resolve base controller for {Path(ctrl_path).name}")
        return [], [], ""
    extractor = _ControllerExtractor(
        base_path,
        resolve_guid,
        clip_registry=clip_registry,
        clip_overrides=clip_overrides,
        path_prefix=path_prefix,
        param_remap=param_remap,
        source_origin=source_origin,
        layer_priority=layer_priority,
        layer_offset=layer_offset,
        target_slot=target_slot,
        project_root=project_root,
        warnings=warnings,
    )
    return extractor.extract()


def build_synthetic_blendtree_layer(
    motion_path: Path,
    motion_guid: str,
    resolve_guid: Callable[[str, Path], Optional[Path]],
    *,
    clip_registry: Dict[str, Dict[str, Any]],
    layer_name: str,
    layer_index: int,
    path_prefix: str = "",
    param_remap: Optional[Dict[str, str]] = None,
    project_root: Optional[Path] = None,
    warnings: Optional[List[str]] = None,
) -> Optional[Dict[str, Any]]:
    """Convert a `ModularAvatarMergeBlendTree` asset (`.asset` BlendTree or `.anim`) into a single-state WD-On layer."""
    if not motion_path or not Path(motion_path).is_file():
        return None
    suffix_low = Path(motion_path).suffix.lower()
    extractor = _ControllerExtractor(
        Path(motion_path),
        resolve_guid,
        clip_registry=clip_registry,
        path_prefix=path_prefix,
        param_remap=param_remap,
        source_origin="ma_merge_blendtree",
        layer_priority=0,
        layer_offset=layer_index,
        target_slot="fx",
        project_root=project_root,
        warnings=warnings,
    )
    if suffix_low == ".anim":
        motion_obj, _empty = extractor._register_clip({"fileID": "7400000", "guid": motion_guid, "type": "2"})
    else:
        tree_fid = next((fid for fid, (cls_id, _fields) in extractor.docs.items() if cls_id == "206"), "")
        if not tree_fid:
            return None
        motion_obj, _empty = extractor._extract_motion({"fileID": tree_fid})

    if motion_obj is None:
        return None
    state_id = f"layer{layer_index}_state_blendtree"
    machine_id = f"layer{layer_index}_machine_blendtree"
    return {
        "index": layer_index,
        "name": layer_name or f"MA_BlendTree_{layer_index}",
        "default_weight": 1.0,
        "blending_mode": "override",
        "synced_layer_index": -1,
        "synced_layer_affects_timing": False,
        "avatar_mask": None,
        "source_origin": "ma_merge_blendtree",
        "source_controller": make_portable_asset_path(Path(motion_path), project_root),
        "path_prefix": str(path_prefix or "").strip("/"),
        "layer_priority": 0,
        "root_machine_id": machine_id,
        "default_state_id": state_id,
        "entry_transitions": [],
        "any_state_transitions": [],
        "sub_machines": {
            machine_id: {
                "id": machine_id,
                "name": layer_name or "MA_BlendTree",
                "path": layer_name or "MA_BlendTree",
                "default_state_id": state_id,
                "entry_transitions": [],
                "state_machine_transitions": {},
                "child_machine_ids": [],
                "behaviours": [],
            }
        },
        "states": [
            {
                "id": state_id,
                "name": layer_name or "MA_BlendTree",
                "parent_machine_id": machine_id,
                "sub_machine_path": layer_name or "MA_BlendTree",
                "write_default_values": True,
                "has_empty_motion": False,
                "effective_write_defaults": True,
                "speed": 1.0,
                "speed_parameter": "",
                "speed_parameter_active": False,
                "cycle_offset": 0.0,
                "cycle_offset_parameter": "",
                "cycle_offset_parameter_active": False,
                "mirror": False,
                "mirror_parameter": "",
                "mirror_parameter_active": False,
                "time_parameter": "",
                "time_parameter_active": False,
                "motion": motion_obj,
                "transitions": [],
                "behaviours": [],
            }
        ],
    }


def _motion_contains_direct_blend_tree(motion_obj: Any) -> bool:
    if not isinstance(motion_obj, dict) or motion_obj.get("kind") != "blend_tree":
        return False
    if motion_obj.get("blend_type") == "direct":
        return True
    return any(_motion_contains_direct_blend_tree(child.get("motion")) for child in motion_obj.get("children", []))


def is_write_defaults_required_layer(layer_obj: Dict[str, Any]) -> bool:
    """Mirror Modular Avatar `MergeAnimatorProcessor.IsWriteDefaultsRequiredLayer`."""
    if layer_obj.get("blending_mode") == "additive":
        return True
    states = layer_obj.get("states", [])
    if len(states) != 1 or layer_obj.get("any_state_transitions"):
        return False
    if len(layer_obj.get("sub_machines", {})) > 1:
        return False
    only_state = states[0]
    if only_state.get("transitions"):
        return False
    return _motion_contains_direct_blend_tree(only_state.get("motion"))


def analyze_uniform_write_defaults(layers_list: Sequence[Dict[str, Any]]) -> Optional[bool]:
    """Return True/False if all non-exempt states share one Write Defaults setting, else None."""
    seen_values: Set[bool] = set()
    for layer_obj in layers_list:
        if is_write_defaults_required_layer(layer_obj):
            continue
        for state_obj in layer_obj.get("states", []):
            seen_values.add(bool(state_obj.get("write_default_values", True)))
    if len(seen_values) == 1:
        return next(iter(seen_values))
    return None


def apply_match_avatar_write_defaults(
    merged_layers: Sequence[Dict[str, Any]],
    avatar_uniform_defaults: Optional[bool],
) -> None:
    """Apply Modular Avatar `matchAvatarWriteDefaults` policy onto merged controller layers."""
    for layer_obj in merged_layers:
        if is_write_defaults_required_layer(layer_obj):
            for state_obj in layer_obj.get("states", []):
                state_obj["write_default_values"] = True
                state_obj["effective_write_defaults"] = True
        elif avatar_uniform_defaults is not None:
            for state_obj in layer_obj.get("states", []):
                state_obj["write_default_values"] = avatar_uniform_defaults
                has_empty = bool(state_obj.get("has_empty_motion", False))
                state_obj["effective_write_defaults"] = bool(avatar_uniform_defaults or has_empty)
