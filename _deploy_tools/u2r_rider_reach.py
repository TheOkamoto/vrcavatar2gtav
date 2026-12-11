"""Strands without bones of their own borrow a kept chain's bones; only those the chain reaches may do so.

A rider turns about the donor's bones.  A corsage at the side of the head borrowing the antenna on top of it swung
around that far point and stuck out like a rod; such a rider follows the parent bone rigidly instead.  A strand is
judged where it starts and as a whole: releasing only its far tip would stretch it between the head and the chain.
"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional, Sequence, Tuple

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
