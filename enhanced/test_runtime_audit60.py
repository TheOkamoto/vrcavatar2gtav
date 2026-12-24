"""Audit 60 (Codex and Opus): what an interrupted operation leaves for the next one, the order of what an operation does first, the locks of the
folders it works in, file identities, the manifest of the plugins, and the checks of the generated data that were not tied down."""

import contextlib
import errno
import json
import os
import struct
import sys
import tempfile
import time
import unittest
import zlib
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from enhanced import plugin_manifest
from enhanced import replace_avatar as replacement
from enhanced import runtime_sync as sync
from enhanced import test_runtime_sync as sync_test
from enhanced.test_runtime_audit59b import blank_fur
from enhanced.test_runtime_interruptions import Killed
from enhanced.test_runtime_plan import PlanFixture
from enhanced.test_runtime_recovery import InstallFixture


class PendingAndUnfinishedTest(InstallFixture):
    """Codex 60 (4), Opus 60 (1), (9), (11): `installing` wins over `leaving`, and what was never installed is not remembered."""

    def pending_then_rebuilt_and_interrupted(self):
        self.make_package("player_two")
        self.install("player_two")
        replacement.remember(["player_two"], leaving=True)  # restored, its cleanup pending
        with patch.object(replacement, "install_dlc_packs", side_effect=OSError("the pack is in use")), self.assertRaises(OSError):
            replacement.replace(["player_two"], packages=self.export("player_two"))

    def test_avatar_restored_and_then_rebuilt_is_installed_and_unfinished_not_restored(self):
        self.pending_then_rebuilt_and_interrupted()
        entry = replacement.registry_entries()["player_two"]
        self.assertTrue(entry["installing"])
        self.assertFalse(entry["leaving"])
        self.assertEqual(replacement.restored(replacement.registry_entries()), set())  # a restore does not skip it as "already restored"
        self.assertIn("player_two", replacement.installed_registry())

    def test_build_of_another_avatar_does_not_step_on_over_that_avatar_and_does_not_forget_item(self):
        self.pending_then_rebuilt_and_interrupted()
        self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), "refused")
        self.assertIn("did not finish", self.output.getvalue())
        self.assertIn("player_two", replacement.registry_entries())

    def test_the_plan_names_unfinished_avatar_whatever_else_the_registry_says_of_item(self):
        """Codex 60 (4): it was skipped when the registry also listed it as restored, because only the installed ones were looked at."""
        self.make_package("ig_denise")
        self.install("player_two")
        replacement.remember(["player_two"], leaving=True, installing=True)  # the contradiction: restored AND unfinished
        _entries, problems = replacement.runtime_plan(self.npcs, {"ig_denise"}, recorded={})
        self.assertEqual(problems["unfinished"], ["player_two"])

    def test_installation_whose_archive_never_arrived_is_not_remembered_and_one_whose_archive_is_there_stays(self):
        """Opus 60 (9): `x64v.rpf` missing, and the build of the next avatar refused as if the originals had come back."""
        self.install("player_two")  # the archive is there
        replacement.remember(["player_two"], installing=True)
        replacement.remember(["ig_denise"], ids={"ig_denise": 12}, installing=True)  # the archive of this one never arrived (the process died before the first swap); its id was told first, as an installation does
        with replacement.operation():
            pass
        entries = replacement.registry_entries()
        self.assertNotIn("ig_denise", entries)
        self.assertIn("player_two", entries)

    def test_the_command_without_packages_does_not_build_over_unfinished_installation_either(self):
        """Opus 60 (11)."""
        self.install("player_two")
        replacement.remember(["player_two"], installing=True)
        with contextlib.redirect_stdout(self.output), self.assertRaises(SystemExit):
            replacement.replace(["ig_denise"], packages=None)
        self.assertIn("player_two", self.output.getvalue())

    def test_banks_that_appear_in_the_data_while_the_backups_are_made_stop_the_build(self):
        """Codex 60 (9) A: the bank was dropped by the publication, without the refusal an unknown bank gets at the start."""
        self.make_package("player_zero")
        self.assertEqual(self.build(["player_zero"], self.export("player_zero")), 0)

        def backups_while_bank_is_added(archives, runtime=()):
            sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [self.char_ids["player_zero"], 30])

        with patch.object(replacement, "save_backups", backups_while_bank_is_added):
            self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), "refused")
        self.assertIn("char id 30", self.output.getvalue())


