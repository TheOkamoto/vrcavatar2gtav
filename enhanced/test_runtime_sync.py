"""Run-time files of the Enhanced mod: merges, validation, the all-or-nothing publication and the plugins (no game, no Blender)."""

import os
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from enhanced import replace_avatar  # noqa: F401  (puts scripts/common_tools on sys.path)
from enhanced import runtime_sync as sync


PHYSBONES_ONE = """; header
[General]
enabled = 1
target_ped_model = player_zero
collisions = 1
velocity_scale = 1.0
chain_count = 2
blink_count = 1
mouth_count = 0
constraint_count = 0

[Chain_0]
model = player_zero
bone = Hair_A

[Chain_1]
model = player_zero
bone = Hair_B

[Blink_0]
model = player_zero
shape = eye
"""
PHYSBONES_TWO = """; header
[General]
enabled = 1
target_ped_model = ig_amandatownley
collisions = 1
chain_count = 1
blink_count = 0
mouth_count = 1
constraint_count = 1

[Chain_0]
model = ig_amandatownley
bone = Tail

[Mouth_0]
model = ig_amandatownley
shape = jaw

[Constraint_0]
model = ig_amandatownley
kind = look
"""
FILTER_TEXT = "7116\nvtoon-forward\n7116 72 7200\n"


def ids_of(entries):
    return {ped: index + 1 for index, (ped, _folder) in enumerate(entries)}


PANEL = 64  # the size of one avatar's panels in these tests: the real one is 22 MB (`sync.PANEL_BANK_BYTES`), set to this while they run


def small_panels(case):
    """Makes the test case judge generated data as if one bank of panels were `PANEL` bytes."""
    case.enterContext(patch.object(sync, "PANEL_BANK_BYTES", PANEL))


def valid_fur(banks, tag=b""):
    """A fur file the plugin's `ValidateFur` takes: the header for `banks` avatars, the first of them with five slices (zeros, `tag` at the end)."""
    slice_bytes = 512 * 512 * 4
    data = bytearray(512 + 5 * slice_bytes)
    struct.pack_into("<3I", data, 0, sync.FUR_MAGIC, banks, 512)
    struct.pack_into("<4I", data, 64, 512, 5, 7, 0)
    if tag:
        data[-len(tag):] = tag
    return bytes(data)


def make_blobs(banks, fur=0, tag=b""):
    """The four data files (and, when `fur`, a valid fur file) of `banks` avatars as {name in the scratch folder: bytes}."""
    blobs = {"vtoon_panels.bin": (b"panels " + tag).ljust(PANEL * banks, b"."), "vtoon_normal.bin": (b"normal " + tag).ljust(100, b"."),
             "vtoon_bump2nd.bin": (b"bump2nd " + tag).ljust(100, b"."), "vtoon_emission.bin": (b"emission " + tag).ljust(100, b".")}
    if fur:
        blobs["vtoon_fur.bin"] = valid_fur(banks, tag)
    return blobs


def fake_generate(entries, scratch, with_fur=False):
    """What the profile generator leaves: the four data files, the profile file that describes them (sizes and CRC-32 included) and the fur file."""
    ids = list(ids_of(entries).values())
    blobs = make_blobs(len(ids), 100 if with_fur else 0, str([ped for ped, _folder in entries]).encode())
    for name, data in blobs.items():
        (Path(scratch) / name).write_bytes(data)
    write_profiles(Path(scratch) / "vtoon_profiles.bin", ids, blobs=blobs)  # the real header: the next run reads it back
    return {**{target: Path(scratch) / source for source, target in sync.DATA_FILES.items()},
            **({sync.FUR_FILE[1]: Path(scratch) / sync.FUR_FILE[0]} if with_fur else {})}


def write_profiles(path, ids, fur=None, blobs=None):
    """A profile file of the real layout (what `ParseProfiles` of the plugin accepts): the 16 header words (magic, banks, fields, slots, the
    sizes and CRC-32 of the four data files, the fur size and CRC-32), the character ids padded to four, one block of zeros per bank.
    `blobs` are the data files it describes (default: those `make_blobs` makes); `fur` overrides the size of the fur file it says."""
    blobs = blobs if blobs is not None else make_blobs(len(ids))
    parts = [blobs[name] for name in ("vtoon_panels.bin", "vtoon_normal.bin", "vtoon_bump2nd.bin", "vtoon_emission.bin")]
    furry = blobs.get("vtoon_fur.bin", b"")
    fur_size = len(furry) if fur is None else fur
    header = struct.pack("<16I", sync.PROFILE_MAGIC, len(ids), sync.PROFILE_FIELDS, sync.PROFILE_SLOTS, *(len(part) for part in parts),
                         *(zlib.crc32(part) & 0xFFFFFFFF for part in parts), fur_size, (zlib.crc32(furry) & 0xFFFFFFFF) if fur_size else 0, 0, 0)
    body = struct.pack(f"<{len(ids)}I", *ids) + bytes(4 * (-len(ids) % 4)) + bytes(4 * sync.PROFILE_BLOCK_WORDS * len(ids))
    Path(path).write_bytes(header + body)


