"""
animator_pose_layer.py
======================
Offline Unity Humanoid `.anim` -> GTA V live skeleton pose pack (`VPOS1`).

Parses Unity Humanoid muscle curves (`RootT`, `RootQ`, torso/head/limb muscles)
from Action, Gesture, and Base `.anim` clips listed in an extracted Animator
manifest, evaluates exact Unity T-pose-relative bone rotations using calibrated
Mecanim muscle offsets (`proxy_tpose` neutral points), and writes a compact
binary pose pack (`animator_poses.bin`) consumed at runtime by `GTAVVToon.asi`.
"""

from __future__ import annotations

import math
import re
import struct
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
import u2r_unity_yaml

POSE_PACK_MAGIC = b"VPOS"
POSE_PACK_VERSION = 1

# 21 core humanoid body bones in strict topological order (parent always < child)
# Tuple: (slot_name, gta_bone_tag, parent_slot_index)
HUMANOID_BONE_TABLE: Tuple[Tuple[str, int, int], ...] = (
    ("Pelvis", 11816, -1),
    ("Spine0", 23553, 0),
    ("Spine1", 24816, 1),
    ("Spine2", 24817, 2),
    ("Spine3", 24818, 3),
    ("Neck", 39317, 4),
    ("Head", 31086, 5),
    ("LeftClavicle", 64729, 4),
    ("LeftUpperArm", 45509, 7),
    ("LeftForearm", 61163, 8),
    ("LeftHand", 18905, 9),
    ("RightClavicle", 10706, 4),
    ("RightUpperArm", 40269, 11),
    ("RightForearm", 28252, 12),
    ("RightHand", 57005, 13),
    ("LeftThigh", 58271, 0),
    ("LeftCalf", 63931, 15),
    ("LeftFoot", 14201, 16),
    ("RightThigh", 51826, 0),
    ("RightCalf", 36864, 18),
    ("RightFoot", 52301, 19),
)

CORE_BONE_COUNT = len(HUMANOID_BONE_TABLE)

# The 30 finger joints that follow the body slots: per hand thumb, index, middle, ring and little, three joints each.
# Only clips with finger curves carry them (the directory entry says how many slots each of its frames has).
_FINGER_TAGS = (
    26610, 4089, 4090, 26611, 4169, 4170, 26612, 4185, 4186, 26613, 4137, 4138, 26614, 4153, 4154,
    58866, 64016, 64017, 58867, 64096, 64097, 58868, 64112, 64113, 58869, 64064, 64065, 58870, 64080, 64081,
)
FINGER_BONE_TABLE: Tuple[Tuple[str, int, int], ...] = tuple(
    (
        f"{'Left' if index < 15 else 'Right'}Finger{(index % 15) // 3}{index % 3}",
        tag,
        (10 if index < 15 else 14) if index % 3 == 0 else CORE_BONE_COUNT + index - 1,
    )
    for index, tag in enumerate(_FINGER_TAGS)
)
POSE_SLOT_TABLE = HUMANOID_BONE_TABLE + FINGER_BONE_TABLE
POSE_SLOT_COUNT = len(POSE_SLOT_TABLE)

# Exact Unity Mecanim T-pose neutral muscle values (calibrated from VRCSDK proxy_tpose.anim)
MUSCLE_TPOSE_NEUTRAL: Dict[str, float] = {
    "Left Arm Down-Up": 0.3918,
    "Left Arm Front-Back": 0.3113,
    "Left Arm Twist In-Out": 0.1118,
    "Left Forearm Stretch": 0.9649,
    "Left Forearm Twist In-Out": -0.0846,
    "Right Arm Down-Up": 0.3918,
    "Right Arm Front-Back": 0.3113,
    "Right Arm Twist In-Out": 0.1118,
    "Right Forearm Stretch": 0.9649,
    "Right Forearm Twist In-Out": -0.0846,
    "Left Upper Leg Front-Back": 0.6001,
    "Left Lower Leg Stretch": 0.9999,
    "Right Upper Leg Front-Back": 0.6001,
    "Right Lower Leg Stretch": 0.9999,
}

