"""lilToon Reflection for VToon: reads the material properties into the VToon slot fields (reflection_* ini keys).

The shading itself lives in scripts/vtoon_asi/vtoon_reflection_hlsl.hpp (specular part). The environment part has no
reflection probe in GTA V, so the generic VToon gloss (specular_intensity) stands in for it.
"""


def _hdr_channel_to_linear(val: float) -> float:
    # _ReflectionColor is an HDR colour: keep values above 1, same gamma as vtoon_profile_helper
    return max(0.0, float(val)) ** 2.2


def reflection_fields_from_mat(parsed_mat: dict | None) -> dict:
    """Reflection colour (linear HDR rgb, alpha 0 = off), PBR inputs and the specular switch."""
    floats = (parsed_mat or {}).get("floats", {})
    raw_color = (parsed_mat or {}).get("colors", {}).get("_ReflectionColor") or (1.0, 1.0, 1.0, 1.0)
    use_reflection = floats.get("_UseReflection", 0.0) >= 0.5
    return {
        "reflection_color": tuple(_hdr_channel_to_linear(channel_val) for channel_val in raw_color[:3]) + ((float(raw_color[3]) if use_reflection else 0.0),),
        "reflection_smoothness": floats.get("_Smoothness", 1.0),
        "reflection_metallic": floats.get("_Metallic", 0.0),
        "reflection_reflectance": floats.get("_Reflectance", 0.04),
        "reflection_blend_mode": floats.get("_ReflectionBlendMode", 1.0),
        "reflection_specular_toon": 1.0 if floats.get("_SpecularToon", 1.0) >= 0.5 else 0.0,
        "reflection_specular_border": floats.get("_SpecularBorder", 0.5),
        "reflection_specular_blur": floats.get("_SpecularBlur", 0.0),
        "reflection_apply_specular": 1.0 if floats.get("_ApplySpecular", 1.0) >= 0.5 else 0.0,
    }
