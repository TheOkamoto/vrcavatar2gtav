"""The light a translucent pixel takes from its opaque neighbours was most of the VToon's frame cost (9 to 14 ms at 1080p in a face close-up);
these keep the measured, cheaper setting and the way variants are built for measuring."""
import re
import unittest
from pathlib import Path

VTOON = Path(__file__).resolve().parent / "vtoon"


class TransferCostTest(unittest.TestCase):
    def read(self, name):
        return (VTOON / name).read_text(encoding="utf-8")

    def test_shipped_setting_is_the_measured_one(self):
        shader = self.read("vtoon_material.hlsl")
        defaults = dict(re.findall(r"#define (VTOON_XFER_\w+) (\d+)", shader))
        self.assertEqual(defaults, {"VTOON_XFER_DIRS": "12", "VTOON_XFER_SAMPLES": "3", "VTOON_XFER_TAPS": "5", "VTOON_XFER_JITTER": "0"})

    def test_loops_use_the_macros_not_the_old_constants(self):
        shader = self.read("vtoon_material.hlsl")
        self.assertIn("dirIdx < VTOON_XFER_DIRS", shader)
        self.assertIn("sampleIdx < VTOON_XFER_SAMPLES", shader)
        self.assertIn("(6.28318530718 / float(VTOON_XFER_DIRS))", shader)
        self.assertIn("VTOON_XFER_TAPS == 5 && ((ox == 0) != (oy == 0))", shader)
        self.assertNotIn("dirIdx < 24", shader)

    def test_build_takes_overrides_for_measuring_variants(self):
        batch = self.read("build_trace.bat")
        self.assertEqual(batch.count("%VTOON_XFER_DEFS%"), 2)  # the forward pass, with and without tangent inputs
        for line in batch.splitlines():
            if "VTOON_FORWARD=1" in line:
                self.assertIn("%VTOON_XFER_DEFS%", line)


if __name__ == "__main__":
    unittest.main()
