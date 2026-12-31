"""The chains of PhysBones simulate relative to a point near the ped, not to the world's origin (shared with the Legacy).

Enhanced, 30/12/2026: the ribbons of Sophina (two bones, the second 6.5 mm from the first) shook all the time at the airport (y -3044) and not near the map's origin. float32
steps are 0.24 mm there; the solver added the ped's world position to every point and subtracted the points again each frame, so every point was rounded to that grid and a
step of it turned a segment of 6.5 mm by 2 degrees (a 68 mm ear turns 0.2 degrees). `RebaseToSimOrigin` hands the solver the entity matrix relative to an origin that follows
the ped (it moves after 32 m, the state of the chains moves with it). The behaviour is proved by `gtav_physbones_precision_test.cpp` on the real solver with the ribbon and ear
data of ig_marnie; this module runs it with Visual Studio's compiler (the solver includes windows.h, so only Windows can) and keeps the code wired to it (the mirror in the Unity
plugin is checked by `test_physbones_mirror.py`).
"""

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parent.parent
SOURCES = REPO / "scripts" / "physbones_asi"
SOLVER = (SOURCES / "gtav_physbones_solver.hpp").read_text(encoding="utf-8")
CONFIG = (SOURCES / "gtav_physbones_config.hpp").read_text(encoding="utf-8")
GIZMOS = (SOURCES / "gtav_physbones_gizmos.hpp").read_text(encoding="utf-8")
CPP_TEST = (SOURCES / "gtav_physbones_precision_test.cpp").read_text(encoding="utf-8")


def code_only(text):
    return re.sub(r"//[^\n]*|/\*.*?\*/", "", text, flags=re.S)


def body_of(code, header, closer="\n}\n"):
    """The text of the block that starts at `header`, up to its closing token in column 0 (a struct closes with `};`)."""
    start = code.index(header)
    return code[start: code.index(closer, start)]


