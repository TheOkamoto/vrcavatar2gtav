"""
vtoon_profile_helper.py
=======================
Generate VToon character shader profiles, UV-region material LUTs, MatCaps,
8x4 mip0 texture watermark stamps, and multi-character `GTAVVToon.ini` files
from Unity `lilToon` material (.mat) properties.
"""

from pathlib import Path
import re
import shutil
import threading

import numpy as numpy_mod
from PIL import Image

import modular_avatar_yaml_layer as ma_yaml_layer
import vtoon_backlight
import vtoon_bump2nd
import vtoon_emission_anim
import vtoon_feature_mask_lut
import vtoon_fur
import vtoon_glitter
import vtoon_matcap2nd
import vtoon_gem
import vtoon_reflection
import vtoon_rimshade


# Character ids 1..31. The low 4 bits travel in the red channel (steps of 16, as before); the 5th bit in the blue
# channel (16 = low half, 40 = high half). BC1/BC3 keep 5 bits of blue (16 -> 24, 40 -> 41), so a threshold of 32
# tells them apart, and every texture stamped with an id up to 15 keeps decoding to the same id.
MAX_VTOON_CHAR_ID = 31
_WATERMARK_BLUE_LOW = 16
_WATERMARK_BLUE_HIGH = 40
_WATERMARK_BLUE_SPLIT = 32
_WATERMARK_BLUE_MAX = 48

SLOT_CLOTH = 0
SLOT_SKIN = 1
SLOT_FACE = 2
SLOT_EYES = 3
SLOT_HAIR = 4
SLOT_HAIR_ALPHA = 5
SLOT_NAILS = 6
SLOT_METAL = 7
SLOT_TRANSPARENT = 8

# lilToon shader variants that draw an outline (every "*_o.shader" of jp.lilxyzw.liltoon, incl. ltsmulti_o)
LILTOON_OUTLINE_SHADER_GUIDS = frozenset({
    "efa77a80ca0344749b4f19fdd5891cbe", "3b4aa19949601f046a20ca8bdaee929f", "7171688840c632447b22ec14e2bdef7e",
    "3c79b10c7e0b2784aaa4c2f8dd17d55e", "9cf054060007d784394b8b0bb703e441", "c6d605ee23b18fc46903f38c67db701f",
    "5ba517885727277409feada18effa4a6", "67ed0252d63362a4ab23707a720508b7", "9b0c2630b12933248922527d4507cfa9",
    "7e61dbad981ad4f43a03722155db1c6a", "583a88005abb81a4ebbce757b4851a0d", "8cf5267d397b04846856f6d3d9561da0",
    "701268c07d37f5441b25b2cb99fae4b3", "1c12a37046f07ac4486881deaf0187ea", "62df797f407281640a224388953448cc",
    "51b2dee0ab07bd84d8147601ff89e511",
})


