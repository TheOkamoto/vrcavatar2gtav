#pragma once
/*
 * u2r_animator_runtime.hpp
 * ==========================
 * VRChat Animator Playable-Layer runtime evaluator for GTA V (`GTAVVToon.asi`).
 * Loads per-ped Phase 2 runtime bundles (`animator_profiles/<ped>/animator_manifest.json`,
 * `animator_clips.bin`, `animator_links.json`, `animator_icons.png`), evaluates
 * parameters, state machines, transitions, BlendTrees, VRChat StateMachineBehaviours,
 * Base-layer GTA auto-yield, and VANI v1 curves each frame.
 */

#include <windows.h>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <mutex>
#include <string>
#include <unordered_map>
#include <vector>

#include "u2r_animator_audio.hpp"
#include "u2r_animator_json.hpp"
#include "u2r_animator_persist.hpp"
#include "u2r_animator_types.hpp"
#include "u2r_manifest_loader.hpp"
#include "u2r_manifest_parse.hpp"
#include "u2r_morph_runtime.hpp"
#include "../vtoon_native_call.hpp"

namespace gtav_vtoon {

class VToonAnimatorRuntime {
    friend struct U2RStartupPose;  // CPU-only evaluation during Gen9 conversion
public:
    static VToonAnimatorRuntime& Instance() {
        static VToonAnimatorRuntime runtimeInst;
        return runtimeInst;
    }

    // `loadLegacyMorphs`: the Legacy loads its D3D11 morph runtime here; the Enhanced plugin has its own (M2) and passes false, or every u2r_morph.bin would be read twice.
    void Initialize(HMODULE ownModule, bool loadLegacyMorphs = true) {
        if (!ownModule) return;
        char modPath[MAX_PATH] = {};
        if (!GetModuleFileNameA(ownModule, modPath, MAX_PATH)) return;
        std::string fullStr(modPath);
        const size_t slashPos = fullStr.find_last_of("\\/");
        gameRootDir_ = (slashPos != std::string::npos) ? fullStr.substr(0, slashPos + 1) : "";
        ScanAvailableProfiles();
        if (loadLegacyMorphs) U2RMorphRuntime::Instance().StartLoading(gameRootDir_);
    }

    void ScanAvailableProfiles() {
        std::lock_guard<std::mutex> lockGuard(runtimeMutex_);
        profileDirByHash_.clear();
        profileNameByHash_.clear();
        if (gameRootDir_.empty()) return;
        const std::string profilesRoot = gameRootDir_ + "animator_profiles\\";
        WIN32_FIND_DATAA findData{};
        HANDLE findHandle = FindFirstFileA((profilesRoot + "*").c_str(), &findData);
        if (findHandle == INVALID_HANDLE_VALUE) return;
        do {
            if ((findData.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) == 0) continue;
            const std::string dirName(findData.cFileName);
            if (dirName == "." || dirName == "..") continue;
            const std::string subDir = profilesRoot + dirName + "\\";
            const std::string manPath = subDir + "animator_manifest.json";
            if (GetFileAttributesA(manPath.c_str()) != INVALID_FILE_ATTRIBUTES) {
                const uint32_t pedHash = ComputeJoaat(dirName);
                profileDirByHash_[pedHash] = subDir;
                profileNameByHash_[pedHash] = dirName;
            }
        } while (FindNextFileA(findHandle, &findData));
        FindClose(findHandle);
    }

    void ReloadActiveProfile() {
        ScanAvailableProfiles();
        uint32_t curHash = 0u;
        {
            // F10 runs on the present thread: take the same lock the script-thread Tick uses, and forget a
            // previous failure so a bundle deployed (or fixed) after the first attempt is retried
            std::lock_guard<std::mutex> lockGuard(runtimeMutex_);
            curHash = activeModelHash_;
            activeModelHash_ = 0u;
            lastFailedHash_ = 0u;
        }
        if (curHash != 0u) EnsureLoadedForModel(curHash);
    }

    bool EnsureLoadedForModel(uint32_t modelHash) {
        std::lock_guard<std::mutex> lockGuard(runtimeMutex_);
        if (modelHash == activeModelHash_ && loaded_) return true;
        if (modelHash == lastFailedHash_) return false;
        auto foundDir = profileDirByHash_.find(modelHash);
        if (foundDir == profileDirByHash_.end()) {
            UnloadLocked();
            activeModelHash_ = modelHash;
            lastFailedHash_ = modelHash;
            return false;
        }
        bool unreadable = false;
        const std::shared_ptr<const JsonValue> manifest = manifestLoader_.Request(foundDir->second, unreadable);
        if (!manifest && !unreadable) {  // still being read on its own thread: nothing drives the new ped yet
            if (loaded_) UnloadLocked();
            return false;
        }
        if (manifest && LoadBundleLocked(foundDir->second, profileNameByHash_[modelHash], modelHash, *manifest)) {
            lastFailedHash_ = 0u;
            return true;
        }
        lastFailedHash_ = modelHash;
        return false;
    }

    void SetBaseLayerEnabled(bool enableFlag) {
        std::lock_guard<std::mutex> lockGuard(runtimeMutex_);
        if (baseLayerUserEnabled_ != enableFlag) {
            baseLayerUserEnabled_ = enableFlag;
            MarkPersistDirtyLocked(true);
        }
    }

    void SetPersistenceEnabled(bool enableFlag) {
        std::lock_guard<std::mutex> lockGuard(runtimeMutex_);
        persistEnabled_ = enableFlag;
    }

    void FlushPersistenceNow() {
        std::unique_lock<std::mutex> lockGuard(runtimeMutex_, std::try_to_lock);
        if (!lockGuard.owns_lock()) return;
        if (loaded_ && persistDirty_) FlushPersistIfDueLocked(~0ull);
    }

