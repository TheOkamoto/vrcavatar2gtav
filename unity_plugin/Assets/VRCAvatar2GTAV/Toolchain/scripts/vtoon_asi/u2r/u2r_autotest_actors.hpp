#pragma once
/*
 * u2r_autotest_actors.hpp
 * ========================
 * Test-only helpers for the in-game autotest: a throwaway NPC spawned in front of the player
 * (`npc=<model>` on a shot) and a story cutscene (`cutscene=<name>`). Both stay idle unless a
 * shot asks for them. The NPC is deleted before every spawn, so a model is recreated each time.
 * `npc=a,b,c` spawns a row of peds side by side (`spacing=` metres apart) for lineup shots.
 */

#include <windows.h>

#include <cmath>
#include <cstdint>
#include <string>
#include <vector>

#include "../vtoon_native_call.hpp"

namespace gtav_vtoon {

class U2RAutotestActors {
public:
    enum class Step { kWaiting, kReady, kFailed };

    Step SpawnNpc(VToonNativeInvoker& natives, uint32_t modelHash, uint64_t nowMs) {
        if (requestMs_ == 0) {
            RemoveNpc(natives);
            requestMs_ = nowMs;
        }
        natives.Call(kRequestModel, modelHash);
        if (natives.CallInt(kHasModelLoaded, modelHash) == 0) {
            if (nowMs - requestMs_ <= kModelTimeoutMs) return Step::kWaiting;
            requestMs_ = 0;
            return Step::kFailed;
        }
        const int playerPed = natives.CallInt(kPlayerPedId);
        const VToonNativeVec3 fromPos = natives.CallVec3(kGetEntityCoords, playerPed, true);
        const float heading = natives.CallFloat(kGetEntityHeading, playerPed);
        const float headRad = heading * 0.0174533f;
        npcHandle_ = natives.CallInt(kCreatePed, kMissionPedType, modelHash, fromPos.posX - std::sin(headRad) * kSpawnMeters,
                                     fromPos.posY + std::cos(headRad) * kSpawnMeters, fromPos.posZ - 1.0f, heading + 180.0f,
                                     false, true);
        natives.Call(kModelNoLongerNeeded, modelHash);
        requestMs_ = 0;
        return npcHandle_ != 0 ? Step::kReady : Step::kFailed;
    }

    // A row of peds side by side in front of the player, all facing it; the camera's target is `focusIndex` (else the middle one)
    Step SpawnRow(VToonNativeInvoker& natives, const std::vector<uint32_t>& models, float spacing, int focusIndex,
                  uint64_t nowMs) {
        if (!rowBuilding_) {
            RemoveNpc(natives);
            rowBuilding_ = true;
        }
        while (rowHandles_.size() < models.size()) {
            const uint32_t modelHash = models[rowHandles_.size()];
            if (requestMs_ == 0) requestMs_ = nowMs;
            natives.Call(kRequestModel, modelHash);
            if (natives.CallInt(kHasModelLoaded, modelHash) == 0) {
                if (nowMs - requestMs_ <= kModelTimeoutMs) return Step::kWaiting;
                requestMs_ = 0;
                rowBuilding_ = false;
                return Step::kFailed;
            }
            const int playerPed = natives.CallInt(kPlayerPedId);
            const VToonNativeVec3 fromPos = natives.CallVec3(kGetEntityCoords, playerPed, true);
            const float heading = natives.CallFloat(kGetEntityHeading, playerPed);
            const float headRad = heading * 0.0174533f;
            const float offset = (static_cast<float>(rowHandles_.size()) - 0.5f * static_cast<float>(models.size() - 1)) * spacing;
            const int handle = natives.CallInt(kCreatePed, kMissionPedType, modelHash,
                                               fromPos.posX - std::sin(headRad) * kSpawnMeters + std::cos(headRad) * offset,
                                               fromPos.posY + std::cos(headRad) * kSpawnMeters + std::sin(headRad) * offset,
                                               fromPos.posZ - 1.0f, heading + 180.0f, false, true);
            natives.Call(kModelNoLongerNeeded, modelHash);
            requestMs_ = 0;
            if (handle == 0) {
                rowBuilding_ = false;
                return Step::kFailed;
            }
            natives.Call(kSetInvincible, handle, true);
            natives.Call(kFreezePosition, handle, true);
            rowHandles_.push_back(handle);
        }
        const bool focusInRow = focusIndex >= 0 && focusIndex < static_cast<int>(rowHandles_.size());
        npcHandle_ = rowHandles_[focusInRow ? static_cast<size_t>(focusIndex) : rowHandles_.size() / 2];
        rowBuilding_ = false;
        return Step::kReady;
    }

