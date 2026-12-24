"""Blinking / scrolling emission: the packing of the resource and the wiring of the overlay that reads it."""

import unittest as _unittest_guard

try:
    import PIL  # noqa: F401
except ImportError:  # the data files of the VToon need Pillow; a machine without it skips these tests instead of failing the suite
    raise _unittest_guard.SkipTest("Pillow is not installed")

import configparser
import importlib.util
import re
import struct
import tempfile
import unittest
from pathlib import Path

from PIL import Image

VTOON = Path(__file__).resolve().parent / "vtoon"


def load_profiles_module():
    spec = importlib.util.spec_from_file_location("vtoon_gen9_profiles", VTOON / "vtoon_gen9_profiles.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class EmissionPackingTest(unittest.TestCase):
    def setUp(self):
        self.profiles = load_profiles_module()

    def make_package(self, folder, effect_line=True, strip=True):
        (folder / "vtoon_profiles").mkdir()
        if strip:
            Image.new("RGBA", (4, 8), (10, 20, 30, 255)).save(folder / "vtoon_profiles" / "vtoon_emission_demo.png")
        lines = ["[Char_1]", "emis_png = vtoon_profiles\\vtoon_emission_demo.png"]
        if effect_line:
            lines.append("emis_anim0 = " + ",".join(str(value) for value in range(1, 17)))
        ini = configparser.ConfigParser(interpolation=None)
        ini.read_string("\n".join(lines))
        return ini

    def test_effect_numbers_and_slices_are_packed_after_the_header(self):
        with tempfile.TemporaryDirectory() as raw:
            package = Path(raw)
            ini = self.make_package(package)
            target = package / "emission.bin"
            self.profiles.write_emission_bin(target, package, ini, "Char_1")
            data = target.read_bytes()
            self.assertEqual(struct.unpack("<IIII", data[:16]), (1, 2, 4, 0))
            numbers = struct.unpack("<128f", data[16:16 + 512])
            self.assertEqual(numbers[:16], tuple(float(value) for value in range(1, 17)))
            self.assertEqual(numbers[16:], (0.0,) * 112)
            self.assertEqual(len(data), 16 + 512 + 4 * 8 * 4)
            self.assertEqual(data[16 + 512:16 + 512 + 4], bytes((10, 20, 30, 255)))

    def test_missing_effect_and_missing_strip_write_empty_header(self):
        for effect_line, strip in ((False, True), (True, False)):
            with tempfile.TemporaryDirectory() as raw:
                package = Path(raw)
                ini = self.make_package(package, effect_line, strip)
                target = package / "emission.bin"
                self.profiles.write_emission_bin(target, package, ini, "Char_1")
                self.assertEqual(target.read_bytes(), struct.pack("<IIII", 0, 0, 0, 0))


class EmissionWiringTest(unittest.TestCase):
    def read(self, name):
        return re.sub(r"//[^\n]*", "", (VTOON / name).read_text(encoding="utf-8"))

    def test_overlay_adds_the_emission_unlit_outside_the_outline(self):
        overlay = self.read("vtoon_deferred.hlsl")
        self.assertIn('#include "vtoon_emission_gen9.hlsli"', overlay)
        self.assertIn("if (!onOutline) shaded += VToonAnimEmission(uv, charBank, asfloat(layer));", overlay)
        self.assertNotIn("30.0 * VToonAnimEmission", overlay)

    def test_emission_buffer_register_and_squared_colour_like_legacy(self):
        include = self.read("vtoon_emission_gen9.hlsli")
        self.assertIn("ByteAddressBuffer emisBuf : register(t4, space3);", include)
        self.assertIn("0x32434D56u", include)
        self.assertIn("return emission * emission * blendMask * lerp(1.0, wave, blink.x);", include)

    def test_root_signature_and_binding_follow_the_new_slot(self):
        signature = self.read("vtoon_gen9.hpp")
        self.assertIn("params[5].Descriptor = {4, 3, D3D12_ROOT_DESCRIPTOR_FLAG_DATA_STATIC};", signature)
        # overlay root: ..., emission (5), avatar profiles (6), optional probe UAV (7)
        self.assertIn("params[7].ParameterType = D3D12_ROOT_PARAMETER_TYPE_UAV;", signature)
        self.assertIn("d.NumParameters = 7;", signature)
        self.assertIn("d.NumParameters = 8;", signature)
        self.assertIn("for (UINT i = 2; i < 7; ++i) params[i].ShaderVisibility = D3D12_SHADER_VISIBILITY_PIXEL;", signature)
        live = self.read("vtoon_live.hpp") + self.read("vtoon_deferred_draw.hpp")
        self.assertIn("SetGraphicsRootShaderResourceView(5, vtoon_gen9::emissionBuffer", live)
        self.assertIn("SetGraphicsRootUnorderedAccessView(7, vtoon_gen9::g_defCbProbe", live)
        asi = self.read("vtoon_asi.cpp")
        self.assertIn("UploadEmission", asi)
        self.assertIn('L"VToonTrace_emission.bin"', asi)
        self.assertIn("const auto& emission = blobs[3];", asi)

    def test_asi_reads_panels_from_files_beside_the_asi_not_embedded(self):
        # embedded RCDATA made the ASI 138 MB with four avatars (Legacy: 1.4 MB); the data is about 35 MB per avatar
        asi = self.read("vtoon_asi.cpp")
        self.assertIn('ReadSidecar(folder + L"VToonTrace_profiles.bin"', asi)
        for name in ("panels", "normal", "bump2nd", "emission"):
            self.assertIn(f'L"VToonTrace_{name}.bin"', asi)
        self.assertNotIn("FindResourceW", asi)
        batch = self.read("build_trace.bat")
        self.assertNotIn("rc.exe", batch)
        self.assertNotIn("vtoon_panels.res", batch)
        for name in ("panels", "normal", "bump2nd", "emission"):
            self.assertIn(f"copy /y vtoon_{name}.bin VToonTrace_{name}.bin", batch)
        self.assertFalse((VTOON / "vtoon_panels.rc").exists())

    def test_translucent_pass_draws_the_emission_too(self):
        # The Legacy MainForwardAlpha adds the emission as well; a translucent emissive part (a visor, a lace edge) went dark in the Enhanced
        material = self.read("vtoon_material.hlsl")
        self.assertIn('#include "vtoon_emission_gen9.hlsli"', material)
        self.assertIn("lit += VToonAnimEmission(uv, charBank, asfloat(bumpMode));", material)
        signature = self.read("vtoon_gen9.hpp")
        self.assertIn("params[9].Descriptor = {4,3,D3D12_ROOT_DESCRIPTOR_FLAG_DATA_STATIC};", signature)
        self.assertIn("d.NumParameters = 13;", signature)  # 11 plus the fur data and the fur camera
        live = self.read("vtoon_live.hpp") + self.read("vtoon_deferred_draw.hpp")
        self.assertIn("SetGraphicsRootShaderResourceView(9, vtoon_gen9::emissionBuffer->GetGPUVirtualAddress())", live)
        # both passes use one clock, and the translucent pass hands it over where it reads no normal map
        self.assertEqual(live.count("EmissionSeconds()"), 3)
        self.assertIn("std::memcpy(&lighting.bumpMode, &seconds, sizeof(lighting.bumpMode));", live)

    def test_edge_texels_are_clamped_like_the_legacy_sampler(self):
        # The uv is wrapped with frac before the fetch; masking the texel index instead of clamping it blended the opposite edge
        # into the border, a moving line of light while the effect scrolled.
        include = self.read("vtoon_emission_gen9.hlsli")
        self.assertIn("clamp(xy, int2(0, 0), int2(int(sliceSize) - 1, int(sliceSize) - 1))", include)
        self.assertNotIn("& (sliceSize - 1u)", include)

    def test_resource_that_does_not_fit_its_header_is_refused_before_upload(self):
        header = self.read("vtoon_bump_gen9.hpp")
        self.assertIn("EmissionBlobFits(static_cast<const uint8_t*>(raw), size)", header)
        self.assertIn("length > size - offset", header)
        self.assertIn("PASS emission blob", (VTOON / "vtoon_trace_test.cpp").read_text(encoding="utf-8"))

    def test_third_ped_needs_the_second(self):
        batch = (VTOON / "build_trace.bat").read_text(encoding="utf-8")
        self.assertIn("if defined VTOON_EXTRA_PED2 if not defined VTOON_EXTRA_PED (", batch)

    def test_fourth_ped_needs_the_third_and_passes_all_three_extras(self):
        # a story NPC (ig_amandatownley) is the fourth profile bank after the three protagonists
        batch = (VTOON / "build_trace.bat").read_text(encoding="utf-8")
        self.assertIn("if defined VTOON_EXTRA_PED3 if not defined VTOON_EXTRA_PED2 (", batch)
        self.assertIn('--extra-ped "%VTOON_EXTRA_PED%" --extra-ped "%VTOON_EXTRA_PED2%" --extra-ped "%VTOON_EXTRA_PED3%"', batch)


class EmissionRobustnessTest(unittest.TestCase):
    def setUp(self):
        self.profiles = load_profiles_module()

    def parse_effects(self, lines):
        ini = configparser.ConfigParser(interpolation=None)
        ini.read_string("[Char_1]\n" + "\n".join(lines))
        return self.profiles.read_emission_effects(ini)

    def test_comment_malformed_and_non_finite_lines(self):
        good = ",".join(str(value) for value in range(1, 17))
        nan_line = ",".join(["nan"] + ["1"] * 15)
        effects = self.parse_effects([f"emis_anim0 = {good} ; blinks", "emis_anim1 = alpha,beta", f"emis_anim2 = {nan_line}"])
        self.assertEqual(len(effects), 1)
        self.assertEqual(effects[0], [float(value) for value in range(1, 17)])

    def test_gap_in_the_effect_numbers_is_padded_with_empty_effects(self):
        good = ",".join(["2"] * 16)
        effects = self.parse_effects([f"emis_anim2 = {good}"])
        self.assertEqual(len(effects), 3)
        self.assertEqual(effects[0], [0.0] * 16)
        self.assertEqual(effects[2], [2.0] * 16)

    def test_strips_that_cannot_fit_write_empty_header(self):
        for size in ((5, 10), (4, 6), (4, 4)):  # not a power of two, height not a multiple, a single slice
            with tempfile.TemporaryDirectory() as raw:
                package = Path(raw)
                (package / "vtoon_profiles").mkdir()
                Image.new("RGBA", size, (1, 2, 3, 255)).save(package / "vtoon_profiles" / "vtoon_emission_demo.png")
                ini = configparser.ConfigParser(interpolation=None)
                ini.read_string("[Char_1]\nemis_png = vtoon_profiles\\vtoon_emission_demo.png\nemis_anim0 = " + ",".join(["1"] * 16))
                target = package / "emission.bin"
                self.profiles.write_emission_bin(target, package, ini, "Char_1")
                self.assertEqual(target.read_bytes(), struct.pack("<IIII", 0, 0, 0, 0), size)

    def test_directory_listing_banks_points_into_aligned_blobs(self):
        blobs = [struct.pack("<IIII", 0, 0, 0, 0), bytes(16 + 512 + 2 * 4 * 4 * 4)]
        with tempfile.TemporaryDirectory() as raw:
            target = Path(raw) / "emission.bin"
            self.profiles._write_vmc2_container(target, blobs)
            data = target.read_bytes()
        magic, count = struct.unpack("<II", data[:8])
        self.assertEqual((magic, count), (0x32434D56, 2))
        for index, blob in enumerate(blobs):
            offset, length = struct.unpack("<II", data[8 + index * 8:16 + index * 8])
            self.assertEqual(offset % 4, 0)
            self.assertEqual(data[offset:offset + length], blob)


if __name__ == "__main__":
    unittest.main()
