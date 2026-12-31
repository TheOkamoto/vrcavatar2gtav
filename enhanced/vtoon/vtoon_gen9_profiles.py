"""Bake the current Michael fixture into the Gen9 shader without a runtime INI dependency."""
import argparse
import configparser
import hashlib
import json
import math
import struct
import zlib
from pathlib import Path

from PIL import Image


def character_key(ped_name):
    """Base character key: ig_X, cs_X and csb_X of the same character share one key (and one VToon bank)."""
    low = str(ped_name or "").strip().lower()
    for prefix in ("ig_", "csb_", "cs_"):
        if low.startswith(prefix):
            return low[len(prefix):]
    return low


# How much of the colour ratios of the shading the skin and the face get back at the end of the deferred overlay (vtoon_deferred.hlsl): 1 for every avatar, as calibrated against the Unity
# on the belly of the Shinra; a very pale skin is shown by the Unity nearly white, and for Karin (31/12/2026) the restoration turned the face peach. The value of an avatar is, in this order:
# the key `skin_hue_restore` in the [Global] section of its GTAVVToon.ini (an explicit choice; the builder keeps the keys it does not know when it writes the file again, so the key stays for
# the next build into the same folder); this table by the name of the AVATAR, as the builder wrote it in the build manifest of the package (2_blender/<ped>_build_manifest.json), never by the
# GTA slot, so another avatar installed in the slot of Karin does not inherit her setting (the name must match exactly, "Karin (1)" does not: use the key of the ini for those); else 1. The profile holds 1 - value in the third lane of the second lighting vector: a profile
# written before this existed holds 0 there, which is the full weight of the avatar (the plugin then multiplies it by the global skin_hue_restore of VToonTrace.ini, 0.5 by default).
SKIN_HUE_RESTORE = {"karin": 0.0}


def avatar_name_of(ped, ped_name):
    """The name of the avatar that the builder wrote in the build manifest of the package, lower case ("" when the file is missing or cannot be read)."""
    try:
        manifest = json.loads((Path(ped) / "2_blender" / f"{ped_name}_build_manifest.json").read_text(encoding="utf-8-sig"))
        return str(manifest.get("avatar_name", "")).strip().casefold()
    except (OSError, ValueError, AttributeError):
        return ""


def skin_hue_restore(ini, avatar_name, ped_name=""):
    """The weight of the restoration of the skin tone for this avatar, 0 to 1 (1 when nothing says otherwise); `ped_name` is only for the message."""
    fallback = SKIN_HUE_RESTORE.get(str(avatar_name).strip().casefold(), 1.0)
    text = ini["Global"].get("skin_hue_restore", "").split(";")[0].split("#")[0].strip() if "Global" in ini else ""
    if not text:
        return fallback
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not math.isfinite(value):
        print(f"Ped {ped_name}: skin_hue_restore = {text!a} is not a finite number; using {fallback}")
        return fallback
    return min(max(value, 0.0), 1.0)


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
    # the 4th value is lilToon _Shadow2ndColor.a (0 = no 2nd shadow): the shared core reads it from rimShadeParams.w since the Legacy v2.7.7
    rimShadeParams="rim_shade_border rim_shade_blur rim_shade_fresnel shadow_2nd_alpha",
    backlightColor="backlight_color",
    backlightParams="backlight_border backlight_blur backlight_directivity backlight_view_strength",
    backlightExtra="backlight_main_strength backlight_receive_shadow matcap_main_strength",
    reflectionColor="reflection_color",
    reflectionParams="reflection_smoothness reflection_metallic reflection_reflectance reflection_blend_mode",
    # the 4th value is the lilToon Gem switch (_GemEnvContrast, 0 = not a gem) and reflectionApply.yzw its loop, chromatic aberration and glint
    # strength: the same packing the Legacy reads from the gem_* keys (vtoon_config.hpp), the shading is ApplyLilGem in the shared core
    reflectionToon="reflection_specular_toon reflection_specular_border reflection_specular_blur gem_env_contrast",
    reflectionApply="reflection_apply_specular gem_particle_loop gem_chromatic gem_particle_strength",
    matcap2ndColor="matcap2nd_color",
    matcap2ndParams="matcap2nd_blend matcap2nd_blend_mode matcap2nd_enable_lighting matcap2nd_shadow_mask",
    matcap2ndExtra="matcap2nd_main_strength matcap2nd_tile matcap_tile",
    glitterColor="glitter_color",
    glitterParams1="glitter_tiling glitter_size glitter_contrast",
    glitterParams2="glitter_shadow_mask glitter_angle glitter_light_direction glitter_random_color",
    glitterExtra="glitter_sensitivity glitter_post_contrast glitter_main_strength glitter_enable_lighting",
    outlineColor="outline_color outline_width",
    flagsMisc="slot_type double_sided matcap_lod anisotropy",
)


