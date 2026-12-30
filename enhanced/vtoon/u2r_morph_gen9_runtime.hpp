#pragma once
// M2 inside the plugin: the morph host of the Enhanced (u2r_morph_gen9.hpp) wired to the game. On unless VToonTrace.ini says `m2_morph = 0` (on by default since 26/12/2026).
//   load     once, off the game's threads: animator_profiles/<ped>/u2r_morph.bin and u2r_gen9_vertices.bin of every avatar that has both
//   script   thread (u2r_host_gen9.hpp): Frame() evaluates the hosts and queues what the pool must be given (nothing when nothing changed)
//   render   thread: OnDraw() learns where each avatar mesh lives in the game's vertex pool (the address the draw binds), OnResource() notes the big
//            custom-heap buffers the game creates, Inject() (from the hook of ExecuteCommandLists) records the GPU copies of the queued runs
// The pool is video memory without CPU access: it is only ever written by copies from our upload ring, and never read.
#include <windows.h>
#include <d3d12.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <deque>
#include <memory>
#include <mutex>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

#include "u2r_pool_writer_gen9.hpp"
#include "../../scripts/physbones_asi/u2r_skeleton_share.hpp"
#include "../../scripts/vtoon_asi/u2r/u2r_animator_skeleton.hpp"
#include "../../scripts/vtoon_asi/u2r/u2r_cloth_runtime.hpp"

namespace u2r_morph_rt {

// While an animation plays the live matrices of the player are rewritten twice per frame (the game's job, then the body pose after it): a cloth that reads them while the job runs sees
// the idle pose on some frames and the animation on others, and its sheets are thrown (the cloth too fast, the face stretched). The plugin gives the pose it copied right after the
// body pose was written: `address` is a copy of the object matrices, `bones` how many. False when no animation plays (the live matrices are then consistent and are read as before).
inline std::atomic<bool (*)(uint64_t& address, uint32_t& bones)> g_clothPoseSnapshot{nullptr};

struct MeshKey {
    uint32_t indices{}, stride{}, bytes{};
    bool operator==(const MeshKey& other) const { return indices == other.indices && stride == other.stride && bytes == other.bytes; }
};
struct KeyHash {
    size_t operator()(const MeshKey& key) const { return size_t((uint64_t(key.indices) * 0x9E3779B1ull) ^ (uint64_t(key.stride) << 40) ^ (uint64_t(key.bytes) * 0x85EBCA77ull)); }
};

struct Avatar {
    std::string ped;
    gtav_vtoon::U2RMorphSet set;
    u2r_gen9::Sidecar sidecar;
    std::unique_ptr<u2r_morph_gen9::Host> host;
    size_t firstMesh{};  // index of its first mesh in the flat arrays of the runtime
    uint32_t model{};    // joaat of the folder name, as the Legacy does
    gtav_vtoon::U2RClothPlayer cloth;                            // the Legacy's solver thread for this avatar
    std::unordered_map<uint32_t, int> boneByTag;                 // GET_PED_BONE_INDEX of the sheet bones, for the ped it was asked about
    int clothPed = 0;
    long long lastClothTicks = 0;
    uint32_t reportedWeights = 0;  // the host's weights version the log last described
    std::vector<uint64_t> evalGenerations;  // generation snapshot per mesh taken at the start of EvaluateFrame
    std::vector<float> restCloth;           // zero offsets per avatar vertex: the mesh without cloth, for when the avatar stops being the active one
    bool clothApplied = false;              // the pool holds a simulated cloth of this avatar
    bool clothStarted = false;              // the solver of this avatar was fed (its first result may not have come back yet)
};

class Runtime {
public:
    using LogFn = void (*)(const char* format, ...);

    // `profiles`: the animator_profiles folder with a trailing backslash. Returns how many avatars were loaded.
    size_t Load(const std::string& profiles, LogFn log) {
        log_ = log;
        WIN32_FIND_DATAA found{};
        HANDLE handle = FindFirstFileA((profiles + "*").c_str(), &found);
        if (handle == INVALID_HANDLE_VALUE) return 0;
        do {
            const std::string ped(found.cFileName);
            if (!(found.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) || ped == "." || ped == "..") continue;
            const std::string morph = ReadFile(profiles + ped + "\\u2r_morph.bin"), vertices = ReadFile(profiles + ped + "\\u2r_gen9_vertices.bin");
            if (morph.empty() || vertices.empty()) {
                if (!morph.empty()) Say("m2: %s has a morph file but no u2r_gen9_vertices.bin: its mesh stays as converted", ped.c_str());
                continue;
            }
            auto avatar = std::make_unique<Avatar>();
            avatar->ped = ped;
            std::string why;
            if (!ParseU2RMorphFile(morph, avatar->set)) {
                Say("m2: %s: u2r_morph.bin does not parse", ped.c_str());
                continue;
            }
            if (!u2r_gen9::Parse(reinterpret_cast<const uint8_t*>(vertices.data()), vertices.size(), avatar->sidecar, why, avatar->set.vertexCount)) {
                Say("m2: %s: u2r_gen9_vertices.bin refused: %s", ped.c_str(), why.c_str());
                continue;
            }
            avatar->model = gtav_vtoon::U2RJoaat(ped);
            avatar->host = std::make_unique<u2r_morph_gen9::Host>(avatar->set, avatar->sidecar);
            avatar->firstMesh = slots_.size();
            avatar->evalGenerations.assign(avatar->sidecar.meshes.size(), 0u);
            for (size_t mesh = 0; mesh < avatar->sidecar.meshes.size(); ++mesh) {
                const u2r_gen9::Mesh& source = avatar->sidecar.meshes[mesh];
                const MeshKey key{source.indices, source.stride, source.bytes};
                if (const auto taken = byKey_.find(key); taken != byKey_.end()) {  // two avatars with the same key could not be told apart in the pool: NEITHER is written
                    slots_[taken->second].usable = false;  // the first one too: its bytes would land in the mesh of the other (audit 66: Opus 2, agy 4, Codex 7)
                    Say("m2: the mesh key %u/%u/%u of %s is also in another avatar: neither is written", key.indices, key.stride, key.bytes, ped.c_str());
                    slots_.emplace_back();
                    slots_.back().rangeBytes = key.bytes;  // known by its key and its size: where it is drawn is remembered (OnDraw)
                    continue;
                }
                if (source.bytes > kSlotBytes) {  // one mesh is written as one update: it has to fit the upload slot
                    Say("m2: the mesh %u/%u/%u of %s is larger than the %llu MB upload slot: not written", key.indices, key.stride, key.bytes, ped.c_str(),
                        static_cast<unsigned long long>(kSlotBytes >> 20));
                    byKey_[key] = slots_.size();  // still known by its key: when the game draws it, whoever was bound to those bytes lets go of them
                    wanted_[key.indices & 0xFFFFu] = 1;
                    slots_.emplace_back();
                    slots_.back().rangeBytes = key.bytes;
                    continue;
                }
                byKey_[key] = slots_.size();
                wanted_[key.indices & 0xFFFFu] = 1;
                slots_.emplace_back();
                slots_.back().rangeBytes = key.bytes;
                slots_.back().avatar = avatars_.size();
                slots_.back().mesh = mesh;
                slots_.back().usable = true;
            }
            Say("m2: %s loaded: %zu meshes, %u avatar vertices, %zu shapes, %zu loop tracks", ped.c_str(), avatar->sidecar.meshes.size(), avatar->set.vertexCount,
                avatar->set.shapes.size(), avatar->set.loops.size());
            avatars_.push_back(std::move(avatar));
        } while (FindNextFileA(handle, &found));
        FindClose(handle);
        return avatars_.size();
    }

