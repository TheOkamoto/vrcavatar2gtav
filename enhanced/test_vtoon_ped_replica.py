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
        shader = self.read("vtoon_ped_native_a.hlsli")
        for declaration in ("b3, space0", "b5, space0", "b6, space0", "b7, space0", "b9, space0", "b11, space1", "b12, space1",
                            "s0, space2", "s6, space1", "s7, space1", "t0, space1", "t2, space0", "t7, space0", "t8, space0",
                            "t9, space1", "t10, space1", "t11, space1"):
            self.assertIn(f"register({declaration})", shader, declaration)
        # the inputs in the order of the vertex shader's registers, then the front-face flag
        inputs = shader.split("struct GBufferOut")[0]
        self.assertIn("#ifdef VTOON_FUR\n    float2 furData : TEXCOORD11;", inputs)  # only the fin pass has this input, the geometry shader writes it
        order = re.findall(r":\s*(SV_Position|TEXCOORD\d+|SV_IsFrontFace)", re.sub(r"#ifdef VTOON_FUR.*?#endif", "", inputs, flags=re.S))
        self.assertEqual(order, ["SV_Position", "TEXCOORD0", "TEXCOORD1", "TEXCOORD3", "TEXCOORD4", "TEXCOORD5", "TEXCOORD6",
                                 "TEXCOORD7", "TEXCOORD2", "TEXCOORD10", "SV_IsFrontFace"])
        self.assertEqual(re.findall(r"SV_Target(\d)", shader), ["0", "1", "2", "3", "4"])
        entry = self.read("vtoon_ped_replica_a.hlsl")
        self.assertIn("GBufferOut MainPedReplicaA(PedInput i) { return NativePedA(i); }", entry)

    def test_replica_writes_the_encodings_the_game_reads(self):
        shader = self.read("vtoon_ped_native_a.hlsli")
        self.assertIn("(asuint(gMisc[24].z) << 6) & 0xC0u", shader)          # coverage byte: flags above the 3-bit alpha
        self.assertIn("whole * (1.0f / 256.0f)", shader)                    # normal, whole part
        self.assertIn("float3(32.0f, 4.0f, 1.0f)", shader)                  # normal, fractions 3+3+2 bits
        self.assertIn("sqrt(specFalloff * (1.0f / 512.0f))", shader)
        self.assertIn("gLocals2.y, 1.0f)", shader)                          # fresnel and the sun-shadow slot at 1
        self.assertIn("126.5f / 255.0f", shader)                            # skin flag and environment weight
        self.assertIn("gMisc[15].xy * 0.5f - i.pos.xy", shader)             # motion in pixels, previous minus current
        self.assertEqual(len(re.findall(r"\bdiscard;", shader)), 2)  # only the fade discard: in the avatar's pass and in the fur fin
        self.assertEqual(shader.count("PedFadeDropped(i)) discard;"), 2)

    def test_build_compiles_the_replica_and_the_optional_differential_check(self):
        batch = self.read("build_trace.bat")
        self.assertIn('-E MainPedReplicaA -WX "%src%vtoon_ped_replica_a.hlsl" -Fh vtoon_ped_replica_a.inc -Vn g_pedReplicaA', batch)
        self.assertIn("if defined VTOON_NATIVE_DUMP (", batch)
        self.assertIn("vtoon_ped_diff_test.exe", batch)

    def test_avatar_gbuffer_shader_is_the_replica_plus_what_the_replay_added(self):
        # E3: the draw that will replace the game's runs the native algorithm for every pixel and changes only the avatar's
        material = self.read("vtoon_material.hlsl")
        entry = material[material.index("GBufferOut MainPedGBuffer(PedInput i)"):]
        self.assertIn("GBufferOut o = NativePedA(i);", entry)
        self.assertIn("o.t0.rgb = m.albedo.rgb;", entry)      # albedo, the alpha byte (coverage and flags) stays native
        self.assertIn("o.t2.rgb = 0.0f;", entry)              # no native specular on an avatar, as the replay did
        self.assertIn("o.t3.xy = lerp(saturate(o.t3.xy), saturate(m.ambientMix.xy), saturate(m.ambientMix.w));", entry)  # the replay's blend, done in the shader
        for untouched in ("o.t1", "o.t4"):
            self.assertNotIn(untouched, entry)                # normal and motion are the game's
        body = material[material.index("MaterialOutput PedAvatarBody"):material.index("GBufferOut MainPedGBuffer")]
        # a ped that is not an avatar must never vanish: both atlas checks return "not an avatar" instead of discarding in this variant
        self.assertEqual(body.count("{ avatar = false; return (MaterialOutput)0; }"), 2)
        batch = self.read("build_trace.bat")
        self.assertIn("-D VTOON_PED_GBUFFER=1 -E MainPedGBuffer", batch)

    def test_e4_replaces_the_native_draw_only_with_the_games_own_state(self):
        # the shader that takes the draw keeps the game's depth, stencil, blend and rasterizer: only the pixel shader and the root change
        compare = self.read("vtoon_ped_compare.hpp")
        build = compare[compare.index("inline void BuildPedMain"):]
        self.assertIn("p.lossy", build)                                    # state the descriptor cannot carry: keep the game's draw
        self.assertIn("copy.PS = {g_pedGBufferA, sizeof(g_pedGBufferA)};", build)
        for state in ("DepthStencilState", "BlendState", "RasterizerState"):
            self.assertNotIn(f"copy.{state}", build)
        self.assertIn("inline bool pedReplaceOn{};", compare)
        live = self.read("vtoon_live.hpp")
        self.assertIn("const bool pedReplaced = pedReplaceOn && preview && preview->pedMain && preview->extended && !preview->forward && !cbProbeEnabled;", live)
        self.assertIn("if (!pedReplaced) originalDraw(list, indices, instances, start, base, first);", live)
        self.assertIn("originalState(list, pedReplaced ? preview->pedMain.Get() : preview->replacement.Get());", live)
        asi = self.read("vtoon_asi.cpp")
        self.assertIn('L"ped_replace", 0,', asi)

    def test_parser_flags_the_state_the_descriptor_cannot_carry(self):
        stream = self.read("vtoon_stream.hpp")
        self.assertIn("inline thread_local bool g_streamLossy{};", stream)
        self.assertIn("g_streamLossy = false;", stream)
        self.assertGreaterEqual(stream.count("g_streamLossy = true;"), 4)  # view instancing, both rasterizers, depth bounds, stencil faces
        self.assertIn("record.lossy = g_streamLossy;", self.read("vtoon_live.hpp"))

    def test_diagnostic_is_off_by_default_and_asks_for_the_ini_key(self):
        asi = self.read("vtoon_asi.cpp")
        self.assertIn('L"ped_compare", 0,', asi)
        self.assertIn("pedCompareOn = pedCompareMode == 1 || pedCompareMode == 2;", asi)
        self.assertIn("if (pedCompareOn) PollPedCompare(log, folder);", asi)
        compare = self.read("vtoon_ped_compare.hpp")
        self.assertIn("inline bool pedCompareOn{};", compare)
        self.assertIn("if (!pedCompareOn || !preview.pedCompare", compare)
        self.assertIn("kPedShots = 8", compare)

    def test_compare_runs_before_any_replay_overwrites_the_native_targets(self):
        live = self.read("vtoon_live.hpp")
        record = live.index("RecordPedCompare(list, Current(list)")
        replay = live.index("originalState(list, pedReplaced ? preview->pedMain.Get() : preview->replacement.Get());")
        self.assertLess(record, replay)
        self.assertLess(len(live.splitlines()), 1000)

    def test_omitted_stream_states_get_the_d3d12_default_not_zero(self):
        stream = self.read("vtoon_stream.hpp")
        self.assertIn("desc.SampleMask = UINT_MAX;", stream)
        self.assertIn("D3D12_COLOR_WRITE_ENABLE_ALL", stream)
        self.assertIn("D3D12_FILL_MODE_SOLID, D3D12_CULL_MODE_BACK", stream)
        self.assertIn("if (present != 15u) g_streamLossy = true;", stream)  # a guessed blend, rasterizer, depth or format blocks the replacement

    def test_comparison_owned_by_the_list_that_started_the_shot(self):
        compare = self.read("vtoon_ped_compare.hpp")
        self.assertIn("c.owner.store(list);", compare)
        self.assertIn("c.owner.load() != list", compare)
        self.assertIn("inline void EndPedCompare()", compare)  # after the last shot no tracking and no references stay
        asi = self.read("vtoon_asi.cpp")
        self.assertIn("ped_compare ignored: ped_replace = 1", asi)

    def test_only_typed_single_slice_targets_are_tracked_null_view_forgets_handle(self):
        tracker = self.read("vtoon_ped_rt.hpp")
        self.assertIn("resDesc.MipLevels != 1", tracker)
        self.assertIn("resDesc.Format != format", tracker)
        self.assertIn("g_gbufRtv.erase(handle.ptr);", tracker)

    def test_shader_dump_has_one_producer_per_moment(self):
        pipelines = self.read("vtoon_overlay_pipelines.hpp")
        self.assertIn("std::lock_guard<std::mutex> lock(nativeMutex);", pipelines)

    def test_the_differential_test_covers_the_flag_pairs_apart(self):
        source = self.read("vtoon_ped_diff_test.cpp")
        self.assertIn("kCases = 1100", source)
        self.assertIn("negZ = negDamage != (n % 5 == 2), negW = negDamage != (n % 3 == 1)", source)
        self.assertIn("++oneStep[1]", source)  # the normal's one-step count was never filled before

    def test_the_fourth_ped_pixel_shader_found_in_the_logs_is_captured(self):
        pipelines = self.read("vtoon_overlay_pipelines.hpp")
        self.assertIn("0x630C747CFAEFD6C8ull", pipelines)


if __name__ == "__main__":
    unittest.main()
