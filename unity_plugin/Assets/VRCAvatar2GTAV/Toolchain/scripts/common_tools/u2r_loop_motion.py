"""
u2r_loop_motion.py
==================
Accessories that move by themselves (their own looping Animator, sampled by `Vrc2GtavLoopMotion.cs`).

The bake gives rigid moves in Unity avatar space. Each moving mesh is measured in both spaces (its box in the scene
and the box of its exported vertices), which yields the scale and offset between them; the moves are rewritten in game
space and shipped in `u2r_morph.bin` after the shapes, for `u2r_loop_motion.hpp`:

"LOOP", u32 track_count, then per track: f32 period, u32 sample_count, f32[sample_count * 7] (quat xyzw, shift),
u32 entry_count, u32[entry_count] vertex, f32[entry_count] weight.
"""

import json
import math
import re
import struct
from typing import Any, Dict, List, Sequence

LOOP_PROP = "u2r_loop_motion"
LOOP_ATTR = "u2r_loop_part"  # + part number: the weight of each vertex in that part
LOOP_MESH_ATTR = "u2r_loop_mesh"
LOOP_MAGIC = b"LOOP"


def to_game_axes(vector: Sequence[float]) -> List[float]:
    """Unity (x right, y up, z forward) to exported ped space: the body faces -y, so its right side is -x; z is up."""
    return [-float(vector[0]), -float(vector[2]), float(vector[1])]


def to_game_move(sample: Sequence[float], scale: float, offset: Sequence[float]) -> List[float]:
    """One baked sample as `(quat, shift)` acting on game space positions."""
    # the change of axes mirrors handedness, so the rotation axis is mapped and negated
    quat_x, quat_y, quat_z = (-value for value in to_game_axes(sample[:3]))
    quat_real = sample[3]
    shift = to_game_axes(sample[4:7])
    turned = rotate((quat_x, quat_y, quat_z, quat_real), offset)
    return [quat_x, quat_y, quat_z, quat_real] + [scale * shift[axis] + offset[axis] - turned[axis] for axis in range(3)]


def rotate(quat: Sequence[float], point: Sequence[float]) -> List[float]:
    quat_x, quat_y, quat_z, quat_real = quat
    cross = (
        2.0 * (quat_y * point[2] - quat_z * point[1]),
        2.0 * (quat_z * point[0] - quat_x * point[2]),
        2.0 * (quat_x * point[1] - quat_y * point[0]),
    )
    return [
        point[0] + quat_real * cross[0] + quat_y * cross[2] - quat_z * cross[1],
        point[1] + quat_real * cross[1] + quat_z * cross[0] - quat_x * cross[2],
        point[2] + quat_real * cross[2] + quat_x * cross[1] - quat_y * cross[0],
    ]


def _bone_key(raw: Any) -> str:
    return re.sub(r"(__inst\d+|\.\d{3})+$", "", str(raw or "")).strip().lower()


def _plain_name(raw: Any) -> str:
    return re.sub(r"(__inst\d+|\.\d{3})+$", "", str(raw or "")).strip().lower()


def is_loops_only(animator_options: Any) -> bool:
    """
    Animator export explicitly off but a bake given: only the looping accessories of that bake are shipped. This is
    what a story character takes, with no menu and none of the items the menu would bring along hidden.
    """
    options = animator_options if isinstance(animator_options, dict) else {}
    overrides = options.get("layer_overrides") if isinstance(options.get("layer_overrides"), dict) else {}
    given = {key for key, value in overrides.items() if str(value or "").strip()}
    return options.get("export") is False and given == {"ndmf_bake"}


def load_loop_items(bake_path: Any) -> List[Dict[str, Any]]:
    """Reads animated loop-motion accessory records from NDMF bake JSON."""
    if not bake_path or not getattr(bake_path, "is_file", lambda: False)():
        return []
    try:
        data = json.loads(bake_path.read_text(encoding="utf-8", errors="ignore"))
    except (OSError, ValueError):
        return []
    items: List[Dict[str, Any]] = []
    for raw in (data.get("loop_items") if isinstance(data, dict) else None) or ():
        motions = [motion for motion in (raw.get("motions") or ()) if motion.get("samples") and float(motion.get("period", 0.0)) > 0.0]
        renderer = str(raw.get("renderer", "") or "").strip("/")
        if not renderer or not motions:
            continue
        fbx_raw = str(raw.get("fbx", "") or "").strip()
        fbx_stem = fbx_raw.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0].lower() if fbx_raw else ""
        items.append({
            "renderer": renderer,
            "orig_name": str(raw.get("orig_name", "") or "").strip(),
            "mesh": str(raw.get("mesh", "") or "").strip(),
            "fbx": fbx_stem,
            "center": [float(raw.get("center", {}).get(axis, 0.0)) for axis in ("x", "y", "z")],
            "size": [float(raw.get("size", {}).get(axis, 0.0)) for axis in ("x", "y", "z")],
            "motions": motions,
        })
    return items


