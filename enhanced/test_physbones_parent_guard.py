"""The parent bone of a PhysBones chain is followed when the game really turns it (the same bug in the Legacy and in the Enhanced).

Legacy, 13/12/2026: standing on a car roof the game moves the pelvis by IK, `ParentLooksReset` refused the live parent and the ears and bust stretched (fixed for the
translation, commit 5372c8b). Enhanced, 27/12/2026: with a camera low on the ground the look-at IK turns the head by more than 45 degrees, the same two checks refused
that REAL pose, the chains were written against the old parent and the ears and hair were thrown for a frame. Only a turn past 120 degrees (the half-done pose of the
game, about 180 degrees off) may be refused now. The behaviour is proved by `gtav_physbones_parent_guard_test.cpp` (tools/handoff/enhanced/physbones_guard_test.bat);
this module runs that C++ test with the C++ compiler of the machine, keeps the code wired to it, the defaults, the keys and the log lean (the mirror in the Unity
plugin is checked by `test_physbones_mirror.py`).
"""

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parent.parent
SOURCES = REPO / "scripts" / "physbones_asi"
GUARD = (SOURCES / "gtav_physbones_parent_guard.hpp").read_text(encoding="utf-8")
SKELETON = (SOURCES / "gtav_physbones_skeleton.hpp").read_text(encoding="utf-8")
SOLVER = (SOURCES / "gtav_physbones_solver.hpp").read_text(encoding="utf-8")
CONFIG = (SOURCES / "gtav_physbones_config.hpp").read_text(encoding="utf-8")
MAIN = (SOURCES / "gtav_physbones.cpp").read_text(encoding="utf-8")
CPP_TEST = (SOURCES / "gtav_physbones_parent_guard_test.cpp").read_text(encoding="utf-8")


def code_only(text):
    return re.sub(r"//[^\n]*|/\*.*?\*/", "", text, flags=re.S)


class ParentGuardLimitsTest(unittest.TestCase):
    def test_the_helpers_are_pure_and_hold_the_limits_that_follow_the_turned_head(self):
        code = code_only(GUARD)
        self.assertNotIn("windows.h", code)  # a test compiles and runs it alone
        self.assertIn("kParentResetDotDefault = -0.5f", code)  # more than 120 degrees: the Legacy's 0.7 (45 degrees) refused a head turned by the look-at IK
        self.assertIn("kParentRejectRotDotDefault = 0.25f", code)  # about 151 degrees: the Legacy's 0.8 (74 degrees) held it for 3 ticks
        self.assertIn("kParentStepShiftLimit = 0.55f", code)  # the shift limit of the car fix stays
        self.assertIn("inline bool ParentTurnedAway(", code)
        self.assertIn("inline bool ParentStepRejected(", code)
        self.assertIn("inline bool ParentIsReset(", code)
        self.assertIn("return !ParentMatrixUsable(liveAxisX, liveAxisY, liveAxisZ, livePosition) || ParentTurnedAway(", code)  # a live parent that cannot be used is a reset
        self.assertIn("if (!(length > 0.7f && length < 1.3f)) return false;", code)  # the rule of IsValidMat34, which the solver asks of every parent
        self.assertIn("/ (lenFirst * lenSecond);", code)  # the cosine of a bone scaled apart: the axes are divided by their lengths
        self.assertIn("if (lenFirst < 1e-6f || lenSecond < 1e-6f) return 1.0f;", code)  # no direction: the angle cannot judge it (ParentMatrixUsable does)
        self.assertIn("if (end == text || !std::isfinite(value) || value < lowest || value > highest) return false;", code)  # kept without the compiler too
        self.assertIn("AxisCosine(liveAxisX, simAxisX) + AxisCosine(liveAxisY, simAxisY) + AxisCosine(liveAxisZ, simAxisZ)", code)  # the three axes: the angle, whatever the axis of the turn
        self.assertIn("return trace < 1.0f + 2.0f * resetDot;", code)
        self.assertIn("shiftLength > kParentStepShiftLimit || std::fabs(rotDot) < rotLimit", code)
        self.assertIn("if (!std::isfinite(trace)) return true;", code)  # nan compares false with everything: a corrupt live parent is a reset
        self.assertIn("if (!std::isfinite(shiftLength) || !std::isfinite(rotDot)) return true;", code)
        self.assertIn("if (*end != '\\0' && *end != ';' && *end != '#') return false;", code)  # \"0,25\" is a typo, not 0

    def test_the_apply_step_and_the_solver_ask_the_helpers_and_keep_no_literal_limit(self):
        skeleton = code_only(SKELETON)
        body = skeleton[skeleton.index("inline bool ParentLooksReset("):]
        body = body[: body.index("\n}")]
        self.assertIn("ParentIsReset(live.col0, live.col1, live.col2, live.col3, simulated.col0, simulated.col1, simulated.col2, resetDot)", body)
        self.assertNotIn("0.7f", body)
        self.assertIn("ParentLooksReset(parentForObj, snap.simParentObj[idx], snap.parentResetDot)", skeleton)  # the apply threads read the snapshot, never g_cfg
        self.assertIn("ParentIsReset(live.col0, live.col1, live.col2, live.col3, simulated.col0, simulated.col1, simulated.col2, resetDot)", skeleton)
        self.assertIn("!ParentMatrixUsable(parentForObj.col0, parentForObj.col1, parentForObj.col2, parentForObj.col3)) continue;", skeleton)  # nothing to write against
        self.assertNotIn("g_cfg", body)
        self.assertIn("outSnap.parentResetDot = g_cfg.parentResetDot;", code_only(SOLVER))  # copied by the script thread
        self.assertEqual(code_only(CONFIG).count("float parentResetDot = kParentResetDotDefault;"), 2)  # the snapshot field and the config field
        solver = code_only(SOLVER)
        self.assertIn("ParentStepRejected(VecLen(shift), rotDot, g_cfg.parentRejectRotDot)", solver)
        self.assertNotIn("rotDot < 0.8f", solver)
        self.assertNotIn("0.55f", solver[solver.index("ParentStepRejected(") - 400: solver.index("ParentStepRejected(") + 400])  # the limit lives in the helper

    def test_the_config_takes_the_defaults_from_the_helper_and_reads_two_keys(self):
        code = code_only(CONFIG)
        self.assertIn('#include "gtav_physbones_parent_guard.hpp"', CONFIG)
        self.assertEqual(code.count("float parentResetDot = kParentResetDotDefault;"), 2)  # the config and the snapshot, each with the default of the helper
        self.assertIn("float parentRejectRotDot = kParentRejectRotDotDefault;", code)
        self.assertIn('key == "parent_reset_dot"', code)
        self.assertIn('key == "parent_reject_rot_dot"', code)
        self.assertIn("ParseUnitLimit(val.c_str(), -1.0f, 1.0f, outCfg.parentResetDot)", code)  # a bad value keeps the default
        self.assertIn("ParseUnitLimit(val.c_str(), 0.0f, 1.0f, outCfg.parentRejectRotDot)", code)

    def test_the_log_counts_the_refusals_and_writes_only_when_refused(self):
        code = code_only(MAIN)
        for name in ("g_parentResetCount", "g_parentRejectCount"):
            self.assertIn(f"InterlockedExchange(&{name}, 0)", code)
        self.assertEqual(code.count('WriteLog("[PERF] parent bone'), 2)
        self.assertIn("bone writes", code)  # the counter is per bone and per apply, not per event
        self.assertIn("if (refused > 0)", code)
        self.assertEqual(code.count("InterlockedExchange(&g_parentResetCount, 0)"), 2)  # the log line and the reload of the ini
        self.assertEqual(code.count("InterlockedExchange(&g_parentRejectCount, 0)"), 2)
        self.assertIn("if (held > 0)", code)
        self.assertIn("InterlockedIncrement(&g_parentResetCount)", code_only(SKELETON))
        self.assertIn("InterlockedIncrement(&g_parentRejectCount)", code_only(SOLVER))


