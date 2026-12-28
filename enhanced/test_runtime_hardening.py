"""What audit 57 found: the provenance of the plugins, the cleanup tool, the suite layer, the formats and the proofs the mutations missed."""

import contextlib
import hashlib
import json
import os
import shutil
import struct
import sys
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from enhanced import clean_runtime
from enhanced import plugin_manifest
from enhanced import replace_avatar as replacement
from enhanced import runtime_sync as sync
from enhanced import test_runtime_sync as sync_test
from enhanced.test_runtime_contract import GOOD, profile_bytes
from enhanced.test_runtime_plan import GOOD_FILTER, PlanFixture

import test_suite_enhanced_layer as layer


def compile_again(plugin):
    """What the compiler does to the plugin: the file is written again, later than before."""
    plugin = Path(plugin)
    plugin.write_bytes(plugin.read_bytes())
    stat = plugin.stat()
    os.utime(plugin, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))


class StampTest(unittest.TestCase):
    """Where a plugin comes from is vouched for when it is built, and checked when it is committed."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.build, self.release = self.root / "build", self.root / "release"
        self.build.mkdir()
        self.release.mkdir()
        for name in sync.PLUGINS:
            (self.build / name).write_bytes(name.encode() + b" compiled")
        self.trees = {folder: f"tree-{index}" for index, folder in enumerate(plugin_manifest.SOURCES)}
        self.dirty = []
        enter = contextlib.ExitStack()
        self.addCleanup(enter.close)
        enter.enter_context(patch.object(plugin_manifest, "source_trees", lambda repo=None: dict(self.trees)))
        enter.enter_context(patch.object(plugin_manifest, "dirty_sources", lambda repo=None: list(self.dirty)))
        enter.enter_context(patch.dict(os.environ))
        for name in plugin_manifest.BUILD_VARIABLES:
            os.environ.pop(name, None)

    def built(self, *names):
        """The build scripts' steps for each plugin: `begin` before compiling, the compiler writing the plugin, `stamp` when it is done."""
        for name in names or sync.PLUGINS:
            plugin_manifest.begin(self.build / name)
            compile_again(self.build / name)
            plugin_manifest.stamp(self.build / name)

    def refused(self):
        with self.assertRaises(SystemExit) as caught:
            plugin_manifest.update(self.build, self.release)
        self.assertEqual(list(self.release.iterdir()), [])  # nothing was copied
        return str(caught.exception)

    def test_clean_stamped_build_is_copied_and_described(self):
        self.built()
        manifest = plugin_manifest.update(self.build, self.release)
        self.assertEqual(sorted(manifest["files"]), sorted(sync.PLUGINS))
        self.assertEqual(manifest["sources"], self.trees)
        sync.check_plugins(self.release, require_manifest=True)

    def test_every_folder_plugin_is_compiled_from_is_in_the_sources(self):
        repo = Path(__file__).resolve().parents[1]
        for folder in ("enhanced/vtoon", "enhanced/asi", "scripts/vtoon_asi", "scripts/physbones_asi"):
            self.assertIn(folder, plugin_manifest.SOURCES)
            self.assertTrue((repo / folder).is_dir(), folder)

    def test_plugin_with_no_stamp_is_refused(self):
        self.assertIn("no build stamp", self.refused())

    def test_stamp_cannot_get_made_without_the_start_of_the_build(self):
        with self.assertRaises(SystemExit) as caught:
            plugin_manifest.stamp(self.build / "VToonTrace.asi")
        self.assertIn("begin", str(caught.exception))

    def test_build_made_with_uncommitted_changes_is_refused_even_after_they_are_put_away(self):
        """Audit 57 (6): compile with the probe, stash it, run the update: the checkout is clean, the plugin is not."""
        self.dirty = [" M enhanced/vtoon/vtoon_deferred.hlsl"]
        self.built()
        self.dirty = []  # the probe was stashed afterwards
        self.assertIn("vtoon_deferred.hlsl", self.refused())

    def test_sources_that_change_while_the_plugin_is_built_give_no_stamp(self):
        plugin_manifest.begin(self.build / "VToonTrace.asi")
        self.dirty = [" M enhanced/vtoon/vtoon_deferred.hlsl"]  # the probe is put away or brought back during the compilation
        with self.assertRaises(SystemExit) as caught:
            plugin_manifest.stamp(self.build / "VToonTrace.asi")
        self.assertIn("changed while", str(caught.exception))
        self.assertFalse(plugin_manifest.stamp_path(self.build / "VToonTrace.asi").exists())

    def test_starting_build_drops_the_stamp_of_the_earlier_one(self):
        self.built("VToonTrace.asi")
        self.assertTrue(plugin_manifest.stamp_path(self.build / "VToonTrace.asi").is_file())
        plugin_manifest.begin(self.build / "VToonTrace.asi")  # a build that fails halfway never keeps the previous stamp
        self.assertFalse(plugin_manifest.stamp_path(self.build / "VToonTrace.asi").exists())

    def test_build_given_the_parameters_of_avatar_or_diagnostic_is_refused(self):
        for name in ("VTOON_PACKAGE", "VTOON_XFER_DEFS", "VTOON_EXTRA_PED2"):
            with self.subTest(name), patch.dict(os.environ, {name: "something"}):
                self.built()
            self.assertIn(name, self.refused())

    def test_plugin_that_is_not_the_file_that_was_stamped_is_refused(self):
        self.built()
        (self.build / "VToonTrace.asi").write_bytes(b"another build")
        self.assertIn("not the file its build stamp describes", self.refused())

    def test_the_stamp_of_one_plugin_cannot_vouch_for_the_other(self):
        """Audit 58: a copy of the VToon plugin and its stamp under the name of the PhysBones one used to pass."""
        self.built("VToonTrace.asi")
        shutil.copy(self.build / "VToonTrace.asi", self.build / "GTAVPhysBones.asi")
        shutil.copy(plugin_manifest.stamp_path(self.build / "VToonTrace.asi"), plugin_manifest.stamp_path(self.build / "GTAVPhysBones.asi"))
        self.assertIn("is the stamp of VToonTrace.asi", self.refused())

    def test_stamp_with_field_missing_is_not_taken_for_clean(self):
        self.built()
        path = plugin_manifest.stamp_path(self.build / "VToonTrace.asi")
        record = json.loads(path.read_text())
        del record["dirty"]
        path.write_text(json.dumps(record))
        self.assertIn("incomplete", self.refused())

    def test_build_whose_git_could_not_answer_is_refused_by_the_update_not_by_the_compilation(self):
        def failing(repo=None):
            raise SystemExit("git could not be run")

        with patch.object(plugin_manifest, "source_trees", failing):
            plugin_manifest.begin(self.build / "VToonTrace.asi")
            plugin_manifest.begin(self.build / "GTAVPhysBones.asi")
            compile_again(self.build / "VToonTrace.asi")
            compile_again(self.build / "GTAVPhysBones.asi")
            plugin_manifest.stamp(self.build / "VToonTrace.asi")  # the build itself goes on
            plugin_manifest.stamp(self.build / "GTAVPhysBones.asi")
        self.assertIn("incomplete", self.refused())

    def test_plugin_built_from_other_sources_than_the_checked_out_ones_is_refused(self):
        self.built()
        self.trees["enhanced/vtoon"] = "a newer commit"
        self.assertIn("other sources", self.refused())

    def test_plugin_built_for_another_data_format_is_refused(self):
        self.built()
        record = json.loads(plugin_manifest.stamp_path(self.build / "VToonTrace.asi").read_text())
        record["format"]["fields"] -= 1
        plugin_manifest.stamp_path(self.build / "VToonTrace.asi").write_text(json.dumps(record))
        self.assertIn("data format", self.refused())

    def test_uncommitted_changes_now_refuse_the_update_too(self):
        self.built()
        self.dirty = [" M scripts/physbones_asi/gtav_physbones.cpp"]
        with self.assertRaises(SystemExit):
            plugin_manifest.update(self.build, self.release)

    def test_git_that_cannot_answer_is_error_not_clean_tree(self):
        with patch.object(plugin_manifest.subprocess, "run", side_effect=OSError("no git")):
            with self.assertRaises(SystemExit):
                plugin_manifest.run_git("status")
        failed = type("Result", (), {"returncode": 128, "stdout": "", "stderr": "dubious ownership"})()
        with patch.object(plugin_manifest.subprocess, "run", return_value=failed), self.assertRaises(SystemExit) as caught:
            plugin_manifest.run_git("status")
        self.assertIn("dubious ownership", str(caught.exception))

    def test_the_build_scripts_start_before_compiling_and_stamp_after_the_tests(self):
        base = Path(__file__).resolve().parent
        trace = (base / "vtoon" / "build_trace.bat").read_text("ascii", errors="replace").splitlines()
        begin = next(index for index, line in enumerate(trace) if " begin " in line)
        compile_line = next(index for index, line in enumerate(trace) if "/Fe:VToonTrace.asi" in line)
        tests = max(index for index, line in enumerate(trace) if "vtoon_trace_test.exe" in line)
        stamp = next(index for index, line in enumerate(trace) if " stamp " in line)
        self.assertLess(begin, compile_line)
        self.assertGreater(stamp, tests)  # a plugin whose tests fail is never stamped
        self.assertIn("|| goto failed", trace[stamp])
        physbones = (base / "asi" / "build_physbones.bat").read_text("ascii", errors="replace").splitlines()
        self.assertLess(next(index for index, line in enumerate(physbones) if " begin " in line), next(index for index, line in enumerate(physbones) if "cl.exe" in line))


