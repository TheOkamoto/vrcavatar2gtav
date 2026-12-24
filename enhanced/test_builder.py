"""Check the builder's game boundary without invoking Blender or writing an RPF."""
import contextlib
import io
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from enhanced import builder
import restore_vanilla_helper as vanilla


class BuilderTest(unittest.TestCase):
    result = dict(ped_name="player_zero", avatar_name="ER",
                  exported_models_dir="temp/package", ytd_file="temp/atlas.ytd")

    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        self.build = stack.enter_context(patch.object(builder.universal_gtav_builder,
            "build_and_deploy_npc_from_source", return_value=self.result))
        self.replace = stack.enter_context(patch.object(builder.gen9, "replace", return_value=0))
        stack.enter_context(patch.object(builder.gen9, "early_preflight"))  # the checks of the game folder have their own tests
        stack.enter_context(patch.dict(os.environ))  # main() sets the edition for the processes it starts: not for the next test
        stack.enter_context(patch.object(builder, "enter_enhanced_mode"))
        for name in ("restore_peds_to_vanilla", "repack_and_deploy_built_peds"):
            stack.enter_context(patch.object(vanilla, name, side_effect=AssertionError(name)))

    def run_cli(self, *args):
        with patch.object(sys, "argv", ["builder.py", *args]):
            self.assertEqual(builder.main(), 0)

    def test_connected_hair_sheets(self):
        from types import SimpleNamespace
        import blender_hair_helper as hair

        def triangle(index, slot, first, second, third):
            edges = [(first, second), (second, third), (third, first)]
            return SimpleNamespace(index=index, material_index=slot,
                                   edge_keys=[tuple(sorted(edge)) for edge in edges])

        mesh = SimpleNamespace(polygons=[
            triangle(0, 4, 0, 1, 2),
            triangle(1, 4, 2, 1, 3),
            triangle(2, 4, 2, 3, 4),
            triangle(3, 4, 4, 5, 6),  # vertex contact only
            triangle(4, 5, 3, 4, 7),  # another material
            triangle(5, 7, 8, 9, 10),  # transparent lens
            triangle(6, 7, 9, 8, 11),
        ])
        selected = {0, 5}
        self.assertEqual(hair._whole_hair_strands(mesh, selected, {4, 5}), {0, 1, 2, 5})
        self.assertEqual(selected, {0, 5})
        self.assertEqual(hair._whole_hair_strands(mesh, selected, set()), selected)

    def test_verbose_is_the_default_and_the_progress_bar_stays(self):
        with patch.object(builder.gen9.terminal_progress, "progress_bar",
                          return_value=contextlib.nullcontext()) as bar:
            with patch.dict(builder.os.environ, {"VRC2GTAV_VERBOSE": ""}):
                self.run_cli("--source", "scene.unity", "--target-ped", "player_zero", "--animator-ndmf-bake", "bake.json")
                self.assertEqual(builder.os.environ["VRC2GTAV_VERBOSE"], "1")
        bar.assert_called_once()

    def test_quiet_silences_the_detail(self):
        with patch.dict(builder.os.environ, {"VRC2GTAV_VERBOSE": ""}):
            self.run_cli("--quiet", "--source", "scene.unity", "--target-ped", "player_zero", "--animator-ndmf-bake", "bake.json")
            self.assertEqual(builder.os.environ["VRC2GTAV_VERBOSE"], "0")

    def test_verbose_flag_is_accepted_and_not_passed_to_the_parser(self):
        with patch.dict(builder.os.environ, {"VRC2GTAV_VERBOSE": "0"}):
            self.run_cli("--verbose", "--source", "scene.unity", "--target-ped", "player_zero", "--animator-ndmf-bake", "bake.json")
            self.assertEqual(builder.os.environ["VRC2GTAV_VERBOSE"], "1")

    def test_quiet_wins_over_verbose_and_verbose_beats_the_environment(self):
        # apply_verbosity writes its decision to the environment, so every case gets a fresh one
        for arguments, expected in ((["--verbose", "--quiet"], False), (["--verbose"], True), ([], False)):
            with patch.dict(builder.os.environ, {"VRC2GTAV_VERBOSE": "0"}):
                with patch.object(sys, "argv", ["builder.py", *arguments]):
                    self.assertEqual(builder.apply_verbosity(), expected, arguments)

    def test_verbosity_notice_exists_in_three_languages(self):
        from i18n_catalog_core_layer import CORE_TRANSLATION_CATALOG as catalog
        notice = catalog["builder.verbosity_notice"]
        for language in ("en", "ja", "pt"):
            self.assertTrue(notice[language].strip(), language)
            self.assertIn("--quiet", notice[language])

    def test_verbose_run_prints_the_notice_and_quiet_does_not(self):
        with patch.dict(builder.os.environ, {"VRC2GTAV_VERBOSE": ""}):
            shown = io.StringIO()
            with contextlib.redirect_stdout(shown):
                self.run_cli("--source", "scene.unity", "--target-ped", "player_zero", "--animator-ndmf-bake", "bake.json")
            self.assertIn("--quiet", shown.getvalue())
            hidden = io.StringIO()
            with contextlib.redirect_stdout(hidden):
                self.run_cli("--quiet", "--source", "scene.unity", "--target-ped", "player_zero", "--animator-ndmf-bake", "bake.json")
            self.assertNotIn("--quiet", hidden.getvalue())

    def test_single(self):
        for language in ("pt", "ja", "en"):
            self.run_cli("--source", "scene.unity", "--target-ped", "player_zero",
                         "--animator-ndmf-bake", "bake.json", "--lang", language)
            opts = self.build.call_args.kwargs
            self.assertFalse(opts["deploy"])
            self.assertEqual(opts["animator_options"]["layer_overrides"]["ndmf_bake"], "bake.json")
            self.replace.assert_called_with(["player_zero"], loose=False,
                packages={"player_zero": (Path("temp/package"), Path("temp/atlas.ytd"))})

    def test_slots(self):
        with patch.object(vanilla, "run_multi_slot_builds", return_value=[self.result]) as slots:
            self.run_cli("--slots-json", "slots.json", "--no-repack")
            self.assertFalse(slots.call_args.kwargs["deploy"])
            self.assertFalse(slots.call_args.kwargs["repack_and_deploy"])
            self.assertTrue(self.replace.call_args.kwargs["loose"])
            self.replace.reset_mock()
            self.run_cli("--slots-json", "slots.json", "--no-deploy")
            self.replace.assert_not_called()

    def test_build_only(self):
        for option in ("--no-deploy", "--atlas-only"):
            self.run_cli("--source", "scene.unity", "--target-ped", "player_zero", option)
            self.assertFalse(self.build.call_args.kwargs["deploy"])
            self.replace.assert_not_called()

    def test_restore(self):
        with patch.object(builder.gen9, "restore", return_value=0) as restore:
            self.run_cli("--restore-peds", "player_zero")
            restore.assert_called_once_with(False, "player_zero", False)
            self.run_cli("--restore-all", "--no-deploy")
            self.assertTrue(restore.call_args.args[0])
            self.assertTrue(restore.call_args.args[2])
            self.build.assert_not_called()

    def test_isolated_config(self):
        import tempfile
        import os
        import vrc2gtav_paths as paths
        self.addCleanup(paths.invalidate_config_cache)
        with tempfile.TemporaryDirectory() as folder:
            cfg = Path(folder) / "test.cfg"
            cfg.write_text("[directories]\nproject_root = .\ngtav_root = old\n"
                           "gtav_mods = old/mods\nstaging = old/cache\n", encoding="utf8")
            game = Path(folder) / "Enhanced"
            with patch.dict(os.environ, VRC2GTAV_BUILD_GEN9=str(game), VRC2GTAV_CFG=str(cfg)):
                self.assertEqual(paths.get_gtav_root_dir(), game)
                self.assertEqual(paths.get_project_root(), Path(folder) / "enhanced_build")
                self.assertEqual(paths.get_staging_dir(), paths.get_project_root() / "staging")
                self.assertFalse(paths.get_gtav_mods_dir().is_relative_to(game))

    def test_restore_only_recorded(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder, patch.object(builder.gen9, "MODS", Path(folder)):
            builder.gen9.remember(["player_zero", "player_one"])
            builder.gen9.remember(["player_one"], remove=True)
            self.assertEqual(builder.gen9.tracked(), {"player_zero"})
            with patch.object(builder.gen9, "rage") as rage:
                builder.gen9.restore(True, "", True)
                rage.assert_not_called()
                self.assertEqual(builder.gen9.tracked(), {"player_zero"})


    def test_rage_edition(self):
        import tempfile
        import vrc2gtav_paths as paths
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.assertEqual(paths.game_rage_flags(root), [])
            (root / "GTA5.exe").touch()
            self.assertEqual(paths.game_rage_flags(root), ["--exe", str(root)])
            enhanced = root / "GTA5_Enhanced.exe"
            enhanced.touch()
            self.assertEqual(paths.game_rage_flags(root), ["--exe", str(enhanced)])
