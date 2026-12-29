#!/usr/bin/env python3
"""
hand_skeleton_helper.py
=======================
Shared helper for 1:1 finger rigging and skeleton relocation (.ydd in Blender
and .yft via PyMateria) across all three GTA V protagonists.

Ensures that:
  1. All 30 finger bones (SKEL_{L,R}_Finger{0..4}{0..2}) and arm/wrist helper
     bones (RB_{L,R}_ForeArmRoll, RB_{L,R}_ArmRoll, PH/IK_{L,R}_Hand) are mapped
     individually instead of collapsing into the wrist.
  2. Drawable (.ydd) and fragment (.yft) armature joints move in parallel to the
     exact VRChat avatar A-pose joint locations while preserving native local .ycd
     animation rotations.
"""

import os
import re
import struct
import sys
import tempfile
import zlib
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union


_MODULE_DIR = Path(__file__).resolve().parent
if str(_MODULE_DIR) not in sys.path:
    sys.path.insert(0, str(_MODULE_DIR))

from vrc2gtav_i18n import translate


# Additional arm/wrist helper bones preserved alongside the standard finger set
EXTRA_ARM_HELPER_BONES = (
    "RB_L_ArmRoll",
    "RB_R_ArmRoll",
    "RB_L_ForeArmRoll",
    "RB_R_ForeArmRoll",
    "PH_L_Hand",
    "PH_R_Hand",
    "IK_L_Hand",
    "IK_R_Hand",
)

# Vanilla GTA V thigh roll bones (present in streamed & componentpeds skeletons)
EXTRA_THIGH_HELPER_BONES = (
    "RB_L_ThighRoll",
    "RB_R_ThighRoll",
)

# All 30 canonical GTA V finger bone names
GTAV_FINGER_BONE_NAMES = tuple(
    f"SKEL_{side_tag}_Finger{finger_idx}{segment_idx}"
    for side_tag in ("L", "R")
    for finger_idx in range(5)
    for segment_idx in range(3)
)

# Candidate VRChat bone names (Shinano, ER, and Milltina) for each GTA V target bone
VRC_ARM_HAND_BONE_CANDIDATES: Dict[str, Tuple[str, ...]] = {
    "SKEL_L_Clavicle": ("Shoulder.L", "Shoulder_L", "LeftShoulder"),
    "SKEL_L_UpperArm": ("Upper_arm.L", "Upper_arm_L", "UpperArm.L", "LeftUpperArm", "Left arm"),
    "SKEL_L_Forearm": ("Lower_arm.L", "Lower_arm_L", "LowerArm.L", "LeftLowerArm"),
    "SKEL_L_Hand": ("Hand.L", "Hand_L", "LeftHand"),
    "SKEL_R_Clavicle": ("Shoulder.R", "Shoulder_R", "RightShoulder"),
    "SKEL_R_UpperArm": ("Upper_arm.R", "Upper_arm_R", "UpperArm.R", "RightUpperArm", "Right arm"),
    "SKEL_R_Forearm": ("Lower_arm.R", "Lower_arm_R", "LowerArm.R", "RightLowerArm"),
    "SKEL_R_Hand": ("Hand.R", "Hand_R", "RightHand"),
}

# Leg joints, so the knees and hips bend where the avatar's mesh does (the vanilla ones sit lower and wider)
VRC_LEG_BONE_CANDIDATES: Dict[str, Tuple[str, ...]] = {
    f"SKEL_{side_code}_{gtav_part}": tuple(
        name.format(side=side_code, word=side_word) for name in candidate_names
    )
    for side_code, side_word in (("L", "Left"), ("R", "Right"))
    for gtav_part, candidate_names in (
        ("Thigh", ("Upper_leg.{side}", "Upper_leg_{side}", "UpperLeg.{side}", "{word}UpperLeg", "{word} leg")),
        ("Calf", ("Lower_leg.{side}", "Lower_leg_{side}", "LowerLeg.{side}", "{word}LowerLeg", "{word} knee")),
        ("Foot", ("Foot.{side}", "Foot_{side}", "{word}Foot", "{word} ankle")),
        ("Toe0", ("Toe.{side}", "Toes.{side}", "Toe_{side}", "Toes_{side}", "{word}Toes", "{word} toe")),
    )
}

# A GTA ped turns the neck about a joint far below an anime avatar's own, carrying neck and head off the torso
NECK_BONE_NAME = "SKEL_Neck_1"
VRC_NECK_BONE_CANDIDATES: Dict[str, Tuple[str, ...]] = {NECK_BONE_NAME: ("Neck", "neck")}
TEMPLATE_NECK_KEY = "u2r_template_neck"


def vet_neck_target(ped_armature_obj, bone_world_targets: Dict[str, Any]) -> bool:
    """
    Keep the neck move only when the avatar's neck joint lies between chest and head, and remember on the armature
    where the template had it: mesh heuristics (face normals, torso bounds, damage zones) keep measuring from there,
    so the move changes the pivot and nothing else. Call before relocating; the same dict then patches the .yft.
    """
    target = bone_world_targets.get(NECK_BONE_NAME)
    kept = "[Skeleton] Neck pivot kept at the template: no centred avatar neck joint between chest and head"
    if target is None:
        print(kept, flush=True)
        return False
    bones = ped_armature_obj.data.bones
    matrix = ped_armature_obj.matrix_world
    chest, neck, head = (bones.get(name) for name in ("SKEL_Spine3", NECK_BONE_NAME, "SKEL_Head"))
    if chest is None or neck is None or head is None or not (
            (matrix @ chest.head_local).z + 0.05 < target.z < (matrix @ head.head_local).z - 0.02
            and abs(target.x - (matrix @ neck.head_local).x) < 0.02):
        del bone_world_targets[NECK_BONE_NAME]
        print(kept, flush=True)
        return False
    template = matrix @ neck.head_local
    ped_armature_obj[TEMPLATE_NECK_KEY] = [float(template.x), float(template.y), float(template.z)]
    print(f"[Skeleton] Neck pivot follows the avatar: {100 * (target.z - template.z):+.1f} cm", flush=True)
    return True


def template_neck_world(armature_obj) -> Optional[Tuple[float, float, float]]:
    """World position the template skeleton had the neck at, or None when it was not moved."""
    getter = getattr(armature_obj, "get", None)
    stored = getter(TEMPLATE_NECK_KEY) if callable(getter) else None
    return None if stored is None else (float(stored[0]), float(stored[1]), float(stored[2]))


# Bones under these move along with their relocated parent
LIMB_SUBTREE_ROOTS = ("SKEL_L_Clavicle", "SKEL_R_Clavicle", "SKEL_L_Thigh", "SKEL_R_Thigh")

