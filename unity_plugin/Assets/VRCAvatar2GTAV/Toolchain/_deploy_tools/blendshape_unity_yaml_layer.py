#!/usr/bin/env python3
"""
blendshape_unity_yaml_layer.py
==============================
Layer 1 of 2 for blendshape resolution (`blendshape_helper` architecture).

Implements binary/ASCII FBX blendshape discovery, `.anim` curve parsing,
UTF-8 `.cfg` serialization, and `.unity`/`.prefab` YAML traversal to extract
per-mesh facial expression and outfit shrink weights.
"""

import argparse
import codecs
from collections import deque
import json
import os
import re
import struct
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple, Union
import u2r_unity_yaml

COMMON_TOOLS_DIR = Path(__file__).resolve().parent
if str(COMMON_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(COMMON_TOOLS_DIR))

try:
    import unity_scene_helper
except ImportError:
    unity_scene_helper = None

try:
    import vrc2gtav_i18n as project_i18n
except ImportError:
    project_i18n = None

try:
    import vrc2gtav_paths as project_paths
except ImportError:
    project_paths = None

try:
    import error_handler_helper as err_helper
except ImportError:
    err_helper = None

_FBX_BLENDSHAPE_CACHE: Dict[Tuple[str, int], Dict[str, List[str]]] = {}

MA_SHAPE_CHANGER_GUID = "2db441f589c3407bb6fb5f02ff8ab541"


_ARRAY_ELEMENT_SIZES: Dict[str, int] = {
    "f": 4,
    "d": 8,
    "l": 8,
    "i": 4,
    "b": 1,
}

_SKIP_SCAN_DIR_NAMES = frozenset(
    {
        ".git",
        "__pycache__",
        "library",
        "temp",
        "obj",
        "logs",
        "builds",
        "usersettings",
        ".vs",
    }
)


def _translate_msg(key_name: str, fallback_text: str, **format_kwargs: Any) -> str:
    """Translate message through project_i18n when available."""
    if project_i18n is not None and key_name in getattr(project_i18n, "MESSAGES", {}):
        return project_i18n.translate(key_name, **format_kwargs)
    return fallback_text.format(**format_kwargs) if format_kwargs else fallback_text


def _decode_unity_scalar(raw_text: str) -> str:
    """Decode YAML scalar text and Unity \\uXXXX escape sequences safely."""
    stripped = raw_text.strip()
    if stripped.startswith('"') and stripped.endswith('"') and len(stripped) >= 2:
        try:
            decoded_json = json.loads(stripped)
            if isinstance(decoded_json, str):
                return decoded_json
        except Exception:
            stripped = stripped[1:-1]
    elif stripped.startswith("'") and stripped.endswith("'") and len(stripped) >= 2:
        stripped = stripped[1:-1]

    if "\\u" in stripped or "\\U" in stripped:
        try:
            return codecs.decode(stripped, "unicode_escape")
        except Exception:
            return stripped
    return stripped


def _strip_object_suffix(object_name: str) -> str:
    """Strip Blender numeric duplicate suffix like `.001` when matching mesh names."""
    return re.sub(r"\.\d{3}$", "", object_name)


def _format_weight_value(weight_val: float) -> str:
    """Format normalized blendshape weight cleanly without float noise."""
    rounded = round(float(weight_val), 6)
    if abs(rounded) < 1e-6:
        return "0.0"
    formatted = f"{rounded:.6f}".rstrip("0").rstrip(".")
    if "." not in formatted:
        formatted += ".0"
    return formatted


def _read_binary_fbx_objects_and_connections(
    resolved_path: Path,
    with_object_children: bool = False,
) -> Optional[Tuple[List[Tuple[str, List[Any], List[Any]]], List[Tuple[str, List[Any], List[Any]]]]]:
    """Read raw top-level `(object_nodes, connection_nodes)` from a binary FBX (object child nodes like Properties70 on request)."""
    try:
        fbx_bytes = resolved_path.read_bytes()
    except OSError:
        return None
    if len(fbx_bytes) < 27 or not fbx_bytes.startswith(b"Kaydara FBX Binary"):
        return None
    try:
        fbx_version = struct.unpack_from("<I", fbx_bytes, 23)[0]
    except struct.error:
        return None
    is_64bit = fbx_version >= 7500
    header_fmt = "<QQQB" if is_64bit else "<IIIB"
    header_size = 25 if is_64bit else 13
    total_len = len(fbx_bytes)

    def read_property_fast(cursor_pos: int) -> Tuple[Any, int]:
        type_code = chr(fbx_bytes[cursor_pos])
        cursor_pos += 1
        if type_code == "Y":
            return struct.unpack_from("<h", fbx_bytes, cursor_pos)[0], cursor_pos + 2
        if type_code == "C":
            return bool(fbx_bytes[cursor_pos]), cursor_pos + 1
        if type_code == "I":
            return struct.unpack_from("<i", fbx_bytes, cursor_pos)[0], cursor_pos + 4
        if type_code == "F":
            return struct.unpack_from("<f", fbx_bytes, cursor_pos)[0], cursor_pos + 4
        if type_code == "D":
            return struct.unpack_from("<d", fbx_bytes, cursor_pos)[0], cursor_pos + 8
        if type_code == "L":
            return struct.unpack_from("<q", fbx_bytes, cursor_pos)[0], cursor_pos + 8
        if type_code in ("S", "R"):
            byte_len = struct.unpack_from("<I", fbx_bytes, cursor_pos)[0]
            cursor_pos += 4
            if type_code == "S":
                raw_slice = fbx_bytes[cursor_pos : cursor_pos + byte_len]
                return raw_slice.decode("utf-8", errors="replace"), cursor_pos + byte_len
            return b"", cursor_pos + byte_len
        if type_code in _ARRAY_ELEMENT_SIZES:
            array_len, encoding_flag, compressed_len = struct.unpack_from(
                "<III", fbx_bytes, cursor_pos
            )
            cursor_pos += 12
            if encoding_flag == 1:
                return None, cursor_pos + compressed_len
            return None, cursor_pos + (array_len * _ARRAY_ELEMENT_SIZES[type_code])
        raise ValueError(f"Unsupported FBX property type: {type_code}")

    def parse_node_block(
        start_pos: int, end_pos: int, recurse_children: bool = True
    ) -> List[Tuple[str, List[Any], List[Any]]]:
        node_list: List[Tuple[str, List[Any], List[Any]]] = []
        cursor_pos = start_pos
        while cursor_pos + header_size <= end_pos:
            end_offset, prop_count, prop_byte_len, name_len = struct.unpack_from(
                header_fmt, fbx_bytes, cursor_pos
            )
            cursor_pos += header_size
            if end_offset == 0:
                break
            node_name = fbx_bytes[cursor_pos : cursor_pos + name_len].decode(
                "utf-8", errors="replace"
            )
            cursor_pos += name_len
            prop_end = cursor_pos + prop_byte_len
            prop_values: List[Any] = []
            while cursor_pos < prop_end and len(prop_values) < prop_count:
                parsed_val, cursor_pos = read_property_fast(cursor_pos)
                prop_values.append(parsed_val)
            cursor_pos = prop_end
            child_nodes: List[Any] = []
            if recurse_children and cursor_pos + header_size <= end_offset:
                child_nodes = parse_node_block(cursor_pos, end_offset, recurse_children=True)
            cursor_pos = end_offset
            node_list.append((node_name, prop_values, child_nodes))
        return node_list

    top_cursor = 27
    object_nodes: List[Tuple[str, List[Any], List[Any]]] = []
    connection_nodes: List[Tuple[str, List[Any], List[Any]]] = []
    try:
        while top_cursor + header_size <= total_len:
            end_offset, prop_count, prop_byte_len, name_len = struct.unpack_from(
                header_fmt, fbx_bytes, top_cursor
            )
            top_cursor += header_size
            if end_offset == 0 or end_offset > total_len or end_offset < top_cursor:
                break
            section_name = fbx_bytes[top_cursor : top_cursor + name_len].decode(
                "utf-8", errors="replace"
            )
            child_start = top_cursor + name_len + prop_byte_len
            if section_name == "Objects" and child_start + header_size <= end_offset:
                object_nodes = parse_node_block(child_start, end_offset, recurse_children=with_object_children)
            elif section_name == "Connections" and child_start + header_size <= end_offset:
                connection_nodes = parse_node_block(
                    child_start, end_offset, recurse_children=False
                )
            top_cursor = end_offset
    except (struct.error, ValueError):
        return None
    return object_nodes, connection_nodes


