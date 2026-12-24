"""Audit 63 (Opus): what the fixes of audit 62 got wrong. A journal that said "done" is only finished when every file it replaced is the new one; what the
recovery does with a file it cannot read, with a `.old` that cannot be deleted and with a file that is gone; `settle_registry` with data it cannot read."""

import contextlib
import errno
import os
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from enhanced import mutation_check
from enhanced import replace_avatar as replacement
from enhanced import runtime_sync as sync
from enhanced import test_runtime_audit62 as audit62
from enhanced import test_runtime_death as death

NAMES = audit62.NAMES  # panels, normal, and the ini the user edits


class FinishedOnlyWhenEveryFileIsTheNewOneTest(audit62.UpdateFolder):
    def replaced(self):
        """Every file existed (the old one), the update finished, its journal stayed, and the previous copies are all beside the files."""
        for name in NAMES:
            (self.game / name).write_bytes(b"OLD " + name.encode())
        self.update_whose_journal_stays()
        self.leave_old_copies()

    def test_new_file_that_is_damaged_with_its_previous_copy_beside_is_never_finished(self):
        """Opus 63 (1): the update was finished, the good previous copy was deleted, and the damaged file stayed."""
        self.replaced()
        (self.game / NAMES[0]).write_bytes(b"HALF OF THE NEW FILE")  # the power went off before the new file reached the disk
        before = self.state()
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.recover_publication(self.game)
        self.assertEqual(caught.exception.key, "runtime_recovery_blocked")
        self.assertEqual(self.state(), before)  # not one previous copy was deleted

    def test_new_file_that_vanished_with_its_previous_copy_beside_is_put_back_with_the_others(self):
        """Opus 63 (1): the antivirus put it in quarantine, and the answer was "finished" with the file listed among the finished."""
        self.replaced()
        (self.game / NAMES[0]).unlink()
        state, _names = sync.recover_publication(self.game)
        self.assertEqual(state, "undone")
        self.assertEqual(self.state(), {name: b"OLD " + name.encode() for name in NAMES})

    def test_file_that_fails_to_read_at_that_moment_never_finishes_the_update(self):
        """Opus 63 (6): an error of reading was "not the new file" only for the finish, and the previous copies were deleted."""
        self.replaced()
        real = sync.digest

        def failing(path):
            if Path(path).name == NAMES[0]:
                raise PermissionError("held for a moment")
            return real(path)

        with patch.object(sync, "digest", failing), self.assertRaises(sync.RuntimeRefused) as caught:
            sync.recover_publication(self.game)
        self.assertEqual(caught.exception.key, "runtime_recovery_blocked")
        self.assertTrue((self.game / (NAMES[0] + ".old")).is_file())

    def test_file_the_user_removed_from_first_installation_does_not_make_the_rest_undone(self):
        """Opus 63 (2a): the user renamed a plugin to turn it off, and the recovery deleted every other file the update had created."""
        self.update_whose_journal_stays()
        (self.game / NAMES[1]).unlink()
        (self.game / "VToonTrace.ini").unlink()
        state, _names = sync.recover_publication(self.game)
        self.assertEqual(state, "finished")
        self.assertEqual(self.state(), {NAMES[0]: b"NEW " + NAMES[0].encode()})

    def test_ini_the_user_puts_back_while_the_cleaning_is_half_done_does_not_mix_the_versions(self):
        """Opus 63 (2b): the old ini the user kept looked like a way back that had begun, and one file went back to the old version."""
        self.replaced()
        (self.game / (NAMES[0] + ".old")).unlink()  # the cleaning had begun
        (self.game / NAMES[2]).write_bytes(b"OLD " + NAMES[2].encode())  # and the user put the old ini back by hand
        state, _names = sync.recover_publication(self.game)
        self.assertEqual(state, "finished")
        self.assertEqual(self.state(), {NAMES[0]: b"NEW " + NAMES[0].encode(), NAMES[1]: b"NEW " + NAMES[1].encode(), NAMES[2]: b"OLD " + NAMES[2].encode()})

    def test_cleaning_begun_and_file_missing_names_the_files_and_no_mixing(self):
        """The previous copy of the first file is gone: putting the other two back would leave one new file beside two old ones."""
        self.replaced()
        (self.game / (NAMES[0] + ".old")).unlink()
        (self.game / NAMES[1]).unlink()
        before = self.state()
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.recover_publication(self.game)
        self.assertEqual(caught.exception.key, "runtime_recovery_blocked")
        self.assertEqual(self.state(), before)

    def test_previous_copy_that_stays_after_finished_update_does_not_refuse_every_operation(self):
        """Opus 63 (5): the text said to rename the previous copy over the good file, and the next operation answered "undone" over the mixed set."""
        self.replaced()
        real = Path.unlink

        def held(path, missing_ok=False):
            if path.name == NAMES[0] + ".old":
                raise PermissionError("held")
            return real(path, missing_ok=missing_ok)

        with patch.object(Path, "unlink", held):
            state, names = sync.recover_publication(self.game)
        self.assertEqual((state, sorted(names)), ("finished", sorted(NAMES)))
        self.assertEqual((self.game / NAMES[0]).read_bytes(), b"NEW " + NAMES[0].encode())
        self.assertTrue((self.game / (NAMES[0] + sync.STALE_SUFFIX)).is_file())  # out of the way of the next update
        self.assertFalse((self.game / sync.JOURNAL_NAME).exists())

    def test_file_taken_away_and_gone_is_not_lost(self):
        """Opus 63 (4): a removal that is what the update did was told as lost, and the next build promised to make it."""
        sync.write_journal(self.game / sync.JOURNAL_NAME, "swapping", [{"name": NAMES[0], "existed": True, "removal": True, "size": None, "sha256": None}])
        self.assertEqual(sync.recover_publication(self.game), ("undone", []))

    def test_file_that_fails_to_read_before_the_update_does_not_stop_the_journal(self):
        """Opus 63 (9): a file that cannot be described could not be replaced or removed either."""
        (self.game / NAMES[0]).write_bytes(b"OLD")
        with patch.object(sync, "digest", side_effect=PermissionError("held")):
            self.assertEqual(sync.old_description(self.game / NAMES[0]), {"old_size": None, "old_sha256": None})