    bool IsLoaded() const { std::lock_guard<std::mutex> lockGuard(runtimeMutex_); return loaded_; }
    std::string GetAvatarName() const { std::lock_guard<std::mutex> lockGuard(runtimeMutex_); return avatarName_; }
    std::string GetActivePedName() const { std::lock_guard<std::mutex> lockGuard(runtimeMutex_); return activePedName_; }
    std::string GetIconAtlasPath() const { std::lock_guard<std::mutex> lockGuard(runtimeMutex_); return iconAtlasPath_; }
    // For the morph runtime on the render thread: which ped the animator drives and what it wrote this tick
    void CopyShapeValues(std::string& outPed, U2RShapeValues& outValues) const {
        std::lock_guard<std::mutex> lockGuard(runtimeMutex_);
        outPed = loaded_ ? activePedName_ : std::string();
        outValues = evaluatedBlendshapes_;
    }
    // For the particle runtime: the bundle in use and which objects the animator switched this tick
    void CopyToggles(std::string& outBundle, std::unordered_map<std::string, bool>& outToggles) const {
        std::lock_guard<std::mutex> lockGuard(runtimeMutex_);
        outBundle = loaded_ ? activeBundleDir_ : std::string();
        outToggles = evaluatedToggles_;
    }
    std::string GetPosePackPath() const { std::lock_guard<std::mutex> lockGuard(runtimeMutex_); return posePackPath_; }
    std::string GetRootMenuId() const { std::lock_guard<std::mutex> lockGuard(runtimeMutex_); return rootMenuId_; }
    bool GetActiveActionPose(std::string& outId, std::string& outName, float& outSec, float& outWgt, float& outTransDur) const {
        std::lock_guard<std::mutex> lockGuard(runtimeMutex_);
        if (activeActionClipId_.empty() || activeActionWeight_ <= 1e-4f) return false;
        outId = activeActionClipId_; outName = activeActionClipName_; outSec = activeActionTimeSec_;
        outWgt = activeActionWeight_; outTransDur = activeActionTransDur_;
        return true;
    }
    float GetActionFadeOutDuration() const {
        std::lock_guard<std::mutex> lockGuard(runtimeMutex_);
        auto rampIter = slotRamps_.find("action");
        if (rampIter != slotRamps_.end() && rampIter->second.durSec > 1e-4f) return rampIter->second.durSec;
        return lastActionTransDur_;
    }

    bool CopyMenuPage(const std::string& pageId, AnimMenuPage& outPage) const {
        std::lock_guard<std::mutex> lockGuard(runtimeMutex_);
        auto foundIter = menuPages_.find(pageId);
        if (foundIter == menuPages_.end()) return false;
        outPage = foundIter->second;
        return true;
    }

    float GetParamFloat(const std::string& paramName, float fallbackVal = 0.0f) const {
        std::lock_guard<std::mutex> lockGuard(runtimeMutex_);
        auto foundIter = params_.find(paramName);
        return (foundIter != params_.end()) ? foundIter->second.curVal : fallbackVal;
    }

    void SetParameter(const std::string& paramName, float newVal) {
        if (paramName.empty()) return;
        std::lock_guard<std::mutex> lockGuard(runtimeMutex_);
        auto foundIter = params_.find(paramName);
        if (foundIter == params_.end()) {
            AnimParamState freshParam;
            freshParam.curVal = newVal;
            freshParam.defaultVal = newVal;
            params_[paramName] = freshParam;
        } else {
            if (foundIter->second.paramType == "bool") foundIter->second.curVal = (newVal >= 0.5f) ? 1.0f : 0.0f;
            else if (foundIter->second.paramType == "int") foundIter->second.curVal = std::round(newVal);
            else foundIter->second.curVal = newVal;
        }
        MarkPersistDirtyLocked();
    }

    bool ToggleParameter(const std::string& paramName, float onValue) {
        if (paramName.empty()) return false;
        std::lock_guard<std::mutex> lockGuard(runtimeMutex_);
        AnimParamState& paramRef = params_[paramName];
        float targetVal = (std::fabs(onValue) > 1e-4f) ? onValue : 1.0f;
        if (paramRef.paramType == "bool") targetVal = 1.0f;
        else if (paramRef.paramType == "int") targetVal = std::round(targetVal);
        const bool isCurrentlyOn = std::fabs(paramRef.curVal - targetVal) < 0.05f;
        paramRef.curVal = isCurrentlyOn ? 0.0f : targetVal;
        MarkPersistDirtyLocked(true);
        return !isCurrentlyOn;
    }

    void PulseButtonParameter(const std::string& paramName, float activeValue, uint64_t durationMs = 250ull) {
        if (paramName.empty()) return;
        std::lock_guard<std::mutex> lockGuard(runtimeMutex_);
        AnimParamState& paramRef = params_[paramName];
        const float prevVal = paramRef.curVal;
        paramRef.curVal = activeValue;
        AnimButtonPulse pulseRec;
        pulseRec.paramName = paramName;
        pulseRec.prevVal = prevVal;
        pulseRec.releaseAtMs = GetTickCount64() + durationMs;
        buttonPulses_.push_back(std::move(pulseRec));
    }

    // Advances the animator one GTA V script frame, feeding live GTA state & evaluating active layers
    void Tick(VToonNativeInvoker& natives, float deltaSec) {
        if (!natives.IsBound()) return;
        const int pedHandle = natives.CallInt(kNativePlayerPedId);
        if (pedHandle == 0 || natives.CallInt(kNativeEntityExists, pedHandle) == 0) return;
        const uint32_t modelHash = static_cast<uint32_t>(natives.CallInt(kNativeGetEntityModel, pedHandle));
        if (modelHash != 0u) EnsureLoadedForModel(modelHash);

        std::lock_guard<std::mutex> lockGuard(runtimeMutex_);
        if (!loaded_) return;

        const uint64_t nowMs = GetTickCount64();
        for (size_t idx = buttonPulses_.size(); idx > 0u; --idx) {
            const AnimButtonPulse& pulseRef = buttonPulses_[idx - 1u];
            if (nowMs >= pulseRef.releaseAtMs) {
                auto paramIter = params_.find(pulseRef.paramName);
                if (paramIter != params_.end()) paramIter->second.curVal = pulseRef.prevVal;
                buttonPulses_.erase(buttonPulses_.begin() + static_cast<ptrdiff_t>(idx - 1u));
            }
        }

        FeedGtaBuiltinsLocked(natives, pedHandle);
        const float clampedDt = (deltaSec > 0.0f && deltaSec < 0.25f) ? deltaSec : (1.0f / 60.0f);
        EvaluateAllLayersLocked(clampedDt);
        FlushPersistIfDueLocked(nowMs);
    }

    std::string DescribeStateSummary() const {
        std::lock_guard<std::mutex> lockGuard(runtimeMutex_);
        if (!loaded_) return "animator=unloaded";
        std::string outText = "animator=" + avatarName_ + " ped=" + activePedName_ +
            " base_yield=" + std::string(baseAutoYielded_ ? "1" : "0") +
            " layers=" + std::to_string(layers_.size()) +
            " toggles=" + std::to_string(evaluatedToggles_.size()) +
            " shapes=" + std::to_string(evaluatedBlendshapes_.size());
        int shownParams = 0;
        for (const auto& paramPair : params_) {
            if (std::fabs(paramPair.second.curVal - paramPair.second.defaultVal) > 1e-3f) {
                char numBuf[32] = {};
                std::snprintf(numBuf, sizeof(numBuf), "%.2f", paramPair.second.curVal);
                outText += " " + paramPair.first + "=" + numBuf;
                if (++shownParams >= 12) break;
            }
        }
        return outText;
    }

