"""
u2r_view_point.py
Carries the first-person viewpoint of the VRChat Avatar Descriptor (`ViewPosition`) over to the GTA V ped.

The descriptor gives the eye point in the avatar's own frame (x right, y up, z forward, metres). The builder expresses it in
the frame of the ped's head bone, so it holds for every avatar whatever its proportions, and writes it to `GTAVView.ini`
(`[<ped model>]` with `view = x, y, z`) next to the other ASI configs; `GTAVPhysBones.asi` puts the first-person camera there.
"""

from __future__ import annotations

import json
import re
from configparser import ConfigParser
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Sequence

import numpy

VIEW_INI_NAME = "GTAVView.ini"
HEAD_BONE_TAG = 31086
# Hair locks, ears and ribbons hang within ~0.3 m of the eyes of a long-haired avatar and fill the view; 0.12 showed them
DEFAULT_NEAR_CLIP = 0.30
# eye height against head height of the avatar (viewpoint above the floor / floor-to-head): outside means another unit
PLAUSIBLE_EYE_RATIO = (0.6, 1.5)

_VIEW_POSITION_PATTERN = re.compile(
    r"ViewPosition:\s*\{\s*x:\s*([-+0-9.eE]+)\s*,\s*y:\s*([-+0-9.eE]+)\s*,\s*z:\s*([-+0-9.eE]+)\s*\}"
)


def view_position_from_manifest(manifest_path: Any) -> Optional[Sequence[float]]:
    """`descriptor.view_position` of the animator manifest, when the avatar has a descriptor."""
    if not manifest_path or not Path(manifest_path).is_file():
        return None
    try:
        data = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    descriptor = data.get("descriptor") if isinstance(data, dict) else None
    if not isinstance(descriptor, dict) or not descriptor.get("found"):
        return None
    value = descriptor.get("view_position")
    if isinstance(value, (list, tuple)) and len(value) == 3:
        return [float(item) for item in value]
    return None


def view_position_from_source(source_path: Any) -> Optional[Sequence[float]]:
    """`ViewPosition` of the Avatar Descriptors of a scene or prefab when they all agree (outfit variants of one
    avatar do); descriptors with different viewpoints are ambiguous, so none."""
    if not source_path or not Path(source_path).is_file() or Path(source_path).suffix.lower() not in (".unity", ".prefab"):
        return None
    try:
        text = Path(source_path).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    found = {tuple(float(item) for item in match) for match in _VIEW_POSITION_PATTERN.findall(text)}
    return list(next(iter(found))) if len(found) == 1 else None


def view_position_from_avatar(source_path: Any, avatar_name: Any) -> Optional[Sequence[float]]:
    """`ViewPosition` of the named avatar's own descriptor (a scene often holds several avatars with different ones)."""
    if not source_path or not Path(str(source_path)).is_file():
        return None
    try:
        import animator_manifest_layer
    except ImportError:
        return None
    try:
        return animator_manifest_layer.read_descriptor_view_position(Path(str(source_path)), str(avatar_name or ""))
    except Exception:  # an unreadable scene only means no viewpoint
        return None


def resolve_view_position(manifest: Dict[str, Any]) -> Optional[Sequence[float]]:
    """The avatar's viewpoint: its own descriptor first (animator manifest, then the scene), then a scene text lookup
    that only answers when every descriptor in the source agrees."""
    source = manifest.get("scene_or_prefab") or manifest.get("source")
    anim_info = manifest.get("animator_runtime") if isinstance(manifest.get("animator_runtime"), dict) else {}
    value = view_position_from_manifest(anim_info.get("manifest_path"))
    if value is None:
        value = view_position_from_avatar(source, manifest.get("avatar_name"))
    if value is None:
        value = view_position_from_source(source)
    return value


def place_view_point(
    view_unity: Sequence[float],
    right: Sequence[float],
    up_axis: Sequence[float],
    origin: Sequence[float],
    scale_factor: float,
    z_offset: float,
    head_matrix: Any,
    scene_fit: Optional[Sequence[Any]] = None,
) -> numpy.ndarray:
    """Eye point in the frame of the ped's head bone (GTA metres).

    `right` / `up_axis` are the avatar's right and up directions in the source world, `origin` the Unity avatar root
    (the descriptor measures from it, not from the lowest vertex: heels, hair and Modular Avatar's Floor Adjuster put the
    mesh above or below it). The source world becomes the ped's with `scale_factor` and `z_offset`, as the mesh does."""
    up_vec = numpy.asarray(up_axis, dtype=float)
    up_vec = up_vec / max(numpy.linalg.norm(up_vec), 1e-9)
    right_vec = numpy.asarray(right, dtype=float)
    right_vec = right_vec - up_vec * float(numpy.dot(right_vec, up_vec))
    right_vec = right_vec / max(numpy.linalg.norm(right_vec), 1e-9)
    forward_vec = numpy.cross(up_vec, right_vec)  # right-handed world: up x right = forward
    offset_vec = float(view_unity[0]) * right_vec + float(view_unity[1]) * up_vec + float(view_unity[2]) * forward_vec
    # The viewpoint is measured on the avatar as placed in the scene; an avatar scaled there (`Armature` x1.125) is built
    # at its model size, so the viewpoint follows the same scene -> model mapping as the rest (`scene_fit`)
    if scene_fit:
        base_point = numpy.asarray(scene_fit[1], dtype=float) + float(scene_fit[0]) * offset_vec
    else:
        base_point = numpy.asarray(origin, dtype=float) + offset_vec
    point = base_point * float(scale_factor)
    point[2] += float(z_offset)
    matrix = numpy.asarray(head_matrix, dtype=float)
    axis_lengths = numpy.linalg.norm(matrix[:3, :3], axis=0)
    axes = matrix[:3, :3] / numpy.where(axis_lengths > 1e-9, axis_lengths, 1.0)
    return axes.T @ (point - matrix[:3, 3])


