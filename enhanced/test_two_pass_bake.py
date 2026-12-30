"""The sheer bake of a fabric that lilToon draws twice (the belly of the Serene, 30/12/2026): the TwoPassTransparent shaders blend the front faces
in the pre pass (FORWARD_BACK, kept where alpha >= _PreCutoff) and again in the main pass, so the skin under the fabric shows through (1 - alpha) ** 2,
not (1 - alpha). The Enhanced builder (VRC2GTAV_BUILD_GEN9) bakes it that way; the Legacy builder stays as it was."""

import os
from pathlib import Path
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parent.parent
TOOLS = REPO / "scripts" / "common_tools"
sys.path.insert(0, str(TOOLS))
import blender_sheer_garment_layer as sheer  # noqa: E402
import numpy as numpy_mod  # noqa: E402

HELPER = (TOOLS / "blender_hair_helper.py").read_text(encoding="utf-8")
LAYER = (TOOLS / "blender_sheer_garment_layer.py").read_text(encoding="utf-8")
ATLAS = (TOOLS / "universal_atlas_builder.py").read_text(encoding="utf-8")
SERENE_SUIT_SHADER = "9cf054060007d784394b8b0bb703e441"  # lts_twotrans_o, the shader of B_Suit
PRE_PASS = {"cull": 2.0, "cutoff": 0.5, "out_type": 0.0, "src_blend": 1.0, "dst_blend": 10.0, "colour": [1.0, 1.0, 1.0, 1.0]}
LITE_SHADER_GUIDS = frozenset({"82226adb1a0b8c4418f574cfdcf523da", "62df797f407281640a224388953448cc"})  # ltsl_twotrans, ltsl_twotrans_o
SIX_SHADER_GUIDS = LITE_SHADER_GUIDS | {
    "6a77405f7dfdc1447af58854c7f43f39",  # lts_twotrans
    SERENE_SUIT_SHADER,  # lts_twotrans_o
    "7e398ea50f9b70045b1774e05b46a39f",  # lts_tess_twotrans
    "7e61dbad981ad4f43a03722155db1c6a",  # lts_tess_twotrans_o
}
PARENT_GUID = "0123456789abcdef0123456789abcdef"
ODD_MATERIAL = (  # every property of the pre pass away from its default, so that a wrong key or a lost default shows
    "Material:\n  m_Name: Odd\n  m_Shader: {fileID: 4800000, guid: " + SERENE_SUIT_SHADER + ", type: 3}\n"
    "  m_SavedProperties:\n    serializedVersion: 3\n    m_Floats:\n    - _PreCull: 1\n    - _PreCutoff: 0.33\n    - _PreOutType: 2\n"
    "    - _PreSrcBlend: 5\n    - _PreDstBlend: 7\n    m_Colors:\n    - _PreColor: {r: 0.5, g: 0.6, b: 0.7, a: 0.8}\n"
)
ODD_PRE_PASS = {"cull": 1.0, "cutoff": 0.33, "out_type": 2.0, "src_blend": 5.0, "dst_blend": 7.0, "colour": [0.5, 0.6, 0.7, 0.8]}


def region(**changes):
    """A region of the atlas; `cutoff` is the _PreCutoff of the pre pass, `main_cutoff` the _Cutoff of the main pass (0.001 like the Serene's suit)."""
    result = {"shader_guid": SERENE_SUIT_SHADER, "cull_mode": 0.0, "cutoff": 0.001, "pre_pass": dict(PRE_PASS)}
    for key, value in changes.items():
        if key == "main_cutoff":
            result["cutoff"] = value
        elif key in PRE_PASS:
            result["pre_pass"][key] = value
        else:
            result[key] = value
    return result