    bool IsBaseAutoYielded() const {
        std::lock_guard<std::mutex> lockGuard(runtimeMutex_);
        return baseAutoYielded_;
    }

private:
    static constexpr uint64_t kNativePlayerId = 0x4F8644AF03D0E0D6ull;
    static constexpr uint64_t kNativePlayerPedId = 0xD80958FC74E988A6ull;
    static constexpr uint64_t kNativeEntityExists = 0x7239B21A38F536BAull;
    static constexpr uint64_t kNativeGetEntityModel = 0x9F47B058362C84B5ull;
    static constexpr uint64_t kNativeGetEntitySpeed = 0xD5037BA82E12416Full;
    static constexpr uint64_t kNativeGetEntitySpeedVector = 0x9A8D700A51CB7B0Dull;
    static constexpr uint64_t kNativeIsPedInVehicle = 0x997ABD671D25CA0Bull;
    static constexpr uint64_t kNativeIsPedRagdoll = 0x47E4E977581C5B55ull;
    static constexpr uint64_t kNativeIsPlayerAiming = 0x2E397FD2ECD37C87ull;
    static constexpr uint64_t kNativeIsPedInCombat = 0x4859F1FC66A6278Eull;
    static constexpr uint64_t kNativeIsPedSwimming = 0x9DE327631295B4C2ull;
    static constexpr uint64_t kNativeIsPedClimbing = 0x53E8CB4F48BFE623ull;
    static constexpr uint64_t kNativeIsPedFalling = 0xFB92A102F1C4DFA3ull;

    static uint32_t ComputeJoaat(const std::string& rawName) {
        uint32_t hashVal = 0u;
        for (char rawChr : rawName) {
            const unsigned char lowChr = static_cast<unsigned char>((rawChr >= 'A' && rawChr <= 'Z') ? (rawChr + 32) : rawChr);
            hashVal += lowChr;
            hashVal += (hashVal << 10);
            hashVal ^= (hashVal >> 6);
        }
        hashVal += (hashVal << 3);
        hashVal ^= (hashVal >> 11);
        hashVal += (hashVal << 15);
        return hashVal;
    }

    void UnloadLocked() {
        if (loaded_ && persistDirty_) FlushPersistIfDueLocked(~0ull);  // do not lose a change made just before a ped swap
        loaded_ = false;
        persistDirty_ = false;
        avatarName_.clear();
        activePedName_.clear();
        activeBundleDir_.clear();
        iconAtlasPath_.clear();
        posePackPath_.clear();
        activeActionClipId_.clear();
        activeActionClipName_.clear();
        activeActionWeight_ = 0.0f;
        lastActionTransDur_ = 0.0f;
        rootMenuId_.clear();
        params_.clear();
        menuPages_.clear();
        clipsMeta_.clear();
        layers_.clear();
        slotWeights_.clear();
        slotRamps_.clear();
        evaluatedToggles_.clear();
        evaluatedBlendshapes_.clear();
        heldShapes_.clear();
        evaluatedMatProps_.clear();
        evaluatedOtherFloats_.clear();
        audio_.Clear();
        buttonPulses_.clear();
        clipPack_.Close();
    }

