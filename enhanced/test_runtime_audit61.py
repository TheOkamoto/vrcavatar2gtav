"""Audit 61 (Opus): the states the marks of a restore, the `installing` flag and the journal of an update left each other in. Every test here is a
case the auditor reproduced with a process killed at the worst moment."""

import contextlib
import errno
import os
import re
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from enhanced import clean_runtime
from enhanced import plugin_manifest
from enhanced import replace_avatar as replacement
from enhanced import runtime_sync as sync
from enhanced import test_runtime_sync as sync_test
from enhanced import test_runtime_audit60 as audit60
from enhanced import test_runtime_death as death
from enhanced.test_runtime_interruptions import Killed, swap_then_die, write_fake_archive
from enhanced.test_runtime_recovery import InstallFixture, RecoveryFixture


class RestoreWorld(RecoveryFixture):
    """A restore with the packing standing in; the avatars are installed through the registry."""

    fake_sync = True  # the run-time sync after the restore stands in too (the death tests want the real one)

    def setUp(self):
        super().setUp()
        enter = self.patches.enter_context
        enter(patch.object(replacement, "game_is_running", return_value=False))
        enter(patch.object(replacement, "rage", lambda *args: None))
        enter(patch.object(replacement, "build_rpf7_open_streaming", write_fake_archive))
        enter(patch.object(replacement, "check_room_for_batch", lambda *args, **kwargs: None))
        enter(patch.object(replacement.shutil, "copytree", lambda *args, **kwargs: None))
        enter(patch.object(replacement, "find_dlc_overrides", lambda peds: {}))  # never the real RAGE on the files of a test: `in_the_pack` says what the search finds
        if self.fake_sync:
            enter(patch.object(replacement, "runtime_after_restore", lambda removed, report=None: 0))
        enter(contextlib.redirect_stdout(self.output))
        (self.game / "x64e.rpf").write_bytes(b"O")
        (self.game / "x64v.rpf").write_bytes(b"O")
        self.dlc = self.mods / "update" / "x64" / "dlcpacks" / "mpPatchesNG" / "dlc.rpf"
        self.original_dlc = self.game / "update" / "x64" / "dlcpacks" / "mpPatchesNG" / "dlc.rpf"
        self.dlc.parent.mkdir(parents=True)
        self.dlc.write_bytes(b"MODDED DLC")
        self.original_dlc.parent.mkdir(parents=True)
        self.original_dlc.write_bytes(b"ORIGINAL DLC")

    def in_the_pack(self, *owners):
        """`find_dlc_overrides` as the RAGE would answer: the pack holds files of these avatars (the ones asked for, when none is named)."""
        def search(peds):
            files = [f"{ped}/x.ydd" for ped in (owners or peds) if ped in peds]
            return {self.original_dlc: {"models/cdimages/streamedpeds_players.rpf": files}} if files else {}
        return patch.object(replacement, "find_dlc_overrides", search)

    def restored(self):
        return replacement.restored(replacement.registry_entries())


