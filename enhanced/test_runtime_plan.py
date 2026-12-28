"""What the Enhanced builder checks before it writes a byte, and what it does with the run-time files afterwards (no game, no RAGE)."""

import contextlib
import json
import os
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from enhanced import replace_avatar as replacement
from enhanced import runtime_sync as sync
from enhanced import test_runtime_sync as sync_test
import deploy_safety_helper as helper


GOOD_FILTER = "1\nvtoon-forward\n1 72 72\n"


class PlanFixture(unittest.TestCase):
    """A fake game folder, a mods folder, a builder folder with the packages of some avatars, and no RAGE."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.game = self.root / "game"
        self.mods = self.game / "mods"
        self.mods.mkdir(parents=True)
        self.npcs = self.root / "builder" / "enhanced_build" / "npcs"
        self.plugins = self.root / "plugins"
        self.fingerprints = {}
        self.char_ids = {}
        self.patches = contextlib.ExitStack()
        self.addCleanup(self.patches.close)
        self.patches.enter_context(patch.multiple(replacement, ENHANCED=self.game, MODS=self.mods, WORK=self.root / "work",
                                                  PLUGIN_DIR=self.plugins))
        self.patches.enter_context(patch.dict(os.environ, {"VRC2GTAV_NO_BACKUP": "", "VRC2GTAV_ENHANCED_RUNTIME_DIR": ""}))
        self.patches.enter_context(patch.object(replacement.project_i18n, "_ACTIVE_LANGUAGE", "en"))  # the messages are read in English
        self.patches.enter_context(patch.object(replacement, "say", lambda percent, text: None))  # the bar's lines are not what these tests read
        self.patches.enter_context(patch.object(replacement, "disk_free", lambda path: 1 << 50))  # the room of the machine is not what these tests read
        self.patches.enter_context(patch.object(sync, "package_fingerprint", lambda folder: self.fingerprints[Path(folder).name]))
        self.patches.enter_context(patch.object(sync, "same_package", lambda folder, recorded: self.fingerprints[Path(folder).name] == recorded))
        replacement._told_forgotten.clear()
        self.patches.enter_context(patch.object(sync, "entry_char_ids", self.ids_of))  # the real one reads the profile ini (Pillow)
        self.patches.enter_context(patch.object(replacement, "backups_base", lambda: self.root / "backups"))
        self.patches.enter_context(patch.object(replacement, "project_npcs_dir", lambda: self.npcs))
        helper.reset_session_for_tests()
        self.addCleanup(helper.reset_session_for_tests)
        self.output = StringIO()
        sync_test.small_panels(self)  # the generated data of these tests have one small bank of panels per avatar

    def ids_of(self, entries):
        return {ped: self.char_ids.setdefault(ped, 10 + len(self.char_ids)) for ped, _folder in entries}

    def make_package(self, ped, manifest=True, draw_filter=True, fingerprint="v2:one", filter_text=GOOD_FILTER):
        folder = self.npcs / ped
        (folder / "3_textures_gtav").mkdir(parents=True, exist_ok=True)
        (folder / "5_rpf_package").mkdir(exist_ok=True)
        if manifest:
            (folder / "3_textures_gtav" / "atlas_manifest.json").write_text("{}")
        if draw_filter:
            (folder / "5_rpf_package" / "VToonTrace.txt").write_text(filter_text)
        self.fingerprints[ped] = fingerprint
        return folder

    def install(self, *peds):
        """Avatars the builder installed: their archive is in the mods folder and the registry holds the fingerprint and id of their package."""
        for ped in peds:
            (self.mods / replacement.kind_of(ped)[0]).write_bytes(b"ARCHIVE")
            self.fingerprints.setdefault(ped, "v2:one")
            replacement.remember([ped], fingerprints={ped: self.fingerprints[ped]}, ids={ped: self.ids_of([(ped, None)])[ped]},
                                 runtime_ids={ped: self.ids_of([(ped, None)])[ped]}, leaving=False)

    def packages(self, *peds):
        return {ped: (self.npcs / ped / "5_rpf_package", Path("atlas.ytd")) for ped in peds}

    def refused(self, call, *args, **kwargs):
        """The message the call prints before it stops with exit code 1."""
        with contextlib.redirect_stdout(self.output), self.assertRaises(SystemExit) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, 1)
        return self.output.getvalue()


class RegistryTest(PlanFixture):
    def test_the_old_list_format_still_reads(self):
        (self.mods / "vrc2gtav_peds.json").write_text(json.dumps(["player_zero", "ig_denise"]))
        self.assertEqual(replacement.registry(), {"player_zero": None, "ig_denise": None})
        self.assertEqual(replacement.tracked(), {"player_zero", "ig_denise"})

    def test_fingerprints_are_recorded_and_kept_until_new_one(self):
        replacement.remember(["player_zero"], fingerprints={"player_zero": "aaa"})
        replacement.remember(["ig_denise"])  # no fingerprint known for this one
        self.assertEqual(replacement.registry(), {"ig_denise": None, "player_zero": "aaa"})
        replacement.remember(["player_zero"])  # a later call without one does not forget it
        self.assertEqual(replacement.registry()["player_zero"], "aaa")
        replacement.remember(["player_zero"], fingerprints={"player_zero": "bbb"})
        self.assertEqual(replacement.registry()["player_zero"], "bbb")

    def test_restoring_takes_the_ped_out(self):
        replacement.remember(["player_zero", "ig_denise"], fingerprints={"player_zero": "aaa"})
        replacement.remember(["player_zero"], remove=True)
        self.assertEqual(set(replacement.registry()), {"ig_denise"})

    def test_character_ids_are_recorded_with_the_fingerprints(self):
        replacement.remember(["player_zero"], fingerprints={"player_zero": "aaa"}, ids={"player_zero": 3})
        self.assertEqual(replacement.registered_ids(), {"player_zero": 3})
        replacement.remember(["player_zero"])  # a later call without them keeps what was recorded
        self.assertEqual(replacement.registered_ids(), {"player_zero": 3})
        replacement.remember(["player_zero"], fingerprints={"player_zero": None}, ids={})  # installed without a package: nothing is known of it
        self.assertEqual(replacement.registry()["player_zero"], None)

    def test_the_format_of_the_first_fingerprints_still_reads(self):
        (self.mods / "vrc2gtav_peds.json").write_text(json.dumps({"player_zero": "aaa", "ig_denise": None}))
        self.assertEqual(replacement.registry(), {"player_zero": "aaa", "ig_denise": None})
        self.assertEqual(replacement.registered_ids(), {})

    def test_registry_that_cannot_get_read_is_refused_not_taken_for_empty(self):
        (self.mods / "vrc2gtav_peds.json").write_text('{"player_zero": ')
        text = self.refused(replacement.tracked)
        self.assertIn("vrc2gtav_peds.json", text)

    def test_the_registry_is_replaced_whole_and_interrupted_write_keeps_the_old_one(self):
        replacement.remember(["player_zero"], fingerprints={"player_zero": "aaa"})
        with patch.object(replacement, "replace_with_retry", side_effect=PermissionError("locked")), self.assertRaises(PermissionError):
            replacement.remember(["ig_denise"])
        self.assertEqual(set(replacement.registry()), {"player_zero"})

    def test_avatar_whose_archive_is_gone_is_taken_as_not_installed(self):
        replacement.remember(["player_one", "ig_denise"])
        (self.mods / "x64e.rpf").write_bytes(b"A")  # only the story peds' archive is there
        with contextlib.redirect_stdout(self.output):
            self.assertEqual(set(replacement.installed_registry()), {"ig_denise"})
        self.assertIn("player_one", self.output.getvalue())
        self.assertEqual(set(replacement.registry()), {"player_one", "ig_denise"})  # the file itself is not rewritten by looking


class PlanTest(PlanFixture):
    def test_every_registered_avatar_with_its_installed_package_is_in_the_plan(self):
        for ped in ("player_zero", "ig_denise", "player_one"):
            self.make_package(ped, fingerprint=f"print-{ped}")
        self.install("player_zero", "player_one")
        entries, problems = replacement.runtime_plan(self.npcs, {"ig_denise"})
        self.assertEqual([ped for ped, _folder in entries], ["player_zero", "player_one", "ig_denise"])
        self.assertFalse(any(problems.values()))

    def test_registered_avatar_without_package_is_problem(self):
        self.make_package("player_zero")
        self.install("player_zero", "ig_amandatownley")
        _entries, problems = replacement.runtime_plan(self.npcs, {"player_zero"})
        self.assertEqual(problems["missing"], ["ig_amandatownley"])

    def test_package_rebuilt_after_installation_is_problem(self):
        self.make_package("player_one", fingerprint="what was installed")
        self.make_package("ig_denise")
        self.install("player_one")
        self.fingerprints["player_one"] = "rebuilt without deploy"
        entries, problems = replacement.runtime_plan(self.npcs, {"ig_denise"})
        self.assertEqual(problems["changed"], ["player_one"])
        self.assertEqual([ped for ped, _folder in entries], ["ig_denise"])

    def test_the_avatar_of_the_batch_may_differ_from_what_was_installed(self):
        self.make_package("player_one", fingerprint="the old build")
        self.install("player_one")
        self.fingerprints["player_one"] = "the new build"
        entries, problems = replacement.runtime_plan(self.npcs, {"player_one"})
        self.assertFalse(any(problems.values()))
        self.assertEqual(len(entries), 1)

    def test_registered_ped_from_before_fingerprints_is_accepted(self):
        self.make_package("player_zero", fingerprint="anything")
        (self.mods / "x64v.rpf").write_bytes(b"A")
        replacement.remember(["player_zero"])
        _entries, problems = replacement.runtime_plan(self.npcs, set())
        self.assertFalse(any(problems.values()))

    def test_batch_avatar_without_draw_filter_is_unusable_once_the_conversion_is_done(self):
        self.make_package("ig_denise", draw_filter=False)
        _entries, problems = replacement.runtime_plan(self.npcs, {"ig_denise"})
        self.assertEqual(problems["unusable"], ["ig_denise"])

    def test_before_the_conversion_the_batch_does_not_need_draw_filter_yet(self):
        """The first build of an avatar: the export has no draw filter, the conversion of the same run makes it."""
        self.make_package("ig_denise", draw_filter=False)
        entries, problems = replacement.runtime_plan(self.npcs, {"ig_denise"}, filters=False)
        self.assertFalse(any(problems.values()))
        self.assertEqual([ped for ped, _folder in entries], ["ig_denise"])

    def test_the_avatars_that_are_installed_always_need_theirs_and_and_does_batch_without_export(self):
        self.make_package("player_zero", draw_filter=False)
        self.install("player_zero")
        self.make_package("ig_chef", manifest=False)
        _entries, problems = replacement.runtime_plan(self.npcs, {"ig_chef"}, filters=False)
        self.assertEqual(problems["missing"], ["player_zero", "ig_chef"])

    def test_before_the_build_the_packages_of_the_batch_do_not_exist_yet(self):
        _entries, problems = replacement.runtime_plan(self.npcs, {"ig_denise"}, building=True)
        self.assertFalse(any(problems.values()))

    def test_avatar_whose_archive_was_deleted_by_hand_is_not_asked_for(self):
        self.make_package("ig_denise")
        replacement.remember(["player_one"], fingerprints={"player_one": "x"})  # its package is gone too, and so is x64v.rpf
        (self.mods / "x64e.rpf").write_bytes(b"A")
        with contextlib.redirect_stdout(StringIO()):
            entries, problems = replacement.runtime_plan(self.npcs, {"ig_denise"})
        self.assertFalse(any(problems.values()))
        self.assertEqual([ped for ped, _folder in entries], ["ig_denise"])


class PrecheckTest(PlanFixture):
    def test_missing_package_stops_the_build_and_names_the_avatar(self):
        self.make_package("player_zero")
        self.install("player_zero", "ig_denise")
        text = self.refused(replacement.precheck_runtime, self.packages("player_zero"), ["player_zero"])
        self.assertIn("ig_denise", text)

    def test_the_installed_data_of_other_avatars_stops_build_of_one(self):
        self.make_package("player_zero")
        (self.game / "GTAVPhysBones.ini").write_text("[General]\ntarget_ped_model = player_zero,ig_denise\n[Chain_0]\nmodel = ig_denise\n")
        text = self.refused(replacement.precheck_runtime, None, ["player_zero"], "early")
        self.assertIn("ig_denise", text)

    def test_the_limits_of_the_data_files_stop_the_build(self):
        peds = [f"ig_ped{index}" for index in range(sync.MAX_AVATARS + 1)]
        self.refused(replacement.precheck_runtime, None, peds, "early")

    def test_early_check_counts_distinct_characters_for_cutscene_variants(self):
        # 12 personagens + 6 versões de cutscene = 18 peds em 12 personagens distintos devem passar na checagem inicial.
        peds = [
            "player_zero", "player_one", "player_two",
            "ig_amandatownley", "ig_lamardavis", "ig_davenorton",
            "ig_denise", "ig_tracydisanto", "ig_jimmydisanto",
            "ig_maude", "ig_tanisha", "ig_chef",
            "cs_amandatownley", "cs_lamardavis", "cs_davenorton",
            "cs_denise", "cs_tracydisanto", "cs_jimmydisanto",
        ]
        replacement.precheck_runtime(None, peds, "early")

    def test_clean_state_passes_and_validates_the_entries(self):
        self.make_package("player_zero")
        with patch.object(sync, "validate") as validate:
            entries = replacement.precheck_runtime(self.packages("player_zero"), ["player_zero"])
        self.assertEqual([ped for ped, _folder in entries], ["player_zero"])
        validate.assert_called_once()
        self.assertTrue(validate.call_args.kwargs["filters"])

    def test_refusal_of_the_validation_is_message_not_traceback(self):
        self.make_package("player_zero")
        with patch.object(sync, "validate", side_effect=sync.RuntimeRefused("runtime_invalid", reason="too many counts")):
            text = self.refused(replacement.precheck_runtime, self.packages("player_zero"), ["player_zero"])
        self.assertIn("too many counts", text)

    def test_first_build_of_avatar_passes_the_start_check_without_draw_filter(self):
        """Regression (audit 56): the draw filter is made by the conversion, after this check; asking for it here refused every first build."""
        self.make_package("ig_denise", draw_filter=False)
        entries = replacement.precheck_runtime(self.packages("ig_denise"), ["ig_denise"], "start")
        self.assertEqual([ped for ped, _folder in entries], ["ig_denise"])
        text = self.refused(replacement.precheck_runtime, self.packages("ig_denise"), ["ig_denise"], "final")
        self.assertIn("ig_denise", text)  # after the conversion the same package is refused: the filter must exist by then

    def test_the_final_check_judges_the_filter_the_plugin_will_read(self):
        self.make_package("ig_denise", filter_text="7116\nvtoon-forward\n7116 72 1\n")  # 1 byte is not a whole vertex: the plugin refuses it
        text = self.refused(replacement.precheck_runtime, self.packages("ig_denise"), ["ig_denise"], "final")
        self.assertIn("ig_denise", text)
        self.assertIn("7116 72 1", text)
        replacement.precheck_runtime(self.packages("ig_denise"), ["ig_denise"], "start")  # the start check does not read it yet

    def test_the_ids_of_the_installed_banks_are_judged_with_the_start_check(self):
        self.make_package("player_zero")
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [1, 2])  # two banks installed, one avatar in the batch
        text = self.refused(replacement.precheck_runtime, self.packages("player_zero"), ["player_zero"], "start")
        self.assertIn("char id", text)


class ArchiveRegistryTest(PlanFixture):
    def test_missing_installed_archive_with_other_registered_avatars_stops_the_build(self):
        replacement.remember(["player_one", "player_two"])
        groups = replacement.group_peds(["player_zero"])
        text = self.refused(replacement.check_registered_archives, groups, ["player_zero"])
        self.assertIn("player_one", text)
        self.assertIn("player_two", text)

    def test_nothing_to_protect_when_the_archive_is_there_or_the_batch_has_them_all(self):
        replacement.remember(["player_one", "player_two"])
        groups = replacement.group_peds(["player_zero"])
        (self.mods / "x64v.rpf").write_bytes(b"X")
        replacement.check_registered_archives(groups, ["player_zero"])
        (self.mods / "x64v.rpf").unlink()
        replacement.check_registered_archives(replacement.group_peds(["player_zero", "player_one", "player_two"]),
                                              ["player_zero", "player_one", "player_two"])

    def test_peds_of_another_archive_do_not_count(self):
        replacement.remember(["ig_denise"])  # lives in x64e, not in x64v
        replacement.check_registered_archives(replacement.group_peds(["player_zero"]), ["player_zero"])


class SafetyChecksTest(PlanFixture):
    def test_the_game_open_stops_everything_with_message(self):
        with patch.object(replacement, "game_is_running", return_value=True):
            text = self.refused(replacement.check_game_closed)
        self.assertIn("GTA V Enhanced", text)

    def test_the_game_closed_lets_everything_through(self):
        with patch.object(replacement, "game_is_running", return_value=False):
            replacement.check_game_closed()

    def test_mods_folder_not_named_mods_must_say_where_the_runtime_goes(self):
        with patch.object(replacement, "MODS", self.game / "mods_test"):
            text = self.refused(replacement.check_runtime_root)
            self.assertIn("VRC2GTAV_ENHANCED_RUNTIME_DIR", text)
            with patch.dict(os.environ, {"VRC2GTAV_ENHANCED_RUNTIME_DIR": str(self.root / "test_game")}):
                replacement.check_runtime_root()
                self.assertEqual(replacement.runtime_root(), self.root / "test_game")

    def test_the_folder_that_holds_mods_is_the_runtime_root(self):
        replacement.check_runtime_root()
        self.assertEqual(replacement.runtime_root(), self.game)

    def test_the_early_check_moves_the_bar_before_the_slow_steps(self):
        told = []
        with patch.object(replacement, "say", lambda percent, text: told.append(percent)), \
                patch.object(replacement, "check_game_closed"), patch.object(replacement, "check_runtime_root"), \
                patch.object(replacement, "check_registered_archives"), patch.object(replacement, "precheck_runtime"), \
                patch.object(replacement, "find_dlc_overrides", return_value={}), patch.object(replacement, "check_room_for_batch"):
            replacement.early_preflight(None, ["player_zero"])
        self.assertEqual(len(told), 2)
        self.assertTrue(0.0 < told[0] < told[1] < 1.0)  # in the first percent of the builder's own bar

    def test_the_early_check_runs_the_game_the_archives_the_data_and_the_room_in_that_order(self):
        order = []
        with patch.object(replacement, "check_game_closed", lambda: order.append("game")), \
                patch.object(replacement, "check_runtime_root", lambda: order.append("root")), \
                patch.object(replacement, "clear_temporaries", lambda: order.append("clear")), patch.object(replacement, "recover_runtime", lambda: order.append("recover")), \
                patch.object(replacement, "check_registered_archives", lambda groups, peds: order.append("archives")), \
                patch.object(replacement, "precheck_runtime", lambda *args, **kwargs: order.append("data")), \
                patch.object(replacement, "find_dlc_overrides", lambda peds: order.append("dlc") or {}), \
                patch.object(replacement, "check_room_for_batch", lambda *args: order.append("room")):
            replacement.early_preflight(None, ["player_zero"])
            # the game, the folder, then (alone on the mods folder) what a killed operation left is dealt with, and only then what reads the installed data
            self.assertEqual([step for step in order if step != "root"], ["game", "game", "clear", "recover", "archives", "data", "dlc", "room"])  # the game is looked at again once the lock is held
            order.clear()
            replacement.early_preflight(None, [])
            self.assertEqual(order, [])  # no peds, nothing to check

    def test_the_early_check_asks_for_the_data_of_every_avatar_that_gets_installed(self):
        """The room for the data files counts the avatars of the registry too: the files describe all of them."""
        self.install("player_zero")
        asked = []
        with patch.object(replacement, "check_game_closed"), patch.object(replacement, "check_runtime_root"), \
                patch.object(replacement, "check_registered_archives"), patch.object(replacement, "precheck_runtime"), \
                patch.object(replacement, "find_dlc_overrides", return_value={}), \
                patch.object(replacement, "regenerate_bytes", lambda count: asked.append(count) or 0), \
                patch.object(replacement, "check_room_for_batch"):
            replacement.early_preflight(None, ["ig_denise"])
        self.assertEqual(asked, [2])

    def test_the_restore_looks_at_the_runtime_root_before_anything_else(self):
        """Audit 56: a mods folder that is a copy would send the restore's run-time changes to the folder of the real game."""
        calls = []
        with patch.object(replacement, "MODS", self.game / "mods_test"), patch.object(replacement, "game_is_running", return_value=False), \
                patch.object(replacement, "find_dlc_overrides", lambda peds: calls.append("dlc") or {}), \
                patch.object(replacement, "rage", lambda *args: calls.append("rage")):
            text = self.refused(replacement.restore_peds, False, "player_zero", False)
        self.assertIn("VRC2GTAV_ENHANCED_RUNTIME_DIR", text)
        self.assertEqual(calls, [])

    def test_restore_of_something_that_is_not_installed_says_and_and_costs_nothing(self):
        spent = []
        with patch.object(replacement, "game_is_running", return_value=False), patch.object(replacement, "find_dlc_overrides", return_value={}), \
                patch.object(replacement, "protect_batch", lambda *args, **kwargs: spent.append("protect")), \
                patch.object(replacement, "rage", lambda *args: spent.append("rage")), contextlib.redirect_stdout(self.output):
            code = replacement.restore_peds(False, "ig_chef", False)
        self.assertEqual((code, spent), (0, []))  # no archive to protect, no extraction
        self.assertIn("x64e.rpf", self.output.getvalue())
        self.assertFalse((self.mods / "vrc2gtav_peds.json").exists())  # and the registry was not written either

    def test_the_game_cannot_get_told_to_get_closed_when_the_process_list_fails(self):
        self.patches.enter_context(patch.object(replacement, "IS_WINDOWS", True))  # on any host: the question is how the answers are read

        def fake(returncode, stdout=""):
            result = type("Result", (), {"returncode": returncode, "stdout": stdout, "stderr": ""})()
            return patch.object(replacement.subprocess, "run", return_value=result)

        with fake(0, "GTA5_Enhanced.exe   1234 Console"):
            self.assertTrue(replacement.game_is_running())
        with fake(0, "gta5_enhanced.exe   1234 Console"):
            self.assertTrue(replacement.game_is_running())  # the case of the name does not matter
        with fake(0, "INFO: No tasks are running which match the specified criteria."):
            self.assertFalse(replacement.game_is_running())
        with fake(1, ""), patch.object(replacement, "exe_is_locked", return_value=True):
            self.assertTrue(replacement.game_is_running())  # the query failed: the lock on the exe answers
        with patch.object(replacement.subprocess, "run", side_effect=OSError("no tasklist")), patch.object(replacement, "exe_is_locked", return_value=True):
            self.assertTrue(replacement.game_is_running())
        with fake(1, ""), patch.object(replacement, "exe_is_locked", return_value=False):
            self.assertFalse(replacement.game_is_running())

    def test_the_exe_lock_answers_for_game_that_cannot_get_listed(self):
        with patch.object(replacement, "ENHANCED_EXE", self.game / "GTA5_Enhanced.exe"):
            self.assertFalse(replacement.exe_is_locked())  # not there
            (self.game / "GTA5_Enhanced.exe").write_bytes(b"MZ")
            self.assertFalse(replacement.exe_is_locked())  # there and free
            with patch("builtins.open", side_effect=PermissionError("in use")):
                self.assertTrue(replacement.exe_is_locked())


