"""Bake the current Michael fixture into the Gen9 shader without a runtime INI dependency."""
import argparse
import configparser
import hashlib
import json
import math
import struct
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


# Older exports lack some keys: a missing key reads as "feature off" instead of a KeyError.
INI_DEFAULTS = {"matcap_tile": "-1", "outline_color": "0, 0, 0", "outline_width": "0",
                "gem_env_contrast": "0", "gem_particle_loop": "0", "gem_chromatic": "0", "gem_particle_strength": "0"}


def vector(section, fields):
    vals = [float(component) for field in fields.split() for component in section[field].split(",")]
    if len(vals) > 4:
        raise ValueError(fields)
    return literal(vals + [0.0] * (4 - len(vals)))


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
    for section in ini.sections():
        if not section.startswith("Char_"):
            continue
        if ini[section].get("name", "").strip() == ped_name:
            char_id = int(section.split("_", 1)[1])
            return section, char_id
    raise ValueError(f"character {ped_name!r} not found in GTAVVToon.ini")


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
    if lut.width not in (2 * lut.height, 3 * lut.height):
        raise ValueError(f"expected two or three VToon LUT panels, got {lut.size}")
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


def write_normal_bin(output_path, ped, manifest):
    bump_val = float(manifest.get("shader_bumpiness", 0.0) or 0.0)
    normal_path = resolve_normal_path(ped, manifest)
    if normal_path and bump_val > 0.01 and is_non_flat_normal(normal_path):
        with Image.open(normal_path) as normal_img:
            rgba = normal_img.convert("RGBA")
            if rgba.width > 1024 or rgba.height > 1024:
                scale_dim = min(rgba.width, 1024)
                rgba = rgba.resize((scale_dim, scale_dim), Image.Resampling.LANCZOS)
            payload = struct.pack("<II", rgba.width, rgba.height) + rgba.tobytes()
            output_path.write_bytes(payload)
            return
    neutral = bytes((128, 128, 255, 255)) * 16
    output_path.write_bytes(struct.pack("<II", 4, 4) + neutral)


def write_bump2nd_bin(output_path, package, ini, char_section="Char_1"):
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
                    payload = struct.pack("<II", slice_size, slice_count) + cropped.tobytes()
                    output_path.write_bytes(payload)
                    return
    output_path.write_bytes(struct.pack("<II", 4, 1) + bytes(4 * 4 * 4))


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


def write_emission_bin(output_path, package, ini, char_section="Char_1"):
    """Blinking / scrolling emission of one character: header, the numbers of every effect, then the strip slices.

    Layout (little endian): u32 effects, u32 slices, u32 slice size, u32 reserved; 8 x 16 float32 effect numbers; RGBA8
    slices stacked top to bottom (slice 0: R = effect number + 1, G = blend mask; 1..N: the emission maps).
    No effect, or a strip that does not fit, writes the 16 byte header with zeros."""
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
                payload += struct.pack(f"<{MAX_EMISSION_EFFECTS * EMISSION_FLOATS}f", *numbers) + rgba.tobytes()
                output_path.write_bytes(payload)
                return
    output_path.write_bytes(struct.pack("<IIII", 0, 0, 0, 0))


def _emit_char_block(ped, ped_name):
    manifest = json.loads((ped / "3_textures_gtav/atlas_manifest.json").read_text(encoding="utf-8-sig"))
    package = profile_folder(ped)
    ini = configparser.ConfigParser(defaults=INI_DEFAULTS, interpolation=None)
    with (package / "GTAVVToon.ini").open(encoding="utf-8-sig") as stream:
        ini.read_file(stream)
    char_section, char_id = resolve_char_section(ini, ped_name)
    profiles = package / "vtoon_profiles"
    lut = Image.open(profiles / f"vtoon_lut_{ped_name}.png").convert("RGBA")
    if lut.width not in (2 * lut.height, 3 * lut.height):
        raise ValueError(f"expected two or three VToon LUT panels, got {lut.size}")
    bump_val = float(manifest.get("shader_bumpiness", 0.0) or 0.0)
    normal_path = resolve_normal_path(ped, manifest)
    has_real_normal = is_non_flat_normal(normal_path) if (normal_path and bump_val > 0.01) else False
    bump2nd_path = resolve_bump2nd_path(package, ini, char_section)
    light0 = vector(ini["Global"], "daylight_scale min_world_lum max_world_lum sun_soft_cap")
    light1 = vector(ini["Global"], "ambient_boost shadow_scale")
    presets = {}
    for field, keys in FIELDS.items():
        presets[field] = [
            vector(ini[f"Mat_{char_id}_{slot}"] if f"Mat_{char_id}_{slot}" in ini else ini[f"Mat_{char_id}_0"], keys)
            for slot in range(16)
        ]
    print(f"Ped {ped_name} (ID {char_id}) normal=", normal_path.name if has_real_normal else "flat",
          "bump2nd=", bump2nd_path.name if bump2nd_path else "none")
    return {
        "ped": ped, "ped_name": ped_name, "char_section": char_section, "char_id": char_id,
        "package": package, "ini": ini, "manifest": manifest,
        "light0": light0, "light1": light1,
        "main_bump": bump_val if has_real_normal else 0.0,
        "has_bump2nd": 1 if bump2nd_path else 0,
        "presets": presets,
    }


