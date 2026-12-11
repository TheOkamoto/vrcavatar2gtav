"""
Animated lilToon emission (`_EmissionBlink`, `_EmissionMap_ScrollRotate`, 1st and 2nd emission) for GTAVVToon.

A static emission is baked into the diffuse atlas; a blinking or scrolling one cannot be, so it is left out of the bake
and drawn by the VToon pass from `vtoon_emission_<slug>.png`, a vertical strip of square slices:
  slice 0     atlas layout: R = effect number + 1 (0 = none), G = the material's `_EmissionBlendMask`
  slice 1..N  the emission map of each effect (already multiplied by `_EmissionColor`), sampled with the material UV
The numbers of each effect (atlas rect, tiling, scroll / rotation, blink) go to the INI as `emis_anim<n>` lines.
Mirrored by `vtoon_emission_anim.hpp` / `vtoon_emission_anim_hlsl.hpp`.

PIL is imported inside the functions that draw: the atlas builder is also loaded by Blender's Python, which has none.
"""

from pathlib import Path

SLICE_SIZE = 1024
MAX_EFFECTS = 8  # kMaxVToonEmisAnim
_SLOTS = ("", "2nd")


def _moves(float_of, color_of, slot: str) -> bool:
    if float_of(f"_UseEmission{slot}") < 0.5:
        return False
    blink = color_of(f"_Emission{slot}Blink")
    scroll = color_of(f"_Emission{slot}Map_ScrollRotate")
    return abs(blink[0]) > 1e-4 or any(abs(value) > 1e-4 for value in scroll)


def first_emission_moves(float_of, color_of) -> bool:
    """True when the 1st emission is animated, so it must stay out of the diffuse bake."""
    return _moves(float_of, color_of, "")


def emission_fields_from_mat(parsed_mat: dict | None, resolve_tex) -> dict:
    """Region keys of one material with a moving emission; `resolve_tex(guid)` returns the texture path or None."""
    mat = parsed_mat or {}
    floats, colors, guids = mat.get("floats", {}), mat.get("colors", {}), mat.get("tex_guids", {})

    def _float(name: str) -> float:
        return float(floats.get(name, 0.0))

    def _color(name: str) -> tuple:
        return tuple(colors.get(name, (0.0, 0.0, 0.0, 0.0)))

    def _texture(name: str) -> str:
        found = resolve_tex(guids[name]) if guids.get(name) else None
        return str(found) if found and Path(found).is_file() else ""

    for slot in _SLOTS:
        if not _moves(_float, _color, slot):
            continue
        tint = tuple(colors.get(f"_Emission{slot}Color", (1.0, 1.0, 1.0, 1.0)))
        strength = max(0.0, float(tint[3]) * float(floats.get(f"_Emission{slot}Blend", 1.0)))
        if strength <= 0.0 or max(tint[:3]) <= 0.0:
            continue
        map_name = f"_Emission{slot}Map"
        tiling = mat.get("tex_scales", {}).get(map_name, (1.0, 1.0))
        offset = mat.get("tex_offsets", {}).get(map_name, (0.0, 0.0))
        return {"emis_anim": {
            "map": _texture(map_name),
            "mask": _texture(f"_Emission{slot}BlendMask"),
            "color": tuple(min(1.0, max(0.0, float(value) * strength)) for value in tint[:3]),
            "st": (float(tiling[0]), float(tiling[1]), float(offset[0]), float(offset[1])),
            "scroll": _color(f"_Emission{slot}Map_ScrollRotate"),
            "blink": _color(f"_Emission{slot}Blink"),
        }}
    return {}


def _map_slice(effect: dict):
    from PIL import Image

    if effect["map"]:
        source = Image.open(effect["map"]).convert("RGBA").resize((SLICE_SIZE, SLICE_SIZE), Image.Resampling.LANCZOS)
    else:
        source = Image.new("RGBA", (SLICE_SIZE, SLICE_SIZE), (255, 255, 255, 255))
    flat = Image.new("RGB", source.size, (0, 0, 0))
    flat.paste(source.convert("RGB"), (0, 0), source.getchannel("A"))  # lilToon multiplies by the map's alpha too
    channels = [band.point(lambda level, gain=gain: int(round(level * gain))) for band, gain in zip(flat.split(), effect["color"])]
    return Image.merge("RGB", channels).convert("RGBA")


def write_emission_anim(lut_regions: list, prof_dir: Path, slug: str) -> tuple:
    """
    Save the strip (removing a stale one when nothing moves) and return `(path or None, {ini key: value})`.
    Rects are the LUT's: DX top-down atlas UV.
    """
    from PIL import Image

    strip_path = Path(prof_dir) / f"vtoon_emission_{slug}.png"
    unique = {}
    for region in lut_regions:  # materials sharing a tile and an effect are one effect
        if region.get("emis_anim"):
            unique[(region["u0"], region["v0"], region["u1"], region["v1"], tuple(sorted(region["emis_anim"].items())))] = region
    moving = list(unique.values())[:MAX_EFFECTS]
    if not moving:
        strip_path.unlink(missing_ok=True)
        return None, {}
    markers = Image.new("RGBA", (SLICE_SIZE, SLICE_SIZE), (0, 0, 0, 255))
    slices, ini_keys = [markers], {}
    for number, region in enumerate(moving):
        effect = region["emis_anim"]
        rect = (float(region["u0"]), float(region["v0"]), float(region["u1"]), float(region["v1"]))
        left, top, right, bottom = (int(round(value * SLICE_SIZE)) for value in rect)
        size = (max(1, right - left), max(1, bottom - top))
        if effect["mask"]:
            mask = Image.open(effect["mask"]).convert("L").resize(size, Image.Resampling.LANCZOS)
        else:
            mask = Image.new("L", size, 255)
        marker = Image.merge("RGBA", (Image.new("L", size, number + 1), mask, Image.new("L", size, 0), Image.new("L", size, 255)))
        markers.paste(marker, (left, top))
        slices.append(_map_slice(effect))
        numbers = rect + tuple(effect["st"]) + tuple(effect["scroll"]) + tuple(effect["blink"])
        ini_keys[f"emis_anim{number}"] = ",".join(f"{value:.6g}" for value in numbers)
    strip = Image.new("RGBA", (SLICE_SIZE, SLICE_SIZE * len(slices)))
    for index, piece in enumerate(slices):
        strip.paste(piece, (0, index * SLICE_SIZE))
    strip.save(strip_path)
    return strip_path, ini_keys