    // ---- script thread -------------------------------------------------------------------------------------------------------------------------
    // Publishes what only the script thread can know: the shape values of the avatar the animator drives and, for its cloth, which ped it is, its model and the bone
    // indices of the sheets (natives). Nothing is evaluated here: OnPresent does that once per PRESENTED frame, as the Legacy steps its solver in Present. A script
    // frame is not aligned with a presented frame, which made the step of the cloth jump between 3.6 and 20 ms at 144 frames per second.
    void Publish(const std::string& activePed, const gtav_vtoon::U2RShapeValues& values, gtav_vtoon::VToonNativeInvoker& natives) {
        ClothContext context;
        if (cloth_) {
            for (auto& item : avatars_) {
                if (item->ped == activePed && !item->set.cloths.empty()) context = BuildClothContext(*item, natives);
            }
        }
        {
            std::lock_guard<std::mutex> hold(shotMutex_);
            shot_.activePed = activePed;
            shot_.values = values;
            shot_.cloth = std::move(context);
            ++shot_.version;
        }
        // A present callback that is registered but never called leaves the meshes unposed (they come without the baked pose): so the runtime watches it. When the
        // script has published a couple of seconds' worth of frames and OnPresent has not run once, the script thread takes over, as the first version did.
        // The attempt to attach the hook of Present may take long (the gate of Streamline waits 1.5 s, 10 s, 60 s, or has no limit): while it is pending the script frames are not counted (audit 68 round 2)
        const std::atomic<bool>* const attachDone = presentAttachDone_.load(std::memory_order_acquire);
        if (presentDriven_.load() && (!attachDone || attachDone->load(std::memory_order_acquire))) {
            ++published_;
            if (presentCalls_.load() == 0 && published_ >= 240) {
                presentDriven_.store(false);
                Say("m2: the present callback never fired in %llu script frames: the script thread evaluates and steps the cloth instead", static_cast<unsigned long long>(published_));
            }
        }
        if (!presentDriven_.load()) OnPresent();
    }
    void SetPresentDriven(bool driven) { presentDriven_.store(driven); }
    void WatchPresentAttach(const std::atomic<bool>* done) { presentAttachDone_.store(done, std::memory_order_release); }  // true when the attempt to attach the present hook is over
    // From the hook of ExecuteCommandLists, once per pair (thread, queue): who submits work where.
    void NoteExecute(ID3D12CommandQueue* queue, unsigned long thread, bool presentThread, D3D12_COMMAND_LIST_TYPE type) {
        Say("m2: lists are executed by thread %lu on queue %p (type %d)%s", thread, static_cast<void*>(queue), static_cast<int>(type), presentThread ? ", the thread that presents the game window" : "");
    }
    // From IsGameSwapChain (vtoon_live_m2.hpp): the verdict on a swap chain the first time it presents (the log says which one is the game's).
    void NoteSwapChain(bool game, ID3D12CommandQueue* queue) {
        Say("m2: swap chain %s the game's window%s", game ? "of" : "is NOT of", queue ? ", its queue is the main queue" : "");
    }
    void NoteQueueNote(const char* text) { Say("m2: %s", text); }  // one line about the choice of the queue
    // The queue the injection will run on. Refused (false, and said) when it belongs to another device than the one the copies are recorded on: a list of one device
    // executed on a queue of another one is invalid.
    bool NoteMainQueue(ID3D12CommandQueue* queue, const char* how) {
        Microsoft::WRL::ComPtr<ID3D12Device> owner;
        const bool same = queue && device_ && SUCCEEDED(queue->GetDevice(IID_PPV_ARGS(&owner))) && owner.Get() == device_;
        Say("m2: main queue %p chosen by %s, %s", static_cast<void*>(queue), how, same ? "same device as the copies" : "ANOTHER device than the copies: nothing is injected");
        if (!same) DisableInjection(nullptr);  // the reason was just said; without this the evaluation would fill the 64 MB and keep them for the whole session
        return same;
    }
    // From the hook of Present when the game's present fails (the first twenty go to the log): the result and the reason the device was removed, if it was.
    void OnPresentFailed(HRESULT result, HRESULT removedReason) {
        if (presentFailures_.fetch_add(1, std::memory_order_relaxed) < 20u) Say("m2: Present returned 0x%08X, the device removed reason is 0x%08X", static_cast<unsigned>(result), static_cast<unsigned>(removedReason));
    }

    // From the hook of IDXGISwapChain::Present / Present1 (vtoon_live.hpp): once per presented frame. Two presents less than 2 ms apart are one frame (Present
    // calling Present1 inside, or a frame generator's extra present); the counter is in the log so the real rate is known.
    void OnPresentHook() {
        presentHookCalls_.fetch_add(1, std::memory_order_relaxed);
        if (!presentDriven_.load()) return;  // the watchdog gave the work back to the script thread
        // One thread at a time: the loading screen of the game may present from another thread than the main render thread, and two threads inside the evaluation
        // would write the same vectors (the crash at the start of the game, heap corruption 0xC0000374, 3 times in about 35 starts on 26/12/2026). The one that
        // finds it busy leaves; the log counts them, so the suspicion is proven or dropped.
        std::unique_lock<std::mutex> turn(presentMutex_, std::try_to_lock);
        if (!turn.owns_lock()) {
            presentContended_.fetch_add(1, std::memory_order_relaxed);
            return;
        }
        LARGE_INTEGER counter{}, frequency{};
        QueryPerformanceCounter(&counter);
        QueryPerformanceFrequency(&frequency);
        if (lastHookQpc_ && (counter.QuadPart - lastHookQpc_) * 1000 < frequency.QuadPart * 2) {
            presentHookSkipped_.fetch_add(1, std::memory_order_relaxed);
            return;
        }
        lastHookQpc_ = counter.QuadPart;
        EvaluateFrame();
    }

