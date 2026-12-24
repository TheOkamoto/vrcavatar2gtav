"""The rest of the audit 59 (Codex and Opus): the pack folders of a new mods folder, the names and ids of the registry, the lock, what a killed
operation leaves, the space it asks for, the fur file the plugin accepts, the chains of the user's own, the plugins and their stamps, and
what a cleanup removes."""

import contextlib
import errno
import json
import os
import struct
import tempfile
import unittest
import zlib
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from enhanced import clean_runtime
from enhanced import plugin_manifest
from enhanced import replace_avatar as replacement
from enhanced import runtime_sync as sync
from enhanced import test_runtime_sync as sync_test
from enhanced.test_runtime_audit58 import CleanRuntimeHardeningTest
from enhanced.test_runtime_hardening import compile_again
from enhanced.test_runtime_plan import PlanFixture
from enhanced.test_runtime_recovery import InstallFixture, RecoveryFixture, write_fake_archive

REAL_STAGE_ARCHIVE, REAL_INSTALL_STAGED = replacement.stage_archive, replacement.install_staged
REAL_STAGE_DLC, REAL_INSTALL_DLC = replacement.stage_dlc_packs, replacement.install_dlc_packs


class PackFolderTest(InstallFixture):
    """Codex 59 (1), Opus 59 (1): a mods folder that is new has no folder for the DLC pack, and the packing was made inside it."""

    def setUp(self):
        super().setUp()
        enter = self.patches.enter_context
        self.pack = self.mods / "update" / "x64" / "dlcpacks" / "mpPatchesNG" / "dlc.rpf"
        enter(patch.object(replacement, "build_rpf7_open_streaming", write_fake_archive))
        enter(patch.object(replacement, "stage_archive", REAL_STAGE_ARCHIVE))
        enter(patch.object(replacement, "install_staged", REAL_INSTALL_STAGED))
        enter(patch.object(replacement, "stage_dlc_packs", REAL_STAGE_DLC))
        enter(patch.object(replacement, "install_dlc_packs", REAL_INSTALL_DLC))
        enter(patch.object(replacement, "build_dlc_packs", self.built_packs))

    def built_packs(self, peds, samples, report=None, overrides=None, low=88.0, high=92.0):
        outer = self.root / "dlc_outer"
        outer.mkdir(exist_ok=True)
        (outer / "dlc.txt").write_text("the pack")
        return [(self.pack, outer, self.root / "dlc_work")]

    def test_the_pack_is_packed_and_installed_where_no_folder_exists_yet(self):
        self.assertFalse(self.pack.parent.exists())
        self.assertEqual(self.build(["player_two"], self.export("player_two")), 0)
        self.assertEqual(self.pack.read_bytes(), b"RESTORED ARCHIVE")
        self.assertEqual(list(self.pack.parent.iterdir()), [self.pack])  # the folder of the packing is gone

    def test_what_stage_archive_makes_is_gone_when_the_stack_closes_and_carries_the_mark(self):
        folder = self.root / "packed"
        folder.mkdir()
        with contextlib.ExitStack() as stack:
            output = replacement.stage_archive(self.pack, folder, stack)
            self.assertTrue(output.is_file())
            self.assertTrue((output.parent / sync.OWNER_MARK).is_file())
        self.assertFalse(output.parent.exists())


class RegistrySchemaTest(PlanFixture):
    def write(self, data):
        (self.mods / "vrc2gtav_peds.json").write_text(json.dumps(data))

    def test_names_the_builder_would_not_install_are_refused_in_every_format(self):
        """Codex 59 (13)."""
        for data in ({"ig_bad/name": {"char_id": 17}}, ["ig_bad/name"], {"player_zero": 1, "notaped": None}, {"ig_x y": {}}):
            with self.subTest(data=data):
                self.write(data)
                self.assertIn("registry", self.refused(replacement.registry_entries))
                self.output.truncate(0), self.output.seek(0)

    def test_the_new_fields_are_judged_like_the_old_ones(self):
        for entry in ({"installing": "false"}, {"restored_packs": ["a"]}, {"restored_packs": {"a": 1}}, {"earlier_ids": [0]}, {"earlier_ids": "7"}, {"earlier_ids": [True]}):
            with self.subTest(entry=entry):
                self.write({"player_zero": entry})
                self.assertIn("registry", self.refused(replacement.registry_entries))
                self.output.truncate(0), self.output.seek(0)

    def test_null_for_field_that_is_not_optional_is_the_blank_value(self):
        self.write({"player_zero": {"installing": None, "restored_packs": None, "earlier_ids": None, "leaving": None}})
        entry = replacement.registry_entries()["player_zero"]
        self.assertEqual((entry["installing"], entry["restored_packs"], entry["earlier_ids"], entry["leaving"]), (False, {}, [], False))

    def test_registry_of_earlier_version_reads_with_the_new_fields_blank(self):
        self.write({"player_zero": {"fingerprint": "v2:x", "char_id": 4, "runtime_id": 4, "leaving": False, "restored_with": None}})
        entry = replacement.registry_entries()["player_zero"]
        self.assertEqual((entry["installing"], entry["restored_packs"], entry["earlier_ids"]), (False, {}, []))


