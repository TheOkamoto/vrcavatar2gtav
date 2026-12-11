"""
u2r_cloth_export.py
===================
Unity Cloth components in game. U2RClothExport.cs writes each Cloth of the NDMF-processed avatar into the bake JSON
(`cloth_items`: one particle per distinct mesh position, the coefficients, the sphere and capsule colliders and the
solver settings). Here they are placed on the GTA V ped skeleton, every exported vertex of the cloth mesh is bound to
the particle surface, and the result goes into `u2r_morph.bin` as a `CLTH` section; `u2r_cloth_sim.hpp` simulates it.

Lengths end up in GTA metres (ped model space, z up). Gravity stays the world's 9.81 m/s².

Section layout (little endian): "CLTH", u32 version, u32 sheet_count; per sheet:
  u32 particles, triangles, bones, spheres, pairs, bound; u32 flags (1 gravity, 2 tethers, 4 virtual particles)
  f32 stretching, bending, damping, friction, solver_frequency, velocity_scale, acceleration_scale,
      external_acceleration[3], random_acceleration[3]
  bones:     u32 tag, f32[12] inverse bind matrix (3 rows of 4)
  particles: f32 position[3], normal[3], max_distance (-1 free), back_stop (-1 none), u16 bone[4], f32 weight[4]
  triangles: u32[3]
  spheres:   u32 bone, f32 centre[3] (bone frame), f32 radius
  pairs:     u32 first, u32 second (0xFFFFFFFF: a single ball)
  bound:     u32 vertex, u32 triangle, f32 barycentric[3], f32 height, u16 bone[4], f32 weight[4]
"""

from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy

from u2r_particle_export import _vec, fit_mirrored_rotation, gta_bone_for_human

CLOTH_ATTR = "u2r_cloth_sheet"
CLOTH_MAGIC = b"CLTH"
CLOTH_VERSION = 1
NO_SPHERE = 0xFFFFFFFF
FLAG_GRAVITY, FLAG_TETHERS, FLAG_VIRTUAL = 1, 2, 4
_PARTICLE = numpy.dtype([("position", "<f4", 3), ("normal", "<f4", 3), ("max_distance", "<f4"), ("back_stop", "<f4"),
                         ("bones", "<u2", 4), ("weights", "<f4", 4)])
_SPHERE = numpy.dtype([("bone", "<u4"), ("centre", "<f4", 3), ("radius", "<f4")])
_BOUND = numpy.dtype([("vertex", "<u4"), ("triangle", "<u4"), ("barycentric", "<f4", 3), ("height", "<f4"),
                      ("bones", "<u2", 4), ("weights", "<f4", 4)])


def load_cloth_items(bake_path: Any) -> List[Dict[str, Any]]:
    """Cloth records of the NDMF bake JSON."""
    if not bake_path or not Path(bake_path).is_file():
        return []
    try:
        data = json.loads(Path(bake_path).read_text(encoding="utf-8", errors="ignore"))
    except (OSError, ValueError):
        return []
    rows = data.get("cloth_items") if isinstance(data, dict) else None
    return [row for row in rows or () if isinstance(row, dict) and row.get("points") and row.get("triangles")]


def _frame_fit(record: Dict[str, Any], joint_position: Callable[[str], Optional[Sequence[float]]]) -> Optional[Tuple[Any, Any, float]]:
    """(anchor position, mirrored rotation, Unity-to-Blender scale) of a record's anchor frame."""
    anchor = joint_position(str(record.get("anchor", "")))
    if anchor is None:
        return None
    anchor = numpy.asarray(anchor, dtype=float)
    pairs = [(_vec(point), joint_position(str(name)))
             for name, point in zip(record.get("joint_names") or (), record.get("joint_points") or ())]
    pairs = [(point, numpy.asarray(found, dtype=float) - anchor) for point, found in pairs if found is not None]
    fit = fit_mirrored_rotation([pair[0] for pair in pairs], [pair[1] for pair in pairs])
    return None if fit is None else (anchor, fit[0], fit[1])