def extract_fbx_model_meshes_and_materials(
    fbx_path: Union[str, Path],
) -> Dict[str, List[str]]:
    """Return ordered `{mesh_node_name: [fbx_material_slot_names]}` for Mesh nodes in a binary FBX."""
    resolved_path = Path(fbx_path)
    if not resolved_path.is_file():
        return {}
    parsed = _read_binary_fbx_objects_and_connections(resolved_path)
    if parsed is None:
        return {}
    object_nodes, connection_nodes = parsed
    mesh_models: Dict[int, str] = {}
    materials_by_id: Dict[int, str] = {}
    for node_name, prop_values, _child in object_nodes:
        if len(prop_values) < 2 or not isinstance(prop_values[0], int) or isinstance(prop_values[0], bool):
            continue
        node_id = int(prop_values[0])
        raw_name = str(prop_values[1]).split("\x00\x01")[0]
        if node_name == "Model" and len(prop_values) >= 3 and prop_values[2] == "Mesh":
            mesh_models[node_id] = raw_name
        elif node_name == "Material":
            materials_by_id[node_id] = raw_name
    parent_to_children: Dict[int, List[int]] = {}
    for node_name, prop_values, _child in connection_nodes:
        if (
            node_name == "C"
            and len(prop_values) >= 3
            and prop_values[0] == "OO"
            and isinstance(prop_values[1], int)
            and isinstance(prop_values[2], int)
        ):
            parent_to_children.setdefault(int(prop_values[2]), []).append(int(prop_values[1]))
    mesh_to_mats: Dict[str, List[str]] = {}
    for model_id, mesh_name in mesh_models.items():
        if not mesh_name:
            continue
        ordered_mats = [
            materials_by_id[child_id]
            for child_id in parent_to_children.get(model_id, ())
            if child_id in materials_by_id
        ]
        mesh_to_mats[mesh_name] = ordered_mats
    return mesh_to_mats


def _read_fbx_meta_external_materials(fbx_path: Path) -> Dict[str, str]:
    """Parse `externalObjects` UnityEngine:Material mappings from `.fbx.meta`."""
    meta_path = Path(str(fbx_path) + ".meta")
    if not meta_path.is_file():
        return {}
    try:
        raw_text = u2r_unity_yaml.read_unity_text(meta_path)
    except OSError:
        return {}
    ext_map: Dict[str, str] = {}
    for ext_match in re.finditer(
        r"type:\s*UnityEngine:Material[^\n]*\r?\n(?:[ \t]+[^\n]*\r?\n)*?"
        r"[ \t]*name:[ \t]*([^\r\n]+)\r?\n"
        r"[ \t]*second:\s*\{[^\}]*guid:\s*([0-9a-fA-F]{32})",
        raw_text,
    ):
        slot_name = _decode_unity_scalar(ext_match.group(1))
        mat_guid = ext_match.group(2).strip().lower()
        if slot_name and mat_guid:
            ext_map[slot_name] = mat_guid
    return ext_map


def _hashed_renderer_meshes(fbx_path: Path, mesh_to_slots: Dict[str, List[str]]) -> Dict[str, str]:
    """`{fileID: mesh name}` from Unity's XXH64 fileIDs of the renderer and GameObject of each mesh node."""
    import unity_fbx_fileid_layer

    try:
        node_paths = list(unity_fbx_fileid_layer.fbx_node_paths_by_model_id(Path(fbx_path)).values())
    except (OSError, ValueError):
        return {}
    fid_map: Dict[str, str] = {}
    for node_path in node_paths:
        leaf_name = node_path.rsplit("/", 1)[-1]
        if leaf_name in mesh_to_slots:
            for comp_type in ("SkinnedMeshRenderer", "MeshRenderer", "GameObject"):
                fid_map.setdefault(unity_fbx_fileid_layer.unity_model_file_id(comp_type, node_path), leaf_name)
    return fid_map


