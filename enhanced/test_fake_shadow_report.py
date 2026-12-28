"""The line the builder prints for a fake shadow it leaves out says how much the shadow would have darkened the face."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


COMMON = Path(__file__).resolve().parents[1] / "scripts" / "common_tools"
with patch.object(sys, "path", [str(COMMON), *sys.path]):
    import blender_alpha_seam_layer as seam


def material(red, green, blue, alpha):
    return f"Material:\n  m_SavedProperties:\n    m_Colors:\n    - _Color: {{r: {red}, g: {green}, b: {blue}, a: {alpha}}}\n    - _EmissionColor: {{r: 0, g: 0, b: 0, a: 1}}\n"


class FakeShadowReportTest(unittest.TestCase):
    def test_white_shadow_costs_nothing(self):
        self.assertEqual(seam.fake_shadow_darkening(material(1, 1, 1, 1)), 0.0)

    def test_shadow_is_the_darkest_channel_times_the_alpha(self):
        self.assertAlmostEqual(seam.fake_shadow_darkening(material(1, 0.9496, 0.9386, 0.6392)), 0.0392, places=3)  # Kanata
        self.assertAlmostEqual(seam.fake_shadow_darkening(material(0.925, 0.7, 0.74, 1)), 0.3, places=6)  # the shader default

    def test_material_without_color_gives_nothing_report(self):
        self.assertEqual(seam.fake_shadow_darkening("Material:\n  m_Name: Empty\n"), 0.0)

    def test_quiet_shadow_is_reported_as_not_noticeable(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "Hair_Fake.mat"
            path.write_text(material(1, 0.95, 0.94, 0.64), encoding="utf-8")
            self.assertIn("not noticeable", seam.fake_shadow_report("Hair_Fake", str(path)))

    def test_strong_shadow_warns_that_gta_cannot_reproduce(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "Fringe.mat"
            path.write_text(material(0.925, 0.7, 0.74, 1), encoding="utf-8")
            text = seam.fake_shadow_report("Fringe", str(path))
        self.assertIn("up to 30%", text)
        self.assertIn("not reproduced", text)

    def test_unreadable_material_still_says_the_shadow_is_left_out(self):
        self.assertIn("could not be read", seam.fake_shadow_report("Gone", str(Path(tempfile.gettempdir()) / "no_such_dir" / "Gone.mat")))


if __name__ == "__main__":
    unittest.main()