class TwoPassCutoffTest(unittest.TestCase):
    def test_the_suit_of_the_serene_is_drawn_twice_with_cutoff_half(self):
        self.assertEqual(sheer.two_pass_cutoff(region()), 0.5)

    def test_the_cutoff_follows_the_material(self):
        self.assertEqual(sheer.two_pass_cutoff(region(cutoff=0.37)), 0.37)
        self.assertEqual(sheer.two_pass_cutoff(region(cutoff=0.0, main_cutoff=0.0)), 0.0)

    def test_main_pass_clips_too_and_the_higher_cutoff_counts(self):
        self.assertEqual(sheer.two_pass_cutoff(region(cutoff=0.615, main_cutoff=0.78)), 0.78)  # Mesh Tights White of the Shinano
        self.assertEqual(sheer.two_pass_cutoff(region(cutoff=0.5, main_cutoff=0.06)), 0.5)
        self.assertEqual(sheer.two_pass_cutoff(region(cutoff=0.0, main_cutoff=0.06)), 0.06)  # Bottom_WB of the Miltina

    def test_the_lite_shaders_clip_both_passes_with_the_main_cutoff(self):
        for guid in LITE_SHADER_GUIDS:
            lite = region(shader_guid=guid, cutoff=0.5, main_cutoff=0.01, out_type=1.0, colour=[0.0, 0.0, 0.0, 1.0])
            self.assertEqual(sheer.two_pass_cutoff(lite), 0.01)
            self.assertIsNone(sheer.two_pass_cutoff(region(shader_guid=guid, cull=1.0)))
        self.assertEqual(sheer.TWO_PASS_LITE_SHADER_GUIDS, LITE_SHADER_GUIDS)

    def test_region_without_main_cutoff_uses_the_shader_default(self):
        bare = region(cutoff=0.2)
        del bare["cutoff"]
        self.assertEqual(sheer.two_pass_cutoff(bare), 0.5)  # _Cutoff of the lilToon twotrans shaders is 0.5 by default

    def test_the_lite_shaders_keep_the_culling_and_blend_rules(self):
        for guid in LITE_SHADER_GUIDS:
            self.assertIsNone(sheer.two_pass_cutoff(region(shader_guid=guid, src_blend=5.0)))
            self.assertIsNone(sheer.two_pass_cutoff(region(shader_guid=guid, cull_mode=1.0)))

    def test_the_six_shaders_are_the_ones_of_the_lilToon_package(self):
        self.assertEqual(sheer.TWO_PASS_SHADER_GUIDS, SIX_SHADER_GUIDS)

    def test_every_lilToon_two_pass_shader_counts(self):
        for guid in sheer.TWO_PASS_SHADER_GUIDS - sheer.TWO_PASS_LITE_SHADER_GUIDS:
            self.assertEqual(sheer.two_pass_cutoff(region(shader_guid=guid)), 0.5)
        for guid in sheer.TWO_PASS_LITE_SHADER_GUIDS:
            self.assertEqual(sheer.two_pass_cutoff(region(shader_guid=guid)), 0.001)
        self.assertEqual(len(sheer.TWO_PASS_SHADER_GUIDS), 6)

    def test_another_shader_is_drawn_once(self):
        self.assertIsNone(sheer.two_pass_cutoff(region(shader_guid="00000000000000000000000000000000")))

    def test_region_without_pre_pass_data_is_drawn_once(self):
        legacy = region()
        del legacy["pre_pass"]
        self.assertIsNone(sheer.two_pass_cutoff(legacy))
        self.assertIsNone(sheer.two_pass_cutoff(None))
        self.assertIsNone(sheer.two_pass_cutoff({}))

    def test_front_faces_culled_in_either_pass_are_drawn_once(self):
        self.assertIsNone(sheer.two_pass_cutoff(region(cull=1.0)))
        self.assertIsNone(sheer.two_pass_cutoff(region(cull_mode=1.0)))

    def test_pre_pass_that_does_not_blend_like_the_main_pass_is_left_alone(self):
        self.assertIsNone(sheer.two_pass_cutoff(region(src_blend=5.0)))
        self.assertIsNone(sheer.two_pass_cutoff(region(dst_blend=1.0)))
        self.assertIsNone(sheer.two_pass_cutoff(region(out_type=1.0)))
        self.assertIsNone(sheer.two_pass_cutoff(region(colour=[0.0, 0.0, 0.0, 1.0])))
        self.assertIsNone(sheer.two_pass_cutoff(region(colour=[2.0, 1.0, 1.0, 1.0])))  # _PreColor is HDR: brighter than white is not white either


class TwoPassAlphaTest(unittest.TestCase):
    def mix(self, alphas, slots, cutoffs):
        return sheer.two_pass_alpha(numpy_mod.array(alphas, dtype=numpy_mod.float32)[:, None], numpy_mod.array(slots), cutoffs)[:, 0]

    def test_the_belly_of_the_serene_keeps_quarter_of_the_skin(self):
        mixed = self.mix([0.516], [4], {4: 0.5})
        self.assertAlmostEqual(float(mixed[0]), 1.0 - 0.484 ** 2, places=5)  # 0.766: 23% of the skin shows, not 48%

    def test_texel_at_the_exact_cutoff_is_blended_twice(self):
        mixed = self.mix([0.5], [4], {4: 0.5})
        self.assertAlmostEqual(float(mixed[0]), 0.75, places=6)

    def test_texel_under_the_cutoff_is_blended_once(self):
        mixed = self.mix([0.45, 0.10], [4, 4], {4: 0.5})
        self.assertAlmostEqual(float(mixed[0]), 0.45, places=6)
        self.assertAlmostEqual(float(mixed[1]), 0.10, places=6)

    def test_slot_without_cutoff_is_blended_once(self):
        mixed = self.mix([0.6, 0.6], [4, 9], {4: 0.5})
        self.assertAlmostEqual(float(mixed[0]), 0.84, places=5)
        self.assertAlmostEqual(float(mixed[1]), 0.6, places=6)

    def test_opaque_texels_stay_opaque_and_the_mix_never_lowers_the_alpha(self):
        alphas = numpy_mod.linspace(0.0, 1.0, 101).tolist()
        mixed = self.mix(alphas, [4] * 101, {4: 0.0})
        self.assertAlmostEqual(float(mixed[-1]), 1.0, places=6)
        self.assertTrue(all(float(after) >= before - 1e-6 for before, after in zip(alphas, mixed)))


