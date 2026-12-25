"""What of the source folders counts as plugin source for the build stamp: the test ASI and its scripts do not."""

import unittest

from enhanced import plugin_manifest


class PluginSourceScopeTest(unittest.TestCase):
    def test_the_test_asi_and_its_scripts_are_not_plugin_source(self):
        for name in ("enhanced/asi/enhanced_model_switch.cpp", "enhanced/asi/build_model_switch.bat", "enhanced/asi/watch_enhanced.bat"):
            self.assertFalse(plugin_manifest.enters_plugin(name), name)

    def test_the_sources_the_plugins_are_made_of_still_count(self):
        for name in ("enhanced/vtoon/vtoon_asi.cpp", "enhanced/vtoon/vtoon_material.hlsl", "enhanced/vtoon/vtoon_sunshadow_gen9.hlsli",
                     "enhanced/vtoon/build_trace.bat", "enhanced/asi/build_physbones.bat", "enhanced/vtoon/vtoon_gen9_profiles.py",
                     "scripts/physbones_asi/gtav_physbones.cpp"):
            self.assertTrue(plugin_manifest.enters_plugin(name), name)

    def test_tests_and_docs_of_the_folders_never_counted(self):
        for name in ("enhanced/vtoon/vtoon_trace_test.cpp", "enhanced/asi/README.md", "enhanced/asi/EnhancedModelSwitch.ini"):
            self.assertFalse(plugin_manifest.enters_plugin(name), name)

    def test_the_test_tools_sit_in_the_folder_the_stamp_covers(self):
        self.assertIn("enhanced/asi", plugin_manifest.SOURCES)  # which is why they had to be named: the folder's tree is what the stamp records


if __name__ == "__main__":
    unittest.main()