# Only parse curves needed to reconstruct body poses (skipping finger/IK TDOF curves for speed)
REQUIRED_POSE_ATTRS = frozenset({
    "RootT.x", "RootT.y", "RootT.z",
    "RootQ.x", "RootQ.y", "RootQ.z", "RootQ.w",
    "Spine Front-Back", "Spine Left-Right", "Spine Twist Left-Right",
    "Chest Front-Back", "Chest Left-Right", "Chest Twist Left-Right",
    "UpperChest Front-Back", "UpperChest Left-Right", "UpperChest Twist Left-Right",
    "Neck Nod Down-Up", "Neck Tilt Left-Right", "Neck Turn Left-Right",
    "Head Nod Down-Up", "Head Tilt Left-Right", "Head Turn Left-Right",
    "Left Shoulder Down-Up", "Left Shoulder Front-Back",
    "Left Arm Down-Up", "Left Arm Front-Back", "Left Arm Twist In-Out",
    "Left Forearm Stretch", "Left Forearm Twist In-Out",
    "Left Hand Down-Up", "Left Hand In-Out",
    "Right Shoulder Down-Up", "Right Shoulder Front-Back",
    "Right Arm Down-Up", "Right Arm Front-Back", "Right Arm Twist In-Out",
    "Right Forearm Stretch", "Right Forearm Twist In-Out",
    "Right Hand Down-Up", "Right Hand In-Out",
    "Left Upper Leg Front-Back", "Left Upper Leg In-Out", "Left Upper Leg Twist In-Out",
    "Left Lower Leg Stretch", "Left Lower Leg Twist In-Out",
    "Left Foot Up-Down", "Left Foot Twist In-Out",
    "Right Upper Leg Front-Back", "Right Upper Leg In-Out", "Right Upper Leg Twist In-Out",
    "Right Lower Leg Stretch", "Right Lower Leg Twist In-Out",
    "Right Foot Up-Down", "Right Foot Twist In-Out",
})

_CURVE_SPLIT_RE = re.compile(r"\n  - (?:serializedVersion: \d+\n    )?curve:")
_ATTR_NAME_RE = re.compile(r"attribute:\s*(.+)")
_KEYFRAME_RE = re.compile(r"time:\s*([-0-9.eE+]+)\s*\n\s*value:\s*([-0-9.eE+]+)")


