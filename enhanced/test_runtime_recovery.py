"""Install and restore when something goes wrong halfway: what the registry remembers, what can be repeated, and what is written before a
refusal (audit 57). No game, no RAGE, no Blender."""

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
from enhanced.test_runtime_plan import GOOD_FILTER, PlanFixture


def write_fake_archive(output, folder):
    """The packing of an archive, standing in: a small file where the packer would put one."""
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    Path(output).write_bytes(b"RESTORED ARCHIVE")


class FakePrepared:
    """What `runtime_sync.prepare` hands over, for the tests that only look at what the builder does around it."""

    def __init__(self, ids, fail=None, **result):
        self.ids, self.fail, self.calls = ids, fail, 0
        self.result = {"changed": [], "missing_plugins": [], "warnings": [], **result}

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def publish(self, replace=None, progress=None):
        self.calls += 1
        if progress:
            progress(0.8, "publish")
        if self.fail:
            raise self.fail
        return self.result


class RecoveryFixture(PlanFixture):
    def fake_prepare(self, fail=None, error=None, **result):
        """Patches `sync.prepare`; the calls are kept in `self.prepare_calls`, the prepared object in `self.prepared`."""
        self.prepare_calls = []
        self.prepared = None

        def prepare(root, entries, plugins, **kwargs):
            self.prepare_calls.append((root, entries, plugins, kwargs))
            if error:
                raise error
            if kwargs.get("progress"):
                kwargs["progress"](0.0, "generate")
            self.prepared = FakePrepared({ped: self.ids_of([(ped, None)])[ped] for ped, _folder in entries}, fail, **result)
            return self.prepared

        return patch.object(sync, "prepare", prepare)

    def generator(self, entries, scratch):
        """The profile generator, standing in: files of the real layout (sizes, CRC-32, panels) for the ids the fixture gives the avatars."""
        scratch = Path(scratch)
        ids = [self.ids_of([entry])[entry[0]] for entry in entries]
        blobs = sync_test.make_blobs(len(ids))
        for name, data in blobs.items():
            (scratch / name).write_bytes(data)
        sync_test.write_profiles(scratch / "vtoon_profiles.bin", ids, blobs=blobs)
        return {target: scratch / source for source, target in sync.DATA_FILES.items()}

    def bank_ids(self):
        return sync.installed_runtime(self.game)["ids"]


class SharedBankRecoveryTest(RecoveryFixture):
    def test_unwritten_cutscene_install_does_not_inherit_its_story_bank(self):
        story, cutscene = "ig_amandatownley", "cs_amandatownley"
        self.char_ids[story] = 6
        self.install(story)
        replacement.remember([cutscene], ids={cutscene: 6}, installing=True)
        runtime = {"ids": [6], "models": [story, cutscene], "unreadable": False}
        with patch.object(sync, "installed_runtime", return_value=runtime):
            replacement.settle_registry()
            self.assertTrue(replacement.registry_entries()[cutscene]["installing"])
            runtime["models"].remove(cutscene)
            replacement.settle_registry()
            self.assertEqual(set(replacement.registry_entries()), {story})
            self.assertEqual(replacement.registry_entries()[story]["runtime_id"], 6)


