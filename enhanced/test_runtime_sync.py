"""Run-time files of the Enhanced mod: data files, draw filter, chains, ini defaults and plugins (no game, no Blender)."""

import contextlib
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from enhanced import replace_avatar as replacement
from enhanced import runtime_sync as sync


PHYSBONES_ONE = """; header
[General]
enabled = 1
target_ped_model = player_zero
chain_count = 2
blink_count = 1
mouth_count = 0
constraint_count = 0

[Chain_0]
bone = Hair_A

[Chain_1]
bone = Hair_B

[Blink_0]
shape = eye
"""
PHYSBONES_TWO = """; header
[General]
enabled = 1
target_ped_model = ig_amandatownley
chain_count = 1
blink_count = 0
mouth_count = 1
constraint_count = 1

[Chain_0]
bone = Tail

[Mouth_0]
shape = jaw

[Constraint_0]
kind = look
"""


def fake_generate(entries, scratch, with_fur=False):
    names = [*sync.DATA_FILES, *([sync.FUR_FILE[0]] if with_fur else [])]
    for name in names:
        (Path(scratch) / name).write_bytes(f"DATA {name} {[ped for ped, _folder in entries]}".encode())
    return {**{target: Path(scratch) / source for source, target in sync.DATA_FILES.items()},
            **({sync.FUR_FILE[1]: Path(scratch) / sync.FUR_FILE[0]} if with_fur else {})}


class MergeTest(unittest.TestCase):
    def test_draw_filters_join_counts_mode_and_geometries(self):
        first = "7116\n46122\nvtoon-forward\n7116 72 117792\n57999 72 838800\n"
        second = "7116\n24\nvtoon-forward\n24 64 1280\n57999 72 838800\n"
        merged = sync.merge_draw_filters([first, second]).splitlines()
        self.assertEqual(merged, ["24", "7116", "46122", "vtoon-forward", "24 64 1280", "57999 72 838800", "7116 72 117792"])

    def test_physbones_join_renumbers_and_lists_the_peds(self):
        merged = sync.merge_physbones([PHYSBONES_ONE, PHYSBONES_TWO])
        self.assertIn("target_ped_model = player_zero,ig_amandatownley", merged)
        self.assertIn("chain_count = 3", merged)
        self.assertIn("blink_count = 1", merged)
        self.assertIn("mouth_count = 1", merged)
        self.assertIn("constraint_count = 1", merged)
        self.assertEqual([line for line in merged.splitlines() if line.startswith("[")],
                         ["[General]", "[Chain_0]", "[Chain_1]", "[Chain_2]", "[Blink_0]", "[Mouth_0]", "[Constraint_0]"])
        self.assertTrue(merged.startswith("; header"))

    def test_physbones_without_general_section_raises_error(self):
        with self.assertRaises(ValueError):
            sync.merge_physbones(["[Chain_0]\nbone = x\n"])

    def test_ini_defaults_add_only_the_missing_keys(self):
        defaults = "[Global]\nfur = 1\noutline_px = 1.5\nflat_light = 1\n"
        merged = sync.merge_ini_defaults("[Global]\nfur = 0\noutline_px = 3.0\n", defaults)
        self.assertIn("fur = 0", merged)
        self.assertIn("outline_px = 3.0", merged)
        self.assertEqual(merged.count("flat_light"), 1)
        self.assertEqual(sync.merge_ini_defaults(merged, defaults), merged)

    def test_ini_without_global_section_gets_one(self):
        merged = sync.merge_ini_defaults("; nothing here\n", "[Global]\nfur = 1\n")
        self.assertIn("[Global]\nfur = 1", merged)

    def test_missing_ini_becomes_the_defaults(self):
        self.assertEqual(sync.merge_ini_defaults(None, "[Global]\nfur = 1\n"), "[Global]\nfur = 1\n")

    def test_shipped_defaults_are_read_by_the_plugin(self):
        keys = [line.split("=")[0].strip() for line in sync.DEFAULTS_INI.read_text("utf-8").splitlines()
                if "=" in line and not line.startswith(";")]
        self.assertIn("fur", keys)
        self.assertEqual(len(keys), len(set(keys)))


class SyncTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.game = self.root / "game"
        self.plugins = self.root / "plugins"
        self.plugins.mkdir()
        (self.plugins / "VToonTrace.asi").write_bytes(b"ASI ONE")
        (self.plugins / "GTAVPhysBones.asi").write_bytes(b"ASI TWO")
        self.entries = []
        for ped, text in (("player_zero", PHYSBONES_ONE), ("ig_amandatownley", PHYSBONES_TWO)):
            folder = self.root / "npcs" / ped
            (folder / "5_rpf_package").mkdir(parents=True)
            (folder / "5_rpf_package" / "VToonTrace.txt").write_text("7116\nvtoon-forward\n7116 72 1\n", "ascii")
            (folder / "5_rpf_package" / "GTAVPhysBones.ini").write_text(text, "utf-8")
            self.entries.append((ped, folder))

    def run_sync(self, generate=fake_generate):
        return sync.sync_runtime(self.game, self.entries, self.plugins, generate=generate)

    def test_everything_gets_published_and_second_run_changes_nothing(self):
        first = self.run_sync()
        for name in (*sync.DATA_FILES.values(), "VToonTrace.txt", "GTAVPhysBones.ini", "VToonTrace.ini", "VToonTrace.asi", "GTAVPhysBones.asi"):
            self.assertTrue((self.game / name).is_file(), name)
            self.assertIn(name, first["changed"])
        self.assertEqual((self.game / "VToonTrace.asi").read_bytes(), b"ASI ONE")
        self.assertEqual(self.run_sync(), {"changed": [], "missing_plugins": []})
        self.assertEqual([item.name for item in self.game.iterdir() if item.name.startswith(".")], [])  # no scratch folder left

    def test_user_values_inside_the_ini_survive(self):
        self.game.mkdir()
        (self.game / "VToonTrace.ini").write_text("[Global]\nfur = 0\nouline_px = 9\n", "ascii")
        self.run_sync()
        text = (self.game / "VToonTrace.ini").read_text("ascii")
        self.assertIn("fur = 0", text)
        self.assertIn("ouline_px = 9", text)
        self.assertIn("outline_px = 1.5", text)  # a key the user did not have comes from the defaults

    def test_ini_with_every_key_stays_untouched(self):
        self.game.mkdir()
        every_key = sync.DEFAULTS_INI.read_text("utf-8").replace("fur = 1", "fur = 0").replace("\n", "\r\n")
        (self.game / "VToonTrace.ini").write_bytes(every_key.encode("ascii"))
        self.run_sync()
        self.assertEqual((self.game / "VToonTrace.ini").read_bytes(), every_key.encode("ascii"))

    def test_stale_fur_file_gets_removed_without_fur_avatar(self):
        self.game.mkdir()
        (self.game / "VToonTrace_fur.bin").write_bytes(b"OLD FUR")
        result = self.run_sync()
        self.assertFalse((self.game / "VToonTrace_fur.bin").exists())
        self.assertIn("VToonTrace_fur.bin (removed)", result["changed"])

    def test_fur_file_gets_published_when_avatar_has_fur(self):
        self.run_sync(generate=lambda entries, scratch: fake_generate(entries, scratch, with_fur=True))
        self.assertTrue((self.game / "VToonTrace_fur.bin").is_file())

    def test_failed_generation_leaves_the_game_folder_untouched(self):
        self.game.mkdir()
        (self.game / "VToonTrace_panels.bin").write_bytes(b"OLD PANELS")

        def broken(_entries, _scratch):
            raise RuntimeError("generator failed")

        with self.assertRaises(RuntimeError):
            self.run_sync(generate=broken)
        self.assertEqual((self.game / "VToonTrace_panels.bin").read_bytes(), b"OLD PANELS")
        self.assertEqual(sorted(item.name for item in self.game.iterdir()), ["VToonTrace_panels.bin"])

    def test_missing_plugin_gets_reported_only_without_installed_copy(self):
        (self.plugins / "GTAVPhysBones.asi").unlink()
        self.assertEqual(self.run_sync()["missing_plugins"], ["GTAVPhysBones.asi"])
        (self.game / "GTAVPhysBones.asi").write_bytes(b"INSTALLED")
        self.assertEqual(self.run_sync()["missing_plugins"], [])
        self.assertEqual((self.game / "GTAVPhysBones.asi").read_bytes(), b"INSTALLED")

    def test_runtime_files_lists_only_what_exists(self):
        self.assertEqual(sync.runtime_files(self.game), [])
        self.run_sync()
        names = {item.name for item in sync.runtime_files(self.game)}
        self.assertIn("VToonTrace_panels.bin", names)
        self.assertIn("GTAVPhysBones.ini", names)
        self.assertNotIn("VToonTrace.asi", names)  # a copy of a compiled file: not backed up


