"""The chains of PhysBones of the ped of each pose job are written right after that job (whenever no animation plays on the player), and only that ped's chains (CS-26, shared with the Legacy by an addition that the Legacy never calls).

Enhanced, 30/12/2026: the ribbons of the feet of Sophina alternated from frame to frame (video at 144 fps: 0.072 px per frame, correlation of lag 1 of -0.37, against 0.018 of a rigid piece) while
the solver output was smooth. The job and the foot IK of the game leave the bones of the chains at the idle pose until the 1 ms thread of GTAVPhysBones.asi writes them: the picture alternates
between the two. Writing the chains right after the job (what the hook of the Enhanced did only while an animation plays, and the Legacy's hook always does) made the ribbons
as still as a rigid piece (0.021, correlation +0.05). `U2RApplyPhysBonesForJob` finds the ped of the job by the pointer into its matrices in the first words of the argument, writes the snapshot of that
ped and the thread skips exactly the followed peds for two seconds after the last apply, so a ped whose job nobody follows keeps its writer. The behaviour of the selection is proved by `gtav_physbones_hook_owner_test.cpp` (compiled with
Visual Studio's compiler on Windows); this module runs it and keeps the code wired to it (the mirror in the Unity plugin is checked by `test_physbones_mirror.py`).
"""

import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parent.parent
SOURCES = REPO / "scripts" / "physbones_asi"
SKELETON = (SOURCES / "gtav_physbones_skeleton.hpp").read_text(encoding="utf-8")
JOB_OWNER = (SOURCES / "gtav_physbones_job_owner.hpp").read_text(encoding="utf-8")
MAIN = (SOURCES / "gtav_physbones.cpp").read_text(encoding="utf-8")
HOOK = (REPO / "enhanced" / "vtoon" / "u2r_pose_job_hook_gen9.hpp").read_text(encoding="utf-8")
PLUGIN = (REPO / "enhanced" / "vtoon" / "vtoon_asi.cpp").read_text(encoding="utf-8")
INI = (REPO / "enhanced" / "asi" / "VToonTrace.ini").read_text(encoding="utf-8")
CPP_TEST = (SOURCES / "gtav_physbones_hook_owner_test.cpp").read_text(encoding="utf-8")


def code_only(text):
    return re.sub(r"//[^\n]*|/\*.*?\*/", "", text, flags=re.S)


def body_of(code, header, closer="\n}\n"):
    start = code.index(header)
    return code[start: code.index(closer, start)]