# Older exports lack some keys: a missing key reads as "feature off" instead of a KeyError. The exception is shadow_2nd_alpha: a
# package built before the Legacy v2.7.7 has no such key and keeps its 2nd shadow at full strength (1), as the Legacy does; 0 would
# drop the 2nd shadow of every material. (The price of 1: a material whose 2nd shadow is off in Unity shows a dark band until the
# avatar is built again, which is what the warning of the builder says.)
INI_DEFAULTS = {"matcap_tile": "-1", "outline_color": "0, 0, 0", "outline_width": "0",
                "gem_env_contrast": "0", "gem_particle_loop": "0", "gem_chromatic": "0", "gem_particle_strength": "0",
                "shadow_2nd_alpha": "1"}


def vector_values(section, fields):
    vals = [float(component) for field in fields.split() for component in section[field].split(",")]
    if len(vals) > 4:
        raise ValueError(fields)
    return vals + [0.0] * (4 - len(vals))


def vector(section, fields):
    return literal(vector_values(section, fields))


# An avatar without shadow-mask textures has no vtoon_shadow png: the Legacy writes it only when one exists and the shader then leaves the term
# out, which is what a white map does here (ig_amandatownley, Shinra Urbis Vortex, is one of them).
NEUTRAL_SHADOW = (255, 255, 255, 255)


def shadow_image(profiles, ped_name, size=(4, 4)):
    path = profiles / f"vtoon_shadow_{ped_name}.png"
    if path.is_file():
        return Image.open(path).convert("RGBA")
    return Image.new("RGBA", size, NEUTRAL_SHADOW)


def profile_folder(ped):
    # --no-deploy leaves the matching INI and masks beside the atlas; a full build writes them to the package folder.
    # Both can exist after rebuilding another avatar into the same ped slot, so the newest INI wins: taking the first
    # folder that has the files compiled the previous avatar's materials for the new one.
    found = []
    for name in ("3_textures_gtav", "5_rpf_package"):
        candidate = ped / name
        if (candidate / "GTAVVToon.ini").is_file() and (candidate / "vtoon_profiles").is_dir():
            found.append((candidate / "GTAVVToon.ini").stat().st_mtime_ns)
            found[-1] = (found[-1], candidate)
    if not found:
        raise FileNotFoundError(f"Missing VToon export for {ped}")
    return max(found, key=lambda entry: entry[0])[1]


def resolve_char_section(ini, ped_name):
    """The Char_ section of `ped_name`. A package built again with another character id keeps the section of the earlier build above the new
    one (the builder appends), so when a ped has several sections the last one wins: it is the one the atlas watermark was written for."""
    found = None
    for section in ini.sections():
        if not section.startswith("Char_"):
            continue
        if ini[section].get("name", "").strip() == ped_name:
            found = (section, int(section.split("_", 1)[1]))
    if found is None:
        raise ValueError(f"character {ped_name!r} not found in GTAVVToon.ini")
    return found


# The Legacy writes only the LUT panels an avatar needs (vtoon_feature_mask_lut.attach_feature_mask_half): the LUT alone when it has no feature
# masks and no glitter mask (a Mafuyu), two panels with masks, three with glitter. This bank always has three, and a panel the file lacks is WHITE:
# that is what the Legacy shader READS for it (SampleVToonLut in vtoon_feature_mask_hlsl.hpp returns featureMask = glitterMask = (1, 1, 1, 1) for a
# LUT without those halves), so a material with a MatCap 2nd but no blend mask keeps its full strength. It is not the NEUTRAL_BYTES the writer puts in
# the cells of a multi-panel LUT that have no mask: those are for a panel that exists.
WHITE_PIXEL = (255, 255, 255, 255)


def check_lut_panels(lut):
    if lut.width not in (lut.height, 2 * lut.height, 3 * lut.height):
        raise ValueError(f"expected one, two or three VToon LUT panels, got {lut.size}")


def full_lut_bank(lut):
    """[LUT | feature mask | glitter mask] as one image three panels wide; the panels the file lacks are white, as the Legacy shader reads them."""
    check_lut_panels(lut)
    panel = lut.height
    if lut.width == 3 * panel:
        return lut
    bank = Image.new("RGBA", (3 * panel, panel), WHITE_PIXEL)
    bank.paste(lut, (0, 0))
    return bank


