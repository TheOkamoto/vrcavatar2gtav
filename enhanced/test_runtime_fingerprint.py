"""The fingerprint of a package is made of everything the data files are made from (the real function, on real folders)."""

import json
import os
import tempfile
import unittest
from pathlib import Path

from enhanced import replace_avatar  # noqa: F401  (puts scripts/common_tools on sys.path)
from enhanced import runtime_sync as sync

try:
    sync.profile_module()
except ImportError:
    raise unittest.SkipTest("the profile generator needs Pillow")


class FingerprintTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.avatar = self.root / "npcs" / "player_zero"
        self.external = self.root / "elsewhere" / "normal.png"
        self.external.parent.mkdir()
        self.external.write_bytes(b"NORMAL ONE")
        self.write("3_textures_gtav/atlas_manifest.json", json.dumps({"normal_png": str(self.external)}))
        self.write("3_textures_gtav/GTAVVToon.ini", "[Char_1]\nbump2nd_png = vtoon_profiles/strip.png\n")
        self.write("3_textures_gtav/vtoon_profiles/vtoon_lut_player_zero.png", "LUT")
        self.write("3_textures_gtav/vtoon_profiles/strip.png", "STRIP ONE")
        self.write("5_rpf_package/VToonTrace.txt", "7116\nvtoon-forward\n7116 72 7200\n")

    def write(self, relative, text):
        path = self.avatar / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, "utf-8")
        return path

    def print(self):
        return sync.package_fingerprint(self.avatar)

    def test_the_same_package_has_the_same_fingerprint_whatever_the_dates(self):
        before = self.print()
        for path in self.avatar.rglob("*"):
            if path.is_file():
                os.utime(path, ns=(10 ** 18, 10 ** 18))  # restored from a backup, copied: the dates change, the package does not
        self.assertEqual(self.print(), before)

    def test_every_input_of_the_generator_changes_item(self):
        before = self.print()
        changes = {
            "the profile ini": lambda: self.write("3_textures_gtav/GTAVVToon.ini", "[Char_1]\nbump2nd_png = vtoon_profiles/strip.png\nx = 1\n"),
            "a mask": lambda: self.write("3_textures_gtav/vtoon_profiles/vtoon_lut_player_zero.png", "LUT TWO"),
            "the second bump image the ini names": lambda: self.write("3_textures_gtav/vtoon_profiles/strip.png", "STRIP TWO"),
            "the manifest": lambda: self.write("3_textures_gtav/atlas_manifest.json", json.dumps({"normal_png": str(self.external), "x": 1})),
            "the draw filter": lambda: self.write("5_rpf_package/VToonTrace.txt", "7117\nvtoon-forward\n7117 72 7200\n"),
            "the chains": lambda: self.write("5_rpf_package/GTAVPhysBones.ini", "[General]\n"),
            "the point of view": lambda: self.write("5_rpf_package/GTAVView.ini", "[player_zero]\n"),
        }
        seen = {before}
        for name, change in changes.items():
            change()
            now = self.print()
            self.assertNotIn(now, seen, name)
            seen.add(now)

    def test_the_normal_image_outside_the_package_is_part_of_item(self):
        """The manifest only names the image: replacing the file under the same name and path must not go unnoticed."""
        before = self.print()
        self.external.write_bytes(b"NORMAL TWO")
        self.assertNotEqual(self.print(), before)

    def test_the_folder_the_generator_would_read_is_part_of_item(self):
        """With two candidate folders the newest ini wins: when that changes, the data would be made from other files."""
        os.utime(self.avatar / "3_textures_gtav" / "GTAVVToon.ini", ns=(1, 1))
        for relative in ("GTAVVToon.ini", "vtoon_profiles/vtoon_lut_player_zero.png", "vtoon_profiles/strip.png"):
            self.write("5_rpf_package/" + relative, (self.avatar / "3_textures_gtav" / relative).read_text("utf-8"))
        os.utime(self.avatar / "5_rpf_package" / "GTAVVToon.ini", ns=(10 ** 18, 10 ** 18))
        with_package_folder = self.print()
        os.utime(self.avatar / "3_textures_gtav" / "GTAVVToon.ini", ns=(2 * 10 ** 18, 2 * 10 ** 18))
        self.assertNotEqual(self.print(), with_package_folder)  # same bytes in both, another folder picked: not the same inputs

    def test_package_without_profile_export_has_no_fingerprint(self):
        (self.avatar / "3_textures_gtav" / "GTAVVToon.ini").unlink()
        with self.assertRaises(FileNotFoundError):
            self.print()


if __name__ == "__main__":
    unittest.main()
