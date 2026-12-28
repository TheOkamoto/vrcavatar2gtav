"""What audit 58 found: the registry as a state that survives an interruption, the restore when a file is gone, what the ASI checks, and the
other proofs the mutations of both audits missed. No game, no RAGE, no Blender."""

import contextlib
import json
import os
import shutil
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from enhanced import clean_runtime
from enhanced import replace_avatar as replacement
from enhanced import runtime_sync as sync
from enhanced import test_runtime_sync as sync_test
from enhanced.test_runtime_contract import profile_bytes
from enhanced.test_runtime_plan import PlanFixture
from enhanced.test_runtime_recovery import InstallFixture, RecoveryFixture, write_fake_archive

# what the three algorithms that have written fingerprints give for the package of `FingerprintFreezeTest.package`: computed ONCE by running
# the code of each commit (git show 137c076 / 47aece5 for the first two), so the migration is not tested with itself
FROZEN = {
    "137c076": "ade7e8af92a47224b88818a8307156567f069ecf1df9c2ab65b432b2bd41823b",
    "47aece5": "a7f2bd357a3cd9f0594fe99729319a17bd7f66a71b65ee619dc73f3d1b7edae0",
    "v2": "v2:02a19e6719fdd30b3bc02b05d61c1d94c2760ccfc660238040fd315601aa4fe0",
    # the current algorithm adds the files of the Animator bundle: for a package that has none the inputs are the v2 ones, so the digest is the same under the new prefix
    "v3": "v3:02a19e6719fdd30b3bc02b05d61c1d94c2760ccfc660238040fd315601aa4fe0",
}


class RegistrySchemaTest(PlanFixture):
    def write(self, text):
        (self.mods / "vrc2gtav_peds.json").write_text(text)

    def test_values_of_the_wrong_kind_are_refused_not_believed(self):
        """Audit 58: the text "false" is true in Python and used to authorise a removal."""
        for bad in ('{"player_two": {"leaving": "false"}}', '{"player_two": {"char_id": true}}', '{"player_two": {"char_id": 99}}',
                    '{"player_two": {"runtime_id": [1]}}', '{"player_two": {"fingerprint": 5}}', '{"player_two": {"runtime_id": -1}}',
                    '{"player_two": {"restored_with": 7}}'):
            with self.subTest(bad):
                self.write(bad)
                self.assertIn("vrc2gtav_peds.json", self.refused(replacement.registry_entries))
                self.output.truncate(0)
                self.output.seek(0)

    def test_entry_without_the_newer_fields_is_older_entry_not_bad_one(self):
        self.write('{"player_two": {"fingerprint": "v2:a", "char_id": 4}}')
        entry = replacement.registry_entries()["player_two"]
        self.assertEqual((entry["runtime_id"], entry["leaving"]), (None, False))
        self.assertEqual(replacement.known_runtime_ids(), {"player_two": {4}})  # the id of its package is the best that is known

    def test_after_the_data_were_cleaned_no_bank_is_held_even_though_the_package_has_id(self):
        self.write('{"player_two": {"char_id": 4, "runtime_id": 0}}')
        self.assertEqual(replacement.known_runtime_ids(), {})  # runtime_id 0 is "none", not "unknown"

    def test_the_old_and_the_new_id_both_explain_bank(self):
        self.write('{"player_two": {"char_id": 17, "runtime_id": 10}}')
        self.assertEqual(replacement.known_runtime_ids(), {"player_two": {10, 17}})

    def test_update_interrupted_after_the_files_and_before_the_registry_can_get_repeated(self):
        """Audit 58 (2, 3): the data hold the NEW bank (17) and the registry still says 10: the rebuild must not be refused for 17."""
        self.make_package("ig_denise")
        self.install("ig_denise")
        old = self.char_ids["ig_denise"]
        self.char_ids["ig_denise"] = 17
        replacement.remember(["ig_denise"], ids={"ig_denise": 17})  # the archives are installed
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [17])  # the run-time files were published, the confirmation was not
        entries = replacement.precheck_runtime(self.packages("ig_denise"), ["ig_denise"], "final")
        self.assertEqual([ped for ped, _folder in entries], ["ig_denise"])
        replacement.precheck_runtime(None, ["ig_denise"], "early")
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [old])  # and the other order: the files were not published
        replacement.precheck_runtime(self.packages("ig_denise"), ["ig_denise"], "final")

    def test_avatar_whose_archive_only_went_missing_keeps_its_entry_when_the_data_are_confirmed(self):
        self.install("player_zero", "ig_denise")
        (self.mods / "x64v.rpf").unlink()  # moved away for a while, or deleted by hand
        replacement.confirm_runtime({"ig_denise": 5}, replacement.leaving_peds())
        entries = replacement.registry_entries()
        self.assertEqual(sorted(entries), ["ig_denise", "player_zero"])  # the archive may come back
        self.assertEqual(entries["player_zero"]["runtime_id"], 0)  # the data hold no bank for it any more
        self.assertEqual(entries["ig_denise"]["runtime_id"], 5)

    def test_what_was_leaving_when_the_data_were_prepared_is_what_is_confirmed_gone(self):
        """Audit 58 (4): another look at the registry between the preparation and the publication must not change what is confirmed."""
        self.make_package("ig_denise")
        self.install("ig_denise", "player_zero")
        replacement.remember(["player_zero"], leaving=True)
        with self.fake_prepare():
            prepared, _entries = replacement.prepare_runtime(self.packages("ig_denise"), ["ig_denise"])
        self.assertEqual(prepared.leaving, {"player_zero"})
        (self.mods / "x64v.rpf").write_bytes(b"A")  # something else changes meanwhile: the archive of a leaving avatar comes back
        with contextlib.redirect_stdout(StringIO()):
            replacement.publish_runtime(prepared, prepared.entries, ["ig_denise"])
        self.assertEqual(sorted(replacement.registry_entries()), ["ig_denise"])  # the frozen plan decided, not a second look

    def fake_prepare(self):
        return RecoveryFixture.fake_prepare(self)


