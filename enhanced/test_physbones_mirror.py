"""The PhysBones sources of the Unity plugin (what the package carries) are the same files as `scripts/physbones_asi`."""

from pathlib import Path
import unittest

REPO = Path(__file__).resolve().parent.parent
SOURCES = REPO / "scripts" / "physbones_asi"
MIRROR = REPO / "unity_plugin" / "Assets" / "VRCAvatar2GTAV" / "Toolchain" / "scripts" / "physbones_asi"


class PhysBonesMirrorTest(unittest.TestCase):
    def test_every_cpp_source_of_physbones_has_the_same_copy_in_the_unity_plugin(self):
        names = sorted(path.name for path in SOURCES.iterdir() if path.suffix in (".hpp", ".cpp"))
        self.assertGreaterEqual(len(names), 10)
        for name in names:
            self.assertTrue((MIRROR / name).is_file(), f"{name} has no copy in the Unity plugin")
            self.assertEqual((SOURCES / name).read_bytes(), (MIRROR / name).read_bytes(), f"{name} differs from its copy in the Unity plugin")


if __name__ == "__main__":
    unittest.main()
