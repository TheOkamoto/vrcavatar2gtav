#pragma once
/*
 * u2r_animator_types.hpp
 * ========================
 * Core data structures shared by `VToonAnimatorRuntime`, `VToonRadialMenu`,
 * and `VToonAnimatorPersist` (Expression Menu controls, Animator state-machine
 * layers, BlendTrees, VRChat StateMachineBehaviours, and runtime parameters).
 */

#include <cstdint>
#include <string>
#include <unordered_map>
#include <vector>

namespace gtav_vtoon {

struct AnimMenuLabel {
    std::string labelName;
    float iconUv[4] = {};
    bool hasIconUv = false;
};

struct AnimMenuControl {
    std::string ctrlName;
    std::string ctrlType;  // button | toggle | sub_menu | two_axis_puppet | four_axis_puppet | radial_puppet
    int typeId = 101;
    std::string paramName;
    float paramValue = 1.0f;
    std::vector<std::string> subParams;
    std::vector<AnimMenuLabel> labels;
    std::string subMenuId;
    float iconUv[4] = {};
    bool hasIconUv = false;
    bool isMorePage = false;
};

struct AnimMenuPage {
    std::string pageId;
    std::string pageTitle;
    std::vector<AnimMenuControl> controls;
};

struct AnimCondition {
    int modeId = 1;  // 1=If, 2=IfNot, 3=Greater, 4=Less, 6=Equals, 7=NotEqual
    std::string paramName;
    float thresholdVal = 0.0f;
};

struct AnimTransition {
    std::string dstStateId;
    std::string dstMachineId;
    bool isExit = false;
    bool isMute = false;
    bool hasExitTime = false;
    float exitTime = 0.75f;
    bool hasFixedDuration = true;
    float durationSec = 0.0f;
    float transitionOffset = 0.0f;
    bool canToSelf = true;
    std::vector<AnimCondition> conds;
};

struct AnimWeightRamp {
    float curWgt = 1.0f;
    float startWgt = 1.0f;
    float goalWgt = 1.0f;
    float elapsedSec = 0.0f;
    float durSec = 0.0f;

    void SetTarget(float newGoal, float blendSec) {
        if (blendSec <= 1e-4f) {
            curWgt = startWgt = goalWgt = newGoal;
            elapsedSec = durSec = 0.0f;
        } else {
            startWgt = curWgt;
            goalWgt = newGoal;
            elapsedSec = 0.0f;
            durSec = blendSec;
        }
    }

    void Advance(float deltaSec) {
        if (durSec <= 1e-4f) {
            curWgt = goalWgt;
            return;
        }
        elapsedSec = (elapsedSec + deltaSec < durSec) ? (elapsedSec + deltaSec) : durSec;
        const float fracVal = elapsedSec / durSec;
        curWgt = startWgt + (goalWgt - startWgt) * fracVal;
    }
};

struct AnimDriverOp {
    std::string opKind;  // set | add | random | copy
    std::string paramName;
    std::string sourceName;
    float valAmt = 0.0f;
    float minVal = 0.0f;
    float maxVal = 1.0f;
    float chanceVal = 1.0f;
    bool convertRange = false;
    float srcMin = 0.0f;
    float srcMax = 1.0f;
    float dstMin = 0.0f;
    float dstMax = 1.0f;
};

struct AnimBehaviour {
    std::string kindName;  // parameter_driver | playable_layer_control | animator_layer_control
    std::string targetSlot;
    int targetLayerIdx = 0;
    float goalWeight = 1.0f;
    float blendDurSec = 0.0f;
    std::vector<AnimDriverOp> driverOps;
    // play_audio (VRCAnimatorPlayAudio)
    std::string audioSource;
    std::vector<std::string> audioAssets;
    bool playOnEnter = false;
    bool stopOnEnter = false;
    bool playOnExit = false;
    bool stopOnExit = false;
    bool audioLoop = false;
    int playbackOrder = 0;
    float audioDelaySec = 0.0f;
    float volumeMin = 1.0f;
    float volumeMax = 1.0f;
};

struct AnimMotionNode {
    bool isBlendTree = false;
    std::string clipId;
    int blendTypeId = 0;  // 0=1D, 1=2DSimple, 2=2DFreeformDir, 3=2DFreeformCart, 4=Direct
    std::string blendParamX;
    std::string blendParamY;
    struct ChildEntry {
        std::vector<AnimMotionNode> motionBox;
        float thresholdVal = 0.0f;
        float posX = 0.0f;
        float posY = 0.0f;
        std::string directParam;
    };
    std::vector<ChildEntry> children;
};

struct AnimStateNode {
    std::string stateId;
    std::string stateName;
    bool effectiveWriteDefaults = true;
    float stateSpeed = 1.0f;
    std::string speedParam;
    bool speedParamActive = false;
    std::string timeParam;
    bool timeParamActive = false;
    bool hasMotion = false;
    AnimMotionNode motionNode;
    std::vector<AnimTransition> transitions;
    std::vector<AnimBehaviour> behaviours;
};

struct AnimLayerNode {
    std::string slotName;
    int layerIndex = 0;
    std::string layerName;
    float defaultWeight = 1.0f;
    float runtimeWeight = 1.0f;
    bool isAdditive = false;
    std::string defaultStateId;
    std::vector<AnimTransition> entryTransitions;
    std::vector<AnimTransition> anyTransitions;
    std::vector<AnimStateNode> states;
    std::unordered_map<std::string, size_t> stateIndexById;
    std::unordered_map<std::string, std::string> machineDefaultState;
    std::unordered_map<std::string, std::vector<AnimTransition>> machineEntry;  // a sub state machine's Entry node
    int curStateIdx = -1;
    float stateTimeSec = 0.0f;
    int prevStateIdx = -1;
    float blendRemainSec = 0.0f;
    float blendTotalSec = 0.0f;
};

struct AnimClipMeta {
    std::string clipName;
    float clipLength = 0.0f;
    bool loopTime = false;
    bool hasMuscles = false;
    uint64_t packOffset = 0ull;
    uint32_t packSize = 0u;
};

struct AnimParamState {
    std::string paramType = "float";  // bool | int | float | trigger
    float curVal = 0.0f;
    float defaultVal = 0.0f;
    bool savedFlag = false;  // VRChat "Saved" expression parameter: only these survive a game restart
};

struct AnimToggleLink {
    std::string avatarPath;
    std::string drawableName;
    int submeshIdx = -1;
    int maskBit = -1;
    bool isActive = true;
};

struct AnimButtonPulse {
    std::string paramName;
    float prevVal = 0.0f;
    uint64_t releaseAtMs = 0ull;
};

}  // namespace gtav_vtoon