class PluginSideTest(unittest.TestCase):
    def test_the_plugin_writes_the_ped_of_each_job_and_the_thread_skips_exactly_the_followed_peds(self):
        owner = code_only(JOB_OWNER)
        code = code_only(SKELETON)
        for line in ("constexpr int kMaxOwnedPeds = 64;", "constexpr int kJobWords = 32;", "constexpr LONG64 kOwnedHoldMs = 2000;"):
            self.assertIn(line, owner)
        points = body_of(owner, "inline bool JobPointsInto(")
        self.assertIn("words[idx] >= start && words[idx] - start < spanBytes", points)  # a subtraction: an address near the top of the range does not wrap
        belongs = body_of(owner, "inline bool JobBelongsToPed(")
        self.assertIn("JobPointsInto(words, count, matrices, static_cast<uint64_t>(numBones) * sizeof(Mat34V))", belongs)
        holder = body_of(owner, "inline bool SlotOwnedByHost(")
        self.assertIn("owned[idx].matrices == static_cast<LONG64>(matrices) && owned[idx].generation == static_cast<LONG64>(generation) && owned[idx].applyMs != 0 &&", holder)
        self.assertIn("nowMs - owned[idx].applyMs < kOwnedHoldMs", holder)
        note = body_of(owner, "inline void NoteOwnedPed(")
        self.assertIn("if (owned[idx].matrices == static_cast<LONG64>(matrices) && owned[idx].generation == static_cast<LONG64>(generation)) { pick = idx; break; }", note)
        self.assertIn("if (owned[idx].applyMs < owned[pick].applyMs) pick = idx;", note)  # a full table drops the OLDEST ped
        release = body_of(owner, "inline void ReleaseOwnedPed(")
        self.assertIn("owned[idx] = OwnedPed{};", release)
        read = body_of(owner, "inline int ReadJobWords(")
        self.assertIn("words[idx] = source[idx];", read)
        self.assertIn("done = idx + 1;", read)  # the words read before a failed read are kept
        self.assertIn("__try {", read)
        self.assertIn("} __except (EXCEPTION_EXECUTE_HANDLER) {\n    }\n    return done;", read)  # a fault keeps what was read
        self.assertIn("argument > 0x00007FFFFFFFFFFFull", read)
        entry = body_of(code, "inline void ApplySyncForJob(")
        self.assertIn("const LONG hintsAtStart = ReadAcquire(&g_jobHintSeq);", entry)  # both are taken BEFORE the argument is read
        self.assertIn("ApplySyncForJobAt(argument, ReadAcquire64(&g_publishedGeneration), hintsAtStart);", entry)
        self.assertLess(entry.index("const LONG hintsAtStart"), entry.index("ApplySyncForJobAt("))
        apply = body_of(code, "inline void ApplySyncForJobAt(")
        self.assertIn("const int wordCount = ReadJobWords(argument, words);", apply)
        self.assertIn("if (wordCount <= 0 || !JobMayMatchAnyPed(words, wordCount)) return;", apply)  # the peds nobody tracks never take the lock
        self.assertLess(apply.index("ReadJobWords(argument, words)"), apply.index("JobMayMatchAnyPed(words, wordCount)"))
        self.assertLess(apply.index("JobMayMatchAnyPed(words, wordCount)"), apply.index("EnterCriticalSection(&g_syncLock);"))
        # the peds changed while the job waited for the lock: the candidates it saw are not the ones that are there
        self.assertIn("if ((hintsAtStart & 1) != 0 || ReadAcquire(&g_jobHintSeq) != hintsAtStart) {", apply)
        self.assertLess(apply.index("EnterCriticalSection(&g_syncLock);"), apply.index("ReadAcquire(&g_jobHintSeq) != hintsAtStart"))
        self.assertLess(apply.index("ReadAcquire(&g_jobHintSeq) != hintsAtStart"), apply.index("const SyncSnapshot* chosen = nullptr;"))
        self.assertIn("snap.active && static_cast<LONG64>(snap.skelGeneration) <= generationAtStart && JobBelongsToPed(words, wordCount, snap.objectMatrices, snap.numBones))", apply)  # only a ped the job could have belonged to loses its hold
        self.assertIn("if (!snap.active || !JobBelongsToPed(words, wordCount, snap.objectMatrices, snap.numBones)) continue;", apply)  # that ped only
        self.assertIn("if (chosen) ambiguous = true;", apply)  # a job that points into two peds writes none
        self.assertIn("ReleaseOwnedPed(g_ownedPeds, kMaxOwnedPeds, snap.objectMatrices, snap.skelGeneration);", apply)  # and none of them stays followed
        self.assertIn("} else if (chosen) {\n        if (IsSnapshotFresh() && SafeApplySyncSnapshot(*chosen))", apply)  # fresh when it is written, and only a write that worked makes the ped followed
        self.assertIn("else\n            ReleaseOwnedPed(g_ownedPeds, kMaxOwnedPeds, chosen->objectMatrices, chosen->skelGeneration);", apply)  # a refused write gives the hold up: the thread tries again at once
        # told apart among ALL the candidates first, and only then: a ped published after the job began is not the ped of the job
        self.assertIn("if (!ambiguous && chosen && static_cast<LONG64>(chosen->skelGeneration) > generationAtStart) chosen = nullptr;", apply)
        self.assertLess(apply.index("if (chosen) ambiguous = true;"), apply.index("generationAtStart) chosen = nullptr;"))
        self.assertLess(apply.index("if (IsSnapshotFresh()) {"), apply.index("JobBelongsToPed(words, wordCount, snap.objectMatrices, snap.numBones)) continue;"))  # and when it is chosen
        self.assertLess(apply.index("SafeApplySyncSnapshot(*chosen)"), apply.index("NoteOwnedPed(g_ownedPeds, kMaxOwnedPeds, chosen->objectMatrices, chosen->skelGeneration"))
        self.assertLess(apply.index("NoteOwnedPed("), apply.rindex("LeaveCriticalSection(&g_syncLock);"))  # the last leave is the normal one; the first is the early return
        thread = body_of(code, "inline DWORD WINAPI SyncThreadProc(")
        self.assertIn("snap.active && !SlotOwnedByHost(snap.objectMatrices, snap.skelGeneration, g_ownedPeds, kMaxOwnedPeds, nowMs)) SafeApplySyncSnapshot(snap);", thread)
        self.assertLess(thread.index("EnterCriticalSection(&g_syncLock);"), thread.index("const LONG64 hookNow"))  # the decision is taken with the lock held...
        self.assertLess(thread.index("const LONG64 hookNow"), thread.index("SlotOwnedByHost("))  # ...after the second look at the host
        self.assertIn("if (hookNow == 0 || nowMs - hookNow >= 2000) {", thread)
        self.assertLess(thread.index("SafeApplySyncSnapshot(snap)"), thread.index("LeaveCriticalSection(&g_syncLock);"))  # and so is the write
        self.assertNotIn("localCopy", thread)  # no 1.3 MB copy per millisecond
        hints = body_of(owner, "inline bool JobMayMatchAnyPed(")
        self.assertIn("ReadAcquire64(&g_jobHints[idx].matrices)", hints)
        self.assertIn("if ((before & 1) != 0) return true;", hints)  # being rewritten: the check under the lock decides
        self.assertIn("return ReadAcquire(&g_jobHintSeq) != before;", hints)  # hints that changed while they were read prove nothing
        self.assertNotIn("g_syncLock", hints)  # read without the lock
        publish = body_of(owner, "inline void PublishJobHints(")
        self.assertIn("if (!changed) return;", publish)  # a list that did not change leaves the hints alone
        self.assertEqual(publish.count("InterlockedIncrement(&g_jobHintSeq);"), 2)  # odd while the hints are rewritten, even again after
        self.assertIn("InterlockedExchange64(&g_publishedGeneration,", publish)  # the largest generation ever published (a job takes it before it reads its argument)
        self.assertLess(publish.index("InterlockedExchange64(&g_publishedGeneration,"), publish.index("if (!changed) return;"))
        self.assertLess(publish.index("InterlockedIncrement(&g_jobHintSeq);"), publish.index("InterlockedExchange64(&g_jobHints[idx].matrices"))

    def test_the_file_mapping_of_the_animation_bridge_is_published_with_release_and_probed_by_one_thread(self):
        bridge = body_of(code_only(SKELETON), "inline const VrcAnimPoseSharedView* GetVrcAnimPoseSharedView(")
        self.assertIn("static std::atomic<const VrcAnimPoseSharedView*> s_viewPtr{nullptr};", bridge)
        self.assertIn("if (!s_viewPtr.compare_exchange_strong(already, current, std::memory_order_acq_rel)) {", bridge)  # another thread mapped it first: its view stays
        self.assertIn("UnmapViewOfFile(mappedPtr);", bridge)
        self.assertIn("|| !s_lastProbeMs.compare_exchange_strong(seenMs, nowMs, std::memory_order_acq_rel, std::memory_order_relaxed)) return nullptr;", bridge)
        self.assertLess(bridge.index("s_lastProbeMs.load(std::memory_order_acquire)"), bridge.index("GetTickCount64()"))  # the stored time is read before the clock: a newer tick written in between can not wrap the difference
        self.assertIn("nowMs < seenMs ||", bridge)

    def test_the_published_list_is_copied_only_for_the_peds_in_use_and_the_hint_follows_the_list(self):
        solver = code_only((SOURCES / "gtav_physbones_solver.hpp").read_text(encoding="utf-8"))
        publish = body_of(solver, "inline void PublishSyncSnapshotList(")
        self.assertIn("CopySnapshotList(g_syncStateList, nextList);", publish)  # 1.3 MB for the whole list, a few KB for the peds in use
        self.assertNotIn("g_syncStateList = nextList;", publish)
        self.assertIn("PublishJobHints(g_syncStateList);", publish)  # the jobs of the peds nobody tracks never take the lock
        clear = body_of(solver, "inline void ClearSyncSnapshot(")
        self.assertIn("PublishJobHints(g_syncStateList);", clear)
        self.assertIn("for (OwnedPed& entry : g_ownedPeds) entry = OwnedPed{};", clear)  # a ped that comes back at the same addresses starts without a hold
        copy = body_of(code_only(SKELETON), "inline void CopySnapshotList(")
        self.assertIn("for (int idx = 0; idx < count; ++idx) target.slots[idx] = source.slots[idx];", copy)

    def test_every_resolved_skeleton_gets_one_more_generation_and_the_snapshot_carries_the_number(self):
        main = code_only(MAIN)
        self.assertIn("slot.skel.generation = ++skeletonGenerations;", main)  # one more for every skeleton the script thread resolves
        solver = code_only((SOURCES / "gtav_physbones_solver.hpp").read_text(encoding="utf-8"))
        self.assertIn("outSnap.skelGeneration = slot.skel.generation;", solver)
        config = code_only((SOURCES / "gtav_physbones_config.hpp").read_text(encoding="utf-8"))
        self.assertTrue(body_of(config, "struct ResolvedSkeleton", "\n};\n").rstrip().endswith("uint64_t generation = 0;"))  # new fields go last
        self.assertTrue(body_of(config, "struct SyncSnapshot {", "\n};\n").rstrip().endswith("uint64_t skelGeneration = 0;"))

    def test_the_old_global_hook_and_its_two_seconds_are_untouched(self):
        code = code_only(SKELETON)
        old = body_of(code, "inline void ApplySyncFromHook(")
        self.assertIn("if (g_syncStateList.slots[slot_idx].active) SafeApplySyncSnapshot(g_syncStateList.slots[slot_idx]);", old)  # every ped, as the Legacy's hook
        self.assertIn("InterlockedExchange64(&g_lastHookApplyMs, static_cast<LONG64>(GetTickCount64()));", old)
        self.assertLess(old.index("InterlockedExchange64(&g_lastHookApplyMs"), old.index("LeaveCriticalSection(&g_syncLock);"))  # set inside the lock: the thread asks again once it holds it
        self.assertIn("lastHookMs != 0 && static_cast<LONG64>(GetTickCount64()) - lastHookMs < 2000", body_of(code, "inline DWORD WINAPI SyncThreadProc("))
        main = code_only(MAIN)
        self.assertIn('extern "C" __declspec(dllexport) void U2RApplyPhysBonesNow() {\n    gtav_physbones::ApplySyncFromHook();\n}', main)  # the Legacy calls this one
        self.assertIn('extern "C" __declspec(dllexport) void U2RApplyPhysBonesForJob(uint64_t jobArgument) {\n    gtav_physbones::ApplySyncForJob(jobArgument);\n}', main)  # an addition