def collect_model_prefab_instance_payload(
    fbx_path: Path,
    pool_mods: Sequence[Dict[str, Any]],
    doc_path: Path,
    resolve_guids_callback: Any,
    resolve_mats_callback: Any,
) -> Dict[str, Any]:
    """Extract active/disabled meshes and overridden `.mat` lists for an `.fbx` Model PrefabInstance."""
    mesh_to_slots = extract_fbx_model_meshes_and_materials(fbx_path)
    ext_mats = _read_fbx_meta_external_materials(fbx_path)
    pair_ref_obj: Dict[str, str] = {}
    pair_ref_path: Dict[str, str] = {}
    ref_fid_to_mesh: Dict[str, str] = {}
    inactive_fids: Set[str] = set()
    editor_only_fids: Set[str] = set()
    removed_fids: Set[str] = set()
    transform_scales: Dict[str, float] = {}
    override_mat_guids: List[str] = []
    seen_ovr: Set[str] = set()
    rend_mat_slots: Dict[str, Dict[int, str]] = {}
    fbx_meta_path = Path(str(fbx_path) + ".meta")
    fbx_guid_match = re.search(r"^guid:\s*([0-9a-fA-F]{32})", fbx_meta_path.read_text(encoding="utf-8", errors="ignore"), re.MULTILINE) if fbx_meta_path.is_file() else None
    fbx_guid = fbx_guid_match.group(1).lower() if fbx_guid_match else ""
    for mod_item in pool_mods or ():
        tgt_fid = str(mod_item.get("target_fid", "") or "")
        prop_name = str(mod_item.get("property", "") or "")
        val_str = str(mod_item.get("value", "") or "").strip()
        ref_fid = str(mod_item.get("ref_fid", "") or "")
        ref_guid = str(mod_item.get("ref_guid", "") or "").lower()
        pair_prefix = f"{tgt_fid}::{prop_name.rsplit('.', 1)[0]}" if "." in prop_name else tgt_fid
        if prop_name.endswith(".referencePath") and val_str:
            tail_mesh = val_str.rsplit("/", 1)[-1].strip()
            if tail_mesh:
                pair_ref_path[pair_prefix] = tail_mesh
                if tgt_fid:
                    ref_fid_to_mesh.setdefault(tgt_fid, tail_mesh)
        elif prop_name.endswith(".targetObject") and ref_fid:
            pair_ref_obj[pair_prefix] = ref_fid
        elif prop_name.startswith("m_Materials.Array.data[") and ref_guid:
            slot_match = re.match(r"m_Materials\.Array\.data\[(\d+)\]$", prop_name)
            mod_guid = str(mod_item.get("target_guid", "") or "").lower()
            if slot_match and tgt_fid and (not fbx_guid or not mod_guid or mod_guid == fbx_guid):
                rend_mat_slots.setdefault(tgt_fid, {})[int(slot_match.group(1))] = ref_guid
            if ref_guid not in seen_ovr:
                seen_ovr.add(ref_guid)
                override_mat_guids.append(ref_guid)
        elif prop_name == "m_IsActive" and tgt_fid:
            # pool order is source first, outer prefab / scene last: the last value wins (scene re-shows a sock the prefab hid)
            if val_str == "0":
                inactive_fids.add(tgt_fid)
            elif tgt_fid not in editor_only_fids:
                inactive_fids.discard(tgt_fid)
        elif prop_name == "m_TagString" and val_str == "EditorOnly" and tgt_fid:
            editor_only_fids.add(tgt_fid)
            inactive_fids.add(tgt_fid)
        elif prop_name == "m_RemovedGameObject" and tgt_fid:
            removed_fids.add(tgt_fid)  # deleted from the instance: hides that mesh, never the whole FBX (bones are removed too)
        elif prop_name == "m_LocalScale.x" and tgt_fid:
            try:
                transform_scales[tgt_fid] = abs(float(val_str))
            except ValueError:
                pass

    for pair_key, tail_mesh in pair_ref_path.items():
        target_obj_fid = pair_ref_obj.get(pair_key, "")
        if target_obj_fid:
            ref_fid_to_mesh[target_obj_fid] = tail_mesh
    meta_path = Path(str(fbx_path) + ".meta")
    if meta_path.is_file():
        try:
            meta_raw = u2r_unity_yaml.read_unity_text(meta_path)
            rec_match = re.search(r"fileIDToRecycleName:(.*?)(?=^\s{2}[A-Za-z_]|^\S|\Z)", meta_raw, re.DOTALL | re.MULTILINE)
            if rec_match:
                for fid_str, obj_name in re.findall(r"(-?\d+):\s*([^\r\n]+)", rec_match.group(1)):
                    clean_name = obj_name.split("/")[-1].strip().strip("\"'")
                    if clean_name:
                        ref_fid_to_mesh.setdefault(fid_str, clean_name)
        except OSError:
            pass
    # name-table-less FBX: an outer prefab or scene toggling a mesh object (Crash on you coat hidden by the scene) names it by hash
    hashed_meshes = _hashed_renderer_meshes(fbx_path, mesh_to_slots)
    for fid_str, mesh_label in hashed_meshes.items():
        ref_fid_to_mesh.setdefault(fid_str, mesh_label)
    disabled_meshes: List[str] = []
    unresolved_inactive = [fid_val for fid_val in inactive_fids if fid_val not in ref_fid_to_mesh]
    zero_scale_count = sum(1 for scale_val in transform_scales.values() if scale_val <= 1e-4)
    nonzero_scale_count = sum(1 for scale_val in transform_scales.values() if scale_val > 1e-4)
    all_disabled = bool(
        mesh_to_slots
        and (
            len(unresolved_inactive) >= len(mesh_to_slots)
            or (zero_scale_count >= 2 and zero_scale_count >= nonzero_scale_count)
        )
    )
    if all_disabled:
        return {
            "mesh_names": [],
            "disabled_meshes": list(mesh_to_slots.keys()),
            "mesh_materials": {},
            "mat_guids": [],
        }
    for fid_val in inactive_fids | removed_fids:
        mesh_label = ref_fid_to_mesh.get(fid_val, "")
        if mesh_label and mesh_label not in disabled_meshes:
            disabled_meshes.append(mesh_label)
    disabled_low = {name.lower() for name in disabled_meshes}

    all_mat_guids = set(ext_mats.values()) | set(override_mat_guids)
    resolved_guids = resolve_guids_callback(all_mat_guids, doc_path) if all_mat_guids else {}
    effective_slot_guid: Dict[str, str] = dict(ext_mats)
    for slot_name, default_guid in ext_mats.items():
        def_path = resolved_guids.get(default_guid)
        if def_path is None:
            continue
        def_parent = str(def_path.parent).replace("\\", "/").lower()
        for ovr_guid in override_mat_guids:
            ovr_path = resolved_guids.get(ovr_guid)
            if ovr_path is not None and str(ovr_path.parent).replace("\\", "/").lower() == def_parent:
                effective_slot_guid[slot_name] = ovr_guid
    # FBX with embedded materials (no externalObjects, e.g. outfits refitted by MochiFitter or retargeting tools): the
    # scene's m_Materials overrides are the only source, matched to the FBX slots by name, exact first, then without a
    # duplicate suffix ("Fur_2", "Fur.001", "Fur (1)" -> Fur.mat)
    ovr_by_stem: Dict[str, str] = {}
    for ovr_guid in override_mat_guids:
        ovr_path = resolved_guids.get(ovr_guid)
        if ovr_path is not None:
            ovr_by_stem.setdefault(ovr_path.stem.strip().lower(), ovr_guid)
    for slot_list in mesh_to_slots.values():
        for slot_name in slot_list:
            exact_key = str(slot_name).strip().lower()
            stem_key = re.sub(r"(?:[._ ]\d+|\s*\(\d+\))$", "", exact_key).strip()
            match_key = exact_key if exact_key in ovr_by_stem else stem_key
            if slot_name not in effective_slot_guid and match_key in ovr_by_stem:
                effective_slot_guid[slot_name] = ovr_by_stem[match_key]
    # Colour-variant packs (Mat/Beige/Boots.mat -> Mat/Black/Boots.mat): an override named like the slot's default material wins
    for slot_name, default_guid in ext_mats.items():
        def_path = resolved_guids.get(default_guid)
        variant_key = def_path.stem.strip().lower() if def_path is not None else ""
        if effective_slot_guid.get(slot_name) == default_guid and variant_key in ovr_by_stem:
            effective_slot_guid[slot_name] = ovr_by_stem[variant_key]

    slot_mat_dicts: Dict[str, List[Dict[str, Any]]] = {}
    active_mat_guids: Set[str] = set()
    for slot_name, chosen_guid in effective_slot_guid.items():
        parsed_list = resolve_mats_callback([chosen_guid], doc_path, resolved_guids)
        if parsed_list:
            slot_mat_dicts[slot_name] = parsed_list
            active_mat_guids.add(chosen_guid)

    # A renderer's full m_Materials override list is exactly what Unity draws, in submesh (first polygon) order, which is not
    # the FBX link order. Embedded-material FBX (MochiFitter, retargeting, native "For <avatar>" outfits) only have these, so
    # each renderer is matched to the FBX mesh with as many slots and compatible names ("UV Boots" / "Low Poly C" / "jewels"
    # -> Boots.mat / Low Poly Chain.mat / Jewel.mat), exact names first
    def _slot_key(raw_name: str) -> str:
        return re.sub(r"(?:[._ ]\d+|\s*\(\d+\))$", "", str(raw_name).strip().lower()).strip()

    def _keys_compatible(left_key: str, right_key: str) -> bool:
        return left_key == right_key or (min(len(left_key), len(right_key)) >= 3 and (left_key in right_key or right_key in left_key))

    unity_mesh_guids: Dict[str, List[str]] = {}
    full_lists = {rend_fid: [guid_val for _idx, guid_val in sorted(rend_slots.items())] for rend_fid, rend_slots in rend_mat_slots.items()
                  if rend_slots and sorted(rend_slots) == list(range(len(rend_slots)))}
    # The renderer's fileID is Unity's hash of its FBX node path, so it names its mesh even when no material name matches
    # (Crash on you: slots "Material" / "Cube_018" drawn with ブラウン.mat / ボタンichicoro.mat)
    for rend_fid, mesh_name in hashed_meshes.items():
        # a mesh whose FBX material layer came back empty (socks, laces) takes the renderer's list as it is
        if rend_fid in full_lists and mesh_name not in unity_mesh_guids and len(mesh_to_slots[mesh_name]) in (0, len(full_lists[rend_fid])):
            unity_mesh_guids[mesh_name] = full_lists.pop(rend_fid)
    for rend_guids in full_lists.values():
        rend_keys = [resolved_guids[guid_val].stem.strip().lower() if guid_val in resolved_guids else "" for guid_val in rend_guids]
        best_mesh, best_score = "", 0
        for mesh_name, slot_names in mesh_to_slots.items():
            if mesh_name in unity_mesh_guids or len(slot_names) != len(rend_keys):
                continue
            free_keys = [_slot_key(slot_item) for slot_item in slot_names]
            loose_keys: List[str] = []
            mesh_score = 0
            for rend_key in rend_keys:
                if rend_key in free_keys:
                    free_keys.remove(rend_key)
                    mesh_score += 1
                else:
                    loose_keys.append(rend_key)
            for rend_key in loose_keys:
                hit_idx = next((idx for idx, key in enumerate(free_keys) if _keys_compatible(key, rend_key)), -1)
                if hit_idx >= 0:
                    free_keys.pop(hit_idx)
                    mesh_score += 1
            if mesh_score > best_score:
                best_mesh, best_score = mesh_name, mesh_score
        if best_mesh and best_score >= max(1, len(rend_keys) - 1):
            unity_mesh_guids[best_mesh] = rend_guids

    active_meshes: List[str] = []
    mesh_materials: Dict[str, List[Dict[str, Any]]] = {}
    for mesh_name, slot_names in mesh_to_slots.items():
        if mesh_name.lower() in disabled_low:
            continue
        active_meshes.append(mesh_name)
        per_mesh_mats: List[Dict[str, Any]] = []
        scene_lists = [resolve_mats_callback([guid_val], doc_path, resolved_guids) for guid_val in unity_mesh_guids.get(mesh_name, ())]
        if scene_lists and all(scene_lists):
            for guid_val, parsed_list in zip(unity_mesh_guids[mesh_name], scene_lists):
                per_mesh_mats.extend(parsed_list)
                active_mat_guids.add(guid_val)
        else:
            for slot_item in slot_names:
                if slot_item in slot_mat_dicts:
                    per_mesh_mats.extend(slot_mat_dicts[slot_item])
        if per_mesh_mats:
            mesh_materials[mesh_name] = per_mesh_mats

    return {
        "mesh_names": active_meshes,
        "disabled_meshes": disabled_meshes,
        "mesh_materials": mesh_materials,
        "mat_guids": sorted(active_mat_guids),
    }


def register_model_prefab_instance_in_plan(
    model_path: Path,
    visit_tag: str,
    model_payload: Dict[str, Any],
    host_matrix_rows: Any,
    is_outfit_model: bool,
    register_fbx_callback: Any,
    plan_state: Dict[str, Any],
    attach_parent_bone: str = "",
    bone_delta_rows: Optional[Dict[str, Any]] = None,
    mesh_toggles: Optional[Dict[str, Any]] = None,
) -> None:
    """Record an `.fbx`/`.dae`/`.obj` Model `PrefabInstance` into modular avatar plan collections (own root bones hang from `attach_parent_bone`)."""
    model_meshes = list(model_payload.get("mesh_names", ()))
    if not model_meshes:
        return
    register_fbx_callback(model_path, is_outfit=is_outfit_model)
    active_meshes = plan_state["active_meshes"]
    for mesh_item in model_meshes:
        if mesh_item and mesh_item not in active_meshes:
            active_meshes.append(mesh_item)
    if model_meshes:
        fbx_bucket = plan_state["active_meshes_by_fbx"].setdefault(str(model_path), [])
        fbx_bucket.extend(mesh_item for mesh_item in model_meshes if mesh_item not in fbx_bucket)
    model_mats = dict(model_payload.get("mesh_materials", {}))
    plan_state["mesh_materials"].update(model_mats)
    plan_state["active_mat_guids_set"].update(model_payload.get("mat_guids", ()))
    plan_state["explicit_disabled"].update(model_payload.get("disabled_meshes", ()))
    plan_state["fbx_instances"].append(
        {
            "instance_id": f"{model_path.stem}_{visit_tag}",
            "fbx_path": str(model_path),
            "mesh_names": model_meshes,
            "mesh_materials": model_mats,
            "attach_parent_bone": attach_parent_bone,
            "is_skinned": True,
            "host_matrix_rows": host_matrix_rows,
            "bone_matrices": {},
            "bone_delta_rows": dict(bone_delta_rows or {}),
            **({"mesh_toggles": dict(mesh_toggles)} if mesh_toggles else {}),
        }
    )
    for attach_item in plan_state["attach_items"]:
        owner_tag = attach_item.get("_owner_tag", "")
        if owner_tag and visit_tag.startswith(owner_tag):
            if str(model_path) not in attach_item["fbx_paths"]:
                attach_item["fbx_paths"].append(str(model_path))
            attach_item["mesh_names"].extend(
                mesh_item for mesh_item in model_meshes if mesh_item not in attach_item["mesh_names"]
            )


