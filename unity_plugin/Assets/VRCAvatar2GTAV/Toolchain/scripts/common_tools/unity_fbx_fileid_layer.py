"""Name the objects of an imported FBX from their Unity fileIDs.

Unity 2019.3+ ModelImporter gives every imported object a persistent fileID: XXH64 (seed 0) of
"Type:<Type>->//RootNode/root/<FBX node path>/<Type>0", read as a signed int64. Outfits made with
MochiFitter / Outfit Retargeting / "For <avatar>" packs keep no name table in the .fbx.meta, so a
stripped bone (e.g. the Head an accessory prefab hangs from) can only be named by hashing the node paths.
"""

import re
import struct
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
import u2r_unity_yaml

_PRIME_ONE, _PRIME_TWO, _PRIME_THREE = 11400714785074694791, 14029467366897019727, 1609587929392839161
_PRIME_FOUR, _PRIME_FIVE = 9650029242287828579, 2870177450012600261
_MASK = (1 << 64) - 1
_NAME_CACHE: Dict[str, Dict[str, str]] = {}
_MODEL_COMPONENT_TYPES = ("Transform", "GameObject", "SkinnedMeshRenderer", "MeshRenderer", "MeshFilter")


def _rotl(val: int, bits: int) -> int:
    return ((val << bits) | (val >> (64 - bits))) & _MASK


def _round(acc: int, lane: int) -> int:
    return (_rotl((acc + lane * _PRIME_TWO) & _MASK, 31) * _PRIME_ONE) & _MASK


def xxh64(data: bytes, seed: int = 0) -> int:
    """Plain XXH64 (Yann Collet) of `data`, unsigned."""
    size = len(data)
    pos = 0
    if size >= 32:
        acc = [(seed + _PRIME_ONE + _PRIME_TWO) & _MASK, (seed + _PRIME_TWO) & _MASK, seed & _MASK, (seed - _PRIME_ONE) & _MASK]
        while pos + 32 <= size:
            for lane_idx in range(4):
                acc[lane_idx] = _round(acc[lane_idx], struct.unpack_from("<Q", data, pos + 8 * lane_idx)[0])
            pos += 32
        hash_val = (_rotl(acc[0], 1) + _rotl(acc[1], 7) + _rotl(acc[2], 12) + _rotl(acc[3], 18)) & _MASK
        for lane_acc in acc:
            hash_val = ((hash_val ^ _round(0, lane_acc)) * _PRIME_ONE + _PRIME_FOUR) & _MASK
    else:
        hash_val = (seed + _PRIME_FIVE) & _MASK
    hash_val = (hash_val + size) & _MASK
    while pos + 8 <= size:
        hash_val ^= _round(0, struct.unpack_from("<Q", data, pos)[0])
        hash_val = (_rotl(hash_val, 27) * _PRIME_ONE + _PRIME_FOUR) & _MASK
        pos += 8
    if pos + 4 <= size:
        hash_val ^= (struct.unpack_from("<I", data, pos)[0] * _PRIME_ONE) & _MASK
        hash_val = (_rotl(hash_val, 23) * _PRIME_TWO + _PRIME_THREE) & _MASK
        pos += 4
    while pos < size:
        hash_val ^= (data[pos] * _PRIME_FIVE) & _MASK
        hash_val = (_rotl(hash_val, 11) * _PRIME_ONE) & _MASK
        pos += 1
    hash_val ^= hash_val >> 33
    hash_val = (hash_val * _PRIME_TWO) & _MASK
    hash_val ^= hash_val >> 29
    hash_val = (hash_val * _PRIME_THREE) & _MASK
    return hash_val ^ (hash_val >> 32)


def unity_model_file_id(type_name: str, node_path: str) -> str:
    """Persistent fileID Unity gives to `type_name` on the FBX node at `node_path` ("Armature/Hips/...")."""
    comp_suffix = "" if type_name == "GameObject" else f"/{type_name}"  # components add their type as a path segment
    node_part = f"/{node_path}" if node_path else ""  # "" = the model root object
    raw_val = xxh64(f"Type:{type_name}->//RootNode/root{node_part}{comp_suffix}0".encode("utf-8"))
    return str(raw_val - (1 << 64) if raw_val >= 1 << 63 else raw_val)


def _fbx_node_paths(fbx_path: Path) -> List[str]:
    return list(fbx_node_paths_by_model_id(fbx_path).values())