_FINGER_NAME_BY_INDEX = ("Thumb", "Index", "Middle", "Ring", "Little")
_SEGMENT_NAME_BY_INDEX = ("Proximal", "Intermediate", "Distal")

for _side_code, _humanoid_side in (("L", "Left"), ("R", "Right")):
    for _finger_idx, _finger_label in enumerate(_FINGER_NAME_BY_INDEX):
        for _seg_idx, _seg_label in enumerate(_SEGMENT_NAME_BY_INDEX):
            _gtav_finger_name = f"SKEL_{_side_code}_Finger{_finger_idx}{_seg_idx}"
            VRC_ARM_HAND_BONE_CANDIDATES[_gtav_finger_name] = (
                f"{_finger_label} {_seg_label}.{_side_code}",
                f"{_finger_label} {_seg_label}_{_side_code}",
                f"{_finger_label}_{_seg_label}.{_side_code}",
                f"{_finger_label}_{_seg_label}_{_side_code}",
                f"{_humanoid_side}{_finger_label}{_seg_label}",
                f"{_humanoid_side} {_finger_label} {_seg_label}",
            )


def detect_bone_side_code(bone_name: str) -> Optional[str]:
    """Detect the anatomical side ('L' or 'R') from Blender/Unity naming conventions."""
    lower_name = bone_name.lower()
    if (
        bone_name.endswith(".L")
        or bone_name.endswith("_L")
        or "_l_" in lower_name
        or "left" in lower_name
    ):
        return "L"
    if (
        bone_name.endswith(".R")
        or bone_name.endswith("_R")
        or "_r_" in lower_name
        or "right" in lower_name
    ):
        return "R"
    return None


def resolve_finger_or_arm_bone(source_bone_name: str) -> Optional[str]:
    """
    Map VRChat/Shinano/Miltina finger and arm support/twist bones to their
    exact GTA V skeleton counterparts.

    Return None for unrelated bones so the character-specific mapping rules
    handle the remaining bones without regression.
    """
    if source_bone_name in GTAV_FINGER_BONE_NAMES or source_bone_name in EXTRA_ARM_HELPER_BONES:
        return source_bone_name

    side_code = detect_bone_side_code(source_bone_name)
    if side_code is None:
        return None

    lower_name = source_bone_name.lower()
    # Toe "fingers" (Toe_Thumb_Proximal_L, Toe_Index_Distal_R in MMD-style rigs) belong to the foot, never the hand
    if "toe" in lower_name or "foot" in lower_name:
        return None

    # 1. Forearm, upper arm, and sleeve twist/support bones
    if (
        "lower_arm_twist" in lower_name
        or "lower_arm_cloth_twist" in lower_name
        or "lower_arm_support" in lower_name
        or "forearm_twist" in lower_name
        or "forearm_roll" in lower_name
    ):
        return f"RB_{side_code}_ForeArmRoll"

    if (
        "upper_arm_twist" in lower_name
        or "upper_arm_cloth_twist" in lower_name
        or "upper_arm_support" in lower_name
        or "upperarm_twist" in lower_name
        or "upperarm_roll" in lower_name
    ):
        return f"RB_{side_code}_ArmRoll"

    if (
        "thigh_twist" in lower_name
        or "thigh_roll" in lower_name
        or "upper_leg_twist" in lower_name
        or "upperleg_twist" in lower_name
        or "upperleg_const" in lower_name
    ):
        return f"RB_{side_code}_ThighRoll"

    if "costume_support2" in lower_name:
        return f"SKEL_{side_code}_Forearm"
    if "costume_support1" in lower_name or "costume_support3" in lower_name:
        return f"SKEL_{side_code}_UpperArm"

    # 2. 1:1 mapping for all 30 canonical finger bones (SKEL_{L,R}_Finger{0..4}{0..2})
    finger_keywords = (
        ("thumb", 0),
        ("index", 1),
        ("middle", 2),
        ("ring", 3),
        ("little", 4),
        ("pinky", 4),
    )
    matched_finger_idx = None
    for keyword_token, finger_idx in finger_keywords:
        if keyword_token in lower_name:
            matched_finger_idx = finger_idx
            break

    if matched_finger_idx is None:
        return None

    if "proximal" in lower_name or "1" in lower_name:
        segment_idx = 0
    elif "intermediate" in lower_name or "2" in lower_name:
        segment_idx = 1
    elif "distal" in lower_name or "3" in lower_name:
        segment_idx = 2
    else:
        return None

    return f"SKEL_{side_code}_Finger{matched_finger_idx}{segment_idx}"


def load_unity_humanoid_names(fbx_path: Union[str, Path]) -> Dict[str, str]:
    """`humanName -> boneName` of the humanoid rig Unity stored beside the FBX; empty when there is none."""
    import modular_avatar_yaml_layer

    meta_path = Path(f"{fbx_path}.meta")
    if not meta_path.is_file():
        return {}
    meta_text = meta_path.read_text(encoding="utf-8", errors="replace")
    pairs = re.findall(r"boneName:[ \t]*(.*?)\r?\n[ \t]*humanName:[ \t]*(.*?)\r?\n", meta_text)
    decode = modular_avatar_yaml_layer._decode_scalar
    return {decode(human_name): decode(bone_name) for bone_name, human_name in pairs}


def match_source_bone(
    pose_bones: Any,
    candidate_names: Sequence[str],
    pose_by_key: Dict[str, Any],
    norm_key: Callable[[str], str],
    humanoid_names: Dict[str, str],
) -> Any:
    """Exact name, then normalized name, then whatever the avatar's own humanoid rig assigns to that body part."""
    for candidate_name in candidate_names:
        if pose_bones.get(candidate_name) is not None:
            return pose_bones.get(candidate_name)
    for candidate_name in candidate_names:
        if norm_key(candidate_name) in pose_by_key:
            return pose_by_key[norm_key(candidate_name)]
    for candidate_name in candidate_names:
        if candidate_name in humanoid_names and pose_bones.get(humanoid_names[candidate_name]) is not None:
            return pose_bones.get(humanoid_names[candidate_name])
    return None


