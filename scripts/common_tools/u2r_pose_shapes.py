"""Meshes the avatar's FX layer deforms with bones that are not the body's (a fan opened by turning its ribs).

The game has no such bones, so the Unity export bakes the vertices (`<avatar>_pose_shapes.bin`, U2RPoseShapeExport):
how the starting state differs from the model, and one pose per other shape the clips make. Here the starting state
is applied to the imported mesh and each pose becomes a shape key, which the exported clips already drive.
"""

from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy

import vrc2gtav_paths as project_paths

MATCH_LIMIT = 0.01  # metres between a Unity vertex and the imported one it belongs to
MATCH_SHARE = 0.8   # below this share of matched vertices the mesh is not the one Unity baked


def load_pose_file(path: Any) -> List[Dict[str, Any]]:
    """Per mesh: `name`, `rest` (N x 3, Unity avatar space), `start` (offsets) and `poses` [(name, offsets)]."""
    data = Path(path).read_bytes()
    if data[:4] != b"U2PS":
        raise ValueError("not a pose shape file")
    cursor = [4]

    def _int() -> int:
        value = struct.unpack_from("<i", data, cursor[0])[0]
        cursor[0] += 4
        return value

    def _text() -> str:
        length = _int()
        value = data[cursor[0]:cursor[0] + length].decode("utf-8")
        cursor[0] += length
        return value

    def _points(count: int) -> Any:
        value = numpy.frombuffer(data, "<f4", count * 3, cursor[0]).reshape(count, 3).astype(float)
        cursor[0] += count * 12
        return value

    pieces = []
    for _piece in range(_int()):
        name, count = _text(), _int()
        piece = {"name": name, "rest": _points(count), "start": _points(count)}
        piece["poses"] = [(_text(), _points(count)) for _pose in range(_int())]
        pieces.append(piece)
    return pieces


def load_pose_bones(path: Any) -> List[Dict[str, Any]]:
    """Per transform the starting state moved: `name`, `rest` (its place before) and `delta` (3 x 4), Unity space."""
    data = Path(path).read_bytes()
    cursor = 8
    for _piece in range(struct.unpack_from("<i", data, 4)[0]):  # past the meshes
        cursor += 4 + struct.unpack_from("<i", data, cursor)[0]
        count = struct.unpack_from("<i", data, cursor)[0]
        cursor += 4 + 2 * count * 12
        poses = struct.unpack_from("<i", data, cursor)[0]
        cursor += 4
        for _pose in range(poses):
            cursor += 4 + struct.unpack_from("<i", data, cursor)[0] + count * 12
    bones = []
    if cursor + 4 > len(data):
        return bones
    total = struct.unpack_from("<i", data, cursor)[0]
    cursor += 4
    for _bone in range(total):
        length = struct.unpack_from("<i", data, cursor)[0]
        name = data[cursor + 4:cursor + 4 + length].decode("utf-8")
        cursor += 4 + length
        values = numpy.frombuffer(data, "<f4", 15, cursor).astype(float)
        cursor += 60
        bones.append({"name": name, "rest": values[:3], "delta": values[3:].reshape(3, 4)})
    return bones


def bone_motion(delta: Any, mirror: float, scale: float, shift: Any) -> Any:
    """A Unity space 3 x 4 motion as the same motion of the imported scene: (rotation 3 x 3, translation)."""
    axes = numpy.array([[mirror, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]])
    turn = axes @ delta[:, :3] @ axes.T
    return turn, scale * axes @ delta[:, 3] + shift - turn @ shift


def _same_bone(blender_name: str, unity_name: str) -> bool:
    """Blender adds `.001` to a name it already has; Unity names may well carry such a number themselves."""
    extra = blender_name[len(unity_name):]
    return blender_name.startswith(unity_name) and (not extra or (len(extra) == 4 and extra[0] == "." and extra[1:].isdigit()))


