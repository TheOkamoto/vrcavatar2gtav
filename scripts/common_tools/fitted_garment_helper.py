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


# --- Tights, leotards and bodysuits that sank into the skin -------------------------------------------------------------
# The separation above measures distances without a sign: a vertex 3 mm UNDER the skin looks 3 mm out, and a layer that is
# deeper than LAYER_MAX_UNDER_M counts as "meant to be under". A fitted garment that covers a lot of skin (the Seraphim tights:
# 192 vertices, up to 6 mm at the thighs and knees) therefore showed the skin through its holes. This pass takes those few
# vertices back out over the skin. It leaves hair and garments with too much of them under the skin alone, and every vertex moves
# a bounded distance: the depth it had, plus the clearance, plus a little for the neighbours that follow it out.
SECOND_SKIN_MIN_SHARE = 0.75
# A strap or a belt (0.07 to 0.1 m2 on the Bunny) is not worn like a second skin; tights, a leotard or a suit cover far more. This area and the
# garment's name (hair) are what keep belts and hair out: the share of sunk vertices below is only a last guard.
SECOND_SKIN_MIN_AREA_M2 = 0.15
# More than this share of the (outer-surface) vertices under the skin: too much of the garment is under it for this to be a fitting error.
SECOND_SKIN_MAX_SUNK_SHARE = 0.25
# Deeper than this is a body morph the cloth does not carry (the heel of the Seraphim feet, 26 mm), not a fitting error.
SKIN_SUNK_REACH_M = 0.012
# The population the 25% guard counts, above and below: outer vertices of the cloth within this distance of the skin (buried ones deeper than the reach included).
SKIN_SUNK_POPULATION_M = 0.03
SKIN_SUNK_CLEARANCE_M = 0.002
SKIN_SUNK_SPILL_M = 0.002
# Outside the skin by less than this counts as too close (the garment is brought to the clearance).
SKIN_SUNK_NEAR_M = 0.0019
# ...but only within this many faces of a vertex that really sank, so a garment that lies close all over is not lifted all over.
SKIN_SUNK_NEAR_RINGS = 2
# The neighbours follow in the first passes only; later passes just bring out what is still under the skin, so they settle.
SKIN_SUNK_NEAR_PASSES = 2
# A vertex counts as part of the OUTER surface of the cloth when its (world) normal agrees with the skin's: the inner sheet of a thick top or
# collar (normal pointing at the skin) is buried by design and never seen.
SKIN_SUNK_NORMAL_AGREE = 0.3
SKIN_SUNK_MAX_PASSES = 5
SKIN_SUNK_GIVE_BACK_ROUNDS = 6
# The post-condition of an affected layer (checked after the whole separation, against its initial geometry): faces smaller than this at the start are not
# judged (slivers), and a seam (twins of the initial geometry) may be open by this much at most.
SKIN_SUNK_MIN_FACE_AREA_M2 = 1e-6
SEAM_OPEN_TOLERANCE_M = 0.0003
# A vertex under the skin by less than this does not start the pass (the 0,1 mm of the Bunny suit were not worth moving a suit for).
SKIN_SUNK_MIN_DEPTH_M = 0.0005
# Seams of the cloth are two vertices on the same spot: they must leave together or the seam opens.
SEAM_ROUND_FACTOR = 1e5


def _hull_polygons(obj_item: Any) -> Set[int]:
    """Indices of the polygons of the inverted outline hull (material `vtoon_outline_hull_*`) of a mesh object."""
    import outline_hull_layer

    materials = list(obj_item.data.materials)
    hull: Set[int] = set()
    for poly_idx, poly_item in enumerate(obj_item.data.polygons):
        mat_idx = poly_item.material_index
        mat_item = materials[mat_idx] if 0 <= mat_idx < len(materials) else None
        names = [str(getattr(mat_item, "name", "") or ""), str(mat_item.get("vrc2gtav_mat_name", "") or "") if mat_item is not None else ""]
        if any(name.startswith(outline_hull_layer.OUTLINE_HULL_PREFIX) for name in names):
            hull.add(poly_idx)
    return hull


def _skin_triangles_without_hull(skin_objs: Sequence[Any]) -> List[Tuple[List[Any], List[List[int]]]]:
    """The skin meshes as (coords, polygons), WITHOUT the faces of the inverted outline hull: a hull faces inward and would call every garment sunk."""
    skin_meshes = []
    for skin_obj in skin_objs:
        coords, polys = _bind_world_mesh(skin_obj)
        hull = _hull_polygons(skin_obj)
        skin_meshes.append((coords, [vert_list for poly_idx, vert_list in enumerate(polys) if poly_idx not in hull]))
    return skin_meshes


