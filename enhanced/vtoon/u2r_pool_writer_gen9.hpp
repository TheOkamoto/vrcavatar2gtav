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
    Microsoft::WRL::ComPtr<ID3D12Resource> pool;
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
        lastCopiedBytes_ = 0;
        lastCopiedUpdates_ = 0;
        if (failed_ || !fence_ || pending_ < kSlots) return nullptr;
        uint64_t total = 0;
        size_t eligible = 0;
        for (const auto& update : updates) {
            if (update.mesh >= targets.size() || !targets[update.mesh].pool || update.runs.empty() || update.bytes.empty()) continue;
            total += update.bytes.size();
            ++eligible;
        }
        if (!eligible || !total) return nullptr;
        if (total > slotBytes_) {
            tooBig_ = true;
            return nullptr;
        }
        const uint64_t completed = fence_->GetCompletedValue();
        if (completed == UINT64_MAX) {
            failed_ = true;
            return nullptr;
        }
        ReclaimCompleted();
        Slot& slot = slots_[next_];
        if (completed < slot.signal) return nullptr;
        slot.keepAlive.clear();
        if (FAILED(slot.allocator->Reset()) || FAILED(slot.list->Reset(slot.allocator.Get(), nullptr))) {
            failed_ = true;  // a slot that cannot be reset will not be reset next frame either: the injection stops instead of holding the backlog for good
            return nullptr;
        }
        uint64_t cursor = 0;
        size_t copiedUpdates = 0;
        for (const auto& update : updates) {
            if (update.mesh >= targets.size() || !targets[update.mesh].pool || update.runs.empty() || update.bytes.empty()) continue;
            const Target& target = targets[update.mesh];
            ID3D12Resource* pool = target.pool.Get();
            bool kept = false;
            for (const auto& entry : slot.keepAlive) {
                if (entry.Get() == pool) { kept = true; break; }
            }
            if (!kept) slot.keepAlive.push_back(target.pool);
            if (poolState != D3D12_RESOURCE_STATE_COMMON) Transition(slot.list.Get(), pool, poolState, D3D12_RESOURCE_STATE_COPY_DEST);
            std::memcpy(slot.mapped + cursor, update.bytes.data(), update.bytes.size());
            for (const auto& run : update.runs)
                slot.list->CopyBufferRegion(pool, target.offset + uint64_t(run.first) * target.stride, slot.upload.Get(), cursor + run.at, uint64_t(run.count) * target.stride);
            if (poolState != D3D12_RESOURCE_STATE_COMMON) Transition(slot.list.Get(), pool, D3D12_RESOURCE_STATE_COPY_DEST, poolState);
            cursor += update.bytes.size();
            ++copiedUpdates;
        }
        const bool closed = SUCCEEDED(slot.list->Close());  // always closed: a list left recording would break the next Reset
        if (!closed) failed_ = true;
        if (!copiedUpdates || !closed) {
            slot.keepAlive.clear();
            return nullptr;
        }
        lastCopiedBytes_ = cursor;
        lastCopiedUpdates_ = copiedUpdates;
        pending_ = next_;
        next_ = (next_ + 1) % kSlots;
        return slot.list.Get();
    }
    bool TooBig() const { return tooBig_; }
    // The list Record returned will not be executed: its slot is free again (the fence value it had is complete) and nothing it held is kept.
    void Abandon() {
        if (pending_ >= kSlots) return;
        slots_[pending_].keepAlive.clear();
        next_ = pending_;
        pending_ = kSlots;
    }
    bool Failed() const { return failed_; }

    // right after the list returned by Record was executed on `queue`
    bool Submitted(ID3D12CommandQueue* queue) {
        if (failed_ || !fence_ || !queue || pending_ >= kSlots) {
            failed_ = true;
            return false;
        }
        const uint64_t nextValue = value_ + 1u;
        if (FAILED(queue->Signal(fence_.Get(), nextValue))) {
            // GPU may still execute this command list without a fence: quarantine the slot permanently.
            slots_[pending_].signal = UINT64_MAX;
            pending_ = kSlots;
            failed_ = true;
            return false;
        }
        value_ = nextValue;
        slots_[pending_].signal = value_;
        pending_ = kSlots;
        return true;
    }
    ID3D12Fence* Fence() const { return fence_.Get(); }
    uint64_t LastValue() const { return value_; }
    uint64_t LastCopiedBytes() const { return lastCopiedBytes_; }
    size_t LastCopiedUpdates() const { return lastCopiedUpdates_; }
    void ReclaimCompleted() {
        if (!fence_) return;
        const uint64_t completed = fence_->GetCompletedValue();
        if (completed == UINT64_MAX) return;
        for (unsigned index = 0; index < kSlots; ++index) {
            if (index == pending_) continue;
            if (completed >= slots_[index].signal && !slots_[index].keepAlive.empty()) slots_[index].keepAlive.clear();
        }
    }

private:
    struct Slot {
        Microsoft::WRL::ComPtr<ID3D12Resource> upload;
        Microsoft::WRL::ComPtr<ID3D12CommandAllocator> allocator;
        Microsoft::WRL::ComPtr<ID3D12GraphicsCommandList> list;
        std::vector<Microsoft::WRL::ComPtr<ID3D12Resource>> keepAlive;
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
    uint64_t lastCopiedBytes_ = 0;
    size_t lastCopiedUpdates_ = 0;
    unsigned next_ = 0, pending_ = kSlots;
    bool tooBig_ = false;
    bool failed_ = false;
};
}  // namespace u2r_pool_writer