def fbx_node_paths_by_model_id(fbx_path: Path) -> Dict[int, str]:
    """`{FBX Model id: node path}` ("Armature/Hips/...") of a binary FBX (empty when unreadable)."""
    import blendshape_unity_yaml_layer

    raw_nodes = blendshape_unity_yaml_layer._read_binary_fbx_objects_and_connections(fbx_path)
    if not raw_nodes:
        return {}
    object_nodes, connection_nodes = raw_nodes
    model_names = {props[0]: str(props[1]).split("\x00")[0] for node_name, props, _kids in object_nodes if node_name == "Model" and len(props) >= 2}
    parent_of: Dict[int, int] = {}
    for _node_name, props, _kids in connection_nodes:
        # Model -> Model (or scene root 0) only: clusters also link bones as "children"
        if len(props) >= 3 and props[0] == "OO" and props[1] in model_names and (props[2] in model_names or props[2] == 0):
            parent_of.setdefault(props[1], props[2])
    node_paths: Dict[int, str] = {}
    for model_id in model_names:
        path_segs: List[str] = []
        walk_id: Optional[int] = model_id
        while walk_id in model_names and len(path_segs) < 256:
            path_segs.append(model_names[walk_id])
            walk_id = parent_of.get(walk_id, 0)
        node_paths[model_id] = "/".join(reversed(path_segs))
    return node_paths


def fbx_hashed_node_paths(fbx_path: Path) -> List[Tuple[str, str]]:
    """
    `(path Unity hashes into the fileID, FBX node path)` per node. An FBX with a single top node imports that node
    as the model root (unless "Preserve Hierarchy" is on), so its name is left out of every hashed path.
    """
    node_paths = sorted(set(_fbx_node_paths(Path(fbx_path))))
    if len({node_path.split("/", 1)[0] for node_path in node_paths}) == 1:
        try:
            preserved = "preserveHierarchy: 1" in u2r_unity_yaml.read_unity_text(str(fbx_path) + ".meta")
        except OSError:
            preserved = False
        if not preserved:
            return [(node_path.partition("/")[2], node_path) for node_path in node_paths]
    return [(node_path, node_path) for node_path in node_paths]


def fbx_transform_paths_by_file_id(fbx_path: Path) -> Dict[str, str]:
    """`{fileID: node path}` ("Armature/Hips/Spine/...") for the Transforms and GameObjects of a binary FBX (empty when unreadable)."""
    cache_key = str(fbx_path)
    if cache_key not in _NAME_CACHE:
        name_map: Dict[str, str] = {}
        for hashed_path, node_path in fbx_hashed_node_paths(Path(fbx_path)):
            for type_name in ("Transform", "GameObject"):
                name_map[unity_model_file_id(type_name, hashed_path)] = node_path
        _NAME_CACHE[cache_key] = name_map
    return _NAME_CACHE[cache_key]


def fbx_mesh_names_by_file_id(fbx_path: Path) -> Dict[str, str]:
    """`{fileID: mesh name}` for the meshes of a binary FBX whose `.meta` keeps no name table (Unity 2019+ hashes
    `Type:Mesh-><name><index>`). A MeshFilter can point at a mesh whose scene object was renamed (e.g. `球` shown as
    `chounomannaka`), so the name has to come from the fileID."""
    cache_key = f"mesh::{fbx_path}"
    if cache_key not in _NAME_CACHE:
        name_map: Dict[str, str] = {}
        seen_count: Dict[str, int] = {}
        for node_path in _fbx_node_paths(Path(fbx_path)):
            leaf_name = node_path.rsplit("/", 1)[-1]
            dup_index = seen_count.get(leaf_name, 0)
            seen_count[leaf_name] = dup_index + 1
            raw_val = xxh64(f"Type:Mesh->{leaf_name}{dup_index}".encode("utf-8"))
            name_map[str(raw_val - (1 << 64) if raw_val >= 1 << 63 else raw_val)] = leaf_name
        _NAME_CACHE[cache_key] = name_map
    return _NAME_CACHE[cache_key]


def asset_guid_from_meta(asset_path: Path) -> str:
    """Lower-case GUID from `<asset>.meta` (empty when missing)."""
    try:
        meta_text = Path(str(asset_path) + ".meta").read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""
    guid_match = re.search(r"^guid:\s*([0-9a-fA-F]{32})", meta_text, re.MULTILINE)
    return guid_match.group(1).lower() if guid_match else ""


