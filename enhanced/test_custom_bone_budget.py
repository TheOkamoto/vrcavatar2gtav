"""Gen9 build budgets, checked without the builder, Blender or the game."""

import ast
import os
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib


COMMON = Path(__file__).resolve().parents[1] / "scripts" / "common_tools"
with patch.object(sys, "path", [str(COMMON), *sys.path]):
    import eye_blink_helper as blinking
    import hand_skeleton_helper as skeleton
    import physbone_helper as physics
    import u2r_constraints_layer as constraints
    import universal_gtav_rigging_layer as rigging
    import vrc2gtav_paths as project_paths


class CustomBoneBudgetTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        environment = patch.dict(os.environ, {"VRC2GTAV_BUILD_GEN9": "1"})
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop(skeleton.GEN9_CUSTOM_LIMIT_VARIABLE, None)
        os.environ.pop(skeleton.GEN9_PAGE_GROWTH, None)

    def fragment(self, vanilla, matrices=0):
        path = self.folder / f"ped_{vanilla}_{matrices}.yft"
        payload = bytearray(0x8000)
        struct.pack_into("<Q", payload, 0x130, vanilla)
        if matrices:
            struct.pack_into("<Q", payload, 0xA8, 0x50004000)
            payload[0x4010:0x4012] = bytes((matrices, matrices))
        path.write_bytes(struct.pack("<4sIII", b"RSC7", 171, 0xA0001000, 0xB0000000) + zlib.compress(payload)[2:-4])
        return path

    def test_streamed_palette_and_full_animator_skeleton(self):
        for vanilla, matrices, blink_max, plain_max in (
            (354, 0, 154, 158), (317, 0, 188, 188), (282, 0, 188, 188),
            (105, 0, 188, 188), (106, 106, 188, 188), (254, 254, 82, 86), (508, 0, 0, 4),
        ):
            path = self.fragment(vanilla, matrices)
            self.assertEqual(rigging.streamed_ped_custom_bone_budget(path, True), blink_max)
            self.assertEqual(rigging.streamed_ped_custom_bone_budget(path, False), plain_max)
        with self.assertRaisesRegex(ValueError, "skeleton limits"):
            rigging.streamed_ped_custom_bone_budget(self.fragment(509), True)

    def test_matrix_limit_depends_on_the_fragment_and_exact_opt_in(self):
        os.environ[skeleton.GEN9_CUSTOM_LIMIT_VARIABLE] = "999"
        for vanilla, budget in ((246, 90), (239, 97), (227, 109), (241, 95), (248, 88), (254, 82)):
            path = self.fragment(vanilla, vanilla)
            self.assertEqual(rigging.streamed_ped_custom_bone_budget(path, True), budget)
            self.assertEqual(rigging.streamed_ped_custom_bone_budget(path, True, include_blink=True), budget + 4)
            self.assertEqual(rigging.streamed_ped_custom_bone_budget(path, False), budget + 4)
            for flag in ("0", "", "false", "1 ", "1"):
                with patch.dict(os.environ, VRC2GTAV_GEN9_ALLOW_PAGE_GROWTH=flag):
                    self.assertEqual(rigging.streamed_ped_custom_bone_budget(path, True), 188 if flag == "1" else budget)

    def test_component_uses_actual_vanilla_count(self):
        for vanilla, budget in ((98, 153), (100, 151), (104, 147), (130, 121), (251, 0)):
            path = self.fragment(vanilla, vanilla)
            self.assertEqual(rigging.component_ped_custom_bone_budget(True, path), budget)
            self.assertEqual(rigging.component_ped_custom_bone_budget(False, path), budget + 4)
        self.assertEqual(rigging.component_ped_custom_bone_budget(True), 128)
        with self.assertRaisesRegex(ValueError, "skeleton limits"):
            rigging.component_ped_custom_bone_budget(True, self.fragment(252))

    def test_streamed_budget_matches_builder_whitelist(self):
        # Read the literal whitelist without importing Blender. Include every optional helper and jaw.
        tree = ast.parse((COMMON / "universal_gtav_builder.py").read_text(encoding="utf-8"))
        base = next(ast.literal_eval(node.value) for node in ast.walk(tree)
                    if isinstance(node, ast.Assign) and isinstance(node.value, ast.Set)
                    and any(isinstance(target, ast.Name) and target.id == "target_bones" for target in node.targets))
        base.update(("FACIAL_jaw",), skeleton.GTAV_FINGER_BONE_NAMES, skeleton.EXTRA_ARM_HELPER_BONES, skeleton.EXTRA_THIGH_HELPER_BONES)
        for enabled in (True, False):
            palette, _removed = blinking.prepare_ydd_blink_bone_set(
                base, enable_eye_blink=enabled, custom_bone_count=physics.MAX_CUSTOM_PHYSBONES_PER_PED,
            )
            budget = rigging.streamed_ped_custom_bone_budget(self.fragment(254), enabled)
            self.assertEqual(len(palette) + budget, 255)

    def test_override_cannot_bypass_hard_limits_or_leak_into_legacy(self):
        path = self.fragment(104, 104)
        for value, streamed, component in (("0", 0, 0), (" 140 ", 140, 140), ("999", 188, 147), ("", 188, 147)):
            os.environ[skeleton.GEN9_CUSTOM_LIMIT_VARIABLE] = value
            self.assertEqual(rigging.streamed_ped_custom_bone_budget(path, True), streamed)
            self.assertEqual(rigging.component_ped_custom_bone_budget(True, path), component)
        for value in ("-1", "auto", "1.5"):
            os.environ[skeleton.GEN9_CUSTOM_LIMIT_VARIABLE] = value
            with self.assertRaisesRegex(ValueError, skeleton.GEN9_CUSTOM_LIMIT_VARIABLE):
                rigging.streamed_ped_custom_bone_budget(path, True)
        os.environ.pop("VRC2GTAV_BUILD_GEN9")
        self.assertEqual(rigging.streamed_ped_custom_bone_budget(path, True), 128)
        self.assertEqual(rigging.component_ped_custom_bone_budget(True, path), 128)

    def test_unreadable_fragment_never_gets_the_player_budget(self):
        path = self.folder / "missing.yft"
        with self.assertRaisesRegex(ValueError, "skeleton size"):
            rigging.streamed_ped_custom_bone_budget(path, True)
        path.write_bytes(b"RSC7")
        with self.assertRaisesRegex(ValueError, "skeleton size"):
            rigging.component_ped_custom_bone_budget(True, path)

    def test_constraint_planner_counts_eyelids_once_in_each_format(self):
        armature = SimpleNamespace(data=SimpleNamespace(bones=[]))
        for ped_format, vanilla, matrices, budget in (
            ("componentpeds", 130, 130, 121), ("streamedpeds", 354, 0, 154),
            ("streamedpeds", 254, 254, 82), ("streamedpeds", 254, 0, 188),
        ):
            path = self.fragment(vanilla, matrices)
            manifest = {"skeleton_yft": str(path)}
            specs = [("hair", "strand", (), ("base", "tip"))] * 30
            for marker in ([], ["--in-blender"]):
                command = ["tool", "--", *marker, "--manifest=missing.json"]
                with patch.object(sys, "argv", command), patch.object(constraints, "extract_unity_constraints", return_value=[{}]), \
                        patch.object(constraints, "plan_constraints_for_rig", return_value={}) as planner:
                    constraints.prepare_blender_constraint_plan(
                        manifest, project_paths, armature, armature, {}, specs, set(), "auto", ped_format, lambda name: name,
                    )
                    parameters = planner.call_args.kwargs
                    self.assertEqual(parameters["used_custom_bones"], 64)
                    self.assertEqual(parameters["max_custom_bones"], budget + 4)
                    packed = (rigging.component_ped_custom_bone_budget(True, path) if ped_format == "componentpeds"
                              else rigging.streamed_ped_custom_bone_budget(path, True))
                    self.assertEqual(packed, budget)

    def test_build_warns_only_over_snapshot_limit_in_enhanced(self):
        chains = [{"bones": [None] * 4}] * 47
        blinks = [{"bones": [None] * 4}]
        with patch("builtins.print") as report:
            constraints.warn_sync_node_limit("ig_test", chains, blinks, [{}] * 63)
            report.assert_not_called()
            constraints.warn_sync_node_limit("ig_test", chains, blinks, [{}] * 64)
            self.assertIn("ig_test: 257 sync nodes exceed 256", report.call_args.args[0])
            for value in ("0", "false", ""):
                with patch.dict(os.environ, VRC2GTAV_BUILD_GEN9=value):
                    constraints.warn_sync_node_limit("ig_test", chains, blinks, [{}] * 64)
            report.assert_called_once()

    def test_flat_armature_guard_after_constraints(self):
        oversized = SimpleNamespace(data=SimpleNamespace(bones=[None] * 256))
        with self.assertRaisesRegex(ValueError, "255 bones"):
            skeleton.bones_follow_yft_order(oversized, [])

    def test_more_chains_fit_without_changing_legacy_packing(self):
        names = [f"Hair_{index}_Strand" for index in range(85)]
        records = [{"root_bone": name, "spoke_bones": [name, name + "_tip"], "parent_bone": "SKEL_Head"} for name in names]
        path = self.fragment(354)
        packed = physics.pack_physbone_chains_to_gtav_budget
        limit = rigging.streamed_ped_custom_bone_budget(path, True)
        expanded = packed(records, max_custom_bones=limit)
        self.assertEqual((len(expanded["chains"]), len(expanded["custom_bones"])), (77, 154))
        self.assertEqual(len(expanded["discarded_chains"]), 8)
        scene = self.folder / "avatar.unity"
        scene.touch()
        with patch.object(physics, "extract_unity_scene_physbones", return_value={"loaded": True, "chains": records}):
            resolved = physics.resolve_character_physbones(
                {"avatar_id": "test"}, override_source="unity", override_unity_scene=scene, unity_assets_root=self.folder,
                max_custom_bones=rigging.streamed_ped_custom_bone_budget(self.fragment(254), True),
            )
        self.assertEqual(resolved["metadata"]["custom_bones_limit"], 188)
        self.assertEqual(len(resolved["chains"]), 85)
        self.assertEqual(resolved["discarded_chains"], [])
        os.environ.pop("VRC2GTAV_BUILD_GEN9")
        legacy = packed(records, max_custom_bones=rigging.streamed_ped_custom_bone_budget(path, True))
        self.assertEqual(legacy, packed(records))
        self.assertEqual((len(legacy["chains"]), len(legacy["custom_bones"])), (64, 128))
        self.assertEqual(len(legacy["discarded_chains"]), 21)

    def test_manual_config_cannot_overrun_chain_or_ped(self):
        path = self.folder / "manual.cfg"

        def resolve(count, budget):
            names = ", ".join(f"PB_Test_{index}" for index in range(count))
            path.write_text(f"[chain.hair]\nchain_bones = {names}\nsource_bones = Hair\n", encoding="utf-8")
            return physics.resolve_character_physbones(
                {"avatar_id": "test"}, override_source="cfg", override_cfg_path=path,
                unity_assets_root=self.folder, max_custom_bones=budget,
            )

        self.assertEqual(len(resolve(16, 16)["custom_bones"]), 16)
        with self.assertRaisesRegex(ValueError, "16 bones"):
            resolve(17, 188)
        with self.assertRaisesRegex(ValueError, "budget"):
            resolve(16, 15)
        os.environ.pop("VRC2GTAV_BUILD_GEN9")
        self.assertEqual(len(resolve(17, 15)["custom_bones"]), 17)
