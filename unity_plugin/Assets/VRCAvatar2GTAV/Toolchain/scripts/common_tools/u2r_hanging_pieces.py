"""Loose pieces of an arm that got no bones of their own still hang when the arm does.

A strap that falls under gravity in VRChat is weighted rigidly to the arm when the bone budget leaves it out.  The
avatar is built with its arms out, so the strap sits across the arm and turns sideways once the arm hangs: it ended up
as a rod at the waist.  Such a strand is turned about its first bone so that it points down when the arm does.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

ARM_SIDES = {f"SKEL_{side}_{part}": side for side in "LR" for part in ("UpperArm", "Forearm", "Hand")}
UPPER_ARM_NAMES = {side: (f"Upper_arm.{side}", f"{word}UpperArm", f"UpperArm.{side}") for side, word in (("L", "Left"), ("R", "Right"))}
HAND_NAMES = {side: (f"Hand.{side}", f"{word}Hand", f"Hand_{side}") for side, word in (("L", "Left"), ("R", "Right"))}
MIN_GRAVITY = 0.5   # how much of the way to straight down the avatar's own physics takes the strand
MAX_SOURCE_LEAN = 35.0   # degrees from straight down for a strand to count as hanging in the avatar
MIN_ARM_RAISE = 45.0     # degrees from straight down for the avatar's arm to count as held out
MIN_LENGTH = 0.08        # metres


def note_hanging(hanging: Dict[str, str], records: Sequence[Mapping[str, Any]], parent_bone: str) -> None:
    """Adds `first bone of the strand -> arm bone` for every strand the avatar's physics lets fall."""
    if parent_bone not in ARM_SIDES:
        return
    for record in records:
        fall = float(record.get("gravity", 0.0)) * (1.0 - float(record.get("gravity_falloff", 0.0)))
        bones = record.get("spoke_bones") or [record.get("root_bone")]
        if fall >= MIN_GRAVITY and bones[0]:
            hanging[str(bones[0])] = parent_bone


def _strand(first: Any) -> Optional[List[Any]]:
    """The bones from `first` down to the tip; None when it branches (a sleeve or a skirt, not a strap)."""
    found = [first]
    while found[-1].children:
        if len(found[-1].children) > 1:
            return None
        found.append(found[-1].children[0])
    return found


def hang_loose_pieces(
    bpy_mod: Any,
    mathutils_mod: Any,
    armature: Any,
    hanging: Mapping[str, str],
    find_bone: Callable[[str], Any],
    find_humanoid: Callable[[Any, Sequence[str]], Any],
) -> List[str]:
    """Run after the arms were lowered to the ped's bind pose; returns the strands that were turned."""
    if not hanging:
        return []
    down = mathutils_mod.Vector((0.0, 0.0, -1.0))
    world = armature.matrix_world.to_3x3()
    bpy_mod.context.view_layer.objects.active = armature
    bpy_mod.ops.object.mode_set(mode="POSE")
    turned: List[str] = []
    for start, parent_bone in sorted(hanging.items()):
        first = find_bone(start)
        side = ARM_SIDES.get(parent_bone)
        strand = None if first is None or side is None or first.parent is None else _strand(first)
        if not strand:
            continue
        upper, hand = find_humanoid(armature, UPPER_ARM_NAMES[side]), find_humanoid(armature, HAND_NAMES[side])
        if upper is None or hand is None:
            continue
        tip = strand[-1].bone.head_local if len(strand) > 1 else strand[0].bone.tail_local
        source_way = world @ (tip - strand[0].bone.head_local)
        source_arm = world @ (hand.bone.head_local - upper.bone.head_local)
        if source_way.length < MIN_LENGTH or source_arm.length < 1e-4:
            continue
        if math.degrees(source_way.angle(down)) > MAX_SOURCE_LEAN or math.degrees(source_arm.angle(down)) < MIN_ARM_RAISE:
            continue
        # how far the bone it sits on has turned since the avatar's own pose
        arm_turn = (world @ first.parent.matrix.to_3x3()).normalized() @ (world @ first.parent.bone.matrix_local.to_3x3()).normalized().inverted()
        now = arm_turn @ source_way
        # where it must point so that it hangs once the arm has come all the way down
        wanted = arm_turn @ (source_arm.rotation_difference(down).inverted() @ source_way)
        bone_turn = (world @ first.matrix.to_3x3()).normalized()
        local_turn = (bone_turn.inverted() @ now.rotation_difference(wanted).to_matrix() @ bone_turn).to_quaternion()
        first.rotation_mode = "QUATERNION"
        first.rotation_quaternion = (first.rotation_quaternion @ local_turn).normalized()
        bpy_mod.context.view_layer.update()
        turned.append(start)
    bpy_mod.ops.object.mode_set(mode="OBJECT")
    if turned:
        print(f"[PhysBones] {len(turned)} loose strand(s) without bones set to hang along a lowered arm: {', '.join(turned[:8])}", flush=True)
    return turned
