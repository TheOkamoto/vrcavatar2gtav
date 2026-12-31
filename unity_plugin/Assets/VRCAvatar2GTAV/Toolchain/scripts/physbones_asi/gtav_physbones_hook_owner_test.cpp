// Offline test of the choice of the peds that a host following the pose JOBS writes (JobBelongsToPed, SlotOwnedByHost, NoteOwnedPed, ReleaseOwnedPed, the hints, ReadJobWords in gtav_physbones_job_owner.hpp and ApplySyncForJob in gtav_physbones_skeleton.hpp), shared with the Legacy by an
// addition that the Legacy never calls. 30/12/2026: the ribbons of the feet alternated between the pose of the game and the one of the plugin; writing the chains of the ped right after ITS pose
// job made them as still as a rigid piece (0.072 -> 0.021 px per frame). The ped of a job is the one whose object matrices the first words of the argument of the job point into, the 1 ms thread
// leaves exactly the followed peds alone (for two seconds after the last apply) and goes on with every other one.
// Run by enhanced/test_physbones_hook_owner.py (the suite compiles it with Visual Studio's cl.exe: the header includes windows.h) and prints PASS/FAIL lines.
#include <atomic>
#include <cstdio>
#include <thread>
#include <utility>

#include "gtav_physbones_skeleton.hpp"

using namespace gtav_physbones;

namespace {

int failures = 0;

void Check(bool condition, const char* what) {
    if (condition) {
        std::printf("PASS %s\n", what);
    } else {
        std::printf("FAIL %s\n", what);
        ++failures;
    }
}

}  // namespace

