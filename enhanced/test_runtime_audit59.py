"""Review of the audit 58 fixes: a process that dies between two steps, the lock, the stamp of the default build. No game, no RAGE, no Blender."""

import contextlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from enhanced import clean_runtime
from enhanced import plugin_manifest
from enhanced import replace_avatar as replacement
from enhanced import runtime_sync as sync
from enhanced import test_runtime_sync as sync_test
from enhanced.test_runtime_plan import PlanFixture
from enhanced.test_runtime_recovery import InstallFixture, RecoveryFixture, write_fake_archive


class Killed(BaseException):
    """The process dies here: nothing of the builder catches it."""


def compile_again(plugin):
    """What the compiler does to the plugin: the file is written again, later than before."""
    plugin.write_bytes(plugin.read_bytes())
    stat = plugin.stat()
    os.utime(plugin, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))


class StampOfTheDefaultBuildTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.plugin = Path(folder.name) / "VToonTrace.asi"
        self.plugin.write_bytes(b"compiled")
        self.dirty = []
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(plugin_manifest, "source_trees", lambda repo=None: {"enhanced/vtoon": "tree"}))
        stack.enter_context(patch.object(plugin_manifest, "dirty_sources", lambda repo=None: list(self.dirty)))
        stack.enter_context(patch.dict(os.environ))
        for name in plugin_manifest.BUILD_VARIABLES:
            os.environ.pop(name, None)

    def test_the_variables_the_script_sets_itself_after_begin_do_not_refuse_the_stamp(self):
        plugin_manifest.begin(self.plugin)
        compile_again(self.plugin)
        os.environ["VTOON_PACKAGE"] = "the neutral package"  # build_trace.bat sets both when nobody named an avatar
        os.environ["VTOON_PED_NAME"] = "player_zero"
        self.assertEqual(plugin_manifest.stamp(self.plugin)["environment"], {})
        plugin_manifest.vouch(self.plugin, {"enhanced/vtoon": "tree"})

    def test_what_the_caller_set_before_begin_is_in_the_stamp(self):
        os.environ["VTOON_XFER_DEFS"] = "-D X=1"
        plugin_manifest.begin(self.plugin)
        compile_again(self.plugin)
        self.assertEqual(plugin_manifest.stamp(self.plugin)["environment"], {"VTOON_XFER_DEFS": "-D X=1"})

    def test_sources_that_change_during_the_build_still_refuse_the_stamp(self):
        plugin_manifest.begin(self.plugin)
        self.dirty.append(" M enhanced/vtoon/vtoon_asi.cpp")
        with self.assertRaises(SystemExit):
            plugin_manifest.stamp(self.plugin)

    def test_the_extra_test_against_the_native_shader_does_not_taint_the_plugin(self):
        self.assertNotIn("VTOON_NATIVE_DUMP", plugin_manifest.BUILD_VARIABLES)  # it only adds a test, the plugin is the same


class StalePluginTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name)
        try:
            self.git("init", "-q")
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("git is not available")
        self.write("vtoon_asi.cpp", "one")
        self.write("notes.md", "one")
        self.commit()
        self.release = self.repo / "release"
        self.release.mkdir()
        (self.release / sync.PLUGIN_MANIFEST).write_text(json.dumps({"sources": plugin_manifest.source_trees(self.repo)}))

    def git(self, *arguments):
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=test", "-c", "user.email=test@localhost", "-c", "commit.gpgsign=false", *arguments],
                       check=True, capture_output=True)

    def write(self, name, text):
        path = self.repo / "enhanced" / "vtoon" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def commit(self):
        self.git("add", "enhanced")
        self.git("commit", "-q", "-m", "x")

    def test_source_committed_after_the_plugin_is_named(self):
        self.assertEqual(plugin_manifest.stale_sources(self.release, self.repo), [])
        self.write("vtoon_asi.cpp", "two")
        self.commit()
        self.assertEqual(plugin_manifest.stale_sources(self.release, self.repo), ["enhanced/vtoon/vtoon_asi.cpp"])

    def test_file_that_does_not_enter_the_plugin_does_not_count(self):
        self.write("notes.md", "two")
        self.write("vtoon_trace_test.cpp", "a test")
        self.commit()
        self.assertEqual(plugin_manifest.stale_sources(self.release, self.repo), [])

    def test_tree_this_checkout_does_not_have_counts_as_changed(self):
        (self.release / sync.PLUGIN_MANIFEST).write_text(json.dumps({"sources": {"enhanced/vtoon": "0" * 40}}))
        self.assertEqual(plugin_manifest.stale_sources(self.release, self.repo), ["enhanced/vtoon"])


