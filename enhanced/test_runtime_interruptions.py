"""What an interruption leaves (audit 59): an installation that stops, a restore that stops, an update of the run-time files that stops, and
what the next operation makes of it. The processes that die are real in the journal test (a child process that exits in the middle); the
others stop with an exception that nothing catches, which is what a process that is killed looks like to the code that did not run."""

import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from enhanced import replace_avatar as replacement
from enhanced import runtime_sync as sync
from enhanced import test_runtime_sync as sync_test
from enhanced.test_runtime_recovery import InstallFixture, RecoveryFixture, write_fake_archive

REPO = Path(__file__).resolve().parents[1]


class Killed(BaseException):
    """The process dies here: no `except Exception` runs, and whatever the code did not write stays unwritten."""


def swap_then_die(target, staged):
    os.replace(staged, target)
    raise Killed()


class InstallingStateTest(InstallFixture):
    """The registry says an installation has begun, and puts itself back when the archive was not replaced (Codex 59 (2), Opus 59 (2) and (4))."""

    def rebuild(self, ped, fingerprint):
        self.make_package(ped, draw_filter=False, fingerprint=fingerprint)
        return self.packages(ped)

    def test_failure_before_the_swap_leaves_the_registry_exactly_as_before(self):
        self.make_package("ig_denise", fingerprint="v2:one")
        self.install("ig_denise")
        before = replacement.registry_entries()
        packages = self.rebuild("ig_denise", "v2:two")
        with patch.object(replacement, "install_staged", side_effect=PermissionError("the archive is in use")):
            with self.assertRaises(PermissionError):
                replacement.replace(["ig_denise"], packages=packages)
        self.assertEqual(replacement.registry_entries(), before)
        self.assertFalse(replacement.unfinished_peds())

    def test_the_new_package_is_not_learned_for_archive_that_was_never_replaced(self):
        """Codex 59 (2): the next build of ANOTHER avatar used to take the new package for what the old archive holds."""
        self.make_package("ig_denise", fingerprint="v2:one")
        self.install("ig_denise")
        packages = self.rebuild("ig_denise", "v2:two")
        with patch.object(replacement, "install_staged", side_effect=PermissionError("the archive is in use")):
            with self.assertRaises(PermissionError):
                replacement.replace(["ig_denise"], packages=packages)
        self.assertEqual(self.build(["player_zero"], self.export("player_zero")), "refused")  # the package of ig_denise is not the one installed
        self.assertEqual(replacement.registry()["ig_denise"], "v2:one")

    def test_new_avatar_whose_archive_was_not_replaced_is_not_registered(self):
        with patch.object(replacement, "install_staged", side_effect=PermissionError("the archive is in use")):
            with self.assertRaises(PermissionError):
                replacement.replace(["ig_denise"], packages=self.export("ig_denise"))
        self.assertEqual(replacement.registry_entries(), {})

    def test_process_that_dies_after_the_swap_leaves_the_avatar_marked_and_nothing_is_built_on_that_avatar(self):
        with patch.object(replacement, "install_staged", swap_then_die):
            with self.assertRaises(Killed):
                replacement.replace(["ig_denise"], packages=self.export("ig_denise"))
        self.assertEqual(replacement.unfinished_peds(), {"ig_denise"})
        self.assertTrue((self.mods / "x64e.rpf").is_file())  # the archive is there, the registry does not claim what it holds
        self.assertEqual(self.build(["player_zero"], self.export("player_zero")), "refused")
        self.assertIn("did not finish", self.output.getvalue())
        self.assertIn("ig_denise", self.output.getvalue())

    def test_building_the_avatar_again_finishes_the_installation(self):
        with patch.object(replacement, "install_staged", swap_then_die):
            with self.assertRaises(Killed):
                replacement.replace(["ig_denise"], packages=self.export("ig_denise"))
        self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), 0)
        entry = replacement.registry_entries()["ig_denise"]
        self.assertFalse(entry["installing"])
        self.assertEqual(entry["fingerprint"], "v2:one")
        self.assertEqual(self.build(["player_zero"], self.export("player_zero")), 0)  # and the others can go on

    def test_the_dlc_pack_that_cannot_get_written_leaves_the_avatar_marked(self):
        """Opus 59 (4): the registry used to say `finished` as soon as the main archive was in."""
        with patch.object(replacement, "install_dlc_packs", side_effect=OSError("the pack is in use")):
            with self.assertRaises(OSError):
                replacement.replace(["ig_denise"], packages=self.export("ig_denise"))
        self.assertEqual(replacement.unfinished_peds(), {"ig_denise"})

    def test_avatar_restored_with_the_cleanup_pending_keeps_the_mark_when_its_rebuild_fails_to_swap(self):
        """Opus 59 (2) B: the pending mark used to be lost, and the next build gave the avatar's bank back to the data."""
        self.make_package("player_two")
        self.install("player_two")
        replacement.remember(["player_two"], leaving=True)
        before = replacement.registry_entries()
        packages = self.rebuild("player_two", "v2:one")
        with patch.object(replacement, "install_staged", side_effect=PermissionError("the archive is in use")):
            with self.assertRaises(PermissionError):
                replacement.replace(["player_two"], packages=packages)
        self.assertEqual(replacement.registry_entries(), before)
        self.assertIn("player_two", replacement.restored(replacement.registry_entries()))

    def test_confirmation_that_cannot_get_written_makes_the_build_say_what_happened(self):
        """Codex 59 (7): the data are published, the registry could not be told, and the exit code said 0."""
        with patch.object(replacement, "confirm_runtime", side_effect=OSError("disk full")):
            self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), 1)
        self.assertIn("registry could not be written", self.output.getvalue())


