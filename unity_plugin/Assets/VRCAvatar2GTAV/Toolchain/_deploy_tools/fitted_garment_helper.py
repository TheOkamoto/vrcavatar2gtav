#!/usr/bin/env python3
"""
fitted_garment_helper.py
========================
Garments that hug the body skin (bodysuits, leotards, tights, wide straps) in the Blender export.

Unity draws coinciding cloth layers in render-queue order, so a leotard (queue 4000) always
covers the tights (queue 3000) it was modelled on, even where both surfaces are less than a
millimetre apart or cross. GTA V's G-buffer has no such order: such surfaces z-fight, and the
tights or the skin show through the leotard in patches. Collapse decimation moves fitted
surfaces by millimetres, which makes it worse.

- `find_skin_tight_garments`: which meshes hug the skin (kept out of the poly-budget decimation)
- `separate_fitted_layers`: pushes the later-drawn layer outward where it coincides with an
  earlier layer or the skin, so depth gives the same result as Unity's draw order
"""

from __future__ import annotations

import math
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

# A garment counts as skin-tight when this share of its surface lies this close to the body skin
# and that close surface is at least a palm of skin (small jewellery near the skin does not count).
SKIN_TIGHT_MAX_GAP_M = 0.015
SKIN_TIGHT_MIN_SHARE = 0.5
SKIN_TIGHT_MIN_AREA_M2 = 0.03


def _bind_world_mesh(obj_item: Any) -> Tuple[List[Any], List[List[int]]]:
    """
    World-space vertices of the mesh data as exported (bind pose, shape keys mixed in, modifiers
    such as the armature left out) and polygon index lists of a Blender mesh object.
    """
    mesh_data = obj_item.data
    local_coords = [vert.co.copy() for vert in mesh_data.vertices]
    shape_keys = getattr(mesh_data, "shape_keys", None)
    key_blocks = list(shape_keys.key_blocks) if shape_keys else []
    if key_blocks and getattr(shape_keys, "use_relative", True):
        basis_block = key_blocks[0]
        local_coords = [key_point.co.copy() for key_point in basis_block.data]
        for key_block in key_blocks[1:]:
            key_weight = float(key_block.value)
            if key_block.mute or abs(key_weight) < 1e-6:
                continue
            rel_block = key_block.relative_key or basis_block
            for vert_idx, key_point in enumerate(key_block.data):
                local_coords[vert_idx] += (key_point.co - rel_block.data[vert_idx].co) * key_weight
    world_mat = obj_item.matrix_world
    coords = [world_mat @ local_coord for local_coord in local_coords]
    polys = [list(poly.vertices) for poly in mesh_data.polygons]
    return coords, polys


def _polygon_area_and_center(coords: Sequence[Any], poly: Sequence[int]) -> Tuple[float, Any]:
    """Fan-triangulated area and vertex centroid of one polygon."""
    first_point = coords[poly[0]]
    area_val = 0.0
    for tri_idx in range(1, len(poly) - 1):
        area_val += 0.5 * (coords[poly[tri_idx]] - first_point).cross(coords[poly[tri_idx + 1]] - first_point).length
    center_point = first_point.copy()
    for vert_idx in poly[1:]:
        center_point += coords[vert_idx]
    return area_val, center_point / float(len(poly))