class PackMarksTest(RestoreWorld):
    def test_restoring_one_avatar_does_not_bring_back_another_that_was_restored_in_the_same_pack(self):
        """Opus 61 (1): the pack was swapped again and the avatar restored before it counted as installed, with its bank back in the data."""
        self.install("player_zero", "player_two")
        with self.in_the_pack("player_zero"):
            self.assertEqual(replacement.restore_peds(False, "player_zero", False), 0)
        self.assertEqual(self.restored(), {"player_zero"})
        with self.in_the_pack("player_two"):
            self.assertEqual(replacement.restore_peds(False, "player_two", False), 0)
        self.assertEqual(self.restored(), {"player_zero", "player_two"})
        self.assertEqual(set(replacement.installed_registry()), set())

    def test_each_avatar_is_marked_with_the_packs_where_the_avatar_is_and_no_other(self):
        """Opus 61 (1): every avatar of the restore got the mark of every pack."""
        self.install("ig_denise", "player_two")
        with self.in_the_pack("player_two"):
            replacement.restore_peds(False, "player_two,ig_denise", False)
        entries = replacement.registry_entries()
        self.assertEqual(list(entries["player_two"]["restored_packs"]), ["update/x64/dlcpacks/mpPatchesNG/dlc.rpf"])
        self.assertEqual(entries["ig_denise"]["restored_packs"], {})

    def test_pack_deleted_by_hand_after_the_restore_does_not_make_the_avatar_installed(self):
        """Opus 61 (6): the archive that is gone counts as restored; the pack that is gone did not."""
        self.install("player_two")
        with self.in_the_pack():
            replacement.restore_peds(False, "player_two", False)
        self.assertEqual(self.restored(), {"player_two"})
        self.dlc.unlink()
        self.assertEqual(self.restored(), {"player_two"})

    def test_mark_made_before_the_file_index_was_part_of_the_identity_still_counts(self):
        """Opus 61 (12): `size:time` was the identity until audit 60; a restore left half way by that version was read as "installed"."""
        self.install("player_two")
        stat = (self.mods / "x64v.rpf").stat()
        replacement.remember(["player_two"], leaving=True, restored_with=f"{stat.st_size}:{stat.st_mtime_ns}")
        self.assertEqual(self.restored(), {"player_two"})
        replacement.remember(["player_two"], leaving=True, restored_with=f"{stat.st_size + 1}:{stat.st_mtime_ns}")
        self.assertEqual(self.restored(), set())

    def test_the_marks_of_the_restore_that_fail_to_write_leave_the_registry_unchanged(self):
        """Opus 61 (17): the second note was outside the `try`: the avatar stayed unfinished and nothing had been swapped."""
        self.install("player_two")
        before, archive = replacement.registry_entries(), (self.mods / "x64v.rpf").read_bytes()
        real = replacement.remember

        def failing(peds, **keywords):
            if keywords.get("restored_packs"):
                raise OSError(errno.EIO, "the registry cannot be written")
            return real(peds, **keywords)

        with self.in_the_pack(), patch.object(replacement, "remember", failing), self.assertRaises(OSError):
            replacement.restore_peds(False, "player_two", False)
        self.assertEqual(replacement.registry_entries(), before)
        self.assertEqual((self.mods / "x64v.rpf").read_bytes(), archive)  # nothing was swapped


class PackMarksAreForgottenTest(RestoreWorld):
    """The marks of the packs belong to a restore: whoever brings the avatar back (a build, the data made for it, the cleanup tool) forgets them."""

    def restored_in_the_pack(self):
        self.install("player_two")
        with self.in_the_pack():
            replacement.restore_peds(False, "player_two", False)
        self.assertTrue(replacement.registry_entries()["player_two"]["restored_packs"])

    def test_installing_the_avatar_again_forgets_them(self):
        self.restored_in_the_pack()
        replacement.remember(["player_two"], leaving=False)
        self.assertEqual(replacement.registry_entries()["player_two"]["restored_packs"], {})

    def test_the_data_made_for_the_avatar_forget_them(self):
        self.restored_in_the_pack()
        replacement.confirm_runtime({"player_two": self.char_ids["player_two"]}, [])
        entry = replacement.registry_entries()["player_two"]
        self.assertEqual((entry["leaving"], entry["restored_packs"]), (False, {}))

    def test_the_cleanup_tool_forgets_them_of_the_avatars_kept(self):
        self.restored_in_the_pack()
        self.dlc.write_bytes(b"A MODDED PACK, PUT BACK BY HAND")  # restored no more: the cleanup keeps the avatar
        kept = clean_runtime.reconcile_registry(replacement.registry_entries())
        self.assertEqual(kept["player_two"]["restored_packs"], {})
        self.assertFalse(kept["player_two"]["leaving"])


