"""What the mutations of the Codex audit 59 changed without a test noticing, and the stamp when the sources move while a plugin is compiled."""

import contextlib
import errno
import os
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from enhanced import replace_avatar as replacement
from enhanced import runtime_sync as sync
from enhanced import test_runtime_sync as sync_test
from enhanced.test_runtime_recovery import RecoveryFixture

REAL_PANEL_BANK_BYTES = sync.PANEL_BANK_BYTES  # before the fixtures make it small


class SurvivorsOfAuditTest(RecoveryFixture):
    def test_the_registry_learns_the_current_fingerprint_of_avatar_registered_by_older_algorithm(self):
        self.make_package("ig_denise", fingerprint="v2:now")
        self.install("ig_denise")
        replacement.remember(["ig_denise"], fingerprints={"ig_denise": "an older algorithm's fingerprint"}, ids={"ig_denise": None})
        replacement.learn_registry([("ig_denise", self.npcs / "ig_denise")])
        self.assertEqual(replacement.registry()["ig_denise"], "v2:now")
        self.assertEqual(replacement.registered_ids()["ig_denise"], self.char_ids["ig_denise"])

    def test_avatar_whose_installation_did_not_finish_learns_nothing(self):
        self.make_package("ig_denise", fingerprint="v2:now")
        self.install("ig_denise")
        replacement.remember(["ig_denise"], fingerprints={"ig_denise": None}, installing=True)
        replacement.learn_registry([("ig_denise", self.npcs / "ig_denise")])
        self.assertIsNone(replacement.registry()["ig_denise"])

    def test_the_fallback_that_strips_the_chains_tells_what_item_could_not_clean_up(self):
        def stripping(root, peds, replace=None, warn=None):
            warn("GTAVPhysBones.ini.old", OSError("locked"))
            return ["GTAVPhysBones.ini"]

        with patch.object(sync, "strip_peds", stripping), contextlib.redirect_stdout(self.output):
            self.assertEqual(replacement.runtime_after_restore(["player_zero"]), 0)  # nothing is registered: the fallback is what runs
        self.assertIn("GTAVPhysBones.ini.old", self.output.getvalue())

    def test_restore_whose_data_cannot_get_confirmed_with_avatars_still_installed_is_failure(self):
        self.make_package("ig_denise")
        self.install("ig_denise", "player_zero")
        replacement.remember(["player_zero"], leaving=True)
        with patch.object(replacement, "confirm_runtime", side_effect=OSError("disk full")), patch.object(replacement, "runtime_generator", self.generator), \
                contextlib.redirect_stdout(self.output):
            self.assertEqual(replacement.runtime_after_restore([]), 1)
        self.assertIn("registry could not be written", self.output.getvalue())

    def test_the_plugins_the_builder_is_distributed_with_need_their_manifest_before_the_build_and_before_the_restore(self):
        self.plugins.mkdir()
        self.make_package("ig_denise")
        self.install("ig_denise", "player_zero")
        replacement.remember(["player_zero"], leaving=True)
        with patch.object(replacement, "DEFAULT_PLUGIN_DIR", self.plugins):
            for stage in ("start", "final"):
                with self.subTest(stage=stage):
                    self.output.truncate(0), self.output.seek(0)
                    self.assertIn("plugins.json", self.refused(replacement.precheck_runtime, self.packages("ig_denise"), ["ig_denise"], stage))
            self.output.truncate(0), self.output.seek(0)
            with patch.object(replacement, "runtime_generator", self.generator), contextlib.redirect_stdout(self.output):
                replacement.runtime_after_restore([])
        self.assertIn("plugins.json", self.output.getvalue())  # the restore did not publish data with plugins nobody vouched for: it said why

    def test_the_retention_variable_of_the_backups_is_not_left_behind_when_item_was_not_there(self):
        (self.mods / "x64e.rpf").write_bytes(b"A")
        with patch.dict(os.environ), contextlib.redirect_stdout(self.output):
            os.environ.pop("VRC2GTAV_BACKUP_KEEP", None)
            replacement.save_backups([self.mods / "x64e.rpf"])
            self.assertNotIn("VRC2GTAV_BACKUP_KEEP", os.environ)

    def test_the_answers_of_the_system_to_lock_tell_busy_lock_from_lock_that_cannot_get_used(self):
        """Mutation of the audit 59: a folder that takes no locks must not look like a busy one (an hour of waiting for nothing)."""
        name = "msvcrt" if os.name == "nt" else "fcntl"
        for code, busy in ((errno.EACCES, True), (errno.EAGAIN, True), (errno.EINVAL, False), (errno.EIO, False)):
            with self.subTest(code=errno.errorcode[code]):
                def locking(*arguments, **keywords):
                    raise OSError(code, "the system said so")

                fake = type(sys)(name)
                fake.locking = fake.flock = locking
                fake.LK_NBLCK = fake.LOCK_EX = fake.LOCK_NB = 1
                handle = os.open(self.root / "lock", os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0))
                self.addCleanup(os.close, handle)
                with patch.dict(sys.modules, {name: fake}):
                    if busy:
                        self.assertFalse(replacement.try_lock(handle))
                    else:
                        with self.assertRaises(OSError):
                            replacement.try_lock(handle)

    def test_the_banks_of_one_avatar_that_changed_its_id_are_two_banks_for_the_check_before_the_build_too(self):
        """Mutation of the audit 59: the early check summed the ids again, and the data of two banks for one avatar went through."""
        self.make_package("player_zero")
        self.install("player_zero")
        replacement.remember(["player_zero"], ids={"player_zero": 17})  # rebuilt with another id, never confirmed: the data hold 10 or 17
        sync_test.write_profiles(self.game / "VToonTrace_profiles.bin", [self.char_ids["player_zero"], 17])
        self.assertIn("char id", self.refused(replacement.precheck_runtime, None, ["player_zero"], "early"))


    def test_the_size_of_one_bank_of_panels_is_the_one_the_plugin_wants(self):
        """The other tests run with a small bank: the real constant is tied to the plugin's header here, one byte off would pass all of them."""
        header = (Path(__file__).parent / "vtoon" / "vtoon_gen9.hpp").read_text("utf-8")
        found = re.search(r"kPanelBankBytes = ([^;]+);", header)
        self.assertIsNotNone(found)
        expression = found.group(1).split("//")[0].replace("ull", "")
        self.assertEqual(REAL_PANEL_BANK_BYTES, eval(expression, {"__builtins__": {}}))

    def test_the_build_of_the_plugin_stops_when_its_test_fails_and_is_stamped_after_item(self):
        text = (Path(__file__).parent / "vtoon" / "build_trace.bat").read_text("utf-8")
        self.assertRegex(text, r"(?m)^vtoon_trace_test\.exe \|\| goto failed")
        self.assertLess(text.index("vtoon_trace_test.exe"), text.rindex("plugin_manifest.py"))


if __name__ == "__main__":
    unittest.main()