def generate_multi(entries):
    blocks = [_emit_char_block(ped, name) for ped, name in entries]
    if len(blocks) == 1:
        return generate(entries[0][0], entries[0][1])
    lines = [f"// Generated multi-character Gen9 profiles ({len(blocks)} avatars)."]
    lines.append(f"static const uint vtoonCharacterId = {blocks[0]['char_id']}u;")
    lines.append(f"static const uint vtoonCharCount = {len(blocks)}u;")
    lines.append(f"static const float4 lighting0 = {blocks[0]['light0']};")
    lines.append(f"static const float4 lighting1 = {blocks[0]['light1']};")
    lines.append(f"static const float vtoonMainBumpiness = {blocks[0]['main_bump']:.7f};")
    lines.append(f"static const uint vtoonHasBump2nd = {blocks[0]['has_bump2nd']};")
    # Keep bank-0 Region/materialMask/shadowMask/profileIndex for vtoon_lit.hlsl compatibility.
    base_single = generate(entries[0][0], entries[0][1])
    keep = False
    for src_line in base_single.splitlines():
        if src_line.startswith("uint Region("):
            keep = True
        elif src_line.startswith("static const float4 preset_"):
            keep = False
        if keep:
            lines.append(src_line)
    for idx, blk in enumerate(blocks):
        for field in FIELDS:
            lines.append(f"static const float4 preset_c{idx}_{field}[] = {{" + ",\n".join(blk["presets"][field]) + "};")
    lines.append("bool VToonSupportsChar(uint charId) {")
    cond = " || ".join(f"(charId == {blk['char_id']}u)" for blk in blocks)
    lines.append(f"    return {cond};")
    lines.append("}")
    lines.append("uint VToonCharBank(uint charId) {")
    for idx, blk in enumerate(blocks):
        lines.append(f"    if (charId == {blk['char_id']}u) return {idx}u;")
    lines.append("    return 0u;")
    lines.append("}")
    lines.append("float4 VToonLighting0(uint bank) {")
    for idx, blk in enumerate(blocks):
        lines.append(f"    if (bank == {idx}u) return {blk['light0']};")
    lines.append(f"    return {blocks[0]['light0']};")
    lines.append("}")
    lines.append("float4 VToonLighting1(uint bank) {")
    for idx, blk in enumerate(blocks):
        lines.append(f"    if (bank == {idx}u) return {blk['light1']};")
    lines.append(f"    return {blocks[0]['light1']};")
    lines.append("}")
    lines.append("float VToonMainBumpiness(uint bank) {")
    for idx, blk in enumerate(blocks):
        lines.append(f"    if (bank == {idx}u) return {blk['main_bump']:.7f};")
    lines.append(f"    return {blocks[0]['main_bump']:.7f};")
    lines.append("}")
    lines.append("VToonMaterialData ProfileForBank(uint bank, uint slot) {")
    lines.append("    VToonMaterialData m = (VToonMaterialData)0;")
    for idx in range(len(blocks)):
        lines.append(f"    if (bank == {idx}u) {{")
        lines.extend(f"        m.{field} = preset_c{idx}_{field}[slot];" for field in FIELDS)
        lines.append("        return m;")
        lines.append("    }")
    lines.extend(f"    m.{field} = preset_c0_{field}[slot];" for field in FIELDS)
    lines.append("    return m;")
    lines.append("}")
    lines.append("VToonMaterialData Profile(uint slot) { return ProfileForBank(0u, slot); }")
    return "\n".join(lines) + "\n", blocks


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
            if kind == "lut" and rgba.size == (1024, 512):
                padded = Image.new("RGBA", size, (255, 255, 255, 255))
                padded.paste(rgba, (0, 0))
                rgba = padded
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


def build_id(profile_text, blobs):
    """16 hex digits that name one build: the generated profiles (avatars, bank order, material values) and the four panel files."""
    digest = hashlib.sha256(profile_text.encode("utf-8"))
    for blob in blobs:
        digest.update(hashlib.sha256(blob).digest())
    return digest.hexdigest()[:16]


def bank_info_text(bank_count, ident):
    return (
        "// Generated by vtoon_gen9_profiles.py: what the ASI was built for. The panel files must carry the same id and exactly this many banks.\n"
        "#pragma once\n"
        "namespace vtoon_bank_info {\n"
        f"inline constexpr unsigned kExpectedBanks = {int(bank_count)}u;\n"
        f"inline constexpr char kBuildId[] = \"{ident}\";\n"
        "}\n"
    )