class BanksChangeDuringTheRestoreTest(unittest.TestCase):
    def test_bank_that_enters_the_data_while_the_restore_makes_them_stops_the_restore(self):
        """Opus 61 (table): taking the comparison of the banks out of the restore broke no test."""
        world = death.make_world()
        self.addCleanup(world.doCleanups)
        death.fill_the_world(world)
        real = world.generator

        def generating(entries, scratch):
            made = real(entries, scratch)
            sync_test.write_profiles(world.game / "VToonTrace_profiles.bin", [death.IDS["ig_denise"], death.IDS["player_two"], 30])
            return made

        with world.in_the_pack("player_two"), patch.object(replacement, "runtime_generator", generating), \
                patch.object(replacement, "check_room_before_writing", lambda *args, **keywords: None):
            code = replacement.restore(False, "player_two", False)
        self.assertEqual(code, 1)
        self.assertIn(30, world.bank_ids())  # nobody took the bank of somebody else away


class PackMarkRenewedBeforeTheSwapTest(RestoreWorld):
    def test_process_that_dies_right_after_the_pack_is_swapped_leaves_the_avatars_restored_before_restored(self):
        """Opus 61 (1): the marks said the pack they were made with; the swap that came next made them say "installed" if the process died there."""
        self.install("player_zero", "player_two")
        with self.in_the_pack("player_zero"):
            replacement.restore_peds(False, "player_zero", False)
        self.assertEqual(self.restored(), {"player_zero"})
        real = replacement.install_staged

        def swap_the_pack_and_die(target, staged):
            real(target, staged)
            if target.name == "dlc.rpf":
                raise Killed()

        with self.in_the_pack("player_two"), patch.object(replacement, "install_staged", swap_the_pack_and_die), self.assertRaises(Killed):
            replacement.restore_peds(False, "player_two", False)
        self.assertIn("player_zero", self.restored())


class RestoreKilledAfterTheSwapTest(RestoreWorld):
    def killed_after_the_swap(self):
        self.install("ig_denise", "player_two")
        with self.in_the_pack("ig_denise"), patch.object(replacement, "install_staged", swap_then_die), self.assertRaises(Killed):
            replacement.restore_peds(False, "player_two", False)
        entry = replacement.registry_entries()["player_two"]
        self.assertTrue(entry["leaving"] and entry["installing"])  # swapped, and the note that says so was never written

    def test_the_next_restore_finishes_the_work_and_the_avatar_is_not_left_unfinished(self):
        """Opus 61 (2): `installing` was never cleared: every build of another avatar was refused and no restore helped."""
        self.killed_after_the_swap()
        self.assertEqual(self.restored(), {"player_two"})
        with self.in_the_pack("ig_denise"):
            self.assertEqual(replacement.restore_peds(False, "player_two", False), 0)
        self.assertEqual(replacement.unfinished_peds(), set())

    def test_the_start_of_every_operation_finishes_the_work_too(self):
        self.killed_after_the_swap()
        replacement.settle_registry()
        self.assertEqual(replacement.unfinished_peds(), set())
        self.assertEqual(self.restored(), {"player_two"})  # still restored: only the unfinished mark went


class SettleKeepsWhatHeldABankTest(RestoreWorld):
    def test_unfinished_avatar_that_held_bank_is_not_forgotten_when_its_archive_goes_missing(self):
        """Opus 61 (3): the entry (and its id) vanished and the next build was refused for a bank nobody owned."""
        self.install("ig_denise", "player_zero")
        replacement.remember(["ig_denise"], installing=True)
        self.assertTrue(replacement.registry_entries()["ig_denise"]["runtime_id"])
        (self.mods / "x64e.rpf").unlink()
        replacement.settle_registry()
        entry = replacement.registry_entries().get("ig_denise")
        self.assertIsNotNone(entry)
        self.assertTrue(entry["installing"])  # Opus 62 (10): unfinished it was, unfinished it stays: the next build or restore says what to do