def garment_hair_reason(garment_obj: Any) -> str:
    """
    Why the garment counts as hair or a hair accessory ('' when it does not): the full Unity material name and path the builder keeps on every material
    (`vrc2gtav_mat_name`, `vrc2gtav_mat_path`) and the name of the object itself (`proc_<source name>`), falling back to the Blender names. One hair-looking
    material is enough. `vrc2gtav_src_obj_name` is NOT used while the object has a name: it belongs to the FIRST object that used a shared material.
    """
    import re

    import unity_hair_helper

    object_name = re.sub(r"\.\d{3}$", "", str(garment_obj.name or "").strip())
    materials = [mat_item for mat_item in garment_obj.data.materials if mat_item is not None] or [None]
    for mat_item in materials:
        if mat_item is None:
            mat_name, mat_path, source_name = "", "", ""
        else:
            mat_name = str(mat_item.get("vrc2gtav_mat_name", "") or "").strip() or re.sub(r"\.\d{3}$", "", mat_item.name)
            mat_path = str(mat_item.get("vrc2gtav_mat_path", "") or "")
            source_name = str(mat_item.get("vrc2gtav_src_obj_name", "") or "")
        if unity_hair_helper.is_hair_slot(mat_name, mat_path, object_name or source_name):
            return f"object '{object_name or source_name}', material '{mat_name}', path '{mat_path}'"
    return ""


def garment_is_hair(garment_obj: Any) -> bool:
    """True when `garment_hair_reason` finds a reason: hair or a hair accessory."""
    return bool(garment_hair_reason(garment_obj))


def _skin_share(obj_item: Any, skin_tree: Any, max_gap: float = SKIN_TIGHT_MAX_GAP_M) -> Tuple[float, float]:
    """(share of the garment's surface within `max_gap` of the skin, area of that surface in square metres); the outline hull is not counted."""
    coords, polys = _bind_world_mesh(obj_item)
    hull = _hull_polygons(obj_item)
    total_area = near_area = 0.0
    for poly_idx, poly in enumerate(polys):
        if len(poly) < 3 or poly_idx in hull:
            continue
        area_val, center_point = _polygon_area_and_center(coords, poly)
        total_area += area_val
        if skin_tree.find_nearest(center_point, max_gap)[0] is not None:
            near_area += area_val
    return (near_area / total_area if total_area > 0.0 else 0.0), near_area


def _depth_under_skin(skin_tree: Any, point: Any, reach: float) -> Tuple[float, Any]:
    """
    (depth, outward normal) when `point` lies under the skin surface by at most `reach`, else (0.0, None). The side is the one of
    the nearest skin face; leaving through a back face along its normal confirms it (it only rules out edges and corners).
    """
    near_point, near_normal, _face, distance = skin_tree.find_nearest(point, reach)
    if near_point is None or distance < 1e-7 or (point - near_point).dot(near_normal) >= 0.0:
        return 0.0, None
    exit_hit = skin_tree.ray_cast(point, near_normal, distance * 1.5 + 0.002)
    if exit_hit[0] is None or exit_hit[1].dot(near_normal) <= 0.0:
        return 0.0, None
    return distance, near_normal.normalized()


def _world_normal(garment: Any, vert_idx: int) -> Any:
    """Normal of a vertex of the garment in WORLD space (inverse transpose of the object matrix), like the skin's."""
    normal_matrix = garment.matrix_world.to_3x3().inverted_safe().transposed()
    return (normal_matrix @ garment.data.vertices[vert_idx].normal).normalized()


def _outer_depth_under_skin(skin_tree: Any, garment: Any, vert_idx: int, point: Any) -> Tuple[float, Any]:
    """`_depth_under_skin` for a vertex of the outer surface of the cloth: the inner sheet of a thick garment (normal against the skin's) does not count."""
    depth, normal = _depth_under_skin(skin_tree, point, SKIN_SUNK_REACH_M)
    if normal is None or _world_normal(garment, vert_idx).dot(normal) < SKIN_SUNK_NORMAL_AGREE:
        return 0.0, None
    return depth, normal


def _polygon_normal(coords: Sequence[Any], poly: Sequence[int]) -> Any:
    first_point = coords[poly[0]]
    return (coords[poly[1]] - first_point).cross(coords[poly[2]] - first_point)


