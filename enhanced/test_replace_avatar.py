"""Exercise the Enhanced CLI without a game installation, Blender or RAGE."""

import contextlib
import os
import tempfile
import threading
import time
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from enhanced import replace_avatar as replacement


class EnhancedInputsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.ped = "player_two"
        self.avatar = self.root / "npcs" / self.ped
        self.package = self.avatar / "5_rpf_package"
        self.package.mkdir(parents=True)
        (self.package / f"{self.ped}.yft").touch()
        (self.package / replacement.BODY).touch()
        self.atlas = self.avatar / "3_textures_gtav" / f"{self.ped}_atlas.ytd"
        self.atlas.parent.mkdir()
        self.atlas.touch()
        self.game = self.root / "Enhanced"
        self.patches = contextlib.ExitStack()
        self.addCleanup(self.patches.close)
        self.patches.enter_context(patch.multiple(
            replacement, NPCS=self.avatar.parent, ENHANCED=self.game, MODS=self.game / "mods",
            WORK=self.root / "work", ENHANCED_EXE=self.game / "GTA5_Enhanced.exe",
        ))

    def test_dry_run_ignores_legacy_paths(self):
        config = self.root / "vrc2gtav.cfg"
        config.write_text(
            "[general]\nlanguage = pt\n[directories]\nproject_root = .\ngtav_root = missing_legacy\n"
            "[common_assets]\ndummy_ydd = ${directories:gtav_root}/missing.ydd\n",
            encoding="utf-8",
        )
        self.patches.enter_context(patch.dict(os.environ, {
            "VRC2GTAV_CFG": str(config), "VRC2GTAV_LOG_FILE": "",
        }))
        os.environ.pop("VRC2GTAV_LANG", None)
        self.patches.enter_context(patch.object(replacement.terminal_progress, "_can_pin_line", return_value=True))
        outer, nested = replacement.KINDS["player_"]

        def extract(command, option, destination, archive, pattern):
            self.assertEqual((command, option), ("extract", "-o"))
            if pattern == nested:
                self.assertEqual(archive, self.game / outer)
                return
            self.assertEqual(archive, replacement.WORK / "x64v_rpf" / "enhanced_outer" / nested)
            (destination / self.ped).mkdir(parents=True, exist_ok=True)
            (destination / f"{self.ped}.yft").touch()
            for name in (replacement.BODY, replacement.ATLAS, "uppr_002_r.ydd", "uppr_diff_002_b_uni.ytd",
                         "hair_004_u.ydd", "hair_diff_004_a_uni.ytd", "hair_004_u.yld"):
                (destination / self.ped / name).touch()

        def render(*arguments):
            output = StringIO()
            with patch.object(replacement, "rage", extract), contextlib.redirect_stdout(output):
                self.assertEqual(replacement.main([self.ped, *arguments, "--dry-run"]), 0)
            return output.getvalue()

        # The standalone command owns the full bar. A build followed by a
        # Gen9 deployment must continue at 82% without resetting the progress.
        values = []
        with patch.object(replacement, "rage", extract), patch.object(
                replacement, "say", side_effect=lambda pct, msg: values.append(pct)
        ), contextlib.redirect_stdout(StringIO()):
            replacement.replace([self.ped], packages={self.ped: (self.package, self.atlas)}, dry=True)
        self.assertEqual(values, sorted(values))
        self.assertEqual((values[0], values[-1]), (82.0, 100.0))

        report = render()
        self.assertIn("Progresso: [100%]", report)
        os.environ["VRC2GTAV_LANG"] = "en"
        self.assertIn("Progress: [100%]", render("--lang", "auto"))
        self.assertIn("進行状況: [100%]", render("--lang", "ja"))
        self.assertIn("Progresso: [100%]", render("--lang=pt"))
        config.write_text("[general]\nlanguage = auto\n", encoding="utf-8")
        os.environ.pop("VRC2GTAV_LANG")
        os.environ["LC_ALL"] = "ja_JP.UTF-8"
        self.assertIn("進行状況: [100%]", render())
        self.assertIn("7 arquivos para substituir", report)
        self.assertIn("7 files to replace", render("--lang", "en"))
        self.assertIn("置換対象は 7 ファイル", render("--lang", "ja"))
        self.assertIn("uppr_002_r.ydd <- uppr_000_u.ydd", report)
        self.assertIn(f"uppr_diff_002_b_uni.ytd <- {self.atlas.name}", report)
        self.assertIn("hair_004_u.ydd <- head_000_r.ydd", report)
        self.assertIn("hair_diff_004_a_uni.ytd <- dummy.ytd", report)
        self.assertNotIn(".yld", report)
        self.assertFalse((self.game / "mods").exists())

    def test_rage_uses_enhanced_executable_for_base_and_dlc(self):
        archive = self.game / "update" / "x64" / "dlcpacks" / "test_pack" / "dlc.rpf"
        archive.parent.mkdir(parents=True)
        archive.touch()
        with patch.object(replacement.subprocess, "run") as runner:
            runner.return_value.stdout = ""
            runner.return_value.returncode = 0
            replacement.rage("extract", self.game / "x64v.rpf")
            replacement.find_dlc_overrides([self.ped])
        commands = [call.args[0] for call in runner.call_args_list]
        prefix = [str(replacement.RAGE), "--exe", str(self.game / "GTA5_Enhanced.exe")]
        self.assertEqual(commands, [
            [*prefix, "extract", str(self.game / "x64v.rpf")],
            [*prefix, "search", str(archive), f"{self.ped}/"],
            [*prefix, "search", str(archive), f"{self.ped}.yft"],
        ])

    def test_packaged_atlas_preserves_builder_priority(self):
        packed = self.package / self.atlas.name
        packed.touch()
        slot = f"{self.ped}/{replacement.ATLAS}"
        self.assertEqual(replacement.avatar_inputs(self.ped)[slot], self.atlas)
        self.atlas.unlink()
        self.assertEqual(replacement.avatar_inputs(self.ped)[slot], packed)

    def test_story_npc_with_other_component_names_keeps_its_own_slots(self):
        # ig_amandatownley has uppr_000_r.ydd and uppr_diff_000_a_whi.ytd (ig_davenorton and ig_molly: uppr_000_u and _uni); the Legacy
        # package holds exactly the drawable the game calls the torso, so the package and the game's own folder say which names to use
        ped = "ig_amandatownley"
        package = self.root / "npcs" / ped / "5_rpf_package"
        package.mkdir(parents=True)
        (package / f"{ped}.yft").touch()
        (package / "uppr_000_r.ydd").touch()
        atlas = self.root / "npcs" / ped / "3_textures_gtav" / f"{ped}_atlas.ytd"
        atlas.parent.mkdir(parents=True)
        atlas.touch()
        game_files = self.root / "game_files"
        (game_files / ped).mkdir(parents=True)
        for name in ("uppr_000_r.ydd", "uppr_001_r.ydd", "uppr_diff_000_a_whi.ytd", "uppr_diff_000_b_whi.ytd", "hair_000_r.ydd"):
            (game_files / ped / name).touch()
        (game_files / f"{ped}.yft").touch()
        self.assertEqual(replacement.body_name(ped), "uppr_000_r.ydd")
        self.assertEqual(replacement.atlas_name(ped, game_files), "uppr_diff_000_a_whi.ytd")
        sources = replacement.replacement_sources(
            ped, game_files, {".ydd": self.root / "dummy.ydd", ".ytd": self.root / "dummy.ytd"})
        self.assertEqual(sources[f"{ped}/uppr_000_r.ydd"], package / "uppr_000_r.ydd")
        self.assertEqual(sources[f"{ped}/uppr_diff_000_a_whi.ytd"], atlas)
        # every other torso slot shows the avatar, the second variant atlas too, and the hair is emptied
        self.assertEqual(sources[f"{ped}/uppr_001_r.ydd"], package / "uppr_000_r.ydd")
        self.assertEqual(sources[f"{ped}/uppr_diff_000_b_whi.ytd"], atlas)
        self.assertEqual(sources[f"{ped}/hair_000_r.ydd"], self.root / "dummy.ydd")

    def test_ped_without_torso_in_its_package_falls_back_to_the_old_name(self):
        self.assertEqual(replacement.body_name("nobody"), replacement.BODY)
        self.assertEqual(replacement.atlas_name("nobody", self.root), replacement.ATLAS)

    def test_package_with_two_torso_drawables_stops_instead_of_picking_the_first(self):
        # a leftover uppr_000_r.ydd beside the real uppr_000_u.ydd used to win only because it sorts first
        package = self.root / "npcs" / "ig_molly" / "5_rpf_package"
        package.mkdir(parents=True)
        (package / "uppr_000_u.ydd").touch()
        (package / "uppr_000_r.ydd").touch()
        with self.assertRaises(ValueError) as caught:
            replacement.body_name("ig_molly")
        self.assertIn("uppr_000_r.ydd, uppr_000_u.ydd", str(caught.exception))

    def test_missing_atlas_stops_before_extraction(self):
        self.atlas.unlink()
        with patch.object(replacement, "rage") as runner:
            with self.assertRaisesRegex(SystemExit, "player_two_atlas.ytd"):
                replacement.main([self.ped, "--dry-run"])
            runner.assert_not_called()

    def test_blank_main_keeps_dlc_upper_body_and_atlas(self):
        import importlib
        import sys
        import types

        fake_gen8 = types.ModuleType("pymateria.gta5.gen8")
        fake_gen9 = types.ModuleType("pymateria.gta5.gen9")
        fake_gta5 = types.ModuleType("pymateria.gta5")
        fake_gta5.gen8 = fake_gen8
        fake_gta5.gen9 = fake_gen9
        fake_pymateria = types.ModuleType("pymateria")
        fake_pymateria.__path__ = []
        fake_pymateria.gta5 = fake_gta5
        fake_pymateria.rsc7 = types.SimpleNamespace()
        fake_szio_gta5 = types.ModuleType("szio.gta5")
        fake_szio_gta5.AssetFormat = fake_szio_gta5.AssetTarget = fake_szio_gta5.AssetVersion = None
        fake_szio_gta5.save_asset = fake_szio_gta5.try_load_asset = None
        fake_szio_shader = types.ModuleType("szio.gta5.shader")
        fake_szio_shader.ShaderManager = type("ShaderManager", (), {})
        fake_szio = types.ModuleType("szio")
        fake_szio.__path__ = []
        fake_szio.gta5 = fake_szio_gta5
        fake_numpy = types.ModuleType("numpy")
        stub_modules = {
            "pymateria": fake_pymateria,
            "pymateria.gta5": fake_gta5,
            "pymateria.gta5.gen8": fake_gen8,
            "pymateria.gta5.gen9": fake_gen9,
            "szio": fake_szio,
            "szio.gta5": fake_szio_gta5,
            "szio.gta5.shader": fake_szio_shader,
            "numpy": fake_numpy,
        }
        with patch.dict(os.environ, {"VRC2GTAV_GEN9_SITE": str(self.root)}), \
             patch.dict(sys.modules, stub_modules):
            gen9_worker = importlib.import_module("enhanced.gen9_worker")

        dummy_dir = self.root / "dummies"
        dummy_dir.mkdir()
        dummy_ydd = dummy_dir / "dummy.ydd"
        dummy_ytd = dummy_dir / "dummy.ytd"
        body_ydd = dummy_dir / "uppr_000_u.ydd"
        atlas_ytd = dummy_dir / "uppr_diff_000_a_uni.ytd"
        dummy_ydd.write_bytes(b"DYDD")
        dummy_ytd.write_bytes(b"DYTD")
        body_ydd.write_bytes(b"BODY")
        atlas_ytd.write_bytes(b"ATLS")

        fragment = dummy_dir / "converted.yft"
        fragment.write_bytes(b"STREAMED_FRAGMENT")
        out = self.root / "dlc_out"
        job = {
            "out": str(out),
            "files": [
                f"{self.ped.upper()}.YFT",
                f"{self.ped}/uppr_008_r.ydd",
                f"{self.ped}/uppr_005_u_1.ydd",
                f"{self.ped}/uppr_diff_008_a_whi.ytd",
                f"{self.ped}/hair_004_u.ydd",
                f"{self.ped}/lowr_diff_001_a_uni.ytd",
            ],
            "dummies": {
                self.ped: {
                    ".ydd": str(dummy_ydd),
                    ".ytd": str(dummy_ytd),
                    "body": str(body_ydd),
                    "fragment": str(fragment),
                    "atlas": str(atlas_ytd),
                }
            },
        }
        copied_ydds = []

        def fake_copy_with_key(src, dst, key):
            copied_ydds.append((Path(src).name, Path(dst).name, key))
            dst.write_bytes(Path(src).read_bytes())

        with patch.object(gen9_worker, "drawable_key", side_effect=lambda path: f"key:{Path(path).name}"), \
             patch.object(gen9_worker, "copy_with_key", side_effect=fake_copy_with_key), \
             contextlib.redirect_stdout(StringIO()):
            gen9_worker.blank_main(job)

        self.assertEqual((out / f"{self.ped.upper()}.YFT").read_bytes(), b"STREAMED_FRAGMENT")
        self.assertEqual((out / self.ped / "uppr_008_r.ydd").read_bytes(), b"BODY")
        self.assertEqual((out / self.ped / "uppr_005_u_1.ydd").read_bytes(), b"BODY")
        self.assertEqual((out / self.ped / "uppr_diff_008_a_whi.ytd").read_bytes(), b"ATLS")
        self.assertEqual((out / self.ped / "hair_004_u.ydd").read_bytes(), b"DYDD")
        self.assertEqual((out / self.ped / "lowr_diff_001_a_uni.ytd").read_bytes(), b"DYTD")
        self.assertEqual(copied_ydds, [
            ("uppr_000_u.ydd", "uppr_008_r.ydd", "key:uppr_000_u.ydd"),
            ("uppr_000_u.ydd", "uppr_005_u_1.ydd", "key:uppr_000_u.ydd"),
            ("dummy.ydd", "hair_004_u.ydd", "key:dummy.ydd"),
        ])

        # Override plano de componentped (ig_tanisha em mpPatchesNG) copia .ydd/.ytd/.yft direto, sem copy_with_key.
        flat_ydd = dummy_dir / "ig_tanisha.ydd"
        flat_ytd = dummy_dir / "ig_tanisha.ytd"
        flat_yft = dummy_dir / "ig_tanisha.yft"
        flat_ydd.write_bytes(b"FLAT_YDD")
        flat_ytd.write_bytes(b"FLAT_YTD")
        flat_yft.write_bytes(b"FLAT_YFT")
        flat_out = self.root / "dlc_flat_out"
        flat_job = {
            "out": str(flat_out),
            "files": ["ig_tanisha.ydd", "ig_tanisha.ytd", "ig_tanisha.yft"],
            "dummies": {
                "ig_tanisha": {
                    "body": str(flat_ydd),
                    "atlas": str(flat_ytd),
                    "fragment": str(flat_yft),
                    "flat": True,
                }
            },
        }
        with patch.object(gen9_worker, "copy_with_key", side_effect=AssertionError("nao deve re-chavear componentped")), \
             contextlib.redirect_stdout(StringIO()):
            gen9_worker.blank_main(flat_job)
        self.assertEqual((flat_out / "ig_tanisha.ydd").read_bytes(), b"FLAT_YDD")
        self.assertEqual((flat_out / "ig_tanisha.ytd").read_bytes(), b"FLAT_YTD")
        self.assertEqual((flat_out / "ig_tanisha.yft").read_bytes(), b"FLAT_YFT")

    def test_cutscene_ped_is_grouped_into_cutspeds_and_dry_run_works(self):
        # Versão de cutscene (cs_lamardavis) vai para x64g.rpf/levels/gta5/generic/cutspeds.rpf.
        ped = "cs_lamardavis"
        package = self.root / "npcs" / ped / "5_rpf_package"
        package.mkdir(parents=True)
        (package / f"{ped}.yft").touch()
        (package / "uppr_000_u.ydd").touch()
        atlas = self.root / "npcs" / ped / "3_textures_gtav" / f"{ped}_atlas.ytd"
        atlas.parent.mkdir(parents=True)
        atlas.touch()
        self.assertEqual(replacement.group_peds([ped]), {("x64g.rpf", "levels/gta5/generic/cutspeds.rpf"): [ped]})

        def fake_extract(command, option, destination, archive, pattern):
            if pattern == "levels/gta5/generic/cutspeds.rpf":
                self.assertEqual(archive, self.game / "x64g.rpf")
                return
            (destination / ped).mkdir(parents=True, exist_ok=True)
            (destination / f"{ped}.yft").touch()
            for name in ("uppr_000_u.ydd", "uppr_diff_000_a_uni.ytd", "head_000_r.ydd"):
                (destination / ped / name).touch()

        output = StringIO()
        with patch.object(replacement, "rage", fake_extract), contextlib.redirect_stdout(output):
            self.assertEqual(replacement.replace([ped], dry=True), 0)
        self.assertIn("cs_lamardavis/uppr_000_u.ydd <- uppr_000_u.ydd", output.getvalue())
        self.assertIn("cs_lamardavis/head_000_r.ydd <- head_000_r.ydd", output.getvalue())

    def test_componentped_single_piece_layout_and_group_routing(self):
        # Peds de peça única (ig_maude, ig_tanisha, ig_chef) usam componentpeds_ig.rpf e arquivos planos sem subpasta.
        ped = "ig_maude"
        package = self.root / "npcs" / ped / "5_rpf_package"
        package.mkdir(parents=True)
        (package / f"{ped}.yft").touch()
        (package / f"{ped}.ydd").touch()
        atlas = self.root / "npcs" / ped / "3_textures_gtav" / f"{ped}_atlas.ytd"
        atlas.parent.mkdir(parents=True)
        atlas.touch()
        self.assertTrue(replacement.is_component_ped(ped))
        self.assertEqual(replacement.body_name(ped), "ig_maude.ydd")
        self.assertEqual(replacement.group_peds([ped]), {("x64e.rpf", "models/cdimages/componentpeds_ig.rpf"): [ped]})

        game_files = self.root / "component_files"
        game_files.mkdir()
        for name in ("ig_maude.yft", "ig_maude.ydd", "ig_maude.ytd", "ig_maude.ymt"):
            (game_files / name).touch()
        self.assertEqual(replacement.atlas_name(ped, game_files), "ig_maude.ytd")
        sources = replacement.replacement_sources(
            ped, game_files, {".ydd": self.root / "dummy.ydd", ".ytd": self.root / "dummy.ytd"}
        )
        self.assertEqual(sources, {
            "ig_maude.yft": package / "ig_maude.yft",
            "ig_maude.ydd": package / "ig_maude.ydd",
            "ig_maude.ytd": atlas,
        })

        patterns_seen = []

        def fake_extract(command, option, destination, archive, pattern):
            patterns_seen.append(pattern)
            if pattern == "models/cdimages/componentpeds_ig.rpf":
                return
            destination.mkdir(parents=True, exist_ok=True)
            for name in ("ig_maude.yft", "ig_maude.ydd", "ig_maude.ytd", "ig_maude.ymt"):
                (destination / name).touch()

        output = StringIO()
        with patch.object(replacement, "rage", fake_extract), contextlib.redirect_stdout(output):
            self.assertEqual(replacement.replace([ped], dry=True), 0)
        self.assertIn("ig_maude.ydd <- ig_maude.ydd", output.getvalue())
        self.assertIn("ig_maude.ytd <- ig_maude_atlas.ytd", output.getvalue())
        self.assertNotIn("ig_maude/*", patterns_seen)

    def test_streamed_and_componentped_coexist_in_same_outer_archive_batch_and_restore(self):
        # Um mesmo lote com ig_denise (streamed) e ig_maude (componentpeds) mantém os dois arquivos aninhados em x64e.rpf.
        for ped, is_flat in (("ig_denise", False), ("ig_maude", True)):
            package = self.root / "npcs" / ped / "5_rpf_package"
            package.mkdir(parents=True)
            (package / f"{ped}.yft").touch()
            (package / (f"{ped}.ydd" if is_flat else "uppr_000_u.ydd")).touch()
            atlas = self.root / "npcs" / ped / "3_textures_gtav" / f"{ped}_atlas.ytd"
            atlas.parent.mkdir(parents=True)
            atlas.touch()

        groups = replacement.group_peds(["ig_denise", "ig_maude"])
        self.assertEqual(groups, {
            ("x64e.rpf", "models/cdimages/streamedpeds_ig.rpf"): ["ig_denise"],
            ("x64e.rpf", "models/cdimages/componentpeds_ig.rpf"): ["ig_maude"],
        })

        # No restore combinado, ambos os RPFs aninhados de x64e.rpf precisam ser extraídos e reempacotados sem um sobrescrever o outro.
        (self.game / "mods").mkdir(parents=True, exist_ok=True)
        (self.game / "mods" / "x64e.rpf").write_bytes(b"MOD")
        (self.game / "x64e.rpf").write_bytes(b"VANILLA")
        restored_nested = []

        def fake_rage(*args):
            if len(args) >= 5 and args[0] == "extract" and args[3] == self.game / "x64e.rpf":
                restored_nested.append(args[4])
                target = Path(args[2]) / args[4]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.touch()
            elif len(args) >= 4 and args[0] == "extract":
                destination = Path(args[2])
                destination.mkdir(parents=True, exist_ok=True)
                if args[3] == self.game / "mods" / "x64e.rpf":
                    for nested_name in ("models/cdimages/streamedpeds_ig.rpf", "models/cdimages/componentpeds_ig.rpf"):
                        nested_file = destination / nested_name
                        nested_file.parent.mkdir(parents=True, exist_ok=True)
                        nested_file.touch()

        with patch.object(replacement, "check_game_closed"), \
             patch.object(replacement, "find_dlc_overrides", return_value={}), \
             patch.object(replacement, "check_room_for_batch"), \
             patch.object(replacement, "check_room_before_writing"), \
             patch.object(replacement, "save_backups"), \
             patch.object(replacement, "rage", fake_rage), \
             patch.object(replacement, "build_rpf7_open_streaming", lambda output, folder: Path(output).write_bytes(b"PACKED")), \
             patch.object(replacement, "runtime_after_restore", return_value=0), \
             contextlib.redirect_stdout(StringIO()):
            self.assertEqual(replacement.restore_peds(False, "ig_denise,ig_maude", False), 0)
        self.assertEqual(sorted(restored_nested), [
            "models/cdimages/componentpeds_ig.rpf",
            "models/cdimages/streamedpeds_ig.rpf",
        ])


