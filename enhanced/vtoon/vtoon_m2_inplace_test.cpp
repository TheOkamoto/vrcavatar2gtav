// M2 offline experiment 4 (never part of the plugin build): the way closest to the Legacy. The CPU composes the vertices exactly like the Legacy (here: any bytes),
// a GPU copy from an upload buffer writes only the runs that moved straight INTO the pool of the game, in place (the Legacy does the same with UpdateSubresource
// on D3D11). Unlike a view bound as a root descriptor, CopyBufferRegion names its resource, so the debug layer DOES validate the state of the destination:
// the negative controls below must be rejected, which gives the evidence the root-view experiment could not.
//   0  pool in COMMON, never transitioned: the copy promotes it to COPY_DEST by itself and it decays back (how the game streams into it)  -> must be accepted
//   1  explicitly transitioned to VERTEX_AND_CONSTANT_BUFFER, copy without a barrier                                                         -> must be rejected
//   2  explicitly transitioned to GENERIC_READ, copy without a barrier                                                                       -> must be rejected
//   3  explicitly transitioned to COPY_DEST (a barrier the game would have issued)                                                          -> must be accepted
#include "vtoon_m2_gpu_test_rig.hpp"

using namespace m2rig;

namespace {
constexpr UINT kVertices = 2000, kStrideBytes = 72, kSliceOffset = 4096;

// returns the number of wrong bytes; layerErrors gets the debug layer errors of the copy list
int Variant(Rig& rig, int mode, const char* name, UINT& layerErrors) {
    const UINT64 poolSize = kSliceOffset + UINT64(kVertices) * kStrideBytes;
    std::vector<uint8_t> original(poolSize), composed;
    for (size_t at = 0; at < original.size(); ++at) original[at] = uint8_t(at * 31u + 7u);
    composed = original;
    // two runs of vertices that "moved": vertices 100..299 and 1500..1519 get new bytes
    struct Run { UINT first, count; };
    const Run runs[2] = {{100, 200}, {1500, 20}};
    for (const Run& run : runs)
        for (UINT byte = 0; byte < run.count * kStrideBytes; ++byte) composed[kSliceOffset + run.first * kStrideBytes + byte] ^= 0x5Au;

    auto pool = rig.Buffer(poolSize, D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_STATE_COMMON);
    auto upload = rig.Buffer(poolSize, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
    auto readback = rig.Buffer(poolSize, D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_STATE_COPY_DEST);
    void* mapped = nullptr;
    DX(upload->Map(0, nullptr, &mapped));
    std::memcpy(mapped, original.data(), poolSize);
    upload->Unmap(0, nullptr);
    rig.Begin();  // the game fills the pool: copy into a COMMON buffer
    rig.list->CopyBufferRegion(pool.Get(), 0, upload.Get(), 0, poolSize);
    rig.Run();
    rig.Errors("fill");
    if (mode != 0) {  // the explicit state the pool would be left in
        rig.Begin();
        const auto to = mode == 1 ? D3D12_RESOURCE_STATE_VERTEX_AND_CONSTANT_BUFFER
                        : mode == 2 ? D3D12_RESOURCE_STATE_GENERIC_READ : D3D12_RESOURCE_STATE_COPY_DEST;
        auto barrier = Transition(pool.Get(), D3D12_RESOURCE_STATE_COMMON, to);
        rig.list->ResourceBarrier(1, &barrier);
        rig.Run();
        rig.Errors("state");
    }
    DX(upload->Map(0, nullptr, &mapped));
    std::memcpy(mapped, composed.data(), poolSize);
    upload->Unmap(0, nullptr);
    // the in-place write of the moved runs only (the Legacy's UploadMovedRuns)
    rig.Begin();
    for (const Run& run : runs) {
        const UINT64 begin = kSliceOffset + UINT64(run.first) * kStrideBytes;
        rig.list->CopyBufferRegion(pool.Get(), begin, upload.Get(), begin, UINT64(run.count) * kStrideBytes);
    }
    rig.Run();
    const UINT errors = rig.Errors(name);
    layerErrors += errors;
    // read it back (the pool is in whatever state the variant left it)
    rig.Begin();
    if (mode != 0) {
        const auto from = mode == 1 ? D3D12_RESOURCE_STATE_VERTEX_AND_CONSTANT_BUFFER
                          : mode == 2 ? D3D12_RESOURCE_STATE_GENERIC_READ : D3D12_RESOURCE_STATE_COPY_DEST;
        auto barrier = Transition(pool.Get(), from, D3D12_RESOURCE_STATE_COPY_SOURCE);
        rig.list->ResourceBarrier(1, &barrier);
    }
    rig.list->CopyBufferRegion(readback.Get(), 0, pool.Get(), 0, poolSize);
    rig.Run();
    rig.Errors("readback");
    D3D12_RANGE range{0, size_t(poolSize)};
    DX(readback->Map(0, &range, &mapped));
    const auto* result = static_cast<const uint8_t*>(mapped);
    int wrong = 0;
    for (size_t at = 0; at < poolSize; ++at)
        if (result[at] != composed[at]) ++wrong;
    readback->Unmap(0, nullptr);
    std::printf("variant %d (%s): %d wrong bytes of %llu, %u debug layer errors on the in-place copy\n", mode, name, wrong,
                static_cast<unsigned long long>(poolSize), errors);
    return wrong;
}
}  // namespace

int main() {
    try {
        Rig rig;
        Setup(rig);
        UINT commonErrors = 0, vertexErrors = 0, readErrors = 0, copyErrors = 0;
        const int commonWrong = Variant(rig, 0, "pool in COMMON, never transitioned", commonErrors);
        Variant(rig, 1, "pool in VERTEX_AND_CONSTANT_BUFFER, no barrier", vertexErrors);
        Variant(rig, 2, "pool in GENERIC_READ, no barrier", readErrors);
        const int copyWrong = Variant(rig, 3, "pool in COPY_DEST (explicit barrier)", copyErrors);
        std::printf("\nstate COMMON: %s | VERTEX_AND_CONSTANT_BUFFER: %s | GENERIC_READ: %s | COPY_DEST: %s\n", commonErrors ? "REJECTED" : "accepted",
                    vertexErrors ? "rejected" : "ACCEPTED", readErrors ? "rejected" : "ACCEPTED", copyErrors ? "REJECTED" : "accepted");
        const bool validationWorks = vertexErrors && readErrors;  // the wrong states must be caught, else "accepted" proves nothing
        std::printf("validation catches a wrong state of the destination: %s\n", validationWorks ? "YES (the negative controls were rejected)" : "NO");
        std::printf("in-place copy of the moved runs: %s\n", commonWrong + copyWrong == 0 ? "bytes exactly as composed" : "WRONG BYTES");
        if (!validationWorks) return 3;
        return (commonErrors || copyErrors || commonWrong || copyWrong) ? 2 : 0;
    } catch (const std::exception& failure) {
        std::fprintf(stderr, "test failed: %s\n", failure.what());
        return 1;
    }
}