class RoomTest(PlanFixture):
    def make_archive(self, name, size=1000):
        path = self.mods / name
        path.write_bytes(b"A" * size)
        return path

    def test_new_archive_needs_room_for_the_original_source(self):
        (self.game / "x64v.rpf").write_bytes(b"O" * 4000)
        with patch.object(replacement, "disk_free", return_value=2 * replacement.GIB + 1000):
            replacement.check_room_for_batch([], [self.mods / "x64v.rpf"], replacement.WORK, [])  # room for it
        with patch.object(replacement, "disk_free", return_value=replacement.GIB + 100):
            text = self.refused(replacement.check_room_for_batch, [], [self.mods / "x64v.rpf"], replacement.WORK, [])
        self.assertIn("GB", text)

    def test_the_first_install_looks_at_the_work_folder_too(self):
        """Audit 56: with no archive installed yet only the mods folder was looked at, and the extractions are made in the work folder."""
        (self.game / "x64v.rpf").write_bytes(b"O" * 4000)
        disks = {str(self.mods): 1, str(replacement.WORK): 2}
        free = {1: 50 * replacement.GIB, 2: replacement.GIB // 4}
        with patch.object(replacement, "volume_of", lambda path: disks[str(path)]), \
                patch.object(replacement, "disk_free", lambda path: free[disks[str(path)]]):
            text = self.refused(replacement.check_room_for_batch, [], [self.mods / "x64v.rpf"], replacement.WORK, [])
        self.assertIn("work folder", text)

    def test_what_shares_disk_is_added_before_item_is_compared_with_the_free_space(self):
        room = replacement.Room()
        room.add(self.mods, 700 * 2 ** 20, "the backups")
        room.add(self.root, 700 * 2 ** 20, "the work folder")  # the same disk: the two together are 1.4 GiB, and the margin is one more
        with patch.object(replacement, "disk_free", return_value=2 * replacement.GIB):
            text = self.refused(room.check)
        self.assertIn("the backups", text)
        self.assertIn("the work folder", text)
        alone = replacement.Room()
        alone.add(self.mods, 700 * 2 ** 20, "the backups")
        with patch.object(replacement, "disk_free", return_value=2 * replacement.GIB):
            alone.check()  # each part fits alone: only the sum refuses

    def test_without_backup_the_room_for_the_work_is_still_checked(self):
        archive = self.make_archive("x64e.rpf", 5000)
        with patch.dict(os.environ, {"VRC2GTAV_NO_BACKUP": "1"}), patch.object(replacement, "disk_free", return_value=replacement.GIB // 2):
            self.refused(replacement.check_room_for_batch, [archive], [], replacement.WORK, [])

    def test_the_backups_of_archives_and_runtime_files_are_counted_on_their_own_roots(self):
        archive = self.make_archive("x64e.rpf", 3000)
        runtime = self.game / "VToonTrace_panels.bin"
        runtime.write_bytes(b"R" * 100)
        added = []
        original = replacement.Room.add
        with patch.object(replacement.Room, "add", lambda room, path, amount, what: added.append((Path(path), amount, what)) or original(room, path, amount, what)), \
                patch.object(replacement, "disk_free", return_value=100 * replacement.GIB):
            replacement.check_room_for_batch([archive], [], replacement.WORK, [runtime])
        # the backups are on the disk of the files: the helper asks for room for one more copy of the file it is saving, and so does the count
        self.assertIn((replacement.backups_dir(), 6000, "the backups"), added)
        self.assertIn((replacement.runtime_backups_dir(), 200, "the run-time backups"), added)
        added.clear()
        with patch.object(replacement.Room, "add", lambda room, path, amount, what: added.append((Path(path), amount, what)) or original(room, path, amount, what)), \
                patch.object(replacement, "disk_free", return_value=100 * replacement.GIB), patch.object(replacement.deploy_safety_helper, "_same_volume", return_value=False):
            replacement.check_room_for_batch([archive], [], replacement.WORK, [runtime])
        self.assertIn((replacement.backups_dir(), 3000, "the backups"), added)  # another disk: the copies only
        self.assertIn((replacement.runtime_backups_dir(), 100, "the run-time backups"), added)

    def test_file_already_saved_in_this_operation_is_not_counted_again(self):
        archive = self.make_archive("x64e.rpf", 3000)
        with contextlib.redirect_stdout(StringIO()):
            replacement.protect_batch([archive])
        added = []
        original = replacement.Room.add
        with patch.object(replacement.Room, "add", lambda room, path, amount, what: added.append((what, amount)) or original(room, path, amount, what)), \
                patch.object(replacement, "disk_free", return_value=100 * replacement.GIB):
            replacement.check_room_for_batch([archive], [], replacement.WORK, [])
        self.assertEqual([amount for what, amount in added if what == "the backups"], [0])  # nothing more to save for it

    def test_the_run_time_data_are_counted_where_they_are_made_and_where_they_end(self):
        added = []
        original = replacement.Room.add
        with patch.object(replacement.Room, "add", lambda room, path, amount, what: added.append((Path(path), amount, what)) or original(room, path, amount, what)), \
                patch.object(replacement, "disk_free", return_value=100 * replacement.GIB):
            replacement.check_room_for_batch([], [], replacement.WORK, [], regenerate=5 * 2 ** 20)
        self.assertIn((replacement.runtime_root(), 5 * 2 ** 20, "the run-time files"), added)
        self.assertIn((replacement.WORK, 5 * 2 ** 20, "the run-time files being built"), added)

    def test_the_estimate_of_the_data_follows_the_avatars_and_what_is_installed(self):
        small = replacement.regenerate_bytes(1)
        self.assertGreater(replacement.regenerate_bytes(16), small)
        self.assertEqual(replacement.regenerate_bytes(0), 0)
        (self.game / "VToonTrace_panels.bin").write_bytes(b"X" * (40 * 2 ** 20))
        self.assertGreaterEqual(replacement.regenerate_bytes(1), 40 * 2 ** 20)  # what is there now is the best guide

    def test_refusal_comes_before_any_copy_or_change(self):
        self.target = self.make_archive("x64e.rpf", 1000)
        with patch.object(replacement, "disk_free", return_value=0):
            self.refused(replacement.protect_batch, [self.target])
        self.assertFalse(replacement.backups_dir().exists())


class BackupRootsTest(PlanFixture):
    def test_runtime_files_and_archives_are_saved_in_roots_of_their_own(self):
        archive = self.mods / "x64e.rpf"
        archive.write_bytes(b"ARCHIVE")
        runtime = self.game / "VToonTrace.txt"
        runtime.write_text("1\n")
        with contextlib.redirect_stdout(StringIO()):
            replacement.protect_batch([archive], [runtime])
        archives_root, runtime_root = replacement.backups_dir(), replacement.runtime_backups_dir()
        self.assertNotEqual(archives_root, runtime_root)
        self.assertEqual([item.name for item in archives_root.rglob("*.rpf")], ["x64e.rpf"])
        self.assertEqual([item.name for item in runtime_root.rglob("VToonTrace.txt")], ["VToonTrace.txt"])
        self.assertEqual(list(archives_root.rglob("VToonTrace.txt")), [])

    def test_runtime_file_that_never_changes_does_not_keep_the_archive_sets_alive(self):
        archive = self.mods / "x64e.rpf"
        runtime = self.game / "VToonTrace.txt"
        runtime.write_text("never changes\n")
        with patch.dict(os.environ, {"VRC2GTAV_BACKUP_KEEP": "2"}), contextlib.redirect_stdout(StringIO()):
            for build in range(1, 7):
                helper.reset_session_for_tests()
                archive.write_bytes(b"A" * (1000 + build))
                os.utime(archive, ns=(build * 10 ** 9, build * 10 ** 9))
                replacement.protect_batch([archive], [runtime])
        # the retention of the archives is the number asked for plus the user's first copy (and the unchanged runtime file adds none)
        self.assertEqual(len(list(replacement.backups_dir().glob("deploy_*"))), 3)
        archives_root = replacement.backups_dir()
        self.assertEqual(sorted(item.stat().st_size for item in archives_root.rglob("x64e.rpf")), [1001, 1005, 1006])  # the two newest and the first
        self.assertEqual(list(archives_root.rglob("VToonTrace.txt")), [])  # the small file is not saved among the archives
        self.assertEqual(len(list(replacement.runtime_backups_dir().rglob("VToonTrace.txt"))), 1)  # saved once: it never changed


class DlcSearchTest(PlanFixture):
    def setUp(self):
        super().setUp()
        self.pack = self.game / "update" / "x64" / "dlcpacks" / "pack_a" / "dlc.rpf"
        self.pack.parent.mkdir(parents=True)
        self.pack.touch()
        replacement._dlc_cache.clear()
        self.addCleanup(replacement._dlc_cache.clear)

    def fake_run(self, returncode, stdout="", stderr=""):
        class Result:
            pass
        result = Result()
        result.returncode, result.stdout, result.stderr = returncode, stdout, stderr
        return patch.object(replacement.subprocess, "run", return_value=result)

    def test_error_of_the_search_is_error_not_no_overrides(self):
        with self.fake_run(1, stderr="Error: dlc.rpf does not exist"):
            text = self.refused(replacement.find_dlc_overrides, ["player_two"])
        self.assertIn("pack_a", text)
        self.assertIn("does not exist", text)

    def test_no_match_is_empty_result(self):
        with self.fake_run(0, stdout="found 0\n"):
            self.assertEqual(replacement.find_dlc_overrides(["player_two"]), {})

    def test_each_search_runs_once_per_operation(self):
        line = "x:dlc.rpf:dlc.rpf/x64/models/cdimages/streamedpeds_players.rpf/player_two/uppr_000_u.ydd\n"
        with self.fake_run(0, stdout=line) as runner:
            first = replacement.find_dlc_overrides(["player_two"])
            second = replacement.find_dlc_overrides(["player_two"])
        self.assertEqual(first, second)
        self.assertEqual(runner.call_count, 2)
        first.clear()  # a caller changing the answer does not change what the next one gets
        with self.fake_run(0, stdout=line):
            self.assertTrue(replacement.find_dlc_overrides(["player_two"]))

    def test_streamed_fragment_and_folder_preserve_case_and_restore_owner(self):
        prefix = "x:dlc.rpf:dlc.rpf/x64/models/"
        rows = ["Patch.RPF/CS_Denise.YFT", "Patch.RPF/CS_Denise/UPPR_000_U.YDD",
                "Patch.RPF/wrong/cs_denise/other.ydd", "Patch.RPF/cs_denise_02.yft",
                "wrong/cs_denise/other.ytd", "Patch.RPF/cs_denise.ydd", "pedprops.rpf/cs_denise.yft"]
        with self.fake_run(0, stdout="\n".join(prefix + row for row in rows)) as runner:
            found = replacement.find_dlc_overrides(["cs_denise"])
        self.assertEqual([call.args[0][-1] for call in runner.call_args_list], ["cs_denise/", "cs_denise.yft"])
        files = ["CS_Denise.YFT", "CS_Denise/UPPR_000_U.YDD"]
        self.assertEqual(found, {self.pack: {"x64/models/Patch.RPF": files}})
        for name in files:
            self.assertTrue(replacement.owns_file("cs_denise", name))
            self.assertFalse(replacement.owns_file("ig_denise", name))

    def test_cutscene_search_scans_dlc1_and_never_matches_numbered_variant(self):
        # Busca de cutscene também lê dlc1.rpf e nunca confunde cs_lamardavis com cs_lamardavis_02 nem ig_lamardavis.
        dlc_one = self.game / "update" / "x64" / "dlcpacks" / "pack_cutscene" / "dlc1.rpf"
        dlc_one.parent.mkdir(parents=True)
        dlc_one.touch()
        lines = "\n".join([
            "x:dlc1.rpf:dlc1.rpf/x64/models/cdimages/patch_cutspeds.rpf/cs_lamardavis/uppr_000_u.ydd",
            "x:dlc1.rpf:dlc1.rpf/x64/models/cdimages/patch_cutspeds.rpf/cs_lamardavis_02/uppr_000_u.ydd",
            "x:dlc1.rpf:dlc1.rpf/x64/models/cdimages/patch_ig.rpf/ig_lamardavis/uppr_000_u.ydd",
        ]) + "\n"
        with self.fake_run(0, stdout=lines):
            found = replacement.find_dlc_overrides(["cs_lamardavis"])
        self.assertEqual(found, {dlc_one: {"x64/models/cdimages/patch_cutspeds.rpf": ["cs_lamardavis/uppr_000_u.ydd"]}})

    def test_flat_componentped_search_finds_exact_files_only(self):
        # Ped de peça única (ig_tanisha) acha só .ydd/.ytd/.yft com nome exato, ignorando .ymt, _02 e pedprops _p.
        lines = "\n".join([
            "x:dlc.rpf:dlc.rpf/x64/models/cdimages/mppatches.rpf/ig_tanisha.ydd",
            "x:dlc.rpf:dlc.rpf/x64/models/cdimages/mppatches.rpf/ig_tanisha.yft",
            "x:dlc.rpf:dlc.rpf/x64/models/cdimages/mppatches.rpf/ig_tanisha.ytd",
            "x:dlc.rpf:dlc.rpf/x64/models/cdimages/mppatches.rpf/ig_tanisha.ymt",
            "x:dlc.rpf:dlc.rpf/x64/models/cdimages/mppatches.rpf/ig_tanisha_02.ydd",
            "x:dlc.rpf:dlc.rpf/x64/models/cdimages/pedprops.rpf/ig_tanisha_p.ydd",
        ]) + "\n"
        with self.fake_run(0, stdout=lines):
            found = replacement.find_dlc_overrides(["ig_tanisha"])
        self.assertEqual(found, {
            self.pack: {"x64/models/cdimages/mppatches.rpf": ["ig_tanisha.ydd", "ig_tanisha.yft", "ig_tanisha.ytd"]}
        })


if __name__ == "__main__":
    unittest.main()