def _limit_flipped_faces(coords: Sequence[Any], polys: Sequence[Sequence[int]], faces_of: Dict[int, List[int]], moves: Dict[int, Any]) -> int:
    """Halves (up to 3 times, then drops) the moves of the vertices of any face the moves would turn inside out or collapse. Returns how many were cut."""
    cut = 0
    for _attempt in range(4):
        flipped = set()
        for face_idx in {face for vert_idx in moves for face in faces_of.get(vert_idx, ())}:
            poly = polys[face_idx]
            if len(poly) < 3:
                continue
            before = _polygon_normal(coords, poly)
            moved_pts = {vert_idx: coords[vert_idx] + moves[vert_idx] if vert_idx in moves else coords[vert_idx] for vert_idx in poly}
            after = (moved_pts[poly[1]] - moved_pts[poly[0]]).cross(moved_pts[poly[2]] - moved_pts[poly[0]])
            if before.length > 1e-12 and after.dot(before) < 0.05 * before.length_squared:
                flipped.update(vert_idx for vert_idx in poly if vert_idx in moves)
        if not flipped:
            return cut
        for vert_idx in flipped:
            cut += 1
            moves[vert_idx] = moves[vert_idx] * 0.5 if _attempt < 3 else moves[vert_idx] * 0.0
    return cut


def _seam_groups(coords: Sequence[Any], vertices: Optional[Iterable[int]] = None) -> Dict[int, List[int]]:
    """vertex -> all the vertices on the same spot (the sides of a UV seam), for the vertices that have a twin; taken from the INITIAL geometry, and
    only among `vertices` when given (the cloth: an outline hull vertex that sits on the cloth where its width is 0 is not a twin)."""
    by_spot: Dict[Tuple[int, int, int], List[int]] = {}
    for vert_idx in (range(len(coords)) if vertices is None else vertices):
        point = coords[vert_idx]
        by_spot.setdefault((round(point.x * SEAM_ROUND_FACTOR), round(point.y * SEAM_ROUND_FACTOR), round(point.z * SEAM_ROUND_FACTOR)), []).append(vert_idx)
    return {vert_idx: members for members in by_spot.values() if len(members) > 1 for vert_idx in members}


def _share_seam_moves(seam_groups: Dict[int, List[int]], moves: Dict[int, Any]) -> None:
    """The vertices of a seam take the same move, the shortest; a twin that is not moving holds the others in place, so the seam stays shut."""
    for members in {tuple(group) for group in seam_groups.values()}:
        shortest = min((moves.get(vert_idx) for vert_idx in members), key=lambda vec: -1.0 if vec is None else vec.length)
        for vert_idx in members:
            if shortest is not None and shortest.length > 1e-9:
                moves[vert_idx] = shortest
            else:
                moves.pop(vert_idx, None)


def _invalid_faces(origin: Sequence[Any], coords: Sequence[Any], polys: Sequence[Sequence[int]], moved: Set[int], min_area: float = 0.0) -> List[int]:
    """Polygons (with a moved vertex) turned over, or reduced to under a tenth of their area, against the initial geometry; only faces of at least `min_area` at the start."""
    invalid: List[int] = []
    for poly_idx, poly in enumerate(polys):
        if len(poly) < 3 or not any(vert_idx in moved for vert_idx in poly):
            continue
        before_normal, after_normal = _polygon_normal(origin, poly), _polygon_normal(coords, poly)
        if before_normal.length < 1e-12 or 0.5 * before_normal.length < min_area:
            continue
        if after_normal.dot(before_normal) < 0.0 or after_normal.length < 0.1 * before_normal.length:
            invalid.append(poly_idx)
    return invalid


def _give_back_plan(total: Dict[int, Any], seam_groups: Dict[int, List[int]], vertices: Iterable[int], factor: float) -> Dict[int, Any]:
    """
    What to take back of `factor` of the new pass's moves for these vertices and the twins of their seams (only the part the pass moved: the layer
    separation keeps its own); `total` is updated. The sides of a seam come back to the SAME point: the shortest of their pass moves, less `factor` of it.
    """
    groups: Set[Tuple[int, ...]] = set()
    for vert_idx in vertices:
        groups.add(tuple(seam_groups.get(vert_idx, (vert_idx,))))
    offsets: Dict[int, Any] = {}
    kept: Dict[int, Any] = {}
    for members in groups:
        if not any(vert_idx in total for vert_idx in members):
            continue
        zero = 0.0 * next(iter(total.values()))
        shortest = min((total.get(vert_idx, zero) for vert_idx in members), key=lambda vec: vec.length)
        target = shortest * (1.0 - factor) if factor < 1.0 else zero
        for vert_idx in members:
            offsets[vert_idx] = target - total.get(vert_idx, zero)
            kept[vert_idx] = target
    offsets = {vert_idx: vec for vert_idx, vec in offsets.items() if vec.length > 1e-9}
    for vert_idx in offsets:
        if kept[vert_idx].length > 1e-9:
            total[vert_idx] = kept[vert_idx]
        else:
            total.pop(vert_idx, None)
    return offsets