class BankOwnershipTest(PlanFixture):
    """Codex 59 (6), (7): an avatar owns one bank, and every id it may have had is remembered until a sync confirms the one it has."""

    def test_one_avatar_does_not_explain_two_banks(self):
        self.assertEqual(sync.unexplained_banks({10, 17}, {"player_zero": {10, 17}}), [17])  # one of them is nobody's
        self.assertEqual(sync.unexplained_banks({10, 17}, {"player_zero": {10, 17}, "player_one": {17}}), [])
        self.assertEqual(sync.unexplained_banks({10, 17, 20}, {"a_ped": {10, 17}, "b_ped": {10}}), [20])
        self.assertEqual(sync.unexplained_banks({10}, {"player_zero": {10, 17}}), [])

    def test_data_that_hold_both_ids_of_single_avatar_are_refused_at_the_restore_and_at_the_build(self):
        self.install("player_zero")
        replacement.remember(["player_zero"], ids={"player_zero": 17})  # rebuilt with another id, the update never confirmed: 10 or 17
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [self.char_ids["player_zero"], 17])
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.check_covered(self.game, ["player_zero"], {"player_zero": 17}, known_ids=replacement.known_runtime_ids())
        self.assertIn("char id", caught.exception.values["names"])

    def test_the_third_id_is_remembered_with_the_two_before_item(self):
        self.install("player_zero")
        first = self.char_ids["player_zero"]
        replacement.remember(["player_zero"], ids={"player_zero": 17})
        replacement.remember(["player_zero"], ids={"player_zero": 19})
        self.assertEqual(replacement.known_runtime_ids()["player_zero"], {first, 17, 19})
        replacement.confirm_runtime({"player_zero": 19}, set())
        self.assertEqual(replacement.known_runtime_ids()["player_zero"], {19})

    def test_the_build_that_follows_two_failed_updates_is_not_refused_for_the_bank_in_the_data(self):
        self.install("player_zero")
        replacement.remember(["player_zero"], ids={"player_zero": 17})
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [17])  # the first update published its data and died
        replacement.remember(["player_zero"], ids={"player_zero": 19})  # the second one died before it published anything
        replacement.precheck_runtime(None, ["player_zero"], "early")  # the bank 17 has its owner

    def test_data_published_for_id_the_registry_did_not_hold_have_owner_before_the_confirmation(self):
        """Codex 59 (7): `announce_runtime` kept the old id as the only one."""
        self.install("player_zero")
        replacement.remember(["player_zero"], runtime_ids={"player_zero": 0})
        replacement.announce_runtime({"player_zero": 17})
        entry = replacement.registry_entries()["player_zero"]
        self.assertEqual(entry["char_id"], 17)
        self.assertIsNone(entry["runtime_id"])
        self.assertIn(17, replacement.known_runtime_ids()["player_zero"])


class LeavingIsOneThingTest(PlanFixture):
    """Codex 59 (3): every place that reads `leaving` reads what `restored` says."""

    def setUp(self):
        super().setUp()
        self.install("player_zero", "ig_denise")
        replacement.remember(["player_zero"], leaving=True)
        (self.mods / "x64v.rpf").write_bytes(b"A MODDED ARCHIVE PUT BACK BY HAND")  # the restore was undone

    def test_the_cleanup_does_not_forget_avatar_whose_archive_came_back(self):
        kept = clean_runtime.reconcile_registry(replacement.registry_entries())
        self.assertEqual(sorted(kept), ["ig_denise", "player_zero"])
        self.assertFalse(kept["player_zero"]["leaving"])
        self.assertEqual(kept["player_zero"]["runtime_id"], 0)

    def test_the_cleanup_forgets_the_avatar_that_is_really_restored(self):
        replacement.remember(["ig_denise"], leaving=True)
        self.assertEqual(sorted(clean_runtime.reconcile_registry(replacement.registry_entries())), ["player_zero"])

    def test_data_made_for_the_avatar_that_came_back_say_installed(self):
        replacement.confirm_runtime({"player_zero": 12, "ig_denise": 10}, set())
        entry = replacement.registry_entries()["player_zero"]
        self.assertEqual((entry["leaving"], entry["restored_with"], entry["restored_packs"]), (False, None, {}))

    def test_registry_of_earlier_version_that_marks_pending_avatar_without_the_file_is_told_only_once(self):
        replacement.remember(["ig_denise"], leaving=True)
        entries = replacement.registry_entries()
        entries["ig_denise"]["restored_with"] = None
        replacement.write_entries(entries)
        with contextlib.redirect_stdout(self.output):
            self.assertIn("ig_denise", replacement.installed_registry())
            replacement.installed_registry()
        self.assertEqual(self.output.getvalue().count("ig_denise"), 1)
        self.assertIn("Run the restore again", self.output.getvalue())


