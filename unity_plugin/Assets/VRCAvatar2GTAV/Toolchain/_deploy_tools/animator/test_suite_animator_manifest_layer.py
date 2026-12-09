#!/usr/bin/env python3
"""
test_suite_animator_manifest_layer.py
=====================================
Source-only unit tests for Phase 1 of the VRChat Animator port:
  - `animator_controller_layer.py`
  - `animator_menu_layer.py`
  - `animator_manifest_layer.py`
  - `fx_default_layer.py` (Unicode escape decoding + extended GUID resolver)

Uses 100% synthetic Unity YAML fixtures inside temporary directories so the
suite is completely self-contained, portable, and fast.
"""

from __future__ import annotations

import io
import json
import math
import struct
import os
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Dict, List, Tuple


def _repo_root() -> Path:
    """Project root holding `scripts/`, whichever copy of this module runs (primary folder or a `_deploy_tools` mirror)."""
    for candidate in Path(__file__).resolve().parents:
        if (candidate / "scripts" / "common_tools").is_dir():
            return candidate
    return Path(__file__).resolve().parent


def _write_asset_with_meta(asset_path: Path, guid_hex: str, content: str) -> Path:
    """Write a Unity YAML asset together with its sibling `.meta` file."""
    asset_path.parent.mkdir(parents=True, exist_ok=True)
    asset_path.write_text(content, encoding="utf-8")
    meta_path = Path(f"{asset_path}.meta")
    meta_path.write_text(
        f"fileFormatVersion: 2\nguid: {guid_hex.lower()}\n",
        encoding="utf-8",
    )
    return asset_path


def _make_sample_anim_yaml(
    clip_name: str,
    *,
    toggle_path: str = "",
    toggle_val: float = 1.0,
    shape_mesh: str = "",
    shape_name: str = "",
    shape_val: float = 100.0,
    mat_path: str = "",
    mat_prop: str = "",
    mat_val: float = 0.5,
    mat_swap_guid: str = "",
    muscle_name: str = "",
    param_curve_name: str = "",
    pos_path: str = "",
    curved_slopes: bool = False,
) -> str:
    """Build a synthetic Unity `.anim` (`classID: 74`) document."""
    float_blocks = []
    if toggle_path:
        float_blocks.append(
            "  - serializedVersion: 2\n"
            "    curve:\n"
            "      m_Curve:\n"
            f"      - {{time: 0, value: {toggle_val}, inSlope: 0, outSlope: 0}}\n"
            f"      - {{time: 0.5, value: {toggle_val}, inSlope: 0, outSlope: 0}}\n"
            f"      - {{time: 1.0, value: {toggle_val}, inSlope: 0, outSlope: 0}}\n"
            "    attribute: m_IsActive\n"
            f"    path: {toggle_path}\n"
            "    classID: 1\n"
        )
    if shape_name:
        in_slope = 2.5 if curved_slopes else 0.0
        out_slope = 2.5 if curved_slopes else 0.0
        float_blocks.append(
            "  - serializedVersion: 2\n"
            "    curve:\n"
            "      m_Curve:\n"
            f"      - {{time: 0, value: 0, inSlope: {in_slope}, outSlope: {out_slope}}}\n"
            f"      - {{time: 1, value: {shape_val}, inSlope: {in_slope}, outSlope: {out_slope}}}\n"
            f"    attribute: blendShape.{shape_name}\n"
            f"    path: {shape_mesh}\n"
            "    classID: 137\n"
        )
    if mat_prop:
        float_blocks.append(
            "  - serializedVersion: 2\n"
            "    curve:\n"
            "      m_Curve:\n"
            f"      - {{time: 0, value: {mat_val}, inSlope: 0, outSlope: 0}}\n"
            f"    attribute: material.{mat_prop}\n"
            f"    path: {mat_path}\n"
            "    classID: 137\n"
        )
    if muscle_name:
        float_blocks.append(
            "  - serializedVersion: 2\n"
            "    curve:\n"
            "      m_Curve:\n"
            "      - {time: 0, value: 0.25, inSlope: 0, outSlope: 0}\n"
            "      - {time: 0.5, value: 0.75, inSlope: 1.0, outSlope: 1.0}\n"
            f"    attribute: {muscle_name}\n"
            "    path: \n"
            "    classID: 95\n"
        )
    if param_curve_name:
        float_blocks.append(
            "  - serializedVersion: 2\n"
            "    curve:\n"
            "      m_Curve:\n"
            "      - {time: 0, value: 0.8, inSlope: 0, outSlope: 0}\n"
            f"    attribute: {param_curve_name}\n"
            "    path: \n"
            "    classID: 95\n"
        )

    pptr_section = "  m_PPtrCurves: []\n"
    if mat_swap_guid:
        pptr_section = (
            "  m_PPtrCurves:\n"
            "  - curve:\n"
            f"    - time: 0\n"
            f"      value: {{fileID: 2100000, guid: {mat_swap_guid}, type: 2}}\n"
            "    attribute: m_Materials.Array.data[0]\n"
            f"    path: {mat_path or 'Body'}\n"
            "    classID: 137\n"
        )

    pos_section = "  m_PositionCurves: []\n"
    if pos_path:
        pos_section = (
            "  m_PositionCurves:\n"
            "  - curve:\n"
            "      m_Curve:\n"
            "      - time: 0\n"
            "        value: {x: 0, y: 1, z: 0}\n"
            "      - time: 0.25\n"
            "        value: {x: 0, y: 1, z: 0}\n"
            "      - time: 0.5\n"
            "        value: {x: 0, y: 1, z: 0}\n"
            "      - time: 1\n"
            "        value: {x: 0, y: 2, z: 0}\n"
            f"    path: {pos_path}\n"
        )

    float_section = "  m_FloatCurves:\n" + "".join(float_blocks) if float_blocks else "  m_FloatCurves: []\n"
    return (
        "%YAML 1.1\n"
        "%TAG !u! tag:unity3d.com,2011:\n"
        "--- !u!74 &7400000\n"
        "AnimationClip:\n"
        f"  m_Name: {clip_name}\n"
        "  m_SampleRate: 60\n"
        "  m_CompressedRotationCurves: []\n"
        f"{pos_section}"
        "  m_RotationCurves: []\n"
        "  m_EulerCurves: []\n"
        "  m_ScaleCurves: []\n"
        f"{float_section}"
        f"{pptr_section}"
        "  m_AnimationClipSettings:\n"
        "    m_StopTime: 1\n"
        "    m_LoopTime: 1\n"
    )


def _check_descriptor_policies_and_mask(print_status_result) -> bool:
    """Verify VRCAvatarDescriptor metadata, duplicate last-wins, layer policies, AvatarMask, and Unicode names."""
    import animator_manifest_layer as manifest_layer

    guids: Dict[str, str] = {
        "fx_old": "11111111111111111111111111111101",
        "fx_new": "11111111111111111111111111111102",
        "gesture": "11111111111111111111111111111103",
        "base_ctrl": "11111111111111111111111111111104",
        "additive": "11111111111111111111111111111105",
        "action": "11111111111111111111111111111106",
        "hands_mask": "11111111111111111111111111111107",
        "clip_on": "11111111111111111111111111111108",
        "fbx_clip": "11111111111111111111111111111109",
    }
    mask_flags = [0, 0, 0, 0, 0, 0, 0, 1, 1, 0, 0, 0, 0]
    mask_hex = struct.pack("<13I", *mask_flags).hex()
    eyelids_hex = struct.pack("<3i", 15, 16, -1).hex()

    with tempfile.TemporaryDirectory(prefix="vrc2gtav_anim_desc_") as tmp_dir:
        proj_root = Path(tmp_dir) / "UnityProj"
        assets_dir = proj_root / "Assets"

        _write_asset_with_meta(
            assets_dir / "Clips" / "Smile.anim",
            guids["clip_on"],
            _make_sample_anim_yaml("Smile", shape_mesh="Body", shape_name="Smile", shape_val=100.0),
        )
        _write_asset_with_meta(
            assets_dir / "Clips" / "Loco.fbx",
            guids["fbx_clip"],
            "synthetic-fbx-placeholder",
        )
        _write_asset_with_meta(
            assets_dir / "Masks" / "HandsOnly.mask",
            guids["hands_mask"],
            "%YAML 1.1\n--- !u!319 &31900000\nAvatarMask:\n"
            "  m_Name: HandsOnly\n"
            f"  m_Mask: {mask_hex}\n"
            "  m_Elements:\n"
            "  - m_Path: Armature/Hips/Spine\n"
            "    m_Weight: 0\n"
            "  - m_Path: Armature/Hips/Spine/LeftHand\n"
            "    m_Weight: 1\n",
        )

        def _simple_ctrl(ctrl_name: str, clip_guid: str, clip_fid: str = "7400000", clip_type: int = 2, mask_guid: str = "") -> str:
            mask_ref = f"{{fileID: 31900000, guid: {mask_guid}, type: 2}}" if mask_guid else "{fileID: 0}"
            return (
                "%YAML 1.1\n--- !u!91 &9100000\nAnimatorController:\n"
                f"  m_Name: {ctrl_name}\n"
                "  m_AnimatorParameters:\n"
                "  - m_Name: SmileFlag\n"
                "    m_Type: 4\n"
                "    m_DefaultBool: 1\n"
                "  m_AnimatorLayers:\n"
                "  - serializedVersion: 5\n"
                f"    m_Name: {ctrl_name}_L0\n"
                "    m_StateMachine: {fileID: 1107001}\n"
                f"    m_Mask: {mask_ref}\n"
                "    m_BlendingMode: 0\n"
                "    m_SyncedLayerIndex: -1\n"
                "    m_DefaultWeight: 0\n"
                "--- !u!1107 &1107001\nAnimatorStateMachine:\n"
                f"  m_Name: {ctrl_name}_L0\n"
                "  m_ChildStates:\n"
                "  - m_State: {fileID: 1102001}\n"
                "  m_DefaultState: {fileID: 1102001}\n"
                "--- !u!1102 &1102001\nAnimatorState:\n"
                f"  m_Name: {ctrl_name}_Idle\n"
                f"  m_Motion: {{fileID: {clip_fid}, guid: {clip_guid}, type: {clip_type}}}\n"
                "  m_WriteDefaultValues: 1\n"
            )

        _write_asset_with_meta(assets_dir / "Ctrl" / "FX_Old.controller", guids["fx_old"], _simple_ctrl("FX_Old", guids["clip_on"]))
        _write_asset_with_meta(assets_dir / "Ctrl" / "FX_New.controller", guids["fx_new"], _simple_ctrl("FX_New", guids["clip_on"]))
        _write_asset_with_meta(
            assets_dir / "Ctrl" / "Gesture.controller",
            guids["gesture"],
            _simple_ctrl("Gesture", guids["clip_on"], mask_guid=guids["hands_mask"]),
        )
        _write_asset_with_meta(
            assets_dir / "Ctrl" / "Base.controller",
            guids["base_ctrl"],
            _simple_ctrl("Base", guids["fbx_clip"], clip_fid="7400026", clip_type=3),
        )
        _write_asset_with_meta(assets_dir / "Ctrl" / "Additive.controller", guids["additive"], _simple_ctrl("Additive", guids["clip_on"]))
        _write_asset_with_meta(assets_dir / "Ctrl" / "Action.controller", guids["action"], _simple_ctrl("Action", guids["clip_on"]))

        visemes_yaml = "".join(f"  - vrc.v_{idx}\n" for idx in range(15))
        scene_path = assets_dir / "AvatarScene.unity"
        scene_path.write_text(
            "%YAML 1.1\n"
            "--- !u!1 &100\nGameObject:\n"
            "  m_Name: \"Shinano \\u65AD\\u7F6A Test\"\n"
            "  m_IsActive: 1\n"
            "--- !u!4 &101\nTransform:\n"
            "  m_GameObject: {fileID: 100}\n"
            "  m_Father: {fileID: 0}\n"
            "  m_Children:\n"
            "  - {fileID: 201}\n"
            "--- !u!1 &200\nGameObject:\n"
            "  m_Name: Body\n"
            "  m_IsActive: 1\n"
            "--- !u!4 &201\nTransform:\n"
            "  m_GameObject: {fileID: 200}\n"
            "  m_Father: {fileID: 101}\n"
            "  m_Children: []\n"
            "--- !u!137 &202\nSkinnedMeshRenderer:\n"
            "  m_GameObject: {fileID: 200}\n"
            "--- !u!114 &102\nMonoBehaviour:\n"
            "  m_GameObject: {fileID: 100}\n"
            "  m_Enabled: 1\n"
            "  customizeAnimationLayers: 1\n"
            "  customExpressions: 0\n"
            "  enableEyeLook: 1\n"
            "  lipSync: 3\n"
            "  VisemeSkinnedMesh: {fileID: 202}\n"
            "  VisemeBlendShapes:\n"
            f"{visemes_yaml}"
            "  customEyeLookSettings:\n"
            "    eyelidType: 2\n"
            "    eyelidsSkinnedMesh: {fileID: 202}\n"
            f"    eyelidsBlendshapes: {eyelids_hex}\n"
            "  baseAnimationLayers:\n"
            f"  - type: 0\n    isDefault: 0\n    animatorController: {{fileID: 9100000, guid: {guids['base_ctrl']}, type: 2}}\n    mask: {{fileID: 0}}\n"
            f"  - type: 2\n    isDefault: 0\n    animatorController: {{fileID: 9100000, guid: {guids['additive']}, type: 2}}\n    mask: {{fileID: 0}}\n"
            f"  - type: 3\n    isDefault: 0\n    animatorController: {{fileID: 9100000, guid: {guids['gesture']}, type: 2}}\n    mask: {{fileID: 0}}\n"
            f"  - type: 4\n    isDefault: 0\n    animatorController: {{fileID: 9100000, guid: {guids['action']}, type: 2}}\n    mask: {{fileID: 0}}\n"
            f"  - type: 5\n    isDefault: 0\n    animatorController: {{fileID: 9100000, guid: {guids['fx_old']}, type: 2}}\n    mask: {{fileID: 0}}\n"
            f"  - type: 5\n    isDefault: 0\n    animatorController: {{fileID: 9100000, guid: {guids['fx_new']}, type: 2}}\n    mask: {{fileID: 0}}\n"
            "  specialAnimationLayers:\n"
            "  - type: 6\n    isDefault: 1\n    animatorController: {fileID: 0}\n",
            encoding="utf-8",
        )

        manifest = manifest_layer.extract_avatar_animator_manifest(scene_path, avatar_name="Shinano 断罪 Test")
        slots = manifest["playable_layers"]
        desc = manifest["descriptor"]
        gesture_mask = slots["gesture"]["avatar_mask"]
        base_clip_id = slots["base"]["layers"][0]["states"][0]["motion"]["clip_id"]
        base_clip = manifest["clips"][base_clip_id]

        checks_ok = (
            manifest["avatar_name"] == "Shinano 断罪 Test"
            and manifest["keyframe_format"] == "compact_array_v1"
            and slots["base"]["enabled_by_default"] is False
            and slots["base"]["auto_yield_to_gta"] is True
            and "aiming" in slots["base"]["yield_contexts"]
            and "vehicle" in slots["base"]["yield_contexts"]
            and "ragdoll" in slots["base"]["yield_contexts"]
            and slots["additive"]["enabled_by_default"] is True
            and slots["additive"]["blending_mode"] == "additive"
            and slots["gesture"]["enabled_by_default"] is True
            and slots["action"]["enabled_by_default"] is True
            and slots["action"]["default_weight"] == 0.0
            and slots["fx"]["enabled_by_default"] is True
            and slots["fx"]["source_controllers"] == ["Assets/Ctrl/FX_New.controller"]
            and slots["fx"]["layers"][0]["default_weight"] == 1.0
            and gesture_mask is not None
            and gesture_mask["body_parts"].get("left_fingers") is True
            and gesture_mask["body_parts"].get("head") is False
            and len(gesture_mask["transform_elements"]) == 2
            and base_clip["source_kind"] == "fbx_clip"
            and desc["eye_look"]["eyelids_mesh"] == "Body"
            and desc["eye_look"]["eyelids_blendshapes"] == {"blink": 15, "looking_up": 16, "looking_down": -1}
            and desc["lip_sync"]["style"] == "viseme_blendshape"
            and len(desc["lip_sync"]["viseme_blendshapes"]) == 15
        )
        return print_status_result(
            "Animator descriptor, layer policies (Base off+yield, Additive on), duplicate FX last-wins, AvatarMask & EyeLook",
            checks_ok,
            f"fx_ctrls={slots['fx']['source_controllers']} mask={bool(gesture_mask)} eye={desc['eye_look']['eyelids_blendshapes']}",
        )


