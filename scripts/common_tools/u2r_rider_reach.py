"""Strands without bones of their own borrow a kept chain's bones; only those the chain reaches may do so.

A rider turns about the donor's bones.  A corsage at the side of the head borrowing the antenna on top of it swung
around that far point and stuck out like a rod; such a rider follows the parent bone rigidly instead.  A strand is
judged where it starts and as a whole: releasing only its far tip would stretch it between the head and the chain.
"""

from __future__ import annotations

from typing import Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

MIN_REACH = 0.10  # metres: what a very short donor (an antenna, a charm) still carries


def _distance(first: Sequence[float], second: Sequence[float]) -> float:
    return sum((one - two) ** 2 for one, two in zip(first, second)) ** 0.5


def far_riders(
    bone_map: Dict[str, str],
    riders: Dict[str, str],
    chain_specs: Sequence[Tuple[str, str, Sequence[str], Sequence[str]]],
    position_of: Callable[[str], Optional[Sequence[float]]],
) -> List[Tuple[str, str, str, float, float]]:
    """(rider, donor chain, parent bone, distance, reach) for riders of strands that start beyond the donor's reach.

    `riders` maps each borrowing bone to "parent bone|first bone of its strand".
    """
    donor_of = {str(bone).lower(): (key, source) for key, _name, source, gtav in chain_specs for bone in gtav}
    found = []
    for rider, value in sorted(riders.items()):
        parent, _, start = str(value).partition("|")
        donor = donor_of.get(str(bone_map.get(rider, "")).lower())
        place = position_of(start or rider)
        if donor is None or place is None:
            continue
        points = [point for point in (position_of(name) for name in donor[1]) if point is not None]
        if not points:
            continue
        reach = max(MIN_REACH, sum(_distance(upper, lower) for upper, lower in zip(points, points[1:])))
        distance = min(_distance(place, point) for point in points)
        if distance > reach:
            found.append((rider, donor[0], parent, distance, reach))
    return found


def release_far_riders(bone_map: Dict[str, str], riders: Dict[str, str], chain_specs, position_of) -> int:
    """Points every far rider at its parent bone in `bone_map`; returns how many were released."""
    found = far_riders(bone_map, riders or {}, chain_specs, position_of)
    for rider, _donor, parent, _gap, _reach in found:
        bone_map[rider] = parent
    if found:
        listed = ", ".join(f"{rider} ({donor}, {distance:.2f}>{reach:.2f} m)" for rider, donor, _parent, distance, reach in found[:8])
        print(f"[PhysBones] {len(found)} bone(s) too far from the chain they would borrow now follow their parent: {listed}", flush=True)
    return len(found)


def _discarded_root_bone(
    bone_low: str,
    target_name: str,
    bone_map: Mapping[str, str],
    parent_lookup: Optional[Mapping[str, str]],
    strand_starts: Mapping[str, str],
) -> str:
    """Return the root bone name of a discarded strand so long strands move as one piece."""
    if bone_low in strand_starts:
        return strand_starts[bone_low]
    if not parent_lookup:
        return bone_low
    seen = {bone_low}
    cur_name = bone_low
    for _step in range(32):
        parent_name = str(parent_lookup.get(cur_name, "") or "").strip().lower()
        if not parent_name or parent_name in seen or bone_map.get(parent_name) != target_name:
            break
        seen.add(parent_name)
        cur_name = parent_name
    return cur_name


def reparent_far_discarded(
    bone_map: Dict[str, str],
    riders: Optional[Dict[str, str]],
    hanging: Optional[Dict[str, str]],
    parent_lookup: Optional[Mapping[str, str]],
    position_lookup: Callable[[str], Optional[Sequence[float]]],
    ped_candidates: Optional[Mapping[str, Tuple[float, float, float]]],
) -> Set[str]:
    """Reparent discarded PhysBone bones whose chain root sits far from its nominal GTA parent."""
    if not bone_map or not ped_candidates:
        return set()
    import physbone_helper
    import u2r_hanging_pieces

    strand_starts: Dict[str, str] = {}
    for rider_key, raw_val in (riders or {}).items():
        _fallback, _sep, start_name = str(raw_val).partition("|")
        if start_name.strip():
            strand_starts[str(rider_key).strip().lower()] = start_name.strip().lower()

    root_cache: Dict[Tuple[str, str], str] = {}
    moved: List[Tuple[str, str, str]] = []
    reparented: Set[str] = set()
    for bone_key in sorted(list(bone_map)):
        target_name = bone_map[bone_key]
        if not target_name or target_name.startswith("PB_") or target_name not in ped_candidates:
            continue
        bone_low = str(bone_key).strip().lower()
        root_low = _discarded_root_bone(bone_low, target_name, bone_map, parent_lookup, strand_starts)
        cache_key = (root_low, target_name)
        if cache_key not in root_cache:
            root_pos = position_lookup(root_low)
            if root_pos is not None and len(root_pos) >= 3:
                nearest = physbone_helper.nearest_ped_parent_bone(
                    (float(root_pos[0]), float(root_pos[1]), float(root_pos[2])),
                    target_name,
                    dict(ped_candidates),
                )
            else:
                nearest = target_name
            root_cache[cache_key] = nearest
        nearest = root_cache[cache_key]
        if nearest != target_name:
            bone_map[bone_key] = nearest
            reparented.add(bone_low)
            moved.append((bone_low, target_name, nearest))

    if hanging and reparented:
        for hang_key in list(hanging):
            hang_low = str(hang_key).strip().lower()
            if hang_low in reparented:
                updated_target = bone_map.get(hang_low, "")
                if updated_target in u2r_hanging_pieces.ARM_SIDES:
                    hanging[hang_key] = updated_target
                else:
                    hanging.pop(hang_key, None)

    if moved:
        examples = ", ".join(f"{name} ({old}->{new})" for name, old, new in moved[:8])
        print(f"[PhysBones] {len(moved)} discarded bone(s) had far parent, using nearest: {examples}", flush=True)
    return reparented


def release_and_reparent(
    bone_map: Dict[str, str],
    physbone_cfg: Mapping[str, object],
    chain_specs,
    rest_place: Callable[[str], Optional[Sequence[float]]],
    src_armature,
    ped_armature,
    scale_factor: float,
    z_offset: float,
    parent_tags: Mapping[str, int],
) -> Set[str]:
    """Release unreachable riders, then reparent far discarded chains onto nearest ped bones."""
    def _ped_place(bone_name: str) -> Optional[Tuple[float, float, float]]:
        place = rest_place(bone_name)
        return None if place is None else (place[0] * scale_factor, place[1] * scale_factor, place[2] * scale_factor + z_offset)

    # both measured on the ped: MIN_REACH is metres of the character in game, not of the source avatar
    release_far_riders(bone_map, physbone_cfg.get("riders"), chain_specs, _ped_place)
    src_parents = {
        bone_item.name.lower(): bone_item.parent.name for bone_item in src_armature.data.bones if bone_item.parent is not None
    }
    ped_candidates: Dict[str, Tuple[float, float, float]] = {}
    for bone_item in ped_armature.data.bones:
        if bone_item.name in parent_tags:
            point = (ped_armature.matrix_world @ bone_item.matrix_local).translation
            ped_candidates[bone_item.name] = (float(point.x), float(point.y), float(point.z))

    return reparent_far_discarded(
        bone_map, physbone_cfg.get("riders"), physbone_cfg.get("hanging"), src_parents, _ped_place, ped_candidates
    )