class SimOriginWiringTest(unittest.TestCase):
    def test_the_helper_rebases_after_thirty_two_metres_and_moves_the_whole_state_of_every_chain(self):
        code = code_only(SOLVER)
        self.assertIn("constexpr float kSimOriginRebaseDistance = 32.0f;", code)  # float32 steps are 0.004 mm at 32 m: a 6.5 mm segment turns 0.03 degrees per step
        shift = body_of(code, "inline void ShiftChainState(")
        for field in ("worldPos", "prevWorldPos", "prevPosePos", "lastFramePose"):
            self.assertIn(f"for (Vec3& point : chain.{field}) point = VecAdd(point, shift);", shift)
        for field in ("prevEntWorldPos", "prevRootWorldPos", "lastFrameEnt"):
            self.assertIn(f"chain.{field} = VecAdd(chain.{field}, shift);", shift)
        self.assertNotIn("StepOffset", shift)  # node minus root: it does not depend on the origin
        rebase = body_of(code, "inline Mat34V RebaseToSimOrigin(")
        self.assertIn("if (!std::isfinite(entityPos.coord_x) || !std::isfinite(entityPos.coord_y) || !std::isfinite(entityPos.coord_z)) return entityWorldMtx;", rebase)  # a corrupt position never becomes the origin
        self.assertEqual(rebase.count("origin = entityPos;"), 2)  # the first call AND the move after the shift of the chains
        self.assertIn("    if (!originSet) {\n        origin = entityPos;\n        originSet = true;\n    } else if", rebase)
        self.assertIn("VecLen(VecSub(entityPos, origin)) > kSimOriginRebaseDistance", rebase)
        self.assertIn("const Vec3 shift = VecSub(origin, entityPos);", rebase)  # the points stay where they are in the world: old origin minus new origin
        self.assertIn("for (PhysBoneChain& chain : chains) ShiftChainState(chain, shift);", rebase)
        for axis in "xyz":
            self.assertIn(f"relative.col3[{'xyz'.index(axis)}] = entityPos.coord_{axis} - origin.coord_{axis};", rebase)

    def test_the_ped_update_hands_the_relative_matrix_to_the_solver_and_to_the_colliders(self):
        code = code_only(SOLVER)
        update = body_of(code, "inline void UpdatePedChainsAndBuildSync(")
        self.assertIn("const Mat34V entityRelMtx = RebaseToSimOrigin(slot.simOrigin, slot.simOriginSet, slot.chains, entityWorldMtx);", update)
        self.assertIn("chain_ref, entityRelMtx, parentObjMtx, deltaTime,", update)  # the solver
        self.assertIn("PlaceCollider(collider_cfg, MulMat34(entityRelMtx, boneObj), colliderWorld[colliderCount])", update)  # the colliders meet the chains in the same frame
        self.assertNotIn("chain_ref, entityWorldMtx", update)
        self.assertEqual(update.count("MulMat34(entityWorldMtx, boneObj)"), 1)  # only the collider that the gizmos draw in the world
        self.assertIn("slot.debugColliders.push_back(shownCollider);", update)
        self.assertIn("<< entityWorldMtx.col3[0]", update)  # the trace keeps the world values
        self.assertIn("localMats, objMats, localQuats, outCount, colliderWorld, colliderCount);", update)  # the placed colliders reach the solver (the last two arguments have defaults)
        self.assertIn("traceRow.precision(6);", update)  # micrometres: four decimals (0.1 mm) cannot show a ribbon of 6.5 mm turning

    def test_the_slot_keeps_the_origin_and_the_gizmos_draw_the_chains_in_the_world(self):
        slot = body_of(code_only(CONFIG), "struct TrackedPedSlot", "\n};\n")
        self.assertIn("Vec3 simOrigin{};", slot)
        self.assertIn("bool simOriginSet = false;", slot)
        self.assertTrue(slot.rstrip().endswith("Vec3 simOrigin{};\n    bool simOriginSet = false;"))  # both new fields close the struct, in this order
        gizmos = code_only(GIZMOS)
        self.assertIn("const Vec3 nodeNow = VecAdd(chain.worldPos[idx], slot.simOrigin);", gizmos)
        self.assertIn("VecAdd(chain.worldPos[idx + 1], slot.simOrigin)", gizmos)
        self.assertEqual(gizmos.count("slot.simOrigin"), 2)  # no node is drawn without the origin: the line between two nodes and the ring of each one use the same shifted point

    def test_the_solver_of_one_chain_is_not_told_about_the_origin(self):
        compute = body_of(code_only(SOLVER), "inline void ComputeChainMatrices(")
        self.assertNotIn("simOrigin", compute)  # it simulates whatever frame it is given: the same function serves the Legacy and the tests
        self.assertIn("const Vec3 entWorldPos{", compute)


