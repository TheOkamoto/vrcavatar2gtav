"""The Animator bundle of each avatar is delivered by the builder to animator_profiles/<ped>/ and leaves with the avatar."""

from pathlib import Path
from unittest.mock import patch
import json
import os
import subprocess
import sys
import tempfile
import unittest

from enhanced import replace_avatar, runtime_sync


def make_package(base, ped, files):
    folder = Path(base) / "npcs" / ped
    bundle = folder / "5_rpf_package" / "animator_runtime"
    for name, content in files.items():
        (bundle / name).parent.mkdir(parents=True, exist_ok=True)
        (bundle / name).write_bytes(content)
    return folder


def make_link(link, target):
    """A directory link (junction on Windows, symlink elsewhere) from `link` to `target`; False when this machine cannot make one."""
    if sys.platform.startswith("win"):
        result = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
        return result.returncode == 0
    try:
        os.symlink(target, link, target_is_directory=True)
        return True
    except OSError:
        return False


BUNDLE = {"animator_manifest.json": b'{"a": 1}', "animator_clips.bin": b"clips", "u2r_morph.bin": b"morph", "audio/hit.wav": b"sound"}


class PublishTest(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.root = Path(self.scratch.name) / "game"
        self.root.mkdir()
        self.package = make_package(self.scratch.name, "player_one", BUNDLE)
        self.target = self.root / "animator_profiles" / "player_one"

    def tearDown(self):
        self.scratch.cleanup()

    def test_bundle_arrives_with_its_audio_folder_and_list_of_what_the_builder_put(self):
        changed, problems = runtime_sync.publish_bundles(self.root, [("player_one", self.package)])
        self.assertEqual((changed, problems), (["player_one"], []))
        for name, content in BUNDLE.items():
            self.assertEqual((self.target / name).read_bytes(), content)
        self.assertEqual(sorted(json.loads((self.target / runtime_sync.BUNDLE_MARK).read_text())["files"]), sorted(BUNDLE))

    def test_second_run_with_nothing_new_changes_nothing(self):
        runtime_sync.publish_bundles(self.root, [("player_one", self.package)])
        self.assertEqual(runtime_sync.publish_bundles(self.root, [("player_one", self.package)]), ([], []))

    def test_changed_file_is_replaced_and_file_the_new_bundle_lacks_goes_away(self):
        runtime_sync.publish_bundles(self.root, [("player_one", self.package)])
        (self.package / "5_rpf_package" / "animator_runtime" / "animator_clips.bin").write_bytes(b"new clips")
        (self.package / "5_rpf_package" / "animator_runtime" / "u2r_morph.bin").unlink()
        (self.package / "5_rpf_package" / "animator_runtime" / "audio" / "hit.wav").unlink()
        changed, _problems = runtime_sync.publish_bundles(self.root, [("player_one", self.package)])
        self.assertEqual(changed, ["player_one"])
        self.assertEqual((self.target / "animator_clips.bin").read_bytes(), b"new clips")
        self.assertFalse((self.target / "u2r_morph.bin").exists())
        self.assertFalse((self.target / "audio" / "hit.wav").exists())

    def test_state_the_runtime_saves_is_the_users_and_survives_new_bundle(self):
        runtime_sync.publish_bundles(self.root, [("player_one", self.package)])
        (self.target / "animator_state.json").write_text('{"toggles": 1}')
        (self.package / "5_rpf_package" / "animator_runtime" / "animator_clips.bin").write_bytes(b"other")
        runtime_sync.publish_bundles(self.root, [("player_one", self.package)])
        self.assertEqual((self.target / "animator_state.json").read_text(), '{"toggles": 1}')

    def test_avatar_without_bundle_is_skipped_and_one_that_fails_does_not_stop_the_others(self):
        other = make_package(self.scratch.name, "player_two", BUNDLE)
        bare = Path(self.scratch.name) / "npcs" / "ig_denise"
        bare.mkdir(parents=True)
        (self.root / "animator_profiles").mkdir()
        (self.root / "animator_profiles" / "player_one").write_text("a file where the folder should be")
        changed, problems = runtime_sync.publish_bundles(self.root, [("player_one", self.package), ("ig_denise", bare), ("player_two", other)])
        self.assertEqual(changed, ["player_two"])
        self.assertEqual([name for name, _error in problems], ["animator_profiles/player_one"])
        self.assertFalse((self.root / "animator_profiles" / "ig_denise").exists())

    def test_avatar_without_bundle_takes_away_the_bundle_of_the_avatar_replaces(self):
        runtime_sync.publish_bundles(self.root, [("player_one", self.package)])
        (self.target / "animator_state.json").write_text('{"toggles": 1}')
        bare = Path(self.scratch.name) / "npcs" / "bare_player_one"
        bare.mkdir(parents=True)
        changed, problems = runtime_sync.publish_bundles(self.root, [("player_one", bare)])
        self.assertEqual((changed, problems), (["player_one"], []))
        self.assertEqual(sorted(path.name for path in self.target.rglob("*") if path.is_file()), ["animator_state.json"])

    def test_journal_left_in_bundle_folder_is_recovered_by_the_next_run_not_refused_for_ever(self):
        runtime_sync.publish_bundles(self.root, [("player_one", self.package)])
        (self.package / "5_rpf_package" / "animator_runtime" / "animator_clips.bin").write_bytes(b"new clips")
        real = Path.unlink

        def held(path, missing_ok=False):
            if path.name == "animator_clips.bin.new" and path.exists():
                raise PermissionError("held")
            return real(path, missing_ok=missing_ok)

        def swap(old, new):
            if str(old).endswith("animator_clips.bin.new"):
                raise PermissionError("held")
            os.replace(old, new)

        with patch.object(Path, "unlink", held):
            changed, problems = runtime_sync.publish_bundles(self.root, [("player_one", self.package)], swap)
        self.assertEqual((changed, len(problems)), ([], 1))
        self.assertTrue((self.target / runtime_sync.JOURNAL_NAME).is_file())
        self.assertEqual(runtime_sync.publish_bundles(self.root, [("player_one", self.package)]), (["player_one"], []))
        self.assertEqual((self.target / "animator_clips.bin").read_bytes(), b"new clips")
        self.assertFalse((self.target / runtime_sync.JOURNAL_NAME).exists())

    def test_journal_of_the_game_folder_still_refuses_name_the_builder_does_not_manage(self):
        journal = {"version": runtime_sync.JOURNAL_VERSION, "phase": "staging",
                   "files": [{"name": "animator_manifest.json", "existed": False, "removal": False, "size": None, "sha256": None}]}
        (self.root / runtime_sync.JOURNAL_NAME).write_text(json.dumps(journal))
        with self.assertRaises(runtime_sync.RuntimeRefused):
            runtime_sync.recover_publication(self.root)

    def test_state_file_that_source_folder_happens_to_hold_is_never_published(self):
        (self.package / "5_rpf_package" / "animator_runtime" / "animator_state.json").write_text("{}")
        runtime_sync.publish_bundles(self.root, [("player_one", self.package)])
        self.assertFalse((self.target / "animator_state.json").exists())
        self.assertNotIn("animator_state.json", json.loads((self.target / runtime_sync.BUNDLE_MARK).read_text())["files"])

    def test_first_publication_that_dies_half_way_leaves_mark_the_next_avatar_can_use(self):
        replace_calls = []

        def dying_replace(old, new):
            replace_calls.append(Path(new).name)
            if Path(new).name == "u2r_morph.bin":  # the second file of the folder: the process "dies" here
                raise OSError("killed")
            os.replace(old, new)

        changed, problems = runtime_sync.publish_bundles(self.root, [("player_one", self.package)], dying_replace)
        self.assertEqual(changed, [])
        self.assertEqual(len(problems), 1)
        self.assertTrue(replace_calls and replace_calls[0] == runtime_sync.BUNDLE_MARK)  # the mark went first
        bare = Path(self.scratch.name) / "npcs" / "bare_player_one"
        bare.mkdir(parents=True)
        runtime_sync.publish_bundles(self.root, [("player_one", bare)])  # a different avatar without bundle takes whatever the dead one left
        self.assertFalse((self.target / "animator_manifest.json").exists())

    def test_publication_goes_through_the_replace_function_given_and_never_through_junction(self):
        seen = []

        def tracked(old, new):
            seen.append(Path(new).name)
            os.replace(old, new)

        runtime_sync.publish_bundles(self.root, [("player_one", self.package)], tracked)
        self.assertIn(runtime_sync.BUNDLE_MARK, seen)
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "hit.wav").write_text("not ours")
        audio = self.target / "audio"
        for child in list(audio.iterdir()):
            child.unlink()
        audio.rmdir()
        if not make_link(audio, elsewhere):
            self.skipTest("a directory link could not be made here")
        (self.package / "5_rpf_package" / "animator_runtime" / "audio" / "hit.wav").write_bytes(b"new sound")
        changed, problems = runtime_sync.publish_bundles(self.root, [("player_one", self.package)])
        self.assertEqual(len(problems), 1)
        self.assertEqual((elsewhere / "hit.wav").read_text(), "not ours")

    def test_journal_naming_the_state_file_is_refused(self):
        self.assertFalse(runtime_sync.is_simple_name("animator_state.json"))

    def test_files_already_in_the_folder_are_not_claimed_by_publication_that_fails(self):
        # audit 66 round 3 (agy 1, Opus 6): the mark written before the swaps must not name a file the user put there; if the swap fails and goes back, the next avatar
        # without bundle must not delete it
        self.target.mkdir(parents=True)
        mine = self.target / "animator_clips.bin"
        mine.write_bytes(b"the user's own file")

        def failing_replace(old, new):
            if Path(new).name == "animator_manifest.json":
                raise OSError("antivirus")
            os.replace(old, new)

        changed, problems = runtime_sync.publish_bundles(self.root, [("player_one", self.package)], failing_replace)
        self.assertEqual((changed, len(problems)), ([], 1))
        claimed = runtime_sync.read_bundle_mark(self.target)
        self.assertNotIn("animator_clips.bin", claimed)  # the file that was already there is not ours
        bare = Path(self.scratch.name) / "npcs" / "bare_player_one"
        bare.mkdir(parents=True)
        runtime_sync.publish_bundles(self.root, [("player_one", bare)])
        self.assertEqual(mine.read_bytes(), b"the user's own file")

    def test_names_are_compared_as_the_file_system_of_the_game_does(self):
        # audit 66 final (Codex 2): Animator_State.json and animator_state.json are ONE file on Windows
        for name in ("Animator_State.json", "ANIMATOR_STATE.JSON", "audio/Animator_State.json", "x.NEW", "hit.wav.", "audio /hit.wav", ".VRC2GTAV-BUNDLE.JSON"):
            self.assertFalse(runtime_sync.safe_bundle_name(name), name)
        self.assertFalse(runtime_sync.is_simple_name("ANIMATOR_STATE.JSON"))
        (self.package / "5_rpf_package" / "animator_runtime" / "Animator_State.json").write_text("{}")
        runtime_sync.publish_bundles(self.root, [("player_one", self.package)])
        self.assertEqual(sorted(path.name.lower() for path in self.target.iterdir() if path.name.lower().startswith("animator_state")), [])
        mark = self.target / runtime_sync.BUNDLE_MARK
        mark.write_text(json.dumps({"files": ["ANIMATOR_STATE.JSON", "animator_manifest.json"]}))
        self.assertEqual(runtime_sync.read_bundle_mark(self.target), ["animator_manifest.json"])

    def test_two_names_that_differ_only_by_case_are_one_file_in_the_bundle(self):
        source = self.package / "5_rpf_package" / "animator_runtime" / "audio"
        (source / "Hit.wav").write_bytes(b"one")
        try:
            (source / "hit.wav").write_bytes(b"two")
        except OSError:
            self.skipTest("this file system does not hold both names")
        if len({path.name for path in source.iterdir()}) < 2:
            self.skipTest("this file system does not tell the two names apart")
        names = [name for name in runtime_sync.bundle_names(self.package / "5_rpf_package" / "animator_runtime") if name.lower() == "audio/hit.wav"]
        self.assertEqual(len(names), 1)

    def test_folder_of_the_ped_that_is_link_to_another_profile_is_refused(self):
        # audit 66 final (Codex 1): the trusted base is the game folder, not wherever the folder of the ped leads
        other_package = make_package(self.scratch.name, "player_two", {"animator_manifest.json": b"another avatar", "u2r_morph.bin": b"other morph"})
        runtime_sync.publish_bundles(self.root, [("player_two", other_package)])
        victim = self.root / "animator_profiles" / "player_two"
        before = {path.name: path.read_bytes() for path in victim.iterdir() if path.is_file()}
        if not make_link(self.root / "animator_profiles" / "player_one", victim):
            self.skipTest("a directory link could not be made here")
        changed, problems = runtime_sync.publish_bundles(self.root, [("player_one", self.package)])
        self.assertEqual((changed, len(problems)), ([], 1))
        warnings = []
        runtime_sync.remove_bundles(self.root, ["player_one"], warn=lambda name, error: warnings.append(name))
        self.assertEqual(warnings, ["animator_profiles/player_one"])
        self.assertEqual({path.name: path.read_bytes() for path in victim.iterdir() if path.is_file()}, before)  # the other avatar is untouched, mark and all

    def test_publication_that_fails_and_is_undone_gives_back_the_mark_that_was_there(self):
        # audit 66 final (Codex 3): a name that was only an intention must not stay claimed, or a file the user puts there later is removed by a restore
        def fail_on_audio(old, new):
            if Path(new).name == "hit.wav":
                raise OSError("antivirus")
            os.replace(old, new)

        changed, problems = runtime_sync.publish_bundles(self.root, [("player_one", self.package)], fail_on_audio)
        self.assertEqual((changed, len(problems)), ([], 1))
        claimed = runtime_sync.read_bundle_mark(self.target)
        self.assertNotIn("audio/hit.wav", claimed)  # not published, so not claimed
        self.assertIn("animator_manifest.json", claimed)  # the folder that did finish stays ours
        (self.target / "audio").mkdir(parents=True, exist_ok=True)
        mine = self.target / "audio" / "hit.wav"
        mine.write_bytes(b"the user's own sound")
        bare = Path(self.scratch.name) / "npcs" / "bare_player_one"
        bare.mkdir(parents=True)
        runtime_sync.publish_bundles(self.root, [("player_one", bare)])
        self.assertEqual(mine.read_bytes(), b"the user's own sound")
        self.assertFalse((self.target / "animator_manifest.json").exists())

    def test_publication_refused_before_any_write_leaves_no_name_claimed(self):
        # audit 66 confirmation (Opus 2): RuntimeRefused is also raised before anything is written (a `.new` nobody's journal claims)
        self.target.mkdir(parents=True)
        (self.target / "animator_manifest.json.new").write_bytes(b"left by somebody")
        changed, problems = runtime_sync.publish_bundles(self.root, [("player_one", self.package)])
        self.assertEqual((changed, len(problems)), ([], 1))
        self.assertEqual(runtime_sync.read_bundle_mark(self.target), [])
        (self.target / "audio").mkdir(parents=True, exist_ok=True)
        mine = self.target / "audio" / "hit.wav"
        mine.write_bytes(b"the user's own sound")
        runtime_sync.remove_bundles(self.root, ["player_one"])
        self.assertEqual(mine.read_bytes(), b"the user's own sound")

    def test_name_that_only_changes_case_is_not_removed_after_publication(self):
        runtime_sync.publish_bundles(self.root, [("player_one", self.package)])
        audio = self.package / "5_rpf_package" / "animator_runtime" / "audio"
        (audio / "hit.wav").rename(audio / "HIT.WAV")
        changed, problems = runtime_sync.publish_bundles(self.root, [("player_one", self.package)])
        self.assertEqual(problems, [])
        self.assertTrue(any(path.name.lower() == "hit.wav" for path in (self.target / "audio").iterdir()))  # the sound is still there under whichever case

    def test_file_removed_by_finished_folder_is_not_claimed_when_the_next_folder_fails(self):
        # audit 66 final confirmation (Codex 1A): the morph of the old bundle goes with the first folder, the audio folder fails, and the user then puts their own file there
        runtime_sync.publish_bundles(self.root, [("player_one", self.package)])
        runtime = self.package / "5_rpf_package" / "animator_runtime"
        (runtime / "u2r_morph.bin").unlink()
        (runtime / "audio" / "hit.wav").write_bytes(b"a new sound")

        def fail_on_audio(old, new):
            if Path(new).name == "hit.wav":
                raise OSError("antivirus")
            os.replace(old, new)

        changed, problems = runtime_sync.publish_bundles(self.root, [("player_one", self.package)], fail_on_audio)
        self.assertEqual(len(problems), 1)
        self.assertFalse((self.target / "u2r_morph.bin").exists())  # the finished folder did remove it
        self.assertNotIn("u2r_morph.bin", runtime_sync.read_bundle_mark(self.target))  # so it is not ours any more
        mine = self.target / "u2r_morph.bin"
        mine.write_bytes(b"the user's own file")
        runtime_sync.remove_bundles(self.root, ["player_one"])
        self.assertEqual(mine.read_bytes(), b"the user's own file")

    def test_reconciliation_that_cannot_compare_file_claims_only_what_is_certain(self):
        # audit 66 final confirmation (Codex 1B): a file held by somebody must not make the reconciliation raise instead of the real error
        runtime_sync.publish_bundles(self.root, [("player_one", self.package)])
        (self.package / "5_rpf_package" / "animator_runtime" / "audio" / "hit.wav").write_bytes(b"changed")
        armed = []
        real = runtime_sync.same_bytes

        def fail_on_audio(old, new):
            if Path(new).name == "hit.wav":
                armed.append(True)
                raise OSError("antivirus")
            os.replace(old, new)

        def held(source, target):
            if armed:
                raise OSError("held by somebody")
            return real(source, target)

        with patch.object(runtime_sync, "same_bytes", held):
            changed, problems = runtime_sync.publish_bundles(self.root, [("player_one", self.package)], fail_on_audio)
        self.assertEqual((changed, len(problems)), ([], 1))
        self.assertIn("animator_manifest.json", runtime_sync.read_bundle_mark(self.target))  # what the old mark had and still exists stays claimed

    def test_temporary_of_the_mark_that_is_link_is_replaced_never_followed(self):
        # audit 66 final confirmation (Codex 3): a link left at the name of a temporary must not make the write truncate another file
        self.target.mkdir(parents=True)
        decoy = self.root / "decoy.txt"
        decoy.write_text("not ours")
        try:
            os.symlink(decoy, self.target / (runtime_sync.BUNDLE_MARK + ".new"))
        except (OSError, NotImplementedError):
            self.skipTest("a symbolic link could not be made here")
        changed, problems = runtime_sync.publish_bundles(self.root, [("player_one", self.package)])
        self.assertEqual(problems, [])
        self.assertEqual(decoy.read_text(), "not ours")
        self.assertIn("animator_manifest.json", runtime_sync.read_bundle_mark(self.target))