class CommittedPluginTest(unittest.TestCase):
    def test_the_committed_plugins_are_built_from_the_committed_sources(self):
        repo = Path(__file__).resolve().parents[1]
        try:
            plugin_manifest.run_git("rev-parse", "HEAD:enhanced/vtoon", repo=repo)
        except SystemExit as problem:
            self.skipTest(f"no git history here: {problem}")
        stale = plugin_manifest.stale_sources(repo / "enhanced" / "runtime", repo)
        self.assertEqual(stale, [], "the plugins of enhanced/runtime are older than their sources: run enhanced\\vtoon\\build_trace.bat, "
                                    "enhanced\\asi\\build_physbones.bat and enhanced\\runtime\\update_plugins.bat, and commit the result")


class LockTest(PlanFixture):
    def test_lock_file_that_is_still_empty_belongs_to_whoever_holds_item(self):
        with replacement.operation():
            lock = replacement.MODS / replacement.LOCK_NAME
            with patch.object(replacement, "read_holder", lambda path: {"pid": "?", "since": "?"}):
                self.assertIn("Another operation", self.refused(replacement.take_lock))
            self.assertTrue(lock.exists())

    def test_leftover_file_of_dead_process_never_blocks_even_if_its_number_is_in_use_again(self):
        self.mods.mkdir(parents=True, exist_ok=True)
        (self.mods / replacement.LOCK_NAME).write_text(json.dumps({"pid": os.getppid(), "since": "yesterday"}))  # a live process that is not ours
        with replacement.operation():
            pass

    def test_process_that_dies_frees_the_lock(self):
        code = ("import os, sys\nsys.path.insert(0, sys.argv[1])\nfrom enhanced import replace_avatar as gen9\n"
                "gen9.take_lock()\nprint('held', flush=True)\nsys.stdin.readline()\nos._exit(9)\n")
        environment = dict(os.environ, VRC2GTAV_ENHANCED_DIR=str(self.game), VRC2GTAV_ENHANCED_MODS_DIR=str(self.mods))
        child = subprocess.Popen([sys.executable, "-X", "utf8", "-B", "-c", code, str(Path(__file__).resolve().parents[1])],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=environment)
        try:
            self.assertEqual(child.stdout.readline().strip(), "held")
            self.assertIn(str(child.pid), self.refused(replacement.take_lock))
            child.communicate("\n", timeout=30)
        finally:
            child.kill()
            child.wait()
            child.stdout.close()
        with replacement.operation():
            pass

    def test_build_waits_for_the_other_operation_instead_of_losing_its_work(self):
        first = replacement.take_lock()
        naps = []

        def nap(seconds):
            naps.append(seconds)
            replacement.release_lock(first)

        with patch.object(replacement.time, "sleep", nap), contextlib.redirect_stdout(self.output):
            replacement.release_lock(replacement.take_lock(wait=60))
        self.assertEqual(len(naps), 1)

    def test_what_killed_operation_left_in_the_mods_folder_is_removed(self):
        pack = self.mods / "update" / "x64" / "dlcpacks" / "pack_a"
        ours = [self.mods / (replacement.TEMPORARY_PREFIX + "abc"), pack / (replacement.TEMPORARY_PREFIX + "def")]
        for folder in ours:
            folder.mkdir(parents=True)
            (folder / "x64v.rpf").write_bytes(b"x")
            (folder / replacement.runtime_sync.OWNER_MARK).write_text("1")
        (self.mods / "tmp_of_the_user").mkdir()
        lookalike = self.mods / (replacement.TEMPORARY_PREFIX + "of_the_user")  # the prefix is ours, the mark is not: it is the user's
        lookalike.mkdir()
        with replacement.operation():
            self.assertFalse(any(folder.exists() for folder in ours))
        self.assertTrue((self.mods / "tmp_of_the_user").is_dir())
        self.assertTrue(lookalike.is_dir())

    def test_the_backups_do_not_move_into_the_work_folder_during_the_operation(self):
        import vrc2gtav_paths
        self.patches.close()  # the fixture stands in for backups_base
        with patch.multiple(replacement, MODS=self.mods, WORK=self.root / "work"), patch.object(vrc2gtav_paths, "get_backups_dir", side_effect=OSError("no config")):
            outside = replacement.backups_base()
            with replacement.operation():
                self.assertEqual(replacement.backups_base(), outside)