    // ---- once per presented frame (the ScriptHookV present callback) ------------------------------------------------------------------------------
    // Evaluates every avatar: the active one with its weights, the others at their defaults (the first call hides what is switched off by default, as in the
    // Legacy), steps the cloth of the active one with the high resolution clock and queues what the pool must be given.
    void OnPresent() {
        std::unique_lock<std::mutex> turn(presentMutex_, std::try_to_lock);  // see OnPresentHook
        if (!turn.owns_lock()) {
            presentContended_.fetch_add(1, std::memory_order_relaxed);
            return;
        }
        EvaluateFrame();
    }

private:
    // The body of one presented frame; the caller holds presentMutex_.
    void EvaluateFrame() {
        // The first presented frame: the draw hook knows the meshes from the moment the M2 is wired, but the clock of presents only starts with the hook of Present (the attach of Streamline can take
        // seconds), so what was seen drawn before is older than it looks. Every mesh must be seen again before it is written (audit 68 round 3: Codex 1)
        if (presentCalls_.load(std::memory_order_relaxed) == 0) {
            for (Slot& slot : slots_) {
                slot.seen.store(0u, std::memory_order_relaxed);
                slot.seenTick.store(0u, std::memory_order_relaxed);
            }
        }
        presentCalls_.fetch_add(1);
        const uint64_t frameStamp = presentCalls_.load(std::memory_order_relaxed) + 1u;
        if (avatars_.empty() || disabled_.load(std::memory_order_acquire)) return;
        if (Backlog() >= kMaxPendingBytes) {  // nobody is taking the updates (no main queue, a busy ring): do not make more, so what the host believes is in the pool stays true
            if (!overflowLogged_.exchange(true, std::memory_order_relaxed)) Say("m2: %llu MB of updates are waiting for the copies: not evaluating until they are written", static_cast<unsigned long long>(Backlog() >> 20));
            return;
        }
        PruneGoneSlots(frameStamp);
        {
            std::lock_guard<std::mutex> hold(shotMutex_);
            if (shot_.version != seenVersion_) {
                local_ = shot_;
                seenVersion_ = shot_.version;
            }
        }
        const auto started = std::chrono::steady_clock::now();
        LARGE_INTEGER counter{}, frequency{};
        QueryPerformanceCounter(&counter);
        QueryPerformanceFrequency(&frequency);
        const double seconds = static_cast<double>(counter.QuadPart) / static_cast<double>(frequency.QuadPart);
        std::vector<Pending> made;
        for (size_t index = 0; index < avatars_.size(); ++index) {
            Avatar& avatar = *avatars_[index];
            if (!AvatarVisible(avatar, frameStamp)) {
                if (avatar.clothStarted && avatar.ped != local_.activePed) {  // it stops being the active avatar while none of its meshes is drawn: the solver starts clean when it is the active one again (Codex 7)
                    avatar.cloth.Advance(avatar.set.cloths, std::vector<char>(), avatar.model, gtav_vtoon::U2RClothPose{}, 0, 1.0, avatar.set.vertexCount);
                    avatar.clothStarted = false;
                }
                continue;
            }
            for (size_t mesh = 0; mesh < avatar.sidecar.meshes.size(); ++mesh) {
                Slot& slot = slots_[avatar.firstMesh + mesh];
                // the request is taken FIRST and the generation read after it: OnDraw raises the generation before it posts the request, so whoever sees the request sees the generation
                const uint64_t genBefore = slot.generation.load(std::memory_order_acquire);
                const bool takeRequest = slot.usable && genBefore != 0u && SlotWritable(slot, frameStamp);  // a request is only taken while the mesh is bound AND written to, else it waits (audit 66 round 4)
                const uint8_t resyncMode = takeRequest ? slot.resync.exchange(0u, std::memory_order_acq_rel) : 0u;
                // a whole rewrite is stamped with the generation read after the request (OnDraw raised it before posting it); a diff keeps the one read before: if a bind came in between,
                // Inject finds another generation, drops the diff and asks for the whole rewrite
                avatar.evalGenerations[mesh] = resyncMode == 2u ? slot.generation.load(std::memory_order_acquire) : genBefore;
                if (resyncMode == 2u) avatar.host->ForceRewrite(mesh);
                else if (resyncMode == 1u) avatar.host->Invalidate(mesh);
            }
            const bool active = avatar.ped == local_.activePed;
            const std::vector<float>* clothOffsets = nullptr;
            bool clothMoved = false;
            if (active && cloth_ && !avatar.set.cloths.empty()) {
                clothMoved = FeedCloth(avatar, local_.cloth, clothOffsets, counter.QuadPart, static_cast<double>(frequency.QuadPart));
                avatar.clothStarted = true;
                if (clothOffsets) avatar.clothApplied = true;
            } else if (!active && (avatar.clothApplied || avatar.clothStarted)) {
                // it stops being the avatar the cloth is fed for (the Legacy keeps a solver per avatar, here only the active one runs): its mesh gets the shape it has without the
                // cloth, once, instead of staying frozen in the last simulated one (audit 66: agy 10, Codex 15)
                if (avatar.clothApplied) {
                    if (avatar.restCloth.empty()) avatar.restCloth.assign(static_cast<size_t>(avatar.set.vertexCount) * 3u, 0.0f);
                    clothOffsets = &avatar.restCloth;
                    clothMoved = true;
                    avatar.clothApplied = false;
                }
                avatar.clothStarted = false;
                avatar.cloth.Advance(avatar.set.cloths, std::vector<char>(), avatar.model, gtav_vtoon::U2RClothPose{}, 0, 1.0, avatar.set.vertexCount);  // a pose of no model: the solver is stopped and starts clean when the avatar is the active one again (audit 66: agy 4)
            }
            for (auto& update : avatar.host->Evaluate(local_.values, clothOffsets, {seconds, clothMoved, active})) {
                const size_t localMesh = update.mesh;
                Slot& slot = slots_[avatar.firstMesh + localMesh];
                const uint64_t meshGen = avatar.evalGenerations[localMesh];
                if (!slot.usable || !meshGen) continue;
                if (!SlotWritable(slot, frameStamp)) {  // the host believes it wrote this: the mesh gets the whole image when it is written to again (audit 66 round 4: Opus 1, agy 1)
                    if (slot.address.load(std::memory_order_acquire) != 0u) RequestResync(slot, 2u);
                    continue;
                }
                update.mesh += avatar.firstMesh;  // from here on a flat mesh index
                made.push_back({std::move(update), meshGen});
            }
            if (avatar.host->Version() != avatar.reportedWeights) ReportWeights(avatar);
        }
        frameMicros_ += std::chrono::duration<double, std::micro>(std::chrono::steady_clock::now() - started).count();
        ++frames_;
        if (!made.empty()) {
            uint64_t madeBytes = 0;
            for (const auto& item : made) madeBytes += item.update.bytes.size();
            std::lock_guard<std::mutex> hold(pendingMutex_);
            for (auto& item : made) pending_.push_back(std::move(item));
            pendingBytes_ += madeBytes;
        }
        if (frames_ == 600) {
            if (perfLog_.load(std::memory_order_relaxed)) Say("m2 perf: %.1f us per presented frame on average (600 frames, %s), %zu updates written, %.1f MB copied, cloth: %zu frames, solver %.2f ms, step avg %.2f min %.2f max %.2f ms, present hook calls %llu (%llu skipped as duplicates), render thread Inject avg %.1f us over %llu calls",
                frameMicros_ / 600.0, presentDriven_.load() ? "present hook" : "script thread", written_.load(), double(copiedBytes_.load()) / 1048576.0, clothFrames_, clothSolveMillis_,
                stepCount_ ? stepSum_ / double(stepCount_) : 0.0, stepCount_ ? stepMin_ : 0.0, stepMax_,
                static_cast<unsigned long long>(presentHookCalls_.load()), static_cast<unsigned long long>(presentHookSkipped_.load()),
                injectCalls_.load() ? double(injectNanos_.load()) / 1000.0 / double(injectCalls_.load()) : 0.0, static_cast<unsigned long long>(injectCalls_.load()));
            injectNanos_ = 0;
            injectCalls_ = 0;
            stepMin_ = 1e9;
            stepMax_ = stepSum_ = 0;
            stepCount_ = 0;
            frames_ = 0;
            frameMicros_ = 0;
            if (perfLog_.load(std::memory_order_relaxed) && presentContended_.load()) Say("m2: %llu presents found another thread inside the evaluation and left", static_cast<unsigned long long>(presentContended_.load()));
        }
    }

public:

    void EnableCloth(bool on) { cloth_ = on; }
    void EnablePerfLog(bool on) { perfLog_.store(on, std::memory_order_relaxed); }  // `m2_perf = 1`: the line every 600 frames goes to the log

    // What the avatar's pose switches off, for the plugin log (every change of the weights, at most 60 lines in all: the log must not grow with the play time)
    void ReportWeights(Avatar& avatar) {
        avatar.reportedWeights = avatar.host->Version();
        if (weightReports_ >= 60u) return;
        ++weightReports_;
        size_t hiddenCount = 0;
        for (const char flag : avatar.host->Hidden()) hiddenCount += flag != 0;
        std::string off;
        size_t offCount = 0;
        const auto& factors = avatar.host->Factors();
        for (size_t shape = 0; shape < avatar.set.shapes.size() && shape < factors.size(); ++shape) {
            if (factors[shape] == 0.0f || !U2RIsToggle(avatar.set.shapes[shape].name)) continue;
            if (offCount++ < 12u) off += (off.empty() ? "" : ", ") + avatar.set.shapes[shape].name;
        }
        Say("m2: %s weights #%u (%s): %zu of %u vertices switched off by %zu toggles: %s", avatar.ped.c_str(), avatar.host->Version(), avatar.ped == local_.activePed ? "active" : "waiting",
            hiddenCount, avatar.set.vertexCount, offCount, off.c_str());
        // the shapes that move the most (|factor|, toggles excluded): what the pose does to the vertices, to compare with the offline evaluation of the Animator
        std::vector<std::pair<float, size_t>> moving;
        for (size_t shape = 0; shape < avatar.set.shapes.size() && shape < factors.size(); ++shape)
            if (factors[shape] != 0.0f && !U2RIsToggle(avatar.set.shapes[shape].name)) moving.push_back({std::fabs(factors[shape]), shape});
        std::sort(moving.begin(), moving.end(), [](const auto& left, const auto& right) { return left.first > right.first; });
        std::string top;
        for (size_t at = 0; at < moving.size() && at < 8u; ++at)
            top += (top.empty() ? "" : ", ") + avatar.set.shapes[moving[at].second].name + "=" + std::to_string(factors[moving[at].second]).substr(0, 6);
        Say("m2: %s weights #%u: %zu shapes move vertices; the biggest: %s", avatar.ped.c_str(), avatar.host->Version(), moving.size(), top.c_str());
    }

