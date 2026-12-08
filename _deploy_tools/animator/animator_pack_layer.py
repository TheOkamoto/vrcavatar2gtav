#!/usr/bin/env python3
"""
animator_pack_layer.py
======================
Phase 2 offline packager for the VRChat Animator port into GTA V.

Transforms a full Phase 1 manifest into compact runtime-ready artifacts:
  1. Lightweight `animator_manifest.json` (< 3 MB target; no inline curve arrays
     or Base/Action humanoid muscle curves).
  2. Binary on-demand clip pack `animator_clips.bin` (`VANI` v1, little-endian,
     deduplicated string table, O(1) per-clip byte offset/size for lazy C++ load).
  3. Humanoid muscle & FBX clip export plan `animator_ycd_plan.json` for the
     separate `.ycd` conversion and Blender FBX-bake build steps.
  4. Export target linker `animator_links.json` connecting `m_IsActive` paths and
     `blendShape.*` targets to exported GTA V drawables/submeshes/morphs, emitting
     warnings when targets are absent from the exported model.
  5. Optional menu icon texture atlas `animator_icons.png` (build-time opt-in)
     embedding normalized UV rects into the paginated 8-sector menu nodes.
"""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path
import struct
import sys
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

MODULE_DIR = Path(__file__).resolve().parent
COMMON_TOOLS_DIR = MODULE_DIR.parent
for _path_entry in (MODULE_DIR, COMMON_TOOLS_DIR):
    if str(_path_entry) not in sys.path:
        sys.path.insert(0, str(_path_entry))

import animator_audio_layer
import animator_controller_layer as ctrl_layer


CLIP_PACK_MAGIC = b"VANI"
CLIP_PACK_VERSION = 1
BUNDLE_SCHEMA_VERSION = 2

# Binary curve channel kinds stored in `animator_clips.bin`
CHAN_OBJECT_TOGGLE = 1
CHAN_BLENDSHAPE = 2
CHAN_MATERIAL_PROP = 3
CHAN_ANIMATOR_PARAM = 4
CHAN_TRANSFORM_POS = 5
CHAN_TRANSFORM_ROT = 6
CHAN_TRANSFORM_EULER = 7
CHAN_TRANSFORM_SCALE = 8
CHAN_OTHER_FLOAT = 9

# Keyframe encoding modes per curve
KEY_MODE_FLOAT_FLAT = 0     # [time, value] -> 2x float32
KEY_MODE_FLOAT_HERMITE = 1  # [time, value, in_slope, out_slope] -> 4x float32
KEY_MODE_VEC3 = 2           # [time, x, y, z] -> 4x float32
KEY_MODE_QUAT4 = 3          # [time, x, y, z, w] -> 5x float32

_CHANNEL_ID_TO_NAME: Dict[int, str] = {
    CHAN_OBJECT_TOGGLE: "object_toggles",
    CHAN_BLENDSHAPE: "blendshapes",
    CHAN_MATERIAL_PROP: "material_properties",
    CHAN_ANIMATOR_PARAM: "animator_params",
    CHAN_TRANSFORM_POS: "transform_position",
    CHAN_TRANSFORM_ROT: "transform_rotation",
    CHAN_TRANSFORM_EULER: "transform_euler",
    CHAN_TRANSFORM_SCALE: "transform_scale",
    CHAN_OTHER_FLOAT: "other_float_curves",
}

_TRANSFORM_CHANNEL_MAP: Dict[str, Tuple[int, int]] = {
    "position": (CHAN_TRANSFORM_POS, KEY_MODE_VEC3),
    "rotation": (CHAN_TRANSFORM_ROT, KEY_MODE_QUAT4),
    "euler": (CHAN_TRANSFORM_EULER, KEY_MODE_VEC3),
    "scale": (CHAN_TRANSFORM_SCALE, KEY_MODE_VEC3),
}

_HEADER_STRUCT = struct.Struct("<4sIIQQ")
_TOC_ENTRY_STRUCT = struct.Struct("<IQI")
_CURVE_HEADER_STRUCT = struct.Struct("<BIIBI")


class _StringTableBuilder:
    """Deduplicated UTF-8 string pool mapping string text -> uint32 ID."""

    def __init__(self) -> None:
        self.index_by_text: Dict[str, int] = {"": 0}
        self.strings: List[str] = [""]

    def intern(self, text_val: str) -> int:
        clean = str(text_val or "")
        existing = self.index_by_text.get(clean)
        if existing is not None:
            return existing
        next_idx = len(self.strings)
        self.index_by_text[clean] = next_idx
        self.strings.append(clean)
        return next_idx

    def serialize(self) -> bytes:
        chunks = [struct.pack("<I", len(self.strings))]
        for item in self.strings:
            raw = item.encode("utf-8")
            chunks.append(struct.pack("<I", len(raw)))
            chunks.append(raw)
        return b"".join(chunks)