def _clamp_unit(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _srgb_to_linear_channel(val: float) -> float:
    clamped = _clamp_unit(val)
    return pow(clamped, 2.2)


def stamp_vtoon_watermark_block(rgba_image: Image.Image, char_id: int) -> Image.Image:
    """Stamp an 8x4 DXT-safe bottom-right signature identifying char_id (1..31)."""
    if char_id < 1 or char_id > MAX_VTOON_CHAR_ID:
        raise ValueError(f"VToon char_id must be in 1..{MAX_VTOON_CHAR_ID}, got {char_id}")
    out_img = rgba_image.convert("RGBA") if rgba_image.mode != "RGBA" else rgba_image.copy()
    width, height = out_img.size
    if width < 16 or height < 16:
        raise ValueError(f"Texture too small for VToon watermark: {width}x{height}")

    arr = numpy_mod.array(out_img, dtype=numpy_mod.uint8)
    # Two adjacent 4x4 BC-aligned solid blocks so DXT1/DXT5 encodes exact signature
    arr[height - 4 : height, width - 8 : width - 4] = [255, 0, 255, 255]
    blue_level = _WATERMARK_BLUE_HIGH if char_id > 15 else _WATERMARK_BLUE_LOW
    arr[height - 4 : height, width - 4 : width] = [(char_id & 15) * 16, 255, blue_level, 255]
    return Image.fromarray(arr, mode="RGBA")


def decode_vtoon_watermark_block(rgba_image: Image.Image) -> int:
    """Read back the 8x4 bottom-right VToon signature; returns 0 if absent."""
    img = rgba_image.convert("RGBA") if rgba_image.mode != "RGBA" else rgba_image
    width, height = img.size
    if width < 16 or height < 16:
        return 0
    arr = numpy_mod.array(img, dtype=numpy_mod.uint8)
    blk0 = arr[height - 2, width - 6]
    blk1 = arr[height - 2, width - 2]
    if blk0[0] >= 210 and blk0[1] <= 45 and blk0[2] >= 210 and blk1[1] >= 210 and blk1[2] <= _WATERMARK_BLUE_MAX:
        decoded = int((int(blk1[0]) + 8) // 16) % 16 + (16 if int(blk1[2]) >= _WATERMARK_BLUE_SPLIT else 0)
        if 1 <= decoded <= MAX_VTOON_CHAR_ID:
            return decoded
    return 0


def _infer_assets_root_from_mat(mat_path: Path) -> Path | None:
    """Locate the enclosing Unity Assets directory for a material path when present."""
    for ancestor in mat_path.parents:
        if ancestor.name.lower() == "assets" and ancestor.is_dir():
            return ancestor
    return None


_PARSED_LILTOON_MAT_CACHE: dict[tuple[str, int, int, str], dict] = {}
_PARSED_LILTOON_MAT_LOCK = threading.Lock()


def _clone_parsed_liltoon_mat(cached_mat: dict) -> dict:
    return {
        "floats": dict(cached_mat.get("floats", {})),
        "colors": dict(cached_mat.get("colors", {})),
        "tex_guids": dict(cached_mat.get("tex_guids", {})),
        "tex_scales": dict(cached_mat.get("tex_scales", {})),
        "tex_offsets": dict(cached_mat.get("tex_offsets", {})),
        "shader_guid": str(cached_mat.get("shader_guid", "")),
    }


def parse_liltoon_mat_file(
    mat_path: Path | str | None,
    assets_root: Path | str | None = None,
    _visited_paths: set[str] | None = None,
) -> dict:
    """Extract lilToon float/color/texture-guid fields, resolving m_Parent inheritance."""
    result = {"floats": {}, "colors": {}, "tex_guids": {}, "tex_scales": {}, "shader_guid": ""}
    if not mat_path:
        return result
    path_obj = Path(mat_path)
    if not path_obj.is_file():
        return result
    result["mat_path"] = str(path_obj)

    resolved_key = str(path_obj.resolve()).lower()
    seen_set = set() if _visited_paths is None else set(_visited_paths)
    if resolved_key in seen_set:
        return result
    seen_set.add(resolved_key)

    cache_key: tuple[str, int, int, str] | None = None
    if _visited_paths is None:
        try:
            stat_info = path_obj.stat()
            root_sig = str(Path(assets_root).resolve()).lower() if assets_root else ""
            cache_key = (resolved_key, int(stat_info.st_mtime_ns), int(stat_info.st_size), root_sig)
            with _PARSED_LILTOON_MAT_LOCK:
                cached_entry = _PARSED_LILTOON_MAT_CACHE.get(cache_key)
            if cached_entry is not None:
                return _clone_parsed_liltoon_mat(cached_entry)
        except OSError:
            cache_key = None

    text = path_obj.read_text(encoding="utf-8", errors="ignore")
    parent_match = re.search(r"m_Parent:\s*\{[^}]*guid:\s*([0-9a-fA-F]{32})", text)
    if parent_match:
        import unity_hair_bake_layer as hair_bake_layer

        root_dir = Path(assets_root) if assets_root else _infer_assets_root_from_mat(path_obj)
        parent_path = hair_bake_layer.resolve_unity_guid(
            parent_match.group(1).lower(),
            path_obj,
            unity_assets_root=root_dir,
        )
        if parent_path and Path(parent_path).is_file():
            result = parse_liltoon_mat_file(parent_path, assets_root=root_dir, _visited_paths=seen_set)

    shader_match = re.search(r"m_Shader:\s*\{[^}]*guid:\s*([0-9a-fA-F]{32})", text)
    if shader_match:
        result["shader_guid"] = shader_match.group(1).lower()

    for float_match in re.finditer(r"^\s*-\s*(_[A-Za-z0-9_]+):\s*([-+]?\d+(?:\.\d+)?)\s*$", text, re.M):
        result["floats"][float_match.group(1)] = float(float_match.group(2))

    color_pat = re.compile(
        r"^\s*-\s*(_[A-Za-z0-9_]+):\s*\{r:\s*([-+]?\d+(?:\.\d+)?),\s*g:\s*([-+]?\d+(?:\.\d+)?),\s*b:\s*([-+]?\d+(?:\.\d+)?),\s*a:\s*([-+]?\d+(?:\.\d+)?)\}",
        re.M,
    )
    for col_match in color_pat.finditer(text):
        result["colors"][col_match.group(1)] = (
            float(col_match.group(2)),
            float(col_match.group(3)),
            float(col_match.group(4)),
            float(col_match.group(5)),
        )

    tex_block_pat = re.compile(
        r"^\s*-\s*(_[A-Za-z0-9_]+):\s*\n\s*m_Texture:\s*\{[^}]*guid:\s*([0-9a-fA-F]{32})",
        re.M,
    )
    for tex_match in tex_block_pat.finditer(text):
        result["tex_guids"][tex_match.group(1)] = tex_match.group(2).lower()

    # Texture tiling (m_Scale), e.g. the Normal Map 2nd repeat count
    tex_scale_pat = re.compile(
        r"^\s*-\s*(_[A-Za-z0-9_]+):\s*\n\s*m_Texture:\s*\{[^}]*\}\s*\n\s*m_Scale:\s*\{x:\s*([-+.\deE]+),\s*y:\s*([-+.\deE]+)\}",
        re.M,
    )
    for scale_match in tex_scale_pat.finditer(text):
        try:
            result.setdefault("tex_scales", {})[scale_match.group(1)] = (float(scale_match.group(2)), float(scale_match.group(3)))
            offset = re.compile(r"\s*m_Offset:\s*\{x:\s*([-+.\deE]+),\s*y:\s*([-+.\deE]+)\}").match(text, scale_match.end())
            if offset:
                result.setdefault("tex_offsets", {})[scale_match.group(1)] = (float(offset.group(1)), float(offset.group(2)))
        except ValueError:
            pass

    if cache_key is not None:
        with _PARSED_LILTOON_MAT_LOCK:
            _PARSED_LILTOON_MAT_CACHE[cache_key] = _clone_parsed_liltoon_mat(result)

    return result


def compute_material_gloss_metrics(parsed_mat: dict | None, slot_type: int) -> dict:
    """Derive generic PBR/VToon specular, smoothness, MatCap, and bump weights from Unity `.mat` flags."""
    floats = (parsed_mat or {}).get("floats", {})
    colors = (parsed_mat or {}).get("colors", {})
    tex_guids = (parsed_mat or {}).get("tex_guids", {})
    use_reflection = floats.get("_UseReflection", 0.0) >= 0.5
    use_specular = (
        floats.get("_UseSpecular", 0.0) >= 0.5
        or floats.get("_Specular", 0.0) >= 0.5
        or floats.get("_SpecularMode", 0.0) >= 0.5
    )
    metallic_val = _clamp_unit(effective_metallic(floats))
    raw_smooth = max(float(floats.get("_Smoothness", 0.0)), float(floats.get("_Glossiness", 0.0)))
    has_smooth_tex = bool(tex_guids.get("_SmoothnessTex") or tex_guids.get("_SpecGlossMap") or tex_guids.get("_MetallicGlossMap"))
    eff_smooth = raw_smooth if (raw_smooth > 0.04 or not (use_reflection or use_specular or has_smooth_tex)) else 0.62
    eff_smooth = _clamp_unit(max(eff_smooth, 0.72 if metallic_val >= 0.35 else eff_smooth))
    matcap_blend_mode = int(round(float(floats.get("_MatCapBlendMode", 1.0))))
    matcap_blend_amt = max(0.0, float(floats.get("_MatCapBlend", 1.0)))
    matcap_alpha = _clamp_unit((colors.get("_MatCapColor") or (1.0, 1.0, 1.0, 0.5))[3])
    cloth_mode_valid = (slot_type != SLOT_CLOTH) or (matcap_blend_mode in (1, 2))
    # MatCap follows the original material: a surface role never adds one the author left off (or never had)
    matcap_on = floats.get("_UseMatCap", 0.0) >= 0.5 or floats.get("_MatcapEnable", 0.0) >= 0.5
    use_matcap_add = (
        floats.get("_UseMatCap", 0.0) >= 0.5
        and matcap_blend_mode != 3
        and cloth_mode_valid
        and bool(tex_guids.get("_MatCapTex"))
        and (matcap_blend_amt * matcap_alpha) >= 0.015
    )
    use_bump = floats.get("_UseBumpMap", 0.0) >= 0.5 and bool(tex_guids.get("_BumpMap"))
    bump_scale = min(1.25, max(0.0, float(floats.get("_BumpScale", 0.5)))) if use_bump else 0.0
    spec_blur = _clamp_unit(floats.get("_SpecularBlur", 0.25))
    use_aniso = floats.get("_UseAnisotropy", 0.0) >= 0.5
    tan_width = max(0.01, min(1.0, float(floats.get("_AnisotropyTangentWidth", 1.0))))
    bitan_width = max(0.01, min(1.0, float(floats.get("_AnisotropyBitangentWidth", 1.0))))
    aniso_strength = (
        round(max(0.0, min(1.0, abs(bitan_width - tan_width) / max(bitan_width, tan_width))), 4)
        if (use_aniso and abs(bitan_width - tan_width) > 0.05)
        else 0.0
    )

    if slot_type in (SLOT_SKIN, SLOT_FACE):
        has_oil = bool(use_matcap_add or use_reflection or use_specular)
        # A face MatCap is a masked eye / lip shine in lilToon, not a sun specular: only body skin turns an oily MatCap
        # into specular (a face sheen in the sun glared and sparkled on the nose)
        matcap_sheen = use_matcap_add and matcap_alpha >= 0.25 and slot_type == SLOT_SKIN
        spec_int = min(0.88, max(0.38, 0.42 + 0.40 * eff_smooth - 0.14 * spec_blur)) if (use_reflection or use_specular or matcap_sheen) else 0.0
        use_matcap_val = 1.0 if use_matcap_add else 0.0
        matcap_weight = _clamp_unit(matcap_blend_amt * matcap_alpha) if use_matcap_add else 0.0
    elif slot_type in (SLOT_CLOTH, SLOT_TRANSPARENT):
        has_gloss_cloth = bool(use_reflection or use_specular or metallic_val >= 0.35)
        has_oil = has_gloss_cloth or (use_matcap_add and matcap_alpha >= 0.12)
        spec_int = min(0.85, max(0.42, 0.40 + 0.42 * eff_smooth)) if has_gloss_cloth else (0.80 if slot_type == SLOT_TRANSPARENT else 0.0)
        use_matcap_val = 1.0 if (use_matcap_add or (slot_type == SLOT_TRANSPARENT and matcap_on)) else 0.0
        if slot_type == SLOT_CLOTH and use_matcap_val > 0.5:
            matcap_weight = 1.0
        else:
            matcap_weight = min(0.75, max(0.20, matcap_blend_amt * matcap_alpha)) if use_matcap_val > 0.5 else 0.0
    else:
        has_oil = bool(use_reflection or use_specular or metallic_val >= 0.35 or use_matcap_add or slot_type in (SLOT_HAIR, SLOT_HAIR_ALPHA, SLOT_NAILS, SLOT_EYES, SLOT_METAL))
        spec_int = 0.75 if slot_type == SLOT_METAL else (0.65 if slot_type in (SLOT_HAIR, SLOT_HAIR_ALPHA, SLOT_NAILS, SLOT_EYES) else 0.0)
        role_draws_matcap = slot_type in (SLOT_HAIR, SLOT_HAIR_ALPHA, SLOT_NAILS, SLOT_EYES, SLOT_METAL) and matcap_on
        use_matcap_val = 1.0 if (use_matcap_add or role_draws_matcap) else 0.0
        matcap_weight = min(0.75, max(0.20, matcap_blend_amt * matcap_alpha)) if use_matcap_val > 0.5 else 0.0

    spec_tile_luma = int(round(pow(max(0.0, min(1.0, spec_int)), 0.5) * 255.0)) if (has_oil and spec_int > 0.01) else (int(round(pow(max(0.25, matcap_weight), 0.5) * 210.0)) if (slot_type in (SLOT_SKIN, SLOT_CLOTH) and use_matcap_add) else 0)
    smooth_tile_luma = int(round(pow(max(0.18, eff_smooth), 0.5) * 240.0)) if spec_tile_luma > 0 else 0
    return {
        "has_gloss": has_oil,
        "specular_intensity": spec_int,
        "smoothness": eff_smooth,
        "use_matcap": use_matcap_val,
        "matcap_weight": matcap_weight,
        "use_bump": use_bump,
        "bump_scale": bump_scale,
        "anisotropy": aniso_strength,
        "spec_tile_luma": spec_tile_luma,
        "smooth_tile_luma": smooth_tile_luma,
    }


def effective_metallic(floats: dict) -> float:
    """_Metallic as the shader applies it: lilToon ignores it while Reflection is off (garments often keep 1.0)."""
    if "_UseReflection" in floats and float(floats.get("_UseReflection", 0.0) or 0.0) < 0.5:
        return 0.0
    return float(floats.get("_Metallic", 0.0) or 0.0)


def material_has_own_matcap(parsed_mat: dict | None) -> bool:
    """lilToon MatCap on with a texture in add / screen mode (the modes VToon draws per pixel from the LUT weight)."""
    floats = (parsed_mat or {}).get("floats", {})
    return (
        floats.get("_UseMatCap", 0.0) >= 0.5
        and bool((parsed_mat or {}).get("tex_guids", {}).get("_MatCapTex"))
        and int(round(float(floats.get("_MatCapBlendMode", 1.0)))) in (1, 2)
    )


def outline_color_from_mat(parsed_mat: dict | None) -> tuple[float, float, float]:
    """
    Linear colour of a lilToon outline: _OutlineColor times _OutlineTex (never times _Color), as lilToon does.

    The VToon pass draws one colour per slot, so the texture contributes the mean of its opaque texels.
    """
    mat = parsed_mat or {}
    colors = mat.get("colors", {})
    raw_col = colors.get("_OutlineColor") or (0.6, 0.56, 0.73, 1.0)
    tint = tuple(_srgb_to_linear_channel(channel_val) for channel_val in raw_col[:3])
    tex_guid = mat.get("tex_guids", {}).get("_OutlineTex", "")
    mat_path = mat.get("mat_path", "")
    if not tex_guid or not mat_path:
        return tint
    import unity_hair_bake_layer

    tex_path = unity_hair_bake_layer.resolve_unity_guid(tex_guid, Path(mat_path))
    if not tex_path or not Path(tex_path).is_file():
        return tint
    try:
        with Image.open(tex_path) as outline_img:
            rgba = numpy_mod.asarray(outline_img.convert("RGBA").resize((256, 256)), dtype=numpy_mod.float32)
    except (OSError, ValueError):
        return tint
    texels = rgba[:, :, :3][rgba[:, :, 3] > 127.0]
    if not len(texels):
        return tint
    if colors.get("_OutlineTexHSVG"):
        texels = unity_hair_bake_layer._apply_liltoon_hsvg(texels, colors["_OutlineTexHSVG"], numpy_mod)
    mean_linear = numpy_mod.power(numpy_mod.clip(texels / 255.0, 0.0, 1.0), 2.2).mean(axis=0)
    return tuple(float(channel_val * texel_val) for channel_val, texel_val in zip(tint, mean_linear))


def outline_fields_from_mat(parsed_mat: dict | None) -> dict:
    """VToon screen-space outline of a lilToon material: linear _OutlineColor and _OutlineWidth (0 = no outline)."""
    floats = (parsed_mat or {}).get("floats", {})
    has_outline = (parsed_mat or {}).get("shader_guid", "") in LILTOON_OUTLINE_SHADER_GUIDS
    return {
        "outline_color": outline_color_from_mat(parsed_mat),
        "outline_width": max(0.0, float(floats.get("_OutlineWidth", 0.08))) if has_outline else 0.0,
    }


def build_vtoon_slot_from_mat(
    parsed_mat: dict | None,
    slot_type: int = SLOT_CLOTH,
    override_params: dict | None = None,
    albedo_color_already_baked: bool = False,
) -> dict:
    """Convert parsed lilToon .mat properties into calibrated VToon slot fields."""
    floats = (parsed_mat or {}).get("floats", {})
    colors = (parsed_mat or {}).get("colors", {})

    def _color_lin(key: str, default_rgb: tuple[float, float, float]) -> tuple[float, float, float]:
        raw_col = colors.get(key)
        if not raw_col:
            return default_rgb
        return (
            _srgb_to_linear_channel(raw_col[0]),
            _srgb_to_linear_channel(raw_col[1]),
            _srgb_to_linear_channel(raw_col[2]),
        )

    # Baked atlas textures already carry lilToneCorrection * _Color, so emit neutral tint (1,1,1)
    # to avoid double-multiplying hair/skin pigments in the runtime shader.
    base_tint = (1.0, 1.0, 1.0) if albedo_color_already_baked else _color_lin("_Color", (1.0, 1.0, 1.0))
    use_shadow = floats.get("_UseShadow", 1.0) >= 0.5
    raw_shadow_col = _color_lin("_ShadowColor", (0.92, 0.80, 0.83)) if use_shadow else (1.0, 1.0, 1.0)
    raw_shadow2_col = _color_lin("_Shadow2ndColor", (0.85, 0.76, 0.84)) if use_shadow else (1.0, 1.0, 1.0)
    author_first_col = raw_shadow_col  # the author's 1st shadow colour, before the skin calibration below may replace it
    # lilToon `_Shadow2ndColor.a` is the strength of the 2nd shadow (alpha 0 switches it off); a material without the property
    # uses the shader default, alpha 1
    shadow2_alpha = float((colors.get("_Shadow2ndColor") or (1.0, 1.0, 1.0, 1.0))[3]) if use_shadow else 1.0
    # the lilToon default (1, 0.1, 0) in linear: the border colour now LIGHTENS the shadow towards the lit colour, per channel
    raw_border_col = _color_lin("_ShadowBorderColor", (1.0, _srgb_to_linear_channel(0.1), 0.0))
    raw_rim_col = _color_lin("_RimColor", (0.72, 0.74, 0.82))
    rim_raw_alpha = (colors.get("_RimColor") or (1, 1, 1, 0.5))[3]
    raw_matcap_col = _color_lin("_MatCapColor", (1.0, 1.0, 1.0))
    matcap_raw_alpha = (colors.get("_MatCapColor") or (1, 1, 1, 0.35))[3]

    shadow_strength = floats.get("_ShadowStrength", 0.85 if use_shadow else 0.0)
    shadow_border = floats.get("_ShadowBorder", 0.50)
    shadow_blur = floats.get("_ShadowBlur", 0.14)
    shadow_2nd_border = floats.get("_Shadow2ndBorder", 0.38)
    shadow_2nd_blur = floats.get("_Shadow2ndBlur", 0.25)
    shadow_border_range = floats.get("_ShadowBorderRange", 0.08 if slot_type in (SLOT_SKIN, SLOT_FACE) else 0.04)
    if not use_shadow or shadow_strength <= 0.01:
        shadow_border_range = 0.0
    shadow_receive = floats.get("_ShadowReceive", 0.75)

    gloss_info = compute_material_gloss_metrics(parsed_mat, slot_type)
    rim_enabled_mat = floats.get("_UseRim", 0.0) >= 0.5
    use_matcap_default = gloss_info["use_matcap"]

    # Calibrated lilToon defaults per surface role
    if slot_type in (SLOT_SKIN, SLOT_FACE):
        # Skin & face: keep explicit low _ShadowStrength (e.g. Mafuyu 0.103, Karin 0.35), cap upper blowout
        shadow_strength = min(0.85, max(0.0, shadow_strength)) if "_ShadowStrength" in floats else (0.50 if use_shadow else 0.0)
        shadow_blur = max(shadow_blur, 0.16)
        # an explicit `_ShadowBorderRange: 0` keeps the border colour inside the blur of the 1st shadow only (lilToon `lns.w` equals
        # `lns.x` then); forcing 0.08 drew a pink band along the terminator, e.g. on the breasts under a camisole, so the 0.08
        # default above only covers a missing value
        if min(raw_shadow_col) > 0.78:
            skin_shadow_col = (0.84, 0.68, 0.69)
            # the 2nd shadow keeps the author's 2nd / 1st relation: left untouched it would end up LIGHTER than the replaced 1st; a 2nd
            # that is not lighter than it in any channel is already what the author made (the Unity colour) and stays as it is
            if any(second > calibrated for calibrated, second in zip(skin_shadow_col, raw_shadow2_col)):
                raw_shadow2_col = tuple(
                    calibrated * min(1.0, second / max(first, 1e-4))
                    for calibrated, first, second in zip(skin_shadow_col, raw_shadow_col, raw_shadow2_col)
                )
            raw_shadow_col = skin_shadow_col
        light_min = max(floats.get("_LightMinLimit", 0.08), 0.20)
        light_max = min(floats.get("_LightMaxLimit", 1.0), 0.78)
        use_rim_default = 1.0 if (rim_enabled_mat and gloss_info["has_gloss"] and rim_raw_alpha >= 0.25) else (0.25 if slot_type == SLOT_SKIN else 0.0)
    elif slot_type == SLOT_EYES:
        shadow_strength = min(shadow_strength, 0.25)
        light_min = max(floats.get("_LightMinLimit", 0.25), 0.48)
        light_max = floats.get("_LightMaxLimit", 1.0)
        use_rim_default = 0.0
    elif slot_type in (SLOT_HAIR, SLOT_HAIR_ALPHA):
        light_min = max(floats.get("_LightMinLimit", 0.10), 0.15)
        light_max = min(floats.get("_LightMaxLimit", 1.0), 0.94)
        raw_shadow2_col = tuple(
            min(raw_shadow_col[channel_idx], raw_shadow2_col[channel_idx])
            for channel_idx in range(3)
        )
        use_rim_default = 1.0 if floats.get("_UseRim", 1.0) >= 0.5 else 0.4
    elif slot_type == SLOT_NAILS:
        light_min = max(floats.get("_LightMinLimit", 0.12), 0.18)
        light_max = min(floats.get("_LightMaxLimit", 1.0), 0.92)
        use_rim_default = 1.0
    elif slot_type == SLOT_METAL:
        light_min = max(floats.get("_LightMinLimit", 0.12), 0.22)
        light_max = min(floats.get("_LightMaxLimit", 1.0), 0.92)
        if material_has_own_matcap(parsed_mat):
            # The author's own MatCap colour and rim switch; the LUT carries this material's MatCap weight
            use_rim_default = 1.0 if rim_enabled_mat else 0.0
        else:
            use_rim_default = 1.0
            if raw_matcap_col == (1.0, 1.0, 1.0):
                raw_matcap_col = (0.80, 0.72, 0.68)
            matcap_raw_alpha = max(matcap_raw_alpha, 0.58)
    elif slot_type == SLOT_TRANSPARENT:
        shadow_strength = min(shadow_strength, 0.15)
        light_min = max(floats.get("_LightMinLimit", 0.30), 0.50)
        light_max = floats.get("_LightMaxLimit", 1.0)
        use_rim_default = 1.0 if floats.get("_UseRim", 0.0) >= 0.5 else 0.55
    else:
        light_min = max(floats.get("_LightMinLimit", 0.06), 0.14)
        light_max = min(floats.get("_LightMaxLimit", 1.0), 0.92)
        use_rim_default = 1.0 if rim_enabled_mat else 0.0

    cull_mode = floats.get("_Cull", 2.0)
    double_sided = 1.0 if cull_mode < 0.5 else 0.0
    spec_val = float(gloss_info["specular_intensity"])
    matcap_weight = float(gloss_info["matcap_weight"]) if use_matcap_default >= 0.5 else min(0.75, max(0.20, matcap_raw_alpha))
    if slot_type == SLOT_METAL and material_has_own_matcap(parsed_mat):
        matcap_weight = 1.0
    rim_blur_val = floats.get("_RimBlur", 0.18)
    rim_fresnel_val = floats.get("_RimFresnelPower", 3.0)
    if slot_type in (SLOT_HAIR, SLOT_HAIR_ALPHA):
        rim_blur_val = max(rim_blur_val, 0.18)
        rim_fresnel_val = max(rim_fresnel_val, 2.2)
        rim_alpha_scale = min(1.0, rim_raw_alpha)
    else:
        rim_alpha_scale = max(0.3, rim_raw_alpha)

    slot_dict = {
        "color": base_tint,
        "cutoff": floats.get("_Cutoff", 0.38 if slot_type == SLOT_HAIR else 0.001),
        "shadow_color": raw_shadow_col,
        "shadow_border": shadow_border,
        "shadow_2nd_color": raw_shadow2_col,
        "shadow_2nd_alpha": min(1.0, max(0.0, shadow2_alpha)),
        "shadow_blur": shadow_blur,
        "shadow_border_color": raw_border_col,
        "shadow_border_range": shadow_border_range,
        "rim_color": tuple(channel_val * rim_alpha_scale for channel_val in raw_rim_col),
        "rim_border": floats.get("_RimBorder", 0.52),
        "matcap_color": (raw_matcap_col[0], raw_matcap_col[1], raw_matcap_col[2], matcap_weight),
        "shadow_strength": shadow_strength if use_shadow else 0.0,
        "shadow_2nd_border": shadow_2nd_border,
        "shadow_2nd_blur": shadow_2nd_blur,
        "shadow_receive": shadow_receive,
        "light_min_limit": light_min,
        "light_max_limit": light_max,
        "rim_blur": rim_blur_val,
        "rim_fresnel": rim_fresnel_val,
        "rim_main_strength": (
            max(floats.get("_RimMainStrength", 0.35), 0.35)
            if slot_type in (SLOT_HAIR, SLOT_HAIR_ALPHA)
            else floats.get("_RimMainStrength", 0.35)
        ),
        "use_rim": use_rim_default,
        "use_matcap": use_matcap_default,
        "matcap_main_strength": float(floats.get("_MatCapMainStrength", 0.0)),
        "matcap_lod": float(floats.get("_MatCapLod", 0.0)),
        "specular_intensity": spec_val,
        "anisotropy": float(gloss_info.get("anisotropy", 0.0)),
        "slot_type": float(slot_type),
        "double_sided": double_sided,
        **outline_fields_from_mat(parsed_mat),
        **shadow_fields_from_mat(parsed_mat),
        **vtoon_rimshade.rim_shade_fields_from_mat(parsed_mat),
        **vtoon_backlight.backlight_fields_from_mat(parsed_mat),
        **vtoon_reflection.reflection_fields_from_mat(parsed_mat),
        **vtoon_gem.gem_fields_from_mat(parsed_mat),
        **vtoon_matcap2nd.matcap2nd_fields_from_mat(parsed_mat),
        **vtoon_glitter.glitter_fields_from_mat(parsed_mat),
    }
    third_col = slot_dict["shadow_3rd_color"]
    if raw_shadow_col != author_first_col and any(third > calibrated for calibrated, third in zip(raw_shadow_col, third_col)):
        # a replaced 1st shadow: a 3rd that would end up lighter than it keeps its relation to it, as the 2nd does; one that is not stays the Unity colour
        slot_dict["shadow_3rd_color"] = tuple(
            calibrated * min(1.0, third / max(first, 1e-4))
            for calibrated, first, third in zip(raw_shadow_col, author_first_col, third_col)
        ) + (third_col[3],)
    if override_params:
        slot_dict.update(override_params)
    return slot_dict


def create_default_studio_matcap(size_px: int = 256) -> Image.Image:
    """Synthesize a smooth anime hair & nail anisotropic angel-ring MatCap texture."""
    coords = numpy_mod.linspace(-1.0, 1.0, size_px, dtype=numpy_mod.float32)
    grid_y, grid_x = numpy_mod.meshgrid(coords, coords, indexing="ij")
    radius_squared = grid_x * grid_x + grid_y * grid_y

    # Soft studio dome glow + crisp curved upper-front angel-ring highlight
    ring_band = numpy_mod.exp(-numpy_mod.square((grid_y + 0.36 - 0.14 * grid_x * grid_x) * 4.2))
    ring_band *= numpy_mod.clip(1.0 - numpy_mod.abs(grid_x) * 0.72, 0.0, 1.0)
    upper_sheen = numpy_mod.exp(-radius_squared * 2.6) * 0.18
    rim_arc = numpy_mod.exp(-numpy_mod.square((numpy_mod.sqrt(numpy_mod.maximum(radius_squared, 1e-5)) - 0.86) * 6.5)) * 0.22

    intensity = numpy_mod.clip(ring_band * 0.82 + upper_sheen + rim_arc, 0.0, 1.0)
    inside_sphere = radius_squared <= 1.02
    intensity = numpy_mod.where(inside_sphere, intensity, 0.0)

    rgb = numpy_mod.stack(
        [
            numpy_mod.clip(intensity * 255.0, 0.0, 255.0),
            numpy_mod.clip(intensity * 252.0, 0.0, 255.0),
            numpy_mod.clip(intensity * 255.0, 0.0, 255.0),
            numpy_mod.full_like(intensity, 255.0),
        ],
        axis=-1,
    ).astype(numpy_mod.uint8)
    return Image.fromarray(rgb, mode="RGBA")


def blender_uv_rect_to_lut_rect(
    u_offset: float,
    v_offset: float,
    u_scale: float,
    v_scale: float,
    slot_id: int,
    shadow_mask: float = 1.0,
    rim_mask: float = 0.5,
    emission_mask: float = 0.0,
    rim_mask_tex: Path | str | None = None,
    rim_mask_second: float = 0.0,
    rim_mask_second_tex: Path | str | None = None,
) -> dict:
    """Convert Blender/manifest bottom-up UV rect into DX top-down LUT region spec."""
    u_min = max(0.0, min(1.0, float(u_offset)))
    u_max = max(u_min, min(1.0, float(u_offset) + float(u_scale)))
    v_top_coord = max(0.0, min(1.0, 1.0 - (float(v_offset) + float(v_scale))))
    v_bottom_coord = max(v_top_coord, min(1.0, 1.0 - float(v_offset)))
    return {
        "u0": u_min,
        "v0": v_top_coord,
        "u1": u_max,
        "v1": v_bottom_coord,
        "slot_id": int(slot_id),
        "shadow_mask": float(shadow_mask),
        "rim_mask": float(rim_mask),
        "emission_mask": float(emission_mask),
        "rim_mask_tex": str(rim_mask_tex) if rim_mask_tex else "",
        "rim_mask_second": float(rim_mask_second),
        "rim_mask_second_tex": str(rim_mask_second_tex) if rim_mask_second_tex else "",
    }


def _sample_region_mask_map(mask_path_raw: str, region_width: int, region_height: int, scale_weight: float) -> numpy_mod.ndarray:
    """Return a [0..1] float32 weighting map for one MatCap/rim mask layer."""
    if mask_path_raw and Path(mask_path_raw).is_file():
        try:
            mask_img = Image.open(mask_path_raw).convert("L").resize(
                (region_width, region_height),
                Image.Resampling.LANCZOS,
            )
            return (numpy_mod.array(mask_img, dtype=numpy_mod.float32) / 255.0) * float(scale_weight)
        except Exception:
            pass
    return numpy_mod.full((region_height, region_width), float(scale_weight), dtype=numpy_mod.float32)


def create_character_lut_image(
    lut_regions: list[dict],
    lut_size: int = 512,
    default_slot: int = 0,
    extra_eye_rects: list[tuple[float, float, float, float]] | None = None,
) -> Image.Image:
    """
    Paint 512x512 UV LUT image (DX top-down V in [0..1]):
      - R = slotId / 15 * 255
      - G = shadowStrengthMask (0..255)
      - B = rim/MatCapMask (0..255)
      - A = emission/eye-protect mask (0..255)
    """
    arr = numpy_mod.zeros((lut_size, lut_size, 4), dtype=numpy_mod.uint8)
    arr[..., 0] = int(round((default_slot / 15.0) * 255.0))
    arr[..., 1] = 240
    arr[..., 2] = 100
    arr[..., 3] = 0

    for region in lut_regions:
        u_min = max(0.0, min(1.0, float(region["u0"])))
        u_max = max(0.0, min(1.0, float(region["u1"])))
        v_min = max(0.0, min(1.0, float(region["v0"])))
        v_max = max(0.0, min(1.0, float(region["v1"])))
        slot_id = max(0, min(15, int(region.get("slot_id", 0))))
        shadow_byte = int(round(_clamp_unit(region.get("shadow_mask", 1.0)) * 255.0))
        rim_primary = _clamp_unit(region.get("rim_mask", 0.5))
        rim_second = _clamp_unit(region.get("rim_mask_second", 0.0))
        emission_byte = int(round(_clamp_unit(region.get("emission_mask", 0.0)) * 255.0))

        px_x0 = max(0, min(lut_size - 1, int(round(u_min * lut_size))))
        px_x1 = max(px_x0 + 1, min(lut_size, int(round(u_max * lut_size))))
        px_y0 = max(0, min(lut_size - 1, int(round(v_min * lut_size))))
        px_y1 = max(px_y0 + 1, min(lut_size, int(round(v_max * lut_size))))

        arr[px_y0:px_y1, px_x0:px_x1, 0] = int(round((slot_id / 15.0) * 255.0))
        arr[px_y0:px_y1, px_x0:px_x1, 1] = shadow_byte
        region_width = max(1, px_x1 - px_x0)
        region_height = max(1, px_y1 - px_y0)
        mask_tex_raw = str(region.get("rim_mask_tex") or "").strip()
        combined_rim = _sample_region_mask_map(mask_tex_raw, region_width, region_height, rim_primary)
        if rim_second > 0.001:
            second_tex_raw = str(region.get("rim_mask_second_tex") or "").strip()
            combined_rim = combined_rim + _sample_region_mask_map(second_tex_raw, region_width, region_height, rim_second)
        arr[px_y0:px_y1, px_x0:px_x1, 2] = numpy_mod.clip(
            numpy_mod.round(numpy_mod.clip(combined_rim, 0.0, 1.0) * 255.0), 0.0, 255.0
        ).astype(numpy_mod.uint8)
        arr[px_y0:px_y1, px_x0:px_x1, 3] = emission_byte

    if extra_eye_rects:
        for eye_u0, eye_v0, eye_u1, eye_v1 in extra_eye_rects:
            px_x0 = max(0, min(lut_size - 1, int(round(eye_u0 * lut_size))))
            px_x1 = max(px_x0 + 1, min(lut_size, int(round(eye_u1 * lut_size))))
            px_y0 = max(0, min(lut_size - 1, int(round(eye_v0 * lut_size))))
            px_y1 = max(px_y0 + 1, min(lut_size, int(round(eye_v1 * lut_size))))
            arr[px_y0:px_y1, px_x0:px_x1, 0] = int(round((SLOT_EYES / 15.0) * 255.0))
            arr[px_y0:px_y1, px_x0:px_x1, 1] = 85
            arr[px_y0:px_y1, px_x0:px_x1, 2] = 180
            arr[px_y0:px_y1, px_x0:px_x1, 3] = 72

    return Image.fromarray(arr, mode="RGBA")

def shadow_fields_from_mat(parsed_mat: dict | None) -> dict:
    """lilToon 3rd shadow (alpha 0 = none), _ShadowMainStrength and _ShadowPostAO of a material for its VToon slot."""
    floats = (parsed_mat or {}).get("floats", {})
    use_shadow = floats.get("_UseShadow", 1.0) >= 0.5
    raw_third = (parsed_mat or {}).get("colors", {}).get("_Shadow3rdColor") or (0.0, 0.0, 0.0, 0.0)
    return {
        "shadow_3rd_color": tuple(_srgb_to_linear_channel(channel_val) for channel_val in raw_third[:3]) + ((float(raw_third[3]) if use_shadow else 0.0),),
        "shadow_3rd_border": floats.get("_Shadow3rdBorder", 0.25),
        "shadow_3rd_blur": floats.get("_Shadow3rdBlur", 0.1),
        "shadow_main_strength": floats.get("_ShadowMainStrength", 0.0) if use_shadow else 0.0,
        "shadow_post_ao": 1.0 if floats.get("_ShadowPostAO", 0.0) >= 0.5 else 0.0,
    }


def shadow_map_fields_from_mat(parsed_mat: dict | None, resolve_tex) -> dict:
    """Shadow-map inputs of one material: AO map (_ShadowBorderMask) with _ShadowAOShift/_ShadowAOShift2 and the
    _ShadowStrengthMask (normal mask type only). `resolve_tex(guid)` returns the texture path or None."""
    floats = (parsed_mat or {}).get("floats", {})
    if floats.get("_UseShadow", 1.0) < 0.5:
        return {}
    tex_guids = (parsed_mat or {}).get("tex_guids", {})
    colors = (parsed_mat or {}).get("colors", {})
    occlusion_guid = tex_guids.get("_ShadowBorderMask")
    strength_guid = tex_guids.get("_ShadowStrengthMask") if floats.get("_ShadowMaskType", 0.0) < 0.5 else None
    occlusion_tex = resolve_tex(occlusion_guid) if occlusion_guid else None
    strength_tex = resolve_tex(strength_guid) if strength_guid else None
    if not occlusion_tex and not strength_tex:
        return {}
    return {
        "occlusion_tex": str(occlusion_tex or ""),
        "occlusion_shift": tuple((colors.get("_ShadowAOShift") or (1.0, 0.0, 1.0, 0.0))[:4]),
        "occlusion_shift2": tuple((colors.get("_ShadowAOShift2") or (1.0, 0.0, 1.0, 0.0))[:2]),
        "strength_tex": str(strength_tex or ""),
    }


def _load_mask_channels(tex_path: str, region_width: int, region_height: int) -> numpy_mod.ndarray | None:
    """Unity texture resized to a region as float RGB in [0..1], linearized when its importer marks it sRGB."""
    try:
        mask_img = Image.open(tex_path).convert("RGB").resize((region_width, region_height), Image.Resampling.LANCZOS)
    except Exception:
        return None
    rgb_val = numpy_mod.asarray(mask_img, dtype=numpy_mod.float32) / 255.0
    meta_path = Path(str(tex_path) + ".meta")
    meta_txt = meta_path.read_text(encoding="utf-8", errors="ignore") if meta_path.is_file() else ""
    if not re.search(r"sRGBTexture:\s*0", meta_txt):
        rgb_val = numpy_mod.where(rgb_val <= 0.04045, rgb_val / 12.92, numpy_mod.power((rgb_val + 0.055) / 1.055, 2.4))
    return rgb_val


def _dilate_into_black(rgb_val: numpy_mod.ndarray, steps: int = 4) -> numpy_mod.ndarray:
    """Grow UV islands a few pixels into the pure-black background of an AO map so filtering at seams stays lit."""
    for _ in range(steps):
        empty = rgb_val.max(axis=-1) < 0.004
        if not empty.any():
            break
        grown = rgb_val.copy()
        for axis_idx, shift_val in ((0, 1), (0, -1), (1, 1), (1, -1)):
            grown = numpy_mod.maximum(grown, numpy_mod.roll(rgb_val, shift_val, axis=axis_idx))
        rgb_val = numpy_mod.where(empty[..., None], grown, rgb_val)
    return rgb_val


def create_character_shadow_image(lut_regions: list[dict], map_size: int = 2048) -> Image.Image | None:
    """Paint the atlas-space lilToon shadow map read by GTAVVToon.asi (t21): RGB = AO map after _ShadowAOShift
    (1st/2nd/3rd shadow light), A = _ShadowStrengthMask. White where a material has neither; None if no material does."""
    arr = numpy_mod.ones((map_size, map_size, 4), dtype=numpy_mod.float32)
    painted = False
    for region in lut_regions:
        occlusion_path = str(region.get("occlusion_tex") or "")
        strength_path = str(region.get("strength_tex") or "")
        if not occlusion_path and not strength_path:
            continue
        px_x0 = max(0, min(map_size - 1, int(round(_clamp_unit(region["u0"]) * map_size))))
        px_x1 = max(px_x0 + 1, min(map_size, int(round(_clamp_unit(region["u1"]) * map_size))))
        px_y0 = max(0, min(map_size - 1, int(round(_clamp_unit(region["v0"]) * map_size))))
        px_y1 = max(px_y0 + 1, min(map_size, int(round(_clamp_unit(region["v1"]) * map_size))))
        size_args = (px_x1 - px_x0, px_y1 - px_y0)
        occlusion_rgb = _load_mask_channels(occlusion_path, *size_args) if occlusion_path else None
        if occlusion_rgb is not None:
            occlusion_rgb = _dilate_into_black(occlusion_rgb)
            shift_first = region.get("occlusion_shift", (1.0, 0.0, 1.0, 0.0))
            shift_second = region.get("occlusion_shift2", (1.0, 0.0))
            scales = numpy_mod.array([shift_first[0], shift_first[2], shift_second[0]], dtype=numpy_mod.float32)
            offsets = numpy_mod.array([shift_first[1], shift_first[3], shift_second[1]], dtype=numpy_mod.float32)
            arr[px_y0:px_y1, px_x0:px_x1, :3] = numpy_mod.clip(occlusion_rgb * scales + offsets, 0.0, 1.0)
            painted = True
        strength_rgb = _load_mask_channels(strength_path, *size_args) if strength_path else None
        if strength_rgb is not None:
            arr[px_y0:px_y1, px_x0:px_x1, 3] = strength_rgb[..., 0]
            painted = True
    if not painted:
        return None
    return Image.fromarray(numpy_mod.round(arr * 255.0).astype(numpy_mod.uint8), mode="RGBA")


DEFAULT_GLOBAL_CONFIG = {
    "enabled": "1",
    "debug_mode": "0",
    "daylight_scale": "0.94",
    "min_world_lum": "0.25",
    "max_world_lum": "0.86",
    "sun_soft_cap": "0.96",
    "flat_light": "1.00",
    "rain_wetness": "1.00",
    "ambient_boost": "1.00",
    "shadow_scale": "0.85",
    "alpha_boost": "1.00",
    "debug_hud": "0",
}

# The test panel is always off in an INI this tool writes: a build never leaves it on (F11 shows it in game)
ALWAYS_OFF_GLOBALS = frozenset({"debug_hud"})

LEGACY_UNCALIBRATED_GLOBALS = {
    "daylight_scale": "1.00",
    "min_world_lum": "0.26",
    "max_world_lum": "1.02",
    "sun_soft_cap": "1.10",
    "ambient_boost": "1.08",
    "shadow_scale": "0.82",
}


def _parse_existing_ini(ini_path: Path) -> tuple[dict[str, str], dict[int, dict]]:
    """Read an existing GTAVVToon.ini into global keys + per-char dicts."""
    global_cfg = dict(DEFAULT_GLOBAL_CONFIG)
    chars: dict[int, dict] = {}
    if not ini_path.is_file():
        return global_cfg, chars

    cur_sec = ""
    cur_char = 0
    cur_slot = -1
    for raw_line in ini_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.split(";")[0].split("#")[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            cur_sec = line[1:-1].strip()
            cur_char = 0
            cur_slot = -1
            low = cur_sec.lower()
            if low.startswith("char_") and low[5:].isdigit():
                cur_char = int(low[5:])
                chars.setdefault(cur_char, {"meta": {}, "slots": {}})
            elif low.startswith("mat_"):
                parts = low.split("_")
                if len(parts) == 3 and parts[1].isdigit() and parts[2].isdigit():
                    cur_char = int(parts[1])
                    cur_slot = int(parts[2])
                    chars.setdefault(cur_char, {"meta": {}, "slots": {}})
                    chars[cur_char]["slots"].setdefault(cur_slot, {})
            continue
        if "=" not in line:
            continue
        key, val = [part.strip() for part in line.split("=", 1)]
        if cur_sec.lower() == "global":
            low_key = key.lower()
            if low_key in ALWAYS_OFF_GLOBALS:
                global_cfg[low_key] = DEFAULT_GLOBAL_CONFIG[low_key]
            elif LEGACY_UNCALIBRATED_GLOBALS.get(low_key) == val:
                global_cfg[low_key] = DEFAULT_GLOBAL_CONFIG[low_key]
            else:
                global_cfg[low_key] = val
        elif cur_char > 0 and cur_slot < 0:
            chars[cur_char]["meta"][key.lower()] = val
        elif cur_char > 0 and cur_slot >= 0:
            chars[cur_char]["slots"][cur_slot][key.lower()] = val
    return global_cfg, chars


def _format_vec(vals: tuple | list) -> str:
    return ", ".join(f"{float(item):.4f}" for item in vals)


def _format_vtoon_ini(global_cfg: dict[str, str], chars_map: dict[int, dict]) -> str:
    """Serialize `GTAVVToon.ini` `[Global]` and `[Char_*]`/`[Mat_*]` sections deterministically."""
    lines_out = [
        "; GTAVVToon.ini - Auto-calibrated from Unity lilToon materials (press F10 in-game to hot-reload)",
        "[Global]",
    ]
    for global_key, global_val in global_cfg.items():
        lines_out.append(f"{global_key} = {global_val}")

    for char_key_id in sorted(chars_map):
        char_entry = chars_map[char_key_id]
        lines_out.append("")
        lines_out.append(f"[Char_{char_key_id}]")
        for meta_key, meta_val in char_entry["meta"].items():
            lines_out.append(f"{meta_key} = {meta_val}")
        for slot_key_id in sorted(char_entry["slots"]):
            lines_out.append("")
            lines_out.append(f"[Mat_{char_key_id}_{slot_key_id}]")
            for field_key, field_val in char_entry["slots"][slot_key_id].items():
                lines_out.append(f"{field_key} = {field_val}")

    return "\n".join(lines_out) + "\n"


def upsert_vtoon_ini_character(
    ini_paths: list[Path],
    char_id: int,
    char_name: str,
    lut_rel_path: str,
    matcap_rel_path: str,
    slots_dict: dict[int, dict],
    shadow_rel_path: str = "",
    bump2nd_rel_path: str = "",
    fur_rel_path: str = "",
    emission_keys: dict | None = None,
) -> None:
    """Merge [Char_<id>] and [Mat_<id>_<slot>] blocks into every target GTAVVToon.ini."""
    serialized_slots = {}
    for slot_id, slot_data in sorted(slots_dict.items()):
        slot_lines = {}
        for field_key, field_val in slot_data.items():
            if isinstance(field_val, (tuple, list)):
                slot_lines[field_key] = _format_vec(field_val)
            else:
                slot_lines[field_key] = f"{float(field_val):.4f}"
        serialized_slots[int(slot_id)] = slot_lines

    for ini_path in ini_paths:
        if not ini_path:
            continue
        ini_path.parent.mkdir(parents=True, exist_ok=True)
        global_cfg, existing_chars = _parse_existing_ini(ini_path)
        existing_chars[int(char_id)] = {
            "meta": {
                "name": char_name,
                "lut_png": lut_rel_path,
                "matcap_png": matcap_rel_path,
                **({"shadow_png": shadow_rel_path} if shadow_rel_path else {}),
                **({"bump2nd_png": bump2nd_rel_path} if bump2nd_rel_path else {}),
                **({"fur_png": fur_rel_path} if fur_rel_path else {}),
                **(emission_keys or {}),
            },
            "slots": serialized_slots,
        }
        ini_path.write_text(_format_vtoon_ini(global_cfg, existing_chars), encoding="utf-8")


def remove_vtoon_ini_character(
    ini_paths: list[Path],
    *,
    char_ids: tuple[int, ...] = (),
    char_names: tuple[str, ...] = (),
) -> int:
    """Remove matching `[Char_<id>]` entries from one or more `GTAVVToon.ini` files."""
    target_ids = {int(cid) for cid in char_ids if cid is not None}
    target_names = {str(cname).strip().lower() for cname in char_names if str(cname).strip()}
    removed_total = 0
    for ini_path in ini_paths:
        if not ini_path or not Path(ini_path).is_file():
            continue
        global_cfg, existing_chars = _parse_existing_ini(Path(ini_path))
        to_delete = [
            cid
            for cid, entry in existing_chars.items()
            if cid in target_ids
            or str(entry.get("meta", {}).get("name", "")).strip().lower() in target_names
        ]
        if not to_delete:
            continue
        for cid in to_delete:
            del existing_chars[cid]
            removed_total += 1
        Path(ini_path).write_text(_format_vtoon_ini(global_cfg, existing_chars), encoding="utf-8")
    return removed_total


def _flatten_matcap_on_black(img_rgba: Image.Image, size_px: int = 256) -> Image.Image:
    """Compositing helper ensuring MatCap outer corners are true black for additive shading."""
    src_rgba = img_rgba.convert("RGBA")
    black_canvas = Image.new("RGBA", src_rgba.size, (0, 0, 0, 255))
    composited = Image.alpha_composite(black_canvas, src_rgba)
    if composited.size != (size_px, size_px):
        composited = composited.resize((size_px, size_px), Image.Resampling.LANCZOS)

    rgba_arr = numpy_mod.array(composited, dtype=numpy_mod.float32)
    corner_rgb = numpy_mod.stack(
        [
            rgba_arr[0, 0, :3],
            rgba_arr[0, size_px - 1, :3],
            rgba_arr[size_px - 1, 0, :3],
            rgba_arr[size_px - 1, size_px - 1, :3],
        ]
    )
    corner_mean = corner_rgb.mean()
    if corner_mean > 16.0:
        corner_base = numpy_mod.median(corner_rgb, axis=0)
        coords_axis = numpy_mod.linspace(-1.0, 1.0, size_px, dtype=numpy_mod.float32)
        grid_y_coord, grid_x_coord = numpy_mod.meshgrid(coords_axis, coords_axis, indexing="ij")
        radial_dist = numpy_mod.sqrt(grid_x_coord * grid_x_coord + grid_y_coord * grid_y_coord)
        interior_pixels = rgba_arr[radial_dist <= 0.85, :3]
        interior_floor = numpy_mod.percentile(interior_pixels, 5.0, axis=0) if interior_pixels.size else corner_base
        base_subtract = numpy_mod.minimum(corner_base, interior_floor)
        rgba_arr[:, :, :3] = numpy_mod.clip(rgba_arr[:, :, :3] - base_subtract[None, None, :], 0.0, 255.0)
        fade_param = numpy_mod.clip((0.99 - radial_dist) / 0.07, 0.0, 1.0)
        edge_mask = fade_param * fade_param * (3.0 - 2.0 * fade_param)
        rgba_arr[:, :, :3] *= edge_mask[:, :, None]

    rgba_arr[:, :, 3] = 255.0
    return Image.fromarray(numpy_mod.clip(numpy_mod.round(rgba_arr), 0.0, 255.0).astype(numpy_mod.uint8), mode="RGBA")


def find_best_matcap_image_for_mats(
    mat_paths: list[Path | str | None],
    assets_root: Path | None,
) -> Image.Image:
    """Resolve hair/studio _MatCapTex from character materials, skipping rainbow bubble maps."""
    import unity_hair_bake_layer as hair_bake_layer

    resolved_root = Path(assets_root) if assets_root and Path(assets_root).is_dir() else None
    fallback_path: Path | None = None
    for mat_path in mat_paths:
        if not mat_path:
            continue
        parsed = parse_liltoon_mat_file(mat_path, assets_root=resolved_root)
        matcap_guid = parsed["tex_guids"].get("_MatCapTex")
        if matcap_guid:
            matcap_path = hair_bake_layer.resolve_unity_guid(
                matcap_guid, Path(mat_path), unity_assets_root=resolved_root
            )
            if matcap_path and Path(matcap_path).is_file():
                low_stem = Path(matcap_path).stem.lower()
                if "accessories mat" in low_stem or "pin mat" in low_stem:
                    fallback_path = fallback_path or Path(matcap_path)
                    continue
                try:
                    return _flatten_matcap_on_black(Image.open(matcap_path), 256)
                except Exception:
                    pass
    if fallback_path and fallback_path.is_file():
        try:
            return _flatten_matcap_on_black(Image.open(fallback_path), 256)
        except Exception:
            pass
    return create_default_studio_matcap(256)


def create_skin_oil_matcap(size_px: int = 256) -> Image.Image:
    """Synthesize a smooth spherical glossy skin oiliness MatCap fallback."""
    coords = numpy_mod.linspace(-1.0, 1.0, size_px, dtype=numpy_mod.float32)
    grid_y, grid_x = numpy_mod.meshgrid(coords, coords, indexing="ij")
    radius_squared = grid_x * grid_x + grid_y * grid_y
    spec_core = numpy_mod.exp(-((grid_x + 0.12) ** 2 + (grid_y + 0.25) ** 2) * 5.2) * 0.68
    rim_gloss = numpy_mod.exp(-numpy_mod.square((numpy_mod.sqrt(numpy_mod.maximum(radius_squared, 1e-5)) - 0.88) * 5.0)) * 0.30
    intensity = numpy_mod.where(radius_squared <= 1.02, numpy_mod.clip(spec_core + rim_gloss, 0.0, 1.0), 0.0)
    rgb = numpy_mod.stack([intensity * 255.0, intensity * 246.0, intensity * 242.0, numpy_mod.full_like(intensity, 255.0)], axis=-1).astype(numpy_mod.uint8)
    return Image.fromarray(rgb, mode="RGBA")


def create_packed_matcap_atlas(
    mat_paths_by_role: dict[str, list[Path | str | None]] | None,
    fallback_mat_paths: list[Path | str | None],
    assets_root: Path | None,
) -> Image.Image:
    """Pack role-specific MatCap quadrants (512x512): TL=Hair, TR=Skin, BL=Cloth, BR=Accent."""
    if not mat_paths_by_role:
        return find_best_matcap_image_for_mats(fallback_mat_paths, assets_root)
    atlas_img = Image.new("RGBA", (512, 512), (0, 0, 0, 255))
    black_tile = Image.new("RGBA", (256, 256), (0, 0, 0, 255))
    role_specs = (
        ("hair", (0, 0), create_default_studio_matcap(256)),
        ("skin", (256, 0), create_skin_oil_matcap(256)),
        ("cloth", (0, 256), black_tile),
        ("accent", (256, 256), create_default_studio_matcap(256)),
    )
    for role_key, dest_origin, role_default in role_specs:
        role_mats = list(mat_paths_by_role.get(role_key) or ())
        tile_img = role_default
        if role_mats:
            eligible_mats = []
            for mat_item in role_mats:
                if not mat_item:
                    continue
                parsed_role = parse_liltoon_mat_file(mat_item, assets_root=assets_root)
                role_floats = parsed_role.get("floats", {})
                role_colors = parsed_role.get("colors", {})
                if not parsed_role["tex_guids"].get("_MatCapTex") or role_floats.get("_UseMatCap", 0.0) < 0.5:
                    continue
                if role_key in ("skin", "cloth"):
                    blend_mode_val = int(round(float(role_floats.get("_MatCapBlendMode", 1.0))))
                    if blend_mode_val not in (1, 2):
                        continue
                    if role_key == "cloth":
                        matcap_alpha = float((role_colors.get("_MatCapColor") or (1.0, 1.0, 1.0, 0.0))[3])
                        if not (role_floats.get("_UseReflection", 0.0) >= 0.5 or effective_metallic(role_floats) >= 0.35 or matcap_alpha >= 0.35):
                            continue
                eligible_mats.append(mat_item)
            if eligible_mats:
                tile_img = find_best_matcap_image_for_mats(eligible_mats, assets_root)
        atlas_img.paste(_flatten_matcap_on_black(tile_img, 256), dest_origin)
    return atlas_img


def generate_character_vtoon_assets(
    char_id: int,
    char_name: str,
    slug: str,
    package_dir: Path,
    lut_regions: list[dict],
    slot_materials: dict[int, dict],
    mat_paths_for_matcap: list[Path | str | None] | None = None,
    assets_root: Path | None = None,
    sync_dirs: list[Path] | None = None,
    extra_eye_rects: list[tuple[float, float, float, float]] | None = None,
    mat_paths_by_role: dict[str, list[Path | str | None]] | None = None,
    matcap2nd_textures: dict[int, Path | None] | None = None,
    matcap_main_textures: dict[int, Path | None] | None = None,
) -> tuple[Path, Path]:
    """Build vtoon_lut_<slug>.png, vtoon_matcap_<slug>.png, and update GTAVVToon.ini."""
    package_dir = Path(package_dir)
    prof_dir = package_dir / "vtoon_profiles"
    prof_dir.mkdir(parents=True, exist_ok=True)

    lut_rel = f"vtoon_profiles\\vtoon_lut_{slug}.png"
    matcap_rel = f"vtoon_profiles\\vtoon_matcap_{slug}.png"
    lut_path = prof_dir / f"vtoon_lut_{slug}.png"
    matcap_path = prof_dir / f"vtoon_matcap_{slug}.png"

    lut_img = create_character_lut_image(lut_regions, lut_size=512, extra_eye_rects=extra_eye_rects)
    lut_img = vtoon_feature_mask_lut.attach_feature_mask_half(lut_img, lut_regions)
    lut_img.save(lut_path)

    matcap_img = create_packed_matcap_atlas(mat_paths_by_role, mat_paths_for_matcap or [], assets_root)
    matcap_img = vtoon_matcap2nd.attach_matcap2nd_grid(matcap_img, matcap2nd_textures or {}, slot_materials, matcap_main_textures)
    matcap_img.save(matcap_path)

    shadow_path = prof_dir / f"vtoon_shadow_{slug}.png"
    shadow_img = create_character_shadow_image(lut_regions)
    if shadow_img is not None:
        shadow_img.save(shadow_path)
    elif shadow_path.is_file():
        shadow_path.unlink()
    shadow_rel = f"vtoon_profiles\\vtoon_shadow_{slug}.png" if shadow_img is not None else ""
    bump2nd_path = vtoon_bump2nd.write_bump2nd_strip(lut_regions, prof_dir, slug)  # tiled lilToon Normal Map 2nd
    bump2nd_rel = f"vtoon_profiles\\{bump2nd_path.name}" if bump2nd_path else ""
    fur_path = vtoon_fur.write_fur_strip(lut_regions, prof_dir, slug)  # lilToon Fur fins (geometry shader)
    fur_rel = f"vtoon_profiles\\{fur_path.name}" if fur_path else ""
    emis_path, emission_keys = vtoon_emission_anim.write_emission_anim(lut_regions, prof_dir, slug)  # blink / scroll
    if emis_path:
        emission_keys = {"emis_png": f"vtoon_profiles\\{emis_path.name}", **emission_keys}

    ini_targets = [package_dir / "GTAVVToon.ini"]
    for extra_dir in sync_dirs or []:
        if extra_dir and Path(extra_dir).is_dir():
            extra_prof = Path(extra_dir) / "vtoon_profiles"
            extra_prof.mkdir(parents=True, exist_ok=True)
            shutil.copy2(lut_path, extra_prof / lut_path.name)
            shutil.copy2(matcap_path, extra_prof / matcap_path.name)
            if shadow_img is not None:
                shutil.copy2(shadow_path, extra_prof / shadow_path.name)
            for strip_path in (bump2nd_path, fur_path, emis_path):
                if strip_path:
                    shutil.copy2(strip_path, extra_prof / strip_path.name)
            ini_targets.append(Path(extra_dir) / "GTAVVToon.ini")

    upsert_vtoon_ini_character(
        ini_paths=ini_targets,
        char_id=char_id,
        char_name=char_name,
        lut_rel_path=lut_rel,
        matcap_rel_path=matcap_rel,
        slots_dict=slot_materials,
        shadow_rel_path=shadow_rel,
        bump2nd_rel_path=bump2nd_rel,
        fur_rel_path=fur_rel,
        emission_keys=emission_keys,
    )
    return lut_path, matcap_path
