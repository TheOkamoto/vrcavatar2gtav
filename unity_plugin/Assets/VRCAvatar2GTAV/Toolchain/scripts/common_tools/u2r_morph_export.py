"""
u2r_morph_export.py
===================
Exports every BlendShape the avatar's animator drives, on any mesh, into `u2r_morph.bin`.

GTA V ped drawables carry no morph targets, so the runtime (`u2r_morph_runtime.hpp`) moves the vertices itself.
The file holds the exported vertex positions (used to recognise the avatar's vertex buffers in game) and, per
`mesh.shape`, the sparse position offsets for a full (100) weight in the same space as those positions.

Objects that can be switched on/off ride in the same file as `@<object path>` records.

Offsets are taken from each source mesh through its posed armature, then carried to the final vertices by the
nearest point on that source surface, so decimation, outline hulls, joins and seam welds do not matter.

File layout (little endian): "U2RM", u32 version, u32 vertex_count, u32 shape_count, f32[vertex_count * 3],
then per shape: u16 name_len, utf-8 name, f32 default_weight, u32 entry_count, u32[entry_count] vertex,
f32[entry_count * 3] offset.
"""

import json
import re
import string
import struct
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

import u2r_cloth_export
import u2r_loop_motion

TOGGLE_PREFIX = "@"
TOGGLE_PROP = "u2r_toggles"
HIDDEN_PROP = "u2r_hidden"
COPY_PROP = "u2r_mesh_copy"  # the object is a copy of another mesh (see modular_avatar_helper.lift_mesh_copy)
TOGGLE_ATTR = "u2r_toggle_mask"


def _plain_name(raw: Any) -> str:
    return re.sub(r"(__inst\d+|\.\d{3})+$", "", str(raw or "")).strip().lower()


def load_toggle_items(bake_path: Any) -> List[Dict[str, Any]]:
    """Reads all Animator-toggled renderer records (`m_IsActive`) from NDMF bake JSON."""
    if not bake_path or not Path(bake_path).is_file():
        return []
    try:
        data = json.loads(Path(bake_path).read_text(encoding="utf-8", errors="ignore"))
    except (OSError, ValueError):
        return []
    items: List[Dict[str, Any]] = []
    for raw in (data.get("toggle_items") if isinstance(data, dict) else None) or ():
        renderer = str(raw.get("renderer", "") or "").strip("/")
        raw_toggles = [
            {"path": str(entry.get("path", "") or "").strip("/"), "hidden": bool(entry.get("hidden"))}
            for entry in (raw.get("toggles") or ())
            if str(entry.get("path", "") or "").strip("/")
        ]
        if not renderer or not raw_toggles:
            continue
        fbx_raw = str(raw.get("fbx", "") or "").strip()
        items.append({
            "renderer": renderer,
            "orig_name": str(raw.get("orig_name", "") or "").strip(),
            "mesh": str(raw.get("mesh", "") or "").strip(),
            "fbx": Path(fbx_raw).stem.lower() if fbx_raw else "",
            "hidden": not bool(raw.get("visible", True)),
            "toggles": raw_toggles,
        })
    return items


def _ancestor_names(doc_data: Dict[str, Any], obj_fid: str) -> Set[str]:
    transforms = doc_data["transforms"]
    gos = doc_data["gameobjects"]
    transform_map = doc_data["go_to_tr"]
    names: Set[str] = set()
    cur = transform_map.get(obj_fid)
    while cur and cur in transforms:
        trans_info = transforms[cur]
        obj = gos.get(trans_info.get("go_fid", ""))
        if obj and obj.get("name"):
            names.add(str(obj["name"]).strip().lower())
        cur = trans_info.get("father") or None
        if cur == "0":
            cur = None
    return names