class MergeTest(unittest.TestCase):
    def test_draw_filters_join_counts_mode_and_geometries(self):
        first = "7116\n57999\nvtoon-forward\n7116 72 117792\n57999 72 838800\n"
        second = "7116\n24\nvtoon-forward\n24 64 1280\n7116 72 117792\n"
        merged = sync.merge_draw_filters([first, second]).splitlines()
        self.assertEqual(merged, ["24", "7116", "57999", "vtoon-forward", "24 64 1280", "57999 72 838800", "7116 72 117792"])

    def test_draw_filter_without_mode_is_refused(self):
        with self.assertRaises(sync.RuntimeRefused):
            sync.merge_draw_filters(["7116\n7116 72 1\n"])

    def test_draw_filters_over_the_plugin_limits_are_refused(self):
        many_counts = "\n".join(str(number) for number in range(1, sync.MAX_COUNTS + 2)) + "\nvtoon-forward\n5 72 7200\n"
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.merge_draw_filters([many_counts])
        self.assertEqual(caught.exception.key, "runtime_invalid")
        many_geometries = "5\nvtoon-forward\n" + "\n".join(f"5 72 {72 * (size + 1)}" for size in range(sync.MAX_GEOMETRIES + 1)) + "\n"
        with self.assertRaises(sync.RuntimeRefused):
            sync.merge_draw_filters([many_geometries])
        at_the_limit = "\n".join(str(number) for number in range(1, sync.MAX_COUNTS + 1)) + "\nvtoon-forward\n5 72 7200\n"
        self.assertIn("vtoon-forward", sync.merge_draw_filters([at_the_limit]))  # the limit itself fits

    def test_two_filters_that_fit_alone_but_not_together_are_refused(self):
        half_over = sync.MAX_COUNTS // 2 + 1
        first = "\n".join(str(number) for number in range(1, half_over + 1)) + "\nvtoon-forward\n5 72 7200\n"
        second = "\n".join(str(number) for number in range(1000, 1000 + half_over)) + "\nvtoon-forward\n1000 72 7200\n"
        sync.merge_draw_filters([first])
        sync.merge_draw_filters([second])
        with self.assertRaises(sync.RuntimeRefused):
            sync.merge_draw_filters([first, second])

    def test_draw_filters_accept_twenty_two_peds_and_deduplicate_identical_rows(self):
        # 22 peds with 302 distinct geometries and 45 distinct index counts must fit after raising the plugin limits,
        # and identical rows from two peds sharing the exact same geometry key must collapse to one row.
        ped_filters = []
        for ped_index in range(22):
            base_count = 1000 + ped_index * 10
            extra_count = 2000 + ped_index * 10
            row_total = 14 if ped_index < 16 else 13
            ped_counts = [base_count, extra_count, 57999]
            rows = [f"{base_count} 72 {72 * (10 + ped_index)}", f"{extra_count} 72 {72 * (50 + ped_index)}"]
            rows += [f"57999 72 {72 * (1000 + ped_index * 20 + row_index)}" for row_index in range(row_total - 2)]
            ped_filters.append("\n".join([*map(str, ped_counts), "vtoon-forward", *rows]) + "\n")
        # Repeat the first two ped filters to confirm deduplication keeps exact counts.
        merged = sync.merge_draw_filters([*ped_filters, ped_filters[0], ped_filters[1]]).splitlines()
        mode_index = merged.index("vtoon-forward")
        self.assertEqual(mode_index, 45)
        self.assertEqual(len(merged) - mode_index - 1, 302)

    def test_sync_nodes_per_model_include_stacked_and_manual_sections(self):
        ped = "cs_denise"
        package = "[General]\ntarget_ped_model=cs_denise,ig_denise\n"
        package += "".join(f"[Chain_{index}]\nmodel={ped}\nbone_count=4\n" for index in range(47))
        package += "[Blink_0]\nmodel=CS_DENISE\nbone_count=4\n[Chain_47]\nmodel=ig_denise\nbone_count=16\n"
        package += "".join(f"[Constraint_{index}]\nmodel={ped}\ntag=500\n" for index in range(62))
        installed = "[General]\n[Constraint_mine]\nmodel=ig_denise\nmodel=cs_denise\ntag=500\n"
        self.assertIn("[Constraint_mine]", sync.merge_physbones([package], installed))
        for extra in ("[Chain_mine]\nmodel=CS_DENISE\nbone_0_tag=4\n", "[Chain_global]\nbone_count=1\nbone_0_tag=900\n",
                      "[Constraint_extra]\nmodel=cs_denise\n", "[Constraint_global]\n"):
            with self.subTest(extra=extra), self.assertRaisesRegex(sync.RuntimeRefused, "cs_denise needs 257.*256"):
                sync.merge_physbones([package], installed + extra)
        with self.assertRaisesRegex(sync.RuntimeRefused, "cs_denise needs 257"):
            sync.merge_physbones([package + "[Constraint_62]\nmodel=cs_denise\n"], installed)

    def _denise_package(self, extra):
        """256 nodes for cs_denise (47 chains of 4 + 4 eyelids + 63 constraints + 1 mouth) plus the sections in `extra`."""
        package = "[General]\ntarget_ped_model=cs_denise\n"
        package += "".join(f"[Chain_{index}]\nmodel=cs_denise\nbone_count=4\nbone_0_tag={index}\n" for index in range(47))
        package += "[Blink_0]\nmodel=cs_denise\nbone_count=4\n"
        package += "".join(f"[Constraint_{index}]\nmodel=cs_denise\ntag=500\n" for index in range(63))
        return package + extra

    def test_sync_nodes_count_only_the_blink_profile_the_plugin_runs(self):
        self.assertIn("[Blink_0]", sync.merge_physbones([self._denise_package("")]))
        for extra in ("[Blink_1]\nmodel=all\nbone_count=8\n",  # the model's own profile wins over the global one
                      "[Blink_2]\nmodel=cs_denise\nenabled=0\nbone_count=8\n",  # a disabled profile is skipped
                      "[Blink_3]\nmodel=ig_denise\nbone_count=8\n"):  # another ped's profile is not this ped's
            with self.subTest(extra=extra):
                self.assertIn("[Blink_0]", sync.merge_physbones([self._denise_package(extra)]))
        disabled_own = self._denise_package("").replace("[Blink_0]\nmodel=cs_denise", "[Blink_0]\nmodel=cs_denise\nenabled=0")
        with self.assertRaisesRegex(sync.RuntimeRefused, "cs_denise needs 257.*5 eyelids"):
            sync.merge_physbones([disabled_own + "[Blink_9]\nmodel=all\nbone_count=5\n"])  # then the global one runs: 188 + 5 + 63 + 1 = 257

    def test_sync_nodes_read_last_model_even_when_empty(self):
        self.assertEqual(sync.section_model("model=cs_denise\nmodel=\n"), None)
        self.assertEqual(sync.section_model("model=\nmodel=cs_denise\n"), "cs_denise")
        with self.assertRaisesRegex(sync.RuntimeRefused, "cs_denise needs 257"):
            sync.merge_physbones([self._denise_package("[Constraint_late]\nmodel=cs_denise\nmodel=\n")])  # ownerless: applies to all

    def test_sync_nodes_skip_global_chains_sharing_model_tags(self):
        self.assertIn("[Chain_g]", sync.merge_physbones([self._denise_package("[Chain_g]\nbone_count=1\nbone_0_tag=3\n")]))
        with self.assertRaisesRegex(sync.RuntimeRefused, "cs_denise needs 257"):
            sync.merge_physbones([self._denise_package("[Chain_g]\nbone_count=1\nbone_0_tag=900\n")])

    def test_physbones_join_renumbers_and_lists_the_peds(self):
        merged = sync.merge_physbones([PHYSBONES_ONE, PHYSBONES_TWO])
        self.assertIn("target_ped_model = player_zero,ig_amandatownley", merged)
        for line in ("chain_count = 3", "blink_count = 1", "mouth_count = 1", "constraint_count = 1"):
            self.assertIn(line, merged)
        self.assertEqual([line for line in merged.splitlines() if line.startswith("[")],
                         ["[General]", "[Chain_0]", "[Chain_1]", "[Chain_2]", "[Blink_0]", "[Mouth_0]", "[Constraint_0]"])
        self.assertTrue(merged.startswith("; header"))

    def test_physbones_counts_missing_in_the_first_package_are_added(self):
        first = "[General]\nenabled = 1\ntarget_ped_model = player_zero\nchain_count = 1\n\n[Chain_0]\nmodel = player_zero\n"
        merged = sync.merge_physbones([first, PHYSBONES_TWO])
        self.assertIn("mouth_count = 1", merged)
        self.assertIn("constraint_count = 1", merged)
        self.assertEqual(merged.count("constraint_count"), 1)

    def test_physbones_options_of_the_installed_file_survive(self):
        installed = "[General]\nenabled = 0\ntarget_ped_model = old\ncollisions = 0\nvelocity_scale = 0.75\ndebug_trace = 1\n"
        merged = sync.merge_physbones([PHYSBONES_ONE], installed)
        for kept in ("enabled = 0", "collisions = 0", "velocity_scale = 0.75", "debug_trace = 1"):
            self.assertIn(kept, merged)
        self.assertIn("target_ped_model = player_zero", merged)  # the list of peds follows the new content
        self.assertIn("chain_count = 2", merged)

    def test_physbones_without_general_section_raises_error(self):
        with self.assertRaises(sync.RuntimeRefused):
            sync.merge_physbones(["[Chain_0]\nbone = x\n"])

    def test_restored_ped_leaves_the_chains(self):
        merged = sync.merge_physbones([PHYSBONES_ONE, PHYSBONES_TWO])
        stripped = sync.strip_physbones(merged, {"player_zero"})
        self.assertNotIn("model = player_zero", stripped)
        self.assertIn("target_ped_model = ig_amandatownley", stripped)
        for line in ("chain_count = 1", "blink_count = 0", "mouth_count = 1", "constraint_count = 1"):
            self.assertIn(line, stripped)

    def test_view_sections_join_per_ped_and_leave_with_the_ped(self):
        merged = sync.merge_view(["[player_zero]\nview = 1, 2, 3\n", "[ig_denise]\nview = 4, 5, 6\n[player_zero]\nview = 9, 9, 9\n"])
        self.assertEqual(merged.count("[player_zero]"), 1)
        self.assertIn("view = 9, 9, 9", merged)  # the later package wins
        self.assertIn("[ig_denise]", merged)
        self.assertNotIn("player_zero", sync.strip_view(merged, {"player_zero"}))
        self.assertIsNone(sync.merge_view([]))
        self.assertIsNone(sync.strip_view("[player_zero]\nview = 1, 2, 3\n", {"player_zero"}))

    def test_ini_defaults_add_only_the_missing_keys(self):
        defaults = "[Global]\nfur = 1\noutline_px = 1.5\nflat_light = 1\n"
        merged = sync.merge_ini_defaults("[Global]\nfur = 0\noutline_px = 3.0\n", defaults)
        self.assertIn("fur = 0", merged)
        self.assertIn("outline_px = 3.0", merged)
        self.assertEqual(merged.count("flat_light"), 1)
        self.assertEqual(sync.merge_ini_defaults(merged, defaults), merged)

    def test_ini_with_lowercase_section_gets_no_second_section(self):
        merged = sync.merge_ini_defaults("[global]\r\nfur = 0\r\n", "[Global]\nfur = 1\nflat_light = 1\n")
        self.assertEqual(merged.lower().count("[global]"), 1)
        self.assertIn("flat_light = 1\r\n", merged)  # the line ending of the file is the one used

    def test_key_in_another_section_does_not_count(self):
        merged = sync.merge_ini_defaults("[Other]\nfur = 5\n\n[Global]\nalpha_boost = 1\n", "[Global]\nfur = 1\n")
        self.assertIn("[Global]\nfur = 1\nalpha_boost = 1", merged)
        self.assertIn("[Other]\nfur = 5", merged)

    def test_ini_keeps_the_bytes_the_user_wrote(self):
        original = "\xef\xbb\xbf[Global]\r\n; configura\xc3\xa7\xc3\xa3o\r\nfur = 0\r\n"  # a BOM and an accent, as latin-1 text
        merged = sync.merge_ini_defaults(original, "[Global]\nfur = 1\nflat_light = 1\n")
        self.assertTrue(merged.startswith("\xef\xbb\xbf[Global]"))
        self.assertIn("; configura\xc3\xa7\xc3\xa3o", merged)
        self.assertIn("flat_light = 1", merged)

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


