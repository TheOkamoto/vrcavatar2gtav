"""
physbone_scene_extractor_layer.py
=================================
Layer 4 of 5 for VRChat VRCPhysBone support (`physbone_helper` architecture).

Traverses full Unity scenes (`.unity` + nested `PrefabInstance` + `Script`
components) to assemble active VRCPhysBone trees, resolve ancestor transforms,
attach Marshmallow overrides, prune orphans, and match extracted spokes to
template chain specs.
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
import u2r_morph_export

try:
    from physbone_presets_layer import (
        resolve_parent_bone_from_unity_chain,
    )
except ImportError:
    from common_tools.physbone_presets_layer import (
        resolve_parent_bone_from_unity_chain,
    )

try:
    from physbone_unity_fbx_layer import (
        _read_unity_meta_guid,
    _inspect_fbx_weights_detailed,
    _index_unity_asset_guids,
    _stream_parse_unity_physbone_doc,
    _collect_marshmallow_pb_overrides,
    _collect_linear_spokes,
    resolve_stripped_objects,
    )
except ImportError:
    from common_tools.physbone_unity_fbx_layer import (
        _read_unity_meta_guid,
    _inspect_fbx_weights_detailed,
    _index_unity_asset_guids,
    _stream_parse_unity_physbone_doc,
    _collect_marshmallow_pb_overrides,
    _collect_linear_spokes,
    resolve_stripped_objects,
    )

def _other_physbone_roots(
    document: Dict[str, Any], transform_of: Dict[str, str], own_root_id: str
) -> Set[str]:
    """Transforms other PhysBone components start at: a head-wide component must not claim those strands again."""
    roots: Set[str] = set()
    for component in document["pbs"].values():
        root_ref = component.get("root_tf")
        game_object_ref = component.get("go") or ("0",)
        roots.add(root_ref[0] if root_ref and root_ref[0] != "0" else transform_of.get(game_object_ref[0], ""))
    return roots - {own_root_id, ""}


def _strands_under_head(spokes: Sequence[List[str]], all_desc: Sequence[str]) -> Tuple[List[List[str]], List[str]]:
    """A PhysBone on a `Head` bone (a hair armature's own root) never turns the head: its children are the strands."""
    face = regex_module.compile(r"(?i)^(left|right)?[_ .]?(eye|jaw)([_ .]?[lr])?$")
    strands = [list(spoke[1:] if str(spoke[0]).strip().lower() == "head" else spoke) for spoke in spokes if spoke]
    return (
        [strand for strand in strands if strand and not face.match(str(strand[0]).strip())],
        [name for name in all_desc if str(name).strip().lower() != "head"],
    )


def extract_unity_scene_physbones(
    unity_path: Union[str, Path],
    avatar_name: Optional[str] = None,
    unity_assets_root: Optional[Union[str, Path]] = None,
    fbx_paths: Sequence[Union[str, Path]] = (),
    fallback_prefab_paths: Sequence[Union[str, Path]] = (),
    include_marshmallow_pb: bool = False,
    character_hints: Sequence[str] = (),
    excluded_meshes: Sequence[str] = (),
    active_meshes: Sequence[str] = (),
    prune_orphaned: bool = True,
    precomputed_ma_plan: Optional[Dict[str, Any]] = None,
    verbose: bool = False,
) -> Dict[str, Any]:
    """
    Fast, general O(N) VRChat Unity scene & nested-prefab VRCPhysBone extractor.

    Resolves direct `VRCPhysBone` (`fileID == 1661641543`, excluding colliders `-1631200402`),
    child `PrefabInstance` hierarchies (`m_SourcePrefab` + `m_Modification` active/tag/property overrides,
    `m_RemovedGameObjects`, and `m_RemovedComponents`), `.fbx.meta` recycle names, `ignoreTransforms`,
    Marshmallow PB presets, and prunes orphaned/unused PhysBones (e.g. old dress PhysBones whose
    meshes were disabled, toggled off via Modular Avatar, deleted, or stripped of active weights).
    """
    resolved_unity = Path(unity_path)
    if not resolved_unity.is_file():
        return {
            "loaded": False,
            "chains": [],
            "marshmallow_breasts": [],
            "orphaned_physbones": [],
            "excluded_meshes": [],
            "warnings": [f"Missing Unity file: {resolved_unity}"],
        }

    if verbose:
        print(f"[PhysBones] Scanning Unity scene {resolved_unity.name} ({avatar_name or 'auto'})...", flush=True)

    def _with_nested_bones(document: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Path]]:
        sources = {(item.get("source_prefab") or ("", ""))[1] for item in document["pis"].values()} - {""}
        found = _index_unity_asset_guids(
            unity_assets_root, sources, seed_files=[resolved_unity] + list(fbx_paths) + list(fallback_prefab_paths),
            character_hints=list(character_hints),
        ) if sources else {}
        return resolve_stripped_objects(document, found), found

    scene_doc, scene_sources = _with_nested_bones(_stream_parse_unity_physbone_doc(resolved_unity))
    doc_cache: Dict[Path, Dict[str, Any]] = {resolved_unity: scene_doc}

    # Find target avatar root Transform
    root_transform_id: Optional[str] = None
    selected_name = str(avatar_name or "").strip()
    top_roots: List[Tuple[str, str]] = []
    for transform_id, transform_data in scene_doc["tfs"].items():
        father_ref = transform_data.get("father")
        if not father_ref or father_ref[0] == "0":
            game_object_ref = transform_data.get("go")
            game_object_name = scene_doc["gos"].get(game_object_ref[0], {}).get("name", "") if game_object_ref else ""
            top_roots.append((transform_id, game_object_name))

    if selected_name:
        for transform_id, game_object_name in top_roots:
            if game_object_name == selected_name:
                root_transform_id = transform_id
                break
        if root_transform_id is None:
            for transform_id, transform_data in scene_doc["tfs"].items():
                game_object_ref = transform_data.get("go")
                game_object_name = scene_doc["gos"].get(game_object_ref[0], {}).get("name", "") if game_object_ref else ""
                if game_object_name == selected_name:
                    root_transform_id = transform_id
                    break
    # An instance at scene level need not have a named Transform in the scene at all.
    root_instance_id = None
    missing_selected_prefab = False
    if root_transform_id is None and (selected_name or not any(name for _, name in top_roots)):
        for instance_id, instance in scene_doc["pis"].items():
            if (instance.get("parent_tf") or ("0",))[0] != "0":
                continue
            guid = (instance.get("source_prefab") or ("", ""))[1]
            source = scene_sources.get(guid)
            if not source or not source.is_file():
                if selected_name and any(mod.get("path") == "m_Name" and mod.get("value") == selected_name
                                         for mod in instance["mods"]):
                    missing_selected_prefab = True
                continue
            if source.suffix.lower() != ".prefab":
                continue
            prefab = _stream_parse_unity_physbone_doc(source)
            root_object_id = next((transform_node["go"][0] for transform_node in prefab["tfs"].values()
                            if transform_node.get("go") and (transform_node.get("father") or ("0",))[0] == "0"), None)
            if not root_object_id:
                continue
            name = prefab["gos"].get(root_object_id, {}).get("name", "")
            for mod in instance["mods"]:
                if mod.get("path") == "m_Name" and mod.get("target") in ((root_object_id, guid), (root_object_id, "")):
                    name = mod.get("value", "")
            if name and (name == selected_name or not selected_name):
                root_instance_id, selected_name = instance_id, name
                break
    if root_transform_id is None and root_instance_id is None and top_roots and not missing_selected_prefab:
        # Prefer first root matching hints
        hint_lows = [str(hint_item).strip().lower() for hint_item in character_hints if str(hint_item).strip()]
        for transform_id, game_object_name in top_roots:
            if any(hint_tok in game_object_name.lower() for hint_tok in hint_lows):
                root_transform_id = transform_id
                selected_name = game_object_name
                break
        if root_transform_id is None:
            root_transform_id, selected_name = top_roots[0]

    if root_transform_id is None and root_instance_id is None:
        return {
            "loaded": False,
            "chains": [],
            "marshmallow_breasts": [],
            "orphaned_physbones": [],
            "excluded_meshes": [],
            "warnings": [f"Missing source prefab for {selected_name}" if missing_selected_prefab else "Avatar root transform not found"],
        }

    children_tfs: Dict[str, List[str]] = {}
    children_pis: Dict[str, List[str]] = {}
    transforms_by_prefab_instance: Dict[str, List[str]] = {}
    for transform_id, transform_data in scene_doc["tfs"].items():
        father_ref = transform_data.get("father")
        if father_ref and father_ref[0] != "0":
            children_tfs.setdefault(father_ref[0], []).append(transform_id)
        prefab_instance_ref = transform_data.get("pi")
        if prefab_instance_ref and prefab_instance_ref[0] != "0":
            transforms_by_prefab_instance.setdefault(prefab_instance_ref[0], []).append(transform_id)
    for prefab_instance_id, prefab_instance_data in scene_doc["pis"].items():
        ptf_ref = prefab_instance_data.get("parent_tf")
        if ptf_ref and ptf_ref[0] != "0":
            children_pis.setdefault(ptf_ref[0], []).append(prefab_instance_id)

    visited_tfs: Set[str] = set()
    visited_pis: Set[str] = set()
    if root_instance_id is not None:
        visited_pis.add(root_instance_id)
        bfs_queue = collections_module.deque(transforms_by_prefab_instance.get(root_instance_id, ()))
    else:
        bfs_queue = collections_module.deque([root_transform_id])
    while bfs_queue:
        cur_transform = bfs_queue.popleft()
        if cur_transform in visited_tfs:
            continue
        visited_tfs.add(cur_transform)
        for child_transform in children_tfs.get(cur_transform, []):
            bfs_queue.append(child_transform)
        for child_prefab_instance in children_pis.get(cur_transform, []):
            if child_prefab_instance not in visited_pis:
                visited_pis.add(child_prefab_instance)
                for transform_id in transforms_by_prefab_instance.get(child_prefab_instance, []):
                    if transform_id not in visited_tfs:
                        bfs_queue.append(transform_id)

    # Collect GUIDs needed from PIs, SkinnedMeshRenderers, and FBX/prefab refs
    needed_guids: Set[str] = set()
    for prefab_instance_id in visited_pis:
        prefab_instance_entry = scene_doc["pis"][prefab_instance_id]
        stripped_prefab_ref = prefab_instance_entry.get("source_prefab")
        if stripped_prefab_ref and stripped_prefab_ref[1]:
            needed_guids.add(stripped_prefab_ref[1])
        for mod_item in prefab_instance_entry.get("mods", []):
            obj_ref = mod_item.get("objref")
            if obj_ref and obj_ref[1]:
                needed_guids.add(obj_ref[1])
            tgt_ref = mod_item.get("target")
            if tgt_ref and tgt_ref[1]:
                needed_guids.add(tgt_ref[1])
        for rem_item in list(prefab_instance_entry.get("removed_gos", ())) + list(prefab_instance_entry.get("removed_comps", ())):
            if rem_item and rem_item[1]:
                needed_guids.add(rem_item[1])
    for transform_id in visited_tfs:
        src_ref = scene_doc["tfs"][transform_id].get("src")
        if src_ref and src_ref[1]:
            needed_guids.add(src_ref[1])
    for smr_data in scene_doc.get("smrs", {}).values():
        mesh_ref = smr_data.get("mesh")
        if mesh_ref and mesh_ref[1]:
            needed_guids.add(mesh_ref[1])

    guid_map = _index_unity_asset_guids(
        unity_assets_root,
        needed_guids,
        seed_files=[resolved_unity] + list(fbx_paths) + list(fallback_prefab_paths),
        character_hints=list(character_hints) + ([selected_name] if selected_name else []),
    )

    try:
        import unity_scene_helper
    except ImportError:
        unity_scene_helper = None
    fbx_name_cache: Dict[Path, Dict[str, str]] = {}

    def _get_doc(doc_path: Path) -> Dict[str, Any]:
        if doc_path not in doc_cache:
            doc_cache[doc_path], _ = _with_nested_bones(_stream_parse_unity_physbone_doc(doc_path))
        return doc_cache[doc_path]

    # Index any extra mesh FBX GUIDs declared inside visited child .prefab documents
    extra_prefab_guids: Set[str] = set()
    for prefab_instance_id in visited_pis:
        stripped_prefab_ref = scene_doc["pis"][prefab_instance_id].get("source_prefab")
        if not stripped_prefab_ref or not stripped_prefab_ref[1]:
            continue
        cand_pref = guid_map.get(stripped_prefab_ref[1])
        if cand_pref and cand_pref.is_file() and cand_pref.suffix.lower() == ".prefab":
            pref_doc_scan = _get_doc(cand_pref)
            for smr_item in pref_doc_scan.get("smrs", {}).values():
                nested_mesh_ref = smr_item.get("mesh")
                if nested_mesh_ref and nested_mesh_ref[1] and nested_mesh_ref[1] not in guid_map:
                    extra_prefab_guids.add(nested_mesh_ref[1])
    if extra_prefab_guids:
        guid_map.update(
            _index_unity_asset_guids(
                unity_assets_root,
                extra_prefab_guids,
                seed_files=[resolved_unity] + list(fbx_paths) + list(fallback_prefab_paths),
                character_hints=character_hints,
            )
        )

    def _resolve_fbx_node_name(asset_path: Path, node_fid: str) -> str:
        if not asset_path or not asset_path.is_file() or not node_fid:
            return ""
        low_suf = asset_path.suffix.lower()
        if low_suf == ".fbx" and unity_scene_helper is not None:
            if asset_path not in fbx_name_cache:
                fbx_name_cache[asset_path] = unity_scene_helper._load_prefab_file_id_names(asset_path)
            return str(fbx_name_cache[asset_path].get(node_fid, "") or "")
        if low_suf == ".prefab":
            ext_doc = _get_doc(asset_path)
            ext_transform = ext_doc["tfs"].get(node_fid)
            if ext_transform and ext_transform.get("go"):
                return str(ext_doc["gos"].get(ext_transform["go"][0], {}).get("name", "") or "")
            ext_game_object = ext_doc["gos"].get(node_fid)
            if ext_game_object:
                return str(ext_game_object.get("name", "") or "")
        return ""

    def _resolve_transform_name(doc_obj: Dict[str, Any], transform_id: str) -> str:
        transform_entry = doc_obj["tfs"].get(transform_id)
        if not transform_entry:
            return ""
        game_object_ref = transform_entry.get("go")
        if game_object_ref:
            game_object_entry = doc_obj["gos"].get(game_object_ref[0])
            if game_object_entry and game_object_entry.get("name"):
                return str(game_object_entry["name"])
        src_ref = transform_entry.get("src")
        if src_ref and src_ref[1]:
            fbx_asset_path = guid_map.get(src_ref[1])
            if fbx_asset_path and fbx_asset_path.is_file():
                resolved_name = _resolve_fbx_node_name(fbx_asset_path, src_ref[0])
                if resolved_name:
                    return resolved_name
        return ""

    def _is_scene_transform_active(transform_id: str) -> bool:
        cur_id = transform_id
        while cur_id and cur_id != "0" and cur_id != root_transform_id:
            transform_entry = scene_doc["tfs"].get(cur_id)
            if not transform_entry:
                break
            game_object_ref = transform_entry.get("go")
            if game_object_ref:
                game_object_entry = scene_doc["gos"].get(game_object_ref[0])
                if game_object_entry:
                    switched_off = game_object_entry.get("active") is False and str(game_object_entry.get("name", "")).strip().lower() not in awake_lower
                    if switched_off or game_object_entry.get("tag") == "EditorOnly":
                        return False
            father_ref = transform_entry.get("father")
            cur_id = father_ref[0] if father_ref else ""
        return True

    def _scene_ancestor_names(transform_id: str) -> List[str]:
        ancestors: List[str] = []
        cur_id = transform_id
        for _step in range(32):
            transform_entry = scene_doc["tfs"].get(cur_id)
            if not transform_entry:
                break
            father_ref = transform_entry.get("father")
            cur_id = father_ref[0] if father_ref else ""
            if not cur_id or cur_id == "0":
                break
            anc_name = _resolve_transform_name(scene_doc, cur_id)
            if anc_name:
                ancestors.append(anc_name)
        return ancestors

    # Identify disabled / replaced / MA-toggled-off / deleted old outfit meshes and removed overrides
    excluded_meshes_lower: Set[str] = {
        str(name_item).strip().lower() for name_item in excluded_meshes if str(name_item).strip()
    }
    active_scene_meshes_lower: Set[str] = {
        str(name_item).strip().lower() for name_item in active_meshes if str(name_item).strip()
    }
    active_mesh_fbx_guids: Set[str] = set()
    opaque_fbx_prefab_guids: Set[str] = set()
    ma_active_by_fbx_norm: Dict[str, Set[str]] = {}
    ma_discovered_fbxs: List[Path] = []
    orphaned_physbones: List[Dict[str, Any]] = []
    orphaned_seen_keys: Set[Tuple[str, str]] = set()

    def _record_orphan(root_name_str: str, reason_tok: str, parent_bone_str: str = "SKEL_Pelvis") -> None:
        clean_root = str(root_name_str or "").strip() or "unknown"
        dedup_key = (clean_root.lower(), reason_tok)
        if dedup_key in orphaned_seen_keys:
            return
        orphaned_seen_keys.add(dedup_key)
        orphaned_physbones.append(
            {
                "root_bone": clean_root,
                "parent_bone": parent_bone_str,
                "reason": reason_tok,
            }
        )

    def _is_fallback_hair_protected(mesh_name: str) -> bool:
        return bool(fallback_prefab_paths) and "hair" in str(mesh_name).lower()

    try:
        import modular_avatar_helper as ma_helper
    except ImportError:
        ma_helper = None

    if isinstance(precomputed_ma_plan, dict) and precomputed_ma_plan.get("loaded"):
        ma_plan = precomputed_ma_plan
    elif ma_helper is not None:
        try:
            ma_plan = ma_helper.build_modular_avatar_bake_plan(
                resolved_unity,
                avatar_name=selected_name or avatar_name or None,
                assets_root=unity_assets_root,
                character_hints=character_hints,
                resolve_materials=False,
            )
        except Exception:
            ma_plan = {}
    else:
        ma_plan = {}

    woken_lower = u2r_morph_export.woken_names(ma_plan)  # hidden on load, the menu can show it
    awake_lower = woken_lower | u2r_morph_export.shown_names(ma_plan)  # read even if the scene stores it off
    if isinstance(ma_plan, dict) and ma_plan.get("loaded"):
        for dis_mesh in ma_plan.get("disabled_meshes", ()):
            low_mesh = str(dis_mesh).strip().lower()
            if low_mesh and not _is_fallback_hair_protected(low_mesh):
                excluded_meshes_lower.add(low_mesh)
        for act_mesh in ma_plan.get("active_meshes", ()):
            low_mesh = str(act_mesh).strip().lower()
            if low_mesh:
                active_scene_meshes_lower.add(low_mesh)
        for raw_ma_fbx in list(ma_plan.get("base_fbx_paths", ())) + list(ma_plan.get("extra_fbx_paths", ())):
            if raw_ma_fbx:
                fbx_obj = Path(raw_ma_fbx)
                if fbx_obj.is_file() and fbx_obj not in ma_discovered_fbxs:
                    ma_discovered_fbxs.append(fbx_obj)
        for fbx_key, mesh_names_list in (ma_plan.get("active_meshes_by_fbx") or {}).items():
            lower_mesh_set = {str(mesh_item_name).strip().lower() for mesh_item_name in (mesh_names_list or ()) if str(mesh_item_name).strip()}
            if lower_mesh_set:
                ma_active_by_fbx_norm[str(fbx_key).replace("\\", "/").strip().lower()] = lower_mesh_set

    game_object_to_transform = {
        transform_data["go"][0]: transform_id
        for transform_id, transform_data in scene_doc["tfs"].items()
        if transform_data.get("go")
    }

    # Check direct SkinnedMeshRenderers in scene subtree
    for _smr_id, smr_data in scene_doc.get("smrs", {}).items():
        if smr_data.get("stripped"):
            continue
        skinned_mesh_game_object = smr_data.get("go")
        if not skinned_mesh_game_object:
            continue
        skinned_mesh_transform = game_object_to_transform.get(skinned_mesh_game_object[0])
        if skinned_mesh_transform not in visited_tfs:
            continue
        game_object_info = scene_doc["gos"].get(skinned_mesh_game_object[0], {})
        game_object_name = str(game_object_info.get("name", "") or "").strip()
        mesh_ref = smr_data.get("mesh")
        mesh_asset_name = ""
        if mesh_ref and mesh_ref[1] and mesh_ref[1] in guid_map:
            mesh_asset_name = _resolve_fbx_node_name(guid_map[mesh_ref[1]], mesh_ref[0])
        smr_active = _is_scene_transform_active(skinned_mesh_transform) and bool(smr_data.get("enabled", True))
        if smr_active:
            for candidate_name in (game_object_name, mesh_asset_name):
                if candidate_name:
                    active_scene_meshes_lower.add(candidate_name.lower())
            if mesh_ref and mesh_ref[1]:
                active_mesh_fbx_guids.add(mesh_ref[1])
        else:
            for candidate_name in (game_object_name, mesh_asset_name):
                if candidate_name and not _is_fallback_hair_protected(candidate_name):
                    excluded_meshes_lower.add(candidate_name.lower())

    # Inspect PrefabInstances for opaque FBX modifications, removed GOs, and prefab SMRs
    for prefab_instance_id in sorted(visited_pis, key=lambda value_str: int(value_str)):
        prefab_instance_data = scene_doc["pis"][prefab_instance_id]
        ptf_ref = prefab_instance_data.get("parent_tf")
        ptf_id = ptf_ref[0] if ptf_ref else "0"
        if prefab_instance_id != root_instance_id and ptf_id not in visited_tfs:
            continue
        prefab_instance_parent_active = _is_scene_transform_active(ptf_id)
        stripped_prefab_ref = prefab_instance_data.get("source_prefab")
        if not stripped_prefab_ref or not stripped_prefab_ref[1]:
            continue
        asset_target = guid_map.get(stripped_prefab_ref[1])
        if not asset_target or not asset_target.is_file():
            continue

        # Record disabled/removed child nodes even on opaque .fbx PrefabInstances
        for rem_item in prefab_instance_data.get("removed_gos", ()):
            rem_guid = rem_item[1] or stripped_prefab_ref[1]
            rem_asset = guid_map.get(rem_guid, asset_target)
            rem_name = _resolve_fbx_node_name(rem_asset, rem_item[0])
            if rem_name and not _is_fallback_hair_protected(rem_name):
                excluded_meshes_lower.add(rem_name.lower())

        for mod_item in prefab_instance_data.get("mods", ()):
            mod_path = mod_item.get("path", "")
            mod_value = mod_item.get("value", "")
            if (
                (mod_path == "m_IsActive" and mod_value == "0")
                or (mod_path == "m_Enabled" and mod_value == "0")
                or (mod_path == "m_TagString" and mod_value == "EditorOnly")
            ):
                tgt_ref = mod_item.get("target")
                if tgt_ref and tgt_ref[0]:
                    tgt_asset = guid_map.get(tgt_ref[1] or stripped_prefab_ref[1], asset_target)
                    disabled_node_name = _resolve_fbx_node_name(tgt_asset, tgt_ref[0])
                    if disabled_node_name and not _is_fallback_hair_protected(disabled_node_name):
                        excluded_meshes_lower.add(disabled_node_name.lower())

        if asset_target.suffix.lower() == ".fbx":
            opaque_fbx_prefab_guids.add(stripped_prefab_ref[1])
            continue
        if asset_target.suffix.lower() != ".prefab":
            continue

        pref_scan_doc = _get_doc(asset_target)
        scan_mods_by_target: Dict[str, List[Dict[str, Any]]] = {}
        for mod_item in prefab_instance_data.get("mods", []):
            tgt_ref = mod_item.get("target")
            if tgt_ref:
                scan_mods_by_target.setdefault(tgt_ref[0], []).append(mod_item)
        scan_removed_gos = {
            (rem_ref[0], rem_ref[1] or stripped_prefab_ref[1]) for rem_ref in prefab_instance_data.get("removed_gos", ())
        }
        scan_removed_game_object_file_ids = {pair[0] for pair in scan_removed_gos}
        scan_prefab_game_object_to_transform = {
            transform_dict["go"][0]: tid for tid, transform_dict in pref_scan_doc["tfs"].items() if transform_dict.get("go")
        }

        for _smr_id, smr_raw in pref_scan_doc.get("smrs", {}).items():
            skinned_mesh_game_object_ref = smr_raw.get("go")
            if not skinned_mesh_game_object_ref:
                continue
            skinned_mesh_game_object_id = skinned_mesh_game_object_ref[0]
            skinned_mesh_game_object_info = pref_scan_doc["gos"].get(skinned_mesh_game_object_id, {})
            skinned_mesh_game_object_name = str(skinned_mesh_game_object_info.get("name", "") or "").strip()
            mesh_ref = smr_raw.get("mesh")
            mesh_asset_name = ""
            if mesh_ref and mesh_ref[1] and mesh_ref[1] in guid_map:
                mesh_asset_name = _resolve_fbx_node_name(guid_map[mesh_ref[1]], mesh_ref[0])

            smr_enabled = bool(smr_raw.get("enabled", True))
            for mod_item in scan_mods_by_target.get(_smr_id, ()):
                if mod_item.get("path") == "m_Enabled":
                    smr_enabled = mod_item.get("value") != "0"

            chain_active = prefab_instance_parent_active and smr_enabled and (skinned_mesh_game_object_id not in scan_removed_game_object_file_ids)
            cur_point = scan_prefab_game_object_to_transform.get(skinned_mesh_game_object_id, "")
            while chain_active and cur_point and cur_point != "0":
                point_entry = pref_scan_doc["tfs"].get(cur_point)
                if not point_entry:
                    break
                cgo_id = point_entry.get("go", ("0",))[0]
                if cgo_id in scan_removed_game_object_file_ids:
                    chain_active = False
                    break
                cgo = pref_scan_doc["gos"].get(cgo_id, {})
                child_active = cgo.get("active", True)
                child_tag = cgo.get("tag", "")
                for mod_item in scan_mods_by_target.get(cgo_id, ()):
                    if mod_item.get("path") == "m_IsActive":
                        child_active = mod_item.get("value") != "0"
                    elif mod_item.get("path") == "m_TagString":
                        child_tag = mod_item.get("value", "")
                child_name = next((mod_item.get("value", "") for mod_item in scan_mods_by_target.get(cgo_id, ()) if mod_item.get("path") == "m_Name"), cgo.get("name", ""))
                child_active = child_active or str(child_name).strip().lower() in awake_lower
                if not child_active or child_tag == "EditorOnly":
                    chain_active = False
                    break
                cur_point = point_entry.get("father", ("0",))[0]

            if chain_active:
                for candidate_name in (skinned_mesh_game_object_name, mesh_asset_name):
                    if candidate_name:
                        active_scene_meshes_lower.add(candidate_name.lower())
                if mesh_ref and mesh_ref[1]:
                    active_mesh_fbx_guids.add(mesh_ref[1])
            else:
                for candidate_name in (skinned_mesh_game_object_name, mesh_asset_name):
                    if candidate_name and not _is_fallback_hair_protected(candidate_name):
                        excluded_meshes_lower.add(candidate_name.lower())

    # Resolve active avatar FBXs (explicit inputs + MA outfit FBXs + active SkinnedMeshRenderer .fbx refs)
    effective_fbxs: List[Union[str, Path]] = []
    seen_fbx_resolved: Set[str] = set()

    def _add_effective_fbx(cand_item: Union[str, Path]) -> None:
        if not cand_item:
            return
        cand_obj = Path(cand_item)
        if not cand_obj.is_file() or cand_obj.suffix.lower() != ".fbx":
            return
        res_key = str(cand_obj.resolve())
        if res_key not in seen_fbx_resolved:
            seen_fbx_resolved.add(res_key)
            effective_fbxs.append(cand_obj)

    for raw_fbx_in in fbx_paths:
        _add_effective_fbx(raw_fbx_in)
    for raw_ma_fbx in ma_discovered_fbxs:
        _add_effective_fbx(raw_ma_fbx)
    for act_fguid in active_mesh_fbx_guids:
        act_asset = guid_map.get(act_fguid)
        if act_asset is not None:
            _add_effective_fbx(act_asset)
    if not effective_fbxs:
        for fbx_asset_path in guid_map.values():
            _add_effective_fbx(fbx_asset_path)

    if active_scene_meshes_lower:
        excluded_meshes_lower.difference_update(active_scene_meshes_lower)

    all_fbx_bones, _init_weighted, fbx_parent_map, mesh_weights_by_file, has_skin_clusters = (
        _inspect_fbx_weights_detailed(effective_fbxs, excluded_meshes=sorted(excluded_meshes_lower))
    )

    # For YAML-expanded FBXs (or MA-enumerated FBXs), exclude any mesh deleted from the active hierarchy
    # so leftover old-dress bones cannot keep their skin weights alive in weighted_fbx_bones.
    for fbx_item_path, file_mesh_map in mesh_weights_by_file.items():
        fbx_guid = _read_unity_meta_guid(fbx_item_path)
        normalized_fbx_path = str(fbx_item_path).replace("\\", "/").strip().lower()
        ma_fbx_set = ma_active_by_fbx_norm.get(normalized_fbx_path)
        if ma_fbx_set is not None:
            for mesh_low in file_mesh_map:
                if mesh_low not in ma_fbx_set and mesh_low not in active_scene_meshes_lower and not _is_fallback_hair_protected(mesh_low):
                    excluded_meshes_lower.add(mesh_low)
        elif fbx_guid and fbx_guid in active_mesh_fbx_guids and fbx_guid not in opaque_fbx_prefab_guids:
            for mesh_low in file_mesh_map:
                if mesh_low not in active_scene_meshes_lower and not _is_fallback_hair_protected(mesh_low):
                    excluded_meshes_lower.add(mesh_low)

    if active_scene_meshes_lower:
        excluded_meshes_lower.difference_update(active_scene_meshes_lower)

    weighted_fbx_bones: Set[str] = set()
    disabled_mesh_all_bones: Set[str] = set()
    for file_mesh_map in mesh_weights_by_file.values():
        for mesh_low, weight_set in file_mesh_map.items():
            if mesh_low in excluded_meshes_lower:
                disabled_mesh_all_bones.update(weight_set)
            else:
                weighted_fbx_bones.update(weight_set)
    disabled_only_bones_lower: Set[str] = disabled_mesh_all_bones - weighted_fbx_bones

    if not prune_orphaned:
        allowed_bones_lower: Optional[Set[str]] = None
    elif has_skin_clusters:
        allowed_bones_lower = weighted_fbx_bones
    else:
        allowed_bones_lower = all_fbx_bones or None

    hidden_meshes = u2r_chain_variants.hidden_mesh_objects(ma_plan)

    def _pb_to_record(
        pb_raw: Dict[str, Any],
        root_name: str,
        spoke_bones: List[str],
        all_desc: List[str],
        ancestors: List[str],
        default_parent_override: Optional[Tuple[str, int]] = None,
    ) -> Dict[str, Any]:
        parent_name, parent_tag = (
            default_parent_override
            if default_parent_override is not None
            else resolve_parent_bone_from_unity_chain(ancestors)
        )

        def _fval(field_key: str, default_num: float) -> float:
            try:
                return float(pb_raw.get(field_key, default_num))
            except (TypeError, ValueError):
                return default_num

        def _ival(field_key: str, default_num: int) -> int:
            try:
                return int(float(pb_raw.get(field_key, default_num)))
            except (TypeError, ValueError):
                return default_num

        hidden_object = next((str(name).strip().lower() for name in (root_name, *ancestors)
                              if str(name).strip().lower() in woken_lower), "")
        if not hidden_object:  # bones outside the switched object, moving only meshes it hides
            hidden_object = u2r_chain_variants.hidden_by_meshes(
                (root_name, *spoke_bones, *all_desc), mesh_weights_by_file, excluded_meshes_lower, hidden_meshes)
        return {
            "root_bone": root_name,
            "menu_hidden": bool(hidden_object),
            "hidden_object": hidden_object,
            "spoke_bones": list(spoke_bones),
            "ancestor_bones": list(ancestors),
            "all_descendants": list(all_desc),
            "parent_bone": parent_name,
            "parent_bone_tag": parent_tag,
            "version": _ival("version", 1),
            "integration_type": _ival("integration_type", 0),
            "multi_child_type": _ival("multi_child_type", 0),
            "endpoint_position": tuple(pb_raw.get("endpoint_position", (0.0, 0.0, 0.0))),
            "pull": _fval("pull", 0.2),
            "spring": _fval("spring", 0.35),
            "stiffness": _fval("stiffness", 0.2),
            "gravity": _fval("gravity", 0.0),
            "gravity_falloff": _fval("gravity_falloff", 0.0),
            "immobile_type": _ival("immobile_type", 0),
            "immobile": _fval("immobile", 0.3),
            "allow_collision": _ival("allow_collision", 1),
            "radius": _fval("radius", 0.025),
            "radius_curve": list(pb_raw.get("radiusCurve", [])),
            "limit_type": _ival("limit_type", 1),
            "max_angle_x": _fval("max_angle_x", 50.0),
            "max_angle_x_curve": list(pb_raw.get("maxAngleXCurve", [])),
            "max_angle_z": _fval("max_angle_z", 45.0),
            "limit_rotation": tuple(pb_raw.get("limit_rotation", (0.0, 0.0, 0.0))),
            "allow_grabbing": _ival("allow_grabbing", 1),
            "allow_posing": _ival("allow_posing", 1),
            "grab_movement": _fval("grab_movement", 0.5),
            "max_stretch": _fval("max_stretch", 0.0),
            "max_squish": _fval("max_squish", 0.0),
            "stretch_motion": _fval("stretch_motion", 0.0),
            "is_animated": _ival("is_animated", 1),
        }

    fbx_parent_targets_lower: Set[str] = set(fbx_parent_map.values())
    humanoid_structural_roots_lower = frozenset(
        {"hips", "pelvis", "spine", "chest", "upperchest", "upper_chest", "neck", "head"}
    )

    def _is_fbx_bone(cand_name: str) -> bool:
        if not all_fbx_bones:
            return True
        low_val = str(cand_name or "").strip().lower()
        if low_val in all_fbx_bones:
            return True
        dot_val = regex_module.sub(r"\s+(\d+)$", lambda match_obj: f".{int(match_obj.group(1)):03d}", low_val)
        space_val = regex_module.sub(r"\.(\d{3})$", lambda match_obj: f" {int(match_obj.group(1))}", low_val)
        return dot_val in all_fbx_bones or space_val in all_fbx_bones

    def _fbx_has_ancestor(child_low: str, cand_ancestor_low: str) -> bool:
        cur = child_low
        for _step in range(16):
            par_low = fbx_parent_map.get(cur, "")
            if not par_low:
                return False
            if par_low == cand_ancestor_low:
                return True
            cur = par_low
        return False

    def _unwrap_container_spokes(raw_spokes: Sequence[List[str]]) -> Tuple[List[List[str]], bool]:
        """Filter missing Unity-only transforms and strip colliding/unweighted container roots."""
        if not raw_spokes:
            return list(raw_spokes), False
        cleaned_spokes: List[List[str]] = []
        for spoke_seq in raw_spokes:
            if not all_fbx_bones:
                cleaned_spokes.append(list(spoke_seq))
                continue
            kept_fbx = [bone_name for bone_name in spoke_seq if _is_fbx_bone(bone_name)]
            if not kept_fbx:
                continue
            # Drop dead branches like [UN_Ribbon, RibbonRoot] when RibbonRoot is a non-FBX
            # empty transform and UN_Ribbon already has real FBX children animating it.
            if (
                len(spoke_seq) >= 2
                and len(kept_fbx) == 1
                and kept_fbx[0].strip().lower() in fbx_parent_targets_lower
            ):
                continue
            cleaned_spokes.append(kept_fbx)
        if not cleaned_spokes:
            return [], False
        first_root = str(cleaned_spokes[0][0]).strip().lower() if cleaned_spokes[0] else ""
        if not first_root or not all(len(spk) >= 3 and str(spk[0]).strip().lower() == first_root for spk in cleaned_spokes):
            return [list(spk) for spk in cleaned_spokes], False
        child_lows = [str(spk[1]).strip().lower() for spk in cleaned_spokes]
        parent_mismatch = bool(fbx_parent_map) and any(
            child_low in fbx_parent_map and not _fbx_has_ancestor(child_low, first_root)
            for child_low in child_lows
        )
        unweighted_multi = (
            len(cleaned_spokes) >= 2
            and bool(weighted_fbx_bones)
            and first_root not in weighted_fbx_bones
            and all(child_low in weighted_fbx_bones for child_low in child_lows)
        )
        if parent_mismatch or unweighted_multi:
            return [list(spk[1:]) for spk in cleaned_spokes], True
        return [list(spk) for spk in cleaned_spokes], False

    extracted_spokes: List[Dict[str, Any]] = []

    # 1. Direct scene VRCPhysBones under avatar root
    for pb_id, pb_data in scene_doc["pbs"].items():
        if pb_data.get("stripped") or pb_data.get("enabled", True) is False:
            continue
        game_object_ref = pb_data.get("go")
        if not game_object_ref:
            continue
        transform_id = game_object_to_transform.get(game_object_ref[0])
        if transform_id not in visited_tfs or not _is_scene_transform_active(transform_id):
            continue
        component_game_object_name = _resolve_transform_name(scene_doc, transform_id)
        root_ref = pb_data.get("root_tf")
        if root_ref and root_ref[0] != "0":
            if root_ref[1] or root_ref[0] not in scene_doc["tfs"]:
                _record_orphan(component_game_object_name or pb_id, "dangling_root_transform")
                continue
            resolved_root_transform_id = root_ref[0]
            chain_root_name = _resolve_transform_name(scene_doc, resolved_root_transform_id) or component_game_object_name
            if resolved_root_transform_id not in visited_tfs or not _is_scene_transform_active(resolved_root_transform_id):
                _record_orphan(
                    chain_root_name or pb_id,
                    "inactive_root_transform",
                    resolve_parent_bone_from_unity_chain(_scene_ancestor_names(resolved_root_transform_id))[0],
                )
                continue
        else:
            resolved_root_transform_id = transform_id
            chain_root_name = component_game_object_name
        if not chain_root_name or chain_root_name.strip().lower() in humanoid_structural_roots_lower - {"head"}:
            continue
        ignored_ids = {ref[0] for ref in pb_data.get("ignored", []) if ref and ref[0] != "0"}
        if resolved_root_transform_id in ignored_ids:
            continue
        if chain_root_name.strip().lower() == "head":
            ignored_ids |= _other_physbone_roots(scene_doc, game_object_to_transform, resolved_root_transform_id)
        spokes, all_desc = _collect_linear_spokes(
            resolved_root_transform_id,
            children_tfs,
            lambda tid_arg: _resolve_transform_name(scene_doc, tid_arg),
            ignored_ids,
            allowed_bones_lower=allowed_bones_lower,
        )
        ancestors = _scene_ancestor_names(resolved_root_transform_id)
        parent_name_diag, _parent_tag_diag = resolve_parent_bone_from_unity_chain(ancestors)
        # Skip gimmick or old-dress orphaned PBs whose bones have zero active skin weights
        if allowed_bones_lower is not None and not any(
            bone_str.strip().lower() in allowed_bones_lower for bone_str in all_desc
        ):
            orphan_reason = (
                "disabled_old_outfit_mesh"
                if any(bone_str.strip().lower() in disabled_only_bones_lower for bone_str in all_desc)
                else "no_active_mesh_weights"
            )
            _record_orphan(chain_root_name, orphan_reason, parent_name_diag)
            continue
        spokes, unwrapped = _unwrap_container_spokes(spokes)
        if chain_root_name.strip().lower() == "head":
            spokes, all_desc = _strands_under_head(spokes, all_desc)
            ancestors, unwrapped = ["Head"] + ancestors, True
        for spoke_bones in spokes:
            if allowed_bones_lower is not None and not any(
                bone_str.strip().lower() in allowed_bones_lower for bone_str in spoke_bones
            ):
                spoke_root = spoke_bones[0] if spoke_bones else chain_root_name
                orphan_reason = (
                    "disabled_old_outfit_mesh"
                    if any(bone_str.strip().lower() in disabled_only_bones_lower for bone_str in spoke_bones)
                    else "no_active_mesh_weights"
                )
                _record_orphan(spoke_root, orphan_reason, parent_name_diag)
                continue
            effective_root_name = spoke_bones[0] if unwrapped and spoke_bones else chain_root_name
            extracted_spokes.append(_pb_to_record(pb_data, effective_root_name, spoke_bones, all_desc, ancestors))

    # 2. Active child PrefabInstance VRCPhysBones (e.g. MA Shinano hair, outfits)
    for prefab_instance_id in sorted(visited_pis, key=lambda value_str: int(value_str)):
        prefab_instance_data = scene_doc["pis"][prefab_instance_id]
        ptf_ref = prefab_instance_data.get("parent_tf")
        ptf_id = ptf_ref[0] if ptf_ref else "0"
        if prefab_instance_id != root_instance_id and (ptf_id not in visited_tfs or not _is_scene_transform_active(ptf_id)):
            continue
        stripped_prefab_ref = prefab_instance_data.get("source_prefab")
        if not stripped_prefab_ref or not stripped_prefab_ref[1]:
            continue
        prefab_path = guid_map.get(stripped_prefab_ref[1])
        if not prefab_path or not prefab_path.is_file() or prefab_path.suffix.lower() != ".prefab":
            continue
        pref_doc = _get_doc(prefab_path)
        mods_by_target: Dict[str, List[Dict[str, Any]]] = {}
        for mod_item in prefab_instance_data.get("mods", []):
            target_ref = mod_item.get("target")
            if target_ref:
                mods_by_target.setdefault(target_ref[0], []).append(mod_item)
        prefab_removed_game_object_file_ids = {
            rem_ref[0]
            for rem_ref in prefab_instance_data.get("removed_gos", ())
            if rem_ref and (not rem_ref[1] or rem_ref[1] == stripped_prefab_ref[1])
        }
        prefab_removed_comp_file_ids = {
            rem_ref[0]
            for rem_ref in prefab_instance_data.get("removed_comps", ())
            if rem_ref and (not rem_ref[1] or rem_ref[1] == stripped_prefab_ref[1])
        }

        # Check root GO override in PI (active/EditorOnly)
        pref_root_tid = next(
            (tid for tid, transform_dict in pref_doc["tfs"].items() if not transform_dict.get("father") or transform_dict["father"][0] == "0"),
            None,
        )
        if pref_root_tid and pref_doc["tfs"][pref_root_tid].get("go"):
            rgo_id = pref_doc["tfs"][pref_root_tid]["go"][0]
            rgo = pref_doc["gos"].get(rgo_id, {})
            root_active = rgo.get("active", True)
            root_tag = rgo.get("tag", "")
            for mod_item in mods_by_target.get(rgo_id, []):
                if mod_item.get("path") == "m_IsActive":
                    root_active = mod_item.get("value") != "0"
                elif mod_item.get("path") == "m_TagString":
                    root_tag = mod_item.get("value", "")
            root_name = next((mod_item.get("value", "") for mod_item in mods_by_target.get(rgo_id, []) if mod_item.get("path") == "m_Name"), rgo.get("name", ""))
            root_active = root_active or str(root_name).strip().lower() in awake_lower
            if not root_active or root_tag == "EditorOnly" or rgo_id in prefab_removed_game_object_file_ids:
                continue

        pref_children: Dict[str, List[str]] = {}
        for tid, transform_dict in pref_doc["tfs"].items():
            fref = transform_dict.get("father")
            if fref and fref[0] != "0":
                pref_children.setdefault(fref[0], []).append(tid)
        prefab_game_object_to_transform = {
            transform_dict["go"][0]: tid for tid, transform_dict in pref_doc["tfs"].items() if transform_dict.get("go")
        }
        prefab_instance_ancestors = [] if ptf_id == "0" else [_resolve_transform_name(scene_doc, ptf_id)] + _scene_ancestor_names(ptf_id)

        def _is_prefab_transform_chain_active(start_tid: str) -> bool:
            cur_point = start_tid
            while cur_point and cur_point != "0":
                point_entry = pref_doc["tfs"].get(cur_point)
                if not point_entry:
                    break
                cgo_id = point_entry.get("go", ("0",))[0]
                if cgo_id in prefab_removed_game_object_file_ids:
                    return False
                cgo = pref_doc["gos"].get(cgo_id, {})
                child_active = cgo.get("active", True)
                child_tag = cgo.get("tag", "")
                for mod_item in mods_by_target.get(cgo_id, []):
                    if mod_item.get("path") == "m_IsActive":
                        child_active = mod_item.get("value") != "0"
                    elif mod_item.get("path") == "m_TagString":
                        child_tag = mod_item.get("value", "")
                child_name = next((mod_item.get("value", "") for mod_item in mods_by_target.get(cgo_id, []) if mod_item.get("path") == "m_Name"), cgo.get("name", ""))
                child_active = child_active or str(child_name).strip().lower() in awake_lower
                if not child_active or child_tag == "EditorOnly":
                    return False
                cur_point = point_entry.get("father", ("0",))[0]
            return True

        def _override_transform(ref: Tuple[str, str]) -> Tuple[str, str]:
            # A local scene reference can be a stripped alias for this instance's source bone.
            tid, guid = ref
            if not guid and tid != "0":
                transform_node = scene_doc["tfs"].get(tid, {})
                if (transform_node.get("pi") or ("0",))[0] == prefab_instance_id and transform_node.get("src"):
                    return transform_node["src"]
            return ref

        prefab_guid = stripped_prefab_ref[1]
        for pb_id, pb_raw in pref_doc["pbs"].items():
            if pb_id in prefab_removed_comp_file_ids:
                game_object_ref_removed = pb_raw.get("go")
                rem_name = str(pref_doc["gos"].get(game_object_ref_removed[0], {}).get("name", pb_id)) if game_object_ref_removed else pb_id
                _record_orphan(rem_name, "removed_prefab_override")
                continue
            eff_pb = dict(pb_raw)
            eff_enabled = eff_pb.get("enabled", True)
            root_ref = eff_pb.get("root_tf")
            root_in_scene = False
            ignored = {slot_index: (ref[0], prefab_guid) for slot_index, ref in enumerate(eff_pb.get("ignored", ())) if ref}
            ignore_size = None
            for mod_item in mods_by_target.get(pb_id, []):
                mod_path = mod_item.get("path", "")
                if mod_path == "m_Enabled":
                    eff_enabled = mod_item.get("value") != "0"
                elif mod_path == "rootTransform" or mod_path.startswith("ignoreTransforms.Array."):
                    if mod_item["target"][1] not in ("", prefab_guid):
                        continue
                    if mod_path == "ignoreTransforms.Array.size":
                        ignore_size = int(mod_item["value"])
                    elif mod_item.get("objref"):
                        ref = _override_transform(mod_item["objref"])
                        if mod_path == "rootTransform":
                            root_ref = ref
                            root_in_scene = ref[0] != "0" and not ref[1]
                        elif match := regex_module.fullmatch(r"ignoreTransforms\.Array\.data\[(\d+)\]", mod_path):
                            ignored[int(match[1])] = ref
                elif mod_path in (
                    "pull", "spring", "stiffness", "gravity", "immobile",
                    "limitType", "maxAngleX", "maxAngleZ",
                ):
                    key_map = {
                        "limitType": "limit_type",
                        "maxAngleX": "max_angle_x",
                        "maxAngleZ": "max_angle_z",
                    }.get(mod_path, mod_path)
                    eff_pb[key_map] = mod_item.get("value")
            if not eff_enabled:
                continue
            game_object_ref = eff_pb.get("go")
            if not game_object_ref:
                continue
            if game_object_ref[0] in prefab_removed_game_object_file_ids:
                _record_orphan(str(pref_doc["gos"].get(game_object_ref[0], {}).get("name", pb_id)), "removed_prefab_override")
                continue
            pref_tid = prefab_game_object_to_transform.get(game_object_ref[0])
            if not pref_tid or not _is_prefab_transform_chain_active(pref_tid):
                continue

            comp_pref_name = _resolve_transform_name(pref_doc, pref_tid)
            root_doc = scene_doc if root_in_scene else pref_doc
            if root_ref and root_ref[0] != "0":
                if root_ref[1] not in ("", prefab_guid) or root_ref[0] not in root_doc["tfs"]:
                    _record_orphan(comp_pref_name or pb_id, "dangling_root_transform")
                    continue
                resolved_root_transform_id = root_ref[0]
                chain_root_name = _resolve_transform_name(root_doc, resolved_root_transform_id) or comp_pref_name
                if not root_in_scene and pref_doc["tfs"][root_ref[0]].get("go", ("0",))[0] in prefab_removed_game_object_file_ids:
                    _record_orphan(chain_root_name or pb_id, "removed_prefab_override")
                    continue
                active = (resolved_root_transform_id in visited_tfs and _is_scene_transform_active(resolved_root_transform_id)
                          if root_in_scene else _is_prefab_transform_chain_active(resolved_root_transform_id))
                if not active:
                    _record_orphan(chain_root_name or pb_id, "inactive_root_transform")
                    continue
            else:
                resolved_root_transform_id = pref_tid
                chain_root_name = comp_pref_name
            if not chain_root_name or chain_root_name.strip().lower() in humanoid_structural_roots_lower - {"head"}:
                continue
            root_guid = "" if root_in_scene else prefab_guid
            ignored_ids = {tid for slot_index, (tid, guid) in ignored.items()
                           if guid == root_guid and tid != "0" and (ignore_size is None or slot_index < ignore_size)}
            if resolved_root_transform_id in ignored_ids:
                continue
            if chain_root_name.strip().lower() == "head":
                transform_of = game_object_to_transform if root_in_scene else prefab_game_object_to_transform
                ignored_ids |= _other_physbone_roots(root_doc, transform_of, resolved_root_transform_id)
            spokes, all_desc = _collect_linear_spokes(
                resolved_root_transform_id,
                children_tfs if root_in_scene else pref_children,
                lambda tid_arg: _resolve_transform_name(root_doc, tid_arg),
                ignored_ids,
                allowed_bones_lower=allowed_bones_lower,
            )
            anc_names: List[str] = []
            cur_anc = resolved_root_transform_id
            for _step in range(16):
                cur_anc = root_doc["tfs"].get(cur_anc, {}).get("father", ("0",))[0]
                if not cur_anc or cur_anc == "0":
                    break
                aname = _resolve_transform_name(root_doc, cur_anc)
                if aname:
                    anc_names.append(aname)
            if not root_in_scene:
                anc_names.extend(prefab_instance_ancestors)
            pref_parent_diag, _pref_ptag_diag = resolve_parent_bone_from_unity_chain(anc_names)
            if allowed_bones_lower is not None and not any(
                bone_str.strip().lower() in allowed_bones_lower for bone_str in all_desc
            ):
                orphan_reason = (
                    "disabled_old_outfit_mesh"
                    if any(bone_str.strip().lower() in disabled_only_bones_lower for bone_str in all_desc)
                    else "no_active_mesh_weights"
                )
                _record_orphan(chain_root_name, orphan_reason, pref_parent_diag)
                continue
            spokes, unwrapped = _unwrap_container_spokes(spokes)
            if chain_root_name.strip().lower() == "head":
                spokes, all_desc = _strands_under_head(spokes, all_desc)
                anc_names, unwrapped = ["Head"] + anc_names, True
            for spoke_bones in spokes:
                if allowed_bones_lower is not None and not any(
                    bone_str.strip().lower() in allowed_bones_lower for bone_str in spoke_bones
                ):
                    spoke_root = spoke_bones[0] if spoke_bones else chain_root_name
                    orphan_reason = (
                        "disabled_old_outfit_mesh"
                        if any(bone_str.strip().lower() in disabled_only_bones_lower for bone_str in spoke_bones)
                        else "no_active_mesh_weights"
                    )
                    _record_orphan(spoke_root, orphan_reason, pref_parent_diag)
                    continue
                effective_root_name = spoke_bones[0] if unwrapped and spoke_bones else chain_root_name
                extracted_spokes.append(_pb_to_record(eff_pb, effective_root_name, spoke_bones, all_desc, anc_names))

    # 3. Fallback prefabs (e.g. Shinano.prefab when vrc2gtav.cfg sets custom_hair = default while scene had EditorOnly hair)
    seen_root_bones_lower = {rec["root_bone"].strip().lower() for rec in extracted_spokes}
    for fallback_prefab_path in fallback_prefab_paths:
        fallback_path = Path(fallback_prefab_path)
        if not fallback_path.is_file():
            continue
        fallback_doc = _get_doc(fallback_path)
        fallback_children: Dict[str, List[str]] = {}
        fallback_game_object_to_transform: Dict[str, str] = {}
        for tid, transform_dict in fallback_doc["tfs"].items():
            fref = transform_dict.get("father")
            if fref and fref[0] != "0":
                fallback_children.setdefault(fref[0], []).append(tid)
            if transform_dict.get("go"):
                fallback_game_object_to_transform[transform_dict["go"][0]] = tid
        # Also resolve .fbx.meta fileIDs used inside fallback prefab
        for tid, transform_dict in fallback_doc["tfs"].items():
            sref = transform_dict.get("src")
            if sref and sref[1] and sref[1] not in guid_map and fbx_paths:
                for cand_fbx in fbx_paths:
                    if cand_fbx and Path(cand_fbx).is_file():
                        guid_map[sref[1]] = Path(cand_fbx)
                        break

        for pb_id, pb_raw in fallback_doc["pbs"].items():
            if not pb_raw.get("enabled", True):
                continue
            game_object_ref = pb_raw.get("go")
            if not game_object_ref:
                continue
            tid = fallback_game_object_to_transform.get(game_object_ref[0])
            if not tid:
                continue
            root_ref = pb_raw.get("root_tf")
            resolved_root_transform_id = root_ref[0] if (root_ref and root_ref[0] != "0" and root_ref[0] in fallback_doc["tfs"]) else tid
            chain_root_name = _resolve_transform_name(fallback_doc, resolved_root_transform_id) or _resolve_transform_name(fallback_doc, tid)
            if (
                not chain_root_name
                or chain_root_name.strip().lower() in seen_root_bones_lower
                or chain_root_name.strip().lower() in humanoid_structural_roots_lower
            ):
                continue
            if "physbone_" in chain_root_name.lower() or "breast" in chain_root_name.lower():
                continue
            spokes, all_desc = _collect_linear_spokes(
                resolved_root_transform_id,
                fallback_children,
                lambda tid_arg, fbx_doc_ref=fallback_doc: _resolve_transform_name(fbx_doc_ref, tid_arg),
                set(),
                allowed_bones_lower=allowed_bones_lower,
            )
            if allowed_bones_lower is not None and not any(
                bone_str.strip().lower() in allowed_bones_lower for bone_str in all_desc
            ):
                continue
            spokes, unwrapped = _unwrap_container_spokes(spokes)
            seen_root_bones_lower.add(chain_root_name.strip().lower())
            anc_names = []
            cur_anc = resolved_root_transform_id
            for _step in range(16):
                cur_anc = fallback_doc["tfs"].get(cur_anc, {}).get("father", ("0",))[0]
                if not cur_anc or cur_anc == "0":
                    break
                aname = _resolve_transform_name(fallback_doc, cur_anc)
                if aname:
                    anc_names.append(aname)
            fallback_parent_diag, _fallback_parent_tag_diag = resolve_parent_bone_from_unity_chain(anc_names)
            for spoke_bones in spokes:
                if allowed_bones_lower is not None and not any(
                    bone_str.strip().lower() in allowed_bones_lower for bone_str in spoke_bones
                ):
                    spoke_root = spoke_bones[0] if spoke_bones else chain_root_name
                    fallback_reason = (
                        "disabled_old_outfit_mesh"
                        if any(bone_str.strip().lower() in disabled_only_bones_lower for bone_str in spoke_bones)
                        else "no_active_mesh_weights"
                    )
                    _record_orphan(spoke_root, fallback_reason, fallback_parent_diag)
                    continue
                effective_root_name = spoke_bones[0] if unwrapped and spoke_bones else chain_root_name
                seen_root_bones_lower.add(effective_root_name.strip().lower())
                extracted_spokes.append(_pb_to_record(pb_raw, effective_root_name, spoke_bones, all_desc, anc_names))

    # 3b. Recover direct base-armature PBs tagged EditorOnly when custom_hair=default fallback is active
    if fallback_prefab_paths:
        for pb_id, pb_data in scene_doc["pbs"].items():
            if pb_data.get("stripped") or pb_data.get("enabled", True) is False:
                continue
            game_object_ref = pb_data.get("go")
            if not game_object_ref:
                continue
            game_object_info = scene_doc["gos"].get(game_object_ref[0], {})
            # Only recover direct base armature objects (not disabled third-party PrefabInstance objects)
            if game_object_info.get("pi") and game_object_info["pi"][0] != "0":
                continue
            transform_id = game_object_to_transform.get(game_object_ref[0])
            if transform_id not in visited_tfs or game_object_info.get("active") is False:
                continue
            root_ref = pb_data.get("root_tf")
            resolved_root_transform_id = root_ref[0] if (root_ref and root_ref[0] != "0" and not root_ref[1] and root_ref[0] in scene_doc["tfs"]) else transform_id
            chain_root_name = _resolve_transform_name(scene_doc, resolved_root_transform_id) or _resolve_transform_name(scene_doc, transform_id)
            if (
                not chain_root_name
                or chain_root_name.strip().lower() in seen_root_bones_lower
                or chain_root_name.strip().lower() in humanoid_structural_roots_lower
            ):
                continue
            ignored_ids = {ref[0] for ref in pb_data.get("ignored", []) if ref and ref[0] != "0"}
            spokes, all_desc = _collect_linear_spokes(
                resolved_root_transform_id,
                children_tfs,
                lambda tid_arg: _resolve_transform_name(scene_doc, tid_arg),
                ignored_ids,
                allowed_bones_lower=allowed_bones_lower,
            )
            if allowed_bones_lower is not None and not any(
                bone_str.strip().lower() in allowed_bones_lower for bone_str in all_desc
            ):
                continue
            spokes, unwrapped = _unwrap_container_spokes(spokes)
            seen_root_bones_lower.add(chain_root_name.strip().lower())
            ancestors = _scene_ancestor_names(resolved_root_transform_id)
            for spoke_bones in spokes:
                effective_root_name = spoke_bones[0] if unwrapped and spoke_bones else chain_root_name
                seen_root_bones_lower.add(effective_root_name.strip().lower())
                extracted_spokes.append(_pb_to_record(pb_data, effective_root_name, spoke_bones, all_desc, ancestors))

    # 4. Marshmallow PB overrides (Breast_1.L/R or Breast_L/R)
    marshmallow_breasts: List[Dict[str, Any]] = []
    if include_marshmallow_pb:
        marshmallow_breasts = _collect_marshmallow_pb_overrides(
            scene_doc,
            visited_pis,
            guid_map,
            doc_cache,
            unity_assets_root=unity_assets_root,
            is_transform_active_func=_is_scene_transform_active,
        )
        for mb_rec in marshmallow_breasts:
            mb_root_low = mb_rec["root_bone"].strip().lower()
            child_chain = [mb_rec["root_bone"]]
            for candidate_bone in sorted(all_fbx_bones):
                if fbx_parent_map.get(candidate_bone) == mb_root_low:
                    child_chain.append(candidate_bone)
                    break
            mb_rec["spoke_bones"] = child_chain
            mb_rec["all_descendants"] = list(child_chain)
            extracted_spokes = [
                item for item in extracted_spokes
                if item["root_bone"].strip().lower() != mb_root_low
            ]
            extracted_spokes.append(mb_rec)

    # Guarantee symmetry pair when one Breast side exists (e.g. Franklin Breast_1.R active while Breast_1.L was off)
    breast_sides = {
        ("L" if rec["root_bone"].lower().endswith((".l", "_l")) else ("R" if rec["root_bone"].lower().endswith((".r", "_r")) else "")): rec
        for rec in extracted_spokes
        if "breast" in rec["root_bone"].lower()
    }
    if "R" in breast_sides and "L" not in breast_sides:
        clone = dict(breast_sides["R"])
        clone["root_bone"] = regex_module.sub(r"([._])R$", r"\1L", clone["root_bone"])
        clone["spoke_bones"] = [regex_module.sub(r"([._])R(\b|$)", r"\1L\2", bname) for bname in clone["spoke_bones"]]
        extracted_spokes.append(clone)
    elif "L" in breast_sides and "R" not in breast_sides:
        clone = dict(breast_sides["L"])
        clone["root_bone"] = regex_module.sub(r"([._])L$", r"\1R", clone["root_bone"])
        clone["spoke_bones"] = [regex_module.sub(r"([._])L(\b|$)", r"\1R\2", bname) for bname in clone["spoke_bones"]]
        extracted_spokes.append(clone)

    if orphaned_physbones:
        preview_orphans = ", ".join(
            f"{item['root_bone']} ({item['reason']})" for item in orphaned_physbones[:8]
        )
        extra_suffix = f", +{len(orphaned_physbones) - 8} more" if len(orphaned_physbones) > 8 else ""
        print(
            f"[PHYSBONES] Excluded {len(orphaned_physbones)} orphaned/unused PhysBone chain(s): "
            f"{preview_orphans}{extra_suffix}",
            flush=True,
        )

    return {
        "loaded": True,
        "source_path": str(resolved_unity),
        "root_name": selected_name,
        "chains": extracted_spokes,
        "marshmallow_breasts": marshmallow_breasts,
        "fbx_weighted_bones": sorted(weighted_fbx_bones),
        "orphaned_physbones": orphaned_physbones,
        "excluded_meshes": sorted(excluded_meshes_lower),
        "warnings": [],
    }