def _check_state_machines_blendtrees_override_and_behaviours(print_status_result) -> bool:
    """Verify OverrideController, sub-state-machines, BlendTrees, WD-Off empty trap, legacy behaviours, and compact clips."""
    import animator_controller_layer as ctrl_layer
    import fx_default_layer as base_yaml

    guids = {
        "base_ctrl": "22222222222222222222222222222201",
        "override_ctrl": "22222222222222222222222222222202",
        "clip_orig": "22222222222222222222222222222203",
        "clip_repl": "22222222222222222222222222222204",
        "clip_empty": "22222222222222222222222222222205",
        "mat_alt": "22222222222222222222222222222206",
    }
    with tempfile.TemporaryDirectory(prefix="vrc2gtav_anim_sm_") as tmp_dir:
        proj_root = Path(tmp_dir) / "Proj"
        assets_dir = proj_root / "Assets"
        _write_asset_with_meta(assets_dir / "Alt.mat", guids["mat_alt"], "%YAML 1.1\n--- !u!21 &2100000\nMaterial:\n  m_Name: Alt\n")
        _write_asset_with_meta(
            assets_dir / "Orig.anim",
            guids["clip_orig"],
            _make_sample_anim_yaml("Orig", toggle_path="Coat", toggle_val=0.0),
        )
        _write_asset_with_meta(
            assets_dir / "Replaced.anim",
            guids["clip_repl"],
            _make_sample_anim_yaml(
                "Replaced",
                toggle_path="Coat",
                toggle_val=1.0,
                shape_mesh="Body",
                shape_name="Happy",
                shape_val=80.0,
                mat_path="Body",
                mat_prop="_MainColor.r",
                mat_val=0.75,
                mat_swap_guid=guids["mat_alt"],
                muscle_name="Left Index 1 Stretched",
                param_curve_name="DrivenParam",
                pos_path="Prop",
                curved_slopes=True,
            ),
        )
        _write_asset_with_meta(
            assets_dir / "Empty.anim",
            guids["clip_empty"],
            _make_sample_anim_yaml("Empty"),
        )
        _write_asset_with_meta(
            assets_dir / "Base.controller",
            guids["base_ctrl"],
            "%YAML 1.1\n"
            "--- !u!91 &9100000\nAnimatorController:\n"
            "  m_Name: BaseCtrl\n"
            "  m_AnimatorParameters:\n"
            "  - {m_Name: DrivenParam, m_Type: 1, m_DefaultFloat: 0.2}\n"
            "  - {m_Name: ModeIdx, m_Type: 3, m_DefaultInt: 2}\n"
            "  - {m_Name: ToggleFlag, m_Type: 4, m_DefaultBool: 0}\n"
            "  - {m_Name: DirectWeight, m_Type: 1, m_DefaultFloat: 1}\n"
            "  m_AnimatorLayers:\n"
            "  - serializedVersion: 5\n"
            "    m_Name: MainLayer\n"
            "    m_StateMachine: {fileID: 1107001}\n"
            "    m_Mask: {fileID: 0}\n"
            "    m_BlendingMode: 0\n"
            "    m_SyncedLayerIndex: -1\n"
            "    m_DefaultWeight: 0\n"
            "  - serializedVersion: 5\n"
            "    m_Name: DirectTreeLayer\n"
            "    m_StateMachine: {fileID: 1107010}\n"
            "    m_Mask: {fileID: 0}\n"
            "    m_BlendingMode: 0\n"
            "    m_SyncedLayerIndex: -1\n"
            "    m_DefaultWeight: 0.6\n"
            "--- !u!1107 &1107001\nAnimatorStateMachine:\n"
            "  m_Name: MainLayer\n"
            "  m_ChildStates:\n"
            "  - m_State: {fileID: 1102001}\n"
            "  - m_State: {fileID: 1102002}\n"
            "  m_ChildStateMachines:\n"
            "  - m_StateMachine: {fileID: 1107002}\n"
            "  m_AnyStateTransitions:\n"
            "  - {fileID: 1101001}\n"
            "  m_EntryTransitions:\n"
            "  - {fileID: 1109001}\n"
            "  m_StateMachineTransitions:\n"
            "  - first: {fileID: 1107002}\n"
            "    second:\n"
            "    - {fileID: 1109002}\n"
            "  m_DefaultState: {fileID: 1102001}\n"
            "--- !u!1107 &1107002\nAnimatorStateMachine:\n"
            "  m_Name: SubGroup\n"
            "  m_ChildStates:\n"
            "  - m_State: {fileID: 1102003}\n"
            "  m_DefaultState: {fileID: 1102003}\n"
            "--- !u!1102 &1102001\nAnimatorState:\n"
            "  m_Name: StateActive\n"
            f"  m_Motion: {{fileID: 7400000, guid: {guids['clip_orig']}, type: 2}}\n"
            "  m_WriteDefaultValues: 0\n"
            "  m_TimeParameter: DrivenParam\n"
            "  m_TimeParameterActive: 1\n"
            "  m_Transitions:\n"
            "  - {fileID: 1101002}\n"
            "  m_StateMachineBehaviours:\n"
            "  - {fileID: 114001}\n"
            "  - {fileID: 114002}\n"
            "  - {fileID: 114003}\n"
            "  - {fileID: 114004}\n"
            "--- !u!1102 &1102002\nAnimatorState:\n"
            "  m_Name: StateEmptyTrap\n"
            f"  m_Motion: {{fileID: 7400000, guid: {guids['clip_empty']}, type: 2}}\n"
            "  m_WriteDefaultValues: 0\n"
            "--- !u!1102 &1102003\nAnimatorState:\n"
            "  m_Name: SubState\n"
            "  m_Motion: {fileID: 0}\n"
            "  m_WriteDefaultValues: 0\n"
            "--- !u!1101 &1101001\nAnimatorStateTransition:\n"
            "  m_DstState: {fileID: 1102002}\n"
            "  m_Conditions:\n"
            "  - {m_ConditionMode: 1, m_ConditionEvent: ToggleFlag, m_EventTreshold: 0}\n"
            "  m_HasExitTime: 0\n"
            "  m_TransitionDuration: 0.15\n"
            "--- !u!1101 &1101002\nAnimatorStateTransition:\n"
            "  m_DstStateMachine: {fileID: 1107002}\n"
            "  m_Conditions:\n"
            "  - {m_ConditionMode: 6, m_ConditionEvent: ModeIdx, m_EventTreshold: 2}\n"
            "  m_HasExitTime: 1\n"
            "  m_ExitTime: 0.9\n"
            "--- !u!1109 &1109001\nAnimatorTransition:\n"
            "  m_DstState: {fileID: 1102001}\n"
            "  m_Conditions:\n"
            "  - {m_ConditionMode: 3, m_ConditionEvent: DrivenParam, m_EventTreshold: 0.1}\n"
            "--- !u!1109 &1109002\nAnimatorTransition:\n"
            "  m_IsExit: 1\n"
            "  m_Conditions: []\n"
            "--- !u!114 &114001\nMonoBehaviour:\n"
            "  m_Enabled: 1\n"
            "  m_Script: {fileID: -706344726, guid: 67cc4cb7839cd3741b63733d5adf0442, type: 3}\n"
            "  localOnly: 1\n"
            "  parameters:\n"
            "  - {type: 0, name: DrivenParam, value: 1}\n"
            "  - {type: 3, name: ModeIdx, source: DrivenParam, convertRange: 1, sourceMin: 0, sourceMax: 1, destMin: 0, destMax: 5}\n"
            "--- !u!114 &114002\nMonoBehaviour:\n"
            "  m_Enabled: 1\n"
            "  m_Script: {fileID: 292304312, guid: 661092b4961be7145bfbe56e1e62337b, type: 3}\n"
            "  trackingEyes: 2\n"
            "  trackingHead: 1\n"
            "--- !u!114 &114003\nMonoBehaviour:\n"
            "  m_Enabled: 1\n"
            "  m_Script: {fileID: -1936262289, guid: 67cc4cb7839cd3741b63733d5adf0442, type: 3}\n"
            "  playable: 1\n"
            "  layer: 1\n"
            "  goalWeight: 0.75\n"
            "  blendDuration: 0.2\n"
            "--- !u!114 &114004\nMonoBehaviour:\n"
            "  m_Enabled: 1\n"
            "  m_Script: {fileID: 141706016, guid: 67cc4cb7839cd3741b63733d5adf0442, type: 3}\n"
            "  enterPoseSpace: 1\n"
            "--- !u!1107 &1107010\nAnimatorStateMachine:\n"
            "  m_Name: DirectTreeLayer\n"
            "  m_ChildStates:\n"
            "  - m_State: {fileID: 1102010}\n"
            "  m_DefaultState: {fileID: 1102010}\n"
            "--- !u!1102 &1102010\nAnimatorState:\n"
            "  m_Name: DirectBlend\n"
            "  m_Motion: {fileID: 206001}\n"
            "  m_WriteDefaultValues: 1\n"
            "--- !u!206 &206001\nBlendTree:\n"
            "  m_Name: DirectRoot\n"
            "  m_BlendType: 4\n"
            "  m_BlendParameter: DrivenParam\n"
            "  m_Childs:\n"
            "  - m_Motion: {fileID: 206002}\n"
            "    m_DirectBlendParameter: DirectWeight\n"
            "    m_TimeScale: 1\n"
            "--- !u!206 &206002\nBlendTree:\n"
            "  m_Name: Sub2D\n"
            "  m_BlendType: 2\n"
            "  m_BlendParameter: DrivenParam\n"
            "  m_BlendParameterY: DirectWeight\n"
            "  m_Childs:\n"
            f"  - m_Motion: {{fileID: 7400000, guid: {guids['clip_orig']}, type: 2}}\n"
            "    m_Position: {x: 0.5, y: -0.5}\n",
        )
        override_path = _write_asset_with_meta(
            assets_dir / "Custom.overrideController",
            guids["override_ctrl"],
            "%YAML 1.1\n"
            "--- !u!221 &22100000\nAnimatorOverrideController:\n"
            "  m_Name: CustomOverride\n"
            f"  m_Controller: {{fileID: 9100000, guid: {guids['base_ctrl']}, type: 2}}\n"
            "  m_Clips:\n"
            f"  - m_OriginalClip: {{fileID: 7400000, guid: {guids['clip_orig']}, type: 2}}\n"
            f"    m_OverrideClip: {{fileID: 7400000, guid: {guids['clip_repl']}, type: 2}}\n",
        )

        resolver = base_yaml.make_guid_resolver(override_path, extra_suffixes=(".mat.meta",))
        clip_reg: Dict[str, dict] = {}
        params, layers, _mask0 = ctrl_layer.extract_controller_layers(
            override_path,
            resolver,
            clip_registry=clip_reg,
            path_prefix="Outfit",
            layer_offset=3,
            target_slot="fx",
            project_root=proj_root,
        )

        layer_main = layers[0]
        layer_direct = layers[1]
        states_by_name = {state_item["name"]: state_item for state_item in layer_main["states"]}
        state_active = states_by_name["StateActive"]
        state_empty = states_by_name["StateEmptyTrap"]
        state_sub = states_by_name["SubState"]
        repl_clip = clip_reg[state_active["motion"]["clip_id"]]
        behavs_by_kind = {behav["kind"]: behav for behav in state_active["behaviours"]}
        direct_motion = layer_direct["states"][0]["motion"]

        checks_ok = (
            len(params) == 4
            and layer_main["index"] == 3
            and layer_main["default_weight"] == 1.0
            and layer_direct["index"] == 4
            and layer_direct["default_weight"] == 0.6
            and state_active["write_default_values"] is False
            and state_active["effective_write_defaults"] is False
            and state_empty["write_default_values"] is False
            and state_empty["effective_write_defaults"] is True
            and state_sub["effective_write_defaults"] is True
            and state_active["time_parameter_active"] is True
            and state_active["time_parameter"] == "DrivenParam"
            and len(layer_main["sub_machines"]) == 2
            and len(layer_main["sub_machines"][layer_main["root_machine_id"]]["state_machine_transitions"]) == 1
            and repl_clip["name"] == "Replaced"
            and repl_clip["object_toggles"][0]["path"] == "Outfit/Coat"
            and len(repl_clip["object_toggles"][0]["keys"]) == 1
            and repl_clip["blendshapes"][0]["shape"] == "Happy"
            and len(repl_clip["blendshapes"][0]["keys"][0]) == 4
            and repl_clip["material_properties"][0]["property"] == "_MainColor.r"
            and repl_clip["material_swaps"][0]["keys"][0]["asset_path"] == "Assets/Alt.mat"
            and repl_clip["humanoid_muscles"][0]["muscle"] == "Left Index 1 Stretched"
            and repl_clip["animator_params"][0]["parameter"] == "DrivenParam"
            and len(repl_clip["transform_curves"][0]["keys"]) == 3
            and behavs_by_kind["parameter_driver"]["parameters"][1]["change_type"] == "copy"
            and behavs_by_kind["tracking_control"]["channels"]["eyes"] == "animation"
            and behavs_by_kind["animator_layer_control"]["layer_index"] == 4
            and behavs_by_kind["temporary_pose_space"]["runtime_policy"] == "noop"
            and direct_motion["blend_type"] == "direct"
            and direct_motion["children"][0]["motion"]["blend_type"] == "2d_freeform_directional"
            and ctrl_layer.is_write_defaults_required_layer(layer_direct) is True
        )
        return print_status_result(
            "OverrideController, sub-state-machines, BlendTrees, WD-Off empty trap, legacy behaviours & compact clips",
            checks_ok,
            f"clip={repl_clip['name']} behavs={sorted(behavs_by_kind.keys())} keys_collapsed={len(repl_clip['object_toggles'][0]['keys'])}",
        )