class CoverageTest(unittest.TestCase):
    """The installed data must not lose an avatar: a build that would leave one out is refused."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def install(self, ids=(1, 2, 3), models=("player_zero", "player_one", "player_two")):
        write_profiles(self.root / "VToonTrace_profiles.bin", list(ids))
        chains = "[General]\nenabled = 1\ntarget_ped_model = " + ",".join(models) + "\n" + "".join(
            f"\n[Chain_{index}]\nmodel = {name}\n" for index, name in enumerate(models))
        (self.root / "GTAVPhysBones.ini").write_text(chains, "utf-8")

    def test_reads_the_ids_and_the_models_of_the_installed_data(self):
        self.install()
        found = sync.installed_runtime(self.root)
        self.assertEqual(found["ids"], {1, 2, 3})
        self.assertEqual(found["models"], {"player_zero", "player_one", "player_two"})
        self.assertFalse(found["unreadable"])

    def test_nothing_installed_covers_anything(self):
        sync.check_covered(self.root, ["player_zero"])

    def test_build_of_one_avatar_over_five_installed_is_refused(self):
        self.install(ids=(1, 2, 3, 4, 5), models=("player_zero", "player_one", "player_two", "ig_amandatownley", "ig_denise"))
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.check_covered(self.root, ["player_zero"])
        self.assertEqual(caught.exception.key, "runtime_unknown_installed")
        self.assertIn("ig_denise", caught.exception.values["names"])
        self.assertIn("ig_amandatownley", caught.exception.values["names"])

    def test_build_that_holds_every_installed_avatar_goes_ahead(self):
        self.install()
        sync.check_covered(self.root, ["player_zero", "player_one", "player_two", "ig_denise"])

    def test_without_models_the_char_ids_decide(self):
        write_profiles(self.root / "VToonTrace_profiles.bin", [1, 2, 7])
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.check_covered(self.root, ["player_zero"], {"player_zero": 1})
        self.assertIn("char id 2", caught.exception.values["names"])
        sync.check_covered(self.root, ["first", "second", "third"], {"first": 1, "second": 2, "third": 7})

    def test_avatar_that_was_just_restored_may_leave_the_data(self):
        self.install(ids=(1, 2, 3), models=("player_zero", "player_one", "player_two"))
        sync.check_covered(self.root, ["player_zero", "player_one"], dropping={"player_two"}, known_ids={"player_two": 3})
        with self.assertRaises(sync.RuntimeRefused):  # an avatar that is not leaving still has to be there
            sync.check_covered(self.root, ["player_zero"], dropping={"player_two"}, known_ids={"player_two": 3})

    def test_unreadable_profile_file_is_refused_not_overwritten(self):
        (self.root / "VToonTrace_profiles.bin").write_bytes(b"not a profile file")
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.check_covered(self.root, ["player_zero"])
        self.assertEqual(caught.exception.key, "runtime_invalid")


class PublishAllTest(unittest.TestCase):
    """All the files or none: a swap that fails puts the ones already done back."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / "source"
        self.game = self.root / "game"
        self.source.mkdir()
        self.game.mkdir()
        self.names = ["first.bin", "second.bin", "third.bin", "fourth.bin"]
        for name in self.names:
            (self.source / name).write_bytes(f"NEW {name}".encode())
        for name in self.names[:3]:
            (self.game / name).write_bytes(f"OLD {name}".encode())  # the fourth does not exist yet
        self.pairs = [(self.source / name, self.game / name) for name in self.names]

    def failing_at(self, count):
        calls = []

        def replace(source, target):
            calls.append((Path(source).name, Path(target).name))
            if len(calls) == count:
                raise PermissionError("locked by the game")
            os.replace(source, target)
        return replace, calls

    def snapshot(self):
        return {item.name: item.read_bytes() for item in sorted(self.game.iterdir())}

    def test_all_swaps_succeed(self):
        changed = sync.publish_all(self.pairs)
        self.assertEqual(changed, self.names)
        self.assertEqual(self.snapshot(), {name: f"NEW {name}".encode() for name in self.names})  # no .new or .old left

    def test_every_failure_point_restores_the_folder(self):
        before = {name: f"OLD {name}".encode() for name in self.names[:3]}
        for count in range(1, 8):  # each swap is two renames (the old one aside, the new one in), one for the file that did not exist
            with self.subTest(failing_replace=count):
                for name in self.names[:3]:
                    (self.game / name).write_bytes(before[name])
                (self.game / self.names[3]).unlink(missing_ok=True)
                replace, _calls = self.failing_at(count)
                with self.assertRaises(PermissionError):
                    sync.publish_all(self.pairs, replace)
                self.assertEqual(self.snapshot(), before)

    def test_file_already_equal_is_not_touched(self):
        (self.game / "first.bin").write_bytes(b"NEW first.bin")
        replace, calls = self.failing_at(99)
        sync.publish_all(self.pairs, replace)
        self.assertNotIn("first.bin", [target for _source, target in calls])

    def test_the_old_file_of_failed_swap_stays_beside_the_target_when_restore_fails(self):
        def replace(source, target):
            if Path(target).name == "second.bin" and Path(source).name.endswith(".new"):
                raise PermissionError("locked")
            if Path(source).name == "first.bin.old":
                raise PermissionError("cannot put back")
            os.replace(source, target)

        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.publish_all(self.pairs, replace)
        self.assertEqual(caught.exception.key, "runtime_rollback_failed")  # the message says which file could not be put back
        self.assertIn("first.bin", caught.exception.values["files"])
        self.assertTrue((self.game / "first.bin.old").is_file())  # the way back by hand


