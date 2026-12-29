"""lilToon Fur of the Enhanced: the data file the ASI reads (VToonTrace_fur.bin), its header contract with the profile file, and the wiring of
the fin pass (geometry shader, pixel shader, draw, ini key)."""

import unittest as _unittest_guard

try:
    import PIL  # noqa: F401
except ImportError:  # the data files of the VToon need Pillow; a machine without it skips these tests instead of failing the suite
    raise _unittest_guard.SkipTest("Pillow is not installed")

import re
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "vtoon"))
import vtoon_gen9_profiles as profiles  # noqa: E402


def read_source(name):
    return (HERE / "vtoon" / name).read_text(encoding="utf-8")


def make_package(folder, ped_name, slices, width=512):
    package = Path(folder) / ped_name
    (package / "vtoon_profiles").mkdir(parents=True)
    strip = Image.new("RGBA", (width, 512 * slices), (0, 0, 0, 0))
    for slice_index in range(slices):
        strip.paste((slice_index + 1, 2 * slice_index, 3, 255), (0, 512 * slice_index, width, 512 * (slice_index + 1)))
    strip.save(package / "vtoon_profiles" / f"vtoon_fur_{ped_name}.png")
    return package


class FurBlobTest(unittest.TestCase):
    def test_header_and_payload_of_two_avatars_one_without_fur(self):
        with tempfile.TemporaryDirectory() as folder:
            with_fur = make_package(folder, "ig_furry", 6)
            without = Path(folder) / "ig_bald"
            without.mkdir()
            blocks = [{"package": without, "ped_name": "ig_bald", "char_id": 1}, {"package": with_fur, "ped_name": "ig_furry", "char_id": 5}]
            blob = profiles.fur_blob(blocks)
            magic, banks, slice_size, _ = struct.unpack_from("<4I", blob, 0)
            self.assertEqual((magic, banks, slice_size), (profiles.FUR_MAGIC, 2, 512))
            self.assertEqual(struct.unpack_from("<4I", blob, 64), (0, 0, 0, 0))  # no fur: no offset, no slices, no id
            offset, slices, char_id, mip_offset = struct.unpack_from("<4I", blob, 80)
            self.assertEqual((offset, slices, char_id), (profiles.FUR_HEADER_BYTES, 6, 5))
            self.assertEqual(mip_offset, offset + 6 * 512 * 512 * 4)  # the mip chains of the two noise slices follow the slices
            self.assertEqual(len(blob), mip_offset + 2 * profiles.FUR_MIP_BYTES)
            self.assertEqual(blob[offset:offset + 4], bytes((1, 0, 3, 255)))  # the first texel of slice 0 is the RGBA the strip had

    def test_noise_mips_are_the_box_averages_and_fit_the_shader_layout(self):
        self.assertEqual(profiles.FUR_MIP_BYTES, 349524)  # the constant the shader and the loader use
        raw = bytearray(512 * 512 * 4 * 5)
        for texel in range(512 * 512):  # noise slice 4: 0 and 255 in alternate columns, so every mip texel averages to about 127.5
            raw[4 * 512 * 512 * 4 + texel * 4] = 255 if (texel & 1) else 0
        mips = profiles.fur_noise_mips(bytes(raw), 5)
        self.assertEqual(len(mips), profiles.FUR_MIP_BYTES)
        self.assertIn(mips[0], (127, 128))  # level 1, first texel
        self.assertIn(mips[-4], (127, 128))  # level 9 is a single texel

    def test_oversized_fur_is_refused_by_the_generator(self):
        self.assertEqual(profiles.FUR_MAX_BYTES, 512 << 20)
        source = (HERE / "vtoon" / "vtoon_gen9_profiles.py").read_text(encoding="utf-8")
        self.assertIn("FUR_HEADER_BYTES + len(payload) > FUR_MAX_BYTES", source)

    def test_missing_fur_gives_empty_file(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(profiles.fur_blob([{"package": Path(folder), "ped_name": "ig_bald", "char_id": 1}]), b"")

    def test_misfit_strip_gets_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            narrow = make_package(folder, "ig_narrow", 6, width=256)
            with self.assertRaises(ValueError):
                profiles.fur_slices(narrow / "vtoon_profiles" / "vtoon_fur_ig_narrow.png")
            only_maps = make_package(folder, "ig_maps", profiles.FUR_PARAM_SLICES)
            with self.assertRaises(ValueError):
                profiles.fur_slices(only_maps / "vtoon_profiles" / "vtoon_fur_ig_maps.png")

    def test_profile_header_carries_the_size_and_crc_of_the_fur_file(self):
        source = (HERE / "vtoon" / "vtoon_gen9_profiles.py").read_text(encoding="utf-8")
        self.assertIn("header += [len(fur), (zlib.crc32(fur) & 0xFFFFFFFF) if fur else 0, 0, 0]", source)
        cpp = read_source("vtoon_bump_gen9.hpp")
        self.assertRegex(cpp, r"furSize\s*=\s*head\[12\]")
        self.assertRegex(cpp, r"furCrc\s*=\s*head\[13\]")


class FurWiringTest(unittest.TestCase):
    def test_loader_checks_header_before_trusting_data(self):
        source = read_source("vtoon_fur_gen9.hpp")
        checks = read_source("vtoon_fur_validate.hpp")  # the checks of the file live in a header of their own (pure C++: its test runs without the game)
        self.assertIn('#include "vtoon_fur_validate.hpp"', source)
        for needle in ("kFurMagic", "head[1] != banks", "head[2] != kFurSliceSize", "entry[2] < 1u || entry[2] > 31u",
                       "uint64_t(entry[0]) + uint64_t(entry[1]) * sliceBytes > size"):
            self.assertIn(needle, checks)
        self.assertIn("UploadBytesBuffer(", source)

    def test_geometry_shader_grows_fins_only_and_bounds_its_output(self):
        source = read_source("vtoon_fur_gs.hlsl")
        self.assertRegex(source, r"\[maxvertexcount\(\d+\)\]")
        self.assertIn("furCamera.y > 1.5 && furCamera.y < 2.5", source)  # probe 2: emit nothing

    def test_fin_pixel_shader_cuts_before_writing_and_skips_native_replica(self):
        source = read_source("vtoon_material.hlsl")
        fur = source[source.index("#ifdef VTOON_FUR\n#include \"vtoon_fur_data.hlsli\""):]
        fur = fur[:fur.index("#else")]
        self.assertLess(fur.index("VToonFurPixel("), fur.index("return FinGBuffer(i, furAlbedo, followFade)"))
        self.assertNotIn("NativePedA(", fur)
        self.assertNotIn("PedAvatarBody(", fur)

    def test_fins_follow_the_fade_motion_and_mask_of_the_avatar(self):
        native = read_source("vtoon_ped_native_a.hlsli")
        self.assertIn("bool PedFadeDropped(PedInput i)", native)
        fin = native[native.index("GBufferOut FinGBuffer("):]
        self.assertIn("if (followFade && PedFadeDropped(i)) discard;", fin)
        self.assertIn("saturate(i.colorTerms.z) + 260.0f / 255.0f", fin)  # t3.w of an undamaged non-skin pixel, not gPed[8].y
        self.assertNotIn("gPed[8]", fin)
        geometry = read_source("vtoon_fur_gs.hlsl")
        self.assertIn("fin.prevClip.xy +=", geometry)  # the tip's previous position moves with the tip
        self.assertNotIn("normalize(tri[v]", geometry)
        mask = read_source("vtoon_mask.hlsl")
        self.assertIn("VToonFurPixel(furBankInfo.x, furBankInfo.y, furBankInfo.w, uv, furData, texel.a, base)", mask)
        script = (HERE / "vtoon" / "build_trace.bat").read_text(encoding="utf-8", errors="replace")
        self.assertIn("-Vn g_maskOnlyFur", script)
        self.assertIn("-Vn g_maskOnlyTbnFur", script)
        self.assertIn("g_maskOnlyTbnFur", read_source("vtoon_fur_draw.hpp"))

    def test_fur_mask_shader_inputs_are_typed_like_the_geometry_shader_outputs(self):
        # registers follow the order and types of the declared inputs: a pixel shader that does not declare the whole output of the geometry
        # shader gets TEXCOORD11 on another register and creating the pipeline answers E_INVALIDARG ("mismatched hardware registers"); the fur
        # then vanishes, because the fin draw needs both pipelines (the WARP test CheckFurPipelines creates them with the debug layer on)
        mask = read_source("vtoon_mask.hlsl")
        self.assertIn("float4 uvFull : TEXCOORD0, float4 normalFull : TEXCOORD1", mask)
        self.assertIn("float4 damageIn : TEXCOORD7, float3 colorTermsIn : TEXCOORD2, float4 prevClipIn : TEXCOORD10, float2 furData : TEXCOORD11", mask)
        geometry = read_source("vtoon_fur_gs.hlsl")
        self.assertIn("float4 uvWet : TEXCOORD0;", geometry)
        self.assertIn("float4 normalTat : TEXCOORD1;", geometry)

    def test_noise_is_read_with_the_mip_the_screen_footprint_asks_for(self):
        shader = read_source("vtoon_fur_ps.hlsli")
        self.assertIn("FurNoiseLod(", shader)
        self.assertIn("ddx(noiseUv)", shader)
        self.assertIn("FurNoiseMip(", read_source("vtoon_fur_data.hlsli"))

    def test_noise_mip_index_is_safe_for_undefined_derivatives(self):
        # derivatives of a pixel whose neighbours returned are undefined: a NaN lod became a huge level and a read far outside the buffer,
        # a GPU fault in the mask shader (ERR_GFX_STATE in game)
        data = read_source("vtoon_fur_data.hlsli")
        self.assertIn("!(lod > 0.0) || !isfinite(lod)", data)
        self.assertIn("min((uint)floor(lod), 8u)", data)
        self.assertIn("level = clamp(level, 1u, 9u);", data)

    def test_noise_slice_read_stays_inside_the_bank(self):
        shader = read_source("vtoon_fur_ps.hlsli")
        self.assertIn("clamp(uint(round(regionTap.r * 255.0)), 4u, sliceCount - 1u)", shader)
        self.assertIn("uint4 FurBank(uint charId)", read_source("vtoon_fur_data.hlsli"))

    def test_hot_reload_log_names_the_keys_the_swap_runs_flip(self):
        # the harness flips flat_light and fur with F10 inside one session; the reload log is the proof that the swap took
        source = read_source("vtoon_asi.cpp")
        reload_line = source[source.index('"F10 #%u'):]
        reload_line = reload_line[:reload_line.index("fresh.deferredPass);")]
        for needle in ("flat_light=%.2f", "rain_wetness=%.2f", "fur=%u", "fresh.flatLight", "fresh.rainWetness", "fresh.furMode"):
            self.assertIn(needle, reload_line)

    def test_ini_key_gets_clamped_mode(self):
        self.assertRegex(read_source("vtoon_opacity.hpp"), r"L\"fur\", 1, ini\.c_str\(\)\)\), 0, 8\)")

    def test_fur_passes_exist_in_the_build_script(self):
        script = (HERE / "vtoon" / "build_trace.bat").read_text(encoding="utf-8", errors="replace")
        self.assertIn("vtoon_fur_gs.hlsl", script)
        self.assertIn("VTOON_FUR=1", script)
        self.assertIn("VToonTrace_fur.bin", script)

    def test_fin_draws_use_the_two_extra_root_parameters(self):
        source = read_source("vtoon_fur_draw.hpp")
        self.assertRegex(source, r"SetGraphicsRootShaderResourceView\(\s*11")
        self.assertRegex(source, r"SetGraphicsRoot32BitConstants\(\s*12")


if __name__ == "__main__":
    unittest.main()
