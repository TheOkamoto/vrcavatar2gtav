"""The fur follows the limit of avatars of the profile data (audit of 29/12/2026: Opus, Codex and agy).

The limit of avatars (banks) went from 16 to 24 and the fur was forgotten: `ValidateFur` (C++) refused `banks > 16`, so with 17 or more avatars installed the file of fur was
refused as a whole and nobody had fur (the log of the game said `Fur HRESULT=80070057 banks=0`), and the shader (`FurBank`) read only 16 banks. The builder did not warn, because
`runtime_sync.fur_problem` already accepted 24. Here the limits of all the places that know it are held together, and `vtoon_fur_validate_test.cpp` runs `ValidateFur` with 4, 16, 17,
18, 24 and 25 banks (a fur in the 17th and the 24th included)."""

import re
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "enhanced"))
sys.path.insert(0, str(REPO / "enhanced" / "vtoon"))
sys.path.insert(0, str(REPO / "scripts" / "common_tools"))
import cpp_msvc  # noqa: E402

VTOON = REPO / "enhanced" / "vtoon"
FUR_VALIDATE = (VTOON / "vtoon_fur_validate.hpp").read_text(encoding="utf-8")
FUR_GEN9 = (VTOON / "vtoon_fur_gen9.hpp").read_text(encoding="utf-8")
FUR_HLSL = (VTOON / "vtoon_fur_data.hlsli").read_text(encoding="utf-8")
BUMP = (VTOON / "vtoon_bump_gen9.hpp").read_text(encoding="utf-8")
BUILD_TRACE = (VTOON / "build_trace.bat").read_text(encoding="utf-8", errors="replace")


class FurLimitsTest(unittest.TestCase):
    def test_every_place_that_knows_the_limit_of_avatars_says_the_same_number(self):
        profile_cpp = int(re.search(r"kProfileMaxBanks = (\d+)u", BUMP).group(1))
        fur_cpp = int(re.search(r"kFurMaxBanks = (\d+)u;", FUR_VALIDATE).group(1))
        fur_hlsl = int(re.search(r"min\(furBuf\.Load\(4u\), (\d+)u\)", FUR_HLSL).group(1))
        import vtoon_gen9_profiles  # noqa: E402
        import runtime_sync  # noqa: E402
        self.assertEqual(profile_cpp, 24)
        self.assertEqual({fur_cpp, fur_hlsl, vtoon_gen9_profiles.MAX_PROFILE_BANKS, runtime_sync.MAX_AVATARS}, {profile_cpp}, "the fur, the profiles and the installer must hold the same number of avatars")
        # the header of the fur file has 512 bytes: 64 + 16 bytes per bank, and one bit per bank in a 32 bit mask
        self.assertLessEqual(64 + 16 * fur_cpp, 512)
        self.assertLessEqual(fur_cpp, 32)

    def test_the_validation_uses_the_constant_and_no_literal_16(self):
        code = re.sub(r"//[^\n]*", "", FUR_VALIDATE)
        self.assertIn("banks > kFurMaxBanks", code)
        self.assertNotIn("16u", code.replace("16u * bank", "").replace("64u + 16u", ""))
        self.assertNotIn("banks > 16", code)
        shader = re.sub(r"//[^\n]*", "", FUR_HLSL)
        self.assertNotIn("min(furBuf.Load(4u), 16u)", shader)

    def test_the_upload_validates_with_that_function_and_the_validation_has_its_own_header(self):
        self.assertIn('#include "vtoon_fur_validate.hpp"', FUR_GEN9)
        self.assertIn("if (!ValidateFur(data, size, banks, mask)) return E_INVALIDARG;", FUR_GEN9)
        self.assertNotIn("inline bool ValidateFur(", FUR_GEN9)  # one definition, in the header the test compiles on its own

    def test_the_plugin_build_runs_the_fur_test_before_the_plugin_is_built(self):
        self.assertIn('cl.exe %flags% "%src%vtoon_fur_validate_test.cpp" || goto failed', BUILD_TRACE)
        self.assertIn("vtoon_fur_validate_test.exe || goto failed", BUILD_TRACE)
        self.assertLess(BUILD_TRACE.index("vtoon_fur_validate_test.exe"), BUILD_TRACE.index("/Fe:VToonTrace.asi"))

    def test_the_cpp_test_compiles_without_warnings_and_passes(self):
        build, run, code = cpp_msvc.compile_and_run("vtoon_fur_validate_test", libs=())
        self.assertNotIn("warning C", build)
        self.assertEqual(code, 0, (build + run)[-3000:])
        self.assertRegex(run, r"vtoon_fur_validate_test: \d+ checks, 0 failures")


if __name__ == "__main__":
    unittest.main()
