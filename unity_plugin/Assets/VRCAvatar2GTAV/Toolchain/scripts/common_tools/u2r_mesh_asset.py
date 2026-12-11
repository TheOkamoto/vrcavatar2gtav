"""Skinned renderers whose mesh is a Unity `.asset` (a part split off or generated in the editor), not an FBX.

Such a renderer was listed as active but never imported: an ahoge cut out of the front hair was simply missing.  The
mesh is read from its YAML, placed on the base armature by matching its bind poses to the bones of the same name,
and handed on as a normal skinned object named after its GameObject.
"""

from __future__ import annotations

import itertools
import json
import os
import re
import struct
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

# Unity VertexAttributeFormat: (struct code, bytes, divisor)
_FORMATS = (("f", 4, 1), ("e", 2, 1), ("B", 1, 255), ("b", 1, 127), ("H", 2, 65535), ("h", 2, 32767),
            ("B", 1, 1), ("b", 1, 1), ("H", 2, 1), ("h", 2, 1), ("I", 4, 1), ("i", 4, 1))
_POSITION, _NORMAL, _UV0, _WEIGHTS, _INDICES = 0, 1, 4, 12, 13


def _field(text: str, name: str, default: str = "") -> str:
    found = re.search(rf"(?m)^\s*(?:- )?{name}: ?(\S*)\s*$", text)
    return found.group(1) if found else default


def _yaml_name(value: str) -> str:
    value = value.strip()
    if value.startswith('"'):
        try:
            return str(json.loads(value))
        except ValueError:
            return value.strip('"')
    return value[1:-1].replace("''", "'") if value.startswith("'") else value


def _read_shapes(text: str) -> List[Tuple[str, Dict[int, Tuple[float, float, float]]]]:
    """(name, {vertex: position delta}) of every blendshape, taking the full-weight frame of each."""
    block = text[text.find("m_Shapes:"):text.find("m_BindPose:")]
    moved = [(int(index), (float(pos_x), float(pos_y), float(pos_z))) for pos_x, pos_y, pos_z, index in re.findall(
        r"- vertex: \{x: (\S+), y: (\S+), z: (\S+)\}[\s\S]*?index: (\d+)", block)]
    frames = [(int(first), int(total)) for first, total in re.findall(r"- firstVertex: (\d+)\s+vertexCount: (\d+)", block)]
    shapes = []
    for name, frame, count in re.findall(r"- name: (.*)\s+nameHash: \d+\s+frameIndex: (\d+)\s+frameCount: (\d+)", block):
        first, total = frames[int(frame) + int(count) - 1]
        shapes.append((_yaml_name(name), dict(moved[first: first + total])))
    return shapes


