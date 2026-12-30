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


if __name__ == "__main__":
    unittest.main()
