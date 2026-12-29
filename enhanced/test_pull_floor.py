"""The Enhanced writes a higher `pull` for a chain that nothing else takes to its gravity pose (the shawl of the Airi), and the Legacy writes what it was given.

The solver of the PhysBones ASI turns `gravity` into the rest pose a chain is pulled to and `pull` is the force that takes it there. `PB_Auto_shawl_L/R` of player_zero
(pull 0.061, spring 0, gravity 1, immobile 0) had no force to hang them while the avatar ran: the last bone was thrown to the side and the mesh stretched into a thin cord
to the tassel. Measured in the game on 29/12/2026: with pull 0.35 the tassels hang. The rule is narrow (free chains, pull < 0.1, spring < 0.1, gravity >= 0.5 after the
falloff: two chains of the 1353 in the game) and only runs with VRC2GTAV_BUILD_GEN9 == "1" (CS-18 in research/mudancas_codigo_compartilhado.md)."""

import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts" / "common_tools"))
import physbone_cfg_ini_layer as ini_layer  # noqa: E402

FIXTURE = """[General]
enabled = 1
chain_count = 2

[Chain_0]
name = PB_Auto_shawl_L
model = player_zero
parent_bone_tag = 45509
bone_count = 4
version = 1
integration_type = 1
pull = 0.061000
spring = 0.000000
stiffness = 0.200000
gravity = 1.000000
gravity_falloff = 0.000000
immobile = 0.000000
immobile_type = 0
limit_type = 1
max_angle_x = 90.200000
max_angle_z = 45.000000
is_animated = 0
bone_0_name = PB_Auto_shawl_L_0
bone_0_tag = 63923
bone_0_max_angle = 90.200000
bone_0_joints = 2
bone_0_local_pos = 0.2380748, 0.0657655, 0.0370505
bone_0_local_rot = 0.6829577, 0.7252587, 0.0849707, 0.0186691
bone_0_limit_axis = -0.0066546, 0.9997436, 0.0216435
bone_1_name = PB_Auto_shawl_L_1
bone_1_tag = 63924
bone_1_max_angle = 90.200000
bone_1_joints = 2
bone_1_local_pos = -0.0016403, 0.2464231, 0.0053348
bone_1_local_rot = 0.0335103, 0.0464098, 0.0095448, 0.9983146
bone_1_limit_axis = -0.0019793, 0.9999570, 0.0090585
bone_2_name = PB_Auto_shawl_L_2
bone_2_tag = 63925
bone_2_max_angle = 90.200000
bone_2_joints = 2
bone_2_local_pos = -0.0004749, 0.2399077, 0.0021733
bone_2_local_rot = 0.0224654, -0.0792530, 0.0030682, 0.9965966
bone_2_limit_axis = 0.0302925, 0.9961973, 0.0816899
bone_3_name = PB_Auto_shawl_L_3
bone_3_tag = 63926
bone_3_max_angle = 90.200000
bone_3_joints = 1
bone_3_local_pos = 0.0063094, 0.2074905, 0.0170146
bone_3_local_rot = 0.1276978, 0.0674646, 0.0600766, 0.9876906
bone_3_limit_axis = 0.0000000, 1.0000000, 0.0000000

[Chain_1]
name = PB_Auto_HipsTassel_L
model = player_zero
parent_bone_tag = 11816
bone_count = 4
version = 1
integration_type = 0
pull = 0.200000
spring = 0.717000
stiffness = 0.200000
gravity = 0.432000
gravity_falloff = 0.924000
immobile = 0.000000
immobile_type = 0
limit_type = 1
max_angle_x = 45.000000
max_angle_z = 45.000000
is_animated = 0
collision_radius = 0.014830
collider_count = 0
bone_0_name = PB_Auto_HipsTassel_L_0
bone_0_tag = 11231
bone_0_max_angle = 45.000000
bone_0_joints = 1
bone_0_local_pos = -0.1845388, 0.0773946, -0.1611870
bone_0_local_rot = 0.5082278, 0.6423720, -0.4728952, 0.3247045
bone_0_limit_axis = -0.0000001, 0.8181477, 0.5750082
bone_1_name = PB_Auto_HipsTassel_L_1
bone_1_tag = 11232
bone_1_max_angle = 45.000000
bone_1_joints = 2
bone_1_local_pos = -0.0000000, 0.0337491, 0.0000001
bone_1_local_rot = 0.2458015, 0.3117460, 0.0917509, 0.9132239
bone_1_limit_axis = 0.1760922, 0.9373066, 0.3007452
bone_2_name = PB_Auto_HipsTassel_L_2
bone_2_tag = 11233
bone_2_max_angle = 45.000000
bone_2_joints = 1
bone_2_local_pos = 0.0193561, 0.0931542, -0.0301467
bone_2_local_rot = -0.2687241, -0.3697183, 0.0301838, 0.8889233
bone_2_limit_axis = -0.0000006, 0.8181493, 0.5750058
bone_3_name = PB_Auto_HipsTassel_L_3
bone_3_tag = 11234
bone_3_max_angle = 45.000000
bone_3_joints = 1
bone_3_local_pos = -0.0000001, 0.0657536, 0.0000000
bone_3_local_rot = -0.0250982, -0.0335250, 0.0053199, 0.9991086
bone_3_limit_axis = 0.0000000, 0.7071067, 0.7071068
"""