class ReinstallTemplateTest(unittest.TestCase):
    def test_reinstall_converts_from_the_games_own_files(self):
        # the mods copy already holds the previous avatar's fragment: it is only the base that gets rewritten
        source = (Path(__file__).resolve().parent / "replace_avatar.py").read_text(encoding="utf-8")
        self.assertIn('rage("extract", "-o", vanilla_outer, ENHANCED / outer, nested)', source)
        self.assertNotIn('rage("extract", "-o", enhanced_files, nested_path', source)


class PublishFixture(unittest.TestCase):
    """A fake game folder with a mods folder, a backup folder and a repack that writes a few bytes."""

    def setUp(self):
        import deploy_safety_helper
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.game = self.root / "Enhanced"
        self.mods = self.game / "mods"
        (self.mods / "x64e.rpf").parent.mkdir(parents=True)
        self.target = self.mods / "x64e.rpf"
        self.backups = self.root / "backups"
        self.source = self.root / "unpacked"
        self.source.mkdir()
        self.helper = deploy_safety_helper
        self.helper.reset_session_for_tests()
        self.addCleanup(self.helper.reset_session_for_tests)
        self.patches = contextlib.ExitStack()
        self.addCleanup(self.patches.close)
        self.patches.enter_context(patch.multiple(replacement, ENHANCED=self.game, MODS=self.mods, WORK=self.root / "work"))
        self.patches.enter_context(patch.object(replacement, "backups_dir", lambda: self.backups))
        self.patches.enter_context(patch.dict(os.environ, {"VRC2GTAV_NO_BACKUP": ""}))
        self.patches.enter_context(patch.object(
            replacement, "build_rpf7_open_streaming", lambda output, folder: Path(output).write_bytes(b"NEW MOD")))

    def saved_copies(self):
        return sorted(self.backups.rglob("*.rpf")) if self.backups.exists() else []



