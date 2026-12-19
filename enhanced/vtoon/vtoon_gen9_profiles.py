"""Bake the current Michael fixture into the Gen9 shader without a runtime INI dependency."""
import argparse
import configparser
import json
import math
from pathlib import Path

from PIL import Image


def literal(values):
    if not all(math.isfinite(component) for component in values):
        raise ValueError("non-finite VToon parameter")
    return "float4(" + ", ".join(f"{component:.7f}" for component in values) + ")"


FIELDS = dict(
    colorTint="color cutoff",
    shadowColor="shadow_color shadow_border",
    shadow2ndColor="shadow_2nd_color shadow_blur",
    shadowBorderColor="shadow_border_color shadow_border_range",
    shadow3rdColor="shadow_3rd_color",
    shadowExtra="shadow_3rd_border shadow_3rd_blur shadow_main_strength shadow_post_ao",
    tuningA="shadow_strength shadow_2nd_border shadow_2nd_blur shadow_receive",
    tuningB="light_min_limit light_max_limit rim_blur rim_fresnel",
    tuningC="rim_main_strength use_rim use_matcap specular_intensity",
    rimColor="rim_color rim_border",
    matcapColor="matcap_color",
    rimShadeColor="rim_shade_color",
    rimShadeParams="rim_shade_border rim_shade_blur rim_shade_fresnel",
    backlightColor="backlight_color",
    backlightParams="backlight_border backlight_blur backlight_directivity backlight_view_strength",
    backlightExtra="backlight_main_strength backlight_receive_shadow matcap_main_strength",
    reflectionColor="reflection_color",
    reflectionParams="reflection_smoothness reflection_metallic reflection_reflectance reflection_blend_mode",
    reflectionToon="reflection_specular_toon reflection_specular_border reflection_specular_blur",
    reflectionApply="reflection_apply_specular",
    matcap2ndColor="matcap2nd_color",
    matcap2ndParams="matcap2nd_blend matcap2nd_blend_mode matcap2nd_enable_lighting matcap2nd_shadow_mask",
    matcap2ndExtra="matcap2nd_main_strength matcap2nd_tile matcap_tile",
    glitterColor="glitter_color",
    glitterParams1="glitter_tiling glitter_size glitter_contrast",
    glitterParams2="glitter_shadow_mask glitter_angle glitter_light_direction glitter_random_color",
    glitterExtra="glitter_sensitivity glitter_post_contrast glitter_main_strength glitter_enable_lighting",
    flagsMisc="slot_type double_sided matcap_lod anisotropy",
)


def vector(section, fields):
    vals = [float(component) for field in fields.split() for component in section[field].split(",")]
    if len(vals) > 4:
        raise ValueError(fields)
    return literal(vals + [0.0] * (4 - len(vals)))


def profile_folder(ped):
    # --no-deploy leaves the matching INI and masks beside the atlas.
    for name in ("3_textures_gtav", "5_rpf_package"):
        candidate = ped / name
        if (candidate / "GTAVVToon.ini").is_file() and (candidate / "vtoon_profiles").is_dir():
            return candidate
    raise FileNotFoundError(f"Missing VToon export for {ped}")


def generate(ped):
    manifest = json.loads((ped / "3_textures_gtav/atlas_manifest.json").read_text(encoding="utf-8-sig"))
    package = profile_folder(ped)
    ini = configparser.ConfigParser(defaults={"matcap_tile": "-1"}, interpolation=None)
    with (package / "GTAVVToon.ini").open(encoding="utf-8-sig") as stream:
        ini.read_file(stream)
    if ini["Char_1"]["name"] != "player_zero":
        raise ValueError("expected Michael (player_zero, ID 1)")
    profiles = package / "vtoon_profiles"
    lut = Image.open(profiles / "vtoon_lut_player_zero.png").convert("RGBA")
    shadow = Image.open(profiles / "vtoon_shadow_player_zero.png").convert("RGBA")
    if lut.width != 3 * lut.height:
        raise ValueError("expected three VToon LUT panels")
    lines = ["// Generated from Michael's Unity export.",
             "static const float4 lighting0 = " + vector(ini["Global"], "daylight_scale min_world_lum max_world_lum sun_soft_cap") + ";",
             "static const float4 lighting1 = " + vector(ini["Global"], "ambient_boost shadow_scale") + ";"]
    materials = list(manifest["materials"].values())
    slots, masks, shadows = [], [], []
    lines.extend(["uint Region(float2 uv) {", "    uv = frac(uv);"])
    # GTA stores the atlas top-down. The manifest uses bottom-up V.
    for index, mat in enumerate(materials):
        left = mat["u_offset"]
        top = 1 - mat["v_offset"] - mat["v_scale"]
        width, height = mat["u_scale"], mat["v_scale"]
        central_horizontal, central_vertical = left + width / 2, top + height / 2
        rgba = lut.getpixel((int(central_horizontal * lut.height), int(central_vertical * lut.height)))
        slot = round(rgba[0] / 17)
        if f"Mat_1_{slot}" not in ini:
            raise ValueError(f"unmapped material {index}, slot {slot}")
        slots.append(slot)
        masks.append(literal([channel / 255 for channel in rgba]))
        shadow_pixel = shadow.getpixel((int(central_horizontal * shadow.width), int(central_vertical * shadow.height)))
        shadows.append(literal([channel / 255 for channel in shadow_pixel]))
        lines.append(f"    if (all(uv >= float2({left:.8f},{top:.8f})) && all(uv < float2({left+width:.8f},{top+height:.8f}))) return {index};")
    lines.extend(["    return 0;", "}"])
    for name, values in (("materialMask", masks), ("shadowMask", shadows)):
        lines.append(f"static const float4 {name}[] = {{" + ",\n".join(values) + "};")
    lines.append("static const uint profileIndex[] = {" + ",".join(map(str, slots)) + "};")
    for field, keys in FIELDS.items():
        values = [vector(ini[f"Mat_1_{slot}"] if f"Mat_1_{slot}" in ini else ini["Mat_1_0"], keys) for slot in range(16)]
        lines.append(f"static const float4 preset_{field}[] = {{" + ",\n".join(values) + "};")
    lines.extend(["VToonMaterialData Profile(uint slot) {", "    VToonMaterialData m = (VToonMaterialData)0;"])
    lines.extend(f"    m.{field} = preset_{field}[slot];" for field in FIELDS)
    lines.extend(["    return m;", "}"])
    print("Atlas slots", slots)
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("ped", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    args.output.write_text(generate(args.ped), encoding="utf-8")
    panels = profile_folder(args.ped) / "vtoon_profiles"
    with args.output.with_name("vtoon_panels.bin").open("wb") as output:
        for kind, size in (("lut", (1536, 512)), ("shadow", (2048, 2048)), ("matcap", (1024, 512))):
            with Image.open(panels / f"vtoon_{kind}_player_zero.png") as img:
                if img.size != size:
                    raise ValueError(f"{kind}: expected {size}, got {img.size}")
                output.write(img.convert("RGBA").tobytes())