def extract_avatar_arm_hand_targets(
    fbx_armature_obj,
    scale_factor: float,
    z_offset: float,
    world_offset: Tuple[float, float, float] = (0.0, 0.0, 0.0),
    humanoid_names: Optional[Dict[str, str]] = None,
) -> Dict[str, "mathutils.Vector"]:
    """
    Extract post-pose (-55 deg) world-space coordinates of clavicle, upper arm,
    forearm, wrist, all 30 finger joints and the leg joints converted into GTA V space.
    """
    import bpy
    import mathutils

    if fbx_armature_obj is None or fbx_armature_obj.type != "ARMATURE":
        raise ValueError(translate("hand.invalid_vrc_armature"))

    bpy.context.view_layer.update()

    arm_world_matrix = fbx_armature_obj.matrix_world
    offset_vector = mathutils.Vector(world_offset)
    bone_world_targets: Dict[str, mathutils.Vector] = {}

    # Exact names first, then the normalized humanoid key shared with the MA plan (MMD-style "Left elbow" / "Left wrist")
    import modular_avatar_yaml_layer

    norm_key = modular_avatar_yaml_layer.normalize_bone_match_key
    pose_by_key: Dict[str, Any] = {}
    for pose_bone in fbx_armature_obj.pose.bones:
        pose_by_key.setdefault(norm_key(pose_bone.name), pose_bone)
    for gtav_bone_name, candidate_names in {**VRC_ARM_HAND_BONE_CANDIDATES, **VRC_LEG_BONE_CANDIDATES,
                                             **VRC_NECK_BONE_CANDIDATES}.items():
        matched_pose_bone = match_source_bone(
            fbx_armature_obj.pose.bones, candidate_names, pose_by_key, norm_key, humanoid_names or {}
        )
        if matched_pose_bone is None:
            continue

        raw_world_point = arm_world_matrix @ matched_pose_bone.head
        shifted_point = raw_world_point + offset_vector
        bone_world_targets[gtav_bone_name] = mathutils.Vector(
            (
                shifted_point.x * scale_factor,
                shifted_point.y * scale_factor,
                shifted_point.z * scale_factor + z_offset,
            )
        )

    required_main_bones = (
        "SKEL_L_Clavicle",
        "SKEL_L_UpperArm",
        "SKEL_L_Forearm",
        "SKEL_L_Hand",
        "SKEL_R_Clavicle",
        "SKEL_R_UpperArm",
        "SKEL_R_Forearm",
        "SKEL_R_Hand",
    )
    missing_main_bones = [
        bone_name for bone_name in required_main_bones if bone_name not in bone_world_targets
    ]
    missing_finger_bones = [
        bone_name for bone_name in GTAV_FINGER_BONE_NAMES if bone_name not in bone_world_targets
    ]
    if missing_main_bones or missing_finger_bones:
        raise RuntimeError(
            translate(
                "hand.missing_required_bones",
                main_bones=missing_main_bones,
                finger_bones=missing_finger_bones,
            )
        )

    # A leg with a joint missing keeps the vanilla skeleton on both sides: half a relocated leg bends wrong
    leg_joints = [f"SKEL_{side_code}_{part}" for side_code in ("L", "R") for part in ("Thigh", "Calf", "Foot")]
    if any(bone_name not in bone_world_targets for bone_name in leg_joints):
        for bone_name in VRC_LEG_BONE_CANDIDATES:
            bone_world_targets.pop(bone_name, None)

    # Compute mid-segment twist helpers (50%) and hand attachment helpers (PH/IK)
    for side_code in ("L", "R"):
        upper_arm_pos = bone_world_targets[f"SKEL_{side_code}_UpperArm"]
        forearm_pos = bone_world_targets[f"SKEL_{side_code}_Forearm"]
        hand_pos = bone_world_targets[f"SKEL_{side_code}_Hand"]

        bone_world_targets[f"RB_{side_code}_ArmRoll"] = upper_arm_pos.lerp(forearm_pos, 0.5)
        bone_world_targets[f"RB_{side_code}_ForeArmRoll"] = forearm_pos.lerp(hand_pos, 0.5)
        bone_world_targets[f"PH_{side_code}_Hand"] = hand_pos.copy()
        bone_world_targets[f"IK_{side_code}_Hand"] = hand_pos.copy()

        thigh_pos = bone_world_targets.get(f"SKEL_{side_code}_Thigh")
        calf_pos = bone_world_targets.get(f"SKEL_{side_code}_Calf")
        if thigh_pos is not None and calf_pos is not None:
            bone_world_targets[f"RB_{side_code}_ThighRoll"] = thigh_pos.lerp(calf_pos, 0.5)

    return bone_world_targets


def relocate_blender_armature_bones(
    ped_armature_obj,
    bone_world_targets: Dict[str, "mathutils.Vector"],
) -> int:
    """
    Translate limb and finger edit bones (head/tail in parallel) on the
    GTA V Blender armature while keeping native bone orientations and roll intact.
    """
    import bpy
    import mathutils

    if ped_armature_obj is None or ped_armature_obj.type != "ARMATURE":
        raise ValueError(translate("hand.invalid_gtav_armature"))

    bpy.context.view_layer.objects.active = ped_armature_obj
    if ped_armature_obj.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.mode_set(mode="EDIT")

    arm_world_matrix = ped_armature_obj.matrix_world
    arm_world_inverse = arm_world_matrix.inverted()
    zero_delta = mathutils.Vector((0.0, 0.0, 0.0))
    relocated_counter = 0

    def walk_edit_bone(
        edit_bone_item,
        parent_delta_world: mathutils.Vector,
        inside_arm_subtree: bool,
    ) -> None:
        nonlocal relocated_counter
        current_subtree_flag = inside_arm_subtree or edit_bone_item.name in LIMB_SUBTREE_ROOTS
        old_world_head = arm_world_matrix @ edit_bone_item.head
        tail_offset_local = (edit_bone_item.tail - edit_bone_item.head).copy()

        if edit_bone_item.name in bone_world_targets:
            new_world_head = bone_world_targets[edit_bone_item.name]
        elif current_subtree_flag:
            new_world_head = old_world_head + parent_delta_world
        else:
            new_world_head = old_world_head

        bone_delta_world = new_world_head - old_world_head
        if bone_delta_world.length > 1e-6:
            edit_bone_item.head = arm_world_inverse @ new_world_head
            edit_bone_item.tail = edit_bone_item.head + tail_offset_local
            relocated_counter += 1

        # Snapshot child references before recursion.
        child_edit_bones = list(edit_bone_item.children)
        for child_edit_bone in child_edit_bones:
            walk_edit_bone(child_edit_bone, bone_delta_world, current_subtree_flag)

    root_edit_bones = [
        edit_bone_item
        for edit_bone_item in ped_armature_obj.data.edit_bones
        if edit_bone_item.parent is None
    ]
    for root_edit_bone in root_edit_bones:
        walk_edit_bone(root_edit_bone, zero_delta, False)

    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.view_layer.update()
    return relocated_counter