class InstallKilledTest(InstallFixture):
    def test_new_avatar_whose_archive_was_written_and_the_process_died_is_known_to_the_restore(self):
        def install_and_die(target, staged):
            target.write_bytes(b"NEW ARCHIVE")
            raise Killed()

        with patch.object(replacement, "install_staged", install_and_die), self.assertRaises(Killed):
            replacement.replace(["ig_denise"], packages=self.export("ig_denise"))
        self.assertEqual(replacement.registry(), {"ig_denise": None})  # there, and nothing is claimed about which version it is
        self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), 0)  # and the build can be repeated
        self.assertEqual(replacement.registry(), {"ig_denise": "v2:one"})

    def test_data_published_after_cleanup_and_not_confirmed_are_still_owned(self):
        self.make_package("ig_denise")
        self.install("ig_denise")
        replacement.remember(["ig_denise"], runtime_ids={"ig_denise": 0})  # what clean_runtime leaves
        with patch.object(replacement, "confirm_runtime", side_effect=Killed()), self.assertRaises(Killed):
            replacement.replace(["ig_denise"], packages=self.export("ig_denise"))
        self.assertEqual(self.bank_ids(), {self.char_ids["ig_denise"]})
        replacement.remember(["ig_denise"], leaving=True)
        self.assertEqual(replacement.runtime_after_restore(["ig_denise"]), 0)
        self.assertFalse((self.game / "VToonTrace_profiles.bin").exists())

    def test_build_whose_packages_are_ready_waits_for_the_operation_that_is_running(self):
        first = replacement.take_lock()
        with patch.object(replacement.time, "sleep", lambda seconds: replacement.release_lock(first)):
            self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), 0)

    def test_restore_that_dies_before_the_confirmation_leaves_owner_for_the_bank_of_who_stays(self):
        self.make_package("ig_denise")
        self.install("ig_denise", "player_zero")
        replacement.remember(["ig_denise"], runtime_ids={"ig_denise": 0})
        replacement.remember(["player_zero"], leaving=True)
        with patch.object(replacement, "confirm_runtime", side_effect=Killed()), self.assertRaises(Killed):
            replacement.runtime_after_restore(["player_zero"])
        self.assertEqual(self.bank_ids(), {self.char_ids["ig_denise"]})
        self.assertEqual(replacement.known_runtime_ids()["ig_denise"], {self.char_ids["ig_denise"]})

    def test_build_does_not_drop_the_data_of_pending_avatar_whose_archive_was_put_back(self):
        self.make_package("player_zero")
        self.install("player_zero")
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [self.char_ids["player_zero"]])
        replacement.remember(["player_zero"], leaving=True)
        (self.mods / "x64v.rpf").write_bytes(b"A MODIFIED ARCHIVE THE USER COPIED BACK")
        self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), 0)
        self.assertEqual(self.bank_ids(), {self.char_ids["player_zero"], self.char_ids["ig_denise"]})
        self.assertIn("player_zero", replacement.registry())

    def test_build_of_another_avatar_of_the_same_archive_does_not_undo_the_pending_mark(self):
        self.make_package("player_zero")
        self.install("player_zero")
        replacement.remember(["player_zero"], leaving=True)
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [self.char_ids["player_zero"]])
        with patch.object(replacement, "publish_runtime", side_effect=Killed()), self.assertRaises(Killed):
            replacement.replace(["player_one"], packages=self.export("player_one"))
        self.assertIn("player_zero", replacement.leaving_peds())