def _check_modular_avatar_and_menu_pagination(print_status_result) -> bool:
    """Verify PrefabInstance overrides, MA Merge Animator/BlendTree/Parameters/Menu, cycle guard, and 8-sector pagination."""
    import animator_manifest_layer as manifest_layer
    import animator_menu_layer as menu_layer

    guids = {
        "fx_base": "33333333333333333333333333333301",
        "fx_pre": "33333333333333333333333333333302",
        "fx_post": "33333333333333333333333333333303",
        "fx_inactive": "33333333333333333333333333333304",
        "bt_asset": "33333333333333333333333333333305",
        "clip_base": "33333333333333333333333333333306",
        "clip_gimmick": "33333333333333333333333333333307",
        "exp_params": "33333333333333333333333333333308",
        "menu_root": "33333333333333333333333333333309",
        "menu_sub": "33333333333333333333333333333310",
        "menu_orphan": "33333333333333333333333333333311",
        "menu_addon": "33333333333333333333333333333312",
        "prefab_active": "33333333333333333333333333333313",
        "prefab_inactive": "33333333333333333333333333333314",
        "icon_png": "33333333333333333333333333333315",
    }

    with tempfile.TemporaryDirectory(prefix="vrc2gtav_anim_ma_") as tmp_dir:
        proj_root = Path(tmp_dir) / "UnityProj"
        assets_dir = proj_root / "Assets"
        out_manifest = Path(tmp_dir) / "out" / "manifest.json"
        out_icons = Path(tmp_dir) / "out" / "icons"

        # Tiny valid 1x1 PNG icon
        from PIL import Image

        icon_file = assets_dir / "Icons" / "star.png"
        icon_file.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (320, 320), (255, 128, 0, 255)).save(icon_file, format="PNG")
        Path(f"{icon_file}.meta").write_text(f"fileFormatVersion: 2\nguid: {guids['icon_png']}\n", encoding="utf-8")

        _write_asset_with_meta(
            assets_dir / "Clips" / "BaseClip.anim",
            guids["clip_base"],
            _make_sample_anim_yaml("BaseClip", toggle_path="Body", toggle_val=1.0),
        )
        _write_asset_with_meta(
            assets_dir / "Clips" / "Gimmick.anim",
            guids["clip_gimmick"],
            _make_sample_anim_yaml("Gimmick", toggle_path="PropMesh", toggle_val=1.0),
        )

        def _ctrl_yaml(ctrl_name: str, param_name: str, clip_guid: str, write_def: int, layer_ctrl_idx: int = -1) -> str:
            behav_ref = "  m_StateMachineBehaviours:\n  - {fileID: 114900}\n" if layer_ctrl_idx >= 0 else ""
            behav_doc = (
                "--- !u!114 &114900\nMonoBehaviour:\n"
                "  m_Enabled: 1\n"
                "  m_Script: {fileID: -1936262289, guid: 67cc4cb7839cd3741b63733d5adf0442, type: 3}\n"
                "  playable: 1\n"
                f"  layer: {layer_ctrl_idx}\n"
                "  goalWeight: 1\n"
                "  blendDuration: 0\n"
                if layer_ctrl_idx >= 0
                else ""
            )
            return (
                "%YAML 1.1\n--- !u!91 &9100000\nAnimatorController:\n"
                f"  m_Name: {ctrl_name}\n"
                "  m_AnimatorParameters:\n"
                f"  - {{m_Name: {param_name}, m_Type: 4, m_DefaultBool: 0}}\n"
                "  m_AnimatorLayers:\n"
                "  - serializedVersion: 5\n"
                f"    m_Name: {ctrl_name}_L0\n"
                "    m_StateMachine: {fileID: 1107001}\n"
                "    m_Mask: {fileID: 0}\n"
                "    m_BlendingMode: 0\n"
                "    m_SyncedLayerIndex: -1\n"
                "    m_DefaultWeight: 1\n"
                "--- !u!1107 &1107001\nAnimatorStateMachine:\n"
                f"  m_Name: {ctrl_name}_L0\n"
                "  m_ChildStates:\n"
                "  - m_State: {fileID: 1102001}\n"
                "  m_DefaultState: {fileID: 1102001}\n"
                "--- !u!1102 &1102001\nAnimatorState:\n"
                f"  m_Name: {ctrl_name}_State\n"
                f"  m_Motion: {{fileID: 7400000, guid: {clip_guid}, type: 2}}\n"
                f"  m_WriteDefaultValues: {write_def}\n"
                f"{behav_ref}"
                f"{behav_doc}"
            )

        # Uniform WD-Off base FX controller; pre-merge (priority -5) and post-merge (priority 5) both WD-On with matchAvatarWriteDefaults=1
        _write_asset_with_meta(assets_dir / "FX_Base.controller", guids["fx_base"], _ctrl_yaml("FX_Base", "BaseParam", guids["clip_base"], 0, layer_ctrl_idx=0))
        _write_asset_with_meta(assets_dir / "FX_Pre.controller", guids["fx_pre"], _ctrl_yaml("FX_Pre", "PreParam", guids["clip_gimmick"], 1, layer_ctrl_idx=0))
        _write_asset_with_meta(assets_dir / "FX_Post.controller", guids["fx_post"], _ctrl_yaml("FX_Post", "LocalParam", guids["clip_gimmick"], 1, layer_ctrl_idx=0))
        _write_asset_with_meta(assets_dir / "FX_Inactive.controller", guids["fx_inactive"], _ctrl_yaml("FX_Inactive", "DeadParam", guids["clip_gimmick"], 1))
        _write_asset_with_meta(
            assets_dir / "MergeTree.asset",
            guids["bt_asset"],
            "%YAML 1.1\n--- !u!206 &20600000\nBlendTree:\n"
            "  m_Name: SmoothTree\n"
            "  m_BlendType: 0\n"
            "  m_BlendParameter: RadialVal\n"
            "  m_Childs:\n"
            f"  - m_Motion: {{fileID: 7400000, guid: {guids['clip_gimmick']}, type: 2}}\n"
            "    m_Threshold: 0\n",
        )
        _write_asset_with_meta(
            assets_dir / "ExpParams.asset",
            guids["exp_params"],
            "%YAML 1.1\n--- !u!114 &11400000\nMonoBehaviour:\n"
            "  parameters:\n"
            "  - {name: BaseParam, valueType: 2, saved: 1, defaultValue: 1, networkSynced: 1}\n"
            "  - {name: RadialVal, valueType: 1, saved: 1, defaultValue: 0.5, networkSynced: 1}\n",
        )
        # Menu assets: root has 6 controls including Toggle with ORPHAN subMenu, 2-axis, 4-axis, radial, button, sub_menu (with cycle back to root!)
        _write_asset_with_meta(
            assets_dir / "OrphanMenu.asset",
            guids["menu_orphan"],
            "%YAML 1.1\n--- !u!114 &11400000\nMonoBehaviour:\n"
            "  m_Name: ShouldNeverLoad\n"
            "  controls:\n"
            "  - name: GhostItem\n"
            "    type: 102\n"
            "    value: 1\n"
            "    parameter:\n"
            "      name: GhostParam\n",
        )
        _write_asset_with_meta(
            assets_dir / "SubMenu.asset",
            guids["menu_sub"],
            "%YAML 1.1\n--- !u!114 &11400000\nMonoBehaviour:\n"
            "  m_Name: CycleSub\n"
            "  controls:\n"
            "  - name: BackCycle\n"
            "    type: 103\n"
            f"    subMenu: {{fileID: 11400000, guid: {guids['menu_root']}, type: 2}}\n",
        )
        _write_asset_with_meta(
            assets_dir / "AddonMenu.asset",
            guids["menu_addon"],
            "%YAML 1.1\n--- !u!114 &11400000\nMonoBehaviour:\n"
            "  m_Name: AddonMenu\n"
            "  controls:\n"
            "  - name: Addon1\n"
            "    type: 102\n"
            "    value: 1\n"
            "    parameter:\n"
            "      name: LocalParam\n"
            "  - name: Addon2\n"
            "    type: 102\n"
            "    value: 1\n"
            "    parameter:\n"
            "      name: InternalFlag\n"
            "  - name: Addon3\n"
            "    type: 102\n"
            "    value: 1\n"
            "    parameter:\n"
            "      name: ExtraA\n"
            "  - name: Addon4\n"
            "    type: 102\n"
            "    value: 1\n"
            "    parameter:\n"
            "      name: ExtraB\n",
        )
        _write_asset_with_meta(
            assets_dir / "RootMenu.asset",
            guids["menu_root"],
            "%YAML 1.1\n--- !u!114 &11400000\nMonoBehaviour:\n"
            "  m_Name: MainWheel\n"
            "  controls:\n"
            "  - name: ToggleWithOrphan\n"
            "    type: 102\n"
            "    value: 1\n"
            f"    icon: {{fileID: 2800000, guid: {guids['icon_png']}, type: 3}}\n"
            "    parameter:\n"
            "      name: BaseParam\n"
            f"    subMenu: {{fileID: 11400000, guid: {guids['menu_orphan']}, type: 2}}\n"
            "    subParameters:\n"
            "    - name: DroppedSub\n"
            "  - name: PressBtn\n"
            "    type: 101\n"
            "    value: 1\n"
            "    parameter:\n"
            "      name: BaseParam\n"
            "  - name: SubFolder\n"
            "    type: 103\n"
            f"    subMenu: {{fileID: 11400000, guid: {guids['menu_sub']}, type: 2}}\n"
            "  - name: Puppet2D\n"
            "    type: 201\n"
            "    parameter:\n"
            "      name: BaseParam\n"
            "    subParameters:\n"
            "    - name: AxisX\n"
            "    - name: AxisY\n"
            "    - name: IgnoredThird\n"
            "    labels:\n"
            "    - name: Up\n"
            "    - name: Right\n"
            "  - name: Puppet4D\n"
            "    type: 202\n"
            "    subParameters:\n"
            "    - name: DirUp\n"
            "    - name: DirRight\n"
            "    - name: DirDown\n"
            "    - name: DirLeft\n"
            "  - name: RadialCtrl\n"
            "    type: 203\n"
            "    subParameters:\n"
            "    - name: RadialVal\n"
            "    - name: IgnoredSecond\n",
        )

        # Active Prefab with MA Parameters (remapTo + internalParameter + isPrefix), MA Merge Animator (post, Relative), MA Menu Installer -> Root, and MA Menu Item (Children)
        _write_asset_with_meta(
            assets_dir / "Prefabs" / "GimmickActive.prefab",
            guids["prefab_active"],
            "%YAML 1.1\n"
            "--- !u!1 &500\nGameObject:\n"
            "  m_Name: GimmickRoot\n"
            "  m_IsActive: 1\n"
            "--- !u!4 &501\nTransform:\n"
            "  m_GameObject: {fileID: 500}\n"
            "  m_Father: {fileID: 0}\n"
            "  m_Children:\n"
            "  - {fileID: 511}\n"
            "--- !u!114 &502\nMonoBehaviour:\n"
            "  m_GameObject: {fileID: 500}\n"
            "  m_Enabled: 1\n"
            f"  m_Script: {{fileID: 11500000, guid: {manifest_layer.MA_PARAMETERS_GUID}, type: 3}}\n"
            "  parameters:\n"
            "  - {nameOrPrefix: LocalParam, remapTo: RemappedParam, internalParameter: 0, isPrefix: 0, syncType: 3, saved: 1, defaultValue: 1, hasExplicitDefaultValue: 1}\n"
            "  - {nameOrPrefix: InternalFlag, remapTo: '', internalParameter: 1, isPrefix: 0, syncType: 3, saved: 0, defaultValue: 0}\n"
            "  - {nameOrPrefix: TailPB, remapTo: SkirtPB, internalParameter: 0, isPrefix: 1, syncType: 0}\n"
            "--- !u!114 &503\nMonoBehaviour:\n"
            "  m_GameObject: {fileID: 500}\n"
            "  m_Enabled: 1\n"
            f"  m_Script: {{fileID: 11500000, guid: {manifest_layer.MA_MERGE_ANIMATOR_GUID}, type: 3}}\n"
            "  layerType: 5\n"
            f"  animator: {{fileID: 9100000, guid: {guids['fx_post']}, type: 2}}\n"
            "  pathMode: 0\n"
            "  layerPriority: 5\n"
            "  mergeAnimatorMode: 0\n"
            "  matchAvatarWriteDefaults: 1\n"
            "--- !u!114 &504\nMonoBehaviour:\n"
            "  m_GameObject: {fileID: 500}\n"
            "  m_Enabled: 1\n"
            f"  m_Script: {{fileID: 11500000, guid: {menu_layer.MA_MENU_INSTALLER_GUID}, type: 3}}\n"
            f"  menuToAppend: {{fileID: 11400000, guid: {guids['menu_addon']}, type: 2}}\n"
            "  installTargetMenu: {fileID: 0}\n"
            "--- !u!1 &510\nGameObject:\n"
            "  m_Name: ChildMenuFolder\n"
            "  m_IsActive: 1\n"
            "--- !u!4 &511\nTransform:\n"
            "  m_GameObject: {fileID: 510}\n"
            "  m_Father: {fileID: 501}\n"
            "  m_Children:\n"
            "  - {fileID: 521}\n"
            "--- !u!114 &512\nMonoBehaviour:\n"
            "  m_GameObject: {fileID: 510}\n"
            "  m_Enabled: 1\n"
            f"  m_Script: {{fileID: 11500000, guid: {menu_layer.MA_MENU_INSTALLER_GUID}, type: 3}}\n"
            f"  installTargetMenu: {{fileID: 11400000, guid: {guids['menu_sub']}, type: 2}}\n"
            "--- !u!114 &513\nMonoBehaviour:\n"
            "  m_GameObject: {fileID: 510}\n"
            "  m_Enabled: 1\n"
            f"  m_Script: {{fileID: 11500000, guid: {menu_layer.MA_MENU_ITEM_GUID}, type: 3}}\n"
            "  label: AutoFolder\n"
            "  MenuSource: 1\n"
            "  Control:\n"
            "    type: 103\n"
            "--- !u!1 &520\nGameObject:\n"
            "  m_Name: AutoChoiceA\n"
            "  m_IsActive: 1\n"
            "--- !u!4 &521\nTransform:\n"
            "  m_GameObject: {fileID: 520}\n"
            "  m_Father: {fileID: 511}\n"
            "  m_Children: []\n"
            "--- !u!114 &522\nMonoBehaviour:\n"
            "  m_GameObject: {fileID: 520}\n"
            "  m_Enabled: 1\n"
            f"  m_Script: {{fileID: 11500000, guid: {menu_layer.MA_MENU_ITEM_GUID}, type: 3}}\n"
            "  label: AutoOpt1\n"
            "  automaticValue: 1\n"
            "  isDefault: 0\n"
            "  isSaved: 1\n"
            "  isSynced: 1\n"
            "  Control:\n"
            "    type: 102\n"
            "    parameter: {name: ImplicitAuto}\n",
        )

        # Inactive Prefab (deactivated via m_Modifications m_IsActive: 0 in scene) -> must be ignored!
        _write_asset_with_meta(
            assets_dir / "Prefabs" / "GimmickInactive.prefab",
            guids["prefab_inactive"],
            "%YAML 1.1\n"
            "--- !u!1 &600\nGameObject:\n"
            "  m_Name: DisabledGimmick\n"
            "  m_IsActive: 1\n"
            "--- !u!4 &601\nTransform:\n"
            "  m_GameObject: {fileID: 600}\n"
            "  m_Father: {fileID: 0}\n"
            "  m_Children: []\n"
            "--- !u!114 &602\nMonoBehaviour:\n"
            "  m_GameObject: {fileID: 600}\n"
            "  m_Enabled: 1\n"
            f"  m_Script: {{fileID: 11500000, guid: {manifest_layer.MA_MERGE_ANIMATOR_GUID}, type: 3}}\n"
            "  layerType: 5\n"
            f"  animator: {{fileID: 9100000, guid: {guids['fx_inactive']}, type: 2}}\n",
        )

        # Scene with Avatar, negative-priority pre-merge, MA Merge BlendTree, active PrefabInstance, inactive PrefabInstance, and scene child added inside stripped Transform!
        scene_path = assets_dir / "MA_Test.unity"
        scene_path.write_text(
            "%YAML 1.1\n"
            "--- !u!1 &100\nGameObject:\n"
            "  m_Name: TestAvatar\n"
            "  m_IsActive: 1\n"
            "--- !u!4 &101\nTransform:\n"
            "  m_GameObject: {fileID: 100}\n"
            "  m_Father: {fileID: 0}\n"
            "  m_Children:\n"
            "  - {fileID: 700}\n"
            "  - {fileID: 301}\n"
            "  - {fileID: 701}\n"
            "--- !u!114 &102\nMonoBehaviour:\n"
            "  m_GameObject: {fileID: 100}\n"
            "  m_Enabled: 1\n"
            "  customizeAnimationLayers: 1\n"
            "  customExpressions: 1\n"
            f"  expressionsMenu: {{fileID: 11400000, guid: {guids['menu_root']}, type: 2}}\n"
            f"  expressionParameters: {{fileID: 11400000, guid: {guids['exp_params']}, type: 2}}\n"
            "  baseAnimationLayers:\n"
            f"  - type: 5\n    isDefault: 0\n    animatorController: {{fileID: 9100000, guid: {guids['fx_base']}, type: 2}}\n    mask: {{fileID: 0}}\n"
            "--- !u!1 &300\nGameObject:\n"
            "  m_Name: PreAndTree\n"
            "  m_IsActive: 1\n"
            "--- !u!4 &301\nTransform:\n"
            "  m_GameObject: {fileID: 300}\n"
            "  m_Father: {fileID: 101}\n"
            "  m_Children: []\n"
            "--- !u!114 &302\nMonoBehaviour:\n"
            "  m_GameObject: {fileID: 300}\n"
            "  m_Enabled: 1\n"
            f"  m_Script: {{fileID: 11500000, guid: {manifest_layer.MA_MERGE_ANIMATOR_GUID}, type: 3}}\n"
            "  layerType: 5\n"
            f"  animator: {{fileID: 9100000, guid: {guids['fx_pre']}, type: 2}}\n"
            "  pathMode: 1\n"
            "  layerPriority: -5\n"
            "  mergeAnimatorMode: 0\n"
            "  matchAvatarWriteDefaults: 1\n"
            "--- !u!114 &303\nMonoBehaviour:\n"
            "  m_GameObject: {fileID: 300}\n"
            "  m_Enabled: 1\n"
            f"  m_Script: {{fileID: 11500000, guid: {manifest_layer.MA_MERGE_BLENDTREE_GUID}, type: 3}}\n"
            f"  BlendTree: {{fileID: 20600000, guid: {guids['bt_asset']}, type: 2}}\n"
            "  PathMode: 0\n"
            "--- !u!4 &700 stripped\nTransform:\n"
            f"  m_CorrespondingSourceObject: {{fileID: 501, guid: {guids['prefab_active']}, type: 3}}\n"
            "  m_PrefabInstance: {fileID: 800}\n"
            "--- !u!1001 &800\nPrefabInstance:\n"
            "  m_Modification:\n"
            "    m_TransformParent: {fileID: 101}\n"
            "    m_Modifications: []\n"
            "    m_RemovedComponents: []\n"
            "    m_RemovedGameObjects: []\n"
            f"  m_SourcePrefab: {{fileID: 100100000, guid: {guids['prefab_active']}, type: 3}}\n"
            "--- !u!4 &701 stripped\nTransform:\n"
            f"  m_CorrespondingSourceObject: {{fileID: 601, guid: {guids['prefab_inactive']}, type: 3}}\n"
            "  m_PrefabInstance: {fileID: 801}\n"
            "--- !u!1001 &801\nPrefabInstance:\n"
            "  m_Modification:\n"
            "    m_TransformParent: {fileID: 101}\n"
            "    m_Modifications:\n"
            f"    - target: {{fileID: 600, guid: {guids['prefab_inactive']}, type: 3}}\n"
            "      propertyPath: m_IsActive\n"
            "      value: 0\n"
            "      objectReference: {fileID: 0}\n"
            "    m_RemovedComponents: []\n"
            "    m_RemovedGameObjects: []\n"
            f"  m_SourcePrefab: {{fileID: 100100000, guid: {guids['prefab_inactive']}, type: 3}}\n",
            encoding="utf-8",
        )

        # Exercise atomic compact writer + icon export + CLI
        manifest = manifest_layer.write_avatar_animator_manifest(
            scene_path,
            out_manifest,
            avatar_name="TestAvatar",
            icons_output_dir=out_icons,
        )
        raw_json = out_manifest.read_text(encoding="utf-8")
        effect_layers = manifest["playable_layers"]["fx"]["layers"]
        menus = manifest["menus"]["nodes"]
        root_page = menus[manifest["menus"]["root_menu_id"]]
        params_by_name = {item["name"]: item for item in manifest["parameters"]}

        # Verify CLI invocation with --pretty and --lang pt
        cli_out = Path(tmp_dir) / "out" / "cli_pretty.json"
        stdout_buf = io.StringIO()
        with redirect_stdout(stdout_buf):
            exit_code = manifest_layer.main(
                [
                    "--source",
                    str(scene_path),
                    "--avatar-name",
                    "TestAvatar",
                    "--output",
                    str(cli_out),
                    "--pretty",
                    "--lang",
                    "pt",
                ]
            )

        # Verify exported icon resized <= 256x256
        exported_icon_rel = root_page["controls"][0]["icon_exported"]
        exported_icon_path = out_icons / Path(exported_icon_rel).name if exported_icon_rel else None
        icon_ok = False
        if exported_icon_path and exported_icon_path.is_file():
            with Image.open(exported_icon_path) as check_img:
                icon_ok = check_img.width <= 256 and check_img.height <= 256

        # Verify menu pagination (6 root + 4 addon = 10 controls -> page 1 has 7 + More, page 2 has 3)
        more_ctrl = root_page["controls"][-1]
        page2 = menus.get(more_ctrl["sub_menu_id"], {})
        max_sectors_used = max(len(page["controls"]) for page in menus.values())

        # Verify remapped & internal parameters inside addon menu controls
        all_controls = [ctrl for page in menus.values() for ctrl in page["controls"]]
        addon1 = next((ctrl for ctrl in all_controls if ctrl["name"] == "Addon1"), {})
        addon2 = next((ctrl for ctrl in all_controls if ctrl["name"] == "Addon2"), {})
        toggle_ctrl = root_page["controls"][0]
        puppet2d = next((ctrl for ctrl in all_controls if ctrl["name"] == "Puppet2D"), {})
        radial_ctrl = next((ctrl for ctrl in all_controls if ctrl["name"] == "RadialCtrl"), {})

        # Verify FX layer order: Pre (-5) -> Base (0) -> Post (+5) -> MergeBlendTree
        layer_names = [layer["name"] for layer in effect_layers]
        base_layer_ctrl_idx = effect_layers[1]["states"][0]["behaviours"][0]["layer_index"]
        post_layer_ctrl_idx = effect_layers[2]["states"][0]["behaviours"][0]["layer_index"]
        post_clip_id = effect_layers[2]["states"][0]["motion"]["clip_id"]
        pre_clip_id = effect_layers[0]["states"][0]["motion"]["clip_id"]

        # Verify portability: zero absolute host paths in serialized manifest
        portable_ok = (
            str(tmp_dir).replace("\\", "/") not in raw_json.replace("\\", "/")
            and ":/" not in raw_json
            and ":\\" not in raw_json
            and "/mnt/" not in raw_json
            and "\n" not in raw_json
        )

        checks_ok = (
            layer_names == ["FX_Pre_L0", "FX_Base_L0", "FX_Post_L0", "PreAndTree"]
            and "FX_Inactive_L0" not in layer_names
            and base_layer_ctrl_idx == 1
            and post_layer_ctrl_idx == 2
            and effect_layers[0]["states"][0]["write_default_values"] is False
            and effect_layers[0]["states"][0]["effective_write_defaults"] is False
            and effect_layers[2]["states"][0]["write_default_values"] is False
            and effect_layers[2]["states"][0]["effective_write_defaults"] is False
            and effect_layers[3]["states"][0]["write_default_values"] is True
            and manifest["clips"][pre_clip_id]["object_toggles"][0]["path"] == "PropMesh"
            and manifest["clips"][post_clip_id]["object_toggles"][0]["path"] == "GimmickRoot/PropMesh"
            and "RemappedParam" in params_by_name
            and "ImplicitAuto" in params_by_name
            and "GhostParam" not in params_by_name
            and "DeadParam" not in params_by_name
            and addon1.get("parameter") == "RemappedParam"
            and str(addon2.get("parameter", "")).startswith("InternalFlag$")
            and toggle_ctrl.get("sub_menu_id") is None
            and toggle_ctrl.get("sub_parameters") == []
            and puppet2d.get("sub_parameters") == ["AxisX", "AxisY"]
            and radial_ctrl.get("sub_parameters") == ["RadialVal"]
            and len(root_page["controls"]) == 8
            and more_ctrl.get("is_pagination_more") is True
            and len(page2.get("controls", [])) == 3
            and max_sectors_used <= 8
            and any("Cyclic VRCExpressionsMenu" in warn for warn in manifest["warnings"])
            and icon_ok
            and portable_ok
            and exit_code == 0
            and cli_out.is_file()
            and "\n" in cli_out.read_text(encoding="utf-8")
            and not out_manifest.with_suffix(".json.tmp").exists()
        )
        return print_status_result(
            "Modular Avatar (PrefabInstance, Merge Animator +/-priority, matchWD, BlendTree, Params, Menu 8-sector, CLI)",
            checks_ok,
            f"layers={layer_names} max_sectors={max_sectors_used} portable={portable_ok} icon={icon_ok}",
        )