class SyncHookTest(RecoveryFixture):
    def test_the_direct_script_says_the_runtime_stays_untouched(self):
        with contextlib.redirect_stdout(self.output):
            replacement.sync_runtime_files(None, ["player_two"])
        self.assertIn("enhanced", self.output.getvalue().lower())

    def test_the_bar_moves_through_the_last_part_while_the_data_are_built(self):
        self.make_package("player_zero")
        self.install("player_zero")
        told = []
        with self.fake_prepare(), contextlib.redirect_stdout(StringIO()):
            replacement.sync_runtime_files(self.packages("player_zero"), ["player_zero"], lambda percent, text: told.append((percent, text)))
        self.assertEqual(len(told), 2)
        self.assertTrue(replacement.RUNTIME_LOW <= told[0][0] < told[1][0] <= 100.0)
        self.assertNotEqual(told[0][1], told[1][1])

    def test_every_registered_avatar_is_handed_over_protagonists_first(self):
        for ped in ("ig_denise", "player_two", "player_zero"):
            self.make_package(ped, fingerprint=f"v2:{ped}")
        self.install("ig_denise", "player_two", "player_zero")
        with self.fake_prepare(), contextlib.redirect_stdout(StringIO()):
            replacement.sync_runtime_files(self.packages("player_zero"), ["player_zero"])
        root, entries, _plugins, _kwargs = self.prepare_calls[0]
        self.assertEqual(root, self.game)
        self.assertEqual([ped for ped, _folder in entries], ["player_zero", "player_two", "ig_denise"])

    def test_the_data_are_made_in_the_work_folder_with_the_ids_the_registry_confirmed(self):
        self.make_package("player_zero")
        self.install("player_zero")
        replacement.remember(["player_zero"], ids={"player_zero": 19})  # the package was rebuilt with another id; the data still hold the old
        with self.fake_prepare(), contextlib.redirect_stdout(StringIO()):
            replacement.sync_runtime_files(None if False else self.packages("player_zero"), ["player_zero"])
        kwargs = self.prepare_calls[0][3]
        self.assertEqual(kwargs["known_ids"], {"player_zero": {self.char_ids["player_zero"], 19}})  # the id of the data and the id of the new package, both its own
        self.assertTrue(Path(kwargs["scratch_parent"]).is_relative_to(replacement.WORK))  # not beside the files they replace: that doubles the room

    def test_package_that_changed_since_item_was_judged_is_refused_before_the_data_are_made(self):
        self.make_package("ig_denise", fingerprint="v2:judged")
        self.install("ig_denise")
        self.fingerprints["ig_denise"] = "v2:changed during the build"
        with self.fake_prepare():
            text = self.refused(replacement.sync_runtime_files, self.packages("ig_denise"), ["ig_denise"], expected={"ig_denise": "v2:judged"})
        self.assertIn("ig_denise", text)
        self.assertEqual(self.prepare_calls, [])

    def test_the_avatars_registered_by_the_first_algorithm_learn_the_new_fingerprint_and_ids_after_sync(self):
        self.make_package("player_one", fingerprint="v2:the package")
        (self.mods / "x64v.rpf").write_bytes(b"A")
        replacement.remember(["player_one"], fingerprints={"player_one": "an old kind of fingerprint"})
        with self.fake_prepare(), contextlib.redirect_stdout(StringIO()):
            replacement.sync_runtime_files(self.packages("player_one"), ["player_one"])
        self.assertEqual(replacement.registry()["player_one"], "v2:the package")
        self.assertIn("player_one", replacement.registered_ids())

    def test_refusal_while_preparing_is_message_and_nothing_was_published(self):
        self.make_package("player_zero")
        self.install("player_zero")
        with self.fake_prepare(error=sync.RuntimeRefused("runtime_plugin_invalid", name="VToonTrace.asi", reason="old format")):
            text = self.refused(replacement.sync_runtime_files, self.packages("player_zero"), ["player_zero"])
        self.assertIn("old format", text)
        self.assertIn("Nothing was changed", text)  # and it is true now: this happens before the first archive

    def test_failure_while_publishing_is_message_and_not_traceback(self):
        self.make_package("player_zero")
        self.install("player_zero")
        with self.fake_prepare(fail=sync.RuntimeRefused("runtime_invalid", reason="no mode line")):
            text = self.refused(replacement.sync_runtime_files, self.packages("player_zero"), ["player_zero"])
        self.assertIn("no mode line", text)
        with self.fake_prepare(fail=PermissionError("the plugin is open")):
            text = self.refused(replacement.sync_runtime_files, self.packages("player_zero"), ["player_zero"])
        self.assertIn("the plugin is open", text)

    def test_missing_plugin_names_the_script_that_builds_the_plugin(self):
        self.make_package("player_zero")
        self.install("player_zero")
        with self.fake_prepare(missing_plugins=["GTAVPhysBones.asi"]), contextlib.redirect_stdout(self.output):
            replacement.sync_runtime_files(self.packages("player_zero"), ["player_zero"])
        self.assertIn("build_physbones.bat", self.output.getvalue())

    def test_previous_copy_that_stayed_is_told_not_hidden(self):
        self.make_package("player_zero")
        self.install("player_zero")
        with self.fake_prepare(warnings=[("VToonTrace.asi.old", "locked")]), contextlib.redirect_stdout(self.output):
            replacement.sync_runtime_files(self.packages("player_zero"), ["player_zero"])
        self.assertIn("VToonTrace.asi.old", self.output.getvalue())

    def test_sync_that_fails_after_id_change_can_simply_get_repeated(self):
        """Audit 57 (3): the registry took the new id before the sync, the data files kept the old one, and the second try was refused."""
        self.make_package("ig_denise")
        self.install("ig_denise")  # id 10 in the registry and confirmed for the data
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [self.char_ids["ig_denise"]])
        old = self.char_ids["ig_denise"]
        self.char_ids["ig_denise"] = 17  # the new package has another id
        replacement.remember(["ig_denise"], ids={"ig_denise": 17})  # what an install does right after its archives are written
        self.assertEqual(replacement.known_runtime_ids(), {"ig_denise": {old, 17}})  # the data hold the old bank or the new one, and both are its
        failing = {"on": True}
        real = replacement.replace_with_retry

        def replace(source, target):
            if failing["on"] and Path(target).name == "VToonTrace_profiles.bin" and Path(source).name.endswith(".new"):
                raise PermissionError("the antivirus holds the file")
            real(source, target)

        with patch.object(replacement, "runtime_generator", self.generator), patch.object(replacement, "replace_with_retry", replace):
            self.refused(replacement.sync_runtime_files, self.packages("ig_denise"), ["ig_denise"])
            self.assertEqual(self.bank_ids(), {old})  # nothing changed
            self.assertEqual(replacement.known_runtime_ids(), {"ig_denise": {old, 17}})
            failing["on"] = False
            with contextlib.redirect_stdout(StringIO()):
                replacement.sync_runtime_files(self.packages("ig_denise"), ["ig_denise"])  # the same command again goes through
        self.assertEqual(self.bank_ids(), {17})
        self.assertEqual(replacement.known_runtime_ids(), {"ig_denise": {17}})


