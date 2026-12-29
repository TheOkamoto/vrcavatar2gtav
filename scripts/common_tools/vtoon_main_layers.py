"""lilToon Main Color 2nd / 3rd baked into the diffuse atlas tile.

lilToon blends both layers into the base colour before lighting (lilGetMain2nd / lilGetMain3rd in
lil_common_frag.hlsl), so a static bake into the atlas matches it. This module follows lilToon 2.4.1:
  - sub texture UV: lilCalcDecalUV (Copy, scale/offset, Flip Copy, Flip Mirror, Left/Right Only, angle around
    the decal centre) and the first frame of a decal atlas animation; "As Decal" clips outside 0..1;
  - "As MSDF" turns the median of the RGB distance field into alpha;
  - blend mask in the main UV, colour x texture x mask, Normal / Add / Screen / Multiply in linear space;
  - alpha modes Replace / Multiply / Add / Subtract on transparent materials.
Not baked: UV1..UV3 and MatCap UV modes (the atlas only knows UV0), layers culled to back faces, distance fade,
dissolve and AudioLink. The unlit share of _Main2ndEnableLighting is baked as lit. Tangent handedness
(isRightHand) is unknown in texture space and taken as lilToon's default (right hand).
The tile passed in is in UV0 space: pixel (x, y) is uv0 ((x + 0.5) / W, 1 - (y + 0.5) / H).
"""

import os
import re

import numpy
from PIL import Image

LAYER_NAMES = ("2nd", "3rd")
MIN_ALPHA = 1e-4


def _srgb_to_linear(arr):
    return numpy.where(arr <= 0.04045, arr / 12.92, numpy.power((arr + 0.055) / 1.055, 2.4))


def _texture_meta(tex_path: str) -> tuple[bool, int, int]:
    """(sRGB, wrapU, wrapV) from the Unity importer .meta; Unity defaults: sRGB on, Repeat (0)."""
    try:
        with open(f"{tex_path}.meta", encoding="utf-8", errors="ignore") as meta_file:
            meta_text = meta_file.read(4096)
    except OSError:
        return True, 0, 0
    srgb_match = re.search(r"^\s*sRGBTexture:\s*(\d+)", meta_text, re.MULTILINE)
    wrap_u = re.search(r"^\s*wrapU:\s*(-?\d+)", meta_text, re.MULTILINE)
    wrap_v = re.search(r"^\s*wrapV:\s*(-?\d+)", meta_text, re.MULTILINE)
    return (
        srgb_match is None or int(srgb_match.group(1)) != 0,
        max(0, int(wrap_u.group(1))) if wrap_u else 0,
        max(0, int(wrap_v.group(1))) if wrap_v else 0,
    )


def _load_texture(tex_path: str, texel_ratio: float):
    """RGBA float array 0..1, pre-shrunk when the tile would minify it (a poor man's mip level)."""
    with Image.open(tex_path) as raw_img:
        rgba_img = raw_img.convert("RGBA")
    if texel_ratio > 1.5:
        new_size = (max(1, int(rgba_img.width / texel_ratio)), max(1, int(rgba_img.height / texel_ratio)))
        rgba_img = rgba_img.resize(new_size, Image.Resampling.LANCZOS)
    return numpy.asarray(rgba_img, dtype=numpy.float32) / 255.0


def _wrap_index(coord, size: int, wrap_mode: int):
    if wrap_mode == 1:  # Clamp
        return numpy.clip(coord, 0, size - 1)
    if wrap_mode == 2:  # Mirror
        period = numpy.mod(coord, 2 * size)
        return numpy.where(period >= size, 2 * size - 1 - period, period)
    return numpy.mod(coord, size)  # Repeat (and Mirror Once treated as Repeat)