int main() {
    const uint64_t player = 0x0000007000000000ull;
    const uint64_t other = 0x0000007000100000ull;
    const uint64_t skel = 0x0000007100000000ull;
    const uint32_t bones = 200;
    const uint64_t span = static_cast<uint64_t>(bones) * sizeof(Mat34V);

    uint64_t words[kJobWords]{};
    words[5] = 0x0000007FFF000000ull;  // something else
    Check(!JobBelongsToPed(words, kJobWords, player, bones), "a job whose argument points elsewhere belongs to nobody");
    words[9] = player + 64ull * 7ull;  // a pointer into the middle of the matrices
    Check(JobBelongsToPed(words, kJobWords, player, bones), "a pointer inside the matrices of a ped makes the job his");
    Check(!JobBelongsToPed(words, kJobWords, other, bones), "and not the job of another ped");
    words[9] = player;
    Check(JobBelongsToPed(words, kJobWords, player, bones), "the first byte of the matrices counts");
    words[9] = player + span;
    Check(!JobBelongsToPed(words, kJobWords, player, bones), "the byte after the last matrix does not");
    words[9] = player;
    Check(!JobBelongsToPed(words, kJobWords, 0u, bones) && !JobBelongsToPed(words, kJobWords, player, 0u), "a snapshot without matrices or without bones is nobody's");
    words[9] = 0u;
    words[kJobWords - 1] = player + 128ull;
    Check(JobBelongsToPed(words, kJobWords, player, bones), "the last word of the 32 is looked at too");

    OwnedPed table[4]{};
    Check(!SlotOwnedByHost(player, skel, table, 4, 1500), "nothing is owned before a job was followed");
    NoteOwnedPed(table, 4, player, skel, 1000);
    Check(SlotOwnedByHost(player, skel, table, 4, 1500), "the ped whose job was followed is owned right after the apply");
    Check(!SlotOwnedByHost(other, skel, table, 4, 1500), "another ped is not owned: the 1 ms thread keeps writing it");
    NoteOwnedPed(table, 4, other, skel, 1100);
    Check(SlotOwnedByHost(player, skel, table, 4, 1500) && SlotOwnedByHost(other, skel, table, 4, 1500), "two followed peds are both owned (every ped with an avatar can be followed)");
    Check(SlotOwnedByHost(player, skel, table, 4, 1000 + kOwnedHoldMs - 1), "still owned 1999 ms after the last apply");
    Check(!SlotOwnedByHost(player, skel, table, 4, 1000 + kOwnedHoldMs), "not owned 2000 ms after the last apply: the job stopped, the thread takes the chains back");
    Check(SlotOwnedByHost(other, skel, table, 4, 1100 + kOwnedHoldMs - 1), "each ped has its own time");
    NoteOwnedPed(table, 4, player, skel, 5000);
    Check(SlotOwnedByHost(player, skel, table, 4, 5500) && table[0].matrices == static_cast<LONG64>(player), "a ped that was followed before keeps its entry and gets a new time");
    OwnedPed full[2]{};
    NoteOwnedPed(full, 2, player, skel, 100);
    NoteOwnedPed(full, 2, other, skel, 200);
    const uint64_t third = 0x0000007000200000ull;
    NoteOwnedPed(full, 2, third, skel, 300);
    Check(SlotOwnedByHost(third, skel, full, 2, 400) && SlotOwnedByHost(other, skel, full, 2, 400) && !SlotOwnedByHost(player, skel, full, 2, 400), "a full table drops the oldest ped, never a newer one");
    Check(!SlotOwnedByHost(0u, skel, table, 4, 1500), "a snapshot without matrices is never owned");
    Check(!SlotOwnedByHost(player, skel + 0x1000, table, 4, 1500), "the same address of matrices with another skeleton (the game reused it for another ped) is not owned");
    Check(!JobBelongsToPed(words, kJobWords, 0xFFFFFFFFFFFFFF00ull, 200u), "a snapshot near the top of the address range does not wrap around");
    Check(kOwnedHoldMs == 2000, "the hold is two seconds, as the one of the hook that follows every job of an animation");

    // ---- the job itself: two ped skeletons in memory, a snapshot of each, the real ApplySyncForJob -----------------------------------------------------------------------------------------
    struct FakePed {
        Mat34V local[8];
        Mat34V object[8];
        uint8_t crSkeleton[0x40];
        uint8_t skelData[16];
    };
    static FakePed peds[2];
    auto identity = []() {
        Mat34V mat{};
        mat.col0[0] = 1.0f;
        mat.col1[1] = 1.0f;
        mat.col2[2] = 1.0f;
        return mat;
    };
    InitializeCriticalSection(&g_syncLock);
    static SyncSnapshotList list;
    auto build = [&](int which, float shift) {
        FakePed& ped = peds[which];
        std::memset(&ped, 0, sizeof(ped));
        for (int idx = 0; idx < 8; ++idx) ped.local[idx] = ped.object[idx] = identity();
        const uint64_t arrayOne = reinterpret_cast<uint64_t>(ped.local), arrayTwo = reinterpret_cast<uint64_t>(ped.object), data = reinterpret_cast<uint64_t>(ped.skelData);
        std::memcpy(ped.crSkeleton + 0x00, &data, 8);
        std::memcpy(ped.crSkeleton + 0x10, &arrayOne, 8);
        std::memcpy(ped.crSkeleton + 0x18, &arrayTwo, 8);
        const uint16_t numBones = 8;
        std::memcpy(ped.crSkeleton + 0x20, &numBones, 2);
        SyncSnapshot& snap = list.slots[which];
        snap = SyncSnapshot{};
        snap.active = true;
        snap.crSkeleton = reinterpret_cast<uint64_t>(ped.crSkeleton);
        snap.skelDataPtr = data;
        snap.skelGeneration = 100u + static_cast<uint64_t>(which);
        snap.localMatrices = arrayOne;
        snap.objectMatrices = arrayTwo;
        snap.numBones = 8;
        snap.count = 1;
        snap.boneIdx[0] = 1;
        snap.parentBoneIdx[0] = 0;
        snap.localMat[0] = identity();
        snap.localMat[0].col3[0] = shift;  // the chain writes this bone at x = shift (the parent is the identity)
    };
    auto republish = [&]() {
        EnterCriticalSection(&g_syncLock);
        list.slotCount = 2;
        CopySnapshotList(g_syncStateList, list);
        PublishJobHints(g_syncStateList);
        InterlockedExchange64(&g_lastPublishMs, static_cast<LONG64>(GetTickCount64()));
        LeaveCriticalSection(&g_syncLock);
    };
    auto forget = [&]() {
        for (OwnedPed& entry : g_ownedPeds) entry = OwnedPed{};
    };
    auto jobOf = [&](uint64_t first, uint64_t second, uint64_t* args) {
        std::memset(args, 0, sizeof(uint64_t) * kJobWords);
        args[3] = first;
        args[20] = second;
        return reinterpret_cast<uint64_t>(args);
    };
    uint64_t args[kJobWords];
    const uint64_t matricesOne = reinterpret_cast<uint64_t>(peds[0].object), matricesTwo = reinterpret_cast<uint64_t>(peds[1].object);
    build(0, 1.5f);
    build(1, 2.5f);
    republish();

    ApplySyncForJob(jobOf(matricesOne + 64u * 2u, 0x123456ull, args));
    Check(peds[0].object[1].col3[0] == 1.5f, "the job of a ped writes the chains of THAT ped");
    Check(peds[1].object[1].col3[0] == 0.0f, "and nobody else's");
    const LONG64 nowMs = static_cast<LONG64>(GetTickCount64());
    EnterCriticalSection(&g_syncLock);
    const bool oneOwned = SlotOwnedByHost(matricesOne, g_syncStateList.slots[0].skelGeneration, g_ownedPeds, kMaxOwnedPeds, nowMs);
    const bool twoOwned = SlotOwnedByHost(matricesTwo, g_syncStateList.slots[1].skelGeneration, g_ownedPeds, kMaxOwnedPeds, nowMs);
    LeaveCriticalSection(&g_syncLock);
    Check(oneOwned && !twoOwned, "a written ped becomes followed, the other one does not");

    forget();
    build(0, 1.5f);
    build(1, 2.5f);
    republish();
    ApplySyncForJob(jobOf(matricesOne, matricesTwo, args));
    Check(peds[0].object[1].col3[0] == 0.0f && peds[1].object[1].col3[0] == 0.0f, "an argument that points into two peds writes none of them (the 1 ms thread keeps them)");
    ApplySyncForJob(jobOf(0x00007FF000000000ull, 0x1111ull, args));
    Check(peds[0].object[1].col3[0] == 0.0f && peds[1].object[1].col3[0] == 0.0f, "a job of a ped nobody tracks writes nothing");
    ApplySyncForJob(0u);
    ApplySyncForJob(0x20000ull);
    Check(peds[0].object[1].col3[0] == 0.0f, "a null or unreadable argument writes nothing and does not crash");

    const uint16_t wrongBones = 7;
    std::memcpy(peds[0].crSkeleton + 0x20, &wrongBones, 2);  // the skeleton changed under the snapshot: the write is refused
    ApplySyncForJob(jobOf(matricesOne, 0u, args));
    EnterCriticalSection(&g_syncLock);
    const bool refusedOwned = SlotOwnedByHost(matricesOne, g_syncStateList.slots[0].skelGeneration, g_ownedPeds, kMaxOwnedPeds, static_cast<LONG64>(GetTickCount64()));
    LeaveCriticalSection(&g_syncLock);
    Check(peds[0].object[1].col3[0] == 0.0f && !refusedOwned, "a write that was refused does not make the ped followed");

    build(0, 1.5f);
    republish();
    InterlockedExchange64(&g_lastPublishMs, static_cast<LONG64>(GetTickCount64()) - 2 * kSnapshotMaxAgeMs);
    ApplySyncForJob(jobOf(matricesOne, 0u, args));
    Check(peds[0].object[1].col3[0] == 0.0f, "a snapshot that is not fresh is never written (the game may have freed the ped)");


    // a followed ped whose job can not be told apart is released: the 1 ms thread writes it again at once
    forget();
    build(0, 1.5f);
    build(1, 2.5f);
    republish();
    ApplySyncForJob(jobOf(matricesOne, 0u, args));
    EnterCriticalSection(&g_syncLock);
    const bool followedBefore = SlotOwnedByHost(matricesOne, g_syncStateList.slots[0].skelGeneration, g_ownedPeds, kMaxOwnedPeds, static_cast<LONG64>(GetTickCount64()));
    LeaveCriticalSection(&g_syncLock);
    ApplySyncForJob(jobOf(matricesOne, matricesTwo, args));
    EnterCriticalSection(&g_syncLock);
    const bool followedAfter = SlotOwnedByHost(matricesOne, g_syncStateList.slots[0].skelGeneration, g_ownedPeds, kMaxOwnedPeds, static_cast<LONG64>(GetTickCount64()));
    LeaveCriticalSection(&g_syncLock);
    Check(followedBefore && !followedAfter, "a followed ped whose job could not be told apart is released (the 1 ms thread takes it back)");

    // the same address of matrices with another generation of the skeleton does not inherit the hold of the old ped
    forget();
    EnterCriticalSection(&g_syncLock);
    NoteOwnedPed(g_ownedPeds, kMaxOwnedPeds, matricesOne, 100u, static_cast<LONG64>(GetTickCount64()));
    const bool sameGeneration = SlotOwnedByHost(matricesOne, 100u, g_ownedPeds, kMaxOwnedPeds, static_cast<LONG64>(GetTickCount64()));
    const bool newGeneration = SlotOwnedByHost(matricesOne, 101u, g_ownedPeds, kMaxOwnedPeds, static_cast<LONG64>(GetTickCount64()));
    LeaveCriticalSection(&g_syncLock);
    Check(sameGeneration && !newGeneration, "a new generation of the skeleton at the same addresses does not inherit the hold");

    // the hints: a republication of the same list changes nothing, and a followed ped is never skipped while another thread republishes (the old hints went through zero)
    build(0, 1.5f);
    build(1, 2.5f);
    republish();
    const LONG sequenceBefore = g_jobHintSeq;
    republish();
    republish();
    Check(g_jobHintSeq == sequenceBefore, "a republication of the same list does not touch the hints");
    uint64_t hintArgs[kJobWords];
    const uint64_t hintJob = jobOf(matricesOne + 128u, 0u, hintArgs);
    uint64_t hintWords[kJobWords]{};
    ReadJobWords(hintJob, hintWords);
    std::atomic<bool> stop{false};
    std::atomic<int> published{0};
    std::thread publisher([&]() {
        while (!stop.load()) {
            EnterCriticalSection(&g_syncLock);
            list.slotCount = 2;
            std::swap(list.slots[0], list.slots[1]);  // the followed ped moves between two entries: the hints are rewritten over and over and it is always present in every complete list
            CopySnapshotList(g_syncStateList, list);
            PublishJobHints(g_syncStateList);
            LeaveCriticalSection(&g_syncLock);
            published.fetch_add(1);
        }
    });
    int skipped = 0;
    const ULONGLONG deadline = GetTickCount64() + 10000u;
    for (int round = 0; (round < 300000 || published.load() < 200) && GetTickCount64() < deadline; ++round)  // the publisher really ran: at least 200 complete publications
        if (!JobMayMatchAnyPed(hintWords, kJobWords)) ++skipped;
    stop.store(true);
    publisher.join();
    Check(published.load() >= 200 && skipped == 0, "a job of a followed ped is never skipped by the hints while the list is republished");
    build(0, 1.5f);
    build(1, 2.5f);
    republish();
    uint64_t unknownWords[kJobWords]{};
    unknownWords[4] = 0x00007FF123450000ull;
    Check(!JobMayMatchAnyPed(unknownWords, kJobWords) && (g_jobHintSeq & 1) == 0, "the hints of an unknown address answer no while the list is steady (and the counter is even again)");

    // a job that began before a ped was published does not write that ped (the addresses may belong to another ped by the time the job holds the lock)
    forget();
    build(0, 1.5f);
    republish();
    ApplySyncForJobAt(jobOf(matricesOne, 0u, args), 99, g_jobHintSeq);
    Check(peds[0].object[1].col3[0] == 0.0f, "a job that began before a ped was published does not write that ped");
    ApplySyncForJob(jobOf(matricesOne, 0u, args));
    Check(peds[0].object[1].col3[0] == 1.5f, "and the job that began after it does");

    // told apart among ALL the candidates first: a ped published while the job waited for the lock is still a candidate, so the argument is ambiguous and nobody is written
    forget();
    build(0, 1.5f);
    build(1, 2.5f);
    republish();
    ApplySyncForJobAt(jobOf(matricesOne, matricesTwo, args), 100, g_jobHintSeq);  // the job began when only the generation 100 existed (the ped 0); the ped 1 (101) appeared afterwards
    Check(peds[0].object[1].col3[0] == 0.0f && peds[1].object[1].col3[0] == 0.0f, "a ped published after the job began still makes the argument ambiguous (nobody is written)");

    // a candidate that goes away while the job waits for the lock does not turn an ambiguous argument into a write (the sequence of the hints at the start says the peds changed)
    forget();
    build(0, 1.5f);
    build(1, 2.5f);
    republish();
    const LONG sequenceAtStart = g_jobHintSeq;  // the job saw both peds
    build(1, 2.5f);
    list.slotCount = 2;
    list.slots[1].active = false;  // the second ped goes away before the job takes the lock
    EnterCriticalSection(&g_syncLock);
    CopySnapshotList(g_syncStateList, list);
    PublishJobHints(g_syncStateList);
    InterlockedExchange64(&g_lastPublishMs, static_cast<LONG64>(GetTickCount64()));
    LeaveCriticalSection(&g_syncLock);
    ApplySyncForJobAt(jobOf(matricesOne, matricesTwo, args), 101, sequenceAtStart);
    Check(peds[0].object[1].col3[0] == 0.0f && sequenceAtStart != g_jobHintSeq, "a candidate that went away while the job waited does not turn the ambiguous argument into a write");
    build(1, 2.5f);
    republish();

    // an old ambiguous job does not give up the hold of a ped of a LATER generation (a legitimate job of that ped wrote it a moment ago)
    forget();
    ApplySyncForJob(jobOf(matricesTwo, 0u, args));  // the ped 1 (generation 101) is followed
    ApplySyncForJobAt(jobOf(matricesOne, matricesTwo, args), 100, g_jobHintSeq);  // an old job that points into both
    EnterCriticalSection(&g_syncLock);
    const bool laterKept = SlotOwnedByHost(matricesTwo, g_syncStateList.slots[1].skelGeneration, g_ownedPeds, kMaxOwnedPeds, static_cast<LONG64>(GetTickCount64()));
    LeaveCriticalSection(&g_syncLock);
    Check(laterKept, "an old ambiguous job leaves the hold of a ped of a later generation alone");

    // a refused write gives up the hold of a ped that was followed before (the 1 ms thread may try again at once)
    forget();
    build(0, 1.5f);
    build(1, 2.5f);
    republish();
    ApplySyncForJob(jobOf(matricesOne, 0u, args));
    EnterCriticalSection(&g_syncLock);
    const bool followedFirst = SlotOwnedByHost(matricesOne, g_syncStateList.slots[0].skelGeneration, g_ownedPeds, kMaxOwnedPeds, static_cast<LONG64>(GetTickCount64()));
    LeaveCriticalSection(&g_syncLock);
    const uint16_t refusedBones = 7;
    std::memcpy(peds[0].crSkeleton + 0x20, &refusedBones, 2);
    ApplySyncForJob(jobOf(matricesOne, 0u, args));
    EnterCriticalSection(&g_syncLock);
    const bool followedStill = SlotOwnedByHost(matricesOne, g_syncStateList.slots[0].skelGeneration, g_ownedPeds, kMaxOwnedPeds, static_cast<LONG64>(GetTickCount64()));
    LeaveCriticalSection(&g_syncLock);
    Check(followedFirst && !followedStill, "a refused write gives up the hold of a followed ped");

    // the words of the argument that were read before a failed read are kept
    BYTE* page = static_cast<BYTE*>(VirtualAlloc(nullptr, 8192, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE));
    DWORD oldProtect = 0;
    VirtualProtect(page + 4096, 4096, PAGE_NOACCESS, &oldProtect);
    uint64_t* tenWords = reinterpret_cast<uint64_t*>(page + 4096 - 10 * sizeof(uint64_t));
    for (int idx = 0; idx < 10; ++idx) tenWords[idx] = 100u + static_cast<uint64_t>(idx);
    uint64_t kept[kJobWords]{};
    const int readCount = ReadJobWords(reinterpret_cast<uint64_t>(tenWords), kept);
    Check(readCount == 10 && kept[9] == 109u && kept[10] == 0u, "ten readable words are kept when the eleventh is on a page that faults");
    VirtualFree(page, 0, MEM_RELEASE);
    Check(ReadJobWords(0u, kept) == 0 && ReadJobWords(0x7FFFFFFFFFFFFFF0ull, kept) == 0, "an address outside the user range is not read");
    DeleteCriticalSection(&g_syncLock);
    std::printf("%s: owner of the chains (%d failures)\n", failures == 0 ? "OK" : "FAILED", failures);
    return failures == 0 ? 0 : 1;
}