class GeneratorWiringTest(unittest.TestCase):
    def test_every_avatar_goes_through_one_generator_run_sorted(self):
        with tempfile.TemporaryDirectory() as folder:
            commands = []

            def fake_run(command, check):
                commands.append(command)
                fake_generate([], Path(command[5]).parent)

            entries = [("player_zero", Path("a")), ("player_one", Path("b")), ("ig_denise", Path("c"))]
            with patch.object(sync.subprocess, "run", fake_run):
                produced = sync.generate_data(entries, Path(folder), python="python")
        command = commands[0]
        self.assertEqual(command[command.index("--ped-name") + 1], "player_zero")
        self.assertEqual([item for item in command if "::" in item], [f"{Path('b')}::player_one", f"{Path('c')}::ig_denise"])
        self.assertEqual(sorted(produced), sorted(sync.DATA_FILES.values()))

    def test_avatar_count_gets_checked_before_anything_runs(self):
        for count in (0, sync.MAX_AVATARS + 1):
            with self.assertRaises(ValueError):
                sync.generate_data([("ped", Path("x"))] * count, Path("scratch"))

    def test_missing_generator_output_raises_error(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(sync.subprocess, "run", lambda command, check: None):
                with self.assertRaises(FileNotFoundError):
                    sync.generate_data([("player_zero", Path("a"))], Path(folder))


class BuilderHookTest(unittest.TestCase):
    """What replace_avatar hands to the sync: every installed avatar with its package, the game folder as the root."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.npcs = self.root / "enhanced_build" / "npcs"
        self.mods = self.root / "game" / "mods"
        self.mods.mkdir(parents=True)
        self.patches = contextlib.ExitStack()
        self.addCleanup(self.patches.close)
        self.patches.enter_context(patch.multiple(replacement, MODS=self.mods, ENHANCED=self.root / "game"))

    def make_avatar(self, ped):
        folder = self.npcs / ped
        (folder / "3_textures_gtav").mkdir(parents=True)
        (folder / "3_textures_gtav" / "atlas_manifest.json").write_text("{}")
        (folder / "5_rpf_package").mkdir()

    def packages(self, *peds):
        return {ped: (self.npcs / ped / "5_rpf_package", Path("atlas.ytd")) for ped in peds}

    def test_every_tracked_avatar_gets_handed_over_protagonists_first(self):
        for ped in ("ig_denise", "player_two", "player_zero"):
            self.make_avatar(ped)
        replacement.remember(["ig_denise", "player_two", "player_zero"])
        with patch.object(sync, "sync_runtime", return_value={"changed": ["x"], "missing_plugins": []}) as full, \
                contextlib.redirect_stdout(StringIO()):
            replacement.sync_runtime_files(self.packages("player_zero"))
        root, entries, _plugins = full.call_args.args
        self.assertEqual(root, self.root / "game")
        self.assertEqual([ped for ped, _folder in entries], ["player_zero", "player_two", "ig_denise"])

    def test_avatar_without_package_keeps_the_data_files_untouched(self):
        self.make_avatar("player_zero")
        replacement.remember(["player_zero", "ig_amandatownley"])
        output = StringIO()
        with patch.object(sync, "sync_runtime") as full, \
                patch.object(sync, "sync_plugins", return_value={"changed": [], "missing_plugins": []}) as plugins, \
                contextlib.redirect_stdout(output):
            replacement.sync_runtime_files(self.packages("player_zero"))
        full.assert_not_called()
        plugins.assert_called_once()
        self.assertIn("ig_amandatownley", output.getvalue())

    def test_gen8_conversion_has_zero_packages_and_syncs_nothing(self):
        with patch.object(sync, "sync_runtime") as full, patch.object(sync, "sync_plugins") as plugins:
            replacement.sync_runtime_files(None)
        full.assert_not_called()
        plugins.assert_not_called()


if __name__ == "__main__":
    unittest.main()