class RestoreMarksTest(RecoveryFixture):
    """The restore says an avatar is restored in the file the swap will leave, before it swaps (Codex 59 (14), Opus 59 (3))."""

    def setUp(self):
        super().setUp()
        enter = self.patches.enter_context
        enter(patch.object(replacement, "game_is_running", return_value=False))
        enter(patch.object(replacement, "rage", lambda *args: None))
        enter(patch.object(replacement, "build_rpf7_open_streaming", write_fake_archive))
        enter(patch.object(replacement, "check_room_for_batch", lambda *args, **kwargs: None))
        enter(patch.object(replacement.shutil, "copytree", lambda *args, **kwargs: None))
        enter(contextlib.redirect_stdout(self.output))
        (self.game / "x64e.rpf").write_bytes(b"O")
        (self.game / "x64v.rpf").write_bytes(b"O")
        self.dlc = self.mods / "update" / "x64" / "dlcpacks" / "mpPatchesNG" / "dlc.rpf"
        self.original_dlc = self.game / "update" / "x64" / "dlcpacks" / "mpPatchesNG" / "dlc.rpf"

    def with_dlc(self):
        self.dlc.parent.mkdir(parents=True)
        self.dlc.write_bytes(b"MODDED DLC")
        self.original_dlc.parent.mkdir(parents=True)
        self.original_dlc.write_bytes(b"ORIGINAL DLC")
        return patch.object(replacement, "find_dlc_overrides", lambda peds: {self.original_dlc: {"models/cdimages/streamedpeds_players.rpf": ["player_two/x.ydd"]}})

    def only_restore(self):
        with patch.object(replacement, "find_dlc_overrides", lambda peds: {}), patch.object(replacement, "runtime_after_restore", lambda removed, report=None: 0):
            return replacement.restore_peds(True, "", False)

    def test_process_that_dies_right_after_the_swap_leaves_the_avatar_restored(self):
        self.install("ig_denise")
        real = replacement.install_main_archive

        def die_after(target, staged):
            real(target, staged)
            raise Killed()

        with patch.object(replacement, "install_main_archive", die_after):
            with self.assertRaises(Killed):
                self.only_restore()
        self.assertEqual(replacement.restored(replacement.registry_entries()), {"ig_denise"})
        self.assertNotIn("ig_denise", replacement.installed_registry())

    def test_process_that_dies_before_the_swap_leaves_the_avatar_installed(self):
        self.install("ig_denise")
        with patch.object(replacement, "install_main_archive", side_effect=Killed()):
            with self.assertRaises(Killed):
                self.only_restore()
        self.assertEqual(replacement.restored(replacement.registry_entries()), set())  # the archive is the one with the mod in it
        self.assertIn("ig_denise", replacement.installed_registry())

    def test_avatar_restored_in_archive_another_build_swaps_stays_restored_whichever_side_the_process_dies_on(self):
        self.install("player_zero")
        replacement.remember(["player_zero"], leaving=True)
        staged = self.mods / "new_x64v.rpf"
        staged.write_bytes(b"AN ARCHIVE WITH PLAYER ONE")
        with patch.object(replacement, "install_staged", swap_then_die):
            with self.assertRaises(Killed):
                replacement.install_main_archive(self.mods / "x64v.rpf", staged)
        self.assertIn("player_zero", replacement.restored(replacement.registry_entries()))
        self.assertNotIn("player_zero", replacement.installed_registry())

    def test_the_dlc_packs_restore_left_are_remembered_and_put_right_again(self):
        """Codex 59 (5): a modded pack put back by hand was never looked at again, because the main archive had not changed."""
        self.install("player_two")
        with self.with_dlc(), patch.object(replacement, "runtime_after_restore", lambda removed, report=None: 0):
            self.assertEqual(replacement.restore_peds(True, "", False), 0)
            entry = replacement.registry_entries()["player_two"]
            self.assertEqual(list(entry["restored_packs"]), ["update/x64/dlcpacks/mpPatchesNG/dlc.rpf"])
            self.assertFalse(replacement.packs_changed(entry))
            main_before = replacement.file_identity(self.mods / "x64v.rpf")
            self.dlc.write_bytes(b"A MODDED PACK, PUT BACK BY HAND")
            self.assertTrue(replacement.packs_changed(replacement.registry_entries()["player_two"]))
            self.assertEqual(replacement.restore_peds(True, "", False), 0)
        self.assertEqual(self.dlc.read_bytes(), b"RESTORED ARCHIVE")
        self.assertEqual(replacement.file_identity(self.mods / "x64v.rpf"), main_before)  # the archive that was restored is not packed again
        self.assertFalse(replacement.packs_changed(replacement.registry_entries()["player_two"]))


    def test_the_restore_asks_for_room_for_the_run_time_files_item_makes_after_the_archives(self):
        """Mutation of the audit 59: the second look at the room of a restore did not know what the data of the avatars that stay take."""
        self.install("ig_denise", "player_zero")
        asked = []
        real = replacement.check_room_before_writing
        with patch.object(replacement, "check_room_before_writing", lambda *arguments, **keywords: asked.append(arguments) or real(*arguments, **keywords)), \
                patch.object(replacement, "find_dlc_overrides", lambda peds: {}), patch.object(replacement, "runtime_after_restore", lambda removed, report=None: 0):
            replacement.restore_peds(False, "player_zero", False)
        self.assertEqual(len(asked), 1)
        self.assertGreater(asked[0][3], 0)  # ig_denise stays: its data are made again