def written_pull(ini_text, chain_name, enhanced):
    """The `pull` the writer puts in the ini for `chain_name` when the ini given holds `ini_text` (the writer reads the chains of the file and writes them back)."""
    environment = {"VRC2GTAV_BUILD_GEN9": "1"} if enhanced else {"VRC2GTAV_BUILD_GEN9": "0"}
    with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, environment):
        source = Path(folder) / "source.ini"
        source.write_text(ini_text, encoding="utf-8")
        records = ini_layer._load_ini_chain_records(source)
        target = Path(folder) / "GTAVPhysBones.ini"
        ini_layer.merge_physbone_asi_ini(target, records, target_ped_model="player_zero", own_chain_models=("player_zero",))
        text = target.read_text(encoding="utf-8")
    section = [part for part in re.split(r"\n(?=\[)", text) if re.search(r"^name = %s$" % re.escape(chain_name), part, re.M)][0]
    return float(re.search(r"^pull = (\S+)", section, re.M).group(1))


class PullForGravityRuleTest(unittest.TestCase):
    def test_the_airi_shawl_gets_the_floor_and_the_cases_around_it_do_not(self):
        rule = ini_layer.enhanced_pull_for_gravity
        self.assertAlmostEqual(rule(0.061, 0.0, 1.0, 0.0, 0.0), 0.35)  # PB_Auto_shawl_L/R of player_zero
        self.assertAlmostEqual(rule(0.05, 0.0, 0.6, 0.0, 0.0), 0.35 * 0.6)  # the floor follows the strength of the gravity
        self.assertAlmostEqual(rule(0.0, 0.0, -1.0, 0.0, 0.0), 0.35)  # gravity upwards counts the same
        self.assertEqual(rule(0.071, 0.017, 1.0, 0.0, 0.94), 0.071)  # the belts of ig_davenorton: held by their immobile
        self.assertEqual(rule(0.06, 0.68, 1.0, 0.0, 0.805), 0.06)  # the ribbon of ig_davenorton: spring and immobile
        self.assertEqual(rule(0.1, 0.0, 1.0, 0.3, 0.0), 0.1)  # the pants of ig_chef: pull 0.1 is not "almost none"
        self.assertEqual(rule(0.15, 0.0, 0.7, 0.0, 0.0), 0.15)  # the chains of player_two: pull 0.15
        self.assertEqual(rule(0.05, 0.0, 0.3, 0.0, 0.0), 0.05)  # a weak gravity needs no help
        self.assertEqual(rule(0.05, 0.0, 1.0, 0.6, 0.0), 0.05)  # the falloff leaves 0.4: weak
        self.assertEqual(rule(0.05, 0.5, 1.0, 0.0, 0.0), 0.05)  # a spring brings its own momentum
        self.assertEqual(rule(0.05, 0.0, 1.0, 0.0, 0.5), 0.05)  # the limit of immobile is the half
        self.assertEqual(rule(0.05, 0.0, 1.0, 0.0, 0.0, version=0), 0.05)  # the gravity of version 0 is an acceleration, not a pose
        self.assertEqual(rule(0.9, 0.0, 1.0, 0.0, 0.0), 0.9)  # a pull above the floor is never lowered
        self.assertEqual(rule(rule(0.061, 0.0, 1.0, 0.0, 0.0), 0.0, 1.0, 0.0, 0.0), 0.35)  # written again from an ini already fixed: the same value

    def test_the_writer_applies_it_only_on_the_enhanced(self):
        self.assertAlmostEqual(written_pull(FIXTURE, "PB_Auto_shawl_L", enhanced=True), 0.35, places=5)
        self.assertAlmostEqual(written_pull(FIXTURE, "PB_Auto_shawl_L", enhanced=False), 0.061, places=5)  # the Legacy: the value it was given
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("VRC2GTAV_BUILD_GEN9", None)
            with tempfile.TemporaryDirectory() as folder:
                source = Path(folder) / "source.ini"
                source.write_text(FIXTURE, encoding="utf-8")
                records = ini_layer._load_ini_chain_records(source)
                target = Path(folder) / "GTAVPhysBones.ini"
                ini_layer.merge_physbone_asi_ini(target, records, target_ped_model="player_zero", own_chain_models=("player_zero",))
                self.assertIn("pull = 0.061000", target.read_text(encoding="utf-8"))  # no variable at all: also the Legacy

    def test_the_other_chains_are_written_as_they_are(self):
        self.assertAlmostEqual(written_pull(FIXTURE, "PB_Auto_HipsTassel_L", enhanced=True), 0.2, places=5)
        self.assertAlmostEqual(written_pull(FIXTURE, "PB_Auto_HipsTassel_L", enhanced=False), 0.2, places=5)

    def test_it_is_stable_when_the_ini_is_merged_again(self):
        # the writer reads every chain of the ini and writes them back each time a ped is built: the value must not drift
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"VRC2GTAV_BUILD_GEN9": "1"}):
            source = Path(folder) / "source.ini"
            source.write_text(FIXTURE, encoding="utf-8")
            target = Path(folder) / "GTAVPhysBones.ini"
            for _ in range(3):
                records = ini_layer._load_ini_chain_records(source if not target.exists() else target)
                ini_layer.merge_physbone_asi_ini(target, records, target_ped_model="player_zero", own_chain_models=("player_zero",))
            pulls = re.findall(r"^pull = (\S+)", target.read_text(encoding="utf-8"), re.M)
        self.assertEqual(sorted(pulls), ["0.200000", "0.350000"])