def find_skin_tight_garments(
    bpy_module: Any,
    mesh_objects: Sequence[Any],
    is_skin_mesh: Callable[[Any], bool],
    *,
    max_gap: float = SKIN_TIGHT_MAX_GAP_M,
    min_share: float = SKIN_TIGHT_MIN_SHARE,
    min_area: float = SKIN_TIGHT_MIN_AREA_M2,
) -> set:
    """
    Names of meshes that hug and cover the body skin (bodysuits, leotards, tights, wide straps):
    at least `min_share` of their surface, and at least `min_area` square metres of it, lies within
    `max_gap` of a skin mesh. Collapse decimation moves such a surface by a few millimetres, enough
    for the skin under it to poke through, which sheer or transparent cloth shows plainly; Unity
    renders the full mesh, so the skin stays under.
    """
    try:
        from mathutils.bvhtree import BVHTree
    except ImportError:
        return set()
    skin_coords: List[Any] = []
    skin_polys: List[List[int]] = []
    for skin_obj in (obj_item for obj_item in mesh_objects if is_skin_mesh(obj_item)):
        coords, polys = _bind_world_mesh(skin_obj)
        base_idx = len(skin_coords)
        skin_coords.extend(coords)
        skin_polys.extend([base_idx + vert_idx for vert_idx in poly] for poly in polys)
    if not skin_polys:
        return set()
    skin_tree = BVHTree.FromPolygons(skin_coords, skin_polys, all_triangles=False)
    tight_names = set()
    for obj_item in mesh_objects:
        if is_skin_mesh(obj_item):
            continue
        coords, polys = _bind_world_mesh(obj_item)
        total_area = near_area = 0.0
        for poly in polys:
            if len(poly) < 3:
                continue
            area_val, center_point = _polygon_area_and_center(coords, poly)
            total_area += area_val
            if skin_tree.find_nearest(center_point, max_gap)[0] is not None:
                near_area += area_val
        if near_area >= min_share * total_area > 0.0:
            print(f"[Fitted] '{obj_item.name}' lies on the skin: {near_area:.4f} of {total_area:.4f} m2", flush=True)
            if near_area >= min_area:
                tight_names.add(obj_item.name)
    return tight_names


# A neck chain with this share of its vertices within reach of the skin is worn around the neck, not hanging.
NECK_HUG_MAX_GAP_M = 0.012
NECK_HUG_MIN_SHARE = 0.9
# a choker goes around the neck; a ribbon tail or charm that lies on the skin on one spot does not (measured: 80 vs 7 deg)
NECK_WRAP_MIN_DEG = 45.0


def neck_hug(mesh_objects: Sequence[Any], is_skin_mesh: Callable[[Any], bool], group_names: Iterable[str],
             *, neck_group: str = "SKEL_Neck_1", max_gap: float = NECK_HUG_MAX_GAP_M) -> Tuple[float, float]:
    """
    How the vertices mainly weighted to `group_names` sit on the neck: the share of them within `max_gap`
    of a skin mesh, and the degrees they cover around the vertical axis through the neck skin.
    """
    wanted = {str(name).lower() for name in group_names}
    skin_meshes = [obj_item for obj_item in mesh_objects if is_skin_mesh(obj_item)]

    def weighted_ids(obj_item: Any, names: Set[str]) -> Set[int]:
        indices = {vgrp.index for vgrp in obj_item.vertex_groups if vgrp.name.lower() in names}
        if not indices:
            return set()
        return {vert.index for vert in obj_item.data.vertices
                if sum(grp.weight for grp in vert.groups if grp.group in indices) > 0.5}

    def weighted(obj_item: Any, names: Set[str]) -> List[Any]:
        ids = sorted(weighted_ids(obj_item, names))
        if not ids:
            return []
        coords, _polys = _bind_world_mesh(obj_item)
        return [coords[vert_idx] for vert_idx in ids]

    # a choker merged into the body mesh is measured like any other, and is not its own skin
    skin_parts = []
    for obj_item in skin_meshes:
        coords, polys = _bind_world_mesh(obj_item)
        own = weighted_ids(obj_item, wanted)
        skin_parts.append((coords, [poly for poly in polys if not own.intersection(poly)]))
    skin_tree = _merged_tree(skin_parts)
    if skin_tree is None:
        return 0.0, 0.0

    points = [point for obj_item in mesh_objects for point in weighted(obj_item, wanted)]
    neck = [point for obj_item in skin_meshes for point in weighted(obj_item, {neck_group.lower()})]
    if not points or not neck:
        return 0.0, 0.0
    share = sum(skin_tree.find_nearest(point, max_gap)[0] is not None for point in points) / len(points)
    mid_x, mid_y = sum(point[0] for point in neck) / len(neck), sum(point[1] for point in neck) / len(neck)
    return share, _angle_coverage([math.degrees(math.atan2(point[0] - mid_x, point[1] - mid_y)) % 360.0 for point in points])