def bring_sunk_garments_out(
    skin_objs: Sequence[Any],
    garments: Sequence[Any],
    is_hair: Optional[Callable[[Any], bool]] = None,
) -> Dict[str, Dict[str, Any]]:
    """
    For every garment that is worn like a second skin (a lot of skin covered, not hair, no outline hull), take the vertices that sank under the skin
    back out over it (SKIN_SUNK_CLEARANCE_M), along the skin's normal, at most SKIN_SUNK_REACH_M deep. The whole pass is PLANNED on copies of the
    coordinates first, faces and seams checked, and applied only when clean: a garment that does not come out clean is left exactly as it was. Returns the
    state of each garment it moved; `finish_sunk_garments` checks and reports it once the layer separation has also run.
    """
    skin_meshes = _skin_triangles_without_hull(skin_objs)
    skin_tree = _merged_tree(skin_meshes)
    states: Dict[str, Dict[str, Any]] = {}
    if skin_tree is None:
        return states
    for garment in garments:
        share, area = _skin_share(garment, skin_tree)
        if share < SECOND_SKIN_MIN_SHARE or area < SECOND_SKIN_MIN_AREA_M2:
            continue
        if is_hair is not None and is_hair(garment):
            print(f"[Fitted] '{garment.name}' covers the skin like tights would but is hair ({garment_hair_reason(garment) or 'by the predicate given'}): left as it is", flush=True)
            continue
        coords0, polys_all = _bind_world_mesh(garment)
        if not polys_all or len(coords0) != len(garment.data.vertices):
            continue
        hull = _hull_polygons(garment)
        if hull:
            print(f"[Fitted] CS-27 skipped for '{garment.name}': outline hull", flush=True)  # a hull cannot be followed with certainty: the garment keeps the old behaviour
            continue
        polys = polys_all
        body_verts = sorted({vert_idx for poly in polys for vert_idx in poly})
        depth0: Dict[int, float] = {}
        outer_set: Set[int] = set()
        beyond_set: Set[int] = set()
        population = 0
        for vert_idx in body_verts:
            near_point, near_normal, _face, _distance = skin_tree.find_nearest(coords0[vert_idx], SKIN_SUNK_POPULATION_M)
            if near_point is None or _world_normal(garment, vert_idx).dot(near_normal) < SKIN_SUNK_NORMAL_AGREE:
                continue
            population += 1  # outer surface of the cloth within 30 mm of the skin: what the share below is measured on, the same set above and below
            depth, normal = _outer_depth_under_skin(skin_tree, garment, vert_idx, coords0[vert_idx])
            if normal is not None:
                depth0[vert_idx] = depth
            else:
                far_depth, far_normal = _depth_under_skin(skin_tree, coords0[vert_idx], SKIN_SUNK_POPULATION_M)
                if far_normal is not None and far_depth > SKIN_SUNK_REACH_M and _world_normal(garment, vert_idx).dot(far_normal) >= SKIN_SUNK_NORMAL_AGREE:
                    beyond_set.add(vert_idx)  # a body morph the cloth does not carry: not moved, but counted as buried
            if vert_idx in depth0 or _distance <= SKIN_SUNK_REACH_M:
                outer_set.add(vert_idx)
        if not depth0:
            continue
        deep = [depth for depth in depth0.values() if depth >= SKIN_SUNK_MIN_DEPTH_M]
        if not deep:
            print(f"[Fitted] '{garment.name}': {len(depth0)} vertices under the skin by at most {max(depth0.values()) * 1000.0:.2f} mm are not worth moving it "
                  f"(less than {SKIN_SUNK_MIN_DEPTH_M * 1000.0:.1f} mm): left as it is", flush=True)
            continue
        if len(depth0) + len(beyond_set) > SECOND_SKIN_MAX_SUNK_SHARE * max(population, 1):
            print(f"[Fitted] '{garment.name}' is left as it is: too much of it is under the skin ({len(depth0) + len(beyond_set)} of {population} outer vertices)", flush=True)
            continue
        faces_of: Dict[int, List[int]] = {}
        for face_idx, poly in enumerate(polys):
            for vert_idx in poly:
                faces_of.setdefault(vert_idx, []).append(face_idx)
        near_rings = set(depth0)
        for _ring in range(SKIN_SUNK_NEAR_RINGS):
            near_rings |= {other for vert_idx in near_rings for face_idx in faces_of.get(vert_idx, ()) for other in polys[face_idx]}
        origin = list(coords0)
        seam_groups = _seam_groups(origin, body_verts)
        coords = list(coords0)  # the plan is made on this copy; the mesh is not touched until it is clean
        total: Dict[int, Any] = {}
        passes_used, last_moved, at_limit, cuts = 0, 0, set(), 0
        for pass_idx in range(SKIN_SUNK_MAX_PASSES):
            moves: Dict[int, Any] = {}
            for vert_idx in body_verts:
                depth, normal = _outer_depth_under_skin(skin_tree, garment, vert_idx, coords[vert_idx])
                if normal is None:
                    if vert_idx not in near_rings or pass_idx >= SKIN_SUNK_NEAR_PASSES:
                        continue
                    # a vertex just outside the skin follows its sunk neighbours out: the skin faces are larger than the cloth faces, and between
                    # a pushed and an unpushed vertex the skin shows through in slivers a fraction of a millimetre thick
                    near_point, near_normal, _face, distance = skin_tree.find_nearest(coords[vert_idx], SKIN_SUNK_NEAR_M)
                    if near_point is None or (coords[vert_idx] - near_point).dot(near_normal) < 0.0:
                        continue
                    if _world_normal(garment, vert_idx).dot(near_normal) < SKIN_SUNK_NORMAL_AGREE:
                        continue
                    depth, normal = -distance, near_normal.normalized()
                budget = depth0.get(vert_idx, 0.0) + SKIN_SUNK_CLEARANCE_M + SKIN_SUNK_SPILL_M
                want = normal * (depth + SKIN_SUNK_CLEARANCE_M)
                room = budget - (coords[vert_idx] - origin[vert_idx]).length
                if room <= 1e-6:
                    at_limit.add(vert_idx)
                    continue
                if want.length > 1e-6:
                    moves[vert_idx] = want if want.length <= room else want.normalized() * room
            if not moves:
                break
            _share_seam_moves(seam_groups, moves)
            cuts += _limit_flipped_faces(coords, polys, faces_of, moves)
            _share_seam_moves(seam_groups, moves)
            moves = {vert_idx: vec for vert_idx, vec in moves.items() if vec.length > 1e-7}
            if not moves:
                break
            passes_used, last_moved = pass_idx + 1, len(moves)
            for vert_idx, vec in moves.items():
                coords[vert_idx] = coords[vert_idx] + vec
                total[vert_idx] = total.get(vert_idx, 0.0 * vec) + vec
        if not total:
            continue
        # the plan is checked against the initial geometry: faces turned over or collapsed give back part of the move, then all of it; if it is still not clean the garment stays as it was
        invalid: List[int] = []
        for round_idx in range(SKIN_SUNK_GIVE_BACK_ROUNDS + 1):
            invalid = _invalid_faces(origin, coords, polys, set(total))
            if not invalid or round_idx == SKIN_SUNK_GIVE_BACK_ROUNDS:
                break
            for vert_idx, vec in _give_back_plan(total, seam_groups, {vert_idx for poly_idx in invalid for vert_idx in polys[poly_idx]},
                                                  0.5 if round_idx < 2 else 1.0).items():
                coords[vert_idx] = coords[vert_idx] + vec
        if invalid or not total:
            print(f"[Fitted] CS-27 skipped for '{garment.name}': result not clean ({len(invalid)} faces, {len(depth0)} vertices were under the skin)", flush=True)
            continue
        _move_vertices(garment, total)  # the plan was clean: now it is applied
        states[garment.name] = {
            "garment": garment, "skin_tree": skin_tree, "polys": polys, "body_verts": body_verts, "outer_set": outer_set,
            "origin": origin, "seam_groups": seam_groups, "depth0": depth0, "beyond_set": beyond_set, "total": total, "pass_verts": set(total), "passes": passes_used,
            "cuts": cuts, "at_limit": len(at_limit), "still_moving": passes_used == SKIN_SUNK_MAX_PASSES and bool(last_moved),
        }
    return states