class SyncTest(unittest.TestCase):
    def setUp(self):
        small_panels(self)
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
            (folder / "3_textures_gtav").mkdir()
            (folder / "3_textures_gtav" / "atlas_manifest.json").write_text("{}")
            (folder / "5_rpf_package" / "VToonTrace.txt").write_text(FILTER_TEXT, "ascii")
            (folder / "5_rpf_package" / "GTAVPhysBones.ini").write_text(text, "utf-8")
            (folder / "5_rpf_package" / "GTAVView.ini").write_text(f"[{ped}]\nview = 0.1, 0.2, 0.3\n", "utf-8")
            self.entries.append((ped, folder))

    def run_sync(self, generate=fake_generate, replace=os.replace):
        return sync.sync_runtime(self.game, self.entries, self.plugins, generate=generate, replace=replace, ids_of=ids_of)

    def run_sync_with(self, **kwargs):
        return sync.sync_runtime(self.game, self.entries, self.plugins, generate=fake_generate, ids_of=ids_of, **kwargs)

    def test_everything_gets_published_and_second_run_changes_nothing(self):
        first = self.run_sync()
        every_name = (*sync.DATA_FILES.values(), "VToonTrace.txt", "GTAVPhysBones.ini", "GTAVView.ini", "VToonTrace.ini", *sync.PLUGINS)
        for name in every_name:
            self.assertTrue((self.game / name).is_file(), name)
            self.assertIn(name, first["changed"])
        self.assertEqual((self.game / "VToonTrace.asi").read_bytes(), b"ASI ONE")
        self.assertEqual(self.run_sync(), {"changed": [], "missing_plugins": [], "warnings": []})
        self.assertEqual([item.name for item in self.game.iterdir() if item.name.startswith(".") or item.suffix in (".new", ".old")], [])

    def test_the_profile_file_goes_after_the_data_described_and_the_plugins_last(self):
        order = []

        def recording(source, target):
            if Path(target).suffix not in (".old", ".new") and not Path(target).name.startswith(".vrc2gtav_publication"):
                order.append(Path(target).name)
            os.replace(source, target)

        self.run_sync(replace=recording)
        self.assertLess(order.index("VToonTrace_panels.bin"), order.index("VToonTrace_profiles.bin"))
        self.assertLess(order.index("VToonTrace_emission.bin"), order.index("VToonTrace_profiles.bin"))
        self.assertEqual(order[-2:], list(sync.PLUGINS))

    def test_swap_that_fails_midway_leaves_every_old_file(self):
        self.run_sync()
        before = {item.name: item.read_bytes() for item in self.game.iterdir()}
        (self.plugins / "VToonTrace.asi").write_bytes(b"ASI NEWER")  # the new plugin is the last swap
        (self.entries[0][1] / "5_rpf_package" / "VToonTrace.txt").write_text("7116\n9999\nvtoon-forward\n7116 72 7200\n", "ascii")

        def replace(source, target):
            if Path(target).name == "VToonTrace.asi" and Path(source).name.endswith(".new"):
                raise PermissionError("the game has the plugin open")
            os.replace(source, target)

        with self.assertRaises(PermissionError):
            self.run_sync(generate=lambda entries, scratch: fake_generate(entries, scratch, with_fur=True), replace=replace)
        self.assertEqual({item.name: item.read_bytes() for item in self.game.iterdir()}, before)

    def test_validation_includes_installed_manual_constraints_before_publication(self):
        self.game.mkdir()
        installed = self.game / "GTAVPhysBones.ini"
        manual = "[General]\ntarget_ped_model=player_zero\n" + "".join(
            f"[Constraint_user_{index}]\nmodel=player_zero\n" for index in range(255)
        )
        installed.write_text(manual, encoding="ascii")
        sync.validate(self.game, self.entries, ids_of=ids_of)
        installed.write_text(manual + "[Blink_user]\nmodel=player_zero\nbone_count=1\n", encoding="ascii")
        before = installed.read_bytes()
        with self.assertRaisesRegex(sync.RuntimeRefused, "player_zero needs 257.*256"):
            sync.validate(self.game, self.entries, ids_of=ids_of, filters=False)
        self.assertEqual(installed.read_bytes(), before)
        self.assertEqual(list(self.game.iterdir()), [installed])

    def test_installed_chain_options_survive_build(self):
        self.game.mkdir()
        (self.game / "GTAVPhysBones.ini").write_text(
            "[General]\nenabled = 1\ntarget_ped_model = player_zero\ncollisions = 0\ndebug_trace = 1\n", "utf-8")
        self.run_sync()
        text = (self.game / "GTAVPhysBones.ini").read_text("utf-8")
        self.assertIn("collisions = 0", text)
        self.assertIn("debug_trace = 1", text)
        self.assertIn("target_ped_model = player_zero,ig_amandatownley", text)

    def test_user_values_inside_the_ini_survive(self):
        self.game.mkdir()
        (self.game / "VToonTrace.ini").write_text("[Global]\nfur = 0\nouline_px = 9\n", "ascii")
        self.run_sync()
        text = (self.game / "VToonTrace.ini").read_text("ascii")
        self.assertIn("fur = 0", text)
        self.assertIn("ouline_px = 9", text)
        self.assertIn("outline_px = 1.5", text)

    def test_ini_with_every_key_stays_untouched(self):
        self.game.mkdir()
        every_key = sync.DEFAULTS_INI.read_text("utf-8").replace("fur = 1", "fur = 0").replace("\n", "\r\n")
        (self.game / "VToonTrace.ini").write_bytes(every_key.encode("ascii"))
        self.run_sync()
        self.assertEqual((self.game / "VToonTrace.ini").read_bytes(), every_key.encode("ascii"))

    def test_ini_in_ansi_with_accents_is_not_failure(self):
        self.game.mkdir()
        (self.game / "VToonTrace.ini").write_bytes("[Global]\r\n; configura\xe7\xe3o\r\nfur = 0\r\n".encode("latin-1"))
        self.run_sync()
        text = (self.game / "VToonTrace.ini").read_bytes()
        self.assertIn("configura\xe7\xe3o".encode("latin-1"), text)
        self.assertIn(b"outline_px = 1.5", text)

    def test_progress_is_told_in_order_while_the_data_is_built_and_published(self):
        told = []
        self.run_sync_with(progress=lambda fraction, name: told.append((fraction, name)))
        self.assertEqual([name for _fraction, name in told], ["generate", "publish"])
        self.assertLess(told[0][0], told[1][0])
        self.assertTrue(all(0.0 <= fraction <= 1.0 for fraction, _name in told))

    def test_stale_fur_file_gets_removed_without_fur_avatar(self):
        self.run_sync(generate=lambda entries, scratch: fake_generate(entries, scratch, with_fur=True))  # an avatar with fur was installed
        self.assertTrue((self.game / "VToonTrace_fur.bin").is_file())
        result = self.run_sync()  # and the next build has none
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
        self.assertEqual(sorted(item.name for item in self.game.iterdir()), ["VToonTrace_panels.bin"])
        self.assertEqual((self.game / "VToonTrace_panels.bin").read_bytes(), b"OLD PANELS")

    def test_build_that_would_drop_installed_avatar_writes_nothing(self):
        self.game.mkdir()
        write_profiles(self.game / "VToonTrace_profiles.bin", [1, 2, 3])
        (self.game / "GTAVPhysBones.ini").write_text(PHYSBONES_ONE.replace("player_zero", "player_two"), "utf-8")
        before = {item.name: item.read_bytes() for item in self.game.iterdir()}
        with self.assertRaises(sync.RuntimeRefused) as caught:
            self.run_sync()
        self.assertEqual(caught.exception.key, "runtime_unknown_installed")
        self.assertEqual({item.name: item.read_bytes() for item in self.game.iterdir()}, before)

    def test_remaining_avatars_make_the_data_again_after_restore(self):
        self.run_sync()  # both avatars installed
        remaining = self.entries[:1]
        with self.assertRaises(sync.RuntimeRefused):  # without saying one left, the data would lose it
            sync.sync_runtime(self.game, remaining, self.plugins, generate=fake_generate, ids_of=ids_of)
        result = sync.sync_runtime(self.game, remaining, self.plugins, generate=fake_generate, ids_of=ids_of, dropping={"ig_amandatownley"},
                                   known_ids={"player_zero": 1, "ig_amandatownley": 2})  # the registry says which bank was whose
        self.assertIn("VToonTrace_profiles.bin", result["changed"])
        self.assertEqual(sync.installed_runtime(self.game)["models"], {"player_zero"})
        self.assertEqual(sync.installed_runtime(self.game)["ids"], {1})

    def test_too_many_avatars_are_refused_before_generating(self):
        generated = []
        crowd = [(f"ig_{index}", self.entries[0][1]) for index in range(sync.MAX_AVATARS + 1)]
        with self.assertRaises(sync.RuntimeRefused):
            sync.sync_runtime(self.game, crowd, self.plugins, generate=lambda entries, scratch: generated.append(1), ids_of=ids_of)
        self.assertEqual(generated, [])

    def test_missing_plugin_gets_reported_only_without_installed_copy(self):
        (self.plugins / "GTAVPhysBones.asi").unlink()
        self.assertEqual(self.run_sync()["missing_plugins"], ["GTAVPhysBones.asi"])
        (self.game / "GTAVPhysBones.asi").write_bytes(b"INSTALLED")
        self.assertEqual(self.run_sync()["missing_plugins"], [])
        self.assertEqual((self.game / "GTAVPhysBones.asi").read_bytes(), b"INSTALLED")

    def test_runtime_files_list_what_exists_plugins_included(self):
        self.assertEqual(sync.runtime_files(self.game), [])
        self.run_sync()
        names = {item.name for item in sync.runtime_files(self.game)}
        for name in ("VToonTrace_panels.bin", "GTAVPhysBones.ini", "GTAVView.ini", "VToonTrace.asi", "GTAVPhysBones.asi"):
            self.assertIn(name, names)


class RestoreTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.game = Path(folder.name)
        (self.game / "GTAVPhysBones.ini").write_text(sync.merge_physbones([PHYSBONES_ONE, PHYSBONES_TWO]), "utf-8")
        (self.game / "GTAVView.ini").write_text("[player_zero]\nview = 1, 2, 3\n\n[ig_denise]\nview = 4, 5, 6\n", "utf-8")
        for name in (*sync.DATA_FILES.values(), "VToonTrace.txt", "VToonTrace.ini", *sync.PLUGINS):
            (self.game / name).write_bytes(b"X")

    def test_restored_ped_leaves_the_chains_and_the_view(self):
        changed = sync.strip_peds(self.game, {"player_zero"})
        self.assertEqual(sorted(changed), ["GTAVPhysBones.ini", "GTAVView.ini"])
        self.assertNotIn("model = player_zero", (self.game / "GTAVPhysBones.ini").read_text("utf-8"))
        self.assertNotIn("player_zero", (self.game / "GTAVView.ini").read_text("utf-8"))
        self.assertEqual(sync.strip_peds(self.game, {"player_zero"}), [])  # nothing left to take out

    def test_the_last_view_section_takes_the_whole_file(self):
        sync.strip_peds(self.game, {"player_zero", "ig_denise"})
        self.assertFalse((self.game / "GTAVView.ini").exists())

    def test_removing_the_data_keeps_the_user_ini_and_the_plugins(self):
        removed = sync.remove_runtime_data(self.game)
        self.assertIn("VToonTrace_profiles.bin", removed)
        self.assertIn("GTAVPhysBones.ini", removed)
        for kept in ("VToonTrace.ini", *sync.PLUGINS):
            self.assertTrue((self.game / kept).is_file(), kept)
        for gone in (*sync.DATA_FILES.values(), "VToonTrace.txt", "GTAVPhysBones.ini", "GTAVView.ini"):
            self.assertFalse((self.game / gone).exists(), gone)