def fnv1a_hash64(text_value: str) -> int:
    """Compute deterministic 64-bit FNV-1a hash matching C++ runtime clip IDs."""
    hash_val = 14695981039346656037
    for byte_val in text_value.encode("utf-8"):
        hash_val ^= byte_val
        hash_val = (hash_val * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return hash_val


def _quat_mul(
    lhs_quat: Tuple[float, float, float, float],
    rhs_quat: Tuple[float, float, float, float],
) -> Tuple[float, float, float, float]:
    """Multiply two quaternions (lat, vert, fwd, real)."""
    lhs_lat, lhs_vert, lhs_fwd, lhs_real = lhs_quat
    rhs_lat, rhs_vert, rhs_fwd, rhs_real = rhs_quat
    return (
        lhs_real * rhs_lat + lhs_lat * rhs_real + lhs_vert * rhs_fwd - lhs_fwd * rhs_vert,
        lhs_real * rhs_vert - lhs_lat * rhs_fwd + lhs_vert * rhs_real + lhs_fwd * rhs_lat,
        lhs_real * rhs_fwd + lhs_lat * rhs_vert - lhs_vert * rhs_lat + lhs_fwd * rhs_real,
        lhs_real * rhs_real - lhs_lat * rhs_lat - lhs_vert * rhs_vert - lhs_fwd * rhs_fwd,
    )


def _quat_norm(quat_val: Tuple[float, float, float, float]) -> Tuple[float, float, float, float]:
    """Normalize quaternion safely with identity fallback."""
    comp_lat, comp_vert, comp_fwd, comp_real = quat_val
    mag_val = math.sqrt(
        comp_lat * comp_lat
        + comp_vert * comp_vert
        + comp_fwd * comp_fwd
        + comp_real * comp_real
    )
    if mag_val < 1e-7:
        return (0.0, 0.0, 0.0, 1.0)
    inv_mag = 1.0 / mag_val
    return (comp_lat * inv_mag, comp_vert * inv_mag, comp_fwd * inv_mag, comp_real * inv_mag)


def _quat_from_euler_yxz_deg(
    pitch_deg: float,
    yaw_deg: float,
    roll_deg: float,
) -> Tuple[float, float, float, float]:
    """Build Unity left-handed quaternion from intrinsic Y-X-Z Euler degrees."""
    half_pitch = math.radians(pitch_deg) * 0.5
    half_yaw = math.radians(yaw_deg) * 0.5
    half_roll = math.radians(roll_deg) * 0.5
    quat_pitch = (math.sin(half_pitch), 0.0, 0.0, math.cos(half_pitch))
    quat_yaw = (0.0, math.sin(half_yaw), 0.0, math.cos(half_yaw))
    quat_roll = (0.0, 0.0, math.sin(half_roll), math.cos(half_roll))
    return _quat_norm(_quat_mul(_quat_mul(quat_yaw, quat_pitch), quat_roll))


def _remove_initial_yaw(
    quat_val: Tuple[float, float, float, float],
    inv_yaw_quat: Tuple[float, float, float, float],
) -> Tuple[float, float, float, float]:
    """Align clip start facing forward while preserving all subsequent turns and tilts."""
    return _quat_norm(_quat_mul(inv_yaw_quat, quat_val))


def parse_humanoid_anim_curves(
    anim_path: Path,
) -> Tuple[float, bool, Dict[str, List[Tuple[float, float]]]]:
    """Fast parser for Unity `.anim` humanoid body muscle curves."""
    raw_text = u2r_unity_yaml.read_unity_text(anim_path, "replace")
    stop_match = re.search(r"m_StopTime:\s*([-0-9.eE+]+)", raw_text)
    duration_sec = max(0.0, float(stop_match.group(1))) if stop_match else 0.0
    loop_match = re.search(r"m_LoopTime:\s*(\d+)", raw_text)
    loop_time = bool(int(loop_match.group(1))) if loop_match else False

    if "m_FloatCurves:" not in raw_text:
        return duration_sec, loop_time, {}
    float_section = raw_text.split("m_FloatCurves:", 1)[1]
    for terminator in ("m_PPtrCurves:", "m_SampleRate:", "m_ClipBindingConstant:"):
        if terminator in float_section:
            float_section = float_section.split(terminator, 1)[0]

    curves: Dict[str, List[Tuple[float, float]]] = {}
    blocks = _CURVE_SPLIT_RE.split(float_section)
    for block_text in blocks[1:]:
        attr_match = _ATTR_NAME_RE.search(block_text)
        if not attr_match:
            continue
        attr_name = attr_match.group(1).strip().strip('"').strip("'")
        if attr_name not in REQUIRED_POSE_ATTRS:
            continue
        keyframes = [
            (float(time_str), float(val_str))
            for time_str, val_str in _KEYFRAME_RE.findall(block_text)
        ]
        if keyframes:
            curves[attr_name] = keyframes
            if keyframes[-1][0] > duration_sec:
                duration_sec = keyframes[-1][0]
    return duration_sec, loop_time, curves


def _sample_curve_series(
    keyframes: Optional[List[Tuple[float, float]]],
    sample_times: Sequence[float],
    default_value: float,
) -> List[float]:
    """Resample a sorted keyframe list onto uniform timestamps via linear interpolation."""
    if not keyframes:
        return [default_value] * len(sample_times)
    if len(keyframes) == 1:
        const_val = keyframes[0][1]
        return [const_val] * len(sample_times)
    out_vals: List[float] = []
    key_idx = 0
    last_idx = len(keyframes) - 1
    for cur_time in sample_times:
        if cur_time <= keyframes[0][0]:
            out_vals.append(keyframes[0][1])
            continue
        if cur_time >= keyframes[last_idx][0]:
            out_vals.append(keyframes[last_idx][1])
            continue
        while key_idx + 1 < last_idx and keyframes[key_idx + 1][0] < cur_time:
            key_idx += 1
        time_start, val_start = keyframes[key_idx]
        time_end, val_end = keyframes[key_idx + 1]
        span_sec = time_end - time_start
        if span_sec <= 1e-6:
            out_vals.append(val_end)
        else:
            blend_frac = (cur_time - time_start) / span_sec
            out_vals.append(val_start + (val_end - val_start) * blend_frac)
    return out_vals


# Unity Humanoid arm model, fitted against Unity's own sampled poses (sonda `Vrc2GtavPoseProbe`, 3 dances, held-out
# direction error 1-7 deg for shoulder/upper arm, 1-13 deg for forearm; the previous Euler model was off by 28-58 deg).
# local = preQ * M(muscles) * postQ with M = product of axis rotations in `order` (z = Down-Up/Stretch, y = Front-Back,
# x = Twist), angle = sign * (v >= 0 ? v * pos : v * neg) degrees (Unity's default muscle limits; twist is split with the
# forearm). `frame` maps the muscle frame to the T-pose character axes (x right, y up, z forward), so the delta relative to
# the T-pose in character axes is  frame * (M * M_tpose^-1) * frame^-1  (what the runtime's `acc * delta` chain expects).
LIMB_MODEL: Dict[str, Dict[str, Any]] = {
    "Leftshoulder": {"order": "zy", "signs": (1, 1), "limits": ((30, 15), (15, 15)), "frame": (0.980435, 0.063579, 0.184216, -0.027724), "muscles": ("Left Shoulder Down-Up", "Left Shoulder Front-Back")},
    "Rightshoulder": {"order": "zy", "signs": (1, -1), "limits": ((30, 15), (15, 15)), "frame": (-0.135040, -0.045297, 0.972001, 0.186885), "muscles": ("Right Shoulder Down-Up", "Right Shoulder Front-Back")},
    "Leftupperarm": {"order": "zyx", "signs": (-1, -1, -1), "limits": ((100, 60), (100, 100), (45, 45)), "frame": (-0.015466, 0.225097, 0.260556, 0.938724), "muscles": ("Left Arm Down-Up", "Left Arm Front-Back", "Left Arm Twist In-Out")},
    "Rightupperarm": {"order": "zyx", "signs": (1, -1, 1), "limits": ((100, 60), (100, 100), (45, 45)), "frame": (-0.224554, 0.004724, 0.937193, 0.266874), "muscles": ("Right Arm Down-Up", "Right Arm Front-Back", "Right Arm Twist In-Out")},
    "Leftforearm": {"order": "zx", "signs": (1, -1), "limits": ((80, 80), (45, 45)), "frame": (0.490257, 0.393713, -0.451607, 0.633001), "muscles": ("Left Forearm Stretch", "Left Forearm Twist In-Out")},
    "Rightforearm": {"order": "zx", "signs": (1, -1), "limits": ((80, 80), (45, 45)), "frame": (0.602834, 0.491479, 0.437364, -0.451389), "muscles": ("Right Forearm Stretch", "Right Forearm Twist In-Out")},
}


def _quat_conj(quat_val: Tuple[float, float, float, float]) -> Tuple[float, float, float, float]:
    return (-quat_val[0], -quat_val[1], -quat_val[2], quat_val[3])


def _limb_muscle_rotation(
    model: Dict[str, Any],
    muscle_values: Sequence[float],
) -> Tuple[float, float, float, float]:
    """`M(muscles)`: product of the per-axis rotations in the model's composition order."""
    axis_angle: Dict[str, float] = {}
    # the muscles are listed in the same axis sequence as `order` (z first, then y / x), e.g. forearm = stretch(z), twist(x)
    for axis_name, sign_val, (pos_lim, neg_lim), raw_val in zip(model["order"], model["signs"], model["limits"], muscle_values):
        axis_angle[axis_name] = sign_val * (raw_val * pos_lim if raw_val >= 0.0 else raw_val * neg_lim)
    result: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0)
    for axis_name in model["order"]:
        half = math.radians(axis_angle[axis_name]) * 0.5
        axis_quat = {
            "x": (math.sin(half), 0.0, 0.0, math.cos(half)),
            "y": (0.0, math.sin(half), 0.0, math.cos(half)),
            "z": (0.0, 0.0, math.sin(half), math.cos(half)),
        }[axis_name]
        result = _quat_mul(result, axis_quat)
    return result


