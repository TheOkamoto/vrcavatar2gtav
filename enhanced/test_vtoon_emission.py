"""Blinking / scrolling emission: the packing of the resource and the wiring of the overlay that reads it."""
import configparser
import importlib.util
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
        return (VTOON / name).read_text(encoding="utf-8")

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
        self.assertIn("params[6].ParameterType = D3D12_ROOT_PARAMETER_TYPE_UAV;", signature)
        live = self.read("vtoon_live.hpp")
        self.assertIn("SetGraphicsRootShaderResourceView(5, vtoon_gen9::emissionBuffer", live)
        self.assertIn("SetGraphicsRootUnorderedAccessView(6, vtoon_gen9::g_defCbProbe", live)
        self.assertIn('104 RCDATA "vtoon_emission.bin"', self.read("vtoon_panels.rc"))
        self.assertIn("UploadEmission", self.read("vtoon_asi.cpp"))


if __name__ == "__main__":
    unittest.main()
