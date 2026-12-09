"""
PhysBone trees: a component whose root hangs from the middle of another component's chain is a branch of
that chain. Packed on its own it would be mapped from the top of the shared chain and pivot at the wrong
joint, so branches are folded into their host before the custom-bone budget is distributed.
"""

import re
from typing import Any, Callable, Container, Dict, List, Optional, Sequence, Tuple


def _bone_key(name: Any) -> str:
    return str(name or "").strip().lower()


def _name_family(name: Any) -> str:
    return re.sub(r"(?:[._ ]\d+)+$", "", _bone_key(name))


def _moves_alike(first: Dict[str, Any], second: Dict[str, Any]) -> bool:
    return all(
        abs(float(first.get(key, 0.0)) - float(second.get(key, 0.0))) <= 0.2 for key in ("pull", "spring", "gravity")
    )


def _find_host(
    record: Dict[str, Any], owners: Dict[str, Tuple[int, int]], own_index: int
) -> Optional[Tuple[int, int]]:
    """(record index, spoke position) of the nearest ancestor of the branch root that another record drives."""
    for ancestor in record.get("ancestor_bones") or ():
        found = owners.get(_bone_key(ancestor))
        if found is not None and found[0] != own_index:
            return found
    return None


def fold_branch_records(records: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Merge nested records into their host. Only a branch named and tuned like its host is the same piece; a
    trinket hanging from a garment, or a loose strand under a stiff one, keeps its own record. The host chain follows the longest path,
    `pivot_bones` keeps its joints at the real branch points and `side_bones` maps every bone left off the path
    to the path bone it rides on.
    """
    items = [dict(record) for record in records]
    owners: Dict[str, Tuple[int, int]] = {}
    for index, record in enumerate(items):
        for position, bone in enumerate(record.get("spoke_bones") or ()):
            owners.setdefault(_bone_key(bone), (index, position))

    branches: Dict[int, List[Tuple[int, int]]] = {}
    for index, record in enumerate(items):
        if not record.get("spoke_bones"):
            continue
        found = _find_host(record, owners, index)
        if found is None or items[found[0]].get("parent_bone") != record.get("parent_bone"):
            continue
        if _name_family(items[found[0]]["spoke_bones"][0]) != _name_family(record["spoke_bones"][0]):
            continue
        if not _moves_alike(items[found[0]], record):
            continue
        branches.setdefault(found[0], []).append((found[1], index))

    folded: set = set()
    for host_index, host_branches in branches.items():
        if any(host_index == child for pairs in branches.values() for _pos, child in pairs):
            continue  # a branch of a branch stays as it was
        host = items[host_index]
        path = list(host["spoke_bones"])
        position, child_index = max(host_branches, key=lambda pair: pair[0] + len(items[pair[1]]["spoke_bones"]))
        child_path = list(items[child_index]["spoke_bones"])
        side_bones: Dict[str, str] = {}  # lowercased exactly as the packer keys its bone map
        replaced = position + 1 + len(child_path) > len(path)
        if replaced:
            for bone in path[position + 1:]:
                side_bones[str(bone).lower()] = str(path[position]).lower()
            pivots = [path[0], path[position], child_path[0]]
            path = path[: position + 1] + child_path
        else:
            pivots = [path[0], path[position], path[position + 1]]
            for bone in child_path:
                side_bones[str(bone).lower()] = str(path[position]).lower()
        folded.add(child_index)
        for other_position, other_index in host_branches:
            if other_index == child_index:
                continue
            # a branch off the part of the host that left the path rides the joint where that part starts
            ride = min(other_position, position) if replaced else min(other_position, len(path) - 1)
            for bone in items[other_index]["spoke_bones"]:
                side_bones[str(bone).lower()] = str(path[ride]).lower()
            folded.add(other_index)
        host["spoke_bones"] = path
        host["side_bones"] = side_bones
        host["pivot_bones"] = list(dict.fromkeys(pivots))

    return [record for index, record in enumerate(items) if index not in folded]


def mirrored_parent_key(parent_bone: str) -> str:
    """Left and right limbs count as one parent when pairing twin chains."""
    return str(parent_bone).replace("SKEL_L_", "SKEL_").replace("SKEL_R_", "SKEL_")


def pivot_tier(spoke_index: int, spoke_list: Sequence[str], pivots: Sequence[str]) -> int:
    """Index of the last chosen joint at or above this bone."""
    positions = [spoke_list.index(bone) for bone in pivots if bone in spoke_list]
    return max(0, sum(1 for position in positions if position <= spoke_index) - 1)


def nest_hanging_chains(
    chains: Dict[str, Dict[str, Any]],
    bone_map: Dict[str, str],
    records: Sequence[Dict[str, Any]],
    skeleton_names: Container[str],
    bone_tag: Callable[[str], int],
) -> Dict[str, Dict[str, Any]]:
    """
    A chain that hangs from a bone another chain moves (a leaf on a tail, a charm on a strap) becomes a child of
    that game bone, so it follows it. Every strand packed into the chain has to hang from the same bone. Returns
    the chains with each parent chain ahead of its children, the order they are built and simulated in.
    """
    owner = {bone: key for key, chain in chains.items() for bone in chain["chain_bones"]}
    hosts: Dict[str, set] = {}
    for record in records:
        spokes = record.get("spoke_bones") or [record.get("root_bone")]
        key = owner.get(bone_map.get(_bone_key(spokes[0]), ""))
        if key is None:
            continue
        found = ""
        for ancestor in record.get("ancestor_bones") or ():
            if _bone_key(ancestor) in skeleton_names:
                break
            target = bone_map.get(_bone_key(ancestor), "")
            if owner.get(target, key) != key:
                found = target
                break
        hosts.setdefault(key, set()).add(found)

    ordered: Dict[str, Dict[str, Any]] = {}

    def place(key: str, pending: Tuple[str, ...]) -> None:
        if key in ordered:
            return
        found = hosts.get(key) or set()
        host_bone = next(iter(found)) if len(found) == 1 else ""
        chain = chains[key]
        if host_bone and owner[host_bone] not in (*pending, key):
            place(owner[host_bone], (*pending, key))
            chain = {**chain, "parent_bone": host_bone, "parent_bone_tag": bone_tag(host_bone)}
        ordered[key] = chain

    for key in chains:
        place(key, ())
    return ordered