class PullFloorEdgesTest(unittest.TestCase):
    """The edges the audits of 29/12/2026 found (Codex, agy)."""

    def test_a_value_that_is_not_a_number_leaves_the_pull_alone(self):
        rule = ini_layer.enhanced_pull_for_gravity
        nan = float("nan")
        self.assertEqual(rule(0.05, 0.0, nan, 0.0, 0.0), 0.05)  # min(1.0, nan) is 1.0 in Python: the gravity would have counted as full
        self.assertEqual(rule(0.05, 0.0, 1.0, nan, 0.0), 0.05)
        self.assertEqual(rule(0.05, nan, 1.0, 0.0, 0.0), 0.05)
        self.assertEqual(rule(0.05, 0.0, float("inf"), 0.0, 0.0), 0.05)

    def test_the_rule_gives_the_same_answer_for_the_value_and_for_the_value_read_back_from_the_ini(self):
        # the ini keeps 6 decimals: 0.4999996 is written 0.500000, and the second export used to decide differently from the first
        rule = ini_layer.enhanced_pull_for_gravity
        first = rule(0.061, 0.0, 0.4999996, 0.0, 0.0)
        again = rule(0.061, 0.0, round(0.4999996, 6), 0.0, 0.0)
        self.assertEqual(first, again)
        self.assertAlmostEqual(first, 0.35 * 0.5, places=6)
        self.assertEqual(rule(first, 0.0, 0.4999996, 0.0, 0.0), first)  # and writing the result again does not move it

    def test_the_variants_of_a_chain_follow_the_same_rule_with_their_own_parameters(self):
        import u2r_chain_variants

        def bones(item):
            return [{"local_pos": (0.0, 0.0, 0.0), "local_rot": (0.0, 0.0, 0.0, 1.0)}, {"local_pos": (0.0, 0.1, 0.0), "local_rot": (0.0, 0.0, 0.0, 1.0)}]

        chain = {"variants": [{"object": "Hair B", "pull": 0.05, "spring": 0.0, "gravity": 1.0, "immobile": 0.0},
                              {"object": "Hair C", "pull": 0.05, "spring": 0.5, "gravity": 1.0, "immobile": 0.0}]}
        record = {"config": {"pull": 0.2, "spring": 0.35, "gravity": 0.0, "gravity_falloff": 0.0, "immobile": 0.3, "version": 1}}
        with mock.patch.dict(os.environ, {"VRC2GTAV_BUILD_GEN9": "1"}):
            enhanced = u2r_chain_variants.ini_lines(chain, record, bones)
        with mock.patch.dict(os.environ, {"VRC2GTAV_BUILD_GEN9": "0"}):
            legacy = u2r_chain_variants.ini_lines(chain, record, bones)
        self.assertIn("variant_0_pull = 0.35", enhanced)  # almost no pull, no spring, gravity 1: the floor
        self.assertIn("variant_1_pull = 0.05", enhanced)  # it has a spring of its own: left alone
        self.assertIn("variant_0_pull = 0.05", legacy)  # the Legacy writes what it was given
        self.assertIn("variant_1_pull = 0.05", legacy)


    def test_a_variant_with_a_null_or_not_finite_parameter_does_not_stop_the_build_and_uses_the_chains_value(self):
        # audit round 3 and 3b (Codex N6, R2, R5; agy 5): a null, a text, a NaN or an infinity in a variant is replaced by the value of the chain, for the pull floor AND for the ini
        import u2r_chain_variants

        def bones(item):
            return [{"local_pos": (0.0, 0.0, 0.0), "local_rot": (0.0, 0.0, 0.0, 1.0)}, {"local_pos": (0.0, 0.1, 0.0), "local_rot": (0.0, 0.0, 0.0, 1.0)}]

        record = {"config": {"pull": 0.2, "spring": 0.0, "gravity": 1.0, "gravity_falloff": 0.0, "immobile": 0.0, "version": 1}}
        with mock.patch.dict(os.environ, {"VRC2GTAV_BUILD_GEN9": "1"}), mock.patch("builtins.print"):
            null_spring = u2r_chain_variants.ini_lines({"variants": [{"object": "Hair", "pull": 0.05, "spring": None}]}, record, bones)
            text_spring = u2r_chain_variants.ini_lines({"variants": [{"object": "Hair", "pull": 0.05, "spring": "abc"}]}, record, bones)
            nan_version = u2r_chain_variants.ini_lines({"variants": [{"object": "Hair", "pull": 0.05, "version": float("nan")}]}, record, bones)
            inf_gravity = u2r_chain_variants.ini_lines({"variants": [{"object": "Hair", "pull": 0.05, "gravity": float("inf")}]}, record, bones)
        for lines in (null_spring, text_spring, nan_version, inf_gravity):
            self.assertIn("variant_0_pull = 0.35", lines)  # the floor, decided with the chain's own spring 0, gravity 1, version 1
        self.assertIn("variant_0_spring = 0.0", null_spring)  # and the chain's value is WRITTEN, so the plugin runs the physics the floor was decided for
        self.assertIn("variant_0_spring = 0.0", text_spring)
        self.assertIn("variant_0_version = 1", nan_version)
        self.assertIn("variant_0_gravity = 1.0", inf_gravity)
        # with a value neither the variant nor the chain has, the plugin starts the variant with its own default (version 0): the floor does not apply
        bare = {"config": {"pull": 0.2, "spring": 0.0, "gravity": 1.0, "gravity_falloff": 0.0, "immobile": 0.0}}
        with mock.patch.dict(os.environ, {"VRC2GTAV_BUILD_GEN9": "1"}):
            lines = u2r_chain_variants.ini_lines({"variants": [{"object": "Hair", "pull": 0.05}]}, bare, bones)
        self.assertIn("variant_0_pull = 0.05", lines)
        self.assertNotIn("variant_0_version", "\n".join(lines))
        # the Legacy writes what it always wrote
        with mock.patch.dict(os.environ, {"VRC2GTAV_BUILD_GEN9": "0"}):
            legacy = u2r_chain_variants.ini_lines({"variants": [{"object": "Hair", "pull": 0.05, "spring": None}]}, record, bones)
        self.assertIn("variant_0_pull = 0.05", legacy)
        self.assertNotIn("variant_0_spring", "\n".join(legacy))


if __name__ == "__main__":
    unittest.main()
