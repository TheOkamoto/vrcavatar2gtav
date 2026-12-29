"""The avatars are data, not code: VToonTrace_profiles.bin plus four panel files, checked against each other by the ASI before it uses them,
so a new avatar needs no rebuild and a mismatched set never reaches the shaders (they index it with no bound)."""

import unittest as _unittest_guard

try:
    import PIL  # noqa: F401
except ImportError:  # the data files of the VToon need Pillow; a machine without it skips these tests instead of failing the suite
    raise _unittest_guard.SkipTest("Pillow is not installed")

import importlib.util
import re
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

VTOON = Path(__file__).resolve().parent / "vtoon"


def load_profiles_module():
    spec = importlib.util.spec_from_file_location("vtoon_gen9_profiles", VTOON / "vtoon_gen9_profiles.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fake_block(profiles, char_id, seed):
    # every (field, slot, component) holds its own number, so a swapped field or slot cannot pass
    values = {field: [[seed + 1000.0 * index + 10.0 * slot + component for component in range(4)] for slot in range(16)]
              for index, field in enumerate(profiles.FIELDS)}
    return {"char_id": char_id, "light0_values": [0.1, 0.2, 0.3, 0.4], "light1_values": [0.5, 0.6, 0.0, 0.0],
            "main_bump": 0.75, "preset_values": values}


class ProfileFileTest(unittest.TestCase):
    def setUp(self):
        self.profiles = load_profiles_module()
        self.data = [b"panels", b"normal", b"bump", b"emission"]

    def blob(self, ids):
        return self.profiles.profiles_blob([fake_block(self.profiles, char_id, 100000 * (position + 1)) for position, char_id in enumerate(ids)], self.data)

    def test_layout_matches_what_the_shader_and_the_asi_expect(self):
        blob = self.blob([1, 7])
        words = struct.unpack(f"<{len(blob) // 4}I", blob)
        self.assertEqual(words[:4], (0x31445056, 2, len(self.profiles.FIELDS), 16))
        self.assertEqual(words[4:8], tuple(len(part) for part in self.data))
        self.assertEqual(words[8:12], tuple(zlib.crc32(part) & 0xFFFFFFFF for part in self.data))
        self.assertEqual(words[16:20], (1, 7, 0, 0))  # character ids, padded to a multiple of 4
        block = self.profiles.profile_block_words()
        self.assertEqual(len(words), 16 + 4 + 2 * block)
        floats = struct.unpack(f"<{len(blob) // 4}f", blob)
        for avatar, seed in ((0, 100000.0), (1, 200000.0)):
            base = 16 + 4 + avatar * block
            for got, want in zip(floats[base:base + 8], (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.0, 0.0)):
                self.assertAlmostEqual(got, want, places=6)
            self.assertAlmostEqual(floats[base + 8], 0.75)
            count = len(self.profiles.FIELDS)
            # slot-major: the HLSL reads word = base + 12 + (slot * fields + field) * 4 + component
            for slot, field in ((0, 0), (3, 0), (3, 5), (15, count - 1), (9, 28)):
                offset = base + 12 + (slot * count + field) * 4
                for component in range(4):
                    self.assertEqual(floats[offset + component], seed + 1000.0 * field + 10.0 * slot + component, (avatar, slot, field))

    def test_directory_padding_at_every_boundary(self):
        block = self.profiles.profile_block_words()
        for count, directory in ((1, 4), (4, 4), (5, 8), (8, 8), (9, 12), (16, 16), (17, 20), (24, 24)):
            blob = self.blob(list(range(1, count + 1)))
            words = struct.unpack(f"<{len(blob) // 4}I", blob)
            self.assertEqual(len(words), 16 + directory + count * block, count)
            self.assertEqual(words[16:16 + count], tuple(range(1, count + 1)))
            self.assertEqual(words[16 + count:16 + directory], (0,) * (directory - count))

    def test_bad_inputs_are_refused(self):
        with self.assertRaises(ValueError):
            self.profiles.profiles_blob([], self.data)
        with self.assertRaises(ValueError):
            self.profiles.profiles_blob([fake_block(self.profiles, count + 1, 0) for count in range(25)], self.data)
        with self.assertRaises(ValueError):
            self.profiles.profiles_blob([fake_block(self.profiles, 1, 0)], self.data[:3])
        for ids in ([0], [32], [1, 1], [3, 5, 3]):
            with self.assertRaises(ValueError, msg=str(ids)):
                self.blob(ids)
        nan_block = fake_block(self.profiles, 1, 0)
        nan_block["main_bump"] = float("inf")
        with self.assertRaises(ValueError):
            self.profiles.profiles_blob([nan_block], self.data)

    def test_write_profiles_bin_describes_the_files_next_to_the_output(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            output = root / "vtoon_lit_profile.hlsli"
            for name in self.profiles.DATA_FILES:
                (root / name).write_bytes(name.encode() * 3)
            blob = self.profiles.write_profiles_bin(output, [fake_block(self.profiles, 4, 0)])
            self.assertEqual((root / "vtoon_profiles.bin").read_bytes(), blob)
            words = struct.unpack("<16I", blob[:64])
            for part, name in enumerate(self.profiles.DATA_FILES):
                data = (root / name).read_bytes()
                self.assertEqual((words[4 + part], words[8 + part]), (len(data), zlib.crc32(data) & 0xFFFFFFFF))

    def test_hlsl_reads_the_fields_in_the_order_the_generator_writes_them(self):
        shader = (VTOON / "vtoon_profile_data.hlsli").read_text(encoding="utf-8")
        loaded = re.findall(r"m\.(\w+) = ProfileVec\(base \+ (\d+)u \* 4u\);", shader)
        self.assertEqual([name for name, _ in loaded], list(self.profiles.FIELDS))
        self.assertEqual([int(index) for _, index in loaded], list(range(len(self.profiles.FIELDS))))
        self.assertIn(f"kProfileFields = {len(self.profiles.FIELDS)};", shader)
        self.assertIn("kProfileSlots = 16u", shader)
        self.assertIn("kProfileHeaderWords = 16u", shader)
        self.assertIn("kProfileBlockWords = 12u + kProfileFields * kProfileSlots * 4u", shader)
        self.assertIn("uint base = VToonBlockBase(bank) + 12u + slot * kProfileFields * 4u;", shader)
        self.assertIn("((bank < count) ? bank : 0u) * kProfileBlockWords", shader)
        self.assertIn("(count + 3u) & ~3u", shader)

    def test_asi_constants_match_the_generator(self):
        header = (VTOON / "vtoon_bump_gen9.hpp").read_text(encoding="utf-8")
        self.assertIn(f"kProfileFields = {len(self.profiles.FIELDS)}u", header)
        self.assertIn("kProfileSlots = 16u", header)
        self.assertIn("kProfileHeaderWords = 16u", header)
        self.assertIn("kProfileBlockWords = 12u + kProfileFields * kProfileSlots * 4u", header)
        self.assertIn("kProfileMagic = 0x31445056u", header)
        self.assertIn("kProfileMaxBanks = 24u", header)  # 24 avatars: the panels of the banks (21 MB each) fill the 512 MB of one raw buffer view
        self.assertEqual(self.profiles.PROFILE_MAGIC, 0x31445056)
        self.assertEqual(self.profiles.MAX_PROFILE_BANKS, 24)
        self.assertEqual(self.profiles.PROFILE_SLOTS, 16)
        self.assertEqual(self.profiles.PROFILE_HEADER_WORDS, 16)

    def test_asi_reads_the_blobs_in_the_order_the_generator_lists_them(self):
        asi = (VTOON / "vtoon_asi.cpp").read_text(encoding="utf-8")
        names = re.search(r"blobNames\[4\] = \{(.*?)\};", asi, re.S).group(1)
        listed = re.findall(r'L"VToonTrace_(\w+)\.bin"', names)
        self.assertEqual(listed, [name[len("vtoon_"):-len(".bin")] for name in self.profiles.DATA_FILES])


class AsiLoadsAvatarsAsDataTest(unittest.TestCase):
    def read(self, name):
        return (VTOON / name).read_text(encoding="utf-8")

    def test_asi_checks_every_blob_against_the_profile_header_before_shaders_use_them(self):
        asi = self.read("vtoon_asi.cpp")
        self.assertIn('ReadSidecar(folder + L"VToonTrace_profiles.bin"', asi)
        self.assertIn("vtoon_gen9::ParseProfiles(", asi)
        self.assertIn("!blobs[part].empty() && blobs[part].size() == info.sizes[part]", asi)
        self.assertIn("vtoon_gen9::Crc32(blobs[part].data(), blobs[part].size()) == info.crcs[part]", asi)
        self.assertIn("blobs[0].size() != static_cast<size_t>(vtoon_gen9::kPanelBankBytes) * info.banks", asi)
        self.assertNotIn("vtoon_bank_info", asi)
        self.assertNotIn("kExpectedBanks", asi)
        self.assertNotIn("kBuildId", asi)

    def test_sizes_are_capped_before_allocating_and_exceptions_never_reach_the_game(self):
        asi = self.read("vtoon_asi.cpp")
        self.assertIn("static_cast<long long>(info.sizes[part]) + 1", asi)
        self.assertIn("std::unique_ptr<FILE", asi)
        self.assertIn("catch (...)", asi)
        self.assertIn("return RunBody(module);", asi)

    def test_build_ships_the_profile_file_and_shaders_bake_no_avatar(self):
        self.assertIn("copy /y vtoon_profiles.bin VToonTrace_profiles.bin", self.read("build_trace.bat"))
        for name in ("vtoon_deferred.hlsl", "vtoon_mask.hlsl", "vtoon_material.hlsl"):
            text = self.read(name)
            self.assertIn('#include "vtoon_profile_data.hlsli"', text, name)
            self.assertNotIn("vtoon_profiles.hlsli", text, name)
            self.assertNotIn("vtoon_lit_profile.hlsli", text, name)

    def test_profile_buffer_is_bound_wherever_the_profile_shaders_run(self):
        roots = self.read("vtoon_gen9.hpp")
        self.assertIn("params[10].Descriptor = {5,3,D3D12_ROOT_DESCRIPTOR_FLAG_DATA_STATIC};", roots)
        self.assertIn("d.NumParameters = 13;", roots)
        self.assertIn("params[6].Descriptor = {5, 3, D3D12_ROOT_DESCRIPTOR_FLAG_DATA_STATIC};", roots)
        live = self.read("vtoon_live.hpp") + self.read("vtoon_deferred_draw.hpp")
        self.assertIn("SetGraphicsRootShaderResourceView(10, vtoon_gen9::profileBuffer->GetGPUVirtualAddress())", live)
        self.assertIn("SetGraphicsRootShaderResourceView(6, vtoon_gen9::profileBuffer->GetGPUVirtualAddress())", live)
        self.assertIn("SetGraphicsRootUnorderedAccessView(7, vtoon_gen9::g_defCbProbe", live)
        # a draw is only replaced when the profile buffer exists, so a shader never runs with its root SRV unbound
        self.assertEqual(live.count("!vtoon_gen9::profileBuffer"), 1)
        self.assertIn("vtoon_gen9::masks && vtoon_gen9::profileBuffer && vtoon_gen9::frame.load()", live)
        # the WARP mask draws bind it too, and count the debug layer's errors after them
        link = self.read("vtoon_link_test.hpp")
        self.assertIn("SetGraphicsRootShaderResourceView(10, vtoon_gen9::profileBuffer->GetGPUVirtualAddress())", link)
        self.assertIn("debug layer errors after the normal-map draws", link)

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
