#pragma once
// Writes the runs of the morph host into the game's vertex pool with the GPU (the pool is video memory without CPU access): a ring of three upload slots, a
// command list of our own per slot, one CopyBufferRegion per run. It never touches a slot the GPU may still read: every slot has the fence value that was
// signalled after the list that used it, and Record refuses (returns nullptr) until that value is complete, so the caller keeps the updates for the next frame
// instead of waiting. The pool is only ever the DESTINATION of copies: the game itself fills it that way, from COMMON by implicit promotion, so no barrier is
// recorded unless the caller says the pool lives in another state (poolState). The caller executes the returned list on the game's queue and then calls Submitted.
#include <d3d12.h>
#include <wrl/client.h>

#include <cstdint>
#include <cstring>
#include <vector>

#include "u2r_morph_host_gen9.hpp"

namespace u2r_pool_writer {

struct Target {  // where a mesh starts inside the pool
    ID3D12Resource* pool{};
    uint64_t offset{};
    uint32_t stride{};
};

class Writer {
public:
    static constexpr unsigned kSlots = 3;

    bool Init(ID3D12Device* device, uint64_t slotBytes) {
        using Microsoft::WRL::ComPtr;
        if (!device || !slotBytes || FAILED(device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&fence_)))) return false;
        slotBytes_ = slotBytes;
        for (Slot& slot : slots_) {
            D3D12_HEAP_PROPERTIES heap{};
            heap.Type = D3D12_HEAP_TYPE_UPLOAD;
            D3D12_RESOURCE_DESC desc{};
            desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
            desc.Width = slotBytes;
            desc.Height = desc.DepthOrArraySize = desc.MipLevels = 1;
            desc.SampleDesc.Count = 1;
            desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
            if (FAILED(device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc, D3D12_RESOURCE_STATE_GENERIC_READ, nullptr, IID_PPV_ARGS(&slot.upload))) ||
                FAILED(slot.upload->Map(0, nullptr, reinterpret_cast<void**>(&slot.mapped))) ||
                FAILED(device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT, IID_PPV_ARGS(&slot.allocator))) ||
                FAILED(device->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, slot.allocator.Get(), nullptr, IID_PPV_ARGS(&slot.list))) || FAILED(slot.list->Close()))
                return false;
        }
        return true;
    }

    // nullptr: nothing to write, no free slot yet (the GPU still reads the oldest one: keep the updates and try next frame), or the updates do not fit a slot
    // (see TooBig: the caller splits them). `targets` is indexed by the mesh index of the updates; a mesh without a pool resource is skipped.
    ID3D12CommandList* Record(const std::vector<u2r_morph_gen9::Update>& updates, const std::vector<Target>& targets, D3D12_RESOURCE_STATES poolState = D3D12_RESOURCE_STATE_COMMON) {
        tooBig_ = false;
        uint64_t total = 0;
        for (const auto& update : updates) total += update.bytes.size();
        if (!total) return nullptr;
        if (total > slotBytes_) {
            tooBig_ = true;
            return nullptr;
        }
        Slot& slot = slots_[next_];
        if (fence_->GetCompletedValue() < slot.signal) return nullptr;
        if (FAILED(slot.allocator->Reset()) || FAILED(slot.list->Reset(slot.allocator.Get(), nullptr))) return nullptr;
        uint64_t cursor = 0;
        for (const auto& update : updates) {
            if (update.mesh >= targets.size() || !targets[update.mesh].pool) continue;
            const Target& target = targets[update.mesh];
            ID3D12Resource* pool = target.pool;
            if (poolState != D3D12_RESOURCE_STATE_COMMON) Transition(slot.list.Get(), pool, poolState, D3D12_RESOURCE_STATE_COPY_DEST);
            std::memcpy(slot.mapped + cursor, update.bytes.data(), update.bytes.size());
            for (const auto& run : update.runs)
                slot.list->CopyBufferRegion(pool, target.offset + uint64_t(run.first) * target.stride, slot.upload.Get(), cursor + run.at, uint64_t(run.count) * target.stride);
            if (poolState != D3D12_RESOURCE_STATE_COMMON) Transition(slot.list.Get(), pool, D3D12_RESOURCE_STATE_COPY_DEST, poolState);
            cursor += update.bytes.size();
        }
        if (FAILED(slot.list->Close())) return nullptr;
        pending_ = next_;
        next_ = (next_ + 1) % kSlots;
        return slot.list.Get();
    }
    bool TooBig() const { return tooBig_; }

    // right after the list returned by Record was executed on `queue`
    bool Submitted(ID3D12CommandQueue* queue) {
        if (!queue || pending_ >= kSlots || FAILED(queue->Signal(fence_.Get(), ++value_))) return false;
        slots_[pending_].signal = value_;
        pending_ = kSlots;
        return true;
    }
    ID3D12Fence* Fence() const { return fence_.Get(); }
    uint64_t LastValue() const { return value_; }

private:
    struct Slot {
        Microsoft::WRL::ComPtr<ID3D12Resource> upload;
        Microsoft::WRL::ComPtr<ID3D12CommandAllocator> allocator;
        Microsoft::WRL::ComPtr<ID3D12GraphicsCommandList> list;
        uint8_t* mapped = nullptr;
        uint64_t signal = 0;
    };
    static void Transition(ID3D12GraphicsCommandList* list, ID3D12Resource* resource, D3D12_RESOURCE_STATES from, D3D12_RESOURCE_STATES to) {
        D3D12_RESOURCE_BARRIER barrier{};
        barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        barrier.Transition = {resource, D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES, from, to};
        list->ResourceBarrier(1, &barrier);
    }
    Microsoft::WRL::ComPtr<ID3D12Fence> fence_;
    Slot slots_[kSlots];
    uint64_t slotBytes_ = 0, value_ = 0;
    unsigned next_ = 0, pending_ = kSlots;
    bool tooBig_ = false;
};
}  // namespace u2r_pool_writer