class OperationOrderTest(InstallFixture):
    """Codex 60 (3), (11), Opus 60 (2), (4), (13): the game and the folder are checked before anything is recovered, and what was left is recovered
    before the checks that read the installed data."""

    def leave_update_half_way(self):
        (self.game / "VToonTrace.txt").write_text("HALF NEW")
        (self.game / "VToonTrace.txt.old").write_text("OLD")
        half = (self.game / "VToonTrace.txt").read_bytes()
        sync.write_journal(self.game / sync.JOURNAL_NAME, "swapping", [{"name": "VToonTrace.txt", "existed": True, "removal": False, "size": len(half),
                                                                       "sha256": sync.digest(self.game / "VToonTrace.txt")}])

    def test_operation_does_not_touch_what_was_left_while_the_game_is_open(self):
        self.leave_update_half_way()
        with patch.object(replacement, "game_is_running", return_value=True), contextlib.redirect_stdout(self.output):
            with self.assertRaises(SystemExit):
                with replacement.operation():
                    pass
        self.assertTrue((self.game / "VToonTrace.txt.old").is_file())
        self.assertTrue((self.game / sync.JOURNAL_NAME).is_file())
        self.assertEqual((self.game / "VToonTrace.txt").read_text(), "HALF NEW")

    def test_operation_in_mods_folder_that_is_copy_does_not_touch_the_folder_of_the_real_game(self):
        self.leave_update_half_way()
        copy = self.game / "mods_test"
        copy.mkdir()
        with patch.object(replacement, "MODS", copy), patch.dict(os.environ, {"VRC2GTAV_ENHANCED_RUNTIME_DIR": ""}), contextlib.redirect_stdout(self.output):
            with self.assertRaises(SystemExit):
                with replacement.operation():
                    pass
        self.assertTrue((self.game / "VToonTrace.txt.old").is_file())
        self.assertTrue((self.game / sync.JOURNAL_NAME).is_file())

    def test_the_early_check_recovers_update_killed_build_left_instead_of_refusing_item(self):
        """The first installation that died after the data and before the profile file: the next build used to be refused for data without a profile."""
        self.make_package("ig_denise")
        self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), 0)
        profiles = self.game / "VToonTrace_profiles.bin"
        profile_bytes = profiles.read_bytes()
        profiles.replace(self.game / "VToonTrace_profiles.bin.old")  # swapped aside, the new one never arrived
        sync.write_journal(self.game / sync.JOURNAL_NAME, "swapping", [{"name": "VToonTrace_profiles.bin", "existed": True, "removal": False, "size": 9, "sha256": "0" * 64}])
        with patch.object(replacement, "check_room_for_batch", lambda *args, **keywords: None):
            replacement.early_preflight(None, ["ig_denise"])  # no refusal
        self.assertEqual(profiles.read_bytes(), profile_bytes)
        self.assertFalse((self.game / sync.JOURNAL_NAME).exists())

    def test_two_mods_folders_that_share_one_run_time_folder_are_not_two_operations_at_once(self):
        """Codex 60 (README): the lock of the mods folder is not the lock of the folder both of them publish into."""
        other = self.game / "other_mods"
        other.mkdir()
        with replacement.locked():
            with patch.object(replacement, "MODS", other), patch.dict(os.environ, {"VRC2GTAV_ENHANCED_RUNTIME_DIR": str(self.game)}), contextlib.redirect_stdout(self.output):
                with self.assertRaises(SystemExit):
                    with replacement.locked():
                        pass
        self.assertIn("Another operation", self.output.getvalue())
        with replacement.locked():  # and both are free again
            pass

    def test_folder_of_the_users_that_looks_like_the_run_folder_is_never_removed(self):
        """Codex 60 (20): `run_<pid>` without the builder's mark was removed at the start of the operation."""
        mine = replacement.WORK / f"run_{os.getpid()}"
        mine.mkdir(parents=True)
        (mine / "notes.txt").write_text("the user's")
        with replacement.operation() as folder:
            self.assertEqual(folder.name, f"run_{os.getpid()}_2")
        self.assertEqual((mine / "notes.txt").read_text(), "the user's")