class SurvivorsTest(RecoveryFixture):
    """The mutations of the audits that no test noticed."""

    def test_the_old_id_is_kept_as_the_bank_when_older_entry_gets_new_id(self):
        (self.mods / "vrc2gtav_peds.json").write_text(json.dumps({"ig_denise": {"char_id": 10}}))  # no runtime_id: written before there was one
        replacement.remember(["ig_denise"], ids={"ig_denise": 17})
        self.assertEqual(replacement.registry_entries()["ig_denise"]["runtime_id"], 10)
        replacement.remember(["ig_denise"], ids={"ig_denise": 18})  # a second change before any sync keeps the first bank, not the last id
        self.assertEqual(replacement.registry_entries()["ig_denise"]["runtime_id"], 10)

    def test_cleanup_warning_of_the_total_removal_reaches_the_user(self):
        self.install("player_zero")
        replacement.remember(["player_zero"], leaving=True)
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [self.char_ids["player_zero"]])

        def removing(root, replace=None, warn=None):
            warn("VToonTrace_profiles.bin.old", "locked")
            return ["VToonTrace_profiles.bin"]

        with patch.object(sync, "remove_runtime_data", removing), contextlib.redirect_stdout(self.output):
            self.assertEqual(replacement.runtime_after_restore(["player_zero"]), 0)
        self.assertIn("VToonTrace_profiles.bin.old", self.output.getvalue())

    def test_way_back_of_file_that_is_not_there_stops_the_total_removal_too(self):
        self.install("player_zero")
        replacement.remember(["player_zero"], leaving=True)
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [self.char_ids["player_zero"]])
        (self.game / "VToonTrace_fur.bin.old").write_bytes(b"THE WAY BACK OF AN EARLIER UPDATE")  # of a file that is not installed now
        with contextlib.redirect_stdout(self.output):
            self.assertEqual(replacement.runtime_after_restore(["player_zero"]), 0)
        self.assertTrue((self.game / "VToonTrace_profiles.bin").is_file())  # nothing was removed
        self.assertIn("VToonTrace_fur.bin.old", self.output.getvalue())
        self.assertIn("player_zero", replacement.registry())  # and the cleanup is still pending

    def test_the_folder_of_group_is_emptied_before_item_is_used(self):
        """A work folder the caller names may hold what an earlier run left: it would be packed into the archive."""
        seen = []
        self.patches.enter_context(patch.object(replacement, "avatar_inputs", lambda ped, packages=None, atlas_slot=None: {}))
        self.patches.enter_context(patch.object(replacement, "replacement_sources", lambda *args, **kwargs: {}))
        self.patches.enter_context(patch.object(replacement, "body_name", lambda ped, packages=None: "uppr_000_u.ydd"))
        self.patches.enter_context(patch.object(replacement, "atlas_name", lambda ped, files=None, packages=None: "a.ytd"))
        self.patches.enter_context(patch.object(replacement, "rage", lambda *args: None))
        self.patches.enter_context(patch.object(replacement, "build_dummy_texture", lambda target: None))
        self.patches.enter_context(patch.object(replacement, "find_dlc_overrides", lambda peds: {}))
        self.patches.enter_context(patch.object(replacement, "game_is_running", return_value=False))
        self.patches.enter_context(patch.object(replacement, "run_worker", lambda job: None))
        self.patches.enter_context(patch.object(replacement.shutil, "copytree", lambda *args, **kwargs: None))  # the worker made no output to copy
        self.patches.enter_context(patch.object(replacement, "build_rpf7_open_streaming", lambda output, folder: seen.append(sorted(path.name for path in Path(folder).rglob("*")))))
        old = replacement.WORK / "x64e_rpf" / "enhanced_nested" / "left_by_an_earlier_run.ydd"
        old.parent.mkdir(parents=True)
        old.write_bytes(b"x")
        with contextlib.redirect_stdout(StringIO()):
            replacement.replace_peds(["ig_denise"], dry=False, loose=True)  # the loose copy: the conversion without any installation
        self.assertFalse(old.exists())

    def test_the_extractions_are_counted_at_twice_the_archives(self):
        archive = self.mods / "x64v.rpf"
        archive.write_bytes(b"A" * 1000)
        added = []
        original = replacement.Room.add
        with patch.object(replacement.Room, "add", lambda room, path, amount, what: added.append((what, amount)) or original(room, path, amount, what)):
            replacement.check_room_for_batch([archive], [], replacement.WORK, [])
        self.assertIn(("the work folder", 2000), added)  # 2 and not 1.5: x64v.rpf needs about 1.9 times its size, measured

    def test_the_folder_distributed_with_the_builder_must_have_its_manifest_when_the_data_are_prepared(self):
        plugins = self.root / "dist"
        plugins.mkdir()
        for name in sync.PLUGINS:
            (plugins / name).write_bytes(b"x")
        self.make_package("ig_denise")
        with patch.object(replacement, "PLUGIN_DIR", plugins), patch.object(replacement, "DEFAULT_PLUGIN_DIR", plugins):
            with patch.object(replacement, "runtime_generator", self.generator):
                text = self.refused(replacement.prepare_runtime, self.packages("ig_denise"), ["ig_denise"])
        self.assertIn("plugins.json", text)

    def test_layout_of_another_version_whose_bank_count_was_changed_is_corruption(self):
        data = bytearray(profile_bytes((10, 17), fields=sync.PROFILE_FIELDS - 1, own_layout=True))
        path = self.root / "older.bin"
        path.write_bytes(bytes(data))
        self.assertIsNone(sync.own_format_ids(path))  # a layout nobody here knows the history of is not read, whatever its header adds up to
        with patch.object(sync, "HISTORICAL_LAYOUTS", ((sync.PROFILE_FIELDS - 1, sync.PROFILE_SLOTS),)):
            self.assertEqual(sync.own_format_ids(path), {10, 17})  # consistent with its own header: an older layout of ours
            data[4:8] = (1).to_bytes(4, "little")
            path.write_bytes(bytes(data))
            self.assertIsNone(sync.own_format_ids(path))  # the size is no longer what the header says

    def test_operation_starts_with_nothing_told_about_forgotten_avatars(self):
        replacement._told_forgotten.add("player_zero")
        with replacement.operation():
            self.assertEqual(replacement._told_forgotten, set())