def write_bank_info(output, bank_count):
    """Writes vtoon_bank_info.hpp (compiled into the ASI) and vtoon_build.id (shipped beside the panel files) next to the profiles."""
    names = ("vtoon_panels.bin", "vtoon_normal.bin", "vtoon_bump2nd.bin", "vtoon_emission.bin")
    ident = build_id(output.read_text(encoding="utf-8"), [output.with_name(name).read_bytes() for name in names])
    output.with_name("vtoon_bank_info.hpp").write_text(bank_info_text(bank_count, ident), encoding="utf-8")
    output.with_name("vtoon_build.id").write_text(ident, encoding="ascii", newline="")
    return ident


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("ped", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--ped-name", default="", help="GTA ped name (defaults to ped directory name or player_zero)")
    cli.add_argument("--extra-ped", action="append", default=[], help="Extra ped as <path>::<ped_name>")
    args = cli.parse_args()
    resolved_ped = args.ped_name.strip()
    if not resolved_ped:
        if args.ped.name.startswith("player_") or args.ped.name.startswith("ig_") or args.ped.name.startswith("u_"):
            resolved_ped = args.ped.name
        else:
            resolved_ped = "player_zero"
    entries = [(args.ped, resolved_ped)]
    for spec in args.extra_ped:
        if "::" not in spec:
            raise ValueError(f"--extra-ped expects <path>::<ped_name>, got {spec!r}")
        raw_path, raw_name = spec.rsplit("::", 1)
        entries.append((Path(raw_path), raw_name.strip()))
    if len(entries) == 1:
        package_dir = profile_folder(args.ped)
        ini_cfg = configparser.ConfigParser(defaults=INI_DEFAULTS, interpolation=None)
        with (package_dir / "GTAVVToon.ini").open(encoding="utf-8-sig") as stream:
            ini_cfg.read_file(stream)
        char_section, char_id = resolve_char_section(ini_cfg, resolved_ped)
        single_text = generate(args.ped, resolved_ped)
        single_text += (
            f"\nbool VToonSupportsChar(uint charId) {{ return charId == {char_id}u; }}\n"
            "uint VToonCharBank(uint charId) { return 0u; }\n"
            "float4 VToonLighting0(uint bank) { return lighting0; }\n"
            "float4 VToonLighting1(uint bank) { return lighting1; }\n"
            "float VToonMainBumpiness(uint bank) { return vtoonMainBumpiness; }\n"
            "VToonMaterialData ProfileForBank(uint bank, uint slot) { return Profile(slot); }\n"
        )
        args.output.write_text(single_text, encoding="utf-8")
        manifest_data = json.loads((args.ped / "3_textures_gtav/atlas_manifest.json").read_text(encoding="utf-8-sig"))
        with args.output.with_name("vtoon_panels.bin").open("wb") as output:
            _append_panel_bank(output, package_dir, resolved_ped)
        write_normal_bin(args.output.with_name("vtoon_normal.bin"), args.ped, manifest_data)
        write_bump2nd_bin(args.output.with_name("vtoon_bump2nd.bin"), package_dir, ini_cfg, char_section)
        write_emission_bin(args.output.with_name("vtoon_emission.bin"), package_dir, ini_cfg, char_section)
        write_bank_info(args.output, 1)
    else:
        multi_text, blocks = generate_multi(entries)
        args.output.write_text(multi_text, encoding="utf-8")
        with args.output.with_name("vtoon_panels.bin").open("wb") as output:
            for blk in blocks:
                _append_panel_bank(output, blk["package"], blk["ped_name"])
        normal_blobs, bump2nd_blobs, emission_blobs = [], [], []
        for idx, blk in enumerate(blocks):
            tmp_norm = args.output.with_name(f"_norm_{idx}.tmp")
            tmp_b2 = args.output.with_name(f"_b2_{idx}.tmp")
            write_normal_bin(tmp_norm, blk["ped"], blk["manifest"])
            write_bump2nd_bin(tmp_b2, blk["package"], blk["ini"], blk["char_section"])
            tmp_emis = args.output.with_name(f"_emis_{idx}.tmp")
            write_emission_bin(tmp_emis, blk["package"], blk["ini"], blk["char_section"])
            emission_blobs.append(tmp_emis.read_bytes())
            tmp_emis.unlink(missing_ok=True)
            normal_blobs.append(tmp_norm.read_bytes())
            bump2nd_blobs.append(tmp_b2.read_bytes())
            tmp_norm.unlink(missing_ok=True)
            tmp_b2.unlink(missing_ok=True)
        _write_vmc2_container(args.output.with_name("vtoon_normal.bin"), normal_blobs)
        _write_vmc2_container(args.output.with_name("vtoon_bump2nd.bin"), bump2nd_blobs)
        _write_vmc2_container(args.output.with_name("vtoon_emission.bin"), emission_blobs)
        write_bank_info(args.output, len(blocks))
