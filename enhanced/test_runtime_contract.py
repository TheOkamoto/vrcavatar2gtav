"""The contract between the builder and the plugins: what the draw filter and the profile file must look like for the plugin to accept them,
how the installed data are read back, and the all-or-nothing publication when something goes wrong (no game, no Blender)."""

import os
import re
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from enhanced import replace_avatar  # noqa: F401  (puts scripts/common_tools on sys.path)
from enhanced import runtime_sync as sync
from enhanced import test_runtime_sync as sync_test

GOOD = "7116\n24\nvtoon-forward\n24 64 1280\n7116 72 7200\n"
HEADER_FILE = Path(__file__).resolve().parent / "vtoon" / "vtoon_bump_gen9.hpp"


def profile_bytes(ids=(1, 2), magic=None, fields=None, slots=None, size_delta=0, blobs=(100, 100, 100, 100), fur=(0, 0), banks=None, own_layout=False):
    """A VToonTrace_profiles.bin as the plugin reads it, with one thing wrong at a time. `own_layout`: the file is consistent with the
    `fields` and `slots` it declares (a profile file of another version of the builder), not with those of the current layout."""
    count = len(ids) if banks is None else banks
    head = struct.pack("<16I", sync.PROFILE_MAGIC if magic is None else magic, count, sync.PROFILE_FIELDS if fields is None else fields,
                       sync.PROFILE_SLOTS if slots is None else slots, *blobs, 1, 1, 1, 1, *fur, 0, 0)
    padded = struct.pack(f"<{len(ids)}I", *ids) + bytes(4 * (-len(ids) % 4))
    block = 12 + (sync.PROFILE_FIELDS if fields is None else fields) * (sync.PROFILE_SLOTS if slots is None else slots) * 4 if own_layout else sync.PROFILE_BLOCK_WORDS
    size = 4 * (sync.PROFILE_HEADER_WORDS + ((count + 3) & ~3) + count * block) + size_delta
    return (head + padded).ljust(max(size, len(head + padded)), b"\0")