def _under_layer_count(garment: Any, under_garments: Sequence[Any], coords: Sequence[Any], body_verts: Sequence[int]) -> Tuple[Optional[int], int]:
    """
    (vertices of the garment under the surface of a garment drawn below it (queue order, up to 3 mm), number of layers compared); the count is None
    when there is no layer below to compare with ("not evaluated", which is not the same as 0).
    """
    trees = []
    for under in under_garments:
        under_coords, under_polys = _bind_world_mesh(under)
        hull = _hull_polygons(under)
        tree = _merged_tree([(under_coords, [poly for idx, poly in enumerate(under_polys) if idx not in hull])])
        if tree is not None:
            trees.append(tree)
    if not trees:
        return None, 0
    return sum(1 for vert_idx in body_verts if any(_depth_under_skin(tree, coords[vert_idx], 0.003)[1] is not None for tree in trees)), len(trees)


def _snapshot(garment: Any) -> Dict[str, Any]:
    """Everything needed to put a garment back exactly as it was: vertex positions, shape key positions, and the initial world coordinates."""
    mesh = garment.data
    shape_keys = getattr(mesh, "shape_keys", None)
    world, _polys = _bind_world_mesh(garment)
    return {
        "garment": garment, "world": world, "local": [vert.co.copy() for vert in mesh.vertices],
        "keys": [[key_point.co.copy() for key_point in key_block.data] for key_block in (shape_keys.key_blocks if shape_keys else ())],
    }


