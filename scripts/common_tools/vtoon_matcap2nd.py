"""lilToon MatCap 2nd for VToon: slot fields (matcap2nd_* ini keys) and the texture grid in the matcap PNG.

The role-packed primary matcap atlas (512x512) becomes the left half of a 1024x512 PNG; the right half holds a 4x4 grid
of 128 px MatCap 2nd textures, one tile per distinct texture, and each slot stores its tile index (-1 = no texture).
The same grid also holds the slot's own main _MatCapTex (`matcap_tile`): the role quadrants keep one MatCap per role,
so two cloth materials with different MatCaps (e.g. a filigree coat and plain dark boots) would otherwise share one.
The shading lives in scripts/vtoon_asi/vtoon_matcap2nd_hlsl.hpp.
"""

from pathlib import Path

from PIL import Image, ImageFilter

GRID_TILES = 4
TILE_PX = 128


def _srgb_channel_to_linear(val: float) -> float:
    return max(0.0, float(val)) ** 2.2  # same gamma as vtoon_profile_helper, HDR values kept


def matcap2nd_fields_from_mat(parsed_mat: dict | None) -> dict:
    """MatCap 2nd colour (linear rgb, alpha 0 = off), blend settings and main strength of one lilToon material."""
    floats = (parsed_mat or {}).get("floats", {})
    raw_color = (parsed_mat or {}).get("colors", {}).get("_MatCap2ndColor") or (1.0, 1.0, 1.0, 1.0)
    use_matcap2nd = floats.get("_UseMatCap2nd", 0.0) >= 0.5
    return {
        "matcap2nd_color": tuple(_srgb_channel_to_linear(channel_val) for channel_val in raw_color[:3]) + ((float(raw_color[3]) if use_matcap2nd else 0.0),),
        "matcap2nd_blend": floats.get("_MatCap2ndBlend", 1.0),
        "matcap2nd_blend_mode": floats.get("_MatCap2ndBlendMode", 1.0),
        "matcap2nd_enable_lighting": floats.get("_MatCap2ndEnableLighting", 1.0),
        "matcap2nd_shadow_mask": floats.get("_MatCap2ndShadowMask", 0.0),
        "matcap2nd_main_strength": floats.get("_MatCap2ndMainStrength", 0.0),
        "matcap2nd_tile": -1.0,
    }


def matcap2nd_texture_from_mat(parsed_mat: dict | None, resolve_tex) -> Path | None:
    """Path of the _MatCap2ndTex of a material with MatCap 2nd on, or None. `resolve_tex(guid)` returns a path or None."""
    if (parsed_mat or {}).get("floats", {}).get("_UseMatCap2nd", 0.0) < 0.5:
        return None
    tex_guid = (parsed_mat or {}).get("tex_guids", {}).get("_MatCap2ndTex")
    tex_path = resolve_tex(tex_guid) if tex_guid else None
    return Path(tex_path) if tex_path and Path(tex_path).is_file() else None


def matcap_main_texture_from_mat(parsed_mat: dict | None, resolve_tex) -> Path | None:
    """Path of the main _MatCapTex of a material with MatCap on, or None (the slot then keeps its role quadrant)."""
    if (parsed_mat or {}).get("floats", {}).get("_UseMatCap", 0.0) < 0.5:
        return None
    tex_guid = (parsed_mat or {}).get("tex_guids", {}).get("_MatCapTex")
    tex_path = resolve_tex(tex_guid) if tex_guid else None
    return Path(tex_path) if tex_path and Path(tex_path).is_file() else None


def attach_matcap2nd_grid(primary_img: Image.Image, slot_textures: dict, slot_materials: dict, main_textures: dict | None = None) -> Image.Image:
    """Return the matcap PNG image: the primary atlas alone, or primary + texture grid.

    Sets `matcap2nd_tile` for `slot_textures` (MatCap 2nd) and `matcap_tile` for `main_textures` (main MatCap); the
    MatCap 2nd tiles go first, and a texture that no longer fits the 16 tiles leaves its slot at -1.
    """
    tile_by_key: dict[tuple[Path, float], int] = {}
    grid_img = Image.new("RGB", (TILE_PX * GRID_TILES, TILE_PX * GRID_TILES), (0, 0, 0))
    for tex_by_slot, tile_key in ((slot_textures, "matcap2nd_tile"), (main_textures or {}, "matcap_tile")):
        for slot_id, tex_path in sorted(tex_by_slot.items()):
            if tex_path is None or slot_id not in slot_materials:
                continue
            lod_val = float(slot_materials[slot_id].get("matcap_lod", 0.0)) if tile_key == "matcap_tile" else 0.0
            cache_key = (tex_path, round(max(0.0, lod_val), 1))
            if cache_key not in tile_by_key:
                if len(tile_by_key) >= GRID_TILES * GRID_TILES:
                    continue
                try:
                    tex_rgba = Image.open(tex_path).convert("RGBA")
                except OSError:
                    continue
                tile_rgb = Image.alpha_composite(Image.new("RGBA", tex_rgba.size, (0, 0, 0, 255)), tex_rgba).convert("RGB")
                resized_tile = tile_rgb.resize((TILE_PX, TILE_PX), Image.Resampling.LANCZOS)
                if cache_key[1] > 0.5:
                    blur_rad = min(16.0, 0.75 * (2.0 ** (cache_key[1] * 0.5)))
                    resized_tile = resized_tile.filter(ImageFilter.GaussianBlur(radius=blur_rad))
                tile_idx = len(tile_by_key)
                grid_img.paste(resized_tile, ((tile_idx % GRID_TILES) * TILE_PX, (tile_idx // GRID_TILES) * TILE_PX))
                tile_by_key[cache_key] = tile_idx
            slot_materials[slot_id][tile_key] = float(tile_by_key[cache_key])
    if not tile_by_key:
        return primary_img
    primary_rgb = primary_img.convert("RGB").resize((TILE_PX * GRID_TILES, TILE_PX * GRID_TILES), Image.Resampling.LANCZOS)
    wide_img = Image.new("RGB", (primary_rgb.width * 2, primary_rgb.height), (0, 0, 0))
    wide_img.paste(primary_rgb, (0, 0))
    wide_img.paste(grid_img, (primary_rgb.width, 0))
    return wide_img


def matcap2nd_mask_fields_from_mat(parsed_mat: dict | None, resolve_tex) -> dict:
    """LUT feature-mask key (vtoon_feature_mask_lut.py G channel): _MatCap2ndBlendMask path, empty = unmasked."""
    if (parsed_mat or {}).get("floats", {}).get("_UseMatCap2nd", 0.0) < 0.5:
        return {}
    mask_guid = (parsed_mat or {}).get("tex_guids", {}).get("_MatCap2ndBlendMask")
    mask_path = resolve_tex(mask_guid) if mask_guid else None
    return {"mask_g": str(mask_path) if mask_path and Path(mask_path).is_file() else ""}