class RestoreWithFilesGoneTest(RecoveryFixture):
    def setUp(self):
        super().setUp()
        enter = self.patches.enter_context
        self.events = []
        enter(patch.object(replacement, "game_is_running", return_value=False))
        enter(patch.object(replacement, "rage", lambda *args: self.events.append("rage")))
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

    def test_the_dlc_of_ped_is_restored_even_when_its_main_archive_is_gone(self):
        """Audit 58 (5): with `x64v.rpf` missing and the DLC modified, a restore did nothing and said 0."""
        self.install("player_two")
        (self.mods / "x64v.rpf").unlink()
        with self.with_dlc(), patch.object(replacement, "runtime_after_restore", lambda removed, report=None: 0):
            self.assertEqual(replacement.restore_peds(True, "", False), 0)
        self.assertIn("rage", self.events)  # the DLC was extracted and restored
        self.assertEqual(self.dlc.read_bytes(), b"RESTORED ARCHIVE")
        self.assertTrue(replacement.registry_entries()["player_two"]["leaving"])  # and the avatar leaves the data

    def test_restore_all_clears_avatar_whose_archive_was_deleted_by_hand(self):
        """Audit 58 (4): it used to say "nothing to restore" and leave the registry and the data as they were."""
        self.install("player_zero", "player_one")
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [self.char_ids["player_zero"], self.char_ids["player_one"]])
        (self.game / "GTAVPhysBones.ini").write_text("[General]\ntarget_ped_model = player_zero\n[Chain_0]\nmodel = player_zero\n", "utf-8")
        (self.mods / "x64v.rpf").unlink()
        with patch.object(replacement, "find_dlc_overrides", lambda peds: {}), patch.object(replacement, "runtime_generator", self.generator):
            self.assertEqual(replacement.restore_peds(True, "", False), 0)
        self.assertNotIn("none of the requested", self.output.getvalue())  # the answer for a restore that found nothing to do
        self.assertFalse((self.game / "VToonTrace_profiles.bin").exists())  # nothing is installed any more: the data go
        self.assertEqual(replacement.registry(), {})

    def test_ped_asked_for_by_name_whose_archive_is_missing_and_unknown_is_skipped_and_nothing_changes(self):
        with patch.object(replacement, "find_dlc_overrides", lambda peds: {}):
            self.assertEqual(replacement.restore_peds(False, "ig_chef", False), 0)
        self.assertFalse((self.mods / "vrc2gtav_peds.json").exists())
        self.assertNotIn("rage", self.events)

    def test_pending_avatar_whose_archive_was_put_back_by_hand_is_restored_again(self):
        """Audit 58 (6, 12): `leaving` meant "restored" for ever; an archive that is another file now is modified again."""
        self.install("player_two")
        with patch.object(replacement, "find_dlc_overrides", lambda peds: {}), patch.object(replacement, "runtime_after_restore", lambda removed, report=None: 1):
            replacement.restore_peds(False, "player_two", False)  # the run-time part fails: the avatar is left pending
        self.assertTrue(replacement.registry_entries()["player_two"]["leaving"])
        self.events.clear()
        with patch.object(replacement, "find_dlc_overrides", lambda peds: {}), patch.object(replacement, "runtime_after_restore", lambda removed, report=None: 0):
            replacement.restore_peds(True, "", False)
        self.assertNotIn("rage", self.events)  # the archive is the file the restore left: nothing to restore again
        replacement.remember(["player_two"], leaving=True)
        (self.mods / "x64v.rpf").write_bytes(b"A MODIFIED ARCHIVE THE USER COPIED BACK")
        self.events.clear()
        with patch.object(replacement, "find_dlc_overrides", lambda peds: {}), patch.object(replacement, "runtime_after_restore", lambda removed, report=None: 0):
            replacement.restore_peds(True, "", False)
        self.assertIn("rage", self.events)  # another file: restored again

    def test_every_archive_is_packed_before_any_is_installed(self):
        """Audit 58 (10): a failure of the packing of the second archive must not come after the first one was installed."""
        self.install("ig_denise", "player_zero")
        packed = []

        def packing(output, folder):
            packed.append(Path(output).name)
            if len(packed) > 3:  # the second archive's own packing (each archive packs its nested archive first, then the outer one)
                raise ValueError("table too large")
            write_fake_archive(output, folder)

        first = (self.mods / "x64e.rpf").read_bytes()
        with patch.object(replacement, "find_dlc_overrides", lambda peds: {}), patch.object(replacement, "build_rpf7_open_streaming", packing):
            with self.assertRaises(ValueError):
                replacement.restore_peds(True, "", False)
        self.assertEqual((self.mods / "x64e.rpf").read_bytes(), first)  # untouched
        self.assertFalse(any(entry["leaving"] for entry in replacement.registry_entries().values()))  # and nothing is marked

    def test_archive_that_was_installed_before_failure_marks_its_avatars(self):
        self.install("ig_denise", "player_zero")
        calls = []
        original = replacement.install_staged

        def installing(target, staged):
            calls.append(target.name)
            if len(calls) == 2:
                raise PermissionError("the second archive is locked")
            original(target, staged)

        with patch.object(replacement, "find_dlc_overrides", lambda peds: {}), patch.object(replacement, "install_staged", installing):
            with self.assertRaises(PermissionError):
                replacement.restore_peds(True, "", False)
        entries = replacement.registry_entries()
        self.assertTrue(entries["ig_denise"]["leaving"])  # restored: said so, even though the run did not finish
        self.assertEqual(replacement.restored(entries), {"ig_denise"})  # the second one was said BEFORE its swap, naming the file the swap would leave: that swap did not happen

    def test_the_skipped_message_names_only_the_peds_of_that_archive(self):
        self.install("ig_denise")
        (self.mods / "x64v.rpf").unlink() if (self.mods / "x64v.rpf").exists() else None
        with patch.object(replacement, "find_dlc_overrides", lambda peds: {}), patch.object(replacement, "runtime_after_restore", lambda removed, report=None: 0):
            replacement.restore_peds(False, "ig_denise,player_zero", False)
        line = next(line for line in self.output.getvalue().splitlines() if "x64v.rpf" in line)
        self.assertIn("player_zero", line)
        self.assertNotIn("ig_denise", line)