def _restore(snapshot: Dict[str, Any]) -> None:
    garment = snapshot["garment"]
    mesh = garment.data
    for vert, saved_point in zip(mesh.vertices, snapshot["local"]):
        vert.co = saved_point.copy()
    shape_keys = getattr(mesh, "shape_keys", None)
    for key_block, saved in zip((shape_keys.key_blocks if shape_keys else ()), snapshot["keys"]):
        for key_point, saved_point in zip(key_block.data, saved):
            key_point.co = saved_point.copy()
    mesh.update()


def _layer_violation(snapshot: Dict[str, Any], scope: Optional[Set[int]] = None) -> str:
    """
    The post-condition of a layer, checked after the whole separation against its INITIAL geometry: no face turned over or collapsed (faces of at least
    SKIN_SUNK_MIN_FACE_AREA_M2 at the start) and no seam (twins of the initial geometry) open by more than SEAM_OPEN_TOLERANCE_M. '' when it holds.
    `scope`: for a garment the pass moved, only the faces and seams that touch a vertex the pass moved are judged (what the layer separation alone always did to the
    rest of the garment is not this change's doing, and going back to the initial coordinates would also throw away its separation); None judges everything.
    """
    garment, origin = snapshot["garment"], snapshot["world"]
    coords, polys_all = _bind_world_mesh(garment)
    hull = _hull_polygons(garment)
    polys = [poly for poly_idx, poly in enumerate(polys_all) if poly_idx not in hull]
    moved = {vert_idx for vert_idx in range(len(coords)) if (coords[vert_idx] - origin[vert_idx]).length > 1e-7}
    if scope is not None:
        moved &= scope
    if not moved:
        return ""
    invalid = _invalid_faces(origin, coords, polys, moved, SKIN_SUNK_MIN_FACE_AREA_M2)
    if invalid:
        smallest = min(0.5 * _polygon_normal(origin, polys[poly_idx]).length for poly_idx in invalid)
        print(f"[Fitted] CS-27 check of '{garment.name}': {len(invalid)} face(s) turned over or collapsed (smallest {smallest * 1e6:.1f} mm2 at the start)", flush=True)
        return "inverted faces"
    body_verts = sorted({vert_idx for poly in polys for vert_idx in poly})
    for members in _seam_groups(origin, body_verts).values():
        if scope is not None and not any(vert_idx in scope for vert_idx in members):
            continue
        if max((coords[vert_idx] - coords[members[0]]).length for vert_idx in members) > SEAM_OPEN_TOLERANCE_M:
            return "opened seam"
    return ""


