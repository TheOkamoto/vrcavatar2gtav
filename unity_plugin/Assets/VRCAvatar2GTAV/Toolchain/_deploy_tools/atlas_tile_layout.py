"""
atlas_tile_layout.py
====================
Plans where every material tile goes in the diffuse atlas (universal_atlas_builder.py).

Textured materials get one full grid cell each. Materials that bake to a single flat colour
(no texture, or a texture-less lilToon material) only need a few pixels, so they share one cell
cut into small swatches instead of wasting a full cell each. The atlas grows by powers of two
until every textured cell reaches `min_cell_px` (1024): 4096 covers up to 16 textured cells, and
8192 is used when 4096 cannot reach 1024 per cell or when the build asks for it (the .ytd still has
to fit RPF7's 16 MiB; build_atlas_ytd halves the texture when it does not).

Each swatch is painted over its whole sub-cell, but its UV rectangle only covers the inner half,
so texture filtering and mips do not pull in the neighbouring swatch colours.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Sequence

DEFAULT_MIN_CELL_PX = 1024
DEFAULT_MAX_ATLAS_SIZE = 8192
SWATCH_PROBE_PX = 128
# Largest per-channel standard deviation (0..255) of a baked tile that still counts as one flat colour
SWATCH_MAX_STDDEV = 2.0
SWATCH_UV_INSET = 0.25


def clamp_atlas_size(requested: int) -> int:
    """The atlas size a build asks for, kept inside what the builder and the Unity window offer (0 = 2048)."""
    return max(256, min(DEFAULT_MAX_ATLAS_SIZE, int(requested or 2048)))


def is_flat_colour_tile(tile_rgba: Any) -> bool:
    """True when a baked RGBA tile (PIL image) is one colour, so a small swatch can stand in for it."""
    import numpy as numpy_mod

    pixel_arr = numpy_mod.asarray(tile_rgba.convert("RGBA"), dtype=numpy_mod.float32)
    if pixel_arr.size == 0:
        return False
    channel_std = pixel_arr.reshape(-1, 4).std(axis=0)
    return bool(float(channel_std.max()) <= SWATCH_MAX_STDDEV)


def plan_atlas_layout(
    swatch_flags: Sequence[bool],
    base_atlas_size: int,
    min_cell_px: int = DEFAULT_MIN_CELL_PX,
    max_atlas_size: int = DEFAULT_MAX_ATLAS_SIZE,
) -> Dict[str, Any]:
    """
    Returns {"atlas_size", "grid_dim", "cell_px", "tiles": [...]} where tiles[i] has the paint rect
    (paint_x0, paint_y0, paint_x1, paint_y1) and the UV rect (uv_x0, uv_y0, uv_x1, uv_y1), both in
    atlas pixels with y going down, plus "is_swatch" and "cell_index".
    """
    tile_count = len(swatch_flags)
    swatch_ids = [tile_idx for tile_idx, is_swatch in enumerate(swatch_flags) if is_swatch]
    full_ids = [tile_idx for tile_idx, is_swatch in enumerate(swatch_flags) if not is_swatch]
    if len(swatch_ids) == 1:  # a lone swatch gains nothing from sharing a cell
        full_ids = sorted(full_ids + swatch_ids)
        swatch_ids = []
    cell_count = max(1, len(full_ids) + (1 if swatch_ids else 0))
    grid_dim = max(1, int(math.ceil(math.sqrt(cell_count))))

    atlas_size = max(256, min(int(max_atlas_size), int(base_atlas_size or 2048)))
    while atlas_size // grid_dim < int(min_cell_px) and atlas_size * 2 <= int(max_atlas_size):
        atlas_size *= 2

    def cell_bounds(cell_index: int) -> tuple:
        col_idx = cell_index % grid_dim
        row_idx = cell_index // grid_dim
        return (
            int(round(col_idx * atlas_size / float(grid_dim))),
            int(round(row_idx * atlas_size / float(grid_dim))),
            int(round((col_idx + 1) * atlas_size / float(grid_dim))),
            int(round((row_idx + 1) * atlas_size / float(grid_dim))),
        )

    tile_plans: List[Dict[str, Any]] = [{} for _ in range(tile_count)]
    for cell_index, tile_idx in enumerate(full_ids):
        cell_x0, cell_y0, cell_x1, cell_y1 = cell_bounds(cell_index)
        tile_plans[tile_idx] = {
            "cell_index": cell_index,
            "is_swatch": False,
            "paint_x0": cell_x0, "paint_y0": cell_y0, "paint_x1": cell_x1, "paint_y1": cell_y1,
            "uv_x0": cell_x0, "uv_y0": cell_y0, "uv_x1": cell_x1, "uv_y1": cell_y1,
        }
    if swatch_ids:
        shared_cell = len(full_ids)
        cell_x0, cell_y0, cell_x1, cell_y1 = cell_bounds(shared_cell)
        sub_dim = max(1, int(math.ceil(math.sqrt(len(swatch_ids)))))
        for sub_index, tile_idx in enumerate(swatch_ids):
            sub_col = sub_index % sub_dim
            sub_row = sub_index // sub_dim
            sub_x0 = cell_x0 + int(round(sub_col * (cell_x1 - cell_x0) / float(sub_dim)))
            sub_x1 = cell_x0 + int(round((sub_col + 1) * (cell_x1 - cell_x0) / float(sub_dim)))
            sub_y0 = cell_y0 + int(round(sub_row * (cell_y1 - cell_y0) / float(sub_dim)))
            sub_y1 = cell_y0 + int(round((sub_row + 1) * (cell_y1 - cell_y0) / float(sub_dim)))
            inset_x = int(round((sub_x1 - sub_x0) * SWATCH_UV_INSET))
            inset_y = int(round((sub_y1 - sub_y0) * SWATCH_UV_INSET))
            tile_plans[tile_idx] = {
                "cell_index": shared_cell,
                "is_swatch": True,
                "paint_x0": sub_x0, "paint_y0": sub_y0, "paint_x1": sub_x1, "paint_y1": sub_y1,
                "uv_x0": sub_x0 + inset_x, "uv_y0": sub_y0 + inset_y,
                "uv_x1": max(sub_x0 + inset_x + 1, sub_x1 - inset_x),
                "uv_y1": max(sub_y0 + inset_y + 1, sub_y1 - inset_y),
            }
    return {
        "atlas_size": atlas_size,
        "grid_dim": grid_dim,
        "cell_px": atlas_size // grid_dim,
        "swatch_count": len(swatch_ids),
        "tiles": tile_plans,
    }