def _encode_float_curve(
    channel_kind: int,
    primary_id: int,
    secondary_id: int,
    raw_keys: Sequence[Sequence[float]],
) -> bytes:
    """Pack one float curve into binary using flat2 or hermite4 float32 tuples."""
    if not raw_keys:
        return b""
    needs_hermite = any(len(key_row) >= 4 for key_row in raw_keys)
    key_mode = KEY_MODE_FLOAT_HERMITE if needs_hermite else KEY_MODE_FLOAT_FLAT
    header = _CURVE_HEADER_STRUCT.pack(channel_kind, primary_id, secondary_id, key_mode, len(raw_keys))
    floats: List[float] = []
    if needs_hermite:
        for key_row in raw_keys:
            key_time = float(key_row[0]) if len(key_row) > 0 else 0.0
            key_val = float(key_row[1]) if len(key_row) > 1 else 0.0
            in_slope = float(key_row[2]) if len(key_row) > 2 else 0.0
            out_slope = float(key_row[3]) if len(key_row) > 3 else 0.0
            floats.extend((key_time, key_val, in_slope, out_slope))
    else:
        for key_row in raw_keys:
            key_time = float(key_row[0]) if len(key_row) > 0 else 0.0
            key_val = float(key_row[1]) if len(key_row) > 1 else 0.0
            floats.extend((key_time, key_val))
    return header + struct.pack(f"<{len(floats)}f", *floats)


def _encode_vector_curve(
    channel_kind: int,
    key_mode: int,
    primary_id: int,
    secondary_id: int,
    raw_keys: Sequence[Sequence[Any]],
) -> bytes:
    """Pack one vec3 or quat4 transform curve into binary float32 tuples."""
    if not raw_keys:
        return b""
    vec_dim = 4 if key_mode == KEY_MODE_QUAT4 else 3
    header = _CURVE_HEADER_STRUCT.pack(channel_kind, primary_id, secondary_id, key_mode, len(raw_keys))
    floats: List[float] = []
    for key_row in raw_keys:
        key_time = float(key_row[0]) if len(key_row) > 0 else 0.0
        vec_vals = key_row[1] if len(key_row) > 1 and isinstance(key_row[1], (list, tuple)) else ()
        floats.append(key_time)
        for comp_idx in range(vec_dim):
            default_comp = 1.0 if (vec_dim == 4 and comp_idx == 3) else 0.0
            floats.append(float(vec_vals[comp_idx]) if comp_idx < len(vec_vals) else default_comp)
    return header + struct.pack(f"<{len(floats)}f", *floats)


def _encode_clip_payload(clip_rec: Dict[str, Any], pool: _StringTableBuilder) -> bytes:
    """Encode all runtime non-muscle curves of one clip into a self-contained binary payload."""
    curve_blobs: List[bytes] = []

    for item in clip_rec.get("object_toggles", ()):
        blob = _encode_float_curve(
            CHAN_OBJECT_TOGGLE,
            pool.intern(str(item.get("path", ""))),
            0,
            item.get("keys", ()),
        )
        if blob:
            curve_blobs.append(blob)

    for item in clip_rec.get("blendshapes", ()):
        mesh_key = str(item.get("path", "") or item.get("mesh_name", ""))
        blob = _encode_float_curve(
            CHAN_BLENDSHAPE,
            pool.intern(mesh_key),
            pool.intern(str(item.get("shape", ""))),
            item.get("keys", ()),
        )
        if blob:
            curve_blobs.append(blob)

    for item in clip_rec.get("material_properties", ()):
        blob = _encode_float_curve(
            CHAN_MATERIAL_PROP,
            pool.intern(str(item.get("path", ""))),
            pool.intern(str(item.get("property", ""))),
            item.get("keys", ()),
        )
        if blob:
            curve_blobs.append(blob)

    for item in clip_rec.get("animator_params", ()):
        blob = _encode_float_curve(
            CHAN_ANIMATOR_PARAM,
            pool.intern(str(item.get("parameter", ""))),
            0,
            item.get("keys", ()),
        )
        if blob:
            curve_blobs.append(blob)

    for item in clip_rec.get("transform_curves", ()):
        chan_name = str(item.get("channel", "position"))
        chan_id, key_mode = _TRANSFORM_CHANNEL_MAP.get(chan_name, (CHAN_TRANSFORM_POS, KEY_MODE_VEC3))
        blob = _encode_vector_curve(
            chan_id,
            key_mode,
            pool.intern(str(item.get("path", ""))),
            0,
            item.get("keys", ()),
        )
        if blob:
            curve_blobs.append(blob)

    for item in clip_rec.get("other_float_curves", ()):
        blob = _encode_float_curve(
            CHAN_OTHER_FLOAT,
            pool.intern(str(item.get("path", ""))),
            pool.intern(str(item.get("attribute", ""))),
            item.get("keys", ()),
        )
        if blob:
            curve_blobs.append(blob)

    return struct.pack("<I", len(curve_blobs)) + b"".join(curve_blobs)