class EnhancedSideTest(unittest.TestCase):
    def test_the_hook_writes_the_chains_of_the_ped_of_every_job_unless_one_animation_plays_on_the_player(self):
        code = code_only(HOOK)
        self.assertIn("inline std::atomic<bool> g_chainsAlways{true};", code)  # on by default
        apply = body_of(code, "inline void ApplyJobChains(")
        self.assertIn('GetProcAddress(physModule, "U2RApplyPhysBonesForJob")', apply)
        self.assertIn("g_applyJobMissing.store(true, std::memory_order_release);", apply)  # an older plugin without the export: nothing is done, nothing breaks, and nobody asks the loader again
        self.assertIn("nowMs < nextMs", apply)  # the loader of Windows is asked at most once a second while the plugin is not there
        self.assertLess(apply.index("g_applyJobNextProbeMs"), apply.index("GetModuleHandleExA"))
        self.assertIn("apply(argument);", apply)
        detour = body_of(code, "inline uint64_t Detour(")
        self.assertIn("bool playerPlaying = false;", detour)
        self.assertIn("playerPlaying = playing;", detour)
        self.assertIn("if (playing) CopyPlayerMatrices();", detour)  # while an animation plays the old way stays
        self.assertIn("if (!playerPlaying && g_chainsAlways.load(std::memory_order_relaxed)) ApplyJobChains(one);", detour)
        self.assertLess(detour.index("RunAfterPass(playing);"), detour.index("ApplyJobChains(one);"))  # after the body pose, every ped

    def test_the_key_is_read_with_one_as_the_default_and_the_ini_says_one(self):
        self.assertIn('u2r_pose_job::g_chainsAlways.store(GetPrivateProfileIntW(L"Global", L"u2r_chains_always", 1, (folder + L"VToonTrace.ini").c_str()) != 0);', PLUGIN)
        self.assertIn("\nu2r_chains_always = 1\n", INI)
        self.assertIn("Needs u2r_host = 1, u2r_menu = 1, m2_morph = 1 and u2r_pose = 1", INI)  # the hook of the pose job is only installed with all of them


