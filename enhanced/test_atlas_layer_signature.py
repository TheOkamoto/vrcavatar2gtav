"""Two materials may share one atlas tile only when their Main Color 2nd / 3rd layers match (CS-15): a lilac button and a green ribbon painted from
the same texture differ only in those layers, and sharing the tile gave the button the colour of the ribbon."""

from pathlib import Path
import os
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


class LayerSignatureTransformTest(unittest.TestCase):
    """Audit of 29/12/2026 (Codex): the layers and the gradation are drawn through the tiling and the offset of the main texture, and the colour adjust mask has its own."""

    def with_texture(self, key, **changes):
        base = material()
        entry = {"path": "x.png", "scale": (1.0, 1.0), "offset": (0.0, 0.0)}
        entry.update(changes)
        base["tex_envs"][key] = entry
        return base

    def test_main_texture_tiling_and_offset_change_the_signature(self):
        self.assertNotEqual(layers.layers_signature(material()), layers.layers_signature(self.tiled("scale", (2.0, 1.0))))
        self.assertNotEqual(layers.layers_signature(material()), layers.layers_signature(self.tiled("offset", (0.25, 0.0))))

    def tiled(self, field, value):
        base = material()
        base["tex_envs"]["_MainTex"] = dict(base["tex_envs"]["_MainTex"], **{field: value})
        return base

    def test_colour_adjust_mask_changes_the_signature_of_a_material_with_layers(self):
        plain = layers.layers_signature(material())
        self.assertNotEqual(plain, layers.layers_signature(self.with_texture("_MainColorAdjustMask")))
        self.assertNotEqual(layers.layers_signature(self.with_texture("_MainColorAdjustMask")), layers.layers_signature(self.with_texture("_MainColorAdjustMask", offset=(0.5, 0.0))))

    def test_a_material_without_layers_still_has_no_signature(self):
        # the transforms and the mask only count when there is something to bake: plain materials keep sharing their tile
        plain = material(use_second=0.0)
        plain["tex_envs"]["_MainTex"]["scale"] = (3.0, 3.0)
        plain["tex_envs"]["_MainColorAdjustMask"] = {"path": "m.png", "scale": (1.0, 1.0), "offset": (0.0, 0.0)}
        self.assertEqual(layers.layers_signature(plain), ())

    def test_a_gradation_without_a_gradient_texture_does_not_split_the_tile(self):
        # the bake does nothing without the texture: the strength alone must not fragment the atlas
        no_gradient = material(use_second=0.0)
        no_gradient["floats"]["_MainGradationStrength"] = 0.8
        self.assertEqual(layers.layers_signature(no_gradient), ())
        with_gradient = material(use_second=0.0)
        with_gradient["floats"]["_MainGradationStrength"] = 0.8
        with_gradient["tex_envs"]["_MainGradationTex"] = {"path": "gradient.png", "scale": (1.0, 1.0), "offset": (0.0, 0.0)}
        self.assertNotEqual(layers.layers_signature(with_gradient), ())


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


    def test_the_base_colour_map_and_an_adjust_mask_with_an_active_tone_change_count_too(self):
        # audit round 3 (Codex N5): the bake takes the main texture from _MainTex, _BaseMap or _BaseColorMap, and the colour adjust mask decides where the HSVG lands even with no layer
        def with_texture(**changes):
            item = material()
            item["tex_envs"]["_BaseColorMap"] = dict({"path": "x.png", "scale": (1.0, 1.0), "offset": (0.0, 0.0)}, **changes)
            return item

        base = with_texture()
        moved = with_texture(offset=(0.5, 0.0))
        self.assertNotEqual(layers.layers_signature(base), layers.layers_signature(moved))
        tone = material(use_second=0.0)
        tone["colors"]["_MainTexHSVG"] = (0.1, 1.0, 1.0, 1.0)
        first = dict(tone, tex_envs=dict(tone["tex_envs"], _MainColorAdjustMask={"path": "a.png", "scale": (1.0, 1.0), "offset": (0.0, 0.0)}))
        second = dict(tone, tex_envs=dict(tone["tex_envs"], _MainColorAdjustMask={"path": "b.png", "scale": (1.0, 1.0), "offset": (0.0, 0.0)}))
        self.assertNotEqual(layers.layers_signature(first), ())
        self.assertNotEqual(layers.layers_signature(first), layers.layers_signature(second))
        edge = material(use_second=0.0)  # exactly 1e-4 away from neutral: the bake corrects the tone, so the signature has to carry the mask
        edge["colors"]["_MainTexHSVG"] = (0.0001, 1.0, 1.0, 1.0)
        edge["tex_envs"]["_MainColorAdjustMask"] = {"path": "a.png", "scale": (1.0, 1.0), "offset": (0.0, 0.0)}
        self.assertNotEqual(layers.layers_signature(edge), ())
        neutral = material(use_second=0.0)  # a mask with a neutral tone change does nothing: the tile is still shared
        neutral["tex_envs"]["_MainColorAdjustMask"] = {"path": "a.png", "scale": (1.0, 1.0), "offset": (0.0, 0.0)}
        self.assertEqual(layers.layers_signature(neutral), ())


    def test_the_layers_are_drawn_through_the_texture_the_base_colour_loaded(self):
        # audit round 3 (Codex R7, agy 2): the base colour comes from the first of _MainTex, _BaseMap, _BaseColorMap that has a file; the masks use ITS tiling and offset on the Enhanced
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            real = os.path.join(folder, "base.png")
            open(real, "wb").write(b"x")
            tex = {"_MainTex": {"path": "", "scale": (9.0, 9.0), "offset": (0.0, 0.0)}, "_BaseColorMap": {"path": real, "scale": (2.0, 3.0), "offset": (0.5, 0.0)}}
            with patch.dict(os.environ, {"VRC2GTAV_BUILD_GEN9": "1"}):
                self.assertEqual(layers.main_texture_entry(tex)["scale"], (2.0, 3.0))  # _MainTex has no file: the loader went on to _BaseColorMap
                tex["_MainTex"]["path"] = real
                self.assertEqual(layers.main_texture_entry(tex)["scale"], (9.0, 9.0))  # a file in _MainTex: it comes first
            with patch.dict(os.environ, {"VRC2GTAV_BUILD_GEN9": "0"}):
                tex["_MainTex"]["path"] = ""
                self.assertEqual(layers.main_texture_entry(tex)["scale"], (9.0, 9.0))  # the Legacy: _MainTex whether it has a file or not, as it always was
        # and the bake of the layers really asks for it (agy, round 4: the helper alone proved nothing about the bake)
        source = (Path(layers.__file__)).read_text(encoding="utf-8")
        bake = source[source.index("def bake_main_layers("):]
        self.assertIn("main_entry = main_texture_entry(tex_envs)", bake[:1500])


if __name__ == "__main__":
    unittest.main()