def write_clip_binary_pack(
    clips_map: Dict[str, Dict[str, Any]],
    pack_path: Path,
) -> Dict[str, Tuple[int, int]]:
    """Write `animator_clips.bin` (`VANI` v1) and return `{clip_id: (byte_offset, byte_size)}`."""
    pool = _StringTableBuilder()
    sorted_ids = sorted(clips_map.keys())
    payloads: List[Tuple[str, int, bytes]] = []
    for clip_id in sorted_ids:
        clip_id_str_idx = pool.intern(clip_id)
        payload = _encode_clip_payload(clips_map[clip_id], pool)
        payloads.append((clip_id, clip_id_str_idx, payload))

    cursor = _HEADER_STRUCT.size
    toc_rows: List[Tuple[int, int, int]] = []
    offsets_by_id: Dict[str, Tuple[int, int]] = {}
    body_chunks: List[bytes] = []
    for clip_id, clip_id_str_idx, payload in payloads:
        payload_len = len(payload)
        toc_rows.append((clip_id_str_idx, cursor, payload_len))
        offsets_by_id[clip_id] = (cursor, payload_len)
        body_chunks.append(payload)
        cursor += payload_len

    toc_offset = cursor
    toc_blob = b"".join(_TOC_ENTRY_STRUCT.pack(*row) for row in toc_rows)
    string_table_offset = toc_offset + len(toc_blob)
    string_table_blob = pool.serialize()

    header_blob = _HEADER_STRUCT.pack(
        CLIP_PACK_MAGIC,
        CLIP_PACK_VERSION,
        len(toc_rows),
        toc_offset,
        string_table_offset,
    )
    out_file = Path(pack_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_file = out_file.with_suffix(out_file.suffix + ".tmp")
    tmp_file.write_bytes(header_blob + b"".join(body_chunks) + toc_blob + string_table_blob)
    tmp_file.replace(out_file)
    return offsets_by_id


def read_clip_from_binary_pack(pack_path: Path, clip_id: str) -> Optional[Dict[str, List[Dict[str, Any]]]]:
    """Decode one clip's runtime curves from `animator_clips.bin` (O(1) lookup via TOC)."""
    raw_bytes = Path(pack_path).read_bytes()
    if len(raw_bytes) < _HEADER_STRUCT.size:
        raise ValueError("Invalid animator clip pack: truncated header")
    magic, version, clip_count, toc_offset, str_offset = _HEADER_STRUCT.unpack_from(raw_bytes, 0)
    if magic != CLIP_PACK_MAGIC or version != CLIP_PACK_VERSION:
        raise ValueError(f"Unsupported clip pack header: magic={magic!r} version={version}")

    # Read string table
    pos = str_offset
    (str_count,) = struct.unpack_from("<I", raw_bytes, pos)
    pos += 4
    strings: List[str] = []
    for _idx in range(str_count):
        (byte_len,) = struct.unpack_from("<I", raw_bytes, pos)
        pos += 4
        strings.append(raw_bytes[pos : pos + byte_len].decode("utf-8"))
        pos += byte_len

    # Locate target clip in TOC
    target_offset = -1
    target_size = 0
    toc_pos = toc_offset
    for _idx in range(clip_count):
        id_str_idx, blob_offset, blob_size = _TOC_ENTRY_STRUCT.unpack_from(raw_bytes, toc_pos)
        toc_pos += _TOC_ENTRY_STRUCT.size
        if id_str_idx < len(strings) and strings[id_str_idx] == clip_id:
            target_offset = blob_offset
            target_size = blob_size
            break
    if target_offset < 0:
        return None

    decoded: Dict[str, List[Dict[str, Any]]] = {
        "object_toggles": [],
        "blendshapes": [],
        "material_properties": [],
        "animator_params": [],
        "transform_curves": [],
        "other_float_curves": [],
    }
    cur = target_offset
    end_pos = target_offset + target_size
    (curve_count,) = struct.unpack_from("<I", raw_bytes, cur)
    cur += 4
    for _curve_idx in range(curve_count):
        if cur >= end_pos:
            break
        chan_kind, pri_id, sec_id, key_mode, key_count = _CURVE_HEADER_STRUCT.unpack_from(raw_bytes, cur)
        cur += _CURVE_HEADER_STRUCT.size
        primary_str = strings[pri_id] if pri_id < len(strings) else ""
        secondary_str = strings[sec_id] if sec_id < len(strings) else ""

        keys_out: List[Any] = []
        if key_mode == KEY_MODE_FLOAT_FLAT:
            vals = struct.unpack_from(f"<{key_count * 2}f", raw_bytes, cur)
            cur += key_count * 8
            for idx in range(0, len(vals), 2):
                keys_out.append([round(vals[idx], 6), round(vals[idx + 1], 5)])
        elif key_mode == KEY_MODE_FLOAT_HERMITE:
            vals = struct.unpack_from(f"<{key_count * 4}f", raw_bytes, cur)
            cur += key_count * 16
            for idx in range(0, len(vals), 4):
                keys_out.append(
                    [
                        round(vals[idx], 6),
                        round(vals[idx + 1], 5),
                        round(vals[idx + 2], 5),
                        round(vals[idx + 3], 5),
                    ]
                )
        elif key_mode == KEY_MODE_VEC3:
            vals = struct.unpack_from(f"<{key_count * 4}f", raw_bytes, cur)
            cur += key_count * 16
            for idx in range(0, len(vals), 4):
                keys_out.append(
                    [
                        round(vals[idx], 6),
                        [round(vals[idx + 1], 5), round(vals[idx + 2], 5), round(vals[idx + 3], 5)],
                    ]
                )
        elif key_mode == KEY_MODE_QUAT4:
            vals = struct.unpack_from(f"<{key_count * 5}f", raw_bytes, cur)
            cur += key_count * 20
            for idx in range(0, len(vals), 5):
                keys_out.append(
                    [
                        round(vals[idx], 6),
                        [
                            round(vals[idx + 1], 5),
                            round(vals[idx + 2], 5),
                            round(vals[idx + 3], 5),
                            round(vals[idx + 4], 5),
                        ],
                    ]
                )

        if chan_kind == CHAN_OBJECT_TOGGLE:
            decoded["object_toggles"].append({"path": primary_str, "keys": keys_out})
        elif chan_kind == CHAN_BLENDSHAPE:
            decoded["blendshapes"].append({"path": primary_str, "shape": secondary_str, "keys": keys_out})
        elif chan_kind == CHAN_MATERIAL_PROP:
            decoded["material_properties"].append({"path": primary_str, "property": secondary_str, "keys": keys_out})
        elif chan_kind == CHAN_ANIMATOR_PARAM:
            decoded["animator_params"].append({"parameter": primary_str, "keys": keys_out})
        elif chan_kind in (CHAN_TRANSFORM_POS, CHAN_TRANSFORM_ROT, CHAN_TRANSFORM_EULER, CHAN_TRANSFORM_SCALE):
            chan_label = _CHANNEL_ID_TO_NAME[chan_kind].replace("transform_", "")
            decoded["transform_curves"].append({"path": primary_str, "channel": chan_label, "keys": keys_out})
        else:
            decoded["other_float_curves"].append({"path": primary_str, "attribute": secondary_str, "keys": keys_out})
    return decoded


def _collect_clip_slots(manifest: Dict[str, Any]) -> Dict[str, List[str]]:
    """Map each `clip_id` to the sorted list of playable layer slots referencing it."""
    slots_by_clip: Dict[str, Set[str]] = {}

    def _visit_motion(motion_obj: Any, slot_name: str) -> None:
        if not isinstance(motion_obj, dict):
            return
        kind = motion_obj.get("kind")
        if kind == "clip" and motion_obj.get("clip_id"):
            slots_by_clip.setdefault(str(motion_obj["clip_id"]), set()).add(slot_name)
        elif kind == "blend_tree":
            for child_item in motion_obj.get("children", ()):
                _visit_motion(child_item.get("motion"), slot_name)

    for slot_name, slot_data in manifest.get("playable_layers", {}).items():
        for layer_obj in slot_data.get("layers", ()):
            for state_obj in layer_obj.get("states", ()):
                _visit_motion(state_obj.get("motion"), slot_name)
    return {clip_id: sorted(slot_set) for clip_id, slot_set in slots_by_clip.items()}


def build_ycd_export_plan(manifest: Dict[str, Any]) -> Dict[str, Any]:
    """Build the `.ycd` & Blender FBX-bake plan for clips carrying humanoid muscles or `.fbx` sub-clips."""
    slots_by_clip = _collect_clip_slots(manifest)
    entries: List[Dict[str, Any]] = []
    for clip_id in sorted(manifest.get("clips", {}).keys()):
        clip_rec = manifest["clips"][clip_id]
        muscle_count = len(clip_rec.get("humanoid_muscles", ()))
        source_kind = str(clip_rec.get("source_kind", ""))
        needs_fbx_bake = source_kind == "fbx_clip"
        if muscle_count == 0 and not needs_fbx_bake:
            continue
        entries.append(
            {
                "clip_id": clip_id,
                "name": str(clip_rec.get("name", "")),
                "guid": str(clip_rec.get("guid", "")),
                "file_id": str(clip_rec.get("file_id", "")),
                "asset_path": str(clip_rec.get("asset_path", "")),
                "source_kind": source_kind,
                "slots": slots_by_clip.get(clip_id, []),
                "length": float(clip_rec.get("length", 0.0)),
                "loop_time": bool(clip_rec.get("loop_time", False)),
                "sample_rate": float(clip_rec.get("sample_rate", 60.0)),
                "muscle_curve_count": muscle_count,
                "needs_blender_fbx_bake": needs_fbx_bake,
            }
        )
    return {
        "schema_version": BUNDLE_SCHEMA_VERSION,
        "avatar_name": str(manifest.get("avatar_name", "")),
        "clip_count": len(entries),
        "fbx_bake_count": sum(1 for item in entries if item["needs_blender_fbx_bake"]),
        "clips": entries,
    }


def _normalize_object_lookup_key(raw_path: str) -> str:
    clean = str(raw_path or "").strip().strip("/").lower()
    return clean


def link_animator_targets_to_export(
    manifest: Dict[str, Any],
    export_targets: Optional[Dict[str, Any]],
    *,
    warnings: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Link VRChat `m_IsActive` paths and `blendShape.*` curves to exported GTA V
    drawable/submesh/morph targets, warning on targets missing from the export.
    """
    out_warnings = warnings if warnings is not None else []
    targets_payload = export_targets if isinstance(export_targets, dict) else {}
    raw_objects = targets_payload.get("exported_objects") if isinstance(targets_payload.get("exported_objects"), dict) else {}
    raw_shapes = targets_payload.get("exported_blendshapes") if isinstance(targets_payload.get("exported_blendshapes"), dict) else {}

    # Build exact-path and leaf-name lookups for exported drawables/submeshes.
    obj_by_full: Dict[str, Dict[str, Any]] = {}
    obj_by_leaf: Dict[str, Dict[str, Any]] = {}
    for obj_key, obj_info in raw_objects.items():
        if not isinstance(obj_info, dict):
            continue
        norm_full = _normalize_object_lookup_key(obj_key)
        if not norm_full:
            continue
        obj_by_full[norm_full] = obj_info
        leaf_name = norm_full.rsplit("/", 1)[-1]
        obj_by_leaf.setdefault(leaf_name, obj_info)

    # Build case-insensitive `(mesh_leaf, shape_name)` -> morph info lookup.
    shapes_by_mesh: Dict[str, Dict[str, Any]] = {}
    for mesh_key, mesh_shapes in raw_shapes.items():
        if not isinstance(mesh_shapes, dict):
            continue
        norm_mesh = _normalize_object_lookup_key(mesh_key).rsplit("/", 1)[-1]
        bucket = shapes_by_mesh.setdefault(norm_mesh, {})
        for shape_key, morph_val in mesh_shapes.items():
            bucket[str(shape_key).lower()] = morph_val

    toggle_paths: Set[str] = set()
    shape_pairs: Set[Tuple[str, str]] = set()
    target_idx = manifest.get("target_index") if isinstance(manifest.get("target_index"), dict) else {}
    for raw_path in target_idx.get("toggle_paths", ()):
        clean_path = str(raw_path or "").strip("/")
        if clean_path:
            toggle_paths.add(clean_path)
    for raw_pair in target_idx.get("blendshapes", ()):
        if isinstance(raw_pair, (list, tuple)) and len(raw_pair) >= 2:
            mesh_str = str(raw_pair[0] or "").strip("/")
            shape_str = str(raw_pair[1] or "").strip()
            if shape_str:
                shape_pairs.add((mesh_str, shape_str))
    for clip_rec in manifest.get("clips", {}).values():
        for tog in clip_rec.get("object_toggles", ()):
            path_str = str(tog.get("path", "") or "").strip("/")
            if path_str:
                toggle_paths.add(path_str)
        for shp in clip_rec.get("blendshapes", ()):
            mesh_str = str(shp.get("mesh_name", "") or shp.get("path", "")).strip("/")
            shape_str = str(shp.get("shape", "") or "").strip()
            if shape_str:
                shape_pairs.add((mesh_str, shape_str))

    object_links: Dict[str, Dict[str, Any]] = {}
    missing_objects = 0
    for path_str in sorted(toggle_paths):
        norm_full = _normalize_object_lookup_key(path_str)
        leaf_key = norm_full.rsplit("/", 1)[-1]
        matched = obj_by_full.get(norm_full) or obj_by_leaf.get(leaf_key)
        if matched is not None:
            object_links[path_str] = {
                "status": "linked",
                "drawable": str(matched.get("drawable", "")),
                "submesh_index": int(matched.get("submesh_index", -1)),
                "mask_bit": int(matched.get("mask_bit", -1)),
            }
        else:
            missing_objects += 1
            object_links[path_str] = {
                "status": "missing_in_export",
                "drawable": "",
                "submesh_index": -1,
                "mask_bit": -1,
            }
            if raw_objects:
                out_warnings.append(
                    f"Animator m_IsActive target '{path_str}' not found in exported meshes (may be hidden or pruned)"
                )

    blendshape_links: Dict[str, Dict[str, Any]] = {}
    missing_shapes = 0
    for mesh_str, shape_str in sorted(shape_pairs):
        pair_key = f"{mesh_str}.{shape_str}" if mesh_str else shape_str
        mesh_leaf = _normalize_object_lookup_key(mesh_str).rsplit("/", 1)[-1]
        matched_val = shapes_by_mesh.get(mesh_leaf, {}).get(shape_str.lower())
        if matched_val is None and not mesh_leaf:
            for bucket in shapes_by_mesh.values():
                if shape_str.lower() in bucket:
                    matched_val = bucket[shape_str.lower()]
                    break
        if matched_val is not None:
            morph_idx = int(matched_val["morph_target_index"]) if isinstance(matched_val, dict) else int(matched_val)
            blendshape_links[pair_key] = {
                "status": "linked",
                "mesh_name": mesh_str,
                "shape": shape_str,
                "morph_target_index": morph_idx,
            }
        else:
            missing_shapes += 1
            blendshape_links[pair_key] = {
                "status": "missing_in_export",
                "mesh_name": mesh_str,
                "shape": shape_str,
                "morph_target_index": -1,
            }
            if raw_shapes:
                out_warnings.append(
                    f"Animator blendShape '{pair_key}' not found in exported morphs (mesh or shape may be pruned)"
                )

    return {
        "schema_version": BUNDLE_SCHEMA_VERSION,
        "avatar_name": str(manifest.get("avatar_name", "")),
        "has_export_metadata": bool(raw_objects or raw_shapes),
        "summary": {
            "toggle_total": len(object_links),
            "toggle_linked": len(object_links) - missing_objects,
            "toggle_missing": missing_objects,
            "blendshape_total": len(blendshape_links),
            "blendshape_linked": len(blendshape_links) - missing_shapes,
            "blendshape_missing": missing_shapes,
        },
        "object_toggle_links": object_links,
        "blendshape_links": blendshape_links,
    }


def build_menu_icon_atlas(
    menus_payload: Dict[str, Any],
    output_atlas_path: Path,
    *,
    resolve_guid: Optional[Callable[[str, Path], Optional[Path]]] = None,
    anchor_path: Optional[Path] = None,
    project_root: Optional[Path] = None,
    tile_size: int = 128,
    max_atlas_size: int = 2048,
) -> Dict[str, Any]:
    """
    Pack all unique menu control icons referenced in `menus_payload` into a single
    power-of-two RGBA PNG texture atlas and annotate each control with UV/pixel rects.
    """
    icon_sources: Dict[str, Path] = {}

    def _register_icon(icon_guid: str, icon_asset: str) -> None:
        norm_guid = str(icon_guid or "").lower()
        if not norm_guid or norm_guid == "0" * 32 or norm_guid in icon_sources:
            return
        cand_path: Optional[Path] = None
        if icon_asset and project_root is not None:
            joined = Path(project_root) / icon_asset
            if joined.is_file():
                cand_path = joined
        if cand_path is None and resolve_guid is not None and anchor_path is not None:
            resolved = resolve_guid(norm_guid, anchor_path)
            if resolved and resolved.is_file():
                cand_path = resolved
        if cand_path is not None:
            icon_sources[norm_guid] = cand_path

    for menu_node in menus_payload.get("nodes", {}).values():
        for ctrl_item in menu_node.get("controls", ()):
            _register_icon(ctrl_item.get("icon_guid", ""), ctrl_item.get("icon_asset", ""))
            for label_item in ctrl_item.get("labels", ()):
                _register_icon(label_item.get("icon_guid", ""), label_item.get("icon_asset", ""))

    if not icon_sources:
        return {"atlas_file": "", "width": 0, "height": 0, "tile_size": tile_size, "icon_count": 0, "rects": {}}

    from PIL import Image

    ordered_guids = sorted(icon_sources.keys())
    loaded_tiles: List[Tuple[str, Any]] = []
    for guid_key in ordered_guids:
        try:
            with Image.open(icon_sources[guid_key]) as src_img:
                rgba = src_img.convert("RGBA")
                rgba.thumbnail((tile_size, tile_size))
                loaded_tiles.append((guid_key, rgba.copy()))
        except Exception:
            continue

    if not loaded_tiles:
        return {"atlas_file": "", "width": 0, "height": 0, "tile_size": tile_size, "icon_count": 0, "rects": {}}

    tile_count = len(loaded_tiles)
    eff_tile = max(32, int(tile_size))
    grid_cols = max(1, int(math.ceil(math.sqrt(tile_count))))
    while grid_cols * eff_tile > max_atlas_size and eff_tile > 32:
        eff_tile //= 2
    atlas_side = 1
    needed_px = max(grid_cols * eff_tile, int(math.ceil(tile_count / grid_cols)) * eff_tile)
    while atlas_side < needed_px and atlas_side < max_atlas_size:
        atlas_side *= 2
    cols_per_row = max(1, atlas_side // eff_tile)

    canvas = Image.new("RGBA", (atlas_side, atlas_side), (0, 0, 0, 0))
    rects_by_guid: Dict[str, Dict[str, Any]] = {}
    for tile_idx, (guid_key, tile_img) in enumerate(loaded_tiles):
        if tile_idx >= cols_per_row * cols_per_row:
            break
        col_idx = tile_idx % cols_per_row
        row_idx = tile_idx // cols_per_row
        if tile_img.width > eff_tile or tile_img.height > eff_tile:
            tile_img = tile_img.resize((eff_tile, eff_tile))
        dest_x = col_idx * eff_tile + (eff_tile - tile_img.width) // 2
        dest_y = row_idx * eff_tile + (eff_tile - tile_img.height) // 2
        canvas.paste(tile_img, (dest_x, dest_y))
        cell_x = col_idx * eff_tile
        cell_y = row_idx * eff_tile
        rects_by_guid[guid_key] = {
            "px": [cell_x, cell_y, eff_tile, eff_tile],
            "uv": [
                round(cell_x / atlas_side, 6),
                round(cell_y / atlas_side, 6),
                round((cell_x + eff_tile) / atlas_side, 6),
                round((cell_y + eff_tile) / atlas_side, 6),
            ],
        }

    out_png = Path(output_atlas_path)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    tmp_png = out_png.with_suffix(".tmp.png")
    canvas.save(tmp_png, format="PNG")
    tmp_png.replace(out_png)

    # Annotate controls and puppet labels with atlas coordinates.
    for menu_node in menus_payload.get("nodes", {}).values():
        for ctrl_item in menu_node.get("controls", ()):
            guid_key = str(ctrl_item.get("icon_guid", "")).lower()
            if guid_key in rects_by_guid:
                ctrl_item["icon_atlas_uv"] = rects_by_guid[guid_key]["uv"]
                ctrl_item["icon_atlas_px"] = rects_by_guid[guid_key]["px"]
            for label_item in ctrl_item.get("labels", ()):
                lbl_guid = str(label_item.get("icon_guid", "")).lower()
                if lbl_guid in rects_by_guid:
                    label_item["icon_atlas_uv"] = rects_by_guid[lbl_guid]["uv"]
                    label_item["icon_atlas_px"] = rects_by_guid[lbl_guid]["px"]

    return {
        "atlas_file": out_png.name,
        "width": atlas_side,
        "height": atlas_side,
        "tile_size": eff_tile,
        "icon_count": len(rects_by_guid),
        "rects": rects_by_guid,
    }


def _atomic_write_json(target_path: Path, payload: Dict[str, Any], *, pretty: bool = False) -> int:
    out_file = Path(target_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_file = out_file.with_suffix(out_file.suffix + ".tmp")
    text = (
        json.dumps(payload, indent=2, ensure_ascii=False)
        if pretty
        else json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    )
    tmp_file.write_text(text, encoding="utf-8")
    tmp_file.replace(out_file)
    return out_file.stat().st_size


def package_animator_runtime_bundle(
    full_manifest: Dict[str, Any],
    output_dir: Path,
    *,
    export_targets: Optional[Dict[str, Any]] = None,
    build_icon_atlas: bool = False,
    resolve_guid: Optional[Callable[[str, Path], Optional[Path]]] = None,
    anchor_path: Optional[Path] = None,
    project_root: Optional[Path] = None,
    pretty: bool = False,
) -> Dict[str, Any]:
    """
    Package a full Phase 1 manifest into Phase 2 runtime artifacts under `output_dir`:
      - `animator_manifest.json` (lightweight metadata/state-machines/menus/params)
      - `animator_clips.bin` (binary on-demand runtime clip pack, `VANI` v1)
      - `animator_ycd_plan.json` (humanoid muscle & `.fbx` clip bake plan)
      - `animator_links.json` (target link table against exported meshes/morphs)
      - `animator_icons.png` (optional packed radial-menu icon atlas)
    """
    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    bundle_warnings = list(full_manifest.get("warnings", ()))

    # 1. Write binary clip pack for non-muscle runtime curves
    pack_file = out_root / "animator_clips.bin"
    clips_map = full_manifest.get("clips", {})
    offsets_by_id = write_clip_binary_pack(clips_map, pack_file)
    pack_bytes = pack_file.stat().st_size

    # 2. Write YCD / FBX-bake plan for humanoid muscle and FBX clips
    ycd_plan = build_ycd_export_plan(full_manifest)
    ycd_file = out_root / "animator_ycd_plan.json"
    _atomic_write_json(ycd_file, ycd_plan, pretty=pretty)

    # 2b. Pack live Unity Humanoid skeletal pose frames (`VPOS1`) for direct in-game Action/Gesture playback
    pose_info: Dict[str, Any] = {
        "pose_pack_path": "",
        "pose_pack_file": "",
        "pose_pack_format": "VPOS1",
        "pose_clip_count": 0,
        "pose_pack_bytes": 0,
    }
    if project_root is not None and ycd_plan.get("clip_count", 0) > 0:
        try:
            import animator_pose_layer as pose_pack_mod

            pose_info = pose_pack_mod.build_humanoid_pose_pack(
                ycd_plan,
                Path(project_root),
                out_root / "animator_poses.bin",
                unity_pose_file=full_manifest.get("pose_source") or None,
            )
        except Exception as pose_exc:
            bundle_warnings.append(f"Skipped humanoid pose pack generation: {pose_exc}")

    # 3. Link FX toggles & blendshapes against exported targets (emitting warnings for missing ones)
    link_table = link_animator_targets_to_export(full_manifest, export_targets, warnings=bundle_warnings)
    links_file = out_root / "animator_links.json"
    _atomic_write_json(links_file, link_table, pretty=pretty)

    # 4. Clone manifest without inline curve arrays and optionally pack menu icon atlas
    slim_manifest = {
        key: copy.deepcopy(val)
        for key, val in full_manifest.items()
        if key not in ("clips", "pose_source")
    }
    slim_manifest["bundle_schema_version"] = BUNDLE_SCHEMA_VERSION
    slim_manifest["warnings"] = bundle_warnings
    if full_manifest.get("audio"):
        slim_manifest["audio"] = animator_audio_layer.package_audio(full_manifest["audio"], out_root)

    atlas_info: Dict[str, Any] = {"atlas_file": "", "width": 0, "height": 0, "tile_size": 0, "icon_count": 0}
    if build_icon_atlas:
        atlas_info = build_menu_icon_atlas(
            slim_manifest.get("menus", {}),
            out_root / "animator_icons.png",
            resolve_guid=resolve_guid,
            anchor_path=anchor_path,
            project_root=project_root,
        )

    # 5. Build lightweight clip index (metadata + O(1) offset/size into animator_clips.bin)
    slots_by_clip = _collect_clip_slots(full_manifest)
    slim_clips: Dict[str, Dict[str, Any]] = {}
    for clip_id in sorted(clips_map.keys()):
        clip_rec = clips_map[clip_id]
        pack_offset, pack_size = offsets_by_id.get(clip_id, (0, 0))
        muscle_count = len(clip_rec.get("humanoid_muscles", ()))
        source_kind = str(clip_rec.get("source_kind", ""))
        slim_clips[clip_id] = {
            "name": str(clip_rec.get("name", "")),
            "guid": str(clip_rec.get("guid", "")),
            "file_id": str(clip_rec.get("file_id", "")),
            "asset_path": str(clip_rec.get("asset_path", "")),
            "source_kind": source_kind,
            "slots": slots_by_clip.get(clip_id, []),
            "length": float(clip_rec.get("length", 0.0)),
            "loop_time": bool(clip_rec.get("loop_time", False)),
            "sample_rate": float(clip_rec.get("sample_rate", 60.0)),
            "is_empty": bool(clip_rec.get("is_empty", False)),
            "pack_offset": pack_offset,
            "pack_size": pack_size,
            "has_humanoid_muscles": muscle_count > 0,
            # finger-only clips (hand layers) must not take over the body pose in the runtime
            "has_body_muscles": any(
                not str(curve.get("muscle", "")).startswith(("LeftHand.", "RightHand."))
                for curve in clip_rec.get("humanoid_muscles", ())
            ),
            "fbx_bake_required": source_kind == "fbx_clip",
            "material_swaps": copy.deepcopy(clip_rec.get("material_swaps", [])),
            "curve_counts": {
                "object_toggles": len(clip_rec.get("object_toggles", ())),
                "blendshapes": len(clip_rec.get("blendshapes", ())),
                "material_properties": len(clip_rec.get("material_properties", ())),
                "material_swaps": len(clip_rec.get("material_swaps", ())),
                "humanoid_muscles": muscle_count,
                "animator_params": len(clip_rec.get("animator_params", ())),
                "transform_curves": len(clip_rec.get("transform_curves", ())),
                "other_float_curves": len(clip_rec.get("other_float_curves", ())),
            },
        }
    slim_manifest["clips"] = slim_clips
    slim_manifest["target_index"] = {
        "toggle_paths": sorted(link_table["object_toggle_links"].keys()),
        "blendshapes": [
            [entry["mesh_name"], entry["shape"]]
            for entry in link_table["blendshape_links"].values()
        ],
    }
    slim_manifest["link_summary"] = link_table["summary"]
    slim_manifest["runtime_artifacts"] = {
        "manifest_file": "animator_manifest.json",
        "clip_pack_file": pack_file.name,
        "clip_pack_format": "VANI1",
        "clip_pack_bytes": pack_bytes,
        "pose_pack_file": pose_info["pose_pack_file"],
        "pose_pack_format": pose_info["pose_pack_format"],
        "pose_clip_count": pose_info["pose_clip_count"],
        "pose_pack_bytes": pose_info["pose_pack_bytes"],
        "ycd_plan_file": ycd_file.name,
        "links_file": links_file.name,
        "icon_atlas_file": atlas_info["atlas_file"],
        "icon_atlas_size": [atlas_info["width"], atlas_info["height"]],
        "icon_atlas_count": atlas_info["icon_count"],
    }

    manifest_file = out_root / "animator_manifest.json"
    manifest_bytes = _atomic_write_json(manifest_file, slim_manifest, pretty=pretty)
    return {
        "manifest": slim_manifest,
        "manifest_path": str(manifest_file),
        "manifest_bytes": manifest_bytes,
        "clip_pack_path": str(pack_file),
        "clip_pack_bytes": pack_bytes,
        "pose_pack_path": pose_info["pose_pack_path"],
        "pose_clip_count": pose_info["pose_clip_count"],
        "pose_pack_bytes": pose_info["pose_pack_bytes"],
        "ycd_plan_path": str(ycd_file),
        "ycd_clip_count": ycd_plan["clip_count"],
        "links_path": str(links_file),
        "link_summary": link_table["summary"],
        "icon_atlas_path": str(out_root / atlas_info["atlas_file"]) if atlas_info["atlas_file"] else "",
        "icon_atlas_count": atlas_info["icon_count"],
    }