class PublishBackupTest(PublishFixture):
    """publish() saves the mod archive it replaces, like the Legacy deploy does for the game archives."""

    def test_archive_being_replaced_gets_saved_with_its_manifest(self):
        self.target.write_bytes(b"OLD MOD")
        replacement.publish(self.target, self.source)
        self.assertEqual(self.target.read_bytes(), b"NEW MOD")
        copies = self.saved_copies()
        self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0].read_bytes(), b"OLD MOD")
        self.assertTrue(any(self.backups.rglob("manifest.json")))

    def test_first_install_has_nothing_to_save(self):
        replacement.publish(self.target, self.source)
        self.assertEqual(self.target.read_bytes(), b"NEW MOD")
        self.assertEqual(self.saved_copies(), [])

    def test_no_backup_switch_skips_the_copy(self):
        self.target.write_bytes(b"OLD MOD")
        with patch.dict(os.environ, {"VRC2GTAV_NO_BACKUP": "1"}), contextlib.redirect_stdout(StringIO()):
            replacement.publish(self.target, self.source)
        self.assertEqual(self.target.read_bytes(), b"NEW MOD")
        self.assertEqual(self.saved_copies(), [])

    def test_no_room_for_the_copy_leaves_the_old_mod_untouched(self):
        self.target.write_bytes(b"OLD MOD")
        with patch.object(self.helper, "backup_before_install", side_effect=self.helper.BackupSpaceError("no room")):
            with self.assertRaises(self.helper.BackupSpaceError):
                replacement.publish(self.target, self.source)
        self.assertEqual(self.target.read_bytes(), b"OLD MOD")

    def test_failed_repack_neither_saves_nor_replaces_anything(self):
        self.target.write_bytes(b"OLD MOD")
        with patch.object(replacement, "build_rpf7_open_streaming", side_effect=RuntimeError("repack failed")):
            with self.assertRaises(RuntimeError):
                replacement.publish(self.target, self.source)
        self.assertEqual(self.target.read_bytes(), b"OLD MOD")
        self.assertEqual(self.saved_copies(), [])


