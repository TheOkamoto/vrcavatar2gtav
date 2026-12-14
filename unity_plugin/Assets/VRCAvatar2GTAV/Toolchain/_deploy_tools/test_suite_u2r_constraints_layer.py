"""Constraints beyond arm twist: extraction, weight redirection, thigh roll, INI merge, and C++ solver."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

import hand_skeleton_helper
import physbone_cfg_ini_layer as ini_layer
import physbone_presets_layer as presets
import u2r_cloth_motion
import u2r_constraints_layer as con_layer

SCRIPTS = Path(__file__).resolve().parents[1]
HARNESS = SCRIPTS / "physbones_asi" / "u2r_constraints_harness.cpp"


def run_constraint_checks(print_status_result) -> bool:
    repo = Path(__file__).resolve().parents[2]
    # 1. ThighRoll resolution matches vanilla GTA V helper bones
    thigh_ok = (
        hand_skeleton_helper.resolve_finger_or_arm_bone("C_UpperLeg_const_F.L") == "RB_L_ThighRoll"
        and hand_skeleton_helper.resolve_finger_or_arm_bone("Thigh_twist_R") == "RB_R_ThighRoll"
        and set(hand_skeleton_helper.EXTRA_THIGH_HELPER_BONES) == {"RB_L_ThighRoll", "RB_R_ThighRoll"}
    )

    # 2. YAML extraction + Weight Redirection + Custom budget fallback + Child propagation
    with tempfile.TemporaryDirectory(prefix="u2r_con_") as tmp:
        tmp_dir = Path(tmp)
        prefab = tmp_dir / "Sample.prefab"
        prefab.write_text(
            "%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n"
            "--- !u!1 &10\nGameObject:\n  m_Name: Hips_L\n  m_IsActive: 1\n"
            "--- !u!4 &11\nTransform:\n  m_GameObject: {fileID: 10}\n  m_Father: {fileID: 0}\n"
            "--- !u!1 &20\nGameObject:\n  m_Name: Skirt_SideA1.L\n  m_IsActive: 1\n"
            "--- !u!4 &21\nTransform:\n  m_GameObject: {fileID: 20}\n  m_Father: {fileID: 0}\n"
            "--- !u!1 &30\nGameObject:\n  m_Name: EyeHi_L\n  m_IsActive: 1\n"
            "--- !u!4 &31\nTransform:\n  m_GameObject: {fileID: 30}\n  m_Father: {fileID: 0}\n"
            "--- !u!1 &40\nGameObject:\n  m_Name: Left leg\n  m_IsActive: 1\n"
            "--- !u!4 &41\nTransform:\n  m_GameObject: {fileID: 40}\n  m_Father: {fileID: 0}\n"
            "--- !u!114 &100\nMonoBehaviour:\n  m_GameObject: {fileID: 10}\n  m_Enabled: 1\n"
            "  m_Script: {fileID: 1788371120, guid: 58e2f01a24261a14cb82e6d3399e8b16, type: 3}\n"
            "  IsActive: 1\n  GlobalWeight: 1\n  TargetTransform: {fileID: 0}\n  SolveInLocalSpace: 0\n"
            "  Sources:\n    source0:\n      SourceTransform: {fileID: 41}\n      Weight: 0.5\n"
            "  AffectsRotationX: 1\n  AffectsRotationY: 1\n  AffectsRotationZ: 1\n"
            "--- !u!1818360609 &101\nRotationConstraint:\n  m_GameObject: {fileID: 20}\n  m_Enabled: 1\n"
            "  m_Weight: 1\n  m_Active: 1\n  m_AffectRotationX: 1\n  m_AffectRotationY: 1\n  m_AffectRotationZ: 1\n"
            "  m_Sources:\n  - sourceTransform: {fileID: 11}\n    weight: 1\n"
            "--- !u!895512359 &102\nAimConstraint:\n  m_GameObject: {fileID: 30}\n  m_Enabled: 1\n"
            "  m_Weight: 1\n  m_Active: 1\n  m_AffectRotationX: 1\n  m_AffectRotationY: 1\n  m_AffectRotationZ: 1\n"
            "  m_Sources:\n  - sourceTransform: {fileID: 41}\n    weight: 1\n",
            encoding="utf-8",
        )
        extracted = con_layer.extract_unity_constraints(prefab, assets_root=tmp_dir)
        extract_ok = (
            len(extracted) == 3
            and extracted[0]["target"] == "Hips_L" and extracted[0]["kind"] == "rotation"
            and extracted[1]["target"] == "Skirt_SideA1.L" and extracted[2]["kind"] == "aim"
        )

        target_bones = {"SKEL_Pelvis", "SKEL_L_Thigh", "SKEL_Head"}
        src_parents = {"hips_l": "Hips", "skirt_sidea1.l": "Hips", "skirt_sidea2.l": "Skirt_SideA1.L", "eye_l": "Head"}
        resolve_func = lambda name: {"hips": "SKEL_Pelvis", "left leg": "SKEL_L_Thigh", "head": "SKEL_Head"}.get(name.strip().lower(), "SKEL_Pelvis")
        plan = con_layer.plan_constraints_for_rig(
            extracted, src_parent_lookup=src_parents, pb_bone_map_lower={}, resolve_bone_func=resolve_func,
            target_bones=set(target_bones), used_custom_bones=120, max_custom_bones=128,
            compute_tag_func=presets.compute_gtav_bone_tag, vanilla_tags=presets.VANILLA_RESERVED_BONE_TAGS,
        )
        splits = plan["weight_splits"]
        hips_weights = splits.get("hips_l", {})
        child_weights = splits.get("skirt_sidea2.l", {})
        plan_ok = (
            abs(hips_weights.get("SKEL_Pelvis", 0.0) - 0.5) < 1e-4
            and abs(hips_weights.get("SKEL_L_Thigh", 0.0) - 0.5) < 1e-4
            and abs(child_weights.get("SKEL_L_Thigh", 0.0) - 0.5) < 1e-4
            and len(plan["allocated_bones"]) == 1
            and plan["allocated_bones"][0]["name"].startswith("PB_CN_")
            and len(plan["runtime_candidates"]) == 1
        )

        # 3. INI roundtrip & multi-ped merge scoping
        ini_path = tmp_dir / "GTAVPhysBones.ini"
        con_alpha = {
            "model": "player_zero", "name": "PB_Con_A", "tag": 41001, "parent_name": "SKEL_Pelvis", "parent_tag": 56200,
            "kind": 0, "global_weight": 0.9, "axes_mask": 56, "solve_local": False,
            "rest_local_pos": (0.0, 0.1, 0.0), "rest_local_rot": (0.0, 0.0, 0.0, 1.0),
            "rest_obj_pos": (0.0, 0.1, 0.0), "rest_obj_rot": (0.0, 0.0, 0.0, 1.0), "aim_dir_obj": (0.0, 1.0, 0.0),
            "sources": [{"name": "SKEL_L_Thigh", "tag": 65478, "parent_tag": 56200, "weight": 0.5,
                         "rest_obj_pos": (0.1, 0.0, 0.0), "rest_obj_rot": (0.0, 0.0, 0.0, 1.0), "rest_local_rot": (0.0, 0.0, 0.0, 1.0)}],
        }
        ini_layer.export_physbone_asi_ini(ini_path, [], target_ped_model="all", constraint_records=[con_alpha])
        ini_layer.merge_physbone_asi_ini(
            ini_path, [], constraint_records=[dict(con_alpha, model="player_one", name="PB_Con_B", tag=41002)],
            own_constraint_models=("player_one",),
        )
        loaded_cons = ini_layer._load_ini_constraint_records(ini_path)
        ini_ok = len(loaded_cons) == 2 and {rec["model"] for rec in loaded_cons} == {"player_zero", "player_one"}

        # 4. C++ runtime harness compilation & execution
        binary = u2r_cloth_motion.build_harness(tmp_dir / "cpp_build", HARNESS, "u2r_constraints_harness") if os.name == "nt" else None
        cpp_ok = True if binary is None else subprocess.run([str(binary)], check=True, capture_output=True, text=True).stdout.split() == [
            "loaded=1", "rot=1", "parent=1", "aim=1", "snap=3"
        ]

    wired_ok = all(text in (repo / path).read_text(encoding="utf-8", errors="ignore") for path, text in (
        ("scripts/physbones_asi/u2r_constraints.hpp", "EvaluatePedConstraintsAndSync"),
        ("scripts/physbones_asi/gtav_physbones_config.hpp", "SelectConstraintsForModel"),
        ("scripts/physbones_asi/gtav_physbones.cpp", "EvaluatePedConstraintsAndSync"),
        ("scripts/common_tools/universal_gtav_builder.py", "u2r_constraints_layer"),
        ("unity_plugin/Assets/VRCAvatar2GTAV/Editor/U2RConstraintExport.cs", "VRCRotationConstraint"),
        ("unity_plugin/Assets/VRCAvatar2GTAV/Editor/Vrc2GtavCommandBuilder.cs", "U2RConstraintExport.Collect"),
    ))
    passed = thigh_ok and extract_ok and plan_ok and ini_ok and cpp_ok and wired_ok
    detail = f"thigh={thigh_ok} extract={extract_ok} plan={plan_ok} ini={ini_ok} cpp={cpp_ok} wired={wired_ok}"
    return print_status_result("U2R constraints beyond arm twist", passed, detail)