def _angle_coverage(angles: Sequence[float]) -> float:
    """Degrees of the circle spanned by `angles` (0..360): everything except the widest empty arc."""
    ordered = sorted(angles)
    if len(ordered) < 2:
        return 0.0
    gaps = [after - before for before, after in zip(ordered, ordered[1:])] + [ordered[0] + 360.0 - ordered[-1]]
    return 360.0 - max(gaps)


def hold_neck_hugging_chains(chain_records: Sequence[Dict[str, Any]], neck_tag: int, hug_of: Callable[[Sequence[str]], Tuple[float, float]]) -> List[str]:
    """
    Stiffen the PhysBone chains that are worn tight around the neck (chokers). The game's running
    animation swings the neck far more than VRChat does, and a swinging choker came apart from the
    rest of its band. Ribbons and pendants hang clear of the skin, or touch it on one spot only, and
    keep their physics.
    """
    held = []
    for record in chain_records:
        if int(record.get("parent_bone_tag", 0)) != neck_tag:
            continue
        share, wrap = hug_of([bone["name"] for bone in record["bones"]])
        print(f"[PhysBones] Neck chain '{record['name']}': {share:.0%} of its vertices rest on the skin, {wrap:.0f} deg around the neck", flush=True)
        if share < NECK_HUG_MIN_SHARE or wrap < NECK_WRAP_MIN_DEG:
            continue
        record["config"] = dict(record.get("config") or {}, pull=1.0, stiffness=1.0, spring=0.0, gravity=0.0, max_angle_x=0.1, max_angle_z=0.1)
        for bone in record["bones"]:
            bone["max_angle"] = 0.1
        held.append(record["name"])
    return held


# Layers closer than this (along the way out of the skin) are treated as coinciding.
LAYER_MIN_GAP_M = 0.0012
# A later layer this far under an earlier one is really under it (a strap over a leotard): left alone.
LAYER_MAX_UNDER_M = 0.0008
# Nearest earlier-layer point searched within this distance of a later-layer vertex.
LAYER_SEARCH_M = 0.004
# Each push can leave a neighbouring spot of the same layers close, so the separation repeats.
LAYER_MAX_PASSES = 4
# Gaps this close to the minimum are left alone, so later passes do not creep a layer outward.
LAYER_PUSH_TOLERANCE_M = 0.0003


def _merged_tree(meshes: Sequence[Tuple[List[Any], List[List[int]]]]) -> Any:
    """One BVH over several (coords, polygons) meshes, or None when they have no polygons."""
    from mathutils.bvhtree import BVHTree

    all_coords: List[Any] = []
    all_polys: List[List[int]] = []
    for coords, polys in meshes:
        base_idx = len(all_coords)
        all_coords.extend(coords)
        all_polys.extend([base_idx + vert_idx for vert_idx in poly] for poly in polys)
    return BVHTree.FromPolygons(all_coords, all_polys, all_triangles=False) if all_polys else None


def _move_vertices(obj_item: Any, world_moves: Dict[int, Any]) -> None:
    """Add world-space offsets to mesh vertices, and to every shape key so the mixed shape moves too."""
    local_mat = obj_item.matrix_world.inverted().to_3x3()
    local_moves = {vert_idx: local_mat @ move_vec for vert_idx, move_vec in world_moves.items()}
    for vert_idx, move_vec in local_moves.items():
        obj_item.data.vertices[vert_idx].co += move_vec
    shape_keys = getattr(obj_item.data, "shape_keys", None)
    for key_block in (shape_keys.key_blocks if shape_keys else ()):
        for vert_idx, move_vec in local_moves.items():
            key_block.data[vert_idx].co += move_vec
    obj_item.data.update()