class RestoreRuntimeTest(RecoveryFixture):
    FILES = (*sync.DATA_FILES.values(), "VToonTrace.txt", "VToonTrace.ini", "GTAVPhysBones.ini", "GTAVView.ini", *sync.PLUGINS)

    def setUp(self):
        super().setUp()
        for name in self.FILES:
            (self.game / name).write_bytes(b"X")

    def installed(self, ids, chains=()):
        """The data files of avatars installed as the builder (or the harness) leaves them: banks for `ids`, chains for `chains`."""
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", list(ids))
        text = "[General]\ntarget_ped_model = " + ",".join(chains) + "\n" + "".join(f"[Chain_{number}]\nmodel = {ped}\n" for number, ped in enumerate(chains))
        (self.game / "GTAVPhysBones.ini").write_text(text, "utf-8")

    def restored(self, removed):
        with contextlib.redirect_stdout(self.output):
            code = replacement.runtime_after_restore(removed)
        return code, self.output.getvalue()

    def leave(self, *peds):
        replacement.remember(list(peds), leaving=True)

    def test_no_avatar_left_removes_the_data_keeps_the_ini_and_the_plugins_and_clears_the_registry(self):
        self.install("player_zero")
        self.installed([self.char_ids["player_zero"]], ["player_zero"])
        self.leave("player_zero")
        code, _text = self.restored(["player_zero"])
        self.assertEqual(code, 0)
        self.assertFalse((self.game / "VToonTrace_panels.bin").exists())
        self.assertFalse((self.game / "GTAVPhysBones.ini").exists())
        self.assertTrue((self.game / "VToonTrace.ini").is_file())
        self.assertTrue((self.game / "VToonTrace.asi").is_file())
        self.assertEqual(replacement.registry(), {})  # nothing is pending any more

    def test_registry_that_was_empty_never_removes_the_data_and_says_how_to_clean_item(self):
        """Audit 56: five avatars installed by hand (no registry) and a restore of one name must not wipe the files of the other four."""
        self.installed([1, 2, 3, 4, 5], ["player_zero", "player_one", "player_two", "ig_denise", "ig_chef"])
        code, text = self.restored(["ig_chef"])
        self.assertEqual(code, 0)
        self.assertTrue((self.game / "VToonTrace_panels.bin").is_file())
        self.assertTrue((self.game / "VToonTrace_profiles.bin").is_file())
        chains = (self.game / "GTAVPhysBones.ini").read_text("utf-8")
        self.assertNotIn("model = ig_chef", chains)
        self.assertIn("model = player_zero", chains)
        self.assertIn("registry", text)
        self.assertIn("clean_runtime", text)  # the way out is named

    def test_data_that_names_avatars_the_registry_never_listed_are_not_removed(self):
        self.install("player_zero")
        self.installed([self.char_ids["player_zero"], 6], ["player_zero", "ig_denise"])  # the registry knows only player_zero
        self.leave("player_zero")
        code, text = self.restored(["player_zero"])
        self.assertEqual(code, 0)
        self.assertTrue((self.game / "VToonTrace_panels.bin").is_file())
        self.assertIn("ig_denise", (self.game / "GTAVPhysBones.ini").read_text("utf-8"))
        self.assertIn("char id 6", text)
        self.assertIn("player_zero", replacement.registry())  # still pending: the bank of player_zero is in the data

    def test_avatars_left_with_their_packages_make_the_data_again_and_the_registry_is_confirmed(self):
        self.make_package("player_one")
        self.install("player_one", "player_zero")
        self.installed([self.char_ids["player_zero"], self.char_ids["player_one"]], ["player_zero", "player_one"])
        self.leave("player_zero")
        with self.fake_prepare(), contextlib.redirect_stdout(StringIO()):
            code = replacement.runtime_after_restore(["player_zero"])
        self.assertEqual(code, 0)
        kwargs = self.prepare_calls[0][3]
        self.assertEqual(kwargs["dropping"], {"player_zero"})  # the restored avatar may leave the data
        self.assertEqual(kwargs["known_ids"]["player_zero"], {self.char_ids["player_zero"]})  # and its bank is the one the registry confirmed
        self.assertEqual(sorted(replacement.registry()), ["player_one"])  # the pending avatar is gone from the registry for good

    def test_avatars_left_without_their_packages_lose_the_chains_and_the_pending_mark_stays(self):
        self.install("player_one", "player_zero")
        (self.game / "GTAVPhysBones.ini").write_text(sync.merge_physbones([
            "[General]\ntarget_ped_model = player_zero\n[Chain_0]\nmodel = player_zero\n",
            "[General]\ntarget_ped_model = player_one\n[Chain_0]\nmodel = player_one\n"]), "utf-8")
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [self.char_ids["player_zero"], self.char_ids["player_one"]])
        self.leave("player_zero")
        code, text = self.restored(["player_zero"])
        self.assertEqual(code, 0)
        chains = (self.game / "GTAVPhysBones.ini").read_text("utf-8")
        self.assertNotIn("model = player_zero", chains)
        self.assertIn("model = player_one", chains)
        self.assertTrue((self.game / "VToonTrace_panels.bin").is_file())  # the data files stay: they cannot be rebuilt here
        self.assertIn("player_one", text)  # the message names who has no package
        self.assertIn("player_zero", replacement.registry())  # and the bank of the restored avatar is remembered for the next try
        self.assertEqual(replacement.known_runtime_ids()["player_zero"], {self.char_ids["player_zero"]})

    def test_the_restore_can_get_finished_later_and_then_build_goes_through(self):
        """Audit 57 (1): after a restore that fell back, the bank of the restored avatar must not make every later build refuse."""
        self.install("player_zero", "player_one")
        self.installed([self.char_ids["player_zero"], self.char_ids["player_one"]], ["player_zero", "player_one"])
        self.leave("player_zero")
        code, _text = self.restored(["player_zero"])  # player_one has no package here: only the chains go
        self.assertEqual(code, 0)
        self.assertEqual(self.bank_ids(), {self.char_ids["player_zero"], self.char_ids["player_one"]})
        self.make_package("player_one")  # the package comes back, as the message asks
        with patch.object(replacement, "runtime_generator", self.generator), contextlib.redirect_stdout(StringIO()):
            code = replacement.runtime_after_restore(["player_zero"])
        self.assertEqual(code, 0)
        self.assertEqual(self.bank_ids(), {self.char_ids["player_one"]})
        self.assertEqual(sorted(replacement.registry()), ["player_one"])

    def test_new_avatar_is_built_over_the_bank_of_one_that_is_leaving(self):
        self.install("player_zero", "player_one")
        self.installed([self.char_ids["player_zero"], self.char_ids["player_one"]], ["player_zero", "player_one"])
        self.leave("player_zero")
        self.make_package("player_one")
        self.make_package("ig_denise", draw_filter=True)
        entries = replacement.precheck_runtime(self.packages("player_one", "ig_denise"), ["ig_denise"], "final")  # no refusal
        self.assertEqual([ped for ped, _folder in entries], ["player_one", "ig_denise"])

    def test_the_cause_of_failed_regeneration_is_in_the_message_and_the_mark_stays(self):
        self.make_package("player_one")
        self.install("player_one", "player_zero")
        self.installed([self.char_ids["player_zero"], self.char_ids["player_one"]], ["player_zero", "player_one"])
        self.leave("player_zero")
        with self.fake_prepare(error=sync.RuntimeRefused("runtime_plugin_invalid", name="VToonTrace.asi", reason="blocked by the antivirus")):
            code, text = self.restored(["player_zero"])
        self.assertEqual(code, 0)
        self.assertIn("blocked by the antivirus", text)
        self.assertNotIn("model = player_zero", (self.game / "GTAVPhysBones.ini").read_text("utf-8"))
        self.assertIn("player_zero", replacement.registry())

    def test_when_even_the_chains_cannot_get_taken_out_the_restore_says_item_failed(self):
        self.installed([5], ["player_zero", "player_one"])
        with patch.object(sync, "strip_peds", side_effect=PermissionError("the ini is open")):
            code, text = self.restored(["player_zero"])
        self.assertEqual(code, 1)
        self.assertIn("the ini is open", text)

    def test_the_view_of_the_last_avatar_that_had_one_goes_with_item(self):
        self.install("player_zero", "player_one")
        self.installed([self.char_ids["player_zero"], self.char_ids["player_one"]], ["player_zero", "player_one"])
        (self.game / "GTAVView.ini").write_text("[player_zero]\nx = 1\n", "utf-8")
        self.leave("player_zero")
        code, _text = self.restored(["player_zero"])
        self.assertEqual(code, 0)
        self.assertFalse((self.game / "GTAVView.ini").exists())

    def test_view_that_names_foreign_avatar_keeps_the_data(self):
        self.install("player_zero")
        self.installed([self.char_ids["player_zero"]], ["player_zero"])
        (self.game / "GTAVView.ini").write_text("[player_zero]\nx = 1\n\n[ig_stranger]\nx = 2\n", "utf-8")
        self.leave("player_zero")
        code, text = self.restored(["player_zero"])
        self.assertEqual(code, 0)
        self.assertTrue((self.game / "VToonTrace_panels.bin").is_file())
        self.assertIn("ig_stranger", text)