def _rest_frame(matrix: Any) -> Tuple[Any, Any]:
    """Orthonormal axes and origin of a bone rest matrix (4x4, ped space)."""
    matrix = numpy.asarray(matrix, dtype=float)
    lengths = numpy.linalg.norm(matrix[:3, :3], axis=0)
    return matrix[:3, :3] / numpy.where(lengths > 1e-9, lengths, 1.0), matrix[:3, 3]


def place_sheets(
    items: Sequence[Dict[str, Any]],
    joint_position: Callable[[str], Optional[Sequence[float]]],
    ped_bones: Dict[str, Tuple[Any, int]],
    scale_factor: float,
    z_offset: float,
) -> List[Dict[str, Any]]:
    """The cloth records in ped space. `joint_position` gives the posed world position of a source armature bone;
    `ped_bones` maps a GTA bone name to (4x4 rest matrix in ped space, bone tag)."""
    sheets: List[Dict[str, Any]] = []
    lift = numpy.array([0.0, 0.0, float(z_offset)])
    for item in items:
        fit = _frame_fit(item, joint_position)
        if fit is None:
            continue
        anchor, rotation, unity_scale = fit
        total = unity_scale * float(scale_factor)
        local = numpy.array([_vec(point) for point in item["points"]], dtype=float)
        points = (anchor + (local * unity_scale) @ rotation.T) * float(scale_factor) + lift
        normals = numpy.array([_vec(normal) for normal in item.get("normals") or ()], dtype=float)
        if len(normals) != len(points):
            normals = numpy.zeros_like(points)
        normals = normals @ rotation.T
        lengths = numpy.linalg.norm(normals, axis=1, keepdims=True)
        normals = normals / numpy.where(lengths > 1e-9, lengths, 1.0)

        def _limits(key: str) -> Any:
            values = numpy.array(item.get(key) or [-1.0] * len(points), dtype=float)
            return numpy.where(values >= 0.0, values * total, -1.0) if len(values) == len(points) else numpy.full(len(points), -1.0)

        spheres, slot_of = [], {}
        for index, sphere in enumerate(item.get("spheres") or ()):
            frame = _frame_fit(sphere, joint_position)
            target = ped_bones.get(gta_bone_for_human(str(sphere.get("human_bone", ""))))
            if frame is None or target is None:
                continue
            origin, turn, size = frame
            world = (origin + turn @ (numpy.array(_vec(sphere.get("position"))) * size)) * float(scale_factor) + lift
            axes, head = _rest_frame(target[0])
            slot_of[index] = len(spheres)
            spheres.append({"tag": int(target[1]), "centre": axes.T @ (world - head),
                            "radius": max(0.0, float(sphere.get("radius", 0.0))) * size * float(scale_factor)})
        flat = [int(value) for value in item.get("sphere_pairs") or ()]
        pairs = []
        for first, second in zip(flat[0::2], flat[1::2]):
            if first in slot_of:
                pairs.append((slot_of[first], slot_of.get(second, NO_SPHERE)))

        triangles = numpy.array(item["triangles"], dtype=numpy.int64).reshape(-1, 3)
        triangles = triangles[((triangles >= 0) & (triangles < len(points))).all(axis=1)]
        flags = ((FLAG_GRAVITY if item.get("use_gravity", True) else 0)
                 | (FLAG_TETHERS if item.get("use_tethers", True) else 0)
                 | (FLAG_VIRTUAL if item.get("use_virtual_particles", False) else 0))
        external = numpy.array(_vec(item.get("external_acceleration"))) @ rotation.T
        sheets.append({
            "name": str(item.get("path", "")),
            "points": points,
            "normals": normals,
            "max_distance": _limits("max_distance"),
            "back_stop": _limits("sphere_distance"),
            "triangles": triangles,
            "spheres": spheres,
            "pairs": pairs,
            "flags": flags,
            "params": [float(item.get("stretching_stiffness", 1.0)), float(item.get("bending_stiffness", 0.0)),
                       float(item.get("damping", 0.0)), float(item.get("friction", 0.5)),
                       float(item.get("solver_frequency", 120.0)), float(item.get("world_velocity_scale", 0.5)),
                       float(item.get("world_acceleration_scale", 1.0))]
                      + [float(value) for value in external]
                      + [abs(float(value)) for value in numpy.array(_vec(item.get("random_acceleration"))) @ rotation.T],
        })
    return sheets


