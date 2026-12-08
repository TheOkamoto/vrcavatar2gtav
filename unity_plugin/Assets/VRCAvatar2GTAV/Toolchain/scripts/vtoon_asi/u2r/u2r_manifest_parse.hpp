#pragma once
/*
 * u2r_manifest_parse.hpp
 * ==========================
 * Motion trees, transitions and StateMachineBehaviours of `animator_manifest.json` into the runtime's structures.
 */

#include <string>
#include <utility>
#include <vector>

#include "u2r_animator_audio.hpp"
#include "u2r_animator_json.hpp"
#include "u2r_animator_types.hpp"

namespace gtav_vtoon {

inline bool ParseMotionTree(const JsonValue& motionJson, AnimMotionNode& outNode) {
    if (motionJson.kind != JsonKind::ObjectVal) return false;
    const std::string kindStr = motionJson.Str("kind");
    if (kindStr == "clip") {
        outNode.isBlendTree = false;
        outNode.clipId = motionJson.Str("clip_id");
        return !outNode.clipId.empty();
    }
    if (kindStr == "blend_tree") {
        outNode.isBlendTree = true;
        outNode.blendTypeId = motionJson.Int("blend_type_id", 0);
        outNode.blendParamX = motionJson.Str("blend_parameter");
        outNode.blendParamY = motionJson.Str("blend_parameter_y");
        const JsonValue* childsJson = motionJson.Find("children");
        if (childsJson && childsJson->kind == JsonKind::ArrayVal) {
            for (const JsonValue& childItem : childsJson->arrVal) {
                AnimMotionNode::ChildEntry entryObj;
                entryObj.thresholdVal = childItem.Flt("threshold", 0.0f);
                entryObj.directParam = childItem.Str("direct_blend_parameter");
                const JsonValue* posArr = childItem.Find("position");
                if (posArr && posArr->kind == JsonKind::ArrayVal && posArr->arrVal.size() >= 2u) {
                    entryObj.posX = static_cast<float>(posArr->arrVal[0].numVal);
                    entryObj.posY = static_cast<float>(posArr->arrVal[1].numVal);
                }
                const JsonValue* subMot = childItem.Find("motion");
                if (subMot && subMot->kind == JsonKind::ObjectVal) {
                    AnimMotionNode subNode;
                    if (ParseMotionTree(*subMot, subNode)) {
                        entryObj.motionBox.push_back(std::move(subNode));
                    }
                }
                outNode.children.push_back(std::move(entryObj));
            }
        }
        return !outNode.children.empty();
    }
    return false;
}

inline AnimTransition ParseTransition(const JsonValue& transJson) {
    AnimTransition transOut;
    transOut.dstStateId = transJson.Str("dst_state_id");
    transOut.dstMachineId = transJson.Str("dst_machine_id");
    transOut.isExit = transJson.Bool("is_exit", false);
    transOut.isMute = transJson.Bool("mute", false);
    transOut.hasExitTime = transJson.Bool("has_exit_time", false);
    transOut.exitTime = transJson.Flt("exit_time", 0.75f);
    transOut.hasFixedDuration = transJson.Bool("has_fixed_duration", true);
    transOut.durationSec = transJson.Flt("transition_duration", 0.0f);
    transOut.transitionOffset = transJson.Flt("transition_offset", 0.0f);
    transOut.canToSelf = transJson.Bool("can_transition_to_self", true);
    const JsonValue* condsArr = transJson.Find("conditions");
    if (condsArr && condsArr->kind == JsonKind::ArrayVal) {
        for (const JsonValue& condItem : condsArr->arrVal) {
            AnimCondition condObj;
            condObj.modeId = condItem.Int("mode_id", 1);
            condObj.paramName = condItem.Str("parameter");
            condObj.thresholdVal = condItem.Flt("threshold", 0.0f);
            transOut.conds.push_back(std::move(condObj));
        }
    }
    return transOut;
}

inline void ParseBehaviours(const JsonValue* behavArr, std::vector<AnimBehaviour>& outList) {
    if (!behavArr || behavArr->kind != JsonKind::ArrayVal) return;
    for (const JsonValue& behavItem : behavArr->arrVal) {
        AnimBehaviour behavObj;
        behavObj.kindName = behavItem.Str("kind");
        behavObj.targetSlot = behavItem.Str("target_playable", behavItem.Str("playable"));
        behavObj.targetLayerIdx = behavItem.Int("layer_index", behavItem.Int("layer", 0));
        behavObj.goalWeight = behavItem.Flt("goal_weight", 1.0f);
        behavObj.blendDurSec = behavItem.Flt("blend_duration", 0.0f);
        const JsonValue* opsArr = behavItem.Find("parameters");
        if (opsArr && opsArr->kind == JsonKind::ArrayVal) {
            for (const JsonValue& opItem : opsArr->arrVal) {
                AnimDriverOp opObj;
                opObj.opKind = opItem.Str("type", "set");
                opObj.paramName = opItem.Str("name");
                opObj.sourceName = opItem.Str("source");
                opObj.valAmt = opItem.Flt("value", 0.0f);
                opObj.minVal = opItem.Flt("value_min", 0.0f);
                opObj.maxVal = opItem.Flt("value_max", 1.0f);
                opObj.chanceVal = opItem.Flt("chance", 1.0f);
                opObj.convertRange = opItem.Bool("convert_range", false);
                opObj.srcMin = opItem.Flt("source_min", 0.0f);
                opObj.srcMax = opItem.Flt("source_max", 1.0f);
                opObj.dstMin = opItem.Flt("dest_min", 0.0f);
                opObj.dstMax = opItem.Flt("dest_max", 1.0f);
                behavObj.driverOps.push_back(std::move(opObj));
            }
        }
        ParseU2RAudioBehaviour(behavItem, behavObj);
        if (!behavObj.kindName.empty()) outList.push_back(std::move(behavObj));
    }
}

}  // namespace gtav_vtoon