def inject_custom_bones_into_blender_armature(
    armature_obj,
    custom_bones: Sequence[Dict[str, object]],
    bone_tag_func: Optional[Callable[[str], int]] = None,
    bone_flags: Sequence[str] = ("RotX", "RotY", "RotZ", "TransX", "TransY", "TransZ"),
) -> int:
    """
    Inject custom articulated child bones (e.g., PB_Ear_L_0..2) into a Blender
    Sollumz armature in topological order and configure manual bone tags/DOFs.

    The custom bones hang from their real parent, like in the .yft: Blender lists the bones depth first, so the .ydd
    then numbers them like the fragment skeleton (see `bones_follow_yft_order`), which street peds need: they skin by index.
    """
    import bpy
    import mathutils

    if not custom_bones:
        return 0

    arm_data = armature_obj.data
    bpy.context.view_layer.objects.active = armature_obj
    bpy.ops.object.mode_set(mode="EDIT")

    arm_inv_world = armature_obj.matrix_world.inverted()
    injected_count = 0

    for bone_desc in custom_bones:
        bone_name = str(bone_desc["name"])
        parent_name = str(bone_desc["parent_name"])
        parent_edit = arm_data.edit_bones.get(parent_name)
        if parent_edit is None:
            raise KeyError(f"Parent bone '{parent_name}' missing for custom bone '{bone_name}'")

        existing_edit = arm_data.edit_bones.get(bone_name)
        if existing_edit is not None:
            arm_data.edit_bones.remove(existing_edit)

        edit_bone = arm_data.edit_bones.new(bone_name)
        edit_bone.parent = parent_edit
        edit_bone.use_connect = False

        world_matrix = bone_desc["world_matrix"]
        arm_local_matrix = arm_inv_world @ world_matrix
        seg_length = max(0.01, float(bone_desc.get("length", 0.03)))

        head_vec = arm_local_matrix.translation.copy()
        rot_part = arm_local_matrix.to_3x3().normalized()
        y_dir = rot_part.col[1].normalized()
        if y_dir.length < 1e-6:
            y_dir = mathutils.Vector((0.0, 1.0, 0.0))

        edit_bone.head = head_vec
        edit_bone.tail = head_vec + y_dir * seg_length
        # Align exact 3D axes by assigning an orthonormal 4x4 local matrix
        ortho_mat = rot_part.to_4x4()
        ortho_mat.translation = head_vec
        edit_bone.matrix = ortho_mat
        injected_count += 1

    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.view_layer.update()

    for bone_desc in custom_bones:
        bone_name = str(bone_desc["name"])
        blender_bone = arm_data.bones.get(bone_name)
        if blender_bone is None:
            continue
        bone_props = blender_bone.bone_properties
        resolved_tag = int(bone_desc["tag"]) if "tag" in bone_desc else int(bone_tag_func(bone_name))
        bone_props.manual_tag = resolved_tag
        bone_props.use_manual_tag = True
        bone_props.flags.clear()
        for flag_name in bone_flags:
            flag_item = bone_props.flags.add()
            flag_item.name = flag_name

    return injected_count


def desired_yft_bone_order(
    vanilla_bones: Sequence[Tuple[str, Optional[str]]],
    custom_bones: Sequence[Dict[str, object]],
) -> List[str]:
    """
    Bone order of the fragment skeleton once `patch_yft_skeleton` has hung the custom bones from their real parents:
    the skeleton is walked depth first, each bone listing its vanilla children first and its custom children after
    them (in the order the custom bones were appended). `vanilla_bones` is (name, parent name) in vanilla order.
    """
    children: Dict[Optional[str], List[str]] = {}
    for bone_name, parent_name in vanilla_bones:
        children.setdefault(parent_name, []).append(bone_name)
    for bone_desc in custom_bones:
        children.setdefault(str(bone_desc["parent_name"]), []).append(str(bone_desc["name"]))
    order: List[str] = []
    stack: List[str] = list(reversed(children.get(None, [])))
    while stack:
        bone_name = stack.pop()
        order.append(bone_name)
        stack.extend(reversed(children.get(bone_name, [])))
    return order


def bones_follow_yft_order(armature_obj, custom_bones: Sequence[Dict[str, object]]) -> bool:
    """
    Street (component) peds skin by bone INDEX: the .ydd armature must list its bones in the order of the .yft
    skeleton, or every custom weight lands on another bone (eyelids on the breast springs, hair on the wrong chain...).
    """
    if os.environ.get("VRC2GTAV_BUILD_GEN9") == "1" and len(armature_obj.data.bones) > SHARED_MATRIX_SET_MAX:
        raise ValueError("Gen9 component ped exceeds 255 bones after adding constraints and eyelids")
    custom_names = {str(item["name"]) for item in custom_bones}
    vanilla = [
        (bone.name, bone.parent.name if bone.parent else None)
        for bone in armature_obj.data.bones
        if bone.name not in custom_names
    ]
    return [bone.name for bone in armature_obj.data.bones] == desired_yft_bone_order(vanilla, custom_bones)


def _build_bone_local_matrix(bone_node, translation_vec) -> "mathutils.Matrix":
    """Construct a 4x4 local matrix from default_translation, default_rotation, and default_scale."""
    import mathutils

    rot_raw = bone_node.default_rotation
    scale_raw = bone_node.default_scale
    quat_val = mathutils.Quaternion(
        (float(rot_raw.w), float(rot_raw.x), float(rot_raw.y), float(rot_raw.z))
    )
    rot_matrix = quat_val.to_matrix().to_4x4()
    scale_matrix = mathutils.Matrix.Diagonal(
        (float(scale_raw.x), float(scale_raw.y), float(scale_raw.z), 1.0)
    )
    trans_matrix = mathutils.Matrix.Translation(translation_vec)
    return trans_matrix @ rot_matrix @ scale_matrix


# The matrix set stores its count and capacity in one byte each, and the game's ped shaders take 255 bone matrices:
# a skeleton with more bones (cutscene models start above 250 before any custom bone) still gets 255 slots, never more.
SHARED_MATRIX_SET_MAX = 255
GEN9_ANIMATOR_BONES = 512  # kAnimMaxSkelBones in u2r_animator_pose_pack.hpp
GEN9_CUSTOM_LIMIT_VARIABLE = "VRC2GTAV_GEN9_MAX_CUSTOM_BONES"


GEN9_PAGE_GROWTH = "VRC2GTAV_GEN9_ALLOW_PAGE_GROWTH"
COMPONENT_PED_VANILLA_BONES = 104
RAGE_SKINNED_BONE_LIMIT = SHARED_MATRIX_SET_MAX
BLINK_BONE_COUNT = 4
YFT_MATRIX_PAGE_BONES = (0x4000 - 0x20) // 0x30