class RestoreCommandTest(RecoveryFixture):
    def setUp(self):
        super().setUp()
        self.events = []
        enter = self.patches.enter_context
        enter(patch.object(replacement, "game_is_running", return_value=False))
        enter(patch.object(replacement, "find_dlc_overrides", lambda peds: {}))
        enter(patch.object(replacement, "rage", lambda *args: self.events.append("rage")))
        enter(patch.object(replacement, "build_rpf7_open_streaming", write_fake_archive))
        enter(patch.object(replacement, "check_room_for_batch", lambda archives, *args, **kwargs: self.events.append(("room", [archive.name for archive in archives]))))
        enter(patch.object(replacement.shutil, "copytree", lambda *args, **kwargs: None))
        enter(contextlib.redirect_stdout(self.output))
        (self.game / "x64e.rpf").write_bytes(b"O")
        (self.game / "x64v.rpf").write_bytes(b"O")

    def test_restore_with_nothing_registered_says_and_and_points_to_the_cleanup_tool(self):
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [1, 2, 3, 4, 5])
        self.assertEqual(replacement.restore_peds(True, "", False), 0)
        self.assertIn("clean_runtime", self.output.getvalue())  # not a silent success
        self.assertEqual(self.events, [])
        self.assertTrue((self.game / "VToonTrace_profiles.bin").is_file())

    def test_restore_marks_the_avatar_as_leaving_and_second_one_finishes_the_cleanup(self):
        self.install("player_zero")
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [self.char_ids["player_zero"]])
        (self.game / "GTAVPhysBones.ini").write_text("[General]\ntarget_ped_model = player_zero\n[Chain_0]\nmodel = player_zero\n", "utf-8")
        with patch.object(replacement, "runtime_after_restore", lambda removed, report=None: 1):  # the run-time step fails this time
            self.assertEqual(replacement.restore_peds(False, "player_zero", False), 1)
        entries = replacement.registry_entries()
        self.assertTrue(entries["player_zero"]["leaving"])  # the archive is restored, the cleanup is pending, and the id is remembered
        self.assertEqual(entries["player_zero"]["runtime_id"], self.char_ids["player_zero"])
        self.assertIn("rage", self.events)
        self.events.clear()
        self.assertEqual(replacement.restore_peds(True, "", False), 0)  # the same command again
        self.assertNotIn("rage", self.events)  # the archives were restored already: only the run-time part is repeated
        self.assertFalse((self.game / "VToonTrace_profiles.bin").exists())  # nothing else is installed: the data go
        self.assertEqual(replacement.registry(), {})

    def test_nothing_is_written_when_the_game_is_open(self):
        self.install("player_zero")
        with patch.object(replacement, "game_is_running", return_value=True):
            self.refused(replacement.restore_peds, True, "", False)
        self.assertEqual(self.events, [])
        self.assertFalse(replacement.registry_entries()["player_zero"]["leaving"])

    def test_the_room_of_the_run_time_data_is_counted_where_they_are_made(self):
        self.install("player_zero", "player_one")
        seen = {}

        def room(existing, new_ones, staging, runtime, regenerate=0, scratch=None, one_by_one=False):
            seen.update(staging=staging, scratch=scratch, regenerate=regenerate, one_by_one=one_by_one)

        with patch.object(replacement, "check_room_for_batch", room), patch.object(replacement, "runtime_after_restore", lambda *args, **kwargs: 0):
            replacement.restore_peds(False, "player_zero", False)
        self.assertEqual(seen["staging"], replacement.MODS)  # the extractions are made in the mods folder
        self.assertEqual(seen["scratch"], replacement.WORK)  # the data files in the work folder
        self.assertGreater(seen["regenerate"], 0)  # for the avatar that stays
        self.assertTrue(seen["one_by_one"])  # the extractions are one archive at a time: not the sum

    def test_ped_that_is_not_installed_changes_nothing_and_says_and(self):
        self.assertEqual(replacement.restore_peds(False, "ig_chef", False), 0)
        self.assertIn("x64e.rpf", self.output.getvalue())
        self.assertEqual([event for event in self.events if event != "rage"], [])
        self.assertFalse((self.mods / "vrc2gtav_peds.json").exists())


