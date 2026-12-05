"""VToon lilToon Fur: shell fins grown by a geometry shader in the GTA V ped G-buffer pass.

lilToon's fur shaders (lts_fur, lts_fur_cutout, lts_fur_two, lts_furonly*, ltsmulti_fur) extrude fins from every
triangle along _FurVector (tangent space, length _FurVector.w metres) and cut them with a tiled noise
(_FurNoiseMask at uv0 * tiling). The ASI does the same (scripts/vtoon_asi/vtoon_fur.hpp, shader vtoon_fur_hlsl.hpp)
with the parameters of this strip.

Output: vtoon_fur_<slug>.png, a vertical strip of SLICE_SIZE squares loaded as a Texture2DArray (t23):
  slice 0 = region map in atlas space (DX top-down), one cell per fur material:
            R = noise slice index (0 = no fur), G / A = log2(atlas noise tiling u / v) / TILING_LOG2_RANGE,
            B = fin length (metres) / LENGTH_RANGE
  slice 1 = R = _FurGravity, G = _FurAO, B = -_FurRootOffset, A = layer count (1..3) + 4 * cutout + 8 * fur only
  slice 2 = RGB = fur direction in tangent space (_FurVector blended with _FurVectorTex) * 0.5 + 0.5,
            A = _FurRandomize / RANDOMIZE_RANGE
  slice 3 = R = _FurMask, G = _FurLengthMask, B = _FurRimFresnelPower / RIM_POWER_RANGE, A = _FurRimColor strength
  slice 4+ = the unique noise textures (R)
Generic: only lilToon material properties, nothing per avatar.
"""

import re
from math import log2
from pathlib import Path

import numpy
from PIL import Image

SLICE_SIZE = 512
PARAM_SLICES = 4
TILING_LOG2_RANGE = 13.0
LENGTH_RANGE = 0.2
RANDOMIZE_RANGE = 2.0
RIM_POWER_RANGE = 50.0
MAX_NOISE_SLICES = 250

# lilToon fur shader GUIDs -> (cutout pass formula, fur only). lts_fur_two draws its fins with the cutout FUR_PRE
# pass (length * _FurCutoutLength); ltsmulti_fur follows _TransparentMode.
FUR_SHADER_MODES = {
    "55706696b2bdb5d4d8541b89e17085c8": (False, False),  # lts_fur
    "544c75f56e9af8048b29a6ace5f52091": (True, False),  # lts_fur_cutout
    "54bc8b41278802d4a81b27fe402994e2": (True, False),  # lts_fur_two
    "33aad051c4a3a844a8f9330addb86a97": (False, True),  # lts_furonly
    "7ec9f85eb7ee04943adfe19c2ba5901f": (True, True),  # lts_furonly_cutout
    "f8d9dfac6dbfaaf4c9c3aaf4bd8c955f": (True, True),  # lts_furonly_two
    "1e50f1bc4d1b0e34cbf16b82589f6407": (None, False),  # ltsmulti_fur
}
TWO_PASS_GUIDS = {"54bc8b41278802d4a81b27fe402994e2", "f8d9dfac6dbfaaf4c9c3aaf4bd8c955f"}


def _package_texture(tex_guid: str, mat_path) -> str:
    """lilToon's own textures (the default fur noise) live in Packages/, next to Assets/: find them by GUID."""
    anchor = Path(mat_path) if mat_path else None
    while anchor is not None and anchor.name.lower() != "assets" and anchor.parent != anchor:
        anchor = anchor.parent
    packages_dir = anchor.parent / "Packages" if anchor is not None and anchor.name.lower() == "assets" else None
    if packages_dir is None or not packages_dir.is_dir():
        return ""
    for meta_path in packages_dir.glob("*liltoon*/Texture/*.meta"):
        try:
            if f"guid: {tex_guid}" in meta_path.read_text(encoding="utf-8", errors="ignore")[:400]:
                return str(meta_path)[:-5]
        except OSError:
            continue
    return ""


