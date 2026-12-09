#pragma once
/*
 * u2r_particle_runtime.hpp
 * ========================
 * Script-thread side of the avatar's particle effects: loads `u2r_particles.json` of the bundle the animator drives
 * (parsed on its own thread), asks the game where the carrying ped bones and the camera are, steps the simulation
 * and publishes world-space sprites for `u2r_particle_overlay.hpp` to draw at Present.
 */

#include <windows.h>

#include <atomic>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include "../vtoon_config.hpp"
#include "../vtoon_native_call.hpp"
#include "u2r_animator_runtime.hpp"
#include "u2r_particle_sim.hpp"

namespace gtav_vtoon {

struct U2RParticleFrame {
    std::shared_ptr<const std::vector<U2REmitterDef>> defs;
    std::string bundleDir;
    std::vector<U2RSprite> sprites;
    U2RCameraView view;
    uint64_t stampMs = 0ull;
};

class U2RParticleRuntime {
public:
    static U2RParticleRuntime& Instance() {
        static U2RParticleRuntime inst;
        return inst;
    }

    void Tick(VToonNativeInvoker& natives, float deltaSec) {
        std::string bundleDir;
        VToonAnimatorRuntime::Instance().CopyToggles(bundleDir, toggles_);
        if (bundleDir != bundleDir_) {
            bundleDir_ = bundleDir;
            defs_.reset();
            sim_.Reset(nullptr);
            job_.reset();
            if (!bundleDir_.empty()) StartLoading();
        }
        if (job_ && job_->ready.load(std::memory_order_acquire)) {
            if (!job_->defs->empty()) {
                defs_ = job_->defs;
                sim_.Reset(defs_);
                LogVToonMessage("[Particles] " + std::to_string(defs_->size()) + " avatar emitter(s) loaded");
            }
            job_.reset();
        }
        if (!defs_) {
            Publish(U2RParticleFrame{});
            return;
        }

        const int pedHandle = natives.CallInt(kNativePlayerPedId);
        frames_.clear();
        for (const U2REmitterDef& def : *defs_) {
            if (frames_.count(def.boneTag) != 0u || !U2RParticleSim::IsActive(def, toggles_)) continue;
            frames_[def.boneTag] = BoneFrame(natives, pedHandle, def.boneTag);
        }
        // a paused or hitching game must not release seconds of emission at once
        sim_.Step(deltaSec > 0.0f && deltaSec < 0.05f ? deltaSec : 1.0f / 60.0f, toggles_, frames_);

        U2RParticleFrame frame;
        sim_.Collect(frames_, frame.sprites);
        if (!frame.sprites.empty()) {
            const VToonNativeVec3 eye = natives.CallVec3(kNativeFinalCamCoord);
            const VToonNativeVec3 angles = natives.CallVec3(kNativeFinalCamRot, 2);
            frame.view = U2RCameraView::From({eye.posX, eye.posY, eye.posZ}, {angles.posX, angles.posY, angles.posZ},
                                             natives.CallFloat(kNativeFinalCamFov));
            frame.defs = defs_;
            frame.bundleDir = bundleDir_;
            frame.stampMs = GetTickCount64();
            if (!loggedActive_) {
                loggedActive_ = true;
                const U2RSprite& first = frame.sprites.front();
                const U2RBoneFrame& bone = frames_[(*defs_)[static_cast<size_t>(first.emitter)].boneTag];
                LogVToonMessage("[Particles] first sprite " + std::to_string(U2RLength(U2RSub(first.head, bone.origin))) +
                                " m from its bone, " + std::to_string(U2RLength(U2RSub(first.head, frame.view.eye))) + " m from the camera");
            }
        }
        Publish(std::move(frame));
    }

    // Render thread: the latest sprites, empty once the script thread stops publishing (pause menu, loading)
    bool CopyFrame(U2RParticleFrame& outFrame) {
        std::lock_guard<std::mutex> lockGuard(frameMutex_);
        if (frame_.sprites.empty() || GetTickCount64() - frame_.stampMs > 250ull) return false;
        outFrame = frame_;
        return true;
    }

private:
    static constexpr uint64_t kNativePlayerPedId = 0xD80958FC74E988A6ull;
    static constexpr uint64_t kNativePedBoneCoords = 0x17C07FC640E86B4Eull;
    static constexpr uint64_t kNativeFinalCamCoord = 0xA200EB1EE790F448ull;
    static constexpr uint64_t kNativeFinalCamRot = 0x5B4E4C817FCC2DFBull;
    static constexpr uint64_t kNativeFinalCamFov = 0x80EC114669DAEFF4ull;

    struct Job {
        std::string filePath;
        std::shared_ptr<std::vector<U2REmitterDef>> defs = std::make_shared<std::vector<U2REmitterDef>>();
        std::atomic<bool> ready{false};
    };

    void StartLoading() {
        loggedActive_ = false;
        job_ = std::make_shared<Job>();
        job_->filePath = bundleDir_ + "u2r_particles.json";
        std::thread([job = job_]() {
            JsonValue root;
            if (ParseJsonFile(job->filePath, root)) *job->defs = U2RReadEmitters(root);
            job->ready.store(true, std::memory_order_release);
        }).detach();
    }

    static U2RVec3 BoneOffset(VToonNativeInvoker& natives, int pedHandle, int boneTag, float one, float two, float three) {
        const VToonNativeVec3 found = natives.CallVec3(kNativePedBoneCoords, pedHandle, boneTag, one, two, three);
        return {found.posX, found.posY, found.posZ};
    }

    static U2RBoneFrame BoneFrame(VToonNativeInvoker& natives, int pedHandle, int boneTag) {
        U2RBoneFrame bone;
        bone.origin = BoneOffset(natives, pedHandle, boneTag, 0.0f, 0.0f, 0.0f);
        bone.axisOne = U2RSub(BoneOffset(natives, pedHandle, boneTag, 1.0f, 0.0f, 0.0f), bone.origin);
        bone.axisTwo = U2RSub(BoneOffset(natives, pedHandle, boneTag, 0.0f, 1.0f, 0.0f), bone.origin);
        bone.axisUp = U2RSub(BoneOffset(natives, pedHandle, boneTag, 0.0f, 0.0f, 1.0f), bone.origin);
        return bone;
    }

    void Publish(U2RParticleFrame frame) {
        std::lock_guard<std::mutex> lockGuard(frameMutex_);
        frame_ = std::move(frame);
    }

    std::string bundleDir_;
    std::shared_ptr<Job> job_;
    std::shared_ptr<const std::vector<U2REmitterDef>> defs_;
    U2RParticleSim sim_;
    U2RParticleSim::Toggles toggles_;
    U2RParticleSim::Frames frames_;
    bool loggedActive_ = false;
    std::mutex frameMutex_;
    U2RParticleFrame frame_;
};

}  // namespace gtav_vtoon