class InstallFixture(RecoveryFixture):
    """`replace_peds` on packages the common builder has just exported, with the conversion standing in (no RAGE, no Blender)."""

    def setUp(self):
        super().setUp()
        self.events = []
        self.made_filter = GOOD_FILTER  # what the conversion writes for every avatar (None: it makes none)
        self.failing_ped = None
        enter = self.patches.enter_context
        enter(patch.object(replacement, "avatar_inputs", lambda ped, packages=None, atlas_slot=None: {}))
        enter(patch.object(replacement, "replacement_sources", lambda *args, **kwargs: {}))
        enter(patch.object(replacement, "body_name", lambda ped, packages=None: "uppr_000_u.ydd"))
        enter(patch.object(replacement, "atlas_name", lambda ped, files=None, packages=None: "a.ytd"))
        enter(patch.object(replacement, "rage", lambda *args: None))
        enter(patch.object(replacement, "build_dummy_texture", lambda target: None))
        enter(patch.object(replacement, "build_rpf7_open_streaming", lambda output, folder: None))
        enter(patch.object(replacement, "find_dlc_overrides", lambda peds: {}))
        enter(patch.object(replacement, "game_is_running", return_value=False))
        enter(patch.object(replacement, "run_worker", self.convert))
        enter(patch.object(replacement, "stage_archive", self.stage_archive))
        enter(patch.object(replacement, "install_staged", self.install_staged))
        enter(patch.object(replacement, "runtime_generator", self.make_data))
        enter(patch.object(replacement, "build_dlc_packs", lambda *args, **kwargs: self.events.append("dlc built") or []))
        enter(patch.object(replacement, "stage_dlc_packs", lambda built, stack: []))
        enter(patch.object(replacement, "install_dlc_packs", lambda *args, **kwargs: self.events.append("dlc published")))
        enter(patch.object(replacement, "save_backups", lambda archives, runtime=(): self.events.append("backups")))
        enter(patch.dict(os.environ, {"VRC2GTAV_WORK_DIR": str(self.root / "work")}))
        enter(contextlib.redirect_stdout(self.output))
        self.real_publish_runtime = replacement.publish_runtime
        enter(patch.object(replacement, "publish_runtime", self.publish_runtime))

    def publish_runtime(self, *args, **kwargs):
        self.events.append("runtime")
        return self.real_publish_runtime(*args, **kwargs)

    def convert(self, job):
        self.events.append("convert " + job["ped"])
        if self.made_filter is not None and job["ped"] != self.failing_ped and job["draw_filter"]:
            Path(job["draw_filter"]).write_text(self.made_filter)

    def make_data(self, entries, scratch):
        self.events.append("data")
        return self.generator(entries, scratch)

    def stage_archive(self, target, folder, stack):
        """The packing of a new archive beside its target, standing in: a file in a folder of its own that the stack removes."""
        self.events.append("stage " + target.name)
        path = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=self.root))) / target.name
        path.write_bytes(b"NEW ARCHIVE")
        return path

    def install_staged(self, target, staged):
        self.events.append("publish " + target.name)
        target.write_bytes(staged.read_bytes())

    def export(self, *peds):
        """What the common builder leaves for an avatar it has just built: the manifest and the package, no draw filter yet."""
        for ped in peds:
            self.make_package(ped, draw_filter=False)
        return self.packages(*peds)

    def build(self, peds, packages):
        try:
            return replacement.replace(list(peds), packages=packages)
        except SystemExit as stop:
            self.assertEqual(stop.code, 1)
            return "refused"