class BatchSafetyTest(PublishFixture):
    """The batch is protected up front, and every failure of the copy or of the swap leaves the old mod where it was."""

    def second_archive(self):
        other = self.mods / "x64v.rpf"
        other.write_bytes(b"OLD PROTAGONISTS")
        return other

    def test_batch_refusal_comes_before_any_copy_or_change(self):
        self.target.write_bytes(b"OLD MOD")
        other = self.second_archive()
        with patch.object(replacement, "disk_free", return_value=0), contextlib.redirect_stdout(StringIO()):
            with self.assertRaises(SystemExit) as caught:
                replacement.protect_batch([self.target, other])
        self.assertEqual(caught.exception.code, 1)
        self.assertEqual(self.saved_copies(), [])
        self.assertEqual((self.target.read_bytes(), other.read_bytes()), (b"OLD MOD", b"OLD PROTAGONISTS"))

    def test_batch_saves_every_archive_before_the_first_publish(self):
        self.target.write_bytes(b"OLD MOD")
        other = self.second_archive()
        with contextlib.redirect_stdout(StringIO()):
            replacement.protect_batch([self.target, other])
            self.assertEqual(len(self.saved_copies()), 2)
            replacement.publish(self.target, self.source)
        self.assertEqual(len(self.saved_copies()), 2)  # the publish found the copy of this operation and made no second one
        self.assertEqual(len(list(self.backups.glob("deploy_*"))), 1)
        self.assertEqual(self.target.read_bytes(), b"NEW MOD")

    def test_interrupted_copy_keeps_the_old_mod(self):
        self.target.write_bytes(b"OLD MOD")

        def broken_copy(source, copy, label):
            Path(copy).write_bytes(b"OLD")
            raise OSError("disk error")

        with patch.object(replacement, "copy_with_progress", broken_copy), contextlib.redirect_stdout(StringIO()):
            with self.assertRaises(OSError):
                replacement.publish(self.target, self.source)
        self.assertEqual(self.target.read_bytes(), b"OLD MOD")

    def test_failed_swap_keeps_the_old_mod_and_its_copy(self):
        self.target.write_bytes(b"OLD MOD")
        with patch.object(replacement, "replace_with_retry", side_effect=PermissionError("locked")):
            with contextlib.redirect_stdout(StringIO()), self.assertRaises(PermissionError):
                replacement.publish(self.target, self.source)
        self.assertEqual(self.target.read_bytes(), b"OLD MOD")
        self.assertEqual([item.read_bytes() for item in self.saved_copies()], [b"OLD MOD"])

    def test_real_copier_leaves_only_the_copy(self):
        origin = self.root / "origin.rpf"
        origin.write_bytes(b"SOME BYTES")
        copy = self.root / "saved" / "copy.rpf"
        copy.parent.mkdir()
        with contextlib.redirect_stdout(StringIO()):
            replacement.copy_with_progress(origin, copy, "label")
        self.assertEqual(copy.read_bytes(), b"SOME BYTES")
        self.assertEqual([item.name for item in copy.parent.iterdir()], ["copy.rpf"])

    def test_each_operation_pins_and_releases_the_backup_session(self):
        seen = []
        with patch.object(replacement, "replace_peds", lambda *_args, **_kwargs: seen.append(self.helper.is_operation_pinned()) or 0):
            replacement.replace(["player_two"])
        self.assertEqual(seen, [True])
        self.assertFalse(self.helper.is_operation_pinned())


