// Verify Direct3D dispatch, filtering and detach on a private, unsubmitted list.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <cstring>
#include <limits>
#include <string>
#include <dxgi1_4.h>
#include <thread>
#include "vtoon_live.hpp"
#include "vtoon_link_test.hpp"
#include "vtoon_mask_layout_test.inc"
#include "vtoon_fur_pso_test.hpp"

// Regression for the 1-2 frame flicker: GTA V records command lists on several threads, so the
// list that writes a frame's mask can be recorded before the previous frame's overlay list.
// The writer must still use the tag of the frame it executes in, and stale entries must be rejected.
static bool CheckMaskFrameId(ID3D12Device* device) {
    using vtoon_gen9::g_transfer;
    using Microsoft::WRL::ComPtr;
    if (FAILED(vtoon_gen9::InitTransferBuffers(device, 64, 64))) return false;
    ID3D12Resource* mask = g_transfer.maskBuf.Get();

    D3D12_ROOT_PARAMETER params[3]{};
    params[0].ParameterType = params[1].ParameterType = D3D12_ROOT_PARAMETER_TYPE_UAV;
    params[1].Descriptor.ShaderRegister = 1;
    params[2].ParameterType = D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
    params[2].Constants = {0, 0, 1};
    D3D12_ROOT_SIGNATURE_DESC desc{3, params, 0, nullptr, D3D12_ROOT_SIGNATURE_FLAG_NONE};
    ComPtr<ID3DBlob> blob;
    ComPtr<ID3D12RootSignature> root;
    if (FAILED(D3D12SerializeRootSignature(&desc, D3D_ROOT_SIGNATURE_VERSION_1, &blob, nullptr)) ||
        FAILED(device->CreateRootSignature(0, blob->GetBufferPointer(), blob->GetBufferSize(), IID_PPV_ARGS(&root))))
        return false;
    D3D12_COMPUTE_PIPELINE_STATE_DESC compute{};
    compute.pRootSignature = root.Get();
    compute.CS = {g_maskLayoutTest, sizeof(g_maskLayoutTest)};
    ComPtr<ID3D12PipelineState> pipeline;
    if (FAILED(device->CreateComputePipelineState(&compute, IID_PPV_ARGS(&pipeline)))) return false;

    auto makeBuffer = [&](D3D12_HEAP_TYPE type, D3D12_RESOURCE_FLAGS flags, D3D12_RESOURCE_STATES state) {
        D3D12_HEAP_PROPERTIES heap{};
        heap.Type = type;
        D3D12_RESOURCE_DESC d{};
        d.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
        d.Width = 256;
        d.Height = d.SampleDesc.Count = 1;
        d.DepthOrArraySize = d.MipLevels = 1;
        d.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        d.Flags = flags;
        ComPtr<ID3D12Resource> out;
        device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &d, state, nullptr, IID_PPV_ARGS(&out));
        return out;
    };
    auto seen = makeBuffer(D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS,
                           D3D12_RESOURCE_STATE_COMMON);
    auto readback = makeBuffer(D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_FLAG_NONE, D3D12_RESOURCE_STATE_COPY_DEST);
    if (!seen || !readback) return false;

    enum { lateWriter, firstWriter, firstOverlay, sameFrameRead, secondOverlay, staleRead, listCount };
    ComPtr<ID3D12CommandAllocator> allocators[listCount];
    ComPtr<ID3D12GraphicsCommandList> lists[listCount];
    for (int i = 0; i < listCount; ++i) {
        if (FAILED(device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT, IID_PPV_ARGS(&allocators[i]))) ||
            FAILED(device->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, allocators[i].Get(), nullptr,
                                             IID_PPV_ARGS(&lists[i])))) return false;
    }
    auto dispatch = [&](ID3D12GraphicsCommandList* list, UINT readSlot) {
        D3D12_RESOURCE_BARRIER uav{};
        uav.Type = D3D12_RESOURCE_BARRIER_TYPE_UAV;
        uav.UAV.pResource = mask;
        list->ResourceBarrier(1, &uav);
        list->SetPipelineState(pipeline.Get());
        list->SetComputeRootSignature(root.Get());
        list->SetComputeRootUnorderedAccessView(0, mask->GetGPUVirtualAddress());
        list->SetComputeRootUnorderedAccessView(1, seen->GetGPUVirtualAddress());
        list->SetComputeRoot32BitConstant(2, readSlot, 0);
        list->Dispatch(1, 1, 1);
    };
    auto overlay = [&](ID3D12GraphicsCommandList* list) {
        vtoon_gen9::RecordMaskBeginRead(list, mask);
        vtoon_gen9::RecordMaskEndRead(list, mask);
    };
    // Recording order differs from execution order: the second frame's writer is recorded first.
    dispatch(lists[lateWriter].Get(), 0);
    dispatch(lists[firstWriter].Get(), 0);
    overlay(lists[firstOverlay].Get());
    dispatch(lists[sameFrameRead].Get(), 1);
    overlay(lists[secondOverlay].Get());
    dispatch(lists[staleRead].Get(), 2);
    dispatch(lists[staleRead].Get(), 3); // camera helper
    dispatch(lists[staleRead].Get(), 4); // sun shadow helper
    dispatch(lists[staleRead].Get(), 5); // occlusion helper
    dispatch(lists[staleRead].Get(), 6); // light transfer helper
    D3D12_RESOURCE_BARRIER toCopy{};
    toCopy.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    toCopy.Transition = {seen.Get(), 0, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_COPY_SOURCE};
    lists[staleRead]->ResourceBarrier(1, &toCopy);
    lists[staleRead]->CopyBufferRegion(readback.Get(), 0, seen.Get(), 0, 24);

    const int executionOrder[]{firstWriter, firstOverlay, lateWriter, sameFrameRead, secondOverlay, staleRead};
    ID3D12CommandList* submit[listCount]{};
    for (int i = 0; i < listCount; ++i) {
        if (FAILED(lists[i]->Close())) return false;
    }
    for (int i = 0; i < listCount; ++i) submit[i] = lists[executionOrder[i]].Get();
    D3D12_COMMAND_QUEUE_DESC queueDesc{};
    ComPtr<ID3D12CommandQueue> queue;
    ComPtr<ID3D12Fence> fence;
    if (FAILED(device->CreateCommandQueue(&queueDesc, IID_PPV_ARGS(&queue))) ||
        FAILED(device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&fence)))) return false;
    queue->ExecuteCommandLists(listCount, submit);
    queue->Signal(fence.Get(), 1);
    for (int i = 0; i < 2000 && fence->GetCompletedValue() < 1; ++i) Sleep(5);
    if (fence->GetCompletedValue() < 1 || device->GetDeviceRemovedReason() != S_OK) return false;
    UINT* result{};
    if (FAILED(readback->Map(0, nullptr, reinterpret_cast<void**>(&result)))) return false;
    const UINT sameFrame = result[0], stale = result[1], camera = result[2], shadow = result[3], hidden = result[4], irradiance = result[5];
    readback->Unmap(0, nullptr);
    std::printf("mask frame id: same frame=%u (1 expected), previous frame=%u (2 expected)\n", sameFrame, stale);
    std::printf("gpu camera wins over a stale script camera=%u (1 expected)\n", camera);
    std::printf("sun shadow softened inside the character only=%u (1 expected)\n", shadow);
    std::printf("covered pixels left to the object in front=%u (1 expected)\n", hidden);
    std::printf("transferred light independent of the neighbour's albedo=%u (1 expected)\n", irradiance);
    if (sameFrame != 1u || stale != 2u || camera != 1u || shadow != 1u || hidden != 1u || irradiance != 1u || g_transfer.litFrames.load() != 2u) return false;

    ComPtr<ID3D12InfoQueue> messages;
    if (SUCCEEDED(device->QueryInterface(IID_PPV_ARGS(&messages)))) {
        UINT64 errors = 0;
        for (UINT64 i = 0; i < messages->GetNumStoredMessages(); ++i) {
            SIZE_T length = 0;
            messages->GetMessage(i, nullptr, &length);
            std::vector<uint8_t> storage(length);
            auto* message = reinterpret_cast<D3D12_MESSAGE*>(storage.data());
            if (FAILED(messages->GetMessage(i, message, &length)) || message->Severity > D3D12_MESSAGE_SEVERITY_ERROR)
                continue;
            std::printf("D3D12: %s\n", message->pDescription);
            ++errors;
        }
        std::printf("debug layer errors=%llu\n", static_cast<unsigned long long>(errors));
        if (errors) return false;
    }
    return true;
}