def compute_for_blender_rig(
    view_unity: Sequence[float],
    source_armature: Any,
    ped_armature: Any,
    scale_factor: float,
    z_offset: float,
    find_bone: Callable[[Any, Sequence[str]], Any],
    scene_fit: Optional[Sequence[Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Viewpoint of the build's avatar in the head-bone frame of its ped, or None when the rig does not give enough."""
    names = {
        "hips": ("Hips", "hips", "Pelvis"),
        "head": ("Head", "head"),
        "left": ("LeftUpperArm", "UpperArm_L", "UpperArm.L", "Left arm", "LeftArm", "LeftUpperLeg", "UpperLeg_L"),
        "right": ("RightUpperArm", "UpperArm_R", "UpperArm.R", "Right arm", "RightArm", "RightUpperLeg", "UpperLeg_R"),
    }
    bones = {key: find_bone(source_armature, candidates) for key, candidates in names.items()}
    if any(bone is None for bone in bones.values()):
        print("[View] Humanoid bones not found on the source rig, viewpoint skipped.", flush=True)
        return None
    world = source_armature.matrix_world

    def _head_point(pose_bone: Any) -> numpy.ndarray:
        return numpy.array(world @ pose_bone.head)

    hips, head = _head_point(bones["hips"]), _head_point(bones["head"])
    head_matrix = None
    for bone in ped_armature.data.bones:
        if int(bone.bone_properties.tag) == HEAD_BONE_TAG:
            head_matrix = numpy.array(ped_armature.matrix_world @ bone.matrix_local)
            break
    if head_matrix is None:
        print("[View] The ped has no head bone, viewpoint skipped.", flush=True)
        return None
    root_origin = numpy.array(world.translation)
    eye_height = float(view_unity[1]) * float(scene_fit[0]) + float(scene_fit[1][2]) if scene_fit else float(view_unity[1])
    eye_ratio = eye_height / max(head[2] - root_origin[2], 1e-6)
    if not PLAUSIBLE_EYE_RATIO[0] <= eye_ratio <= PLAUSIBLE_EYE_RATIO[1]:
        print(f"[View] Viewpoint height {view_unity[1]:.3f} does not fit the avatar (ratio {eye_ratio:.2f}), skipped.", flush=True)
        return None
    offset = place_view_point(
        view_unity,
        _head_point(bones["right"]) - _head_point(bones["left"]),
        [0.0, 0.0, 1.0],  # the Unity avatar root stands upright in the source world
        root_origin,
        scale_factor,
        z_offset,
        head_matrix,
        scene_fit,
    )
    print(
        f"[View] source (m): root {root_origin.round(3).tolist()}, hips {hips.round(3).tolist()}, head z {head[2]:.3f}, "
        f"viewpoint {eye_height:.3f} (eye / head above the root {eye_ratio:.2f}, scene fit {scene_fit if scene_fit else 'none'})",
        flush=True,
    )
    return {"view": [round(float(value), 5) for value in offset], "near_clip": DEFAULT_NEAR_CLIP}


def _read(ini_path: Path) -> ConfigParser:
    parser = ConfigParser()
    parser.optionxform = str
    if ini_path.is_file():
        parser.read(ini_path, encoding="utf-8")
    return parser


def _write(ini_path: Path, parser: ConfigParser) -> None:
    if not parser.sections():
        ini_path.unlink(missing_ok=True)
        return
    ini_path.parent.mkdir(parents=True, exist_ok=True)
    with ini_path.open("w", encoding="utf-8", newline="\r\n") as handle:
        parser.write(handle)


def write_view_profile(ini_path: Path, ped_model: str, profile: Dict[str, Any]) -> None:
    """Add or replace the viewpoint of one ped model in `GTAVView.ini`."""
    parser = _read(ini_path)
    section = str(ped_model).strip().lower()
    parser[section] = {
        "view": ", ".join(f"{value:.5f}" for value in profile["view"]),
        "near_clip": f"{float(profile.get('near_clip', DEFAULT_NEAR_CLIP)):.3f}",
    }
    _write(ini_path, parser)


def remove_view_profile(ini_path: Path, ped_model: str) -> None:
    """Drop the viewpoint of one ped model (the whole file goes with its last one)."""
    parser = _read(ini_path)
    if parser.remove_section(str(ped_model).strip().lower()):
        _write(ini_path, parser)