class DrawFilterTest(unittest.TestCase):
    def refused(self, text, name="ig_denise"):
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.parse_draw_filter(text, name)
        self.assertEqual(caught.exception.key, "runtime_invalid")
        self.assertIn(name, caught.exception.values["reason"])
        return caught.exception.values["reason"]

    def test_filter_the_builder_writes_is_read_back(self):
        self.assertEqual(sync.parse_draw_filter(GOOD), ([7116, 24], "vtoon-forward", [(24, 64, 1280), (7116, 72, 7200)]))

    def test_what_the_plugin_would_refuse_is_refused_here(self):
        for text, why in (
            ("7116\nvtoon-forward\n7116 72 1\n", "7116 72 1"),  # a whole number of vertices
            ("7116\nvtoon-forward\n7116 70 7000\n", "7116 70 7000"),  # a stride it draws
            ("7116\nvtoon-forward\n0 72 7200\n", "0 72 7200"),  # at least one index
            ("0\nvtoon-forward\n7116 72 7200\n", "index count 0"),  # a zero would end the list of counts early
            ("vtoon-forward\n7116 72 7200\n", "no index counts"),
            ("7116\n", "no trace mode"),
            ("7116\nmystery-mode\n7116 72 7200\n", "mystery-mode"),
            ("7116\nvtoon-forward\n", "no geometry rows"),
            ("7116\nvtoon-forward\n7116 72\n", "no geometry rows"),
            ("7116\nvtoon-forward\n7116 72 text\n", "no geometry rows"),
            ("99999999999\nvtoon-forward\n7116 72 7200\n", "index count"),
            ("", "no index counts"),
        ):
            with self.subTest(text=text):
                self.assertIn(why, self.refused(text))

    def test_every_filter_is_judged_alone_before_the_union(self):
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.merge_draw_filters([GOOD, "7116\nvtoon-forward\n7116 72 1\n"], ["player_zero", "ig_denise"])
        self.assertIn("ig_denise", caught.exception.values["reason"])  # the message names the avatar whose filter it is

    def test_filters_with_different_trace_modes_are_not_mixed(self):
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.merge_draw_filters([GOOD, "7116\nvtoon-lit\n7116 72 7200\n"])
        self.assertIn("different trace modes", caught.exception.values["reason"])

    def test_the_known_modes_are_the_ones_the_plugin_reads(self):
        source = (Path(__file__).resolve().parent / "vtoon" / "vtoon_asi.cpp").read_text("utf-8", errors="replace")
        in_plugin = set(re.findall(r'strcmp\(mode, "([a-z-]+)"\)', source))
        self.assertEqual(in_plugin - set(sync.KNOWN_MODES), set())  # a mode the plugin knows is never refused here

    def test_the_geometry_strides_are_the_ones_the_plugin_draws(self):
        source = (Path(__file__).resolve().parent / "vtoon" / "vtoon_asi.cpp").read_text("utf-8", errors="replace")
        self.assertIn("row.stride != 64 && row.stride != 72", source)
        self.assertEqual(sync.FILTER_STRIDES, (64, 72))

    def test_the_filter_limits_match_the_plugin_header_and_generator(self):
        from enhanced.vtoon import vtoon_geometry as geometry_module

        filter_header = (Path(__file__).resolve().parent / "vtoon" / "vtoon_filter_table.hpp").read_text("utf-8")
        max_counts = int(re.search(r"kMaxCounts = (\d+)u", filter_header).group(1))
        max_geometries = int(re.search(r"kMaxGeometries = (\d+)u", filter_header).group(1))
        self.assertEqual(sync.MAX_COUNTS, max_counts - 1)
        self.assertEqual(sync.MAX_GEOMETRIES, max_geometries)
        self.assertEqual((geometry_module.MAX_COUNTS, geometry_module.MAX_GEOMETRIES), (sync.MAX_COUNTS, sync.MAX_GEOMETRIES))
        asi_source = (Path(__file__).resolve().parent / "vtoon" / "vtoon_asi.cpp").read_text("utf-8", errors="replace")
        self.assertIn("BuildFilterTables();", asi_source)


class ProfileHeaderTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "VToonTrace_profiles.bin"

    def read(self, data):
        self.path.write_bytes(data)
        return sync.read_profile_ids(self.path)

    def test_file_the_plugin_accepts_gives_its_ids(self):
        self.assertEqual(self.read(profile_bytes((3, 9, 31))), {3, 9, 31})

    def test_what_the_plugin_refuses_is_refused_here(self):
        for name, data in (
            ("the magic the first versions of the tests used", profile_bytes(magic=0x464F5250)),
            ("no banks", profile_bytes(ids=(), banks=0)),
            ("too many banks", profile_bytes(ids=tuple(range(1, 18)))),
            ("another number of fields", profile_bytes(fields=28)),
            ("another number of slots", profile_bytes(slots=8)),
            ("a size that is not the one the header describes", profile_bytes(size_delta=4)),
            ("a missing block", profile_bytes(size_delta=-4 * sync.PROFILE_BLOCK_WORDS)),
            ("id zero (it would match every untagged ped)", profile_bytes((0, 2))),
            ("id past the range", profile_bytes((1, 32))),
            ("an id twice", profile_bytes((4, 4))),
            ("an empty data file", profile_bytes(blobs=(100, 0, 100, 100))),
            ("a data file past the limit", profile_bytes(blobs=(100, 100, 100, sync.PROFILE_MAX_BLOB_BYTES + 1))),
            ("a fur crc without fur", profile_bytes(fur=(0, 5))),
            ("a header cut short", b"\0" * 20),
        ):
            with self.subTest(name), self.assertRaises(ValueError):
                self.read(data)

    def test_the_installed_data_that_is_not_profile_file_is_called_unreadable_with_the_reason(self):
        self.path.write_bytes(profile_bytes(magic=0))
        found = sync.installed_runtime(self.path.parent)
        self.assertIn("magic", found["unreadable"])
        self.assertEqual(found["ids"], set())

    def test_the_numbers_of_the_format_are_the_ones_of_the_plugin_and_of_the_generator(self):
        source = HEADER_FILE.read_text("utf-8")
        magic = int(re.search(r"kProfileMagic = (0x[0-9A-Fa-f]+)u", source).group(1), 16)
        fields, slots, header, banks = (int(number) for number in re.search(
            r"kProfileFields = (\d+)u, kProfileSlots = (\d+)u, kProfileHeaderWords = (\d+)u, kProfileMaxBanks = (\d+)u", source).groups())
        self.assertEqual((sync.PROFILE_MAGIC, sync.PROFILE_FIELDS, sync.PROFILE_SLOTS, sync.PROFILE_HEADER_WORDS, sync.MAX_AVATARS),
                         (magic, fields, slots, header, banks))
        self.assertEqual(sync.PROFILE_BLOCK_WORDS, 12 + fields * slots * 4)
        self.assertEqual(sync.PROFILE_MAX_BLOB_BYTES, 512 << 20)

    def test_the_generator_writes_what_this_reads(self):
        try:
            generator = sync.profile_module()
        except ImportError:
            self.skipTest("the profile generator needs Pillow")
        self.assertEqual((generator.PROFILE_MAGIC, len(generator.FIELDS), generator.PROFILE_SLOTS, generator.PROFILE_HEADER_WORDS,
                          generator.MAX_PROFILE_BANKS), (sync.PROFILE_MAGIC, sync.PROFILE_FIELDS, sync.PROFILE_SLOTS,
                                                         sync.PROFILE_HEADER_WORDS, sync.MAX_AVATARS))
        self.assertEqual(generator.profile_block_words(), sync.PROFILE_BLOCK_WORDS)
        blocks = [{"char_id": number, "light0_values": [0.0] * 4, "light1_values": [0.0] * 4, "main_bump": 0.0,
                   "preset_values": {field: [[0.0] * 4 for _slot in range(sync.PROFILE_SLOTS)] for field in generator.FIELDS}}
                  for number in (5, 7)]
        self.assertEqual(self.read(generator.profiles_blob(blocks, [b"a", b"b", b"c", b"d"])), {5, 7})