class EarlyChecksTest(PlanFixture):
    def test_registry_without_ids_does_not_make_the_early_check_refuse_the_avatars_item_lists(self):
        """Audit 58 (1, 11): an older registry (no ids) with the installed data of five avatars: rebuilding them all, or one, goes ahead."""
        peds = ("player_zero", "player_one", "player_two", "ig_amandatownley", "ig_denise")
        for ped in peds:
            self.make_package(ped)
        (self.mods / "x64v.rpf").write_bytes(b"A")
        (self.mods / "x64e.rpf").write_bytes(b"A")
        (self.mods / "vrc2gtav_peds.json").write_text(json.dumps({ped: "v2:one" for ped in peds}))
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [self.ids_of([(ped, None)])[ped] for ped in peds])
        replacement.precheck_runtime(None, ["ig_denise"], "early")  # one of them
        replacement.precheck_runtime(None, list(peds), "early")  # all of them

    def test_banks_nobody_explains_are_still_refused_early(self):
        self.make_package("ig_denise")
        (self.mods / "x64e.rpf").write_bytes(b"A")
        (self.mods / "vrc2gtav_peds.json").write_text(json.dumps({"ig_denise": "v2:one"}))
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [1, 2, 3, 4, 5])
        self.assertIn("char id", self.refused(replacement.precheck_runtime, None, ["ig_denise"], "early"))

    def test_bank_new_avatar_takes_from_nobody_is_told(self):
        self.make_package("ig_denise")
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [self.ids_of([("ig_denise", None)])["ig_denise"]])
        with contextlib.redirect_stdout(self.output):
            replacement.precheck_runtime(self.packages("ig_denise"), ["ig_denise"], "final")
        self.assertIn("takes it over", self.output.getvalue())

    def test_package_of_another_installed_avatar_that_changed_during_the_build_is_refused(self):
        """Audit 58 (13): only the batch was compared with what was judged."""
        self.make_package("player_zero")
        self.install("player_zero")
        entries = [("player_zero", self.npcs / "player_zero")]
        judged = replacement.fingerprint_entries(entries)
        self.fingerprints["player_zero"] = "v2:changed meanwhile"
        self.assertIn("player_zero", self.refused(replacement.check_entries_unchanged, entries, judged))