def _limb_delta_quat(
    model_key: str,
    sampled_get: Callable[[str], float],
) -> Tuple[float, float, float, float]:
    """Rotation of a shoulder/arm/forearm bone relative to the T-pose, in T-pose character axes (Unity frame)."""
    model = LIMB_MODEL[model_key]
    muscles = model["muscles"]
    now_rot = _limb_muscle_rotation(model, [sampled_get(name) for name in muscles])
    tpose_rot = _limb_muscle_rotation(model, [MUSCLE_TPOSE_NEUTRAL.get(name, 0.0) for name in muscles])
    frame_quat = model["frame"]
    swing = _quat_mul(now_rot, _quat_conj(tpose_rot))
    return _quat_norm(_quat_mul(_quat_mul(frame_quat, swing), _quat_conj(frame_quat)))


def _eval_bone_quats_for_frame(
    sampled: Dict[str, List[float]],
    frame_idx: int,
    inv_yaw_quat: Tuple[float, float, float, float],
    has_root_rot: bool,
) -> List[Tuple[float, float, float, float]]:
    """Compute Unity T-pose-relative local quaternions for all 21 core humanoid bones."""
    def get_val(name: str) -> float:
        series = sampled.get(name)
        if series is None:
            return MUSCLE_TPOSE_NEUTRAL.get(name, 0.0)
        return series[frame_idx]

    def delta_deg(name: str, deg_scale: float) -> float:
        return (get_val(name) - MUSCLE_TPOSE_NEUTRAL.get(name, 0.0)) * deg_scale

    if has_root_rot:
        raw_root = _quat_norm((
            sampled["RootQ.x"][frame_idx],
            sampled["RootQ.y"][frame_idx],
            sampled["RootQ.z"][frame_idx],
            sampled["RootQ.w"][frame_idx],
        ))
        pelvis_quat = _remove_initial_yaw(raw_root, inv_yaw_quat)
    else:
        pelvis_quat = (0.0, 0.0, 0.0, 1.0)

    # Spine split evenly across GTA V Spine0 and Spine1
    spine_pitch = delta_deg("Spine Front-Back", 40.0) * 0.5
    spine_roll = delta_deg("Spine Left-Right", 40.0) * 0.5
    spine_twist = delta_deg("Spine Twist Left-Right", 40.0) * 0.5
    spine0_quat = _quat_from_euler_yxz_deg(-spine_pitch, spine_twist, -spine_roll)
    spine1_quat = spine0_quat

    chest_pitch = delta_deg("Chest Front-Back", 40.0)
    chest_roll = delta_deg("Chest Left-Right", 40.0)
    chest_twist = delta_deg("Chest Twist Left-Right", 40.0)
    spine2_quat = _quat_from_euler_yxz_deg(-chest_pitch, chest_twist, -chest_roll)

    upper_pitch = delta_deg("UpperChest Front-Back", 20.0)
    upper_roll = delta_deg("UpperChest Left-Right", 20.0)
    upper_twist = delta_deg("UpperChest Twist Left-Right", 20.0)
    spine3_quat = _quat_from_euler_yxz_deg(-upper_pitch, upper_twist, -upper_roll)

    neck_quat = _quat_from_euler_yxz_deg(
        -delta_deg("Neck Nod Down-Up", 40.0),
        delta_deg("Neck Turn Left-Right", 40.0),
        -delta_deg("Neck Tilt Left-Right", 40.0),
    )
    head_quat = _quat_from_euler_yxz_deg(
        -delta_deg("Head Nod Down-Up", 40.0),
        delta_deg("Head Turn Left-Right", 40.0),
        -delta_deg("Head Tilt Left-Right", 40.0),
    )

    # Left Arm (T-pose along -X): fitted Unity humanoid model (see LIMB_MODEL)
    left_clav_quat = _limb_delta_quat("Leftshoulder", get_val)
    left_upper_arm_quat = _limb_delta_quat("Leftupperarm", get_val)
    left_forearm_quat = _limb_delta_quat("Leftforearm", get_val)
    left_hand_quat = _quat_from_euler_yxz_deg(
        0.0,
        delta_deg("Left Hand In-Out", 40.0),
        -delta_deg("Left Hand Down-Up", 80.0),
    )

    # Right Arm (T-pose along +X)
    right_clav_quat = _limb_delta_quat("Rightshoulder", get_val)
    right_upper_arm_quat = _limb_delta_quat("Rightupperarm", get_val)
    right_forearm_quat = _limb_delta_quat("Rightforearm", get_val)
    right_hand_quat = _quat_from_euler_yxz_deg(
        0.0,
        -delta_deg("Right Hand In-Out", 40.0),
        delta_deg("Right Hand Down-Up", 80.0),
    )

    # Left Leg (T-pose along -Y)
    left_thigh_quat = _quat_from_euler_yxz_deg(
        delta_deg("Left Upper Leg Front-Back", 75.0),
        -delta_deg("Left Upper Leg Twist In-Out", 60.0),
        -delta_deg("Left Upper Leg In-Out", 60.0),
    )
    left_knee_bend = max(
        0.0,
        (MUSCLE_TPOSE_NEUTRAL["Left Lower Leg Stretch"] - get_val("Left Lower Leg Stretch")) * 80.0,
    )
    left_calf_quat = _quat_from_euler_yxz_deg(
        left_knee_bend,
        -delta_deg("Left Lower Leg Twist In-Out", 60.0),
        0.0,
    )
    left_foot_quat = _quat_from_euler_yxz_deg(
        -delta_deg("Left Foot Up-Down", 50.0),
        0.0,
        delta_deg("Left Foot Twist In-Out", 30.0),
    )

    # Right Leg (T-pose along -Y)
    right_thigh_quat = _quat_from_euler_yxz_deg(
        delta_deg("Right Upper Leg Front-Back", 75.0),
        delta_deg("Right Upper Leg Twist In-Out", 60.0),
        delta_deg("Right Upper Leg In-Out", 60.0),
    )
    right_knee_bend = max(
        0.0,
        (MUSCLE_TPOSE_NEUTRAL["Right Lower Leg Stretch"] - get_val("Right Lower Leg Stretch")) * 80.0,
    )
    right_calf_quat = _quat_from_euler_yxz_deg(
        right_knee_bend,
        delta_deg("Right Lower Leg Twist In-Out", 60.0),
        0.0,
    )
    right_foot_quat = _quat_from_euler_yxz_deg(
        -delta_deg("Right Foot Up-Down", 50.0),
        0.0,
        -delta_deg("Right Foot Twist In-Out", 30.0),
    )

    return [
        pelvis_quat,
        spine0_quat, spine1_quat, spine2_quat, spine3_quat,
        neck_quat, head_quat,
        left_clav_quat, left_upper_arm_quat, left_forearm_quat, left_hand_quat,
        right_clav_quat, right_upper_arm_quat, right_forearm_quat, right_hand_quat,
        left_thigh_quat, left_calf_quat, left_foot_quat,
        right_thigh_quat, right_calf_quat, right_foot_quat,
    ]