class ParentGuardProofTest(unittest.TestCase):
    def test_the_cpp_test_covers_the_legacy_bug_and_the_real_glitch(self):
        for text in (
            "kLegacyResetDot = 0.7f",
            "kLegacyRejectRotDot = 0.8f",
            "the Legacy limit refused a pitch of 60 degrees (the bug)",
            "the Legacy limit refused a pitch of 75 degrees (the bug)",
            "a head pitched by %.0f degrees is followed",
            "{30.0f, 60.0f, 75.0f, 85.0f}",
            "a flip of 180 degrees is refused",
            "a flip of 130 degrees is refused",
            "a flip of 180 degrees about a diagonal is refused",
            "the two-axis rule missed a flip of 180 degrees about a diagonal",
            "an empty value keeps the default",
            "a zero axis is not refused",
            "the Legacy limit held a quaternion dot of 0.70 (the bug)",
            "a jump of more than 0.55 m is held",
        ):
            self.assertIn(text, CPP_TEST)
        self.assertNotIn("windows.h", CPP_TEST)

    def test_the_batch_of_the_cpp_test_exists_beside_the_other_ones(self):
        handoff = REPO.parent / "tools" / "handoff" / "enhanced"
        if handoff.is_dir():  # the batches live outside the repository
            text = (handoff / "physbones_guard_test.bat").read_text(encoding="utf-8", errors="replace")
            self.assertIn("gtav_physbones_parent_guard_test.cpp", text)
            self.assertIn("scripts\\physbones_asi", text)

    def test_the_cpp_test_compiles_and_passes_with_the_compiler_of_the_machine(self):
        if os.environ.get("VRC2GTAV_MUTATIONS_RUNNING") == "1":  # inside the mutation check every case would compile the same file again: the texts pinned above carry the mutations
            self.skipTest("the mutation check does not compile the C++ test again and again")
        sys.path.insert(0, str(REPO / "scripts" / "common_tools"))
        try:
            import u2r_cloth_motion  # the builder that the other C++ checks of the suite use: g++ or clang++ when there is one, else cl.exe of Visual Studio
        except ImportError:
            self.skipTest("the builder of the C++ checks needs numpy")

        with tempfile.TemporaryDirectory() as folder:
            binary = u2r_cloth_motion.build_harness(folder, SOURCES / "gtav_physbones_parent_guard_test.cpp", "physbones_parent_guard_test")
            if binary is None:
                self.skipTest("no C++ compiler on this machine: the wiring tests above still run")
            done = subprocess.run([str(binary)], capture_output=True, text=True, errors="replace", timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout[-2000:])
        self.assertIn("OK: parent guard (0 failures)", done.stdout)
        self.assertNotIn("FAIL", done.stdout)


if __name__ == "__main__":
    unittest.main()