// The game records a command list on whichever thread is free: what was bound must follow the list.
static bool CheckListState() {
    using namespace vtoon_live;
    auto* first = reinterpret_cast<List*>(uintptr_t{0x10000});
    auto* second = reinterpret_cast<List*>(uintptr_t{0x10000} + (uintptr_t{8192} << 5));  // same home slot
    auto* mine = Current(first, true);
    if (!mine) return false;
    mine->targets = 1;
    auto* other = Current(second, true);
    if (!other || other == mine) return false;
    other->targets = 5;
    const UINT before = migrations.load();
    UINT seenTargets = 0;
    std::thread([&] { if (auto* info = Current(first)) seenTargets = info->targets; }).join();
    const bool moved = migrations.load() == before + 1;
    const bool kept = Current(second)->targets == 5;
    std::printf("list state across threads: targets=%u (1 expected) migration counted=%d other list kept=%d\n",
                seenTargets, int(moved), int(kept));
    return seenTargets == 1 && moved && kept;
}

// Verify the expanded draw filter tables (256 counts, 1024 geometries) and O(1) hash lookup.
static bool CheckFilterTables() {
    using namespace vtoon_live;
    if (kMaxCounts != 256u || kMaxGeometries != 1024u) return false;
    ResetFilterTables();
    for (UINT idx = 0u; idx < kMaxCounts; ++idx) counts[countSize++] = 1000u + idx * 3u;
    for (UINT idx = 0u; idx < kMaxGeometries; ++idx) {
        const UINT countVal = counts[idx % kMaxCounts];
        const UINT stride = (idx & 1u) ? 64u : 72u;
        const UINT bytes = stride * (100u + idx);
        geometry[geometryCount++] = {countVal, stride, bytes};
    }
    BuildFilterTables();
    if (countTableBuilt != kMaxCounts || geometryTableBuilt != kMaxGeometries) return false;
    if (HasCount(0u) || HasCount(999u) || HasCount(1001u) || HasCount(999999u)) return false;
    for (UINT idx = 0u; idx < kMaxCounts; ++idx) {
        if (!HasCount(1000u + idx * 3u)) return false;
    }
    for (UINT idx = 0u; idx < kMaxGeometries; ++idx) {
        const UINT countVal = counts[idx % kMaxCounts];
        const UINT stride = (idx & 1u) ? 64u : 72u;
        const UINT bytes = stride * (100u + idx);
        const Stats draw{nullptr, nullptr, 5u, stride, bytes, true};
        if (!MatchesMesh(draw, countVal)) return false;
        const Stats wrongStride{nullptr, nullptr, 5u, stride == 64u ? 72u : 64u, bytes, true};
        const Stats wrongBytes{nullptr, nullptr, 5u, stride, bytes + stride, true};
        if (MatchesMesh(wrongStride, countVal) || MatchesMesh(wrongBytes, countVal) || MatchesMesh(draw, 0u)) return false;
    }
    ResetFilterTables();
    std::puts("PASS draw filter tables: 256 counts and 1024 geometries with hash lookup");
    return true;
}