def _check_replace_mode_menu_group_and_prefix_remap(print_status_result) -> bool:
    """Verify MA Merge Animator Replace mode, MA Menu Group, isPrefix PhysBone remap, and stripped-Transform child."""
    import animator_manifest_layer as manifest_layer
    import animator_menu_layer as menu_layer

    guids = {
        "desc_ctrl": "44444444444444444444444444444401",
        "repl_ctrl": "44444444444444444444444444444402",
        "clip_item": "44444444444444444444444444444403",
        "base_prefab": "44444444444444444444444444444404",
    }
    with tempfile.TemporaryDirectory(prefix="vrc2gtav_anim_repl_") as tmp_dir:
        proj_root = Path(tmp_dir) / "UnityProj"
        assets_dir = proj_root / "Assets"
        _write_asset_with_meta(
            assets_dir / "Clips" / "TailWag.anim",
            guids["clip_item"],
            _make_sample_anim_yaml("TailWag", toggle_path="Tail", toggle_val=1.0),
        )
        _write_asset_with_meta(
            assets_dir / "DescFX.controller",
            guids["desc_ctrl"],
            "%YAML 1.1\n--- !u!91 &9100000\nAnimatorController:\n"
            "  m_Name: DescFX\n"
            "  m_AnimatorParameters: []\n"
            "  m_AnimatorLayers:\n"
            "  - serializedVersion: 5\n    m_Name: OldDescLayer\n    m_StateMachine: {fileID: 1107001}\n    m_DefaultWeight: 1\n"
            "--- !u!1107 &1107001\nAnimatorStateMachine:\n  m_Name: OldDescLayer\n  m_ChildStates:\n  - m_State: {fileID: 1102001}\n  m_DefaultState: {fileID: 1102001}\n"
            "--- !u!1102 &1102001\nAnimatorState:\n  m_Name: OldState\n  m_Motion: {fileID: 0}\n  m_WriteDefaultValues: 1\n",
        )
        _write_asset_with_meta(
            assets_dir / "ReplFX.controller",
            guids["repl_ctrl"],
            "%YAML 1.1\n--- !u!91 &9100000\nAnimatorController:\n"
            "  m_Name: ReplFX\n"
            "  m_AnimatorParameters:\n"
            "  - {m_Name: TailPB_IsGrabbed, m_Type: 4, m_DefaultBool: 0}\n"
            "  m_AnimatorLayers:\n"
            "  - serializedVersion: 5\n    m_Name: ReplacedLayer\n    m_StateMachine: {fileID: 1107001}\n    m_DefaultWeight: 1\n"
            "--- !u!1107 &1107001\nAnimatorStateMachine:\n"
            "  m_Name: ReplacedLayer\n"
            "  m_ChildStates:\n"
            "  - m_State: {fileID: 1102001}\n"
            "  m_AnyStateTransitions:\n"
            "  - {fileID: 1101001}\n"
            "  m_DefaultState: {fileID: 1102001}\n"
            "--- !u!1102 &1102001\nAnimatorState:\n"
            "  m_Name: WagState\n"
            f"  m_Motion: {{fileID: 7400000, guid: {guids['clip_item']}, type: 2}}\n"
            "  m_WriteDefaultValues: 1\n"
            "--- !u!1101 &1101001\nAnimatorStateTransition:\n"
            "  m_DstState: {fileID: 1102001}\n"
            "  m_Conditions:\n"
            "  - {m_ConditionMode: 1, m_ConditionEvent: TailPB_IsGrabbed, m_EventTreshold: 0}\n",
        )
        _write_asset_with_meta(
            assets_dir / "AvatarBase.prefab",
            guids["base_prefab"],
            "%YAML 1.1\n"
            "--- !u!1 &100\nGameObject:\n  m_Name: PrefabAvatar\n  m_IsActive: 1\n"
            "--- !u!4 &101\nTransform:\n  m_GameObject: {fileID: 100}\n  m_Father: {fileID: 0}\n  m_Children:\n  - {fileID: 111}\n"
            "--- !u!114 &102\nMonoBehaviour:\n  m_GameObject: {fileID: 100}\n  m_Enabled: 1\n  customizeAnimationLayers: 1\n  customExpressions: 0\n"
            "  baseAnimationLayers:\n"
            f"  - type: 5\n    isDefault: 0\n    animatorController: {{fileID: 9100000, guid: {guids['desc_ctrl']}, type: 2}}\n    mask: {{fileID: 0}}\n"
            "--- !u!1 &110\nGameObject:\n  m_Name: Armature\n  m_IsActive: 1\n"
            "--- !u!4 &111\nTransform:\n  m_GameObject: {fileID: 110}\n  m_Father: {fileID: 101}\n  m_Children: []\n",
        )
        scene_path = assets_dir / "PrefabRootScene.unity"
        scene_path.write_text(
            "%YAML 1.1\n"
            "--- !u!1001 &800\nPrefabInstance:\n"
            "  m_Modification:\n"
            "    m_TransformParent: {fileID: 0}\n"
            "    m_Modifications:\n"
            f"    - target: {{fileID: 100, guid: {guids['base_prefab']}, type: 3}}\n"
            "      propertyPath: m_Name\n"
            "      value: OverriddenAvatar\n"
            "      objectReference: {fileID: 0}\n"
            "    m_RemovedComponents: []\n"
            "    m_RemovedGameObjects: []\n"
            f"  m_SourcePrefab: {{fileID: 100100000, guid: {guids['base_prefab']}, type: 3}}\n"
            "--- !u!4 &711 stripped\nTransform:\n"
            f"  m_CorrespondingSourceObject: {{fileID: 111, guid: {guids['base_prefab']}, type: 3}}\n"
            "  m_PrefabInstance: {fileID: 800}\n"
            "--- !u!1 &900\nGameObject:\n  m_Name: TailAddon\n  m_IsActive: 1\n"
            "--- !u!4 &901\nTransform:\n  m_GameObject: {fileID: 900}\n  m_Father: {fileID: 711}\n  m_Children:\n  - {fileID: 911}\n"
            "--- !u!114 &902\nMonoBehaviour:\n  m_GameObject: {fileID: 900}\n  m_Enabled: 1\n"
            f"  m_Script: {{fileID: 11500000, guid: {manifest_layer.MA_PARAMETERS_GUID}, type: 3}}\n"
            "  parameters:\n"
            "  - {nameOrPrefix: TailPB, remapTo: FoxTailPB, internalParameter: 0, isPrefix: 1, syncType: 0}\n"
            "--- !u!114 &903\nMonoBehaviour:\n  m_GameObject: {fileID: 900}\n  m_Enabled: 1\n"
            f"  m_Script: {{fileID: 11500000, guid: {manifest_layer.MA_MERGE_ANIMATOR_GUID}, type: 3}}\n"
            "  layerType: 5\n"
            f"  animator: {{fileID: 9100000, guid: {guids['repl_ctrl']}, type: 2}}\n"
            "  pathMode: 0\n"
            "  mergeAnimatorMode: 1\n"
            "--- !u!114 &904\nMonoBehaviour:\n  m_GameObject: {fileID: 900}\n  m_Enabled: 1\n"
            f"  m_Script: {{fileID: 11500000, guid: {menu_layer.MA_MENU_INSTALLER_GUID}, type: 3}}\n"
            "--- !u!114 &905\nMonoBehaviour:\n  m_GameObject: {fileID: 900}\n  m_Enabled: 1\n"
            f"  m_Script: {{fileID: 11500000, guid: {menu_layer.MA_MENU_GROUP_GUID}, type: 3}}\n"
            "--- !u!1 &910\nGameObject:\n  m_Name: TailToggleItem\n  m_IsActive: 1\n"
            "--- !u!4 &911\nTransform:\n  m_GameObject: {fileID: 910}\n  m_Father: {fileID: 901}\n  m_Children: []\n"
            "--- !u!114 &912\nMonoBehaviour:\n  m_GameObject: {fileID: 910}\n  m_Enabled: 1\n"
            f"  m_Script: {{fileID: 11500000, guid: {menu_layer.MA_MENU_ITEM_GUID}, type: 3}}\n"
            "  label: WagTail\n"
            "  Control:\n"
            "    type: 102\n"
            "    parameter:\n"
            "      name: TailPB_IsGrabbed\n",
            encoding="utf-8",
        )

        manifest = manifest_layer.extract_avatar_animator_manifest(scene_path, avatar_name="OverriddenAvatar")
        effect_layers = manifest["playable_layers"]["fx"]["layers"]
        root_ctrls = manifest["menus"]["nodes"]["menu_root"]["controls"]
        any_cond = effect_layers[0]["any_state_transitions"][0]["conditions"][0]
        clip_obj = manifest["clips"][effect_layers[0]["states"][0]["motion"]["clip_id"]]
        checks_ok = (
            manifest["avatar_name"] == "OverriddenAvatar"
            and len(effect_layers) == 1
            and effect_layers[0]["name"] == "ReplacedLayer"
            and any_cond["parameter"] == "FoxTailPB_IsGrabbed"
            and clip_obj["object_toggles"][0]["path"] == "Armature/TailAddon/Tail"
            and len(root_ctrls) == 1
            and root_ctrls[0]["name"] == "WagTail"
            and root_ctrls[0]["parameter"] == "FoxTailPB_IsGrabbed"
        )
        return print_status_result(
            "MA Merge Animator Replace, MA Menu Group, isPrefix PhysBone remap & scene child under stripped Transform",
            checks_ok,
            f"layers={[layer['name'] for layer in effect_layers]} cond={any_cond['parameter']} path={clip_obj['object_toggles'][0]['path']}",
        )


