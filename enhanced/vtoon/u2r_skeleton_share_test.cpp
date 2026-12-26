// Offline test of u2r_skeleton_share.hpp (standalone: tools/handoff/enhanced/skeleton_share_test.bat): publish and read, nothing published, stale data, impossible
// values, a block that is not ours, and a writer thread that never lets a reader see a half-written block.
#include <atomic>
#include <chrono>
#include <cstdio>
#include <thread>

#include "../../scripts/physbones_asi/u2r_skeleton_share.hpp"

namespace {
int failures = 0;
void Expect(bool condition, const char* what) {
    if (!condition) {
        std::printf("FAIL %s\n", what);
        ++failures;
    }
}
}  // namespace

int main() {
    using namespace u2r_share;
    const std::wstring name = L"Local\\VRC2GTAV_PedSkeleton_test_" + std::to_wstring(GetCurrentProcessId());
    Share reader;
    Expect(!reader.Open(false, name), "no block yet: a reader cannot open it");
    Share writer;
    Expect(writer.Open(true, name), "the writer creates the block");
    Expect(reader.Open(false, name), "a reader opens it");
    Snapshot snap;
    Expect(!reader.Read(snap, 1000), "nothing published yet");

    writer.Publish(0x1234ABCDu, 197, 0x00000200AAAA0000ull, 0x00000200BBBB0000ull, 1000);
    Expect(reader.Read(snap, 1100) && snap.model == 0x1234ABCDu && snap.boneCount == 197 && snap.objectMatrices == 0x00000200AAAA0000ull && snap.pedMatrix == 0x00000200BBBB0000ull,
           "a published frame is read back exactly");
    Expect(!reader.Read(snap, 1000 + 251), "data older than 250 ms is refused (the game is paused or the ped is gone)");
    Expect(reader.Read(snap, 1000 + 250), "250 ms exactly is still fresh");
    Expect(!reader.Read(snap, 900), "a stamp from the future is refused");

    writer.Publish(0x1234ABCDu, 0, 0x00000200AAAA0000ull, 0x00000200BBBB0000ull, 2000);
    Expect(!reader.Read(snap, 2001), "no bones: refused");
    writer.Publish(0x1234ABCDu, kMaxBones + 1, 0x00000200AAAA0000ull, 0x00000200BBBB0000ull, 2000);
    Expect(!reader.Read(snap, 2001), "an absurd bone count: refused");
    writer.Publish(0x1234ABCDu, 100, 0x8000ull, 0x00000200BBBB0000ull, 2000);
    Expect(!reader.Read(snap, 2001), "a low address: refused");
    writer.Publish(0x1234ABCDu, 100, 0x00000200AAAA0000ull, 0xFFFF800000000000ull, 2000);
    Expect(!reader.Read(snap, 2001), "a kernel-space address: refused");
    writer.Clear(3000);
    Expect(!reader.Read(snap, 3001), "a cleared block (no player ped) gives nothing");

    // a writer that keeps publishing frames whose fields all agree (bone count = low bits of the model, matrices derived from it)
    std::atomic<bool> stop{false};
    std::thread thread([&] {
        for (uint32_t frame = 1; !stop.load(); ++frame) {
            const uint32_t model = 0x10000u + frame;
            writer.Publish(model, 1 + (frame % 500), 0x100000ull + uint64_t(model) * 0x1000ull, 0x200000ull + uint64_t(model) * 0x1000ull, 5000);
            std::this_thread::sleep_for(std::chrono::microseconds(50));  // the game publishes once per frame: this is still thousands of times faster
        }
    });
    uint64_t good = 0, torn = 0;
    for (int index = 0; index < 400000; ++index) {
        if (!reader.Read(snap, 5000, 1000)) continue;
        const uint32_t frame = snap.model - 0x10000u;
        const bool agree = snap.boneCount == 1 + (frame % 500) && snap.objectMatrices == 0x100000ull + uint64_t(snap.model) * 0x1000ull &&
                           snap.pedMatrix == 0x200000ull + uint64_t(snap.model) * 0x1000ull && snap.stampMillis == 5000;
        agree ? ++good : ++torn;
    }
    stop = true;
    thread.join();
    std::printf("concurrent writer: %llu consistent reads, %llu torn\n", static_cast<unsigned long long>(good), static_cast<unsigned long long>(torn));
    Expect(good > 1000 && torn == 0, "a reader never sees a half-written block");

    {  // a block of someone else under the same name is not trusted
        Share stranger;
        const std::wstring other = L"Local\\VRC2GTAV_PedSkeleton_test_other_" + std::to_wstring(GetCurrentProcessId());
        HANDLE raw = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0, sizeof(Block), other.c_str());
        Expect(raw != nullptr && stranger.Open(false, other) && !stranger.Read(snap, 1), "a mapping without our magic is refused");
        if (raw) CloseHandle(raw);
    }
    std::printf("%s (%d failures)\n", failures ? "FAILED" : "OK: skeleton share", failures);
    return failures ? 2 : 0;
}