class CoverageByRegistryTest(unittest.TestCase):
    """The ids of the profile banks and the ids the registry recorded tell which installed avatar is which."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def install(self, ids, models=()):
        (self.root / "VToonTrace_profiles.bin").write_bytes(profile_bytes(tuple(ids)))
        if models:
            (self.root / "GTAVPhysBones.ini").write_text("[General]\ntarget_ped_model = " + ",".join(models) + "\n", "utf-8")

    def refused(self, *args, **kwargs):
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.check_covered(self.root, *args, **kwargs)
        return caught.exception.values["names"]

    def test_chains_that_name_one_avatar_do_not_hide_the_other_banks(self):
        self.install([1, 2], models=("player_zero",))
        self.assertIn("char id 2", self.refused(["player_zero"], {"player_zero": 1}))

    def test_avatar_rebuilt_with_another_id_is_not_taken_for_stranger(self):
        self.install([1])
        self.assertIn("char id 1", self.refused(["player_zero"], {"player_zero": 7}))  # nothing tells whose id 1 was
        sync.check_covered(self.root, ["player_zero"], {"player_zero": 7}, known_ids={"player_zero": 1})  # the registry does

    def test_leaving_one_avatar_does_not_free_another_bank(self):
        self.install([1, 2, 3])
        names = self.refused(["player_zero"], {"player_zero": 1}, dropping={"player_one"}, known_ids={"player_zero": 1, "player_one": 2})
        self.assertIn("char id 3", names)
        sync.check_covered(self.root, ["player_zero", "ig_denise"], {"player_zero": 1, "ig_denise": 3}, dropping={"player_one"},
                           known_ids={"player_zero": 1, "player_one": 2})

    def test_avatar_that_leaves_without_recorded_id_frees_no_bank(self):
        """A bank is only let go when the registry shows whose it is: a count of avatars leaving proves nothing about which bank is theirs."""
        self.install([1, 2])
        self.assertIn("char id 2", self.refused(["player_zero"], {"player_zero": 1}, dropping={"player_one"}))
        sync.check_covered(self.root, ["player_zero"], {"player_zero": 1}, dropping={"player_one"}, known_ids={"player_one": 2})

    def test_the_chains_still_name_the_avatars_when_no_ids_are_known_yet(self):
        self.install([1], models=("player_zero", "ig_denise"))
        self.assertIn("ig_denise", self.refused(["player_zero"]))  # the start of the builder: the ids of the batch are not made yet

    def test_profile_file_that_is_not_one_is_refused_with_its_reason(self):
        (self.root / "VToonTrace_profiles.bin").write_bytes(profile_bytes(magic=0))
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.check_covered(self.root, ["player_zero"], {"player_zero": 1})
        self.assertIn("magic", caught.exception.values["reason"])


class PublishFailureTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source, self.game = self.root / "source", self.root / "game"
        self.source.mkdir()
        self.game.mkdir()
        for name in ("a.bin", "b.bin"):
            (self.source / name).write_bytes(f"NEW {name}".encode())
            (self.game / name).write_bytes(f"OLD {name}".encode())
        self.pairs = [(self.source / name, self.game / name) for name in ("a.bin", "b.bin")]

    def folder(self):
        return sorted(item.name for item in self.game.iterdir())

    def test_copy_that_stops_halfway_leaves_no_partial_file(self):
        def broken(source, target):
            Path(target).write_bytes(b"HALF")
            raise OSError("disk full")

        with patch.object(sync.shutil, "copyfile", broken), self.assertRaises(OSError):
            sync.publish_all(self.pairs)
        self.assertEqual(self.folder(), ["a.bin", "b.bin"])
        self.assertEqual((self.game / "a.bin").read_bytes(), b"OLD a.bin")

    def test_previous_leftover_is_never_overwritten_and_nothing_is_changed(self):
        (self.game / "b.bin.old").write_bytes(b"THE WAY BACK OF AN EARLIER FAILURE")
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.publish_all(self.pairs)
        self.assertEqual(caught.exception.key, "runtime_leftover")
        self.assertIn("b.bin.old", caught.exception.values["names"])
        self.assertEqual((self.game / "b.bin.old").read_bytes(), b"THE WAY BACK OF AN EARLIER FAILURE")
        self.assertEqual((self.game / "a.bin").read_bytes(), b"OLD a.bin")

    def test_file_that_was_not_there_and_cannot_get_removed_again_is_named(self):
        (self.source / "c.bin").write_bytes(b"NEW c.bin")
        pairs = self.pairs + [(self.source / "c.bin", self.game / "c.bin")]

        def replace(source, target):
            if Path(target).name == "b.bin" and Path(source).name.endswith(".new"):
                raise PermissionError("b is open")
            os.replace(source, target)

        real_unlink = Path.unlink

        def unlink(path, missing_ok=False):
            if path.name == "c.bin":
                raise PermissionError("c is open")
            real_unlink(path, missing_ok=missing_ok)

        pairs = [pairs[2], pairs[0], pairs[1]]  # c is swapped in first, b fails after it
        with patch.object(Path, "unlink", unlink), self.assertRaises(sync.RuntimeRefused) as caught:
            sync.publish_all(pairs, replace)
        self.assertEqual(caught.exception.key, "runtime_rollback_failed")
        self.assertIn("c.bin", caught.exception.values["files"])
        self.assertIn("b is open", caught.exception.values["reason"])
        self.assertEqual((self.game / "a.bin").read_bytes(), b"OLD a.bin")  # what could be put back was

    def test_previous_copy_that_cannot_get_deleted_afterwards_is_moved_out_of_the_way(self):
        """The files are installed: that `.old` is not a way back any more, and it must not make the next update refuse."""
        warned = []
        real_unlink = Path.unlink

        def unlink(path, missing_ok=False):
            if path.name == "a.bin.old":
                raise PermissionError("locked")
            real_unlink(path, missing_ok=missing_ok)

        with patch.object(Path, "unlink", unlink):
            changed = sync.publish_all(self.pairs, warn=lambda name, problem: warned.append(name))
        self.assertEqual(changed, ["a.bin", "b.bin"])
        self.assertEqual((self.game / "a.bin").read_bytes(), b"NEW a.bin")  # installed
        self.assertEqual(warned, [])
        self.assertTrue((self.game / ("a.bin" + sync.STALE_SUFFIX)).is_file())
        self.assertFalse((self.game / "a.bin.old").exists())
        (self.source / "a.bin").write_bytes(b"NEWER a.bin")  # the next update goes through and tidies the leftover
        self.assertEqual(sync.publish_all(self.pairs), ["a.bin"])
        self.assertFalse((self.game / ("a.bin" + sync.STALE_SUFFIX)).exists())

    def test_previous_copy_that_cannot_even_get_moved_is_warning_not_failure(self):
        warned = []
        real_unlink = Path.unlink

        def unlink(path, missing_ok=False):
            if path.name == "a.bin.old":
                raise PermissionError("locked")
            real_unlink(path, missing_ok=missing_ok)

        def replace(source, target):
            if str(target).endswith(sync.STALE_SUFFIX):
                raise PermissionError("locked too")
            os.replace(source, target)

        with patch.object(Path, "unlink", unlink):
            changed = sync.publish_all(self.pairs, replace, warn=lambda name, problem: warned.append(name))
        self.assertEqual(changed, ["a.bin", "b.bin"])
        self.assertEqual(warned, ["a.bin.old"])

    def test_removal_goes_with_the_others_and_comes_back_when_later_step_fails(self):
        (self.game / "stale.bin").write_bytes(b"STALE")
        self.assertEqual(sync.publish_all(self.pairs, removals=[self.game / "stale.bin"]), ["a.bin", "b.bin", "stale.bin (removed)"])
        self.assertEqual(self.folder(), ["a.bin", "b.bin"])
        (self.game / "stale.bin").write_bytes(b"STALE")
        (self.game / "a.bin").write_bytes(b"OLD a.bin")
        (self.game / "b.bin").write_bytes(b"OLD b.bin")

        def replace(source, target):
            if Path(source).name == "stale.bin":
                raise PermissionError("the removal fails")
            os.replace(source, target)

        with self.assertRaises(PermissionError):
            sync.publish_all(self.pairs, replace, removals=[self.game / "stale.bin"])
        self.assertEqual((self.game / "a.bin").read_bytes(), b"OLD a.bin")  # the swaps before it were put back
        self.assertEqual((self.game / "stale.bin").read_bytes(), b"STALE")
        self.assertEqual(self.folder(), ["a.bin", "b.bin", "stale.bin"])

    def test_interruption_is_not_hidden_behind_another_error(self):
        def replace(source, target):
            if Path(target).name == "b.bin" and Path(source).name.endswith(".new"):
                raise KeyboardInterrupt()
            os.replace(source, target)

        with self.assertRaises(KeyboardInterrupt):
            sync.publish_all(self.pairs, replace)
        self.assertEqual((self.game / "a.bin").read_bytes(), b"OLD a.bin")
        self.assertEqual(self.folder(), ["a.bin", "b.bin"])


class PrepareTest(unittest.TestCase):
    """`prepare` is where everything that can fail without touching the game folder happens: it must happen before the generator runs."""

    def setUp(self):
        sync_test.small_panels(self)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.game = self.root / "game"
        self.game.mkdir()
        self.plugins = self.root / "plugins"
        self.plugins.mkdir()
        self.package = self.root / "npcs" / "player_zero"
        (self.package / "5_rpf_package").mkdir(parents=True)
        (self.package / "5_rpf_package" / "VToonTrace.txt").write_text(GOOD)
        self.made = []

    def generate(self, entries, scratch):
        self.made.append(scratch)
        return sync_test.fake_generate(entries, scratch)

    def prepare(self, **kwargs):
        return sync.prepare(self.game, [("player_zero", self.package)], self.plugins, generate=self.generate,
                            ids_of=lambda entries: {"player_zero": 1}, **kwargs)

    def test_update_that_left_its_way_back_is_refused_before_the_generator_runs(self):
        (self.game / "VToonTrace_panels.bin.old").write_bytes(b"THE WAY BACK")
        with self.assertRaises(sync.RuntimeRefused) as caught:
            self.prepare()
        self.assertEqual(caught.exception.key, "runtime_leftover")
        self.assertEqual(self.made, [])

    def test_plugin_that_is_not_the_expected_one_is_refused_before_the_generator_runs(self):
        (self.plugins / sync.PLUGIN_MANIFEST).write_text("[]")
        with self.assertRaises(sync.RuntimeRefused):
            self.prepare()
        self.assertEqual(self.made, [])

    def test_nothing_is_written_to_the_game_folder_until_publish(self):
        with self.prepare(scratch_parent=self.root / "work") as prepared:  # the builder names its work folder
            self.assertEqual([item.name for item in self.game.iterdir()], [])
            prepared.publish()
            self.assertIn("VToonTrace_profiles.bin", [item.name for item in self.game.iterdir()])

    def test_the_scratch_folder_goes_away_with_the_prepared_files(self):
        with self.prepare(scratch_parent=self.root / "work") as prepared:
            scratch = prepared.scratch.name
            self.assertTrue(Path(scratch).is_dir())
        self.assertFalse(Path(scratch).exists())


class InstalledFilesTest(unittest.TestCase):
    """What the builder keeps of the files it did not make, and what it takes out when an avatar leaves."""

    def test_keys_the_plugin_reads_with_spaces_before_them_are_replaced_too(self):
        general = "header\n[General]\n  target_ped_model = old\n\tchain_count=9\n"
        merged = sync.join_physbones("", general, ["player_zero"], {kind: [] for kind in (*sync.KINDS, sync.OTHER)})
        self.assertEqual(merged.count("target_ped_model"), 1)
        self.assertIn("target_ped_model = player_zero", merged)
        self.assertNotIn("= old", merged)
        self.assertEqual(merged.count("chain_count"), 1)
        self.assertIn("chain_count = 0", merged)

    def test_the_list_of_peds_is_added_when_the_file_had_none(self):
        merged = sync.join_physbones("", "[General]\nenabled = 1\n", ["player_zero", "ig_denise"], {kind: [] for kind in (*sync.KINDS, sync.OTHER)})
        self.assertIn("target_ped_model = player_zero,ig_denise", merged)

    def test_list_with_spaces_is_read_whole(self):
        text = "[General]\ntarget_ped_model = player_zero, player_one ,player_two\n"
        self.assertEqual(sync.split_names(sync.key_value(text, "target_ped_model")), ["player_zero", "player_one", "player_two"])
        merged = sync.merge_physbones([text + "[Chain_0]\nmodel = player_zero\n"])
        self.assertIn("target_ped_model = player_zero,player_one,player_two", merged)

    def test_restore_takes_the_peds_out_of_indented_or_spaced_list(self):
        text = "[General]\n   target_ped_model = player_zero, player_one\n[Chain_0]\nmodel = player_zero\n[Chain_1]\nmodel = player_one\n"
        stripped = sync.strip_physbones(text, {"player_zero"})
        self.assertIn("target_ped_model = player_one", stripped)
        self.assertNotIn("player_zero", stripped)

    def test_sections_of_the_user_survive_merge_and_restore(self):
        installed = "[General]\ntarget_ped_model = player_zero\n[Chain_0]\nmodel = player_zero\n[MyOwnSection]\nvalue = 42\n"
        merged = sync.merge_physbones(["[General]\ntarget_ped_model = player_one\n[Chain_0]\nmodel = player_one\n"], installed)
        self.assertIn("[MyOwnSection]\nvalue = 42", merged)
        self.assertIn("[MyOwnSection]\nvalue = 42", sync.strip_physbones(installed, {"player_zero"}))

    def test_file_that_does_not_name_the_restored_peds_is_left_as_item_is(self):
        text = "[General]\ntarget_ped_model = player_one\n[Chain_5]\nmodel = player_one\n"  # not renumbered: nothing to remove
        self.assertEqual(sync.strip_physbones(text, {"player_zero"}), text)
        view = "; a view file with only a comment\n"
        self.assertEqual(sync.strip_view(view, {"player_zero"}), view)  # not taken for an empty file and deleted
        self.assertIsNone(sync.strip_view("[player_zero]\nx = 1\n", {"player_zero"}))

    def test_the_files_the_user_saved_in_the_system_code_page_are_read(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "GTAVPhysBones.ini"
            path.write_bytes("; caf\xe9\n[General]\ntarget_ped_model = player_zero\n".encode("latin-1"))
            self.assertIn("caf\xe9", sync.read_text_tolerant(path))
            self.assertEqual(sync.installed_runtime(folder)["models"], {"player_zero"})


class SyncOutputTest(unittest.TestCase):
    """What a sync leaves in the game folder when avatars stop having chains or a point of view, and where it works."""

    def setUp(self):
        sync_test.small_panels(self)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.game = self.root / "game"
        self.plugins = self.root / "plugins"
        self.plugins.mkdir()
        self.entries = []

    def package(self, ped, chains=None, view=None):
        folder = self.root / "npcs" / ped
        (folder / "5_rpf_package").mkdir(parents=True)
        (folder / "5_rpf_package" / "VToonTrace.txt").write_text(GOOD)
        if chains:
            (folder / "5_rpf_package" / "GTAVPhysBones.ini").write_text(chains)
        if view:
            (folder / "5_rpf_package" / "GTAVView.ini").write_text(view)
        self.entries.append((ped, folder))

    def run_sync(self, **kwargs):
        from enhanced import test_runtime_sync as shared

        def generate(entries, scratch):
            self.scratch = Path(scratch)
            return shared.fake_generate(entries, scratch)

        return sync.sync_runtime(self.game, self.entries, self.plugins, generate=generate,
                                 ids_of=lambda entries: {ped: index + 1 for index, (ped, _folder) in enumerate(entries)}, **kwargs)

    def test_the_view_of_avatar_that_left_does_not_stay_for_the_ones_without_one(self):
        self.package("player_zero", view="[player_zero]\nx = 1\n")
        self.package("player_one")
        self.run_sync()
        self.assertIn("[player_zero]", (self.game / "GTAVView.ini").read_text("utf-8"))
        self.entries.pop(0)  # player_zero was restored; player_one has no point of view
        self.run_sync(dropping={"player_zero"}, known_ids={"player_zero": 1, "player_one": 2})
        self.assertFalse((self.game / "GTAVView.ini").exists())

    def test_the_chains_of_avatar_that_left_do_not_stay_either_and_the_options_of_the_user_do(self):
        self.package("player_zero", chains="[General]\nenabled = 1\ntarget_ped_model = player_zero\n[Chain_0]\nmodel = player_zero\n")
        self.package("player_one")
        self.run_sync()
        installed = self.game / "GTAVPhysBones.ini"
        installed.write_text(installed.read_text("utf-8").replace("enabled = 1", "enabled = 0"), "utf-8")
        self.entries.pop(0)
        self.run_sync(dropping={"player_zero"}, known_ids={"player_zero": 1, "player_one": 2})
        text = installed.read_text("utf-8")
        self.assertNotIn("model = player_zero", text)
        self.assertIn("enabled = 0", text)  # what the user tuned is kept
        self.assertIn("chain_count = 0", text)

    def test_the_data_files_are_made_where_the_caller_says_and_not_in_the_game_folder(self):
        self.package("player_zero")
        work = self.root / "work"
        self.run_sync(scratch_parent=work)
        self.assertTrue(self.scratch.is_relative_to(work))
        self.assertEqual([item.name for item in work.iterdir()], [])  # and it is cleaned up
        self.assertEqual([item.name for item in self.game.iterdir() if item.name.startswith(".runtime_")], [])

    def test_plugin_that_is_not_the_one_the_manifest_describes_stops_the_sync_before_anything_is_made(self):
        import json
        (self.plugins / "VToonTrace.asi").write_bytes(b"A PLUGIN")
        (self.plugins / sync.PLUGIN_MANIFEST).write_text(json.dumps({
            "format": {"magic": sync.PROFILE_MAGIC, "fields": sync.PROFILE_FIELDS, "slots": sync.PROFILE_SLOTS, "max_banks": sync.MAX_AVATARS},
            "files": {"VToonTrace.asi": {"sha256": "0" * 64}}}))
        self.package("player_zero")
        made = []
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.sync_runtime(self.game, self.entries, self.plugins, generate=lambda *args: made.append(1),
                              ids_of=lambda entries: {"player_zero": 1})
        self.assertEqual(caught.exception.key, "runtime_plugin_invalid")
        self.assertEqual(made, [])


class PluginManifestTest(unittest.TestCase):
    FOLDER = Path(__file__).resolve().parent / "runtime"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.plugins = Path(folder.name)
        for name in sync.PLUGINS:
            (self.plugins / name).write_bytes(name.encode() + b" compiled")

    def write(self, **changes):
        import json
        manifest = {"format": {"magic": sync.PROFILE_MAGIC, "fields": sync.PROFILE_FIELDS, "slots": sync.PROFILE_SLOTS, "max_banks": sync.MAX_AVATARS},
                    "files": {name: {"sha256": sync.digest(self.plugins / name)} for name in sync.PLUGINS}}
        manifest.update(changes)
        (self.plugins / sync.PLUGIN_MANIFEST).write_text(json.dumps(manifest))

    def refused(self):
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.check_plugins(self.plugins)
        self.assertEqual(caught.exception.key, "runtime_plugin_invalid")
        return caught.exception.values["reason"]

    def test_plugins_that_match_their_manifest_pass_and_folder_without_one_is_not_checked(self):
        sync.check_plugins(self.plugins)  # no manifest
        self.write()
        sync.check_plugins(self.plugins)

    def test_plugin_that_was_changed_or_replaced_is_refused(self):
        self.write()
        (self.plugins / "VToonTrace.asi").write_bytes(b"another build")
        self.assertIn("plugins.json", self.refused())

    def test_plugin_built_for_another_data_format_is_refused(self):
        self.write(format={"magic": sync.PROFILE_MAGIC, "fields": sync.PROFILE_FIELDS - 1, "slots": sync.PROFILE_SLOTS, "max_banks": sync.MAX_AVATARS})
        self.assertIn("data format", self.refused())

    def test_manifest_that_is_not_one_is_refused(self):
        (self.plugins / sync.PLUGIN_MANIFEST).write_text("[]")
        self.refused()
        (self.plugins / sync.PLUGIN_MANIFEST).write_text("not json")
        self.refused()

    def test_the_manifest_committed_with_the_plugins_describes_them(self):
        """What is committed in enhanced/runtime is what plugin_manifest wrote for those very files."""
        import json
        manifest = json.loads((self.FOLDER / sync.PLUGIN_MANIFEST).read_text("utf-8"))
        self.assertEqual(manifest["format"], {"magic": sync.PROFILE_MAGIC, "fields": sync.PROFILE_FIELDS, "slots": sync.PROFILE_SLOTS,
                                              "max_banks": sync.MAX_AVATARS})
        for name in sync.PLUGINS:
            self.assertEqual(manifest["files"][name]["sha256"], sync.digest(self.FOLDER / name), name)
        sync.check_plugins(self.FOLDER)


if __name__ == "__main__":
    unittest.main()
