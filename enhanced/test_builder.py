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

    def test_the_run_ends_with_how_long_the_builder_took_in_three_languages(self):
        import vrc2gtav_i18n
        from i18n_catalog_core_layer import CORE_TRANSLATION_CATALOG as catalog
        message = catalog["builder.finished_in"]
        for language in ("en", "ja", "pt"):
            self.assertIn("{seconds}", message[language], language)
        expected = {"en": "The builder finished in 12.5 seconds.", "ja": "ビルダーは 12.5 秒で終了しました。", "pt": "O builder terminou em 12.5 segundos."}
        previous = vrc2gtav_i18n.get_active_language()
        self.addCleanup(vrc2gtav_i18n.set_active_language, previous)
        for language, text in expected.items():
            for arguments in ((), ("--quiet",)):  # the detail may be hidden, the line with the time is not
                shown = io.StringIO()
                clock = unittest.mock.Mock()
                clock.monotonic.side_effect = [100.0, 112.5]  # the clock of the builder module alone: nothing else of the process is touched
                with patch.dict(builder.os.environ, {"VRC2GTAV_VERBOSE": ""}), patch.object(builder, "time", clock):
                    with contextlib.redirect_stdout(shown):
                        self.run_cli("--lang", language, *arguments, "--source", "scene.unity", "--target-ped", "player_zero", "--animator-ndmf-bake", "bake.json")
                lines = [line for line in shown.getvalue().splitlines() if line.strip()]
                self.assertEqual(lines[-1], text, (language, arguments))  # the last line of the run, in the language asked for

    def test_failed_run_also_says_how_long_the_builder_took(self):
        shown = io.StringIO()
        clock = unittest.mock.Mock()
        clock.monotonic.side_effect = [5.0, 8.0]
        with patch.object(builder.universal_gtav_cli, "main", side_effect=RuntimeError("boom")), patch.object(builder, "time", clock):
            with contextlib.redirect_stdout(shown):
                with patch.object(sys, "argv", ["builder.py"]):
                    self.assertEqual(builder.main(), 1)
        self.assertIn("boom", shown.getvalue())  # the traceback comes first
        self.assertEqual([line for line in shown.getvalue().splitlines() if line.strip()][-1],
                         builder.gen9.project_i18n.translate("builder.finished_in", seconds="3.0"))

    def test_refusal_that_leaves_through_system_exit_says_the_time_and_keeps_its_code(self):
        for code, says in ((1, True), (3, True), (0, False), (2, False), (None, False)):  # a text is the next test
            shown = io.StringIO()
            clock = unittest.mock.Mock()
            clock.monotonic.side_effect = [1.0, 4.5]
            with patch.object(builder.universal_gtav_cli, "main", side_effect=SystemExit(code)), patch.object(builder, "time", clock):
                with contextlib.redirect_stdout(shown), patch.object(sys, "argv", ["builder.py"]):
                    with self.assertRaises(SystemExit) as caught:
                        builder.main()
            self.assertEqual(caught.exception.code, code)  # the exit code of the refusal is untouched
            line = builder.gen9.project_i18n.translate("builder.finished_in", seconds="3.5")
            self.assertEqual(line in shown.getvalue(), says, code)

    def test_refusal_with_text_prints_the_reason_before_the_time_and_exits_with_one(self):
        shown = io.StringIO()
        clock = unittest.mock.Mock()
        clock.monotonic.side_effect = [1.0, 4.5]
        with patch.object(builder.universal_gtav_cli, "main", side_effect=SystemExit("the reason of the refusal")), patch.object(builder, "time", clock):
            with contextlib.redirect_stdout(shown), patch.object(sys, "argv", ["builder.py"]):
                with self.assertRaises(SystemExit) as caught:
                    builder.main()
        self.assertEqual(caught.exception.code, 1)
        lines = [line for line in shown.getvalue().splitlines() if line.strip()]
        self.assertEqual(lines[-2], "the reason of the refusal")
        self.assertEqual(lines.count("the reason of the refusal"), 1)  # once: the interpreter does not print it again
        self.assertEqual(lines[-1], builder.gen9.project_i18n.translate("builder.finished_in", seconds="3.5"))

    def test_the_mirrored_log_gets_the_time_as_its_last_line_and_the_variable_comes_back(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            mirror = os.path.join(folder, "builder.log")
            shown = io.StringIO()
            clock = unittest.mock.Mock()
            clock.monotonic.side_effect = [10.0, 17.0]
            with patch.dict(builder.os.environ, {"VRC2GTAV_LOG_FILE": mirror}), patch.object(builder, "time", clock):
                with patch.object(builder.gen9.terminal_progress, "_can_pin_line", return_value=True):
                    with patch.object(builder.universal_gtav_cli, "main", return_value=7), contextlib.redirect_stdout(shown), patch.object(sys, "argv", ["builder.py"]):
                        self.assertEqual(builder.main(), 7)
                self.assertEqual(builder.os.environ["VRC2GTAV_LOG_FILE"], mirror)  # taken away during the run, put back after it
            with open(mirror, encoding="utf-8") as stream:
                lines = [line for line in stream.read().splitlines() if line.strip()]
            self.assertTrue(lines, "the mirrored log is empty")
            self.assertIn(builder.gen9.project_i18n.translate("builder.finished_in", seconds="7.0"), lines[-1])

    def test_single(self):
        for language in ("pt", "ja", "en"):
            self.run_cli("--source", "scene.unity", "--target-ped", "player_zero",
                         "--animator-ndmf-bake", "bake.json", "--lang", language)
            opts = self.build.call_args.kwargs
            self.assertFalse(opts["deploy"])
            self.assertEqual(opts["animator_options"]["layer_overrides"]["ndmf_bake"], "bake.json")
            self.replace.assert_called_with(["player_zero"], loose=False,
                packages={"player_zero": (Path("temp/package"), Path("temp/atlas.ytd"))})

    def preflight(self):
        return builder.gen9.early_preflight

    def test_the_preflight_is_asked_with_the_peds_the_common_builder_resolved(self):
        self.run_cli("--source", "scene.unity", "--target-ped", "IG_Denise.yft, player_zero", "--animator-ndmf-bake", "bake.json")
        options, peds = self.preflight().call_args.args
        self.assertEqual(peds, ["ig_denise", "player_zero"])  # normalized as the build normalizes them, not as they were typed
        self.assertFalse(options.no_deploy)

    def test_the_preflight_follows_the_slots_file_and_its_normalization(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as folder, patch.object(vanilla, "run_multi_slot_builds", return_value=[self.result]):
            slots = Path(folder) / "slots.json"
            slots.write_text(json.dumps({"slots": [{"target_ped": "IG_Denise", "source": "a"}, {"target_ped": "player_one", "source": "b"}]}), "utf8")
            self.run_cli("--slots-json", str(slots), "--target-ped", "player_zero")
        self.assertEqual(self.preflight().call_args.args[1], ["ig_denise", "player_one"])  # the slots win, as in the common builder

    def test_the_preflight_is_not_asked_when_nothing_is_installed(self):
        for option in ("--no-deploy", "--atlas-only", "--no-repack"):
            self.run_cli("--source", "scene.unity", "--target-ped", "player_zero", option)
        with patch.object(builder.gen9, "restore", return_value=0):  # never the real one: it would work on the real game folder
            self.run_cli("--restore-peds", "player_zero")
        self.preflight().assert_not_called()  # a loose copy, a build only and a restore ask nothing of the install checks

    def test_no_backup_is_already_in_effect_when_the_preflight_counts_the_room(self):
        import deploy_safety_helper
        seen = []
        self.preflight().side_effect = lambda options, peds: seen.append(deploy_safety_helper.backup_enabled())
        self.run_cli("--source", "scene.unity", "--target-ped", "player_zero", "--no-backup")
        self.assertEqual(seen, [False])

    def test_refusal_of_the_preflight_is_message_not_traceback(self):
        import deploy_safety_helper
        self.preflight().side_effect = deploy_safety_helper.BackupSpaceError("no room for the backups")
        shown = io.StringIO()
        with contextlib.redirect_stdout(shown), patch.object(sys, "argv", ["builder.py", "--source", "scene.unity", "--target-ped", "player_zero"]):
            self.assertEqual(builder.main(), 1)
        self.assertIn("no room for the backups", shown.getvalue())
        self.assertNotIn("Traceback", shown.getvalue())
        self.build.assert_not_called()  # and nothing was built

    def test_the_edition_is_set_during_the_run_and_put_back_after_item(self):
        seen = []
        self.preflight().side_effect = lambda options, peds: seen.append(os.environ.get("VRC2GTAV_BUILD_GEN9"))
        os.environ.pop("VRC2GTAV_BUILD_GEN9", None)
        self.run_cli("--source", "scene.unity", "--target-ped", "player_zero")
        self.assertEqual(seen, ["1"])
        self.assertNotIn("VRC2GTAV_BUILD_GEN9", os.environ)  # a Legacy operation of the same process is not an Enhanced one
        os.environ["VRC2GTAV_BUILD_GEN9"] = "E:\\Other"
        self.preflight().side_effect = RuntimeError("boom")  # even a run that fails
        with patch.object(sys, "argv", ["builder.py", "--source", "scene.unity", "--target-ped", "player_zero"]):
            self.assertEqual(builder.main(), 1)
        self.assertEqual(os.environ["VRC2GTAV_BUILD_GEN9"], "E:\\Other")

    def test_no_backup_belongs_to_the_run_that_asked_for_item(self):
        """Audit 57 (18): the switch used to stay on for the next build of the same process."""
        os.environ.pop("VRC2GTAV_NO_BACKUP", None)
        self.run_cli("--source", "scene.unity", "--target-ped", "player_zero", "--no-backup")
        self.assertNotIn("VRC2GTAV_NO_BACKUP", os.environ)
        seen = []
        self.preflight().side_effect = lambda options, peds: seen.append(os.environ.get("VRC2GTAV_NO_BACKUP"))
        self.run_cli("--source", "scene.unity", "--target-ped", "player_zero")
        self.assertEqual(seen, [None])  # the second run has its backups

    def test_target_character_is_resolved_by_the_common_builder_before_the_preflight(self):
        import vrc2gtav_paths as paths
        with patch.object(paths, "get_character_paths", return_value={"ped_name": "IG_Denise", "unity_scene": "scene.unity"}), \
                patch.object(paths, "character_marshmallow_choice", return_value=None):
            self.run_cli("--target-character", "denise", "--source", "scene.unity")
        self.assertEqual(self.preflight().call_args.args[1], ["ig_denise"])

    def test_the_dlc_search_of_one_run_is_not_kept_for_the_next(self):
        builder.gen9._dlc_cache["leftover"] = {}
        self.run_cli("--source", "scene.unity", "--target-ped", "player_zero")
        self.assertEqual(builder.gen9._dlc_cache, {})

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

    def test_edition_switch_restores_paths_and_budget_in_same_process(self):
        import tempfile
        import universal_gtav_rigging_layer as rigging
        import vrc2gtav_paths as paths

        self.addCleanup(paths.invalidate_config_cache)
        with tempfile.TemporaryDirectory() as folder:
            cfg = Path(folder) / "edition.cfg"
            cfg.write_text("[directories]\nproject_root = .\ngtav_root = old\n", encoding="utf8")
            os.environ.update(VRC2GTAV_CFG=str(cfg), VRC2GTAV_ENHANCED_DIR="old", VRC2GTAV_GEN9_MAX_CUSTOM_BONES="42")
            for value in ("0", "false", "", "1 ", "E:/Other"):
                os.environ[builder.EDITION_VARIABLE] = value
                previous = builder.enter_enhanced_mode()
                try:
                    self.assertEqual(os.environ[builder.EDITION_VARIABLE], "1")
                    # the same folder, whatever the separator: on Linux the default `E:\\GTAVEnhanced` keeps its backslash in one place and gets a slash in the other
                    self.assertEqual(Path(str(paths.get_gtav_root_dir()).replace("\\", "/")), Path(str(builder.gen9.ENHANCED.resolve()).replace("\\", "/")))
                    self.assertEqual(paths.get_project_root(), Path(folder) / "enhanced_build")
                    self.assertEqual(rigging.component_ped_custom_bone_budget(True), 42)
                finally:
                    builder.leave_enhanced_mode(previous)
                self.assertEqual(os.environ[builder.EDITION_VARIABLE], value)
                self.assertEqual(os.environ[builder.GAME_VARIABLE], "old")
                self.assertEqual(paths.get_project_root(), Path(folder))
                self.assertEqual(rigging.component_ped_custom_bone_budget(True), 128)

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
            with patch.dict(os.environ, VRC2GTAV_BUILD_GEN9="1", VRC2GTAV_ENHANCED_DIR=str(game), VRC2GTAV_CFG=str(cfg)):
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
