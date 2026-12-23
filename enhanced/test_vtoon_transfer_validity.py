"""The translucent light transfer must not read a mask frame the overlay lit long ago."""
from pathlib import Path
import re
import unittest

VTOON = Path(__file__).resolve().parent / "vtoon"


def code_without_comments(name):
    return re.sub(r"//[^\n]*", "", (VTOON / name).read_text(encoding="utf-8"))


class TransferValidityTest(unittest.TestCase):
    def test_the_overlay_stamps_its_time_and_the_helper_decides_absence(self):
        transfer = code_without_comments("vtoon_transfer.hpp")
        self.assertIn("std::atomic<ULONGLONG> lastOverlayMs{0};", transfer)
        self.assertIn("inline bool OverlayAbsent(ULONGLONG nowMs, ULONGLONG lastMs)", transfer)
        self.assertIn("g_transfer.lastOverlayMs.store(GetTickCount64(), std::memory_order_relaxed);", transfer)
        # the stamp is taken only once the header is known to advance: a list that cannot write the lit frame must not say it is recent
        stamp = transfer.index("g_transfer.lastOverlayMs.store")
        self.assertGreater(stamp, transfer.index("if (!canAdvance) return;"))
        self.assertLess(stamp, transfer.index("g_transfer.litFrames.fetch_add"))
        # a stamp newer than the clock sample is a concurrent overlay, not a clock going back
        self.assertIn("return nowMs >= lastMs && nowMs - lastMs > kOverlayAbsentMs;", transfer)

    def test_the_translucent_pass_keeps_its_own_light_when_the_overlay_is_absent(self):
        # reading the current frame of the mask instead made the bangs copy the game's dim light under water (the face under them went from
        # 167 to 95 of luminance, the Legacy has 191): the Legacy skips the transfer when its overlay did not run, and so do we
        live = code_without_comments("vtoon_live.hpp")
        self.assertIn("OverlayAbsent(GetTickCount64(), vtoon_gen9::g_transfer.lastOverlayMs.load(std::memory_order_relaxed))", live)
        self.assertIn("if (preview->forward && cfg.alphaLightTransfer && deferredEnabled && !overlayAbsent) {", live)
        self.assertNotIn("1u << 23", live)
        material = code_without_comments("vtoon_material.hlsl")
        self.assertIn("MaskTagOf(opaqueMask.Load(kMaskLitFrame))", material)
        self.assertNotIn("kMaskCurrentFrame : kMaskLitFrame", material)

    def test_transfer_needs_the_overlay_mask_writer(self):
        live = code_without_comments("vtoon_live.hpp")
        self.assertIn("cfg.alphaLightTransfer && deferredEnabled", live)

    def test_offline_test_covers_the_absence_rule(self):
        text = code_without_comments("vtoon_trace_test.cpp")
        for code in ("return 82;", "return 83;", "return 84;"):
            self.assertIn(code, text)


if __name__ == "__main__":
    unittest.main()