class CommittedPluginsTest(unittest.TestCase):
    def test_the_committed_plugins_were_built_from_the_committed_sources(self):
        """Audit 58: `sources` was written and never compared. Sources committed without building the plugins again make this fail until
        both plugins are built (their scripts stamp them) and update_plugins.bat has been run."""
        try:  # only the files a plugin is made of count: the test ASI that sits in the same folder, the READMEs and the ini do not
            stale = plugin_manifest.stale_sources(Path(__file__).resolve().parent / "runtime")
        except SystemExit as problem:  # no git, or a checkout git does not trust: nothing can be said about the sources
            self.skipTest(str(problem))
        self.assertEqual(stale, [], "the sources of the plugins changed after the plugins were built: build both and run enhanced\\runtime\\update_plugins.bat")


class GitStateTest(unittest.TestCase):
    """The real `dirty_sources` and `source_trees` (the tests above stand in for them): what they ask git, and what they do with the answer."""

    def run_with(self, function, answer):
        asked = []

        def fake(*arguments, repo=None):
            asked.append(arguments)
            return answer(arguments)

        with patch.object(plugin_manifest, "run_git", fake):
            return function(), asked

    def test_the_dirty_state_is_asked_of_every_source_folder_at_once(self):
        found, asked = self.run_with(plugin_manifest.dirty_sources, lambda arguments: " M enhanced/vtoon/a.hlsl\n?? scripts/physbones_asi/new.cpp\n")
        self.assertEqual(found, [" M enhanced/vtoon/a.hlsl", "?? scripts/physbones_asi/new.cpp"])
        self.assertEqual(len(asked), 1)
        self.assertEqual(asked[0][:3], ("status", "--porcelain", "--"))
        self.assertEqual(sorted(asked[0][3:]), sorted(plugin_manifest.present_sources()))

    def test_nothing_uncommitted_is_empty_list_not_failure(self):
        found, _asked = self.run_with(plugin_manifest.dirty_sources, lambda arguments: "")
        self.assertEqual(found, [])

    def test_the_trees_are_those_of_head_for_each_source_folder(self):
        found, asked = self.run_with(plugin_manifest.source_trees, lambda arguments: "abc123\n")
        self.assertEqual(found, {folder: "abc123" for folder in plugin_manifest.present_sources()})
        self.assertEqual(sorted(arguments[1] for arguments in asked), sorted(f"HEAD:{folder}" for folder in plugin_manifest.present_sources()))