def _compute_bone_presence_mask(curves: Dict[str, Any]) -> int:
    """Compute bitmask of which of the 21 core bones have curves in this clip."""
    groups: Tuple[Tuple[int, Tuple[str, ...]], ...] = (
        (0, ("RootQ.x", "RootQ.y", "RootQ.z", "RootQ.w", "RootT.x", "RootT.y", "RootT.z")),
        (1, ("Spine Front-Back", "Spine Left-Right", "Spine Twist Left-Right")),
        (2, ("Spine Front-Back", "Spine Left-Right", "Spine Twist Left-Right")),
        (3, ("Chest Front-Back", "Chest Left-Right", "Chest Twist Left-Right")),
        (4, ("UpperChest Front-Back", "UpperChest Left-Right", "UpperChest Twist Left-Right")),
        (5, ("Neck Nod Down-Up", "Neck Tilt Left-Right", "Neck Turn Left-Right")),
        (6, ("Head Nod Down-Up", "Head Tilt Left-Right", "Head Turn Left-Right")),
        (7, ("Left Shoulder Down-Up", "Left Shoulder Front-Back")),
        (8, ("Left Arm Down-Up", "Left Arm Front-Back", "Left Arm Twist In-Out")),
        (9, ("Left Forearm Stretch", "Left Forearm Twist In-Out")),
        (10, ("Left Hand Down-Up", "Left Hand In-Out")),
        (11, ("Right Shoulder Down-Up", "Right Shoulder Front-Back")),
        (12, ("Right Arm Down-Up", "Right Arm Front-Back", "Right Arm Twist In-Out")),
        (13, ("Right Forearm Stretch", "Right Forearm Twist In-Out")),
        (14, ("Right Hand Down-Up", "Right Hand In-Out")),
        (15, ("Left Upper Leg Front-Back", "Left Upper Leg In-Out", "Left Upper Leg Twist In-Out")),
        (16, ("Left Lower Leg Stretch", "Left Lower Leg Twist In-Out")),
        (17, ("Left Foot Up-Down", "Left Foot Twist In-Out")),
        (18, ("Right Upper Leg Front-Back", "Right Upper Leg In-Out", "Right Upper Leg Twist In-Out")),
        (19, ("Right Lower Leg Stretch", "Right Lower Leg Twist In-Out")),
        (20, ("Right Foot Up-Down", "Right Foot Twist In-Out")),
    )
    mask_val = 0
    for slot_idx, attr_keys in groups:
        if any(key in curves for key in attr_keys):
            mask_val |= (1 << slot_idx)
    return mask_val


