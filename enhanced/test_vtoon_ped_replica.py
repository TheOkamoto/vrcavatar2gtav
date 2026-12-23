"""The replica of the game's opaque ped pixel shader (E2 of replacing it) keeps the interface of the native one, the diagnostic that checks it
against the native shader stays off unless asked for, and the pieces that measure it are wired."""
import re
import unittest
from pathlib import Path

VTOON = Path(__file__).resolve().parent / "vtoon"


class PedReplicaTest(unittest.TestCase):
    def read(self, name):
        return (VTOON / name).read_text(encoding="utf-8")

    def test_replica_declares_the_registers_of_the_native_shader(self):
        shader = self.read("vtoon_ped_replica_a.hlsl")
        for declaration in ("b3, space0", "b5, space0", "b6, space0", "b7, space0", "b9, space0", "b11, space1", "b12, space1",
                            "s0, space2", "s6, space1", "s7, space1", "t0, space1", "t2, space0", "t7, space0", "t8, space0",
                            "t9, space1", "t10, space1", "t11, space1"):
            self.assertIn(f"register({declaration})", shader, declaration)
        # the inputs in the order of the vertex shader's registers, then the front-face flag
        order = re.findall(r":\s*(SV_Position|TEXCOORD\d+|SV_IsFrontFace)", shader.split("struct GBufferOut")[0])
        self.assertEqual(order, ["SV_Position", "TEXCOORD0", "TEXCOORD1", "TEXCOORD3", "TEXCOORD4", "TEXCOORD5", "TEXCOORD6",
                                 "TEXCOORD7", "TEXCOORD2", "TEXCOORD10", "SV_IsFrontFace"])
        self.assertEqual(re.findall(r"SV_Target(\d)", shader), ["0", "1", "2", "3", "4"])

    def test_replica_writes_the_encodings_the_game_reads(self):
        shader = self.read("vtoon_ped_replica_a.hlsl")
        self.assertIn("(asuint(gMisc[24].z) << 6) & 0xC0u", shader)          # coverage byte: flags above the 3-bit alpha
        self.assertIn("whole * (1.0f / 256.0f)", shader)                    # normal, whole part
        self.assertIn("float3(32.0f, 4.0f, 1.0f)", shader)                  # normal, fractions 3+3+2 bits
        self.assertIn("sqrt(specFalloff * (1.0f / 512.0f))", shader)
        self.assertIn("gLocals2.y, 1.0f)", shader)                          # fresnel and the sun-shadow slot at 1
        self.assertIn("126.5f / 255.0f", shader)                            # skin flag and environment weight
        self.assertIn("gMisc[15].xy * 0.5f - i.pos.xy", shader)             # motion in pixels, previous minus current
        self.assertEqual(len(re.findall(r"\bdiscard;", shader)), 1)  # only the fade discard

    def test_build_compiles_the_replica_and_the_optional_differential_check(self):
        batch = self.read("build_trace.bat")
        self.assertIn('-E MainPedReplicaA -WX "%src%vtoon_ped_replica_a.hlsl" -Fh vtoon_ped_replica_a.inc -Vn g_pedReplicaA', batch)
        self.assertIn("if defined VTOON_NATIVE_DUMP (", batch)
        self.assertIn("vtoon_ped_diff_test.exe", batch)

    def test_diagnostic_is_off_by_default_and_asks_for_the_ini_key(self):
        asi = self.read("vtoon_asi.cpp")
        self.assertIn('L"ped_compare", 0,', asi)
        self.assertIn("if (pedCompareOn) PollPedCompare(log, folder);", asi)
        compare = self.read("vtoon_ped_compare.hpp")
        self.assertIn("inline bool pedCompareOn{};", compare)
        self.assertIn("if (!pedCompareOn || !preview.pedCompare", compare)
        self.assertIn("kPedShots = 8", compare)

    def test_compare_runs_before_any_replay_overwrites_the_native_targets(self):
        live = self.read("vtoon_live.hpp")
        record = live.index("RecordPedCompare(list, Current(list)")
        replay = live.rindex("originalState(list, preview->replacement.Get());")  # the normal replay, after the probe path
        self.assertLess(record, replay)
        self.assertLess(len(live.splitlines()), 1000)

    def test_the_fourth_ped_pixel_shader_found_in_the_logs_is_captured(self):
        pipelines = self.read("vtoon_overlay_pipelines.hpp")
        self.assertIn("0x630C747CFAEFD6C8ull", pipelines)


if __name__ == "__main__":
    unittest.main()