class CleanRuntimeTest(PlanFixture):
    def setUp(self):
        super().setUp()
        self.patches.enter_context(patch.object(replacement, "game_is_running", return_value=False))
        for name in (*sync.DATA_FILES.values(), "VToonTrace.txt", "GTAVPhysBones.ini", "GTAVView.ini", "VToonTrace.ini", *sync.PLUGINS):
            (self.game / name).write_bytes(b"X")
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [1, 2, 3])
        (self.game / "GTAVPhysBones.ini").write_text("[General]\ntarget_ped_model = player_zero\n", "utf-8")

    def run_tool(self, *arguments):
        with contextlib.redirect_stdout(self.output):
            code = clean_runtime.main(["--lang", "en", *arguments])
        return code, self.output.getvalue()

    def test_without_apply_item_lists_what_is_there_and_removes_nothing(self):
        code, text = self.run_tool()
        self.assertEqual(code, 0)
        self.assertIn("VToonTrace_panels.bin", text)
        self.assertIn("1, 2, 3", text)  # the banks it holds
        self.assertIn("player_zero", text)
        self.assertIn("--apply", text)
        self.assertTrue((self.game / "VToonTrace_panels.bin").is_file())

    def test_apply_saves_the_files_removes_only_the_data_and_forgets_what_they_held(self):
        self.install("ig_denise")
        replacement.remember(["player_one"], leaving=True)
        code, text = self.run_tool("--apply")
        self.assertEqual(code, 0)
        for name in (*sync.DATA_FILES.values(), "VToonTrace.txt", "GTAVPhysBones.ini", "GTAVView.ini"):
            self.assertFalse((self.game / name).exists(), name)
        self.assertTrue((self.game / "VToonTrace.ini").is_file())  # the user's ini and the plugins stay
        self.assertTrue((self.game / "VToonTrace.asi").is_file())
        saved = {path.name for path in replacement.runtime_backups_dir().rglob("*") if path.is_file()}
        self.assertIn("VToonTrace_profiles.bin", saved)
        self.assertIn("removed", text.lower())
        entries = replacement.registry_entries()
        self.assertEqual(sorted(entries), ["ig_denise"])  # the pending avatar is gone, the installed one stays
        self.assertEqual(entries["ig_denise"]["runtime_id"], 0)  # and no bank is held any more: the next build makes the data again

    def test_nothing_to_clean_says_and(self):
        for name in (*sync.DATA_FILES.values(), "VToonTrace.txt", "GTAVPhysBones.ini", "GTAVView.ini"):
            (self.game / name).unlink()
        code, text = self.run_tool("--apply")
        self.assertEqual(code, 0)
        self.assertIn("nothing to clean", text)

    def test_the_game_open_stops_the_removal(self):
        with patch.object(replacement, "game_is_running", return_value=True):
            with self.assertRaises(SystemExit):
                self.run_tool("--apply")
        self.assertTrue((self.game / "VToonTrace_panels.bin").is_file())

    def test_mods_folder_that_is_copy_is_refused_here_too(self):
        with patch.object(replacement, "MODS", self.game / "mods_test"):
            with self.assertRaises(SystemExit):
                self.run_tool("--apply")
        self.assertTrue((self.game / "VToonTrace_panels.bin").is_file())


class SuiteLayerTest(unittest.TestCase):
    def project(self, source):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        (Path(folder.name) / "enhanced").mkdir()
        (Path(folder.name) / "enhanced" / "test_case.py").write_text(source)
        return Path(folder.name)

    def test_the_cause_of_single_failure_is_shown_not_the_footer_of_the_run(self):
        root = self.project("import unittest\nclass A(unittest.TestCase):\n    def test_one(self):\n        raise ValueError('THE REAL CAUSE')\n")
        passed, summary, lines = layer.run_enhanced_unit_tests(root)
        self.assertFalse(passed)
        self.assertTrue(any("test_one" in line for line in lines))
        self.assertTrue(any("THE REAL CAUSE" in line for line in lines))
        self.assertFalse(any(line.strip().startswith("FAILED") for line in lines))

    def test_two_failures_each_show_their_own_cause(self):
        root = self.project("import unittest\nclass A(unittest.TestCase):\n    def test(self):\n        raise ValueError('CAUSE ONE')\n    def test_b(self):\n        raise KeyError('CAUSE TWO')\n")
        _passed, _summary, lines = layer.run_enhanced_unit_tests(root)
        text = "\n".join(lines)
        self.assertIn("CAUSE ONE", text)
        self.assertIn("CAUSE TWO", text)

    def test_folder_of_empty_test_files_is_not_pass(self):
        root = self.project("import unittest\n")
        passed, summary, _lines = layer.run_enhanced_unit_tests(root)
        self.assertFalse(passed)
        self.assertIn("no tests", summary)

    def test_passing_tests_pass(self):
        root = self.project("import unittest\nclass A(unittest.TestCase):\n    def test(self):\n        pass\n")
        passed, summary, lines = layer.run_enhanced_unit_tests(root)
        self.assertTrue(passed, summary)
        self.assertEqual(lines, [])

    def test_test_that_hangs_ends_with_timeout(self):
        root = self.project("import time, unittest\nclass A(unittest.TestCase):\n    def test(self):\n        time.sleep(30)\n")
        passed, summary, _lines = layer.run_enhanced_unit_tests(root, timeout=2)
        self.assertFalse(passed)
        self.assertIn("stuck", summary)

    def test_enhanced_folder_without_any_test_file_fails_and_no_folder_passes(self):
        def must_not_run(*args, **kwargs):
            raise AssertionError("the tests of the folder were run")

        with tempfile.TemporaryDirectory() as folder:
            enhanced = Path(folder) / "enhanced"
            with patch.object(layer, "enhanced_tests_folder", lambda root=None: enhanced), patch.object(layer, "run_enhanced_unit_tests", must_not_run), \
                    patch.object(layer, "print_status_result", lambda label, passed, text: passed):
                self.assertTrue(layer.test_enhanced_unit_tests())  # no enhanced/: the Legacy checkout
                enhanced.mkdir()
                self.assertFalse(layer.test_enhanced_unit_tests())  # the folder is there and holds no test