    // ---- render thread -------------------------------------------------------------------------------------------------------------------------
    // A one-byte table lookup the draw hook does for EVERY draw: only an index count that some avatar mesh has (all LODs, not only the ones of the geometry table
    // the plugin draws with) goes on to the full key lookup.
    bool WantsIndices(uint32_t indices) const { return wanted_[indices & 0xFFFFu] != 0; }

    // The draw hook calls this for every draw that matches the geometry table; the first time a mesh shows its address, and whenever it changes, the host is told
    // to compare the whole mesh again (the game streamed it in again).
    void OnDraw(uint32_t indices, uint32_t stride, uint32_t bytes, uint64_t address) {
        if (slots_.empty() || !address) return;
        const auto found = byKey_.find({indices, stride, bytes});
        if (found == byKey_.end()) return;
        Slot& slot = slots_[found->second];
        if (!slot.usable) {
            // a mesh we do not write (an ambiguous key, one too large) is drawn here: whoever was bound to these bytes must stop writing there (audit 66 final: Codex 4); the
            // address is remembered so a mesh that stays where it is costs one comparison per draw
            if (slot.address.exchange(address, std::memory_order_relaxed) != address) ReleaseRange(address, bytes);
            return;
        }
        const uint64_t frameStamp = presentCalls_.load(std::memory_order_relaxed) + 1u;
        const uint64_t nowTick = GetTickCount64();
        const uint64_t previousSeen = slot.seen.exchange(frameStamp, std::memory_order_relaxed);
        const uint64_t previousTick = slot.seenTick.exchange(nowTick, std::memory_order_relaxed);
        const bool cameBack = !(IsSlotVisible(previousSeen, frameStamp) || (previousSeen != 0u && Within(nowTick, previousTick, kWriteMillis)));  // back after the WRITING window: the whole image, even if no update was dropped
        if (!cameBack && slot.address.load(std::memory_order_acquire) == address) return;
        uint64_t foundPoolAddress = 0;
        uint64_t foundOffset = 0;
        bool bound = false;
        bool announce = false;
        bool lastLine = false;  // the 8th line of its kind about this mesh: the log says that it stops
        Microsoft::WRL::ComPtr<ID3D12Resource> oldPool;
        std::vector<Microsoft::WRL::ComPtr<ID3D12Resource>> overlapped;  // released outside the mutex
        {
            std::unique_lock<std::mutex> hold(poolMutex_);
            WaitForSubmission(hold);  // a list that was checked and not yet submitted must not meet the new owner of its bytes (audit 66 final: Codex 3)
            if (!cameBack && slot.address.load(std::memory_order_relaxed) == address) return;
            for (Pool& pool : pools_) {
                if (address < pool.address || bytes > pool.size || address - pool.address > pool.size - bytes) continue;
                pool.hosted = true;  // a pool that held an avatar mesh is the last one to be evicted
                oldPool = std::move(slot.target.pool);
                slot.target = {pool.resource, address - pool.address, stride};
                slot.address.store(address, std::memory_order_release);
                slot.generation.fetch_add(1u, std::memory_order_acq_rel);  // BEFORE the request: whoever reads the request also reads the new generation (audit 66 round 2: agy 1, Opus 5)
                RequestResync(slot, 2u);  // WHOLE: the pool may still hold bytes of an earlier pose that the originals do not describe (audit 66: Opus, Codex)
                foundPoolAddress = pool.address;
                foundOffset = address - pool.address;
                bound = true;
                UnbindOverlappingLocked(pool.resource.Get(), foundOffset, bytes, found->second, overlapped);  // the game reuses the range of a mesh it stopped drawing
                ForgetUnwrittenOverlappingLocked(address, bytes, found->second);  // and the mesh nobody writes that was drawn there is not "already known at this address" when it comes back (Codex 2, Opus 3)
                break;
            }
            if (!bound) {  // an address no buffer we know contains: the old target must not go on being written; the address stays 0 so the next draw looks again (the buffer may arrive later)
                oldPool = std::move(slot.target.pool);
                slot.target = {};
                slot.address.store(0u, std::memory_order_release);
                slot.generation.fetch_add(1u, std::memory_order_acq_rel);
            }
            announce = slot.saidAddress != address || slot.saidBound != bound;
            slot.saidAddress = address;
            slot.saidBound = bound;
            uint32_t& said = slot.saidCount[bound ? 1 : 0];  // "in no buffer" and "is at pool" are counted apart: the second is the one that matters (audit 68 round 3: Opus 2)
            if (announce && said >= kMaxSaidPerMesh) announce = false;  // the log opens a file for each line, on the thread that draws, on a disk that may be slow
            else if (announce) lastLine = ++said == kMaxSaidPerMesh;
        }
        if (!bound && announce) {
            Say("m2: %s mesh %u/%u/%u is at 0x%llX, in no buffer the plugin knows: it is not written", avatars_[slot.avatar]->ped.c_str(), indices, stride, bytes,
                static_cast<unsigned long long>(address));
        }
        if (bound && announce) {
            Say("m2: %s mesh %u/%u/%u is at pool 0x%llX + %llu", avatars_[slot.avatar]->ped.c_str(), indices, stride, bytes,
                static_cast<unsigned long long>(foundPoolAddress), static_cast<unsigned long long>(foundOffset));
        }
        if (announce && lastLine) Say("m2: %s mesh %u/%u/%u: no more lines of this kind for it in this session", avatars_[slot.avatar]->ped.c_str(), indices, stride, bytes);
    }