def move_bones(bpy: Any, armature: Any, bones: Sequence[Dict[str, Any]], mirror: float, scale: float, shift: Any) -> int:
    """Moves the armature's rest bones with the starting state; each is found by name and place."""
    if armature is None or not bones:
        return 0
    world = armature.matrix_world.copy()
    inverse = world.inverted()
    heads = {bone.name: numpy.array(world @ bone.head_local) for bone in armature.data.bones}
    planned = {}
    for item in bones:
        place = to_blender(item["rest"][None, :], mirror)[0] * scale + shift
        near = [(float(numpy.linalg.norm(head - place)), name) for name, head in heads.items() if _same_bone(name, item["name"])]
        if near and min(near)[0] < 0.05:
            planned[min(near)[1]] = bone_motion(item["delta"], mirror, scale, shift)
    if not planned:
        return 0
    bpy.context.view_layer.objects.active = armature
    bpy.ops.object.mode_set(mode="EDIT")
    edit_bones = armature.data.edit_bones
    placed = {}
    for name, (turn, offset) in planned.items():
        bone = edit_bones[name]
        ends = [numpy.array(world @ point) for point in (bone.head, bone.tail)]
        facing = numpy.array(world.to_3x3() @ bone.z_axis)
        placed[name] = ([turn @ point + offset for point in ends], turn @ facing)
    for bone in edit_bones:
        if bone.name in placed or (bone.parent and bone.parent.name in placed):
            bone.use_connect = False  # a connected child would be dragged along instead of placed
    turn_back = inverse.to_3x3()
    for name, ((head, tail), facing) in placed.items():
        bone = edit_bones[name]
        bone.head = inverse @ type(bone.head)(head)
        bone.tail = inverse @ type(bone.tail)(tail)
        bone.align_roll(turn_back @ type(bone.head)(facing))
    bpy.ops.object.mode_set(mode="OBJECT")
    return len(placed)


def to_blender(points: Any, mirror: float) -> Any:
    """Unity (x right, y up, z forward) to the imported scene (z up, facing -y); `mirror` is the sign of x."""
    points = numpy.asarray(points, dtype=float)
    return numpy.stack([points[:, 0] * mirror, -points[:, 2], points[:, 1]], axis=1)


def match_vertices(points: Any, rest: Any, limit: float = MATCH_LIMIT) -> Any:
    """For each of `points`, the index of the nearest `rest` point within `limit`, else -1."""
    cells: Dict[tuple, List[int]] = {}
    for index, key in enumerate(map(tuple, numpy.floor(rest / limit).astype(int).tolist())):
        cells.setdefault(key, []).append(index)
    found = numpy.full(len(points), -1, dtype=int)
    steps = [(off_x, off_y, off_z) for off_x in (-1, 0, 1) for off_y in (-1, 0, 1) for off_z in (-1, 0, 1)]
    for number, key in enumerate(numpy.floor(points / limit).astype(int).tolist()):
        near = [index for off_x, off_y, off_z in steps for index in cells.get((key[0] + off_x, key[1] + off_y, key[2] + off_z), ())]
        if not near:
            continue
        gaps = ((rest[near] - points[number]) ** 2).sum(axis=1)
        if gaps.min() <= limit * limit:
            found[number] = near[int(gaps.argmin())]
    return found


def place_cloud(world: Any, rest: Any) -> Any:
    """Where the imported vertices are in what Unity baked: (found, mirror, scale, shift).

    The two differ by the sign of x and, when the avatar root is scaled in the scene, by a uniform scale.
    """
    best = (numpy.full(len(world), -1, dtype=int), -1.0, 1.0, numpy.zeros(3))
    if not len(world) or not len(rest):
        return best
    for mirror in (-1.0, 1.0):
        cloud = to_blender(rest, mirror)
        size = float(numpy.linalg.norm(cloud.max(0) - cloud.min(0)))
        fitted = float(numpy.linalg.norm(world.max(0) - world.min(0))) / size if size > 1e-9 else 1.0
        shift = (world.max(0) + world.min(0)) / 2 - fitted * (cloud.max(0) + cloud.min(0)) / 2
        for scale, offset in ((1.0, 0.0), (fitted, shift)):
            found = match_vertices(world, cloud * scale + offset)
            if (found >= 0).sum() > (best[0] >= 0).sum():
                best = (found, mirror, scale, numpy.zeros(3) + offset)
    return best