def component_ped_custom_bone_budget(eye_blink: bool, skeleton_yft: Optional[Path] = None, *, include_blink: bool = False) -> int:
    """Flat peds retain all vanilla bones in their original order."""
    import physbone_helper

    blink_count = BLINK_BONE_COUNT if eye_blink else 0
    if os.environ.get("VRC2GTAV_BUILD_GEN9") == "1":
        budget = gen9_custom_bone_budget(skeleton_yft, blink_count, component=True)
        return budget + blink_count if include_blink else budget
    free = RAGE_SKINNED_BONE_LIMIT - COMPONENT_PED_VANILLA_BONES - blink_count
    return max(0, min(physbone_helper.MAX_CUSTOM_PHYSBONES_PER_PED, free))


def streamed_ped_custom_bone_budget(skeleton_yft: Path, eye_blink: bool, *, include_blink: bool = False) -> int:
    """Only the Gen9 constraint planner includes eyelids in both the used and available counts."""
    import physbone_helper

    blink_count = BLINK_BONE_COUNT if eye_blink else 0
    if os.environ.get("VRC2GTAV_BUILD_GEN9") == "1":
        budget = gen9_custom_bone_budget(skeleton_yft, blink_count, component=False)
        return budget + blink_count if include_blink else budget
    vanilla, matrices = read_yft_bone_and_matrix_counts(skeleton_yft)
    if not matrices:
        return physbone_helper.MAX_CUSTOM_PHYSBONES_PER_PED
    free = YFT_MATRIX_PAGE_BONES - vanilla - blink_count
    return max(0, min(physbone_helper.MAX_CUSTOM_PHYSBONES_PER_PED, free))


def gen9_custom_bone_budget(skeleton_yft: Optional[Path], blink_count: int, *, component: bool) -> int:
    """Reserve the local drawable palette and the full Animator skeleton independently."""
    setting = os.environ.get(GEN9_CUSTOM_LIMIT_VARIABLE, "").strip()
    if setting and not (setting.isascii() and setting.isdecimal()):
        raise ValueError(f"{GEN9_CUSTOM_LIMIT_VARIABLE} must be a non-negative integer, got {setting!r}")
    requested = int(setting) if setting else SHARED_MATRIX_SET_MAX
    if skeleton_yft is None:
        # Keep the old ceiling for standalone callers without a path. Both build stages know the fragment.
        import physbone_helper

        return min(requested, physbone_helper.MAX_CUSTOM_PHYSBONES_PER_PED)
    vanilla, matrices = read_yft_bone_and_matrix_counts(skeleton_yft)
    if vanilla <= 0:
        raise ValueError(f"Cannot determine Gen9 skeleton size from {skeleton_yft}")
    if component:
        # Flat drawables retain every vanilla bone and must stay in direct mode.
        drawable_base = vanilla + blink_count
    else:
        # universal_gtav_builder's whitelist: 26 body/face, optional jaw, fingers and roll/hand helpers.
        # With blinking enabled prepare_ydd_blink_bone_set replaces the four PH/IK leaves with four lids.
        drawable_base = 26 + 1 + len(GTAV_FINGER_BONE_NAMES) + len(EXTRA_ARM_HELPER_BONES) + len(EXTRA_THIGH_HELPER_BONES)
    available = min(SHARED_MATRIX_SET_MAX - drawable_base, GEN9_ANIMATOR_BONES - vanilla - blink_count)
    # PyMateria repacks objects as the skeleton grows. Even 358 bones can overlap a referenced
    # name in the matrix page. A larger page has not been proven safe in game.
    if matrices and os.environ.get(GEN9_PAGE_GROWTH) != "1":
        available = min(available, YFT_MATRIX_PAGE_BONES - vanilla - blink_count)
    if available < 0:
        raise ValueError(f"{skeleton_yft}: {vanilla} vanilla bones plus {blink_count} eyelids exceed Gen9 skeleton limits")
    return min(requested, available)


def read_yft_bone_and_matrix_counts(yft_file_path: Union[str, Path]) -> Tuple[int, int]:
    """(skeleton bones, skinning matrices in its shared matrix set) of an `.yft`; (0, 0) when it cannot be read."""
    try:
        raw_container = Path(yft_file_path).read_bytes()
        raw_bytes = zlib.decompress(raw_container[16:], -15)
        matrix_ptr = struct.unpack_from("<Q", raw_bytes, 0xA8)[0]
        matrix_off = int(matrix_ptr) & 0x0FFFFFFF
        matrix_count = raw_bytes[matrix_off + 0x10] if matrix_ptr else 0
        return int(struct.unpack_from("<Q", raw_bytes, 0x130)[0]), int(matrix_count)
    except (OSError, ValueError, struct.error, zlib.error, IndexError):
        return 0, 0


def grow_shared_matrix_set(matrix_set, bone_count: int) -> None:
    """
    Give the fragment's skinning matrix set one slot per bone (up to SHARED_MATRIX_SET_MAX) before it is written: the
    exporter then lays the resource pages out around it. Growing it in the written file only works when it happens to
    sit in the last page, which stopped being true for skeletons with many custom bones. Asking for more slots than
    fit makes the exporter spin forever.
    """
    if matrix_set is None:
        return
    present = list(matrix_set.matrices)
    wanted = min(int(bone_count), SHARED_MATRIX_SET_MAX)
    if present and len(present) < wanted:
        matrix_set.matrices = present + [present[-1]] * (wanted - len(present))


