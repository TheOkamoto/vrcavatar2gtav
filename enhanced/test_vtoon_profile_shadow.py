"""An avatar without shadow-mask textures (the Shinra of ig_amandatownley) still gets a VToon profile."""

import unittest as _unittest_guard

try:
    import PIL  # noqa: F401
except ImportError:  # the data files of the VToon need Pillow; a machine without it skips these tests instead of failing the suite
    raise _unittest_guard.SkipTest("Pillow is not installed")

from pathlib import Path
import json
import sys
import tempfile
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent / "vtoon"))
import vtoon_gen9_profiles as profiles  # noqa: E402


class MissingShadowTest(unittest.TestCase):
    def test_missing_shadow_png_becomes_white_map(self):
        with tempfile.TemporaryDirectory() as folder:
            image = profiles.shadow_image(Path(folder), "ig_nobody")
            self.assertEqual(image.mode, "RGBA")
            self.assertEqual(image.getpixel((0, 0)), (255, 255, 255, 255))
            big = profiles.shadow_image(Path(folder), "ig_nobody", (2048, 2048))
            self.assertEqual(big.size, (2048, 2048))

    def test_existing_shadow_png_is_used_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "vtoon_shadow_player_one.png"
            Image.new("RGBA", (8, 8), (10, 20, 30, 255)).save(path)
            self.assertEqual(profiles.shadow_image(Path(folder), "player_one").getpixel((3, 3)), (10, 20, 30, 255))

    def test_panel_bank_writes_neutral_shadow_panel_when_png_is_missing(self):
        import io
        with tempfile.TemporaryDirectory() as folder:
            package = Path(folder)
            panels = package / "vtoon_profiles"
            panels.mkdir()
            Image.new("RGBA", (1536, 512), (1, 2, 3, 255)).save(panels / "vtoon_lut_ig_nobody.png")
            Image.new("RGBA", (1024, 512), (4, 5, 6, 255)).save(panels / "vtoon_matcap_ig_nobody.png")
            stream = io.BytesIO()
            profiles._append_panel_bank(stream, package, "ig_nobody")
            data = stream.getvalue()
            lut_bytes, shadow_bytes = 1536 * 512 * 4, 2048 * 2048 * 4
            self.assertEqual(len(data), lut_bytes + shadow_bytes + 1024 * 512 * 4)
            self.assertEqual(data[lut_bytes:lut_bytes + 4], bytes([255, 255, 255, 255]))
            self.assertEqual(data[lut_bytes + shadow_bytes - 4:lut_bytes + shadow_bytes], bytes([255, 255, 255, 255]))



class LutPanelsTest(unittest.TestCase):
    """The Legacy writes the LUT alone for an avatar with no feature masks (the Mafuyu of ig_davenorton, whose slot was refused with "expected two or three panels")."""

    def test_lut_alone_gets_white_mask_and_glitter_panels(self):
        bank = profiles.full_lut_bank(Image.new("RGBA", (512, 512), (9, 8, 7, 255)))
        self.assertEqual(bank.size, (1536, 512))
        self.assertEqual(bank.getpixel((10, 10)), (9, 8, 7, 255))
        self.assertEqual(bank.getpixel((512 + 10, 10)), (255, 255, 255, 255))
        self.assertEqual(bank.getpixel((1024 + 10, 10)), (255, 255, 255, 255))

    def test_missing_panels_are_what_the_legacy_shader_reads_for_them(self):
        # The Legacy reads a LUT without a mask half as featureMask = glitterMask = (1, 1, 1, 1): white. Read from its source so the two cannot drift.
        legacy = (Path(__file__).resolve().parent.parent / "scripts" / "vtoon_asi" / "vtoon_feature_mask_hlsl.hpp").read_text(encoding="utf-8")
        flat = " ".join(legacy.split())
        self.assertIn("featureMask = hasMaskHalf ? maskTap : float4(1.0, 1.0, 1.0, 1.0);", flat)
        self.assertIn("glitterMask = float4(1.0, 1.0, 1.0, 1.0);", flat)
        self.assertEqual(profiles.WHITE_PIXEL, (255, 255, 255, 255))

    def test_two_panels_keep_their_mask_and_get_white_third(self):
        two = Image.new("RGBA", (1024, 512), (1, 2, 3, 255))
        two.paste(Image.new("RGBA", (512, 512), (50, 60, 70, 255)), (512, 0))
        bank = profiles.full_lut_bank(two)
        self.assertEqual(bank.getpixel((600, 100)), (50, 60, 70, 255))
        self.assertEqual(bank.getpixel((1100, 100)), (255, 255, 255, 255))

    def test_three_panels_are_returned_as_they_are(self):
        three = Image.new("RGBA", (1536, 512), (4, 5, 6, 255))
        self.assertIs(profiles.full_lut_bank(three), three)

    def test_width_off_the_panel_grid_is_refused(self):
        for width in (700, 1536 + 512):
            with self.assertRaises(ValueError):
                profiles.full_lut_bank(Image.new("RGBA", (width, 512)))

    def test_panel_bank_takes_the_lut_alone(self):
        import io
        with tempfile.TemporaryDirectory() as folder:
            package = Path(folder)
            panels = package / "vtoon_profiles"
            panels.mkdir()
            Image.new("RGBA", (512, 512), (1, 2, 3, 255)).save(panels / "vtoon_lut_ig_nobody.png")
            Image.new("RGBA", (1024, 512), (4, 5, 6, 255)).save(panels / "vtoon_matcap_ig_nobody.png")
            stream = io.BytesIO()
            profiles._append_panel_bank(stream, package, "ig_nobody")
            data = stream.getvalue()
            self.assertEqual(len(data), 1536 * 512 * 4 + 2048 * 2048 * 4 + 1024 * 512 * 4)
            mask_start = (512 * 4)  # first pixel of the second panel, row 0
            self.assertEqual(data[mask_start:mask_start + 4], bytes([255, 255, 255, 255]))