class FormatTest(unittest.TestCase):
    """A profile file of another format is regenerable, one that is not a profile file is refused, and a plugin folder is checked whole."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_file_of_older_format_still_names_its_banks_and_is_not_foreign(self):
        (self.root / "VToonTrace_profiles.bin").write_bytes(profile_bytes((1, 2), fields=sync.PROFILE_FIELDS - 1, own_layout=True))  # an older builder's layout
        with patch.object(sync, "HISTORICAL_LAYOUTS", ((sync.PROFILE_FIELDS - 1, sync.PROFILE_SLOTS),)):  # one this builder knows the history of
            self.check_older_format()

    def check_older_format(self):
        found = sync.installed_runtime(self.root)
        self.assertEqual(found["ids"], {1, 2})
        self.assertTrue(found["format"])
        self.assertEqual(found["unreadable"], "")
        sync.check_covered(self.root, ["player_zero", "player_one"], {"player_zero": 1, "player_one": 2})  # a rebuild goes ahead
        with self.assertRaises(sync.RuntimeRefused):
            sync.check_covered(self.root, ["player_zero"], {"player_zero": 1})  # and the banks are still protected

    def test_file_that_is_not_profile_file_at_all_is_refused_with_the_reason(self):
        (self.root / "VToonTrace_profiles.bin").write_bytes(b"not a profile file" * 10)
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.check_covered(self.root, ["player_zero"], {"player_zero": 1})
        self.assertIn("magic", caught.exception.values["reason"])

    def test_the_names_of_the_view_count_as_installed_avatars(self):
        (self.root / "GTAVView.ini").write_text("[player_zero]\nx = 1\n\n  [ig_stranger]\nx = 2\n", "utf-8")
        self.assertEqual(sync.installed_runtime(self.root)["models"], {"player_zero", "ig_stranger"})
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.check_covered(self.root, ["player_zero"])
        self.assertIn("ig_stranger", caught.exception.values["names"])

    def test_row_whose_index_count_is_not_in_the_list_can_never_get_drawn(self):
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.parse_draw_filter("12\nvtoon-forward\n24 64 1280\n", "ig_denise")
        self.assertIn("not in the list of counts", caught.exception.values["reason"])
        sync.parse_draw_filter("12\n24\nvtoon-forward\n24 64 1280\n12 72 720\n")

    def test_the_limits_of_the_plugin_are_these_numbers(self):
        """The limits are written here as numbers, not taken from the constants they test: 256 index counts, 1024 geometries, 16 avatars."""
        counts = "\n".join(str(number) for number in range(1, 257)) + "\nvtoon-forward\n1 72 72\n"
        sync.merge_draw_filters([counts])  # 256 fit
        with self.assertRaises(sync.RuntimeRefused):
            sync.merge_draw_filters([counts.replace("\nvtoon-forward", "\n257\nvtoon-forward")])  # 257 do not
        rows = lambda amount: "1\nvtoon-forward\n" + "\n".join(f"1 72 {72 * (index + 1)}" for index in range(amount)) + "\n"
        sync.merge_draw_filters([rows(1024)])
        with self.assertRaises(sync.RuntimeRefused):
            sync.merge_draw_filters([rows(1025)])
        self.assertEqual((sync.MAX_COUNTS, sync.MAX_GEOMETRIES, sync.MAX_AVATARS), (256, 1024, 16))

    def test_manifest_that_is_not_object_is_refused_not_traceback(self):
        plugins = self.root / "plugins"
        plugins.mkdir()
        for name in sync.PLUGINS:
            (plugins / name).write_bytes(b"x")
        for bad in ('{"format": {}, "files": []}', '{"format": [], "files": {}}', "[]", '{"format": {}, "files": {"VToonTrace.asi": 5}}'):
            (plugins / sync.PLUGIN_MANIFEST).write_text(bad)
            with self.subTest(bad), self.assertRaises(sync.RuntimeRefused):
                sync.check_plugins(plugins)

    def test_plugin_that_the_manifest_lists_and_is_missing_is_refused(self):
        plugins = self.root / "plugins"
        plugins.mkdir()
        (plugins / "VToonTrace.asi").write_bytes(b"x")
        (plugins / sync.PLUGIN_MANIFEST).write_text(json.dumps({
            "format": {"magic": sync.PROFILE_MAGIC, "fields": sync.PROFILE_FIELDS, "slots": sync.PROFILE_SLOTS, "max_banks": sync.MAX_AVATARS},
            "files": {"VToonTrace.asi": {"sha256": sync.digest(plugins / "VToonTrace.asi")}, "GTAVPhysBones.asi": {"sha256": "0"}}}))
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.check_plugins(plugins)
        self.assertIn("GTAVPhysBones.asi", caught.exception.values["name"])

    def test_sections_headers_that_the_plugin_reads_are_read_here_and_broken_ones_do_not_crash(self):
        text = "[General]\ntarget_ped_model = player_zero\n  [Chain_0]\nmodel = player_zero\n[Chain_1\nmodel = player_zero\n[]\n[Chain_2]\nmodel = player_one\n"
        header, general, body = sync.split_physbones(text)
        self.assertEqual(len(body["Chain"]), 2)  # the indented header counts; `[Chain_1` with no closing bracket is plain text of the section before
        self.assertEqual(len(body["Other"]), 1)  # `[]` is a section of no kind
        stripped = sync.strip_physbones(text, {"player_zero"})
        self.assertNotIn("player_zero", stripped)  # the indented chain of player_zero went, and the other chain moved up to [Chain_0]
        self.assertIn("model = player_one", stripped)
        self.assertEqual(sync.split_view("[player_zero]\nx = 1\n[\n[]\n"), [("player_zero", "[player_zero]\nx = 1\n[\n"), ("", "[]\n")])

    def test_what_the_user_saved_in_the_system_code_page_is_written_back_the_same_way(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "GTAVPhysBones.ini"
            path.write_bytes("; caf\xe9\n[General]\ntarget_ped_model = player_zero,player_one\n[Chain_0]\nmodel = player_zero\n".encode("latin-1"))
            sync.strip_peds(folder, {"player_zero"})
            self.assertIn("caf\xe9".encode("latin-1"), path.read_bytes())  # not turned into two UTF-8 bytes
            self.assertNotIn(b"\xc3\xa9", path.read_bytes())
            self.assertEqual(sync.encode_like("é", "latin-1"), b"\xe9")
            self.assertEqual(sync.encode_like("\u3042", "latin-1"), "\u3042".encode("utf-8"))  # what does not fit goes as UTF-8


class GeneratedOutputTest(unittest.TestCase):
    def setUp(self):
        sync_test.small_panels(self)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def outputs(self, ids=(1, 2), fur=0, header_fur=None, rewrite=None, blobs_for=None):
        """The files a generator leaves for `ids` (the header describes `blobs_for` avatars' worth of data: default, the same); `rewrite`
        {source name: bytes} changes a file AFTER the header was written, as a generator that does not keep its word would."""
        blobs = sync_test.make_blobs(len(ids) if blobs_for is None else blobs_for, fur)
        for name, data in blobs.items():
            (self.root / name).write_bytes(data)
        sync_test.write_profiles(self.root / "vtoon_profiles.bin", list(ids), fur=header_fur, blobs=blobs)
        for name, data in (rewrite or {}).items():
            (self.root / name).write_bytes(data)
        files = {target: self.root / source for source, target in sync.DATA_FILES.items()}
        files["VToonTrace_profiles.bin"] = self.root / "vtoon_profiles.bin"
        if fur:
            files[sync.FUR_FILE[1]] = self.root / "vtoon_fur.bin"
        return files

    def refused(self, outputs, ids):
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.check_generated(outputs, ids)
        return caught.exception.values["reason"]

    def test_what_matches_the_profile_file_passes(self):
        sync.check_generated(self.outputs(), {"a": 1, "b": 2})
        sync.check_generated(self.outputs(fur=100), {"a": 1, "b": 2})

    def test_profile_file_for_other_avatars_than_the_build_is_refused(self):
        self.assertIn("ids", self.refused(self.outputs(ids=(1, 31)), {"a": 1, "b": 2}))

    def test_data_file_of_another_size_than_the_header_says_is_refused(self):
        self.assertIn("VToonTrace_bump2nd.bin", self.refused(self.outputs(rewrite={"vtoon_bump2nd.bin": b"x" * 99}), {"a": 1, "b": 2}))

    def test_data_file_that_does_not_belong_with_the_profile_file_is_refused_by_its_crc(self):
        """The ASI checks the CRC-32 of the four files: the same size with other bytes does not belong."""
        reason = self.refused(self.outputs(rewrite={"vtoon_normal.bin": b"y" * 100}), {"a": 1, "b": 2})
        self.assertIn("VToonTrace_normal.bin", reason)
        self.assertIn("CRC", reason)

    def test_panels_of_the_wrong_number_of_banks_are_refused(self):
        """The ASI wants exactly one bank of panels per avatar, whatever the header says about their size."""
        self.assertIn("panels", self.refused(self.outputs(blobs_for=1), {"a": 1, "b": 2}))

    def test_fur_file_the_header_does_not_describe_is_refused(self):
        self.assertIn("fur", self.refused(self.outputs(fur=100, header_fur=0), {"a": 1, "b": 2}))
        outputs = self.outputs(fur=100)
        del outputs[sync.FUR_FILE[1]]
        self.assertIn("fur", self.refused(outputs, {"a": 1, "b": 2}))
        self.assertIn("fur", self.refused(self.outputs(fur=100, rewrite={"vtoon_fur.bin": b"z" * 100}), {"a": 1, "b": 2}))  # the size and the CRC of the fur

    def test_profile_file_the_plugin_would_refuse_is_refused_before_item_is_published(self):
        outputs = self.outputs()
        outputs["VToonTrace_profiles.bin"].write_bytes(profile_bytes((1, 2), magic=0))
        self.assertIn("magic", self.refused(outputs, {"a": 1, "b": 2}))

    def test_generator_that_made_no_profile_file_is_refused(self):
        outputs = self.outputs()
        del outputs["VToonTrace_profiles.bin"]
        self.assertIn("no VToonTrace_profiles.bin", self.refused(outputs, {"a": 1}))


class HardeningTest(PlanFixture):
    def setUp(self):
        super().setUp()
        enter = self.patches.enter_context
        enter(patch.object(replacement, "avatar_inputs", lambda ped, packages=None, atlas_slot=None: {}))  # no real avatar files in these
        enter(patch.object(replacement, "body_name", lambda ped, packages=None: "uppr_000_u.ydd"))

    def test_the_game_open_stops_the_replace_before_the_checks_of_the_data(self):
        with patch.object(replacement, "game_is_running", return_value=True):
            text = self.refused(replacement.replace_peds, ["player_zero"], packages=self.packages("player_zero"), dry=False)
        self.assertIn("GTA V Enhanced", text)

    def test_mods_folder_that_is_copy_stops_replace_before_anything_else(self):
        self.make_package("ig_denise", draw_filter=False)
        with patch.object(replacement, "MODS", self.game / "mods_test"), patch.object(replacement, "game_is_running", return_value=False), \
                patch.object(replacement, "find_dlc_overrides", return_value={}), patch.object(replacement, "rage", side_effect=AssertionError("converting")):
            text = self.refused(replacement.replace_peds, ["ig_denise"], packages=self.packages("ig_denise"))
        self.assertIn("VRC2GTAV_ENHANCED_RUNTIME_DIR", text)  # and not for another reason

    def test_the_room_of_the_data_files_is_counted_in_build_over_installed_avatars(self):
        self.install("player_zero")
        self.make_package("player_zero")
        self.make_package("ig_denise", draw_filter=False)
        seen = {}
        with patch.object(replacement, "game_is_running", return_value=False), patch.object(replacement, "find_dlc_overrides", return_value={}), \
                patch.object(replacement, "check_room_for_batch", lambda *args, **kwargs: seen.update(args=args)), \
                patch.object(replacement, "rage", side_effect=SystemExit(7)), patch.object(replacement, "build_dummy_texture"), \
                patch.dict(os.environ, {"VRC2GTAV_WORK_DIR": str(self.root / "work")}), contextlib.redirect_stdout(StringIO()):
            with self.assertRaises(SystemExit):
                replacement.replace_peds(["ig_denise"], packages=self.packages("ig_denise"))
        self.assertGreater(seen["args"][4], 0)  # `regenerate`: the files describe the avatars installed already, too

    def test_the_search_of_the_dlc_packs_is_made_again_when_pack_changes(self):
        pack = self.game / "update" / "x64" / "dlcpacks" / "pack_a" / "dlc.rpf"
        pack.parent.mkdir(parents=True)
        pack.write_bytes(b"ONE")
        replacement._dlc_cache.clear()
        self.addCleanup(replacement._dlc_cache.clear)
        result = type("Result", (), {"returncode": 0, "stdout": "", "stderr": ""})()
        with patch.object(replacement.subprocess, "run", return_value=result) as runner:
            replacement.find_dlc_overrides(["player_two"])
            replacement.find_dlc_overrides(["player_two"])
            self.assertEqual(runner.call_count, 2)  # one search for the folder and one for the loose fragment, made once
            pack.write_bytes(b"A LONGER VERSION")  # a pack changed during a long build
            replacement.find_dlc_overrides(["player_two"])
            self.assertEqual(runner.call_count, 4)

    def test_package_whose_fingerprint_cannot_get_made_is_refused_not_given_the_old_one(self):
        self.install("ig_denise")
        self.fingerprints.pop("ig_denise")  # the fixture raises KeyError for it, as the real one raises for a package without a profile export
        with patch.object(sync, "package_fingerprint", side_effect=FileNotFoundError("Missing VToon export")):
            text = self.refused(replacement.fingerprints_of, ["ig_denise"], self.packages("ig_denise"))
        self.assertIn("Missing VToon export", text)

    def test_early_check_refuses_banks_that_the_new_avatars_cannot_explain(self):
        """Audit 57 (9): five banks installed by hand and one new avatar: it cannot be the owner of all five, and the Unity export is not worth it."""
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [1, 2, 3, 4, 5])
        text = self.refused(replacement.precheck_runtime, None, ["ig_denise"], "early")
        self.assertIn("char id", text)
        replacement.precheck_runtime(None, ["player_zero", "player_one", "player_two", "ig_amandatownley", "ig_denise"], "early")  # five newcomers could

    def test_archive_deleted_by_hand_leaves_the_data_with_the_next_build(self):
        """Audit 57 (2): `x64v.rpf` gone, the data still hold the protagonists: building a story ped must not be refused for them."""
        self.install("player_zero", "ig_denise")
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [self.char_ids["player_zero"], self.char_ids["ig_denise"]])
        (self.mods / "x64v.rpf").unlink()
        self.make_package("ig_denise")
        with contextlib.redirect_stdout(StringIO()):
            entries = replacement.precheck_runtime(self.packages("ig_denise"), ["ig_denise"], "final")
        self.assertEqual([ped for ped, _folder in entries], ["ig_denise"])  # the protagonist is not asked for, and its bank may leave

    def test_the_forgotten_avatars_are_told_once_not_at_every_look(self):
        self.install("player_zero")
        (self.mods / "x64v.rpf").unlink()
        with contextlib.redirect_stdout(self.output):
            replacement.installed_registry()
            replacement.installed_registry()
            replacement.leaving_peds()
        self.assertEqual(self.output.getvalue().count("player_zero"), 1)

    def test_work_folders_of_operations_that_are_over_are_cleared_and_nothing_else_is_touched(self):
        base = replacement.WORK
        dead, alive, mine, other = base / "run_999999991", base / f"run_{os.getpid()}", base / "keepsake", base / "run_notanumber"
        unmarked = base / "run_999999992"  # a folder of the user's that looks like a run of ours: it has not the builder's mark
        for folder in (dead, alive, mine, other, unmarked):
            folder.mkdir(parents=True)
            (folder / "big.bin").write_bytes(b"x")
            if folder not in (mine, other, unmarked):
                (folder / sync.OWNER_MARK).write_text("1")
        with patch.object(replacement, "process_alive", lambda pid: pid == os.getpid()):
            replacement.clear_work()
        self.assertTrue(unmarked.exists())  # Codex 59 (17): not ours, not removed
        self.assertFalse(dead.exists())  # the run of a process that is gone
        self.assertTrue(alive.exists())  # a run that is going on is never touched
        self.assertTrue(mine.exists())  # nor is anything that is not a run folder of ours
        self.assertTrue(other.exists())
        with patch.dict(os.environ, {"VRC2GTAV_KEEP_WORK": "1"}), patch.object(replacement, "process_alive", lambda pid: False):
            dead.mkdir()
            (dead / sync.OWNER_MARK).write_text("1")
            replacement.clear_work()
            self.assertTrue(dead.exists())  # kept for a look when asked

    def test_operation_has_work_folder_of_its_own_and_removes_only_that_one(self):
        base = replacement.WORK
        other = base / "run_424242"
        other.mkdir(parents=True)
        (other / "extraction.bin").write_bytes(b"x")
        with patch.object(replacement, "process_alive", lambda pid: True):  # the other operation is alive
            with replacement.operation() as folder:
                self.assertEqual(folder, base / f"run_{os.getpid()}")
                self.assertEqual(replacement.WORK, folder)  # the code of the operation works in it
                folder.mkdir(parents=True, exist_ok=True)
                (folder / "mine.bin").write_bytes(b"x")
        self.assertEqual(replacement.WORK, base)
        self.assertFalse((base / f"run_{os.getpid()}").exists())
        self.assertTrue((other / "extraction.bin").is_file())  # the other operation's work was never touched

    def test_second_operation_on_the_same_mods_folder_is_refused_while_the_first_runs(self):
        with replacement.operation():
            with patch.object(replacement, "process_alive", lambda pid: True), patch.object(os, "getpid", lambda: 31337):
                text = self.refused(replacement.take_lock)
        self.assertIn("process", text)
        replacement.release_lock(replacement.take_lock())  # the first one released it when it ended: it is free

    def test_the_lock_of_process_that_is_gone_is_taken_over(self):
        replacement.MODS.mkdir(parents=True, exist_ok=True)
        (replacement.MODS / replacement.LOCK_NAME).write_text(json.dumps({"pid": 999999991, "since": "yesterday"}))
        with patch.object(replacement, "process_alive", lambda pid: False):
            with replacement.operation():
                holder = json.loads((replacement.MODS / replacement.LOCK_NAME).read_text())
                self.assertEqual(holder["pid"], os.getpid())
        (replacement.MODS / replacement.LOCK_NAME).write_text("not json")
        with replacement.operation():  # a lock that cannot be read belongs to nobody
            pass

    def test_the_preflight_counts_the_backups_of_its_own_run(self):
        events = []
        with patch.object(replacement, "check_game_closed"), patch.object(replacement, "check_runtime_root"), patch.object(replacement, "check_registered_archives"), \
                patch.object(replacement, "precheck_runtime"), patch.object(replacement, "find_dlc_overrides", return_value={}), \
                patch.object(replacement, "check_room_for_batch", lambda *args, **kwargs: events.append(deploy_pinned())):
            from enhanced.replace_avatar import deploy_safety_helper as helper

            def deploy_pinned():
                return helper.is_operation_pinned()

            replacement.early_preflight(None, ["player_zero"])
        self.assertEqual(events, [True])  # a session left by an earlier run in the process is not what it looks at
        self.assertFalse(replacement.deploy_safety_helper.is_operation_pinned())


class FingerprintMigrationTest(unittest.TestCase):
    def setUp(self):
        try:
            sync.profile_module()
        except ImportError:
            self.skipTest("the profile generator needs Pillow")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.avatar = Path(folder.name) / "npcs" / "player_zero"

    def write(self, relative, text):
        path = self.avatar / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, "utf-8")

    def package(self, ini="[Char_1]\n"):
        self.write("3_textures_gtav/atlas_manifest.json", "{}")
        self.write("3_textures_gtav/GTAVVToon.ini", ini)
        self.write("3_textures_gtav/vtoon_profiles/vtoon_lut_player_zero.png", "LUT")
        self.write("5_rpf_package/VToonTrace.txt", GOOD)

    def test_registry_written_by_the_first_algorithm_still_recognises_its_package(self):
        self.package()
        old = sync.legacy_fingerprint(self.avatar)
        self.assertFalse(old.startswith(sync.FINGERPRINT_VERSION))
        self.assertTrue(sync.same_package(self.avatar, old))  # not "the package changed"
        self.assertTrue(sync.package_fingerprint(self.avatar).startswith(sync.FINGERPRINT_VERSION))
        self.assertTrue(sync.same_package(self.avatar, sync.package_fingerprint(self.avatar)))
        self.write("5_rpf_package/VToonTrace.txt", GOOD.replace("7116", "7117"))
        self.assertFalse(sync.same_package(self.avatar, old))  # and a package that did change is still noticed

    def test_images_the_ini_names_outside_the_masks_folder_are_part_of_the_package(self):
        self.package("[Char_1]\nbump2nd_png = extras/strip.png\nemis_png = extras/glow.png\n")
        self.write("3_textures_gtav/extras/strip.png", "STRIP ONE")
        self.write("3_textures_gtav/extras/glow.png", "GLOW ONE")
        before = sync.package_fingerprint(self.avatar)
        self.write("3_textures_gtav/extras/strip.png", "STRIP TWO")
        second = sync.package_fingerprint(self.avatar)
        self.assertNotEqual(second, before)  # not in vtoon_profiles/: only the ini's own mention can catch it
        self.write("3_textures_gtav/extras/glow.png", "GLOW TWO")
        self.assertNotEqual(sync.package_fingerprint(self.avatar), second)


    def test_the_files_of_the_animator_bundle_are_part_of_the_package(self):
        self.package()
        before = sync.package_fingerprint(self.avatar)
        self.write("5_rpf_package/animator_runtime/animator_manifest.json", "{}")
        self.write("5_rpf_package/animator_runtime/u2r_morph.bin", "MORPH ONE")
        with_bundle = sync.package_fingerprint(self.avatar)
        self.assertNotEqual(with_bundle, before)  # a package that only got an Animator is another package (audit 66: Opus 5, agy 11, Codex 12)
        self.write("5_rpf_package/animator_runtime/u2r_morph.bin", "MORPH TWO")
        self.assertNotEqual(sync.package_fingerprint(self.avatar), with_bundle)  # nor a change of one of its files goes unnoticed

    def test_fingerprint_recorded_before_the_animator_was_counted_still_names_its_package(self):
        self.package()
        self.write("5_rpf_package/animator_runtime/animator_manifest.json", "{}")
        old = sync.package_fingerprint(self.avatar, with_animator=False)
        self.assertTrue(old.startswith(sync.OLD_FINGERPRINT_VERSION))
        self.assertNotEqual(sync.OLD_FINGERPRINT_VERSION, sync.FINGERPRINT_VERSION)
        self.assertTrue(sync.package_fingerprint(self.avatar).startswith(sync.FINGERPRINT_VERSION))
        self.assertTrue(sync.same_package(self.avatar, old))  # not "the package changed" for every avatar of the registries written before
        self.write("5_rpf_package/VToonTrace.txt", GOOD.replace("7116", "7117"))
        self.assertFalse(sync.same_package(self.avatar, old))  # and a package that did change is still noticed

    def test_animator_added_after_the_package_was_recorded_is_noticed(self):
        # audit 66 final (Opus 6, Codex 5): the current version has its own prefix, so a package recorded with no Animator is not the same once it gets one
        self.package()
        recorded = sync.package_fingerprint(self.avatar)
        self.assertTrue(sync.same_package(self.avatar, recorded))
        self.write("5_rpf_package/animator_runtime/animator_manifest.json", "{}")
        self.assertFalse(sync.same_package(self.avatar, recorded))

    def test_folder_of_the_animator_that_fails_to_list_is_not_taken_for_the_folder_without_files(self):
        self.package()
        self.write("5_rpf_package/animator_runtime/animator_manifest.json", "{}")
        with_files = sync.package_fingerprint(self.avatar)
        with patch.object(sync.os, "walk", side_effect=OSError("locked")):
            unreadable = sync.package_fingerprint(self.avatar)
        self.assertNotEqual(unreadable, with_files)
        self.assertNotEqual(unreadable, sync.package_fingerprint(self.avatar, with_animator=False).replace(sync.OLD_FINGERPRINT_VERSION, sync.FINGERPRINT_VERSION))

    def test_folder_that_fails_to_list_raises_instead_of_looking_empty(self):
        # audit 66 final (Codex 4, third round): Path.rglob swallows the error of one subfolder; the walk must say it
        root = self.avatar / "5_rpf_package" / "animator_runtime"
        (root / "audio").mkdir(parents=True)
        (root / "audio" / "hit.wav").write_bytes(b"sound")
        (root / "animator_manifest.json").write_text("{}")
        real = os.scandir

        def deny(path=None):
            if str(path).endswith("audio"):
                raise PermissionError("denied")
            return real(path)

        with patch("os.scandir", deny):
            with self.assertRaises(OSError):
                sync.walk_files(root)
        self.assertEqual(sorted(path.name for path in sync.walk_files(root)), ["animator_manifest.json", "hit.wav"])

    def test_fingerprint_hashes_big_files_in_blocks_with_the_same_digest(self):
        self.package()
        self.write("5_rpf_package/animator_runtime/animator_manifest.json", "{}")
        (self.avatar / "5_rpf_package" / "animator_runtime" / "u2r_gen9_vertices.bin").write_bytes(bytes(range(256)) * 20000)  # five blocks of a megabyte are not needed: one is
        whole = hashlib.sha256()
        whole.update((self.avatar / "5_rpf_package" / "animator_runtime" / "u2r_gen9_vertices.bin").read_bytes())
        blocks = hashlib.sha256()
        sync.feed_file(blocks, self.avatar / "5_rpf_package" / "animator_runtime" / "u2r_gen9_vertices.bin")
        self.assertEqual(blocks.hexdigest(), whole.hexdigest())
        missing = hashlib.sha256()
        sync.feed_file(missing, self.avatar / "nothing.bin")
        self.assertEqual(missing.hexdigest(), hashlib.sha256(b"<missing>").hexdigest())


class SharedMeshKeysTest(unittest.TestCase):
    """Two installed avatars that hold a mesh with the same key are written for neither: the install says which (audit 66 final, Opus 1)."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def install(self, ped, meshes):
        sidecar = sync.sidecar_module()
        target = self.root / sync.BUNDLE_DIR / ped
        target.mkdir(parents=True)
        (target / "u2r_gen9_vertices.bin").write_bytes(sidecar.pack([sidecar.SidecarMesh(indices, 72, [0] * count, bytes(count * 72)) for indices, count in meshes]))

    def test_keys_in_two_installed_sidecars_are_found_with_the_names(self):
        self.install("ig_molly", [(57999, 100), (3, 3)])
        self.install("ig_patricia", [(57999, 100), (5, 5)])
        self.install("ig_chef", [(7, 7)])
        self.assertEqual(sync.shared_mesh_keys(self.root), {(57999, 72, 7200): ["ig_molly", "ig_patricia"]})

    def test_install_says_which_avatars_share_the_key(self):
        self.install("ig_molly", [(57999, 100)])
        self.install("ig_patricia", [(57999, 100)])
        heard, warned = [], []
        sync.publish_bundles(self.root, [], warn=lambda name, text: warned.append(text), notes=heard.append)
        self.assertEqual(len(heard), 1)
        self.assertIn("ig_molly, ig_patricia", heard[0])
        self.assertEqual(warned, [])  # `warn` is the one that says "delete the old copy by hand": it never hears of keys or of the M2 (audit 66 final, Opus 2)

    def test_install_says_when_the_ini_turns_the_m2_off_for_avatars_converted_for_the_m2(self):
        sidecar = sync.sidecar_module()
        package = self.root / "package"
        runtime = package / "5_rpf_package" / "animator_runtime"
        runtime.mkdir(parents=True)
        (runtime / "animator_manifest.json").write_text("{}")
        (runtime / "u2r_gen9_vertices.bin").write_bytes(sidecar.pack([sidecar.SidecarMesh(1, 72, [0], bytes(72))]))
        (self.root / "VToonTrace.ini").write_text("[Global]\nu2r_host = 0\nm2_morph = 0 ; the old default\nm2_cloth = 1\n")
        heard, warned = [], []
        sync.publish_bundles(self.root, [("ig_molly", package)], warn=lambda name, text: warned.append(text), notes=heard.append)
        words = [text for text in heard if text.startswith("VToonTrace.ini")]
        self.assertEqual(len(words), 1)
        self.assertIn("u2r_host and m2_morph = 0", words[0])
        self.assertIn("U2R_RUNTIME_POSE=0", words[0])
        self.assertEqual(warned, [])
        (self.root / "VToonTrace.ini").write_text("[Global]\nu2r_host = 1\nm2_morph = 1\n")
        heard.clear()
        sync.publish_bundles(self.root, [("ig_molly", package)], warn=lambda name, text: warned.append(text), notes=heard.append)
        self.assertEqual([text for text in heard if text.startswith("VToonTrace.ini")], [])  # both on: nothing to say

    def test_package_without_any_sidecar_that_carries_the_key_of_the_installed_bundle_is_named(self):
        # audit 66 final (Opus 1, third round): the plugin cannot see a mesh of an avatar with no sidecar, and writes the vertices of the bundle over it
        self.install("ig_patricia", [(57999, 100)])
        package = self.root / "package_molly"
        (package / "5_rpf_package").mkdir(parents=True)
        (package / "5_rpf_package" / "mesh_keys.txt").write_text("57999 72 7200\n3 72 216\n")
        heard = []
        sync.publish_bundles(self.root, [("ig_molly", package)], notes=heard.append)
        self.assertEqual(len(heard), 1)
        self.assertIn("ig_molly (not in its Animator sidecar)", heard[0])
        self.assertIn("ig_patricia", heard[0])
        self.assertIn("57999/72/7200", heard[0])

    def test_package_with_the_sidecar_whose_other_mesh_has_the_key_of_another_bundle_is_named(self):
        # audit 66 final (Opus 6, fourth round): a mesh left out of its own sidecar is not covered by the comparison of the sidecars
        self.install("ig_patricia", [(57999, 100)])
        sidecar = sync.sidecar_module()
        package = self.root / "package_molly"
        runtime = package / "5_rpf_package" / "animator_runtime"
        runtime.mkdir(parents=True)
        (runtime / "animator_manifest.json").write_text("{}")
        (runtime / "u2r_gen9_vertices.bin").write_bytes(sidecar.pack([sidecar.SidecarMesh(5, 72, [0] * 4, bytes(4 * 72))]))
        (package / "5_rpf_package" / "mesh_keys.txt").write_text("5 72 288\n57999 72 7200\n")  # the second mesh is not in the sidecar
        heard = []
        sync.publish_bundles(self.root, [("ig_molly", package)], notes=heard.append)
        self.assertEqual(len([text for text in heard if "57999/72/7200" in text]), 1)

    def test_installed_package_converted_before_the_list_of_keys_existed_is_named(self):
        self.install("ig_patricia", [(57999, 100)])
        parent = self.root / "npcs"
        package = parent / "ig_molly"
        (package / "5_rpf_package").mkdir(parents=True)
        old = parent / "ig_chef"
        (old / "5_rpf_package").mkdir(parents=True)  # no sidecar, no list of keys: converted by an older version
        heard = []
        sync.publish_bundles(self.root, [("ig_molly", package)], notes=heard.append, installed={"ig_molly", "ig_chef"})
        self.assertEqual(len([text for text in heard if text.startswith("ig_chef was converted before")]), 1)

    def test_package_whose_keys_are_only_in_its_draw_filter_is_named_too(self):
        self.install("ig_patricia", [(57999, 100)])
        package = self.root / "package_molly"
        (package / "5_rpf_package").mkdir(parents=True)
        (package / "5_rpf_package" / "VToonTrace.txt").write_text(GOOD.replace("7116 72 7200", "57999 72 7200").replace("7116\n", "57999\n"))
        heard = []
        sync.publish_bundles(self.root, [("ig_molly", package)], notes=heard.append)
        self.assertEqual(len(heard), 1)
        self.assertIn("57999/72/7200", heard[0])

    def test_the_installer_hands_the_notes_to_the_console_and_not_to_the_cleanup_warning(self):
        text = (Path(__file__).resolve().parent / "replace_avatar.py").read_text(encoding="utf-8")
        self.assertIn("notes=note, installed=installed)", text)  # the install
        self.assertIn('notes=lambda text: print(f"[Animator] {text}", flush=True))', text)  # the restore
        self.assertNotIn("*bundle_problems", text)  # the problems of a bundle are not handed to the warning that says to delete files by hand (Codex 4, fourth round)

    def test_reader_of_the_sidecar_is_found_when_nothing_imported_the_module_before(self):
        # the builder reaches publish_bundles with the reader not imported yet: its dataclass needs the module to be in sys.modules (found by the suite, not by the unit test)
        self.install("ig_molly", [(57999, 100)])
        self.install("ig_patricia", [(57999, 100)])
        with patch.dict(sys.modules):
            sys.modules.pop("u2r_gen9_sidecar", None)
            self.assertEqual(sorted(sum(sync.shared_mesh_keys(self.root).values(), [])), ["ig_molly", "ig_patricia"])
            self.assertIn("u2r_gen9_sidecar", sys.modules)

    def test_keys_of_the_ini_that_belong_to_another_section_do_not_count(self):
        (self.root / "VToonTrace.ini").write_text("[Other]\nm2_morph = 0\nu2r_host = 0\n[Global]\nm2_morph = 1\nu2r_host = 1\n")
        self.assertEqual(sync.m2_keys_off(self.root), [])
        (self.root / "VToonTrace.ini").write_text("[Other]\nm2_morph = 1\n[Global]\nm2_morph = 0\n")
        self.assertEqual(sync.m2_keys_off(self.root), ["m2_morph"])

    def test_no_shared_key_no_word(self):
        self.install("ig_molly", [(1, 1)])
        self.install("ig_patricia", [(2, 2)])
        heard = []
        sync.publish_bundles(self.root, [], warn=lambda name, text: heard.append(text))
        self.assertEqual(heard, [])


class NeutralPackageTest(unittest.TestCase):
    """The diagnostic shader is compiled against a neutral package, so the committed plugin carries the numbers of no avatar."""

    def test_the_generator_accepts_the_neutral_package_and_the_numbers_are_the_neutral_ones(self):
        try:
            generator = sync.profile_module()
        except ImportError:
            self.skipTest("the profile generator needs Pillow")
        sys.path.insert(0, str(Path(__file__).resolve().parent / "vtoon"))
        try:
            import neutral_package
        finally:
            sys.path.pop(0)
        with tempfile.TemporaryDirectory() as folder:
            neutral_package.write(folder)
            hlsli = generator.generate(Path(folder), neutral_package.PED)
        self.assertIn("vtoonCharacterId = 1u", hlsli)
        self.assertIn("vtoonMainBumpiness = 0.0000000", hlsli)  # no normal map
        self.assertIn("vtoonHasBump2nd = 0", hlsli)

    def test_the_build_script_uses_item_when_no_package_is_named(self):
        text = (Path(__file__).resolve().parent / "vtoon" / "build_trace.bat").read_text("ascii", errors="replace")
        self.assertIn("neutral_package.py", text)
        self.assertNotIn("npcs\\player_zero", text)  # no avatar of the builder folder is assumed any more


if __name__ == "__main__":
    unittest.main()
