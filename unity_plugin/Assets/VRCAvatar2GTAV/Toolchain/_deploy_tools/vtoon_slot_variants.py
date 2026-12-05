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

from typing import Any, Dict, List, Sequence

FREE_SLOT_INDICES = tuple(range(9, 16))
SAME_SETTINGS_DISTANCE = 0.15


def _flat_numbers(field_val: Any) -> List[float]:
    if isinstance(field_val, (int, float)) and not isinstance(field_val, bool):
        return [float(field_val)]
    if isinstance(field_val, (tuple, list)):
        return [float(item) for item in field_val if isinstance(item, (int, float)) and not isinstance(item, bool)]
    return []


def slot_settings_distance(slot_one: Dict[str, Any], slot_two: Dict[str, Any]) -> float:
    """Relative difference summed over the numeric slot fields (HDR colours count by ratio, not by raw size)."""
    total_dist = 0.0
    for field_key in set(slot_one) | set(slot_two):
        nums_one, nums_two = _flat_numbers(slot_one.get(field_key)), _flat_numbers(slot_two.get(field_key))
        if len(nums_one) != len(nums_two):
            total_dist += 1.0
            continue
        for val_one, val_two in zip(nums_one, nums_two):
            total_dist += abs(val_one - val_two) / (1.0 + max(abs(val_one), abs(val_two)))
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