class SimOriginProofTest(unittest.TestCase):
    def test_the_cpp_test_covers_the_airport_the_origin_the_run_and_the_teleport(self):
        for text in (
            "the first call puts the origin where the ped stands",
            "a ped 20 m away keeps the origin and is 20 m from it",
            "past the limit the origin moves to the ped",
            "a corrupt position does not move the origin",
            "a corrupt first position does not become the origin",
            "the rebase keeps every point of the state where it was in the world (all seven fields)",
            "the offsets of the nodes to the root do not depend on the origin",
            "%s standing: the airport and the origin give the same chain (within 0.01 degrees)",
            "%s standing at the airport: the motion is smooth (roughness below 0.01 degrees)",
            "%s: without the rebase the airport was rough (the bug: roughness above 0.05 degrees)",
            "running 80 m (two rebases): no jump of the chain from one frame to the next",
            "running 80 m: the airport and the origin agree within 0.2 degrees",
            "a teleport of 6.8 km leaves the chain finite",
            "running 80 m produced the whole trace",
            "the collider touches the ribbon at the origin and at the airport",
            "the collider really deflects the ribbon",
            "a collider across a rebase: the airport and the origin agree within 0.2 degrees",
            "a collider pushes the ribbon the same way at the airport and at the origin (within 0.01 degrees)",
            "after the teleport the chain settles (no jump from 1.5 s on)",
            "{0.4214130f, 0.0045589f, -0.0460999f}",  # the shoe ribbon of ig_marnie, as in GTAVPhysBones.ini
            "{0.0f, 0.0064657f, 0.0f}",
            "kAirportX = -1336.0, kAirportY = -3044.0",
        ):
            self.assertIn(text, CPP_TEST)

    def test_the_cpp_test_compiles_and_passes_on_windows(self):
        if os.environ.get("VRC2GTAV_MUTATIONS_RUNNING") == "1":  # inside the mutation check every case would compile the same file again: the texts pinned above carry the mutations
            self.skipTest("the mutation check does not compile the C++ test again and again")
        if os.name != "nt":
            self.skipTest("the solver includes windows.h: only a Windows machine compiles it")
        sys.path.insert(0, str(REPO / "scripts" / "common_tools"))
        try:
            import u2r_cloth_motion  # the builder of the C++ checks of the suite: g++ or clang++ when there is one, else cl.exe of Visual Studio
        except ImportError:
            self.skipTest("the builder of the C++ checks needs numpy")

        with tempfile.TemporaryDirectory() as folder:
            with patch.object(u2r_cloth_motion.shutil, "which", return_value=None):  # the skeleton header uses __try: only the compiler of Visual Studio takes the solver, never a MinGW on the PATH
                binary = u2r_cloth_motion.build_harness(folder, SOURCES / "gtav_physbones_precision_test.cpp", "physbones_precision_test")
            if binary is None:
                self.skipTest("no Visual Studio on this machine: the wiring tests above still run")
            done = subprocess.run([str(binary)], capture_output=True, text=True, errors="replace", timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout[-2500:])
        self.assertIn("OK: simulation origin (0 failures)", done.stdout)
        self.assertNotIn("FAIL", done.stdout)


