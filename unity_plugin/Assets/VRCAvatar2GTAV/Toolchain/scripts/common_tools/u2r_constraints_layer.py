#!/usr/bin/env python3
"""
u2r_constraints_layer.py
========================
Extracts Unity and VRChat Constraint components (Rotation, Parent, Position,
Aim, LookAt, Scale) from NDMF bake JSON or `.unity`/`.prefab` YAML files, plans
zero-bone vertex weight redirection + optional custom constraint bones within
RAGE's 128-bone limit, and builds topologically ordered runtime records for
`GTAVPhysBones.asi` (`[Constraint_<idx>]`).
"""

from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

import modular_avatar_helper
import physbone_presets_layer
import u2r_unity_yaml


UNITY_CONSTRAINT_CLASS_IDS: Dict[str, str] = {
    "1818360608": "position",
    "1818360609": "rotation",
    "1818360610": "scale",
    "1818360611": "scale",
    "1818360612": "scale",
    "895512359": "aim",
    "1773428102": "parent",
    "1183024399": "lookat",
}

VRC_CONSTRAINT_SCRIPT_GUID = "58e2f01a24261a14cb82e6d3399e8b16"
VRC_CONSTRAINT_FILE_IDS: Dict[str, str] = {
    "1788371120": "rotation",
    "575728033": "parent",
    "1116338486": "position",
    "1471211926": "aim",
    "-372946275": "lookat",
    "41250163": "scale",
}

CONSTRAINT_KIND_TO_INT: Dict[str, int] = {
    "rotation": 0,
    "parent": 1,
    "position": 2,
    "aim": 3,
    "lookat": 4,
    "scale": 5,
}

_DOC_HEADER_RE = re.compile(r"^--- !u!(\d+) &(-?\d+)\s*(stripped)?", re.MULTILINE)
_FILEID_GUID_RE = re.compile(r"fileID:\s*(-?\d+)(?:,\s*guid:\s*([0-9a-fA-F]+))?")


def _vec3_field_regex(field_name: str) -> re.Pattern[str]:
    return re.compile(rf"{re.escape(field_name)}:\s*\{{x:\s*([^,\s]+),\s*y:\s*([^,\s]+),\s*z:\s*([^,\}}]+)")


def _strip_ma_uuid(name: str) -> str:
    return re.sub(r"\$(?:ConstraintRef\s+)?[0-9a-fA-F-]{6,}$", "", str(name or "").strip())