class FileIdentityTest(unittest.TestCase):
    def test_two_files_with_the_same_size_and_time_are_two_files_and_moved_file_is_the_same_one(self):
        """Codex 60 (16): size and time of change were taken for the identity of a file."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        first, second = Path(folder.name) / "first.bin", Path(folder.name) / "second.bin"
        first.write_bytes(b"ONE")
        second.write_bytes(b"TWO")
        stat = first.stat()
        os.utime(second, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        self.assertNotEqual(replacement.file_identity(first), replacement.file_identity(second))
        before = replacement.file_identity(first)
        first.replace(Path(folder.name) / "moved.bin")
        self.assertEqual(replacement.file_identity(Path(folder.name) / "moved.bin"), before)  # what the swap leaves is what was predicted

    def test_file_that_cannot_get_read_is_not_file_that_is_not_there(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "locked.bin"
        path.write_bytes(b"x")
        self.assertIsNone(replacement.file_identity(Path(folder.name) / "absent.bin"))
        with patch.object(Path, "stat", side_effect=PermissionError(errno.EACCES, "denied")):
            self.assertTrue(replacement.file_identity(path).startswith("unreadable"))


class EarlierIdsTest(PlanFixture):
    def test_id_that_was_never_in_the_data_is_not_remembered_as_one_that_may_stay(self):
        """Opus 60 (12): with no bank held, the old id of the package was not in the data."""
        self.install("player_zero")
        replacement.remember(["player_zero"], runtime_ids={"player_zero": 0})
        replacement.remember(["player_zero"], ids={"player_zero": 17})
        self.assertEqual(replacement.registry_entries()["player_zero"]["earlier_ids"], [])

    def test_confirmed_removal_forgets_the_ids_the_data_may_have_held(self):
        """Codex 60 (17)."""
        self.install("player_zero")
        first = self.char_ids["player_zero"]
        replacement.remember(["player_zero"], ids={"player_zero": 17})
        replacement.remember(["player_zero"], ids={"player_zero": 19})
        self.assertEqual(replacement.registry_entries()["player_zero"]["earlier_ids"], [17])
        (self.mods / "x64v.rpf").unlink()  # the archive went away, the data are made again without its bank
        replacement.confirm_runtime({}, replacement.leaving_peds())
        entry = replacement.registry_entries()["player_zero"]
        self.assertEqual((entry["runtime_id"], entry["earlier_ids"]), (0, []))
        self.assertNotIn(first, replacement.known_runtime_ids().get("player_zero", set()))


class PhysbonesAsThePluginReadsTest(unittest.TestCase):
    INSTALLED = ("[General]\ntarget_ped_model = player_zero\n\n[Chain_custom]\nmodel = ig_denise\nmodel = player_zero\nbone = mine\n")

    def test_the_avatars_the_installed_chains_speak_of_are_the_last_model_of_each_section(self):
        """Codex 60 (21) A: the first `model` was counted and the build of player_zero was refused for ig_denise."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        (Path(folder.name) / "GTAVPhysBones.ini").write_text(self.INSTALLED, "utf-8")
        self.assertEqual(sync.installed_runtime(Path(folder.name))["models"], {"player_zero"})

    def test_the_last_target_ped_model_of_the_general_section_is_the_one_that_counts(self):
        self.assertEqual(sync.key_value("target_ped_model = a\ntarget_ped_model = b\n", "target_ped_model"), "b")

    def test_custom_chain_of_avatar_that_stays_survives_even_when_its_new_package_has_no_chains(self):
        """Codex 60 (21) B."""
        merged = sync.merge_physbones(["[General]\ntarget_ped_model = \n"], self.INSTALLED, staying={"player_zero"})
        self.assertIn("[Chain_custom]", merged)
        self.assertIn("bone = mine", merged)
        gone = sync.merge_physbones(["[General]\ntarget_ped_model = \n"], self.INSTALLED, staying=set())
        self.assertNotIn("bone = mine", gone)


