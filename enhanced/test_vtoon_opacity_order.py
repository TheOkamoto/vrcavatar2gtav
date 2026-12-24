"""The Opacity struct is filled by an aggregate initializer, so the members and the keys read must follow the same order: two UINT members
swapped by mistake still compile and silently trade their values (it nearly happened twice with the fur and probe keys)."""
import os
import re
import unittest

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vtoon")


class OpacityOrderTest(unittest.TestCase):
    def test_trailing_members_follow_the_initializer_order(self):
        with open(os.path.join(HERE, "vtoon_opacity.hpp"), encoding="utf-8") as handle:
            source = handle.read()
        members = re.findall(r"^\s*UINT (furMode|alphaProbe|overlayProbe)\{", source, re.M)
        keys = re.findall(r'L"(fur|alpha_probe|overlay_probe)", 0?1?', source)
        by_member = {"furMode": "fur", "alphaProbe": "alpha_probe", "overlayProbe": "overlay_probe"}
        self.assertEqual([by_member[name] for name in members], keys)


if __name__ == "__main__":
    unittest.main()