def separate_fitted_layers(
    bpy_module: Any,
    mesh_objects: Sequence[Any],
    is_skin_mesh: Callable[[Any], bool],
    layer_queue: Callable[[Any], int],
    *,
    min_gap: float = LAYER_MIN_GAP_M,
    max_under: float = LAYER_MAX_UNDER_M,
    search_reach: float = LAYER_SEARCH_M,
    tight_names: Optional[Iterable[str]] = None,
) -> set:
    """
    Find the skin-tight garments and, from the earliest Unity render queue to the latest, push
    each garment's vertices outward (away from the skin) where they lie less than `min_gap`
    outside an earlier-drawn fitted garment or the skin, or at most `max_under` inside it. Real
    gaps and layers that really sit under another one are left alone. Returns the skin-tight
    garment names (pass `tight_names` to reuse an earlier `find_skin_tight_garments` result).
    Run it after every step that moves cloth vertices, or that step can undo the separation.
    """
    if tight_names is None:
        tight_names = find_skin_tight_garments(bpy_module, mesh_objects, is_skin_mesh)
    tight_names = set(tight_names)
    if not tight_names:
        return tight_names
    skin_meshes = [_bind_world_mesh(obj_item) for obj_item in mesh_objects if is_skin_mesh(obj_item)]
    skin_tree = _merged_tree(skin_meshes)
    if skin_tree is None:
        return tight_names
    garments = sorted((obj_item for obj_item in mesh_objects if obj_item.name in tight_names), key=layer_queue)
    # a garment worn over a later-drawn one also covers every layer drawn under that one
    covered_by: Dict[str, set] = {obj_item.name: set() for obj_item in garments}
    for inner_idx, inner_obj in enumerate(garments):
        for outer_obj in garments[inner_idx + 1:]:
            if layer_queue(inner_obj) < layer_queue(outer_obj) and _covers_garment(skin_tree, inner_obj, outer_obj, search_reach):
                covered_by[outer_obj.name].add(inner_obj.name)
    under_layers = [
        [
            inner_obj for inner_obj in garments[:garm_idx]
            if layer_queue(inner_obj) < layer_queue(outer_obj)
            and not any(
                inner_obj.name in covered_by[upper_obj.name]
                for upper_obj in garments if layer_queue(upper_obj) >= layer_queue(outer_obj)
            )
        ]
        for garm_idx, outer_obj in enumerate(garments)
    ]
    for pass_idx in range(LAYER_MAX_PASSES):
        moved_any = False
        for garm_idx, outer_obj in enumerate(garments):
            moved_any = _separate_from_under_layers(
                skin_meshes, skin_tree, outer_obj, under_layers[garm_idx], layer_queue(outer_obj),
                min_gap, max_under, search_reach, pass_idx,
            ) or moved_any
        if not moved_any:
            break
    return tight_names