class ManifestOfThePluginsTest(PlanFixture):
    def setUp(self):
        super().setUp()
        self.plugins.mkdir()
        for name in sync.PLUGINS:
            (self.plugins / name).write_bytes(name.encode() + b" approved")
        files = {name: {"sha256": sync.digest(self.plugins / name), "size": 1} for name in sync.PLUGINS}
        (self.plugins / sync.PLUGIN_MANIFEST).write_text(json.dumps({"format": {"magic": sync.PROFILE_MAGIC, "fields": sync.PROFILE_FIELDS, "slots": sync.PROFILE_SLOTS,
                                                                                "max_banks": sync.MAX_AVATARS}, "files": files, "sources": {}}))
        self.make_package("player_zero")

    def test_the_check_hands_over_the_approved_hashes_and_folder_without_manifest_has_none(self):
        approved = sync.check_plugins(self.plugins, require_manifest=True)
        self.assertEqual(approved, {name: sync.digest(self.plugins / name) for name in sync.PLUGINS})
        (self.plugins / sync.PLUGIN_MANIFEST).unlink()
        self.assertEqual(sync.check_plugins(self.plugins), {})

    def test_manifest_that_vanishes_while_the_data_are_made_does_not_switch_the_check_off(self):
        """Codex 60 (12): the manifest was read again after the generation, found nothing, and the plugin that was swapped went in."""
        def generate_then_swap_and_remove(entries, scratch):
            (self.plugins / "VToonTrace.asi").write_bytes(b"NOT CHECKED")
            (self.plugins / sync.PLUGIN_MANIFEST).unlink()
            return sync_test.fake_generate(entries, scratch)

        with self.assertRaises(sync.RuntimeRefused):
            sync.prepare(self.game, [("player_zero", self.npcs / "player_zero")], self.plugins, generate=generate_then_swap_and_remove,
                         ids_of=sync_test.ids_of, require_manifest=True)


class UpdateOfThePluginsIsOneSwapTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.build, self.release = self.root / "build", self.root / "release"
        self.build.mkdir()
        self.release.mkdir()
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(plugin_manifest, "source_trees", lambda repo=None: {"enhanced/vtoon": "tree"}))
        stack.enter_context(patch.object(plugin_manifest, "dirty_sources", lambda repo=None: []))
        stack.enter_context(patch.dict(os.environ))
        for name in plugin_manifest.BUILD_VARIABLES:
            os.environ.pop(name, None)
        for name in sync.PLUGINS:
            plugin_manifest.begin(self.build / name, build_id="1")
            (self.build / name).write_bytes(name.encode() + b" compiled")
            plugin_manifest.stamp(self.build / name, build_id="1")

    def folder_state(self):
        return {path.name: path.read_bytes() for path in sorted(self.release.iterdir())}

    def test_failure_in_the_middle_leaves_the_plugins_and_the_manifest_as_they_were(self):
        """Codex 60 (19): one plugin new, the other and the manifest old, and a `.new` left."""
        plugin_manifest.update(self.build, self.release)
        for name in sync.PLUGINS:
            (self.build / name).write_bytes(name.encode() + b" newer")
            plugin_manifest.begin(self.build / name, build_id="2")
            (self.build / name).write_bytes(name.encode() + b" newer, compiled")
            os.utime(self.build / name, ns=(1, time.time_ns() + 5_000_000_000))
            plugin_manifest.stamp(self.build / name, build_id="2")
        before = self.folder_state()
        real = os.replace
        calls = []

        def second_swap_fails(source, target):
            calls.append(1)
            if len(calls) == 4:  # the second plugin is swapped in
                raise OSError("the antivirus holds the file")
            real(source, target)

        with patch.object(plugin_manifest.os, "replace", second_swap_fails), self.assertRaises(OSError):
            plugin_manifest.update(self.build, self.release)
        self.assertEqual(self.folder_state(), before)  # no .new, no .old, nothing new

    def test_begin_and_stamp_need_the_build_id_the_scripts_give_them(self):
        for command in ("begin", "stamp"):
            with self.subTest(command=command), contextlib.redirect_stderr(StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    plugin_manifest.main([command, str(self.build / "VToonTrace.asi")])
                self.assertEqual(caught.exception.code, 2)

    def test_the_build_scripts_build_one_at_time_in_their_folder(self):
        """Codex 60 (13): both builds write in `staging\\enhanced_vtoon` and a second one wrote over the files of the first."""
        for bat in ("vtoon/build_trace.bat", "asi/build_physbones.bat"):
            with self.subTest(bat=bat):
                text = (Path(__file__).parent / bat).read_text("utf-8")
                self.assertIn('mkdir "%out%\\.build.lock" 2>nul || goto busy', text)
                self.assertLess(text.index(".build.lock"), text.index("plugin_manifest.py"))  # before `begin`
                self.assertEqual(text.count('rmdir "%out%\\.build.lock"'), 2)  # at the end and when it fails, and never on the way to `busy`
                self.assertLess(text.index(":busy"), len(text))
                self.assertNotIn("rmdir", text[text.index(":busy"):])


class FurMipmapsAndChecksumTest(unittest.TestCase):
    """Codex 60 (23): what the plugin's ValidateFur checks about the mipmaps, and the blocks of the CRC, were not tied down."""

    def problem(self, data, banks=1):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "VToonTrace_fur.bin"
        path.write_bytes(data)
        return sync.fur_problem(path, banks)

    def with_mips(self, offset_of_mips, slices=5, extra=0):
        data = bytearray(blank_fur(slices=slices, mips=1) + bytes(extra))
        struct.pack_into("<I", data, 64 + 12, offset_of_mips)
        return bytes(data)

    def test_the_mipmaps_must_stay_aligned_after_the_slices_and_inside_the_file(self):
        slice_bytes = 512 * 512 * 4
        after_the_slices = 512 + 5 * slice_bytes
        self.assertEqual(self.problem(self.with_mips(after_the_slices)), "")
        self.assertNotEqual(self.problem(self.with_mips(after_the_slices + 2)), "")  # not aligned to four bytes
        self.assertNotEqual(self.problem(self.with_mips(after_the_slices - 4)), "")  # inside the slices
        self.assertNotEqual(self.problem(self.with_mips(after_the_slices + 4)), "")  # the last chain runs past the end of the file

    def test_bank_without_slices_must_have_no_description_and_one_with_slices_needs_the_header_to_say_what_happened(self):
        data = bytearray(blank_fur(banks=2))
        struct.pack_into("<4I", data, 64 + 16, 512, 0, 9, 0)  # the second bank: no slices and an offset
        self.assertNotEqual(self.problem(bytes(data), banks=2), "")

    def test_the_crc_is_made_in_blocks_never_in_one_read(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "big.bin"
        data = os.urandom((1 << 20) * 2 + 77)
        path.write_bytes(data)
        sizes = []
        real = zlib.crc32
        with patch.object(sync.zlib, "crc32", lambda block, value=0: sizes.append(len(block)) or real(block, value)):
            self.assertEqual(sync.crc32_of(path), real(data) & 0xFFFFFFFF)
        self.assertGreater(len(sizes), 1)
        self.assertLessEqual(max(sizes), 1 << 20)


class LockReminderTest(PlanFixture):
    def test_the_wait_says_what_happened_once_minute_not_more_and_not_less(self):
        """Codex 60 (23): a reminder every five seconds passed the test that asked for three messages."""
        first = replacement.take_lock()
        clock = [0.0]

        def nap(seconds):
            clock[0] += 31.0
            if clock[0] > 170:
                replacement.release_lock(first)

        with patch.object(replacement.time, "monotonic", lambda: clock[0]), patch.object(replacement.time, "sleep", nap), contextlib.redirect_stdout(self.output):
            replacement.release_lock(replacement.take_lock(wait=3600))
        self.assertEqual(self.output.getvalue().count("waiting for it to finish"), 3)  # at 0, at 62 and at 124 seconds


class ThePlanThatKillsItselfTest(unittest.TestCase):
    def test_the_check_does_not_start_in_copy_that_has_its_own_check_running(self):
        """The first version started itself again from the tests its workers ran: hundreds of processes and 22 GB."""
        with patch.dict(os.environ, {"VRC2GTAV_MUTATIONS_RUNNING": "1"}):
            from enhanced import mutation_check
            fine, summary, wrong = mutation_check.check("full", "en")
        self.assertFalse(fine)


if __name__ == "__main__":
    unittest.main()