def sample_bilinear(tex_arr, uv_u, uv_v, wrap_u: int = 0, wrap_v: int = 0):
    """Sample a texture (H, W, C; row 0 = top = v 1) at Unity UVs with bilinear filtering."""
    tex_height, tex_width = tex_arr.shape[:2]
    pos_x = uv_u * tex_width - 0.5
    pos_y = (1.0 - uv_v) * tex_height - 0.5
    base_x = numpy.floor(pos_x).astype(numpy.int64)
    base_y = numpy.floor(pos_y).astype(numpy.int64)
    frac_x = (pos_x - base_x)[..., None]
    frac_y = (pos_y - base_y)[..., None]
    col_low, col_high = _wrap_index(base_x, tex_width, wrap_u), _wrap_index(base_x + 1, tex_width, wrap_u)
    row_low, row_high = _wrap_index(base_y, tex_height, wrap_v), _wrap_index(base_y + 1, tex_height, wrap_v)
    top_row = tex_arr[row_low, col_low] * (1.0 - frac_x) + tex_arr[row_low, col_high] * frac_x
    bottom_row = tex_arr[row_high, col_low] * (1.0 - frac_x) + tex_arr[row_high, col_high] * frac_x
    return top_row * (1.0 - frac_y) + bottom_row * frac_y


def decal_uv(uv_u, uv_v, scale_off: tuple, angle: float, flags: dict, is_right_hand: bool = True):
    """lilCalcDecalUV of lilToon 2.4.1 (lil_common_functions.hlsl)."""
    scale_u, scale_v, off_u, off_v = scale_off
    out_u = numpy.abs(uv_u - 0.5) + 0.5 if flags.get("ShouldCopy") else uv_u
    out_u = out_u * scale_u + off_u
    out_v = uv_v * scale_v + off_v
    if flags.get("ShouldFlipCopy"):
        out_u = numpy.where(uv_u < 0.5, 1.0 - out_u, out_u)
    if flags.get("ShouldFlipMirror") and is_right_hand:
        out_u = 1.0 - out_u
    if (flags.get("IsLeftOnly") and is_right_hand) or (flags.get("IsRightOnly") and not is_right_hand):
        out_u = numpy.full_like(out_u, -1.0)
    safe_u = scale_u if abs(scale_u) > 1e-6 else 1e-6
    safe_v = scale_v if abs(scale_v) > 1e-6 else 1e-6
    rel_u = (out_u - off_u) / safe_u - 0.5
    rel_v = (out_v - off_v) / safe_v - 0.5
    sin_angle, cos_angle = numpy.sin(angle), numpy.cos(angle)
    rot_u = rel_u * cos_angle - rel_v * sin_angle + 0.5
    rot_v = rel_u * sin_angle + rel_v * cos_angle + 0.5
    return rot_u * scale_u + off_u, rot_v * scale_v + off_v


def atlas_frame0_uv(uv_u, uv_v, decal_anim: tuple, decal_sub: tuple):
    """lilCalcAtlasAnimationAtAnimTime(..., animTime 0): the first frame of a decal flipbook."""
    frames_x = max(1.0, float(decal_anim[0]))
    frames_y = max(1.0, float(decal_anim[1]))
    flip_u = uv_u + (0.5 - uv_u) * float(decal_sub[2])
    flip_v = (1.0 - uv_v) + (0.5 - (1.0 - uv_v)) * float(decal_sub[2])
    out_u = flip_u * float(decal_sub[0]) / frames_x
    out_v = flip_v * float(decal_sub[1]) / frames_y
    return out_u, 1.0 - out_v


def _msdf_alpha(rgb_arr):
    median = numpy.maximum(numpy.minimum(rgb_arr[..., 0], rgb_arr[..., 1]), numpy.minimum(numpy.maximum(rgb_arr[..., 0], rgb_arr[..., 1]), rgb_arr[..., 2]))
    grad_y, grad_x = numpy.gradient(median)
    width = numpy.clip(numpy.abs(grad_x) + numpy.abs(grad_y), 0.01, 1.0)
    return numpy.clip((median - 0.5) / width, 0.0, 1.0)


def _blend(dst_lin, src_lin, alpha_weight, blend_mode: int):
    if blend_mode == 1:
        out_lin = dst_lin + src_lin
    elif blend_mode == 2:
        out_lin = numpy.maximum(dst_lin + src_lin - dst_lin * src_lin, dst_lin)
    elif blend_mode == 3:
        out_lin = dst_lin * src_lin
    else:
        out_lin = numpy.broadcast_to(src_lin, dst_lin.shape)
    return dst_lin * (1.0 - alpha_weight) + out_lin * alpha_weight