class MatcapPanelsTest(unittest.TestCase):
    """The same avatar has no MatCap 2nd either: the Legacy writes the matcap alone (512 x 512) and the bank always carries the grid half."""

    def test_matcap_alone_gets_black_grid_half(self):
        bank = profiles.full_matcap_bank(Image.new("RGBA", (512, 512), (7, 8, 9, 255)))
        self.assertEqual(bank.size, (1024, 512))
        self.assertEqual(bank.getpixel((20, 20)), (7, 8, 9, 255))
        self.assertEqual(bank.getpixel((512 + 20, 20)), (0, 0, 0, 255))

    def test_matcap_with_grid_is_returned_whole(self):
        both = Image.new("RGBA", (1024, 512), (4, 5, 6, 255))
        self.assertIs(profiles.full_matcap_bank(both), both)

    def test_matcap_width_off_the_panel_grid_is_refused(self):
        with self.assertRaises(ValueError):
            profiles.full_matcap_bank(Image.new("RGBA", (700, 512)))

    def test_panel_bank_takes_lut_and_matcap_alone(self):
        import io
        with tempfile.TemporaryDirectory() as folder:
            package = Path(folder)
            panels = package / "vtoon_profiles"
            panels.mkdir()
            Image.new("RGBA", (512, 512), (1, 2, 3, 255)).save(panels / "vtoon_lut_ig_nobody.png")
            Image.new("RGBA", (512, 512), (4, 5, 6, 255)).save(panels / "vtoon_matcap_ig_nobody.png")
            stream = io.BytesIO()
            profiles._append_panel_bank(stream, package, "ig_nobody")
            data = stream.getvalue()
            self.assertEqual(len(data), 1536 * 512 * 4 + 2048 * 2048 * 4 + 1024 * 512 * 4)
            matcap_start = 1536 * 512 * 4 + 2048 * 2048 * 4
            self.assertEqual(data[matcap_start:matcap_start + 4], bytes([4, 5, 6, 255]))
            self.assertEqual(data[matcap_start + 512 * 4:matcap_start + 512 * 4 + 4], bytes([0, 0, 0, 255]))


class CharSectionTest(unittest.TestCase):
    def test_ped_built_twice_uses_last_char_section(self):
        import configparser
        ini = configparser.ConfigParser(interpolation=None)
        ini.read_string("[Char_4]\nname = ig_denise\n[Char_5]\nname = ig_denise\n[Char_6]\nname = ig_other\n")
        self.assertEqual(profiles.resolve_char_section(ini, "ig_denise"), ("Char_5", 5))
        self.assertEqual(profiles.resolve_char_section(ini, "ig_other"), ("Char_6", 6))
        with self.assertRaises(ValueError):
            profiles.resolve_char_section(ini, "ig_nobody")


