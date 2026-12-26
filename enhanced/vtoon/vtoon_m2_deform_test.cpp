// M2 experiment 3 (an experiment, never part of the plugin build): can a compute pass read the avatar vertex pool of the game by its GPU address and write
// the deformed copy of one mesh into a buffer of ours, and in which state of the pool is that read valid? Runs on WARP with the D3D12 debug layer and GPU based
// validation (the only thing that checks the state of a buffer bound as a root view), over three states of the source pool:
//   0  COMMON, never transitioned (the game creates the pool in COMMON and copies into it: implicit promotion)
//   1  explicitly transitioned to VERTEX_AND_CONSTANT_BUFFER (what a pool kept as a vertex buffer would be)
//   2  explicitly transitioned to GENERIC_READ
//   3  negative control: left in COPY_DEST, which is NOT valid for a shader read. It MUST be rejected, else the validation proves nothing.
// The shader is the contract of the real pass: Copy (the whole slice, stride in dwords), Move (sparse position deltas), Hide (vertices put at one point).
#include "vtoon_m2_gpu_test_rig.hpp"

using namespace m2rig;

namespace {


// Runs one variant; returns the number of wrong dwords and prints the debug layer errors. mode: see the head of the file.
int Variant(Rig& rig, int mode, const char* name, UINT& layerErrors) {
    const UINT64 poolSize = kSliceOffset + UINT64(kVertices) * kStrideBytes;
    const UINT64 sliceBytes = UINT64(kVertices) * kStrideBytes;
    // the vertices of the "avatar": position (i, 2i, 3i) / 100, the rest a pattern that tells the fields apart
    std::vector<uint32_t> source(poolSize / 4, 0xAAAAAAAAu);
    for (UINT vertex = 0; vertex < kVertices; ++vertex) {
        float* position = reinterpret_cast<float*>(&source[kSliceOffset / 4 + vertex * kStrideDwords]);
        position[0] = vertex * 0.01f, position[1] = vertex * 0.02f, position[2] = vertex * 0.03f;
        for (UINT field = 3; field < kStrideDwords; ++field) source[kSliceOffset / 4 + vertex * kStrideDwords + field] = vertex * 131u + field;
    }
    const std::vector<Move> moves = {{3, {0.05f, 0.f, 0.f}}, {500, {0.f, -0.1f, 0.25f}}, {999, {1.f, 1.f, 1.f}}};
    const std::vector<UINT> hides = {7, 8, 700};
    const float hidden[3] = {0.f, 0.f, 0.f};

    auto pool = rig.Buffer(poolSize, D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_STATE_COMMON);
    auto upload = rig.Buffer(poolSize, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
    auto moveBuffer = rig.Buffer(256, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
    auto hideBuffer = rig.Buffer(256, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
    auto target = rig.Buffer(sliceBytes, D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    auto readback = rig.Buffer(sliceBytes, D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_STATE_COPY_DEST);
    void* mapped = nullptr;
    DX(upload->Map(0, nullptr, &mapped));
    std::memcpy(mapped, source.data(), poolSize);
    upload->Unmap(0, nullptr);
    DX(moveBuffer->Map(0, nullptr, &mapped));
    std::memcpy(mapped, moves.data(), moves.size() * sizeof(Move));
    moveBuffer->Unmap(0, nullptr);
    DX(hideBuffer->Map(0, nullptr, &mapped));
    std::memcpy(mapped, hides.data(), hides.size() * sizeof(UINT));
    hideBuffer->Unmap(0, nullptr);

    // 1. the pool is filled by a copy: COMMON -> implicit COPY_DEST, and back to COMMON when the list has run (what the game does while streaming)
    rig.Begin();
    rig.list->CopyBufferRegion(pool.Get(), 0, upload.Get(), 0, poolSize);
    rig.Run();
    // 2. the explicit states of the two pessimistic variants
    if (mode != 0) {
        rig.Begin();
        const auto to = mode == 1 ? D3D12_RESOURCE_STATE_VERTEX_AND_CONSTANT_BUFFER
                        : mode == 2 ? D3D12_RESOURCE_STATE_GENERIC_READ : D3D12_RESOURCE_STATE_COPY_DEST;
        auto barrier = Transition(pool.Get(), D3D12_RESOURCE_STATE_COMMON, to);
        rig.list->ResourceBarrier(1, &barrier);
        rig.Run();
    }
    layerErrors += rig.Errors("fill");
    // 3. the deformation pass, on one list: Copy, Move, Hide, then our buffer becomes a vertex buffer and is copied out only to be checked here
    rig.Begin();
    auto toUav = Transition(target.Get(), D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
    rig.list->ResourceBarrier(1, &toUav);
    rig.list->SetComputeRootSignature(rig.root.Get());
    const UINT constants[8] = {kVertices, kStrideDwords, UINT(moves.size()), UINT(hides.size()), *reinterpret_cast<const UINT*>(&hidden[0]),
                               *reinterpret_cast<const UINT*>(&hidden[1]), *reinterpret_cast<const UINT*>(&hidden[2]), 0};
    rig.list->SetComputeRoot32BitConstants(0, 8, constants, 0);
    rig.list->SetComputeRootShaderResourceView(1, pool->GetGPUVirtualAddress() + kSliceOffset);  // the slice of one mesh inside the pool
    rig.list->SetComputeRootShaderResourceView(2, moveBuffer->GetGPUVirtualAddress());
    rig.list->SetComputeRootShaderResourceView(3, hideBuffer->GetGPUVirtualAddress());
    rig.list->SetComputeRootUnorderedAccessView(4, target->GetGPUVirtualAddress());
    auto uav = UavBarrier(target.Get());
    rig.list->SetPipelineState(rig.copy.Get());
    rig.list->Dispatch((kVertices * kStrideDwords + 63) / 64, 1, 1);
    rig.list->ResourceBarrier(1, &uav);
    rig.list->SetPipelineState(rig.move.Get());
    rig.list->Dispatch(1, 1, 1);
    rig.list->ResourceBarrier(1, &uav);
    rig.list->SetPipelineState(rig.hide.Get());
    rig.list->Dispatch(1, 1, 1);
    auto toVertex = Transition(target.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_VERTEX_AND_CONSTANT_BUFFER);
    rig.list->ResourceBarrier(1, &toVertex);  // the state a vertex buffer is drawn from
    auto toCopy = Transition(target.Get(), D3D12_RESOURCE_STATE_VERTEX_AND_CONSTANT_BUFFER, D3D12_RESOURCE_STATE_COPY_SOURCE);
    rig.list->ResourceBarrier(1, &toCopy);
    rig.list->CopyBufferRegion(readback.Get(), 0, target.Get(), 0, sliceBytes);
    rig.Run();
    const UINT errors = rig.Errors(name);
    layerErrors += errors;

    // 4. the result
    D3D12_RANGE range{0, size_t(sliceBytes)};
    DX(readback->Map(0, &range, &mapped));
    const auto* result = static_cast<const uint32_t*>(mapped);
    int wrong = 0;
    for (UINT vertex = 0; vertex < kVertices; ++vertex) {
        for (UINT field = 0; field < kStrideDwords; ++field) {
            uint32_t expected = source[kSliceOffset / 4 + vertex * kStrideDwords + field];
            if (field < 3) {
                float position = *reinterpret_cast<float*>(&expected);
                for (const auto& entry : moves) if (entry.vertex == vertex) position += entry.delta[field];
                for (UINT hide : hides) if (hide == vertex) position = hidden[field];
                expected = *reinterpret_cast<uint32_t*>(&position);
            }
            if (result[vertex * kStrideDwords + field] != expected) ++wrong;
        }
    }
    readback->Unmap(0, nullptr);
    std::printf("variant %d (%s): %d wrong dwords of %u, %u debug layer errors\n", mode, name, wrong, kVertices * kStrideDwords, errors);
    return wrong;
}
}  // namespace

int main() {
    try {
        Rig rig;
        Setup(rig);
        UINT errorsCommon = 0, errorsVertex = 0, errorsRead = 0, errorsControl = 0;
        const int wrongCommon = Variant(rig, 0, "pool in COMMON, never transitioned", errorsCommon);
        const int wrongVertex = Variant(rig, 1, "pool in VERTEX_AND_CONSTANT_BUFFER", errorsVertex);
        const int wrongRead = Variant(rig, 2, "pool in GENERIC_READ", errorsRead);
        Variant(rig, 3, "NEGATIVE CONTROL: pool in COPY_DEST", errorsControl);
        std::printf("\nsummary: COMMON %s, VERTEX_AND_CONSTANT_BUFFER %s, GENERIC_READ %s\n",
                    errorsCommon ? "REJECTED by the validation" : "accepted", errorsVertex ? "REJECTED by the validation" : "accepted",
                    errorsRead ? "REJECTED by the validation" : "accepted");
        std::printf("negative control (COPY_DEST must be rejected): %s\n",
                    errorsControl ? "rejected, so the validation does catch a wrong state of a root view" : "NOT rejected: the validation proves nothing here");
        std::printf("results: %s\n", wrongCommon + wrongVertex + wrongRead == 0 ? "all three variants computed the right vertices" : "SOME VERTICES WRONG");
        if (!errorsControl) return 3;  // an ineffective validation makes every 'accepted' above worthless
        return (wrongCommon || errorsCommon) ? 2 : 0;  // the state the game really uses must be valid and right; the other two are reported
    } catch (const std::exception& failure) {
        std::fprintf(stderr, "test failed: %s\n", failure.what());
        return 1;
    }
}