class RemoveTest(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.root = Path(self.scratch.name) / "game"
        self.root.mkdir()
        self.package = make_package(self.scratch.name, "player_one", BUNDLE)
        self.target = self.root / "animator_profiles" / "player_one"
        runtime_sync.publish_bundles(self.root, [("player_one", self.package)])

    def tearDown(self):
        self.scratch.cleanup()

    def test_leaving_takes_the_builders_files_and_the_empty_folders_and_nothing_else(self):
        (self.target / "animator_state.json").write_text("{}")
        self.assertEqual(runtime_sync.remove_bundles(self.root, ["player_one", "ig_denise"]), ["player_one"])
        self.assertEqual(sorted(path.name for path in self.target.rglob("*")), ["animator_state.json"])

    def test_restore_that_stops_between_folders_names_only_what_is_still_there(self):
        # audit 66 final (Codex 1 A): the root files go with the first folder, the audio folder fails, and the user puts their own morph file where the removed one was
        def fail_on_audio(old, new):
            if "hit.wav" in str(old) or "hit.wav" in str(new):
                raise OSError("antivirus")
            os.replace(old, new)

        with self.assertRaises(OSError):
            runtime_sync.remove_bundles(self.root, ["player_one"], fail_on_audio)
        self.assertFalse((self.target / "u2r_morph.bin").exists())  # the finished folder did remove it
        self.assertNotIn("u2r_morph.bin", runtime_sync.read_bundle_mark(self.target))
        self.assertIn("audio/hit.wav", runtime_sync.read_bundle_mark(self.target))  # what is still there stays the builder's
        mine = self.target / "u2r_morph.bin"
        mine.write_bytes(b"the user's own file")
        runtime_sync.remove_bundles(self.root, ["player_one"])
        self.assertEqual(mine.read_bytes(), b"the user's own file")

    def test_mark_that_fails_to_write_after_the_swaps_is_taken_away_not_left_with_the_old_names(self):
        # audit 66 final (Codex 1 B): the new bundle has no morph file; the swaps finish and the mark cannot be replaced: the old list would still name the morph file
        runtime = self.package / "5_rpf_package" / "animator_runtime"
        (runtime / "u2r_morph.bin").unlink()

        def fail_on_mark(old, new):
            if Path(new).name == runtime_sync.BUNDLE_MARK:
                raise OSError("antivirus")
            os.replace(old, new)

        changed, problems = runtime_sync.publish_bundles(self.root, [("player_one", self.package)], fail_on_mark)
        self.assertEqual(len(problems), 1)
        self.assertFalse((self.target / "u2r_morph.bin").exists())  # the swap did remove it
        self.assertEqual(runtime_sync.read_bundle_mark(self.target), [])  # nothing is claimed that the user could put there
        mine = self.target / "u2r_morph.bin"
        mine.write_bytes(b"the user's own file")
        runtime_sync.remove_bundles(self.root, ["player_one"])
        self.assertEqual(mine.read_bytes(), b"the user's own file")

    def test_restore_whose_reduced_mark_fails_to_write_takes_the_mark_away(self):
        # audit 66 final (Opus 3, third round): two failures in a row (the audio folder, then the mark) must not leave the old list on disk
        def fail_on_audio_and_mark(old, new):
            if "hit.wav" in str(old) or "hit.wav" in str(new) or Path(new).name == runtime_sync.BUNDLE_MARK:
                raise OSError("antivirus")
            os.replace(old, new)

        with self.assertRaises(OSError):
            runtime_sync.remove_bundles(self.root, ["player_one"], fail_on_audio_and_mark)
        self.assertEqual(runtime_sync.read_bundle_mark(self.target), [])
        mine = self.target / "u2r_morph.bin"
        mine.write_bytes(b"the user's own file")
        runtime_sync.remove_bundles(self.root, ["player_one"])
        self.assertEqual(mine.read_bytes(), b"the user's own file")

    def test_publication_whose_reduced_mark_fails_to_write_takes_the_mark_away(self):
        runtime = self.package / "5_rpf_package" / "animator_runtime"
        (runtime / "u2r_morph.bin").unlink()
        (runtime / "audio" / "hit.wav").write_bytes(b"a new sound")

        marks = []

        def fail_on_audio_and_mark(old, new):  # the early mark goes in (it is written before the swaps); every later write of the mark fails
            if Path(new).name == "hit.wav" or (Path(new).name == runtime_sync.BUNDLE_MARK and marks):
                raise OSError("antivirus")
            if Path(new).name == runtime_sync.BUNDLE_MARK:
                marks.append(True)
            os.replace(old, new)

        changed, problems = runtime_sync.publish_bundles(self.root, [("player_one", self.package)], fail_on_audio_and_mark)
        self.assertEqual(len(problems), 1)
        self.assertFalse((self.target / "u2r_morph.bin").exists())
        self.assertEqual(runtime_sync.read_bundle_mark(self.target), [])

    def test_mark_holds_the_digest_of_every_file_the_mark_names(self):
        digests = runtime_sync.read_bundle_digests(self.target)
        self.assertEqual(sorted(digests), sorted(BUNDLE))
        self.assertEqual(digests["u2r_morph.bin"], runtime_sync.digest(self.target / "u2r_morph.bin"))

    def test_file_the_user_put_in_place_of_the_builders_is_never_removed_even_with_the_old_mark(self):
        # audit 66 final (Codex 3, third round): the mark that could not be updated or deleted still names the file, but the bytes are not the builder's
        mine = self.target / "u2r_morph.bin"
        mine.write_bytes(b"the user's own file")
        runtime_sync.remove_bundles(self.root, ["player_one"])
        self.assertEqual(mine.read_bytes(), b"the user's own file")
        self.assertFalse((self.target / "animator_manifest.json").exists())  # what is still the builder's goes

    def test_publication_leaves_the_file_of_the_user_that_the_old_name_of_the_bundle_now_holds(self):
        runtime = self.package / "5_rpf_package" / "animator_runtime"
        (runtime / "u2r_morph.bin").unlink()
        (self.target / "u2r_morph.bin").write_bytes(b"the user's own file")
        changed, problems = runtime_sync.publish_bundles(self.root, [("player_one", self.package)])
        self.assertEqual(problems, [])
        self.assertEqual((self.target / "u2r_morph.bin").read_bytes(), b"the user's own file")

    def test_mark_that_fails_to_delete_after_the_restore_does_not_expose_the_file_put_later(self):
        real_unlink = Path.unlink

        def keep_the_mark(path, missing_ok=False):
            if path.name == runtime_sync.BUNDLE_MARK:
                raise OSError("antivirus")
            return real_unlink(path, missing_ok=missing_ok)

        with patch.object(Path, "unlink", keep_the_mark):
            with self.assertRaises(OSError):
                runtime_sync.remove_bundles(self.root, ["player_one"])
        self.assertTrue((self.target / runtime_sync.BUNDLE_MARK).is_file())  # the old mark is still on the disk ...
        mine = self.target / "u2r_morph.bin"
        mine.write_bytes(b"the user's own file")
        runtime_sync.remove_bundles(self.root, ["player_one"])
        self.assertEqual(mine.read_bytes(), b"the user's own file")  # ... and it takes nothing that is not the builder's

    def test_second_reading_of_the_mark_cannot_turn_the_protection_off(self):
        # audit 66 final (Codex 1, fourth round): the names and the digests come from ONE reading of the mark
        mine = self.target / "u2r_morph.bin"
        mine.write_bytes(b"the user's own file")
        real = Path.read_text
        reads = []

        def second_reading_fails(path, *args, **kwargs):
            if path.name == runtime_sync.BUNDLE_MARK:
                reads.append(True)
                if len(reads) > 1:
                    raise OSError("locked")
            return real(path, *args, **kwargs)

        with patch.object(Path, "read_text", second_reading_fails):
            removed = runtime_sync.remove_bundles(self.root, ["player_one"])
        self.assertEqual(mine.read_bytes(), b"the user's own file")
        self.assertEqual(removed, ["player_one"])
        self.assertEqual(len(reads), 1)  # the mark was read ONCE
        self.assertFalse((self.target / "animator_manifest.json").exists())  # and what is the builder's still went (agy 1, fourth round: a second reading that fails used to leave all of it and report the restore as done)

    def test_mark_with_digests_keeps_the_name_the_mark_has_no_digest_for(self):
        mark = self.target / runtime_sync.BUNDLE_MARK
        data = json.loads(mark.read_text("utf-8"))
        del data["digests"]["u2r_morph.bin"]
        mark.write_text(json.dumps(data))
        runtime_sync.remove_bundles(self.root, ["player_one"])
        self.assertTrue((self.target / "u2r_morph.bin").is_file())  # not known to be the builder's: kept
        self.assertFalse((self.target / "animator_manifest.json").exists())

    def test_journal_recovery_comes_before_the_judgement_of_who_owns_the_file(self):
        # audit 66 final (Codex 2, fourth round): the user's file was moved to .old by an update that died; the path looked free, the recovery put it back, the removal took it
        user_file = self.target / "audio" / "hit.wav"
        user_file.write_bytes(b"the user's own sound")
        old = user_file.with_name("hit.wav.old")
        user_file.rename(old)
        (user_file.parent / runtime_sync.JOURNAL_NAME).write_text(json.dumps({"version": runtime_sync.JOURNAL_VERSION, "phase": "swapping", "files": [
            {"name": "hit.wav", "existed": True, "removal": False, "size": 3, "sha256": "0" * 64, "old_size": old.stat().st_size, "old_sha256": runtime_sync.digest(old)}]}))
        runtime_sync.remove_bundles(self.root, ["player_one"])
        self.assertEqual(user_file.read_bytes(), b"the user's own sound")

    def test_file_that_fails_to_read_stays_claimed_and_the_restore_runs_again(self):
        # audit 66 final (Opus 1, fourth round)
        real = runtime_sync.digest

        def refuse(path):
            if Path(path).name == "u2r_morph.bin":
                raise PermissionError("exclusive")
            return real(path)

        said = []
        with patch.object(runtime_sync, "digest", refuse):
            removed = runtime_sync.remove_bundles(self.root, ["player_one"], notes=said.append)
        self.assertEqual(removed, [])
        self.assertTrue((self.target / "u2r_morph.bin").is_file())
        self.assertIn("u2r_morph.bin", runtime_sync.read_bundle_mark(self.target))  # still the builder's
        self.assertEqual(len(said), 1)
        self.assertEqual(runtime_sync.remove_bundles(self.root, ["player_one"]), ["player_one"])  # with the file readable again the restore finishes
        self.assertFalse((self.target / "u2r_morph.bin").exists())

    def test_process_that_dies_between_the_swaps_and_the_final_mark_leaves_files_the_restore_still_takes(self):
        # audit 66 final (Opus 2, fourth round): the early mark holds the digest of the NEW bytes too
        runtime = self.package / "5_rpf_package" / "animator_runtime"
        (runtime / "u2r_morph.bin").write_bytes(b"morph two")
        marks = []

        def die_on_the_final_mark(old, new):
            if Path(new).name == runtime_sync.BUNDLE_MARK:
                if marks:
                    raise SystemExit("the window was closed")
                marks.append(True)
            os.replace(old, new)

        with self.assertRaises(SystemExit):
            runtime_sync.publish_bundles(self.root, [("player_one", self.package)], die_on_the_final_mark)
        self.assertEqual((self.target / "u2r_morph.bin").read_bytes(), b"morph two")  # the swap went through
        runtime_sync.remove_bundles(self.root, ["player_one"])
        self.assertFalse((self.target / "u2r_morph.bin").exists())  # and the restore takes it: it has the digest the mark was told to accept

    def test_reduced_mark_keeps_the_pending_digests_of_the_names_that_stay(self):
        # audit 66 final (agy 2, fourth round)
        runtime_sync.write_reduced_mark(self.target, {"u2r_morph.bin": "aa"}, os.replace, {"u2r_morph.bin": "bb", "gone.bin": "cc"})
        state = runtime_sync.read_bundle_state(self.target)
        self.assertEqual(state.names, ["u2r_morph.bin"])
        self.assertEqual(state.accepts("u2r_morph.bin"), {"aa", "bb"})
        self.assertIsNone(state.accepts("gone.bin"))

    def test_avatar_without_animator_that_replaces_the_bundle_says_when_the_file_fails_to_read(self):
        plain = Path(self.scratch.name) / "plain"
        (plain / "5_rpf_package").mkdir(parents=True)  # no bundle at all
        real = runtime_sync.digest

        def refuse(path):
            if Path(path).name == "u2r_morph.bin":
                raise PermissionError("exclusive")
            return real(path)

        said = []
        with patch.object(runtime_sync, "digest", refuse):
            runtime_sync.publish_bundles(self.root, [("player_one", plain)], notes=said.append)
        self.assertEqual(len(said), 1)
        self.assertIn("u2r_morph.bin", said[0])

    def test_with_nothing_of_the_users_the_folder_goes_too(self):
        runtime_sync.remove_bundles(self.root, ["player_one"])
        self.assertFalse(self.target.exists())

    def test_folder_the_builder_never_filled_is_not_touched(self):
        users = self.root / "animator_profiles" / "ig_amandatownley"
        users.mkdir()
        (users / "animator_manifest.json").write_text("the user's own bundle")
        self.assertEqual(runtime_sync.remove_bundles(self.root, ["ig_amandatownley"]), [])
        self.assertTrue((users / "animator_manifest.json").is_file())

    def test_list_with_path_that_climbs_out_of_the_folder_is_ignored(self):
        (self.target / runtime_sync.BUNDLE_MARK).write_text(json.dumps({"files": ["../../../outside.txt", "/abs.txt", "animator_manifest.json"]}))
        outside = self.root / "outside.txt"
        outside.write_text("keep")
        runtime_sync.remove_bundles(self.root, ["player_one"])
        self.assertTrue(outside.is_file())
        self.assertFalse((self.target / "animator_manifest.json").exists())

    def test_list_with_drive_stream_or_list_of_the_wrong_type_removes_nothing_outside(self):
        outside = self.root / "fora.txt"
        outside.write_text("keep")
        mark = self.target / runtime_sync.BUNDLE_MARK
        mark.write_text(json.dumps({"files": ["C:/fora.txt", "C:fora.txt", "a:b", "audio\\hit.wav"]}))  # a drive letter, a drive-relative path, a stream, a backslash: written as on Windows on every machine
        self.assertEqual(runtime_sync.read_bundle_mark(self.target), [])
        mark.write_text(json.dumps({"files": {"animator_manifest.json": 1}}))
        self.assertEqual(runtime_sync.read_bundle_mark(self.target), [])
        runtime_sync.remove_bundles(self.root, ["player_one"])
        self.assertTrue(outside.is_file())

    def test_junction_to_folder_outside_the_ped_folder_is_not_followed(self):
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "hit.wav").write_text("not ours")
        shutil_audio = self.target / "audio"
        for child in list(shutil_audio.iterdir()):
            child.unlink()
        shutil_audio.rmdir()
        if not make_link(shutil_audio, elsewhere):
            self.skipTest("a directory link could not be made here")
        self.assertEqual(runtime_sync.read_bundle_mark(self.target).count("audio/hit.wav"), 0)
        runtime_sync.remove_bundles(self.root, ["player_one"])
        self.assertTrue((elsewhere / "hit.wav").is_file())


class BuilderWiringTest(unittest.TestCase):
    def test_build_delivers_the_bundles_after_the_run_time_files_and_problem_is_only_warning(self):
        source = Path(replace_avatar.__file__).read_text(encoding="utf-8")
        self.assertIn("runtime_sync.publish_bundles(root, entries, replace_with_retry,", source)
        self.assertLess(source.index("prepared.publish(replace_with_retry, lambda fraction"), source.index("runtime_sync.publish_bundles(root, entries"))
        self.assertLess(source.index("runtime_sync.publish_bundles(root, entries"), source.index("report_sync(result)\n    if not confirm_or_tell"))

    def test_restore_takes_the_bundles_of_the_avatars_that_leave(self):
        source = Path(replace_avatar.__file__).read_text(encoding="utf-8")
        self.assertIn("runtime_sync.remove_bundles(root, sorted(set(removed) | leaving), replace_with_retry, warn,", source)


if __name__ == "__main__":
    unittest.main()
