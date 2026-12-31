/**
 * The peds that a host following the pose JOBS of the game writes (CS-26, 30/12/2026): which snapshot a job belongs to, which peds are followed and for how long, and the hints that keep
 * the jobs of the peds without an avatar away from g_syncLock. Split from gtav_physbones_skeleton.hpp, which includes it (its limit of lines); shared with the Legacy by an addition the Legacy never calls.
 * Proved by gtav_physbones_hook_owner_test.cpp.
 */
#pragma once

#include <windows.h>

#include <cstdint>

#include "gtav_physbones_config.hpp"

namespace gtav_physbones {

// A host that follows the pose JOBS of the peds (the Enhanced, whenever no animation plays on the player) takes over the writing of the chains of the ped of each job, right after that job:
// the job and the foot IK of the game leave the bones of the chains at the idle pose until somebody writes them, and a ribbon alternated between the two (30/12/2026). The 1 ms thread goes on
// with every ped whose job nobody follows, and leaves a followed ped alone for kOwnedHoldMs after the last apply of the host. A ped is told by the address of its object matrices (the
// `objectMatrices` of its snapshot) and of the generation of its resolved skeleton (an address the game reuses for another ped has a new generation and does not inherit the hold); the argument
// of a job holds a pointer into the matrices in its first words. The table of followed peds is read and written with g_syncLock held, and so is the decision of the thread and its write: the host can
// not be overwritten by a decision taken before it wrote.
constexpr int kMaxOwnedPeds = 64;
constexpr int kJobWords = 32;
constexpr LONG64 kOwnedHoldMs = 2000;
struct OwnedPed {
    LONG64 matrices;
    LONG64 generation;  // `skelGeneration` of the snapshot: one more for every skeleton the plugin resolves
    LONG64 applyMs;
};
inline OwnedPed g_ownedPeds[kMaxOwnedPeds]{};

/** True when one of the first `count` words points into the `spanBytes` that start at `start`. Subtracting keeps an address near the top of the range from wrapping. */
inline bool JobPointsInto(const uint64_t* words, int count, uint64_t start, uint64_t spanBytes) {
    if (start == 0u || spanBytes == 0u) return false;
    for (int idx = 0; idx < count; ++idx)
        if (words[idx] >= start && words[idx] - start < spanBytes) return true;
    return false;
}

/** True when the first words of the argument of a job point into the object matrices of the ped (`matrices`, `numBones` of them). */
inline bool JobBelongsToPed(const uint64_t* words, int count, uint64_t matrices, uint32_t numBones) {
    return JobPointsInto(words, count, matrices, static_cast<uint64_t>(numBones) * sizeof(Mat34V));
}

/** True when the host that follows the jobs wrote the chains of the ped with these `matrices` and `generation` less than kOwnedHoldMs ago. */
inline bool SlotOwnedByHost(uint64_t matrices, uint64_t generation, const OwnedPed* owned, int count, LONG64 nowMs) {
    if (matrices == 0u) return false;
    for (int idx = 0; idx < count; ++idx)
        if (owned[idx].matrices == static_cast<LONG64>(matrices) && owned[idx].generation == static_cast<LONG64>(generation) && owned[idx].applyMs != 0 &&
            nowMs - owned[idx].applyMs < kOwnedHoldMs)
            return true;
    return false;
}

/** The host wrote the ped with these `matrices` and `generation` now: its entry (or a free one, or the oldest) is updated. Called with g_syncLock held. */
inline void NoteOwnedPed(OwnedPed* owned, int count, uint64_t matrices, uint64_t generation, LONG64 nowMs) {
    int pick = 0;
    for (int idx = 0; idx < count; ++idx) {
        if (owned[idx].matrices == static_cast<LONG64>(matrices) && owned[idx].generation == static_cast<LONG64>(generation)) { pick = idx; break; }
        if (owned[idx].applyMs < owned[pick].applyMs) pick = idx;  // the oldest (a free entry has 0)
    }
    owned[pick].matrices = static_cast<LONG64>(matrices);
    owned[pick].generation = static_cast<LONG64>(generation);
    owned[pick].applyMs = nowMs;
}

/** The ped is not followed any more (a job that could not be told apart): the thread of 1 ms writes it again. Called with g_syncLock held. */
inline void ReleaseOwnedPed(OwnedPed* owned, int count, uint64_t matrices, uint64_t generation) {
    for (int idx = 0; idx < count; ++idx)
        if (owned[idx].matrices == static_cast<LONG64>(matrices) && owned[idx].generation == static_cast<LONG64>(generation)) owned[idx] = OwnedPed{};
}

// Almost every pose job of the game belongs to a ped that has no avatar (traffic, pedestrians): those jobs must not touch g_syncLock. A hint of where the object matrices of the tracked
// peds are is therefore published for the jobs to read without the lock, under a sequence counter (odd while the hints are rewritten, as the pair of the player's matrices of the Enhanced
// hook): a reader that saw the hints change answers "maybe" and the check under the lock decides, so a republication never makes a followed ped look untracked (a real change of the hints, a ped that comes or goes, can still make a job that waited for the lock give up for one frame: the thread of 1 ms then writes that ped). The hints are only rewritten when
// they change, and read with acquire loads (a locked read of 64 hints on every job of every thread would fight over their cache lines).
struct JobHint {
    volatile LONG64 matrices;
    volatile LONG64 spanBytes;
};
inline JobHint g_jobHints[kMaxTrackedPeds]{};
inline volatile LONG g_jobHintSeq = 0;

// The largest generation of the skeletons ever published. A job takes it BEFORE it reads its argument and does not write a snapshot of a later generation: the ped that owned the matrices the
// argument points into may be gone by the time the job holds the lock, and another one at the same addresses (a later generation) is not the ped of the job.
inline volatile LONG64 g_publishedGeneration = 0;

/** Called with g_syncLock held whenever the list of snapshots is published or cleared. */
inline void PublishJobHints(const SyncSnapshotList& list) {
    LONG64 next[kMaxTrackedPeds][2]{};
    bool changed = false;
    for (int idx = 0; idx < list.slotCount && idx < kMaxTrackedPeds; ++idx)
        if (list.slots[idx].active && static_cast<LONG64>(list.slots[idx].skelGeneration) > g_publishedGeneration)
            InterlockedExchange64(&g_publishedGeneration, static_cast<LONG64>(list.slots[idx].skelGeneration));
    for (int idx = 0; idx < kMaxTrackedPeds; ++idx) {
        if (idx < list.slotCount && list.slots[idx].active && list.slots[idx].objectMatrices != 0u && list.slots[idx].numBones != 0u) {
            next[idx][0] = static_cast<LONG64>(list.slots[idx].objectMatrices);
            next[idx][1] = static_cast<LONG64>(list.slots[idx].numBones) * static_cast<LONG64>(sizeof(Mat34V));
        }
        changed = changed || next[idx][0] != g_jobHints[idx].matrices || next[idx][1] != g_jobHints[idx].spanBytes;
    }
    if (!changed) return;
    InterlockedIncrement(&g_jobHintSeq);
    for (int idx = 0; idx < kMaxTrackedPeds; ++idx) {
        InterlockedExchange64(&g_jobHints[idx].matrices, next[idx][0]);
        InterlockedExchange64(&g_jobHints[idx].spanBytes, next[idx][1]);
    }
    InterlockedIncrement(&g_jobHintSeq);
}

/** Without the lock: could this job belong to a tracked ped? False only when the hints were steady while they were read. */
inline bool JobMayMatchAnyPed(const uint64_t* words, int count) {
    const LONG before = ReadAcquire(&g_jobHintSeq);
    if ((before & 1) != 0) return true;  // being rewritten: the check under the lock decides
    for (int idx = 0; idx < kMaxTrackedPeds; ++idx) {
        const uint64_t start = static_cast<uint64_t>(ReadAcquire64(&g_jobHints[idx].matrices));
        const uint64_t span = static_cast<uint64_t>(ReadAcquire64(&g_jobHints[idx].spanBytes));
        if (JobPointsInto(words, count, start, span)) return true;
    }
    return ReadAcquire(&g_jobHintSeq) != before;
}

/** Reads the first words of the argument of a job; the number of words read (those before a failed read are kept, the rest stay 0). */
inline int ReadJobWords(uint64_t argument, uint64_t* words) {
    if (argument < 0x10000ull || argument > 0x00007FFFFFFFFFFFull) return 0;
    volatile int done = 0;
    __try {
        const uint64_t* source = reinterpret_cast<const uint64_t*>(argument);
        for (int idx = 0; idx < kJobWords; ++idx) {
            words[idx] = source[idx];
            done = idx + 1;
        }
    } __except (EXCEPTION_EXECUTE_HANDLER) {
    }
    return done;
}

}  // namespace gtav_physbones
