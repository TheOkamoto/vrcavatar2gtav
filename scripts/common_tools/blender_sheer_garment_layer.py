"""
Sheer garments (lilToon transparent fabric that is only a soft veil, e.g. a see-through school shirt).

A per-triangle ped_alpha split of such a garment shows its triangles in game: the forward-lit triangles next to the
deferred toon-lit ones and their hard staircase edge. When no part of the garment is really clear (almost every
translucent triangle keeps at least SHEER_ALPHA_FLOOR alpha), the whole garment stays in the opaque pass instead and
what shows through it is baked into its atlas texels (`bake_see_through`): each translucent texel looks straight under
the fabric, takes the colour of the surface there (skin, a tie, a harness) and mixes it in by (1 - alpha), the blend
Unity does on screen. Garments with clear parts (lace windows, fishnet, glass) keep the split.

Sheer garments that lie on top of each other (a bunny suit over mesh tights) are baked from the lowest Unity render queue up:
the layer under another sheer layer is baked first, and the layer above then sees it (its net, already mixed over the skin) instead of
looking straight through to the skin.
"""
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

# A translucent triangle under this alpha is a clear (see-through) part, not a veil.
SHEER_ALPHA_FLOOR = 0.35
# At most this share of the translucent triangles may be clear for the garment to count as a soft veil.
SHEER_MAX_CLEAR_SHARE = 0.02
# Triangles at or above this alpha are opaque already.
SHEER_OPAQUE_ALPHA = 0.995
# The Unity render queue of a sheer slot that has none (Transparent).
SHEER_DEFAULT_QUEUE = 3000


def find_soft_sheer_slots(
    mesh_obj: Any,
    atlas_image: Any,
    garment_slots: Sequence[int],
    alpha_grid: Any = None,
) -> Set[int]:
    """Garment material slots (atlas UVs already packed) whose translucent triangles are all a soft veil."""
    import blender_hair_helper

    slot_set = {int(slot_idx) for slot_idx in garment_slots}
    mesh_data = getattr(mesh_obj, "data", None)
    if (
        not slot_set
        or mesh_data is None
        or (atlas_image is None and alpha_grid is None)
        or not getattr(mesh_data, "uv_layers", None)
    ):
        return set()
    if alpha_grid is not None:
        img_height, img_width = int(alpha_grid.shape[0]), int(alpha_grid.shape[1])
    else:
        alpha_grid, img_width, img_height = blender_hair_helper.extract_atlas_alpha_grid(atlas_image)
    if alpha_grid is None or img_width <= 0 or img_height <= 0:
        return set()
    uv_data = mesh_data.uv_layers[0].data

    translucent_counts: Dict[int, int] = {}
    clear_counts: Dict[int, int] = {}
    for poly_item in mesh_data.polygons:
        slot_idx = int(poly_item.material_index)
        if slot_idx not in slot_set:
            continue
        poly_uvs = [(float(uv_data[loop_idx].uv.x), float(uv_data[loop_idx].uv.y)) for loop_idx in poly_item.loop_indices]
        poly_min_alpha = blender_hair_helper.sample_uv_min_alpha(poly_uvs, alpha_grid, img_width, img_height)
        if poly_min_alpha >= SHEER_OPAQUE_ALPHA:
            continue
        translucent_counts[slot_idx] = translucent_counts.get(slot_idx, 0) + 1
        if poly_min_alpha < SHEER_ALPHA_FLOOR:
            clear_counts[slot_idx] = clear_counts.get(slot_idx, 0) + 1
    return {
        slot_idx
        for slot_idx, poly_total in translucent_counts.items()
        if clear_counts.get(slot_idx, 0) <= SHEER_MAX_CLEAR_SHARE * poly_total
    }


