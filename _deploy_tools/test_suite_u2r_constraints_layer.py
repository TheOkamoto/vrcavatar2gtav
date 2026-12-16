"""Constraints beyond arm twist: extraction, weight redirection, thigh roll, INI merge, and C++ solver."""

from __future__ import annotations

import inspect
import os
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace

import hand_skeleton_helper
import physbone_cfg_ini_layer as ini_layer
import physbone_presets_layer as presets
import u2r_cloth_motion
import u2r_constraints_layer as con_layer

SCRIPTS = Path(__file__).resolve().parents[1]
HARNESS = SCRIPTS / "physbones_asi" / "u2r_constraints_harness.cpp"


def _check_constraint_regressions(folder, print_status_result) -> bool:
    runtime = (SCRIPTS / "physbones_asi" / "gtav_physbones.cpp").read_text(encoding="utf-8")
    match = runtime.partition("if (slots[slot_idx].occupied &&")[2].partition(") {")[0]
    identity_ok = all(f"slots[slot_idx].{field} == {array}[cand_idx]" in match for field, array in (
        ("pedAddr", "candAddrs"), ("pedHandle", "candHandles"), ("modelHash", "candModels")))
    passed = print_status_result("Tracked ped reuse requires matching address, handle and model", identity_ok, " ".join(match.split()))

    # Identity parent and rotations. The ninth resolved source must not move the centroid.
    class RestMatrix:
        def __init__(self, position):
            self.position = position

        def inverted(self):
            return self

        def __matmul__(self, other):
            return other

        def to_translation(self):
            return SimpleNamespace(**dict(zip("xyz", self.position)))

        def to_quaternion(self):
            return SimpleNamespace(normalized=lambda: SimpleNamespace(x=0, y=0, z=0, w=1))

    positions = {"Root": (0, 0, 0), "Pivot": (2, 1, 0), "Left": (1, 2, 0), "Right": (9, 2, 0),
                 "Mirror": (3, 0, 0), "Far": (100, 0, 0)}
    rest = {name: SimpleNamespace(name=name, matrix_local=RestMatrix(pos), parent=None) for name, pos in positions.items()}
    rest["Pivot"].parent = rest["Root"]
    sources = [dict(name=name, weight=weight) for name, weight in (("Missing", 1), ("Right", 0.25), ("Left", 1))]
    sources += [dict(name="Left", weight=0.125) for _ in range(6)] + [dict(name="Far", weight=1)]
    candidates = [("Pivot", "pivot", dict(kind_id=kind, sources=sources, axes_mask=56, global_weight=1.0)) for kind in (3, 4)]
    candidates.append(("Pivot", "pivot", dict(candidates[0][2], aim_axis=(0, 0, 2), sources=[
        dict(name="Left", weight=1), dict(name="Mirror", weight=1)])))
    records = con_layer.build_constraint_runtime_records(
        candidates, "sample", SimpleNamespace(data=SimpleNamespace(bones=rest)), {}, {}, lambda name: name,
        presets.compute_gtav_bone_tag, {})
    directions = [record["aim_dir_obj"] for record in records]
    passed &= print_status_result("Aim and LookAt use only retained sources at rest",
                                  directions == [(0.0, 1.0, 0.0)] * 2 + [(0.0, 0.0, 1.0)], str(directions))
    return passed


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
        regressions_ok = _check_constraint_regressions(tmp_dir, print_status_result)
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

        # A constraint on a bone that lands on the game's own skeleton never becomes a runtime solver
        body_plan = con_layer.plan_constraints_for_rig(
            extracted, src_parent_lookup=src_parents, pb_bone_map_lower={"hips_l": "SKEL_Pelvis"}, resolve_bone_func=resolve_func,
            target_bones=set(target_bones), used_custom_bones=120, max_custom_bones=128,
            compute_tag_func=presets.compute_gtav_bone_tag, vanilla_tags=presets.VANILLA_RESERVED_BONE_TAGS,
        )
        plan_ok = plan_ok and not any(str(rec[0]).startswith("SKEL_") for rec in body_plan["runtime_candidates"])

        # A weighted constraint bone brings every custom bone above it, and nothing else
        needed = {"pb_leaf"}
        con_layer._close_over_custom_parents(needed, [{"name": name, "parent": parent} for name, parent in (
            ("PB_Root", "SKEL_Head"), ("PB_Mid", "PB_Root"), ("PB_Leaf", "PB_Mid"), ("PB_Other", "PB_Root"))])
        plan_ok = plan_ok and needed == {"pb_leaf", "pb_mid", "pb_root"}

        # The game turns its roll bones itself: no runtime solver on them either
        roll_plan = con_layer.plan_constraints_for_rig(
            extracted, src_parent_lookup=src_parents, pb_bone_map_lower={"hips_l": "RB_L_ThighRoll"}, resolve_bone_func=resolve_func,
            target_bones=set(target_bones) | {"RB_L_ThighRoll"}, used_custom_bones=120, max_custom_bones=128,
            compute_tag_func=presets.compute_gtav_bone_tag, vanilla_tags=presets.VANILLA_RESERVED_BONE_TAGS,
        )
        plan_ok = plan_ok and not any(rec[0] == "RB_L_ThighRoll" for rec in roll_plan["runtime_candidates"])

        # A child listed before its constrained parent still hangs from the bone made for that parent
        nested = [dict(extracted[2], target=name, parent=parent) for name, parent in (("Aim_Child", "Aim_Root"), ("Aim_Root", "Head"))]
        nest_plan = con_layer.plan_constraints_for_rig(
            nested, src_parent_lookup=src_parents, pb_bone_map_lower={}, resolve_bone_func=resolve_func,
            target_bones=set(target_bones), used_custom_bones=0, max_custom_bones=128,
            compute_tag_func=presets.compute_gtav_bone_tag, vanilla_tags=presets.VANILLA_RESERVED_BONE_TAGS,
        )
        made = {spec["src_name"]: spec for spec in nest_plan["allocated_bones"]}
        plan_ok = plan_ok and len(made) == 2 and made["Aim_Child"]["parent"] == made["Aim_Root"]["name"]

        # Position + Rotation on one object both reach the ped, on one bone; a copy of either adds nothing
        pair = [dict(extracted[2], target="Con_Bone", parent="Head", target_path="Head/Con_Bone", kind=kind, axes_mask=mask)
                for kind, mask in (("position", 7), ("rotation", 56), ("rotation", 56))]
        pair_plan = con_layer.plan_constraints_for_rig(
            pair, src_parent_lookup=src_parents, pb_bone_map_lower={}, resolve_bone_func=resolve_func,
            target_bones=set(target_bones), used_custom_bones=0, max_custom_bones=128,
            compute_tag_func=presets.compute_gtav_bone_tag, vanilla_tags=presets.VANILLA_RESERVED_BONE_TAGS,
        )
        stacked = pair_plan["runtime_candidates"]
        plan_ok = plan_ok and len(pair_plan["allocated_bones"]) == 1 and len({rec[0] for rec in stacked}) == 1
        plan_ok = plan_ok and [rec[2]["kind"] for rec in stacked] == ["position", "rotation"]

        # A first constraint with no usable source leaves the bone alone: the next one must not move its weights
        lost = [dict(pair[0], sources=[{"name": "Nowhere", "weight": 1.0}]), dict(pair[1], axes_mask=63)]
        lost_plan = con_layer.plan_constraints_for_rig(
            lost, src_parent_lookup=src_parents, pb_bone_map_lower={}, resolve_bone_func=resolve_func,
            target_bones=set(target_bones), used_custom_bones=0, max_custom_bones=128,
            compute_tag_func=presets.compute_gtav_bone_tag, vanilla_tags=presets.VANILLA_RESERVED_BONE_TAGS,
            armature_bones_lower={"con_bone", "head", "left leg"},
        )
        plan_ok = plan_ok and not lost_plan["runtime_candidates"] and "con_bone" not in lost_plan["weight_splits"]

        # A plain bone between two constrained ones: the lower new bone still hangs from the upper new bone
        chain_parents = dict(src_parents, **{"mid": "Aim_Root", "aim_root": "Head"})
        chain = [dict(extracted[2], target=name, parent=parent) for name, parent in (("Aim_Child", "Mid"), ("Aim_Root", "Head"))]
        chain_plan = con_layer.plan_constraints_for_rig(
            chain, src_parent_lookup=chain_parents, pb_bone_map_lower={},
            resolve_bone_func=lambda name: "SKEL_Head",
            target_bones=set(target_bones), used_custom_bones=0, max_custom_bones=128,
            compute_tag_func=presets.compute_gtav_bone_tag, vanilla_tags=presets.VANILLA_RESERVED_BONE_TAGS,
        )
        made = {spec["src_name"]: spec for spec in chain_plan["allocated_bones"]}
        plan_ok = plan_ok and made["Aim_Child"]["parent"] == made["Aim_Root"]["name"]

        # A story character's post-NDMF bake (collider_bake) must not feed the planner: its gimmick
        # constraints moved breast, neck and twist weights (Airi Mini Stack went from 19 to 107 bones)
        prepare_src = inspect.getsource(con_layer.prepare_blender_constraint_plan)
        plan_ok = plan_ok and "collider_bake" not in prepare_src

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
            "loaded=1", "rot=1", "parent=1", "aim=1", "missing=1", "stacked=1", "snap=7"
        ]

    wired_ok = all(text in (repo / path).read_text(encoding="utf-8", errors="ignore") for path, text in (
        ("scripts/physbones_asi/u2r_constraints.hpp", "EvaluatePedConstraintsAndSync"),
        ("scripts/physbones_asi/gtav_physbones_config.hpp", "SelectConstraintsForModel"),
        ("scripts/physbones_asi/gtav_physbones.cpp", "EvaluatePedConstraintsAndSync"),
        ("scripts/common_tools/universal_gtav_builder.py", "u2r_constraints_layer"),
        ("unity_plugin/Assets/VRCAvatar2GTAV/Editor/U2RConstraintExport.cs", "VRCRotationConstraint"),
        ("unity_plugin/Assets/VRCAvatar2GTAV/Editor/Vrc2GtavCommandBuilder.cs", "U2RConstraintExport.Collect"),
    ))
    passed = regressions_ok and thigh_ok and extract_ok and plan_ok and ini_ok and cpp_ok and wired_ok
    detail = f"thigh={thigh_ok} extract={extract_ok} plan={plan_ok} ini={ini_ok} cpp={cpp_ok} wired={wired_ok}"
    return print_status_result("U2R constraints beyond arm twist", passed, detail)