def fur_fields_from_mat(parsed_mat: dict | None, resolve_tex, mat_path=None) -> dict:
    """Region keys of one lilToon fur material; `resolve_tex(guid)` returns the texture path or None."""
    shader_guid = (parsed_mat or {}).get("shader_guid", "")
    if shader_guid not in FUR_SHADER_MODES:
        return {}
    floats = parsed_mat.get("floats", {})
    colors = parsed_mat.get("colors", {})
    tex_guids = parsed_mat.get("tex_guids", {})
    is_cutout, fur_only = FUR_SHADER_MODES[shader_guid]
    if is_cutout is None:
        is_cutout = floats.get("_TransparentMode", 4.0) in (1.0, 5.0)

    def tex_path(prop_name: str) -> str:
        tex_guid = tex_guids.get(prop_name)
        if not tex_guid:
            return ""
        found = resolve_tex(tex_guid) or _package_texture(tex_guid, mat_path)
        return str(found) if found and Path(found).is_file() else ""

    fur_vec = colors.get("_FurVector", (0.0, 0.0, 1.0, 0.02))
    fin_length = abs(float(fur_vec[3])) * (float(floats.get("_FurCutoutLength", 0.8)) if shader_guid in TWO_PASS_GUIDS else 1.0)
    if fin_length <= 1e-5:
        return {}
    rim_col = colors.get("_FurRimColor", (0.0, 0.0, 0.0, 1.0))
    return {
        "fur_noise": tex_path("_FurNoiseMask"),
        "fur_tiling": tuple(float(val) for val in parsed_mat.get("tex_scales", {}).get("_FurNoiseMask", (1.0, 1.0))),
        "fur_length": fin_length,
        "fur_vector": (float(fur_vec[0]), float(fur_vec[1]), float(fur_vec[2])),
        "fur_vector_tex": tex_path("_FurVectorTex"),
        "fur_vector_scale": float(floats.get("_FurVectorScale", 1.0)),
        "fur_mask": tex_path("_FurMask"),
        "fur_fin_lengthask": tex_path("_FurLengthMask"),
        "fur_gravity": float(floats.get("_FurGravity", 0.25)),
        "fur_ao": float(floats.get("_FurAO", 0.0)),
        "fur_root_offset": float(floats.get("_FurRootOffset", 0.0)),
        "fur_layers": int(max(1, min(3, round(floats.get("_FurLayerNum", 2.0))))),
        "fur_randomize": float(floats.get("_FurRandomize", 0.0)),
        "fur_rim_power": float(floats.get("_FurRimFresnelPower", 3.0)),
        "fur_rim": float(max(rim_col[0], rim_col[1], rim_col[2])),
        "fur_cutout": bool(is_cutout),
        "fur_only": bool(fur_only),
    }


def _byte(val: float) -> int:
    return max(0, min(255, int(round(float(val) * 255.0))))


def _encode_tiling(material_tiling: float, region_size: float) -> int:
    atlas_tiling = abs(float(material_tiling)) / max(float(region_size), 1e-4)
    return _byte(log2(max(atlas_tiling, 1.0)) / TILING_LOG2_RANGE)


def _linear_channel(tex_path: str, cell_size: tuple, channel: int = 0):
    """One channel of a Unity texture resized to a region, 0..1, linearized when its importer marks it sRGB."""
    try:
        with Image.open(tex_path) as raw_img:
            rgb_img = raw_img.convert("RGB").resize(cell_size, Image.Resampling.LANCZOS)
    except OSError:
        return None
    chan_val = numpy.asarray(rgb_img, dtype=numpy.float32)[..., channel] / 255.0
    meta_path = Path(f"{tex_path}.meta")
    meta_txt = meta_path.read_text(encoding="utf-8", errors="ignore") if meta_path.is_file() else ""
    if not re.search(r"sRGBTexture:\s*0", meta_txt):
        chan_val = numpy.where(chan_val <= 0.04045, chan_val / 12.92, numpy.power((chan_val + 0.055) / 1.055, 2.4))
    return chan_val


def _vector_cell(region: dict, cell_size: tuple) -> numpy.ndarray:
    """Tangent-space fur direction per texel: normalize(_FurVector + 0.001 z), lilBlendNormal with _FurVectorTex."""
    base_vec = numpy.array(region.get("fur_vector", (0.0, 0.0, 1.0)), dtype=numpy.float32) + numpy.array([0.0, 0.0, 0.001], dtype=numpy.float32)
    vec_img = numpy.broadcast_to(base_vec, (cell_size[1], cell_size[0], 3)).copy()
    vec_path = str(region.get("fur_vector_tex") or "")
    if vec_path:
        try:
            with Image.open(vec_path) as raw_img:
                tex_rgb = numpy.asarray(raw_img.convert("RGB").resize(cell_size, Image.Resampling.LANCZOS), dtype=numpy.float32) / 255.0
            tex_dirs = (tex_rgb[..., :2] * 2.0 - 1.0) * float(region.get("fur_vector_scale", 1.0))
            tex_z = numpy.sqrt(numpy.clip(1.0 - (tex_dirs ** 2).sum(axis=-1), 0.0, 1.0))
            vec_img = numpy.concatenate([vec_img[..., :2] + tex_dirs, (vec_img[..., 2] * tex_z)[..., None]], axis=-1)
        except OSError:
            pass
    vec_img /= numpy.maximum(numpy.linalg.norm(vec_img, axis=-1, keepdims=True), 1e-6)
    return vec_img * 0.5 + 0.5


def _noise_slice(tex_path: str) -> Image.Image | None:
    if not tex_path:
        return Image.new("RGBA", (SLICE_SIZE, SLICE_SIZE), (255, 255, 255, 255))  # lilToon default noise: "white"
    chan_val = _linear_channel(tex_path, (SLICE_SIZE, SLICE_SIZE))
    if chan_val is None:
        return None
    chan_img = Image.fromarray((chan_val * 255.0).round().astype("uint8"), "L")
    return Image.merge("RGBA", (chan_img, chan_img, chan_img, Image.new("L", chan_img.size, 255)))