def extract_fbx_blendshape_names(fbx_path: Union[str, Path]) -> Dict[str, List[str]]:
    """
    Read ordered BlendShapeChannel names per Model mesh directly from a binary FBX.

    Skips decompressing heavy geometry vertex arrays so large character FBXs parse
    in milliseconds in pure Python. Returns `{model_name: [shape_0, shape_1, ...]}`.
    """
    resolved_path = Path(fbx_path)
    if not resolved_path.is_file():
        return {}

    try:
        mtime_ns = resolved_path.stat().st_mtime_ns
        cache_key = (str(resolved_path.resolve()), mtime_ns)
    except OSError:
        cache_key = (str(resolved_path), -1)

    if cache_key[1] >= 0 and cache_key in _FBX_BLENDSHAPE_CACHE:
        return {
            mesh_key: list(shape_list)
            for mesh_key, shape_list in _FBX_BLENDSHAPE_CACHE[cache_key].items()
        }

    parsed_fbx = _read_binary_fbx_objects_and_connections(resolved_path)
    if parsed_fbx is None:
        return {}
    object_nodes, connection_nodes = parsed_fbx

    models_by_id: Dict[int, str] = {}
    geometry_ids: Set[int] = set()
    deformers_by_id: Dict[int, Tuple[str, str]] = {}

    for node_name, prop_values, _ in object_nodes:
        if (
            node_name == "Model"
            and len(prop_values) >= 3
            and isinstance(prop_values[0], int)
            and not isinstance(prop_values[0], bool)
        ):
            raw_model_name = str(prop_values[1]).split("\x00\x01")[0]
            models_by_id[int(prop_values[0])] = raw_model_name
        elif (
            node_name == "Geometry"
            and len(prop_values) >= 3
            and prop_values[2] == "Mesh"
            and isinstance(prop_values[0], int)
            and not isinstance(prop_values[0], bool)
        ):
            geometry_ids.add(int(prop_values[0]))
        elif (
            node_name == "Deformer"
            and len(prop_values) >= 3
            and isinstance(prop_values[0], int)
            and not isinstance(prop_values[0], bool)
        ):
            raw_deformer_name = str(prop_values[1]).split("\x00\x01")[0]
            deformers_by_id[int(prop_values[0])] = (str(prop_values[2]), raw_deformer_name)

    parent_to_children: Dict[int, List[int]] = {}
    for node_name, prop_values, _ in connection_nodes:
        if (
            node_name == "C"
            and len(prop_values) >= 3
            and prop_values[0] == "OO"
            and isinstance(prop_values[1], int)
            and isinstance(prop_values[2], int)
        ):
            child_id = int(prop_values[1])
            parent_id = int(prop_values[2])
            parent_to_children.setdefault(parent_id, []).append(child_id)

    shapes_by_model: Dict[str, List[str]] = {}
    for model_id, model_name in models_by_id.items():
        ordered_shapes: List[str] = []
        for geo_id in parent_to_children.get(model_id, []):
            if geo_id not in geometry_ids:
                continue
            for deformer_id in parent_to_children.get(geo_id, []):
                deformer_entry = deformers_by_id.get(deformer_id)
                if not deformer_entry or deformer_entry[0] != "BlendShape":
                    continue
                for channel_id in parent_to_children.get(deformer_id, []):
                    channel_entry = deformers_by_id.get(channel_id)
                    if channel_entry and channel_entry[0] == "BlendShapeChannel":
                        ordered_shapes.append(channel_entry[1])
        if ordered_shapes:
            shapes_by_model[model_name] = ordered_shapes

    if cache_key[1] >= 0:
        _FBX_BLENDSHAPE_CACHE[cache_key] = {
            mesh_key: list(shape_list) for mesh_key, shape_list in shapes_by_model.items()
        }
    return shapes_by_model


def build_fbx_blendshape_lookup(
    fbx_paths: Sequence[Union[str, Path]]
) -> Dict[str, List[str]]:
    """Combine ordered FBX shape key lists across multiple FBX paths."""
    combined_lookup: Dict[str, List[str]] = {}
    seen_paths: Set[str] = set()
    for raw_fbx_path in fbx_paths:
        if not raw_fbx_path:
            continue
        candidate_path = Path(raw_fbx_path)
        norm_key = str(candidate_path)
        if norm_key in seen_paths or not candidate_path.is_file():
            continue
        seen_paths.add(norm_key)
        per_model_shapes = extract_fbx_blendshape_names(candidate_path)
        for model_name, shape_list in per_model_shapes.items():
            combined_lookup[model_name] = shape_list
            base_model_name = _strip_object_suffix(model_name)
            if base_model_name and base_model_name not in combined_lookup:
                combined_lookup[base_model_name] = shape_list
    return combined_lookup


def build_fbx_blendshape_candidates(
    fbx_paths: Sequence[Union[str, Path]]
) -> Dict[str, List[List[str]]]:
    """Every ordered shape key list per mesh name, in FBX order (several FBX files may share a mesh name like Body)."""
    candidate_lookup: Dict[str, List[List[str]]] = {}
    seen_paths: Set[str] = set()
    for raw_fbx_path in fbx_paths:
        if not raw_fbx_path or str(Path(raw_fbx_path)) in seen_paths or not Path(raw_fbx_path).is_file():
            continue
        seen_paths.add(str(Path(raw_fbx_path)))
        for model_name, shape_list in extract_fbx_blendshape_names(Path(raw_fbx_path)).items():
            for lookup_name in {model_name, _strip_object_suffix(model_name)} - {""}:
                candidate_lookup.setdefault(lookup_name, []).append(list(shape_list))
    return candidate_lookup


def pick_fbx_shape_list(
    candidate_lists: Sequence[List[str]], slot_count: Optional[int], used_slots: Sequence[int]
) -> List[str]:
    """Shape list whose length matches the renderer's blendshape slot count (Unity keeps one weight per FBX shape).

    Falls back to the first list long enough for every used slot, then to the first list. Picking by mesh name
    alone let an unrelated FBX with its own `Body` mesh rename the face shapes (eye_round read as eyelid_tare1_L).
    """
    if slot_count:
        for shape_list in candidate_lists:
            if len(shape_list) == slot_count:
                return shape_list
    needed_len = max(used_slots, default=-1) + 1
    for shape_list in candidate_lists:
        if len(shape_list) >= needed_len:
            return shape_list
    return candidate_lists[0] if candidate_lists else []


def collect_fbx_blendshapes(
    fbx_paths: Sequence[Union[str, Path]],
    allowed_meshes: Optional[Sequence[str]] = None,
    excluded_meshes: Sequence[str] = (),
) -> Dict[str, List[str]]:
    """Collect ordered FBX blendshape channel lists per canonical mesh name."""
    allowed_set = set(allowed_meshes) if allowed_meshes is not None else None
    excluded_set = set(excluded_meshes)
    collected_shapes: Dict[str, List[str]] = {}
    seen_paths: Set[str] = set()

    for raw_fbx_path in fbx_paths:
        if not raw_fbx_path:
            continue
        candidate_path = Path(raw_fbx_path)
        norm_key = str(candidate_path)
        if norm_key in seen_paths or not candidate_path.is_file():
            continue
        seen_paths.add(norm_key)
        per_model_shapes = extract_fbx_blendshape_names(candidate_path)
        for mesh_name, shape_list in per_model_shapes.items():
            if allowed_set is not None and mesh_name not in allowed_set:
                continue
            if mesh_name in excluded_set:
                continue
            collected_shapes[mesh_name] = list(shape_list)

    return collected_shapes


def merge_missing_fbx_blendshapes(
    mesh_weights: Dict[str, Dict[str, float]],
    fbx_paths: Sequence[Union[str, Path]],
    default_weight: float = 0.0,
    allowed_meshes: Optional[Sequence[str]] = None,
    excluded_meshes: Sequence[str] = (),
) -> Dict[str, Dict[str, float]]:
    """
    Fill any FBX blendshape channels missing from `mesh_weights` with
    `default_weight` (0.0) without modifying or resetting existing entries.
    """
    fbx_channels = collect_fbx_blendshapes(
        fbx_paths,
        allowed_meshes=allowed_meshes,
        excluded_meshes=excluded_meshes,
    )
    if not fbx_channels:
        return {
            mesh_name: dict(shape_map)
            for mesh_name, shape_map in mesh_weights.items()
        }

    merged_weights: Dict[str, Dict[str, float]] = {}
    handled_meshes: Set[str] = set()

    for mesh_name, channel_names in fbx_channels.items():
        existing_map = mesh_weights.get(mesh_name)
        if existing_map is None:
            stripped_name = _strip_object_suffix(mesh_name)
            if stripped_name in mesh_weights:
                existing_map = mesh_weights[stripped_name]
                handled_meshes.add(stripped_name)
        else:
            handled_meshes.add(mesh_name)
        existing_map = existing_map or {}

        ordered_mesh_map: Dict[str, float] = {}
        for channel_name in channel_names:
            if channel_name in existing_map:
                ordered_mesh_map[channel_name] = float(existing_map[channel_name])
            else:
                ordered_mesh_map[channel_name] = float(default_weight)

        for extra_key, extra_val in existing_map.items():
            if extra_key not in ordered_mesh_map:
                ordered_mesh_map[extra_key] = float(extra_val)

        merged_weights[mesh_name] = ordered_mesh_map

    for mesh_name, shape_map in mesh_weights.items():
        if mesh_name not in handled_meshes and mesh_name not in merged_weights:
            merged_weights[mesh_name] = dict(shape_map)

    return merged_weights


