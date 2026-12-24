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
import deploy_safety_helper as helper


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
        self.patches = contextlib.ExitStack()
        self.addCleanup(self.patches.close)
        self.patches.enter_context(patch.multiple(replacement, ENHANCED=self.game, MODS=self.mods, WORK=self.root / "work",
                                                  PLUGIN_DIR=self.plugins))
        self.patches.enter_context(patch.dict(os.environ, {"VRC2GTAV_NO_BACKUP": "", "VRC2GTAV_ENHANCED_RUNTIME_DIR": ""}))
        self.patches.enter_context(patch.object(sync, "package_fingerprint", lambda folder: self.fingerprints[Path(folder).name]))
        self.patches.enter_context(patch.object(replacement, "backups_base", lambda: self.root / "backups"))
        self.patches.enter_context(patch.object(replacement, "project_npcs_dir", lambda: self.npcs))
        helper.reset_session_for_tests()
        self.addCleanup(helper.reset_session_for_tests)
        self.output = StringIO()

    def make_package(self, ped, usable=True, fingerprint="one"):
        folder = self.npcs / ped
        (folder / "3_textures_gtav").mkdir(parents=True)
        (folder / "5_rpf_package").mkdir()
        if usable:
            (folder / "3_textures_gtav" / "atlas_manifest.json").write_text("{}")
            (folder / "5_rpf_package" / "VToonTrace.txt").write_text("1\nvtoon-forward\n1 72 1\n")
        self.fingerprints[ped] = fingerprint
        return folder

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


class PlanTest(PlanFixture):
    def test_every_registered_avatar_with_its_installed_package_is_in_the_plan(self):
        for ped in ("player_zero", "ig_denise", "player_one"):
            self.make_package(ped, fingerprint=f"print-{ped}")
        replacement.remember(["player_zero", "player_one"], fingerprints={"player_zero": "print-player_zero", "player_one": "print-player_one"})
        entries, problems = replacement.runtime_plan(self.npcs, {"ig_denise"})
        self.assertEqual([ped for ped, _folder in entries], ["player_zero", "player_one", "ig_denise"])
        self.assertFalse(any(problems.values()))

    def test_registered_avatar_without_package_is_problem(self):
        self.make_package("player_zero")
        replacement.remember(["player_zero", "ig_amandatownley"])
        _entries, problems = replacement.runtime_plan(self.npcs, {"player_zero"})
        self.assertEqual(problems["missing"], ["ig_amandatownley"])

    def test_package_rebuilt_after_installation_is_problem(self):
        self.make_package("player_one", fingerprint="rebuilt without deploy")
        self.make_package("ig_denise")
        replacement.remember(["player_one"], fingerprints={"player_one": "what was installed"})
        entries, problems = replacement.runtime_plan(self.npcs, {"ig_denise"})
        self.assertEqual(problems["changed"], ["player_one"])
        self.assertEqual([ped for ped, _folder in entries], ["ig_denise"])

    def test_the_avatar_of_the_batch_may_differ_from_what_was_installed(self):
        self.make_package("player_one", fingerprint="the new build")
        replacement.remember(["player_one"], fingerprints={"player_one": "the old build"})
        entries, problems = replacement.runtime_plan(self.npcs, {"player_one"})
        self.assertFalse(any(problems.values()))
        self.assertEqual(len(entries), 1)

    def test_registered_ped_from_before_fingerprints_is_accepted(self):
        self.make_package("player_zero", fingerprint="anything")
        replacement.remember(["player_zero"])
        _entries, problems = replacement.runtime_plan(self.npcs, set())
        self.assertFalse(any(problems.values()))

    def test_batch_avatar_without_draw_filter_is_unusable(self):
        self.make_package("ig_denise", usable=False)
        _entries, problems = replacement.runtime_plan(self.npcs, {"ig_denise"})
        self.assertEqual(problems["unusable"], ["ig_denise"])

    def test_before_the_build_the_packages_of_the_batch_do_not_exist_yet(self):
        _entries, problems = replacement.runtime_plan(self.npcs, {"ig_denise"}, building=True)
        self.assertFalse(any(problems.values()))


