"""
u2r_morph_export.py
===================
Exports every BlendShape the avatar's animator drives, on any mesh, into `u2r_morph.bin`.

GTA V ped drawables carry no morph targets, so the runtime (`u2r_morph_runtime.hpp`) moves the vertices itself.
The file holds the exported vertex positions (used to recognise the avatar's vertex buffers in game) and, per
`mesh.shape`, the sparse position offsets for a full (100) weight in the same space as those positions.

Offsets are taken from each source mesh through its posed armature, then carried to the final vertices by the
nearest point on that source surface, so decimation, outline hulls, joins and seam welds do not matter.

File layout (little endian): "U2RM", u32 version, u32 vertex_count, u32 shape_count, f32[vertex_count * 3],
then per shape: u16 name_len, utf-8 name, f32 default_weight, u32 entry_count, u32[entry_count] vertex,
f32[entry_count * 3] offset.
"""

import json
import string
import struct
from pathlib import Path
from typing import Any, Dict, List, Sequence, Set, Tuple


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

    def capture(self, src_obj: Any, new_mesh: Any, kept_orig_indices: Sequence[int], scale_factor: float) -> int:
        """Call once `new_mesh` is in game space and before anything else edits it."""
        import numpy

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
            base_index += count

        shapes = [
            (key, record[0], numpy.concatenate(record[1]), numpy.concatenate(record[2]))
            for key, record in sorted(merged.items())
        ]
        stats = {"shapes": len(shapes), "vertices": base_index}
        if not shapes:
            if out_path.is_file():
                out_path.unlink()
            return stats
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(encode_morph_file(numpy.concatenate(all_positions), shapes))
        return stats