class InstallOrderTest(InstallFixture):
    """What happens first, what is checked with which draw filter and what has been written when a check refuses."""

    def test_the_first_build_converts_makes_the_data_and_only_then_backs_up_and_writes(self):
        """Audit 56 (a package without a draw filter is what every new avatar is before the conversion) and 57 (the data are made first)."""
        result = self.build(["ig_denise"], self.export("ig_denise"))
        self.assertEqual(result, 0)
        self.assertEqual(self.events, ["convert ig_denise", "data", "dlc built", "stage x64e.rpf", "backups", "publish x64e.rpf", "dlc published", "runtime"])
        self.assertTrue((self.npcs / "ig_denise" / "5_rpf_package" / "VToonTrace.txt").is_file())
        self.assertEqual(replacement.registry(), {"ig_denise": "v2:one"})
        self.assertEqual(replacement.registered_ids(), {"ig_denise": self.char_ids["ig_denise"]})
        self.assertEqual(replacement.known_runtime_ids(), {"ig_denise": {self.char_ids["ig_denise"]}})  # confirmed by the sync that followed
        self.assertEqual(self.bank_ids(), {self.char_ids["ig_denise"]})

    def test_conversion_that_makes_no_filter_refuses_the_build_before_anything_is_written(self):
        self.made_filter = None
        self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), "refused")
        self.assertEqual(self.events, ["convert ig_denise"])  # no data, no backup, no archive
        self.assertFalse((self.mods / "x64e.rpf").exists())
        self.assertEqual(replacement.registry(), {})
        self.assertIn("ig_denise", self.output.getvalue())

    def test_filter_the_plugin_would_refuse_is_caught_before_the_archives_too(self):
        self.made_filter = "7116\nvtoon-forward\n7116 72 1\n"
        self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), "refused")
        self.assertNotIn("publish x64e.rpf", self.events)
        self.assertNotIn("backups", self.events)
        self.assertEqual(replacement.registry(), {})

    def test_every_group_is_converted_before_the_first_archive_is_written(self):
        """A refusal for the second archive must not come after the first one is already installed."""
        self.failing_ped = "player_zero"  # the avatar of the second archive has no filter
        self.assertEqual(self.build(["ig_denise", "player_zero"], self.export("ig_denise", "player_zero")), "refused")
        self.assertEqual(self.events, ["convert ig_denise", "convert player_zero"])
        self.assertFalse((self.mods / "x64e.rpf").exists())
        self.assertEqual(replacement.registry(), {})
        self.events.clear()
        self.failing_ped = None
        self.assertEqual(self.build(["ig_denise", "player_zero"], self.export("ig_denise", "player_zero")), 0)
        self.assertEqual(self.events[:2], ["convert ig_denise", "convert player_zero"])  # both conversions come first
        self.assertLess(self.events.index("data"), self.events.index("backups"))
        # every archive is packed before the first one is installed, and the backups come between the two
        self.assertEqual(self.events[-6:], ["stage x64v.rpf", "backups", "publish x64e.rpf", "publish x64v.rpf", "dlc published", "runtime"])
        self.assertLess(self.events.index("stage x64e.rpf"), self.events.index("backups"))

    def test_plugin_that_is_not_the_one_expected_is_refused_before_anything_is_written(self):
        """Audit 57 (4): the build used to publish the archives and only then find out."""
        (self.plugins).mkdir(exist_ok=True)
        (self.plugins / "VToonTrace.asi").write_bytes(b"AN OLD PLUGIN")
        (self.plugins / "GTAVPhysBones.asi").write_bytes(b"A PLUGIN")
        (self.plugins / sync.PLUGIN_MANIFEST).write_text(json.dumps({
            "format": {"magic": sync.PROFILE_MAGIC, "fields": sync.PROFILE_FIELDS - 1, "slots": sync.PROFILE_SLOTS, "max_banks": sync.MAX_AVATARS},
            "files": {}}))
        self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), "refused")
        self.assertEqual(self.events, [])  # refused at the start: not even converted
        self.assertFalse((self.mods / "x64e.rpf").exists())

    def test_the_way_back_of_earlier_update_is_refused_before_anything_is_written(self):
        (self.game / "VToonTrace_panels.bin.old").write_bytes(b"THE WAY BACK")
        self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), "refused")
        self.assertEqual(self.events, [])
        self.assertIn("VToonTrace_panels.bin.old", self.output.getvalue())
        self.assertEqual((self.game / "VToonTrace_panels.bin.old").read_bytes(), b"THE WAY BACK")

    def test_what_the_generator_made_is_checked_before_the_first_archive(self):
        """Audit 57 (6): a profile file the plugin would refuse used to be found out after the archives were installed."""
        def wrong(entries, scratch):
            files = self.generator(entries, scratch)
            sync_test.write_profiles(Path(scratch) / "vtoon_profiles.bin", [31], blobs=sync_test.make_blobs(1))  # a bank for an avatar that is not in the build
            return files

        with patch.object(replacement, "runtime_generator", wrong):
            self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), "refused")
        self.assertNotIn("publish x64e.rpf", self.events)
        self.assertNotIn("backups", self.events)
        self.assertEqual(replacement.registry(), {})

    def test_refused_build_leaves_no_backups_and_no_work_behind(self):
        self.made_filter = None
        with patch.object(replacement, "save_backups", replacement.save_backups.__wrapped__ if hasattr(replacement.save_backups, "__wrapped__") else (lambda *args, **kwargs: None)):
            self.build(["ig_denise"], self.export("ig_denise"))
        self.assertFalse(replacement.backups_dir().exists())

    def test_registered_avatar_without_its_package_stops_the_run_before_the_conversion(self):
        self.install("player_zero")  # installed by an earlier build, and its package is no longer in the builder folder
        shutil_target = self.npcs / "player_zero"
        self.assertFalse(shutil_target.exists())
        self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), "refused")
        self.assertEqual(self.events, [])
        self.assertIn("player_zero", self.output.getvalue())

    def test_the_avatars_installed_by_earlier_builds_are_judged_with_the_filter_they_already_have(self):
        self.make_package("player_zero")
        self.install("player_zero")
        self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), 0)
        self.assertEqual(sorted(replacement.registry()), ["ig_denise", "player_zero"])

    def test_leaving_avatar_is_rebuilt_as_installed_again(self):
        self.make_package("ig_denise")
        self.install("ig_denise")
        replacement.remember(["ig_denise"], leaving=True)
        self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), 0)
        self.assertFalse(replacement.registry_entries()["ig_denise"]["leaving"])

    def test_the_direct_command_installs_without_package_and_forgets_the_old_fingerprint_and_id(self):
        self.install("ig_denise")
        self.assertEqual(replacement.registry()["ig_denise"], "v2:one")
        self.assertEqual(replacement.registered_ids(), {"ig_denise": self.char_ids["ig_denise"]})
        self.assertEqual(replacement.replace(["ig_denise"]), 0)
        self.assertEqual(replacement.registry(), {"ig_denise": None})
        self.assertEqual(replacement.registered_ids(), {})  # nothing is known of what it was made from, the id included
        self.assertEqual(replacement.known_runtime_ids(), {"ig_denise": {self.char_ids["ig_denise"]}})  # but the bank in the data is still its

    def test_game_that_is_open_stops_build_before_anything(self):
        with patch.object(replacement, "game_is_running", return_value=True):
            self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), "refused")
        self.assertEqual(self.events, [])

    def test_package_that_changes_while_the_dlc_packs_are_made_is_refused_before_the_backups(self):
        """The data were made from the package as it was judged: if it changes before the archives are written, they would not describe it."""
        def build_and_touch(*args, **kwargs):
            self.events.append("dlc built")
            self.fingerprints["ig_denise"] = "v2:edited while the build ran"
            return []

        with patch.object(replacement, "build_dlc_packs", build_and_touch):
            self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), "refused")
        self.assertNotIn("backups", self.events)
        self.assertNotIn("publish x64e.rpf", self.events)
        self.assertEqual(replacement.registry(), {})
        self.assertIn("ig_denise", self.output.getvalue())

    def test_the_run_time_files_are_handed_the_registry_state_and_the_fingerprints_that_were_judged(self):
        seen = {}
        original = replacement.prepare_runtime

        def spy(packages, batch, report=replacement.say, expected=None):
            seen["expected"] = expected
            return original(packages, batch, report, expected)

        with patch.object(replacement, "prepare_runtime", spy):
            self.assertEqual(self.build(["ig_denise"], self.export("ig_denise")), 0)
        self.assertEqual(seen["expected"], {"ig_denise": "v2:one"})  # the fingerprints are handed over, not recomputed from scratch


