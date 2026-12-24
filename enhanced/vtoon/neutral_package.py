"""Writes a neutral avatar package (one material, flat white, no normal map, no fur) that the profile generator accepts.

build_trace.bat compiles the diagnostic `vtoon-lit` shader against the profile of an avatar; with no package named it uses this one, so the
plugin that is committed does not carry the numbers of any particular avatar and a clean checkout builds the same plugin.

    python neutral_package.py <folder>
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vtoon_gen9_profiles as profiles  # noqa: E402

PED = "player_zero"


def write(folder):
    folder = Path(folder)
    textures = folder / "3_textures_gtav"
    panels = textures / "vtoon_profiles"
    panels.mkdir(parents=True, exist_ok=True)
    (folder / "5_rpf_package").mkdir(exist_ok=True)
    (textures / "atlas_manifest.json").write_text(json.dumps({
        "materials": {"neutral": {"u_offset": 0.0, "v_offset": 0.0, "u_scale": 1.0, "v_scale": 1.0}}, "shader_bumpiness": 0.0}), "utf-8")
    keys = [key for fields in profiles.FIELDS.values() for key in fields.split()]
    lines = ["[Global]", "daylight_scale = 1", "min_world_lum = 0", "max_world_lum = 1", "sun_soft_cap = 1", "ambient_boost = 1", "shadow_scale = 1", "",
             "[Char_1]", f"name = {PED}", "", "[Mat_1_0]"] + [f"{key} = 0.5" for key in dict.fromkeys(keys)]
    (textures / "GTAVVToon.ini").write_text("\n".join(lines) + "\n", "utf-8")
    for kind, size in (("lut", (1536, 512)), ("matcap", (1024, 512))):
        Image.new("RGBA", size, (0, 0, 0, 255)).save(panels / f"vtoon_{kind}_{PED}.png")  # slot 0 everywhere
    return folder


if __name__ == "__main__":
    print(write(sys.argv[1]))