def _covers_garment(skin_tree: Any, inner_obj: Any, outer_obj: Any, search_reach: float) -> bool:
    """
    True when the earlier-drawn `inner_obj` mostly lies outside `outer_obj` where they meet (a belt
    worn over tights). Depth already shows it on top, as in Unity, so it is no layer to push out of.
    """
    inner_tree = _merged_tree([_bind_world_mesh(inner_obj)])
    if inner_tree is None:
        return False
    gaps: List[float] = []
    for vert_pos in _bind_world_mesh(outer_obj)[0]:
        inner_hit = inner_tree.find_nearest(vert_pos, search_reach)
        if inner_hit[0] is None:
            continue
        skin_here, skin_inner = skin_tree.find_nearest(vert_pos, 0.05), skin_tree.find_nearest(inner_hit[0], 0.05)
        if skin_here[0] is not None and skin_inner[0] is not None:
            gaps.append(skin_here[3] - skin_inner[3])
    if not gaps:
        return False
    gaps.sort()
    covers = gaps[len(gaps) // 2] < 0.0
    if covers:
        print(f"[Fitted] '{inner_obj.name}' lies over '{outer_obj.name}': not pushed out of it", flush=True)
    return covers


def _separate_from_under_layers(
    skin_meshes: Sequence[Tuple[List[Any], List[List[int]]]],
    skin_tree: Any,
    outer_obj: Any,
    under_objs: Sequence[Any],
    outer_queue: int,
    min_gap: float,
    max_under: float,
    search_reach: float,
    pass_idx: int,
) -> bool:
    """One separation pass of `outer_obj` over the skin and the garments drawn under it."""
    under_meshes = list(skin_meshes) + [_bind_world_mesh(inner_obj) for inner_obj in under_objs]
    under_tree = _merged_tree(under_meshes)
    outer_coords, outer_polys = _bind_world_mesh(outer_obj)
    if len(outer_coords) != len(outer_obj.data.vertices):
        return False  # a modifier changes the topology: evaluated indices would not match the mesh
    skin_dist_cache: Dict[int, Any] = {}

    def _skin_hit(vert_idx: int) -> Any:
        if vert_idx not in skin_dist_cache:
            skin_dist_cache[vert_idx] = skin_tree.find_nearest(outer_coords[vert_idx], 0.05)
        return skin_dist_cache[vert_idx]

    # how far each outer vertex must move out: from its own nearest under-layer point and from
    # under-layer vertices that touch one of its faces (a denser under layer pokes through mid-face)
    need_push: Dict[int, float] = {}
    for vert_idx, vert_pos in enumerate(outer_coords):
        under_hit = under_tree.find_nearest(vert_pos, search_reach)
        skin_here, skin_under = _skin_hit(vert_idx), (skin_tree.find_nearest(under_hit[0], 0.05) if under_hit[0] is not None else (None,))
        if under_hit[0] is None or skin_here[0] is None or skin_under[0] is None:
            continue
        layer_gap = skin_here[3] - skin_under[3]  # outside the earlier layer, along the way out of the skin
        if -max_under < layer_gap < min_gap - LAYER_PUSH_TOLERANCE_M:
            need_push[vert_idx] = max(need_push.get(vert_idx, 0.0), min_gap - layer_gap)
    outer_tree = _merged_tree([(outer_coords, outer_polys)])
    for under_coords, _under_polys in under_meshes[len(skin_meshes):]:
        for under_pos in under_coords:
            face_hit = outer_tree.find_nearest(under_pos, search_reach)
            if face_hit[0] is None:
                continue
            skin_face, skin_vert = skin_tree.find_nearest(face_hit[0], 0.05), skin_tree.find_nearest(under_pos, 0.05)
            if skin_face[0] is None or skin_vert[0] is None:
                continue
            layer_gap = skin_face[3] - skin_vert[3]
            if -max_under < layer_gap < min_gap - LAYER_PUSH_TOLERANCE_M:
                for vert_idx in outer_polys[face_hit[2]]:
                    need_push[vert_idx] = max(need_push.get(vert_idx, 0.0), min_gap - layer_gap)
    world_moves: Dict[int, Any] = {}
    for vert_idx, push_len in need_push.items():
        skin_here = _skin_hit(vert_idx)
        if skin_here[0] is None:
            continue
        out_dir = outer_coords[vert_idx] - skin_here[0]
        if out_dir.length < 1e-6:
            out_dir = skin_here[1]
        world_moves[vert_idx] = out_dir.normalized() * push_len
    if world_moves:
        _move_vertices(outer_obj, world_moves)
        moved_coords, _moved_polys = _bind_world_mesh(outer_obj)
        still_close = sum(
            1 for vert_idx in world_moves
            if under_tree.find_nearest(moved_coords[vert_idx], 0.0005)[0] is not None
        )
        print(
            f"[Fitted] '{outer_obj.name}' (queue {outer_queue}, pass {pass_idx + 1}): moved {len(world_moves)} vertices "
            f"out of the layers under it (up to {max(need_push.values()) * 1000.0:.2f} mm; {still_close} still within 0.5 mm)",
            flush=True,
        )
    return bool(world_moves)
