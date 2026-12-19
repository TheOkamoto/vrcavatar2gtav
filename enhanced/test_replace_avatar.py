"""Exercise the Enhanced CLI without a game installation, Blender or RAGE."""

import contextlib
import os
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from enhanced import replace_avatar as replacement


class EnhancedInputsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.ped = "player_two"
        self.avatar = self.root / "npcs" / self.ped
        self.package = self.avatar / "5_rpf_package"
        self.package.mkdir(parents=True)
        (self.package / f"{self.ped}.yft").touch()
        (self.package / replacement.BODY).touch()
        self.atlas = self.avatar / "3_textures_gtav" / f"{self.ped}_atlas.ytd"
        self.atlas.parent.mkdir()
        self.atlas.touch()
        self.game = self.root / "Enhanced"
        self.patches = contextlib.ExitStack()
        self.addCleanup(self.patches.close)
        self.patches.enter_context(patch.multiple(
            replacement, NPCS=self.avatar.parent, ENHANCED=self.game, MODS=self.game / "mods",
            WORK=self.root / "work", ENHANCED_EXE=self.game / "GTA5_Enhanced.exe",
        ))

    def test_dry_run_ignores_legacy_paths(self):
        config = self.root / "vrc2gtav.cfg"
        config.write_text(
            "[general]\nlanguage = pt\n[directories]\nproject_root = .\ngtav_root = missing_legacy\n"
            "[common_assets]\ndummy_ydd = ${directories:gtav_root}/missing.ydd\n",
            encoding="utf-8",
        )
        self.patches.enter_context(patch.dict(os.environ, {
            "VRC2GTAV_CFG": str(config), "VRC2GTAV_LOG_FILE": "",
        }))
        os.environ.pop("VRC2GTAV_LANG", None)
        self.patches.enter_context(patch.object(replacement.terminal_progress, "_can_pin_line", return_value=True))
        outer, nested = replacement.KINDS["player_"]

        def extract(command, option, destination, archive, pattern):
            self.assertEqual((command, option), ("extract", "-o"))
            if pattern == nested:
                self.assertEqual(archive, self.game / outer)
                return
            self.assertEqual(archive, replacement.WORK / "x64v_rpf" / "enhanced_outer" / nested)
            (destination / self.ped).mkdir(parents=True, exist_ok=True)
            (destination / f"{self.ped}.yft").touch()
            for name in (replacement.BODY, replacement.ATLAS, "uppr_002_r.ydd", "uppr_diff_002_b_uni.ytd",
                         "hair_004_u.ydd", "hair_diff_004_a_uni.ytd", "hair_004_u.yld"):
                (destination / self.ped / name).touch()

        def render(*arguments):
            output = StringIO()
            with patch.object(replacement, "rage", extract), contextlib.redirect_stdout(output):
                self.assertEqual(replacement.main([self.ped, *arguments, "--dry-run"]), 0)
            return output.getvalue()

        # The standalone command owns the full bar. A build followed by a
        # Gen9 deployment must continue at 82% without resetting the progress.
        values = []
        with patch.object(replacement, "rage", extract), patch.object(
                replacement, "say", side_effect=lambda pct, msg: values.append(pct)
        ), contextlib.redirect_stdout(StringIO()):
            replacement.replace([self.ped], packages={self.ped: (self.package, self.atlas)}, dry=True)
        self.assertEqual(values, sorted(values))
        self.assertEqual((values[0], values[-1]), (82.0, 100.0))

        report = render()
        self.assertIn("Progresso: [100%]", report)
        os.environ["VRC2GTAV_LANG"] = "en"
        self.assertIn("Progress: [100%]", render("--lang", "auto"))
        self.assertIn("進行状況: [100%]", render("--lang", "ja"))
        self.assertIn("Progresso: [100%]", render("--lang=pt"))
        config.write_text("[general]\nlanguage = auto\n", encoding="utf-8")
        os.environ.pop("VRC2GTAV_LANG")
        os.environ["LC_ALL"] = "ja_JP.UTF-8"
        self.assertIn("進行状況: [100%]", render())
        self.assertIn("7 arquivos para substituir", report)
        self.assertIn("7 files to replace", render("--lang", "en"))
        self.assertIn("置換対象は 7 ファイル", render("--lang", "ja"))
        self.assertIn("uppr_002_r.ydd <- uppr_000_u.ydd", report)
        self.assertIn(f"uppr_diff_002_b_uni.ytd <- {self.atlas.name}", report)
        self.assertIn("hair_004_u.ydd <- head_000_r.ydd", report)
        self.assertIn("hair_diff_004_a_uni.ytd <- dummy.ytd", report)
        self.assertNotIn(".yld", report)
        self.assertFalse((self.game / "mods").exists())

    def test_rage_uses_enhanced_executable_for_base_and_dlc(self):
        archive = self.game / "update" / "x64" / "dlcpacks" / "test_pack" / "dlc.rpf"
        archive.parent.mkdir(parents=True)
        archive.touch()
        with patch.object(replacement.subprocess, "run") as runner:
            runner.return_value.stdout = ""
            replacement.rage("extract", self.game / "x64v.rpf")
            replacement.find_dlc_overrides([self.ped])
        commands = [call.args[0] for call in runner.call_args_list]
        prefix = [str(replacement.RAGE), "--exe", str(self.game / "GTA5_Enhanced.exe")]
        self.assertEqual(commands, [
            [*prefix, "extract", str(self.game / "x64v.rpf")],
            [*prefix, "search", str(archive), f"{self.ped}/"],
        ])

    def test_packaged_atlas_preserves_builder_priority(self):
        packed = self.package / self.atlas.name
        packed.touch()
        slot = f"{self.ped}/{replacement.ATLAS}"
        self.assertEqual(replacement.avatar_inputs(self.ped)[slot], self.atlas)
        self.atlas.unlink()
        self.assertEqual(replacement.avatar_inputs(self.ped)[slot], packed)

    def test_missing_atlas_stops_before_extraction(self):
        self.atlas.unlink()
        with patch.object(replacement, "rage") as runner:
            with self.assertRaisesRegex(SystemExit, "player_two_atlas.ytd"):
                replacement.main([self.ped, "--dry-run"])
            runner.assert_not_called()