def encode_humanoid_clip_payload(
    anim_path: Path,
    *,
    target_fps: float = 20.0,
    max_frames: int = 2400,
) -> Optional[Dict[str, Any]]:
    """Parse one Unity Humanoid `.anim` file and encode quantized pose frames."""
    if not anim_path.is_file():
        return None
    duration_sec, loop_time, curves = parse_humanoid_anim_curves(anim_path)
    if not curves:
        return None
    bone_mask = _compute_bone_presence_mask(curves)
    if bone_mask == 0:
        return None

    if duration_sec <= 1e-4:
        sample_fps = 1.0
        sample_times = [0.0]
    else:
        raw_frames = max(2, int(round(duration_sec * target_fps)) + 1)
        frame_count = min(max_frames, raw_frames)
        sample_fps = float(frame_count - 1) / duration_sec
        sample_times = [
            duration_sec * float(idx) / float(frame_count - 1)
            for idx in range(frame_count)
        ]

    sampled: Dict[str, List[float]] = {}
    for attr_name, key_list in curves.items():
        sampled[attr_name] = _sample_curve_series(
            key_list,
            sample_times,
            MUSCLE_TPOSE_NEUTRAL.get(attr_name, 0.0),
        )

    has_root_rot = all(key in sampled for key in ("RootQ.x", "RootQ.y", "RootQ.z", "RootQ.w"))
    has_root_pos = all(key in sampled for key in ("RootT.x", "RootT.y", "RootT.z"))

    # Compute inverse initial yaw so every dance begins facing forward
    if has_root_rot:
        init_quat = _quat_norm((
            sampled["RootQ.x"][0],
            sampled["RootQ.y"][0],
            sampled["RootQ.z"][0],
            sampled["RootQ.w"][0],
        ))
        fwd_lat = 2.0 * (init_quat[0] * init_quat[2] + init_quat[3] * init_quat[1])
        fwd_depth = 1.0 - 2.0 * (init_quat[0] * init_quat[0] + init_quat[1] * init_quat[1])
        init_yaw_rad = math.atan2(fwd_lat, fwd_depth)
        inv_yaw_quat = (0.0, math.sin(-init_yaw_rad * 0.5), 0.0, math.cos(-init_yaw_rad * 0.5))
    else:
        inv_yaw_quat = (0.0, 0.0, 0.0, 1.0)

    root_lat_base = sampled["RootT.x"][0] if has_root_pos else 0.0
    root_vert_base = sampled["RootT.y"][0] if has_root_pos else 1.0
    root_fwd_base = sampled["RootT.z"][0] if has_root_pos else 0.0
    # Keep sit poses lowered if their static height is well below standing (~0.75..1.0)
    vert_ref = root_vert_base if (duration_sec > 0.05 or root_vert_base >= 0.68) else 0.85

    payload = bytearray()
    for frame_idx in range(len(sample_times)):
        if has_root_pos:
            raw_lat = sampled["RootT.x"][frame_idx] - root_lat_base
            raw_vert = max(-0.55, min(0.55, sampled["RootT.y"][frame_idx] - vert_ref))
            raw_fwd = sampled["RootT.z"][frame_idx] - root_fwd_base
            cos_yaw = inv_yaw_quat[3] * inv_yaw_quat[3] - inv_yaw_quat[1] * inv_yaw_quat[1]
            sin_yaw = 2.0 * inv_yaw_quat[3] * inv_yaw_quat[1]
            rot_lat = max(-0.85, min(0.85, cos_yaw * raw_lat + sin_yaw * raw_fwd))
            rot_fwd = max(-0.85, min(0.85, -sin_yaw * raw_lat + cos_yaw * raw_fwd))
        else:
            rot_lat, raw_vert, rot_fwd = 0.0, 0.0, 0.0

        payload.extend(struct.pack("<fff", rot_lat, raw_vert, rot_fwd))
        bone_quats = _eval_bone_quats_for_frame(sampled, frame_idx, inv_yaw_quat, has_root_rot)
        for comp_lat, comp_vert, comp_fwd, comp_real in bone_quats:
            if comp_real < 0.0:
                comp_lat = -comp_lat
                comp_vert = -comp_vert
                comp_fwd = -comp_fwd
                comp_real = -comp_real
            int_lat = max(-32767, min(32767, int(round(comp_lat * 32767.0))))
            int_vert = max(-32767, min(32767, int(round(comp_vert * 32767.0))))
            int_fwd = max(-32767, min(32767, int(round(comp_fwd * 32767.0))))
            int_real = max(-32767, min(32767, int(round(comp_real * 32767.0))))
            payload.extend(struct.pack("<hhhh", int_lat, int_vert, int_fwd, int_real))

    flags_val = (1 if loop_time else 0) | (2 if has_root_pos else 0)
    return {
        "frame_count": len(sample_times),
        "duration_sec": float(duration_sec),
        "sample_fps": float(sample_fps),
        "flags": flags_val,
        "bone_mask": bone_mask,
        "root_base_y": float(vert_ref),
        "payload": bytes(payload),
    }