class PlanStaysTest(InstallFixture):
    def test_avatar_reinstalled_by_hand_while_the_backups_are_made_stops_the_build(self):
        """Codex 59 (4): the plan said player_zero was gone from the data, and its archive had come back meanwhile."""
        self.make_package("player_zero")
        self.install("player_zero")
        replacement.remember(["player_zero"], leaving=True)

        def backups_while_the_archive_comes_back(archives, runtime=()):
            (self.mods / "x64v.rpf").write_bytes(b"A MODDED ARCHIVE PUT BACK BY HAND")

        with patch.object(replacement, "save_backups", backups_while_the_archive_comes_back):
            self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), "refused")
        self.assertIn("player_zero", self.output.getvalue())
        self.assertFalse((self.mods / "x64e.rpf").exists())  # nothing was installed
        self.assertIn("player_zero", replacement.registry_entries())

    def test_package_that_changes_while_the_backups_are_made_stops_the_build(self):
        """Codex 59 (20)."""
        self.make_package("player_zero", fingerprint="v2:one")
        self.install("player_zero")

        def backups_while_package_changes(archives, runtime=()):
            self.fingerprints["player_zero"] = "v2:edited meanwhile"

        with patch.object(replacement, "save_backups", backups_while_package_changes):
            self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), "refused")
        self.assertFalse((self.mods / "x64e.rpf").exists())


class LockTest(PlanFixture):
    def lock_is_free(self):
        replacement.release_lock(replacement.take_lock())  # SystemExit when another operation (or a handle nobody closed) holds it

    def test_lock_whose_holder_cannot_get_written_is_still_held_and_is_released(self):
        """Codex 59 (16) A, Opus 59 (5): the handle was left open and locked when writing who holds it failed."""
        with patch.object(replacement.os, "write", side_effect=OSError("disk full")):
            handle = replacement.take_lock()
        with self.assertRaises(SystemExit), contextlib.redirect_stdout(self.output):
            replacement.take_lock()  # it is held
        replacement.release_lock(handle)
        self.lock_is_free()

    def test_folder_that_takes_no_locks_is_not_taken_for_busy_one(self):
        naps = []
        with patch.object(replacement, "try_lock", side_effect=OSError(errno.EINVAL, "no locks here")), \
                patch.object(replacement.time, "sleep", naps.append), contextlib.redirect_stdout(self.output):
            with self.assertRaises(SystemExit):
                replacement.take_lock(wait=3600)
        self.assertEqual(naps, [])  # it did not wait an hour for nothing
        self.assertIn("cannot be used", self.output.getvalue())

    def test_lock_file_that_stays_closed_to_the_builder_is_refused_after_moment(self):
        clock = [0.0]

        def nap(seconds):
            clock[0] += seconds

        with patch.object(replacement.os, "open", side_effect=PermissionError(errno.EACCES, "denied")), \
                patch.object(replacement.time, "monotonic", lambda: clock[0]), patch.object(replacement.time, "sleep", nap), \
                contextlib.redirect_stdout(self.output):
            with self.assertRaises(SystemExit):
                replacement.take_lock(wait=3600)
        self.assertLess(clock[0], 60)
        self.assertIn("cannot be used", self.output.getvalue())

    def test_the_wait_says_thus_every_minute(self):
        first = replacement.take_lock()
        clock = [0.0]

        def nap(seconds):
            clock[0] += 31.0
            if clock[0] > 170:
                replacement.release_lock(first)

        with patch.object(replacement.time, "monotonic", lambda: clock[0]), patch.object(replacement.time, "sleep", nap), \
                contextlib.redirect_stdout(self.output):
            replacement.release_lock(replacement.take_lock(wait=3600))
        self.assertGreaterEqual(self.output.getvalue().count("waiting for it to finish"), 3)

    def test_the_restore_takes_the_lock(self):
        """Codex 59 (mutation survivor): a restore that does not take it runs beside a build."""
        taken = []
        real = replacement.take_lock
        with patch.object(replacement, "take_lock", lambda wait=0, path=None: taken.append((wait, path)) or real(wait, path)), \
                patch.object(replacement, "restore_peds", lambda *args: 0):
            replacement.restore(True, "", False)
        self.assertEqual(taken[0], (0, None))  # the lock of the mods folder, and then the one of the run-time folder
        self.assertEqual(taken[1][1], replacement.runtime_root() / replacement.RUNTIME_LOCK_NAME)
        self.lock_is_free()

    def test_dry_restore_does_not(self):
        with patch.object(replacement, "take_lock", side_effect=AssertionError("a dry run needs no lock")), patch.object(replacement, "restore_peds", lambda *args: 0):
            replacement.restore(True, "", True)