def match_bake_item(candidates: Sequence[Dict[str, Any]], obj_name: str, parent_names: Iterable[str], fbx_stem: str) -> Optional[Dict[str, Any]]:
    key = obj_name.strip().lower()
    fbx = fbx_stem.strip().lower()
    hits = [
        item for item in candidates
        if (not item["fbx"] or not fbx or item["fbx"] == fbx)
        and key in {
            item.get("orig_name", "").lower(),
            item["mesh"].lower(),
            item["renderer"].rsplit("/", 1)[-1].lower(),
        }
    ]
    if len(hits) <= 1:
        return hits[0] if hits else None
    parents = {str(name).strip().lower() for name in parent_names if str(name).strip()}
    return max(
        hits,
        key=lambda item: sum(1 for seg in item["renderer"].split("/")[:-1] if seg.strip().lower() in parents),
    )


def match_model_meshes(
    items: Sequence[Dict[str, Any]], mesh_names: Iterable[str], fbx_stem: str, parent_names: Iterable[str]
) -> Dict[str, Dict[str, Any]]:
    """Switch records of a model file placed in the scene as is: no renderer of its own, so matched by mesh and file."""
    stem = fbx_stem.strip().lower()
    of_file = [item for item in items if str(item.get("fbx", "")).strip().lower() == stem]
    found = {name: match_bake_item(of_file, name, parent_names, stem) for name in mesh_names} if of_file else {}
    return {name: hit for name, hit in found.items() if hit is not None}


def match_bake_renderers(
    items: Sequence[Dict[str, Any]],
    doc_data: Dict[str, Any],
    resolve_guids: Any,
) -> Dict[str, Dict[str, Any]]:
    if not items:
        return {}
    items_by_name: Dict[str, List[Dict[str, Any]]] = {}
    for item in items:
        for candidate in (item.get("orig_name", ""), item["mesh"], item["renderer"].rsplit("/", 1)[-1]):
            low = candidate.strip().lower()
            if low and item not in items_by_name.setdefault(low, []):
                items_by_name[low].append(item)
    renderers = doc_data["renderers"]
    filters = doc_data["mesh_filters"]
    gos = doc_data["gameobjects"]
    guids = {
        info.get("mesh_guid", "") or filters.get(obj_fid, "")
        for obj_fid, info in renderers.items()
        if (gos.get(obj_fid, {}).get("name", "") or "").strip().lower() in items_by_name
    } - {""}
    resolved = resolve_guids(guids) if guids else {}
    matched: Dict[str, Dict[str, Any]] = {}
    for obj_fid, info in renderers.items():
        obj_name = (gos.get(obj_fid, {}).get("name", "") or "").strip()
        cand_list = items_by_name.get(obj_name.lower())
        if not cand_list:
            continue
        mesh_guid = info.get("mesh_guid", "") or filters.get(obj_fid, "")
        fbx_path = resolved.get(mesh_guid)
        hit = match_bake_item(cand_list, obj_name, _ancestor_names(doc_data, obj_fid), fbx_path.stem if fbx_path else "")
        if hit is not None:
            matched[obj_fid] = hit
    return matched


def carries_hidden_toggle(doc_data: Dict[str, Any], component_obj_fid: str, kept_hidden: Iterable[str]) -> bool:
    transforms = doc_data["transforms"]
    transform_map = doc_data["go_to_tr"]
    for obj_fid in kept_hidden:
        cur = transform_map.get(obj_fid)
        while cur and cur in transforms:
            trans_info = transforms[cur]
            if trans_info.get("go_fid") == component_obj_fid:
                return True
            cur = trans_info.get("father") or None
            if cur == "0":
                cur = None
    return False


def tag_toggle_objects(bpy_mod: Any, objs: Any, spec: Dict[str, Any], *, keep_all: bool = False) -> None:
    toggles = {_plain_name(name): record for name, record in (spec.get("mesh_toggles") or {}).items()}
    wanted = {_plain_name(name) for name in (spec.get("mesh_names") or ()) if name}
    for obj in list(objs):
        if getattr(obj, "type", None) != "MESH":
            continue
        key = _plain_name(obj.name)
        if not keep_all and wanted and key not in wanted:
            bpy_mod.data.objects.remove(obj, do_unlink=True)
            if isinstance(objs, list):
                objs.remove(obj)
            continue
        record = toggles.get(key)
        if record is None:
            continue
        obj[TOGGLE_PROP] = json.dumps(record["toggles"], ensure_ascii=False)
        if record.get("hidden"):
            obj[HIDDEN_PROP] = 1