def _cell_bounds(region: dict) -> tuple[int, int, int, int]:
    px_x0 = max(0, min(SLICE_SIZE - 1, int(round(float(region["u0"]) * SLICE_SIZE))))
    px_x1 = max(px_x0 + 1, min(SLICE_SIZE, int(round(float(region["u1"]) * SLICE_SIZE))))
    px_y0 = max(0, min(SLICE_SIZE - 1, int(round(float(region["v0"]) * SLICE_SIZE))))
    px_y1 = max(px_y0 + 1, min(SLICE_SIZE, int(round(float(region["v1"]) * SLICE_SIZE))))
    return px_x0, px_y0, px_x1, px_y1


def build_fur_strip(lut_regions: list) -> Image.Image | None:
    """Parameter slices + unique noise textures as one vertical strip, or None when no material uses lilToon Fur."""
    noise_slices: list[Image.Image] = []
    slice_by_path: dict[str, int] = {}
    param_maps = numpy.zeros((PARAM_SLICES, SLICE_SIZE, SLICE_SIZE, 4), dtype=numpy.uint8)
    param_maps[2, ..., :3] = 128  # neutral direction outside fur cells
    for region in lut_regions:
        if "fur_length" not in region:
            continue
        noise_path = str(region.get("fur_noise") or "")
        if noise_path not in slice_by_path:
            if len(noise_slices) >= MAX_NOISE_SLICES or (noise_img := _noise_slice(noise_path)) is None:
                continue
            noise_slices.append(noise_img)
            slice_by_path[noise_path] = len(noise_slices) + PARAM_SLICES - 1
        px_x0, px_y0, px_x1, px_y1 = _cell_bounds(region)
        cell_size = (px_x1 - px_x0, px_y1 - px_y0)
        tiling_u, tiling_v = region.get("fur_tiling", (1.0, 1.0))
        flag_bits = int(region.get("fur_layers", 2)) + (4 if region.get("fur_cutout") else 0) + (8 if region.get("fur_only") else 0)
        param_maps[0, px_y0:px_y1, px_x0:px_x1] = (
            slice_by_path[noise_path],
            _encode_tiling(tiling_u, float(region["u1"]) - float(region["u0"])),
            _byte(float(region["fur_length"]) / LENGTH_RANGE),
            _encode_tiling(tiling_v, float(region["v1"]) - float(region["v0"])),
        )
        param_maps[1, px_y0:px_y1, px_x0:px_x1] = (
            _byte(region.get("fur_gravity", 0.25)), _byte(region.get("fur_ao", 0.0)),
            _byte(-float(region.get("fur_root_offset", 0.0))), flag_bits,
        )
        vec_cell = _vector_cell(region, cell_size)
        param_maps[2, px_y0:px_y1, px_x0:px_x1, :3] = (vec_cell * 255.0).round().clip(0, 255).astype(numpy.uint8)
        param_maps[2, px_y0:px_y1, px_x0:px_x1, 3] = _byte(float(region.get("fur_randomize", 0.0)) / RANDOMIZE_RANGE)
        for chan_idx, mask_key in ((0, "fur_mask"), (1, "fur_fin_lengthask")):
            mask_val = _linear_channel(str(region.get(mask_key) or ""), cell_size) if region.get(mask_key) else None
            param_maps[3, px_y0:px_y1, px_x0:px_x1, chan_idx] = 255 if mask_val is None else (mask_val * 255.0).round().clip(0, 255).astype(numpy.uint8)
        param_maps[3, px_y0:px_y1, px_x0:px_x1, 2] = _byte(float(region.get("fur_rim_power", 3.0)) / RIM_POWER_RANGE)
        param_maps[3, px_y0:px_y1, px_x0:px_x1, 3] = _byte(region.get("fur_rim", 0.0))
    if not noise_slices:
        return None
    strip_img = Image.new("RGBA", (SLICE_SIZE, SLICE_SIZE * (PARAM_SLICES + len(noise_slices))), (0, 0, 0, 0))
    for slice_idx in range(PARAM_SLICES):
        strip_img.paste(Image.fromarray(param_maps[slice_idx], "RGBA"), (0, SLICE_SIZE * slice_idx))
    for slice_idx, noise_img in enumerate(noise_slices, start=PARAM_SLICES):
        strip_img.paste(noise_img, (0, SLICE_SIZE * slice_idx))
    return strip_img


def write_fur_strip(lut_regions: list, prof_dir: Path, slug: str) -> Path | None:
    """Save vtoon_fur_<slug>.png (removing a stale one when no material uses Fur); return its path or None."""
    strip_path = Path(prof_dir) / f"vtoon_fur_{slug}.png"
    strip_img = build_fur_strip(lut_regions)
    if strip_img is None:
        if strip_path.is_file():
            strip_path.unlink()
        return None
    strip_img.save(strip_path)
    return strip_path