CHILD = r"""
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from enhanced import runtime_sync as sync
root, kill_at, mode = Path(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
count = deleted = 0

def replace(source, target):
    global count
    count += 1
    if mode == "replace" and count == kill_at:
        os._exit(3)
    os.replace(source, target)

if mode == "unlink":
    real_unlink = Path.unlink

    def unlink(self, missing_ok=False):
        global deleted
        if self.name.endswith(".old"):
            deleted += 1
            if deleted == kill_at:
                os._exit(3)
        return real_unlink(self, missing_ok=missing_ok)

    Path.unlink = unlink
pairs = [(root / "new" / name, root / "game" / name) for name in ("VToonTrace_panels.bin", "VToonTrace_normal.bin", "VToonTrace_bump2nd.bin")]
sync.publish_all(pairs, replace, [root / "game" / "VToonTrace_emission.bin"], None, root / "game" / sync.JOURNAL_NAME)
"""


class PublicationJournalTest(unittest.TestCase):
    """An update of the run-time files whose process dies, at every step, is finished or undone by the next operation (Codex 59 (8), (9), Opus 59 (7))."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "game").mkdir()
        (self.root / "new").mkdir()
        for name in ("VToonTrace_panels.bin", "VToonTrace_normal.bin", "VToonTrace_emission.bin"):
            (self.root / "game" / name).write_bytes(b"OLD " + name.encode())
        for name in ("VToonTrace_panels.bin", "VToonTrace_normal.bin", "VToonTrace_bump2nd.bin"):
            (self.root / "new" / name).write_bytes(b"NEW " + name.encode())

    def die_at(self, step, mode="replace"):
        run = subprocess.run([sys.executable, "-X", "utf8", "-c", CHILD, str(REPO), str(self.root), str(step), mode], capture_output=True, text=True)
        return run.returncode

    def state(self):
        game = self.root / "game"
        return {path.name: path.read_bytes() for path in sorted(game.iterdir())}

    def old_state(self):
        return {name: b"OLD " + name.encode() for name in ("VToonTrace_panels.bin", "VToonTrace_normal.bin", "VToonTrace_emission.bin")}

    def new_state(self):
        return {name: b"NEW " + name.encode() for name in ("VToonTrace_panels.bin", "VToonTrace_normal.bin", "VToonTrace_bump2nd.bin")}

    def test_the_process_that_dies_at_any_swap_is_undone(self):
        for step in range(1, 7):  # a (aside, in), b (aside, in), c (in), gone (aside)
            with self.subTest(step=step):
                self.setUp()
                self.assertEqual(self.die_at(step), 3)
                self.assertTrue((self.root / "game" / sync.JOURNAL_NAME).is_file())
                state, files = sync.recover_publication(self.root / "game")
                self.assertEqual(state, "undone")
                self.assertEqual(self.state(), self.old_state())  # no .old, no .new, no journal, no file of the update

    def test_the_process_that_dies_while_the_old_files_are_deleted_is_finished(self):
        for step in (1, 2, 3):
            with self.subTest(step=step):
                self.setUp()
                self.assertEqual(self.die_at(step, "unlink"), 3)
                state, files = sync.recover_publication(self.root / "game")
                self.assertEqual(state, "finished")
                self.assertEqual(self.state(), self.new_state())

    def test_update_that_ends_leaves_no_journal(self):
        self.assertEqual(self.die_at(99), 0)
        self.assertEqual(self.state(), self.new_state())
        self.assertEqual(sync.recover_publication(self.root / "game"), ("", []))

    def test_what_copy_that_was_killed_left_is_removed_and_nothing_else(self):
        game = self.root / "game"
        leftover = game / (sync.managed_names()[0] + ".new")
        leftover.write_bytes(b"half")
        scratch = game / ".runtime_abc"
        scratch.mkdir()
        (scratch / sync.OWNER_MARK).write_text("1")
        users = game / ".runtime_of_the_user"
        users.mkdir()
        sync.clear_scratch(game)
        self.assertFalse(leftover.exists())
        self.assertFalse(scratch.exists())
        self.assertTrue(users.is_dir())  # the same prefix, without the mark: not ours

    def test_rollback_that_cannot_get_completed_keeps_the_journal_and_the_next_operation_completes_that_update(self):
        game = self.root / "game"
        calls = []

        def failing(source, target):
            calls.append(target.name)
            if len(calls) == 4:
                raise OSError("the antivirus holds the file")  # the swap of b.bin fails
            if len(calls) > 4:
                raise OSError("and it still does")  # and so does every step of the rollback
            os.replace(source, target)

        pairs = [(self.root / "new" / name, game / name) for name in ("VToonTrace_panels.bin", "VToonTrace_normal.bin")]
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.publish_all(pairs, failing, [], None, game / sync.JOURNAL_NAME)
        self.assertEqual(caught.exception.key, "runtime_rollback_failed")
        self.assertTrue((game / sync.JOURNAL_NAME).is_file())
        self.assertEqual(sync.recover_publication(game)[0], "undone")
        self.assertEqual(self.state(), self.old_state())

    def test_journal_that_cannot_get_read_is_refused_and_not_ignored(self):
        game = self.root / "game"
        (game / sync.JOURNAL_NAME).write_text("{not json")
        with self.assertRaises(sync.RuntimeRefused):
            sync.recover_publication(game)
        self.assertTrue((game / sync.JOURNAL_NAME).is_file())

    def test_new_update_recovers_the_earlier_one_first(self):
        self.die_at(3)
        game = self.root / "game"
        pairs = [(self.root / "new" / name, game / name) for name in ("VToonTrace_panels.bin", "VToonTrace_normal.bin", "VToonTrace_bump2nd.bin")]
        sync.publish_all(pairs, os.replace, [], None, game / sync.JOURNAL_NAME)
        self.assertEqual(self.state()["VToonTrace_panels.bin"], b"NEW VToonTrace_panels.bin")
        self.assertEqual(self.state()["VToonTrace_bump2nd.bin"], b"NEW VToonTrace_bump2nd.bin")
        self.assertFalse((game / sync.JOURNAL_NAME).exists())

    def test_leftovers_with_journal_are_not_refused_before_the_operation_recovers_them(self):
        self.die_at(3)
        sync.check_no_leftovers(self.root / "game")  # the next operation finishes or undoes it: nothing to refuse
        (self.root / "game" / sync.JOURNAL_NAME).unlink()
        with self.assertRaises(sync.RuntimeRefused):
            sync.check_no_leftovers(self.root / "game")  # without the journal the .old files are a way back nobody knows about


class OperationRecoversTest(InstallFixture):
    def test_operation_recovers_the_update_earlier_one_left_before_anything_else(self):
        self.make_package("ig_denise")
        self.install("ig_denise")
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [self.char_ids["ig_denise"]])
        (self.game / "VToonTrace.txt").write_text("OLD")
        old = self.game / "VToonTrace.txt.old"
        old.write_text("OLD")
        (self.game / "VToonTrace.txt").write_text("HALF NEW")
        sync.write_journal(self.game / sync.JOURNAL_NAME, "swapping", [{"path": str(self.game / "VToonTrace.txt"), "existed": True, "removal": False}])
        with replacement.operation():
            pass
        self.assertEqual((self.game / "VToonTrace.txt").read_text(), "OLD")
        self.assertFalse(old.exists())
        self.assertFalse((self.game / sync.JOURNAL_NAME).exists())
        self.assertIn("undone", self.output.getvalue())


class CrashPointTest(InstallFixture):
    """Every write of an installation is a place the process may die: from the state the disk had there, the next operation (the same build, or
    a restore of everything) must end well and leave a registry and data files that agree."""

    def setUp(self):
        super().setUp()
        self.snapshots = []
        real_replace = replacement.replace_with_retry
        real_install = self.install_staged

        def snap(label):
            folder = self.root / f"snapshot_{len(self.snapshots)}"
            for source in self.game.rglob("*"):
                if source.is_file() and source.name != replacement.LOCK_NAME:
                    target = folder / source.relative_to(self.game)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source, target)
            folder.mkdir(exist_ok=True)
            self.snapshots.append((label, folder))

        def hooked_replace(temporary, target):
            snap("replace " + Path(target).name)
            real_replace(temporary, target)

        def hooked_install(target, staged):
            snap("install " + Path(target).name)
            real_install(target, staged)

        self.patches.enter_context(patch.object(replacement, "replace_with_retry", hooked_replace))
        self.patches.enter_context(patch.object(replacement, "install_staged", hooked_install))
        self.hook = snap

    def return_to(self, folder):
        for child in list(self.game.iterdir()):
            shutil.rmtree(child) if child.is_dir() else child.unlink()
        for source in folder.rglob("*"):
            if source.is_file():
                target = self.game / source.relative_to(folder)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
        self.mods.mkdir(exist_ok=True)

    def consistent_after_build(self, peds):
        entries = replacement.registry_entries()
        self.assertEqual(set(entries), set(peds))
        for ped in peds:
            self.assertFalse(entries[ped]["installing"], ped)
            self.assertEqual(entries[ped]["fingerprint"], "v2:one", ped)
            self.assertEqual(entries[ped]["runtime_id"], self.char_ids[ped], ped)
        self.assertEqual(self.bank_ids(), {self.char_ids[ped] for ped in peds})
        self.assertEqual(sync.find_leftovers(self.game), [])
        self.assertFalse((self.game / sync.JOURNAL_NAME).exists())

    def run_every_crash_point(self, peds, prepare=None):
        """`prepare` puts the disk in the state the build starts from; the build runs once to take the snapshots, then from each of them."""
        prepare = prepare or (lambda: None)
        prepare()
        self.assertEqual(self.build(peds, self.export(*peds)), 0)
        points = list(self.snapshots)
        self.assertGreaterEqual(len(points), 6)
        for label, folder in points:
            with self.subTest(retry_from=label, snapshot=folder.name):
                self.return_to(folder)
                self.output.truncate(0), self.output.seek(0)
                self.assertEqual(self.build(peds, self.export(*peds)), 0, self.output.getvalue())
                self.consistent_after_build(peds)
            with self.subTest(restore_from=label, snapshot=folder.name):
                self.return_to(folder)
                self.output.truncate(0), self.output.seek(0)
                with patch.object(replacement.shutil, "copytree", lambda *args, **kwargs: None):
                    self.assertEqual(replacement.restore(True, "", False), 0, self.output.getvalue())
                self.assertEqual(replacement.registry_entries(), {})
                self.assertEqual(self.bank_ids(), set())
                self.assertEqual(sync.find_leftovers(self.game), [])

    def test_installing_two_avatars_into_new_mods_folder(self):
        self.run_every_crash_point(["ig_denise", "player_zero"])

    def test_installing_second_avatar_beside_the_first_and_changing_the_id_of_the_first(self):
        def first_is_installed():
            self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), 0)
            self.snapshots.clear()
            self.char_ids["ig_denise"] = 21  # the package of ig_denise is rebuilt with another character id

        self.run_every_crash_point(["ig_denise", "player_zero"], first_is_installed)


if __name__ == "__main__":
    unittest.main()
