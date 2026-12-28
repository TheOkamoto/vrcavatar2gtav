"""Two materials may share one atlas tile only when their Main Color 2nd / 3rd layers match (CS-15): a lilac button and a green ribbon painted from
the same texture differ only in those layers, and sharing the tile gave the button the colour of the ribbon."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch


COMMON = Path(__file__).resolve().parents[1] / "scripts" / "common_tools"
with patch.object(sys, "path", [str(COMMON), *sys.path]):
    import vtoon_main_layers as layers


def material(second_color=(0.35, 0.33, 0.76, 0.686), use_second=1.0, mask="", use_third=0.0):
    tex_envs = {"_MainTex": {"path": "ribonColor.png", "scale": (1.0, 1.0), "offset": (0.0, 0.0)}}
    if mask:
        tex_envs["_Main2ndBlendMask"] = {"path": mask, "scale": (1.0, 1.0), "offset": (0.0, 0.0)}
    return {
        "floats": {"_UseMain2ndTex": use_second, "_Main2ndTexBlendMode": 0.0, "_UseMain3rdTex": use_third},
        "colors": {"_Color2nd": list(second_color), "_Color": [1.0, 1.0, 1.0, 1.0]},
        "tex_envs": tex_envs,
    }


class LayerSignatureTest(unittest.TestCase):
    def test_other_layer_color_changes_signature(self):
        button = material(second_color=(0.35, 0.33, 0.76, 0.686))
        ribbon = material(second_color=(0.16, 0.27, 0.16, 1.0))
        self.assertNotEqual(layers.layers_signature(button), layers.layers_signature(ribbon))

    def test_other_layer_mask_changes_signature(self):
        self.assertNotEqual(layers.layers_signature(material(mask="mask.png")), layers.layers_signature(material()))

    def test_same_layers_keep_the_same_signature(self):
        self.assertEqual(layers.layers_signature(material()), layers.layers_signature(material()))

    def test_unused_layer_has_no_signature(self):
        # a material without the 2nd layer keeps sharing its tile whatever colour the unused layer carries
        plain = material(second_color=(0.1, 0.2, 0.3, 1.0), use_second=0.0)
        other = material(second_color=(0.9, 0.8, 0.7, 1.0), use_second=0.0)
        self.assertEqual(layers.layers_signature(plain), ())
        self.assertEqual(layers.layers_signature(plain), layers.layers_signature(other))

    def test_third_layer_is_part_of_the_signature(self):
        with_third = material(use_third=1.0)
        self.assertNotEqual(layers.layers_signature(with_third), layers.layers_signature(material()))

    def test_atlas_builder_uses_signature_for_enhanced_tiles(self):
        source = (COMMON / "universal_atlas_builder.py").read_text(encoding="utf-8")
        self.assertIn("vtoon_main_layers.layers_signature(", source)
        self.assertIn('os.environ.get("VRC2GTAV_BUILD_GEN9") == "1" and raw_mat_path', source)


if __name__ == "__main__":
    unittest.main()