class FrozenPluginsTest(unittest.TestCase):
    def setUp(self):
        sync_test.small_panels(self)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.game, self.plugins = self.root / "game", self.root / "plugins"
        self.game.mkdir()
        self.plugins.mkdir()
        for name in sync.PLUGINS:
            (self.plugins / name).write_bytes(name.encode() + b" CHECKED")
        self.package = self.root / "npcs" / "player_zero"
        (self.package / "5_rpf_package").mkdir(parents=True)
        (self.package / "5_rpf_package" / "VToonTrace.txt").write_text("7116\nvtoon-forward\n7116 72 7200\n")

    def prepare(self, **kwargs):
        return sync.prepare(self.game, [("player_zero", self.package)], self.plugins, generate=sync_test.fake_generate,
                            ids_of=lambda entries: {"player_zero": 1}, scratch_parent=self.root / "work", **kwargs)

    def test_the_plugin_installed_is_the_one_that_was_checked_even_if_the_source_changes_after(self):
        with self.prepare() as prepared:
            (self.plugins / "VToonTrace.asi").write_bytes(b"CHANGED AFTER THE CHECK")
            prepared.publish()
        self.assertEqual((self.game / "VToonTrace.asi").read_bytes(), b"VToonTrace.asi CHECKED")

    def test_the_folder_distributed_with_the_builder_must_have_its_manifest(self):
        with self.assertRaises(sync.RuntimeRefused) as caught:
            self.prepare(require_manifest=True)
        self.assertIn(sync.PLUGIN_MANIFEST, caught.exception.values["name"])
        self.prepare().__exit__()  # a folder the user names is not asked for one


class FormatSafetyTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_count_of_banks_that_was_changed_is_corruption_not_older_format(self):
        """Audit 58 (3): a file with two banks whose header says one used to be read as an older layout that holds only bank 10."""
        data = bytearray(profile_bytes((10, 17)))
        data[4:8] = (1).to_bytes(4, "little")  # the header says one bank, the size is that of two
        (self.root / "VToonTrace_profiles.bin").write_bytes(bytes(data))
        found = sync.installed_runtime(self.root)
        self.assertEqual(found["ids"], set())
        self.assertIn("bytes instead of", found["unreadable"])
        with self.assertRaises(sync.RuntimeRefused):
            sync.check_covered(self.root, ["player_zero"], {"player_zero": 10})

    def test_the_current_layout_that_does_not_hold_together_is_never_taken_for_older_one(self):
        (self.root / "VToonTrace_profiles.bin").write_bytes(profile_bytes((10, 17), size_delta=4))
        self.assertIsNone(sync.own_format_ids(self.root / "VToonTrace_profiles.bin"))

    def test_data_files_without_the_profile_file_that_says_whose_they_are_are_not_removed_on_guess(self):
        (self.root / "VToonTrace_panels.bin").write_bytes(b"x")
        found = sync.installed_runtime(self.root)
        self.assertIn("missing", found["unreadable"])
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.check_covered(self.root, [], {}, dropping={"player_zero"}, known_ids={"player_zero": {1}})
        self.assertIn("clean_runtime", caught.exception.values["reason"])

    def test_nothing_installed_at_all_is_not_missing_profile_file(self):
        self.assertEqual(sync.installed_runtime(self.root)["unreadable"], "")

    def test_sections_are_what_the_plugin_reads(self):
        text = "[General]\ntarget_ped_model = player_two\n[Chain_custom]\nmodel = player_two\n[Chain_1] ; a comment\nmodel = player_two\n"
        _header, _general, body = sync.split_physbones(text)
        self.assertEqual(len(body["Chain"]), 1)  # `Chain_custom` is a chain to the plugin; the line with a comment after the bracket is not a header
        stripped = sync.strip_physbones(text, {"player_two"})
        self.assertNotIn("[Chain_custom]", stripped)  # the chain of the restored avatar went, whatever it was called

    def test_the_stale_name_is_one_of_our_own_and_stale_file_of_the_user_is_not_deleted(self):
        game = self.root / "game"
        game.mkdir()
        source = self.root / "a.bin"
        source.write_bytes(b"NEW")
        (game / "a.bin").write_bytes(b"OLD")
        (game / "a.bin.stale").write_bytes(b"A COPY THE USER KEPT")
        sync.publish_all([(source, game / "a.bin")])
        self.assertEqual((game / "a.bin.stale").read_bytes(), b"A COPY THE USER KEPT")

    def test_manifest_with_plugin_entry_that_is_not_object_is_refused_for_that_entry(self):
        plugins = self.root / "plugins"
        plugins.mkdir()
        for name in sync.PLUGINS:
            (plugins / name).write_bytes(b"x")
        (plugins / sync.PLUGIN_MANIFEST).write_text(json.dumps({
            "format": {"magic": sync.PROFILE_MAGIC, "fields": sync.PROFILE_FIELDS, "slots": sync.PROFILE_SLOTS, "max_banks": sync.MAX_AVATARS},
            "files": {"VToonTrace.asi": 5, "GTAVPhysBones.asi": {"sha256": "0"}}}))
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.check_plugins(plugins)
        self.assertEqual(caught.exception.values["name"], "VToonTrace.asi")  # it got as far as the entry: the format was fine


class FingerprintFreezeTest(unittest.TestCase):
    """The registries of the commits that wrote fingerprints are still read, against values frozen from their own code."""

    def setUp(self):
        try:
            sync.profile_module()
        except ImportError:
            self.skipTest("the profile generator needs Pillow")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.avatar = Path(folder.name) / "npcs" / "player_zero"
        self.write("3_textures_gtav/atlas_manifest.json", b'{"normal_png": "normal.png"}')  # no path of this machine in what is hashed
        self.write("3_textures_gtav/textures/normal.png", b"NORMAL")
        self.write("3_textures_gtav/GTAVVToon.ini", b"[Char_1]\nname = player_zero\nbump2nd_png = extras/strip.png\n")
        self.write("3_textures_gtav/vtoon_profiles/vtoon_lut_player_zero.png", b"LUT")
        self.write("3_textures_gtav/extras/strip.png", b"STRIP")
        self.write("5_rpf_package/VToonTrace.txt", b"7116\nvtoon-forward\n7116 72 7200\n")
        self.write("5_rpf_package/GTAVPhysBones.ini", b"[General]\n")

    def write(self, relative, data):
        path = self.avatar / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def test_the_three_algorithms_give_the_values_their_commits_gave(self):
        self.assertEqual(sync.legacy_fingerprint(self.avatar), FROZEN["137c076"])
        self.assertEqual(sync.middle_fingerprint(self.avatar), FROZEN["47aece5"])
        self.assertEqual(sync.package_fingerprint(self.avatar, with_animator=False), FROZEN["v2"])
        self.assertEqual(sync.package_fingerprint(self.avatar), FROZEN["v3"])

    def test_registry_of_either_earlier_commit_still_recognises_its_package(self):
        for recorded in (FROZEN["137c076"], FROZEN["47aece5"], FROZEN["v2"], FROZEN["v3"]):
            self.assertTrue(sync.same_package(self.avatar, recorded), recorded)
        self.assertFalse(sync.same_package(self.avatar, "0" * 64))
        self.write("5_rpf_package/VToonTrace.txt", b"7117\nvtoon-forward\n7117 72 7200\n")
        for recorded in (FROZEN["137c076"], FROZEN["47aece5"], FROZEN["v2"]):
            self.assertFalse(sync.same_package(self.avatar, recorded), recorded)  # a package that changed is still noticed