def _match_extracted_unity_params(
    template_chain_key: str,
    template_src_bones: Tuple[str, ...],
    extracted_spokes: Sequence[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Find the extracted Unity PhysBone record matching a packed chain spec."""
    src_lows = [src_name.strip().lower() for src_name in template_src_bones]
    root_low = src_lows[0] if src_lows else template_chain_key.strip().lower()
    key_low = template_chain_key.strip().lower()

    for rec in extracted_spokes:
        if rec["root_bone"].strip().lower() == root_low:
            return rec
    for rec in extracted_spokes:
        if rec["root_bone"].strip().lower() == key_low:
            return rec
    for rec in extracted_spokes:
        rec_root = rec["root_bone"].strip().lower()
        if rec_root in src_lows:
            return rec
    for rec in extracted_spokes:
        desc_lows = {descendant_bone.strip().lower() for descendant_bone in rec.get("all_descendants", ())}
        spoke_lows = {spoke_bone.strip().lower() for spoke_bone in rec.get("spoke_bones", ())}
        if root_low in desc_lows or root_low in spoke_lows:
            return rec
    # Prefix match fallback (e.g. Skirt_FrontB -> Skirt)
    prefix_tok = root_low.split(".", 1)[0].rstrip("0123456789")
    if prefix_tok and len(prefix_tok) >= 2:
        for rec in extracted_spokes:
            if rec["root_bone"].strip().lower().startswith(prefix_tok):
                return rec
    return None