class SharedBankProfilesTest(unittest.TestCase):
    """Testes de banco compartilhado (variantes de jogo e cutscene do mesmo personagem)."""

    def make_vtoon_package(self, root, ped_name, char_id, *, cutoff=0.5, lut_color=(10, 20, 30, 255)):
        # Cria um pacote mínimo válido com manifest, GTAVVToon.ini e painéis LUT/matcap.
        folder = Path(root) / ped_name
        package = folder / "5_rpf_package"
        panels = package / "vtoon_profiles"
        textures = folder / "3_textures_gtav"
        panels.mkdir(parents=True, exist_ok=True)
        textures.mkdir(parents=True, exist_ok=True)
        (textures / "atlas_manifest.json").write_text('{"shader_bumpiness": 0.0, "materials": {}}\n', encoding="utf-8")
        Image.new("RGBA", (512, 512), lut_color).save(panels / f"vtoon_lut_{ped_name}.png")
        Image.new("RGBA", (512, 512), (40, 50, 60, 255)).save(panels / f"vtoon_matcap_{ped_name}.png")
        mat_lines = [
            f"color = 1.0, 1.0, 1.0",
            f"cutoff = {cutoff:.4f}",
            "shadow_color = 0.8, 0.7, 0.7",
            "shadow_border = 0.5",
            "shadow_2nd_color = 0.6, 0.5, 0.5",
            "shadow_blur = 0.1",
            "shadow_border_color = 0.0, 0.0, 0.0",
            "shadow_border_range = 0.0",
            "shadow_3rd_color = 0.0, 0.0, 0.0, 0.0",
            "shadow_3rd_border = 0.25",
            "shadow_3rd_blur = 0.1",
            "shadow_main_strength = 0.0",
            "shadow_post_ao = 0.0",
            "shadow_strength = 0.8",
            "shadow_2nd_border = 0.2",
            "shadow_2nd_blur = 0.1",
            "shadow_receive = 1.0",
            "light_min_limit = 0.15",
            "light_max_limit = 0.9",
            "rim_blur = 0.1",
            "rim_fresnel = 2.0",
            "rim_main_strength = 0.0",
            "use_rim = 0.0",
            "use_matcap = 0.0",
            "specular_intensity = 0.5",
            "rim_color = 1.0, 1.0, 1.0",
            "rim_border = 0.5",
            "matcap_color = 1.0, 1.0, 1.0, 1.0",
            "rim_shade_color = 0.2, 0.2, 0.2, 0.0",
            "rim_shade_border = 0.5",
            "rim_shade_blur = 1.0",
            "rim_shade_fresnel = 1.0",
            "backlight_color = 0.5, 0.5, 0.5, 0.0",
            "backlight_border = 0.3",
            "backlight_blur = 0.1",
            "backlight_directivity = 5.0",
            "backlight_view_strength = 1.0",
            "backlight_main_strength = 0.0",
            "backlight_receive_shadow = 1.0",
            "matcap_main_strength = 0.0",
            "reflection_color = 1.0, 1.0, 1.0, 0.0",
            "reflection_smoothness = 1.0",
            "reflection_metallic = 0.0",
            "reflection_reflectance = 0.04",
            "reflection_blend_mode = 1.0",
            "reflection_specular_toon = 1.0",
            "reflection_specular_border = 0.5",
            "reflection_specular_blur = 0.0",
            "reflection_apply_specular = 1.0",
            "matcap2nd_color = 1.0, 1.0, 1.0, 0.0",
            "matcap2nd_blend = 1.0",
            "matcap2nd_blend_mode = 1.0",
            "matcap2nd_enable_lighting = 1.0",
            "matcap2nd_shadow_mask = 0.0",
            "matcap2nd_main_strength = 0.0",
            "matcap2nd_tile = -1.0",
            "glitter_color = 0.0, 0.0, 0.0, 0.0",
            "glitter_tiling = 0.0, 0.0",
            "glitter_size = 0.0",
            "glitter_contrast = 0.0",
            "glitter_shadow_mask = 0.0",
            "glitter_angle = 0.0",
            "glitter_light_direction = 0.0",
            "glitter_random_color = 0.0",
            "glitter_sensitivity = 0.0",
            "glitter_post_contrast = 1.0",
            "glitter_main_strength = 0.0",
            "glitter_enable_lighting = 1.0",
            "slot_type = 0.0",
            "double_sided = 0.0",
            "matcap_lod = 0.0",
            "anisotropy = 0.0",
        ]
        ini_text = (
            "[Global]\ndaylight_scale = 0.94\nmin_world_lum = 0.25\nmax_world_lum = 0.86\n"
            "sun_soft_cap = 0.96\nambient_boost = 1.0\nshadow_scale = 0.85\n\n"
            f"[Char_{char_id}]\nname = {ped_name}\n"
            f"lut_png = vtoon_profiles\\vtoon_lut_{ped_name}.png\n"
            f"matcap_png = vtoon_profiles\\vtoon_matcap_{ped_name}.png\n\n"
            f"[Mat_{char_id}_0]\n" + "\n".join(mat_lines) + "\n"
        )
        (package / "GTAVVToon.ini").write_text(ini_text, encoding="utf-8")
        return folder

    def test_character_key_matches_ingame_and_cutscene_without_mixing_suffixes(self):
        # ig_X e cs_X viram a mesma chave-base; _02 continua sendo outro personagem.
        self.assertEqual(profiles.character_key("ig_amandatownley"), "amandatownley")
        self.assertEqual(profiles.character_key("cs_amandatownley"), "amandatownley")
        self.assertEqual(profiles.character_key("ig_lamardavis"), profiles.character_key("cs_lamardavis"))
        self.assertNotEqual(profiles.character_key("cs_lamardavis"), profiles.character_key("cs_lamardavis_02"))
        self.assertNotEqual(profiles.character_key("player_zero"), profiles.character_key("player_one"))

    def test_check_char_ids_allows_same_character_and_refuses_different_characters(self):
        # Mesmo personagem pode dividir o char_id; personagens distintos continuam recusados.
        profiles.check_char_ids([6, 6], ["ig_amandatownley", "cs_amandatownley"])
        with self.assertRaisesRegex(ValueError, "different characters"):
            profiles.check_char_ids([6, 6], ["ig_amandatownley", "ig_denise"])
        with self.assertRaises(ValueError):
            profiles.check_char_ids([6, 6])

    def test_same_character_packages_deduplicate_into_one_bank_and_three_distinct_stay_three(self):
        # Dois pacotes iguais do mesmo personagem viram um banco; três personagens distintos ficam em três bancos.
        with tempfile.TemporaryDirectory() as folder:
            ingame = self.make_vtoon_package(folder, "ig_amandatownley", 6)
            cutscene = self.make_vtoon_package(folder, "cs_amandatownley", 6)
            second = self.make_vtoon_package(folder, "ig_denise", 8)
            third = self.make_vtoon_package(folder, "player_zero", 1)
            blocks = [
                profiles._emit_char_block(ingame, "ig_amandatownley"),
                profiles._emit_char_block(cutscene, "cs_amandatownley"),
                profiles._emit_char_block(second, "ig_denise"),
                profiles._emit_char_block(third, "player_zero"),
            ]
            unique = profiles.deduplicate_bank_blocks(blocks)
            self.assertEqual([item["ped_name"] for item in unique], ["ig_amandatownley", "ig_denise", "player_zero"])
            self.assertEqual([item["char_id"] for item in unique], [6, 8, 1])

    def test_mismatched_vtoon_data_on_shared_character_is_refused(self):
        # Se ig_X e cs_X tiverem GTAVVToon.ini ou painéis diferentes, a rodada recusa com mensagem clara.
        with tempfile.TemporaryDirectory() as folder:
            ingame = self.make_vtoon_package(folder, "ig_amandatownley", 6, cutoff=0.5)
            cutscene = self.make_vtoon_package(folder, "cs_amandatownley", 6, cutoff=0.9)
            blocks = [
                profiles._emit_char_block(ingame, "ig_amandatownley"),
                profiles._emit_char_block(cutscene, "cs_amandatownley"),
            ]
            with self.assertRaisesRegex(ValueError, "material_presets"):
                profiles.deduplicate_bank_blocks(blocks)

        with tempfile.TemporaryDirectory() as folder:
            ingame = self.make_vtoon_package(folder, "ig_amandatownley", 6, lut_color=(10, 20, 30, 255))
            cutscene = self.make_vtoon_package(folder, "cs_amandatownley", 6, lut_color=(99, 20, 30, 255))
            blocks = [
                profiles._emit_char_block(ingame, "ig_amandatownley"),
                profiles._emit_char_block(cutscene, "cs_amandatownley"),
            ]
            with self.assertRaisesRegex(ValueError, "panels"):
                profiles.deduplicate_bank_blocks(blocks)

    def name_the_avatar(self, folder, ped_name, avatar_name):
        # The builder writes the name of the avatar in 2_blender/<ped>_build_manifest.json
        manifest = Path(folder) / ped_name / "2_blender"
        manifest.mkdir(parents=True, exist_ok=True)
        (manifest / f"{ped_name}_build_manifest.json").write_text(json.dumps({"ped_name": ped_name, "avatar_name": avatar_name}), encoding="utf-8")

    def test_the_skin_tone_setting_follows_the_avatar_and_not_the_slot_of_the_game(self):
        # Karin (31/12/2026): the third lane of the second lighting vector holds 1 - skin_hue_restore; another avatar in the slot of Karin and an avatar without a name keep the full restoration.
        with tempfile.TemporaryDirectory() as folder:
            karin = self.make_vtoon_package(folder, "ig_lamardavis", 12)
            other = self.make_vtoon_package(folder, "ig_denise", 8)
            nameless = self.make_vtoon_package(folder, "player_zero", 1)
            self.name_the_avatar(folder, "ig_lamardavis", "Karin")
            self.name_the_avatar(folder, "ig_denise", "Karin")  # the same avatar in another slot gets the same setting: it is the avatar that counts
            self.assertEqual(profiles._emit_char_block(karin, "ig_lamardavis")["light1_values"][2], 1.0)
            self.assertEqual(profiles._emit_char_block(other, "ig_denise")["light1_values"][2], 1.0)
            self.assertEqual(profiles._emit_char_block(nameless, "player_zero")["light1_values"][2], 0.0)
            self.name_the_avatar(folder, "ig_lamardavis", "Shinano Seraphim MOD")  # another avatar in the slot of Karin
            self.assertEqual(profiles._emit_char_block(karin, "ig_lamardavis")["light1_values"][2], 0.0)
            (Path(folder) / "ig_lamardavis" / "2_blender" / "ig_lamardavis_build_manifest.json").write_text("{not json", encoding="utf-8")
            self.assertEqual(profiles._emit_char_block(karin, "ig_lamardavis")["light1_values"][2], 0.0)  # a manifest that cannot be read is no name

    def test_the_ini_key_of_the_skin_tone_setting_reaches_the_block_and_the_variants_must_agree(self):
        with tempfile.TemporaryDirectory() as folder:
            ingame = self.make_vtoon_package(folder, "ig_lamardavis", 12)
            cutscene = self.make_vtoon_package(folder, "cs_lamardavis", 12)
            self.name_the_avatar(folder, "ig_lamardavis", "Karin")
            self.name_the_avatar(folder, "cs_lamardavis", "Karin")
            blocks = [profiles._emit_char_block(ingame, "ig_lamardavis"), profiles._emit_char_block(cutscene, "cs_lamardavis")]
            self.assertEqual([block["light1_values"][2] for block in blocks], [1.0, 1.0])
            self.assertEqual(len(profiles.deduplicate_bank_blocks(blocks)), 1)  # ig_ and cs_ of the same avatar share one bank
            ini_path = ingame / "5_rpf_package" / "GTAVVToon.ini"
            ini_path.write_text(ini_path.read_text(encoding="utf-8").replace("[Global]\n", "[Global]\nskin_hue_restore = 0.25\n", 1), encoding="utf-8")
            self.assertAlmostEqual(profiles._emit_char_block(ingame, "ig_lamardavis")["light1_values"][2], 0.75, places=6)  # the lane holds 1 - the key
            blocks = [profiles._emit_char_block(ingame, "ig_lamardavis"), profiles._emit_char_block(cutscene, "cs_lamardavis")]
            with self.assertRaisesRegex(ValueError, r"global_lighting.*skin_hue_restore included"):  # the key on one variant only is refused, and the message says what to do
                profiles.deduplicate_bank_blocks(blocks)
            ini_path.write_text(ini_path.read_text(encoding="utf-8").replace("skin_hue_restore = 0.25\n", "", 1), encoding="utf-8")
            self.name_the_avatar(folder, "cs_lamardavis", "Karin (1)")  # the same slot character, but a name that is not the one of the table
            blocks = [profiles._emit_char_block(ingame, "ig_lamardavis"), profiles._emit_char_block(cutscene, "cs_lamardavis")]
            self.assertEqual([block["light1_values"][2] for block in blocks], [1.0, 0.0])
            with self.assertRaisesRegex(ValueError, r"global_lighting.*and the avatar_name of the two 2_blender build manifests"):  # and the message names the real cause
                profiles.deduplicate_bank_blocks(blocks)


if __name__ == "__main__":
    unittest.main()