def tag_loop_objects(objs: Sequence[Any], spec: Dict[str, Any]) -> None:
    loops = {_plain_name(name): record for name, record in (spec.get("mesh_loops") or {}).items()}
    if not loops:
        return
    for obj in objs:
        if getattr(obj, "type", None) != "MESH":
            continue
        record = loops.get(_plain_name(obj.name))
        if record is not None:
            obj[LOOP_PROP] = json.dumps(
                {"center": record["center"], "size": record["size"], "motions": record["motions"]}
            )


def carry_tag(src_obj: Any, new_obj: Any) -> None:
    if src_obj.get(LOOP_PROP):
        new_obj[LOOP_PROP] = src_obj[LOOP_PROP]


class LoopRecords:
    """Follows moving meshes through decimation and joins, then writes their tracks."""

    def __init__(self) -> None:
        self.meshes: List[Dict[str, Any]] = []  # {"center", "size", "parts": [(part_number, motion)]}
        self.part_count = 0

    def tag(self, src_obj: Any, new_mesh: Any, kept_orig_indices: Sequence[int]) -> None:
        import numpy

        raw = src_obj.get(LOOP_PROP) if hasattr(src_obj, "get") else None
        if not raw or len(kept_orig_indices) != len(new_mesh.vertices):
            return
        record = json.loads(raw)
        group_names = {group.index: _bone_key(group.name) for group in getattr(src_obj, "vertex_groups", ())}
        parts = []
        for motion in record["motions"]:
            wanted = {_bone_key(name) for name in motion.get("bones") or ()}
            weights = numpy.ones(len(new_mesh.vertices), dtype=numpy.float32)
            if wanted:
                for row, source_index in enumerate(kept_orig_indices):
                    groups = src_obj.data.vertices[int(source_index)].groups
                    total = sum(item.weight for item in groups)
                    moving = sum(item.weight for item in groups if group_names.get(item.group) in wanted)
                    weights[row] = moving / total if total > 0.0 else 0.0
            if not weights.max(initial=0.0) > 0.001:
                continue
            attribute = new_mesh.attributes.new(name=f"{LOOP_ATTR}{self.part_count}", type="FLOAT", domain="POINT")
            attribute.data.foreach_set("value", weights)
            parts.append((self.part_count, motion))
            self.part_count += 1
        if not parts:
            return
        self.meshes.append({"center": record["center"], "size": record["size"], "parts": parts, "ids": [], "points": []})
        attribute = new_mesh.attributes.new(name=LOOP_MESH_ATTR, type="INT", domain="POINT")
        attribute.data.foreach_set("value", numpy.full(len(new_mesh.vertices), len(self.meshes), dtype=numpy.int32))
        self.meshes[-1]["weights"] = {number: [] for number, _motion in parts}

    def collect(self, mesh: Any, coords: Any, base_index: int) -> None:
        import numpy

        attribute = mesh.attributes.get(LOOP_MESH_ATTR)
        if attribute is None:
            return
        tags = numpy.zeros(len(mesh.vertices), dtype=numpy.int32)
        attribute.data.foreach_get("value", tags)
        for mesh_id, entry in enumerate(self.meshes, start=1):
            rows = numpy.nonzero(tags == mesh_id)[0]
            if not len(rows):
                continue
            entry["ids"].append(rows + base_index)
            entry["points"].append(coords[rows])
            for number, _motion in entry["parts"]:
                weights = numpy.zeros(len(mesh.vertices), dtype=numpy.float32)
                mesh.attributes[f"{LOOP_ATTR}{number}"].data.foreach_get("value", weights)
                entry["weights"][number].append(weights[rows])

    def tracks(self) -> List[Dict[str, Any]]:
        import numpy

        tracks = []
        for entry in self.meshes:
            if not entry["ids"]:
                continue
            ids = numpy.concatenate(entry["ids"])
            points = numpy.concatenate(entry["points"])
            low, high = points.min(axis=0), points.max(axis=0)
            diagonal = math.sqrt(sum(float(value) ** 2 for value in entry["size"]))
            if diagonal <= 1e-6:
                continue
            scale = float(numpy.linalg.norm(high - low)) / diagonal
            center = to_game_axes(entry["center"])
            offset = [float(low[axis] + high[axis]) * 0.5 - scale * center[axis] for axis in range(3)]
            for number, motion in entry["parts"]:
                weights = numpy.concatenate(entry["weights"][number])
                moving = numpy.nonzero(weights > 0.001)[0]
                baked = motion["samples"]
                moves = [value for start in range(0, len(baked), 7) for value in to_game_move(baked[start:start + 7], scale, offset)]
                tracks.append({"period": float(motion["period"]), "samples": moves, "ids": ids[moving], "weights": weights[moving]})
        return tracks


def encode_tracks(tracks: Sequence[Dict[str, Any]]) -> bytes:
    import numpy

    if not tracks:
        return b""
    chunks = [LOOP_MAGIC, struct.pack("<I", len(tracks))]
    for track in tracks:
        samples = numpy.asarray(track["samples"], dtype="<f4")
        ids = numpy.asarray(track["ids"], dtype="<u4")
        chunks.append(struct.pack("<fI", track["period"], len(samples) // 7))
        chunks.append(samples.tobytes())
        chunks.append(struct.pack("<I", len(ids)))
        chunks.append(ids.tobytes())
        chunks.append(numpy.asarray(track["weights"], dtype="<f4").tobytes())
    return b"".join(chunks)