def pose_file_of(bake_path: Any) -> Optional[Path]:
    """The pose shape file an NDMF bake names, or None."""
    bake = Path(str(bake_path or ""))
    if not bake.is_file():
        return None
    named = str(json.loads(bake.read_text(encoding="utf-8-sig")).get("pose_shape_file") or "")
    found = Path(project_paths.to_host_path(named)) if named else None
    return found if found and found.is_file() else None


def apply_pose_shapes(mathutils: Any, bake_path: Any, mesh_objs: Sequence[Any], bpy: Any = None,
                      armature: Any = None) -> int:
    """Puts each baked mesh (and the armature's moved bones) in its starting state and adds its poses as shape keys."""
    source = pose_file_of(bake_path)
    if source is None:
        return 0
    changed = 0
    fit = None
    for piece in load_pose_file(source):
        for obj in mesh_objs:
            if obj.name.rsplit(".", 1)[0] != piece["name"] and obj.name != piece["name"]:
                continue
            matrix = numpy.array(obj.matrix_world)
            local = numpy.array([tuple(vertex.co) for vertex in obj.data.vertices], dtype=float)
            world = local @ matrix[:3, :3].T + matrix[:3, 3]
            found, mirror, scale, shift = place_cloud(world, piece["rest"])
            share = float((found >= 0).mean()) if len(found) else 0.0
            if share < MATCH_SHARE:
                print(f"[Pose] '{obj.name}': only {share:.0%} of the vertices match what Unity baked; left as it is.", flush=True)
                continue
            back = numpy.linalg.inv(matrix[:3, :3])

            def _offsets(values: Any) -> Any:
                moved = to_blender(values, mirror) * scale @ back.T
                return numpy.where(found[:, None] >= 0, moved[numpy.maximum(found, 0)], 0.0)

            _shift(obj, mathutils, _offsets(piece["start"]))
            if piece["poses"]:
                _add_poses(obj, mathutils, [(name, _offsets(values)) for name, values in piece["poses"]])
            changed += 1
            fit = (mirror, scale, shift)
            print(f"[Pose] '{obj.name}': starting state applied, {len(piece['poses'])} pose shape(s), {share:.0%} matched"
                  f" (scale {scale:.3f}).", flush=True)
    if fit and bpy is not None:
        moved = move_bones(bpy, armature, load_pose_bones(source), *fit)
        print(f"[Pose] {moved} bone(s) moved to the starting state.", flush=True)
    return changed


def _shift(obj: Any, mathutils: Any, offsets: Any) -> None:
    """Moves the vertices and every shape key by `offsets` (object space)."""
    blocks = obj.data.shape_keys.key_blocks if obj.data.shape_keys else []
    layers = [obj.data.vertices] + [block.data for block in blocks]
    for layer in layers:
        for point, offset in zip(layer, offsets):
            point.co = point.co + mathutils.Vector(offset)


def _add_poses(obj: Any, mathutils: Any, poses: Sequence[Any]) -> None:
    if not obj.data.shape_keys:
        obj.shape_key_add(name="Basis", from_mix=False)
    basis = obj.data.shape_keys.key_blocks[0]
    for name, offsets in poses:
        block = obj.shape_key_add(name=name, from_mix=False)
        for point, rest, offset in zip(block.data, basis.data, offsets):
            point.co = rest.co + mathutils.Vector(offset)
        block.value = 0.0