def _tex_entry(tex_envs: dict, prop_key: str):
    entry = tex_envs.get(prop_key) or {}
    tex_path = entry.get("path") or ""
    return (tex_path if tex_path and os.path.isfile(tex_path) else ""), entry


def apply_gradation_map(srgb_255, gradient_row, strength: float):
    """lilToon `lilGradationMap` (Main Gradation) on colours in sRGB 0..255: each channel looks itself up in its own channel of the gradient,
    sampled along the middle row with bilinear filtering and clamping (texel centres at (i + 0.5) / width), and the result is mixed by `strength`."""
    if strength <= 0.0 or gradient_row is None or len(gradient_row) == 0:
        return srgb_255
    width = len(gradient_row)
    position = numpy.clip(numpy.clip(srgb_255 / 255.0, 0.0, 1.0) * width - 0.5, 0.0, width - 1.0)
    lower = numpy.floor(position).astype(numpy.int32)
    upper = numpy.minimum(lower + 1, width - 1)
    weight = position - lower
    looked_up = numpy.empty_like(position)
    for channel in range(3):
        column = gradient_row[:, channel].astype(numpy.float32)
        looked_up[..., channel] = column[lower[..., channel]] * (1.0 - weight[..., channel]) + column[upper[..., channel]] * weight[..., channel]
    return srgb_255 + (looked_up - srgb_255) * min(float(strength), 1.0)


def layers_signature(parsed_mat: dict) -> tuple:
    """Everything the Main 2nd / 3rd bake reads from a parsed material, as a hashable value (empty when no layer is baked).

    The atlas shares one tile between materials with the same main texture and tint; that is only right when these layers match too: a lilac
    button and a green ribbon painted from one texture differ only in their `_Color2nd` / `_Main2nd*` settings, and sharing the tile gave the
    button the colour of the ribbon."""
    floats = parsed_mat.get("floats", {}) or {}
    colors = parsed_mat.get("colors", {}) or {}
    tex_envs = parsed_mat.get("tex_envs", {}) or {}
    parts = []
    gradation = float(floats.get("_MainGradationStrength", 0.0))
    gradient_path = str(((tex_envs.get("_MainGradationTex") or {}).get("path")) or "").lower()
    if gradation > 0.0 and gradient_path:  # Main Gradation changes the base colour too (without a gradient texture the bake does nothing: no reason to split the tile)
        parts.append(("gradation", round(gradation, 4), gradient_path))
    for layer_name in LAYER_NAMES:
        if not layer_is_bakeable(floats, layer_name):
            continue
        prefix = f"_Main{layer_name}"
        float_items = tuple(sorted((key, round(float(value), 4)) for key, value in floats.items() if key.startswith(prefix)))
        color_items = tuple(sorted((key, tuple(round(float(channel), 4) for channel in value))
                                   for key, value in colors.items() if key.startswith(prefix) or key == f"_Color{layer_name}"))
        texture_items = tuple(sorted(
            (key, str((entry or {}).get("path") or "").lower(),
             tuple(round(float(number), 4) for number in (entry or {}).get("scale", (1.0, 1.0))),
             tuple(round(float(number), 4) for number in (entry or {}).get("offset", (0.0, 0.0))))
            for key, entry in tex_envs.items() if key.startswith(prefix)))
        parts.append((layer_name, float_items, color_items, texture_items))
    # The colour adjust mask decides where the tone correction (HSVG) lands even with no layer and no gradation: with an active HSVG it belongs to the signature too (audit round 3, Codex N5)
    hsvg = colors.get("_MainTexHSVG") or (0.0, 1.0, 1.0, 1.0)
    hsvg_active = any(abs(float(value) - neutral) >= 1e-4 for value, neutral in zip(hsvg, (0.0, 1.0, 1.0, 1.0)))  # the bake calls it neutral only BELOW 1e-4 (unity_hair_bake_layer._apply_liltoon_hsvg)
    mask_in_play = bool(str(((tex_envs.get("_MainColorAdjustMask") or {}).get("path")) or "")) and hsvg_active
    if parts or mask_in_play:
        # The masks of the layers and the gradation are drawn through the tiling and the offset of the main texture, and the colour adjust mask (which also decides where the gradation
        # lands) has its own: two materials that differ only in them must not share a tile (audit of 29/12/2026, Codex). The bake takes the main texture from the first of these three.
        for texture_key in ("_MainTex", "_BaseMap", "_BaseColorMap", "_MainColorAdjustMask"):
            entry = tex_envs.get(texture_key) or {}
            parts.append((texture_key, str(entry.get("path") or "").lower(),
                          tuple(round(float(number), 4) for number in entry.get("scale", (1.0, 1.0))),
                          tuple(round(float(number), 4) for number in entry.get("offset", (0.0, 0.0)))))
    return tuple(parts)