    // Whoever is bound inside [offset, offset + bytes) of this buffer (but `except`) stops writing there: its target goes, its generation goes up, its address is 0.
    void UnbindOverlappingLocked(ID3D12Resource* resource, uint64_t offset, uint64_t bytes, size_t except, std::vector<Microsoft::WRL::ComPtr<ID3D12Resource>>& released) {
        for (size_t index = 0; index < slots_.size(); ++index) {
            Slot& other = slots_[index];
            if (index == except || other.target.pool.Get() != resource) continue;
            const uint64_t otherStart = other.target.offset, otherEnd = other.target.offset + other.rangeBytes;
            if (otherStart < offset + bytes && offset < otherEnd) {
                released.push_back(std::move(other.target.pool));
                other.target = {};
                other.address.store(0u, std::memory_order_release);
                other.generation.fetch_add(1u, std::memory_order_acq_rel);
            }
        }
    }
    // The meshes nobody writes (an ambiguous key, one too large) remember the address they were drawn at, so that a mesh that stays put costs one comparison per draw. When a
    // mesh we write is bound over that address the memory is wrong: the next draw of the unwritten mesh must look again and free the range.
    void ForgetUnwrittenOverlappingLocked(uint64_t address, uint64_t bytes, size_t except) {
        for (size_t index = 0; index < slots_.size(); ++index) {
            Slot& other = slots_[index];
            if (index == except || other.usable) continue;
            const uint64_t where = other.address.load(std::memory_order_relaxed);
            if (where && where < address + bytes && address < where + other.rangeBytes) other.address.store(0u, std::memory_order_relaxed);
        }
    }
    // The list Inject handed out is between its last check and its submission (Submitted). Its copies are for the OLD owner of the range and will run anyway: a bind that comes
    // now waits (a few milliseconds at most; `hold` is let go while it waits) so that the new owner is bound AFTER the list is on the queue, and its whole rewrite, asked for at the
    // bind, comes in a later list of the same queue. What the wait cannot do is stop the copies from reaching a mesh the plugin does not write (known limit: the range has to
    // change owner inside the writing window, 50 ms or three presents, audit 66 final: Opus 4).
    // When the deadline passes (the thread that has to submit was stopped for longer than that) the list is CANCELLED instead of the bind going on beside it: the thread that
    // submits claims the list first (ClaimSubmission) and finds it cancelled, drops it and asks for the whole image of its meshes again (Cancelled). A list that is already
    // being submitted cannot be cancelled: the bind waits for it (with a long deadline, only against a hook that never calls Submitted). The thread that holds the list cannot
    // wait for itself: its bind cancels the list at once (audit 66 final: Codex 1, third round).
    void WaitForSubmission(std::unique_lock<std::mutex>& hold) {
        uint8_t state = listState_.load(std::memory_order_acquire);
        if (state == kListIdle || state == kListCancelled) return;
        if (injectThread_.load(std::memory_order_relaxed) == GetCurrentThreadId()) {
            uint8_t expected = kListInFlight;
            listState_.compare_exchange_strong(expected, kListCancelled, std::memory_order_acq_rel);
            return;
        }
        const auto begin = std::chrono::steady_clock::now();
        for (;;) {
            state = listState_.load(std::memory_order_acquire);
            if (state == kListIdle || state == kListCancelled) return;
            const auto waited = std::chrono::steady_clock::now() - begin;
            if (state == kListInFlight && waited >= std::chrono::milliseconds(submitWaitMillis_.load(std::memory_order_relaxed))) {
                uint8_t expected = kListInFlight;
                if (listState_.compare_exchange_strong(expected, kListCancelled, std::memory_order_acq_rel)) return;
                continue;  // it was claimed meanwhile: it is being submitted, wait for that
            }
            if (state == kListSubmitting && waited >= std::chrono::seconds(2)) return;  // a hook that never reports: the bind goes on rather than hang the render thread
            hold.unlock();
            std::this_thread::yield();
            hold.lock();
        }
    }
    // The thread that executes the lists asks before it submits the list Inject gave: false when a bind cancelled it (then it calls Cancelled instead of submitting).
    bool ClaimSubmission() {
        uint8_t expected = kListInFlight;
        return listState_.compare_exchange_strong(expected, kListSubmitting, std::memory_order_acq_rel);
    }
    // The list was cancelled by a bind: its copies never run, the slot of the ring is free again and every mesh of its batch gets the whole image again.
    void Cancelled() {
        writer_.Abandon();
        for (const size_t mesh : inFlightMeshes_) {
            if (mesh < slots_.size()) RequestResync(slots_[mesh], 2u);
        }
        inFlightMeshes_.clear();
        listState_.store(kListIdle, std::memory_order_release);
        injectMutex_.unlock();
    }
    void SetSubmitWaitMillis(unsigned millis) { submitWaitMillis_.store(millis, std::memory_order_relaxed); }  // for the test
    void ReleaseRange(uint64_t address, uint64_t bytes) {
        std::vector<Microsoft::WRL::ComPtr<ID3D12Resource>> released;  // let go outside the mutex
        std::unique_lock<std::mutex> hold(poolMutex_);
        WaitForSubmission(hold);
        for (Pool& pool : pools_) {
            if (address < pool.address || bytes > pool.size || address - pool.address > pool.size - bytes) continue;
            UnbindOverlappingLocked(pool.resource.Get(), address - pool.address, bytes, SIZE_MAX, released);
            break;
        }
    }

    // A buffer the game created: kept (one reference, at most kMaxPools) when it can be the avatar vertex pool: custom heap, no CPU access, several MB.
    void OnResource(ID3D12Resource* resource, uint64_t size, UINT heapType) {
        if (!resource || heapType != D3D12_HEAP_TYPE_CUSTOM || size < (4ull << 20) || size > (512ull << 20)) return;
        const uint64_t address = resource->GetGPUVirtualAddress();
        if (!address) return;
        Microsoft::WRL::ComPtr<ID3D12Resource> incoming(resource);
        std::vector<Microsoft::WRL::ComPtr<ID3D12Resource>> released;
        const uint64_t frameStamp = presentCalls_.load(std::memory_order_relaxed) + 1u;
        {
            std::lock_guard<std::mutex> hold(poolMutex_);
            PruneGoneSlotsLocked(frameStamp, released);
            for (size_t index = 0; index < pools_.size(); ++index) {
                if (pools_[index].resource.Get() == resource) {
                    Pool moved = std::move(pools_[index]);
                    pools_.erase(pools_.begin() + static_cast<ptrdiff_t>(index));
                    pools_.push_back(std::move(moved));
                    return;
                }
            }
            for (size_t index = 0; index < pools_.size();) {  // buffers the game already released: only this list still holds them
                if (OnlyOurs(pools_[index].resource.Get())) {
                    released.push_back(std::move(pools_[index].resource));
                    pools_.erase(pools_.begin() + static_cast<ptrdiff_t>(index));
                } else {
                    ++index;
                }
            }
            if (pools_.size() >= kMaxPools) {
                size_t victim = pools_.size();
                for (int pass = 0; pass < 2 && victim == pools_.size(); ++pass) {  // first one that never held an avatar mesh, then any that no mesh writes to
                    for (size_t index = 0; index < pools_.size(); ++index) {
                        if (!PoolInUseLocked(pools_[index].resource.Get()) && (pass == 1 || !pools_[index].hosted)) {
                            victim = index;
                            break;
                        }
                    }
                }
                if (victim < pools_.size()) {
                    released.push_back(std::move(pools_[victim].resource));
                    pools_.erase(pools_.begin() + static_cast<ptrdiff_t>(victim));
                } else if (pools_.size() >= kHardMaxPools) {
                    for (Slot& slot : slots_) {  // the meshes bound in the pool that goes lose their target: nothing is written there any more (audit 66 final: Codex 5, third round)
                        if (slot.target.pool.Get() != pools_.front().resource.Get()) continue;
                        released.push_back(std::move(slot.target.pool));
                        slot.target = {};
                        slot.address.store(0u, std::memory_order_release);
                        slot.generation.fetch_add(1u, std::memory_order_acq_rel);
                    }
                    released.push_back(std::move(pools_.front().resource));
                    pools_.erase(pools_.begin());
                }
            }
            pools_.push_back({std::move(incoming), address, size});
        }
    }

    void SetDevice(ID3D12Device* device) { device_.store(device, std::memory_order_release); }
    bool MatchesDevice(ID3D12Device* device) const { return device && device == device_.load(std::memory_order_acquire); }
    size_t WrittenUpdates() const { return written_.load(std::memory_order_relaxed); }
    uint64_t CopiedBytes() const { return copiedBytes_.load(std::memory_order_relaxed); }
    bool InjectionDisabled() const { return disabled_.load(std::memory_order_acquire); }
    uint64_t WaitingBytes() const { return Backlog(); }  // what is made and not yet written: pending plus what Inject keeps for a free slot
    uint64_t PendingBytes() const {
        std::lock_guard<std::mutex> hold(pendingMutex_);
        return pendingBytes_;
    }
    void DisableInjection(const char* reason) {
        if (!disabled_.exchange(true, std::memory_order_acq_rel) && reason) Say("%s", reason);
        std::lock_guard<std::mutex> hold(pendingMutex_);
        pending_.clear();
        pendingBytes_ = 0;
        carryMirror_.store(0, std::memory_order_relaxed);  // nothing is waited for any more: the hold on the evaluation is moot
    }