def _sibling_asset_by_guid(anchor_path: Path, asset_guid: str) -> Optional[Path]:
    """Asset with this GUID in the folder of `anchor_path` or up to two folders above it (a model prefab sits next to its FBX)."""
    search_dir = Path(anchor_path).parent
    for _level in range(3):
        for meta_path in sorted(search_dir.glob("*.meta"))[:400]:
            try:
                with meta_path.open("r", encoding="utf-8", errors="ignore") as meta_handle:
                    head_text = meta_handle.read(300)
            except OSError:
                continue
            if re.search(r"^guid:\s*" + re.escape(asset_guid) + r"\b", head_text, re.MULTILINE | re.IGNORECASE):
                asset_file = meta_path.with_suffix("")
                return asset_file if asset_file.is_file() else None
        search_dir = search_dir.parent
    return None


def _implicit_instance_file_ids(prefab_path: Path, prefab_text: str) -> Set[str]:
    """Objects of the prefab instances inside a prefab that the file never writes out (no override, no reference):
    (instance fileID XOR source fileID) & 0x7FFF... for every object of each instance's source asset."""
    implicit_ids: Set[str] = set()
    for inst_fid, block_text in re.findall(r"^--- !u!1001 &(-?\d+)\n(.*?)(?=^--- |\Z)", prefab_text, re.MULTILINE | re.DOTALL):
        src_match = re.search(r"m_SourcePrefab:\s*\{[^}]*guid:\s*([0-9a-fA-F]{32})", block_text)
        src_path = _sibling_asset_by_guid(prefab_path, src_match.group(1).lower()) if src_match else None
        if src_path is None or src_path.resolve() == Path(prefab_path).resolve():
            continue
        inst_bits = int(inst_fid) & _MASK
        implicit_ids.update(str(((int(src_fid) & _MASK) ^ inst_bits) & ~(1 << 63)) for src_fid in known_object_file_ids(src_path))
    return implicit_ids


def known_object_file_ids(asset_path: Path) -> Set[str]:
    """fileIDs of the objects inside a nested prefab source: YAML headers (plus the implicit objects of its own prefab
    instances), or hashed FBX node objects plus .meta tables."""
    cache_key = f"ids|{asset_path}"
    if cache_key not in _NAME_CACHE:
        _NAME_CACHE[cache_key] = {}  # cycle guard while nested sources are read
        found: Set[str] = set()
        if str(asset_path).lower().endswith(".fbx"):
            for node_path in [""] + list(fbx_transform_paths_by_file_id(Path(asset_path)).values()):
                found.update(unity_model_file_id(type_name, node_path) for type_name in _MODEL_COMPONENT_TYPES)
            try:
                meta_text = u2r_unity_yaml.read_unity_text(str(asset_path) + ".meta")
            except OSError:
                meta_text = ""
            for table_match in re.finditer(r"(?:fileIDToRecycleName|internalIDToNameTable):(.*?)(?=^\s{2}[A-Za-z_]|^\S|\Z)", meta_text, re.DOTALL | re.MULTILINE):
                found.update(re.findall(r"-?\d{4,}", table_match.group(1)))
        else:
            try:
                prefab_text = Path(asset_path).read_text(encoding="utf-8", errors="ignore")
            except OSError:
                prefab_text = ""
            found.update(re.findall(r"^--- !u!\d+ &(-?\d+)", prefab_text, re.MULTILINE))
            found.update(_implicit_instance_file_ids(Path(asset_path), prefab_text))
        _NAME_CACHE[cache_key] = {fid: fid for fid in found}
    return set(_NAME_CACHE[cache_key])


def translate_mods_into_nested_instance(
    pool_mods: Iterable[Dict[str, Any]], outer_guid: str, instance_fid: str, nested_guid: str, nested_ids: Set[str],
) -> List[Dict[str, Any]]:
    """Overrides an outer prefab makes on objects of a nested prefab instance, re-targeted at the nested source.

    Unity names such objects (instance fileID XOR source fileID) & 0x7FFF..., so the top bit of the source
    fileID is lost: the candidate that exists in the nested source (`nested_ids`) is kept.
    """
    if not outer_guid or not nested_guid or not nested_ids:
        return []
    inst_bits = int(instance_fid) & _MASK
    translated: List[Dict[str, Any]] = []
    for mod_item in pool_mods:
        if str(mod_item.get("target_guid", "")).lower() != outer_guid or not re.fullmatch(r"-?\d+", str(mod_item.get("target_fid", ""))):
            continue
        low_bits = (int(mod_item["target_fid"]) & _MASK) ^ inst_bits
        for cand_bits in (low_bits & ~(1 << 63), low_bits | (1 << 63)):
            cand_fid = str(cand_bits - (1 << 64) if cand_bits >= 1 << 63 else cand_bits)
            if cand_fid in nested_ids:
                translated.append(dict(mod_item, target_fid=cand_fid, target_guid=nested_guid))
    return translated