def carry_tag(src_obj: Any, new_obj: Any) -> None:
    if src_obj.get(TOGGLE_PROP):
        new_obj[TOGGLE_PROP] = src_obj[TOGGLE_PROP]
    if src_obj.get(HIDDEN_PROP):
        new_obj[HIDDEN_PROP] = 1
    if src_obj.get(COPY_PROP):
        new_obj[COPY_PROP] = 1
    u2r_loop_motion.carry_tag(src_obj, new_obj)


def loads_hidden(obj: Any) -> bool:
    return bool(obj.get(HIDDEN_PROP)) if hasattr(obj, "get") else False


def woken_names(ma_plan: Any) -> Set[str]:
    """Names of what starts hidden but the menu can bring up (toggle meshes and the objects that hold them)."""
    names: Set[str] = set((ma_plan or {}).get("toggle_hidden_objects") or ())
    for spec in (ma_plan or {}).get("fbx_instances") or ():
        for mesh_name, record in (spec.get("mesh_toggles") or {}).items():
            if record.get("hidden"):
                names.add(str(mesh_name).strip().lower())
    return names


def shown_names(ma_plan: Any) -> Set[str]:
    """
    Names of objects the avatar shows on load because the menu or an `Object Toggle` switches them on, although the
    scene may store them off (a hair that is off in the scene file and on by default keeps its PhysBones).
    """
    names: Set[str] = set((ma_plan or {}).get("toggle_shown_objects") or ())
    for path, shown in ((ma_plan or {}).get("object_toggles") or {}).items():
        if shown:
            names.add(str(path).rstrip("/").rsplit("/", 1)[-1].strip().lower())
    return names


class ToggleRecords:
    """Tracks animated object toggle groups (`@<path>`) through mesh edits and writes U2RM records."""

    def __init__(self) -> None:
        self.entries: List[Dict[str, Any]] = []

    def tag(self, src_obj: Any, new_mesh: Any) -> None:
        import numpy

        raw = src_obj.get(TOGGLE_PROP) if hasattr(src_obj, "get") else None
        if not raw or not len(new_mesh.vertices):
            return
        parsed = json.loads(raw) if isinstance(raw, str) else raw
        toggles = [(str(item["path"]).strip("/"), bool(item.get("hidden"))) for item in parsed if item.get("path")]
        if not toggles:
            return
        self.entries.append({"toggles": toggles, "ids": []})
        attr = new_mesh.attributes.new(name=TOGGLE_ATTR, type="INT", domain="POINT")
        attr.data.foreach_set("value", numpy.full(len(new_mesh.vertices), len(self.entries), dtype=numpy.int32))

    def collect(self, mesh: Any, base_index: int) -> None:
        import numpy

        attr = mesh.attributes.get(TOGGLE_ATTR)
        if attr is None:
            return
        tags = numpy.zeros(len(mesh.vertices), dtype=numpy.int32)
        attr.data.foreach_get("value", tags)
        for entry_id, entry in enumerate(self.entries, start=1):
            rows = numpy.nonzero(tags == entry_id)[0]
            if len(rows):
                entry["ids"].append(rows + base_index)

    def records(self) -> List[Tuple[str, float, Any, Any]]:
        import numpy

        verts_by_path: Dict[str, Tuple[bool, List[Any]]] = {}
        for entry in self.entries:
            if not entry["ids"]:
                continue
            combined = numpy.concatenate(entry["ids"])
            for path, hidden in entry["toggles"]:
                if path not in verts_by_path:
                    verts_by_path[path] = (hidden, [combined])
                else:
                    prev_hidden, parts = verts_by_path[path]
                    parts.append(combined)
                    if hidden != prev_hidden:
                        verts_by_path[path] = (prev_hidden and hidden, parts)
        records_out: List[Tuple[str, float, Any, Any]] = []
        for path, (hidden, parts) in verts_by_path.items():
            rows = numpy.unique(numpy.concatenate(parts))
            zeros = numpy.zeros((len(rows), 3), dtype=numpy.float32)
            records_out.append((f"{TOGGLE_PREFIX}{path}", 0.0 if hidden else 100.0, rows, zeros))
        return records_out

