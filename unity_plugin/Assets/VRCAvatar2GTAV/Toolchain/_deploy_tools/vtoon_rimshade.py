"""lilToon Rim Shade for VToon: reads the material properties into the VToon slot fields (rim_shade_* ini keys).

The shading itself lives in scripts/vtoon_asi/vtoon_rimshade.hpp.
"""


def _srgb_channel_to_linear(val: float) -> float:
    return max(0.0, min(1.0, float(val))) ** 2.2  # same gamma as vtoon_profile_helper


def rim_shade_fields_from_mat(parsed_mat: dict | None) -> dict:
    """Rim Shade colour (linear rgb, alpha 0 = off), border, blur and fresnel power of one lilToon material."""
    floats = (parsed_mat or {}).get("floats", {})
    raw_color = (parsed_mat or {}).get("colors", {}).get("_RimShadeColor") or (0.5, 0.5, 0.5, 1.0)
    use_rim_shade = floats.get("_UseRimShade", 0.0) >= 0.5
    return {
        "rim_shade_color": tuple(_srgb_channel_to_linear(channel_val) for channel_val in raw_color[:3]) + ((float(raw_color[3]) if use_rim_shade else 0.0),),
        "rim_shade_border": floats.get("_RimShadeBorder", 0.5),
        "rim_shade_blur": floats.get("_RimShadeBlur", 1.0),
        "rim_shade_fresnel": floats.get("_RimShadeFresnelPower", 1.0),
    }
