"""Audit 62 (Opus): what the fixes of audit 61 got wrong. The journal that said "done", the renewal of the marks of the DLC packs, the marks of the
pending avatars, the recovery that refused for ever, and the checks of the tools that run the tests."""

import contextlib
import errno
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from enhanced import mutation_check
from enhanced import replace_avatar as replacement
from enhanced import runtime_sync as sync
from enhanced import test_runtime_audit61 as audit61
from enhanced import test_runtime_death as death

NAMES = ["VToonTrace_panels.bin", "VToonTrace_normal.bin", "VToonTrace.ini"]


class UpdateFolder(unittest.TestCase):
    """A folder of run-time files with three files the update replaces (the last one is an ini the user edits)."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.game, self.new = self.root / "game", self.root / "new"
        self.game.mkdir()
        self.new.mkdir()
        for name in NAMES:
            (self.new / name).write_bytes(b"NEW " + name.encode())

    def pairs(self):
        return [(self.new / name, self.game / name) for name in NAMES]

    def state(self):
        return {path.name: path.read_bytes() for path in sorted(self.game.iterdir())}

    def leave_old_copies(self, skip=()):
        """What a process that died before deleting the `.old` files leaves: the previous copy of each file beside it."""
        for name in NAMES:
            if name not in skip:
                (self.game / (name + ".old")).write_bytes(b"OLD " + name.encode())

    def update_whose_journal_stays(self):
        """An update that finished and could not delete its journal (a lock of the antivirus: tolerated, the next operation finishes it)."""
        real = Path.unlink

        def held(path, missing_ok=False):
            if path.name == sync.JOURNAL_NAME:
                raise PermissionError("held")
            return real(path, missing_ok=missing_ok)

        with patch.object(Path, "unlink", held):
            sync.publish_all(self.pairs(), os.replace, [], None, self.game / sync.JOURNAL_NAME)


class DoneJournalTest(UpdateFolder):
    def test_ini_the_user_edits_after_the_first_installation_is_not_undone_by_the_next_operation(self):
        """Opus 62 (1), scenario A: the recovery answered "undone" and deleted the data and the plugins of a first installation."""
        self.update_whose_journal_stays()
        (self.game / "VToonTrace.ini").write_bytes(b"THE USER EDITED THIS")
        state, _names = sync.recover_publication(self.game)
        self.assertEqual(state, "finished")
        self.assertEqual(self.state(), {"VToonTrace_panels.bin": b"NEW VToonTrace_panels.bin", "VToonTrace_normal.bin": b"NEW VToonTrace_normal.bin",
                                        "VToonTrace.ini": b"THE USER EDITED THIS"})

    def test_ini_edited_while_the_old_copies_are_half_deleted_still_finishes_the_update(self):
        """Opus 62 (1), scenario B: the files that still had their `.old` went back to the old version and the others stayed new."""
        for name in NAMES:
            (self.game / name).write_bytes(b"OLD " + name.encode())
        self.update_whose_journal_stays()
        self.leave_old_copies(skip=["VToonTrace_panels.bin"])  # the process died after deleting the old copy of this one
        (self.game / "VToonTrace.ini").write_bytes(b"THE USER EDITED THIS")
        state, names = sync.recover_publication(self.game)
        self.assertEqual((state, sorted(names)), ("finished", sorted(NAMES)))  # Opus 62 (13): and the answer names them
        self.assertEqual(self.state(), {"VToonTrace_panels.bin": b"NEW VToonTrace_panels.bin", "VToonTrace_normal.bin": b"NEW VToonTrace_normal.bin",
                                        "VToonTrace.ini": b"THE USER EDITED THIS"})

    def test_update_that_said_done_and_was_being_undone_is_still_undone(self):
        """The evidence that counts: a file that is the old one again."""
        for name in NAMES:
            (self.game / name).write_bytes(b"OLD " + name.encode())
        self.update_whose_journal_stays()
        self.leave_old_copies()
        os.replace(self.game / "VToonTrace_normal.bin.old", self.game / "VToonTrace_normal.bin")  # the rollback had begun
        state, _names = sync.recover_publication(self.game)
        self.assertEqual(state, "undone")
        self.assertEqual(self.state(), {name: b"OLD " + name.encode() for name in NAMES})


class RecoveryJudgesFirstTest(UpdateFolder):
    def leave(self, phase, blocked):
        for name in NAMES[:2]:
            (self.game / name).write_bytes(b"OLD " + name.encode())
            (self.game / (name + ".old")).write_bytes(b"OLD " + name.encode())
        (self.game / NAMES[0]).write_bytes(b"NEW " + NAMES[0].encode())  # swapped: the new file is there, the way back beside it
        (self.game / NAMES[1]).write_bytes(blocked)  # not swapped back and not the new one: somebody put this here
        listing = [{"name": name, "existed": True, "removal": False, "size": len(b"NEW " + name.encode()), "sha256": sync.digest(self.new / name),
                    **sync.old_description(self.game / (name + ".old"))} for name in NAMES[:2]]
        sync.write_journal(self.game / sync.JOURNAL_NAME, phase, listing)

    def test_nothing_is_touched_when_one_way_back_is_blocked(self):
        """Opus 62 (7): the others were put back and then the message said that nothing was changed."""
        self.leave("swapping", b"THE USER PUT THIS ONE")
        before = self.state()
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.recover_publication(self.game)
        self.assertEqual(caught.exception.key, "runtime_recovery_blocked")
        self.assertEqual(self.state(), before)

    def test_old_copy_put_back_by_hand_instead_of_renamed_was_the_old_file(self):
        """Opus 61 (9): the copy made by hand was a refusal for ever; its bytes are the old file's, which the journal can tell."""
        self.leave("swapping", b"OLD " + NAMES[1].encode())
        state, names = sync.recover_publication(self.game)
        self.assertEqual(state, "undone")
        self.assertEqual(sorted(names), sorted(NAMES[:2]))
        self.assertEqual(self.state(), {name: b"OLD " + name.encode() for name in NAMES[:2]})
        self.assertFalse((self.game / sync.JOURNAL_NAME).exists())

    def test_file_that_is_gone_with_no_way_back_is_told_and_does_not_close_the_door_for_ever(self):
        """Opus 62 (5): every operation was refused with the same text, which told to run it again."""
        sync.write_journal(self.game / sync.JOURNAL_NAME, "swapping", [{"name": NAMES[0], "existed": True, "removal": False, "size": 3, "sha256": "0" * 64}])
        self.assertEqual(sync.recover_publication(self.game), ("lost", [NAMES[0]]))
        self.assertEqual(sync.recover_publication(self.game), ("", []))  # nothing left to recover

    def test_copy_that_stays_is_named_and_not_the_installed_file(self):
        """Opus 62 (6): the text said `VToonTrace_panels.bin (a new file: delete it)` and that is the good file."""
        (self.game / NAMES[0]).write_bytes(b"OLD")
        (self.game / (NAMES[0] + ".new")).write_bytes(b"HALF")
        sync.write_journal(self.game / sync.JOURNAL_NAME, "staging", [{"name": NAMES[0], "existed": True, "removal": False, "size": 3, "sha256": "0" * 64}])
        real = Path.unlink

        def held(path, missing_ok=False):
            if path.name.endswith(".bin.new"):
                raise PermissionError("held")
            return real(path, missing_ok=missing_ok)

        with patch.object(Path, "unlink", held), self.assertRaises(sync.RuntimeRefused) as caught:
            sync.recover_publication(self.game)
        text = caught.exception.values["files"]
        self.assertIn("VToonTrace_panels.bin.new (a new file: delete it)", text)
        self.assertNotIn("VToonTrace_panels.bin (a new file", text)

    def test_leftover_new_is_told_for_deleting_not_for_putting_back(self):
        """Opus 62 (16): the text called every leftover the way back of an update."""
        from i18n_catalog_core_layer import CORE_TRANSLATION_CATALOG as catalog
        for language, text in catalog["enhanced.runtime_leftover"].items():
            with self.subTest(language=language):
                self.assertIn(".new", text)
                self.assertIn(".old", text)
        self.assertIn("never finished", catalog["enhanced.runtime_leftover"]["en"])