# Texels at or above this alpha are drawn as they are (3% see-through does not show).
SEE_THROUGH_MAX_ALPHA = 0.97
# How far under the fabric (metres) to look for the surface that shows through it.
SEE_THROUGH_DEPTH_M = 0.12
# The ray starts this far under the fabric so it does not hit the garment itself.
SEE_THROUGH_START_M = 0.0002
# Probe depths (metres) logged per slot, so a loose garment is easy to tell from a fitted one in the build log.
SEE_THROUGH_PROBE_DEPTHS_M = (0.04, 0.08, 0.12, 0.2, 0.3)
# A garment is baked only when this share of its translucent texels lies on something (a fitted veil). Loose sheer
# cloth (a cape, a floating sleeve) has the background behind it, which no bake can show, so it keeps the split.
SEE_THROUGH_MIN_COVER = 0.85


def _srgb_to_linear(srgb_arr: Any) -> Any:
    import numpy as numpy_mod

    return numpy_mod.where(srgb_arr <= 0.04045, srgb_arr / 12.92, ((srgb_arr + 0.055) / 1.055) ** 2.4)


def _linear_to_srgb(lin_arr: Any) -> Any:
    import numpy as numpy_mod

    lin_arr = numpy_mod.clip(lin_arr, 0.0, 1.0)
    return numpy_mod.where(lin_arr <= 0.0031308, lin_arr * 12.92, 1.055 * lin_arr ** (1.0 / 2.4) - 0.055)


def bake_see_through(
    mesh_obj: Any, atlas_image: Any, sheer_slots: Sequence[int], slot_queues: Optional[Dict[int, int]] = None
) -> Tuple[int, Set[int]]:
    """Bake every sheer slot (see `_bake_group`), the ones with the lower render queue first so that a sheer layer sees the baked layer under it.

    `slot_queues` maps a slot to the Unity render queue of its material. Without it (or with one queue) all slots are one group, as before.
    A slot that could not be baked stays out of the surfaces the layers above look at, as before.
    """
    slots = sorted({int(slot_idx) for slot_idx in sheer_slots})
    queues = slot_queues or {}

    def queue_of(slot_idx: int) -> int:  # a slot without a render queue (or with None) is Transparent, 3000, as the atlas builder says
        value = queues.get(slot_idx)
        return SHEER_DEFAULT_QUEUE if value is None else int(value)

    total_texels = 0
    baked_slots: Set[int] = set()
    shared: Dict[str, Any] = {}  # what the groups share: the texels that were baked with nothing under them (see `_bake_group`)
    for queue_value in sorted({queue_of(slot_idx) for slot_idx in slots}):
        group = [slot_idx for slot_idx in slots if queue_of(slot_idx) == queue_value]
        texels, group_baked = _bake_group(mesh_obj, atlas_image, group, set(slots) - baked_slots, shared)
        total_texels += texels
        baked_slots |= group_baked
    return total_texels, baked_slots