class GeneratorWiringTest(unittest.TestCase):
    def test_every_avatar_goes_through_one_generator_run_sorted(self):
        with tempfile.TemporaryDirectory() as folder:
            commands = []

            def fake_run(command, check):
                commands.append(command)
                fake_generate([], Path(command[5]).parent)

            entries = [("player_zero", Path("a")), ("player_one", Path("b")), ("ig_denise", Path("c"))]
            produced = sync.generate_data(entries, Path(folder), python="python", run=fake_run)
        command = commands[0]
        self.assertEqual(command[command.index("--ped-name") + 1], "player_zero")
        self.assertEqual([item for item in command if "::" in item], [f"{Path('b')}::player_one", f"{Path('c')}::ig_denise"])
        self.assertEqual(sorted(produced), sorted(sync.DATA_FILES.values()))

    def test_avatar_count_gets_checked_before_anything_runs(self):
        for count in (0, sync.MAX_AVATARS + 1):
            with self.assertRaises(ValueError):
                sync.generate_data([("ped", Path("x"))] * count, Path("scratch"), run=lambda command, check: self.fail("ran"))

    def test_missing_generator_output_raises_error(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(FileNotFoundError):
                sync.generate_data([("player_zero", Path("a"))], Path(folder), run=lambda command, check: None)

    def test_avatar_order_is_the_game_order_then_by_name(self):
        peds = ["ig_denise", "player_two", "ig_amandatownley", "player_zero", "player_one"]
        self.assertEqual(sorted(peds, key=sync.avatar_order), ["player_zero", "player_one", "player_two", "ig_amandatownley", "ig_denise"])


class SharedBanksSyncTest(unittest.TestCase):
    """Testes do limite de 16 bancos por char_id distinto e compartilhamento entre variantes de jogo e cutscene."""

    def setUp(self):
        small_panels(self)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.game = self.root / "game"
        self.plugins = self.root / "plugins"
        self.plugins.mkdir()
        (self.plugins / "VToonTrace.asi").write_bytes(b"ASI ONE")
        (self.plugins / "GTAVPhysBones.asi").write_bytes(b"ASI TWO")

    def make_entry(self, ped, count_value):
        folder = self.root / "npcs" / ped
        (folder / "5_rpf_package").mkdir(parents=True, exist_ok=True)
        (folder / "3_textures_gtav").mkdir(exist_ok=True)
        (folder / "3_textures_gtav" / "atlas_manifest.json").write_text("{}")
        (folder / "5_rpf_package" / "VToonTrace.txt").write_text(
            f"{count_value}\nvtoon-forward\n{count_value} 72 {count_value * 72}\n", "ascii"
        )
        (folder / "5_rpf_package" / "GTAVPhysBones.ini").write_text(
            f"[General]\nenabled = 1\ntarget_ped_model = {ped}\nchain_count = 1\n\n[Chain_0]\nmodel = {ped}\nbone = Hair\n",
            "utf-8",
        )
        (folder / "5_rpf_package" / "GTAVView.ini").write_text(f"[{ped}]\nview = 0.1, 0.2, 0.3\n", "utf-8")
        return (ped, folder)

    def test_two_peds_of_same_character_share_one_bank_and_keep_both_filters_and_chains(self):
        # ig_amandatownley e cs_amandatownley usam o mesmo banco (char_id 6), mas ambos ficam em VToonTrace.txt, PhysBones e View.
        entries = [self.make_entry("ig_amandatownley", 100), self.make_entry("cs_amandatownley", 200)]
        mapping = {"ig_amandatownley": 6, "cs_amandatownley": 6}
        generated_peds = []

        def fake_gen(bank_list, scratch):
            generated_peds.append([ped for ped, _folder in bank_list])
            chosen_ids = [mapping[ped] for ped, _folder in bank_list]
            blobs = make_blobs(len(chosen_ids), tag=b"shared")
            for name, data in blobs.items():
                (Path(scratch) / name).write_bytes(data)
            write_profiles(Path(scratch) / "vtoon_profiles.bin", chosen_ids, blobs=blobs)
            return {target: Path(scratch) / source for source, target in sync.DATA_FILES.items()}

        sync.sync_runtime(self.game, entries, self.plugins, generate=fake_gen, ids_of=lambda items: {ped: mapping[ped] for ped, _folder in items})
        self.assertEqual(generated_peds, [["ig_amandatownley"]])
        self.assertEqual(sync.installed_runtime(self.game)["ids"], {6})
        trace = (self.game / "VToonTrace.txt").read_text("ascii")
        self.assertIn("100 72 7200", trace)
        self.assertIn("200 72 14400", trace)
        chains = (self.game / "GTAVPhysBones.ini").read_text("utf-8")
        self.assertIn("ig_amandatownley", chains)
        self.assertIn("cs_amandatownley", chains)
        view = (self.game / "GTAVView.ini").read_text("utf-8")
        self.assertIn("[ig_amandatownley]", view)
        self.assertIn("[cs_amandatownley]", view)

        # Restaurar cs_amandatownley mantendo ig_amandatownley preserva o banco 6 e remove apenas a cutscene das cadeias/visão.
        sync.sync_runtime(
            self.game, entries[:1], self.plugins, generate=fake_gen,
            ids_of=lambda items: {ped: mapping[ped] for ped, _folder in items},
            dropping={"cs_amandatownley"}, known_ids={"ig_amandatownley": 6, "cs_amandatownley": 6},
        )
        self.assertEqual(sync.installed_runtime(self.game)["ids"], {6})
        self.assertEqual(sync.installed_runtime(self.game)["models"], {"ig_amandatownley"})

    def test_eighteen_peds_sharing_twelve_banks_succeed_while_twentyfive_distinct_banks_fail(self):
        # 12 personagens + 6 variantes de cutscene = 18 peds em 12 bancos devem passar; 25 bancos distintos (o limite agora é 24) devem falhar.
        base_peds = [
            "player_zero", "player_one", "player_two",
            "ig_amandatownley", "ig_lamardavis", "ig_davenorton",
            "ig_denise", "ig_tracydisanto", "ig_jimmydisanto",
            "ig_maude", "ig_tanisha", "ig_chef",
        ]
        cutscene_peds = [
            "cs_amandatownley", "cs_lamardavis", "cs_davenorton",
            "cs_denise", "cs_tracydisanto", "cs_jimmydisanto",
        ]
        entries = [self.make_entry(ped, 1000 + index * 3) for index, ped in enumerate(base_peds + cutscene_peds)]
        char_map = {}
        for index, ped in enumerate(base_peds, start=1):
            char_map[sync.character_key(ped)] = index
        ids_map = {ped: char_map[sync.character_key(ped)] for ped, _folder in entries}
        seen_banks = []

        def fake_gen(bank_list, scratch):
            seen_banks.append(len(bank_list))
            chosen_ids = [ids_map[ped] for ped, _folder in bank_list]
            blobs = make_blobs(len(chosen_ids), tag=b"eighteen")
            for name, data in blobs.items():
                (Path(scratch) / name).write_bytes(data)
            write_profiles(Path(scratch) / "vtoon_profiles.bin", chosen_ids, blobs=blobs)
            return {target: Path(scratch) / source for source, target in sync.DATA_FILES.items()}

        sync.sync_runtime(self.game, entries, self.plugins, generate=fake_gen, ids_of=lambda items: {ped: ids_map[ped] for ped, _folder in items})
        self.assertEqual(seen_banks, [12])
        self.assertEqual(len(sync.installed_runtime(self.game)["ids"]), 12)

        # Três avatares distintos continuam em três bancos distintos.
        three_entries = entries[:3]
        three_ids = {ped: index + 1 for index, (ped, _folder) in enumerate(three_entries)}
        three_banks = []
        sync.sync_runtime(
            self.root / "game_three", three_entries, self.plugins,
            generate=lambda bank_list, scratch: (three_banks.append(len(bank_list)) or fake_generate(bank_list, scratch)),
            ids_of=lambda items: {ped: three_ids[ped] for ped, _folder in items},
        )
        self.assertEqual(three_banks, [3])

        # 25 bancos distintos continuam recusados com mensagem clara (o limite é 24).
        too_many = [self.make_entry(f"ig_extra{index}", 5000 + index * 3) for index in range(sync.MAX_AVATARS + 1)]
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.validate(self.root / "game_limit", too_many, ids_of=lambda items: {ped: index + 1 for index, (ped, _folder) in enumerate(items)})
        self.assertEqual(caught.exception.key, "runtime_invalid")
        self.assertIn("25", caught.exception.values["reason"])

    def test_different_characters_sharing_one_id_are_refused(self):
        # Personagens diferentes nunca podem dividir o mesmo char_id.
        entries = [self.make_entry("ig_denise", 300), self.make_entry("ig_molly", 400)]
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.validate(self.game, entries, ids_of=lambda items: {"ig_denise": 8, "ig_molly": 8})
        self.assertEqual(caught.exception.key, "runtime_invalid")
        self.assertIn("different characters", caught.exception.values["reason"])


if __name__ == "__main__":
    unittest.main()