class PackMarksOfTheRestoreTest(audit61.RestoreWorld):
    def test_pack_put_back_by_hand_is_not_made_restored_by_the_restore_of_another_avatar(self):
        """Opus 62 (2): the renewal marked every avatar that was leaving, and the avatar whose pack was modded again looked restored."""
        self.install("player_zero", "player_two")
        with self.in_the_pack("player_zero"):
            replacement.restore_peds(False, "player_zero", False)
        self.dlc.write_bytes(b"THE MODDED PACK, PUT BACK BY HAND")
        self.assertEqual(self.restored(), set())
        with self.in_the_pack("player_two"):
            replacement.restore_peds(False, "player_two", False)
        self.assertNotIn("player_zero", self.restored())
        self.assertIn("player_zero", replacement.installed_registry())

    def test_pack_that_failed_to_swap_does_not_become_the_pack_the_avatar_was_restored_in(self):
        """Opus 62 (3): the mark `old|new` of a pack that then failed to swap accepted the modded file and the avatar looked restored."""
        second = self.mods / "update" / "x64" / "dlcpacks" / "mpPatchesNG2" / "dlc.rpf"
        original_second = self.game / "update" / "x64" / "dlcpacks" / "mpPatchesNG2" / "dlc.rpf"
        for path, data in ((second, b"MODDED PACK TWO"), (original_second, b"ORIGINAL PACK TWO")):
            path.parent.mkdir(parents=True)
            path.write_bytes(data)
        nested = "models/cdimages/streamedpeds_players.rpf"

        def both(peds):
            return {self.original_dlc: {nested: ["player_two/x.ydd"]}, original_second: {nested: ["player_two/y.ydd"]}} if "player_two" in peds else {}

        self.install("player_two")
        real = replacement.install_staged

        def refuse_the_second(target, staged):
            if "mpPatchesNG2" in str(target):
                raise PermissionError("the pack is in use")
            real(target, staged)

        with patch.object(replacement, "find_dlc_overrides", both):
            replacement.restore_peds(False, "player_two", False)
            self.assertEqual(self.restored(), {"player_two"})
            self.dlc.write_bytes(b"MODDED AGAIN ONE")
            second.write_bytes(b"MODDED AGAIN TWO")  # both put back by hand
            self.assertEqual(self.restored(), set())
            with patch.object(replacement, "install_staged", refuse_the_second), self.assertRaises(PermissionError):
                replacement.restore_peds(False, "player_two", False)
            self.assertNotIn("player_two", self.restored())  # the second pack is still the modded one
            self.assertIn("player_two", replacement.installed_registry())
            self.assertEqual(replacement.restore_peds(False, "player_two", False), 0)  # and the next restore does what is left
        self.assertEqual(self.restored(), {"player_two"})
        self.assertEqual(second.read_bytes(), b"RESTORED ARCHIVE")

    def test_restore_of_another_avatar_leaves_the_mark_of_pending_avatar_alone(self):
        """Opus 62 (4): the mark of a pending avatar whose archive was away for a while was written again as nothing, and it looked installed."""
        self.install("ig_denise", "player_two")
        replacement.restore_peds(False, "player_two", False)
        mark = replacement.registry_entries()["player_two"]["restored_with"]
        self.assertTrue(mark)
        (self.mods / "x64v.rpf").rename(self.mods / "x64v.away")
        replacement.restore_peds(False, "ig_denise", False)
        self.assertEqual(replacement.registry_entries()["player_two"]["restored_with"], mark)
        (self.mods / "x64v.away").rename(self.mods / "x64v.rpf")
        self.assertIn("player_two", self.restored())