class CleanRuntimeHardeningTest(PlanFixture):
    def setUp(self):
        super().setUp()
        self.patches.enter_context(patch.object(replacement, "game_is_running", return_value=False))
        for name in (*sync.DATA_FILES.values(), "VToonTrace.txt", "GTAVPhysBones.ini", "VToonTrace.ini", *sync.PLUGINS):
            (self.game / name).write_bytes(b"X")
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [1, 2])
        (self.game / "GTAVPhysBones.ini").write_text("[General]\ntarget_ped_model = player_zero\n", "utf-8")

    def run_tool(self, *arguments):
        with contextlib.redirect_stdout(self.output):
            code = clean_runtime.main(["--lang", "en", *arguments])
        return code, self.output.getvalue()

    def test_registry_that_cannot_get_read_stops_item_before_anything_is_removed(self):
        """Audit 58 (7): the files used to go first and the message said nothing had changed."""
        (self.mods / "vrc2gtav_peds.json").write_text("{not json")
        with self.assertRaises(SystemExit):
            self.run_tool("--apply")
        self.assertTrue((self.game / "VToonTrace_panels.bin").is_file())
        self.assertFalse(replacement.runtime_backups_dir().exists())

    def test_the_way_back_of_earlier_update_stops_item_before_the_backup_and_is_listed(self):
        (self.game / "VToonTrace_panels.bin.old").write_bytes(b"THE WAY BACK")
        code, text = self.run_tool("--apply")
        self.assertEqual(code, 1)
        self.assertIn("VToonTrace_panels.bin.old", text)
        self.assertTrue((self.game / "VToonTrace_panels.bin").is_file())
        self.assertFalse(replacement.runtime_backups_dir().exists())  # no backup was made for a removal that did not happen

    def test_refusal_of_the_room_is_message_not_traceback(self):
        with patch.object(replacement, "disk_free", return_value=0):
            with self.assertRaises(SystemExit):
                self.run_tool("--apply")
        self.assertTrue((self.game / "VToonTrace_panels.bin").is_file())

    def test_what_was_saved_is_what_is_removed_and_file_that_appears_meanwhile_stays(self):
        """Audit 58 (8): the list of what to remove used to be made again after the backup."""
        original = replacement.save_backups

        def saving_then_file_appears(archives, runtime=()):
            original(archives, runtime)
            (self.game / "VToonTrace_fur.bin").write_bytes(b"APPEARED AFTER THE LISTING")

        with patch.object(replacement, "save_backups", saving_then_file_appears):
            code, _text = self.run_tool("--apply")
        self.assertEqual(code, 0)
        self.assertFalse((self.game / "VToonTrace_panels.bin").exists())
        self.assertTrue((self.game / "VToonTrace_fur.bin").is_file())  # not listed, not saved, not removed

    def test_no_backup_belongs_to_the_run_and_the_message_does_not_claim_one(self):
        os.environ.pop("VRC2GTAV_NO_BACKUP", None)
        code, _text = self.run_tool("--no-backup")  # only listing: the switch is not turned on for that
        self.assertEqual(code, 0)
        self.assertTrue(replacement.deploy_safety_helper.backup_enabled())
        with patch.dict(os.environ):
            code, text = self.run_tool("--apply", "--no-backup")
        self.assertEqual(code, 0)
        self.assertIn("No backup was made", text)
        self.assertFalse(replacement.runtime_backups_dir().exists())
        self.assertTrue(replacement.deploy_safety_helper.backup_enabled())  # and it is back on for the next operation of the process

    def test_earlier_run_that_removed_the_files_and_did_not_finish_the_registry_is_finished(self):
        for name in (*sync.DATA_FILES.values(), "VToonTrace.txt", "GTAVPhysBones.ini", "VToonTrace_profiles.bin"):
            (self.game / name).unlink(missing_ok=True)
        (self.mods / "x64e.rpf").write_bytes(b"A")
        (self.mods / "vrc2gtav_peds.json").write_text(json.dumps({"ig_denise": {"char_id": 5, "runtime_id": 5}, "player_one": {"char_id": 2, "leaving": True}}))
        code, text = self.run_tool("--apply")
        self.assertEqual(code, 0)
        self.assertIn("nothing to clean", text)
        entries = replacement.registry_entries()
        self.assertEqual(sorted(entries), ["ig_denise"])  # the pending avatar is gone
        self.assertEqual(entries["ig_denise"]["runtime_id"], 0)  # and no bank is held

    def test_second_operation_cannot_clean_while_one_runs(self):
        with replacement.operation():
            with patch.object(replacement, "process_alive", lambda pid: True), patch.object(os, "getpid", lambda: 31337):
                with self.assertRaises(SystemExit):
                    self.run_tool("--apply")
        self.assertTrue((self.game / "VToonTrace_panels.bin").is_file())