UNITY_POSE_MAGIC = b"U2RP"


def load_unity_pose_samples(pose_file: Path) -> Dict[Tuple[str, str], Dict[str, Any]]:
    """Clips Unity sampled during the NDMF bake (`Vrc2GtavPoseExport`), keyed by (guid or "" if generated, fileID)."""
    raw = Path(pose_file).read_bytes()
    magic, version, clip_count = struct.unpack_from("<4sii", raw, 0)
    if magic != UNITY_POSE_MAGIC or version not in (1, 2):
        raise ValueError(f"Not a U2RP v1/v2 pose file: {pose_file}")
    cursor = 12

    def take(fmt: str) -> Any:
        nonlocal cursor
        value = struct.unpack_from(fmt, raw, cursor)[0]
        cursor += struct.calcsize(fmt)
        return value

    def take_text() -> str:
        nonlocal cursor
        length = take("<i")
        text = raw[cursor:cursor + length].decode("utf-8", "replace")
        cursor += length
        return text

    samples: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for _ in range(clip_count):
        guid = take_text().lower()
        file_id = str(take("<q"))
        name = take_text()
        duration, sample_fps = take("<f"), take("<f")
        flags, bone_mask, frame_count = take("<i"), take("<i"), take("<i")
        slot_count = take("<i") if version >= 2 else CORE_BONE_COUNT
        size = frame_count * (12 + slot_count * 8)
        if frame_count <= 0 or slot_count not in (CORE_BONE_COUNT, POSE_SLOT_COUNT) or cursor + size > len(raw):
            raise ValueError(f"Truncated U2RP pose file: {pose_file}")
        samples[(guid, file_id)] = {
            "name": name,
            "frame_count": frame_count,
            "duration_sec": duration,
            "sample_fps": sample_fps,
            "flags": flags,
            "bone_mask": bone_mask,
            "root_base_y": 1.0,
            "slot_count": slot_count,
            "payload": raw[cursor:cursor + size],
        }
        cursor += size
    return samples


