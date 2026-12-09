"""
u2r_collider_export.py
Places the avatar's VRCPhysBoneColliders (exported by U2RColliderExport.cs in the NDMF bake) on the GTA V ped skeleton and
hands them to the PhysBone chains that collide with them, for `GTAVPhysBones.ini` (`collider_*` keys of a `[Chain_*]`).

Like the particles, every collider comes relative to a humanoid bone together with the places of that bone's child joints in
the same frame; the same joints found on the Blender armature give the rotation and scale between both worlds.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy

from u2r_particle_export import _vec, fit_mirrored_rotation, gta_bone_for_human

MAX_COLLIDERS_PER_CHAIN = 24
CURVE_SAMPLES = 8


def load_collider_bake(bake_path: Any) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Collider and collider-link records of the NDMF bake JSON."""
    if not bake_path or not Path(bake_path).is_file():
        return [], []
    try:
        data = json.loads(Path(bake_path).read_text(encoding="utf-8", errors="ignore"))
    except (OSError, ValueError):
        return [], []
    if not isinstance(data, dict):
        return [], []
    items = [row for row in data.get("collider_items") or () if isinstance(row, dict) and row.get("key")]
    links = [row for row in data.get("collider_links") or () if isinstance(row, dict) and row.get("colliders")]
    return items, links


def _round(values: Sequence[float]) -> List[float]:
    return [round(float(value), 5) for value in values]


def place_colliders(
    items: Sequence[Dict[str, Any]],
    joint_position: Callable[[str], Optional[Sequence[float]]],
    ped_bones: Dict[str, Tuple[Any, int]],
    scale_factor: float,
    z_offset: float,
) -> Dict[str, Dict[str, Any]]:
    """Colliders in the frame of the ped bone that carries them, by key. Lengths are GTA metres; the unit scale of the
    Unity avatar travels with each one as `unity_to_gta` so that PhysBone radii can follow it."""
    placed: Dict[str, Dict[str, Any]] = {}
    for item in items:
        anchor = joint_position(str(item.get("anchor", "")))
        target = ped_bones.get(gta_bone_for_human(str(item.get("human_bone", ""))))
        if anchor is None or target is None:
            continue
        anchor = numpy.asarray(anchor, dtype=float)
        pairs = [(_vec(point), joint_position(str(name)))
                 for name, point in zip(item.get("joint_names") or (), item.get("joint_points") or ())]
        pairs = [(point, numpy.asarray(found, dtype=float) - anchor) for point, found in pairs if found is not None]
        fit = fit_mirrored_rotation([pair[0] for pair in pairs], [pair[1] for pair in pairs])
        if fit is None:
            continue
        rotation, unity_scale = fit
        matrix = numpy.asarray(target[0], dtype=float)
        axis_lengths = numpy.linalg.norm(matrix[:3, :3], axis=0)
        axes = matrix[:3, :3] / numpy.where(axis_lengths > 1e-9, axis_lengths, 1.0)
        to_bone = axes.T @ rotation
        total = unity_scale * float(scale_factor)
        world = (anchor + rotation @ (numpy.array(_vec(item.get("position"))) * unity_scale)) * float(scale_factor)
        world[2] += float(z_offset)
        long_axis = to_bone @ numpy.array(_vec(item.get("axis")) if item.get("axis") else [0.0, 1.0, 0.0])
        length = float(numpy.linalg.norm(long_axis))
        long_axis = long_axis / length if length > 1e-9 else numpy.array([0.0, 0.0, 1.0])
        shape = int(item.get("shape", 0))
        placed[str(item["key"])] = {
            "name": str(item.get("path", item["key"])),
            "bone_tag": int(target[1]),
            "shape": shape if shape in (0, 1, 2) else 0,
            "radius": round(max(0.0, float(item.get("radius", 0.0))) * total, 5),
            "height": round(max(0.0, float(item.get("height", 0.0))) * total, 5),
            "position": _round(axes.T @ (world - matrix[:3, 3])),
            "axis": _round(long_axis),
            "inside": bool(item.get("inside", False)),
            "bones_as_spheres": bool(item.get("bones_as_spheres", False)),
            "unity_to_gta": float(total),
        }
    return placed


def attach_to_chains(
    chain_records: Sequence[Dict[str, Any]],
    chain_specs: Sequence[Tuple[str, str, Sequence[str], Sequence[str]]],
    placed: Dict[str, Dict[str, Any]],
    links: Sequence[Dict[str, Any]],
) -> int:
    """Give every chain the colliders of the PhysBone it came from (`collision` key of the chain record). A chain belongs to
    the link whose transforms hold its first source bone. Returns how many chains collide with something."""
    spec_by_name = {str(spec[1]): spec for spec in chain_specs}
    link_bones = [({str(name).strip().lower() for name in link.get("bones") or ()}, link) for link in links]
    attached = 0
    for record in chain_records:
        spec = spec_by_name.get(str(record.get("name", "")))
        if spec is None or not spec[2]:
            continue
        first = str(spec[2][0]).strip().lower()
        shapes: List[Dict[str, Any]] = []
        seen = set()
        radius = 0.0
        curve: List[float] = []
        for names, link in link_bones:
            if first not in names or not link.get("allow_collision", True):
                continue
            for key in link.get("colliders") or ():
                found = placed.get(str(key))
                if found is not None and str(key) not in seen and len(shapes) < MAX_COLLIDERS_PER_CHAIN:
                    seen.add(str(key))
                    shapes.append(found)
                    radius = max(radius, float(link.get("radius", 0.0)) * found["unity_to_gta"])
                    if not curve:
                        curve = [float(value) for value in link.get("radius_curve") or ()]
        if not shapes:
            continue
        record["collision"] = {
            "radius": round(radius, 5),
            "radius_curve": _round(curve[:CURVE_SAMPLES]),
            "colliders": [{key: value for key, value in shape.items() if key != "unity_to_gta"} for shape in shapes],
        }
        attached += 1
    return attached


def place_on_blender_rig(bake_path: Any, source_armature: Any, source_bones_lower: Dict[str, Any], ped_armature: Any,
                         scale_factor: float, z_offset: float) -> Tuple[Dict[str, Dict[str, Any]], List[Dict[str, Any]]]:
    """`place_colliders` fed by the Blender armatures of the build; returns (placed colliders, links)."""
    items, links = load_collider_bake(bake_path)
    if not items or not links:
        return {}, []
    import u2r_chain_joints

    def _joint(name: str):
        pose_bone = u2r_chain_joints.find_source_bone(source_bones_lower, name) if name else None
        return None if pose_bone is None else tuple((source_armature.matrix_world @ pose_bone.matrix).translation)

    ped_bones = {
        bone.name: (numpy.array(ped_armature.matrix_world @ bone.matrix_local), int(bone.bone_properties.tag))
        for bone in ped_armature.data.bones
    }
    placed = place_colliders(items, _joint, ped_bones, scale_factor, z_offset)
    print(f"[Colliders] {len(placed)} of {len(items)} PhysBone collider(s) placed on the ped skeleton.", flush=True)
    return placed, links