class WiringTest(unittest.TestCase):
    def setUp(self):
        self.original = sheer._bake_group
        self.calls = []

        def recorder(*args):
            self.calls.append(args)
            return 1, {4}

        sheer._bake_group = recorder

    def tearDown(self):
        sheer._bake_group = self.original

    def test_without_cutoffs_the_bake_group_gets_the_four_arguments_of_before(self):
        sheer.bake_see_through(object(), object(), [4])
        self.assertEqual(len(self.calls[0]), 4)

    def test_the_cutoffs_reach_the_bake_group(self):
        sheer.bake_see_through(object(), object(), [4], pre_cutoffs={4: 0.5})
        self.assertEqual(self.calls[0][4], {4: 0.5})

    def test_only_the_enhanced_builder_asks_for_the_second_pass(self):
        self.assertIn('if os.environ.get("VRC2GTAV_BUILD_GEN9") == "1":\n            for sheer_slot in sheer_slots:\n                pre_cutoff = blender_sheer_garment_layer.two_pass_cutoff(slot_regions.get(sheer_slot))', HELPER)
        self.assertIn("slot_queues=sheer_queues, pre_cutoffs=pre_cutoffs)", HELPER)
        self.assertIn("                if pre_cutoff is not None:\n                    pre_cutoffs[sheer_slot] = pre_cutoff", HELPER)  # a cutoff of 0.0 counts
        self.assertIn('    if pre_pass is not None:\n        material_info["pre_pass"] = pre_pass', ATLAS)
        self.assertIn('    pre_pass: Optional[Dict[str, Any]] = None\n    if os.environ.get("VRC2GTAV_BUILD_GEN9") == "1":', ATLAS)

    def test_the_log_line_comes_only_for_the_slots_that_were_baked(self):
        self.assertIn('            if sheer_slot in baked_slots:\n                alpha_thresholds[sheer_slot] = 0.0\n                if sheer_slot in pre_cutoffs:\n                    print(f"[VToon] Sheer slot', HELPER)

    def test_the_bake_applies_the_second_pass_before_mixing_the_colours(self):
        apply_at = LAYER.index("texel_alpha = two_pass_alpha(texel_alpha, slot_idx_arr[keep_mask][has_under], pre_cutoffs)")
        mix_at = LAYER.index("mixed_lin = fabric_lin * texel_alpha")
        self.assertLess(apply_at, mix_at)