def _check_yaml_scalar_escape_rules(print_status_result) -> bool:
    """Verify fx_default_layer YAML scalar decoding: unquoted stays literal, double-quoted handles mixed escapes & non-BMP."""
    import fx_default_layer as base_yaml

    unquoted_path = base_yaml._parse_scalar(r"C:\users\u0041\mesh")
    unquoted_mat = base_yaml._parse_scalar(r"Mat\u65AD\U0001F600")
    quoted_cjk = base_yaml._parse_scalar('"Shinano \\u65AD\\u7F6A Bunny"')
    quoted_kanji_mix = base_yaml._parse_scalar('"日本語 \\"quote\\" \\\\slash \\nline\\ttab"')
    quoted_fallback_mix = base_yaml._parse_scalar('"日本語 \\u65AD \\"quoted\\" \\\\n \\\\u0041 \\t\\\\"')
    quoted_non_bmp = base_yaml._parse_scalar('"Face \\U0001F600 \\"ok\\" \\\\end"')
    quoted_utf8_hex = base_yaml._parse_scalar('"\\xE6\\x96\\xAD \\\\xE6"')

    with tempfile.TemporaryDirectory(prefix="vrc2gtav_yaml_esc_") as tmp_dir:
        yaml_file = Path(tmp_dir) / "EscapedNames.unity"
        yaml_file.write_text(
            "%YAML 1.1\n"
            "--- !u!1 &10\nGameObject:\n"
            '  m_Name: "日本語 5\\" \\u65AD"\n'
            "  m_IsActive: 1\n"
            "--- !u!1 &11\nGameObject:\n"
            "  m_Name: Raw\\u0041Object\n"
            "  m_IsActive: 1\n",
            encoding="utf-8",
        )
        loaded_docs = base_yaml.load_unity_docs(yaml_file)

    doc_ten = loaded_docs.get("10", ("", {}))[1]
    doc_eleven = loaded_docs.get("11", ("", {}))[1]
    expected_non_bmp = f'Face {chr(0x1F600)} "ok" \\end'
    checks_ok = (
        unquoted_path == r"C:\users\u0041\mesh"
        and unquoted_mat == r"Mat\u65AD\U0001F600"
        and quoted_cjk == "Shinano 断罪 Bunny"
        and quoted_kanji_mix == '日本語 "quote" \\slash \nline\ttab'
        and quoted_fallback_mix == '日本語 断 "quoted" \\n \\u0041 \t\\'
        and quoted_non_bmp == expected_non_bmp
        and quoted_utf8_hex == "断 \\xE6"
        and doc_ten.get("m_Name") == '日本語 5" 断'
        and str(doc_ten.get("m_IsActive")) == "1"
        and doc_eleven.get("m_Name") == r"Raw\u0041Object"
    )
    return print_status_result(
        "YAML scalar escapes: unquoted stays literal, double-quoted handles JP + \\\", \\\\ order, \\n/\\t & \\U0001F600",
        checks_ok,
        f"unquoted={unquoted_path!r} kanji_mix={quoted_fallback_mix!r} non_bmp_ord={ord(quoted_non_bmp[5]) if len(quoted_non_bmp) > 5 else 0:#x}",
    )