def full_matcap_bank(matcap):
    """[matcap | MatCap 2nd grid] as one image twice as wide as tall. The Legacy writes the matcap alone when no slot uses a MatCap 2nd or a main MatCap
    texture (vtoon_matcap2nd.attach_matcap2nd_grid); the grid it would have written is black, and no slot points at a tile of it (-1), so it is never read."""
    panel = matcap.height
    if matcap.width == 2 * panel:
        return matcap
    if matcap.width != panel:
        raise ValueError(f"expected one or two VToon matcap panels, got {matcap.size}")
    bank = Image.new("RGBA", (2 * panel, panel), (0, 0, 0, 255))
    bank.paste(matcap, (0, 0))
    return bank


def generate(ped, ped_name="player_zero"):
    manifest = json.loads((ped / "3_textures_gtav/atlas_manifest.json").read_text(encoding="utf-8-sig"))
    package = profile_folder(ped)
    ini = configparser.ConfigParser(defaults=INI_DEFAULTS, interpolation=None)
    with (package / "GTAVVToon.ini").open(encoding="utf-8-sig") as stream:
        ini.read_file(stream)
    char_section, char_id = resolve_char_section(ini, ped_name)
    profiles = package / "vtoon_profiles"
    lut = Image.open(profiles / f"vtoon_lut_{ped_name}.png").convert("RGBA")
    shadow = shadow_image(profiles, ped_name)
    check_lut_panels(lut)
    lines = [f"// Generated from {ped_name} (ID {char_id}) Unity export.",
             f"static const uint vtoonCharacterId = {char_id}u;",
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
        if f"Mat_{char_id}_{slot}" not in ini:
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
        values = [vector(ini[f"Mat_{char_id}_{slot}"] if f"Mat_{char_id}_{slot}" in ini else ini[f"Mat_{char_id}_0"], keys) for slot in range(16)]
        lines.append(f"static const float4 preset_{field}[] = {{" + ",\n".join(values) + "};")
    lines.extend(["VToonMaterialData Profile(uint slot) {", "    VToonMaterialData m = (VToonMaterialData)0;"])
    lines.extend(f"    m.{field} = preset_{field}[slot];" for field in FIELDS)
    lines.extend(["    return m;", "}"])
    bump_val = float(manifest.get("shader_bumpiness", 0.0) or 0.0)
    normal_path = resolve_normal_path(ped, manifest)
    has_real_normal = is_non_flat_normal(normal_path) if (normal_path and bump_val > 0.01) else False
    bump2nd_path = resolve_bump2nd_path(package, ini, char_section)
    lines.append(f"static const float vtoonMainBumpiness = {(bump_val if has_real_normal else 0.0):.7f};")
    lines.append(f"static const uint vtoonHasBump2nd = {1 if bump2nd_path else 0};")
    print(f"Ped {ped_name} (ID {char_id}) slots", slots, "normal=", normal_path.name if has_real_normal else "flat",
          "bump2nd=", bump2nd_path.name if bump2nd_path else "none")
    return "\n".join(lines) + "\n"


def resolve_normal_path(ped, manifest):
    raw_normal = str(manifest.get("normal_png") or "").strip()
    if raw_normal:
        direct = Path(raw_normal)
        if direct.is_file():
            return direct
        local = ped / "3_textures_gtav" / "textures" / direct.name
        if local.is_file():
            return local
    return None


def is_non_flat_normal(normal_path):
    with Image.open(normal_path) as normal_img:
        extrema = normal_img.convert("RGB").getextrema()
    return any(high - low > 4 for low, high in extrema[:2])


def resolve_bump2nd_path(package, ini, char_section="Char_1"):
    if char_section not in ini:
        return None
    rel_raw = ini[char_section].get("bump2nd_png", "").strip().replace("\\", "/")
    if not rel_raw:
        return None
    candidate = package / rel_raw
    if candidate.is_file():
        return candidate
    return None


def normal_blob(ped, manifest):
    """Bytes of one character's VToon main normal map (neutral 4x4 when flat or disabled)."""
    bump_val = float(manifest.get("shader_bumpiness", 0.0) or 0.0)
    normal_path = resolve_normal_path(ped, manifest)
    if normal_path and bump_val > 0.01 and is_non_flat_normal(normal_path):
        with Image.open(normal_path) as normal_img:
            rgba = normal_img.convert("RGBA")
            if rgba.width > 1024 or rgba.height > 1024:
                scale_dim = min(rgba.width, 1024)
                rgba = rgba.resize((scale_dim, scale_dim), Image.Resampling.LANCZOS)
            return struct.pack("<II", rgba.width, rgba.height) + rgba.tobytes()
    neutral = bytes((128, 128, 255, 255)) * 16
    return struct.pack("<II", 4, 4) + neutral


def write_normal_bin(output_path, ped, manifest):
    output_path.write_bytes(normal_blob(ped, manifest))


def bump2nd_blob(package, ini, char_section="Char_1"):
    """Bytes of one character's VToon secondary normal strip (neutral 4x4 single slice when absent)."""
    strip_path = resolve_bump2nd_path(package, ini, char_section)
    if strip_path:
        with Image.open(strip_path) as strip_img:
            rgba = strip_img.convert("RGBA")
            slice_size = rgba.width
            valid_pow2 = slice_size >= 4 and (slice_size & (slice_size - 1)) == 0
            if valid_pow2 and slice_size <= 1024 and rgba.height % slice_size == 0:
                slice_count = min(rgba.height // slice_size, 255)
                if slice_count >= 2:
                    cropped = rgba.crop((0, 0, slice_size, slice_size * slice_count))
                    return struct.pack("<II", slice_size, slice_count) + cropped.tobytes()
    return struct.pack("<II", 4, 1) + bytes(4 * 4 * 4)


def write_bump2nd_bin(output_path, package, ini, char_section="Char_1"):
    output_path.write_bytes(bump2nd_blob(package, ini, char_section))


MAX_EMISSION_EFFECTS = 8  # kMaxVToonEmisAnim in the Legacy
EMISSION_FLOATS = 16      # atlas rect, tiling + offset, scroll + rotation, blink


def resolve_emission_path(package, ini, char_section="Char_1"):
    if char_section not in ini:
        return None
    rel_raw = ini[char_section].get("emis_png", "").strip().replace("\\", "/")
    candidate = package / rel_raw if rel_raw else None
    return candidate if candidate and candidate.is_file() else None


def read_emission_effects(ini, char_section="Char_1"):
    """The `emis_anim<n>` lines of one character: up to eight effects of sixteen numbers each (Legacy format)."""
    effects = []
    if char_section not in ini:
        return effects
    for number in range(MAX_EMISSION_EFFECTS):
        raw = ini[char_section].get(f"emis_anim{number}", "").split(";")[0].split("#")[0].strip()
        try:
            values = [float(part) for part in raw.split(",")] if raw else []
        except ValueError:
            values = []  # the Legacy ignores a malformed line too
        if len(values) == EMISSION_FLOATS and all(math.isfinite(value) for value in values):
            effects.extend([[0.0] * EMISSION_FLOATS] * (number - len(effects)))
            effects.append(values)
    return effects


def emission_blob(package, ini, char_section="Char_1"):
    """Blinking / scrolling emission bytes of one character (16 zero bytes when disabled or invalid)."""
    effects = read_emission_effects(ini, char_section)
    strip_path = resolve_emission_path(package, ini, char_section)
    if effects and strip_path:
        with Image.open(strip_path) as strip_img:
            rgba = strip_img.convert("RGBA")
            slice_size = rgba.width
            valid_size = 4 <= slice_size <= 1024 and (slice_size & (slice_size - 1)) == 0
            if valid_size and rgba.height % slice_size == 0 and rgba.height // slice_size >= 2:
                slices = rgba.height // slice_size
                numbers = [value for effect in effects for value in effect]
                numbers += [0.0] * (MAX_EMISSION_EFFECTS * EMISSION_FLOATS - len(numbers))
                payload = struct.pack("<IIII", len(effects), slices, slice_size, 0)
                return payload + struct.pack(f"<{MAX_EMISSION_EFFECTS * EMISSION_FLOATS}f", *numbers) + rgba.tobytes()
    return struct.pack("<IIII", 0, 0, 0, 0)


def write_emission_bin(output_path, package, ini, char_section="Char_1"):
    """Blinking / scrolling emission of one character: header, the numbers of every effect, then the strip slices.

    Layout (little endian): u32 effects, u32 slices, u32 slice size, u32 reserved; 8 x 16 float32 effect numbers; RGBA8
    slices stacked top to bottom (slice 0: R = effect number + 1, G = blend mask; 1..N: the emission maps).
    No effect, or a strip that does not fit, writes the 16 byte header with zeros."""
    output_path.write_bytes(emission_blob(package, ini, char_section))


def materials_without_second_shadow_alpha(ini_path, char_id):
    """How many Mat_<char_id>_<slot> sections of a GTAVVToon.ini have no shadow_2nd_alpha of their own (a package built before the Legacy
    v2.7.7): the generator gives them 1. Read without the defaults, which would make every section look as if it had the key."""
    raw = configparser.ConfigParser(interpolation=None)
    with Path(ini_path).open(encoding="utf-8-sig") as stream:
        raw.read_file(stream)
    return sum(1 for section in raw.sections() if section.startswith(f"Mat_{char_id}_") and not raw.has_option(section, "shadow_2nd_alpha"))


def _emit_char_block(ped, ped_name):
    manifest = json.loads((ped / "3_textures_gtav/atlas_manifest.json").read_text(encoding="utf-8-sig"))
    package = profile_folder(ped)
    ini = configparser.ConfigParser(defaults=INI_DEFAULTS, interpolation=None)
    with (package / "GTAVVToon.ini").open(encoding="utf-8-sig") as stream:
        ini.read_file(stream)
    char_section, char_id = resolve_char_section(ini, ped_name)
    profiles = package / "vtoon_profiles"
    lut = Image.open(profiles / f"vtoon_lut_{ped_name}.png").convert("RGBA")
    check_lut_panels(lut)
    bump_val = float(manifest.get("shader_bumpiness", 0.0) or 0.0)
    normal_path = resolve_normal_path(ped, manifest)
    has_real_normal = is_non_flat_normal(normal_path) if (normal_path and bump_val > 0.01) else False
    bump2nd_path = resolve_bump2nd_path(package, ini, char_section)
    light0_values = vector_values(ini["Global"], "daylight_scale min_world_lum max_world_lum sun_soft_cap")
    light1_values = vector_values(ini["Global"], "ambient_boost shadow_scale")
    avatar_name = avatar_name_of(ped, ped_name)
    restore = skin_hue_restore(ini, avatar_name, ped_name)
    if restore != 1.0:  # the log says who got the setting (an avatar name that does not match the table exactly gets the full restoration without a word)
        print(f"Ped {ped_name}: skin_hue_restore = {restore} (avatar {avatar_name!a})")
    light1_values[2] = 1.0 - restore  # charLight1.z: how much of the restoration of the skin tone this avatar does NOT get (0 = all of it)
    light0, light1 = literal(light0_values), literal(light1_values)
    presets, preset_values = {}, {}
    for field, keys in FIELDS.items():
        rows = [vector_values(ini[f"Mat_{char_id}_{slot}"] if f"Mat_{char_id}_{slot}" in ini else ini[f"Mat_{char_id}_0"], keys)
                for slot in range(16)]
        preset_values[field] = rows
        presets[field] = [literal(row) for row in rows]
    print(f"Ped {ped_name} (ID {char_id}) normal=", normal_path.name if has_real_normal else "flat",
          "bump2nd=", bump2nd_path.name if bump2nd_path else "none")
    without_alpha = materials_without_second_shadow_alpha(package / "GTAVVToon.ini", char_id)
    if without_alpha:
        print(f"Ped {ped_name}: {without_alpha} materials have no shadow_2nd_alpha (the package is older than the Legacy v2.7.7): their 2nd shadow "
              "stays at full strength; build the avatar again from Unity so it follows the lilToon alpha")
    return {
        "ped": ped, "ped_name": ped_name, "char_section": char_section, "char_id": char_id,
        "package": package, "ini": ini, "manifest": manifest,
        "light0": light0, "light1": light1, "light0_values": light0_values, "light1_values": light1_values,
        "preset_values": preset_values,
        "main_bump": bump_val if has_real_normal else 0.0,
        "has_bump2nd": 1 if bump2nd_path else 0,
        "presets": presets,
    }


def _append_panel_bank(out_stream, package_dir, resolved_ped):
    panels = package_dir / "vtoon_profiles"
    for kind, size in (("lut", (1536, 512)), ("shadow", (2048, 2048)), ("matcap", (1024, 512))):
        if kind == "shadow":
            rgba = shadow_image(panels, resolved_ped, size)
            if rgba.size != size:
                raise ValueError(f"{kind}: expected {size}, got {rgba.size}")
            out_stream.write(rgba.tobytes())
            continue
        with Image.open(panels / f"vtoon_{kind}_{resolved_ped}.png") as img:
            rgba = img.convert("RGBA")
            if kind == "lut":
                rgba = full_lut_bank(rgba)
            elif kind == "matcap":
                rgba = full_matcap_bank(rgba)
            if rgba.size != size:
                raise ValueError(f"{kind}: expected {size}, got {img.size}")
            out_stream.write(rgba.tobytes())


def _write_vmc2_container(output_path, blobs):
    header_size = 8 + len(blobs) * 8
    header = bytearray(struct.pack("<II", 0x32434D56, len(blobs)))
    cursor = header_size
    for blob in blobs:
        header.extend(struct.pack("<II", cursor, len(blob)))
        cursor += len(blob)
    with output_path.open("wb") as stream:
        stream.write(header)
        for blob in blobs:
            stream.write(blob)


PROFILE_MAGIC = 0x31445056  # "VPD1"
PROFILE_SLOTS = 16
PROFILE_HEADER_WORDS = 16
MAX_PROFILE_BANKS = 24  # the panels of 24 avatars are 504 MB: the most one raw buffer view (2^27 words) holds
DATA_FILES = ("vtoon_panels.bin", "vtoon_normal.bin", "vtoon_bump2nd.bin", "vtoon_emission.bin")


def panel_bank_digest(package_dir, resolved_ped):
    """SHA-256 of the normalized LUT, shadow and matcap panels of one bank (independent of ped filename)."""
    panels = Path(package_dir) / "vtoon_profiles"
    hasher = hashlib.sha256()
    for kind, size in (("lut", (1536, 512)), ("shadow", (2048, 2048)), ("matcap", (1024, 512))):
        if kind == "shadow":
            rgba = shadow_image(panels, resolved_ped, size)
            if rgba.size != size:
                raise ValueError(f"{kind}: expected {size}, got {rgba.size}")
            hasher.update(rgba.tobytes())
            continue
        with Image.open(panels / f"vtoon_{kind}_{resolved_ped}.png") as img:
            rgba = img.convert("RGBA")
            if kind == "lut":
                rgba = full_lut_bank(rgba)
            elif kind == "matcap":
                rgba = full_matcap_bank(rgba)
            if rgba.size != size:
                raise ValueError(f"{kind}: expected {size}, got {img.size}")
            hasher.update(rgba.tobytes())
    return hasher.hexdigest()


def check_char_ids(char_ids, ped_names=None):
    """The ids the game tags avatars with are 1..31 (the Legacy range): 0 would match every untagged ped.
    When `ped_names` is given, variants of the same character (ig_X and cs_X) may share one id; different characters may not."""
    for char_id in char_ids:
        if not 1 <= char_id <= 31:
            raise ValueError(f"character id {char_id} is outside 1..31")
    if ped_names is None:
        if len(set(char_ids)) != len(char_ids):
            raise ValueError(f"two avatars share a character id: {char_ids}")
        return
    if len(ped_names) != len(char_ids):
        raise ValueError("ped_names length does not match char_ids")
    owners = {}
    for ped_name, char_id in zip(ped_names, char_ids):
        base_key = character_key(ped_name)
        previous = owners.get(char_id)
        if previous is not None and previous[0] != base_key:
            raise ValueError(f"different characters share character id {char_id}: {previous[1]} and {ped_name}")
        owners[char_id] = (base_key, ped_name)


def bank_signature(block):
    """Canonical digest of every VToon value and map that goes into one runtime bank (independent of ped filename)."""
    return {
        "global_lighting": (block["light0_values"], block["light1_values"]),
        "material_presets": block["preset_values"],
        "main_bump": float(block["main_bump"]),
        "has_bump2nd": int(block["has_bump2nd"]),
        "panels": panel_bank_digest(block["package"], block["ped_name"]),
        "normal": hashlib.sha256(normal_blob(block["ped"], block["manifest"])).hexdigest(),
        "bump2nd": hashlib.sha256(bump2nd_blob(block["package"], block["ini"], block["char_section"])).hexdigest(),
        "emission": hashlib.sha256(emission_blob(block["package"], block["ini"], block["char_section"])).hexdigest(),
        "fur": hashlib.sha256(fur_slices(fur_strip_path(block["package"], block["ped_name"]))[0]).hexdigest(),
    }


def deduplicate_bank_blocks(blocks):
    """Keep one bank block per distinct character id (the first one). Different characters sharing an id, or variants of
    the same character whose VToon profile/panel data disagree, are refused with ValueError."""
    check_char_ids([int(blk["char_id"]) for blk in blocks], [blk["ped_name"] for blk in blocks])
    unique, kept_by_id, sig_by_id = [], {}, {}
    for blk in blocks:
        char_id = int(blk["char_id"])
        if char_id not in kept_by_id:
            kept_by_id[char_id] = blk
            unique.append(blk)
            continue
        first = kept_by_id[char_id]
        if char_id not in sig_by_id:
            sig_by_id[char_id] = bank_signature(first)
        other_sig = bank_signature(blk)
        diff = [part for part, value in sig_by_id[char_id].items() if other_sig[part] != value]
        if diff:
            raise ValueError(
                f"{first['ped_name']} and {blk['ped_name']} share character id {char_id} "
                f"but have different VToon data ({', '.join(diff)}); rebuild both from the same avatar"
                + ("; the lighting values of the two must match: check the [Global] keys of the two GTAVVToon.ini (skin_hue_restore included) and the avatar_name of the two 2_blender build manifests" if "global_lighting" in diff else "")
            )
    return unique


# VToonTrace_fur.bin: the lilToon Fur parameter and noise slices of every avatar that has them (vtoon_fur.py writes one strip PNG per avatar).
# 512-byte header (0 magic "VFR1", 1 banks, 2 slice size, 3 reserved, then per bank from word 16: byte offset, slice count, character id, reserved) and then
# the slices as raw RGBA8, slice after slice. A bank with no fur has slice count 0. Size and CRC32 of the file ride in profile header words 12, 13.
FUR_MAGIC = 0x31524656
FUR_SLICE_SIZE = 512
FUR_HEADER_BYTES = 512
FUR_PARAM_SLICES = 4
FUR_MAX_SLICES = 254
FUR_MIP_LEVELS = 9        # the noise slices also carry levels 1..9 (512 down to 1), R only kept as RGBA8, so far fur stays an average
FUR_MIP_BYTES = 4 * sum((FUR_SLICE_SIZE >> level) ** 2 for level in range(1, FUR_MIP_LEVELS + 1))  # 349524
FUR_MAX_BYTES = 512 << 20  # the ASI refuses a profile file whose fur size is above this, which would switch the whole VToon off


def fur_strip_path(package, ped_name):
    return Path(package) / "vtoon_profiles" / f"vtoon_fur_{ped_name}.png"


def fur_slices(strip_path):
    """The strip of one avatar as raw RGBA8 slices, or (b"", 0) when it has none."""
    strip_path = Path(strip_path)
    if not strip_path.is_file():
        return b"", 0
    image = Image.open(strip_path).convert("RGBA")
    if image.width != FUR_SLICE_SIZE or image.height % FUR_SLICE_SIZE:
        raise ValueError(f"fur strip {strip_path.name} is {image.size}, expected {FUR_SLICE_SIZE} wide and a whole number of slices")
    slices = image.height // FUR_SLICE_SIZE
    if not FUR_PARAM_SLICES < slices <= FUR_MAX_SLICES:
        raise ValueError(f"fur strip {strip_path.name} has {slices} slices, expected {FUR_PARAM_SLICES + 1} to {FUR_MAX_SLICES}")
    return image.tobytes(), slices


def fur_noise_mips(raw, slices):
    """The mip chains (levels 1..9, box filtered like the GPU would) of the noise slices of one avatar, one chain after the other."""
    out = bytearray()
    slice_bytes = FUR_SLICE_SIZE * FUR_SLICE_SIZE * 4
    for index in range(FUR_PARAM_SLICES, slices):
        # only R is read; averaging it alone keeps a transparent alpha from zeroing the colour channel the way RGBA reduction would
        level = Image.frombytes("RGBA", (FUR_SLICE_SIZE, FUR_SLICE_SIZE), raw[index * slice_bytes:(index + 1) * slice_bytes]).getchannel("R")
        for _ in range(FUR_MIP_LEVELS):
            level = level.reduce(2)
            out += level.convert("RGBA").tobytes()
    return bytes(out)


def fur_blob(blocks):
    """VToonTrace_fur.bin for the avatars of `blocks` (in bank order), or b"" when none of them has fur."""
    if len(blocks) > MAX_PROFILE_BANKS:
        raise ValueError(f"1 to {MAX_PROFILE_BANKS} avatars per build, got {len(blocks)}")
    entries, payload = [], bytearray()
    for blk in blocks:
        raw, slices = fur_slices(fur_strip_path(blk["package"], blk["ped_name"]))
        start = FUR_HEADER_BYTES + len(payload)
        entries.append((start if slices else 0, slices, int(blk["char_id"]) if slices else 0, start + len(raw) if slices else 0))
        payload += raw
        if slices:
            payload += fur_noise_mips(raw, slices)
    if FUR_HEADER_BYTES + len(payload) > FUR_MAX_BYTES:
        raise ValueError(f"the fur of these avatars is {(FUR_HEADER_BYTES + len(payload)) >> 20} MiB, the limit is {FUR_MAX_BYTES >> 20} MiB: use fewer fur avatars per build")
    if not payload:
        return b""
    head = bytearray(FUR_HEADER_BYTES)
    struct.pack_into("<4I", head, 0, FUR_MAGIC, len(blocks), FUR_SLICE_SIZE, 0)
    for bank, (offset, slices, char_id, mip_offset) in enumerate(entries):
        struct.pack_into("<4I", head, 64 + 16 * bank, offset, slices, char_id, mip_offset)
    return bytes(head) + bytes(payload)


def profile_block_words():
    """One avatar: light0, light1, bumpiness (4 floats each) then, slot by slot, every preset field (a slot's 29 vectors are contiguous)."""
    return 12 + len(FIELDS) * PROFILE_SLOTS * 4


def profiles_blob(blocks, data, fur=b""):
    """The runtime profile file the ASI reads (vtoon_profile_data.hlsli reads it from the GPU): everything that used to be baked into the
    shaders per avatar. `data` holds the bytes of the four panel files in DATA_FILES order; their size and CRC32 go in the header so the ASI
    refuses a set of files that do not belong together."""
    if not 1 <= len(blocks) <= MAX_PROFILE_BANKS:
        raise ValueError(f"1 to {MAX_PROFILE_BANKS} avatars per build, got {len(blocks)}")
    if len(data) != len(DATA_FILES):
        raise ValueError(f"expected the {len(DATA_FILES)} panel files {DATA_FILES}, got {len(data)}")
    check_char_ids([int(blk["char_id"]) for blk in blocks])
    header = [PROFILE_MAGIC, len(blocks), len(FIELDS), PROFILE_SLOTS]
    header += [len(blob) for blob in data] + [zlib.crc32(blob) & 0xFFFFFFFF for blob in data]
    header += [len(fur), (zlib.crc32(fur) & 0xFFFFFFFF) if fur else 0, 0, 0]  # words 12, 13: the optional fur file
    out = bytearray(struct.pack("<16I", *header))
    char_ids = [int(blk["char_id"]) for blk in blocks]
    out += struct.pack(f"<{len(char_ids)}I", *char_ids) + bytes(4 * (-len(char_ids) % 4))
    for blk in blocks:
        if not math.isfinite(float(blk["main_bump"])):
            raise ValueError("non-finite bumpiness")
        floats = list(blk["light0_values"]) + list(blk["light1_values"]) + [float(blk["main_bump"]), 0.0, 0.0, 0.0]
        for slot in range(PROFILE_SLOTS):
            for field in FIELDS:
                floats += blk["preset_values"][field][slot]
        if len(floats) != profile_block_words():
            raise ValueError("profile block size mismatch")
        out += struct.pack(f"<{len(floats)}f", *floats)
    return bytes(out)


def write_profiles_bin(output, blocks):
    """Writes vtoon_profiles.bin beside the four panel files it describes (they must exist already)."""
    data = [output.with_name(name).read_bytes() for name in DATA_FILES]
    fur_file = output.with_name("vtoon_fur.bin")
    blob = profiles_blob(blocks, data, fur_file.read_bytes() if fur_file.is_file() else b"")
    output.with_name("vtoon_profiles.bin").write_bytes(blob)
    return blob


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("ped", type=Path)
    cli.add_argument("output", type=Path, help="the bank-0 preview profile (vtoon_lit.hlsl); the runtime files are written beside it")
    cli.add_argument("--ped-name", default="", help="GTA ped name (defaults to ped directory name or player_zero)")
    cli.add_argument("--extra-ped", action="append", default=[], help="Extra ped as <path>::<ped_name>")
    args = cli.parse_args()
    resolved_ped = args.ped_name.strip()
    if not resolved_ped:
        if args.ped.name.startswith(("player_", "ig_", "cs_", "csb_", "u_")):
            resolved_ped = args.ped.name
        else:
            resolved_ped = "player_zero"
    entries = [(args.ped, resolved_ped)]
    for spec in args.extra_ped:
        if "::" not in spec:
            raise ValueError(f"--extra-ped expects <path>::<ped_name>, got {spec!r}")
        raw_path, raw_name = spec.rsplit("::", 1)
        entries.append((Path(raw_path), raw_name.strip()))
    blocks = deduplicate_bank_blocks([_emit_char_block(ped, name) for ped, name in entries])
    if not 1 <= len(blocks) <= MAX_PROFILE_BANKS:
        raise ValueError(f"1 to {MAX_PROFILE_BANKS} distinct character banks per build, got {len(blocks)}")
    check_char_ids([int(blk["char_id"]) for blk in blocks])  # before any output file is touched
    # vtoon_lit.hlsl (a development preview mode) still bakes the first avatar; the shipped passes read vtoon_profiles.bin at run time
    args.output.write_text(generate(entries[0][0], entries[0][1]), encoding="utf-8")
    with args.output.with_name("vtoon_panels.bin").open("wb") as output:
        for blk in blocks:
            _append_panel_bank(output, blk["package"], blk["ped_name"])
    normal_blobs = [normal_blob(blk["ped"], blk["manifest"]) for blk in blocks]
    bump2nd_blobs = [bump2nd_blob(blk["package"], blk["ini"], blk["char_section"]) for blk in blocks]
    emission_blobs = [emission_blob(blk["package"], blk["ini"], blk["char_section"]) for blk in blocks]
    _write_vmc2_container(args.output.with_name("vtoon_normal.bin"), normal_blobs)
    _write_vmc2_container(args.output.with_name("vtoon_bump2nd.bin"), bump2nd_blobs)
    _write_vmc2_container(args.output.with_name("vtoon_emission.bin"), emission_blobs)
    fur_data = fur_blob(blocks)
    fur_target = args.output.with_name("vtoon_fur.bin")
    if fur_data:
        fur_target.write_bytes(fur_data)
    else:
        fur_target.unlink(missing_ok=True)  # a stale file of an earlier build would not match the profile header
    write_profiles_bin(args.output, blocks)