def finish_sunk_garments(states: Dict[str, Dict[str, Any]], under_layers: Optional[Dict[str, Sequence[Any]]] = None,
                         initial: Optional[Dict[str, Dict[str, Any]]] = None, affected: Optional[Iterable[str]] = None) -> Dict[str, Dict[str, float]]:
    """
    After the layer separation, in TWO stages so that the result does not depend on the order of the objects.
    Stage 1, for every affected layer (the garments the pass moved and every layer drawn over one of them): a face of the pass that turned over or collapsed gives
    back part of the pass's move (never the layer separation's); then the POST-CONDITION is checked against the INITIAL geometry stored before everything
    (`initial`): no face turned over or collapsed, no seam open by more than SEAM_OPEN_TOLERANCE_M. A layer that violates it goes back WHOLE to its initial
    coordinates ("CS-27 undone for X"), losing the correction and the layer separation of that layer; so every affected layer is either processed and valid or
    exactly as it was. Stage 2, when all of that is settled: the reports (still under the skin, deeper than the reach, under the layer below).
    """
    initial = initial or {name: {"garment": state["garment"], "world": state["origin"], "local": [], "keys": []} for name, state in states.items()}
    affected_names = sorted(set(affected) if affected is not None else set(states))
    undone: Dict[str, str] = {}
    pass_info: Dict[str, Dict[str, Any]] = {}
    for name in affected_names:  # stage 1
        snapshot = initial[name]
        garment = snapshot["garment"]
        state = states.get(name)
        given_back: Set[int] = set()
        mine: List[int] = []
        others: List[int] = []
        if state is not None:
            origin, polys, total, body_verts, seam_groups = state["origin"], state["polys"], state["total"], state["body_verts"], state["seam_groups"]
            for round_idx in range(SKIN_SUNK_GIVE_BACK_ROUNDS + 1):
                final_coords, _same_polys = _bind_world_mesh(garment)
                moved_now = {vert_idx for vert_idx in body_verts if (final_coords[vert_idx] - origin[vert_idx]).length > 1e-7}
                invalid = _invalid_faces(origin, final_coords, polys, moved_now)
                pass_verts = state["pass_verts"]
                mine_set = {poly_idx for poly_idx in invalid if any(vert_idx in pass_verts for vert_idx in polys[poly_idx])}
                mine = sorted(mine_set)
                others = [poly_idx for poly_idx in invalid if poly_idx not in mine_set]
                if not mine or not total or round_idx == SKIN_SUNK_GIVE_BACK_ROUNDS:
                    break
                offsets = _give_back_plan(total, seam_groups, {vert_idx for poly_idx in mine for vert_idx in polys[poly_idx]}, 0.5 if round_idx < 2 else 1.0)
                if not offsets:
                    break  # no local give-back is possible: the post-condition below decides, and undoes the layer if the faces are still invalid
                _move_vertices(garment, offsets)
                given_back.update(offsets)
        reason = _layer_violation(snapshot, state["pass_verts"] if state is not None else None) if snapshot.get("local") else ""  # without a stored initial geometry there is nothing to judge or to go back to
        if reason:
            _restore(snapshot)
            undone[name] = reason
            print(f"[Fitted] CS-27 undone for '{name}' ({reason}): the layer is back to its initial coordinates", flush=True)
        pass_info[name] = {"mine": mine, "others": others, "given_back": given_back}
    report: Dict[str, Dict[str, float]] = {}
    for name, state in states.items():  # stage 2
        garment, origin, total = state["garment"], state["origin"], state["total"]
        depth0, skin_tree, body_verts = state["depth0"], state["skin_tree"], state["body_verts"]
        outer_set, beyond_set, pass_verts = state["outer_set"], state["beyond_set"], state["pass_verts"]
        info = pass_info.get(name, {"mine": [], "others": [], "given_back": set()})
        if name in undone:
            report[name] = {"sunk": float(len(depth0)), "undone": 1.0, "turned": 0.0, "other_invalid": 0.0, "gave_back": 0.0, "moved": 0.0, "peak": 0.0, "passes": float(state["passes"]),
                            "at_limit": float(state["at_limit"]), "flips_cut": float(state["cuts"]), "still_under": float(len(outer_set)), "beyond": float(len(beyond_set)),
                            "beyond_total": float(len(beyond_set)), "lost_agreement": 0.0, "below_layer": -1.0, "layers_compared": 0.0, "still_moving": 0.0}
            continue
        final_coords, _same_polys = _bind_world_mesh(garment)
        still_under = lost_agreement = 0
        for vert_idx in outer_set:  # by the INITIAL outer set: a vertex whose normal changed is still counted, and counted apart as lost
            depth, normal = _depth_under_skin(skin_tree, final_coords[vert_idx], SKIN_SUNK_REACH_M)
            if normal is not None:
                still_under += 1
                if _world_normal(garment, vert_idx).dot(normal) < SKIN_SUNK_NORMAL_AGREE:
                    lost_agreement += 1
        beyond = 0
        for vert_idx in beyond_set:  # the real final depth against the reach, from its own initial set
            depth, normal = _depth_under_skin(skin_tree, final_coords[vert_idx], SKIN_SUNK_POPULATION_M)
            if normal is not None and depth > SKIN_SUNK_REACH_M:
                beyond += 1
        peak = max(((final_coords[vert_idx] - origin[vert_idx]).length for vert_idx in body_verts), default=0.0)
        moved_final = sum(1 for vert_idx in body_verts if (final_coords[vert_idx] - origin[vert_idx]).length > 1e-7)
        below, compared = _under_layer_count(garment, (under_layers or {}).get(name, ()), final_coords, body_verts)
        report[name] = {
            "sunk": float(len(depth0)), "moved": float(moved_final), "peak": peak, "passes": float(state["passes"]), "at_limit": float(state["at_limit"]),
            "flips_cut": float(state["cuts"]), "turned": float(len(info["mine"])), "other_invalid": float(len(info["others"])), "gave_back": float(len(info["given_back"])),
            "still_under": float(still_under), "beyond": float(beyond), "beyond_total": float(len(beyond_set)), "lost_agreement": float(lost_agreement),
            "below_layer": -1.0 if below is None else float(below), "layers_compared": float(compared), "undone": 0.0, "still_moving": 1.0 if state["still_moving"] else 0.0,
        }
        layer_text = "under the layer below: not evaluated (no layer below)" if below is None else f"under the layer below {below} (compared with {compared} layer(s))"
        print(
            f"[Fitted] '{name}' had {len(depth0)} vertices under the skin (up to {max(depth0.values()) * 1000.0:.1f} mm): {len(pass_verts)} moved by this pass "
            f"(at most {max((vec.length for vec in total.values()), default=0.0) * 1000.0:.1f} mm, {state['passes']} pass(es), {state['at_limit']} stopped at their limit, "
            f"{state['cuts']} moves cut to keep faces from turning over); after the layer separation the garment moved by at most {peak * 1000.0:.1f} mm in all: "
            f"still under the skin {still_under} of the initial outer vertices ({lost_agreement} whose normal no longer agrees; {beyond} of the {len(beyond_set)} initially "
            f"deeper than {SKIN_SUNK_REACH_M * 1000.0:.0f} mm still are), {layer_text}, faces of the pass turned over or collapsed {len(info['mine'])} "
            f"(of the layer separation, left alone: {len(info['others'])}), {len(info['given_back'])} vertices given back"
            + (" (the last pass still moved something)" if state["still_moving"] else ""),
            flush=True,
        )
    for name in undone:
        report.setdefault(name + " (undone)", {"undone": 1.0})
    return report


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
    is_hair: Optional[Callable[[Any], bool]] = None,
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
    skin_objs = [obj_item for obj_item in mesh_objects if is_skin_mesh(obj_item)]
    skin_meshes = _skin_triangles_without_hull(skin_objs)  # the inverted hull of the skin would be taken for skin: identical without that option
    skin_tree = _merged_tree(skin_meshes)
    if skin_tree is None:
        return tight_names
    # what every garment was before anything touched it: the pass and the layer separation are judged against it, and an affected layer that fails goes back to it
    initial = {obj_item.name: _snapshot(obj_item) for obj_item in mesh_objects if obj_item.name in tight_names and obj_item.data.vertices}
    # first the vertices of tights and suits that sank under the skin (the unsigned gaps below cannot see them)
    sunk_states = bring_sunk_garments_out(skin_objs, [obj_item for obj_item in mesh_objects if obj_item.name in tight_names], is_hair)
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
    under_layer_map = {obj_item.name: under_layers[idx] for idx, obj_item in enumerate(garments)}
    for pass_idx in range(LAYER_MAX_PASSES):
        moved_any = False
        for garm_idx, outer_obj in enumerate(garments):
            moved_any = _separate_from_under_layers(
                skin_meshes, skin_tree, outer_obj, under_layers[garm_idx], layer_queue(outer_obj),
                min_gap, max_under, search_reach, pass_idx,
            ) or moved_any
        if not moved_any:
            break
    if sunk_states:  # the garments the pass moved and every layer drawn over one of them must end valid, or exactly as they were
        affected = set(sunk_states) | {obj_item.name for obj_item in garments if any(under.name in sunk_states for under in under_layer_map.get(obj_item.name, ()))}
        finish_sunk_garments(sunk_states, under_layer_map, initial, [name for name in affected if name in initial])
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
    if under_tree is None or not outer_polys:
        return False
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
    if outer_tree is None:
        return False  # a garment without polygons has nothing to separate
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