class OrphanNewFileTest(InstallFixture):
    def test_new_file_nobody_claims_is_refused_before_any_archive_is_installed(self):
        """Opus 61 (4): the refusal came from `publish_all`, after the archives were installed ("Nada foi alterado" was false)."""
        self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), 0)
        (self.game / "VToonTrace_panels.bin.new").write_bytes(b"half")
        self.events.clear()
        self.assertEqual(self.build(["player_zero"], self.export("player_zero")), "refused")
        self.assertNotIn("backups", self.events)
        self.assertFalse([event for event in self.events if event.startswith("publish")], self.events)
        self.assertIn("VToonTrace_panels.bin.new", self.output.getvalue())
        self.assertNotIn("player_zero", replacement.registry_entries())

    def test_new_file_that_stays_keeps_the_journal_and_the_next_operation_removes_the_file(self):
        """Opus 61 (4): the builder made the orphan itself: the journal was gone and the `.new` stayed."""
        game = self.game
        source = self.root / "source.bin"
        source.write_bytes(b"NEW")
        (game / "VToonTrace_panels.bin").write_bytes(b"OLD")
        real = Path.unlink

        def held(path, missing_ok=False):
            if path.name.endswith(".bin.new") and path.exists():
                raise PermissionError("held")
            return real(path, missing_ok=missing_ok)

        def swap(old, new):
            if str(old).endswith(".bin.new"):
                raise PermissionError("held")
            os.replace(old, new)

        with patch.object(Path, "unlink", held):
            with self.assertRaises(PermissionError):
                sync.publish_all([(source, game / "VToonTrace_panels.bin")], swap, [], None, game / sync.JOURNAL_NAME)
        self.assertTrue((game / sync.JOURNAL_NAME).is_file())
        self.assertTrue((game / "VToonTrace_panels.bin.new").is_file())
        self.assertEqual(sync.recover_publication(game)[0], "undone")
        self.assertEqual(sync.find_leftovers(game), [])
        self.assertEqual((game / "VToonTrace_panels.bin").read_bytes(), b"OLD")


class PlanAndLockTest(InstallFixture):
    def test_banks_that_enter_the_data_while_they_are_made_stop_the_build(self):
        """Opus 61 (7): the banks were read after the generation, so what entered during it was the plan's own."""
        self.assertEqual(self.build(["player_zero"], self.export("player_zero")), 0)
        real = self.generator

        def generating(entries, scratch):
            made = real(entries, scratch)
            sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [self.char_ids["player_zero"], 30])
            return made

        with patch.object(replacement, "runtime_generator", generating):
            self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), "refused")
        self.assertIn(30, self.bank_ids())

    def test_the_early_check_waits_for_another_operation_as_the_build_does(self):
        """Opus 61 (5): two builds of different avatars at once: the second was refused if the first was installing."""
        self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), 0)
        handle = replacement.take_lock()
        timer = threading.Timer(0.7, replacement.release_lock, [handle])
        timer.start()
        try:
            with patch.object(replacement, "LOCK_WAIT_SECONDS", 20), patch.object(replacement, "check_room_for_batch", lambda *args, **keywords: None):
                replacement.early_preflight(None, ["ig_denise"])  # no refusal
        finally:
            timer.join()

    def test_folder_of_work_that_fails_to_exist_says_why_and_leaves_the_work_folder_unchanged(self):
        """Opus 61 (13): the cleaning of a folder that was never made raised another error, and the work folder stayed `run_<pid>`."""
        base = replacement.WORK
        real = Path.mkdir

        def full(path, *args, **keywords):
            if path.name.startswith("run_"):
                raise OSError(errno.ENOSPC, "No space left on device")
            return real(path, *args, **keywords)

        with patch.object(Path, "mkdir", full), self.assertRaises(OSError) as caught:
            with replacement.operation():
                pass
        self.assertEqual(caught.exception.errno, errno.ENOSPC)
        self.assertEqual(replacement.WORK, base)


class BackupsOfTheSecondRunFolderTest(unittest.TestCase):
    """(No fixture: the fixtures of the builder put the backups somewhere of their own, which is not what this checks.)"""

    def test_the_backups_of_second_run_folder_of_the_same_process_land_with_the_first_ones(self):
        """Opus 61 (15): `run_<pid>_2` was not known, so the backups went inside the work folder."""
        with patch.dict("sys.modules", {"vrc2gtav_paths": None}):
            places = []
            for name in ("run_123", "run_123_2"):
                with patch.object(replacement, "WORK", Path("C:/staging/enhanced_work") / name):
                    places.append(replacement.backups_base())
        self.assertEqual(places[0], places[1])


class JournalAndRecoveryTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.game, self.new = self.root / "game", self.root / "new"
        self.game.mkdir()
        self.new.mkdir()
        self.names = ["VToonTrace_panels.bin", "VToonTrace_normal.bin"]
        for name in self.names:
            (self.game / name).write_bytes(b"OLD")
            (self.new / name).write_bytes(b"NEW")

    def interrupted_after_done(self, fail_to_say_swapping=False):
        state = {"done": False}

        def replace(source, target):
            if state["done"] and str(target).endswith("panels.bin"):
                raise PermissionError("held")  # the way back of this one cannot be made
            if state["done"] and fail_to_say_swapping and str(target).endswith(sync.JOURNAL_NAME):
                raise PermissionError("held")
            os.replace(source, target)
            if str(target).endswith(sync.JOURNAL_NAME) and '"done"' in Path(target).read_text("utf-8"):
                state["done"] = True
                raise KeyboardInterrupt()  # the interruption comes just after the note "done" is in place

        with self.assertRaises(KeyboardInterrupt):
            sync.publish_all([(self.new / name, self.game / name) for name in self.names], replace, [], None, self.game / sync.JOURNAL_NAME)

    def test_update_that_said_done_and_whose_way_back_was_cut_is_undone_and_not_finished(self):
        """Opus 61 (8): the recovery read "done", deleted the `.old` and left a new panels file beside an old normal file."""
        for fail_to_say_swapping in (False, True):
            with self.subTest(journal_rewritten=not fail_to_say_swapping):
                for name in self.names:
                    (self.game / name).write_bytes(b"OLD")
                    for suffix in (".old", ".new"):
                        (self.game / (name + suffix)).unlink(missing_ok=True)
                (self.game / sync.JOURNAL_NAME).unlink(missing_ok=True)
                self.interrupted_after_done(fail_to_say_swapping)
                state, _names = sync.recover_publication(self.game)
                self.assertEqual(state, "undone")
                self.assertEqual({name: (self.game / name).read_bytes() for name in self.names}, {name: b"OLD" for name in self.names})
                self.assertEqual(sync.find_leftovers(self.game), [])

    def test_recovery_tells_only_of_what_was_put_back_and_names_what_stays_lost(self):
        """Opus 61 (18): a file the update had not got to, or one that vanished, was listed as put back."""
        name = self.names[0]
        sync.write_journal(self.game / sync.JOURNAL_NAME, "swapping", [{"name": name, "existed": True, "removal": False, "size": 3, "sha256": "0" * 64}])
        self.assertEqual(sync.recover_publication(self.game), ("undone", []))  # it is what it was: nothing was put back
        (self.game / name).unlink()
        sync.write_journal(self.game / sync.JOURNAL_NAME, "swapping", [{"name": name, "existed": True, "removal": False, "size": 3, "sha256": "0" * 64}])
        self.assertEqual(sync.recover_publication(self.game), ("lost", [name]))  # Opus 62 (5): told, and the journal is closed (the next build makes the file again)
        self.assertFalse((self.game / sync.JOURNAL_NAME).exists())

    def test_way_back_that_file_in_its_place_blocks_says_what_to_do_not_to_repeat_the_run(self):
        """Opus 61 (9): "run it again" for a state that would be the same refusal for ever."""
        name = self.names[0]
        (self.game / (name + ".old")).write_bytes(b"OLD")  # copied back by hand instead of renamed
        sync.write_journal(self.game / sync.JOURNAL_NAME, "swapping", [{"name": name, "existed": True, "removal": False, "size": 3, "sha256": "0" * 64}])
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.recover_publication(self.game)
        self.assertEqual(caught.exception.key, "runtime_recovery_blocked")
        text = replacement.message(caught.exception.key, **caught.exception.values)
        self.assertNotIn("run it again", text.lower().replace("run the builder again", ""))
        self.assertIn(name + ".old", text)


class JournalDetailsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.game = Path(folder.name)

    def test_file_of_the_size_the_update_made_but_other_bytes_is_not_the_file_made(self):
        """Opus 61 (table): the check of the contents was a check of the size, and a file of the user's of that size was removed."""
        name = "VToonTrace_panels.bin"
        item = {"name": name, "existed": False, "removal": False, "size": 3, "sha256": sync.digest(self.write(b"NEW"))}
        self.write(b"XYZ")
        sync.write_journal(self.game / sync.JOURNAL_NAME, "swapping", [item])
        sync.recover_publication(self.game)
        self.assertEqual((self.game / name).read_bytes(), b"XYZ")  # not the one the update made: it stays
        self.write(b"NEW")
        sync.write_journal(self.game / sync.JOURNAL_NAME, "swapping", [item])
        sync.recover_publication(self.game)
        self.assertFalse((self.game / name).exists())  # the one it made: removed

    def write(self, data):
        path = self.game / "VToonTrace_panels.bin"
        path.write_bytes(data)
        return path

    def test_journal_that_stays_after_the_update_is_no_failure_and_the_next_recovery_finishes(self):
        """Opus 61 (table): the error of that deletion was passed on and the update, which was in place, was reported as failed."""
        source = self.game.parent / (self.game.name + "_source.bin")
        self.addCleanup(source.unlink, missing_ok=True)
        source.write_bytes(b"NEW")
        self.write(b"OLD")
        real = Path.unlink

        def held(path, missing_ok=False):
            if path.name == sync.JOURNAL_NAME:
                raise PermissionError("held")
            return real(path, missing_ok=missing_ok)

        with patch.object(Path, "unlink", held):
            done = sync.publish_all([(source, self.game / "VToonTrace_panels.bin")], os.replace, [], None, self.game / sync.JOURNAL_NAME)
        self.assertEqual(done, ["VToonTrace_panels.bin"])
        self.assertEqual((self.game / "VToonTrace_panels.bin").read_bytes(), b"NEW")
        self.assertEqual(sync.recover_publication(self.game)[0], "finished")
        self.assertEqual(sorted(path.name for path in self.game.iterdir()), ["VToonTrace_panels.bin"])


class UpdateOfThePluginsEndsClean(audit60.UpdateOfThePluginsIsOneSwapTest):
    """The same fixture as audit 60 (its tests do not run again here: they are named in the class they come from)."""

    test_failure_in_the_middle_leaves_the_plugins_and_the_manifest_as_they_were = None
    test_begin_and_stamp_need_the_build_id_the_scripts_give_them = None
    test_the_build_scripts_build_one_at_time_in_their_folder = None

    def test_disk_that_fills_on_the_second_write_leaves_no_orphan_the_next_update_would_refuse(self):
        """Opus 61 (16): the writes of the `.new` files were outside the `try`."""
        real = Path.write_bytes
        calls = []

        def filling(path, data):
            if path.name.endswith(".new"):
                calls.append(path)
                if len(calls) == 2:
                    raise OSError(errno.ENOSPC, "No space left on device")
            return real(path, data)

        with patch.object(Path, "write_bytes", filling), self.assertRaises(OSError):
            plugin_manifest.update(self.build, self.release)
        self.assertEqual(self.folder_state(), {})
        plugin_manifest.update(self.build, self.release)  # and the next one is not refused

    def test_one_step_of_the_way_back_failing_does_not_stop_the_others(self):
        """Opus 61 (16): the first failure of the rollback left the rest of the files as they were swapped."""
        plugin_manifest.update(self.build, self.release)
        before = self.folder_state()
        for name in sync.PLUGINS:
            (self.build / name).write_bytes(name.encode() + b" newer")
            plugin_manifest.begin(self.build / name, build_id="2")
            (self.build / name).write_bytes(name.encode() + b" newer, compiled")
            os.utime(self.build / name, ns=(1, 6_000_000_000_000_000_000))
            plugin_manifest.stamp(self.build / name, build_id="2")
        real = os.replace
        calls = []

        def swap(source, target):
            calls.append(Path(target).name)
            if len(calls) == 6:  # the third item is being swapped in: the rollback begins
                raise OSError("the antivirus holds the file")
            if len(calls) == 7:  # and the first thing it puts back cannot be put back
                raise OSError("the antivirus holds the file again")
            real(source, target)

        with patch.object(plugin_manifest.os, "replace", swap), self.assertRaises(OSError):
            plugin_manifest.update(self.build, self.release)
        names = set(self.folder_state())
        self.assertTrue(set(before) <= names)  # nothing was lost
        self.assertFalse([name for name in names if name.endswith(".new")])

    def test_leftovers_from_earlier_update_are_refused_not_overwritten(self):
        """Opus 61 (table): taking the refusal out broke no test."""
        for suffix in (".old", ".new"):
            with self.subTest(suffix=suffix):
                (self.release / ("VToonTrace.asi" + suffix)).write_bytes(b"LEFT BY AN EARLIER UPDATE")
                with self.assertRaises(SystemExit) as caught:
                    plugin_manifest.update(self.build, self.release)
                self.assertIn("VToonTrace.asi" + suffix, str(caught.exception))
                (self.release / ("VToonTrace.asi" + suffix)).unlink()

    def test_no_update_while_build_of_the_plugins_runs_in_the_folder(self):
        """Opus 61 (16): the plugin being compiled is not the one the stamp describes."""
        (self.build / ".build.lock").mkdir()
        with self.assertRaises(SystemExit) as caught:
            plugin_manifest.update(self.build, self.release)
        self.assertIn(".build.lock", str(caught.exception))
        self.assertEqual(self.folder_state(), {})
        (self.build / ".build.lock").rmdir()
        plugin_manifest.update(self.build, self.release)
        self.assertFalse((self.build / ".build.lock").exists())  # the update takes the lock and gives it back