int main() {
    using namespace vtoon_live;
    using vtoon_gen9::Opacity;
    if (Opacity::ParseBoost(L"0.75 ; opacity") != 0.75f || Opacity::ParseBoost(L"0") != 0.f ||
        Opacity::ParseBoost(L"1.25") != 1.25f || Opacity::ParseBoost(L"-1") != 1.f ||
        Opacity::ParseBoost(L"nan") != 1.f || Opacity::ParseBoost(L"0.5bad") != 1.f) return 43;
    std::puts("PASS alpha_boost: zero, fractional, boosted and invalid values");
    {
        using vtoon_gen9::EmissionBlobFits;
        std::vector<uint8_t> empty(16u, 0u);
        std::vector<uint8_t> shortBlob(16u, 0u);
        const uint32_t oneEffect[4] = {1u, 2u, 4u, 0u}; // 1 effect, 2 slices of 4 x 4 texels
        std::memcpy(shortBlob.data(), oneEffect, sizeof(oneEffect));
        std::vector<uint8_t> whole(16u + 512u + 2u * 4u * 4u * 4u, 0u);
        std::memcpy(whole.data(), oneEffect, sizeof(oneEffect));
        std::vector<uint8_t> directory(8u + 8u + whole.size(), 0u); // VMC2 with one bank
        const uint32_t header[4] = {0x32434D56u, 1u, 16u, uint32_t(whole.size())};
        std::memcpy(directory.data(), header, sizeof(header));
        std::memcpy(directory.data() + 16u, whole.data(), whole.size());
        std::vector<uint8_t> badOffset = directory;
        const uint32_t pastEnd = uint32_t(directory.size()) + 4u;
        std::memcpy(badOffset.data() + 8u, &pastEnd, 4);
        if (!EmissionBlobFits(empty.data(), empty.size()) || !EmissionBlobFits(whole.data(), whole.size()) ||
            !EmissionBlobFits(directory.data(), directory.size())) return 60;
        if (EmissionBlobFits(shortBlob.data(), shortBlob.size()) || EmissionBlobFits(badOffset.data(), badOffset.size()) ||
            EmissionBlobFits(whole.data(), whole.size() - 1u)) return 61;
        std::puts("PASS emission blob: valid headers and directories fit, truncated or out-of-range ones are refused");
    }
    {
        // A normal / second-bump container whose last bank runs past the end of the file is the neutral map, not an empty (fatal) buffer.
        std::vector<uint8_t> cut(8u + 2u * 8u + 4u, 0u);
        const uint32_t head[6] = {0x32434D56u, 2u, 24u, 4096u, 28u, 4096u}; // two banks, each claiming 4096 bytes the file does not have
        std::memcpy(cut.data(), head, sizeof(head));
        UINT width = 0u, height = 0u;
        bool real = true;
        const auto neutralMain = vtoon_gen9::PackMultiCharBuffer(cut.data(), cut.size(), false, width, height, real);
        if (neutralMain.empty() || real) return 90;
        real = true;
        const auto neutralSecond = vtoon_gen9::PackMultiCharBuffer(cut.data(), cut.size(), true, width, height, real);
        if (neutralSecond.empty() || real) return 91;
        std::puts("PASS truncated normal containers: neutral maps, VToon keeps running");
    }
    {
        // The profile file: CRC32 matches the zlib one, a file that fits itself parses, anything else is refused before a shader trusts it.
        const uint8_t check[] = {'1','2','3','4','5','6','7','8','9'};
        if (vtoon_gen9::Crc32(check, sizeof(check)) != 0xCBF43926u || vtoon_gen9::Crc32(check, 0) != 0u) return 92;
        // the eight-bytes-per-step path and its byte tail against zlib's values for the same pattern (lengths around 8 and 16)
        std::vector<uint8_t> pattern(1000u);
        for (size_t i = 0; i < pattern.size(); ++i) pattern[i] = uint8_t(i * 131u + 7u);
        const struct { size_t length; uint32_t crc; } zlibCrc[] = {
            {1u, 0x4C667A2Eu}, {7u, 0xFF206B2Eu}, {8u, 0xF7921D46u}, {9u, 0xC04294C0u}, {15u, 0xA4762116u},
            {16u, 0xEA7E5B68u}, {17u, 0x293CDDB3u}, {1000u, 0x1ED57BB9u}};
        for (const auto& row : zlibCrc)
            if (vtoon_gen9::Crc32(pattern.data(), row.length) != row.crc) return 95;
        const uint32_t banks = 2u;
        std::vector<uint8_t> file((16u + 4u + banks * vtoon_gen9::kProfileBlockWords) * 4u, 0u);
        const uint32_t head[8] = {vtoon_gen9::kProfileMagic, banks, vtoon_gen9::kProfileFields, vtoon_gen9::kProfileSlots, 100u, 200u, 300u, 400u};
        std::memcpy(file.data(), head, sizeof(head));
        const uint32_t charIds[2] = {1u, 31u};
        std::memcpy(file.data() + 16u * 4u, charIds, sizeof(charIds));
        vtoon_gen9::ProfileInfo info;
        if (!vtoon_gen9::ParseProfiles(file.data(), file.size(), info) || info.banks != banks || info.sizes[0] != 100u || info.sizes[3] != 400u) return 93;
        auto broken = file;
        broken.pop_back();
        auto wrongMagic = file;
        wrongMagic[0] ^= 1u;
        auto tooMany = file;
        const uint32_t seventeen = 17u;
        std::memcpy(tooMany.data() + 4, &seventeen, 4);
        auto wrongFields = file;
        const uint32_t fewer = vtoon_gen9::kProfileFields - 1u;
        std::memcpy(wrongFields.data() + 8, &fewer, 4);
        auto zeroId = file, repeatedId = file, bigId = file, emptyBlob = file, hugeBlob = file;
        const uint32_t zero = 0u, thirtyTwo = 32u, none = 0u, huge = vtoon_gen9::kProfileMaxBlobBytes + 1u;
        std::memcpy(zeroId.data() + 16u * 4u, &zero, 4);
        std::memcpy(repeatedId.data() + 17u * 4u, charIds, 4);
        std::memcpy(bigId.data() + 17u * 4u, &thirtyTwo, 4);
        std::memcpy(emptyBlob.data() + 7u * 4u, &none, 4);
        std::memcpy(hugeBlob.data() + 5u * 4u, &huge, 4);
        if (vtoon_gen9::ParseProfiles(zeroId.data(), zeroId.size(), info) || vtoon_gen9::ParseProfiles(repeatedId.data(), repeatedId.size(), info) ||
            vtoon_gen9::ParseProfiles(bigId.data(), bigId.size(), info) || vtoon_gen9::ParseProfiles(emptyBlob.data(), emptyBlob.size(), info) ||
            vtoon_gen9::ParseProfiles(hugeBlob.data(), hugeBlob.size(), info)) return 96;
        if (vtoon_gen9::ParseProfiles(broken.data(), broken.size(), info) || vtoon_gen9::ParseProfiles(wrongMagic.data(), wrongMagic.size(), info) ||
            vtoon_gen9::ParseProfiles(tooMany.data(), tooMany.size(), info) || vtoon_gen9::ParseProfiles(wrongFields.data(), wrongFields.size(), info) ||
            vtoon_gen9::ParseProfiles(nullptr, 0, info) || vtoon_gen9::ParseProfiles(file.data(), 32u, info)) return 94;
        // a file made before shadow_2nd_alpha has 0 in the 2nd shadow strength of every slot: counted per avatar (the plugin only says it in the log)
        if (vtoon_gen9::CountBanksWithoutSecondShadow(file.data(), file.size(), info) != banks) return 97;
        auto withAlpha = file;
        const float one = 1.0f;
        const size_t alphaWord = size_t(16u + 4u) + 12u + 5u * vtoon_gen9::kProfileFields * 4u + 12u * 4u + 3u;  // avatar 0, slot 5, rimShadeParams.w
        std::memcpy(withAlpha.data() + alphaWord * 4u, &one, 4);
        if (vtoon_gen9::CountBanksWithoutSecondShadow(withAlpha.data(), withAlpha.size(), info) != banks - 1u) return 98;
        std::puts("PASS profile file: CRC32, a fitting file parses, truncated or inconsistent ones are refused, a stale 2nd shadow strength is counted");
    }
    {
        // The two outline keys: defaults, out-of-range values brought to the limit, a long inline comment, a missing file.
        wchar_t folder[MAX_PATH]{}, file[MAX_PATH]{};
        if (!GetTempPathW(MAX_PATH, folder) || !GetTempFileNameW(folder, L"vtn", 0, file)) return 73;
        bool wrote = true;
        auto load = [&](const char* body) {
            FILE* out = nullptr;
            if (_wfopen_s(&out, file, L"wb") != 0 || !out) { wrote = false; return Opacity(); }
            std::fputs(body, out);
            std::fclose(out);
            return Opacity::Load(file);
        };
        const Opacity fresh = load("[Global]\r\nalpha_boost = 1\r\n");
        const Opacity bare = load("[Global]\r\n");
        const Opacity off = load("[Global]\r\noutline_distance = 0\r\noutline_scale = 2.5\r\n");
        const Opacity low = load("[Global]\r\noutline_scale = 0.05\r\n");
        const Opacity high = load("[Global]\r\noutline_scale = 12\r\n");
        const Opacity soaked = load("[Global]\r\nrain_wetness = 3\r\n");
        const Opacity dry = load("[Global]\r\nrain_wetness = 0\r\n");
        const Opacity flatOff = load("[Global]\r\nflat_light = 0\r\n");
        const Opacity flatHalf = load("[Global]\r\nflat_light = 0.5\r\n");
        const Opacity flatHigh = load("[Global]\r\nflat_light = 7\r\n");
        const Opacity shadowOff = load("[Global]\r\ntranslucent_sun_shadow = 0\r\n");
        const Opacity skinZero = load("[Global]\r\nskin_hue_restore = 0\r\n");
        const Opacity skinThird = load("[Global]\r\nskin_hue_restore = 0.3\r\n");
        const Opacity skinHigh = load("[Global]\r\nskin_hue_restore = 7\r\n");
        const Opacity skinLow = load("[Global]\r\nskin_hue_restore = -2\r\n");
        const Opacity skinText = load("[Global]\r\nskin_hue_restore = abc\r\n");
        const std::string longRemark(400, 'x');  // far past the 255 characters the value buffers hold
        const Opacity commented = load(("[Global]\r\noutline_scale = 0.5 ; " + longRemark + "\r\n").c_str());
        const Opacity switchedOff = load(("[Global]\r\nrain_wetness = 0 ; " + longRemark + "\r\n").c_str());
        DeleteFileW(file);
        if (!wrote) return 73;
        if (switchedOff.rainWetness != 0.f) return 74;
        if (!fresh.outlineDistance || fresh.outlineScale != 1.f) return 68;
        if (off.outlineDistance || off.outlineScale != 2.5f) return 69;
        if (low.outlineScale != 0.1f || high.outlineScale != 10.f) return 70;
        if (commented.outlineScale != 0.5f) return 71;
        if (fresh.rainWetness != 1.f || soaked.rainWetness != 1.5f || dry.rainWetness != 0.f) return 72;
        if (fresh.flatLight != 1.f || bare.flatLight != 1.f || flatOff.flatLight != 0.f || flatHalf.flatLight != 0.5f || flatHigh.flatLight != 1.f) return 75;
        // skin_hue_restore: 0.5 when the ini says nothing (or says something that is not a number), the written value inside 0..1, the nearest limit outside it
        if (bare.skinHueRestore != 0.5f || fresh.skinHueRestore != 0.5f || skinText.skinHueRestore != 0.5f || Opacity{}.skinHueRestore != 0.5f) return 85;
        if (skinZero.skinHueRestore != 0.f || skinThird.skinHueRestore != 0.3f || skinHigh.skinHueRestore != 1.f || skinLow.skinHueRestore != 0.f) return 86;
        if (!fresh.translucentSunShadow || !bare.translucentSunShadow || shadowOff.translucentSunShadow) return 99;  // on like the Legacy, off when the ini says 0
        // an ini without the keys means the configuration the parity was tuned with (the overlay sun at 1.00, the light taken from the
        // opaque neighbour), and the struct defaults say the same
        {
            const Opacity declared;
            if (bare.deferredGain != 1.f || !bare.alphaLightTransfer || bare.deferredPass != 1u || !bare.deferredOverlay) return 80;
            if (declared.deferredGain != 1.f || !declared.alphaLightTransfer || declared.deferredPass != 1u) return 81;
        }
        // the overlay counts as absent when none was recorded for 250 ms, never recorded, or the clock went backwards
        if (vtoon_gen9::OverlayAbsent(1000, 900) || vtoon_gen9::OverlayAbsent(1000, 750) || !vtoon_gen9::OverlayAbsent(1000, 749)) return 82;
        // never recorded is absent even when the clock is young (100 - 0 is under the limit), and a stamp ahead of the clock sample is present
        if (!vtoon_gen9::OverlayAbsent(1000, 0) || !vtoon_gen9::OverlayAbsent(100, 0)) return 83;
        if (vtoon_gen9::OverlayAbsent(500, 900)) return 84;
        // camera under the water: depth below the surface, 0 for air, a failed native, nonsense and absurd depths
        if (vtoon_gen9::UnderwaterDepth(true, 0.5f, -0.6f) < 1.0999f || vtoon_gen9::UnderwaterDepth(true, 0.5f, -0.6f) > 1.1001f) return 75;
        if (vtoon_gen9::UnderwaterDepth(true, 0.5f, 2.f) != 0.f || vtoon_gen9::UnderwaterDepth(false, 0.5f, -3.f) != 0.f) return 76;
        if (vtoon_gen9::UnderwaterDepth(true, std::nanf(""), 0.f) != 0.f || vtoon_gen9::UnderwaterDepth(true, 0.f, std::nanf("")) != 0.f) return 77;
        if (vtoon_gen9::UnderwaterDepth(true, 0.f, -5000.f) != 200.f) return 78;
        std::puts("PASS outline keys: defaults, off switch, clamped scale, long inline comment, rain_wetness limits");
    }
    {
        // The lens factor travels in the upper bits of the overlay flags as the value bits of a half.
        auto decode = [](UINT bits) { return std::ldexp(1.f + float(bits & 0x3FFu) / 1024.f, int((bits >> 10) & 0x1Fu) - 15); };
        for (float lens : {0.5f, 21.4f, 107.0f, 1234.5f, 60000.f}) {
            const float back = decode(vtoon_gen9::HalfBitsFromFloat(lens));
            if (std::fabs(back - lens) > lens * 0.0011f) return 62;
        }
        if (vtoon_gen9::HalfBitsFromFloat(0.f) != 0u || vtoon_gen9::HalfBitsFromFloat(-3.f) != 0u ||
            vtoon_gen9::HalfBitsFromFloat(std::nanf("")) != 0u || vtoon_gen9::HalfBitsFromFloat(1e-9f) != 0u) return 63;
        if (vtoon_gen9::HalfBitsFromFloat(1e9f) != 0x7BFFu || (vtoon_gen9::HalfBitsFromFloat(107.f) & ~0x7FFFu) != 0u) return 65;
        // infinities are not lenses, and the smallest lens the camera range can give (fov 170, near 10, scale 0.1) must survive
        const float infinity = std::numeric_limits<float>::infinity();
        if (vtoon_gen9::HalfBitsFromFloat(infinity) != 0u || vtoon_gen9::HalfBitsFromFloat(-infinity) != 0u) return 66;
        // the camera depth under water rides as half bits in bits 8..22 of layer: the fade can be steep near the surface,
        // so 3.1 cm and 3.2 cm must stay apart and every step stay within 0.11% of the depth
        for (float depth : {0.001f, 0.031f, 0.032f, 0.5f, 3.f, 15.f, 200.f}) {
            const UINT packed = (vtoon_gen9::HalfBitsFromFloat(depth) & 0x7FFFu) << 8;
            if ((packed & 0xFFu) != 0u || (packed >> 23) != 0u) return 79;   // the hair layer byte and the bits above stay free
            if (std::fabs(decode(vtoon_gen9::HalfBitsFromFloat(depth)) - depth) > depth * 0.0011f) return 79;
        }
        if (std::fabs(decode(vtoon_gen9::HalfBitsFromFloat(0.000437f)) - 0.000437f) > 0.000437f * 0.0011f) return 67;
        std::puts("PASS outline lens: half packing round-trips within 0.1%, odd values pack to zero");
    }
    // Optional: set VTOON_D3D12_DEBUG=1 to run every WARP check under the D3D12 debug layer.
    ComPtr<ID3D12Debug> debugLayer;
    const bool debugOn = GetEnvironmentVariableW(L"VTOON_D3D12_DEBUG", nullptr, 0) != 0 &&
        SUCCEEDED(D3D12GetDebugInterface(IID_PPV_ARGS(&debugLayer)));
    if (debugOn) debugLayer->EnableDebugLayer();
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> adapter;
    ComPtr<Device> device;
    ComPtr<ID3D12CommandAllocator> allocator;
    ComPtr<List> list;
    if (FAILED(CreateDXGIFactory1(IID_PPV_ARGS(&factory))) ||
        FAILED(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter))) ||
        FAILED(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device))) ||
        FAILED(device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT, IID_PPV_ARGS(&allocator))) ||
        FAILED(device->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, allocator.Get(), nullptr, IID_PPV_ARGS(&list))))
        return 1;
    {
        struct DepthStream {
            Field<D3D12_SHADER_BYTECODE> vs;
            Field<D3D12_DEPTH_STENCIL_DESC1> depth;
        } test{{D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_VS,{"test",4}},
               {D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_DEPTH_STENCIL1,{}}};
        test.depth.value.DepthEnable = TRUE;
        test.depth.value.DepthWriteMask = D3D12_DEPTH_WRITE_MASK_ALL;
        test.depth.value.DepthFunc = D3D12_COMPARISON_FUNC_GREATER_EQUAL;
        Graphics g{};
        if (!ReadGraphics({sizeof(test),&test},g) || !g.DepthStencilState.DepthEnable ||
            g.DepthStencilState.DepthFunc != D3D12_COMPARISON_FUNC_GREATER_EQUAL ||
            g.DepthStencilState.DepthWriteMask != D3D12_DEPTH_WRITE_MASK_ALL) return 44;
        test.depth.value.DepthBoundsTestEnable = TRUE;
        if (!ReadGraphics({sizeof(test),&test},g) || g.DepthStencilState.DepthFunc != 0) return 45;
        std::puts("PASS depth stream v1 and unsupported depth bounds");
    }
    struct Example {
        Field<D3D12_SHADER_BYTECODE> vertex;
        Field<D3D12_RT_FORMAT_ARRAY> colors;
        Field<DXGI_FORMAT> depth;
    } example{{D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_VS, {"test", 4}},
              {D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_RENDER_TARGET_FORMATS, {{DXGI_FORMAT_R8G8B8A8_UNORM}, 1}},
              {D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_DEPTH_STENCIL_FORMAT, DXGI_FORMAT_D32_FLOAT}};
    Graphics parsed{};
    if (!ReadGraphics({sizeof(example), &example}, parsed) || parsed.NumRenderTargets != 1 ||
        parsed.RTVFormats[0] != DXGI_FORMAT_R8G8B8A8_UNORM || parsed.DSVFormat != DXGI_FORMAT_D32_FLOAT ||
        ReadGraphics({sizeof(example) - 1, &example}, parsed)) return 5;
    std::puts("PASS aligned stream and truncated input");
    geometry[geometryCount++] = {42651,72,995832};
    geometry[geometryCount++] = {57999,72,22920*72};
    geometry[geometryCount++] = {24768,72,350928};
    Pipeline p{};
    {
        D3D12_GRAPHICS_PIPELINE_STATE_DESC d{};
        auto& color = d.BlendState.RenderTarget[0];
        color.BlendEnable = TRUE;
        color.RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_ALL;
        color.SrcBlend = D3D12_BLEND_SRC_ALPHA;
        color.DestBlend = D3D12_BLEND_INV_SRC_ALPHA;
        d.DepthStencilState.DepthEnable = TRUE;
        d.DepthStencilState.DepthFunc = D3D12_COMPARISON_FUNC_GREATER_EQUAL;
        AlphaState snap{};
        snap.Read(d);
        if (!snap.depthTest || snap.depthWrite || snap.depthFunc != D3D12_COMPARISON_FUNC_GREATER_EQUAL ||
            snap.targets[4].dst != D3D12_BLEND_INV_SRC_ALPHA || !snap.targets[4].blend) return 41;
        d.BlendState.IndependentBlendEnable = TRUE;
        d.BlendState.RenderTarget[1].RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_RED;
        snap.Read(d);
        if (snap.targets[1].mask != D3D12_COLOR_WRITE_ENABLE_RED || snap.targets[4].blend ||
            snap.targets[0].src != D3D12_BLEND_SRC_ALPHA) return 42;
        std::puts("PASS alpha trace: shared and independent blend, depth and write masks");
    }
    p.count = 5;
    p.samples = 1;
    p.depth = DXGI_FORMAT_D32_FLOAT_S8X24_UINT;
    p.targets[4] = DXGI_FORMAT_R16G16_FLOAT;
    for (UINT i = 0; i < 4; ++i) p.targets[i] = DXGI_FORMAT_B8G8R8A8_UNORM;
    p.vertexKey = 0x65358D10FECB8982ull;
    p.pixelKey = 0x8569A4BA5A0C9DEEull;
    Stats draw{nullptr, nullptr, 5, 72, 995832, true};
    if (Classify(p, draw, 42651, 1) != Gen9Pass::Opaque ||
        Classify(p, draw, 42651, 2) != Gen9Pass::Other ||
        Classify(p, draw, 57999, 1) != Gen9Pass::Other) return 7;
    draw.bytes = 22920 * 72;
    if (Classify(p, draw, 57999, 1) != Gen9Pass::Opaque) return 11;
    // Cutscene ped.sps GBuffer PSO must also classify as Opaque so family_1_int never drops to vanilla PBR.
    p.vertexKey = 0x22EA234663622D43ull;
    p.pixelKey = 0xD0BD1ED22D8C0CACull;
    if (Classify(p, draw, 57999, 1) != Gen9Pass::Opaque) return 64;
    p.vertexKey = 0x65358D10FECB8982ull;
    p.pixelKey = 0x8569A4BA5A0C9DEEull;
    draw.bytes = 995832;
    p.targets[4] = DXGI_FORMAT_R32G32_FLOAT;
    if (Classify(p, draw, 42651, 1) != Gen9Pass::Other) return 8;
    p.targets[4] = DXGI_FORMAT_R16G16_FLOAT;
    p.blend = true;
    p.targets[0] = DXGI_FORMAT_R16G16B16A16_FLOAT;
    p.targets[1] = DXGI_FORMAT_R16_FLOAT;
    p.targets[2] = DXGI_FORMAT_R8_UNORM;
    p.vertexKey = 0x9B0AF7FD89BA62D7ull;
    p.pixelKey = 0x56445B75354D20ECull;
    draw.bytes = 350928;
    if (Classify(p, draw, 24768, 1) != Gen9Pass::Alpha) return 9;
    p.vertexKey = 0x033E35DFFC7BC78Dull;
    p.pixelKey = 0x808E8A2D050CFF87ull;
    if (Classify(p, draw, 24768, 1) != Gen9Pass::Alpha) return 46;
    draw.depth = false;
    if (Classify(p, draw, 24768, 1) != Gen9Pass::Other) return 10;
    std::puts("PASS Gen9 opaque, alpha and mismatched draws");
    const auto light = vtoon_gen9::Decode(vtoon_gen9::Pack(0,90,780,true));
    if (std::abs(light.back[0]-1.f)>0.001f || light.time != 13.f || !light.outdoor) return 12;
    D3D12_ROOT_PARAMETER params[3]{};
    D3D12_DESCRIPTOR_RANGE ranges[3]{};
    for (UINT i=0;i<3;++i) {
        ranges[i] = {D3D12_DESCRIPTOR_RANGE_TYPE_SRV,1,i,0,0};
        params[i].DescriptorTable = {1,&ranges[i]};
    }
    D3D12_ROOT_SIGNATURE_DESC desc{3,params,0,nullptr,D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT};
    ComPtr<ID3DBlob> blob;
    ComPtr<ID3D12RootSignature> root;
    if (FAILED(D3D12SerializeRootSignature(&desc,D3D_ROOT_SIGNATURE_VERSION_1,&blob,nullptr)) ||
        FAILED(vtoon_gen9::Extend(device.Get(),blob->GetBufferPointer(),blob->GetBufferSize(),&root))) return 13;
    vtoon_gen9::Tables bindings;
    bindings.Bind(root.Get());
    for (auto& h : bindings.gpu) h.ptr = 1;
    bindings.Bind(root.Get());
    if (!bindings.Complete(root.Get())) return 14;
    bindings.Bind(nullptr);
    if (bindings.gpu[0].ptr || bindings.Complete(root.Get())) return 15;
    std::puts("PASS WARP extended root, table invalidation and camera frame");
    {
        D3D12_ROOT_PARAMETER defParams[2]{};
        D3D12_DESCRIPTOR_RANGE defRanges[2]{};
        for (UINT i = 0; i < 2; ++i) {
            defRanges[i] = {D3D12_DESCRIPTOR_RANGE_TYPE_SRV, 1, i, 0, 0};
            defParams[i].DescriptorTable = {1, &defRanges[i]};
        }
        D3D12_ROOT_SIGNATURE_DESC defDesc{2, defParams, 0, nullptr, D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT};
        ComPtr<ID3DBlob> defBlob;
        ComPtr<ID3D12RootSignature> defRoot;
        if (FAILED(D3D12SerializeRootSignature(&defDesc, D3D_ROOT_SIGNATURE_VERSION_1, &defBlob, nullptr)) ||
            FAILED(vtoon_gen9::ExtendDeferred(device.Get(), defBlob->GetBufferPointer(), defBlob->GetBufferSize(), &defRoot))) return 52;
        vtoon_gen9::Tables defTables;
        defTables.Bind(defRoot.Get());
        defTables.gpu[0].ptr = 1;
        if (defTables.CompleteDeferred(defRoot.Get())) return 53;
        defTables.gpu[1].ptr = 2;
        if (!defTables.CompleteDeferred(defRoot.Get()) || defTables.Complete(defRoot.Get())) return 54;
        std::puts("PASS WARP deferred overlay root extension and 2-table completion");
    }
    if (!CheckListState()) return 56;
    std::puts("PASS command list state survives a change of thread");
    if (!CheckMaskFrameId(device.Get())) return 55;
    if (!vtoon_link_test::CheckNormalMaps(device.Get())) return 57;
    std::puts("PASS WARP mask frame id follows GPU execution order, not recording order");
    {
        std::vector<uint8_t> flatMain(8u + 4u * 4u * 4u);
        const UINT flatHdr[2]{4u, 4u};
        std::memcpy(flatMain.data(), flatHdr, 8u);
        for (size_t idx = 0u; idx < 16u; ++idx) {
            flatMain[8u + idx * 4u + 0u] = 128u;
            flatMain[8u + idx * 4u + 1u] = 128u;
            flatMain[8u + idx * 4u + 2u] = 255u;
            flatMain[8u + idx * 4u + 3u] = 255u;
        }
        UINT mainWid = 0u, mainHei = 0u, secSize = 0u, secSlices = 0u;
        bool hasMain = false, hasSec = false;
        auto flatPacked = vtoon_gen9::BuildNormalBufferBytes(flatMain.data(), flatMain.size(), mainWid, mainHei, hasMain);
        if (hasMain || mainWid != 4u || mainHei != 4u || flatPacked.size() != 16u + (16u + 4u + 1u) * 4u) return 47;
        flatMain[8u] = 190u;
        auto realPacked = vtoon_gen9::BuildNormalBufferBytes(flatMain.data(), flatMain.size(), mainWid, mainHei, hasMain);
        if (!hasMain || realPacked.size() != flatPacked.size()) return 48;
        std::vector<uint8_t> stripBytes(8u + 4u * 4u * 2u * 4u, 0u);
        const UINT secHdr[2]{4u, 2u};
        std::memcpy(stripBytes.data(), secHdr, 8u);
        stripBytes[8u] = 1u;
        auto secPacked = vtoon_gen9::BuildBump2ndBufferBytes(stripBytes.data(), stripBytes.size(), secSize, secSlices, hasSec);
        if (!hasSec || secSize != 4u || secSlices != 2u || secPacked.size() != 16u + 2u * (16u + 4u + 1u) * 4u) return 49;
        if (FAILED(vtoon_gen9::UploadBumpMaps(device.Get(), flatMain.data(), flatMain.size(), stripBytes.data(), stripBytes.size()))) return 50;
        if (!vtoon_gen9::HasTangentInputs("TEXCOORD0@0/3 TEXCOORD1@1/7 TEXCOORD5@5/7 TEXCOORD6@6/7 ") ||
            vtoon_gen9::HasTangentInputs("TEXCOORD0@0/3 TEXCOORD1@1/7 ")) return 51;
        std::puts("PASS WARP bump map mip-chain, upload and TBN input detection");
    }
    counts[countSize++] = 12345;
    BuildFilterTables();
    if (!Start(device.Get())) return 2;
    if (FAILED(list->Close()) || FAILED(list->Reset(allocator.Get(), nullptr))) return 6;
    list->OMSetRenderTargets(0, nullptr, FALSE, nullptr);
    list->DrawIndexedInstanced(30, 1, 0, 0, 0);
    list->DrawIndexedInstanced(12345, 1, 0, 0, 0);
    list->DrawIndexedInstanced(12345, 1, 0, 0, 0);
    Stop();
    anyDraw.store(false);
    list->DrawIndexedInstanced(12345, 1, 0, 0, 0);
    unsigned hits{};
    for (const auto& slot : samples) if (slot.ready.load()) {
        if (slot.indices != 12345) return 3;
        ++hits;
    }
    list->Close();
    if (hits != 1 || anyDraw.load()) return 4;
    std::puts("PASS WARP draw filter and duplicate suppression");
    if (!CheckFurPipelines(device.Get())) return 90;
    if (!CheckFilterTables()) return 100;
    return 0;
}
