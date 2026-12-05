"""lilToon Glitter for VToon: reads the material properties into the VToon slot fields (glitter_* ini keys).

lilToon scatters glitter cells over uv0 * _GlitterParams1.xy (Voronoi cells, one random facet normal each). In GTA the
mesh carries atlas UVs, so the cell tiling is rescaled per region: atlas tiling = material tiling / region size, the
same rule as vtoon_bump2nd.py. Materials with different glitter settings or region sizes get their own slot through
vtoon_slot_variants.py, because these fields differ.
The shading lives in scripts/vtoon_asi/vtoon_glitter_hlsl.hpp.
Not supported: _GlitterColorTex, _GlitterShapeTex (shape, atlas, angle randomize), _GlitterBackfaceMask,
_GlitterApplyTransparency, VR parallax, the _GlitterParams2.x animation speed and _GlitterUVMode = 1 (uv1).
Generic: only lilToon material properties, nothing per avatar.
"""


def _hdr_channel_to_linear(val: float) -> float:
    # _GlitterColor is an HDR colour: keep values above 1, same gamma as vtoon_profile_helper
    return max(0.0, float(val)) ** 2.2


def glitter_fields_from_mat(parsed_mat: dict | None) -> dict:
    """Glitter colour (linear HDR rgb, alpha 0 = off) and settings of one lilToon material, tiling in material UV."""
    floats = (parsed_mat or {}).get("floats", {})
    colors = (parsed_mat or {}).get("colors", {})
    raw_color = colors.get("_GlitterColor") or (1.0, 1.0, 1.0, 1.0)
    # _GlitterParams1: x/y = tiling, z = particle size, w = contrast; _GlitterParams2: x = speed, y = angle, z = light direction, w = random colour
    params_one = colors.get("_GlitterParams1") or (256.0, 256.0, 0.16, 50.0)
    params_two = colors.get("_GlitterParams2") or (0.25, 0.0, 0.0, 0.0)
    use_glitter = floats.get("_UseGlitter", 0.0) >= 0.5 and floats.get("_GlitterUVMode", 0.0) < 0.5
    if not use_glitter:
        # Fixed values when off, so materials without glitter never differ here (vtoon_slot_variants.py)
        return {
            "glitter_color": (0.0, 0.0, 0.0, 0.0), "glitter_tiling": (0.0, 0.0), "glitter_size": 0.0, "glitter_contrast": 0.0,
            "glitter_shadow_mask": 0.0, "glitter_angle": 0.0, "glitter_light_direction": 0.0, "glitter_random_color": 0.0,
            "glitter_sensitivity": 0.0, "glitter_post_contrast": 1.0, "glitter_main_strength": 0.0, "glitter_enable_lighting": 1.0,
        }
    return {
        "glitter_color": tuple(_hdr_channel_to_linear(channel_val) for channel_val in raw_color[:3]) + (float(raw_color[3]),),
        "glitter_tiling": (float(params_one[0]), float(params_one[1])),
        "glitter_size": float(params_one[2]),
        "glitter_contrast": float(params_one[3]),
        "glitter_shadow_mask": floats.get("_GlitterShadowMask", 0.0),
        "glitter_angle": float(params_two[1]),
        "glitter_light_direction": float(params_two[2]),
        "glitter_random_color": float(params_two[3]),
        "glitter_sensitivity": floats.get("_GlitterSensitivity", 0.25),
        "glitter_post_contrast": floats.get("_GlitterPostContrast", 1.0),
        "glitter_main_strength": floats.get("_GlitterMainStrength", 0.0),
        "glitter_enable_lighting": floats.get("_GlitterEnableLighting", 1.0),
    }


def glitter_tiling_to_atlas(slot_fields: dict, region_width: float, region_height: float) -> None:
    """Rescale `glitter_tiling` in place from material UV to atlas UV for a region of that size (0..1 atlas units)."""
    tiling_u, tiling_v = slot_fields.get("glitter_tiling", (0.0, 0.0))
    slot_fields["glitter_tiling"] = (
        round(float(tiling_u) / max(float(region_width), 1e-4), 3),
        round(float(tiling_v) / max(float(region_height), 1e-4), 3),
    )