class OperationTest(InstallFixture):
    def test_build_refuses_to_start_while_another_operation_runs_on_the_same_mods_folder(self):
        with replacement.operation(), patch.object(replacement, "LOCK_WAIT_SECONDS", 0):
            self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), "refused")
        self.assertEqual(self.events, [])
        self.assertIn(str(os.getpid()), self.output.getvalue())

    def test_the_work_of_build_is_in_folder_of_its_own_that_is_gone_after_item(self):
        seen = []
        original = replacement.build_dummy_texture
        self.patches.enter_context(patch.object(replacement, "build_dummy_texture", lambda target: seen.append(Path(target).parent) or original(target)))
        with patch.object(replacement, "build_dummy_texture", lambda target: seen.append(Path(target).parent)):
            self.build(["ig_denise"], self.export("ig_denise"))
        self.assertEqual(seen[0].name, f"run_{os.getpid()}")
        self.assertFalse(seen[0].exists())

    def test_failed_build_still_removes_its_own_work_and_the_lock(self):
        self.made_filter = None
        self.build(["ig_denise"], self.export("ig_denise"))
        self.assertFalse((replacement.WORK / f"run_{os.getpid()}").exists())
        replacement.release_lock(replacement.take_lock())  # the lock is free (the file may stay: it only matters that nobody holds it)

    def test_the_archives_are_all_packed_before_the_first_is_installed_and_packing_that_fails_installs_nothing(self):
        """Audit 58 (10)."""
        def stage(target, folder, stack):
            if target.name == "x64v.rpf":
                raise ValueError("table too large")
            return self.stage_archive(target, folder, stack)

        with patch.object(replacement, "stage_archive", stage):
            with self.assertRaises(ValueError):
                replacement.replace(["ig_denise", "player_zero"], packages=self.export("ig_denise", "player_zero"))
        self.assertFalse((self.mods / "x64e.rpf").exists())
        self.assertNotIn("backups", self.events)
        self.assertEqual(replacement.registry(), {})

    def test_second_look_at_the_room_comes_before_the_backups_and_the_writing(self):
        events = []
        with patch.object(replacement, "check_room_before_writing", lambda *args: events.append("room")), \
                patch.object(replacement, "save_backups", lambda *args, **kwargs: events.append("backups")):
            self.build(["ig_denise"], self.export("ig_denise"))
        self.assertEqual(events, ["room", "backups"])


class RoomDetailsTest(PlanFixture):
    def test_the_data_files_are_counted_on_the_disk_where_they_are_made_not_where_the_extractions_are(self):
        added = []
        original = replacement.Room.add
        disks = {str(replacement.MODS): 1, str(replacement.WORK): 2, str(self.game): 1}
        with patch.object(replacement.Room, "add", lambda room, path, amount, what: added.append((Path(path), amount, what)) or original(room, path, amount, what)), \
                patch.object(replacement, "volume_of", lambda path: disks.get(str(path), 1)):
            replacement.check_room_for_batch([], [], replacement.MODS, [], regenerate=5 * 2 ** 20, scratch=replacement.WORK)
        self.assertIn((replacement.WORK, 5 * 2 ** 20, "the run-time files being built"), added)
        self.assertNotIn((replacement.MODS, 5 * 2 ** 20, "the run-time files being built"), added)

    def test_volume_that_cannot_get_read_falls_back_to_the_drive(self):
        with patch.object(replacement.Path, "exists", lambda self: True), patch.object(replacement.os, "stat", side_effect=OSError("no access")):
            self.assertEqual(replacement.volume_of(self.root), os.path.splitdrive(os.path.abspath(self.root))[0].lower() or "0")

    def test_restore_counts_one_extraction_not_the_sum(self):
        first, second = self.mods / "x64e.rpf", self.mods / "x64v.rpf"
        first.write_bytes(b"A" * 1000)
        second.write_bytes(b"B" * 3000)
        added = []
        original = replacement.Room.add
        with patch.object(replacement.Room, "add", lambda room, path, amount, what: added.append((what, amount)) or original(room, path, amount, what)):
            replacement.check_room_for_batch([first, second], [], replacement.MODS, [], one_by_one=True)
            replacement.check_room_for_batch([first, second], [], replacement.MODS, [])
        extraction = [amount for what, amount in added if what == "the work folder"]
        self.assertEqual(extraction, [int(3000 * replacement.EXTRACTION_FACTOR), int(4000 * replacement.EXTRACTION_FACTOR)])

    def test_all_the_new_archives_are_counted_together_in_the_mods_folder(self):
        first, second = self.mods / "x64e.rpf", self.mods / "x64v.rpf"
        first.write_bytes(b"A" * 1000)
        second.write_bytes(b"B" * 3000)
        added = []
        original = replacement.Room.add
        with patch.object(replacement.Room, "add", lambda room, path, amount, what: added.append((what, amount)) or original(room, path, amount, what)):
            replacement.check_room_for_batch([first, second], [], replacement.WORK, [])
        self.assertIn(("the mods folder", 4000), added)  # they are all packed before any is installed


if __name__ == "__main__":
    unittest.main()
