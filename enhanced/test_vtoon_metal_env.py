"""Metal that reflects an environment (the rings, buckles and chains of the Danzai Bunny were pitch black, 29/12/2026): the Enhanced adds a procedural environment term to ApplyLilReflection,
weighted by the metallic value, and leaves the Legacy file and every non-metal exactly as they were."""

from pathlib import Path
import re
import unittest

REPO = Path(__file__).resolve().parent.parent
EXPORT = (REPO / "enhanced" / "vtoon" / "vtoon_core_export.cpp").read_text(encoding="utf-8")
LEGACY = (REPO / "scripts" / "vtoon_asi" / "vtoon_reflection_hlsl.hpp").read_text(encoding="utf-8")
HOST = (REPO / "enhanced" / "vtoon" / "u2r_host_gen9.hpp").read_text(encoding="utf-8")
MENU = (REPO / "enhanced" / "vtoon" / "u2r_menu_test_gen9.hpp").read_text(encoding="utf-8")


def squeeze(text):
    return re.sub(r"\s+", " ", text)


class MetalEnvironmentTest(unittest.TestCase):
    def test_the_legacy_file_is_not_touched(self):
        self.assertNotIn("ApplyLilMetalEnv", LEGACY)
        self.assertIn("float3 outCol = litColor - metallicVal * litColor;", LEGACY)

    def test_the_export_adds_the_term_right_after_the_diffuse_is_zeroed(self):
        text = squeeze(EXPORT)
        self.assertIn('const std::string metalAnchor = "float3 outCol = litColor - metallicVal * litColor;";', text)
        self.assertIn("ApplyLilMetalEnv(outCol, albedo, worldNorm, viewVec, lightDir, lightColor, shadowAtten, reflColor, reflParams);", text)
        self.assertIn("if (declPos == std::string::npos) return 8;", text)
        self.assertIn("if (metalPos == std::string::npos) return 9;", text)

    def test_non_metal_surface_gets_nothing(self):
        self.assertIn("if (metallicVal <= 0.001) return outCol;", squeeze(EXPORT))

    def test_the_reflection_is_scaled_by_the_metallic_value_and_capped(self):
        text = squeeze(EXPORT)
        self.assertIn("min(metallicVal * reflColor.w, 1.0).xxx", text)
        self.assertIn("min(envReflect, lightColor * 4.0)", text)

    def test_the_environment_follows_the_light_of_the_hour(self):
        text = squeeze(EXPORT)
        self.assertIn("float3 envReflect = (lightColor * envScalar) * reflColor.rgb", text)  # lightColor carries the sun, the ambient and the exposure: dark at night, never glowing

    def test_the_environment_is_always_added_whatever_the_blend_mode_of_the_material(self):
        text = squeeze(EXPORT)
        self.assertIn("min(metallicVal * reflColor.w, 1.0).xxx, 1.0);", text)
        self.assertNotIn("float envBlend", text)

    def test_the_set_verb_wants_a_real_number_and_a_parameter_that_exists(self):
        text = squeeze(MENU)
        self.assertIn("!std::isfinite(parsed)", text)
        self.assertIn("*numberEnd != '\\0'", text)
        self.assertIn("bridge.parameter(name, missing) == missing", text)

    def test_the_menu_script_can_set_parameter_for_the_game_tests(self):
        self.assertIn('verb == "set"', MENU)
        self.assertIn("bridge.setParameter(name, value);", MENU)
        self.assertIn("bridge.setParameter = [&runtime](const std::string& name, float value) { runtime.SetParameter(name, value); };", HOST)


if __name__ == "__main__":
    unittest.main()