def _norm_constraint(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    kind = str(raw.get("kind") or "").strip().lower()
    if kind not in CONSTRAINT_KIND_TO_INT:
        return None
    target = _strip_ma_uuid(raw.get("target") or "")
    if not target:
        return None
    names = list(raw.get("source_names") or ())
    weights = list(raw.get("source_weights") or ())
    sources: List[Dict[str, Any]] = []
    for idx, src_name in enumerate(names):
        sname = _strip_ma_uuid(src_name or "")
        if not sname:
            continue
        wval = float(weights[idx]) if idx < len(weights) else 0.0
        sources.append({"name": sname, "weight": wval})
    if not sources:
        return None
    aim_raw = raw.get("aim_axis")
    if isinstance(aim_raw, dict):
        aim_axis = (float(aim_raw.get("x", 0.0)), float(aim_raw.get("y", 0.0)), float(aim_raw.get("z", 1.0)))
    elif isinstance(aim_raw, (list, tuple)) and len(aim_raw) >= 3:
        aim_axis = (float(aim_raw[0]), float(aim_raw[1]), float(aim_raw[2]))
    else:
        aim_axis = (0.0, 0.0, 1.0)
    return {
        "kind": kind,
        "kind_id": CONSTRAINT_KIND_TO_INT[kind],
        "is_vrc": bool(raw.get("is_vrc", False)),
        "target": target,
        "target_path": str(raw.get("target_path") or "").strip(),
        "target_id": str(raw.get("target_id") or ""),
        "parent": _strip_ma_uuid(raw.get("parent") or ""),
        "enabled": bool(raw.get("enabled", True)),
        "active": bool(raw.get("active", True)),
        "global_weight": float(raw.get("global_weight", 1.0)),
        "axes_mask": int(raw.get("axes_mask", 63)),
        "solve_local": bool(raw.get("solve_local", False)),
        "sources": sources,
        "aim_axis": aim_axis,
    }


def load_constraints_from_ndmf_bake(bake_path: Any) -> List[Dict[str, Any]]:
    """Read normalized constraints written by Unity `U2RConstraintExport` into the NDMF bake JSON."""
    if not bake_path:
        return []
    path_obj = Path(bake_path)
    if not path_obj.is_file():
        return []
    try:
        payload = json.loads(path_obj.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return []
    out: List[Dict[str, Any]] = []
    for raw in payload.get("constraint_items") or ():
        if isinstance(raw, dict):
            norm = _norm_constraint(raw)
            if norm is not None:
                out.append(norm)
    return out


def _parse_ref(line: str) -> Tuple[str, str]:
    match = _FILEID_GUID_RE.search(line)
    if not match:
        return "0", ""
    return match.group(1), (match.group(2) or "").lower()


def _parse_unity_doc_blocks(doc_path: Path) -> Dict[str, Any]:
    text = u2r_unity_yaml.read_unity_text(doc_path)
    matches = list(_DOC_HEADER_RE.finditer(text))
    game_objects: Dict[str, Dict[str, Any]] = {}
    transforms: Dict[str, Dict[str, Any]] = {}
    prefab_insts: Dict[str, Dict[str, Any]] = {}
    constraints: List[Dict[str, Any]] = []

    for idx, match in enumerate(matches):
        cid = match.group(1)
        fid = match.group(2)
        stripped = bool(match.group(3))
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        block = text[start:end]

        if cid == "1":
            name_match = re.search(r"^\s*m_Name:\s*(.*)$", block, re.MULTILINE)
            act_match = re.search(r"^\s*m_IsActive:\s*(\d+)", block, re.MULTILINE)
            obj_name = (name_match.group(1).strip().strip('"') if name_match else "")
            game_objects[fid] = {"name": obj_name, "active": (act_match.group(1) != "0") if act_match else True, "stripped": stripped}
        elif cid == "4":
            obj_match = re.search(r"^\s*m_GameObject:\s*\{(.+)\}", block, re.MULTILINE)
            par_match = re.search(r"^\s*m_Father:\s*\{(.+)\}", block, re.MULTILINE)
            inst_match = re.search(r"^\s*m_PrefabInstance:\s*\{(.+)\}", block, re.MULTILINE)
            src_match = re.search(r"^\s*m_CorrespondingSourceObject:\s*\{(.+)\}", block, re.MULTILINE)
            transforms[fid] = {
                "obj_ref": _parse_ref(obj_match.group(1)) if obj_match else ("0", ""),
                "father": _parse_ref(par_match.group(1)) if par_match else ("0", ""),
                "prefab_ref": _parse_ref(inst_match.group(1)) if inst_match else ("0", ""),
                "corr": _parse_ref(src_match.group(1)) if src_match else ("0", ""),
                "stripped": stripped,
            }
        elif cid == "1001":
            src_match = re.search(r"^\s*m_SourcePrefab:\s*\{(.+)\}", block, re.MULTILINE)
            par_node_match = re.search(r"^\s*m_TransformParent:\s*\{(.+)\}", block, re.MULTILINE)
            mods: Dict[Tuple[str, str], str] = {}
            mod_sec = block.find("m_Modifications:")
            if mod_sec != -1:
                cur_prop = ""
                cur_val = ""
                cur_target = ("0", "")
                for raw_line in block[mod_sec:].splitlines()[1:]:
                    if raw_line and not raw_line.startswith(" "):
                        break
                    sline = raw_line.strip()
                    if sline.startswith("- target:"):
                        if cur_target[0] != "0" and cur_prop:
                            mods[(cur_target[0], cur_prop)] = cur_val
                        cur_target = _parse_ref(sline)
                        cur_prop = ""
                        cur_val = ""
                    elif sline.startswith("propertyPath:"):
                        cur_prop = sline.split(":", 1)[1].strip()
                    elif sline.startswith("value:"):
                        cur_val = sline.split(":", 1)[1].strip()
                if cur_target[0] != "0" and cur_prop:
                    mods[(cur_target[0], cur_prop)] = cur_val
            prefab_insts[fid] = {
                "source": _parse_ref(src_match.group(1)) if src_match else ("0", ""),
                "parent_tf": _parse_ref(par_node_match.group(1)) if par_node_match else ("0", ""),
                "mods": mods,
            }
        elif cid in UNITY_CONSTRAINT_CLASS_IDS and not stripped:
            parsed = _parse_unity_constraint_block(fid, UNITY_CONSTRAINT_CLASS_IDS[cid], block)
            if parsed is not None:
                constraints.append(parsed)
        elif cid == "114" and not stripped:
            scr_match = re.search(r"^\s*m_Script:\s*\{(.+)\}", block, re.MULTILINE)
            if scr_match:
                scr_fid, scr_guid = _parse_ref(scr_match.group(1))
                if scr_guid == VRC_CONSTRAINT_SCRIPT_GUID and scr_fid in VRC_CONSTRAINT_FILE_IDS:
                    parsed = _parse_vrc_constraint_block(fid, VRC_CONSTRAINT_FILE_IDS[scr_fid], block)
                    if parsed is not None:
                        constraints.append(parsed)

    return {"path": doc_path, "gos": game_objects, "tfs": transforms, "pis": prefab_insts, "constraints": constraints}


def _read_scalar(block: str, key: str, default: float) -> float:
    match = re.search(rf"^\s*{re.escape(key)}:\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)", block, re.MULTILINE)
    return float(match.group(1)) if match else default


def _read_bool_int(block: str, key: str, default: int = 1) -> bool:
    match = re.search(rf"^\s*{re.escape(key)}:\s*(\d+)", block, re.MULTILINE)
    return (int(match.group(1)) != 0) if match else bool(default)


def _parse_unity_constraint_block(fid: str, kind: str, block: str) -> Optional[Dict[str, Any]]:
    obj_match = re.search(r"^\s*m_GameObject:\s*\{(.+)\}", block, re.MULTILINE)
    obj_ref = _parse_ref(obj_match.group(1)) if obj_match else ("0", "")
    pos_mask = 0
    rot_mask = 0
    if kind in ("position", "parent"):
        for bit, axis_tok in enumerate(("X", "Y", "Z")):
            if _read_bool_int(block, f"m_AffectTranslation{axis_tok}", 1):
                pos_mask |= (1 << bit)
    if kind in ("rotation", "parent", "aim", "lookat"):
        for bit, axis_tok in enumerate(("X", "Y", "Z")):
            if _read_bool_int(block, f"m_AffectRotation{axis_tok}", 1):
                rot_mask |= (1 << bit)
    sources: List[Dict[str, Any]] = []
    src_idx = block.find("m_Sources:")
    if src_idx != -1:
        cur_ref: Optional[Tuple[str, str]] = None
        cur_weight = 0.0
        for raw_line in block[src_idx:].splitlines()[1:]:
            if raw_line and not raw_line.startswith((" ", "-")):
                break
            sline = raw_line.strip()
            if sline.startswith("- sourceTransform:"):
                if cur_ref and cur_ref[0] != "0":
                    sources.append({"ref": cur_ref, "weight": cur_weight})
                cur_ref = _parse_ref(sline)
                cur_weight = 0.0
            elif sline.startswith("weight:") and cur_ref is not None:
                try:
                    cur_weight = float(sline.split(":", 1)[1].strip())
                except ValueError:
                    cur_weight = 0.0
        if cur_ref and cur_ref[0] != "0":
            sources.append({"ref": cur_ref, "weight": cur_weight})
    aim_vec = (0.0, 0.0, 1.0)
    aim_match = _vec3_field_regex("m_AimVector").search(block)
    if aim_match:
        try:
            aim_vec = (float(aim_match.group(1)), float(aim_match.group(2)), float(aim_match.group(3)))
        except ValueError:
            pass
    active_default = 1 if "m_IsContraintActive:" not in block else (1 if _read_bool_int(block, "m_IsContraintActive", 1) else 0)
    return {
        "fid": fid,
        "kind": kind,
        "is_vrc": False,
        "obj_ref": obj_ref,
        "target_ref": ("0", ""),
        "enabled": _read_bool_int(block, "m_Enabled", 1),
        "active": _read_bool_int(block, "m_Active", active_default),
        "global_weight": _read_scalar(block, "m_Weight", 1.0),
        "axes_mask": pos_mask | (rot_mask << 3),
        "solve_local": False,
        "sources": sources,
        "aim_axis": aim_vec,
    }


def _parse_vrc_constraint_block(fid: str, kind: str, block: str) -> Optional[Dict[str, Any]]:
    obj_match = re.search(r"^\s*m_GameObject:\s*\{(.+)\}", block, re.MULTILINE)
    tgt_match = re.search(r"^\s*TargetTransform:\s*\{(.+)\}", block, re.MULTILINE)
    pos_mask = 0
    rot_mask = 0
    if kind in ("position", "parent"):
        for bit, axis_tok in enumerate(("X", "Y", "Z")):
            if _read_bool_int(block, f"AffectsPosition{axis_tok}", 1):
                pos_mask |= (1 << bit)
    if kind in ("rotation", "parent", "aim", "lookat"):
        for bit, axis_tok in enumerate(("X", "Y", "Z")):
            if _read_bool_int(block, f"AffectsRotation{axis_tok}", 1):
                rot_mask |= (1 << bit)
    sources: List[Dict[str, Any]] = []
    cur_ref: Optional[Tuple[str, str]] = None
    cur_weight = 0.0
    for raw_line in block.splitlines():
        sline = raw_line.strip()
        if sline.startswith("SourceTransform:") or sline.startswith("- SourceTransform:"):
            if cur_ref and cur_ref[0] != "0":
                sources.append({"ref": cur_ref, "weight": cur_weight})
            cur_ref = _parse_ref(sline)
            cur_weight = 0.0
        elif sline.startswith("Weight:") and cur_ref is not None:
            try:
                cur_weight = float(sline.split(":", 1)[1].strip())
            except ValueError:
                cur_weight = 0.0
    if cur_ref and cur_ref[0] != "0":
        sources.append({"ref": cur_ref, "weight": cur_weight})
    aim_vec = (0.0, 0.0, 1.0)
    aim_match = _vec3_field_regex("AimAxis").search(block)
    if aim_match:
        try:
            aim_vec = (float(aim_match.group(1)), float(aim_match.group(2)), float(aim_match.group(3)))
        except ValueError:
            pass
    return {
        "fid": fid,
        "kind": kind,
        "is_vrc": True,
        "obj_ref": _parse_ref(obj_match.group(1)) if obj_match else ("0", ""),
        "target_ref": _parse_ref(tgt_match.group(1)) if tgt_match else ("0", ""),
        "enabled": _read_bool_int(block, "m_Enabled", 1),
        "active": _read_bool_int(block, "IsActive", 1),
        "global_weight": _read_scalar(block, "GlobalWeight", 1.0),
        "axes_mask": pos_mask | (rot_mask << 3),
        "solve_local": _read_bool_int(block, "SolveInLocalSpace", 0),
        "sources": sources,
        "aim_axis": aim_vec,
    }


def extract_unity_constraints(
    scene_or_prefab_path: Any,
    assets_root: Optional[Any] = None,
    avatar_name: str = "",
    ndmf_bake_path: Optional[Any] = None,
) -> List[Dict[str, Any]]:
    """Extract normalized active/authored constraints from NDMF bake JSON or Unity scene/prefab YAML."""
    ndmf_items = load_constraints_from_ndmf_bake(ndmf_bake_path)
    if ndmf_items:
        return ndmf_items

    if not scene_or_prefab_path:
        return []
    doc_path = Path(scene_or_prefab_path)
    if not doc_path.is_file():
        return []

    import u2r_unity_cache
    import unity_fbx_fileid_layer

    guid_map: Dict[str, Path] = {}
    if assets_root and Path(assets_root).is_dir():
        raw_guids = u2r_unity_cache.index_meta_guids([Path(assets_root)], (".prefab.meta", ".fbx.meta"))
        guid_map = {guid: Path(asset_str) for guid, asset_str in raw_guids.items()}
    doc_cache: Dict[Path, Dict[str, Any]] = {}
    fbx_name_cache: Dict[str, Dict[str, str]] = {}

    def _get_doc(path_obj: Path) -> Dict[str, Any]:
        res = path_obj.resolve()
        if res not in doc_cache:
            doc_cache[res] = _parse_unity_doc_blocks(res)
        return doc_cache[res]

    def _fbx_node_name(guid: str, fid: str) -> str:
        asset_path = guid_map.get(guid)
        if not asset_path or asset_path.suffix.lower() != ".fbx":
            return ""
        if guid not in fbx_name_cache:
            path_map = unity_fbx_fileid_layer.fbx_transform_paths_by_file_id(asset_path)
            fbx_name_cache[guid] = {fid_key: node_path.rsplit("/", 1)[-1] for fid_key, node_path in path_map.items()}
        return fbx_name_cache[guid].get(fid, "")

    def _doc_transform_name(doc: Dict[str, Any], node_id: str, mods: Optional[Dict[Tuple[str, str], str]] = None) -> str:
        node = doc["tfs"].get(node_id)
        if node is None:
            return ""
        obj_id, _obj_guid = node["obj_ref"]
        if obj_id in doc["gos"] and not doc["gos"][obj_id]["stripped"]:
            base = doc["gos"][obj_id]["name"]
            if mods and (obj_id, "m_Name") in mods:
                return mods[(obj_id, "m_Name")].strip('"')
            return base
        if node["corr"][0] != "0":
            ref_id, ref_guid = node["corr"]
            if ref_guid in guid_map:
                src_path = guid_map[ref_guid]
                if src_path.suffix.lower() == ".fbx":
                    return _fbx_node_name(ref_guid, ref_id)
                return _doc_transform_name(_get_doc(src_path), ref_id)
        return ""

    def _resolve_ref_name(doc: Dict[str, Any], ref: Tuple[str, str]) -> str:
        fid, guid = ref
        if fid == "0":
            return ""
        if not guid:
            if fid in doc["tfs"]:
                return _doc_transform_name(doc, fid)
            if fid in doc["gos"]:
                return doc["gos"][fid]["name"]
            return ""
        src_path = guid_map.get(guid)
        if src_path is None:
            return ""
        if src_path.suffix.lower() == ".fbx":
            return _fbx_node_name(guid, fid)
        ext_doc = _get_doc(src_path)
        if fid in ext_doc["tfs"]:
            return _doc_transform_name(ext_doc, fid)
        if fid in ext_doc["gos"]:
            return ext_doc["gos"][fid]["name"]
        return ""

    root_doc = _get_doc(doc_path)
    children_map: Dict[str, List[str]] = {}
    for node_id, node in root_doc["tfs"].items():
        par_id = node["father"][0]
        if par_id != "0" and not node["father"][1]:
            children_map.setdefault(par_id, []).append(node_id)

    allowed_nodes: Optional[Set[str]] = None
    if avatar_name and doc_path.suffix.lower() == ".unity":
        wanted = avatar_name.strip().lower()
        root_nodes = [
            tid for tid, node in root_doc["tfs"].items()
            if node["father"][0] == "0" and _doc_transform_name(root_doc, tid).strip().lower() == wanted
        ]
        if root_nodes:
            allowed_nodes = set()
            stack = list(root_nodes)
            while stack:
                cur = stack.pop()
                if cur in allowed_nodes:
                    continue
                allowed_nodes.add(cur)
                stack.extend(children_map.get(cur, ()))

    def _transform_is_active(doc: Dict[str, Any], node_id: str, mods: Optional[Dict[Tuple[str, str], str]] = None) -> bool:
        seen: Set[str] = set()
        cur = node_id
        while cur and cur != "0" and cur not in seen:
            seen.add(cur)
            node = doc["tfs"].get(cur)
            if node is None:
                break
            obj_id = node["obj_ref"][0]
            if obj_id in doc["gos"]:
                act = doc["gos"][obj_id]["active"]
                if mods and (obj_id, "m_IsActive") in mods:
                    act = mods[(obj_id, "m_IsActive")] != "0"
                if not act:
                    return False
            par_id, par_guid = node["father"]
            if par_guid:
                break
            cur = par_id
        return True

    extracted: List[Dict[str, Any]] = []

    def _emit_doc_constraints(
        doc: Dict[str, Any],
        mods: Optional[Dict[Tuple[str, str], str]] = None,
        filter_nodes: Optional[Set[str]] = None,
        depth: int = 0,
        scope: str = "",
    ) -> None:
        if depth > 4:
            return
        local_obj_to_node = {
            node["obj_ref"][0]: tid for tid, node in doc["tfs"].items() if node["obj_ref"][0] != "0" and not node["obj_ref"][1]
        }
        for raw_con in doc["constraints"]:
            cid = raw_con["fid"]
            enabled = raw_con["enabled"]
            active = raw_con["active"]
            global_weight = raw_con["global_weight"]
            if mods:
                if (cid, "m_Enabled") in mods:
                    enabled = mods[(cid, "m_Enabled")] != "0"
                for key_act in ("IsActive", "m_Active", "m_IsContraintActive"):
                    if (cid, key_act) in mods:
                        active = mods[(cid, key_act)] != "0"
                for key_wgt in ("GlobalWeight", "m_Weight"):
                    if (cid, key_wgt) in mods:
                        try:
                            global_weight = float(mods[(cid, key_wgt)])
                        except ValueError:
                            pass
            host_node = local_obj_to_node.get(raw_con["obj_ref"][0], "")
            if filter_nodes is not None and host_node not in filter_nodes:
                continue
            if host_node and not _transform_is_active(doc, host_node, mods):
                continue
            tgt_name = ""
            par_name = ""
            if raw_con["target_ref"][0] != "0":
                tgt_name = _resolve_ref_name(doc, raw_con["target_ref"])
                tgt_node_id = raw_con["target_ref"][0] if not raw_con["target_ref"][1] else ""
                if tgt_node_id in doc["tfs"]:
                    par_ref = doc["tfs"][tgt_node_id]["father"]
                    par_name = _resolve_ref_name(doc, par_ref)
            else:
                tgt_name = _doc_transform_name(doc, host_node, mods) if host_node else _resolve_ref_name(doc, raw_con["obj_ref"])
                if host_node in doc["tfs"]:
                    par_ref = doc["tfs"][host_node]["father"]
                    par_name = _resolve_ref_name(doc, par_ref)
            if not tgt_name:
                continue
            src_names: List[str] = []
            src_weights: List[float] = []
            for src_entry in raw_con["sources"]:
                sname = _resolve_ref_name(doc, src_entry["ref"])
                if sname:
                    src_names.append(sname)
                    src_weights.append(float(src_entry["weight"]))
            norm = _norm_constraint(
                {
                    **raw_con,
                    "target": tgt_name,
                    "target_id": f"{scope}:{raw_con['target_ref'] if raw_con['target_ref'][0] != '0' else raw_con['obj_ref']}",
                    "parent": par_name,
                    "enabled": enabled,
                    "active": active,
                    "global_weight": global_weight,
                    "source_names": src_names,
                    "source_weights": src_weights,
                }
            )
            if norm is not None:
                extracted.append(norm)

        for inst_id, inst_data in doc["pis"].items():
            par_node_id, par_node_guid = inst_data["parent_tf"]
            if filter_nodes is not None and not par_node_guid and par_node_id not in filter_nodes:
                continue
            if not par_node_guid and par_node_id in doc["tfs"] and not _transform_is_active(doc, par_node_id, mods):
                continue
            _src_fid, src_guid = inst_data["source"]
            if not src_guid or src_guid not in guid_map:
                continue
            pref_path = guid_map[src_guid]
            if pref_path.suffix.lower() != ".prefab" or not pref_path.is_file():
                continue
            _emit_doc_constraints(_get_doc(pref_path), mods=inst_data["mods"], filter_nodes=None, depth=depth + 1, scope=f"{scope}/{inst_id}")

    _emit_doc_constraints(root_doc, filter_nodes=allowed_nodes)
    return extracted


def _is_native_roll_bone(gtav_bone_name: str) -> bool:
    return gtav_bone_name in (
        "RB_L_ArmRoll",
        "RB_R_ArmRoll",
        "RB_L_ForeArmRoll",
        "RB_R_ForeArmRoll",
        "RB_L_ThighRoll",
        "RB_R_ThighRoll",
    )


def _constraint_signature(item: Dict[str, Any]) -> Tuple[Any, ...]:
    return (item.get("kind"), item.get("axes_mask"), item.get("global_weight"),
            tuple((str(src.get("name")).lower(), src.get("weight")) for src in item.get("sources") or ()))


def _collect_constraint(first: Dict[str, Dict[str, Any]], extra: Dict[str, List[Dict[str, Any]]], low: str,
                        item: Dict[str, Any]) -> None:
    """
    The first constraint of a bone decides what happens to it (solver, weight redirect or nothing). The other
    constraints of the same object (Position + Rotation) only ride on its solver: letting one take over when the
    first is unusable moved the breast weights onto the pelvis (a skipped Position followed by a Rotation).
    """
    head = first.setdefault(low, item)
    if head is item or "scale" in (head["kind"], item["kind"]):
        return
    if (item.get("target_path"), item.get("target_id")) != (head.get("target_path"), head.get("target_id")):
        return
    known = {_constraint_signature(other) for other in [head] + extra.get(low, [])}
    if _constraint_signature(item) not in known:
        extra.setdefault(low, []).append(item)


def _parents_first(by_target: Dict[str, Dict[str, Any]], src_parents: Dict[str, str]) -> List[Tuple[str, Dict[str, Any]]]:
    """A constrained parent is planned before its children, so their new bones hang from its new bone."""
    def depth(name_low: str) -> int:
        seen: Set[str] = set()
        while name_low and name_low not in seen:
            seen.add(name_low)
            name_low = str(by_target.get(name_low, {}).get("parent") or src_parents.get(name_low, "")).strip().lower()
        return len(seen & set(by_target))

    return sorted(by_target.items(), key=lambda pair: depth(pair[0]))


def _allocated_above(name: str, src_parents: Dict[str, str], allocated: Dict[str, str], pb_map: Dict[str, str],
                     resolve: Callable[[str], str]) -> Optional[str]:
    """The new constraint bone at `name` or above it, through plain bones that collapse into the same ped bone."""
    anchor = resolve(name)
    for _step in range(16):
        low = str(name or "").strip().lower()
        if low in allocated:
            return allocated[low]
        if not low or low in pb_map or resolve(name) != anchor:
            break
        name = src_parents.get(low, "")
    return None


def plan_constraints_for_rig(
    constraints: Sequence[Dict[str, Any]],
    src_parent_lookup: Dict[str, str],
    pb_bone_map_lower: Dict[str, str],
    resolve_bone_func: Callable[[str], str],
    target_bones: Set[str],
    used_custom_bones: int,
    max_custom_bones: int,
    compute_tag_func: Callable[[str], int],
    vanilla_tags: Set[int],
    custom_bone_budget_active: bool = True,
    armature_bones_lower: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """
    Plan runtime constraints and zero-bone weight redirections for one avatar rig.
    """
    target_lower = {name.lower(): name for name in target_bones}
    used_tags: Set[int] = set(vanilla_tags) | {compute_tag_func(name) for name in target_bones}
    used_names_lower: Set[str] = set(target_lower.keys())
    spare_budget = max(0, int(max_custom_bones) - int(used_custom_bones)) if custom_bone_budget_active else 0

    by_target_low: Dict[str, Dict[str, Any]] = {}
    _humanoid_keys = {
        "hips", "pelvis", "spine", "chest", "upperchest", "neck", "head",
        "leftshoulder", "leftupperarm", "leftlowerarm", "lefthand",
        "rightshoulder", "rightupperarm", "rightlowerarm", "righthand",
        "leftupperleg", "leftlowerleg", "leftfoot", "lefttoes",
        "rightupperleg", "rightlowerleg", "rightfoot", "righttoes",
    }

    def _is_known_source_bone(src_name: str) -> bool:
        low = str(src_name or "").strip().lower()
        if low in pb_bone_map_lower:
            return True
        norm_key = modular_avatar_helper.normalize_bone_match_key(src_name)
        if norm_key in _humanoid_keys:
            return True
        if armature_bones_lower is not None and low not in armature_bones_lower:
            return False
        direct = resolve_bone_func(src_name)
        return bool(direct and direct != "SKEL_Pelvis")

    raw_by_target: Dict[str, Dict[str, Any]] = {}
    extra_by_target: Dict[str, List[Dict[str, Any]]] = {}
    for item in constraints:
        if not item.get("enabled", True) or not item.get("active", True):
            continue
        if float(item.get("global_weight", 0.0)) <= 1e-4:
            continue
        active_srcs = [src for src in item.get("sources") or () if float(src.get("weight", 0.0)) > 1e-4]
        if not active_srcs:
            continue
        tgt_low = str(item["target"]).strip().lower()
        _collect_constraint(raw_by_target, extra_by_target, tgt_low, dict(item, sources=active_srcs))
    def _known_sources(item: Dict[str, Any]) -> List[Dict[str, Any]]:
        return [
            src for src in item["sources"]
            if _is_known_source_bone(src["name"]) or str(src["name"]).strip().lower() in raw_by_target
        ]

    for tgt_low, item in raw_by_target.items():
        valid_srcs = _known_sources(item)
        if valid_srcs:
            by_target_low[tgt_low] = dict(item, sources=valid_srcs)
    for tgt_low, others in extra_by_target.items():
        extra_by_target[tgt_low] = [dict(other, sources=_known_sources(other)) for other in others if _known_sources(other)]

    allocated_bones: List[Dict[str, Any]] = []
    allocated_map_lower: Dict[str, str] = {}
    runtime_candidates: List[Tuple[str, str, Dict[str, Any]]] = []
    weight_redirect_queue: List[Tuple[str, Dict[str, Any]]] = []

    def _needs_dedicated_pivot(item: Dict[str, Any]) -> bool:
        kind = item["kind"]
        if kind == "scale":
            return False
        if kind in ("aim", "lookat", "position"):
            return True
        if kind == "rotation" and (int(item.get("axes_mask", 63)) & 56) != 56:
            return True
        return bool(item.get("solve_local"))

    def _alloc_constraint_bone(src_name: str, parent_gtav: str) -> Optional[str]:
        nonlocal spare_budget
        if spare_budget <= 0:
            return None
        stem = re.sub(r"[^A-Za-z0-9_]+", "_", src_name).strip("_")[:18] or "Con"
        cand = f"PB_CN_{stem}"
        suffix = 0
        while cand.lower() in used_names_lower or compute_tag_func(cand) in used_tags:
            suffix += 1
            cand = f"PB_CN_{stem[:14]}_{suffix}"
        spare_budget -= 1
        used_names_lower.add(cand.lower())
        used_tags.add(compute_tag_func(cand))
        target_bones.add(cand)
        target_lower[cand.lower()] = cand
        allocated_bones.append({"src_name": src_name, "name": cand, "parent": parent_gtav})
        allocated_map_lower[src_name.lower()] = cand
        return cand

    for tgt_low, item in _parents_first(by_target_low, src_parent_lookup):
        if item["kind"] == "scale":
            continue
        pb_hit = pb_bone_map_lower.get(tgt_low)
        # the game animates the ped's own skeleton: a solver on SKEL_Pelvis turned the hips by half the left thigh
        if pb_hit and pb_hit.startswith(("SKEL_", "RB_")):  # the game animates both
            continue
        stack = [item] + extra_by_target.get(tgt_low, [])
        if pb_hit and pb_hit.lower() in target_lower:
            runtime_candidates.extend((pb_hit, tgt_low, entry) for entry in stack)
            continue
        direct_hit = resolve_bone_func(item["target"])
        if direct_hit and _is_native_roll_bone(direct_hit):
            continue
        in_armature = True if armature_bones_lower is None else (tgt_low in armature_bones_lower)
        if in_armature and _needs_dedicated_pivot(item) and spare_budget > 0:
            par_name = item.get("parent") or src_parent_lookup.get(tgt_low, "")
            par_gtav = (
                _allocated_above(par_name, src_parent_lookup, allocated_map_lower, pb_bone_map_lower, resolve_bone_func)
                or pb_bone_map_lower.get(par_name.lower())
                or resolve_bone_func(par_name)
                or "SKEL_Pelvis"
            )
            if par_gtav.lower() not in target_lower:
                par_gtav = "SKEL_Pelvis"
            created = _alloc_constraint_bone(item["target"], par_gtav)
            if created is not None:
                runtime_candidates.extend((created, tgt_low, entry) for entry in stack)
                continue
        weight_redirect_queue.append((tgt_low, item))

    raw_weights: Dict[str, Dict[str, float]] = {}

    def _expand_bone(bone_low: str, visiting: Set[str]) -> Dict[str, float]:
        if bone_low in raw_weights:
            return raw_weights[bone_low]
        if bone_low in visiting:
            return {}
        if bone_low in allocated_map_lower:
            res = {allocated_map_lower[bone_low]: 1.0}
            raw_weights[bone_low] = res
            return res
        pb_hit = pb_bone_map_lower.get(bone_low)
        if pb_hit and pb_hit.lower() in target_lower:
            res = {pb_hit: 1.0}
            raw_weights[bone_low] = res
            return res
        item = by_target_low.get(bone_low)
        if item is None or item["kind"] == "scale":
            parent_low = src_parent_lookup.get(bone_low, "").lower()
            resolved_direct = resolve_bone_func(bone_low)
            if resolved_direct and _is_native_roll_bone(resolved_direct):
                return {resolved_direct: 1.0}
            if parent_low and modular_avatar_helper.normalize_bone_match_key(bone_low) not in {
                "hips", "spine", "chest", "upperchest", "neck", "head",
                "leftshoulder", "leftupperarm", "leftlowerarm", "lefthand",
                "rightshoulder", "rightupperarm", "rightlowerarm", "righthand",
                "leftupperleg", "leftlowerleg", "leftfoot", "lefttoes",
                "rightupperleg", "rightlowerleg", "rightfoot", "righttoes",
            }:
                if parent_low in by_target_low:
                    inherited = _expand_bone(parent_low, visiting | {bone_low})
                    if inherited:
                        raw_weights[bone_low] = inherited
                        return inherited
            fallback = resolved_direct if resolved_direct and resolved_direct.lower() in target_lower else "SKEL_Pelvis"
            return {fallback: 1.0}

        visiting_next = visiting | {bone_low}
        global_wgt = max(0.0, min(1.0, float(item.get("global_weight", 1.0))))
        srcs = item.get("sources") or ()
        src_sum = sum(max(0.0, float(src["weight"])) for src in srcs)
        par_src_name = item.get("parent") or src_parent_lookup.get(bone_low, "")
        par_dist = _expand_bone(par_src_name.lower(), visiting_next) if par_src_name else {"SKEL_Pelvis": 1.0}
        parent_share = max(0.0, 1.0 - global_wgt * min(1.0, src_sum))
        combined: Dict[str, float] = {}
        for tgt_bone, val in par_dist.items():
            if parent_share * val > 1e-4:
                combined[tgt_bone] = combined.get(tgt_bone, 0.0) + parent_share * val
        denom = max(1.0, src_sum)
        src_scale = (global_wgt * min(1.0, src_sum)) / max(1e-6, denom * min(1.0, src_sum)) if src_sum > 1e-6 else 0.0
        for src in srcs:
            src_weight = max(0.0, float(src["weight"]))
            if src_weight <= 1e-4:
                continue
            src_dist = _expand_bone(str(src["name"]).strip().lower(), visiting_next)
            for tgt_bone, val in src_dist.items():
                add_wgt = src_scale * src_weight * val
                if add_wgt > 1e-4:
                    combined[tgt_bone] = combined.get(tgt_bone, 0.0) + add_wgt
        tot = sum(combined.values())
        if tot > 1e-6:
            top4 = sorted(combined.items(), key=lambda pair: -pair[1])[:4]
            top_tot = sum(val for _key, val in top4) or 1.0
            res = {key: val / top_tot for key, val in top4}
        else:
            res = dict(par_dist)
        raw_weights[bone_low] = res
        return res

    weight_splits: Dict[str, Dict[str, float]] = {}
    for tgt_low, _item in weight_redirect_queue:
        dist = _expand_bone(tgt_low, set())
        if len(dist) > 1 or (len(dist) == 1 and next(iter(dist.keys())) != resolve_bone_func(tgt_low)):
            weight_splits[tgt_low] = dist
    for src_low in list(src_parent_lookup.keys()):
        if src_low in weight_splits or src_low in by_target_low or src_low in pb_bone_map_lower or src_low in allocated_map_lower:
            continue
        cur = src_parent_lookup.get(src_low, "").lower()
        for _step in range(8):
            if not cur or cur in pb_bone_map_lower or cur in allocated_map_lower:
                break
            if cur in weight_splits:
                weight_splits[src_low] = dict(weight_splits[cur])
                break
            if resolve_bone_func(cur) != resolve_bone_func(src_low):
                break
            cur = src_parent_lookup.get(cur, "").lower()

    return {
        "allocated_bones": allocated_bones,
        "allocated_map_lower": allocated_map_lower,
        "runtime_candidates": runtime_candidates,
        "weight_splits": weight_splits,
    }


def _mat_to_pos_quat(mat: Any) -> Tuple[Tuple[float, float, float], Tuple[float, float, float, float]]:
    loc = mat.to_translation()
    quat = mat.to_quaternion().normalized()
    return (float(loc.x), float(loc.y), float(loc.z)), (float(quat.x), float(quat.y), float(quat.z), float(quat.w))


def build_constraint_runtime_records(
    runtime_candidates: Sequence[Tuple[str, str, Dict[str, Any]]],
    ped_name: str,
    ped_armature: Any,
    pb_bone_map_lower: Dict[str, str],
    allocated_map_lower: Dict[str, str],
    resolve_bone_func: Callable[[str], str],
    compute_tag_func: Callable[[str], int],
    ini_bone_tags: Dict[str, int],
) -> List[Dict[str, Any]]:
    """Build topologically ordered `[Constraint_<idx>]` INI records using exact GTA V skeleton rest matrices."""
    if not runtime_candidates or ped_armature is None:
        return []
    bones = ped_armature.data.bones
    records: List[Dict[str, Any]] = []
    con_targets_set = {gtav_bone for gtav_bone, _src_low, _item in runtime_candidates}

    def _tag_of(gtav_name: str) -> int:
        if gtav_name in ini_bone_tags:
            return int(ini_bone_tags[gtav_name])
        bobj = bones.get(gtav_name)
        if bobj is not None and hasattr(bobj, "bone_properties"):
            tag_val = int(getattr(bobj.bone_properties, "tag", 0) or 0)
            if tag_val > 0:
                return tag_val
        return int(compute_tag_func(gtav_name))

    def _resolve_gtav(src_name: str) -> Optional[str]:
        low = str(src_name or "").strip().lower()
        cand = allocated_map_lower.get(low) or pb_bone_map_lower.get(low) or resolve_bone_func(src_name)
        return cand if cand and cand in bones else None

    for gtav_name, _src_low, item in runtime_candidates:
        bobj = bones.get(gtav_name)
        if bobj is None or bobj.parent is None:
            continue
        pobj = bobj.parent
        local_mat = pobj.matrix_local.inverted() @ bobj.matrix_local
        local_pos, local_rot = _mat_to_pos_quat(local_mat)
        obj_pos, obj_rot = _mat_to_pos_quat(bobj.matrix_local)

        src_entries: List[Dict[str, Any]] = []
        for src in item.get("sources") or ():
            if len(src_entries) == 8:  # kMaxConstraintSources in the ASI
                break
            if float(src["weight"]) <= 1e-4:
                continue
            src_gtav = _resolve_gtav(src["name"])
            if not src_gtav or src_gtav == gtav_name:
                continue
            sobj = bones.get(src_gtav)
            if sobj is None:
                continue
            src_obj_pos, src_obj_rot = _mat_to_pos_quat(sobj.matrix_local)
            if sobj.parent is not None:
                src_loc_mat = sobj.parent.matrix_local.inverted() @ sobj.matrix_local
                _unused, src_loc_rot = _mat_to_pos_quat(src_loc_mat)
            else:
                src_loc_rot = src_obj_rot
            src_entries.append(
                {
                    "name": src_gtav,
                    "tag": _tag_of(src_gtav),
                    "weight": float(src["weight"]),
                    "rest_obj_pos": src_obj_pos,
                    "rest_obj_rot": src_obj_rot,
                    "rest_local_rot": src_loc_rot,
                    "parent_tag": _tag_of(sobj.parent.name) if sobj.parent is not None else 0,
                }
            )
        if not src_entries:
            continue

        aim_raw = item.get("aim_axis", (0.0, 0.0, 1.0))
        aim_len = math.sqrt(aim_raw[0] ** 2 + aim_raw[1] ** 2 + aim_raw[2] ** 2) or 1.0
        aim_pos = src_entries[0]["rest_obj_pos"]
        if item["kind_id"] in (3, 4) and len(src_entries) > 1:
            total = sum(entry["weight"] for entry in src_entries)
            aim_pos = tuple(sum(entry["rest_obj_pos"][axis] * entry["weight"] for entry in src_entries) / total
                            for axis in range(3))
        diff_x, diff_y, diff_z = (aim_pos[axis] - obj_pos[axis] for axis in range(3))
        dlen = math.sqrt(diff_x * diff_x + diff_y * diff_y + diff_z * diff_z)
        aim_dir = (diff_x / dlen, diff_y / dlen, diff_z / dlen) if dlen > 1e-4 else (
            aim_raw[0] / aim_len, aim_raw[1] / aim_len, aim_raw[2] / aim_len
        )

        records.append(
            {
                "model": ped_name,
                "name": gtav_name,
                "tag": _tag_of(gtav_name),
                "parent_name": pobj.name,
                "parent_tag": _tag_of(pobj.name),
                "kind": int(item["kind_id"]),
                "global_weight": float(item["global_weight"]),
                "axes_mask": int(item["axes_mask"]),
                "solve_local": bool(item.get("solve_local", False)),
                "rest_local_pos": local_pos,
                "rest_local_rot": local_rot,
                "rest_obj_pos": obj_pos,
                "rest_obj_rot": obj_rot,
                "aim_dir_obj": aim_dir,
                "sources": src_entries,
            }
        )

    by_name: Dict[str, List[Dict[str, Any]]] = {}
    for rec in records:  # the solver stacks the records of one bone, so they stay together
        by_name.setdefault(rec["name"], []).append(rec)
    ordered: List[Dict[str, Any]] = []
    visited: Set[str] = set()
    active_stack: Set[str] = set()

    def _visit(rname: str) -> None:
        if rname in visited or rname in active_stack:
            return
        active_stack.add(rname)
        for src_name in [src["name"] for rec in by_name[rname] for src in rec["sources"]]:
            if src_name in by_name and src_name in con_targets_set:
                _visit(src_name)
        active_stack.remove(rname)
        visited.add(rname)
        ordered.extend(by_name[rname])

    for name in by_name:
        _visit(name)
    return ordered


def _remap_bone_parent(
    parent_name: str,
    src_parent_lookup: Dict[str, str],
    resolve_bone_func: Callable[[str], str],
    pb_bone_map_lower: Dict[str, str],
    allocated_map_lower: Dict[str, str],
    target_lower: Dict[str, str],
) -> str:
    cur = parent_name
    for _step in range(16):
        if not cur:
            break
        low = cur.strip().lower()
        cand = allocated_map_lower.get(low) or pb_bone_map_lower.get(low) or resolve_bone_func(cur)
        if cand and cand.lower() in target_lower:
            return target_lower[cand.lower()]
        cur = src_parent_lookup.get(low, "")
    return "SKEL_Pelvis"


def prepare_blender_constraint_plan(
    manifest: Dict[str, Any],
    project_paths: Any,
    src_armature: Any,
    ped_armature: Any,
    pb_bone_map_lower: Dict[str, str],
    pb_chain_specs: Sequence[Tuple[str, str, Sequence[str], Sequence[str]]],
    target_bones: Set[str],
    eye_blink_mode: str,
    ped_format: str,
    resolve_bone_func: Callable[[str], str],
) -> Dict[str, Any]:
    """Extract constraints and plan weight redirection + custom constraint bones for `universal_gtav_builder`."""
    import universal_gtav_rigging_layer as rig_layer

    anim_info = manifest.get("animator_runtime") if isinstance(manifest.get("animator_runtime"), dict) else {}
    ndmf_bake = anim_info.get("ndmf_bake") or manifest.get("ndmf_bake")
    scene_path = manifest.get("scene_or_prefab") or manifest.get("unity_scene") or ""
    assets_dir = manifest.get("assets_dir") or manifest.get("assets_root") or ""
    avatar_name = str(manifest.get("avatar_name") or "").strip()

    extracted = extract_unity_constraints(
        project_paths.to_host_path(scene_path) if scene_path else "",
        assets_root=project_paths.to_host_path(assets_dir) if assets_dir else None,
        avatar_name=avatar_name,
        ndmf_bake_path=project_paths.to_host_path(ndmf_bake) if ndmf_bake else None,
    )
    if not extracted:
        return {"extracted": [], "allocated_bones": [], "allocated_map_lower": {}, "runtime_candidates": [], "weight_splits": {}}

    src_parent_lookup = {
        bone_item.name.lower(): bone_item.parent.name for bone_item in src_armature.data.bones if bone_item.parent is not None
    }
    pb_bone_count = sum(len(spec[3]) for spec in pb_chain_specs)
    blink_enabled = str(eye_blink_mode).lower() != "off"
    blink_count = rig_layer.BLINK_BONE_COUNT if blink_enabled else 0
    if ped_format == "componentpeds":
        # Legacy flat manifests never needed a skeleton path at this stage.
        skel_yft = project_paths.to_host_path(manifest["skeleton_yft"]) if os.environ.get("VRC2GTAV_BUILD_GEN9") == "1" else None
        budget = rig_layer.component_ped_custom_bone_budget(blink_enabled, skel_yft, include_blink=True)
    else:
        skel_yft = project_paths.to_host_path(manifest["skeleton_yft"])
        budget = rig_layer.streamed_ped_custom_bone_budget(skel_yft, blink_enabled, include_blink=True)
    return {
        "extracted": extracted,
        **plan_constraints_for_rig(
            extracted,
            src_parent_lookup=src_parent_lookup,
            pb_bone_map_lower=pb_bone_map_lower,
            resolve_bone_func=resolve_bone_func,
            target_bones=target_bones,
            used_custom_bones=pb_bone_count + blink_count,
            max_custom_bones=budget,
            compute_tag_func=physbone_presets_layer.compute_gtav_bone_tag,
            vanilla_tags=physbone_presets_layer.VANILLA_RESERVED_BONE_TAGS,
            custom_bone_budget_active=True,
            armature_bones_lower={bone_item.name.lower() for bone_item in src_armature.data.bones},
        ),
    }


def accumulate_group_weight(
    vert_weight: Dict[str, float],
    raw_name_low: str,
    default_tgt_name: str,
    weight_val: float,
    weight_splits: Dict[str, Dict[str, float]],
) -> None:
    """Distribute one vertex group's weight using `weight_splits` or fall back to `default_tgt_name`."""
    split = weight_splits.get(raw_name_low)
    if not split:
        vert_weight[default_tgt_name] = vert_weight.get(default_tgt_name, 0.0) + weight_val
        return
    for tgt_bone, frac in split.items():
        weight_part = weight_val * frac
        if weight_part > 1e-4:
            vert_weight[tgt_bone] = vert_weight.get(tgt_bone, 0.0) + weight_part


def _close_over_custom_parents(needed_custom: Set[str], allocated_bones: Sequence[Dict[str, Any]]) -> None:
    """A used constraint bone needs every custom bone above it, or it is created under the wrong parent."""
    custom_parents = {spec["name"].lower(): spec["parent"].lower() for spec in allocated_bones}
    for name_low in list(needed_custom):
        parent_low = custom_parents.get(name_low)
        while parent_low in custom_parents and parent_low not in needed_custom:
            needed_custom.add(parent_low)
            parent_low = custom_parents[parent_low]


def warn_sync_node_limit(ped_name, chains, blinks, constraints):
    """Count records after pruning. Stacked constraints each need a snapshot entry."""
    if os.environ.get("VRC2GTAV_BUILD_GEN9") != "1":
        return
    nodes = sum(len(chain["bones"]) for chain in chains)
    lids = sum(len(profile["bones"]) for profile in blinks)
    total = nodes + lids + len(constraints) + 1
    if total > 256:
        print(f"[WARN] {ped_name}: {total} sync nodes exceed 256 ({nodes} chain bones, {lids} eyelids, "
              f"{len(constraints)} constraints, 1 mouth). Enhanced runtime sync will refuse this INI.", flush=True)


def finalize_in_blender_build(
    constraint_plan: Dict[str, Any],
    ped_name: str,
    src_armature: Any,
    ped_armature: Any,
    processed_objs: Sequence[Any],
    pb_bone_map_lower: Dict[str, str],
    physbone_chain_records: Sequence[Dict[str, Any]],
    resolve_bone_func: Callable[[str], str],
    target_bones: Set[str],
    scale_factor: float,
    z_offset: float,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Inject used custom constraint bones into `ped_armature` and emit runtime INI records."""
    import hand_skeleton_helper
    import mathutils
    import u2r_chain_joints

    if not constraint_plan or not constraint_plan.get("extracted"):
        return [], []

    active_vgroups_lower: Set[str] = set()
    for obj in processed_objs:
        vmap = {vgrp.index: vgrp.name.lower() for vgrp in obj.vertex_groups}
        for vtx in obj.data.vertices:
            for grp in vtx.groups:
                if grp.weight > 0.001 and grp.group in vmap:
                    active_vgroups_lower.add(vmap[grp.group])

    src_pose_lower = {pose_bone_item.name.lower(): pose_bone_item for pose_bone_item in src_armature.pose.bones}
    src_parent_lookup = {
        bone_item.name.lower(): bone_item.parent.name for bone_item in src_armature.data.bones if bone_item.parent is not None
    }
    allocated_map_lower = dict(constraint_plan.get("allocated_map_lower") or {})
    kept_custom_bones: List[Dict[str, Any]] = []
    target_lower = {bone_item.name.lower(): bone_item.name for bone_item in ped_armature.data.bones}

    def _gta_mat(src_bone_name: str) -> Optional[Any]:
        pose_bone = u2r_chain_joints.find_source_bone(src_pose_lower, src_bone_name)
        if pose_bone is None:
            return None
        world_mat = src_armature.matrix_world @ pose_bone.matrix
        loc = world_mat.to_translation()
        out = world_mat.to_quaternion().to_matrix().to_4x4()
        out.translation = mathutils.Vector((loc.x * scale_factor, loc.y * scale_factor, loc.z * scale_factor + z_offset))
        return out

    needed_custom = set(active_vgroups_lower)
    for _tgt, _low, item in constraint_plan.get("runtime_candidates") or ():
        for src in item.get("sources") or ():
            mapped = allocated_map_lower.get(str(src["name"]).strip().lower())
            if mapped:
                needed_custom.add(mapped.lower())

    _close_over_custom_parents(needed_custom, constraint_plan.get("allocated_bones") or ())

    for spec in constraint_plan.get("allocated_bones") or ():
        cname = spec["name"]
        if cname.lower() not in needed_custom:
            target_bones.discard(cname)
            continue
        world_mat = _gta_mat(spec["src_name"])
        if world_mat is None:
            target_bones.discard(cname)
            continue
        par_name = spec["parent"]
        if par_name.lower() not in target_lower:
            par_name = _remap_bone_parent(
                src_parent_lookup.get(spec["src_name"].lower(), ""),
                src_parent_lookup, resolve_bone_func, pb_bone_map_lower, allocated_map_lower, target_lower,
            )
        kept_custom_bones.append(
            {
                "name": cname,
                "parent_name": par_name,
                "world_matrix": world_mat,
                "length": 0.03,
                "tag": physbone_presets_layer.compute_gtav_bone_tag(cname),
            }
        )
        target_lower[cname.lower()] = cname

    if kept_custom_bones:
        hand_skeleton_helper.inject_custom_bones_into_blender_armature(
            ped_armature,
            kept_custom_bones,
            bone_tag_func=physbone_presets_layer.compute_gtav_bone_tag,
        )
        print(f"[Constraints] Injected {len(kept_custom_bones)} custom constraint bone(s) for {ped_name}", flush=True)

    ini_tags: Dict[str, int] = dict(physbone_presets_layer.PARENT_BONE_TAGS)
    for crec in physbone_chain_records:
        for bnode in crec.get("bones") or ():
            ini_tags[str(bnode["name"])] = int(bnode["tag"])
    for cspec in kept_custom_bones:
        ini_tags[str(cspec["name"])] = int(cspec["tag"])

    runtime_records = build_constraint_runtime_records(
        constraint_plan.get("runtime_candidates") or (),
        ped_name=ped_name,
        ped_armature=ped_armature,
        pb_bone_map_lower=pb_bone_map_lower,
        allocated_map_lower=allocated_map_lower,
        resolve_bone_func=resolve_bone_func,
        compute_tag_func=physbone_presets_layer.compute_gtav_bone_tag,
        ini_bone_tags=ini_tags,
    )
    splits_cnt = len(constraint_plan.get("weight_splits") or {})
    if runtime_records or splits_cnt:
        print(
            f"[Constraints] {ped_name}: {len(runtime_records)} runtime solver(s), "
            f"{splits_cnt} weight-redirected bone(s), {len(kept_custom_bones)} custom bone(s).",
            flush=True,
        )
    return kept_custom_bones, runtime_records
