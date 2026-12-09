"""
u2r_particle_export.py
Places the avatar's ParticleSystems (exported by U2RParticleExport.cs in the NDMF bake) on the GTA V ped skeleton and
ships them as `u2r_particles.json` plus their textures, for `u2r/u2r_particle_runtime.hpp`.

Unity hands over every emitter relative to a humanoid bone, with the places of that bone's child joints in the same
frame. The same joints found on the Blender armature give the rotation and scale between both worlds, so no axis
convention is assumed and the A-pose given to the arms is followed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy

PARTICLE_FILE_NAME = "u2r_particles.json"
TEXTURE_PREFIX = "u2r_particle_"
_TEXTURE_LIMIT = 512
_GRAVITY = 9.81

_TORSO_BONES = {
    "Hips": "SKEL_Pelvis", "Spine": "SKEL_Spine1", "Chest": "SKEL_Spine2", "UpperChest": "SKEL_Spine3",
    "Neck": "SKEL_Neck_1", "Head": "SKEL_Head", "LeftEye": "SKEL_Head", "RightEye": "SKEL_Head", "Jaw": "SKEL_Head",
}
_SIDE_BONES = {
    "Shoulder": "Clavicle", "UpperArm": "UpperArm", "LowerArm": "Forearm", "Hand": "Hand",
    "UpperLeg": "Thigh", "LowerLeg": "Calf", "Foot": "Foot", "Toes": "Toe0",
}
_FINGERS = ("Thumb", "Index", "Middle", "Ring", "Little")
_SEGMENTS = ("Proximal", "Intermediate", "Distal")


def gta_bone_for_human(human_bone: str) -> str:
    """GTA V ped bone standing for a Unity `HumanBodyBones` name."""
    if human_bone in _TORSO_BONES:
        return _TORSO_BONES[human_bone]
    side = "L" if human_bone.startswith("Left") else "R" if human_bone.startswith("Right") else ""
    if not side:
        return "SKEL_Pelvis"
    rest = human_bone[4 if side == "L" else 5:]
    if rest in _SIDE_BONES:
        return f"SKEL_{side}_{_SIDE_BONES[rest]}"
    for finger_index, finger in enumerate(_FINGERS):
        for segment_index, segment in enumerate(_SEGMENTS):
            if rest == finger + segment:
                return f"SKEL_{side}_Finger{finger_index}{segment_index}"
    return "SKEL_Pelvis"


def load_particle_items(bake_path: Any) -> List[Dict[str, Any]]:
    """Particle records of the NDMF bake JSON."""
    if not bake_path or not Path(bake_path).is_file():
        return []
    try:
        data = json.loads(Path(bake_path).read_text(encoding="utf-8", errors="ignore"))
    except (OSError, ValueError):
        return []
    rows = data.get("particle_items") if isinstance(data, dict) else None
    return [row for row in rows or () if isinstance(row, dict) and row.get("path")]


def _vec(raw: Any, keys: str = "xyz") -> List[float]:
    source = raw if isinstance(raw, dict) else {}
    return [float(source.get(key) if source.get(key) is not None else 0.0) for key in keys]  # a JSON null reads as 0


def _rounded(values: Sequence[float]) -> List[float]:
    return [round(float(value), 5) for value in values]


def fit_mirrored_rotation(unity_points: Sequence, blender_points: Sequence) -> Optional[Tuple[numpy.ndarray, float]]:
    """Orthogonal map (with a mirror: Unity is left-handed) and scale taking `unity_points` onto `blender_points`."""
    source = numpy.asarray(unity_points, dtype=float).reshape(-1, 3)
    target = numpy.asarray(blender_points, dtype=float).reshape(-1, 3)
    if len(source) < 2 or len(source) != len(target):
        return None
    source_length = float(numpy.linalg.norm(source, axis=1).sum())
    scale = float(numpy.linalg.norm(target, axis=1).sum()) / source_length if source_length > 1e-6 else 0.0
    if scale <= 1e-6:
        return None
    left, spread, right_trans = numpy.linalg.svd(source.T @ target)
    if spread[1] <= 1e-9 * max(spread[0], 1e-12):  # all joints on one line: the roll around it is unknown
        return None
    right = right_trans.T
    if numpy.linalg.det(right @ left.T) > 0.0:
        right[:, 2] *= -1.0
    return right @ left.T, scale


def place_emitters(
    items: Sequence[Dict[str, Any]],
    joint_position: Callable[[str], Optional[Sequence[float]]],
    ped_bones: Dict[str, Tuple[Any, int]],
    scale_factor: float,
    z_offset: float,
) -> List[Dict[str, Any]]:
    """Emitters in the frame of the ped bone that carries them.

    `joint_position` gives the posed world position of a source armature bone; `ped_bones` maps a GTA bone name to
    (4x4 rest matrix in ped space, bone tag)."""
    placed: List[Dict[str, Any]] = []
    parents: List[str] = []
    for item in items:
        if all(item.get("chain_active") or (True,)):  # only effects the avatar has to switch on are ported
            continue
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
        axes = matrix[:3, :3] / numpy.where(axis_lengths > 1e-9, axis_lengths, 1.0)  # a zero-scale bone must not give NaN
        to_bone = axes.T @ rotation
        total = unity_scale * float(scale_factor)
        world = (anchor + rotation @ (numpy.array(_vec(item.get("position"))) * unity_scale)) * float(scale_factor)
        world[2] += float(z_offset)

        def _lengths(key: str) -> List[float]:
            return _rounded(value * total for value in _vec(item.get(key), "xy"))

        record: Dict[str, Any] = {
            "path": str(item["path"]),
            "chain_paths": [str(path) for path in item.get("chain_paths") or ()],
            "chain_active": [bool(flag) for flag in item.get("chain_active") or ()],
            "bone_tag": int(target[1]),
            "position": _rounded(axes.T @ (world - matrix[:3, 3])),
            "forward": _rounded(to_bone @ numpy.array(_vec(item.get("forward")))),
            "upward": _rounded(to_bone @ numpy.array(_vec(item.get("upward")))),
            "lifetime": _rounded(_vec(item.get("lifetime"), "xy")),
            "speed": _lengths("speed"),
            "size": _rounded(value * (float(item.get("mesh_extent", 1.0)) if int(item.get("render_mode", 0)) == 4 else 1.0)
                             for value in _lengths("size")),
            "rotation": _rounded(_vec(item.get("rotation"), "xy")),
            "gravity": _rounded(value * _GRAVITY * total for value in _vec(item.get("gravity"), "xy")),
            "color_low": _rounded(_vec(item.get("color_low"), "rgba")),
            "color_high": _rounded(_vec(item.get("color_high"), "rgba")),
            "tint": _rounded(_vec(item.get("tint"), "rgba")),
            "shape_radius": round(float(item.get("shape_radius", 0.0)) * total, 5),
            "speed_limit": round(float(item.get("speed_limit", -1.0)) * total, 5) if float(item.get("speed_limit", -1.0)) >= 0.0 else -1.0,
            "velocity": [_rounded(to_bone @ (numpy.array(_vec(row)) * total)) for row in item.get("velocity") or ()],
            "size_curve": _rounded(item.get("size_curve") or ()),
            "color_curve": [_rounded(_vec(row, "rgba")) for row in item.get("color_curve") or ()],
            "spin": _rounded(_vec(item.get("spin"), "xy")),
            "bursts": [_rounded(pair) for pair in zip(item.get("burst_times") or (), item.get("burst_counts") or ())],
            "texture": str(item.get("texture", "")),
            "cutoff": float(item.get("cutoff", -1.0)),
            "alpha_from_gray": bool(item.get("alpha_from_gray", False)),
        }
        for key, caster, fallback in (
            ("duration", float, 5.0), ("looping", bool, False), ("play_on_awake", bool, True), ("start_delay", float, 0.0),
            ("world_space", bool, False), ("max_particles", int, 100), ("rate", float, 0.0), ("shape", int, -1),
            ("shape_angle", float, 0.0), ("dampen", float, 0.0), ("render_mode", int, 0), ("length_scale", float, 1.0),
            ("speed_scale", float, 0.0), ("additive", bool, False), ("add_color", bool, False), ("tiles_x", int, 1), ("tiles_y", int, 1),
            ("parent_trigger", int, 0),
        ):
            record[key] = caster(item.get(key, fallback))
        placed.append(record)
        parents.append(str(item.get("parent_system", "")))
    kept = list(zip(placed, parents))
    while True:  # a sub-emitter whose parent was left out must not start firing on its own
        paths = {record["path"] for record, _ in kept}
        remaining = [(record, parent) for record, parent in kept if not parent or parent in paths]
        if len(remaining) == len(kept):
            break
        kept = remaining
    index_by_path = {record["path"]: index for index, (record, _) in enumerate(kept)}
    for record, parent in kept:
        record["parent"] = index_by_path.get(parent, -1) if parent else -1
    for index, (record, _) in enumerate(kept):  # a sub-emitter chain that loops back on itself (or onto itself) has no root
        seen = {index}
        above = record["parent"]
        while above >= 0:
            if above in seen:
                record["parent"] = -1
                break
            seen.add(above)
            above = kept[above][0]["parent"]
    return [record for record, _ in kept]


def place_on_blender_rig(bake_path: Any, source_armature: Any, source_bones_lower: Dict[str, Any], ped_armature: Any,
                         scale_factor: float, z_offset: float) -> List[Dict[str, Any]]:
    """`place_emitters` fed by the Blender armatures of the build."""
    items = load_particle_items(bake_path)
    if not items:
        return []
    import u2r_chain_joints

    def _joint(name: str):
        pose_bone = u2r_chain_joints.find_source_bone(source_bones_lower, name) if name else None
        return None if pose_bone is None else tuple((source_armature.matrix_world @ pose_bone.matrix).translation)

    ped_bones = {
        bone.name: (numpy.array(ped_armature.matrix_world @ bone.matrix_local), int(bone.bone_properties.tag))
        for bone in ped_armature.data.bones
    }
    placed = place_emitters(items, _joint, ped_bones, scale_factor, z_offset)
    print(f"[Particles] {len(placed)} of {len(items)} particle emitter(s) placed on the ped skeleton.", flush=True)
    return placed


def shape_alpha(pixels: Any, alpha_from_gray: bool, cutoff: float) -> Any:
    """RGBA floats with the alpha the Unity material sees: made from the color, and/or cut at a threshold."""
    shaped = numpy.array(pixels, dtype=numpy.float32).reshape(-1, 4)
    if alpha_from_gray:
        shaped[:, 3] = shaped[:, :3].mean(axis=1)
    if cutoff >= 0.0:
        shaped[:, 3] = numpy.where(shaped[:, 3] >= cutoff, 1.0, 0.0)
    return shaped.reshape(-1)


def round_alpha(pixels: Any, width: int, height: int) -> Any:
    """A mesh particle is drawn as a flat card: with nothing see-through in its texture, cut the card to a disc."""
    shaped = numpy.array(pixels, dtype=numpy.float32).reshape(height, width, 4)
    if shaped[:, :, 3].min() < 0.99:
        return shaped.reshape(-1)
    across = (numpy.arange(width) + 0.5) / width * 2.0 - 1.0
    down = (numpy.arange(height) + 0.5) / height * 2.0 - 1.0
    radius = numpy.hypot(across[None, :], down[:, None])
    shaped[:, :, 3] = numpy.clip((1.0 - radius) * min(width, height) * 0.5, 0.0, 1.0)
    return shaped.reshape(-1)


def _convert_texture(bpy_module: Any, source: Path, target: Path, alpha_from_gray: bool = False, cutoff: float = -1.0,
                     is_mesh: bool = False) -> bool:
    try:
        image = bpy_module.data.images.load(str(source), check_existing=False)
        image.alpha_mode = "CHANNEL_PACKED"  # keep the color under transparent pixels
        width, height = image.size
        largest = max(width, height)
        if largest > _TEXTURE_LIMIT:
            image.scale(max(1, width * _TEXTURE_LIMIT // largest), max(1, height * _TEXTURE_LIMIT // largest))
        if alpha_from_gray or cutoff >= 0.0 or is_mesh:
            pixels = numpy.empty(len(image.pixels), dtype=numpy.float32)
            image.pixels.foreach_get(pixels)
            pixels = shape_alpha(pixels, alpha_from_gray, cutoff)
            if is_mesh:
                pixels = round_alpha(pixels, *image.size)
            # saved from a new image: a source without an alpha channel would drop the one just made
            shaped = bpy_module.data.images.new(target.stem, image.size[0], image.size[1], alpha=True)
            shaped.alpha_mode = "CHANNEL_PACKED"
            shaped.pixels.foreach_set(pixels)
            bpy_module.data.images.remove(image)
            image = shaped
        image.filepath_raw = str(target)
        image.file_format = "PNG"
        image.save()
        bpy_module.data.images.remove(image)
    except (OSError, RuntimeError):
        return False
    return target.is_file()


def write_particle_bundle(bpy_module: Any, emitters: Sequence[Dict[str, Any]], bundle_dir: Any,
                          convert: Optional[Callable[..., bool]] = None) -> int:
    """Writes the emitters and their textures next to the animator bundle; an avatar without any leaves no file."""
    bundle = Path(bundle_dir)
    for stale in [bundle / PARTICLE_FILE_NAME, *bundle.glob(TEXTURE_PREFIX + "*.png")]:
        if stale.is_file():
            stale.unlink()
    if not emitters:
        return 0
    bundle.mkdir(parents=True, exist_ok=True)
    names: Dict[Tuple[str, bool, float, bool], str] = {}
    rows = []
    for record in emitters:
        source = record.get("texture", "")
        key = (source, bool(record.get("alpha_from_gray")), float(record.get("cutoff", -1.0)), record.get("render_mode") == 4)
        if source and key not in names:
            target = bundle / f"{TEXTURE_PREFIX}{len(names)}.png"
            done = Path(source).is_file() and (convert or _convert_texture)(bpy_module, Path(source), target, *key[1:])
            names[key] = target.name if done else ""
        rows.append(dict(record, texture=names.get(key, "")))
    payload = {"version": 1, "emitters": rows}
    (bundle / PARTICLE_FILE_NAME).write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    return len(rows)