class SettleAndEarlyCheckTest(unittest.TestCase):
    def test_avatar_whose_bank_is_in_the_data_stays_even_when_the_registry_never_confirmed_the_bank(self):
        """Opus 62 (9): an avatar with no confirmed bank (a registry made before the ids were kept) was forgotten with its archive, and its bank had no owner."""
        world = death.make_world()
        self.addCleanup(world.doCleanups)
        death.fill_the_world(world)
        for char_id, forgotten in ((death.IDS["ig_denise"], False), (30, True)):
            with self.subTest(char_id=char_id):
                entries = replacement.registry_entries()
                entries["ig_denise"].update(runtime_id=None, earlier_ids=[], char_id=char_id, installing=True)
                replacement.write_entries(entries)
                (world.mods / "x64e.rpf").unlink(missing_ok=True)
                replacement.settle_registry()
                self.assertEqual("ig_denise" not in replacement.registry_entries(), forgotten)
                (world.mods / "x64e.rpf").write_bytes(b"BACK")

    def test_the_game_is_looked_at_again_when_the_lock_is_finally_taken(self):
        """Opus 62 (11): the wait for the lock may last an hour, and the game may have been opened during it."""
        calls, touched = [], []

        def closed():
            calls.append(1)
            if len(calls) == 2:
                raise SystemExit(1)

        with patch.object(replacement, "check_game_closed", closed), patch.object(replacement, "check_runtime_root"), \
                patch.object(replacement, "clear_temporaries", lambda: touched.append("clear")), patch.object(replacement, "recover_runtime", lambda: touched.append("recover")), \
                patch.object(replacement, "locked", contextlib.nullcontext), contextlib.redirect_stdout(tempfile.TemporaryFile("w+")):
            with self.assertRaises(SystemExit):
                replacement.early_preflight(None, ["ig_denise"])
        self.assertEqual(touched, [])