    bool LoadBundleLocked(const std::string& bundleDir, const std::string& pedName, uint32_t modelHash,
                          const JsonValue& manifestRoot, bool loadAudio = true) {
        UnloadLocked();

        activeModelHash_ = modelHash;
        activeBundleDir_ = bundleDir;
        activePedName_ = pedName;
        avatarName_ = manifestRoot.Str("avatar_name", pedName);

        const std::string clipsBinPath = bundleDir + "animator_clips.bin";
        clipPack_.Open(clipsBinPath);
        if (loadAudio) audio_.Load(manifestRoot, bundleDir);

        const std::string iconsPng = bundleDir + "animator_icons.png";
        if (GetFileAttributesA(iconsPng.c_str()) != INVALID_FILE_ATTRIBUTES) iconAtlasPath_ = iconsPng;
        const std::string posesBin = bundleDir + "animator_poses.bin";
        if (GetFileAttributesA(posesBin.c_str()) != INVALID_FILE_ATTRIBUTES) posePackPath_ = posesBin;

        // 1. Parameters
        // The Python exporter writes a list of {name, type, default_value, saved, ...}; an object keyed by
        // parameter name ({type, default}) is still accepted
        const JsonValue* paramsJson = manifestRoot.Find("parameters");
        auto addParameter = [&](const std::string& paramName, const JsonValue& paramJson) {
            if (paramName.empty()) return;
            AnimParamState paramObj;
            paramObj.paramType = paramJson.Str("type", "float");
            paramObj.defaultVal = paramJson.Flt("default_value", paramJson.Flt("default", 0.0f));
            paramObj.curVal = paramObj.defaultVal;
            paramObj.savedFlag = paramJson.Bool("saved", false);
            params_[paramName] = std::move(paramObj);
        };
        if (paramsJson && paramsJson->kind == JsonKind::ArrayVal) {
            for (const JsonValue& paramItem : paramsJson->arrVal) addParameter(paramItem.Str("name"), paramItem);
        } else if (paramsJson && paramsJson->kind == JsonKind::ObjectVal) {
            for (const auto& paramPair : paramsJson->objVal) addParameter(paramPair.first, paramPair.second);
        }

        // 2. Clips metadata
        const JsonValue* clipsJson = manifestRoot.Find("clips");
        if (clipsJson && clipsJson->kind == JsonKind::ObjectVal) {
            for (const auto& clipPair : clipsJson->objVal) {
                AnimClipMeta clipMeta;
                clipMeta.clipName = clipPair.second.Str("name", clipPair.first);
                clipMeta.clipLength = clipPair.second.Flt("length", 0.0f);
                clipMeta.loopTime = clipPair.second.Bool("loop_time", false);
                clipMeta.hasMuscles = clipPair.second.Bool("has_body_muscles", clipPair.second.Bool("has_humanoid_muscles", false));
                clipMeta.packOffset = clipPair.second.U64("pack_offset");
                clipMeta.packSize = static_cast<uint32_t>(clipPair.second.U64("pack_size", 0xFFFFFFFFull));
                clipsMeta_[clipPair.first] = std::move(clipMeta);
            }
        }

        // 3. Paginated Menus (<= 8 sectors per page)
        const JsonValue* menusJson = manifestRoot.Find("menus");
        if (menusJson && menusJson->kind == JsonKind::ObjectVal) {
            rootMenuId_ = menusJson->Str("root_menu_id", "menu_root");
            const JsonValue* nodesJson = menusJson->Find("nodes");
            if (nodesJson && nodesJson->kind == JsonKind::ObjectVal) {
                for (const auto& nodePair : nodesJson->objVal) {
                    AnimMenuPage pageObj;
                    pageObj.pageId = nodePair.first;
                    pageObj.pageTitle = nodePair.second.Str("title", nodePair.first);
                    const JsonValue* ctrlsJson = nodePair.second.Find("controls");
                    if (ctrlsJson && ctrlsJson->kind == JsonKind::ArrayVal) {
                        for (const JsonValue& ctrlItem : ctrlsJson->arrVal) {
                            AnimMenuControl ctrlObj;
                            ctrlObj.ctrlName = ctrlItem.Str("name");
                            ctrlObj.ctrlType = ctrlItem.Str("type", "button");
                            ctrlObj.typeId = ctrlItem.Int("type_id", 101);
                            ctrlObj.paramName = ctrlItem.Str("parameter");
                            ctrlObj.paramValue = ctrlItem.Flt("value", 1.0f);
                            ctrlObj.subMenuId = ctrlItem.Str("sub_menu_id");
                            ctrlObj.isMorePage = ctrlItem.Bool("is_pagination_more", false);
                            const JsonValue* subPrm = ctrlItem.Find("sub_parameters");
                            if (subPrm && subPrm->kind == JsonKind::ArrayVal) {
                                for (const JsonValue& subItem : subPrm->arrVal) {
                                    if (subItem.kind == JsonKind::StringVal) ctrlObj.subParams.push_back(subItem.strVal);
                                }
                            }
                            const JsonValue* uvArr = ctrlItem.Find("icon_atlas_uv");
                            if (uvArr && uvArr->kind == JsonKind::ArrayVal && uvArr->arrVal.size() >= 4u) {
                                for (size_t uvIdx = 0u; uvIdx < 4u; ++uvIdx) {
                                    ctrlObj.iconUv[uvIdx] = static_cast<float>(uvArr->arrVal[uvIdx].numVal);
                                }
                                ctrlObj.hasIconUv = true;
                            }
                            const JsonValue* lblArr = ctrlItem.Find("labels");
                            if (lblArr && lblArr->kind == JsonKind::ArrayVal) {
                                for (const JsonValue& lblItem : lblArr->arrVal) {
                                    AnimMenuLabel lblObj;
                                    lblObj.labelName = lblItem.Str("name");
                                    const JsonValue* lblUv = lblItem.Find("icon_atlas_uv");
                                    if (lblUv && lblUv->kind == JsonKind::ArrayVal && lblUv->arrVal.size() >= 4u) {
                                        for (size_t uvIdx = 0u; uvIdx < 4u; ++uvIdx) {
                                            lblObj.iconUv[uvIdx] = static_cast<float>(lblUv->arrVal[uvIdx].numVal);
                                        }
                                        lblObj.hasIconUv = true;
                                    }
                                    ctrlObj.labels.push_back(std::move(lblObj));
                                }
                            }
                            pageObj.controls.push_back(std::move(ctrlObj));
                        }
                    }
                    menuPages_[pageObj.pageId] = std::move(pageObj);
                }
            }
        }

        // 4. Playable Layers (in VRChat composition order: base -> additive -> gesture -> action -> fx)
        const JsonValue* playableJson = manifestRoot.Find("playable_layers");
        if (playableJson && playableJson->kind == JsonKind::ObjectVal) {
            const char* kSlotOrder[5] = {"base", "additive", "gesture", "action", "fx"};
            for (const char* slotKey : kSlotOrder) {
                const JsonValue* slotObj = playableJson->Find(slotKey);
                if (!slotObj || slotObj->kind != JsonKind::ObjectVal) continue;
                const bool slotEnabled = slotObj->Bool("enabled_by_default", std::string(slotKey) != "base");
                const float slotDefWgt = slotObj->Flt("default_weight", std::string(slotKey) == "action" ? 0.0f : 1.0f);
                slotWeights_[slotKey] = slotEnabled ? slotDefWgt : 0.0f;
                const JsonValue* layersArr = slotObj->Find("layers");
                if (!layersArr || layersArr->kind != JsonKind::ArrayVal) continue;
                for (const JsonValue& layerItem : layersArr->arrVal) {
                    AnimLayerNode layerObj;
                    layerObj.slotName = slotKey;
                    layerObj.layerIndex = layerItem.Int("index", 0);
                    layerObj.layerName = layerItem.Str("name");
                    layerObj.defaultWeight = layerItem.Flt("default_weight", 1.0f);
                    layerObj.runtimeWeight = layerObj.defaultWeight;
                    layerObj.isAdditive = (layerItem.Str("blending_mode") == "additive");
                    layerObj.defaultStateId = layerItem.Str("default_state_id");

                    const JsonValue* entryArr = layerItem.Find("entry_transitions");
                    if (entryArr && entryArr->kind == JsonKind::ArrayVal) {
                        for (const JsonValue& trItem : entryArr->arrVal) layerObj.entryTransitions.push_back(ParseTransition(trItem));
                    }
                    const JsonValue* anyArr = layerItem.Find("any_state_transitions");
                    if (anyArr && anyArr->kind == JsonKind::ArrayVal) {
                        for (const JsonValue& trItem : anyArr->arrVal) layerObj.anyTransitions.push_back(ParseTransition(trItem));
                    }
                    const JsonValue* subMachObj = layerItem.Find("sub_machines");
                    if (subMachObj && subMachObj->kind == JsonKind::ObjectVal) {
                        for (const auto& machPair : subMachObj->objVal) {
                            layerObj.machineDefaultState[machPair.first] = machPair.second.Str("default_state_id");
                            const JsonValue* machEntry = machPair.second.Find("entry_transitions");
                            if (!machEntry || machEntry->kind != JsonKind::ArrayVal) continue;
                            for (const JsonValue& trItem : machEntry->arrVal) layerObj.machineEntry[machPair.first].push_back(ParseTransition(trItem));
                        }
                    }
                    const JsonValue* statesArr = layerItem.Find("states");
                    if (statesArr && statesArr->kind == JsonKind::ArrayVal) {
                        for (const JsonValue& stItem : statesArr->arrVal) {
                            AnimStateNode stObj;
                            stObj.stateId = stItem.Str("id");
                            stObj.stateName = stItem.Str("name");
                            stObj.effectiveWriteDefaults = stItem.Bool("effective_write_defaults", true);
                            stObj.stateSpeed = stItem.Flt("speed", 1.0f);
                            stObj.speedParam = stItem.Str("speed_parameter");
                            stObj.speedParamActive = stItem.Bool("speed_parameter_active", false);
                            stObj.timeParam = stItem.Str("time_parameter");
                            stObj.timeParamActive = stItem.Bool("time_parameter_active", false);
                            const JsonValue* motJson = stItem.Find("motion");
                            if (motJson && motJson->kind == JsonKind::ObjectVal) {
                                stObj.hasMotion = ParseMotionTree(*motJson, stObj.motionNode);
                            }
                            const JsonValue* trArr = stItem.Find("transitions");
                            if (trArr && trArr->kind == JsonKind::ArrayVal) {
                                for (const JsonValue& trItem : trArr->arrVal) stObj.transitions.push_back(ParseTransition(trItem));
                            }
                            ParseBehaviours(stItem.Find("behaviours"), stObj.behaviours);
                            layerObj.stateIndexById[stObj.stateId] = layerObj.states.size();
                            layerObj.states.push_back(std::move(stObj));
                        }
                    }
                    // Enter default state
                    auto defIter = layerObj.stateIndexById.find(layerObj.defaultStateId);
                    if (defIter != layerObj.stateIndexById.end()) {
                        layerObj.curStateIdx = static_cast<int>(defIter->second);
                    } else if (!layerObj.states.empty()) {
                        layerObj.curStateIdx = 0;
                    }
                    layers_.push_back(std::move(layerObj));
                }
            }
        }

        // Restore persisted user Expression Menu / BlendShape / animation parameters BEFORE resolving Entry states
        std::unordered_map<std::string, float> restoredParams;
        if (persistEnabled_ && LoadAnimatorPersistFile(bundleDir, avatarName_, baseLayerUserEnabled_, restoredParams)) {
            for (const auto& savedPair : restoredParams) {
                auto foundIter = params_.find(savedPair.first);
                if (foundIter != params_.end() && foundIter->second.savedFlag) foundIter->second.curVal = savedPair.second;
            }
        }
        persistDirty_ = false;

        // Resolve Entry transitions (with restored saved parameters) & run initial state-enter behaviours
        for (AnimLayerNode& layerRef : layers_) {
            if (!layerRef.states.empty()) {
                const int entryIdx = ResolveEntryLocked(layerRef, std::string(), 0);
                if (entryIdx >= 0 && static_cast<size_t>(entryIdx) < layerRef.states.size()) {
                    layerRef.curStateIdx = entryIdx;
                }
            }
            if (layerRef.curStateIdx >= 0 && static_cast<size_t>(layerRef.curStateIdx) < layerRef.states.size()) {
                RunStateBehavioursLocked(layerRef.states[layerRef.curStateIdx], false);
            }
        }
        loaded_ = true;
        return true;
    }

