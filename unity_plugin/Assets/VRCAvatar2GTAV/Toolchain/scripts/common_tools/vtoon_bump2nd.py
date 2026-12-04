"""VToon lilToon Normal Map 2nd: a tiled detail normal (fabric weave, skin pores) on top of the baked atlas normal.

lilToon samples _Bump2ndMap at uv0 * tiling, usually 15..100 times per material, so baking it into the atlas would
lose it. The texture is instead kept as its own tile and sampled by the VToon G-buffer shader with the material's
tiling, rescaled to atlas UV space (atlas tiling = material tiling / region size).

Output: vtoon_bump2nd_<slug>.png, a vertical strip of SLICE_SIZE squares loaded by the ASI as a Texture2DArray with mips
(scripts/vtoon_asi/vtoon_bump2nd.hpp, shader piece vtoon_bump2nd_hlsl.hpp):
  slice 0  = region map in atlas space (DX top-down), one cell per material:
             R = detail slice index (0 = no detail), G / A = log2(atlas tiling u / v) / TILING_LOG2_RANGE,
             B = _Bump2ndScale * _Bump2ndScaleMask / STRENGTH_RANGE
  slice 1+ = the unique detail normal maps (Unity convention, raw, not sRGB)
Generic: only lilToon material properties, nothing per avatar.
"""

from math import log2
from pathlib import Path

from PIL import Image

SLICE_SIZE = 512
TILING_LOG2_RANGE = 13.0
STRENGTH_RANGE = 2.0
MAX_DETAIL_SLICES = 254
REGION_KEYS = ("bump2nd_tex", "bump2nd_tiling", "bump2nd_scale", "bump2nd_mask")


def bump2nd_fields_from_mat(parsed_mat: dict | None, resolve_tex) -> dict:
    """Region keys of one material when it uses Normal Map 2nd; `resolve_tex(guid)` returns the texture path or None."""
    floats = (parsed_mat or {}).get("floats", {})
    tex_guids = (parsed_mat or {}).get("tex_guids", {})
    if floats.get("_UseBump2ndMap", 0.0) < 0.5 or not tex_guids.get("_Bump2ndMap"):
        return {}
    detail_tex = resolve_tex(tex_guids["_Bump2ndMap"])
    if not detail_tex or not Path(detail_tex).is_file():
        return {}
    tiling_val = (parsed_mat or {}).get("tex_scales", {}).get("_Bump2ndMap", (1.0, 1.0))
    mask_guid = tex_guids.get("_Bump2ndScaleMask")
    mask_tex = resolve_tex(mask_guid) if mask_guid else None
    return {
        "bump2nd_tex": str(detail_tex),
        "bump2nd_tiling": (float(tiling_val[0]), float(tiling_val[1])),
        "bump2nd_scale": float(floats.get("_Bump2ndScale", 1.0)),
        "bump2nd_mask": str(mask_tex) if mask_tex and Path(mask_tex).is_file() else "",
    }


def _encode_tiling(material_tiling: float, region_size: float) -> int:
    atlas_tiling = abs(float(material_tiling)) / max(float(region_size), 1e-4)
    return max(0, min(255, int(round(log2(max(atlas_tiling, 1.0)) / TILING_LOG2_RANGE * 255.0))))


def _strength_cell(region: dict, cell_size: tuple) -> Image.Image:
    strength_byte = max(0.0, min(1.0, float(region.get("bump2nd_scale", 1.0)) / STRENGTH_RANGE)) * 255.0
    mask_path = str(region.get("bump2nd_mask") or "")
    if mask_path:
        from vtoon_profile_helper import _load_mask_channels

        mask_rgb = _load_mask_channels(mask_path, cell_size[0], cell_size[1])
        if mask_rgb is not None:
            return Image.fromarray((mask_rgb[..., 0].clip(0.0, 1.0) * strength_byte).round().astype("uint8"), "L")
    return Image.new("L", cell_size, int(round(strength_byte)))


def _detail_slice(tex_path: str) -> Image.Image | None:
    try:
        detail_rgb = Image.open(tex_path).convert("RGB").resize((SLICE_SIZE, SLICE_SIZE), Image.Resampling.LANCZOS)
    except OSError:
        return None
    return Image.merge("RGBA", (*detail_rgb.split(), Image.new("L", detail_rgb.size, 255)))


def build_bump2nd_strip(lut_regions: list) -> Image.Image | None:
    """Region map + unique detail normals as one vertical strip, or None when no material uses Normal Map 2nd."""
    detail_slices: list[Image.Image] = []
    slice_by_path: dict[str, int] = {}
    region_map = Image.new("RGBA", (SLICE_SIZE, SLICE_SIZE), (0, 0, 0, 0))
    for region in lut_regions:
        tex_path = str(region.get("bump2nd_tex") or "")
        if not tex_path:
            continue
        if tex_path not in slice_by_path:
            if len(detail_slices) >= MAX_DETAIL_SLICES or (detail_img := _detail_slice(tex_path)) is None:
                continue
            detail_slices.append(detail_img)
            slice_by_path[tex_path] = len(detail_slices)
        px_x0 = max(0, min(SLICE_SIZE - 1, int(round(float(region["u0"]) * SLICE_SIZE))))
        px_x1 = max(px_x0 + 1, min(SLICE_SIZE, int(round(float(region["u1"]) * SLICE_SIZE))))
        px_y0 = max(0, min(SLICE_SIZE - 1, int(round(float(region["v0"]) * SLICE_SIZE))))
        px_y1 = max(px_y0 + 1, min(SLICE_SIZE, int(round(float(region["v1"]) * SLICE_SIZE))))
        cell_size = (px_x1 - px_x0, px_y1 - px_y0)
        tiling_u, tiling_v = region.get("bump2nd_tiling", (1.0, 1.0))
        cell_img = Image.merge("RGBA", (
            Image.new("L", cell_size, slice_by_path[tex_path]),
            Image.new("L", cell_size, _encode_tiling(tiling_u, float(region["u1"]) - float(region["u0"]))),
            _strength_cell(region, cell_size),
            Image.new("L", cell_size, _encode_tiling(tiling_v, float(region["v1"]) - float(region["v0"]))),
        ))
        region_map.paste(cell_img, (px_x0, px_y0))
    if not detail_slices:
        return None
    strip_img = Image.new("RGBA", (SLICE_SIZE, SLICE_SIZE * (len(detail_slices) + 1)), (0, 0, 0, 0))
    strip_img.paste(region_map, (0, 0))
    for slice_idx, detail_img in enumerate(detail_slices, start=1):
        strip_img.paste(detail_img, (0, SLICE_SIZE * slice_idx))
    return strip_img


def write_bump2nd_strip(lut_regions: list, prof_dir: Path, slug: str) -> Path | None:
    """Save vtoon_bump2nd_<slug>.png (removing a stale one when no material needs it); return its path or None."""
    strip_path = Path(prof_dir) / f"vtoon_bump2nd_{slug}.png"
    strip_img = build_bump2nd_strip(lut_regions)
    if strip_img is None:
        if strip_path.is_file():
            strip_path.unlink()
        return None
    strip_img.save(strip_path)
    return strip_path