class TemporaryOwnershipTest(PlanFixture):
    def test_the_builders_folders_carry_its_mark_and_only_those_are_removed_by_the_next_operation(self):
        with replacement.owned_folder(self.mods) as ours:
            self.assertTrue((ours / sync.OWNER_MARK).is_file())
            stay = ours
        self.assertFalse(stay.exists())
        pack = self.mods / "update" / "x64" / "dlcpacks" / "mpPatchesNG"
        pack.mkdir(parents=True)
        dead = pack / (replacement.TEMPORARY_PREFIX + "dead")
        dead.mkdir()
        (dead / sync.OWNER_MARK).write_text("1")
        users = pack / (replacement.TEMPORARY_PREFIX + "users")
        users.mkdir()
        (users / "notes.txt").write_text("mine")
        with replacement.operation():
            pass
        self.assertFalse(dead.exists())
        self.assertTrue((users / "notes.txt").is_file())

    def test_the_scratch_of_killed_update_is_removed_with_the_lock_held_and_half_copy_nobody_claims_is_never_touched(self):
        scratch = self.game / ".runtime_dead"
        scratch.mkdir()
        (scratch / "left.bin").write_bytes(b"x")
        (scratch / sync.OWNER_MARK).write_text("1")
        stranger = self.game / "VToonTrace_panels.bin.new"  # no journal says it is the builder's: it is not touched
        stranger.write_bytes(b"somebody else's")
        users = self.game / ".runtime_of_the_user"  # the same prefix, no mark: not the builder's either
        users.mkdir()
        (users / "notes.txt").write_text("mine")
        mine = self.game / "VToonTrace_panels.bin"
        mine.write_bytes(b"installed")
        with replacement.operation():
            pass
        self.assertFalse(scratch.exists())
        self.assertEqual((users / "notes.txt").read_text(), "mine")
        self.assertEqual(stranger.read_bytes(), b"somebody else's")
        self.assertEqual(mine.read_bytes(), b"installed")

    def test_folder_whose_content_cannot_all_stay_removed_keeps_its_mark_for_the_next_operation(self):
        """Opus 60 (8): the mark used to go first, and a folder that stayed was nobody's for ever."""
        scratch = self.game / ".runtime_dead"
        scratch.mkdir()
        (scratch / "big.bin").write_bytes(b"x")
        (scratch / sync.OWNER_MARK).write_text("1")
        real = Path.unlink

        def stubborn(path, missing_ok=False):
            if path.name == "big.bin":
                raise PermissionError("in use")
            return real(path, missing_ok=missing_ok)

        with patch.object(Path, "unlink", stubborn):
            self.assertFalse(sync.remove_owned_folder(scratch))
        self.assertTrue((scratch / sync.OWNER_MARK).is_file())
        self.assertTrue(sync.remove_owned_folder(scratch))
        self.assertFalse(scratch.exists())


class SpaceTest(PlanFixture):
    def test_the_second_look_asks_for_what_the_backup_helper_asks_for(self):
        """Codex 59 (18) A: a file saved on the disk it is on needs room for one more copy, and the second look used to count one."""
        archive = self.mods / "x64e.rpf"
        archive.write_bytes(b"A" * 1000)
        margin = replacement.GIB
        with patch.object(replacement, "disk_free", return_value=2000 + margin - 1), patch.object(replacement.deploy_safety_helper, "_same_volume", return_value=True):
            with self.assertRaises(SystemExit), contextlib.redirect_stdout(self.output):
                replacement.check_room_before_writing(None, [archive], [])
        with patch.object(replacement, "disk_free", return_value=2000 + margin), patch.object(replacement.deploy_safety_helper, "_same_volume", return_value=True):
            replacement.check_room_before_writing(None, [archive], [])

    def test_the_restore_counts_the_run_time_files_item_will_make_after_the_archives(self):
        """Codex 59 (18) B."""
        with patch.object(replacement, "disk_free", return_value=replacement.GIB + 199):  # made in the work folder, copied beside the installed ones: twice
            with self.assertRaises(SystemExit), contextlib.redirect_stdout(self.output):
                replacement.check_room_before_writing(None, [], [], regenerate=100)
        with patch.object(replacement, "disk_free", return_value=replacement.GIB + 200):
            replacement.check_room_before_writing(None, [], [], regenerate=100)


