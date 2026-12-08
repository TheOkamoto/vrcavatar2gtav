"""Looks up PhysBone source bones in the avatar armature and counts the Unity joints each game bone stands for.

The game skeleton has a small budget of custom bones, so a hair strand of many short Unity bones becomes one or two
long ones. A long single bone barely leans for the same movement, so the runtime needs the original joint count to
bend it like the strand it replaces.
"""

import re


def find_source_bone(bones_lower, bone_name):
    """Pose bone for a PhysBone source name, tolerating the `Name 1` / `Name.001` spellings of duplicates."""
    raw_low = bone_name.strip().lower()
    found = bones_lower.get(raw_low)
    if found is None:
        dot_alias = re.sub(r"\s+(\d+)$", lambda match_obj: f".{int(match_obj.group(1)):03d}", raw_low)
        found = bones_lower.get(dot_alias)
    if found is None:
        space_alias = re.sub(r"\.(\d{3})$", lambda match_obj: f" {int(match_obj.group(1))}", raw_low)
        found = bones_lower.get(space_alias)
    return found


def count_joints(bones_lower, upper_name, lower_name):
    """Parent steps from `lower_name` up to `upper_name`; 1 when they are not on the same strand."""
    upper = find_source_bone(bones_lower, upper_name)
    walker = find_source_bone(bones_lower, lower_name)
    if upper is None or walker is None:
        return 1
    steps = 0
    while walker is not None and walker.name != upper.name:
        walker = walker.parent
        steps += 1
    return steps if walker is not None and steps > 0 else 1