class SettleWithDataThatCannotBeReadTest(unittest.TestCase):
    def forgotten(self, change):
        """An unfinished avatar without a confirmed bank and without its archive: is it forgotten, once `change` is made to the data and the entry?"""
        world = death.make_world()
        self.addCleanup(world.doCleanups)
        death.fill_the_world(world)
        entries = replacement.registry_entries()
        entries["ig_denise"].update(runtime_id=None, earlier_ids=[], installing=True, char_id=30)  # an id that no bank has
        replacement.write_entries(entries)
        change(world)
        (world.mods / "x64e.rpf").unlink(missing_ok=True)
        replacement.settle_registry()
        return "ig_denise" not in replacement.registry_entries()

    def test_with_readable_data_that_say_nothing_of_the_avatar_the_avatar_is_forgotten(self):
        self.assertTrue(self.forgotten(lambda world: None))

    def test_data_that_fail_to_read_forget_nobody(self):
        """Opus 63 (3): `installed_runtime` does not raise for a corrupted or missing profile file: it says why in `unreadable`."""
        self.assertFalse(self.forgotten(lambda world: (world.game / "VToonTrace_profiles.bin").write_bytes(b"NOT A PROFILE FILE")))
        self.assertFalse(self.forgotten(lambda world: (world.game / "VToonTrace_profiles.bin").unlink()))

    def test_avatar_without_known_id_is_never_forgotten_while_there_are_banks(self):
        def forget_the_id(world):
            entries = replacement.registry_entries()
            entries["ig_denise"]["char_id"] = None
            replacement.write_entries(entries)

        self.assertFalse(self.forgotten(forget_the_id))


class ToolsAfterAudit63Test(unittest.TestCase):
    def test_the_reason_the_tests_did_not_end_reaches_the_suite(self):
        """Opus 63 (7): the suite only knew the summaries that begin with RESULT and the new text began with something else."""
        import test_suite_enhanced_layer as layer
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / "enhanced").mkdir()
        (root / "enhanced" / "mutation_check.py").write_text("import sys\nprint('the tests did not end before the mutations began (timeout)')\nsys.exit(1)\n", encoding="utf8")
        passed, summary, _wrong = layer.run_mutation_guard("reduced", root)
        self.assertFalse(passed)
        self.assertEqual(summary, "the tests did not end before the mutations began (timeout)")

    def test_full_disk_of_windows_is_the_machine_and_not_protection(self):
        """Opus 63 (10): `[WinError 112]` is not `Errno 28`, and a mutation counted as noticed when the disk was full."""
        full = types.SimpleNamespace(returncode=1, stderr="ERROR: test_x (enhanced.test_a.A.test_x)\nOSError: [WinError 112] There is not enough space on the disk\n")
        self.assertEqual(mutation_check.classify(full)[0], "infra")
        self.assertTrue(errno.ENOSPC and os.name)


if __name__ == "__main__":
    contextlib.nullcontext()
    unittest.main()
