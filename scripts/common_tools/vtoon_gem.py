"""lilToon Gem (`lts_gem` / `ltsmulti_gem`) for VToon: reads the gem properties into the VToon slot fields (gem_* ini keys).

The shading lives in scripts/vtoon_asi/vtoon_gem_hlsl.hpp. lilToon refracts the background with a GrabPass, which GTA V
does not offer to the VToon passes, so only the reflection and the facet glints are reproduced (see that file).
"""

LILTOON_GEM_SHADER_GUIDS = frozenset({
    "a8d94439709469942bc7dcc9156ba110",  # lts_gem
    "69f861c14129e724096c0955f8079012",  # ltsmulti_gem
})


def gem_fields_from_mat(parsed_mat: dict | None) -> dict:
    """gem_* keys for a lilToon Gem material; an empty dict for any other material (the slot keeps its zeros = not a gem)."""
    if str((parsed_mat or {}).get("shader_guid", "")).lower() not in LILTOON_GEM_SHADER_GUIDS:
        return {}
    floats = (parsed_mat or {}).get("floats", {})
    raw_particle = (parsed_mat or {}).get("colors", {}).get("_GemParticleColor") or (4.0, 4.0, 4.0, 1.0)
    return {
        "gem_env_contrast": max(1.0, float(floats.get("_GemEnvContrast", 2.0))),
        "gem_particle_loop": max(0.0, float(floats.get("_GemParticleLoop", 8.0))),
        "gem_chromatic": max(0.0, float(floats.get("_GemChromaticAberration", 0.02))),
        "gem_particle_strength": max(max(0.0, float(channel_val)) ** 2.2 for channel_val in raw_particle[:3]),  # HDR colour, same gamma as the other pieces
    }
