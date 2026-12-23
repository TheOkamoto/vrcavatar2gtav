"""The Enhanced ASI has no shipped ini: what a missing key means is what the user gets, so it must be what was tested."""
from pathlib import Path
import re
import unittest

VTOON = Path(__file__).resolve().parent / "vtoon"


def opacity_source():
    return re.sub(r"//[^\n]*", "", (VTOON / "vtoon_opacity.hpp").read_text(encoding="utf-8"))


class DefaultsTest(unittest.TestCase):
    def test_missing_keys_mean_the_configuration_the_parity_was_tuned_with(self):
        text = opacity_source()
        # the sun of the overlay at 1.00 (0.55 halved it for anybody who did not write the key)
        self.assertRegex(text, r'L"deferred_gain",\s*L"1"')
        self.assertIn("ParseFloat(gainBuf, 1.f, 0.05f, 4.0f)", text)
        self.assertIn("float deferredGain{1.f};", text)
        # the translucent parts take the light (and the sun shadow) of the opaque part next to them, like the Legacy
        self.assertRegex(text, r'L"alpha_light_transfer",\s*1,')
        self.assertIn("bool alphaLightTransfer{true};", text)
        # the overlay pass: the DirectionalLighting pairs only
        self.assertRegex(text, r'L"deferred_pass",\s*1,')
        self.assertIn("UINT deferredPass{1u};", text)

    def test_the_struct_defaults_match_the_ini_defaults(self):
        text = opacity_source()
        for key, member in (("deferred_overlay", "deferredOverlay{true}"), ("outline", "outline{true}"),
                            ("outline_distance", "outlineDistance{true}")):
            self.assertRegex(text, rf'L"{key}",\s*1,')
            self.assertIn(member, text)


if __name__ == "__main__":
    unittest.main()