def ensure_yft_shared_matrix_set_capacity(
    yft_file_path: Union[str, Path],
    *,
    expected_bones: Optional[int] = None,
    gen9_worker: bool = False,
) -> Dict[str, int]:
    """
    Ensure an NPC/fragment `.yft`'s `fragType::m_SharedMatrixSet` (`+0xA8`) and
    its enclosing RSC7 virtual page have enough capacity for all
    `fragType + 0x130` (`crSkeletonData::m_NumBones`) skinning matrices (`0x30`
    bytes each). Prevents heap corruption / `ERR_SYS_INVALIDRESOURCE_5` when
    custom PhysBone or blink bones increase the `.yft` skeleton bone count.
    """
    import ped_damage_helper

    resolved_yft_path = Path(yft_file_path)
    raw_container = resolved_yft_path.read_bytes()
    if len(raw_container) < 16:
        raise ValueError(f"Invalid .yft resource (<16 bytes): {resolved_yft_path}")

    magic_bytes, rsc_version, sys_flags, gfx_flags = struct.unpack(
        "<4sIII", raw_container[:16]
    )
    if magic_bytes != b"RSC7":
        raise ValueError(
            f"Invalid RSC7 magic in '{resolved_yft_path.name}': {magic_bytes!r}"
        )

    raw_bytes = bytearray(zlib.decompress(raw_container[16:], -15))
    old_raw_bytes_len = len(raw_bytes)
    sys_layout = ped_damage_helper.decode_rsc7_page_layout(sys_flags)
    gfx_layout = ped_damage_helper.decode_rsc7_page_layout(gfx_flags)
    if len(raw_bytes) != int(sys_layout["total_bytes"]) + int(gfx_layout["total_bytes"]):
        raise ValueError(
            f"RSC7 page sum mismatch in '{resolved_yft_path.name}': "
            f"{sys_layout['total_bytes'] + gfx_layout['total_bytes']} != {len(raw_bytes)}"
        )

    strict = gen9_worker or expected_bones is not None or os.environ.get("VRC2GTAV_BUILD_GEN9") == "1"
    if strict and sys_layout["total_bytes"] < 0x138:
        raise ValueError(f"{resolved_yft_path.name}: truncated fragment header")
    frag_bone_count = struct.unpack_from("<Q", raw_bytes, 0x130)[0]
    shared_matrix_ptr = struct.unpack_from("<Q", raw_bytes, 0xA8)[0]
    if expected_bones is not None and frag_bone_count != expected_bones:
        raise ValueError(f"{resolved_yft_path.name}: fragment count {frag_bone_count} does not match skeleton bone count {expected_bones}")
    if strict and not 1 <= frag_bone_count <= GEN9_ANIMATOR_BONES:
        raise ValueError(f"{resolved_yft_path.name}: expected 1..512 bones, got {frag_bone_count}")
    if shared_matrix_ptr == 0:
        if expected_bones is not None and not gen9_worker:
            raise ValueError(f"{resolved_yft_path.name}: exported shared matrix pointer is null")
        result = {
            "shared_matrix_offset": 0,
            "bone_count": int(frag_bone_count),
            "expanded": 0,
            "old_raw_bytes": old_raw_bytes_len,
            "new_raw_bytes": old_raw_bytes_len,
        }
        if gen9_worker:
            result.update(matrix_count=0, matrix_capacity=0, required_end=0, page_end=0, rewritten=False)
        return result
    if strict and shared_matrix_ptr >> 28 != 5:
        raise ValueError(f"{resolved_yft_path.name}: invalid shared matrix pointer {shared_matrix_ptr:#x}")

    matrix_set_off = int(shared_matrix_ptr) & 0x0FFFFFFF
    required_end = matrix_set_off + 0x20 + int(frag_bone_count) * 0x30
    sys_pages = sys_layout["pages"]
    containing_idx = -1
    for page_idx, page_item in enumerate(sys_pages):
        if page_item["start"] <= matrix_set_off < page_item["end"]:
            containing_idx = page_idx
            break
    if containing_idx < 0:
        raise ValueError(
            f"m_SharedMatrixSet offset 0x{matrix_set_off:x} outside RSC7 virtual pages "
            f"in '{resolved_yft_path.name}'"
        )

    containing_page = sys_pages[containing_idx]
    clamped_count = min(int(frag_bone_count), SHARED_MATRIX_SET_MAX)
    if strict:
        page_end = containing_page["end"]
        stored_end = matrix_set_off + 0x20 + clamped_count * 0x30
        if stored_end > page_end or raw_bytes[matrix_set_off + 0x10:matrix_set_off + 0x12] != bytes((clamped_count, clamped_count)):
            raise ValueError(f"{resolved_yft_path.name}: invalid exported shared matrix count, capacity or allocation")
        if frag_bone_count > SHARED_MATRIX_SET_MAX:
            if matrix_set_off != containing_page["start"]:
                raise ValueError(f"{resolved_yft_path.name}: shared matrix set is not at page start")
            if any(raw_bytes[stored_end:min(required_end, page_end)]):
                raise ValueError(f"{resolved_yft_path.name}: shared matrix growth would overwrite other data")
            # Even zero-filled storage may belong to another object. RSC7 virtual references are 64-bit pointers.
            for pointer, in struct.iter_unpack("<Q", raw_bytes):
                if 0x50000000 + stored_end <= pointer < 0x50000000 + required_end:
                    raise ValueError(f"{resolved_yft_path.name}: shared matrix growth overlaps pointer target {pointer:#x}")
            if frag_bone_count > YFT_MATRIX_PAGE_BONES and os.environ.get(GEN9_PAGE_GROWTH) != "1":
                raise ValueError(f"{resolved_yft_path.name}: m_SharedMatrixSet does not fit the default 340-bone limit")
    needs_rewrite = False
    if raw_bytes[matrix_set_off + 0x10] < clamped_count:
        raw_bytes[matrix_set_off + 0x10] = clamped_count
        needs_rewrite = True
    if raw_bytes[matrix_set_off + 0x11] < clamped_count:
        raw_bytes[matrix_set_off + 0x11] = clamped_count
        needs_rewrite = True

    new_sys_flags = sys_flags
    expanded_flag = 0
    if required_end > containing_page["end"]:
        if strict and os.environ.get(GEN9_PAGE_GROWTH) != "1":
            raise ValueError(f"{resolved_yft_path.name}: Gen9 matrix page growth is disabled")
        if containing_idx != len(sys_pages) - 1:
            raise ValueError(
                f"Cannot expand non-trailing virtual page {containing_idx} "
                f"(0x{containing_page['start']:x}..0x{containing_page['end']:x}) "
                f"for m_SharedMatrixSet in '{resolved_yft_path.name}'"
            )
        needed_page_bytes = required_end - int(containing_page["start"])
        old_bucket_idx = int(containing_page["bucket_index"])
        bucket_counts = list(sys_layout["bucket_counts"])
        bucket_sizes = list(sys_layout["bucket_sizes"])
        bucket_specs = sys_layout["bucket_specs"]

        if bucket_counts[old_bucket_idx] != 1:
            raise ValueError(
                f"Cannot resize trailing RSC7 page in '{resolved_yft_path.name}' "
                f"without shifting sibling pages: bucket[{old_bucket_idx}] count={bucket_counts[old_bucket_idx]}"
            )

        target_bucket_idx = -1
        for candidate_idx in range(old_bucket_idx - 1, -1, -1):
            if any(bucket_counts[mid_idx] != 0 for mid_idx in range(candidate_idx + 1, old_bucket_idx)):
                break
            max_bucket_val = (1 << int(bucket_specs[candidate_idx][2])) - 1
            if bucket_sizes[candidate_idx] >= needed_page_bytes and (
                bucket_counts[candidate_idx] + 1 <= max_bucket_val
            ):
                target_bucket_idx = candidate_idx
                break

        if target_bucket_idx < 0:
            raise ValueError(
                f"No safe RSC7 trailing page bucket can fit {needed_page_bytes} bytes "
                f"in '{resolved_yft_path.name}'"
            )

        bucket_counts[old_bucket_idx] -= 1
        bucket_counts[target_bucket_idx] += 1
        new_sys_flags = ped_damage_helper.encode_rsc7_page_flags(
            sys_layout["top_nibble"],
            sys_layout["base_shift"],
            bucket_counts,
        )
        new_page_end = int(containing_page["start"]) + int(bucket_sizes[target_bucket_idx])
        padding_bytes = new_page_end - int(containing_page["end"])
        if int(gfx_layout["total_bytes"]) == 0:
            raw_bytes.extend(b"\x00" * padding_bytes)
        else:
            sys_end = int(sys_layout["total_bytes"])
            raw_bytes[sys_end:sys_end] = b"\x00" * padding_bytes
        needs_rewrite = True
        expanded_flag = 1

    if needs_rewrite:
        compressor_obj = zlib.compressobj(level=9, wbits=-15)
        compressed_payload = compressor_obj.compress(bytes(raw_bytes)) + compressor_obj.flush()
        header_bytes = struct.pack("<4sIII", magic_bytes, rsc_version, new_sys_flags, gfx_flags)
        # Write to a sibling, check its pages and only then swap it in: a refused page leaves the fragment as it was.
        # a name of its own (not a fixed `<name>.page_tmp.yft`): a file that already had that name was overwritten and then removed (audit of 29/12/2026, Codex)
        descriptor, candidate_name = tempfile.mkstemp(prefix=resolved_yft_path.stem + ".", suffix=".page_tmp.yft", dir=str(resolved_yft_path.parent))
        os.close(descriptor)
        candidate_path = Path(candidate_name)
        try:
            candidate_path.write_bytes(header_bytes + compressed_payload)
            ped_damage_helper.validate_yft_rsc7_page_bounds(candidate_path)
            os.replace(candidate_path, resolved_yft_path)
        finally:
            candidate_path.unlink(missing_ok=True)
    else:
        ped_damage_helper.validate_yft_rsc7_page_bounds(resolved_yft_path)
    if gen9_worker:
        return {
            "shared_matrix_offset": matrix_set_off, "bone_count": frag_bone_count,
            "matrix_count": clamped_count, "matrix_capacity": clamped_count,
            "required_end": required_end, "page_end": new_page_end if expanded_flag else containing_page["end"],
            "expanded": bool(expanded_flag), "rewritten": needs_rewrite,
        }
    return {
        "shared_matrix_offset": matrix_set_off,
        "bone_count": int(frag_bone_count),
        "expanded": expanded_flag,
        "old_raw_bytes": old_raw_bytes_len,
        "new_raw_bytes": len(raw_bytes),
    }