def closest_on_triangles(points: Any, corners: Any) -> Tuple[Any, Any]:
    """For every point the nearest of the triangles `corners` (T x 3 x 3): (triangle index, barycentric weights)."""
    first, second, third = corners[:, 0], corners[:, 1], corners[:, 2]
    edge_first, edge_second = second - first, third - first
    best_triangle = numpy.zeros(len(points), dtype=numpy.int64)
    best_weights = numpy.zeros((len(points), 3))
    for row, point in enumerate(points):
        from_first, from_second, from_third = point - first, point - second, point - third
        dot_one = numpy.einsum("ij,ij->i", edge_first, from_first)
        dot_two = numpy.einsum("ij,ij->i", edge_second, from_first)
        dot_three = numpy.einsum("ij,ij->i", edge_first, from_second)
        dot_four = numpy.einsum("ij,ij->i", edge_second, from_second)
        dot_five = numpy.einsum("ij,ij->i", edge_first, from_third)
        dot_six = numpy.einsum("ij,ij->i", edge_second, from_third)
        area_first, area_second, area_third = dot_three * dot_six - dot_five * dot_four, dot_five * dot_two - dot_one * dot_six, dot_one * dot_four - dot_three * dot_two
        total = area_first + area_second + area_third
        total = numpy.where(numpy.abs(total) > 1e-18, total, 1.0)
        along_first, along_second = area_second / total, area_third / total  # inside the face
        # edges, then corners, each overriding what came before
        mask = (area_first <= 0) & (dot_four - dot_three >= 0) & (dot_five - dot_six >= 0)
        span = (dot_four - dot_three) + (dot_five - dot_six)
        part = (dot_four - dot_three) / numpy.where(numpy.abs(span) > 1e-18, span, 1.0)
        along_first, along_second = numpy.where(mask, 1.0 - part, along_first), numpy.where(mask, part, along_second)
        mask = (area_second <= 0) & (dot_two >= 0) & (dot_six <= 0)
        part = dot_two / numpy.where(numpy.abs(dot_two - dot_six) > 1e-18, dot_two - dot_six, 1.0)
        along_first, along_second = numpy.where(mask, 0.0, along_first), numpy.where(mask, part, along_second)
        mask = (area_third <= 0) & (dot_one >= 0) & (dot_three <= 0)
        part = dot_one / numpy.where(numpy.abs(dot_one - dot_three) > 1e-18, dot_one - dot_three, 1.0)
        along_first, along_second = numpy.where(mask, part, along_first), numpy.where(mask, 0.0, along_second)
        mask = (dot_six >= 0) & (dot_five <= dot_six)
        along_first, along_second = numpy.where(mask, 0.0, along_first), numpy.where(mask, 1.0, along_second)
        mask = (dot_three >= 0) & (dot_four <= dot_three)
        along_first, along_second = numpy.where(mask, 1.0, along_first), numpy.where(mask, 0.0, along_second)
        mask = (dot_one <= 0) & (dot_two <= 0)
        along_first, along_second = numpy.where(mask, 0.0, along_first), numpy.where(mask, 0.0, along_second)
        away = point - (first + edge_first * along_first[:, None] + edge_second * along_second[:, None])
        winner = int(numpy.einsum("ij,ij->i", away, away).argmin())
        best_triangle[row] = winner
        best_weights[row] = (1.0 - along_first[winner] - along_second[winner], along_first[winner], along_second[winner])
    return best_triangle, best_weights