    void MarkPersistDirtyLocked(bool flushImmediately = false) {
        if (!persistEnabled_ || !loaded_) return;
        persistDirty_ = true;
        persistDirtyAtMs_ = GetTickCount64();
        if (flushImmediately) FlushPersistIfDueLocked(~0ull);
    }

    void FlushPersistIfDueLocked(uint64_t nowMs) {
        if (!persistEnabled_ || !persistDirty_ || activeBundleDir_.empty()) return;
        if (nowMs < persistDirtyAtMs_ + 500ull) return;
        persistDirty_ = false;
        std::unordered_map<std::string, float> nonDefParams;
        for (const auto& paramPair : params_) {
            // Only "Saved" parameters persist, like in VRChat: an emote or button value must not replay at launch
            if (paramPair.second.savedFlag && std::fabs(paramPair.second.curVal - paramPair.second.defaultVal) > 1e-3f) {
                nonDefParams[paramPair.first] = paramPair.second.curVal;
            }
        }
        std::unordered_map<std::string, float> shapeSums;
        for (const auto& shapePair : evaluatedBlendshapes_) {
            if (!U2RIsToggle(shapePair.first)) shapeSums[shapePair.first] = shapePair.second.sum;
        }
        SaveAnimatorPersistFile(
            activeBundleDir_, avatarName_, activePedName_, baseLayerUserEnabled_,
            nonDefParams, shapeSums, evaluatedToggles_);
    }

    void FeedGtaBuiltinsLocked(VToonNativeInvoker& natives, int pedHandle) {
        const int playerId = natives.CallInt(kNativePlayerId);
        const float entSpeed = natives.CallFloat(kNativeGetEntitySpeed, pedHandle);
        const bool inVeh = natives.CallInt(kNativeIsPedInVehicle, pedHandle, false) != 0;
        const bool isRag = natives.CallInt(kNativeIsPedRagdoll, pedHandle) != 0;
        const bool isAim = natives.CallInt(kNativeIsPlayerAiming, playerId) != 0;
        const bool isCombat = natives.CallInt(kNativeIsPedInCombat, pedHandle, 0) != 0;
        const bool isSwim = natives.CallInt(kNativeIsPedSwimming, pedHandle) != 0;
        const bool isClimb = natives.CallInt(kNativeIsPedClimbing, pedHandle) != 0;
        const bool isFall = natives.CallInt(kNativeIsPedFalling, pedHandle) != 0;

        baseAutoYielded_ = (!baseLayerUserEnabled_) || isAim || inVeh || isRag || isCombat || isClimb || isSwim;
        slotWeights_["base"] = baseAutoYielded_ ? 0.0f : 1.0f;

        auto setBuiltin = [&](const char* paramKey, float valNum) {
            auto foundIter = params_.find(paramKey);
            if (foundIter != params_.end()) foundIter->second.curVal = valNum;
        };
        // VRChat's velocities are in the avatar's own frame (X right, Z forward, Y up): strafing and walking
        // backwards pick their own clips of the locomotion blend trees
        const VToonNativeVec3 local = natives.CallVec3(kNativeGetEntitySpeedVector, pedHandle, true);
        setBuiltin("VelocityMagnitude", entSpeed);
        setBuiltin("VelocityX", local.posX);
        setBuiltin("VelocityZ", local.posY);
        setBuiltin("VelocityY", local.posZ);
        setBuiltin("Grounded", (!isFall && !isSwim) ? 1.0f : 0.0f);
        setBuiltin("Seated", inVeh ? 1.0f : 0.0f);
        setBuiltin("InStation", inVeh ? 1.0f : 0.0f);
        setBuiltin("Upright", inVeh ? 0.55f : 1.0f);
        setBuiltin("IsLocal", 1.0f);
        setBuiltin("VRMode", 0.0f);
    }

    float ReadParamLocked(const std::string& paramName) const {
        auto foundIter = params_.find(paramName);
        return (foundIter != params_.end()) ? foundIter->second.curVal : 0.0f;
    }

    bool CheckConditionsLocked(const std::vector<AnimCondition>& conds) const {
        for (const AnimCondition& condRef : conds) {
            const float curVal = ReadParamLocked(condRef.paramName);
            switch (condRef.modeId) {
                case 1: if (curVal < 0.5f) return false; break;
                case 2: if (curVal >= 0.5f) return false; break;
                case 3: if (!(curVal > condRef.thresholdVal)) return false; break;
                case 4: if (!(curVal < condRef.thresholdVal)) return false; break;
                case 6: if (std::fabs(curVal - condRef.thresholdVal) > 1e-4f) return false; break;
                case 7: if (std::fabs(curVal - condRef.thresholdVal) <= 1e-4f) return false; break;
                default: break;
            }
        }
        return true;
    }