def blank_fur(banks=1, slices=5, char_id=7, mips=0, size=None, **header):
    """A fur file with one bank, as the plugin's ValidateFur reads it, `header` words overriding the header (magic, banks, slice)."""
    slice_bytes = 512 * 512 * 4
    data = bytearray(size if size is not None else 512 + slices * slice_bytes + (slices - 4) * 349524 * bool(mips))
    struct.pack_into("<3I", data, 0, header.get("magic", sync.FUR_MAGIC), header.get("banks", banks), header.get("slice", 512))
    struct.pack_into("<4I", data, 64, 512, slices, char_id, 512 + slices * slice_bytes if mips else 0)
    return bytes(data)


class FurTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "VToonTrace_fur.bin"

    def problem(self, data, banks=1):
        self.path.write_bytes(data)
        return sync.fur_problem(self.path, banks)

    def test_what_the_plugin_takes_passes(self):
        self.assertEqual(self.problem(blank_fur()), "")
        self.assertEqual(self.problem(blank_fur(mips=1)), "")

    def test_what_the_plugin_would_refuse_is_found_here(self):
        """Codex 59 (19): the plugin refuses the fur file, the avatar loses its fur, and the build had said nothing."""
        cases = {"too short": b"fur " * 25, "the magic": blank_fur(magic=1), "the number of banks": blank_fur(banks=2), "the slice size": blank_fur(slice=256),
                 "the slices of the parameters only": blank_fur(slices=4), "too many slices": blank_fur(slices=255, size=600),
                 "the character id": blank_fur(char_id=0), "another character id": blank_fur(char_id=32), "slices past the end": blank_fur(size=4096)}
        for name, data in cases.items():
            with self.subTest(name):
                self.assertNotEqual(self.problem(data), "")

    def test_the_data_check_runs_the_fur_check(self):
        base = Path(self.path.parent)
        blobs = sync_test.make_blobs(1, fur=1)
        blobs["vtoon_fur.bin"] = blank_fur(magic=2)
        for name, data in blobs.items():
            (base / name).write_bytes(data)
        sync_test.write_profiles(base / "vtoon_profiles.bin", [1], blobs=blobs)
        outputs = {target: base / source for source, target in sync.DATA_FILES.items()}
        outputs["VToonTrace_profiles.bin"] = base / "vtoon_profiles.bin"
        outputs[sync.FUR_FILE[1]] = base / "vtoon_fur.bin"
        with patch.object(sync, "PANEL_BANK_BYTES", sync_test.PANEL):
            with self.assertRaises(sync.RuntimeRefused) as caught:
                sync.check_generated(outputs, {"a": 1})
        self.assertIn("plugin accepts", caught.exception.values["reason"])