class RestoreProgressTest(RecoveryFixture):
    """The bar of a restore moves with the work and reaches 100 only when the run-time files are done too (it never went back from 100)."""

    def setUp(self):
        super().setUp()
        self.told = []
        self.events = []
        enter = self.patches.enter_context
        enter(patch.object(replacement, "say", lambda percent, text: self.told.append((percent, text))))
        enter(patch.object(replacement, "game_is_running", return_value=False))
        enter(patch.object(replacement, "find_dlc_overrides", lambda peds: {}))
        enter(patch.object(replacement, "rage", lambda *args: self.events.append("rage")))
        enter(patch.object(replacement, "build_rpf7_open_streaming", write_fake_archive))
        enter(patch.object(replacement, "check_room_for_batch", lambda *args, **kwargs: None))
        enter(patch.object(replacement.shutil, "copytree", lambda *args, **kwargs: None))
        (self.game / "x64e.rpf").write_bytes(b"O")
        (self.game / "x64v.rpf").write_bytes(b"O")  # the game's own archives, the source of the originals

    def test_the_bar_moves_through_every_archive_and_ends_with_the_runtime(self):
        self.install("ig_denise", "player_zero")
        with patch.object(replacement, "runtime_after_restore", lambda removed, report=None: report(95.0, "runtime") or 0), \
                contextlib.redirect_stdout(self.output):
            self.assertEqual(replacement.restore_peds(True, "", False), 0)
        percents = [percent for percent, _text in self.told]
        self.assertEqual(percents, sorted(percents))  # the bar never goes back
        self.assertEqual(percents[-1], 100.0)
        self.assertEqual(percents.count(100.0), 1)  # and 100 is said once, at the very end
        self.assertEqual(self.told[-2][1], "runtime")  # after the run-time files, not before
        archives = [text for _percent, text in self.told if text.startswith(("x64e.rpf", "x64v.rpf"))]
        self.assertEqual(len(archives), 6)  # three steps for each of the two archives
        self.assertLess(max(percent for percent, text in self.told if text.startswith(("x64e", "x64v"))), replacement.RESTORE_SHARE)

    def test_failed_restore_never_says_100(self):
        self.install("ig_denise")
        with patch.object(replacement, "runtime_after_restore", lambda *args, **kwargs: 1), contextlib.redirect_stdout(self.output):
            self.assertEqual(replacement.restore_peds(True, "", False), 1)
        self.assertNotIn(100.0, [percent for percent, _text in self.told])

    def test_the_run_time_part_of_the_restore_reports_inside_its_share(self):
        self.make_package("player_one")
        self.install("player_one", "player_zero")
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [self.char_ids["player_zero"], self.char_ids["player_one"]])
        replacement.remember(["player_zero"], leaving=True)
        told = []
        with self.fake_prepare(), contextlib.redirect_stdout(self.output):
            replacement.runtime_after_restore(["player_zero"], lambda percent, text: told.append(percent))
        self.assertEqual(len(told), 2)
        self.assertTrue(replacement.RESTORE_SHARE <= told[0] < told[1] < 100.0)


if __name__ == "__main__":
    unittest.main()