    // Unity disarms a trigger once a transition uses it; left armed, that transition would fire again and again
    void ConsumeTriggersLocked(const std::vector<AnimCondition>& conds) {
        for (const AnimCondition& condRef : conds) {
            auto found = params_.find(condRef.paramName);
            if (found != params_.end() && found->second.paramType == "trigger") found->second.curVal = 0.0f;
        }
    }

    // Unity's Entry node: the first entry transition whose conditions hold (of the layer, or of a sub state
    // machine when `machineId` is given), else that machine's default state
    int ResolveEntryLocked(const AnimLayerNode& layerRef, const std::string& machineId, int depth) const {
        const std::vector<AnimTransition>* entries = &layerRef.entryTransitions;
        std::string defaultId = layerRef.defaultStateId;
        if (!machineId.empty()) {
            const auto entryIter = layerRef.machineEntry.find(machineId);
            entries = entryIter != layerRef.machineEntry.end() ? &entryIter->second : nullptr;
            const auto defaultIter = layerRef.machineDefaultState.find(machineId);
            defaultId = defaultIter != layerRef.machineDefaultState.end() ? defaultIter->second : std::string();
        }
        for (size_t idx = 0; entries && depth < 8 && idx < entries->size(); ++idx) {
            const AnimTransition& entry = (*entries)[idx];
            if (entry.isMute || !CheckConditionsLocked(entry.conds)) continue;
            const auto stateIter = layerRef.stateIndexById.find(entry.dstStateId);
            if (stateIter != layerRef.stateIndexById.end()) return static_cast<int>(stateIter->second);
            if (!entry.dstMachineId.empty()) {
                const int nested = ResolveEntryLocked(layerRef, entry.dstMachineId, depth + 1);
                if (nested >= 0) return nested;  // a sub machine that resolves to nothing lets the next entry transition try
            }
        }
        const auto defIter = layerRef.stateIndexById.find(defaultId);
        if (defIter != layerRef.stateIndexById.end()) return static_cast<int>(defIter->second);
        return machineId.empty() ? 0 : -1;
    }

    int ResolveTransitionTargetLocked(const AnimLayerNode& layerRef, const AnimTransition& transRef) const {
        if (transRef.isExit) return ResolveEntryLocked(layerRef, std::string(), 0);
        if (!transRef.dstStateId.empty()) {
            auto foundIter = layerRef.stateIndexById.find(transRef.dstStateId);
            if (foundIter != layerRef.stateIndexById.end()) return static_cast<int>(foundIter->second);
        }
        if (!transRef.dstMachineId.empty()) return ResolveEntryLocked(layerRef, transRef.dstMachineId, 0);
        return -1;
    }

    void RunStateBehavioursLocked(const AnimStateNode& stateRef, bool trackPersist = false) {
        audio_.OnStateEnter(stateRef.behaviours);
        for (const AnimBehaviour& behavRef : stateRef.behaviours) {
            if (behavRef.kindName == "parameter_driver") {
                bool savedChanged = false;
                for (const AnimDriverOp& opRef : behavRef.driverOps) {
                    if (opRef.paramName.empty()) continue;
                    AnimParamState& dstParam = params_[opRef.paramName];
                    const float prevVal = dstParam.curVal;
                    if (opRef.opKind == "set") {
                        dstParam.curVal = opRef.valAmt;
                    } else if (opRef.opKind == "add") {
                        dstParam.curVal += opRef.valAmt;
                    } else if (opRef.opKind == "random") {
                        const float unitRand = static_cast<float>(std::rand()) / (static_cast<float>(RAND_MAX) + 1.0f);
                        if (dstParam.paramType == "bool") {
                            dstParam.curVal = (unitRand < opRef.chanceVal) ? 1.0f : 0.0f;
                        } else if (dstParam.paramType == "int") {  // a whole number from min to max, both included
                            dstParam.curVal = std::floor(opRef.minVal + unitRand * (opRef.maxVal - opRef.minVal + 1.0f));
                        } else {
                            dstParam.curVal = opRef.minVal + unitRand * (opRef.maxVal - opRef.minVal);
                        }
                    } else if (opRef.opKind == "copy") {
                        float srcVal = ReadParamLocked(opRef.sourceName);
                        if (opRef.convertRange && std::fabs(opRef.srcMax - opRef.srcMin) > 1e-6f) {
                            const float normVal = (srcVal - opRef.srcMin) / (opRef.srcMax - opRef.srcMin);
                            srcVal = opRef.dstMin + normVal * (opRef.dstMax - opRef.dstMin);
                        }
                        dstParam.curVal = srcVal;
                    }
                    // an int cannot hold a fraction: "Equals" conditions would never match it
                    if (dstParam.paramType == "int") dstParam.curVal = std::trunc(dstParam.curVal);
                    if (dstParam.savedFlag && std::fabs(dstParam.curVal - prevVal) > 1e-4f) savedChanged = true;
                }
                if (trackPersist && savedChanged) MarkPersistDirtyLocked(true);
            } else if (behavRef.kindName == "playable_layer_control" && !behavRef.targetSlot.empty()) {
                if (behavRef.targetSlot != "base" || !baseAutoYielded_) {
                    AnimWeightRamp& rampRef = slotRamps_[behavRef.targetSlot];
                    if (slotWeights_.count(behavRef.targetSlot)) rampRef.curWgt = slotWeights_[behavRef.targetSlot];
                    rampRef.SetTarget(behavRef.goalWeight, behavRef.blendDurSec);
                    slotWeights_[behavRef.targetSlot] = rampRef.curWgt;
                }
            } else if (behavRef.kindName == "animator_layer_control") {
                for (AnimLayerNode& otherLayer : layers_) {
                    if (otherLayer.slotName == behavRef.targetSlot && otherLayer.layerIndex == behavRef.targetLayerIdx) {
                        otherLayer.runtimeWeight = behavRef.goalWeight;
                    }
                }
            }
        }
    }

