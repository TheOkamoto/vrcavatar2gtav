"""VToon slot variants: materials of one surface type with different lilToon settings get their own LUT slot.

The LUT red channel picks one of 16 material slots per pixel, and the shader reads the surface type from the slot's
own `slot_type` key, not from its index. Indices 0..8 are the base slot of each type (SLOT_* in
vtoon_profile_helper); 9..15 are free. Before this, every material of a type shared the settings of the first one
met, so e.g. a Coat Button (HDR backlight 9, no MatCap) lent its backlight and preset MatCap to the tights and boots
that sit in the same metal slot. Here the largest materials get the base slot or a free one, identical settings
share a slot, and when the free indices run out a material joins the closest slot of its own type. Materials with a
different own MatCap texture (`matcap_tex`, vtoon_matcap2nd.py) never count as identical settings.
Generic: only the slot fields built from lilToon properties, nothing per avatar.
"""

import os
from typing import Any, Dict, List, Sequence

FREE_SLOT_INDICES = tuple(range(9, 16))
SAME_SETTINGS_DISTANCE = 0.15


def _flat_numbers(field_val: Any) -> List[float]:
    if isinstance(field_val, (int, float)) and not isinstance(field_val, bool):
        return [float(field_val)]
    if isinstance(field_val, (tuple, list)):
        return [float(item) for item in field_val if isinstance(item, (int, float)) and not isinstance(item, bool)]
    return []


def _feature_toggle_state(slot_fields: Dict[str, Any], field_key: str, threshold: float = 0.5, idx_alpha: int = 3) -> int | None:
    """Return 1/0 when a feature toggle field exists on `slot_fields`, or None if omitted."""
    if field_key not in slot_fields:
        return None
    val = slot_fields.get(field_key)
    if isinstance(val, (tuple, list)):
        return 1 if (len(val) > idx_alpha and float(val[idx_alpha]) > 0.001) else 0
    return 1 if float(val or 0.0) >= threshold else 0


# a 2nd shadow switched off (alpha 0, lilToon) shows nothing, so its colour, border and blur never tell two materials apart
_SECOND_SHADOW_KEYS = frozenset({"shadow_2nd_color", "shadow_2nd_border", "shadow_2nd_blur"})

_TOGGLE_MISMATCH_PENALTIES = (
    ("shadow_strength", 30.0, 0.01),
    ("glitter_color", 25.0, 0.5),
    ("use_matcap", 20.0, 0.5),
    ("reflection_color", 10.0, 0.5),
    ("double_sided", 5.0, 0.5),
)


# Enhanced (CS-17): metallic is what zeroes the diffuse colour in the shader (lilToon Reflection), so a non-metal material that joins a metal slot
# turns black (the radio, the cat and the EEG sticker of Molly). One way only: a metal material that joins a plain slot merely loses its shine,
# while pushing it into a metal slot made the tights of Wade and Maude glossier than in Unity, whose metal reflects no environment.
_NON_METAL_IN_METAL_SLOT_PENALTY = 40.0


def _metal_state(slot_fields: Dict[str, Any]) -> int | None:
    """1 when the material or the slot is metal IN EFFECT: the shader only darkens the diffuse colour by the metallic value when the reflection is on (alpha of reflection_color),
    and a material with `_UseReflection` off keeps its raw `_Metallic` in the data (audit of 29/12/2026, agy: no avatar installed today has that, 0 of 246 slots)."""
    metallic = _feature_toggle_state(slot_fields, "reflection_metallic", 0.5)
    if metallic is not None and _feature_toggle_state(slot_fields, "reflection_color", 0.5) == 0:
        return 0
    return metallic


def slot_settings_distance(slot_one: Dict[str, Any], slot_two: Dict[str, Any]) -> float:
    """`slot_one` is the slot (its owner's settings) and `slot_two` the material that would join it."""
    """Relative difference summed over the numeric slot fields (HDR colours count by ratio, not by raw size)."""
    total_dist = 0.0
    second_off = all(float(slot.get("shadow_2nd_alpha", 1.0)) <= 0.001 for slot in (slot_one, slot_two))
    for field_key in set(slot_one) | set(slot_two):
        if second_off and field_key in _SECOND_SHADOW_KEYS:
            continue
        nums_one, nums_two = _flat_numbers(slot_one.get(field_key)), _flat_numbers(slot_two.get(field_key))
        if len(nums_one) != len(nums_two):
            total_dist += 1.0
            continue
        for val_one, val_two in zip(nums_one, nums_two):
            total_dist += abs(val_one - val_two) / (1.0 + max(abs(val_one), abs(val_two)))
    # Separate incompatible shader toggles when overflow merges two materials into one slot
    if os.environ.get("VRC2GTAV_BUILD_GEN9") == "1" and _metal_state(slot_one) == 1 and _metal_state(slot_two) == 0:
        total_dist += _NON_METAL_IN_METAL_SLOT_PENALTY
    for field_key, penalty, threshold in _TOGGLE_MISMATCH_PENALTIES:
        state_one = _feature_toggle_state(slot_one, field_key, threshold)
        state_two = _feature_toggle_state(slot_two, field_key, threshold)
        if state_one is not None and state_two is not None and state_one != state_two:
            total_dist += penalty
    return total_dist


def assign_variant_slots(region_entries: Sequence[Dict[str, Any]], reserved_indices: Sequence[int] = ()) -> List[int]:
    """LUT slot index of each region. Entries: {"slot_type": int, "area": float, "fields": slot dict, "matcap_tex": optional}.

    Larger regions choose first, so the biggest surfaces keep their exact lilToon settings.
    """
    slot_index_of = [int(entry["slot_type"]) for entry in region_entries]
    owner_fields: Dict[int, Dict[str, Any]] = {}
    owner_type: Dict[int, int] = {}
    owner_matcap: Dict[int, Any] = {}
    free_pool = [idx for idx in FREE_SLOT_INDICES if idx not in set(reserved_indices)]
    # Exact area only: a shadow/glitter tie-break here hands the slot, and its look, to another garment
    for entry_idx in sorted(range(len(region_entries)), key=lambda idx: -float(region_entries[idx].get("area", 0.0))):
        entry = region_entries[entry_idx]
        type_id, entry_fields = int(entry["slot_type"]), entry.get("fields") or {}
        same_type = [slot_idx for slot_idx, slot_type in owner_type.items() if slot_type == type_id]
        dist_of = {
            slot_idx: slot_settings_distance(owner_fields[slot_idx], entry_fields) + (1.0 if owner_matcap[slot_idx] != entry.get("matcap_tex") else 0.0)
            for slot_idx in same_type
        }
        closest_idx = min(dist_of, key=dist_of.get) if dist_of else None
        if closest_idx is not None and dist_of[closest_idx] <= SAME_SETTINGS_DISTANCE:
            chosen_idx = closest_idx
        elif type_id not in owner_type:
            chosen_idx = type_id
        elif free_pool:
            chosen_idx = free_pool.pop(0)
        else:
            chosen_idx = closest_idx
        if chosen_idx not in owner_type:
            owner_type[chosen_idx], owner_fields[chosen_idx], owner_matcap[chosen_idx] = type_id, entry_fields, entry.get("matcap_tex")
        slot_index_of[entry_idx] = chosen_idx
    return slot_index_of