class BackupFolderTest(unittest.TestCase):
    """The backups of the Enhanced live in a folder of their own, whatever the config says."""

    def test_folder_stays_separate_per_edition(self):
        with tempfile.TemporaryDirectory() as folder:
            configured = Path(folder) / "backups"
            with patch("vrc2gtav_paths.get_backups_dir", return_value=configured):
                self.assertEqual(replacement.backups_dir(), configured / replacement.EDITION_BACKUPS)

    def test_config_error_falls_back_to_the_work_folder(self):
        import configparser
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder) / "work"
            with patch.object(replacement, "WORK", work), patch(
                    "vrc2gtav_paths.get_backups_dir", side_effect=configparser.InterpolationError("backups", "directories", "bad")):
                self.assertEqual(replacement.backups_dir(), work.parent / "backups" / replacement.EDITION_BACKUPS)


class DirectScriptTest(unittest.TestCase):
    """`replace_avatar.py` run by itself: the same --no-backup switch and the same message for a refusal as the builder."""

    def setUp(self):
        import deploy_safety_helper
        self.helper = deploy_safety_helper
        self.helper.reset_session_for_tests()
        self.addCleanup(self.helper.reset_session_for_tests)
        self.addCleanup(os.environ.pop, "VRC2GTAV_NO_BACKUP", None)

    def test_no_backup_switch_is_accepted(self):
        with patch.object(replacement, "replace", return_value=0), patch.dict(os.environ, {"VRC2GTAV_NO_BACKUP": ""}):
            self.assertEqual(replacement.main(["--no-backup", "--lang", "en", "player_two"]), 0)
            self.assertFalse(self.helper.backup_enabled())

    def test_space_refusal_prints_message_and_returns_error_code(self):
        output = StringIO()
        with patch.object(replacement, "replace", side_effect=self.helper.BackupSpaceError("no room here")):
            with contextlib.redirect_stdout(output):
                self.assertEqual(replacement.main(["--lang", "en", "player_two"]), 1)
        self.assertIn("no room here", output.getvalue())