    // From the hook of ExecuteCommandLists of the main direct queue, before the game's own lists are forwarded. Returns the list to execute first (or nullptr).
    ID3D12CommandList* Inject() {
        ID3D12Device* activeDevice = device_.load(std::memory_order_acquire);
        if (!activeDevice || disabled_.load(std::memory_order_acquire)) return nullptr;
        // One thread at a time from the record to Submitted: the vectors of the carry and the slots of the writer are not shared. Busy: the updates wait for the next call.
        std::unique_lock<std::mutex> turn(injectMutex_, std::try_to_lock);
        if (!turn.owns_lock()) return nullptr;
        const auto injectStart = std::chrono::steady_clock::now();
        struct Timer {  // what this call costs on the render thread, for the log
            Runtime& self;
            std::chrono::steady_clock::time_point start;
            ~Timer() {
                self.injectNanos_.fetch_add(static_cast<uint64_t>(std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now() - start).count()));
                self.injectCalls_.fetch_add(1);
            }
        } timer{*this, injectStart};
        if (!writerReady_) {
            writerReady_ = writer_.Init(activeDevice, kSlotBytes);
            if (!writerReady_) {
                DisableInjection("m2: the upload ring could not be created: nothing is written");
                return nullptr;
            }
        }
        writer_.ReclaimCompleted();
        {
            std::lock_guard<std::mutex> hold(pendingMutex_);
            for (auto& item : pending_) carry_.push_back(std::move(item));
            pending_.clear();
            MirrorCarry();  // before pendingBytes_ goes to 0: Backlog() never reads less than what is waiting (audit 66 round 2: agy 3)
            pendingBytes_ = 0;
        }
        if (carry_.empty()) return nullptr;
        uint64_t carryBytes = 0;
        for (const auto& item : carry_) carryBytes += item.update.bytes.size();
        carryMirror_.store(carryBytes, std::memory_order_relaxed);
        if (carryBytes > kHardPendingBytes) {  // far past what one frame of whole meshes can make: something is wrong, stop for good rather than grow
            carry_.clear();
            carryMirror_.store(0, std::memory_order_relaxed);
            DisableInjection("m2: more than 512 MB of updates are waiting: injection stopped");
            return nullptr;
        }
        const uint64_t frameStamp = presentCalls_.load(std::memory_order_relaxed) + 1u;
        std::vector<u2r_pool_writer::Target> targets(slots_.size());
        std::vector<uint64_t> generations(slots_.size(), 0u);
        std::vector<char> bound(slots_.size(), 0);  // has a buffer, even if it is not written to at this moment
        {
            std::lock_guard<std::mutex> hold(poolMutex_);
            for (size_t index = 0; index < slots_.size(); ++index) {
                const bool visible = slots_[index].usable && SlotWritable(slots_[index], frameStamp);
                generations[index] = slots_[index].generation.load(std::memory_order_acquire);
                bound[index] = slots_[index].usable && slots_[index].target.pool ? 1 : 0;
                if (visible && slots_[index].target.pool) targets[index] = slots_[index].target;
            }
        }
        size_t writePos = 0;
        for (size_t readPos = 0; readPos < carry_.size(); ++readPos) {
            Pending& item = carry_[readPos];
            const size_t mesh = item.update.mesh;
            if (mesh >= slots_.size()) continue;
            if (!targets[mesh].pool) {  // not written to now: the host still believes it was, so ask for the whole image if the mesh has a buffer
                if (bound[mesh]) RequestResync(slots_[mesh], 2u);
                continue;
            }
            if (item.generation != generations[mesh]) {
                RequestResync(slots_[mesh], 2u);
                continue;
            }
            if (writePos != readPos) carry_[writePos] = std::move(item);
            ++writePos;
        }
        carry_.resize(writePos);
        MirrorCarry();
        if (carry_.empty()) return nullptr;
        std::vector<u2r_morph_gen9::Update> batch;
        size_t take = 0;
        uint64_t total = 0;
        for (; take < carry_.size(); ++take) {  // as many updates as fit one slot, in order
            const uint64_t size = carry_[take].update.bytes.size();
            if (total && total + size > kSlotBytes) break;
            total += size;
        }
        for (size_t index = 0; index < take; ++index) batch.push_back(carry_[index].update);
        ID3D12CommandList* list = writer_.Record(batch, targets);
        if (list) {
            // a mesh may have been bound somewhere else (or its bytes taken by another mesh) while the copies were recorded: the list is not executed and the whole image
            // is asked for again (audit 66 final: Codex 5)
            bool stale = false;
            {
                std::lock_guard<std::mutex> hold(poolMutex_);
                for (size_t index = 0; index < take; ++index) {
                    const size_t mesh = carry_[index].update.mesh;
                    if (mesh < slots_.size() && slots_[mesh].generation.load(std::memory_order_acquire) != generations[mesh]) {
                        stale = true;
                        RequestResync(slots_[mesh], 2u);
                    }
                }
                if (!stale) {  // set under the same lock as the check: a bind that gets the lock after it sees the list in flight and waits for Submitted
                    injectThread_.store(GetCurrentThreadId(), std::memory_order_relaxed);
                    inFlightMeshes_.clear();
                    for (size_t index = 0; index < take; ++index) inFlightMeshes_.push_back(carry_[index].update.mesh);
                    listState_.store(kListInFlight, std::memory_order_release);
                }
            }
            if (stale) {
                writer_.Abandon();
                return nullptr;  // the batch stays in carry_: the next call drops what no longer matches and asks for the rewrite
            }
        }
        if (!list) {
            if (writer_.Failed()) {
                carry_.clear();
                DisableInjection("m2: D3D12 device lost while checking the upload fence: injection stopped");
                return nullptr;
            }
            if (writer_.TooBig()) {  // a single update larger than a slot cannot ever be written: drop it and say so
                Say("m2: an update of %llu bytes does not fit the upload slot: dropped", static_cast<unsigned long long>(total));
                carry_.erase(carry_.begin(), carry_.begin() + take);
                MirrorCarry();
            }
            return nullptr;  // a slot is still busy: the same updates are tried again on the next call
        }
        carry_.erase(carry_.begin(), carry_.begin() + take);
        MirrorCarry();
        written_ += writer_.LastCopiedUpdates();
        copiedBytes_ += writer_.LastCopiedBytes();
        overflowLogged_.store(false, std::memory_order_relaxed);
        turn.release();  // stays locked until Submitted: the caller executes the list and signals the fence in between
        return list;
    }
    void Submitted(ID3D12CommandQueue* queue) {
        inFlightMeshes_.clear();
        listState_.store(kListIdle, std::memory_order_release);  // the list is on the queue (or never will be): the binds that waited go on
        if (!writer_.Submitted(queue)) {
            carry_.clear();
            carryMirror_.store(0, std::memory_order_relaxed);
            DisableInjection("m2: queue->Signal failed: injection stopped to protect GPU command allocators");
        }
        injectMutex_.unlock();
    }

private:
    struct Pool {
        Microsoft::WRL::ComPtr<ID3D12Resource> resource;
        uint64_t address{}, size{};
        bool hosted = false;  // an avatar mesh was bound inside it
    };
    // The game released the buffer when the list holds the last reference to it.
    static bool OnlyOurs(ID3D12Resource* resource) {
        resource->AddRef();
        return resource->Release() == 1u;
    }
    static constexpr uint32_t kMaxSaidPerMesh = 8;  // lines about the same mesh in the log of the session
    struct Slot {
        size_t avatar{}, mesh{};
        bool usable = false;
        std::atomic<uint64_t> address{0};
        std::atomic<uint64_t> seen{0};
        std::atomic<uint64_t> seenTick{0};  // GetTickCount64() of the last draw: with frame generation a drawn frame is followed by several presents
        uint32_t rangeBytes = 0;            // the bytes the mesh occupies in the pool (the key's third number)
        bool saidBound = false;             // ... and whether it was said as bound or as unknown
        uint64_t saidAddress = 0;           // the address the log last said for this mesh (under poolMutex_): one line per address, not one per return
        uint32_t saidCount[2]{};            // how many lines the log said about this mesh, unbound and bound (under poolMutex_): a mesh that alternates between addresses wrote 41 thousand lines in 6 minutes (29/12/2026)
        std::atomic<uint64_t> generation{0};
        std::atomic<uint8_t> resync{0};
        u2r_pool_writer::Target target{};
    };
    struct Pending {
        u2r_morph_gen9::Update update;
        uint64_t generation{};
    };