class ShortChainSmoothingWiringTest(unittest.TestCase):
    """CS-25: what is drawn of a chain shorter than 3 cm is smoothed in the frame of its parent (the proof that it works is the C++ test; this keeps the code wired to it)."""

    def test_the_helper_smooths_two_stages_in_the_frame_of_the_parent_and_leaves_long_chains_alone(self):
        code = code_only(SOLVER)
        self.assertIn("constexpr float kShortChainLength = 0.03f;", code)
        self.assertIn("constexpr float kShortChainSmoothTau = 0.06f;", code)
        helper = body_of(code, "inline bool SmoothShortChainOffsets(")
        self.assertIn("const float shortTau = segment < kShortChainLength ? kShortChainSmoothTau * (1.0f - segment / kShortChainLength) : 0.0f;", helper)
        self.assertIn("const float tau = shortTau > g_cfg.drawSmoothSeconds ? shortTau : g_cfg.drawSmoothSeconds;", helper)  # every chain has the floor of the ini
        self.assertIn("if (g_cfg.drawSmoothSeconds <= 0.0f) {\n        chain.smoothReady = false;", helper)  # draw_smoothing_ms = 0 is a real switch: every chain, the short ones too, is drawn as simulated
        self.assertLess(helper.index("g_cfg.drawSmoothSeconds <= 0.0f"), helper.index("const float shortTau"))
        self.assertIn("if (tau <= 1e-4f) {\n        chain.smoothReady = false;\n        return false;", helper)  # nothing to smooth: nothing is drawn differently, and the state is cleared
        self.assertIn("const float step = ValidChainStep(deltaTime);", helper)  # a nan time or a bad ini limit never reaches the stages
        valid = body_of(code, "inline float ValidChainStep(")
        self.assertIn("if (!std::isfinite(deltaTime) || deltaTime <= 0.0f) return 0.0f;", valid)
        self.assertIn("(std::isfinite(g_cfg.maxDeltaTime) && g_cfg.maxDeltaTime > 0.0f) ? g_cfg.maxDeltaTime : 0.05f", valid)
        self.assertIn("float clampedDt = ValidChainStep(deltaTime);", code)  # the simulation takes its step the same way
        self.assertTrue(helper.rstrip().endswith("return true;"))
        self.assertIn("const Quat inverse = QuatConj(parentRot);", helper)  # the frame of the parent: a turn of the body is never smoothed
        self.assertIn("const float alpha = 1.0f - std::exp(-step / tau);", helper)  # the same smoothing at any frame rate
        self.assertIn("chain.smoothFirst[idx] = VecAdd(chain.smoothFirst[idx], VecScale(VecSub(local, chain.smoothFirst[idx]), alpha));", helper)
        self.assertIn("chain.smoothSecond[idx] = VecAdd(chain.smoothSecond[idx], VecScale(VecSub(chain.smoothFirst[idx], chain.smoothSecond[idx]), alpha));", helper)
        self.assertIn("renderPos[idx] = VecAdd(renderPos[0], QuatRotateVec(parentRot, chain.smoothSecond[idx]));", helper)
        self.assertIn("if (!chain.smoothReady || chain.smoothFirst.size() != node_count || chain.smoothSecond.size() != node_count) {", helper)  # the first frame starts from what is drawn

    def test_the_solver_draws_through_the_helper_and_any_chain_that_starts_again_starts_clean(self):
        compute = body_of(code_only(SOLVER), "inline void ComputeChainMatrices(")
        self.assertEqual(compute.count("const bool drawnSmoothed = SmoothShortChainOffsets(chain, renderPos, node_count, parentWorldRot, deltaTime);\n    if (drawnSmoothed) {"), 1)
        self.assertLess(compute.index("SmoothShortChainOffsets("), compute.index("renderDir[idx] = VecNorm("))  # before the directions are taken from the drawn points
        self.assertLess(compute.index("simulatedPos[idx] = renderPos[idx];"), compute.index("SmoothShortChainOffsets("))  # what the simulation drew is kept before the smoothing
        # in contact with a collider the drawn chain goes back to the simulated one, which solved the collider and the cone limit on the right side (a second collision of the lagging drawn pose pushed it to the wrong side)
        self.assertNotIn("CollideChain(chain, colliders, colliderCount, drawn", compute)
        self.assertIn("const float wanted = chain.collidedLast ? 1.0f : 0.0f;", compute)
        self.assertIn("const float ease = wanted > chain.contactWeight ? 0.008f : 0.10f;", compute)  # quickly in, slowly out
        self.assertIn("chain.contactWeight += (wanted - chain.contactWeight) * (1.0f - std::exp(-ValidChainStep(deltaTime) / ease));", compute)
        self.assertIn("renderPos[idx] = VecAdd(renderPos[idx], VecScale(VecSub(simulatedPos[idx], renderPos[idx]), chain.contactWeight));", compute)
        self.assertIn("    } else {\n        chain.contactWeight = 0.0f;\n    }", compute)  # smoothing off: nothing to blend
        # the average of poses that respect their cones is not a cone: the cone of every joint of a smoothed chain is held again, in order, on the corrected parent
        final = compute[compute.index("Quat worldRotOut[kMaxBonesPerChain]{};"):]
        final = final[: final.index("worldRotOut[node_count - 1] =")]
        self.assertIn("if (drawnSmoothed && chain.limitType > 0) {", final)
        self.assertIn("curDir = ClampDrawnConeDirection(curDir, limitAxis, maxDeg * (kPi / 180.0f));", final)
        self.assertIn("const Vec3 limitAxis = VecNorm(QuatRotateVec(restNodeRot, simBones[idx].limitAxisLocal));", final)
        self.assertLess(final.index("Quat restNodeRot ="), final.index("ClampDrawnConeDirection("))
        self.assertLess(final.index("ClampDrawnConeDirection("), final.index("renderPos[idx + 1] = VecAdd(renderPos[idx], VecScale(curDir, chain.segLengths[idx]));"))
        clamp = body_of(code_only(SOLVER), "inline Vec3 ClampDrawnConeDirection(")
        self.assertIn("if (VecLen(tangent) <= 1e-6f) return limitAxis;", clamp)  # a direction opposite to the axis has no tangent: it goes to the axis
        self.assertIn("tangent = VecSub(tangent, VecScale(limitAxis, VecDot(tangent, limitAxis)));", clamp)  # near 180 degrees the first subtraction is rounding: what is left of the axis is taken out again
        self.assertLess(clamp.index("VecDot(tangent, limitAxis)"), clamp.index("VecLen(tangent) <= 1e-6f"))
        self.assertIn("if (std::acos(cosine) <= maxAngle) return dir;", clamp)
        self.assertIn("chain.contactWeight = 0.0f;\n        chain.collidedLast = false;", compute[: compute.index("chain.initialized = true;")])  # a chain that starts again starts free
        self.assertIn("chain.smoothReady = false;", compute[: compute.index("chain.initialized = true;")])  # the start again branch

    def test_the_floor_is_one_key_of_the_ini_with_thirty_milliseconds_as_the_default(self):
        config = code_only(CONFIG)
        self.assertIn("float drawSmoothSeconds = 0.03f;", config)
        self.assertIn('} else if (key == "draw_smoothing_ms") {', config)
        self.assertIn("if (ParseUnitLimit(val.c_str(), 0.0f, 200.0f, millis)) outCfg.drawSmoothSeconds = millis * 0.001f;", config)  # a bad value (a word, an empty text, 30xyz, 0,05) keeps the default
        self.assertNotIn("atof(val.c_str())));\n                outCfg.drawSmoothSeconds", config)

    def test_the_new_field_of_the_plugin_config_is_the_last_one(self):
        plugin = body_of(code_only(CONFIG), "struct PluginConfig", "\n};\n")
        self.assertTrue(plugin.rstrip().endswith("float drawSmoothSeconds = 0.03f;"))

    def test_the_chain_keeps_the_smoothing_state_at_the_end_of_its_struct(self):
        chain = body_of(code_only(CONFIG), "struct PhysBoneChain", "\n};\n")
        self.assertTrue(chain.rstrip().endswith("std::vector<Vec3> smoothFirst;\n    std::vector<Vec3> smoothSecond;\n    bool smoothReady = false;\n    float contactWeight = 0.0f;"))

    def test_the_cpp_test_proves_the_smoothing_the_golden_values_and_the_frame(self):
        for text in (
            "with draw_smoothing_ms = 0 a chain of 68 mm comes out as it did before the smoothing (golden values)",
            "an ear of 68 mm keeps its slow swing with the smoothing of 30 ms for every chain (95% to 105% of before)",
            "and a pose that changes in steps makes it buzz five times less (roughness below a fifth of before)",
            "the slow swing stays after the smoothing (95%% to 105%% of before)",
            "a pose that changes in steps no longer makes it buzz (roughness below a tenth of before)",
            "a turn of the body is not smoothed (the offsets are smoothed in the frame of the parent)",
            "a chain of 68 mm is not touched when draw_smoothing_ms is 0",
            "a short chain (6.5 mm) is not touched either when draw_smoothing_ms is 0 (the switch is real)",
            "a nan time or a negative limit does not poison the stages",
            "the drawn chain stays out of a collider that moves with another bone, smoothing on",
            "the drawn chain never bends past the cone limit that the simulation keeps, a collider or not",
            "a nan or negative frame time in the middle of the run never reaches the chain",
            "a chain that starts again forgets the contact",
            "the second joint of a smoothed chain of three bones stays inside its cone like the simulated one",
            "both runs of the three bones chain gave all their finite samples",
            "the cone projection keeps what is inside and brings back what is opposite or almost opposite to the axis",
            "the smoothing is the same at 60 and at 144 frames per second",
            "{0.294255016, 0.344604734, 0.891437919}",
            "const double oldSwing[2] = {1.370869, 4.150580};",
            "const double oldBuzz[2] = {0.368457, 0.472479};",
        ):
            self.assertIn(text, CPP_TEST)


if __name__ == "__main__":
    unittest.main()
