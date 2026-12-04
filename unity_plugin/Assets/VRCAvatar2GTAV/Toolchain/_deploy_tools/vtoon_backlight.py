"""lilToon Backlight for VToon: reads the material properties into the VToon slot fields (backlight_* ini keys).

The shading itself lives in scripts/vtoon_asi/vtoon_backlight_hlsl.hpp.
"""


def _hdr_channel_to_linear(val: float) -> float:
    # _BacklightColor is an HDR colour: keep values above 1, same gamma as vtoon_profile_helper
    return max(0.0, float(val)) ** 2.2


def backlight_fields_from_mat(parsed_mat: dict | None) -> dict:
    """Backlight colour (linear HDR rgb, alpha 0 = off) and its tooning/direction settings for one lilToon material."""
    floats = (parsed_mat or {}).get("floats", {})
    raw_color = (parsed_mat or {}).get("colors", {}).get("_BacklightColor") or (0.85, 0.8, 0.7, 1.0)
    use_backlight = floats.get("_UseBacklight", 0.0) >= 0.5
    return {
        "backlight_color": tuple(_hdr_channel_to_linear(channel_val) for channel_val in raw_color[:3]) + ((float(raw_color[3]) if use_backlight else 0.0),),
        "backlight_border": floats.get("_BacklightBorder", 0.35),
        "backlight_blur": floats.get("_BacklightBlur", 0.05),
        "backlight_directivity": floats.get("_BacklightDirectivity", 5.0),
        "backlight_view_strength": floats.get("_BacklightViewStrength", 1.0),
        "backlight_main_strength": floats.get("_BacklightMainStrength", 0.0),
        "backlight_receive_shadow": 1.0 if floats.get("_BacklightReceiveShadow", 1.0) >= 0.5 else 0.0,
    }