def bind_to_sheet(sheet: Dict[str, Any], points: Any) -> Tuple[Any, Any, Any]:
    """Nearest particle triangle of every point, its barycentric weights and the point's height over that triangle."""
    corners = sheet["points"][sheet["triangles"]]
    triangle, weights = closest_on_triangles(points, corners)
    chosen = corners[triangle]
    normal = numpy.cross(chosen[:, 1] - chosen[:, 0], chosen[:, 2] - chosen[:, 0])
    length = numpy.linalg.norm(normal, axis=1, keepdims=True)
    normal = normal / numpy.where(length > 1e-12, length, 1.0)
    base = (chosen * weights[:, :, None]).sum(axis=1)
    return triangle, weights, ((points - base) * normal).sum(axis=1)


def top_weights(groups: Sequence[Tuple[int, float]]) -> Tuple[List[int], List[float]]:
    """The four heaviest `(tag, weight)` influences, normalised."""
    kept = sorted((pair for pair in groups if pair[1] > 1e-4), key=lambda pair: -pair[1])[:4]
    total = sum(weight for _tag, weight in kept)
    tags = [tag for tag, _weight in kept] + [0] * (4 - len(kept))
    shares = [weight / total for _tag, weight in kept] + [0.0] * (4 - len(kept))
    return tags, shares


def encode_sheet(sheet: Dict[str, Any], vertex_ids: Any, positions: Any, influences: Sequence[Sequence[Tuple[int, float]]],
                 ped_bones: Dict[str, Tuple[Any, int]]) -> bytes:
    """One sheet of the `CLTH` section. `influences[i]` are the `(bone tag, weight)` pairs of exported vertex i."""
    positions = numpy.asarray(positions, dtype=float)
    rest_of = {int(tag): matrix for matrix, tag in ped_bones.values()}
    slot_of: Dict[int, int] = {}

    def _slot(tag: int) -> int:
        return slot_of.setdefault(tag, len(slot_of))

    vertex_bones = []
    for groups in influences:
        tags, shares = top_weights([pair for pair in groups if pair[0] in rest_of])
        vertex_bones.append(([_slot(tag) if share > 0.0 else 0 for tag, share in zip(tags, shares)], shares))

    points = sheet["points"]
    particles = numpy.zeros(len(points), dtype=_PARTICLE)
    particles["position"] = points
    particles["normal"] = sheet["normals"]
    particles["max_distance"] = sheet["max_distance"]
    particles["back_stop"] = sheet["back_stop"]
    for index, point in enumerate(points):  # a particle moves with the skin weights of the vertex built from it
        nearest = int(((positions - point) ** 2).sum(axis=1).argmin())
        particles["bones"][index], particles["weights"][index] = vertex_bones[nearest]

    spheres = numpy.zeros(len(sheet["spheres"]), dtype=_SPHERE)
    for index, sphere in enumerate(sheet["spheres"]):
        spheres[index] = (_slot(sphere["tag"]), tuple(sphere["centre"]), sphere["radius"])

    triangle, barycentric, height = bind_to_sheet(sheet, positions)
    bound = numpy.zeros(len(positions), dtype=_BOUND)
    bound["vertex"] = vertex_ids
    bound["triangle"] = triangle
    bound["barycentric"] = barycentric
    bound["height"] = height
    for index in range(len(positions)):
        bound["bones"][index], bound["weights"][index] = vertex_bones[index]

    bones = []
    for tag, _index in sorted(slot_of.items(), key=lambda pair: pair[1]):
        axes, head = _rest_frame(rest_of.get(tag, numpy.eye(4)))
        inverse = numpy.hstack([axes.T, (-axes.T @ head)[:, None]])
        bones.append(struct.pack("<I12f", tag, *inverse.reshape(-1)))

    chunks = [struct.pack("<7I", len(points), len(sheet["triangles"]), len(bones), len(spheres), len(sheet["pairs"]),
                          len(positions), sheet["flags"]),
              struct.pack("<13f", *sheet["params"]), b"".join(bones), particles.tobytes(),
              numpy.asarray(sheet["triangles"], dtype="<u4").tobytes(), spheres.tobytes(),
              b"".join(struct.pack("<II", *pair) for pair in sheet["pairs"]), bound.tobytes()]
    return b"".join(chunks)