    void CollectMotionClipWeightsLocked(
        const AnimMotionNode& nodeRef,
        float parentWeight,
        std::vector<std::pair<std::string, float>>& outClipWeights
    ) const {
        if (parentWeight <= 1e-4f) return;
        if (!nodeRef.isBlendTree) {
            if (!nodeRef.clipId.empty()) outClipWeights.emplace_back(nodeRef.clipId, parentWeight);
            return;
        }
        const size_t childCount = nodeRef.children.size();
        if (childCount == 0u) return;
        if (nodeRef.blendTypeId == 4) {
            for (const auto& childItem : nodeRef.children) {
                const float childWgt = (std::max)(0.0f, ReadParamLocked(childItem.directParam));
                if (!childItem.motionBox.empty() && childWgt > 1e-4f) {
                    CollectMotionClipWeightsLocked(childItem.motionBox[0], parentWeight * childWgt, outClipWeights);
                }
            }
            return;
        }
        if (nodeRef.blendTypeId == 0) {
            const float paramVal = ReadParamLocked(nodeRef.blendParamX);
            if (childCount == 1u || paramVal <= nodeRef.children.front().thresholdVal) {
                if (!nodeRef.children.front().motionBox.empty()) {
                    CollectMotionClipWeightsLocked(nodeRef.children.front().motionBox[0], parentWeight, outClipWeights);
                }
                return;
            }
            if (paramVal >= nodeRef.children.back().thresholdVal) {
                if (!nodeRef.children.back().motionBox.empty()) {
                    CollectMotionClipWeightsLocked(nodeRef.children.back().motionBox[0], parentWeight, outClipWeights);
                }
                return;
            }
            for (size_t idx = 0u; idx + 1u < childCount; ++idx) {
                const float lowThr = nodeRef.children[idx].thresholdVal;
                const float highThr = nodeRef.children[idx + 1u].thresholdVal;
                if (paramVal >= lowThr && paramVal <= highThr) {
                    const float blendAlpha = (highThr > lowThr + 1e-6f) ? ((paramVal - lowThr) / (highThr - lowThr)) : 0.0f;
                    if (!nodeRef.children[idx].motionBox.empty()) {
                        CollectMotionClipWeightsLocked(nodeRef.children[idx].motionBox[0], parentWeight * (1.0f - blendAlpha), outClipWeights);
                    }
                    if (!nodeRef.children[idx + 1u].motionBox.empty()) {
                        CollectMotionClipWeightsLocked(nodeRef.children[idx + 1u].motionBox[0], parentWeight * blendAlpha, outClipWeights);
                    }
                    return;
                }
            }
            return;
        }
        // 2D BlendTree: inverse-distance weighting across child positions
        const float curX = ReadParamLocked(nodeRef.blendParamX);
        const float curY = ReadParamLocked(nodeRef.blendParamY);
        std::vector<float> weights(childCount, 0.0f);
        float sumWeight = 0.0f;
        for (size_t idx = 0u; idx < childCount; ++idx) {
            const float diffX = curX - nodeRef.children[idx].posX;
            const float diffY = curY - nodeRef.children[idx].posY;
            const float distSq = diffX * diffX + diffY * diffY;
            if (distSq <= 1e-7f) {
                std::fill(weights.begin(), weights.end(), 0.0f);
                weights[idx] = 1.0f;
                sumWeight = 1.0f;
                break;
            }
            weights[idx] = 1.0f / distSq;
            sumWeight += weights[idx];
        }
        if (sumWeight > 1e-6f) {
            for (size_t idx = 0u; idx < childCount; ++idx) {
                if (!nodeRef.children[idx].motionBox.empty() && weights[idx] > 1e-5f) {
                    CollectMotionClipWeightsLocked(nodeRef.children[idx].motionBox[0], parentWeight * (weights[idx] / sumWeight), outClipWeights);
                }
            }
        }
    }

    float GetStateClipLengthLocked(const AnimStateNode& stateRef) const {
        if (!stateRef.hasMotion || stateRef.motionNode.isBlendTree || stateRef.motionNode.clipId.empty()) return 1.0f;
        auto metaIter = clipsMeta_.find(stateRef.motionNode.clipId);
        if (metaIter != clipsMeta_.end() && metaIter->second.clipLength > 1e-4f) return metaIter->second.clipLength;
        return 1.0f;
    }