class ProofTest(unittest.TestCase):
    def test_the_cpp_test_covers_the_selection(self):
        for text in (
            "a job whose argument points elsewhere belongs to nobody",
            "a pointer inside the matrices of a ped makes the job his",
            "the byte after the last matrix does not",
            "the last word of the 32 is looked at too",
            "the ped whose job was followed is owned right after the apply",
            "another ped is not owned: the 1 ms thread keeps writing it",
            "two followed peds are both owned (every ped with an avatar can be followed)",
            "not owned 2000 ms after the last apply: the job stopped, the thread takes the chains back",
            "a full table drops the oldest ped, never a newer one",
            "the same address of matrices with another skeleton (the game reused it for another ped) is not owned",
            "a snapshot near the top of the address range does not wrap around",
            "the job of a ped writes the chains of THAT ped",
            "an argument that points into two peds writes none of them (the 1 ms thread keeps them)",
            "a job of a ped nobody tracks writes nothing",
            "a null or unreadable argument writes nothing and does not crash",
            "a write that was refused does not make the ped followed",
            "a snapshot that is not fresh is never written (the game may have freed the ped)",
            "ten readable words are kept when the eleventh is on a page that faults",
            "a followed ped whose job could not be told apart is released (the 1 ms thread takes it back)",
            "a new generation of the skeleton at the same addresses does not inherit the hold",
            "a republication of the same list does not touch the hints",
            "a job of a followed ped is never skipped by the hints while the list is republished",
            "the hints of an unknown address answer no while the list is steady",
            "a job that began before a ped was published does not write that ped",
            "a refused write gives up the hold of a followed ped",
            "a ped published after the job began still makes the argument ambiguous (nobody is written)",
            "a candidate that went away while the job waited does not turn the ambiguous argument into a write",
            "an old ambiguous job leaves the hold of a ped of a later generation alone",
        ):
            self.assertIn(text, CPP_TEST)

    def test_the_cpp_test_compiles_and_passes_on_windows(self):
        if os.environ.get("VRC2GTAV_MUTATIONS_RUNNING") == "1":
            self.skipTest("the mutation check does not compile the C++ test again and again")
        if os.name != "nt":
            self.skipTest("the header includes windows.h: only a Windows machine compiles it")
        sys.path.insert(0, str(REPO / "scripts" / "common_tools"))
        try:
            import u2r_cloth_motion
        except ImportError:
            self.skipTest("the builder of the C++ checks needs numpy")
        import subprocess
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(u2r_cloth_motion.shutil, "which", return_value=None):  # only the compiler of Visual Studio takes the header, never a MinGW on the PATH
                binary = u2r_cloth_motion.build_harness(folder, SOURCES / "gtav_physbones_hook_owner_test.cpp", "physbones_hook_owner_test")
            if binary is None:
                self.skipTest("no Visual Studio on this machine: the wiring tests above still run")
            done = subprocess.run([str(binary)], capture_output=True, text=True, errors="replace", timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout[-2000:])
        self.assertIn("OK: owner of the chains (0 failures)", done.stdout)
        self.assertNotIn("FAIL", done.stdout)


if __name__ == "__main__":
    unittest.main()
