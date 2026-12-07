"""VToon LUT feature-mask half: per-pixel lilToon feature masks next to the classic character LUT.

The LUT PNG (vtoon_profile_helper.create_character_lut_image) stays 512 px wide while no material needs a feature mask.
Otherwise it becomes twice as wide: classic LUT on the left, mask half on the right, every material's masks resized
into its own atlas cell. Each feature module adds region keys mask_r / mask_g / mask_b / mask_a (texture path, empty
string = full mask); a missing key takes that channel's neutral value below. Read by SampleVToonLut in
scripts/vtoon_asi/vtoon_feature_mask_hlsl.hpp.
  R = _Metallic mask (_MetallicGlossMap)       vtoon_reflection.py
  G = MatCap 2nd mask (_MatCap2ndBlendMask)    vtoon_matcap2nd.py, 0 for materials without MatCap 2nd
  B = reflection colour mask (_ReflectionColorTex)
  A = _Smoothness mask (_SmoothnessTex)
"""

from pathlib import Path

from PIL import Image

MASK_CHANNELS = ("mask_r", "mask_g", "mask_b", "mask_a")
NEUTRAL_BYTES = {"mask_r": 255, "mask_g": 0, "mask_b": 255, "mask_a": 255}
GLITTER_MASK_KEY = "mask_glitter"


def _mask_cell(mask_path: str, cell_size: tuple, gray_mode: bool) -> Image.Image:
    if mask_path and Path(mask_path).is_file():
        try:
            mask_img = Image.open(mask_path).convert("RGB")
            mask_chan = mask_img.convert("L") if gray_mode else mask_img.getchannel("R")
            return mask_chan.resize(cell_size, Image.Resampling.LANCZOS)
        except OSError:
            pass
    return Image.new("L", cell_size, 255)


def _rgba_mask_cell(mask_path: str, cell_size: tuple) -> Image.Image:
    if mask_path and Path(mask_path).is_file():
        try:
            return Image.open(mask_path).convert("RGBA").resize(cell_size, Image.Resampling.LANCZOS)
        except OSError:
            pass
    return Image.new("RGBA", cell_size, (255, 255, 255, 255))


def attach_feature_mask_half(lut_img: Image.Image, lut_regions: list) -> Image.Image:
    """Return LUT unchanged when unmasked, 2x wide with FeatureMask, or 3x wide with [LUT | FeatureMask | GlitterMask]."""
    has_feature = any(chan_key in region for region in lut_regions for chan_key in MASK_CHANNELS)
    has_glitter = any(str(region.get(GLITTER_MASK_KEY, "") or "") for region in lut_regions)
    if not has_feature and not has_glitter:
        return lut_img
    lut_width, lut_height = lut_img.size
    mask_half = Image.new("RGBA", (lut_width, lut_height), tuple(NEUTRAL_BYTES[chan_key] for chan_key in MASK_CHANNELS))
    glitter_strip = Image.new("RGBA", (lut_width, lut_height), (255, 255, 255, 255)) if has_glitter else None
    for region in lut_regions:
        px_x0 = max(0, min(lut_width - 1, int(round(float(region["u0"]) * lut_width))))
        px_x1 = max(px_x0 + 1, min(lut_width, int(round(float(region["u1"]) * lut_width))))
        px_y0 = max(0, min(lut_height - 1, int(round(float(region["v0"]) * lut_height))))
        px_y1 = max(px_y0 + 1, min(lut_height, int(round(float(region["v1"]) * lut_height))))
        cell_size = (px_x1 - px_x0, px_y1 - px_y0)
        cell_chans = [
            _mask_cell(str(region[chan_key] or ""), cell_size, chan_key == "mask_b") if chan_key in region
            else Image.new("L", cell_size, NEUTRAL_BYTES[chan_key])
            for chan_key in MASK_CHANNELS
        ]
        mask_half.paste(Image.merge("RGBA", cell_chans), (px_x0, px_y0))
        if glitter_strip is not None and GLITTER_MASK_KEY in region:
            glitter_strip.paste(_rgba_mask_cell(str(region[GLITTER_MASK_KEY] or ""), cell_size), (px_x0, px_y0))
    strip_count = 3 if glitter_strip is not None else 2
    wide_img = Image.new("RGBA", (lut_width * strip_count, lut_height), (0, 0, 0, 255))
    wide_img.paste(lut_img.convert("RGBA"), (0, 0))
    wide_img.paste(mask_half, (lut_width, 0))
    if glitter_strip is not None:
        wide_img.paste(glitter_strip, (lut_width * 2, 0))
    return wide_img