class RestoreOrderTest(RecoveryFixture):
    def setUp(self):
        super().setUp()
        enter = self.patches.enter_context
        self.extracted = []
        enter(patch.object(replacement, "game_is_running", return_value=False))
        enter(patch.object(replacement, "rage", lambda *args: self.extracted.append(args[-1])))
        enter(patch.object(replacement, "build_rpf7_open_streaming", write_fake_archive))
        enter(patch.object(replacement, "check_room_for_batch", lambda *args, **kwargs: None))
        enter(patch.object(replacement.shutil, "copytree", lambda *args, **kwargs: None))
        enter(contextlib.redirect_stdout(self.output))
        self.original_dlc = self.game / "update" / "x64" / "dlcpacks" / "mpPatchesNG" / "dlc.rpf"
        self.dlc = self.mods / "update" / "x64" / "dlcpacks" / "mpPatchesNG" / "dlc.rpf"
        for path in (self.original_dlc, self.dlc, self.game / "x64v.rpf", self.game / "x64e.rpf"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"MODDED" if path == self.dlc else b"O")

    def test_restore_that_stops_at_the_dlc_is_completed_by_the_next_one(self):
        self.install("player_two")
        original = replacement.install_staged

        def installing(target, staged):
            if target.name == "dlc.rpf":
                raise PermissionError("the pack is locked")
            original(target, staged)

        with patch.object(replacement, "find_dlc_overrides", lambda peds: {self.original_dlc: {"n.rpf": ["player_two/x.ydd"]}} if "player_two" in peds else {}):
            with patch.object(replacement, "install_staged", installing), self.assertRaises(PermissionError):
                replacement.restore_peds(True, "", False)
            self.assertEqual(replacement.restore_peds(True, "", False), 0)
        self.assertEqual(self.dlc.read_bytes(), b"RESTORED ARCHIVE")
        self.assertEqual(replacement.registry(), {})

    def test_the_extraction_of_one_archive_is_gone_before_the_next_one_starts(self):
        self.install("ig_denise", "player_two")
        together = []

        def extracting(*args):
            if args[0] == "extract" and Path(args[2]).name == "outer":
                Path(args[2]).mkdir(parents=True)
                together.append(len([path for path in self.mods.rglob("outer") if path.is_dir()]))

        with patch.object(replacement, "find_dlc_overrides", lambda peds: {}), patch.object(replacement, "rage", extracting):
            replacement.restore_peds(True, "", False)
        self.assertEqual(together, [1, 1])  # the room is counted for one extraction (`one_by_one`)

    def test_registry_that_cannot_get_written_after_the_removal_is_said_and_not_called_untouched_data(self):
        self.install("player_two")
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [self.char_ids["player_two"]])
        replacement.remember(["player_two"], leaving=True)
        with patch.object(replacement, "confirm_runtime", side_effect=PermissionError("the registry is locked")):
            self.assertEqual(replacement.runtime_after_restore(["player_two"]), 1)
        self.assertIn("registry could not be written", self.output.getvalue())
        self.assertNotIn("left as they are", self.output.getvalue())
        self.assertEqual(replacement.runtime_after_restore(["player_two"]), 0)  # the next one finishes
        self.assertEqual(replacement.registry(), {})


class BackupSetTest(PlanFixture):
    def make(self, *names):
        for name in names:
            (self.mods / name).write_bytes(name.encode())
        return [self.mods / name for name in names]

    def sets(self):
        base = replacement.backups_dir()
        return sorted(path.name for path in base.iterdir()) if base.is_dir() else []

    def test_backup_that_fails_halfway_leaves_no_partial_set_and_prunes_nothing(self):
        first, second = self.make("x64e.rpf", "x64v.rpf")
        helper = replacement.deploy_safety_helper
        real = replacement.copy_with_progress
        with patch.dict(os.environ, {"VRC2GTAV_BACKUP_KEEP": "1"}), contextlib.redirect_stdout(self.output):
            replacement.save_backups([first, second])
            helper.reset_session_for_tests()
            before = self.sets()
            self.assertEqual(len(before), 1)
            first.write_bytes(b"changed one")
            second.write_bytes(b"changed two")

            def copy(source, target, label):
                if Path(source).name == "x64v.rpf":
                    raise OSError("the disk is full")
                real(source, target, label)

            with patch.object(replacement, "copy_with_progress", copy), self.assertRaises(OSError):
                replacement.save_backups([first, second])
            self.assertEqual(self.sets(), before)
            self.assertEqual(helper._session_backed_up, set())  # a second try in the same run copies both again
            replacement.save_backups([first, second])
            # complete now, so the retention runs: the newest set plus the user's first copy of each file (the set made before)
            self.assertEqual(len(self.sets()), 2)
            self.assertIn(before[0], self.sets())
            self.assertNotEqual(self.sets(), before)
            helper.reset_session_for_tests()
            first.write_bytes(b"changed again one")
            second.write_bytes(b"changed again two")
            replacement.save_backups([first, second])
            self.assertEqual(len(self.sets()), 2)  # the middle set is the one pruned: the first copy never is
            self.assertIn(before[0], self.sets())
            self.assertEqual(os.environ["VRC2GTAV_BACKUP_KEEP"], "1")

    def test_failed_backup_does_not_push_older_set_out(self):
        first, second = self.make("x64e.rpf", "x64v.rpf")
        real = replacement.copy_with_progress

        def copy(source, target, label):
            if Path(source).name == "x64v.rpf":
                raise OSError("the disk is full")
            real(source, target, label)

        with patch.dict(os.environ, {"VRC2GTAV_BACKUP_KEEP": "2"}), contextlib.redirect_stdout(self.output):
            # three sets are kept (the two newest and the user's first copy): the fourth is the one that would push the second out, and
            # it is the one whose second file fails
            for text in (b"version one", b"the second version", b"the third version"):
                first.write_bytes(text)
                replacement.save_backups([first])
                replacement.deploy_safety_helper.reset_session_for_tests()
            before = self.sets()
            self.assertEqual(len(before), 3)
            first.write_bytes(b"and yet another version")
            with patch.object(replacement, "copy_with_progress", copy), self.assertRaises(OSError):
                replacement.save_backups([first, second])
        self.assertEqual(self.sets(), before)

    def test_run_time_backup_that_fails_takes_the_set_of_the_archives_with_item(self):
        archives = self.make("x64e.rpf")
        (self.game / "VToonTrace.txt").write_text("x")
        real = replacement.copy_with_progress

        def copy(source, target, label):
            if Path(source).name == "VToonTrace.txt":
                raise OSError("the disk is full")
            real(source, target, label)

        with patch.object(replacement, "copy_with_progress", copy), contextlib.redirect_stdout(self.output), self.assertRaises(OSError):
            replacement.save_backups(archives, [self.game / "VToonTrace.txt"])
        self.assertEqual(self.sets(), [])