def load_unity_anim_blendshapes(
    anim_path: Union[str, Path], include_zero: bool = True
) -> Dict[str, float]:
    """
    Extract normalized (`0.0..1.0`) blendshape weights from a Unity `.anim` file.

    Returns `{shape_name: weight}` preserving curve order from the animation asset.
    """
    resolved_path = Path(anim_path) if anim_path else None
    if not resolved_path or not resolved_path.is_file():
        return {}

    raw_text = u2r_unity_yaml.read_unity_text(resolved_path, "replace").replace("\r\n", "\n")
    curve_blocks = re.split(r"(?m)^  - serializedVersion:\s*\d+", raw_text)
    shapes_map: Dict[str, float] = {}

    for curve_block in curve_blocks[1:]:
        val_match = re.search(r"value:\s*([-+\d.eE]+)", curve_block)
        attr_match = re.search(r"attribute:\s*([^\n]+)", curve_block)
        if not (val_match and attr_match):
            continue

        raw_attribute = _decode_unity_scalar(attr_match.group(1))
        if not raw_attribute.lower().startswith("blendshape."):
            continue
        shape_name = raw_attribute[len("blendShape.") :].strip()
        if not shape_name:
            continue

        raw_val = float(val_match.group(1))
        normalized_val = raw_val / 100.0
        if abs(raw_val) > 1e-4:
            shapes_map[shape_name] = normalized_val
        elif include_zero:
            shapes_map[shape_name] = 0.0

    return shapes_map