def _check_phase2_binary_pack_links_atlas_and_overrides(print_status_result) -> bool:
    """Verify Phase 2 runtime bundle: binary clip pack VANI1, YCD plan, export linker, icon atlas, manual overrides & C# UI."""
    import animator_manifest_layer as manifest_layer
    import animator_pack_layer as pack_layer

    guids = {
        "desc_fx": "55555555555555555555555555555501",
        "manual_fx": "55555555555555555555555555555502",
        "base_ctrl": "55555555555555555555555555555503",
        "clip_rich": "55555555555555555555555555555504",
        "fbx_loco": "55555555555555555555555555555505",
        "manual_menu": "55555555555555555555555555555506",
        "manual_params": "55555555555555555555555555555507",
        "icon_alpha": "55555555555555555555555555555508",
        "icon_beta": "55555555555555555555555555555509",
    }
    with tempfile.TemporaryDirectory(prefix="vrc2gtav_anim_p2_") as tmp_dir:
        proj_root = Path(tmp_dir) / "UnityProj"
        assets_dir = proj_root / "Assets"
        pack_dir = Path(tmp_dir) / "bundle_out"

        from PIL import Image

        for fname, guid_hex, color_rgba in (
            ("icon_a.png", guids["icon_alpha"], (255, 64, 64, 255)),
            ("icon_b.png", guids["icon_beta"], (64, 180, 255, 255)),
        ):
            icon_file = assets_dir / "Icons" / fname
            icon_file.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGBA", (192, 192), color_rgba).save(icon_file, format="PNG")
            Path(f"{icon_file}.meta").write_text(f"fileFormatVersion: 2\nguid: {guid_hex}\n", encoding="utf-8")

        _write_asset_with_meta(
            assets_dir / "Clips" / "RichClip.anim",
            guids["clip_rich"],
            _make_sample_anim_yaml(
                "RichClip",
                toggle_path="Outfit/Jacket",
                toggle_val=1.0,
                shape_mesh="Body",
                shape_name="WinkLeft",
                shape_val=100.0,
                mat_path="Body",
                mat_prop="_EmissionStrength",
                mat_val=0.4,
                muscle_name="Chest Front-Back",
                param_curve_name="ManualParam",
                pos_path="PropNode",
                curved_slopes=True,
            ),
        )
        _write_asset_with_meta(assets_dir / "Clips" / "Walk.fbx", guids["fbx_loco"], "fbx-placeholder")

        desc_ctrl_yaml = (
            "%YAML 1.1\n--- !u!91 &9100000\nAnimatorController:\n"
            "  m_Name: DescFX\n  m_AnimatorParameters: []\n  m_AnimatorLayers:\n"
            "  - serializedVersion: 5\n    m_Name: DescOnly\n    m_StateMachine: {fileID: 1107001}\n    m_DefaultWeight: 1\n"
            "--- !u!1107 &1107001\nAnimatorStateMachine:\n  m_Name: DescOnly\n  m_ChildStates:\n  - m_State: {fileID: 1102001}\n  m_DefaultState: {fileID: 1102001}\n"
            "--- !u!1102 &1102001\nAnimatorState:\n  m_Name: DescState\n  m_Motion: {fileID: 0}\n  m_WriteDefaultValues: 1\n"
        )
        manual_ctrl_yaml = (
            "%YAML 1.1\n--- !u!91 &9100000\nAnimatorController:\n"
            "  m_Name: ManualFX\n  m_AnimatorParameters:\n"
            "  - {m_Name: ManualParam, m_Type: 1, m_DefaultFloat: 0.25}\n"
            "  m_AnimatorLayers:\n"
            "  - serializedVersion: 5\n    m_Name: ManualLayer\n    m_StateMachine: {fileID: 1107001}\n    m_DefaultWeight: 1\n"
            "--- !u!1107 &1107001\nAnimatorStateMachine:\n  m_Name: ManualLayer\n  m_ChildStates:\n  - m_State: {fileID: 1102001}\n  m_DefaultState: {fileID: 1102001}\n"
            "--- !u!1102 &1102001\nAnimatorState:\n  m_Name: RichState\n"
            f"  m_Motion: {{fileID: 7400000, guid: {guids['clip_rich']}, type: 2}}\n"
            "  m_WriteDefaultValues: 1\n"
        )
        base_ctrl_yaml = (
            "%YAML 1.1\n--- !u!91 &9100000\nAnimatorController:\n"
            "  m_Name: BaseLoco\n  m_AnimatorParameters: []\n  m_AnimatorLayers:\n"
            "  - serializedVersion: 5\n    m_Name: BaseLayer\n    m_StateMachine: {fileID: 1107001}\n    m_DefaultWeight: 1\n"
            "--- !u!1107 &1107001\nAnimatorStateMachine:\n  m_Name: BaseLayer\n  m_ChildStates:\n  - m_State: {fileID: 1102001}\n  m_DefaultState: {fileID: 1102001}\n"
            "--- !u!1102 &1102001\nAnimatorState:\n  m_Name: WalkState\n"
            f"  m_Motion: {{fileID: 7400026, guid: {guids['fbx_loco']}, type: 3}}\n"
            "  m_WriteDefaultValues: 1\n"
        )
        _write_asset_with_meta(assets_dir / "DescFX.controller", guids["desc_fx"], desc_ctrl_yaml)
        manual_ctrl_path = _write_asset_with_meta(assets_dir / "ManualFX.controller", guids["manual_fx"], manual_ctrl_yaml)
        base_ctrl_path = _write_asset_with_meta(assets_dir / "BaseLoco.controller", guids["base_ctrl"], base_ctrl_yaml)
        manual_menu_path = _write_asset_with_meta(
            assets_dir / "ManualMenu.asset",
            guids["manual_menu"],
            "%YAML 1.1\n--- !u!114 &11400000\nMonoBehaviour:\n"
            "  m_Name: ManualWheel\n"
            "  controls:\n"
            "  - name: JacketToggle\n"
            "    type: 102\n"
            "    value: 1\n"
            f"    icon: {{fileID: 2800000, guid: {guids['icon_alpha']}, type: 3}}\n"
            "    parameter:\n"
            "      name: ManualParam\n"
            "  - name: WinkToggle\n"
            "    type: 102\n"
            "    value: 1\n"
            f"    icon: {{fileID: 2800000, guid: {guids['icon_beta']}, type: 3}}\n"
            "    parameter:\n"
            "      name: ManualParam\n",
        )
        manual_params_path = _write_asset_with_meta(
            assets_dir / "ManualParams.asset",
            guids["manual_params"],
            "%YAML 1.1\n--- !u!114 &11400000\nMonoBehaviour:\n"
            "  parameters:\n"
            "  - {name: ManualParam, valueType: 1, saved: 1, defaultValue: 0.75, networkSynced: 1}\n",
        )
        scene_path = assets_dir / "Phase2Scene.unity"
        scene_path.write_text(
            "%YAML 1.1\n"
            "--- !u!1 &100\nGameObject:\n  m_Name: PhaseTwoAvatar\n  m_IsActive: 1\n"
            "--- !u!4 &101\nTransform:\n  m_GameObject: {fileID: 100}\n  m_Father: {fileID: 0}\n  m_Children: []\n"
            "--- !u!114 &102\nMonoBehaviour:\n  m_GameObject: {fileID: 100}\n  m_Enabled: 1\n"
            "  customizeAnimationLayers: 1\n  customExpressions: 0\n"
            "  baseAnimationLayers:\n"
            f"  - type: 5\n    isDefault: 0\n    animatorController: {{fileID: 9100000, guid: {guids['desc_fx']}, type: 2}}\n    mask: {{fileID: 0}}\n",
            encoding="utf-8",
        )

        # Exercise Phase 2 CLI `--pack-runtime-dir` with manual overrides & icon atlas
        stdout_buf = io.StringIO()
        with redirect_stdout(stdout_buf):
            cli_code = manifest_layer.main(
                [
                    "--source", str(scene_path),
                    "--avatar-name", "PhaseTwoAvatar",
                    "--pack-runtime-dir", str(pack_dir),
                    "--export-icon-atlas",
                    "--fx-controller", str(manual_ctrl_path),
                    "--base-controller", str(base_ctrl_path),
                    "--menu-asset", str(manual_menu_path),
                    "--params-asset", str(manual_params_path),
                    "--enable-base",
                    "--no-enable-additive",
                    "--lang", "pt",
                ]
            )

        slim_manifest = json.loads((pack_dir / "animator_manifest.json").read_text(encoding="utf-8"))
        ycd_plan = json.loads((pack_dir / "animator_ycd_plan.json").read_text(encoding="utf-8"))
        pack_bin = pack_dir / "animator_clips.bin"
        icon_atlas_png = pack_dir / "animator_icons.png"

        # Verify binary clip pack round-trip for RichClip
        rich_clip_id = slim_manifest["playable_layers"]["fx"]["layers"][0]["states"][0]["motion"]["clip_id"]
        slim_clip_meta = slim_manifest["clips"][rich_clip_id]
        decoded_clip = pack_layer.read_clip_from_binary_pack(pack_bin, rich_clip_id)

        # Verify export linker against slim manifest (both linked and missing targets emit warnings)
        link_warnings: list = []
        linked = pack_layer.link_animator_targets_to_export(
            slim_manifest,
            {
                "exported_objects": {
                    "Jacket": {"drawable": "uppr_000_u", "submesh_index": 2, "mask_bit": 5},
                },
                "exported_blendshapes": {
                    "Body": {"OtherShape": 0},
                },
            },
            warnings=link_warnings,
        )

        # Verify icon atlas image & menu UV annotations
        atlas_ok = False
        if icon_atlas_png.is_file():
            with Image.open(icon_atlas_png) as atlas_img:
                atlas_ok = atlas_img.width >= 128 and atlas_img.height >= 128 and atlas_img.mode == "RGBA"
        root_ctrls = slim_manifest["menus"]["nodes"]["menu_root"]["controls"]
        params_by_name = {item["name"]: item for item in slim_manifest["parameters"]}

        # Verify Unity Editor C# Animator UI contract (14 files <= 1000 lines, zero compile-time VRChat SDK import)
        editor_dir = _repo_root() / "unity_plugin" / "Assets" / "VRCAvatar2GTAV" / "Editor"
        csharp_files = sorted(editor_dir.glob("*.cs")) if editor_dir.is_dir() else []
        resolver_src = (editor_dir / "Vrc2GtavAvatarResolver.cs").read_text(encoding="utf-8") if csharp_files else ""
        runner_src = (editor_dir / "Vrc2GtavProcessRunner.cs").read_text(encoding="utf-8") if csharp_files else ""
        builder_src = (editor_dir / "Vrc2GtavCommandBuilder.cs").read_text(encoding="utf-8") if csharp_files else ""
        csharp_ui_ok = (
            len(csharp_files) == 14
            and all(len(csharp_file.read_text(encoding="utf-8").splitlines()) <= 1000 for csharp_file in csharp_files)
            and "ImportAnimatorLayersFromDescriptor" in resolver_src
            and "using VRC." not in resolver_src
            and "DrawAnimatorLayersSection" in runner_src
            and "--animator-fx-controller" in builder_src
            and "animator_layers" in builder_src
        )

        checks_ok = (
            cli_code == 0
            and slim_manifest["bundle_schema_version"] == 2
            and slim_manifest["playable_layers"]["fx"]["manual_override_applied"] is True
            and slim_manifest["playable_layers"]["fx"]["layers"][0]["name"] == "ManualLayer"
            and slim_manifest["playable_layers"]["base"]["enabled_by_default"] is True
            and slim_manifest["playable_layers"]["additive"]["enabled_by_default"] is False
            and params_by_name.get("ManualParam", {}).get("default_value") == 0.75
            and "object_toggles" not in slim_clip_meta
            and "humanoid_muscles" not in slim_clip_meta
            and slim_clip_meta["has_humanoid_muscles"] is True
            and slim_clip_meta["pack_size"] > 0
            and decoded_clip is not None
            and decoded_clip["object_toggles"][0]["path"] == "Outfit/Jacket"
            and decoded_clip["blendshapes"][0]["shape"] == "WinkLeft"
            and len(decoded_clip["blendshapes"][0]["keys"][0]) == 4
            and decoded_clip["material_properties"][0]["property"] == "_EmissionStrength"
            and decoded_clip["animator_params"][0]["parameter"] == "ManualParam"
            and len(decoded_clip["transform_curves"][0]["keys"]) == 3
            and ycd_plan["clip_count"] == 2
            and ycd_plan["fbx_bake_count"] == 1
            and linked["summary"]["toggle_linked"] == 1
            and linked["summary"]["blendshape_missing"] == 1
            and any("WinkLeft" in warn_txt for warn_txt in link_warnings)
            and atlas_ok
            and len(root_ctrls) == 2
            and "icon_atlas_uv" in root_ctrls[0]
            and "icon_atlas_uv" in root_ctrls[1]
            and csharp_ui_ok
        )
        return print_status_result(
            "Phase 2 bundle: VANI1 binary pack round-trip, YCD/FBX plan, export linker warnings, icon atlas, manual overrides & Unity UI",
            checks_ok,
            f"ycd={ycd_plan['clip_count']} fbx={ycd_plan['fbx_bake_count']} links={linked['summary']} atlas={atlas_ok} ui={csharp_ui_ok}",
        )