class ChecksumTest(unittest.TestCase):
    def test_the_crc_is_the_one_of_the_whole_file_whatever_the_block_size(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "big.bin"
        data = os.urandom((1 << 20) * 2 + 12345)
        path.write_bytes(data)
        self.assertEqual(sync.crc32_of(path), zlib.crc32(data) & 0xFFFFFFFF)

    def test_the_generated_files_are_never_read_whole(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name)
        blobs = sync_test.make_blobs(1)
        for name, data in blobs.items():
            (base / name).write_bytes(data)
        sync_test.write_profiles(base / "vtoon_profiles.bin", [1], blobs=blobs)
        outputs = {target: base / source for source, target in sync.DATA_FILES.items()}
        outputs["VToonTrace_profiles.bin"] = base / "vtoon_profiles.bin"
        real = Path.read_bytes

        def guarded(self):
            if self.suffix == ".bin" and self.name != "vtoon_profiles.bin":
                raise AssertionError(f"{self.name} was read whole")
            return real(self)

        with patch.object(sync, "PANEL_BANK_BYTES", sync_test.PANEL), patch.object(Path, "read_bytes", guarded):
            sync.check_generated(outputs, {"a": 1})


class OwnFormatTest(unittest.TestCase):
    def test_only_the_layouts_this_builder_knows_the_history_of_are_read(self):
        """Codex 59 (15) and 60 (8): a header whose fields, slots and banks add up to the size of the file is not a proof of anything: six banks were read as one."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "VToonTrace_profiles.bin"

        def write(banks_declared, fields, slots, banks_real):
            words = [sync.PROFILE_MAGIC, banks_declared, fields, slots] + [0] * (sync.PROFILE_HEADER_WORDS - 4)
            size = 4 * (sync.PROFILE_HEADER_WORDS + ((banks_real + 3) & ~3) + banks_real * (12 + fields * slots * 4))
            data = bytearray(size)
            struct.pack_into(f"<{len(words)}I", data, 0, *words)
            for index in range(banks_real):
                struct.pack_into("<I", data, 4 * sync.PROFILE_HEADER_WORDS + 4 * index, 10 + index)
            path.write_bytes(bytes(data))

        write(1, sync.PROFILE_FIELDS + 3, sync.PROFILE_SLOTS, 1)
        self.assertIsNone(sync.own_format_ids(path))  # consistent with itself, and nobody knows it
        with patch.object(sync, "HISTORICAL_LAYOUTS", ((sync.PROFILE_FIELDS + 3, sync.PROFILE_SLOTS),)):
            self.assertEqual(sync.own_format_ids(path), {10})
        self.assertEqual(sync.HISTORICAL_LAYOUTS, ())  # none was released: this builder reads the banks of no other layout than its own


class PhysbonesOwnSectionsTest(unittest.TestCase):
    PHYSBONES = ("[General]\ntarget_ped_model = player_two\nchain_count = 1\n\n[Chain_0]\nmodel = player_two\nbone = a\n\n"
                 "[Chain_custom]\nmodel = player_two\nbone = mine\n\n[Chain_other]\nmodel = player_zero\nbone = theirs\n")

    def test_the_last_model_of_section_wins_as_the_plugin_reads_item(self):
        """Codex 59 (22)."""
        self.assertEqual(sync.section_model("[Chain_0]\nmodel = player_zero\nmodel = player_two\n"), "player_two")
        stripped = sync.strip_physbones("[General]\ntarget_ped_model = player_two\n\n[Chain_0]\nmodel = player_zero\nmodel = player_two\n", {"player_two"})
        self.assertNotIn("Chain_0", stripped)

    def test_section_with_spaces_inside_the_brackets_is_not_chain_to_the_plugin(self):
        header, general, body = sync.split_physbones("[General]\ntarget_ped_model = a\n\n[ Chain_0 ]\nmodel = a\n")
        self.assertEqual(body["Chain"], [])
        self.assertEqual(len(body[sync.OTHER]), 1)

    def test_chain_of_the_users_own_for_avatar_that_stays_survives_the_next_build(self):
        """Opus 59 (9)."""
        new = "[General]\ntarget_ped_model = player_two\n\n[Chain_0]\nmodel = player_two\nbone = generated\n"
        merged = sync.merge_physbones([new], self.PHYSBONES)
        self.assertIn("[Chain_custom]", merged)  # the name it was given
        self.assertIn("bone = mine", merged)
        self.assertNotIn("bone = theirs", merged)  # its avatar is not among the ones that stay
        self.assertIn("bone = generated", merged)
        self.assertEqual(merged.count("[Chain_0]"), 1)

    def test_leaving_avatar_takes_its_own_chains_along(self):
        stripped = sync.strip_physbones(self.PHYSBONES, {"player_two"})
        self.assertNotIn("bone = mine", stripped)
        self.assertIn("bone = theirs", stripped)


class FrozenPluginTest(PlanFixture):
    """Codex 59 (11): the copy that is installed is the file the manifest approved, not the file the source is by the time it is copied."""

    def setUp(self):
        super().setUp()
        self.plugins.mkdir()
        for name in sync.PLUGINS:
            (self.plugins / name).write_bytes(name.encode() + b" approved")
        files = {name: {"sha256": sync.digest(self.plugins / name), "size": 1} for name in sync.PLUGINS}
        (self.plugins / sync.PLUGIN_MANIFEST).write_text(json.dumps({"format": {"magic": sync.PROFILE_MAGIC, "fields": sync.PROFILE_FIELDS, "slots": sync.PROFILE_SLOTS,
                                                                                "max_banks": sync.MAX_AVATARS}, "files": files, "sources": {}}))
        self.make_package("player_zero")

    def prepare(self, generate):
        entries = [("player_zero", self.npcs / "player_zero")]
        return sync.prepare(self.game, entries, self.plugins, generate=generate, ids_of=sync_test.ids_of, require_manifest=True)

    def test_plugin_replaced_while_the_data_are_made_is_refused(self):
        def generate_then_swap(entries, scratch):
            (self.plugins / "VToonTrace.asi").write_bytes(b"NOT CHECKED")
            return sync_test.fake_generate(entries, scratch)

        with self.assertRaises(sync.RuntimeRefused) as caught:
            self.prepare(generate_then_swap)
        self.assertIn(sync.PLUGIN_MANIFEST, caught.exception.values["reason"])

    def test_plugin_that_goes_away_while_the_data_are_made_is_refused_not_taken_for_optional(self):
        def generate_then_remove(entries, scratch):
            (self.plugins / "GTAVPhysBones.asi").unlink()
            return sync_test.fake_generate(entries, scratch)

        with self.assertRaises(sync.RuntimeRefused):
            self.prepare(generate_then_remove)

    def test_plugins_that_stay_are_installed(self):
        prepared = self.prepare(lambda entries, scratch: sync_test.fake_generate(entries, scratch))
        with prepared:
            self.assertEqual({target.name for _source, target in prepared.pairs} & set(sync.PLUGINS), set(sync.PLUGINS))


class CleanChangedTest(CleanRuntimeHardeningTest):
    """Codex 59 (10)."""

    def test_file_that_changes_after_item_was_saved_is_not_removed(self):
        original = replacement.save_backups

        def saving_then_the_file_is_replaced(archives, runtime=()):
            original(archives, runtime)
            (self.game / "VToonTrace.txt").write_bytes(b"NOT BACKED UP")

        with patch.object(replacement, "save_backups", saving_then_the_file_is_replaced):
            with self.assertRaises(SystemExit):
                self.run_tool("--apply")
        self.assertEqual((self.game / "VToonTrace.txt").read_bytes(), b"NOT BACKED UP")
        self.assertTrue((self.game / "VToonTrace_panels.bin").is_file())  # nothing was removed
        self.assertIn("VToonTrace.txt", self.output.getvalue())

    def test_the_variable_of_the_backup_is_put_back_whether_item_was_there_or_not(self):
        """Codex 59 (mutation survivors): the test that checked it did so inside the block that restores the variable."""
        for before in (None, "0"):
            with self.subTest(before=before):
                with patch.dict(os.environ):
                    if before is None:
                        os.environ.pop("VRC2GTAV_NO_BACKUP", None)
                    else:
                        os.environ["VRC2GTAV_NO_BACKUP"] = before
                    clean_runtime.main(["--lang", "en", "--apply", "--no-backup"])
                    self.assertEqual(os.environ.get("VRC2GTAV_NO_BACKUP"), before)
                for name in (*sync.DATA_FILES.values(), "VToonTrace.txt"):
                    (self.game / name).write_bytes(b"X")
                sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [1, 2])


class RestoreRollbackTest(RecoveryFixture):
    def test_rollback_that_could_not_stay_completed_is_failure_of_the_restore_and_nothing_goes_on_top_of_item(self):
        """Codex 59 (9): the restore went on, stripped the chains and said 0, with a half-updated set of files."""
        self.install("player_zero")
        replacement.remember(["player_zero"], leaving=True)
        refusal = sync.RuntimeRefused("runtime_rollback_failed", reason="the antivirus", files="VToonTrace_panels.bin (previous copy beside it as VToonTrace_panels.bin.old: rename it back)")
        stripped = []
        with patch.object(sync, "remove_runtime_data", side_effect=refusal), patch.object(sync, "strip_peds", lambda *args, **kwargs: stripped.append(1) or []), \
                patch.object(sync, "check_covered", lambda *args, **kwargs: None), contextlib.redirect_stdout(self.output):
            code = replacement.runtime_after_restore(["player_zero"])
        self.assertEqual(code, 1)
        self.assertEqual(stripped, [])
        self.assertIn("could not be put right", self.output.getvalue())


class StampFlowTest(unittest.TestCase):
    """Codex 59 (12), Opus 59 (8): the stamp comes from a build that really ran, one at a time, with the parameters it started with."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.plugin = Path(folder.name) / "VToonTrace.asi"
        self.plugin.write_bytes(b"the plugin of the build before")
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(plugin_manifest, "source_trees", lambda repo=None: {"enhanced/vtoon": "tree"}))
        stack.enter_context(patch.object(plugin_manifest, "dirty_sources", lambda repo=None: []))
        stack.enter_context(patch.dict(os.environ))
        for name in plugin_manifest.BUILD_VARIABLES:
            os.environ.pop(name, None)

    def test_stamp_over_the_file_that_was_there_before_the_build_is_refused(self):
        plugin_manifest.begin(self.plugin)
        with self.assertRaises(SystemExit) as caught:
            plugin_manifest.stamp(self.plugin)
        self.assertIn("was not compiled", str(caught.exception))

    def test_plugin_that_the_build_did_not_produce_is_refused(self):
        plugin_manifest.begin(self.plugin)
        self.plugin.unlink()
        with self.assertRaises(SystemExit):
            plugin_manifest.stamp(self.plugin)

    def test_the_first_build_of_plugin_has_nothing_before_item(self):
        self.plugin.unlink()
        plugin_manifest.begin(self.plugin)
        self.plugin.write_bytes(b"compiled")
        self.assertEqual(plugin_manifest.stamp(self.plugin)["name"], "VToonTrace.asi")

    def test_two_builds_of_the_same_plugin_do_not_mix_their_states(self):
        plugin_manifest.begin(self.plugin, build_id="the first")
        os.environ["VTOON_XFER_DEFS"] = "-D DIAGNOSTIC=1"
        plugin_manifest.begin(self.plugin, build_id="the second")  # started over the first, with a diagnostic parameter
        compile_again(self.plugin)
        with self.assertRaises(SystemExit) as caught:
            plugin_manifest.stamp(self.plugin, build_id="the first")
        self.assertIn("another build", str(caught.exception))

    def test_the_build_id_of_the_script_is_in_both_steps(self):
        plugin_manifest.begin(self.plugin, build_id="42")
        compile_again(self.plugin)
        plugin_manifest.stamp(self.plugin, build_id="42")
        self.assertNotIn("build_id", json.loads(plugin_manifest.stamp_path(self.plugin).read_text()))
        self.assertNotIn("previous", json.loads(plugin_manifest.stamp_path(self.plugin).read_text()))

    def test_the_parameters_of_the_compiler_are_part_of_the_state(self):
        """Codex 59 survivors 8: `CL` and `_CL_` are read by the compiler itself, `LINK` and `_LINK_` by the linker."""
        for name in ("CL", "_CL_", "LINK", "_LINK_", "VTOON_XFER_DEFS"):
            self.assertIn(name, plugin_manifest.BUILD_VARIABLES)
        plugin_manifest.begin(self.plugin)
        os.environ["CL"] = "/DSOMETHING"  # set after `begin`, not by the script: that is a change
        compile_again(self.plugin)
        with self.assertRaises(SystemExit) as caught:
            plugin_manifest.stamp(self.plugin)
        self.assertIn("parameters", str(caught.exception))

    def test_commit_made_while_the_plugin_was_compiled_refuses_the_stamp(self):
        plugin_manifest.begin(self.plugin)
        compile_again(self.plugin)
        with patch.object(plugin_manifest, "source_trees", lambda repo=None: {"enhanced/vtoon": "a newer tree"}):
            with self.assertRaises(SystemExit) as caught:
                plugin_manifest.stamp(self.plugin)
        self.assertIn("sources", str(caught.exception))

    def test_what_the_script_sets_itself_is_not_change(self):
        plugin_manifest.begin(self.plugin)
        os.environ["VTOON_PACKAGE"] = "the neutral package"
        compile_again(self.plugin)
        plugin_manifest.stamp(self.plugin)

    def test_the_bat_files_give_both_steps_one_build_id_and_name_the_plugin_they_build(self):
        for bat, plugin in (("vtoon/build_trace.bat", "VToonTrace.asi"), ("asi/build_physbones.bat", "GTAVPhysBones.asi")):
            with self.subTest(bat=bat):
                text = (Path(__file__).parent / bat).read_text("utf-8")
                self.assertRegex(text, r'set "build_id=%RANDOM%')
                self.assertRegex(text, rf"begin [^\n]*{plugin}[^\n]*--id %build_id%")
                self.assertRegex(text, rf"stamp [^\n]*{plugin}[^\n]*--id %build_id%")
                self.assertLess(text.index("plugin_manifest.py"), text.index("cl.exe"))
                self.assertGreater(text.rindex("plugin_manifest.py"), text.rindex("cl.exe"))