class PrecheckTest(PlanFixture):
    def test_missing_package_stops_the_build_and_names_the_avatar(self):
        self.make_package("player_zero")
        replacement.remember(["player_zero", "ig_denise"])
        text = self.refused(replacement.precheck_runtime, self.packages("player_zero"), ["player_zero"])
        self.assertIn("ig_denise", text)
        self.assertIn("player_zero", self.packages("player_zero"))

    def test_the_installed_data_of_other_avatars_stops_build_of_one(self):
        self.make_package("player_zero")
        (self.game / "GTAVPhysBones.ini").write_text("[General]\ntarget_ped_model = player_zero,ig_denise\n[Chain_0]\nmodel = ig_denise\n")
        text = self.refused(replacement.precheck_runtime, None, ["player_zero"], True)
        self.assertIn("ig_denise", text)

    def test_the_limits_of_the_data_files_stop_the_build(self):
        peds = [f"ig_ped{index}" for index in range(sync.MAX_AVATARS + 1)]
        self.refused(replacement.precheck_runtime, None, peds, True)

    def test_clean_state_passes_and_validates_the_entries(self):
        self.make_package("player_zero")
        with patch.object(sync, "validate") as validate:
            entries = replacement.precheck_runtime(self.packages("player_zero"), ["player_zero"])
        self.assertEqual([ped for ped, _folder in entries], ["player_zero"])
        validate.assert_called_once()

    def test_refusal_of_the_validation_is_message_not_traceback(self):
        self.make_package("player_zero")
        with patch.object(sync, "validate", side_effect=sync.RuntimeRefused("runtime_invalid", reason="too many counts")):
            text = self.refused(replacement.precheck_runtime, self.packages("player_zero"), ["player_zero"])
        self.assertIn("too many counts", text)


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