class ToolsThatRunTheTestsTest(unittest.TestCase):
    def test_the_legend_of_the_guard_is_not_read_as_problem_and_problem_line_is(self):
        """Opus 62 (12): the legend names the marks, and a green suite showed two of its lines as failures."""
        import test_suite_enhanced_layer as layer
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / "enhanced").mkdir()
        script = ("print(' Each item breaks ONE protection. [PROBLEM] = nobody noticed; [SCRIPT] = rewrite the case;')\n"
                  "print(' [INFRA] = the run itself failed.')\n"
                  "print(' [ 1/2] [OK]       one')\nprint(' [ 2/2] [INFRA]    two  -> timeout')\n"
                  "print('\\n RESULT: 1 protections covered, 0 without a test, 0 cases, 1 runs that failed by themselves (1 s)')\nimport sys\nsys.exit(1)\n")
        (root / "enhanced" / "mutation_check.py").write_text(script, encoding="utf8")
        passed, _summary, wrong = layer.run_mutation_guard("reduced", root)
        self.assertFalse(passed)
        self.assertEqual(wrong, ["[INFRA]    two  -> timeout"])

    def test_tests_that_time_out_before_the_mutations_stop_the_check_with_reason(self):
        """Opus 62 (15): the timeout of the baseline was a traceback."""
        with patch.dict(os.environ):
            os.environ.pop("VRC2GTAV_MUTATIONS_RUNNING", None)  # the workers of the check have it set: this test is the check itself
            with patch.object(mutation_check, "related_modules", lambda: ["enhanced.test_x"]), patch.object(mutation_check, "make_copy", lambda base, index: Path(base)), \
                    patch.object(mutation_check, "run_tests", side_effect=subprocess.TimeoutExpired("python", 1)), contextlib.redirect_stdout(tempfile.TemporaryFile("w+")):
                fine, summary, wrong = mutation_check.check("full", "en", workers=1, only={0})
        self.assertFalse(fine)
        self.assertIn("did not end before the mutations", summary)

    def test_only_the_room_and_the_memory_of_the_machine_are_not_the_code(self):
        """Opus 62 (14): a file held by another process may be the very protection a mutation removes."""
        import types
        held = types.SimpleNamespace(returncode=1, stderr="ERROR: test_x (enhanced.test_a.A.test_x)\nPermissionError: [WinError 32] the file is in use\n")
        self.assertEqual(mutation_check.classify(held)[0], "noticed")
        full = types.SimpleNamespace(returncode=1, stderr="ERROR: test_x (enhanced.test_a.A.test_x)\nOSError: [Errno %d] No space left on device\n" % errno.ENOSPC)
        self.assertEqual(mutation_check.classify(full)[0], "infra")

    def test_the_processes_of_the_death_test_make_their_temporary_folders_inside_its_own(self):
        """Opus 62 (8): every run left 148 folders in the temporary folder of the system."""
        seen = {}

        def fake(command, **keywords):
            seen.update(keywords["env"])
            return subprocess.CompletedProcess(command, 0, "", "")

        with tempfile.TemporaryDirectory() as folder, patch.object(death.subprocess, "run", fake):
            death.child("die", folder, 1, "restore", temporary=folder)
        self.assertEqual({seen[name] for name in ("TEMP", "TMP", "TMPDIR")}, {str(folder)})
        self.assertTrue(sys.executable)


if __name__ == "__main__":
    unittest.main()