MORPH_FILE_NAME = "u2r_morph.bin"
MORPH_MAGIC = b"U2RM"
MORPH_VERSION = 1
SOURCE_ATTR = "u2r_morph_src"
MIN_OFFSET = 1e-5
ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)


def mesh_leaf_key(raw_name: str) -> str:
    """Lowercase mesh name without its hierarchy path (and without Blender's `.001` suffix)."""
    leaf = str(raw_name or "").replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    head, dot, tail = leaf.rpartition(".")
    if dot and len(tail) == 3 and tail.isdigit():
        leaf = head
    return leaf.translate(ASCII_LOWER)  # the runtime folds ASCII only


def animated_shapes_from_manifest(manifest: Dict[str, Any]) -> Dict[str, Set[str]]:
    """`{mesh_leaf: {shape names}}` for every BlendShape curve found in the runtime animator manifest."""
    wanted: Dict[str, Set[str]] = {}

    def _add(mesh_path: Any, shape_name: Any) -> None:
        leaf = mesh_leaf_key(mesh_path)
        if leaf and shape_name:
            wanted.setdefault(leaf, set()).add(str(shape_name))

    target_index = manifest.get("target_index")
    for pair in (target_index or {}).get("blendshapes", ()) if isinstance(target_index, dict) else ():
        if isinstance(pair, (list, tuple)) and len(pair) >= 2:
            _add(pair[0], pair[1])
    clips = manifest.get("clips")
    for clip in clips.values() if isinstance(clips, dict) else ():
        for curve in clip.get("blendshapes", ()) if isinstance(clip, dict) else ():
            _add(curve.get("path") or curve.get("mesh_name"), curve.get("shape"))
    return wanted


def load_animated_shapes(runtime_manifest_path: Any) -> Dict[str, Set[str]]:
    """Read the runtime manifest from disk; an avatar without an animator drives no shapes."""
    path = Path(str(runtime_manifest_path or ""))
    if not path.is_file():
        return {}
    return animated_shapes_from_manifest(json.loads(path.read_text(encoding="utf-8")))


def encode_morph_file(positions: Any, shapes: Sequence[Tuple[str, float, Any, Any]]) -> bytes:
    """Serialise `positions` (N x 3) and `(name, default_weight, vertex_ids, offsets)` records."""
    import numpy

    position_array = numpy.asarray(positions, dtype="<f4").reshape(-1, 3)
    chunks = [
        MORPH_MAGIC,
        struct.pack("<III", MORPH_VERSION, len(position_array), len(shapes)),
        position_array.tobytes(),
    ]
    for name, default_weight, vertex_ids, offsets in shapes:
        name_bytes = name.encode("utf-8")
        id_array = numpy.asarray(vertex_ids, dtype="<u4")
        offset_array = numpy.asarray(offsets, dtype="<f4").reshape(-1, 3)
        chunks.append(struct.pack("<H", len(name_bytes)) + name_bytes)
        chunks.append(struct.pack("<fI", float(default_weight), len(id_array)))
        chunks.append(id_array.tobytes())
        chunks.append(offset_array.tobytes())
    return b"".join(chunks)


def _evaluated_coords(bpy: Any, obj: Any) -> Any:
    import numpy

    bpy.context.view_layer.update()
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = evaluated.to_mesh()
    coords = numpy.empty(len(mesh.vertices) * 3, dtype=numpy.float32)
    mesh.vertices.foreach_get("co", coords)
    evaluated.to_mesh_clear()
    return coords.reshape(-1, 3)