def _check_runtime_reads_manifest_parameters(print_status_result) -> bool:
    """The C++ runtime must read the parameter list shape the exporter writes (a mismatch silently dropped every
    default, type and built-in feed, because the runtime only knew an object keyed by name)."""
    import animator_manifest_layer as anim_manifest

    exported = anim_manifest._merge_all_parameters([], None, [], {}, {"Grounded", "VelocityMagnitude"})
    shape_ok = (
        isinstance(exported, list)
        and len(exported) > 0
        and all({"name", "type", "default_value", "saved"} <= set(item) for item in exported)
    )
    runtime_path = _repo_root() / "scripts" / "vtoon_asi" / "u2r" / "u2r_animator_runtime.hpp"
    runtime_src = runtime_path.read_text(encoding="utf-8") if runtime_path.is_file() else ""
    persist_path = runtime_path.with_name("u2r_animator_persist.hpp")
    persist_src = persist_path.read_text(encoding="utf-8") if persist_path.is_file() else ""
    menu_src = (runtime_path.with_name("u2r_radial_menu.hpp")).read_text(encoding="utf-8")
    hud_src = (runtime_path.parent.parent / "vtoon_debug_hud.hpp").read_text(encoding="utf-8")
    loader_start = runtime_src.find('manifestRoot.Find("parameters")')
    loader_src = runtime_src[loader_start:loader_start + 1400] if loader_start >= 0 else ""
    load_idx = runtime_src.find("LoadAnimatorPersistFile(")
    entry_idx = runtime_src.find("ResolveEntryLocked(layerRef")
    reader_ok = (
        "JsonKind::ArrayVal" in loader_src
        and '"default_value"' in loader_src
        and 'Str("name")' in loader_src
        and '"saved"' in loader_src
        and "savedFlag" in runtime_src
        and "expectedAvatarName" in persist_src
        and "FlushPersistenceNow" in runtime_src
        and "FlushPersistenceNow" in menu_src
        and "FlushPersistenceNow" in hud_src
        and "MarkPersistDirtyLocked(true)" in runtime_src
        and load_idx >= 0
        and entry_idx > load_idx
    )
    return print_status_result(
        "Animator runtime reads the exported parameter list (name/type/default_value/saved), persists only saved ones",
        shape_ok and reader_ok,
        f"params={len(exported)} shape={shape_ok} reader={reader_ok}",
    )


def _check_menu_local_subassets_and_dynamic_wheel(print_status_result) -> bool:
    """Generated menus (FaceEmo) keep their pages as local sub-assets of ONE file: the root must come from the MAIN
    object, local `subMenu` references must resolve, dead entries must vanish and the wheel must not be titled with the
    internal asset name (`ExMenu_<avatar>`) nor have empty slots."""
    import tempfile
    from types import SimpleNamespace

    import animator_menu_layer as menu_layer

    asset_text = (
        "%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n"
        # inner page stored FIRST in the file (the old builder took the first document that has `controls`)
        "--- !u!114 &-111\nMonoBehaviour:\n  m_Name: FaceEmoInner\n  controls:\n"
        "  - name: Smile\n    type: 102\n    parameter:\n      name: EmoteParam\n    value: 1\n"
        "    subMenu: {fileID: 0}\n"
        "  - name: Settings\n    type: 103\n    parameter:\n      name: ''\n    value: 1\n"
        "    subMenu: {fileID: -222}\n"
        "  - name: Dead end\n    type: 103\n    parameter:\n      name: ''\n    value: 1\n"
        "    subMenu: {fileID: -999}\n"
        "--- !u!114 &-222\nMonoBehaviour:\n  m_Name: Settings\n  controls:\n"
        "  - name: Blink\n    type: 102\n    parameter:\n      name: BlinkParam\n    value: 1\n"
        "    subMenu: {fileID: 0}\n"
        "--- !u!114 &11400000\nMonoBehaviour:\n  m_Name: ExMenu_Sample\n  controls:\n"
        "  - name: FaceEmo\n    type: 103\n    parameter:\n      name: ''\n    value: 1\n"
        "    subMenu: {fileID: -111}\n"
    )
    with tempfile.TemporaryDirectory() as tmp_dir:
        asset_path = Path(tmp_dir) / "FaceEmoLike_ExMenu.asset"
        asset_path.write_text(asset_text, encoding="utf-8")
        root_guid = "4" * 32
        builder = menu_layer.MenuGraphBuilder(
            SimpleNamespace(name="Sample Avatar", source_doc_path=asset_path),
            [],
            {},
            root_guid,
            lambda guid_hex, _anchor: asset_path if guid_hex == root_guid else None,
            Path(tmp_dir),
        )
        graph = builder.build()
    nodes = graph["nodes"]
    root_node = nodes[graph["root_menu_id"]]
    root_names = [ctrl["name"] for ctrl in root_node["controls"]]
    face_sub = nodes.get(root_node["controls"][0]["sub_menu_id"] or "", {}) if root_node["controls"] else {}
    face_names = [ctrl["name"] for ctrl in face_sub.get("controls", [])]
    settings_ctrl = next((ctrl for ctrl in face_sub.get("controls", []) if ctrl["name"] == "Settings"), None)
    settings_page = nodes.get((settings_ctrl or {}).get("sub_menu_id") or "", {})
    shape_ok = (
        root_names == ["FaceEmo"]
        and face_names == ["Smile", "Settings"]
        and [ctrl["name"] for ctrl in settings_page.get("controls", [])] == ["Blink"]
        and root_node["title"] == "Sample Avatar"
    )
    wheel_dir = _repo_root() / "scripts" / "vtoon_asi" / "u2r"
    menu_src = (wheel_dir / "u2r_radial_menu.hpp").read_text(encoding="utf-8")
    overlay_src = (wheel_dir / "u2r_radial_overlay.hpp").read_text(encoding="utf-8")
    close_func_start = menu_src.find("void CloseWheel(")
    close_func_end = menu_src.find("void ApplyWeaponWheelEnvironment(", close_func_start)
    close_func_src = menu_src[close_func_start:close_func_end] if close_func_start >= 0 and close_func_end > close_func_start else ""
    wheel_ok = (
        "sectorCount" in menu_src
        and "360.0f / static_cast<float>(liveCount)" in menu_src
        and "IsInternalMenuName" in menu_src
        and "keepSubfolder" in menu_src
        and "lastMenuKey_" in menu_src
        and "pageStack_.clear()" not in close_func_src
        and "snapData.sectorCount" in overlay_src
        and "secIdx * 45.0f" not in overlay_src
    )
    return print_status_result(
        "Menu: FaceEmo-like local sub-assets stay grouped, dead entries pruned, wheel is dynamic and hides internal names",
        shape_ok and wheel_ok,
        f"root={root_names} face={face_names} title={root_node['title']!r} wheel={wheel_ok}",
    )


def _check_arm_muscle_model_matches_unity_neutral_pose(print_status_result) -> bool:
    """The fitted Unity arm model must give the identity at the T-pose and move the arm the right way."""
    import animator_pose_layer as pose_layer

    def delta_for(model_key: str, overrides: Dict[str, float]) -> Tuple[float, float, float, float]:
        return pose_layer._limb_delta_quat(
            model_key, lambda name: overrides.get(name, pose_layer.MUSCLE_TPOSE_NEUTRAL.get(name, 0.0)))

    def angle_deg(quat_val: Tuple[float, float, float, float]) -> float:
        return math.degrees(2.0 * math.acos(min(1.0, abs(quat_val[3]))))

    identity_ok = all(angle_deg(delta_for(model_key, {})) < 0.01 for model_key in pose_layer.LIMB_MODEL)
    raised = delta_for("Leftupperarm", {"Left Arm Down-Up": 0.9})
    lowered = delta_for("Leftupperarm", {"Left Arm Down-Up": -0.5})
    swing_ok = angle_deg(raised) > 20.0 and angle_deg(lowered) > 20.0 and raised != lowered
    # Front-Back must still swing an arm that hangs down (the old Y*X*Z composition could not)
    hanging = {"Left Arm Down-Up": -0.6}
    front_only = delta_for("Leftupperarm", {**hanging, "Left Arm Front-Back": 0.5})
    hang_only = delta_for("Leftupperarm", hanging)
    front_ok = angle_deg(front_only) != angle_deg(hang_only) and front_only != hang_only
    return print_status_result(
        "Arm muscle model: identity at the T-pose, Down-Up and Front-Back both move the arm",
        identity_ok and swing_ok and front_ok,
        f"identity={identity_ok} swing={swing_ok} frontBack={front_ok}",
    )


def _check_ndmf_bake_consumption(print_status_result) -> bool:
    """The NDMF bake (controllers/menu/params of every NDMF plugin) is read, big controllers are split, bad bakes fall back."""
    import animator_controller_layer as ctrl_layer
    import ndmf_bake_layer

    with tempfile.TemporaryDirectory() as tmp_name:
        tmp_dir = Path(tmp_name)
        clip_doc = (
            "--- !u!74 &{fid}\nAnimationClip:\n  m_Name: {name}\n  m_SampleRate: 60\n  m_FloatCurves:\n"
            "  - curve:\n      m_Curve:\n      - time: 0\n        value: 1\n    attribute: m_IsActive\n"
            "    path: Outfit/Beret\n    classID: 1\n"
        )
        preamble = "%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n"
        container = tmp_dir / "Sample_fx.asset"
        container.write_text(
            preamble + "--- !u!91 &1\nAnimatorController:\n  m_Name: Sample_fx\n"
            + clip_doc.format(fid="11", name="Beret_ON") + clip_doc.format(fid="12", name="Beret_OFF"),
            encoding="utf-8",
        )
        menu = tmp_dir / "Sample_menu.asset"
        menu.write_text(preamble + "--- !u!114 &1\nMonoBehaviour:\n  controls: []\n", encoding="utf-8")
        bake_json = tmp_dir / "bake.json"
        bake_json.write_text(
            json.dumps({"avatar": "Sample", "slot_keys": ["fx"], "slot_paths": [str(container)], "expressions_menu": str(menu)}),
            encoding="utf-8",
        )
        warnings: list = []
        info = ndmf_bake_layer.load_bake_info(bake_json, tmp_dir, warnings)
        info_ok = info is not None and set(info["overrides"]) == {"fx", "expressions_menu"} and not warnings

        core = ndmf_bake_layer.split_clip_documents(container)
        split_ok = (
            core.is_file()
            and "AnimationClip" not in core.read_text(encoding="utf-8")
            and ndmf_bake_layer.local_clip_file(core, "11") is not None
            and ndmf_bake_layer.local_clip_file(core, "12") is not None
            and ndmf_bake_layer.local_clip_file(core, "99") is None
        )
        # Split-off clip and a clip picked by fileID out of a multi-clip container must both be the RIGHT clip
        split_record = ctrl_layer._extract_anim_clip_record(
            ndmf_bake_layer.local_clip_file(core, "12"), "local-x", "12", path_prefix="",
            controller_param_names=set(), param_remap={}, resolve_guid=lambda _guid, _anchor: None, project_root=tmp_dir,
        )
        picked_record = ctrl_layer._extract_anim_clip_record(
            container, "local-x", "12", path_prefix="",
            controller_param_names=set(), param_remap={}, resolve_guid=lambda _guid, _anchor: None, project_root=tmp_dir,
        )
        clip_ok = (
            split_record["name"] == "Beret_OFF" and picked_record["name"] == "Beret_OFF"
            and split_record["object_toggles"][0]["path"] == "Outfit/Beret"
        )

        bad_json = tmp_dir / "bad.json"
        bad_json.write_text(json.dumps({"error": "NDMF is not installed"}), encoding="utf-8")
        bad_warnings: list = []
        fallback_ok = (
            ndmf_bake_layer.load_bake_info(bad_json, tmp_dir, bad_warnings) is None
            and bool(bad_warnings)
            and ndmf_bake_layer.load_bake_info(None, tmp_dir) is None
            and ndmf_bake_layer.load_bake_info(tmp_dir / "missing.json", tmp_dir, []) is None
        )

    editor_dir = _repo_root() / "unity_plugin" / "Assets" / "VRCAvatar2GTAV" / "Editor"
    builder_path = editor_dir / "Vrc2GtavCommandBuilder.cs"
    builder_src = builder_path.read_text(encoding="utf-8") if builder_path.is_file() else ""
    unity_ok = (
        not builder_path.is_file()  # a trimmed checkout without the Unity plugin cannot be checked
        or (
            "class Vrc2GtavNdmfBake" in builder_src
            and "nadena.dev.ndmf.AvatarProcessor" in builder_src
            and "--animator-ndmf-bake" in builder_src
            and "ndmf_bake" in builder_src
            and len(builder_src.splitlines()) <= 1000
        )
    )
    return print_status_result(
        "NDMF bake: JSON read, big controllers split, clips picked by fileID, failed bakes fall back, Unity side wired",
        info_ok and split_ok and clip_ok and fallback_ok and unity_ok,
        f"info={info_ok} split={split_ok} clip={clip_ok} fallback={fallback_ok} unity={unity_ok}",
    )