def _bake_group(
    mesh_obj: Any, atlas_image: Any, sheer_slots: Sequence[int], unbaked_sheer_slots: Set[int], shared: Optional[Dict[str, Any]] = None
) -> Tuple[int, Set[int]]:
    """Mix what lies under each translucent texel of the sheer slots into its colour and make it opaque.

    `unbaked_sheer_slots` are the sheer slots (these ones and the others) that no bake made opaque yet: their triangles are neither a surface
    that shows through nor something to look at; the baked ones are surfaces like any other.

    Needs the atlas UVs packed and runs before the double-sided back faces are added. Returns the texels changed and
    the slots baked (at least SEE_THROUGH_MIN_COVER of their translucent texels lie on something within
    SEE_THROUGH_DEPTH_M); other slots are left untouched. The caller saves the atlas image. A baked texel gets
    alpha 1, so a second run over the same atlas changes nothing.
    """
    import numpy as numpy_mod
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    from mathutils.geometry import barycentric_transform

    slot_set = {int(slot_idx) for slot_idx in sheer_slots}
    mesh_data = getattr(mesh_obj, "data", None)
    if not slot_set or mesh_data is None or atlas_image is None or not getattr(mesh_data, "uv_layers", None):
        return 0, set()
    img_width, img_height = int(atlas_image.size[0]), int(atlas_image.size[1])
    if img_width <= 0 or img_height <= 0:
        return 0, set()
    pixel_arr = numpy_mod.empty(img_width * img_height * 4, dtype=numpy_mod.float32)
    atlas_image.pixels.foreach_get(pixel_arr)
    pixel_arr = pixel_arr.reshape((img_height, img_width, 4))
    if shared is None:
        shared = {}
    invalid_texels = shared.setdefault("invalid", numpy_mod.zeros((img_height, img_width), dtype=bool))

    mesh_data.calc_loop_triangles()
    world_mtx = mesh_obj.matrix_world
    normal_mtx = world_mtx.to_3x3().inverted_safe().transposed()
    world_cos = [world_mtx @ vert_item.co for vert_item in mesh_data.vertices]
    uv_data = mesh_data.uv_layers[0].data
    sheer_tris: List[Any] = []
    under_tris: List[Any] = []
    for tri_item in mesh_data.loop_triangles:
        slot_num = int(tri_item.material_index)
        if slot_num in slot_set:
            sheer_tris.append(tri_item)
        elif slot_num not in unbaked_sheer_slots:
            under_tris.append(tri_item)
    if not sheer_tris or not under_tris:
        return 0, set()
    under_bvh = BVHTree.FromPolygons(world_cos, [tuple(tri_item.vertices) for tri_item in under_tris])
    under_tri_cos = [tuple(world_cos[vert_idx] for vert_idx in tri_item.vertices) for tri_item in under_tris]
    under_tri_uvs = [
        tuple(Vector((uv_data[loop_idx].uv.x, uv_data[loop_idx].uv.y, 0.0)) for loop_idx in tri_item.loops)
        for tri_item in under_tris
    ]
    ray_max_depth = max(SEE_THROUGH_PROBE_DEPTHS_M[-1], SEE_THROUGH_DEPTH_M)

    done_mask = numpy_mod.zeros((img_height, img_width), dtype=bool)
    texel_rows: List[int] = []
    texel_cols: List[int] = []
    texel_slots: List[int] = []
    hit_dists: List[float] = []
    under_colours: List[Any] = []
    for tri_item in sheer_tris:
        # triangle corners in pixel space, pixel (col, row) centre at UV ((col + 0.5) / width, (row + 0.5) / height)
        corner_px = numpy_mod.array(
            [[uv_data[loop_idx].uv.x * img_width - 0.5, uv_data[loop_idx].uv.y * img_height - 0.5] for loop_idx in tri_item.loops]
        )
        col_low, row_low = numpy_mod.maximum(numpy_mod.floor(corner_px.min(axis=0)).astype(int), 0)
        col_high = min(int(numpy_mod.ceil(corner_px[:, 0].max())), img_width - 1)
        row_high = min(int(numpy_mod.ceil(corner_px[:, 1].max())), img_height - 1)
        if col_high < col_low or row_high < row_low:
            continue
        edge_one = corner_px[1] - corner_px[0]
        edge_two = corner_px[2] - corner_px[0]
        tri_area = edge_one[0] * edge_two[1] - edge_two[0] * edge_one[1]
        if abs(tri_area) < 1e-9:
            continue
        grid_cols, grid_rows = numpy_mod.meshgrid(numpy_mod.arange(col_low, col_high + 1), numpy_mod.arange(row_low, row_high + 1))
        rel_x = grid_cols - corner_px[0, 0]
        rel_y = grid_rows - corner_px[0, 1]
        weight_one = (rel_x * edge_two[1] - edge_two[0] * rel_y) / tri_area
        weight_two = (edge_one[0] * rel_y - rel_x * edge_one[1]) / tri_area
        weight_zero = 1.0 - weight_one - weight_two
        inside_mask = (weight_zero >= -1e-4) & (weight_one >= -1e-4) & (weight_two >= -1e-4)
        pick_mask = inside_mask & ~done_mask[grid_rows, grid_cols] & (pixel_arr[grid_rows, grid_cols, 3] < SEE_THROUGH_MAX_ALPHA)
        if not pick_mask.any():
            continue
        corner_cos = [world_cos[vert_idx] for vert_idx in tri_item.vertices]
        down_dir = -(normal_mtx @ tri_item.normal).normalized()
        ray_offset = down_dir * SEE_THROUGH_START_M
        slot_num = int(tri_item.material_index)
        for pick_row, pick_col, wgt_zero, wgt_one, wgt_two in zip(
            grid_rows[pick_mask], grid_cols[pick_mask], weight_zero[pick_mask], weight_one[pick_mask], weight_two[pick_mask]
        ):
            done_mask[pick_row, pick_col] = True
            surf_pos = corner_cos[0] * float(wgt_zero) + corner_cos[1] * float(wgt_one) + corner_cos[2] * float(wgt_two)
            hit_pos, _hit_nrm, hit_idx, hit_dist = under_bvh.ray_cast(
                surf_pos + ray_offset, down_dir, ray_max_depth
            )
            hit_dists.append(float(hit_dist) if hit_pos is not None else float("inf"))
            if hit_pos is not None and hit_dist > SEE_THROUGH_DEPTH_M:
                hit_pos = None
            texel_rows.append(int(pick_row))
            texel_cols.append(int(pick_col))
            texel_slots.append(slot_num)
            if hit_pos is None:
                under_colours.append(None)
                continue
            hit_uv = barycentric_transform(hit_pos, *under_tri_cos[hit_idx], *under_tri_uvs[hit_idx])
            hit_col = min(img_width - 1, max(0, int(hit_uv.x * img_width)))
            hit_row = min(img_height - 1, max(0, int(hit_uv.y * img_height)))
            if invalid_texels[hit_row, hit_col]:  # a texel of a baked layer that had nothing under it (made opaque all the same): not a background for the layer above
                under_colours.append(None)
                continue
            under_colours.append(pixel_arr[hit_row, hit_col, :3].copy())
    if not texel_rows:
        return 0, set()
    slot_idx_arr = numpy_mod.array(texel_slots)
    has_under = numpy_mod.array([colour_item is not None for colour_item in under_colours])
    baked_slots: Set[int] = set()
    for slot_idx in numpy_mod.unique(slot_idx_arr):
        cover_share = float(has_under[slot_idx_arr == slot_idx].mean())
        slot_dists = numpy_mod.array(hit_dists)[slot_idx_arr == slot_idx]
        probe_text = ", ".join(f"{probe_depth * 100:.0f} cm {float((slot_dists <= probe_depth).mean()):.0%}" for probe_depth in SEE_THROUGH_PROBE_DEPTHS_M)
        print(f"[VToon] Sheer slot {int(slot_idx)}: {cover_share:.0%} of its see-through texels lie on something ({probe_text}).", flush=True)
        if cover_share >= SEE_THROUGH_MIN_COVER:
            baked_slots.add(int(slot_idx))
    keep_mask = numpy_mod.isin(slot_idx_arr, list(baked_slots))
    if not keep_mask.any():
        return 0, set()
    row_idx = numpy_mod.array(texel_rows)[keep_mask]
    col_idx = numpy_mod.array(texel_cols)[keep_mask]
    under_colours = [colour_item for colour_item, keep_flag in zip(under_colours, keep_mask) if keep_flag]
    has_under = has_under[keep_mask]
    if has_under.any():
        under_arr = numpy_mod.array([colour_item for colour_item in under_colours if colour_item is not None], dtype=numpy_mod.float32)
        sel_rows, sel_cols = row_idx[has_under], col_idx[has_under]
        texel_alpha = pixel_arr[sel_rows, sel_cols, 3:4]
        # blend in linear light like Unity's linear colour space; the atlas pixels are sRGB-encoded
        fabric_lin = _srgb_to_linear(pixel_arr[sel_rows, sel_cols, :3])
        mixed_lin = fabric_lin * texel_alpha + _srgb_to_linear(under_arr) * (1.0 - texel_alpha)
        pixel_arr[sel_rows, sel_cols, :3] = _linear_to_srgb(mixed_lin)
    invalid_texels[row_idx[~has_under], col_idx[~has_under]] = True
    pixel_arr[row_idx, col_idx, 3] = 1.0
    atlas_image.pixels.foreach_set(pixel_arr.ravel())
    atlas_image.update()
    return int(has_under.sum()), baked_slots
