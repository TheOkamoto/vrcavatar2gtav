"""The protagonist guard of the Legacy deploy does not run in the Enhanced build mode."""

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from enhanced import replace_avatar  # noqa: F401  (puts scripts/common_tools on sys.path)
import deploy_safety_helper
import repack_and_deploy_everything as legacy_deploy


class ProtagonistGuardEditionTest(unittest.TestCase):
    def guard_calls(self, enhanced_mode):
        environment = {"VRC2GTAV_BUILD_GEN9": enhanced_mode} if enhanced_mode is not None else {}
        rpf_paths = {"x64v_game_rpf": Path("x64v.rpf"), "streamedpeds_extracted": Path("players"), "x64v_extracted": Path("x64v")}
        with patch.dict(os.environ, environment), patch.object(legacy_deploy.project_paths, "has_project_config_file", return_value=True), \
                patch.object(legacy_deploy.project_paths, "get_rpf_paths", return_value=rpf_paths), \
                patch.object(legacy_deploy.project_paths, "get_rage_cli", return_value="rage"), \
                patch.object(deploy_safety_helper, "assert_protagonists_safe") as assertion:
            if enhanced_mode is None:
                os.environ.pop("VRC2GTAV_BUILD_GEN9", None)
            legacy_deploy.preflight_protagonist_guard()
        return assertion.call_count

    def test_enhanced_build_skips_the_guard(self):
        self.assertEqual(self.guard_calls("1"), 0)

    def test_legacy_build_still_runs_the_guard(self):
        for value in (None, "", "0", "false", "E:/GTAVEnhanced"):
            self.assertEqual(self.guard_calls(value), 1)

    def test_all_four_copies_carry_the_same_guard(self):
        repo = Path(__file__).resolve().parents[1]
        copies = [repo / "scripts" / "common_tools", repo / "_deploy_tools",
                  repo / "unity_plugin" / "Assets" / "VRCAvatar2GTAV" / "Toolchain" / "_deploy_tools",
                  repo / "unity_plugin" / "Assets" / "VRCAvatar2GTAV" / "Toolchain" / "scripts" / "common_tools"]
        texts = {folder / "repack_and_deploy_everything.py": (folder / "repack_and_deploy_everything.py").read_text("utf-8")
                 for folder in copies}
        for path, text in texts.items():
            self.assertIn('os.environ.get("VRC2GTAV_BUILD_GEN9")', text, str(path))
        self.assertEqual(len(set(texts.values())), 1)


if __name__ == "__main__":
    unittest.main()