def encode_section(sheets: Sequence[bytes]) -> bytes:
    return CLOTH_MAGIC + struct.pack("<II", CLOTH_VERSION, len(sheets)) + b"".join(sheets) if sheets else b""


def _leaf(name: str) -> str:
    leaf = str(name or "").replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    head, dot, tail = leaf.rpartition(".")
    return (head if dot and len(tail) == 3 and tail.isdigit() else leaf).strip().lower()


class ClothRecords:
    """Follows the cloth meshes through decimation and joins, then writes their sheets."""

    def __init__(self) -> None:
        self.sheets: List[Dict[str, Any]] = []
        self.ped_bones: Dict[str, Tuple[Any, int]] = {}
        self.encoded: List[bytes] = []

    def place(self, bake_path: Any, source_armature: Any, source_bones_lower: Dict[str, Any], ped_armature: Any,
              scale_factor: float, z_offset: float) -> int:
        """Reads the bake and puts its cloths on the ped skeleton. Returns how many were placed."""
        items = load_cloth_items(bake_path)
        if not items:
            return 0
        import u2r_chain_joints

        def _joint(name: str):
            pose_bone = u2r_chain_joints.find_source_bone(source_bones_lower, name) if name else None
            return None if pose_bone is None else tuple((source_armature.matrix_world @ pose_bone.matrix).translation)

        self.ped_bones = {
            bone.name: (numpy.array(ped_armature.matrix_world @ bone.matrix_local), int(bone.bone_properties.tag))
            for bone in ped_armature.data.bones
        }
        self.sheets = place_sheets(items, _joint, self.ped_bones, scale_factor, z_offset)
        print(f"[Cloth] {len(self.sheets)} of {len(items)} Unity Cloth component(s) placed on the ped skeleton.", flush=True)
        return len(self.sheets)

    def tag(self, mesh_objs: Sequence[Any]) -> None:
        """Marks the processed meshes built from a cloth renderer (`proc_<name>`), so the mark survives the join."""
        wanted = {_leaf(sheet["name"]): number for number, sheet in enumerate(self.sheets, start=1)}
        found = set()
        for obj in mesh_objs:
            name = obj.name[5:] if obj.name.startswith("proc_") else obj.name
            number = wanted.get(_leaf(name))
            if number is None or not len(obj.data.vertices):
                continue
            attribute = obj.data.attributes.get(CLOTH_ATTR) or obj.data.attributes.new(name=CLOTH_ATTR, type="INT", domain="POINT")
            attribute.data.foreach_set("value", numpy.full(len(obj.data.vertices), number, dtype=numpy.int32))
            found.add(number)
        for number, sheet in enumerate(self.sheets, start=1):
            if number not in found:
                print(f"[Cloth] '{sheet['name']}': its mesh is not part of the export; the cloth was left out.", flush=True)

    def collect(self, mesh_obj: Any, coords: Any, base_index: int) -> None:
        """Binds the final vertices of `mesh_obj` (positions `coords`, numbered from `base_index`)."""
        attribute = mesh_obj.data.attributes.get(CLOTH_ATTR)
        if attribute is None:
            return
        tags = numpy.zeros(len(mesh_obj.data.vertices), dtype=numpy.int32)
        attribute.data.foreach_get("value", tags)
        tag_of_group = {group.index: self.ped_bones[group.name][1] for group in mesh_obj.vertex_groups if group.name in self.ped_bones}
        for number, sheet in enumerate(self.sheets, start=1):
            rows = numpy.nonzero(tags == number)[0]
            if not len(rows) or not len(sheet["triangles"]):
                continue
            influences = [[(tag_of_group[entry.group], float(entry.weight))
                           for entry in mesh_obj.data.vertices[int(row)].groups if entry.group in tag_of_group]
                          for row in rows]
            self.encoded.append(encode_sheet(sheet, rows + base_index, coords[rows], influences, self.ped_bones))

    def section(self) -> bytes:
        return encode_section(self.encoded)