def _write_test_wav(wav_path: Path, bit_depth: int) -> None:
    """Minimal mono WAV (silence) with the requested sample width, for the audio packaging checks."""
    import struct as struct_mod

    frame_count = 480
    data_bytes = frame_count * (bit_depth // 8)
    header = (
        b"RIFF" + struct_mod.pack("<I", 36 + data_bytes) + b"WAVEfmt " + struct_mod.pack("<IHHIIHH", 16, 1, 1, 48000, 48000 * (bit_depth // 8), bit_depth // 8, bit_depth)
        + b"data" + struct_mod.pack("<I", data_bytes)
    )
    wav_path.write_bytes(header + bytes(data_bytes))


def _check_unity_pose_samples(print_status_result) -> bool:
    """Clips sampled by Unity win over the muscle approximation; generated clips only match the Action controller."""
    import animator_pose_layer as pose_layer

    def text_field(value: str) -> bytes:
        data = value.encode("utf-8")
        return struct.pack("<i", len(data)) + data

    frame = struct.pack("<fff", 0.1, -0.2, 0.3) + struct.pack("<hhhh", 0, 0, 0, 32767) * pose_layer.CORE_BONE_COUNT
    clip = text_field("") + struct.pack("<q", 7) + text_field("Dance") + struct.pack("<ffiii", 1.0, 1.0, 1, 1, 2) + frame * 2
    plan = {"clips": [
        {"clip_id": "clip_action", "guid": "local-avatar_action.core", "file_id": "7", "name": "Dance", "source_kind": "anim"},
        {"clip_id": "clip_base", "guid": "local-avatar_base.core", "file_id": "7", "name": "Dance", "source_kind": "anim"},
        {"clip_id": "clip_other", "guid": "local-avatar_action", "file_id": "7", "name": "Walk", "source_kind": "anim"},
    ]}
    with tempfile.TemporaryDirectory() as tmp_dir:
        pose_file = Path(tmp_dir) / "avatar_poses.u2rp"
        pose_file.write_bytes(struct.pack("<4sii", b"U2RP", 1, 1) + clip)
        info = pose_layer.build_humanoid_pose_pack(plan, Path(tmp_dir), Path(tmp_dir) / "poses.bin", unity_pose_file=pose_file)
        packed = (Path(tmp_dir) / "poses.bin").read_bytes()
    passed = info["pose_clip_count"] == 1 and info["pose_unity_sampled"] == 1 and packed.endswith(frame * 2)
    print_status_result("Unity-sampled humanoid poses reach the game's pose pack", passed, str(info["pose_clip_count"]))

    # v2: a clip with finger curves carries the 30 finger joints too, and its directory entry says so
    hand_frame = struct.pack("<fff", 0.0, 0.0, 0.0) + struct.pack("<hhhh", 0, 0, 0, 32767) * pose_layer.POSE_SLOT_COUNT
    hand_clip = (text_field("") + struct.pack("<q", 7) + text_field("Dance")
                 + struct.pack("<ffiiii", 1.0, 1.0, 1, 1 | (1 << 21), 2, pose_layer.POSE_SLOT_COUNT) + hand_frame * 2)
    with tempfile.TemporaryDirectory() as tmp_dir:
        pose_file = Path(tmp_dir) / "avatar_poses.u2rp"
        pose_file.write_bytes(struct.pack("<4sii", b"U2RP", 2, 1) + hand_clip)
        pose_layer.build_humanoid_pose_pack(plan, Path(tmp_dir), Path(tmp_dir) / "poses.bin", unity_pose_file=pose_file)
        packed = (Path(tmp_dir) / "poses.bin").read_bytes()
    slot_total = struct.unpack_from("<I", packed, 12)[0]
    entry_slots = struct.unpack_from("<I", packed, 24 + slot_total * 4 + 36)[0]
    parents = [struct.unpack_from("<Hh", packed, 24 + slot * 4)[1] for slot in range(slot_total)]
    fingers_ok = (
        slot_total == entry_slots == pose_layer.POSE_SLOT_COUNT == 51
        and packed.endswith(hand_frame * 2)
        and (parents[21], parents[22], parents[36], parents[50]) == (10, 21, 14, 49)
    )
    print_status_result("Finger joints of a dance reach the pose pack under each hand", fingers_ok, str(entry_slots))
    return passed and fingers_ok


def _check_audio_sources_and_bundle(print_status_result) -> bool:
    """AudioSource / VRCAnimatorPlayAudio audio: bake rows resolved, WAVs copied into the bundle, unsupported WAVs skipped."""
    import animator_audio_layer
    import animator_controller_layer as ctrl_layer

    with tempfile.TemporaryDirectory() as tmp_name:
        tmp_dir = Path(tmp_name)
        good_wav = tmp_dir / "good.wav"
        bad_wav = tmp_dir / "bad.wav"
        _write_test_wav(good_wav, 16)
        _write_test_wav(bad_wav, 8)
        bake_data = {
            "audio_sources": [
                {"path": "Props/Sound", "wav": str(good_wav), "volume": 0.5, "loop": True, "chain_paths": ["Props/Sound", "Props"], "chain_active": [False, True]},
                {"path": "Props/Broken", "wav": str(bad_wav)},
            ],
            "audio_files": [{"asset_path": "Assets/Sfx/hit.ogg", "wav": str(good_wav)}],
        }
        warnings: list = []
        resolved = animator_audio_layer.resolve_bake_audio(bake_data, tmp_dir, warnings)
        resolve_ok = len(resolved["sources"]) == 1 and "Assets/Sfx/hit.ogg" in resolved["files"] and len(warnings) == 1

        bundle_dir = tmp_dir / "bundle"
        bundle_dir.mkdir()
        stale = bundle_dir / "audio" / "stale.wav"
        stale.parent.mkdir()
        stale.write_bytes(b"old")
        section = animator_audio_layer.package_audio(resolved, bundle_dir)
        package_ok = (
            section["sources"][0]["file"] == "audio/good.wav"
            and section["sources"][0]["chain_active"] == [False, True]
            and section["files"]["Assets/Sfx/hit.ogg"] == "audio/good.wav"
            and (bundle_dir / "audio" / "good.wav").is_file()
            and not stale.exists()
        )

        clip_path = tmp_dir / "audio_curves.anim"
        clip_path.write_text(
            ("%YAML 1.1\n"
            "%TAG !u! tag:unity3d.com,2011:\n"
            "--- !u!74 &7400000\n"
            "AnimationClip:\n"
            "  m_Name: Fade\n"
            "  m_SampleRate: 60\n"
            "  m_FloatCurves:\n"
            "  - curve:\n"
            "      m_Curve:\n"
            "      - time: 0\n"
            "        value: 1\n"
            "    attribute: m_Volume\n"
            "    path: Props/Sound\n"
            "    classID: 82\n"),
            encoding="utf-8",
        )
        clip_record = ctrl_layer._extract_anim_clip_record(
            clip_path, "guid-x", "7400000", path_prefix="", controller_param_names=set(), param_remap={},
            resolve_guid=lambda _guid, _anchor: None, project_root=tmp_dir,
        )
        curve_ok = [item["attribute"] for item in clip_record["other_float_curves"]] == ["AudioSource.m_Volume"]

    asi_dir = _repo_root() / "scripts" / "vtoon_asi" / "u2r"
    mixer_src = (asi_dir / "u2r_audio_mixer.hpp").read_text(encoding="utf-8") if (asi_dir / "u2r_audio_mixer.hpp").is_file() else ""
    runtime_src = (asi_dir / "u2r_animator_runtime.hpp").read_text(encoding="utf-8") if (asi_dir / "u2r_animator_runtime.hpp").is_file() else ""
    runtime_ok = (
        not mixer_src  # a trimmed checkout without the ASI sources cannot be checked
        or ("waveOutOpen" in mixer_src and "audio_.Update(" in runtime_src and "audio_.OnStateEnter(" in runtime_src and "AudioSource.m_Volume" in (asi_dir / "u2r_animator_audio.hpp").read_text(encoding="utf-8"))
    )
    return print_status_result(
        "Audio: AudioSource/PlayAudio rows resolved, WAVs bundled, bad WAV skipped, volume curves tagged, runtime wired",
        resolve_ok and package_ok and curve_ok and runtime_ok,
        f"resolve={resolve_ok} package={package_ok} curve={curve_ok} runtime={runtime_ok}",
    )


def _check_unity_read_cache(print_status_result) -> bool:
    """A cached `.meta` index or parsed clip must follow the files: hit when unchanged, re-read when edited."""
    import u2r_unity_cache

    with tempfile.TemporaryDirectory() as tmp_name:
        tmp_dir = Path(tmp_name)
        assets = tmp_dir / "Assets"
        clip_path = _write_asset_with_meta(assets / "Anim" / "wave.anim", "a" * 32, "first")
        previous = os.environ.get(u2r_unity_cache.CACHE_ENV)
        os.environ[u2r_unity_cache.CACHE_ENV] = str(tmp_dir / "cache")
        try:
            first_map = u2r_unity_cache.index_meta_guids([assets], (".anim.meta",))
            (clip_path.parent / "wave.anim.meta").write_text(f"guid: {'b' * 32}\nedited: 1\n", encoding="utf-8")
            second_map = u2r_unity_cache.index_meta_guids([assets], (".anim.meta",))
            index_ok = list(first_map) == ["a" * 32] and list(second_map) == ["b" * 32] and second_map["b" * 32] == str(clip_path)

            reads: List[str] = []

            def _parse() -> Dict[str, Any]:
                reads.append(clip_path.read_text(encoding="utf-8"))
                return {"1": ("74", {"m_Name": reads[-1], "m_FloatCurves": []})}

            parsed = u2r_unity_cache.cached_docs(clip_path, "cls74", __file__, _parse)
            repeated = u2r_unity_cache.cached_docs(clip_path, "cls74", __file__, _parse)
            clip_path.write_text("second", encoding="utf-8")
            edited = u2r_unity_cache.cached_docs(clip_path, "cls74", __file__, _parse)
            docs_ok = parsed == repeated and reads == ["first", "second"] and edited["1"][1]["m_Name"] == "second"
        finally:
            u2r_unity_cache._docs_database(str(tmp_dir / "cache" / "docs.sqlite")).close()
            u2r_unity_cache._docs_database.cache_clear()
            if previous is None:
                os.environ.pop(u2r_unity_cache.CACHE_ENV, None)
            else:
                os.environ[u2r_unity_cache.CACHE_ENV] = previous
    return print_status_result(
        "Unity read cache: unchanged files hit, edited `.meta` and clips are read again",
        index_ok and docs_ok,
        f"index={index_ok} docs={docs_ok}",
    )


def _check_menu_wheel_does_not_slow_avatar(print_status_result) -> bool:
    """The radial wheel slows GTA down, but VRChat's menu never slows the avatar's animator or its PhysBones."""
    asi_dir = _repo_root() / "scripts" / "vtoon_asi"
    hud_file, driver_file = asi_dir / "vtoon_debug_hud.hpp", asi_dir / "u2r" / "u2r_animator_driver.hpp"
    wired = True  # a trimmed checkout without the ASI sources cannot be checked
    if hud_file.is_file() and driver_file.is_file():
        hud_src = hud_file.read_text(encoding="utf-8")
        wired = (
            "animRuntime.Tick(natives_, deltaSec);" in hud_src
            and "animDriver.Tick(natives_, deltaSec, wheelTimeScale);" in hud_src
            and "SetGameTimeScale(isPlayingVrcPose_ ? 1.0f : gameTimeScale)" in driver_file.read_text(encoding="utf-8")
        )
    return print_status_result("Radial wheel slow motion leaves the avatar animator in real time", wired, f"wired={wired}")


def run_animator_manifest_checks(print_status_result) -> bool:
    """Run all offline VRChat Animator extractor and Phase 2 packager checks."""
    suite_ok = _check_yaml_scalar_escape_rules(print_status_result)
    suite_ok &= _check_descriptor_policies_and_mask(print_status_result)
    suite_ok &= _check_state_machines_blendtrees_override_and_behaviours(print_status_result)
    suite_ok &= _check_modular_avatar_and_menu_pagination(print_status_result)
    suite_ok &= _check_replace_mode_menu_group_and_prefix_remap(print_status_result)
    suite_ok &= _check_phase2_binary_pack_links_atlas_and_overrides(print_status_result)
    suite_ok &= _check_runtime_reads_manifest_parameters(print_status_result)
    suite_ok &= _check_menu_local_subassets_and_dynamic_wheel(print_status_result)
    suite_ok &= _check_arm_muscle_model_matches_unity_neutral_pose(print_status_result)
    suite_ok &= _check_ndmf_bake_consumption(print_status_result)
    suite_ok &= _check_audio_sources_and_bundle(print_status_result)
    suite_ok &= _check_unity_pose_samples(print_status_result)
    suite_ok &= _check_unity_read_cache(print_status_result)
    suite_ok &= _check_menu_wheel_does_not_slow_avatar(print_status_result)
    return suite_ok
