"""The panel files beside the ASI must be exactly the set it was built with: same build id, one panel bank per avatar, no oversized or
truncated blob taking VToon down."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

VTOON = Path(__file__).resolve().parent / "vtoon"


def load_profiles_module():
    spec = importlib.util.spec_from_file_location("vtoon_gen9_profiles", VTOON / "vtoon_gen9_profiles.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BuildIdentityTest(unittest.TestCase):
    """The panel files are read by shaders that index them by avatar bank with no bound, so they must be exactly this ASI's set."""

    def setUp(self):
        self.profiles = load_profiles_module()

    def test_build_id_changes_with_the_profiles_or_any_panel_file(self):
        blobs = [b"panels", b"normal", b"bump", b"emission"]
        base = self.profiles.build_id("profiles", blobs)
        self.assertEqual(len(base), 16)
        self.assertEqual(base, self.profiles.build_id("profiles", list(blobs)))
        self.assertNotEqual(base, self.profiles.build_id("profiles two", blobs))
        for index in range(4):
            changed = list(blobs)
            changed[index] = b"other"
            self.assertNotEqual(base, self.profiles.build_id("profiles", changed), index)
        self.assertNotEqual(base, self.profiles.build_id("profiles", blobs[::-1]))

    def test_bank_info_header_carries_the_count_and_the_id(self):
        text = self.profiles.bank_info_text(4, "0123456789abcdef")
        self.assertIn("kExpectedBanks = 4u;", text)
        self.assertIn('kBuildId[] = "0123456789abcdef";', text)

    def test_write_bank_info_beside_the_profiles(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            output = root / "vtoon_profiles.hlsli"
            output.write_text("profiles", encoding="utf-8")
            for name in ("vtoon_panels.bin", "vtoon_normal.bin", "vtoon_bump2nd.bin", "vtoon_emission.bin"):
                (root / name).write_bytes(name.encode())
            ident = self.profiles.write_bank_info(output, 3)
            header = (root / "vtoon_bank_info.hpp").read_text(encoding="utf-8")
            self.assertEqual((root / "vtoon_build.id").read_text(encoding="ascii"), ident)
            self.assertIn(f'"{ident}"', header)
            self.assertIn("kExpectedBanks = 3u;", header)


class AsiSidecarContractTest(unittest.TestCase):
    def read(self, name):
        return (VTOON / name).read_text(encoding="utf-8")

    def test_asi_stops_unless_the_id_matches_and_the_panels_hold_exactly_the_built_banks(self):
        asi = self.read("vtoon_asi.cpp")
        self.assertIn('ReadSidecar(folder + L"VToonTrace_build.id", 256)', asi)
        self.assertIn("fileId != builtId", asi)
        self.assertIn("panels.size() == static_cast<size_t>(panelBytes)", asi)
        self.assertIn("kPanelBankBytes) * vtoon_bank_info::kExpectedBanks", asi)
        self.assertIn('#include "vtoon_bank_info.hpp"', asi)
        self.assertIn("constexpr SIZE_T kPanelBankBytes", self.read("vtoon_gen9.hpp"))

    def test_sizes_are_capped_before_allocating_and_exceptions_never_reach_the_game(self):
        asi = self.read("vtoon_asi.cpp")
        self.assertIn("(64ll << 20) * vtoon_bank_info::kExpectedBanks", asi)
        for name in ("normal", "bump2nd", "emission"):
            self.assertIn(f'L"VToonTrace_{name}.bin", blobLimit', asi)
        self.assertIn("catch (...)", asi)
        self.assertIn("return RunBody(module);", asi)

    def test_build_ships_the_id_beside_the_asi(self):
        self.assertIn("copy /y vtoon_build.id VToonTrace_build.id", self.read("build_trace.bat"))

    def test_truncated_normal_container_is_neutral_not_fatal(self):
        header = self.read("vtoon_bump_gen9.hpp")
        start = header.index("if (static_cast<SIZE_T>(offBytes) + lenBytes > rawSize)")
        branch = header[start:start + 420]
        self.assertNotIn("return {};", branch)
        self.assertIn("BuildNormalBufferBytes(nullptr, 0", branch)
        self.assertIn("BuildBump2ndBufferBytes(nullptr, 0", branch)

    def test_avatar_without_bank_gets_no_detail_not_the_first_avatar_map(self):
        shader = self.read("vtoon_bump_gen9.hlsli")
        self.assertIn("if (charBank >= count) return kNoBank;", shader)
        self.assertIn("return (charBank == 0u) ? 0u : kNoBank;", shader)
        self.assertNotIn("safeBank", shader)
        self.assertEqual(shader.count("if (baseWord == kNoBank) return float2(0.0, 0.0);"), 2)


if __name__ == "__main__":
    unittest.main()