    // What waits to be written: the updates made but not yet taken by Inject and the ones Inject keeps for a free slot.
    uint64_t Backlog() const {
        std::lock_guard<std::mutex> hold(pendingMutex_);
        return pendingBytes_ + carryMirror_.load(std::memory_order_relaxed);
    }
    void MirrorCarry() {
        uint64_t bytes = 0;
        for (const auto& item : carry_) bytes += item.update.bytes.size();
        carryMirror_.store(bytes, std::memory_order_relaxed);
    }
    static void RequestResync(Slot& slot, uint8_t mode) {
        uint8_t current = slot.resync.load(std::memory_order_relaxed);
        while (current < mode && !slot.resync.compare_exchange_weak(current, mode, std::memory_order_release, std::memory_order_relaxed)) {
        }
    }

    // A tick that went back (two threads read the clock either side of a jump) counts as "just now": the subtraction must never wrap.
    static bool Within(uint64_t now, uint64_t then, uint64_t window) { return now < then || now - then <= window; }
    // Keeps the binding: drawn in the last three presents or the last kGoneMillis (audit 66 round 3: agy 2).
    bool SlotVisible(const Slot& slot, uint64_t frameStamp) const {
        const uint64_t lastSeen = slot.seen.load(std::memory_order_relaxed);
        return IsSlotVisible(lastSeen, frameStamp) || (lastSeen != 0u && Within(GetTickCount64(), slot.seenTick.load(std::memory_order_relaxed), kGoneMillis));
    }
    // Is written to: bound to a buffer (the address is 0 for an unknown one) and drawn lately; the window is shorter than the one that keeps the binding, because
    // a mesh the game stopped drawing may be reused by another one soon (Opus 2, agy 2, Opus 3, agy 3).
    bool SlotWritable(const Slot& slot, uint64_t frameStamp) const {
        if (slot.address.load(std::memory_order_acquire) == 0u) return false;
        const uint64_t lastSeen = slot.seen.load(std::memory_order_relaxed);
        return IsSlotVisible(lastSeen, frameStamp) || (lastSeen != 0u && Within(GetTickCount64(), slot.seenTick.load(std::memory_order_relaxed), kWriteMillis));
    }
    static bool IsSlotVisible(uint64_t lastSeen, uint64_t frameStamp) {
        return lastSeen != 0u && (frameStamp <= lastSeen || frameStamp - lastSeen <= kGoneFrames);
    }
    bool AvatarVisible(const Avatar& avatar, uint64_t frameStamp) const {
        for (size_t mesh = 0; mesh < avatar.sidecar.meshes.size(); ++mesh) {
            const Slot& slot = slots_[avatar.firstMesh + mesh];
            if (slot.usable && slot.generation.load(std::memory_order_relaxed) != 0u &&
                SlotWritable(slot, frameStamp))
                return true;
        }
        return false;
    }
    bool PoolInUseLocked(const ID3D12Resource* resource) const {
        for (const Slot& slot : slots_)
            if (slot.target.pool.Get() == resource) return true;
        return false;
    }
    void PruneGoneSlotsLocked(uint64_t frameStamp, std::vector<Microsoft::WRL::ComPtr<ID3D12Resource>>& released) {
        for (Slot& slot : slots_) {
            if (!slot.target.pool) continue;
            if (SlotVisible(slot, frameStamp)) continue;
            released.push_back(std::move(slot.target.pool));
            slot.target = {};
            slot.address.store(0u, std::memory_order_release);
            slot.generation.fetch_add(1u, std::memory_order_acq_rel);
        }
    }
    void PruneGoneSlots(uint64_t frameStamp) {
        bool anyGone = false;
        for (const Slot& slot : slots_) {
            if (slot.address.load(std::memory_order_relaxed) != 0u &&
                !SlotVisible(slot, frameStamp)) {
                anyGone = true;
                break;
            }
        }
        if (!anyGone) return;
        std::vector<Microsoft::WRL::ComPtr<ID3D12Resource>> released;
        std::lock_guard<std::mutex> hold(poolMutex_);
        PruneGoneSlotsLocked(frameStamp, released);
    }

    // What the script thread learned about the cloth of the avatar the player ped wears (natives): the ped, its model, the bone index of every sheet bone and, when
    // GTAVPhysBones.asi publishes no skeleton, the Legacy locator's answer.
    struct ClothContext {
        int ped = 0;
        uint32_t model = 0;
        std::unordered_map<uint32_t, int> boneByTag;
        bool fallbackValid = false;
        uint64_t fallbackObjectMats = 0, fallbackPedMatrix = 0;
        uint32_t fallbackBones = 0;
    };
    struct Shot {
        std::string activePed;
        gtav_vtoon::U2RShapeValues values;
        ClothContext cloth;
        uint64_t version = 0;
    };

    ClothContext BuildClothContext(Avatar& avatar, gtav_vtoon::VToonNativeInvoker& natives) {
        static constexpr uint64_t kPlayerPedId = 0xD80958FC74E988A6ull, kGetEntityModel = 0x9F47B058362C84B5ull, kGetPedBoneIndex = 0x3F428D08BE5AAE31ull;
        ClothContext context;
        context.ped = natives.CallInt(kPlayerPedId);
        context.model = context.ped ? static_cast<uint32_t>(natives.CallInt(kGetEntityModel, context.ped)) : 0u;
        if (!context.ped || context.model != avatar.model) return context;
        if (avatar.clothPed != context.ped || avatar.boneByTag.empty()) {
            avatar.boneByTag.clear();
            avatar.clothPed = context.ped;
            for (const auto& sheet : avatar.set.cloths)
                for (const auto& bone : sheet.bones) avatar.boneByTag[bone.tag] = natives.CallInt(kGetPedBoneIndex, context.ped, static_cast<int>(bone.tag));
        }
        context.boneByTag = avatar.boneByTag;
        if (!shareReady_.load()) {  // PhysBones publishes nothing (yet): the locator of the Legacy build is the fallback
            context.fallbackValid = skeleton_.LocatePedSkeleton(natives, context.ped, context.fallbackObjectMats, context.fallbackPedMatrix, context.fallbackBones);
        }
        return context;
    }