class AtlasBuilderTest(unittest.TestCase):
    MATERIAL = (
        "Material:\n  m_Name: Suit\n  m_Shader: {fileID: 4800000, guid: 9cf054060007d784394b8b0bb703e441, type: 3}\n"
        "  m_SavedProperties:\n    serializedVersion: 3\n    m_Floats:\n    - _Cull: 0\n    - _PreCull: 2\n    - _PreCutoff: 0.5\n"
        "    - _PreOutType: 0\n    - _PreSrcBlend: 1\n    - _PreDstBlend: 10\n    m_Colors:\n    - _PreColor: {r: 1, g: 1, b: 1, a: 1}\n"
    )

    def parse(self, edition, material=None, parent=None):
        import universal_atlas_builder

        saved = os.environ.get("VRC2GTAV_BUILD_GEN9")
        if edition:
            os.environ["VRC2GTAV_BUILD_GEN9"] = edition
        else:
            os.environ.pop("VRC2GTAV_BUILD_GEN9", None)
        try:
            with tempfile.TemporaryDirectory() as folder:
                mat_path = Path(folder) / "Suit.mat"
                mat_path.write_text(material or self.MATERIAL, encoding="utf-8")
                guid_map = {}
                if parent is not None:
                    parent_path = Path(folder) / "Parent.mat"
                    parent_path.write_text(parent, encoding="utf-8")
                    guid_map[PARENT_GUID] = parent_path
                return universal_atlas_builder.parse_unity_material_file(mat_path, guid_map)
        finally:
            if saved is None:
                os.environ.pop("VRC2GTAV_BUILD_GEN9", None)
            else:
                os.environ["VRC2GTAV_BUILD_GEN9"] = saved

    def test_the_enhanced_builder_writes_the_pre_pass_of_the_material(self):
        info = self.parse("1")
        self.assertEqual(info["pre_pass"], PRE_PASS)
        self.assertEqual(sheer.two_pass_cutoff(info), 0.5)

    def test_the_cutoffs_of_both_passes_come_from_the_material(self):
        first = self.parse("1", self.MATERIAL.replace("    - _PreCutoff: 0.5\n", "    - _PreCutoff: 0.37\n    - _Cutoff: 0.78\n"))
        self.assertEqual((first["pre_pass"]["cutoff"], first["cutoff"], sheer.two_pass_cutoff(first)), (0.37, 0.78, 0.78))
        second = self.parse("1", self.MATERIAL.replace("    - _PreCutoff: 0.5\n", "    - _PreCutoff: 0.9\n    - _Cutoff: 0.2\n"))
        self.assertEqual((second["pre_pass"]["cutoff"], second["cutoff"], sheer.two_pass_cutoff(second)), (0.9, 0.2, 0.9))

    def test_every_property_of_the_pre_pass_is_read_from_its_own_key(self):
        self.assertEqual(self.parse("1", ODD_MATERIAL)["pre_pass"], ODD_PRE_PASS)

    def test_every_property_of_the_pre_pass_is_inherited_from_the_parent(self):
        child = (
            "Material:\n  m_Name: Child\n  m_Shader: {fileID: 4800000, guid: " + SERENE_SUIT_SHADER + ", type: 3}\n"
            "  m_Parent: {fileID: 2100000, guid: " + PARENT_GUID + ", type: 2}\n"
            "  m_SavedProperties:\n    serializedVersion: 3\n    m_Floats:\n    - _Unrelated: 1\n"
        )
        self.assertEqual(self.parse("1", child, ODD_MATERIAL)["pre_pass"], ODD_PRE_PASS)

    def test_material_with_parent_inherits_its_pre_pass(self):
        child = (
            "Material:\n  m_Name: Child\n  m_Shader: {fileID: 4800000, guid: " + SERENE_SUIT_SHADER + ", type: 3}\n"
            "  m_Parent: {fileID: 2100000, guid: " + PARENT_GUID + ", type: 2}\n"
            "  m_SavedProperties:\n    serializedVersion: 3\n    m_Floats:\n    - _PreCull: 2\n"
        )
        parent = self.MATERIAL.replace("    - _PreCutoff: 0.5\n", "    - _PreCutoff: 0.25\n    - _Cutoff: 0.1\n")
        info = self.parse("1", child, parent)
        self.assertEqual((info["pre_pass"]["cutoff"], info["cutoff"], sheer.two_pass_cutoff(info)), (0.25, 0.1, 0.25))

    def test_the_legacy_builder_writes_nothing_new(self):
        self.assertNotIn("pre_pass", self.parse(""))

    def test_the_region_of_the_blender_carries_the_pre_pass_only_for_the_enhanced_builder(self):
        self.assertIn('        if entry_data.get("pre_pass") is not None:', ATLAS)
        self.assertIn('            region_spec["pre_pass"] = entry_data["pre_pass"]', ATLAS)
        self.assertIn('                    "pre_pass": mat_info.get("pre_pass"),', ATLAS)
        self.assertIn('            region_spec["shader_guid"] = str(entry_data.get("shader_guid", ""))', ATLAS)
        self.assertIn('                    "shader_guid": mat_info.get("shader_guid", ""),', ATLAS)
        self.assertIn('                    "cutoff": mat_info.get("cutoff", 0.5),', ATLAS)  # the main cutoff travels with the tile and the region
        self.assertIn('            "cutoff": float(entry_data.get("cutoff", 0.5)),', ATLAS)

    def test_fabric_drawn_twice_gets_its_own_tile(self):
        self.assertIn('dedup_key += ("two_pass", two_pass_cutoff)', ATLAS)
        self.assertIn("                if two_pass_cutoff is not None:", ATLAS)
        self.assertIn('            if os.environ.get("VRC2GTAV_BUILD_GEN9") == "1":\n                import blender_sheer_garment_layer\n', ATLAS)
        self.assertIn("two_pass_cutoff = blender_sheer_garment_layer.two_pass_cutoff(mat_info)", ATLAS)


if __name__ == "__main__":
    unittest.main()