def _skinning_jacobian(bpy: Any, obj: Any) -> Any:
    """Per vertex 3x3 matrix taking a shape key offset through the pose, probed with three temporary keys."""
    import numpy

    basis = obj.data.shape_keys.reference_key
    basis_coords = numpy.empty(len(basis.data) * 3, dtype=numpy.float32)
    basis.data.foreach_get("co", basis_coords)
    rest = _evaluated_coords(bpy, obj)
    if len(rest) != len(basis.data):
        return None
    step = 0.1
    columns = []
    for axis in range(3):
        probe = obj.shape_key_add(name="u2r_morph_probe", from_mix=False)
        probe_coords = basis_coords.copy()
        probe_coords[axis::3] += step
        probe.data.foreach_set("co", probe_coords)
        probe.value = 1.0
        columns.append((_evaluated_coords(bpy, obj) - rest) / step)
        obj.shape_key_remove(probe)
    return numpy.stack(columns, axis=2)


class U2RMorphCapture:
    """Collects the animated shape offsets mesh by mesh and writes them against the final vertices."""

    def __init__(self, bpy: Any, wanted: Dict[str, Set[str]]) -> None:
        self.bpy = bpy
        self.wanted = wanted
        self.sources: List[Dict[str, Any]] = []
        self.toggles = ToggleRecords()
        self.loops = u2r_loop_motion.LoopRecords()
        self.cloth = u2r_cloth_export.ClothRecords()

    def capture(self, src_obj: Any, new_mesh: Any, kept_orig_indices: Sequence[int], scale_factor: float) -> int:
        """Call once `new_mesh` is in game space and before anything else edits it."""
        import numpy

        self.toggles.tag(src_obj, new_mesh)
        self.loops.tag(src_obj, new_mesh, kept_orig_indices)
        leaf = mesh_leaf_key(src_obj.name)
        shape_keys = getattr(src_obj.data, "shape_keys", None)
        names = [name for name in sorted(self.wanted.get(leaf, ())) if shape_keys and name in shape_keys.key_blocks]
        if not names:
            return 0
        jacobian = _skinning_jacobian(self.bpy, src_obj)
        if jacobian is None:
            print(f"[Morph] '{src_obj.name}': modifiers change the vertex count; its BlendShapes were skipped.", flush=True)
            return 0
        evaluated = src_obj.evaluated_get(self.bpy.context.evaluated_depsgraph_get())
        linear = numpy.array(evaluated.matrix_world.to_3x3(), dtype=numpy.float32) * float(scale_factor)
        kept = numpy.asarray(kept_orig_indices, dtype=numpy.int64)
        transform = numpy.einsum("ij,vjk->vik", linear, jacobian[kept])

        shapes = []
        for name in names:
            block = shape_keys.key_blocks[name]
            moved = numpy.empty(len(block.data) * 3, dtype=numpy.float32)
            rest = numpy.empty(len(block.data) * 3, dtype=numpy.float32)
            block.data.foreach_get("co", moved)
            block.relative_key.data.foreach_get("co", rest)
            local = (moved - rest).reshape(-1, 3)[kept]
            offsets = numpy.einsum("vik,vk->vi", transform, local).astype(numpy.float32)
            changed = numpy.nonzero(numpy.abs(offsets).max(axis=1) > MIN_OFFSET)[0]
            if len(changed):
                shapes.append((name, float(block.value) * 100.0, changed, offsets[changed]))
        if not shapes:
            return 0

        coords = numpy.empty(len(new_mesh.vertices) * 3, dtype=numpy.float32)
        new_mesh.vertices.foreach_get("co", coords)
        new_mesh.calc_loop_triangles()
        triangles = [tuple(tri.vertices) for tri in new_mesh.loop_triangles]
        self.sources.append({"leaf": leaf, "positions": coords.reshape(-1, 3), "triangles": triangles, "shapes": shapes})
        # Survives decimation and the join: every final vertex still says which source surface it came from
        tag = new_mesh.attributes.new(name=SOURCE_ATTR, type="INT", domain="POINT")
        tag.data.foreach_set("value", numpy.full(len(new_mesh.vertices), len(self.sources), dtype=numpy.int32))
        return len(shapes)

    def _nearest_weights(self, source: Dict[str, Any], points: Any) -> Tuple[Any, Any]:
        import numpy
        from mathutils import Vector
        from mathutils.bvhtree import BVHTree
        from mathutils.interpolate import poly_3d_calc

        corners = [Vector(point) for point in source["positions"].tolist()]
        tree = BVHTree.FromPolygons(corners, source["triangles"])
        indices = numpy.zeros((len(points), 3), dtype=numpy.int64)
        weights = numpy.zeros((len(points), 3), dtype=numpy.float32)
        for row, point in enumerate(points.tolist()):
            location, _normal, face, _distance = tree.find_nearest(Vector(point))
            if face is None:
                continue
            triangle = source["triangles"][face]
            indices[row] = triangle
            weights[row] = poly_3d_calc([corners[vert] for vert in triangle], location)
        return indices, weights

    def write(self, mesh_objs: Sequence[Any], out_dir: Any) -> Dict[str, int]:
        """Write the morph file for the exported mesh objects; removes a stale one when nothing moves."""
        import numpy

        out_path = Path(str(out_dir)) / MORPH_FILE_NAME
        all_positions: List[Any] = []
        merged: Dict[str, List[Any]] = {}
        base_index = 0
        for mesh_obj in mesh_objs:
            mesh = mesh_obj.data
            count = len(mesh.vertices)
            coords = numpy.empty(count * 3, dtype=numpy.float32)
            mesh.vertices.foreach_get("co", coords)
            coords = coords.reshape(-1, 3)
            all_positions.append(coords)
            tags = numpy.zeros(count, dtype=numpy.int32)
            attribute = mesh.attributes.get(SOURCE_ATTR)
            if attribute is not None:
                attribute.data.foreach_get("value", tags)
            for source_id, source in enumerate(self.sources, start=1):
                rows = numpy.nonzero(tags == source_id)[0]
                if not len(rows):
                    continue
                indices, weights = self._nearest_weights(source, coords[rows])
                for name, default_weight, changed, offsets in source["shapes"]:
                    dense = numpy.zeros((len(source["positions"]), 3), dtype=numpy.float32)
                    dense[changed] = offsets
                    final = (dense[indices] * weights[:, :, None]).sum(axis=1)
                    moved = numpy.nonzero(numpy.abs(final).max(axis=1) > MIN_OFFSET)[0]
                    if not len(moved):
                        continue
                    record = merged.setdefault(f"{source['leaf']}.{name}", [default_weight, [], []])
                    record[1].append(rows[moved] + base_index)
                    record[2].append(final[moved])
            self.toggles.collect(mesh, base_index)
            self.loops.collect(mesh, coords, base_index)
            self.cloth.collect(mesh_obj, coords, base_index)
            base_index += count

        shapes = [
            (key, record[0], numpy.concatenate(record[1]), numpy.concatenate(record[2]))
            for key, record in sorted(merged.items())
        ]
        toggles = self.toggles.records()
        tracks = self.loops.tracks()
        cloth = self.cloth.section()
        stats = {"shapes": len(shapes), "toggles": len(toggles), "loops": len(tracks), "cloths": len(self.cloth.encoded),
                 "vertices": base_index}
        if not shapes and not toggles and not tracks and not cloth:
            if out_path.is_file():
                out_path.unlink()
            return stats
        out_path.parent.mkdir(parents=True, exist_ok=True)
        loops = u2r_loop_motion.encode_tracks(tracks)
        if cloth and not loops:  # the cloth section follows the loop section: an empty one keeps its place
            loops = u2r_loop_motion.LOOP_MAGIC + struct.pack("<I", 0)
        out_path.write_bytes(encode_morph_file(numpy.concatenate(all_positions), shapes + toggles) + loops + cloth)
        return stats