class InstallBarTest(unittest.TestCase):
    def test_the_bar_never_goes_back_and_ends_at_the_end(self):
        positions = [replacement.install_bar_position(step / 10.0) for step in range(0, 1001)]
        self.assertEqual(positions, sorted(positions))
        self.assertAlmostEqual(positions[0], 0.0)
        self.assertAlmostEqual(positions[-1], 100.0)

    def test_backups_have_their_own_window(self):
        start, end = replacement.install_bar_position(replacement.BACKUP_LOW), replacement.install_bar_position(replacement.BACKUP_HIGH)
        self.assertGreater(end - start, 20.0)  # the first archive is written only after them: they used to share one percent
        self.assertLess(end, replacement.install_bar_position(93.0))
        self.assertLess(replacement.install_bar_position(92.0), 60.0)  # the conversions no longer take 92 percent of the stretch

    def test_the_meter_reports_bytes_and_stays_inside_its_window(self):
        reported = []
        meter = replacement.CopyMeter(1000, lambda percent, text: reported.append((percent, text)))
        meter.update(250)
        meter.done = 1000
        meter.update()
        self.assertEqual(len(reported), 2)
        self.assertGreaterEqual(reported[0][0], replacement.BACKUP_LOW)
        self.assertAlmostEqual(reported[-1][0], replacement.BACKUP_HIGH)
        self.assertLess(reported[0][0], reported[-1][0])

    def test_the_meter_counts_only_the_files_the_backups_will_copy_and_its_reports_do_not_interleave(self):
        # audit of 29/12/2026 (agy): the total counted the files already saved in the set, so the bar stopped short of its last percent;
        # the thread that watches the temporary file and the one that ends a copy reported at the same time
        with tempfile.TemporaryDirectory() as folder:
            archive, runtime = Path(folder) / "a.rpf", Path(folder) / "r.bin"
            archive.write_bytes(b"x" * 100)
            runtime.write_bytes(b"y" * 40)
            asked = []

            def only_the_runtime_file(path, base, root):
                asked.append((Path(path).name, base, root))
                return Path(path).name == "r.bin"

            with patch.object(replacement.deploy_safety_helper, "backup_enabled", return_value=True), patch.object(replacement, "pending_backup", side_effect=only_the_runtime_file):
                self.assertEqual(replacement.pending_backup_total([archive, archive], [runtime]), 40)  # the saved archive is not counted, nor twice
            # every file is asked against the folder and the root of ITS OWN copy: the archives of the mods, and the run-time files with theirs
            self.assertEqual(asked[0][1:], (replacement.backups_dir(), replacement.ENHANCED))
            self.assertEqual(asked[1][1:], (replacement.runtime_backups_dir(), replacement.runtime_root()))
            asked.clear()
            with patch.object(replacement.deploy_safety_helper, "backup_enabled", return_value=False), patch.object(replacement, "pending_backup", side_effect=only_the_runtime_file):
                self.assertEqual(replacement.pending_backup_total([archive], [runtime]), 0)  # backups off: nothing counted and no backup set looked at
            self.assertEqual(asked, [])
        self.assertIn("CopyMeter(pending_backup_total(archives, runtime_files), report)", Path(replacement.__file__).read_text(encoding="utf-8"))  # replace_peds feeds the meter with it (agy 3)
        inside, overlapped, reported = [0], [], []

        def report(percent, text):
            inside[0] += 1
            overlapped.append(inside[0] > 1)
            time.sleep(0.0005)
            inside[0] -= 1
            reported.append(percent)

        meter = replacement.CopyMeter(100000, report)
        threads = [threading.Thread(target=lambda: [meter.update(100000) for _ in range(40)]) for _ in range(4)]  # the whole file is there: every call reports (a bar that did not move reports nothing)
        threads += [threading.Thread(target=lambda: [meter.finished(10) for _ in range(40)])]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertFalse(any(overlapped))
        self.assertEqual(meter.done, 400)
        meter.finished(100000 - 400)
        self.assertAlmostEqual(reported[-1], replacement.BACKUP_HIGH)
