"""The Animator bundle of each avatar is delivered by the builder to animator_profiles/<ped>/ and leaves with the avatar."""

from pathlib import Path
import json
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


class BuilderWiringTest(unittest.TestCase):
    def test_build_delivers_the_bundles_after_the_run_time_files_and_problem_is_only_warning(self):
        source = Path(replace_avatar.__file__).read_text(encoding="utf-8")
        self.assertIn("runtime_sync.publish_bundles(root, entries, replace_with_retry,", source)
        self.assertLess(source.index("prepared.publish(replace_with_retry, lambda fraction"), source.index("runtime_sync.publish_bundles(root, entries"))
        self.assertLess(source.index("runtime_sync.publish_bundles(root, entries"), source.index("report_sync(result)\n    if not confirm_or_tell"))

    def test_restore_takes_the_bundles_of_the_avatars_that_leave(self):
        source = Path(replace_avatar.__file__).read_text(encoding="utf-8")
        self.assertIn("runtime_sync.remove_bundles(root, sorted(set(removed) | leaving), replace_with_retry, warn)", source)


if __name__ == "__main__":
    unittest.main()