def layer_is_bakeable(floats: dict, layer_name: str) -> bool:
    """True when lilToon draws this layer and the UV0 atlas can hold it."""
    if floats.get(f"_UseMain{layer_name}Tex", 0.0) < 0.5:
        return False
    if int(round(floats.get(f"_Main{layer_name}Tex_UVMode", 0.0))) != 0:
        return False
    return int(round(floats.get(f"_Main{layer_name}Tex_Cull", 0.0))) != 1


def main_texture_entry(tex_envs: dict) -> dict:
    """The texture entry whose tiling and offset the masks of the layers are drawn through. The Legacy: `_MainTex`, else `_BaseMap`. The Enhanced: the one the bake of the base
    colour actually loaded, the first of `_MainTex`, `_BaseMap`, `_BaseColorMap` that has a file (audit round 3: Codex R7, agy 2)."""
    first = tex_envs.get("_MainTex") or tex_envs.get("_BaseMap") or {}
    if os.environ.get("VRC2GTAV_BUILD_GEN9") != "1":
        return first
    for key in ("_MainTex", "_BaseMap", "_BaseColorMap"):
        entry = tex_envs.get(key)
        if isinstance(entry, dict) and entry.get("path") and os.path.isfile(entry["path"]):
            return entry
    return first


def bake_main_layers(base_lin, alpha_255, mat_info: dict, preserve_alpha: bool, force_iris_normal_2nd: bool = False):
    """Blend Main Color 2nd and 3rd onto `base_lin` (H, W, 3 linear) and `alpha_255` (H, W, 1). Returns both."""
    floats = mat_info.get("floats", {}) or {}
    colors = mat_info.get("colors", {}) or {}
    tex_envs = mat_info.get("tex_envs", {}) or {}
    tile_height, tile_width = base_lin.shape[:2]
    grid_v, grid_u = numpy.meshgrid(1.0 - (numpy.arange(tile_height, dtype=numpy.float32) + 0.5) / tile_height,
                                    (numpy.arange(tile_width, dtype=numpy.float32) + 0.5) / tile_width, indexing="ij")
    main_entry = main_texture_entry(tex_envs)
    main_scale = main_entry.get("scale", (1.0, 1.0))
    main_off = main_entry.get("offset", (0.0, 0.0))
    main_u = grid_u * float(main_scale[0]) + float(main_off[0])
    main_v = grid_v * float(main_scale[1]) + float(main_off[1])
    for layer_name in LAYER_NAMES:
        if not layer_is_bakeable(floats, layer_name):
            continue
        prefix = f"_Main{layer_name}Tex"
        layer_col = colors.get(f"_Color{layer_name}") or (1.0, 1.0, 1.0, 1.0)
        layer_rgb = numpy.ones((tile_height, tile_width, 3), dtype=numpy.float32)
        layer_alpha = numpy.full((tile_height, tile_width), float(layer_col[3]) if len(layer_col) > 3 else 1.0, dtype=numpy.float32)
        tex_path, tex_entry = _tex_entry(tex_envs, prefix)
        if tex_path:
            flags = {flag: floats.get(f"{prefix}{flag}", 0.0) >= 0.5 for flag in ("IsDecal", "IsLeftOnly", "IsRightOnly", "ShouldCopy", "ShouldFlipMirror", "ShouldFlipCopy", "IsMSDF")}
            scale_uv = tex_entry.get("scale", (1.0, 1.0))
            off_uv = tex_entry.get("offset", (0.0, 0.0))
            scale_off = (float(scale_uv[0]), float(scale_uv[1]), float(off_uv[0]), float(off_uv[1]))
            sub_u, sub_v = decal_uv(grid_u, grid_v, scale_off, float(floats.get(f"{prefix}Angle", 0.0)), flags)
            samp_u, samp_v = atlas_frame0_uv(sub_u, sub_v, colors.get(f"{prefix}DecalAnimation") or (1, 1, 1, 30), colors.get(f"{prefix}DecalSubParam") or (1, 1, 0, 1))
            is_srgb, wrap_u, wrap_v = _texture_meta(tex_path)
            with Image.open(tex_path) as size_probe:
                texel_ratio = size_probe.width * max(abs(scale_off[0]), abs(scale_off[1])) / max(tile_width, 1)
            tex_rgba = sample_bilinear(_load_texture(tex_path, texel_ratio), samp_u, samp_v, wrap_u, wrap_v)
            if flags["IsMSDF"]:
                tex_rgba = numpy.concatenate([numpy.ones_like(tex_rgba[..., :3]), _msdf_alpha(tex_rgba[..., :3])[..., None]], axis=-1)
            elif is_srgb:  # gamma 2.2 like the rest of the atlas bake, so a full Normal layer returns its texels
                tex_rgba[..., :3] = numpy.power(tex_rgba[..., :3], 2.2)
            layer_rgb = tex_rgba[..., :3]
            layer_alpha = layer_alpha * tex_rgba[..., 3]
            if flags["IsDecal"]:
                inside = (sub_u >= 0.0) & (sub_u <= 1.0) & (sub_v >= 0.0) & (sub_v <= 1.0)
                layer_alpha = numpy.where(inside, layer_alpha, 0.0)
        layer_rgb = layer_rgb * numpy.power(numpy.clip(numpy.asarray(layer_col[:3], dtype=numpy.float32), 0.0, None), 2.2)
        mask_path, _mask_entry = _tex_entry(tex_envs, f"_Main{layer_name}BlendMask")
        if mask_path:
            mask_srgb, mask_wrap_u, mask_wrap_v = _texture_meta(mask_path)
            with Image.open(mask_path) as mask_probe:
                mask_ratio = mask_probe.width * max(abs(float(main_scale[0])), abs(float(main_scale[1]))) / max(tile_width, 1)
            mask_red = sample_bilinear(_load_texture(mask_path, mask_ratio)[..., :1], main_u, main_v, mask_wrap_u, mask_wrap_v)[..., 0]
            layer_alpha = layer_alpha * (_srgb_to_linear(mask_red) if mask_srgb else mask_red)
        fade_vec = colors.get(f"_Main{layer_name}DistanceFade") or (0.1, 0.01, 0.0, 0.0)
        if float(fade_vec[2]) > 0.0:  # lilToon fades by camera distance: baked for a ~1.5 m close-up
            fade_span = float(fade_vec[1]) - float(fade_vec[0])
            fade_at = min(1.0, max(0.0, (1.5 - float(fade_vec[0])) / fade_span)) if abs(fade_span) > 1e-6 else 1.0
            layer_alpha = layer_alpha * (1.0 - float(fade_vec[2]) + float(fade_vec[2]) * fade_at)
        alpha_mode = int(round(floats.get(f"{prefix}AlphaMode", 0.0)))
        if preserve_alpha and alpha_mode in (1, 2, 3, 4):
            unit_alpha = alpha_255[..., 0] / 255.0
            unit_alpha = {1: layer_alpha, 2: unit_alpha * layer_alpha, 3: unit_alpha + layer_alpha, 4: unit_alpha - layer_alpha}[alpha_mode]
            alpha_255 = numpy.clip(unit_alpha, 0.0, 1.0)[..., None] * 255.0
            layer_alpha = numpy.ones_like(layer_alpha)
        if float(layer_alpha.max()) <= MIN_ALPHA:
            continue
        blend_mode = 0 if (force_iris_normal_2nd and layer_name == "2nd") else int(round(floats.get(f"{prefix}BlendMode", floats.get(f"{prefix}_BlendMode", 0.0))))
        base_lin = _blend(base_lin, layer_rgb, numpy.clip(layer_alpha, 0.0, 1.0)[..., None], blend_mode)
    return base_lin, alpha_255