    void RemoveNpc(VToonNativeInvoker& natives) {
        for (int handle : rowHandles_) {
            if (handle != 0 && natives.CallInt(kEntityExists, handle) != 0) natives.Call(kDeletePed, &handle);
        }
        rowHandles_.clear();
        rowBuilding_ = false;
        if (npcHandle_ != 0 && natives.CallInt(kEntityExists, npcHandle_) != 0) natives.Call(kDeletePed, &npcHandle_);
        npcHandle_ = 0;
    }

    int NpcHandle() const { return npcHandle_; }

    Step PlayCutscene(VToonNativeInvoker& natives, const std::string& sceneName, uint64_t nowMs) {
        if (sceneName == playingScene_) return Step::kReady;
        if (requestMs_ == 0) {
            StopCutscene(natives);
            natives.Call(kRequestCutscene, sceneName.c_str(), 8);
            requestMs_ = nowMs;
        }
        if (natives.CallInt(kHasCutsceneLoaded) == 0) {
            if (nowMs - requestMs_ <= kSceneTimeoutMs) return Step::kWaiting;
            natives.Call(kRemoveCutscene);
            requestMs_ = 0;
            return Step::kFailed;
        }
        natives.Call(kStartCutscene, 0);
        playingScene_ = sceneName;
        requestMs_ = 0;
        return Step::kReady;
    }

    void StopCutscene(VToonNativeInvoker& natives) {
        if (playingScene_.empty()) return;
        natives.Call(kStopCutsceneNow);
        natives.Call(kRemoveCutscene);
        playingScene_.clear();
    }

    bool CutsceneRunning(VToonNativeInvoker& natives) const { return natives.CallInt(kIsCutscenePlaying) != 0; }

private:
    static constexpr uint64_t kPlayerPedId = 0xD80958FC74E988A6ull;
    static constexpr uint64_t kRequestModel = 0x963D27A58DF860ACull;
    static constexpr uint64_t kHasModelLoaded = 0x98A4EB5D89A0C952ull;
    static constexpr uint64_t kModelNoLongerNeeded = 0xE532F5D78798DAABull;
    static constexpr uint64_t kGetEntityCoords = 0x3FEF770D40960D5Aull;
    static constexpr uint64_t kGetEntityHeading = 0xE83D4F9BA2A38914ull;
    static constexpr uint64_t kEntityExists = 0x7239B21A38F536BAull;
    static constexpr uint64_t kCreatePed = 0xD49F9B0955C367DEull;
    static constexpr uint64_t kDeletePed = 0x9614299DCB53E54Bull;
    static constexpr uint64_t kRequestCutscene = 0x7A86743F475D9E09ull;
    static constexpr uint64_t kHasCutsceneLoaded = 0xC59F528E9AB9F339ull;
    static constexpr uint64_t kStartCutscene = 0x186D5CB5E7B0FF7Bull;
    static constexpr uint64_t kIsCutscenePlaying = 0xD3C2E180A40F031Eull;
    static constexpr uint64_t kStopCutsceneNow = 0xD220BDD222AC4A1Eull;
    static constexpr uint64_t kRemoveCutscene = 0x440AF51A3462B86Full;
    static constexpr uint64_t kFreezePosition = 0x428CA6DBD1094446ull;
    static constexpr uint64_t kSetInvincible = 0x3882114BDE571AD4ull;
    static constexpr int kMissionPedType = 26;
    static constexpr float kSpawnMeters = 4.0f;
    static constexpr uint64_t kModelTimeoutMs = 20000;
    static constexpr uint64_t kSceneTimeoutMs = 45000;

    std::string playingScene_;
    uint64_t requestMs_ = 0;
    int npcHandle_ = 0;
    std::vector<int> rowHandles_;
    bool rowBuilding_ = false;
};

}  // namespace gtav_vtoon