def _unity_sample_for(item: Dict[str, Any], samples: Dict[Tuple[str, str], Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Unity's sample of a plan entry. Generated clips are only unique inside the Action controller that was sampled."""
    guid = str(item.get("guid") or "").lower()
    if guid.startswith("local-"):
        stem = guid[len("local-"):]
        if stem.endswith(".core"):
            stem = stem[: -len(".core")]
        if not stem.endswith("_action"):
            return None
        guid = ""
    found = samples.get((guid, str(item.get("file_id") or "")))
    name = str(item.get("name") or "")
    if found is not None and name.isascii() and found["name"].isascii() and name and name != found["name"]:
        return None  # numbering mismatch: better the fallback than another clip's dance
    return found


def build_humanoid_pose_pack(
    ycd_plan: Dict[str, Any],
    unity_project_root: Path,
    output_bin_path: Path,
    *,
    target_fps: float = 20.0,
    unity_pose_file: Optional[Path] = None,
) -> Dict[str, Any]:
    """Pack the humanoid clips of `ycd_plan` into a `VPOS1` file: Unity's own samples when the bake wrote them,
    otherwise the muscle approximation read from the `.anim` file."""
    clip_entries: List[Dict[str, Any]] = []
    project_root = Path(unity_project_root)
    samples = load_unity_pose_samples(unity_pose_file) if unity_pose_file and Path(unity_pose_file).is_file() else {}
    sampled_count = 0

    for item in ycd_plan.get("clips") or ():
        if not isinstance(item, dict):
            continue
        clip_id = str(item.get("clip_id") or "").strip()
        if not clip_id:
            continue
        encoded = _unity_sample_for(item, samples)
        if encoded is not None:
            encoded = dict(encoded)
            sampled_count += 1
        else:
            rel_asset = str(item.get("asset_path") or "").strip()
            if str(item.get("source_kind") or "") != "anim" or not rel_asset:
                continue
            disk_path = project_root / rel_asset
            if not disk_path.is_file():
                continue
            encoded = encode_humanoid_clip_payload(disk_path, target_fps=target_fps)
            if encoded is None:
                continue
        encoded["clip_id"] = clip_id
        encoded["clip_hash"] = fnv1a_hash64(clip_id)
        clip_entries.append(encoded)

    header_size = 24
    bone_table_size = POSE_SLOT_COUNT * 4
    dir_entry_size = 40
    payload_cursor = header_size + bone_table_size + len(clip_entries) * dir_entry_size

    out_bytes = bytearray()
    out_bytes.extend(
        struct.pack(
            "<4sIIIII",
            POSE_PACK_MAGIC,
            POSE_PACK_VERSION,
            len(clip_entries),
            POSE_SLOT_COUNT,
            0,
            0,
        )
    )
    for _, bone_tag, parent_slot in POSE_SLOT_TABLE:
        out_bytes.extend(struct.pack("<Hh", bone_tag, parent_slot))

    for entry in clip_entries:
        out_bytes.extend(
            struct.pack(
                "<QIIffIIfI",
                entry["clip_hash"],
                payload_cursor,
                entry["frame_count"],
                entry["duration_sec"],
                entry["sample_fps"],
                entry["flags"],
                entry["bone_mask"],
                entry["root_base_y"],
                entry.get("slot_count", CORE_BONE_COUNT),
            )
        )
        payload_cursor += len(entry["payload"])

    for entry in clip_entries:
        out_bytes.extend(entry["payload"])

    output_bin_path = Path(output_bin_path)
    output_bin_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_bin_path.with_suffix(output_bin_path.suffix + ".tmp")
    tmp_path.write_bytes(bytes(out_bytes))
    tmp_path.replace(output_bin_path)

    return {
        "pose_pack_path": str(output_bin_path),
        "pose_pack_file": output_bin_path.name,
        "pose_pack_format": "VPOS1",
        "pose_clip_count": len(clip_entries),
        "pose_unity_sampled": sampled_count,
        "pose_pack_bytes": len(out_bytes),
    }