def patch_yft_skeleton(
    source_yft_path: Path,
    output_yft_path: Path,
    bone_world_targets: Dict[str, "mathutils.Vector"],
    custom_child_bones: Optional[Sequence[Dict[str, object]]] = None,
) -> Tuple[int, int, float]:
    """
    Update `default_translation` entries in the .yft fragment skeleton via PyMateria,
    preserving original rotations/scales and propagating deltas to unmapped children
    inside the arm and leg chains (LIMB_SUBTREE_ROOTS). Optionally appends custom child
    bones (e.g., articulated PhysBone ear chains under SKEL_Head).

    Also re-imports the exported .yft to verify exact round-trip target coordinates.

    Custom bones keep their real parent (head, pelvis...): GTAVPhysBones.asi validates the skeleton from the position
    of the first chain bone relative to that parent and writes the simulated matrices relative to it. Hanging them from
    the skeleton root instead makes the ASI fail to resolve the ped and no chain ever simulates.
    """
    import mathutils
    import pymateria as pymateria_root
    import pymateria.gta5 as gta5_module

    resolved_source = Path(source_yft_path)
    resolved_output = Path(output_yft_path)
    if not resolved_source.is_file():
        raise FileNotFoundError(
            translate("hand.yft_source_not_found", path=resolved_source)
        )

    # A Gen9 ped fragment can stay native all the way through the worker.
    with resolved_source.open("rb") as stream:
        native_gen9 = stream.read(8) == struct.pack("<4sI", b"RSC7", 171)
    if native_gen9:
        import pymateria.gta5.gen9 as fragment_format
    else:
        import pymateria.gta5.gen8 as fragment_format
    fragment_asset = fragment_format.Fragment.import_rsc(str(resolved_source)).result
    if fragment_asset is None or fragment_asset.drawable is None:
        raise RuntimeError(translate("hand.fragment_missing_drawable", path=resolved_source))
    skeleton_obj = fragment_asset.drawable.skeleton
    if skeleton_obj is None or skeleton_obj.root_bone is None:
        raise RuntimeError(translate("hand.fragment_missing_skeleton", path=resolved_source))

    updated_bones_count = 0
    total_bones_count = 0
    identity_matrix = mathutils.Matrix.Identity(4)
    zero_delta = mathutils.Vector((0.0, 0.0, 0.0))
    expected_positions: Dict[str, mathutils.Vector] = {}

    def walk_yft_bone(
        bone_node,
        old_parent_world: mathutils.Matrix,
        new_parent_world: mathutils.Matrix,
        parent_delta_world: mathutils.Vector,
        inside_arm_subtree: bool,
    ) -> None:
        nonlocal updated_bones_count, total_bones_count
        total_bones_count += 1
        current_subtree_flag = inside_arm_subtree or bone_node.name in LIMB_SUBTREE_ROOTS

        old_trans_raw = bone_node.default_translation
        old_local_trans = mathutils.Vector(
            (float(old_trans_raw.x), float(old_trans_raw.y), float(old_trans_raw.z))
        )
        old_local_matrix = _build_bone_local_matrix(bone_node, old_local_trans)
        old_world_matrix = old_parent_world @ old_local_matrix
        old_world_pos = old_world_matrix.translation.copy()

        if bone_node.name in bone_world_targets:
            target_point = bone_world_targets[bone_node.name]
            new_world_pos = mathutils.Vector(
                (float(target_point.x), float(target_point.y), float(target_point.z))
            )
        elif current_subtree_flag:
            new_world_pos = old_world_pos + parent_delta_world
        else:
            new_world_pos = old_world_pos

        delta_world = new_world_pos - old_world_pos
        new_local_trans = new_parent_world.inverted() @ new_world_pos
        expected_positions[bone_node.name] = new_world_pos.copy()
        # The stored translation is relative to the parent: a bone that stays put under a moved parent changes too
        if (new_local_trans - old_local_trans).length > 1e-6:
            bone_node.default_translation = pymateria_root.Vector4f(
                float(new_local_trans.x),
                float(new_local_trans.y),
                float(new_local_trans.z),
                float(old_trans_raw.w),
            )
            updated_bones_count += 1

        new_local_matrix = _build_bone_local_matrix(bone_node, new_local_trans)
        new_world_matrix = new_parent_world @ new_local_matrix

        for child_bone_node in bone_node.children:
            walk_yft_bone(
                child_bone_node,
                old_world_matrix,
                new_world_matrix,
                delta_world,
                current_subtree_flag,
            )

    walk_yft_bone(
        skeleton_obj.root_bone,
        identity_matrix,
        identity_matrix,
        zero_delta,
        False,
    )

    expected_custom_positions: Dict[str, mathutils.Vector] = {}
    if custom_child_bones:
        bones_by_name: Dict[str, object] = {}
        world_matrices: Dict[str, mathutils.Matrix] = {}
        custom_names = {str(item["name"]) for item in custom_child_bones}

        def index_skeleton_node(bone_node, parent_world: mathutils.Matrix) -> None:
            # Prune pre-existing custom bones on re-runs for idempotency
            kept_children = [
                child_node
                for child_node in bone_node.children
                if child_node.name not in custom_names
            ]
            if len(kept_children) != len(bone_node.children):
                bone_node.children[:] = kept_children
            trans_raw = bone_node.default_translation
            local_trans = mathutils.Vector(
                (float(trans_raw.x), float(trans_raw.y), float(trans_raw.z))
            )
            world_mat = parent_world @ _build_bone_local_matrix(bone_node, local_trans)
            bones_by_name[bone_node.name] = bone_node
            world_matrices[bone_node.name] = world_mat
            for child_node in bone_node.children:
                index_skeleton_node(child_node, world_mat)

        index_skeleton_node(skeleton_obj.root_bone, identity_matrix)
        parent_set = {str(item["parent_name"]) for item in custom_child_bones}

        for bone_desc in custom_child_bones:
            bone_name = str(bone_desc["name"])
            parent_name = str(bone_desc["parent_name"])
            parent_bone = bones_by_name.get(parent_name)
            parent_world = world_matrices.get(parent_name)
            if parent_bone is None or parent_world is None:
                raise KeyError(
                    f"Cannot attach custom YFT bone '{bone_name}': parent '{parent_name}' missing"
                )
            parent_bone.degrees_of_freedom = int(parent_bone.degrees_of_freedom) | 0x1000
            target_world = bone_desc["world_matrix"]
            local_mat = parent_world.inverted() @ target_world
            local_pos, local_rot, _local_scale = local_mat.decompose()

            new_bone = gta5_module.Bone()
            new_bone.name = bone_name
            new_bone.id = int(bone_desc["tag"])
            new_bone.degrees_of_freedom = 0x1077 if bone_name in parent_set else 0x0077
            new_bone.default_translation = pymateria_root.Vector4f(
                float(local_pos.x), float(local_pos.y), float(local_pos.z), 0.0
            )
            new_bone.default_rotation = pymateria_root.Quaternion(
                float(local_rot.x), float(local_rot.y), float(local_rot.z), float(local_rot.w)
            )
            new_bone.default_scale = pymateria_root.Vector4f(1.0, 1.0, 1.0, 1.0)
            parent_bone.children.append(new_bone)

            bones_by_name[bone_name] = new_bone
            world_matrices[bone_name] = target_world.copy()
            expected_custom_positions[bone_name] = target_world.translation.copy()
            total_bones_count += 1
            updated_bones_count += 1

    resolved_output.parent.mkdir(parents=True, exist_ok=True)
    bone_count = len(skeleton_obj.get_bones())
    enhanced = os.environ.get("VRC2GTAV_BUILD_GEN9") == "1"
    if enhanced and bone_count > GEN9_ANIMATOR_BONES:
        raise ValueError(f"{resolved_output.name}: {bone_count} bones exceed the Gen9 Animator limit of {GEN9_ANIMATOR_BONES}")
    grow_shared_matrix_set(fragment_asset.shared_matrix_set, bone_count)
    fragment_format.Fragment.export_rsc(fragment_asset, str(resolved_output))
    # Common RSC7 validation runs before the worker. The byte-sized matrix count stays at 255,
    # but fragment initialization needs room for every bone, including those outside the drawable.
    if enhanced and fragment_asset.shared_matrix_set is not None:
        ensure_yft_shared_matrix_set_capacity(resolved_output, expected_bones=bone_count)
    elif not native_gen9:
        ensure_yft_shared_matrix_set_capacity(resolved_output)

    # Round-trip validation after binary export
    verify_fragment = fragment_format.Fragment.import_rsc(str(resolved_output)).result
    verify_positions: Dict[str, mathutils.Vector] = {}
    verify_tags: Dict[str, int] = {}

    def collect_verified_positions(bone_node, parent_world: mathutils.Matrix) -> None:
        trans_raw = bone_node.default_translation
        local_trans = mathutils.Vector(
            (float(trans_raw.x), float(trans_raw.y), float(trans_raw.z))
        )
        world_matrix = parent_world @ _build_bone_local_matrix(bone_node, local_trans)
        verify_positions[bone_node.name] = world_matrix.translation.copy()
        verify_tags[bone_node.name] = int(bone_node.id)
        for child_bone_node in bone_node.children:
            collect_verified_positions(child_bone_node, world_matrix)

    collect_verified_positions(
        verify_fragment.drawable.skeleton.root_bone, identity_matrix
    )

    # Every bone, not only the moved ones: the ASI and the skinning read the whole skeleton
    combined_targets = dict(expected_positions)
    combined_targets.update(bone_world_targets)
    combined_targets.update(expected_custom_positions)

    max_roundtrip_error = 0.0
    for bone_name, expected_vec in combined_targets.items():
        if bone_name not in verify_positions:
            raise RuntimeError(
                translate(
                    "hand.target_bone_disappeared",
                    bone_name=bone_name,
                    path=resolved_output,
                )
            )
        target_vec = mathutils.Vector(
            (float(expected_vec.x), float(expected_vec.y), float(expected_vec.z))
        )
        diff_len = (verify_positions[bone_name] - target_vec).length
        if diff_len > max_roundtrip_error:
            max_roundtrip_error = diff_len

    for bone_desc in custom_child_bones or ():
        bone_name = str(bone_desc["name"])
        if verify_tags.get(bone_name) != int(bone_desc["tag"]):
            raise RuntimeError(
                f"Custom YFT bone '{bone_name}' tag mismatch after export: "
                f"expected {bone_desc['tag']}, got {verify_tags.get(bone_name)}"
            )

    if max_roundtrip_error > 1e-3:
        raise RuntimeError(
            translate(
                "hand.roundtrip_error_excessive",
                filename=resolved_output.name,
                error_meters=max_roundtrip_error,
            )
        )

    return updated_bones_count, total_bones_count, max_roundtrip_error
