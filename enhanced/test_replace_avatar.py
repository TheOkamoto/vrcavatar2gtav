"""Exercise the Enhanced CLI without a game installation, Blender or RAGE."""

import contextlib
import os
import tempfile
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
            replacement.rage("extract", self.game / "x64v.rpf")
            replacement.find_dlc_overrides([self.ped])
        commands = [call.args[0] for call in runner.call_args_list]
        prefix = [str(replacement.RAGE), "--exe", str(self.game / "GTA5_Enhanced.exe")]
        self.assertEqual(commands, [
            [*prefix, "extract", str(self.game / "x64v.rpf")],
            [*prefix, "search", str(archive), f"{self.ped}/"],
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

        out = self.root / "dlc_out"
        job = {
            "out": str(out),
            "files": [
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


class ReinstallTemplateTest(unittest.TestCase):
    def test_reinstall_converts_from_the_games_own_files(self):
        # the mods copy already holds the previous avatar's fragment: it is only the base that gets rewritten
        source = (Path(__file__).resolve().parent / "replace_avatar.py").read_text(encoding="utf-8")
        self.assertIn('rage("extract", "-o", vanilla_outer, ENHANCED / outer, nested)', source)
        self.assertNotIn('rage("extract", "-o", enhanced_files, nested_path', source)


class PublishBackupTest(unittest.TestCase):
    """publish() saves the mod archive it replaces, like the Legacy deploy does for the game archives."""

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