def read_mesh(text: str) -> Optional[Dict[str, Any]]:
    """Positions, normals, uvs, weights, triangles and bind poses of a Mesh asset; None when it cannot be read."""
    if "\nMesh:" not in text or _field(text, "m_MeshCompression", "0") != "0":
        return None
    count = int(_field(text, "m_VertexCount", "0"))
    data = bytes.fromhex(_field(text, "_typelessdata"))
    block = text[text.find("m_VertexData:"):]
    channels = [tuple(int(value) for value in found) for found in re.findall(
        r"- stream: (\d+)\s+offset: (\d+)\s+format: (\d+)\s+dimension: (\d+)", block)]
    if not count or not data or len(channels) <= _POSITION:
        return None
    strides: Dict[int, int] = {}
    for stream, offset, kind, dim in channels:
        if dim & 0xF:
            strides[stream] = max(strides.get(stream, 0), (offset + _FORMATS[kind][1] * (dim & 0xF) + 3) // 4 * 4)
    starts, cursor = {}, 0
    for stream in sorted(strides):
        starts[stream] = cursor
        cursor = (cursor + strides[stream] * count + 15) // 16 * 16

    def channel(number: int) -> Optional[List[Tuple[float, ...]]]:
        if number >= len(channels) or not channels[number][3] & 0xF:
            return None
        stream, offset, kind, dim = channels[number]
        code, _size, divisor = _FORMATS[kind]
        layout = f"<{dim & 0xF}{code}"
        values = [struct.unpack_from(layout, data, starts[stream] + offset + vertex * strides[stream]) for vertex in range(count)]
        return values if divisor == 1 else [tuple(item / divisor for item in row) for row in values]

    raw_index = bytes.fromhex(_field(text, "m_IndexBuffer"))
    code, width = ("I", 4) if _field(text, "m_IndexFormat", "0") == "1" else ("H", 2)
    faces: List[Tuple[int, int, int]] = []
    parts: List[int] = []
    for part in re.split(r"\n  - serializedVersion", text[text.find("m_SubMeshes:"):text.find("m_Shapes:")])[1:]:
        if _field(part, "topology", "0") != "0":
            continue
        first, total, base = (int(_field(part, key, "0")) for key in ("firstByte", "indexCount", "baseVertex"))
        corners = [value + base for value in struct.unpack_from(f"<{total}{code}", raw_index, first // width * width)]
        faces.extend(zip(corners[0::3], corners[1::3], corners[2::3]))
        parts.append(total // 3)
    binds = []
    pose_block = text[text.find("m_BindPose:"):text.find("m_BoneNameHashes:")]
    for entry in re.split(r"\n  - ", pose_block)[1:]:
        values = dict(re.findall(r"(e\d\d): (\S+)", entry))
        binds.append([[float(values[f"e{row}{column}"]) for column in range(4)] for row in range(4)])
    weights, indices = channel(_WEIGHTS), channel(_INDICES)
    if weights is None and indices is not None and len(indices[0]) == 1:
        weights = [(1.0,)] * count  # one bone per vertex: Unity stores no weights at all
    return {
        "positions": channel(_POSITION), "normals": channel(_NORMAL), "uvs": channel(_UV0),
        "weights": weights, "indices": indices, "faces": faces, "parts": parts, "binds": binds,
        "shapes": _read_shapes(text),
    }


def _load(path: Path) -> Optional[Dict[str, Any]]:
    try:
        return read_mesh(path.read_text(encoding="utf-8", errors="replace")) if path.is_file() else None
    except (OSError, ValueError, KeyError, IndexError, struct.error):
        return None


def renderer_bone_names(scene_text: str, component: str, transforms: Mapping[str, Mapping[str, Any]]) -> List[str]:
    """The bone names of a SkinnedMeshRenderer, in the order its mesh indexes them ('' when unknown)."""
    head = re.search(rf"(?m)^--- !u!137 &{re.escape(str(component))}\b.*$", scene_text)
    if head is None:
        return []
    end = scene_text.find("\n--- !u!", head.end())
    block = scene_text[head.end():end if end > 0 else len(scene_text)]
    listed = block[block.find("m_Bones:"):block.find("m_BlendShapeWeights:")]
    return [str((transforms.get(found) or {}).get("name", "") or "") for found in re.findall(r"- \{fileID: (-?\d+)\}", listed)]


def find_asset(guid: str, assets_root: Optional[Path], index: Dict[str, str]) -> Optional[Path]:
    """The `.asset` file with this guid.  The project is walked once, and only when a renderer needs it."""
    if not guid or assets_root is None:
        return None
    if "" not in index:
        index[""] = "walked"
        for folder, _folders, files in os.walk(assets_root):
            for name in files:
                if name.endswith(".asset.meta"):
                    with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as handle:
                        found = re.search(r"(?m)^guid: ([0-9a-f]+)", handle.read(400))
                    if found:
                        index[found.group(1)] = os.path.join(folder, name[: -len(".meta")])
    path = index.get(guid.lower())
    return Path(path) if path else None


def note_renderer(
    found: List[Dict[str, Any]], name: str, asset: Path, scene: Path, component: Any,
    transforms: Mapping[str, Mapping[str, Any]], cache: Dict[str, str],
) -> None:
    """Adds the bake-plan entry of a skinned renderer drawing a Mesh asset."""
    if str(scene) not in cache:
        cache[str(scene)] = Path(scene).read_text(encoding="utf-8", errors="replace")
    bones = renderer_bone_names(cache[str(scene)], str(component), transforms)
    if name and bones and not any(entry["name"] == name and entry["asset"] == str(asset) for entry in found):
        found.append({"name": name, "asset": str(asset), "bones": bones})


def mark_replacements(entries: Sequence[Dict[str, Any]], claimed: Mapping[str, Sequence[str]]) -> None:
    """An asset renderer replaces a same named FBX mesh unless some renderer still draws that name from an FBX."""
    drawn = {str(name) for names in claimed.values() for name in names}
    for entry in entries:
        entry["replaces"] = entry["name"] not in drawn


def fit_signed_axes(source: Sequence[Sequence[float]], target: Sequence[Sequence[float]]):
    """(axis order, signs, scale, offset) taking `source` points onto `target`: any up axis or handedness, any unit."""
    best, best_error = None, float("inf")
    middle = [sum(point[axis] for point in target) / len(target) for axis in range(3)]
    for order in itertools.permutations(range(3)):
        for signs in itertools.product((1.0, -1.0), repeat=3):
            moved = [[signs[axis] * point[order[axis]] for axis in range(3)] for point in source]
            centre = [sum(point[axis] for point in moved) / len(moved) for axis in range(3)]
            spread = sum((point[axis] - centre[axis]) ** 2 for point in moved for axis in range(3))
            if spread <= 1e-12:
                return None
            scale = sum((point[axis] - centre[axis]) * (goal[axis] - middle[axis])
                        for point, goal in zip(moved, target) for axis in range(3)) / spread
            if scale <= 0.0:
                continue
            offset = [middle[axis] - scale * centre[axis] for axis in range(3)]
            error = sum((scale * point[axis] + offset[axis] - goal[axis]) ** 2
                        for point, goal in zip(moved, target) for axis in range(3))
            if error < best_error:
                best, best_error = (order, signs, scale, offset), error
    return best


def import_asset_meshes(
    bpy_mod: Any, mathutils_mod: Any, base_armature: Any, entries: Sequence[Mapping[str, Any]],
    materials: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
) -> List[Any]:
    """Builds the objects for `entries` (name, asset, bones) on the base armature; returns them."""
    built: List[Any] = []
    world = base_armature.matrix_world
    heads = {bone.name: tuple(world @ bone.head_local) for bone in base_armature.data.bones}
    imported = {obj.name: obj for obj in bpy_mod.data.objects if obj.type == "MESH"}
    for entry in entries:
        path = Path(str(entry.get("asset", "")))
        mesh = _load(path)
        names = list(entry.get("bones") or ())
        if mesh is None or mesh["weights"] is None or mesh["indices"] is None or not mesh["faces"]:
            print(f"[MA] Mesh asset of '{entry.get('name')}' cannot be read (compressed or unskinned); it is left out.", flush=True)
            continue
        origins = [tuple(mathutils_mod.Matrix(bind).inverted_safe().translation) for bind in mesh["binds"]]
        pairs = [(origins[index], heads[name]) for index, name in enumerate(names[: len(origins)]) if name in heads]
        fit = fit_signed_axes([one for one, _two in pairs], [two for _one, two in pairs]) if len(pairs) >= 3 else None
        if fit is None:
            print(f"[MA] Mesh asset of '{entry.get('name')}' does not match the avatar's bones; it is left out.", flush=True)
            continue
        order, signs, scale, offset = fit
        used = sorted({corner for face in mesh["faces"] for corner in face})
        slot = {vertex: number for number, vertex in enumerate(used)}

        def place(point: Sequence[float], size: float, shift: Sequence[float]) -> Tuple[float, ...]:
            return tuple(size * signs[axis] * point[order[axis]] + shift[axis] for axis in range(3))

        if entry.get("replaces") and str(entry["name"]) in imported:
            # the renderer's FBX mesh was swapped for this one in the editor: Unity no longer draws the FBX mesh
            bpy_mod.data.objects.remove(imported.pop(str(entry["name"])), do_unlink=True)
        data = bpy_mod.data.meshes.new(str(entry["name"]))
        # Unity winds its front faces clockwise: the other way round in Blender
        data.from_pydata([place(mesh["positions"][vertex], scale, offset) for vertex in used], [],
                         [(slot[one], slot[three], slot[two]) for one, two, three in mesh["faces"]])
        for polygon in data.polygons:
            polygon.use_smooth = True
        if mesh["uvs"] is not None:
            layer = data.uv_layers.new(name="UVMap")
            for loop in data.loops:
                layer.data[loop.index].uv = mesh["uvs"][used[loop.vertex_index]][:2]
        # one material slot per submesh, in order: textures are matched to the Unity materials by slot
        named_mats = (materials or {}).get(str(entry["name"])) or ()
        first_face = 0
        for part, total in enumerate(mesh["parts"]):
            title = str(named_mats[part].get("name", "")) if part < len(named_mats) else ""
            title = title or f"{entry['name']}_{part}"
            data.materials.append(bpy_mod.data.materials.get(title) or bpy_mod.data.materials.new(title))
            for number in range(first_face, first_face + total):
                data.polygons[number].material_index = part
            first_face += total
        data.update()
        if mesh["normals"] is not None:
            data.use_auto_smooth = True
            data.normals_split_custom_set_from_vertices([
                mathutils_mod.Vector(place(mesh["normals"][vertex][:3], 1.0, (0.0, 0.0, 0.0))).normalized() for vertex in used])
        item = bpy_mod.data.objects.new(str(entry["name"]), data)
        bpy_mod.context.scene.collection.objects.link(item)
        named = [index for index, name in enumerate(names[: len(origins)]) if name in heads]
        groups: Dict[str, Any] = {}
        for vertex in used:
            for weight, index in zip(mesh["weights"][vertex], mesh["indices"][vertex]):
                if weight <= 0.0 or index >= len(origins):
                    continue
                name = names[index] if index < len(names) else ""
                if name not in heads:  # a bone the scene does not name: the closest named one in the bind pose
                    name = names[min(named, key=lambda other: sum((here - there) ** 2 for here, there in zip(origins[other], origins[index])))]
                if name not in groups:
                    groups[name] = item.vertex_groups.new(name=name)
                groups[name].add([slot[vertex]], float(weight), "ADD")
        if mesh["shapes"]:
            item.shape_key_add(name="Basis", from_mix=False)
        for title, moves in mesh["shapes"]:
            key = item.shape_key_add(name=title, from_mix=False)
            key.value = 0.0
            for vertex, delta in moves.items():
                if vertex in slot:
                    key.data[slot[vertex]].co += mathutils_mod.Vector(place(delta, scale, (0.0, 0.0, 0.0)))
        item.parent = base_armature
        item.matrix_parent_inverse = world.inverted_safe()
        item.modifiers.new("Armature", "ARMATURE").object = base_armature
        print(f"[MA] Imported mesh asset '{item.name}' ({len(mesh['faces'])} triangles).", flush=True)
        built.append(item)
    return built