class RequestedPedsTest(unittest.TestCase):
    def test_slots_file_and_target_ped_list(self):
        with tempfile.TemporaryDirectory() as folder:
            slots = Path(folder) / "slots.json"
            slots.write_text(json.dumps({"slots": [{"target_ped": "player_zero"}, {"target_ped": "ig_denise"}]}))
            self.assertEqual(replacement.requested_peds(["--slots-json", str(slots), "--lang", "pt"]), ["player_zero", "ig_denise"])
        self.assertEqual(replacement.requested_peds(["--target-ped", "player_one, ig_denise"]), ["player_one", "ig_denise"])
        payload = json.dumps({"slots": [{"target_ped": "ig_chef"}]})
        self.assertEqual(replacement.requested_peds(["--slots-json", payload]), ["ig_chef"])

    def test_commands_that_install_nothing_have_no_peds(self):
        for arguments in (["--target-ped", "player_zero", "--no-deploy"], ["--target-ped", "player_zero", "--atlas-only"],
                          ["--restore-all"], ["--restore-peds", "player_zero"], ["--source", "scene.unity"]):
            self.assertIsNone(replacement.requested_peds(arguments), arguments)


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
            replacement.early_preflight(["--target-ped", "player_zero"])
        self.assertEqual(len(told), 2)
        self.assertTrue(0.0 < told[0] < told[1] < 1.0)  # in the first percent of the builder's own bar

    def test_the_early_check_runs_the_game_the_archives_the_data_and_the_room_in_that_order(self):
        order = []
        with patch.object(replacement, "check_game_closed", lambda: order.append("game")), \
                patch.object(replacement, "check_runtime_root", lambda: order.append("root")), \
                patch.object(replacement, "check_registered_archives", lambda groups, peds: order.append("archives")), \
                patch.object(replacement, "precheck_runtime", lambda *args, **kwargs: order.append("data")), \
                patch.object(replacement, "find_dlc_overrides", lambda peds: order.append("dlc") or {}), \
                patch.object(replacement, "check_room_for_batch", lambda *args: order.append("room")):
            replacement.early_preflight(["--target-ped", "player_zero"])
            self.assertEqual(order, ["game", "root", "archives", "data", "dlc", "room"])
            order.clear()
            replacement.early_preflight(["--restore-all"])
            replacement.early_preflight(["--target-ped", "player_zero", "--no-deploy"])
            self.assertEqual(order, [])  # a command that installs nothing is not checked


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

    def test_without_backup_the_room_for_the_work_is_still_checked(self):
        archive = self.make_archive("x64e.rpf", 5000)
        with patch.dict(os.environ, {"VRC2GTAV_NO_BACKUP": "1"}), patch.object(replacement, "disk_free", return_value=replacement.GIB // 2):
            self.refused(replacement.check_room_for_batch, [archive], [], replacement.WORK, [])

    def test_with_backup_the_helper_counts_archives_and_runtime_files_on_their_own_roots(self):
        archive = self.make_archive("x64e.rpf")
        runtime = self.game / "VToonTrace_panels.bin"
        runtime.write_bytes(b"R" * 100)
        with patch.object(helper, "assert_backup_space") as counted:
            replacement.check_room_for_batch([archive], [], replacement.WORK, [runtime])
        roots = [call.args[1] for call in counted.call_args_list]
        self.assertEqual(roots, [replacement.backups_dir(), replacement.runtime_backups_dir()])

    def test_restore_looks_at_the_disk_of_the_mods_folder(self):
        archive = self.make_archive("x64e.rpf")
        with patch.object(helper, "assert_backup_space") as counted:
            replacement.protect_batch([archive], staging=replacement.MODS)
        self.assertEqual(counted.call_args.args[3], replacement.MODS)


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
        self.assertEqual(len(list(replacement.backups_dir().glob("deploy_*"))), 2)  # the retention of the archives is the number asked for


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

    def test_one_search_per_operation(self):
        line = "x:dlc.rpf:dlc.rpf/x64/models/cdimages/streamedpeds_players.rpf/player_two/uppr_000_u.ydd\n"
        with self.fake_run(0, stdout=line) as runner:
            first = replacement.find_dlc_overrides(["player_two"])
            second = replacement.find_dlc_overrides(["player_two"])
        self.assertEqual(first, second)
        self.assertEqual(runner.call_count, 1)
        first.clear()  # a caller changing the answer does not change what the next one gets
        with self.fake_run(0, stdout=line):
            self.assertTrue(replacement.find_dlc_overrides(["player_two"]))


class SyncHookTest(PlanFixture):
    def test_the_direct_script_says_the_runtime_stays_untouched(self):
        with contextlib.redirect_stdout(self.output):
            replacement.sync_runtime_files(None, ["player_two"])
        self.assertIn("enhanced", self.output.getvalue().lower())

    def test_the_bar_moves_through_the_last_part_while_the_data_is_built(self):
        self.make_package("player_zero", fingerprint="one")
        replacement.remember(["player_zero"], fingerprints={"player_zero": "one"})
        told = []

        def fake_sync(root, entries, plugins, generate, replace, progress):
            progress(0.0, "generate")
            progress(0.8, "publish")
            return {"changed": [], "missing_plugins": []}

        with patch.object(sync, "sync_runtime", fake_sync), contextlib.redirect_stdout(StringIO()):
            replacement.sync_runtime_files(self.packages("player_zero"), ["player_zero"], lambda percent, text: told.append((percent, text)))
        self.assertEqual(len(told), 2)
        self.assertTrue(99.0 <= told[0][0] < told[1][0] <= 100.0)
        self.assertNotEqual(told[0][1], told[1][1])

    def test_every_registered_avatar_is_handed_over_protagonists_first(self):
        for ped in ("ig_denise", "player_two", "player_zero"):
            self.make_package(ped, fingerprint=ped)
        replacement.remember(["ig_denise", "player_two", "player_zero"], fingerprints={ped: ped for ped in ("ig_denise", "player_two", "player_zero")})
        with patch.object(sync, "sync_runtime", return_value={"changed": ["x"], "missing_plugins": []}) as full, \
                contextlib.redirect_stdout(StringIO()):
            replacement.sync_runtime_files(self.packages("player_zero"), ["player_zero"])
        root, entries, _plugins = full.call_args.args
        self.assertEqual(root, self.game)
        self.assertEqual([ped for ped, _folder in entries], ["player_zero", "player_two", "ig_denise"])

    def test_failure_after_the_archives_is_message_and_not_traceback(self):
        self.make_package("player_zero")
        replacement.remember(["player_zero"], fingerprints={"player_zero": "one"})
        with patch.object(sync, "sync_runtime", side_effect=sync.RuntimeRefused("runtime_invalid", reason="no mode line")):
            text = self.refused(replacement.sync_runtime_files, self.packages("player_zero"), ["player_zero"])
        self.assertIn("no mode line", text)
        with patch.object(sync, "sync_runtime", side_effect=PermissionError("the plugin is open")):
            replacement.remember(["player_zero"], fingerprints={"player_zero": "one"})
            text = self.refused(replacement.sync_runtime_files, self.packages("player_zero"), ["player_zero"])
        self.assertIn("the plugin is open", text)

    def test_missing_plugin_names_the_script_that_builds_the_plugin(self):
        self.make_package("player_zero")
        replacement.remember(["player_zero"], fingerprints={"player_zero": "one"})
        result = {"changed": [], "missing_plugins": ["GTAVPhysBones.asi"]}
        with patch.object(sync, "sync_runtime", return_value=result), contextlib.redirect_stdout(self.output):
            replacement.sync_runtime_files(self.packages("player_zero"), ["player_zero"])
        self.assertIn("build_physbones.bat", self.output.getvalue())


class RestoreRuntimeTest(PlanFixture):
    def setUp(self):
        super().setUp()
        for name in (*sync.DATA_FILES.values(), "VToonTrace.txt", "VToonTrace.ini", "GTAVPhysBones.ini", *sync.PLUGINS):
            (self.game / name).write_bytes(b"X")

    def test_no_avatar_left_removes_the_data_and_keeps_the_ini_and_the_plugins(self):
        with contextlib.redirect_stdout(StringIO()):
            replacement.runtime_after_restore(["player_zero"])
        self.assertFalse((self.game / "VToonTrace_panels.bin").exists())
        self.assertTrue((self.game / "VToonTrace.ini").is_file())
        self.assertTrue((self.game / "VToonTrace.asi").is_file())

    def test_avatars_left_with_their_packages_make_the_data_again(self):
        self.make_package("player_one", fingerprint="one")
        replacement.remember(["player_one"], fingerprints={"player_one": "one"})
        with patch.object(replacement, "project_npcs_dir", return_value=self.npcs), \
                patch.object(sync, "sync_runtime", return_value={"changed": ["VToonTrace_panels.bin"], "missing_plugins": []}) as full, \
                contextlib.redirect_stdout(StringIO()):
            replacement.runtime_after_restore(["player_zero"])
        full.assert_called_once()
        self.assertEqual(full.call_args.kwargs["dropping"], {"player_zero"})  # the restored avatar may leave the data

    def test_avatars_left_without_their_packages_at_least_lose_the_chains_of_the_restored_ped(self):
        replacement.remember(["player_one"])
        (self.game / "GTAVPhysBones.ini").write_text(sync.merge_physbones([
            "[General]\ntarget_ped_model = player_zero\n[Chain_0]\nmodel = player_zero\n",
            "[General]\ntarget_ped_model = player_one\n[Chain_0]\nmodel = player_one\n"]), "utf-8")
        with patch.object(replacement, "project_npcs_dir", return_value=self.npcs), contextlib.redirect_stdout(self.output):
            replacement.runtime_after_restore(["player_zero"])
        text = (self.game / "GTAVPhysBones.ini").read_text("utf-8")
        self.assertNotIn("model = player_zero", text)
        self.assertIn("model = player_one", text)
        self.assertTrue((self.game / "VToonTrace_panels.bin").is_file())  # the data files stay: they cannot be rebuilt here


if __name__ == "__main__":
    unittest.main()