class MutationGuardCountsOnlyTheTestsTest(unittest.TestCase):
    def test_test_that_could_not_start_or_machine_without_room_is_no_protection(self):
        """Opus 61 (10): any ERROR counted as a protection that noticed."""
        import types
        from enhanced import mutation_check
        for failure in ("ERROR: setUpClass (enhanced.test_a.A)\nOSError: boom", "ERROR: test_x (enhanced.test_a.A.test_x)\nOSError: [Errno 28] No space left on device"):
            with self.subTest(failure=failure[:40]):
                run = types.SimpleNamespace(returncode=1, stderr=failure + "\n")
                self.assertEqual(mutation_check.classify(run)[0], "infra")
        run = types.SimpleNamespace(returncode=1, stderr="FAIL: test_x (enhanced.test_a.A.test_x)\nAssertionError: 1 != 2\n")
        self.assertEqual(mutation_check.classify(run)[0], "noticed")
        run = types.SimpleNamespace(returncode=1, stderr="ERROR: test_x (enhanced.test_a.A.test_x)\nNameError: name 'x' is not defined\n")
        self.assertEqual(mutation_check.classify(run)[0], "noticed")  # the mutated code broke in a path a test runs: that is a test noticing

    def test_every_file_the_cases_change_has_neutral_control_for_itself(self):
        """Opus 61 (10): one control, in one file, proved nothing about the tests that read the others."""
        from enhanced import mutation_cases, mutation_check
        controls = mutation_check.controls(mutation_cases.CASES)
        files = {case.path for case in mutation_cases.CASES}
        self.assertEqual({control.path for control in controls}, files | {mutation_cases.CONTROL.path})
        for control in controls[1:]:
            self.assertIsNone(control.old)
            comment = "//" if control.path.endswith((".hpp", ".cpp", ".h", ".hlsl", ".hlsli", ".cs")) else "rem" if control.path.endswith(".bat") else "#"  # a "#" line in C++ is a (bad) preprocessor directive, in a batch file a command
            self.assertTrue(re.fullmatch(r"\r?\n" + re.escape(comment) + r" [^\r\n]+\r?\n", control.new))
        self.assertGreaterEqual(len(controls), 3)


if __name__ == "__main__":
    unittest.main()