    void EvaluateAllLayersLocked(float deltaSec) {
        evaluatedToggles_.clear();
        evaluatedBlendshapes_.clear();
        evaluatedMatProps_.clear();
        evaluatedOtherFloats_.clear();
        activeActionClipId_.clear();
        activeActionClipName_.clear();
        activeActionTimeSec_ = 0.0f;
        activeActionWeight_ = 0.0f;
        activeActionTransDur_ = 0.0f;

        for (auto& rampPair : slotRamps_) {
            if (rampPair.first == "base" && baseAutoYielded_) continue;
            rampPair.second.Advance(deltaSec);
            slotWeights_[rampPair.first] = rampPair.second.curWgt;
        }

        for (AnimLayerNode& layerRef : layers_) {
            // a layer at weight 0 still runs its state machine, as in Unity (it just contributes nothing below)
            if (layerRef.states.empty()) continue;

            if (layerRef.curStateIdx < 0 || static_cast<size_t>(layerRef.curStateIdx) >= layerRef.states.size()) {
                layerRef.curStateIdx = 0;
            }
            AnimStateNode& curState = layerRef.states[layerRef.curStateIdx];
            float speedMul = curState.stateSpeed;
            if (curState.speedParamActive && !curState.speedParam.empty()) {
                speedMul *= ReadParamLocked(curState.speedParam);
            }
            layerRef.stateTimeSec += deltaSec * speedMul;

            // Check AnyState transitions first, then current state's transitions (max 4 chained hops per frame)
            for (int hopCount = 0; hopCount < 4; ++hopCount) {
                int nextIdx = -1;
                float transDur = 0.0f;
                float transOffset = 0.0f;
                const AnimTransition* taken = nullptr;
                const AnimStateNode& activeSt = layerRef.states[layerRef.curStateIdx];
                const float curClipLen = GetStateClipLengthLocked(activeSt);
                const float normTime = layerRef.stateTimeSec / curClipLen;
                for (const AnimTransition& anyTrans : layerRef.anyTransitions) {
                    if (anyTrans.isMute) continue;
                    // Exit Time counts against the current state here too, as in Unity
                    if (anyTrans.hasExitTime && normTime < anyTrans.exitTime) continue;
                    if (!CheckConditionsLocked(anyTrans.conds)) continue;
                    const int candIdx = ResolveTransitionTargetLocked(layerRef, anyTrans);
                    if (candIdx < 0 || (!anyTrans.canToSelf && candIdx == layerRef.curStateIdx)) continue;
                    nextIdx = candIdx;
                    taken = &anyTrans;
                    transDur = anyTrans.hasFixedDuration ? anyTrans.durationSec : (anyTrans.durationSec * curClipLen);
                    transOffset = anyTrans.transitionOffset;
                    break;
                }
                if (nextIdx < 0) {
                    for (const AnimTransition& stTrans : activeSt.transitions) {
                        if (stTrans.isMute) continue;
                        if (stTrans.hasExitTime && normTime < stTrans.exitTime) continue;
                        if (!CheckConditionsLocked(stTrans.conds)) continue;
                        const int candIdx = ResolveTransitionTargetLocked(layerRef, stTrans);
                        if (candIdx >= 0) {
                            nextIdx = candIdx;
                            taken = &stTrans;
                            transDur = stTrans.hasFixedDuration ? stTrans.durationSec : (stTrans.durationSec * curClipLen);
                            transOffset = stTrans.transitionOffset;
                            break;
                        }
                    }
                }
                if (nextIdx < 0 || nextIdx == layerRef.curStateIdx) break;
                ConsumeTriggersLocked(taken->conds);
                audio_.OnStateExit(layerRef.states[layerRef.curStateIdx].behaviours);
                layerRef.prevStateIdx = layerRef.curStateIdx;
                layerRef.curStateIdx = nextIdx;
                const float dstClipLen = GetStateClipLengthLocked(layerRef.states[layerRef.curStateIdx]);
                layerRef.stateTimeSec = transOffset * dstClipLen;
                layerRef.blendTotalSec = (std::max)(0.0f, transDur);
                layerRef.blendRemainSec = layerRef.blendTotalSec;
                if (layerRef.slotName == "action") lastActionTransDur_ = layerRef.blendTotalSec;
                RunStateBehavioursLocked(layerRef.states[layerRef.curStateIdx], true);
            }

            const float slotWgt = slotWeights_.count(layerRef.slotName) ? slotWeights_[layerRef.slotName] : 1.0f;
            const float effWeight = slotWgt * layerRef.runtimeWeight;
            if (effWeight <= 1e-4f) continue;

            const AnimStateNode& evalState = layerRef.states[layerRef.curStateIdx];
            if (!evalState.hasMotion) continue;

            std::vector<std::pair<std::string, float>> clipWeights;
            CollectMotionClipWeightsLocked(evalState.motionNode, effWeight, clipWeights);
            U2RShapeValues layerShapes;  // a blend tree adds its clips up before the layer blends over the ones below
            for (const auto& clipPair : clipWeights) {
                auto metaIter = clipsMeta_.find(clipPair.first);
                if (metaIter == clipsMeta_.end()) continue;
                const AnimClipMeta& clipMeta = metaIter->second;
                float sampleSec = layerRef.stateTimeSec;
                if (evalState.timeParamActive && !evalState.timeParam.empty()) {
                    const float normTime = (std::max)(0.0f, (std::min)(1.0f, ReadParamLocked(evalState.timeParam)));
                    sampleSec = normTime * (clipMeta.clipLength > 0.0f ? clipMeta.clipLength : 1.0f);
                } else if (clipMeta.clipLength > 1e-4f) {
                    sampleSec = clipMeta.loopTime ? std::fmod((std::max)(0.0f, sampleSec), clipMeta.clipLength)
                                                  : (std::min)(sampleSec, clipMeta.clipLength);
                }
                if (layerRef.slotName == "action" && clipMeta.hasMuscles && clipPair.second > 0.05f) {
                    activeActionClipId_ = clipPair.first;
                    activeActionClipName_ = clipMeta.clipName;
                    activeActionTimeSec_ = sampleSec;
                    activeActionWeight_ = effWeight;
                    activeActionTransDur_ = layerRef.blendTotalSec;
                }
                const VaniClipData* clipData = clipPack_.GetClip(clipMeta.packOffset, clipMeta.packSize);
                if (!clipData) continue;

                for (const VaniFloatCurve& curveRef : clipData->floatCurves) {
                    const float curveVal = EvaluateVaniFloatCurve(curveRef, sampleSec);
                    if (curveRef.chanKind == kVaniChanObjectToggle) {
                        evaluatedToggles_[curveRef.primaryName] = (curveVal >= 0.5f);
                        U2RWriteToggle(layerShapes, curveRef.primaryName, curveVal, clipPair.second);
                    } else if (curveRef.chanKind == kVaniChanBlendshape) {
                        U2RShapeValue& shape = layerShapes[U2RShapeKey(curveRef.primaryName, curveRef.secondaryName)];
                        shape.sum += curveVal * clipPair.second;
                        shape.cover += clipPair.second;
                    } else if (curveRef.chanKind == kVaniChanMaterialProp) {
                        const std::string propKey = curveRef.primaryName + ":" + curveRef.secondaryName;
                        evaluatedMatProps_[propKey] = curveVal;
                    } else if (curveRef.chanKind == kVaniChanAnimatorParam) {
                        auto prmIter = params_.find(curveRef.primaryName);
                        if (prmIter != params_.end()) prmIter->second.curVal = curveVal;
                    } else if (curveRef.chanKind == kVaniChanOtherFloat) {
                        evaluatedOtherFloats_[curveRef.primaryName + "|" + curveRef.secondaryName] = curveVal;
                    }
                }
            }
            U2RHoldShapes(heldShapes_[static_cast<size_t>(&layerRef - layers_.data())], evalState.effectiveWriteDefaults, layerShapes);
            U2RBlendShapeLayer(layerShapes, layerRef.isAdditive, evaluatedBlendshapes_);
        }
        audio_.Update(evaluatedToggles_, evaluatedOtherFloats_);
    }

    mutable std::mutex runtimeMutex_;
    std::string gameRootDir_;
    std::unordered_map<uint32_t, std::string> profileDirByHash_;
    std::unordered_map<uint32_t, std::string> profileNameByHash_;
    uint32_t activeModelHash_ = 0u;
    uint32_t lastFailedHash_ = 0u;
    U2RManifestLoader manifestLoader_;
    bool loaded_ = false;
    bool baseLayerUserEnabled_ = false;
    bool baseAutoYielded_ = true;
    bool persistEnabled_ = true;
    bool persistDirty_ = false;
    uint64_t persistDirtyAtMs_ = 0ull;
    std::string activeBundleDir_;
    std::string avatarName_;
    std::string activePedName_;
    std::string iconAtlasPath_;
    std::string posePackPath_;
    std::string activeActionClipId_;
    std::string activeActionClipName_;
    float activeActionTimeSec_ = 0.0f;
    float activeActionWeight_ = 0.0f;
    float activeActionTransDur_ = 0.0f;
    float lastActionTransDur_ = 0.0f;
    std::string rootMenuId_;
    VaniClipPackReader clipPack_;
    std::unordered_map<std::string, AnimParamState> params_;
    std::unordered_map<std::string, AnimMenuPage> menuPages_;
    std::unordered_map<std::string, AnimClipMeta> clipsMeta_;
    std::vector<AnimLayerNode> layers_;
    std::unordered_map<std::string, float> slotWeights_;
    std::unordered_map<std::string, AnimWeightRamp> slotRamps_;
    std::unordered_map<std::string, bool> evaluatedToggles_;
    U2RShapeValues evaluatedBlendshapes_;
    std::unordered_map<size_t, U2RShapeValues> heldShapes_;  // per layer, for Write Defaults off
    std::unordered_map<std::string, float> evaluatedMatProps_;
    std::unordered_map<std::string, float> evaluatedOtherFloats_;
    U2RAnimatorAudio audio_;
    std::vector<AnimButtonPulse> buttonPulses_;
};

}  // namespace gtav_vtoon