class CleanOrderTest(PlanFixture):
    def setUp(self):
        super().setUp()
        self.patches.enter_context(patch.object(replacement, "game_is_running", return_value=False))

    def run_tool(self, *arguments):
        with contextlib.redirect_stdout(self.output):
            code = clean_runtime.main(["--lang", "en", *arguments])
        return code, self.output.getvalue()

    def test_removal_killed_before_its_end_is_not_called_nothing_to_clean(self):
        self.install("ig_denise")
        (self.game / "VToonTrace_profiles.bin.old").write_bytes(b"THE WAY BACK")
        code, text = self.run_tool("--apply")
        self.assertEqual(code, 1)
        self.assertIn("VToonTrace_profiles.bin.old", text)
        self.assertEqual(replacement.registry_entries()["ig_denise"]["runtime_id"], self.char_ids["ig_denise"])

    def test_the_registry_that_is_written_back_is_the_one_read_under_the_lock(self):
        self.install("ig_denise")
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [self.char_ids["ig_denise"]])
        original = replacement.take_lock

        def locking(*args, **kwargs):
            lock = original(*args, **kwargs)
            replacement.remember(["player_zero"], ids={"player_zero": 9}, leaving=False)  # another operation finished just before
            return lock

        with patch.object(replacement, "take_lock", locking):
            self.assertEqual(self.run_tool("--apply")[0], 0)
        self.assertEqual(sorted(replacement.registry()), ["ig_denise", "player_zero"])


class ViewSectionTest(unittest.TestCase):
    TEXT = "[ig_denise] ; my note\nview = 1, 2, 3\n[player_zero]\nview = 4, 5, 6\n"

    def test_view_section_with_comment_after_the_bracket_is_section_as_windows_reads_item(self):
        self.assertEqual([ped for ped, _part in sync.split_view(self.TEXT)], ["ig_denise", "player_zero"])
        self.assertNotIn("1, 2, 3", sync.strip_view(self.TEXT, {"ig_denise"}))
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "GTAVView.ini").write_text(self.TEXT)
            self.assertEqual(sync.installed_runtime(folder)["models"], {"ig_denise", "player_zero"})


class OwnBankWarningTest(PlanFixture):
    def test_avatar_registered_without_id_is_not_told_that_item_replaces_stranger(self):
        self.make_package("ig_denise")
        (self.mods / "x64e.rpf").write_bytes(b"A")
        (self.mods / replacement.REGISTRY_NAME).write_text('["ig_denise"]')
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [self.ids_of([("ig_denise", None)])["ig_denise"]])
        with contextlib.redirect_stdout(self.output):
            replacement.precheck_runtime(self.packages("ig_denise"), ["ig_denise"], "final")
        self.assertNotIn("takes it over", self.output.getvalue())


if __name__ == "__main__":
    unittest.main()