class UpdateCopiesWhatWasStampedTest(unittest.TestCase):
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
            plugin_manifest.begin(self.build / name)
            (self.build / name).write_bytes(name.encode() + b" compiled")
            plugin_manifest.stamp(self.build / name)

    def test_source_that_is_swapped_after_item_was_checked_is_refused_and_nothing_is_written(self):
        """Codex 59 (12) C."""
        real, build, swapped = Path.read_bytes, self.build, []

        def reading(path):
            if path.name == "GTAVPhysBones.asi" and path.parent == build and not swapped:
                swapped.append(1)
                path.write_bytes(b"ANOTHER FILE")
            return real(path)

        with patch.object(Path, "read_bytes", reading), self.assertRaises(SystemExit) as caught:
            plugin_manifest.update(self.build, self.release)
        self.assertIn("changed while it was being copied", str(caught.exception))
        self.assertEqual(sorted(path.name for path in self.release.iterdir()), [])

    def test_both_plugins_are_in_place_and_described_by_what_was_stamped(self):
        manifest = plugin_manifest.update(self.build, self.release)
        for name in sync.PLUGINS:
            self.assertEqual((self.release / name).read_bytes(), name.encode() + b" compiled")
            self.assertEqual(manifest["files"][name]["sha256"], sync.digest(self.release / name))
        self.assertEqual(sorted(path.name for path in self.release.iterdir()), sorted([*sync.PLUGINS, sync.PLUGIN_MANIFEST]))  # no `.new` left


if __name__ == "__main__":
    unittest.main()