def save_blendshapes_cfg(
    cfg_path: Union[str, Path],
    mesh_weights: Dict[str, Dict[str, float]],
    metadata: Optional[Dict[str, str]] = None,
    header_comments: Optional[Sequence[str]] = None,
) -> Path:
    """
    Write avatar blendshape presets to a UTF-8 INI `.cfg` file.

    Uses `rsplit("=", 1)` compatible lines so special VRChat shape key characters
    like `======Nail======` or `(T1)highlight_main_x` survive round-trips safely.
    """
    output_path = Path(cfg_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    output_lines: List[str] = []
    if header_comments:
        for comment_line in header_comments:
            stripped = str(comment_line).strip()
            output_lines.append(stripped if stripped.startswith("#") else f"# {stripped}")
    else:
        output_lines.extend(
            [
                "# VRC2GTAV Blendshape Preset Configuration",
                "# Weights use Blender normalized range [0.0 .. 1.0] (Unity 0..100 divided by 100.0).",
                "# Keys may be Shape Key names or index:<0-based-slot>.",
            ]
        )

    if metadata:
        output_lines.append("")
        output_lines.append("[metadata]")
        for meta_key, meta_val in metadata.items():
            if meta_val is None:
                continue
            output_lines.append(f"{meta_key} = {meta_val}")

    for mesh_name, shape_dict in mesh_weights.items():
        if not shape_dict:
            continue
        output_lines.append("")
        output_lines.append(f"[{mesh_name}]")
        for shape_name, weight_val in shape_dict.items():
            output_lines.append(f"{shape_name} = {_format_weight_value(weight_val)}")

    output_path.write_text("\n".join(output_lines) + "\n", encoding="utf-8")
    return output_path


def load_blendshapes_cfg(
    cfg_path: Union[str, Path]
) -> Tuple[Dict[str, Dict[str, float]], Dict[str, str]]:
    """
    Parse a UTF-8 blendshape preset `.cfg` file safely without Python ConfigParser
    colon or multiple-equals delimiter ambiguities.

    Returns `(mesh_weights, metadata)`.
    """
    input_path = Path(cfg_path)
    if not input_path.is_file():
        raise FileNotFoundError(f"Blendshapes config file not found: {input_path}")

    raw_text = input_path.read_text(encoding="utf-8-sig")
    mesh_weights: Dict[str, Dict[str, float]] = {}
    metadata: Dict[str, str] = {}
    current_section: Optional[str] = None

    for line_num, raw_line in enumerate(raw_text.splitlines(), start=1):
        stripped_line = raw_line.strip()
        if not stripped_line or stripped_line.startswith("#") or stripped_line.startswith(";"):
            continue
        if stripped_line.startswith("[") and stripped_line.endswith("]"):
            current_section = stripped_line[1:-1].strip()
            if current_section and current_section.lower() != "metadata":
                mesh_weights.setdefault(current_section, {})
            continue
        if current_section is None or "=" not in stripped_line:
            raise ValueError(
                f"Invalid blendshapes cfg syntax at {input_path}:{line_num}: {raw_line!r}"
            )

        if current_section.lower() == "metadata":
            key_text, val_text = stripped_line.split("=", 1)
            metadata[key_text.strip()] = val_text.strip()
            continue

        key_text, val_text = stripped_line.rsplit("=", 1)
        shape_key = key_text.strip()
        if shape_key.startswith('"') and shape_key.endswith('"') and len(shape_key) >= 2:
            try:
                shape_key = json.loads(shape_key)
            except Exception:
                shape_key = shape_key[1:-1]
        weight_val = float(val_text.strip())
        mesh_weights.setdefault(current_section, {})[shape_key] = weight_val

    return mesh_weights, metadata


def _read_guid_from_meta(meta_path: Path) -> Optional[str]:
    """Read the 32-char hex GUID from the first lines of a Unity `.meta` file."""
    try:
        with meta_path.open("r", encoding="utf-8", errors="ignore") as meta_handle:
            head_chunk = meta_handle.read(300)
    except OSError:
        return None
    guid_match = re.search(r"^\s*guid:\s*([0-9a-fA-F]{32})\b", head_chunk, re.MULTILINE)
    return guid_match.group(1).lower() if guid_match else None


def _build_guid_lookup(
    tiered_roots: Sequence[Tuple[Path, Optional[int], Optional[float]]],
    needed_guids: Set[str],
    prefab_only: bool = True,
    max_dirs_per_root: Optional[int] = 400,
    shared_cache: Optional[Dict[str, Path]] = None,
) -> Dict[str, Path]:
    """
    Resolve Unity asset GUIDs to file paths in priority tiers without stalling
    on giant multi-package Asset trees over network/Windows mounts.
    Caches all scanned .meta GUIDs into shared_cache so nested prefabs resolve cleanly.
    """
    resolved_map: Dict[str, Path] = {}
    remaining = {guid_str.lower() for guid_str in needed_guids if guid_str}
    if shared_cache:
        for req_guid in list(remaining):
            cached_path = shared_cache.get(req_guid)
            if cached_path is not None and cached_path.is_file():
                resolved_map[req_guid] = cached_path
                remaining.discard(req_guid)
    if not remaining:
        return resolved_map

    try:
        import unity_hair_bake_layer as hair_bake_mod

        hair_bake_cache = getattr(hair_bake_mod, "_GUID_CACHE_BY_ROOT", {}) or {}
    except Exception:
        hair_bake_cache = {}

    if hair_bake_cache:
        for root_dir, _max_depth, _time_budget in tiered_roots:
            if not remaining:
                return resolved_map
            if not root_dir or not root_dir.is_dir():
                continue
            try:
                root_resolved_str = str(root_dir.resolve())
            except OSError:
                continue
            cached_tree = hair_bake_cache.get(root_resolved_str)
            if not cached_tree:
                continue
            for req_guid in list(remaining):
                asset_cand = cached_tree.get(req_guid)
                if asset_cand is None:
                    continue
                if prefab_only and not str(asset_cand).lower().endswith(".prefab"):
                    continue
                if asset_cand.is_file():
                    if shared_cache is not None:
                        shared_cache.setdefault(req_guid, asset_cand)
                    resolved_map[req_guid] = asset_cand
                    remaining.discard(req_guid)
        if not remaining:
            return resolved_map

    visited_dirs: Set[str] = set()
    for root_dir, max_depth, time_budget_sec in tiered_roots:
        if not remaining:
            break
        if not root_dir or not root_dir.is_dir():
            continue
        resolved_root = str(root_dir.resolve())
        if resolved_root in visited_dirs:
            continue
        visited_dirs.add(resolved_root)
        root_depth = len(root_dir.resolve().parts)
        scanned_dirs = 0
        tier_start_time = time.monotonic()

        for current_dir, child_dirs, filenames in os.walk(root_dir):
            scanned_dirs += 1
            if max_dirs_per_root is not None and scanned_dirs > max_dirs_per_root:
                child_dirs[:] = []
                continue
            if (
                time_budget_sec is not None
                and scanned_dirs > 1
                and (time.monotonic() - tier_start_time) > time_budget_sec
            ):
                child_dirs[:] = []
                continue
            current_depth = len(Path(current_dir).resolve().parts) - root_depth
            if max_depth is not None and current_depth >= max_depth:
                child_dirs[:] = []
            else:
                child_dirs[:] = [
                    dir_name
                    for dir_name in child_dirs
                    if dir_name.lower() not in _SKIP_SCAN_DIR_NAMES
                ]
            for file_name in filenames:
                if not file_name.endswith(".meta"):
                    continue
                if prefab_only and not file_name.endswith(".prefab.meta"):
                    continue
                meta_file = Path(current_dir) / file_name
                guid_val = _read_guid_from_meta(meta_file)
                if not guid_val:
                    continue
                asset_path = Path(str(meta_file)[:-5])
                if not asset_path.is_file():
                    continue
                if shared_cache is not None:
                    shared_cache.setdefault(guid_val, asset_path)
                if guid_val in remaining:
                    resolved_map[guid_val] = asset_path
                    remaining.discard(guid_val)
                    if not remaining:
                        return resolved_map
    return resolved_map


def _parse_unity_yaml_components(yaml_path: Path) -> Dict[str, Any]:
    """Parse relevant GameObject, Transform, SkinnedMeshRenderer, PrefabInstance, and MA ShapeChanger data."""
    try:
        raw_text = u2r_unity_yaml.read_unity_text(yaml_path, "replace")
    except OSError as exc:
        if err_helper is not None:
            err_helper.get_active_logger_from_env(stage_name="blendshape").warning(
                f"Failed to read Unity YAML {yaml_path}: {exc}"
            )
        return {
            "gameobjects": {},
            "transforms": {},
            "go_to_transform": {},
            "skinned_meshes": {},
            "prefab_instances": {},
            "shape_changers": [],
        }
    yaml_blocks = raw_text.split("\n--- !u!")

    gameobjects: Dict[str, Dict[str, Any]] = {}
    transforms: Dict[str, Dict[str, Any]] = {}
    game_object_to_transform: Dict[str, str] = {}
    skinned_meshes: Dict[str, Dict[str, Any]] = {}
    prefab_instances: Dict[str, Dict[str, Any]] = {}
    shape_changers: List[Dict[str, Any]] = []

    for block_body in yaml_blocks[1:]:
        newline_pos = block_body.find("\n")
        if newline_pos <= 0:
            continue
        header_line = block_body[:newline_pos]
        if " &" not in header_line:
            continue
        class_part, fid_part = header_line.split(" &", 1)
        try:
            class_id = int(class_part.strip())
        except ValueError:
            continue
        file_id = fid_part.split()[0].strip()

        if class_id == 1:
            name_match = re.search(r"^\s*m_Name:\s*(.+)$", block_body, re.MULTILINE)
            active_match = re.search(r"^\s*m_IsActive:\s*(\d+)", block_body, re.MULTILINE)
            obj_name = _decode_unity_scalar(name_match.group(1)) if name_match else ""
            is_active = int(active_match.group(1)) == 1 if active_match else True
            gameobjects[file_id] = {"name": obj_name, "active": is_active}
        elif class_id == 4:
            game_object_match = re.search(r"m_GameObject:\s*\{fileID:\s*(-?\d+)\}", block_body)
            father_match = re.search(r"m_Father:\s*\{fileID:\s*(-?\d+)\}", block_body)
            child_ids: List[str] = []
            if "m_Children:" in block_body:
                children_chunk = block_body.split("m_Children:", 1)[1].split(
                    "m_Father:", 1
                )[0]
                child_ids = re.findall(r"-\s*\{fileID:\s*(-?\d+)\}", children_chunk)
            if game_object_match:
                game_object_id = game_object_match.group(1)
                transforms[file_id] = {
                    "gameobject": game_object_id,
                    "father": father_match.group(1) if father_match else "0",
                    "children": child_ids,
                }
                game_object_to_transform[game_object_id] = file_id
        elif class_id == 137:
            game_object_match = re.search(r"m_GameObject:\s*\{fileID:\s*(-?\d+)\}", block_body)
            enabled_match = re.search(r"^\s*m_Enabled:\s*(\d+)", block_body, re.MULTILINE)
            weights_list: List[float] = []
            if "m_BlendShapeWeights:\n" in block_body:
                weights_chunk = block_body.split("m_BlendShapeWeights:\n", 1)[1]
                for weight_line in weights_chunk.splitlines():
                    stripped_item = weight_line.strip()
                    if stripped_item.startswith("- "):
                        try:
                            weights_list.append(float(stripped_item[2:]) / 100.0)
                        except ValueError:
                            break
                    elif stripped_item and not stripped_item.startswith("#"):
                        break
            mesh_ref_match = re.search(r"^\s*m_Mesh:\s*\{[^}]*guid:\s*([0-9a-fA-F]{32})", block_body, re.MULTILINE)
            if game_object_match:
                skinned_meshes[file_id] = {
                    "gameobject": game_object_match.group(1),
                    "enabled": int(enabled_match.group(1)) == 1 if enabled_match else True,
                    "weights": weights_list,
                    "mesh_guid": mesh_ref_match.group(1).lower() if mesh_ref_match else "",
                }
        elif class_id == 114:
            if MA_SHAPE_CHANGER_GUID in block_body or (
                "m_shapes:" in block_body and "ShapeName:" in block_body
            ):
                game_object_match = re.search(r"m_GameObject:\s*\{fileID:\s*(-?\d+)\}", block_body)
                enabled_match = re.search(r"^\s*m_Enabled:\s*(\d+)", block_body, re.MULTILINE)
                is_enabled = (int(enabled_match.group(1)) != 0) if enabled_match else True
                if is_enabled and game_object_match:
                    shape_items: List[Dict[str, Any]] = []
                    for item_match in re.finditer(
                        r"-\s*Object:[ \t]*\r?\n(?:[ \t]+[^\n]*\n)*?"
                        r"[ \t]*referencePath:[ \t]*([^\r\n]*)\r?\n"
                        r"(?:[ \t]*targetObject:[ \t]*[^\r\n]*\r?\n)?"
                        r"[ \t]*ShapeName:[ \t]*([^\r\n]*)\r?\n"
                        r"[ \t]*ChangeType:[ \t]*(-?\d+)\r?\n"
                        r"[ \t]*Value:[ \t]*([^\r\n]+)",
                        block_body,
                    ):
                        ref_path = _decode_unity_scalar(item_match.group(1))
                        shape_name = _decode_unity_scalar(item_match.group(2))
                        change_type = int(item_match.group(3))
                        try:
                            raw_val = float(item_match.group(4).strip())
                        except ValueError:
                            continue
                        weight_norm = 1.0 if change_type == 0 else (raw_val / 100.0)
                        if shape_name:
                            shape_items.append(
                                {
                                    "reference_path": ref_path,
                                    "shape_name": shape_name,
                                    "change_type": change_type,
                                    "weight": weight_norm,
                                }
                            )
                    if shape_items:
                        shape_changers.append(
                            {
                                "gameobject": game_object_match.group(1),
                                "shapes": shape_items,
                            }
                        )
        elif class_id == 1001:
            parent_match = re.search(
                r"m_TransformParent:\s*\{fileID:\s*(-?\d+)", block_body
            )
            source_match = re.search(
                r"m_SourcePrefab:\s*\{fileID:\s*(-?\d+),\s*guid:\s*([0-9a-fA-F]{32})",
                block_body,
            )
            mod_entries: List[Dict[str, str]] = []
            root_name_override = ""
            root_name_target_id = ""
            active_by_target: Dict[str, bool] = {}
            src_guid_str = source_match.group(2).lower() if source_match else ""
            for entry_chunk in block_body.split("    - target:")[1:]:
                header_slice = entry_chunk[:500]
                if (
                    "m_BlendShapeWeights" not in header_slice
                    and "propertyPath: m_Name" not in header_slice
                    and "propertyPath: m_IsActive" not in header_slice
                ):
                    continue
                target_match = re.search(
                    r"\{fileID:\s*(-?\d+),\s*guid:\s*([0-9a-fA-F]{32})", header_slice
                )
                prop_match = re.search(r"propertyPath:[ \t]*([^\r\n]+)", header_slice)
                val_match = re.search(r"value:[ \t]*([^\r\n]*)", header_slice)
                if not (target_match and prop_match and val_match):
                    continue
                prop_path = prop_match.group(1).strip()
                raw_val = _decode_unity_scalar(val_match.group(1))
                tgt_fid = target_match.group(1)
                tgt_guid = target_match.group(2).lower()
                if prop_path == "m_Name" and raw_val:
                    is_src_match = bool(src_guid_str and tgt_guid == src_guid_str)
                    if not root_name_override or (is_src_match and not root_name_target_id):
                        root_name_override = raw_val
                        root_name_target_id = tgt_fid
                elif prop_path == "m_IsActive" and tgt_fid:
                    if not src_guid_str or tgt_guid == src_guid_str:
                        active_by_target[tgt_fid] = (raw_val != "0")
                elif prop_path.startswith("m_BlendShapeWeights.Array.data["):
                    mod_entries.append(
                        {
                            "target_id": tgt_fid,
                            "target_guid": tgt_guid,
                            "property_path": prop_path,
                            "value": raw_val,
                        }
                    )
            prefab_instance_active = True
            if root_name_target_id and root_name_target_id in active_by_target:
                prefab_instance_active = active_by_target[root_name_target_id]
            elif not root_name_target_id and "100000" in active_by_target:
                prefab_instance_active = active_by_target["100000"]
            prefab_instances[file_id] = {
                "transform_parent": parent_match.group(1) if parent_match else "0",
                "source_guid": src_guid_str,
                "name_override": root_name_override,
                "active": prefab_instance_active,
                "modifications": mod_entries,
            }

    return {
        "gameobjects": gameobjects,
        "transforms": transforms,
        "go_to_transform": game_object_to_transform,
        "skinned_meshes": skinned_meshes,
        "prefab_instances": prefab_instances,
        "shape_changers": shape_changers,
    }


def _select_avatar_root_target(
    parsed_doc: Dict[str, Any],
    avatar_name: Optional[str] = None,
    character_hints: Optional[Sequence[str]] = None,
) -> Tuple[str, Optional[str], str]:
    """Select root Transform or top-level PrefabInstance (`("tr"|"pi", file_id, name)`)."""
    gameobjects = parsed_doc["gameobjects"]
    transforms = parsed_doc["transforms"]
    game_object_to_transform = parsed_doc["go_to_transform"]
    prefab_instances = parsed_doc["prefab_instances"]

    def count_descendants(start_transform: str) -> int:
        seen: Set[str] = set()
        queue_transform = deque([start_transform])
        while queue_transform:
            current_transform = queue_transform.popleft()
            if current_transform in seen:
                continue
            seen.add(current_transform)
            transform_info = transforms.get(current_transform)
            if transform_info:
                queue_transform.extend(transform_info["children"])
        return len(seen)

    candidates: List[Tuple[int, int, int, str, str, str]] = []
    normalized_target = (avatar_name or "").strip().lower()
    hint_tokens = [token.strip().lower() for token in (character_hints or []) if token]

    for game_object_id, game_object_info in gameobjects.items():
        transform_id = game_object_to_transform.get(game_object_id)
        if not transform_id:
            continue
        game_object_name = game_object_info["name"]
        game_object_lower = game_object_name.lower()
        score = -1
        if normalized_target and game_object_lower == normalized_target:
            score = 100
        elif normalized_target and normalized_target in game_object_lower:
            score = 60
        elif any(hint_token in game_object_lower for hint_token in hint_tokens):
            score = 40
        elif not normalized_target and not hint_tokens:
            father_id = transforms[transform_id]["father"]
            if father_id == "0":
                score = 20
        if score >= 0:
            active_flag = 1 if game_object_info["active"] else 0
            candidates.append((score, active_flag, count_descendants(transform_id), "tr", transform_id, game_object_name))

    for prefab_instance_id, prefab_instance_info in prefab_instances.items():
        if str(prefab_instance_info.get("transform_parent", "0")) != "0":
            continue
        prefab_instance_name = str(prefab_instance_info.get("name_override", "") or "").strip()
        if not prefab_instance_name:
            continue
        prefab_instance_lower = prefab_instance_name.lower()
        score = -1
        if normalized_target and prefab_instance_lower == normalized_target:
            score = 98
        elif normalized_target and normalized_target in prefab_instance_lower:
            score = 58
        elif any(hint_token in prefab_instance_lower for hint_token in hint_tokens):
            score = 38
        elif not normalized_target and not hint_tokens:
            score = 18
        if score >= 0:
            active_flag = 1 if prefab_instance_info.get("active", True) else 0
            candidates.append((score, active_flag, 1, "pi", prefab_instance_id, prefab_instance_name))

    if candidates:
        candidates.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
        chosen = candidates[0]
        return chosen[3], chosen[4], chosen[5]

    if transforms:
        top_roots = [
            (count_descendants(transform_id), transform_id, gameobjects.get(transform_info["gameobject"], {}).get("name", ""))
            for transform_id, transform_info in transforms.items()
            if transform_info["father"] == "0"
        ]
        if top_roots:
            top_roots.sort(key=lambda item: item[0], reverse=True)
            return "tr", top_roots[0][1], top_roots[0][2]

    top_pis = [
        (prefab_instance_id, str(prefab_instance_info.get("name_override", "") or ""))
        for prefab_instance_id, prefab_instance_info in prefab_instances.items()
        if str(prefab_instance_info.get("transform_parent", "0")) == "0"
    ]
    if top_pis:
        return "pi", top_pis[0][0], top_pis[0][1]

    return "tr", None, ""


def _select_avatar_root_transform(
    parsed_doc: Dict[str, Any],
    avatar_name: Optional[str] = None,
    character_hints: Optional[Sequence[str]] = None,
) -> Tuple[Optional[str], str]:
    """Select the most appropriate root Transform fileID inside a Unity scene or prefab."""
    root_kind, root_id, root_name = _select_avatar_root_target(
        parsed_doc, avatar_name=avatar_name, character_hints=character_hints
    )
    if root_kind == "tr":
        return root_id, root_name
    return None, root_name


def _collect_descendant_transforms(
    parsed_doc: Dict[str, Any], root_transform_id: Optional[str]
) -> Set[str]:
    """Return the set of Transform fileIDs at or below `root_transform_id`."""
    transforms = parsed_doc["transforms"]
    if root_transform_id is None:
        return set(transforms.keys())
    descendants: Set[str] = set()
    queue_transform = deque([root_transform_id])
    while queue_transform:
        current_transform = queue_transform.popleft()
        if current_transform in descendants:
            continue
        descendants.add(current_transform)
        transform_info = transforms.get(current_transform)
        if transform_info:
            queue_transform.extend(transform_info["children"])
    return descendants


def _collect_prefab_blendshapes(
    prefab_path: Path,
    guid_resolver: Any,
    prefab_cache: Dict[Path, Dict[str, Any]],
    depth: int = 0,
) -> Tuple[Dict[str, str], Dict[str, Dict[int, float]]]:
    """
    Collect base SkinnedMeshRenderer blendshape weights inside a `.prefab` asset.

    Returns `(smr_file_id_to_mesh_name, mesh_name_to_slot_weights)`.
    """
    if depth > 8 or not prefab_path.is_file():
        return {}, {}

    if prefab_path not in prefab_cache:
        prefab_cache[prefab_path] = _parse_unity_yaml_components(prefab_path)
    parsed_prefab = prefab_cache[prefab_path]

    smr_id_to_name: Dict[str, str] = {}
    mesh_slots: Dict[str, Dict[int, float]] = {}

    for smr_id, smr_info in parsed_prefab["skinned_meshes"].items():
        game_object_id = smr_info["gameobject"]
        mesh_name = parsed_prefab["gameobjects"].get(game_object_id, {}).get("name", "")
        if not mesh_name:
            continue
        smr_id_to_name[smr_id] = mesh_name
        slot_weights = mesh_slots.setdefault(mesh_name, {})
        for slot_idx, weight_val in enumerate(smr_info["weights"]):
            if abs(weight_val) > 1e-6:
                slot_weights[slot_idx] = weight_val

    nested_guids = {
        prefab_instance_info["source_guid"]
        for prefab_instance_info in parsed_prefab["prefab_instances"].values()
        if prefab_instance_info["source_guid"]
    }
    nested_map = guid_resolver(nested_guids)

    for prefab_instance_info in parsed_prefab["prefab_instances"].values():
        nested_path = nested_map.get(prefab_instance_info["source_guid"])
        if not nested_path:
            continue
        nested_id_map, nested_weights = _collect_prefab_blendshapes(
            nested_path, guid_resolver, prefab_cache, depth=depth + 1
        )
        for nested_mesh, nested_slots in nested_weights.items():
            mesh_slots.setdefault(nested_mesh, {}).update(nested_slots)
        for mod_item in prefab_instance_info["modifications"]:
            slot_match = re.match(
                r"m_BlendShapeWeights\.Array\.data\[(\d+)\]",
                mod_item["property_path"],
            )
            if not slot_match:
                continue
            target_mesh = nested_id_map.get(mod_item["target_id"])
            if not target_mesh:
                continue
            slot_idx = int(slot_match.group(1))
            try:
                override_weight = float(mod_item["value"]) / 100.0
            except ValueError:
                continue
            smr_id_to_name[mod_item["target_id"]] = target_mesh
            target_dict = mesh_slots.setdefault(target_mesh, {})
            if abs(override_weight) > 1e-6:
                target_dict[slot_idx] = override_weight
            else:
                target_dict.pop(slot_idx, None)

    return smr_id_to_name, mesh_slots


def extract_unity_scene_blendshapes(
    unity_path: Union[str, Path],
    avatar_name: Optional[str] = None,
    character_hints: Optional[Sequence[str]] = None,
    unity_assets_root: Optional[Union[str, Path]] = None,
    fbx_paths: Sequence[Union[str, Path]] = (),
    include_zero: bool = False,
) -> Dict[str, Any]:
    """
    Extract SkinnedMeshRenderer + nested PrefabInstance blendshapes from a Unity
    `.unity` scene or `.prefab` asset.

    Maps 0-based Unity slot indices to named Shape Keys using `fbx_paths` when
    available, falling back to `index:<N>` otherwise.
    """
    resolved_unity = Path(unity_path) if unity_path else None
    empty_result: Dict[str, Any] = {
        "loaded": False,
        "source_path": str(resolved_unity) if resolved_unity else "",
        "root_name": "",
        "root_file_id": "",
        "mesh_weights": {},
        "indexed_mesh_weights": {},
        "warnings": [],
    }
    if not resolved_unity or not resolved_unity.is_file():
        return empty_result

    parsed_doc = _parse_unity_yaml_components(resolved_unity)
    root_kind, root_transform_or_prefab_id, selected_root_name = _select_avatar_root_target(
        parsed_doc, avatar_name=avatar_name, character_hints=character_hints
    )
    active_root_transform_id = root_transform_or_prefab_id if root_kind == "tr" else None
    if root_kind == "pi":
        descendant_trs: Set[str] = set()
    else:
        descendant_trs = _collect_descendant_transforms(parsed_doc, active_root_transform_id)

    assets_dir = Path(unity_assets_root).resolve() if unity_assets_root else None
    tiered_roots: List[Tuple[Path, Optional[int], Optional[float]]] = []
    for raw_fbx in fbx_paths:
        if not raw_fbx:
            continue
        fbx_path_obj = Path(raw_fbx).resolve()
        fbx_parent = fbx_path_obj.parent
        fbx_pkg_root = fbx_parent.parent if fbx_parent.parent != fbx_parent else fbx_parent
        if assets_dir is not None and fbx_pkg_root == assets_dir:
            tiered_roots.append((fbx_parent, 4, None))
        elif fbx_pkg_root != resolved_unity.parent.resolve():
            tiered_roots.append((fbx_pkg_root, 5, None))
        else:
            tiered_roots.append((fbx_parent, 4, None))

    tiered_roots.append((resolved_unity.parent, 1, 1.0))
    if assets_dir is not None and assets_dir.is_dir():
        tiered_roots.append((assets_dir, 4, 1.5))

    guid_cache: Dict[str, Path] = {}
    prefab_cache: Dict[Path, Dict[str, Any]] = {}
    attempted_guids: Set[str] = set()

    def resolve_guids(needed_guids: Set[str]) -> Dict[str, Path]:
        missing_guids = {
            guid_item.lower()
            for guid_item in needed_guids
            if guid_item
            and guid_item.lower() not in guid_cache
            and guid_item.lower() not in attempted_guids
        }
        if missing_guids:
            attempted_guids.update(missing_guids)
            guid_cache.update(
                _build_guid_lookup(
                    tiered_roots,
                    missing_guids,
                    prefab_only=True,
                    max_dirs_per_root=300,
                    shared_cache=guid_cache,
                )
            )
        return guid_cache

    indexed_by_mesh: Dict[str, Dict[int, float]] = {}
    slot_count_by_mesh: Dict[str, int] = {}
    mesh_guid_by_mesh: Dict[str, str] = {}

    if root_kind == "tr":
        for smr_info in parsed_doc["skinned_meshes"].values():
            game_object_id = smr_info["gameobject"]
            transform_id = parsed_doc["go_to_transform"].get(game_object_id)
            if transform_id is not None and transform_id not in descendant_trs:
                continue
            mesh_name = parsed_doc["gameobjects"].get(game_object_id, {}).get("name", "")
            if not mesh_name:
                continue
            slot_map: Dict[int, float] = {}
            if smr_info["weights"]:
                slot_count_by_mesh[mesh_name] = len(smr_info["weights"])
            if smr_info.get("mesh_guid"):
                mesh_guid_by_mesh[mesh_name] = smr_info["mesh_guid"]
            for slot_idx, weight_val in enumerate(smr_info["weights"]):
                if include_zero or abs(weight_val) > 1e-6:
                    slot_map[slot_idx] = weight_val
            if slot_map:
                indexed_by_mesh[mesh_name] = slot_map

    if root_kind == "pi" and root_transform_or_prefab_id in parsed_doc["prefab_instances"]:
        relevant_pis = [parsed_doc["prefab_instances"][root_transform_or_prefab_id]]
    else:
        relevant_pis = [
            prefab_instance_info
            for prefab_instance_info in parsed_doc["prefab_instances"].values()
            if prefab_instance_info.get("active", True)
            and (
                resolved_unity.suffix.lower() == ".prefab"
                or prefab_instance_info["transform_parent"] in descendant_trs
                or prefab_instance_info["transform_parent"] == active_root_transform_id
            )
        ]
    prefab_instance_guids = {prefab_instance_info["source_guid"] for prefab_instance_info in relevant_pis if prefab_instance_info["source_guid"]}
    resolved_prefabs = resolve_guids(prefab_instance_guids)

    for prefab_instance_info in relevant_pis:
        prefab_file = resolved_prefabs.get(prefab_instance_info["source_guid"])
        if not prefab_file:
            continue
        smr_id_map, base_slots = _collect_prefab_blendshapes(
            prefab_file, resolve_guids, prefab_cache
        )
        for base_mesh, slot_dict in base_slots.items():
            if include_zero:
                indexed_by_mesh.setdefault(base_mesh, {}).update(slot_dict)
            else:
                non_zero = {
                    slot_idx: weight_val
                    for slot_idx, weight_val in slot_dict.items()
                    if abs(weight_val) > 1e-6
                }
                if non_zero:
                    indexed_by_mesh.setdefault(base_mesh, {}).update(non_zero)

        for mod_item in prefab_instance_info["modifications"]:
            slot_match = re.match(
                r"m_BlendShapeWeights\.Array\.data\[(\d+)\]",
                mod_item["property_path"],
            )
            if not slot_match:
                continue
            target_mesh = smr_id_map.get(mod_item["target_id"])
            if not target_mesh:
                continue
            slot_idx = int(slot_match.group(1))
            try:
                override_weight = float(mod_item["value"]) / 100.0
            except ValueError:
                continue
            mesh_slot_dict = indexed_by_mesh.setdefault(target_mesh, {})
            if include_zero or abs(override_weight) > 1e-6:
                mesh_slot_dict[slot_idx] = override_weight
            else:
                mesh_slot_dict.pop(slot_idx, None)

    fbx_candidates = build_fbx_blendshape_candidates(fbx_paths)
    # The FBX a scene renderer really uses (its m_Mesh guid), when that FBX is in the list
    fbx_by_guid = {
        (_read_guid_from_meta(Path(str(fbx_item) + ".meta")) or "").lower(): Path(fbx_item)
        for fbx_item in fbx_paths
        if fbx_item and Path(str(fbx_item) + ".meta").is_file()
    }
    named_by_mesh: Dict[str, Dict[str, float]] = {}

    for mesh_name, slot_dict in indexed_by_mesh.items():
        if not slot_dict:
            continue
        own_fbx = fbx_by_guid.get(mesh_guid_by_mesh.get(mesh_name, ""))
        own_shapes = extract_fbx_blendshape_names(own_fbx) if own_fbx else {}
        fbx_shape_list = own_shapes.get(mesh_name) or own_shapes.get(_strip_object_suffix(mesh_name)) or pick_fbx_shape_list(
            fbx_candidates.get(mesh_name) or fbx_candidates.get(_strip_object_suffix(mesh_name)) or [],
            slot_count_by_mesh.get(mesh_name),
            list(slot_dict),
        )
        resolved_shapes: Dict[str, float] = {}
        for slot_idx, weight_val in sorted(slot_dict.items()):
            if fbx_shape_list and 0 <= slot_idx < len(fbx_shape_list):
                resolved_shapes[fbx_shape_list[slot_idx]] = weight_val
            else:
                resolved_shapes[f"index:{slot_idx}"] = weight_val
        if resolved_shapes:
            named_by_mesh[mesh_name] = resolved_shapes

    # Apply Modular Avatar ShapeChanger weights targeting meshes in the avatar subtree
    if root_kind == "tr":
        for shape_changer_entry in parsed_doc.get("shape_changers", []):
            game_object_id = shape_changer_entry.get("gameobject", "")
            transform_id = parsed_doc["go_to_transform"].get(game_object_id)
            if transform_id is not None and transform_id not in descendant_trs:
                continue
            game_object_info = parsed_doc["gameobjects"].get(game_object_id, {})
            if game_object_info and not game_object_info.get("active", True):
                continue
            for shape_item in shape_changer_entry.get("shapes", []):
                ref_path = str(shape_item.get("reference_path", "") or "").strip()
                shape_name = str(shape_item.get("shape_name", "") or "").strip()
                if not shape_name:
                    continue
                target_mesh = ref_path.rsplit("/", 1)[-1].strip() if ref_path else "Body"
                if not target_mesh:
                    target_mesh = "Body"
                weight_val = float(shape_item.get("weight", 1.0))
                if include_zero or abs(weight_val) > 1e-6:
                    named_by_mesh.setdefault(target_mesh, {})[shape_name] = weight_val

    for shape_dict in named_by_mesh.values():
        for shape_key in list(shape_dict.keys()):
            if is_nipple_blendshape_key(shape_key):
                shape_dict[shape_key] = 0.0

    return {
        "loaded": True,
        "source_path": str(resolved_unity),
        "root_name": selected_root_name,
        "root_file_id": root_transform_or_prefab_id or "",
        "mesh_weights": named_by_mesh,
        "indexed_mesh_weights": indexed_by_mesh,
        "warnings": [],
    }


_NIPPLE_BLENDSHAPE_TOKENS = (
    "nipple",
    "nip_",
    "tkb",
    "chikubi",
    "tikubi",
    "chikuwa",
    "chiku",
    "\u4e73\u9996",
    "\u4e73\u982d",
)


def is_nipple_blendshape_key(shape_key: str) -> bool:
    """Return True when `shape_key` adjusts nipple relief (zeroed by default from Unity)."""
    low_key = str(shape_key or "").strip().lower()
    return any(tok in low_key for tok in _NIPPLE_BLENDSHAPE_TOKENS)


def _read_leading_cfg_comments(cfg_path: Path) -> List[str]:
    """Preserve top `#` comment lines from an existing preset `.cfg` file."""
    if not cfg_path.is_file():
        return []
    comments: List[str] = []
    for raw_line in cfg_path.read_text(encoding="utf-8-sig").splitlines():
        stripped = raw_line.strip()
        if not stripped:
            if comments:
                break
            continue
        if stripped.startswith("#"):
            comments.append(stripped)
        else:
            break
    return comments


def _coerce_optional_bool(raw_value: Any, default_value: bool = True) -> bool:
    """Coerce an optional bool/string/int setting with fallback default."""
    if raw_value is None:
        return default_value
    if isinstance(raw_value, bool):
        return raw_value
    text_val = str(raw_value).strip().lower()
    if not text_val:
        return default_value
    if text_val in ("0", "false", "no", "nao", "não", "n", "off"):
        return False
    if text_val in ("1", "true", "yes", "sim", "s", "y", "on"):
        return True
    return default_value