    // The cloth of the avatar the player ped wears: the Legacy's solver and its thread (u2r_cloth_runtime.hpp), stepped once per presented frame with the high
    // resolution clock. The skeleton comes from GTAVPhysBones.asi (it finds the crSkeleton on the Enhanced by structural fingerprint and publishes it once per
    // frame, scripts/physbones_asi/u2r_skeleton_share.hpp). Returns true when the solver gave a new result; `offsets` then points at it. The log says why not.
    bool FeedCloth(Avatar& avatar, const ClothContext& context, const std::vector<float>*& offsets, long long ticks, double ticksPerSecond) {
        const char* why = nullptr;
        gtav_vtoon::U2RClothPose pose;
        if (!shareOpen_ && GetTickCount64() - shareTried_ > 1000) {
            shareTried_ = GetTickCount64();
            shareOpen_ = share_.Open(false);
        }
        u2r_share::Snapshot published;
        const bool fromPhysBones = shareOpen_ && share_.Read(published, GetTickCount64());
        shareReady_.store(fromPhysBones);
        if (!context.ped || context.model != avatar.model) {
            why = "the player ped does not wear this avatar";
        } else if (fromPhysBones && published.model == context.model) {
            pose.objectMats = published.objectMatrices;
            pose.pedMatrix = published.pedMatrix;
            pose.boneCount = published.boneCount;
            const auto snapshotOf = g_clothPoseSnapshot.load(std::memory_order_acquire);
            uint64_t copy = 0;
            uint32_t copyBones = 0;
            if (snapshotOf && snapshotOf(copy, copyBones) && copyBones == published.boneCount) pose.objectMats = copy;  // the animation, as it was after the pose of the frame was complete
        } else if (context.fallbackValid) {
            pose.objectMats = context.fallbackObjectMats;
            pose.pedMatrix = context.fallbackPedMatrix;
            pose.boneCount = context.fallbackBones;
        } else {
            why = shareOpen_ ? "GTAVPhysBones.asi publishes no skeleton for this ped yet, and the locator of the Legacy build finds none"
                             : "no skeleton: GTAVPhysBones.asi has not created the shared block, and the locator of the Legacy build finds none";
        }
        if (!why) {
            pose.model = context.model;
            pose.boneByTag = context.boneByTag;
            std::vector<char> hidden(avatar.set.cloths.size(), 0);
            const std::vector<char>& vertices = avatar.host->Hidden();
            if (!vertices.empty())
                for (size_t sheet = 0; sheet < hidden.size(); ++sheet) hidden[sheet] = u2r_cloth::SheetHidden(avatar.set.cloths[sheet], vertices) ? 1 : 0;
            if (lastQpc_) {  // the step the solver is given, for the log: it must follow the frame time of the game
                const double step = static_cast<double>(ticks - lastQpc_) * 1000.0 / ticksPerSecond;
                stepMin_ = (std::min)(stepMin_, step);
                stepMax_ = (std::max)(stepMax_, step);
                stepSum_ += step;
                ++stepCount_;
            }
            lastQpc_ = ticks;
            if (avatar.cloth.Advance(avatar.set.cloths, hidden, context.model, pose, ticks, ticksPerSecond, avatar.set.vertexCount)) {
                offsets = &avatar.cloth.Offsets();
                const bool fresh = ticks != avatar.lastClothTicks;
                avatar.lastClothTicks = ticks;
                clothSolveMillis_ = avatar.cloth.SolveMillis();
                ++clothFrames_;
                return fresh;
            }
            why = "the solver has no result yet";
        }
        const ULONGLONG now = GetTickCount64();
        if (why != clothWhy_) {  // only when the reason changes: the log must not grow with the play time (audit 66: Opus 8)
            clothWhy_ = why;
            clothSaid_ = now;
            Say("m2 cloth: %s: %s", avatar.ped.c_str(), why);
        }
        return false;
    }

    static std::string ReadFile(const std::string& path) {
        FILE* file = nullptr;
        if (fopen_s(&file, path.c_str(), "rb") != 0 || !file) return {};
        std::string data;
        char chunk[65536];
        for (size_t got; (got = std::fread(chunk, 1, sizeof(chunk), file)) > 0;) {
            if (data.size() + got > kMaxFileBytes) {  // not a file of ours: refused before it fills the memory
                std::fclose(file);
                return {};
            }
            data.append(chunk, got);
        }
        std::fclose(file);
        return data;
    }
    void Say(const char* format, ...) const {
        if (!log_) return;
        char text[512];
        va_list args;
        va_start(args, format);
        std::vsnprintf(text, sizeof(text), format, args);
        va_end(args);
        log_("%s", text);
    }

    static constexpr size_t kMaxPools = 16;
    static constexpr size_t kHardMaxPools = 32;
    static constexpr uint64_t kGoneFrames = 3;     // presents without a draw before a mesh is gone ...
    static constexpr uint64_t kWriteMillis = 50;   // the writing stops after this long without a draw; the binding is kept for kGoneMillis
    static constexpr uint64_t kGoneMillis = 100;   // ... and ALSO this long: frame generation presents a drawn frame several times (audit 66 round 2: Opus 4)
    static constexpr uint64_t kSlotBytes = 16ull << 20;
    static constexpr uint64_t kMaxPendingBytes = 64ull << 20;   // above this the avatars are not evaluated until the copies catch up
    static constexpr uint64_t kMaxFileBytes = 512ull << 20;     // the largest u2r_morph.bin or sidecar read
    static constexpr uint64_t kHardPendingBytes = 512ull << 20;  // above this the injection stops for good
    LogFn log_ = nullptr;
    std::vector<std::unique_ptr<Avatar>> avatars_;
    std::deque<Slot> slots_;  // by flat mesh index; a deque because the atomics inside cannot be moved
    std::unordered_map<MeshKey, size_t, KeyHash> byKey_;
    std::vector<uint8_t> wanted_ = std::vector<uint8_t>(65536, 0);
    std::vector<Pool> pools_;
    std::mutex poolMutex_;
    mutable std::mutex pendingMutex_;
    std::vector<Pending> pending_, carry_;
    uint64_t pendingBytes_ = 0;
    std::atomic<bool> disabled_{false}, overflowLogged_{false}, perfLog_{false};
    std::atomic<uint64_t> carryMirror_{0};  // bytes of `carry_` (which only Inject touches), for the evaluation to read
    u2r_pool_writer::Writer writer_;
    std::atomic<ID3D12Device*> device_{nullptr};
    bool writerReady_ = false;
    gtav_vtoon::VToonAnimatorSkeleton skeleton_;
    u2r_share::Share share_;
    bool shareOpen_ = false;
    std::atomic<bool> shareReady_{false};
    ULONGLONG shareTried_ = 0;
    std::mutex shotMutex_;
    Shot shot_, local_;
    uint64_t seenVersion_ = 0;
    std::atomic<bool> presentDriven_{false};
    std::atomic<const std::atomic<bool>*> presentAttachDone_{nullptr};
    std::atomic<uint64_t> presentHookCalls_{0}, presentHookSkipped_{0};
    long long lastHookQpc_ = 0;
    uint64_t published_ = 0;
    std::atomic<uint64_t> presentCalls_{0};
    std::mutex injectMutex_;                                   // Inject .. Submitted: see Inject
    static constexpr uint8_t kListIdle = 0, kListInFlight = 1, kListSubmitting = 2, kListCancelled = 3;
    std::atomic<uint8_t> listState_{kListIdle};                // the list Inject gave: checked (in flight), claimed by the thread that submits it, cancelled by a bind, or none
    std::vector<size_t> inFlightMeshes_;                       // the meshes of its batch (flat indices): only the thread that holds the list touches it
    std::atomic<DWORD> injectThread_{0};                       // the thread that holds that list (it never waits for itself)
    std::atomic<unsigned> submitWaitMillis_{3};                // the longest a bind waits for it
    std::mutex presentMutex_;                                  // one thread inside the evaluation of a frame at a time (OnPresent, OnPresentHook)
    std::atomic<uint64_t> presentContended_{0};
    std::atomic<uint32_t> presentFailures_{0};                // presents that found it busy
    std::atomic<uint64_t> injectNanos_{0}, injectCalls_{0};
    uint32_t weightReports_ = 0;
    bool cloth_ = false;
    const char* clothWhy_ = nullptr;
    ULONGLONG clothSaid_ = 0;
    double clothSolveMillis_ = 0;
    long long lastQpc_ = 0;
    double stepMin_ = 1e9, stepMax_ = 0, stepSum_ = 0;
    size_t stepCount_ = 0;
    size_t clothFrames_ = 0;
    double frameMicros_ = 0;
    size_t frames_ = 0;
    std::atomic<size_t> written_{0};
    std::atomic<uint64_t> copiedBytes_{0};
};
}  // namespace u2r_morph_rt
