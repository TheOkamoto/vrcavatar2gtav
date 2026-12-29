#!/usr/bin/env python3
"""
test_mod_suite.py
=================
Layer 4 of 4 (Public CLI Entrypoint & Validation Suite Facade).

Aggregates all automated validation suites from:
  - `test_suite_core_layer`: syntax, paths, dummies, RPF headers, i18n, AST/C++ quality
  - `test_suite_unity_physbones_layer`: Unity scenes, PhysBones packer, orphan cleanup
  - `test_suite_extensions_layer`: interchangeability, custom hair, MA, universal NPC
"""

import argparse
import os
import sys
from pathlib import Path
from typing import Any, List

CURRENT_SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT_DIR = (
    CURRENT_SCRIPT_DIR.parent
    if CURRENT_SCRIPT_DIR.name == "_deploy_tools"
    else CURRENT_SCRIPT_DIR.parent.parent
)
sys.path.insert(0, str(PROJECT_ROOT_DIR / "_deploy_tools"))
sys.path.insert(0, str(CURRENT_SCRIPT_DIR))
sys.path.insert(0, str(PROJECT_ROOT_DIR / "_deploy_tools" / "animator"))
sys.path.insert(0, str(CURRENT_SCRIPT_DIR / "animator"))

try:
    import vrc2gtav_i18n as i18n
    import vrc2gtav_paths as project_paths
    from test_suite_core_layer import (
        _PRUNED_WALK_DIRS,
        _has_invalid_short_identifier_parts,
        _iter_project_python_files,
        extract_placeholder_fields,
        print_status_result,
        remember_suite_language,
        resolve_startup_language,
        test_code_quality_and_mirror_sync,
        test_compiled_drawables_and_textures,
        test_deployed_rpf_encryption_headers,
        test_dummy_mesh_integrity,
        test_i18n_catalog_integrity,
        test_path_resolution,
        run_ped_bone_budget_checks,
        test_python_syntax_compilation,
        test_source_templates_and_dummies,
    )
    from test_suite_unity_physbones_layer import (
        test_unity_scene_and_fallbacks,
    )
    from test_suite_extensions_layer import (
        test_avatar_interchangeability,
        test_custom_unity_hair_support,
        test_first_run_modular_avatar_and_error_handling,
        test_universal_npc_pipeline,
    )
    from test_suite_restore_multislot_layer import (
        test_restore_and_multislot_regressions,
    )
    from test_suite_enhanced_layer import (
        test_enhanced_unit_tests,
    )
except ImportError:
    from common_tools import vrc2gtav_i18n as i18n
    from common_tools import vrc2gtav_paths as project_paths
    from common_tools.test_suite_core_layer import (
        _PRUNED_WALK_DIRS,
        _has_invalid_short_identifier_parts,
        _iter_project_python_files,
        extract_placeholder_fields,
        print_status_result,
        remember_suite_language,
        resolve_startup_language,
        test_code_quality_and_mirror_sync,
        test_compiled_drawables_and_textures,
        test_deployed_rpf_encryption_headers,
        test_dummy_mesh_integrity,
        test_i18n_catalog_integrity,
        test_path_resolution,
        run_ped_bone_budget_checks,
        test_python_syntax_compilation,
        test_source_templates_and_dummies,
    )
    from common_tools.test_suite_unity_physbones_layer import (
        test_unity_scene_and_fallbacks,
    )
    from common_tools.test_suite_extensions_layer import (
        test_avatar_interchangeability,
        test_custom_unity_hair_support,
        test_first_run_modular_avatar_and_error_handling,
        test_universal_npc_pipeline,
    )
    from common_tools.test_suite_restore_multislot_layer import (
        test_restore_and_multislot_regressions,
    )
    from common_tools.test_suite_enhanced_layer import (
        test_enhanced_unit_tests,
    )


def test_ma_shape_changer_and_manual_shrink() -> bool:
    """Verify MA ShapeChanger Delete/Set, BlendshapeSync RemapCurve, and manual Shrink_* culling."""
    import tempfile
    from types import SimpleNamespace
    import blendshape_helper
    import modular_avatar_helper
    import modular_avatar_yaml_layer

    suite_ok = True
    prefab_yaml = (
        "%YAML 1.1\n"
        "%TAG !u! tag:unity3d.com,2011:\n"
        "--- !u!1 &1001\n"
        "GameObject:\n"
        "  m_Name: DressTop\n"
        "  m_IsActive: 1\n"
        "--- !u!4 &2001\n"
        "Transform:\n"
        "  m_GameObject: {fileID: 1001}\n"
        "  m_Father: {fileID: 0}\n"
        "--- !u!114 &3001\n"
        "MonoBehaviour:\n"
        "  m_GameObject: {fileID: 1001}\n"
        "  m_Enabled: 1\n"
        f"  m_Script: {{fileID: 11500000, guid: {modular_avatar_yaml_layer.MA_SHAPE_CHANGER_GUID}, type: 3}}\n"
        "  m_inverted: 0\n"
        "  m_shapes:\n"
        "  - Object:\n"
        "      referencePath: Body_base\n"
        "      targetObject: {fileID: 0}\n"
        "    ShapeName: Shrink_Chest1\n"
        "    ChangeType: 0\n"
        "    Value: 100\n"
        "  - Object:\n"
        "      referencePath: Body_base\n"
        "      targetObject: {fileID: 0}\n"
        "    ShapeName: Toe_highheels\n"
        "    ChangeType: 1\n"
        "    Value: 100\n"
        "  - Object:\n"
        "      referencePath: Body_base\n"
        "      targetObject: {fileID: 0}\n"
        "    ShapeName: Shrink_Foot\n"
        "    ChangeType: 1\n"
        "    Value: 3\n"
        "  m_threshold: 0.015\n"
        "--- !u!114 &3002\n"
        "MonoBehaviour:\n"
        "  m_GameObject: {fileID: 1001}\n"
        "  m_Enabled: 1\n"
        f"  m_Script: {{fileID: 11500000, guid: {modular_avatar_yaml_layer.MA_BLENDSHAPE_SYNC_GUID}, type: 3}}\n"
        "  Bindings:\n"
        "  - ReferenceMesh:\n"
        "      referencePath: Body_base\n"
        "      targetObject: {fileID: 0}\n"
        "    Blendshape: Breasts_big\n"
        "    LocalBlendshape: Chest_Fit\n"
        "    RemapCurve:\n"
        "      serializedVersion: 2\n"
        "      m_Curve:\n"
        "      - time: 0\n"
        "        value: 10\n"
        "      - time: 100\n"
        "        value: 80\n"
    )
    with tempfile.TemporaryDirectory() as tmp_dir:
        prefab_file = Path(tmp_dir) / "MockMA.prefab"
        prefab_file.write_text(prefab_yaml, encoding="utf-8")
        plan_res = modular_avatar_helper.build_modular_avatar_bake_plan(
            prefab_file,
            assets_root=tmp_dir,
            resolve_materials=False,
        )

    del_items = plan_res.get("shape_changer_deletes") or []
    set_weights = (plan_res.get("shape_changer_weights") or {}).get("Body_base", {})
    sync_items = plan_res.get("blendshape_syncs") or []
    yaml_parse_ok = (
        len(del_items) == 1
        and del_items[0]["mesh"] == "Body_base"
        and del_items[0]["shape_name"] == "Shrink_Chest1"
        and abs(float(del_items[0]["threshold"]) - 0.015) < 1e-6
        and abs(float(set_weights.get("Toe_highheels", 0.0)) - 1.0) < 1e-6
        and abs(float(set_weights.get("Shrink_Foot", 0.0)) - 0.03) < 1e-6
        and "Shrink_Chest1" not in set_weights
        and len(sync_items) == 1
        and len(sync_items[0].get("remap_curve", ())) == 2
        and abs(blendshape_helper.evaluate_ma_remap_curve(0.5, sync_items[0]["remap_curve"]) - 0.45) < 1e-6
    )

    class _MockVec:
        def __init__(self, vec_len: float) -> None:
            self.value = vec_len

        def __sub__(self, other_vec: "_MockVec") -> object:
            return SimpleNamespace(length=abs(self.value - other_vec.value))

    def _make_vec(vec_len: float) -> object:
        return _MockVec(vec_len)

    def _make_kblocks(entries: dict) -> object:
        blocks = [SimpleNamespace(name="Basis", value=0.0, data=entries["Basis"])]
        for key_name, key_spec in entries.items():
            if key_name == "Basis":
                continue
            weight_val, pts_list = key_spec
            blocks.append(SimpleNamespace(name=key_name, value=weight_val, data=pts_list))
        lookup_map = {blk.name: blk for blk in blocks}

        class _BlockCollection(list):
            def get(self, name_str: str, default_val: object = None) -> object:
                return lookup_map.get(name_str, default_val)

            def __contains__(self, name_str: object) -> bool:
                return name_str in lookup_map

            def __getitem__(self, item_key: object) -> object:
                if isinstance(item_key, (int, slice)):
                    return super().__getitem__(item_key)
                return lookup_map[item_key]

        return _BlockCollection(blocks)

    zero_pts = [SimpleNamespace(co=_make_vec(0.0)) for _ in range(4)]
    del_pts = [SimpleNamespace(co=_make_vec(0.05 if idx == 1 else 0.0)) for idx in range(4)]
    shrink_pts = [SimpleNamespace(co=_make_vec(0.001 if idx >= 2 else 0.0)) for idx in range(4)]

    body_obj = SimpleNamespace(
        name="Body_base",
        type="MESH",
        data=SimpleNamespace(
            vertices=[None, None, None, None],
            shape_keys=SimpleNamespace(
                key_blocks=_make_kblocks(
                    {
                        "Basis": zero_pts,
                        "Breasts_big": (0.5, zero_pts),
                        "Toe_highheels": (0.7, zero_pts),
                        "Shrink_Foot": (0.0, zero_pts),
                        "Shrink_Chest1": (0.0, del_pts),
                        "Shrink_Upper_arm": (1.0, shrink_pts),
                    }
                )
            ),
        ),
    )
    dress_first = SimpleNamespace(
        name="DressTop",
        type="MESH",
        data=SimpleNamespace(
            vertices=[None],
            shape_keys=SimpleNamespace(key_blocks=_make_kblocks({"Basis": zero_pts[:1], "Chest_Fit": (0.0, zero_pts[:1])})),
        ),
    )
    dress_second = SimpleNamespace(
        name="DressTop.001",
        type="MESH",
        data=SimpleNamespace(
            vertices=[None],
            shape_keys=SimpleNamespace(key_blocks=_make_kblocks({"Basis": zero_pts[:1], "Chest_Fit": (0.0, zero_pts[:1])})),
        ),
    )
    mock_bpy = SimpleNamespace(data=SimpleNamespace(objects=[body_obj, dress_first, dress_second]))
    sync_summary = blendshape_helper.apply_ma_shape_changers_and_syncs(mock_bpy, plan_res)
    del_rules = blendshape_helper.collect_shape_deleted_vertex_rules(body_obj, plan_res)
    blender_rules_ok = (
        abs(body_obj.data.shape_keys.key_blocks["Toe_highheels"].value - 1.0) < 1e-6
        and abs(body_obj.data.shape_keys.key_blocks["Shrink_Foot"].value - 0.03) < 1e-6
        and abs(dress_first.data.shape_keys.key_blocks["Chest_Fit"].value - 0.45) < 1e-6
        and abs(dress_second.data.shape_keys.key_blocks["Chest_Fit"].value - 0.45) < 1e-6
        and sync_summary["synced_blendshapes"] == 2
        and del_rules["any_verts"] == {1}
        and del_rules["all_verts"] == {2, 3}
    )

    shinano_scene = (
        Path("E:/waifuv4/Assets/Shinano.unity")
        if sys.platform.startswith("win")
        else Path("/mnt/e/waifuv4/Assets/Shinano.unity")
    )
    noctis_ok = True
    if shinano_scene.is_file():
        assets_dir = str(shinano_scene.parent)
        noctis_plan = modular_avatar_helper.build_modular_avatar_bake_plan(
            shinano_scene,
            avatar_name="Shinano Noctis Marine",
            assets_root=assets_dir,
            resolve_materials=False,
        )
        noctis_del_shapes = {entry["shape_name"] for entry in noctis_plan.get("shape_changer_deletes") or ()}
        noctis_set_body = (noctis_plan.get("shape_changer_weights") or {}).get("Body_base", {})
        noctis_set_tights = (noctis_plan.get("shape_changer_weights") or {}).get("Tights", {})
        noctis_ok = (
            len(noctis_del_shapes) >= 15
            and {"Shrink_Chest1", "Shrink_Chest2", "Shrink_Foot"}.issubset(noctis_del_shapes)
            and abs(float(noctis_set_body.get("Toe_highheels", 0.0)) - 1.0) < 1e-6
            and abs(float(noctis_set_body.get("Shrink_Foot", 0.0)) - 0.03) < 1e-6
            and abs(float(noctis_set_tights.get("Toe_highheels", 0.0)) - 1.0) < 1e-6
        )

    suite_ok = yaml_parse_ok and blender_rules_ok and noctis_ok
    segment_guard_ok = (
        not _has_invalid_short_identifier_parts("axis_x")
        and not _has_invalid_short_identifier_parts("eixo_x")
        and not _has_invalid_short_identifier_parts("world_z_offset")
        and not _has_invalid_short_identifier_parts("u_coord")
        and not _has_invalid_short_identifier_parts("ma_plan_id")
        and _has_invalid_short_identifier_parts("ch_k")
        and _has_invalid_short_identifier_parts("vg_nm")
        and _has_invalid_short_identifier_parts("w_val")
        and _has_invalid_short_identifier_parts("act_m")
    )
    extra_checks_passed = _verify_model_prefab_menu_toggle_and_skin_selection()
    return print_status_result(
        "MA ShapeChanger Delete/Set, BlendshapeSync RemapCurve & manual Shrink_* culling",
        suite_ok and segment_guard_ok and extra_checks_passed,
        f"yaml={yaml_parse_ok} rules={blender_rules_ok} noctis={noctis_ok} seg_guard={segment_guard_ok} extra={extra_checks_passed}",
    )


def _verify_model_prefab_menu_toggle_and_skin_selection() -> bool:
    """Verify skin/primary-FBX selection, MA MenuItem defaults, Model Prefab overrides, and contour sync."""
    import tempfile
    from types import SimpleNamespace
    import blendshape_helper
    import blendshape_unity_yaml_layer
    import modular_avatar_helper
    import modular_avatar_yaml_layer
    import universal_gtav_rigging_layer

    skin_checks_passed = (
        not blendshape_helper.is_body_or_face_skin_mesh("Head Item Base")
        and not blendshape_helper.is_body_or_face_skin_mesh("Attachable sleeves")
        and not blendshape_helper.is_body_or_face_skin_mesh("Tights")
        and not blendshape_helper.is_body_or_face_skin_mesh("Bunny Tail")
        and blendshape_helper.is_body_or_face_skin_mesh("Body_base")
        and blendshape_helper.is_body_or_face_skin_mesh("Head")
    )

    with tempfile.TemporaryDirectory() as temp_dir:
        root_dir = Path(temp_dir)
        avatar_fbx = root_dir / "Avatar_kisekae.fbx"
        accessory_fbx = root_dir / "Accessory_Ear.fbx"
        avatar_fbx.write_bytes(b"Kaydara FBX Binary  \x00\x1a\x00")
        accessory_fbx.write_bytes(b"Kaydara FBX Binary  \x00\x1a\x00")
        orig_blendshape_reader = blendshape_unity_yaml_layer.extract_fbx_blendshape_names
        try:
            blendshape_unity_yaml_layer.extract_fbx_blendshape_names = lambda _path: {}
            mock_plan = {
                "active_meshes_by_fbx": {
                    str(avatar_fbx): ["Body_base", "Body"],
                    str(accessory_fbx): ["Head Item Base", "Accessory Ear"],
                },
            }
            chosen_fbx = universal_gtav_rigging_layer.select_primary_avatar_fbx(
                [accessory_fbx, avatar_fbx], ma_plan=mock_plan
            )
            primary_fbx_passed = chosen_fbx == avatar_fbx
        finally:
            blendshape_unity_yaml_layer.extract_fbx_blendshape_names = orig_blendshape_reader

        menu_scene = root_dir / "MenuToggleScene.prefab"
        menu_yaml = (
            "%YAML 1.1\n"
            "%TAG !u! tag:unity3d.com,2011:\n"
            "--- !u!1 &101\n"
            "GameObject:\n"
            "  m_Name: TestAvatar\n"
            "  m_IsActive: 1\n"
            "--- !u!4 &201\n"
            "Transform:\n"
            "  m_GameObject: {fileID: 101}\n"
            "  m_Father: {fileID: 0}\n"
            "--- !u!1 &102\n"
            "GameObject:\n"
            "  m_Name: Tights\n"
            "  m_IsActive: 1\n"
            "--- !u!4 &202\n"
            "Transform:\n"
            "  m_GameObject: {fileID: 102}\n"
            "  m_Father: {fileID: 201}\n"
            "--- !u!137 &302\n"
            "SkinnedMeshRenderer:\n"
            "  m_GameObject: {fileID: 102}\n"
            "  m_Enabled: 1\n"
            "  m_Mesh: {fileID: 4300000, guid: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa, type: 3}\n"
            "--- !u!1 &103\n"
            "GameObject:\n"
            "  m_Name: StylingOffBtn\n"
            "  m_IsActive: 1\n"
            "--- !u!4 &203\n"
            "Transform:\n"
            "  m_GameObject: {fileID: 103}\n"
            "  m_Father: {fileID: 201}\n"
            "--- !u!114 &403\n"
            "MonoBehaviour:\n"
            "  m_GameObject: {fileID: 103}\n"
            "  m_Enabled: 1\n"
            f"  m_Script: {{fileID: 11500000, guid: {modular_avatar_yaml_layer.MA_MENU_ITEM_GUID}, type: 3}}\n"
            "  isDefault: 0\n"
            "--- !u!114 &503\n"
            "MonoBehaviour:\n"
            "  m_GameObject: {fileID: 103}\n"
            "  m_Enabled: 1\n"
            f"  m_Script: {{fileID: 11500000, guid: {modular_avatar_yaml_layer.MA_OBJECT_TOGGLE_GUID}, type: 3}}\n"
            "  m_objects:\n"
            "  - Object:\n"
            "      referencePath: Tights\n"
            "    Active: 0\n"
            "--- !u!1 &104\n"
            "GameObject:\n"
            "  m_Name: SiblingDisabledOutfit\n"
            "  m_IsActive: 0\n"
            "--- !u!4 &204\n"
            "Transform:\n"
            "  m_GameObject: {fileID: 104}\n"
            "  m_Father: {fileID: 201}\n"
            "--- !u!1 &105\n"
            "GameObject:\n"
            "  m_Name: Tights\n"
            "  m_IsActive: 1\n"
            "--- !u!4 &205\n"
            "Transform:\n"
            "  m_GameObject: {fileID: 105}\n"
            "  m_Father: {fileID: 204}\n"
            "--- !u!137 &305\n"
            "SkinnedMeshRenderer:\n"
            "  m_GameObject: {fileID: 105}\n"
            "  m_Enabled: 1\n"
            "  m_Mesh: {fileID: 4300000, guid: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa, type: 3}\n"
            "--- !u!1 &106\n"
            "GameObject:\n"
            "  m_Name: OptionalCuff\n"
            "  m_IsActive: 1\n"
            "--- !u!4 &206\n"
            "Transform:\n"
            "  m_GameObject: {fileID: 106}\n"
            "  m_Father: {fileID: 201}\n"
            "--- !u!137 &306\n"
            "SkinnedMeshRenderer:\n"
            "  m_GameObject: {fileID: 106}\n"
            "  m_Enabled: 1\n"
            "  m_Mesh: {fileID: 4300000, guid: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa, type: 3}\n"
            "--- !u!114 &506\n"
            "MonoBehaviour:\n"
            "  m_GameObject: {fileID: 103}\n"
            "  m_Enabled: 1\n"
            "  m_Name: DefaultDisabler\n"
            "--- !u!114 &507\n"
            "MonoBehaviour:\n"
            "  m_GameObject: {fileID: 101}\n"
            "  m_Enabled: 1\n"
            f"  m_Script: {{fileID: 11500000, guid: {modular_avatar_yaml_layer.MA_OBJECT_TOGGLE_GUID}, type: 3}}\n"
            "  m_objects:\n"
            "  - Object:\n"
            "      referencePath: OptionalCuff\n"
            "    Active: 0\n"
        )
        menu_scene.write_text(menu_yaml, encoding="utf-8")
        menu_plan = modular_avatar_helper.build_modular_avatar_bake_plan(
            menu_scene, avatar_name="TestAvatar", assets_root=temp_dir, resolve_materials=False
        )
        menu_toggle_passed = (
            "Tights" in menu_plan.get("active_meshes", ())
            and "Tights" not in menu_plan.get("disabled_meshes", ())
            and "OptionalCuff" in menu_plan.get("disabled_meshes", ())
        )

        mat_dir = root_dir / "1_Hoodie"
        mat_dir.mkdir(parents=True, exist_ok=True)
        default_mat_guid = "11111111111111111111111111111111"
        override_mat_guid = "22222222222222222222222222222222"
        default_mat = mat_dir / "DefaultMat.mat"
        override_mat = mat_dir / "NavyMat.mat"
        default_mat.write_text("%YAML 1.1\nMaterial:\n  m_Name: DefaultMat\n", encoding="utf-8")
        override_mat.write_text("%YAML 1.1\nMaterial:\n  m_Name: NavyMat\n", encoding="utf-8")
        (root_dir / "ModelOutfit.fbx.meta").write_text(
            "fileFormatVersion: 2\nModelImporter:\n  externalObjects:\n"
            "  - first:\n      type: UnityEngine:Material\n      assembly: UnityEngine.CoreModule\n"
            "      name: HoodSlot\n"
            f"    second: {{fileID: 2100000, guid: {default_mat_guid}, type: 2}}\n",
            encoding="utf-8",
        )
        model_fbx = root_dir / "ModelOutfit.fbx"
        model_fbx.write_bytes(b"Kaydara FBX Binary  \x00\x1a\x00")
        orig_mesh_slots = blendshape_unity_yaml_layer.extract_fbx_model_meshes_and_materials
        try:
            blendshape_unity_yaml_layer.extract_fbx_model_meshes_and_materials = lambda _path: {
                "HoodMesh": ["HoodSlot"],
                "PantiesMesh": ["HoodSlot"],
            }
            fake_mods = [
                {"target_fid": "7001", "property": "m_objects.Array.data[0].Object.targetObject", "value": "", "ref_fid": "9901", "ref_guid": ""},
                {"target_fid": "7001", "property": "m_objects.Array.data[0].Object.referencePath", "value": "OutfitRoot/PantiesMesh", "ref_fid": "0", "ref_guid": ""},
                {"target_fid": "9901", "property": "m_TagString", "value": "EditorOnly", "ref_fid": "0", "ref_guid": ""},
                {"target_fid": "8001", "property": "m_Materials.Array.data[0]", "value": "", "ref_fid": "2100000", "ref_guid": override_mat_guid},
            ]
            payload_res = blendshape_unity_yaml_layer.collect_model_prefab_instance_payload(
                model_fbx,
                fake_mods,
                model_fbx,
                lambda _guids, _anchor: {default_mat_guid: default_mat, override_mat_guid: override_mat},
                lambda guids, _anchor, _resolved: [{"name": "NavyMat" if gid == override_mat_guid else "DefaultMat"} for gid in guids],
            )
            model_payload_passed = (
                payload_res.get("mesh_names") == ["HoodMesh"]
                and payload_res.get("disabled_meshes") == ["PantiesMesh"]
                and payload_res.get("mesh_materials", {}).get("HoodMesh", [{}])[0].get("name") == "NavyMat"
            )
            blendshape_unity_yaml_layer.extract_fbx_model_meshes_and_materials = lambda _path: {
                "HandleMesh": [],
                "MoveMesh": [],
            }
            disabled_gizmo_mods = [
                {"target_fid": "1001", "property": "m_IsActive", "value": "0", "ref_fid": "0", "ref_guid": ""},
                {"target_fid": "1002", "property": "m_IsActive", "value": "0", "ref_fid": "0", "ref_guid": ""},
                {"target_fid": "1003", "property": "m_LocalScale.x", "value": "0", "ref_fid": "0", "ref_guid": ""},
                {"target_fid": "1004", "property": "m_LocalScale.x", "value": "0", "ref_fid": "0", "ref_guid": ""},
            ]
            gizmo_payload = blendshape_unity_yaml_layer.collect_model_prefab_instance_payload(
                model_fbx,
                disabled_gizmo_mods,
                model_fbx,
                lambda _guids, _anchor: {},
                lambda _guids, _anchor, _resolved: [],
            )
            gizmo_state = {
                "active_meshes": [],
                "active_meshes_by_fbx": {},
                "mesh_materials": {},
                "active_mat_guids_set": set(),
                "explicit_disabled": set(),
                "fbx_instances": [],
                "attach_items": [],
            }
            registered_fbx_list = []
            blendshape_unity_yaml_layer.register_model_prefab_instance_in_plan(
                model_fbx,
                "scene_gizmo",
                gizmo_payload,
                None,
                True,
                lambda fbx_arg, is_outfit=False: registered_fbx_list.append(fbx_arg),
                gizmo_state,
            )
            model_payload_passed = (
                model_payload_passed
                and gizmo_payload.get("mesh_names") == []
                and set(gizmo_payload.get("disabled_meshes", ())) == {"HandleMesh", "MoveMesh"}
                and not registered_fbx_list
                and not gizmo_state["fbx_instances"]
            )
        finally:
            blendshape_unity_yaml_layer.extract_fbx_model_meshes_and_materials = orig_mesh_slots

    class _MockContourBlocks:
        def __init__(self, entries: dict) -> None:
            self.entries = {name: SimpleNamespace(name=name, value=float(val)) for name, val in entries.items()}

        def __contains__(self, key_name: str) -> bool:
            return key_name in self.entries

        def __getitem__(self, key_name: str) -> object:
            return self.entries[key_name]

        def __iter__(self):
            return iter(self.entries.values())

    body_obj = SimpleNamespace(name="Body_base", type="MESH", data=SimpleNamespace(shape_keys=SimpleNamespace(key_blocks=_MockContourBlocks({"Breasts_big": 1.0, "Hip_big": 0.75}))))
    jacket_obj = SimpleNamespace(name="HoodieMesh", type="MESH", data=SimpleNamespace(shape_keys=SimpleNamespace(key_blocks=_MockContourBlocks({"Breasts_big": 0.0, "Hip_big": 0.0}))))
    explicit_obj = SimpleNamespace(name="OverrideCoat", type="MESH", data=SimpleNamespace(shape_keys=SimpleNamespace(key_blocks=_MockContourBlocks({"Breasts_big": 0.0}))))
    contour_plan = {"loaded": True, "shape_changer_weights": {"OverrideCoat": {"Breasts_big": 0.0}}, "blendshape_syncs": []}
    # both spellings on one retargeted mesh: the one already set stays alone, else only the skin's spelling is set
    def _spelled(name: str, entries: dict) -> object:
        keys = SimpleNamespace(key_blocks=_MockContourBlocks(entries))
        return SimpleNamespace(name=name, type="MESH", data=SimpleNamespace(shape_keys=keys))

    set_twice = _spelled("RetargetedBikini", {"Breasts_Big": 0.0, "Breasts_big": 1.0})
    unset_twice = _spelled("RetargetedTop", {"Breasts_Big": 0.0, "Breasts_big": 0.0})
    contour_bpy = SimpleNamespace(data=SimpleNamespace(objects=[body_obj, jacket_obj, explicit_obj, set_twice, unset_twice]))
    blendshape_helper.apply_ma_shape_changers_and_syncs(contour_bpy, contour_plan)
    contour_passed = (
        abs(float(jacket_obj.data.shape_keys.key_blocks["Breasts_big"].value) - 1.0) < 1e-6
        and abs(float(jacket_obj.data.shape_keys.key_blocks["Hip_big"].value) - 0.75) < 1e-6
        and abs(float(explicit_obj.data.shape_keys.key_blocks["Breasts_big"].value)) < 1e-6
        and all(abs(float(mesh.data.shape_keys.key_blocks["Breasts_Big"].value)) < 1e-6
                and abs(float(mesh.data.shape_keys.key_blocks["Breasts_big"].value) - 1.0) < 1e-6
                for mesh in (set_twice, unset_twice))
    )

    fbx_points_sample = {"Head": (0.0, 0.0, 1.40), "BunnyEarL": (0.03, 0.0, 1.60)}
    matched_arm_scale_corr = modular_avatar_yaml_layer.compute_bone_unit_scale_correction(
        fbx_points_sample,
        {
            "Head": [[0.0615, 0.0, 0.0, 0.0], [0.0, 0.0615, 0.0, 0.0], [0.0, 0.0, 0.0615, 1.26], [0.0, 0.0, 0.0, 1.0]],
            "BunnyEarL": [[0.0615, 0.0, 0.0, 0.027], [0.0, 0.0615, 0.0, 0.0], [0.0, 0.0, 0.0615, 1.44], [0.0, 0.0, 0.0, 1.0]],
        },
        fbx_col_norm=0.0683,
    )
    centimeter_mismatch_corr = modular_avatar_yaml_layer.compute_bone_unit_scale_correction(
        fbx_points_sample,
        {
            "Head": [[100.0, 0.0, 0.0, 0.0], [0.0, 100.0, 0.0, 0.0], [0.0, 0.0, 100.0, 1.40], [0.0, 0.0, 0.0, 1.0]],
            "BunnyEarL": [[100.0, 0.0, 0.0, 0.03], [0.0, 100.0, 0.0, 0.0], [0.0, 0.0, 100.0, 1.60], [0.0, 0.0, 0.0, 1.0]],
        },
        fbx_col_norm=1.0,
    )
    bone_unit_scale_passed = abs(matched_arm_scale_corr - 1.0) < 1e-6 and abs(centimeter_mismatch_corr - 0.01) < 1e-4
    # Base Armature scaled x1.125 in the scene: scene poses must map back onto the unscaled base FBX rest
    joint_pts = {"Hips": (0.0, -0.02, 0.675), "Spine": (0.0, -0.02, 0.71), "Neck": (0.0, 0.01, 0.97), "Upper_leg_L": (0.08, 0.0, 0.62), "Upper_arm_L": (0.15, 0.0, 0.93), "Hair_Root": (0.0, 0.0, 2.0)}
    scaled_mats = {bone_key: [[1.125, 0.0, 0.0, joint_point[0] * 1.125], [0.0, 1.125, 0.0, joint_point[1] * 1.125], [0.0, 0.0, 1.125, joint_point[2] * 1.125], [0.0, 0.0, 0.0, 1.0]] for bone_key, joint_point in joint_pts.items()}
    scene_fit = modular_avatar_yaml_layer.fit_scene_to_base_similarity(joint_pts, scaled_mats)
    mapped_rows = modular_avatar_yaml_layer.apply_similarity_to_matrix_rows(scaled_mats["Neck"], *scene_fit) if scene_fit else None
    bone_unit_scale_passed = bone_unit_scale_passed and bool(
        scene_fit and abs(scene_fit[0] - 1.0 / 1.125) < 1e-6 and abs(mapped_rows[2][3] - 0.97) < 1e-6 and abs(mapped_rows[0][0] - 1.0) < 1e-6
        and modular_avatar_yaml_layer.fit_scene_to_base_similarity(joint_pts, {key: [[1, 0, 0, joint_point[0]], [0, 1, 0, joint_point[1]], [0, 0, 1, joint_point[2]], [0, 0, 0, 1]] for key, joint_point in joint_pts.items()}) is None
    )

    import subprocess
    from PIL import Image as pil_image
    import npc_registry_helper
    import ped_damage_helper
    import universal_atlas_builder

    atlas_grid_passed = False
    with tempfile.TemporaryDirectory() as atlas_temp_dir:
        atlas_project_dir = Path(atlas_temp_dir) / "Proj"
        tex_dir = atlas_project_dir / "Assets" / "Textures"
        mats_dir = atlas_project_dir / "Assets" / "Materials"
        out_atlas_dir = Path(atlas_temp_dir) / "Out"
        tex_dir.mkdir(parents=True, exist_ok=True)
        mats_dir.mkdir(parents=True, exist_ok=True)
        source_dummy_fbx = atlas_project_dir / "Assets" / "Avatar.fbx"
        source_dummy_fbx.write_bytes(b"Kaydara FBX Binary  \x00\x1a\x00")
        for idx in range(20):
            tex_file = tex_dir / f"tex_{idx:02d}.png"
            pil_image.new("RGB", (8, 8), ((idx * 11 + 20) % 255, (idx * 7 + 40) % 255, 180)).save(tex_file)
            tex_guid = f"aaaa000000000000000000000000{idx:04x}"
            (tex_dir / f"tex_{idx:02d}.png.meta").write_text(f"fileFormatVersion: 2\nguid: {tex_guid}\n", encoding="utf-8")
            mat_file = mats_dir / f"mat_{idx:02d}.mat"
            mat_file.write_text(
                "%YAML 1.1\nMaterial:\n"
                f"  m_Name: Mat_{idx:02d}\n"
                "  m_SavedProperties:\n"
                "    m_TexEnvs:\n"
                "    - _MainTex:\n"
                f"        m_Texture: {{fileID: 2800000, guid: {tex_guid}, type: 3}}\n"
                "    m_Colors:\n"
                "    - _Color: {r: 1, g: 1, b: 1, a: 1}\n",
                encoding="utf-8",
            )
        orig_rage_cmd = npc_registry_helper.build_safe_rage_cmd
        orig_get_rage = universal_atlas_builder.project_paths.get_rage_cli
        orig_subproc_run = subprocess.run
        orig_enforce_ytd = ped_damage_helper.enforce_ytd_rpf7_size_budget
        orig_val_rpf7 = ped_damage_helper.validate_rpf7_resource_file
        try:
            npc_registry_helper.build_safe_rage_cmd = lambda *args, **kwargs: ["mock_rage", *args]
            universal_atlas_builder.project_paths.get_rage_cli = lambda: "mock_rage"
            subprocess.run = lambda *args, **kwargs: (out_atlas_dir / "test_npc_atlas.ytd").write_bytes(b"RSC7")
            ped_damage_helper.enforce_ytd_rpf7_size_budget = lambda *_args, **_kwargs: None
            ped_damage_helper.validate_rpf7_resource_file = lambda *_args, **_kwargs: None
            atlas_res = universal_atlas_builder.build_universal_avatar_atlas(
                ped_name="test_npc",
                project_dir=atlas_project_dir,
                scene_or_prefab=None,
                source_fbx=source_dummy_fbx,
                output_dir=out_atlas_dir,
                atlas_size=512,
                vtoon_char_id=0,
                sync_to_game=False,
            )
            atlas_mats = atlas_res.get("materials", {})
            # Flat 8x8 test textures are packed as swatches into one shared cell
            atlas_grid_passed = (
                atlas_res.get("grid_dim") == 1
                and all(region.get("is_swatch") for region in atlas_mats.values())
                and len(atlas_mats) == 20
                and "Mat_19" in atlas_mats
            )
        finally:
            npc_registry_helper.build_safe_rage_cmd = orig_rage_cmd
            universal_atlas_builder.project_paths.get_rage_cli = orig_get_rage
            subprocess.run = orig_subproc_run
            ped_damage_helper.enforce_ytd_rpf7_size_budget = orig_enforce_ytd
            ped_damage_helper.validate_rpf7_resource_file = orig_val_rpf7

    glass_lens_passed = False
    with tempfile.TemporaryDirectory(prefix="vrc2gtav_dark_lens_") as lens_tmp_dir:
        import numpy as numpy_mod
        import unity_hair_bake_layer
        import vtoon_profile_helper

        lens_root = Path(lens_tmp_dir)
        dark_lens_mat = lens_root / "Custom_Lens.mat"
        dark_lens_mat.write_text(
            "m_Name: Custom_Lens\n"
            "m_Shader: {fileID: 4800000, guid: 6a77405f7dfdc1447af58854c7f43f39, type: 3}\n"
            "m_CustomRenderQueue: 3500\n"
            "m_SavedProperties:\n"
            "  m_Floats:\n"
            "  - _AlphaMaskMode: 1\n"
            "  - _AlphaMaskScale: -1\n"
            "  - _AlphaMaskValue: 1.117\n"
            "  - _UseMatCap: 1\n"
            "  - _MatCapBlendMode: 1\n"
            "  m_Colors:\n"
            "  - _Color: {r: 0, g: 0, b: 0, a: 1}\n",
            encoding="utf-8",
        )
        dark_tex_guid = "abcd1234abcd1234abcd1234abcd1234"
        dark_cloth_tex = lens_root / "dark_cloth.png"
        pil_image.new("RGBA", (32, 32), (10, 10, 12, 255)).save(dark_cloth_tex)
        (lens_root / "dark_cloth.png.meta").write_text(f"fileFormatVersion: 2\nguid: {dark_tex_guid}\n", encoding="utf-8")
        dark_cloth_mat = lens_root / "Opaque_Cloth.mat"
        dark_cloth_mat.write_text(
            "m_Name: Opaque_Cloth\n"
            "m_CustomRenderQueue: 2000\n"
            "m_SavedProperties:\n"
            "  m_TexEnvs:\n"
            "  - _MainTex:\n"
            f"      m_Texture: {{fileID: 2800000, guid: {dark_tex_guid}, type: 3}}\n"
            "      m_Scale: {x: 1, y: 1}\n"
            "      m_Offset: {x: 0, y: 0}\n"
            "  m_Colors:\n"
            "  - _Color: {r: 1, g: 1, b: 1, a: 1}\n",
            encoding="utf-8",
        )
        lens_bake_res = unity_hair_bake_layer.bake_liltoon_mat_to_image(
            dark_lens_mat, tile_size=(64, 64), preserve_alpha=True, unity_assets_root=lens_root
        )
        cloth_bake_res = unity_hair_bake_layer.bake_liltoon_mat_to_image(
            dark_cloth_mat, tile_size=(64, 64), preserve_alpha=False, unity_assets_root=lens_root
        )
        glass_slot_cfg = vtoon_profile_helper.build_vtoon_slot_from_mat(
            vtoon_profile_helper.parse_liltoon_mat_file(dark_lens_mat),
            slot_type=vtoon_profile_helper.SLOT_TRANSPARENT,
        )
        if lens_bake_res is not None and cloth_bake_res is not None:
            lens_arr = numpy_mod.array(lens_bake_res[0].convert("RGBA"))
            cloth_arr = numpy_mod.array(cloth_bake_res[0].convert("RGBA"))
            glass_lens_passed = (
                25 <= int(lens_arr[32, 32, 3]) <= 38
                and float(lens_arr[:, :, :3].mean()) >= 150.0
                and int(cloth_arr[32, 32, 3]) == 255
                and float(cloth_arr[:, :, :3].mean()) <= 30.0
                and glass_slot_cfg.get("use_matcap") == 1.0
                and float(glass_slot_cfg.get("specular_intensity", 0.0)) >= 0.75
                and float(glass_slot_cfg.get("shadow_strength", 1.0)) <= 0.16
            )

    shinano_checks_passed = True
    shinano_candidates = (
        (Path("I:/waifuv4/Assets/Shinano.unity"), Path("E:/waifuv4/Assets/Shinano.unity"))
        if sys.platform.startswith("win")
        else (Path("/mnt/i/waifuv4/Assets/Shinano.unity"), Path("/mnt/e/waifuv4/Assets/Shinano.unity"))
    )
    shinano_scene = next((cand for cand in shinano_candidates if cand.is_file()), shinano_candidates[0])
    if shinano_scene.is_file():
        hollow_plan = modular_avatar_helper.build_modular_avatar_bake_plan(shinano_scene, avatar_name="Shinano Hollow Boxer", resolve_materials=True)
        marine_plan = modular_avatar_helper.build_modular_avatar_bake_plan(shinano_scene, avatar_name="Shinano Marine Serene", resolve_materials=False)
        bunny_plan = modular_avatar_helper.build_modular_avatar_bake_plan(shinano_scene, avatar_name="Shinano 断罪 Bunny", resolve_materials=False)
        bunny_fbx = universal_gtav_rigging_layer.select_primary_avatar_fbx(
            [Path(item) for item in list(bunny_plan.get("base_fbx_paths", ())) + list(bunny_plan.get("extra_fbx_paths", ()))],
            ma_plan=bunny_plan,
        )
        shinano_checks_passed = (
            {"Hollow1_Hoodie", "Hollow2_Bra", "Hollow2_Slippers", "Hollow3_HeadSet"}.issubset(set(hollow_plan.get("active_meshes", ())))
            and {"Hollow2_Panties", "Hollow3_Headset_strap"}.issubset(set(hollow_plan.get("disabled_meshes", ())))
            and "Hollow2_Panties" not in hollow_plan.get("active_meshes", ())
            and {"Serene_suit", "Serene_tights"}.issubset(set(marine_plan.get("active_meshes", ())))
            and "BodyModel" not in hollow_plan.get("active_meshes", ())
            and "HandleMesh" not in hollow_plan.get("active_meshes", ())
            and not any("APS_" in path_str for path_str in hollow_plan.get("extra_fbx_paths", ()))
            and bool(bunny_fbx and bunny_fbx.name == "Shinano_kisekae.fbx")
            and {"Tights", "Attachable sleeves", "Harness Belt 1"}.issubset(set(bunny_plan.get("active_meshes", ())))
            and "Tights" not in bunny_plan.get("disabled_meshes", ())
            and "BodyModel" not in bunny_plan.get("active_meshes", ())
            and not any("APS_" in path_str for path_str in bunny_plan.get("extra_fbx_paths", ()))
        )
    unicode_phys_passed = False
    with tempfile.TemporaryDirectory(prefix="vrc2gtav_unicode_pb_") as phys_tmp_dir:
        import physbone_scene_extractor_layer as phys_scene_layer
        import unity_scene_helper as scene_helper_mod

        phys_root = Path(phys_tmp_dir)
        unicode_scene = phys_root / "UnicodeScene.unity"
        unicode_scene.write_text(
            "%YAML 1.1\n"
            "%TAG !u! tag:unity3d.com,2011:\n"
            "--- !u!1 &10\n"
            "GameObject:\n"
            '  m_Name: "Booth \\u9055 Audio"\n'
            "  m_IsActive: 0\n"
            "--- !u!4 &11\n"
            "Transform:\n"
            "  m_GameObject: {fileID: 10}\n"
            "  m_Father: {fileID: 0}\n"
            "--- !u!1 &20\n"
            "GameObject:\n"
            '  m_Name: "Booth \\u65AD\\u7F6A Test"\n'
            "  m_IsActive: 1\n"
            "--- !u!4 &21\n"
            "Transform:\n"
            "  m_GameObject: {fileID: 20}\n"
            "  m_Father: {fileID: 0}\n"
            "--- !u!1 &22\n"
            "GameObject:\n"
            "  m_Name: HairRoot\n"
            "  m_IsActive: 1\n"
            "--- !u!4 &23\n"
            "Transform:\n"
            "  m_GameObject: {fileID: 22}\n"
            "  m_Father: {fileID: 21}\n"
            "--- !u!1 &24\n"
            "GameObject:\n"
            "  m_Name: HairTip\n"
            "  m_IsActive: 1\n"
            "--- !u!4 &25\n"
            "Transform:\n"
            "  m_GameObject: {fileID: 24}\n"
            "  m_Father: {fileID: 23}\n"
            "--- !u!114 &26\n"
            "MonoBehaviour:\n"
            "  m_Enabled: 1\n"
            "  m_GameObject: {fileID: 22}\n"
            "  m_Script: {fileID: 1661641543, guid: 2a2c05204084d904aa4945ccff20d8e5, type: 3}\n"
            "  rootTransform: {fileID: 23}\n"
            "  pull: 0.25\n"
            "  spring: 0.45\n",
            encoding="utf-8",
        )
        phys_unicode_res = phys_scene_layer.extract_unity_scene_physbones(
            unicode_scene,
            avatar_name="Booth 断罪 Test",
            unity_assets_root=phys_root,
            character_hints=("booth",),
            prune_orphaned=False,
        )
        unicode_phys_passed = (
            scene_helper_mod.decode_unity_name('"あ\\u65AD"') == "あ断"
            and phys_unicode_res.get("root_name") == "Booth 断罪 Test"
            and any(item.get("root_bone") == "HairRoot" for item in phys_unicode_res.get("chains", ()))
        )

    safe_fbx_passed = False
    with tempfile.TemporaryDirectory(prefix="vrc2gtav_safe_fbx_") as fbx_tmp_dir:
        import types
        import error_handler_helper as err_helper_mod

        forwarded_calls: List[str] = []
        created_placeholders: List[str] = []
        fake_bpy_extras = types.ModuleType("bpy_extras")
        fake_image_utils = types.ModuleType("bpy_extras.image_utils")

        def _fake_load_img(imagepath: Any, dirname: str = "", place_holder: bool = False, *args: Any, **kwargs: Any) -> Any:
            forwarded_calls.append(str(imagepath))
            return {"loaded": str(imagepath)}

        fake_image_utils.load_image = _fake_load_img
        fake_bpy_extras.image_utils = fake_image_utils
        saved_bpy_extras = sys.modules.get("bpy_extras")
        saved_image_utils = sys.modules.get("bpy_extras.image_utils")
        sys.modules["bpy_extras"] = fake_bpy_extras
        sys.modules["bpy_extras.image_utils"] = fake_image_utils
        try:
            def _fake_import_scene_fbx(**_kwargs: Any) -> None:
                fake_image_utils.load_image(".", dirname=fbx_tmp_dir, place_holder=True)
                fake_image_utils.load_image(str(Path(fbx_tmp_dir) / "tex.png"), dirname=fbx_tmp_dir, place_holder=True)

            def _fake_images_new(name: str, width: int, height: int) -> Any:
                created_placeholders.append(f"{name}:{width}x{height}")
                return {"placeholder": name}

            fake_bpy_mod = types.SimpleNamespace(
                ops=types.SimpleNamespace(import_scene=types.SimpleNamespace(fbx=_fake_import_scene_fbx)),
                data=types.SimpleNamespace(images=types.SimpleNamespace(new=_fake_images_new)),
            )
            err_helper_mod.import_fbx_safely(fake_bpy_mod, filepath="dummy.fbx")
            safe_fbx_passed = (
                len(created_placeholders) == 1
                and len(forwarded_calls) == 1
                and forwarded_calls[0].endswith("tex.png")
            )
        finally:
            if saved_bpy_extras is not None:
                sys.modules["bpy_extras"] = saved_bpy_extras
            else:
                sys.modules.pop("bpy_extras", None)
            if saved_image_utils is not None:
                sys.modules["bpy_extras.image_utils"] = saved_image_utils
            else:
                sys.modules.pop("bpy_extras.image_utils", None)

    # Check 12: Multi-FBX bone isolation + humanoid attach_parent_bone resolution
    import struct as struct_mod

    class _MockEuler:
        def __init__(self) -> None:
            self.y = 0.0

    class _MockMatrix:
        def __init__(self, rows_arg=None) -> None:
            self.rows = rows_arg or [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]]

        def copy(self) -> "_MockMatrix":
            return _MockMatrix([list(row) for row in self.rows])

        def inverted(self) -> "_MockMatrix":
            return _MockMatrix()

        def to_3x3(self) -> "_MockMatrix":
            return self

        def to_euler(self) -> "_MockEuler":
            return _MockEuler()

        def __matmul__(self, other: object) -> object:
            return other

    class _MockVec:
        def __init__(self, coord) -> None:
            self.x, self.y, self.z = coord
            self.length = (self.x * self.x + self.y * self.y + self.z * self.z) ** 0.5

        def copy(self) -> "_MockVec":
            return _MockVec((self.x, self.y, self.z))

        def __sub__(self, other: "_MockVec") -> "_MockVec":
            return _MockVec((self.x - other.x, self.y - other.y, self.z - other.z))

    class _MockBone:
        def __init__(self, name: str, parent_bone=None) -> None:
            self.name = name
            self.parent = parent_bone
            self.head = _MockVec((0.0, 0.0, 0.0))
            self.tail = _MockVec((0.0, 0.0, 0.1))
            self.head_local = _MockVec((0.0, 0.0, 0.0))
            self.tail_local = _MockVec((0.0, 0.0, 0.1))
            self.roll = 0.0
            self.matrix_local = _MockMatrix()

    class _MockEditBones(dict):
        def new(self, bone_name: str) -> _MockBone:
            created = _MockBone(bone_name)
            self[bone_name] = created
            return created

    class _MockArmData:
        def __init__(self, bone_names) -> None:
            self.bones = []
            self.edit_bones = _MockEditBones()
            for bone_name in bone_names:
                bone_obj = _MockBone(bone_name)
                self.bones.append(bone_obj)
                self.edit_bones[bone_name] = bone_obj

    class _MockArmObj:
        def __init__(self, name: str, bone_names) -> None:
            self.name = name
            self.type = "ARMATURE"
            self.matrix_world = _MockMatrix()
            self.data = _MockArmData(bone_names)

        def select_set(self, _flag: bool) -> None:
            pass

    class _MockVGroup:
        def __init__(self, name: str, index_val: int) -> None:
            self.name = name
            self.index = index_val
            self.added = []

        def add(self, indices, weight_val: float, _mode: str) -> None:
            self.added.append((list(indices), weight_val))

    class _MockVGroups(list):
        def get(self, name: str):
            return next((grp for grp in self if grp.name == name), None)

        def new(self, *, name: str) -> _MockVGroup:
            grp = _MockVGroup(name, len(self))
            self.append(grp)
            return grp

        def remove(self, grp: _MockVGroup) -> None:
            super().remove(grp)

    class _MockMeshData:
        def __init__(self) -> None:
            self.vertices = []
            self.materials = []

    class _MockModifiers(list):
        def new(self, **kwargs):
            mod_obj = types.SimpleNamespace(name=kwargs.get("name", "Armature"), type=kwargs.get("type", "ARMATURE"), object=None)
            self.append(mod_obj)
            return mod_obj

    class _MockMeshObj:
        def __init__(self, name: str, group_names) -> None:
            self.name = name
            self.type = "MESH"
            self.matrix_world = _MockMatrix()
            self.data = _MockMeshData()
            self.parent = None
            self.modifiers = _MockModifiers()
            self.vertex_groups = _MockVGroups([_MockVGroup(grp, idx) for idx, grp in enumerate(group_names)])

    class _MockOps:
        class _ObjectOps:
            def __init__(self, base_ref: _MockArmObj) -> None:
                self._base = base_ref

            def select_all(self, *, action: str) -> None:
                pass

            def mode_set(self, *, mode: str) -> None:
                if mode == "OBJECT":
                    self._base.data.bones = list(self._base.data.edit_bones.values())

        def __init__(self, base_ref: _MockArmObj) -> None:
            self.object = self._ObjectOps(base_ref)

    class _MockBpy:
        class _Data:
            class _Objs(list):
                def remove(self, item: object, do_unlink: bool = True) -> None:
                    if item in self:
                        super().remove(item)

            def __init__(self, items) -> None:
                self.objects = self._Objs(items)

        class _ViewLayer:
            class _LayerObjs:
                active = None

            def __init__(self) -> None:
                self.objects = self._LayerObjs()

        class _Context:
            def __init__(self) -> None:
                self.view_layer = _MockBpy._ViewLayer()

        def __init__(self, base_ref: _MockArmObj, all_items) -> None:
            self.ops = _MockOps(base_ref)
            self.data = self._Data(all_items)
            self.context = self._Context()

    base_arm = _MockArmObj("Armature", ["Hips", "Upper_leg.R", "Little Distal.R"])
    orig_base_names = [bone_item.name for bone_item in base_arm.data.bones]
    first_arm = _MockArmObj("CardArm", ["Bone"])
    first_mesh = _MockMeshObj("Card", ["Bone"])
    second_arm = _MockArmObj("NailArm", ["Little Distal.R", "bone.002"])
    second_mesh = _MockMeshObj("Ribbon.001", ["Little Distal.R", "bone.002"])
    mock_bpy = _MockBpy(base_arm, [base_arm, first_arm, first_mesh, second_arm, second_mesh])

    modular_avatar_helper._bake_merge_armature_in_blender(
        mock_bpy,
        base_arm,
        first_arm,
        [first_mesh],
        instance_spec={"attach_parent_bone": "RightUpperLeg"},
        instance_tag="inst1",
        target_base_bones=orig_base_names,
    )
    modular_avatar_helper._bake_merge_armature_in_blender(
        mock_bpy,
        base_arm,
        second_arm,
        [second_mesh],
        instance_tag="inst2",
        target_base_bones=orig_base_names,
    )
    card_bone_parent = base_arm.data.edit_bones["Bone"].parent.name if base_arm.data.edit_bones["Bone"].parent else ""
    bone_isolation_passed = (
        card_bone_parent == "Upper_leg.R"
        and "bone.002" in base_arm.data.edit_bones
        and [grp.name for grp in second_mesh.vertex_groups] == ["Little Distal.R", "bone.002"]
    )
    if not bone_isolation_passed:
        print(
            f"    [FAIL] Multi-FBX bone isolation failed: card_parent={card_bone_parent!r}, "
            f"bones={list(base_arm.data.edit_bones.keys())}, vgs={[grp.name for grp in second_mesh.vertex_groups]}"
        )

    # Check 13: Static FBX MeshFilter import matrix strips Model LclScaling & keeps UnitScaleFactor
    with tempfile.TemporaryDirectory() as fbx_tmp:
        def _pack_fbx_prop(prop_val: object) -> bytes:
            if isinstance(prop_val, str):
                raw_str = prop_val.encode("utf-8")
                return b"S" + struct_mod.pack("<I", len(raw_str)) + raw_str
            if isinstance(prop_val, float):
                return b"D" + struct_mod.pack("<d", prop_val)
            if isinstance(prop_val, int):
                return b"I" + struct_mod.pack("<i", prop_val)
            raise TypeError(type(prop_val))

        def _pack_fbx_node(node_name: str, prop_items, children_bytes: bytes = b"", start_off: int = 0) -> bytes:
            encoded_props = b"".join(_pack_fbx_prop(item) for item in prop_items)
            name_bytes = node_name.encode("utf-8")
            null_term = struct_mod.pack("<IIIB", 0, 0, 0, 0) if children_bytes else b""
            total_size = 13 + len(name_bytes) + len(encoded_props) + len(children_bytes) + len(null_term)
            return struct_mod.pack("<IIIB", start_off + total_size, len(prop_items), len(encoded_props), len(name_bytes)) + name_bytes + encoded_props + children_bytes + null_term

        def _build_minimal_fbx(unit_scale_val: float) -> bytes:
            fbx_hdr = b"Kaydara FBX Binary  \x00\x1a\x00" + struct_mod.pack("<I", 7400)
            cur_off = len(fbx_hdr)
            prop_rows = [
                ("UnitScaleFactor", "double", "Number", "", float(unit_scale_val)),
                ("UpAxis", "int", "Integer", "", 1),
                ("UpAxisSign", "int", "Integer", "", 1),
                ("FrontAxis", "int", "Integer", "", 2),
                ("FrontAxisSign", "int", "Integer", "", 1),
                ("CoordAxis", "int", "Integer", "", 0),
                ("CoordAxisSign", "int", "Integer", "", 1),
            ]
            global_settings_head = cur_off + 13 + len("GlobalSettings")
            props70_head = global_settings_head + 13 + len("Properties70")
            prop_chunks = []
            prop_cur = props70_head
            for row_vals in prop_rows:
                chunk = _pack_fbx_node("P", row_vals, b"", start_off=prop_cur)
                prop_chunks.append(chunk)
                prop_cur += len(chunk)
            props70_node = _pack_fbx_node("Properties70", [], b"".join(prop_chunks), start_off=global_settings_head)
            global_settings_node = _pack_fbx_node("GlobalSettings", [], props70_node, start_off=cur_off)
            return fbx_hdr + global_settings_node + struct_mod.pack("<IIIB", 0, 0, 0, 0)

        import unity_scene_helper as scene_helper_mod

        synth_fbx = Path(fbx_tmp) / "ring.fbx"
        synth_fbx.write_bytes(_build_minimal_fbx(1.0))
        Path(str(synth_fbx) + ".meta").write_text("fileFormatVersion: 2\nguid: aaa11111111111111111111111111111\nModelImporter:\n  meshes:\n    globalScale: 1\n    useFileScale: 1\n", encoding="utf-8")
        rows_metric = scene_helper_mod.compute_fbx_mesh_import_matrix_rows(synth_fbx)
        Path(str(synth_fbx) + ".meta").write_text("fileFormatVersion: 2\nguid: aaa11111111111111111111111111111\nModelImporter:\n  meshes:\n    globalScale: 2\n    useFileScale: 0\n", encoding="utf-8")
        rows_raw = scene_helper_mod.compute_fbx_mesh_import_matrix_rows(synth_fbx)
        mesh_filter_matrix_passed = (
            abs(rows_metric[0][0] - 0.01) < 1e-6
            and abs(rows_metric[1][2] + 0.01) < 1e-6
            and abs(rows_metric[2][1] - 0.01) < 1e-6
            and abs(rows_raw[0][0] - 2.0) < 1e-6
            and abs(rows_raw[1][2] + 2.0) < 1e-6
            and abs(rows_raw[2][1] - 2.0) < 1e-6
        )
        if not mesh_filter_matrix_passed:
            print(f"    [FAIL] MeshFilter import matrix mismatch: metric={rows_metric}, raw={rows_raw}")

    return (
        skin_checks_passed
        and primary_fbx_passed
        and menu_toggle_passed
        and model_payload_passed
        and contour_passed
        and bone_unit_scale_passed
        and atlas_grid_passed
        and glass_lens_passed
        and shinano_checks_passed
        and unicode_phys_passed
        and safe_fbx_passed
        and bone_isolation_passed
        and mesh_filter_matrix_passed
    )


def _check_mask_formats_without_srgb(folder: Path, grey_main: Path) -> bool:
    """A mask Unity stores without sRGB (R8, BC4) is read as stored, whatever the importer's sRGB box says."""
    import unity_hair_bake_layer
    import universal_atlas_builder
    from PIL import Image as pil_image_lib

    def _meta(default_format: int, standalone: int = -1, override: int = 0, kind: int = 0) -> str:
        entry = "  - serializedVersion: 3\n    buildTarget: {}\n    textureFormat: {}\n    overridden: {}\n"
        return (f"TextureImporter:\n  mipmaps:\n    sRGBTexture: 1\n{'  # padding' * 200}\n  textureType: {kind}\n"
                "  platformSettings:\n" + entry.format("DefaultTexturePlatform", default_format, 0)
                + entry.format("Standalone", standalone, override))

    mask = folder / "stored_mask.png"
    pil_image_lib.new("RGBA", (8, 8), (103, 103, 103, 255)).save(mask)
    meta = folder / "stored_mask.png.meta"
    cases = ((_meta(63), False), (_meta(26), False), (_meta(-1), True), (_meta(25), True), (_meta(-1, 63, 1), False),
             (_meta(63, 25, 1), True), (_meta(-1, 63, 0), True), (_meta(-1, kind=10), False))
    read_ok = True
    for text, expected in cases:
        meta.write_text(text, encoding="utf-8")
        read_ok = read_ok and unity_hair_bake_layer.resolve_texture_srgb_flag(mask) is expected
    meta.write_text(_meta(63), encoding="utf-8")
    tile = universal_atlas_builder._load_tinted_tile(
        grey_main, 8, (1.0, 1.0, 1.0, 1.0), alpha_mask_tex=str(mask), alpha_mask_val=0.3, preserve_alpha=True, alpha_mask_mode=1
    )
    return read_ok and abs(tile.getpixel((4, 4))[3] - (103 + 0.3 * 255)) <= 2  # linearised it would be 111


def test_cross_avatar_and_cfg_naming_regressions() -> bool:
    """Validate scene/.zip .cfg naming + headers, split blink keys, and Booth FBX/material fallbacks."""
    print("\n--- Booth Cross-Avatar & CFG Header Regressions ---")
    import tempfile
    from types import SimpleNamespace
    import blendshape_helper
    import eye_blink_helper
    import physbone_helper
    import universal_atlas_builder
    import universal_gtav_rigging_layer

    suite_passed = True
    with tempfile.TemporaryDirectory(prefix="vrc2gtav_booth_reg_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        scene_base = blendshape_helper.resolve_cfg_base_name(
            source_spec=str(tmp_root / "Assets" / "Airi_Custom.unity"),
            scene_or_prefab=str(tmp_root / "Assets" / "Airi_Custom.unity"),
            fbx_paths=[str(tmp_root / "Airi.fbx")],
            avatar_name="Airi",
        )
        zip_base = blendshape_helper.resolve_cfg_base_name(
            source_spec=str(tmp_root / "Manuka_v1.2.zip"),
            scene_or_prefab=str(tmp_root / "extracted" / "InnerScene.unity"),
            fbx_paths=[str(tmp_root / "Manuka.fbx")],
            avatar_name="Manuka",
        )
        blend_headers = blendshape_helper.build_cfg_header_comments(
            cfg_kind="Blendshape",
            project_path=tmp_root,
            scene_path=tmp_root / "Assets" / "Airi_Custom.unity",
            fbx_paths=[tmp_root / "Airi.fbx"],
        )
        blend_cfg_path = tmp_root / f"{scene_base}_blendshapes.cfg"
        blendshape_helper.save_blendshapes_cfg(
            blend_cfg_path,
            {"Body": {"vrc.v_aa": 0.2}},
            metadata={"avatar": "Airi"},
            header_comments=blend_headers,
        )
        phys_cfg_path = tmp_root / f"{zip_base}_physbones.cfg"
        phys_headers = blendshape_helper.build_cfg_header_comments(
            cfg_kind="PhysBone",
            project_path=tmp_root,
            scene_path="",
            fbx_paths=[tmp_root / "Manuka.fbx"],
            archive_path=tmp_root / "Manuka_v1.2.zip",
        )
        physbone_helper.save_physbone_config(
            phys_cfg_path,
            {"hair": {"root_bone": "HairRoot", "chain_bones": ["HairRoot"], "parent_bone": "SKEL_Head"}},
            metadata={"avatar": "Manuka"},
            bone_mapping={"hairroot": "PB_Auto_0"},
            header_comments=phys_headers,
        )
        blend_head_lines = blend_cfg_path.read_text(encoding="utf-8").splitlines()[:6]
        phys_head_lines = phys_cfg_path.read_text(encoding="utf-8").splitlines()[:6]
        cfg_ok = (
            scene_base == "Airi_Custom"
            and zip_base == "Manuka_v1.2"
            and any(line.startswith("# Generated:") for line in blend_head_lines)
            and any(line.startswith("# Project:") for line in blend_head_lines)
            and any(line.startswith("# Scene:") for line in blend_head_lines)
            and any(line.startswith("# FBX:") for line in blend_head_lines)
            and any(line.startswith("# Archive:") for line in phys_head_lines)
        )
        suite_passed &= print_status_result(
            "Scene/.zip .cfg naming & metadata comment headers",
            cfg_ok,
            f"scene_base={scene_base}, zip_base={zip_base}",
        )

        split_blocks = eye_blink_helper.find_blink_shape_key_group(
            [SimpleNamespace(name=key_name) for key_name in ("Basis", "vrc.v_aa", "vrc.blink_left", "vrc.blink_right")]
        )
        split_keys = [blk.name for blk in split_blocks]
        blink_split_ok = split_keys == ["vrc.blink_left", "vrc.blink_right"]
        suite_passed &= print_status_result(
            "Split Booth blink shape keys (vrc.blink_left + vrc.blink_right)",
            blink_split_ok,
            f"keys={split_keys}",
        )

        mat_dir = tmp_root / "Assets" / "BoothMat"
        mat_dir.mkdir(parents=True, exist_ok=True)
        base_tex = mat_dir / "SkinTex.png"
        base_tex.write_bytes(b"PNG")
        (mat_dir / "SkinTex.png.meta").write_text("fileFormatVersion: 2\nguid: 11112222333344445555666677778888\n", encoding="utf-8")
        mat_file = mat_dir / "BodyMat.mat"
        mat_file.write_text(
            "\n".join([
                "%YAML 1.1",
                "Material:",
                "  m_Name: BodyMat",
                "  m_SavedProperties:",
                "    m_TexEnvs:",
                "    - _MainTex:",
                "        m_Texture: {fileID: 0}",
                "    - _BaseMap:",
                "        m_Texture: {fileID: 2800000, guid: 11112222333344445555666677778888, type: 3}",
            ]),
            encoding="utf-8",
        )
        guid_lookup = {"11112222333344445555666677778888": base_tex}
        parsed_mat = universal_atlas_builder.parse_unity_material_file(mat_file, guid_lookup)
        decoy_hair = tmp_root / "Assets" / "iO" / "Hair23" / "FBX" / "Chocolat.fbx"
        real_body = tmp_root / "Assets" / "Chocolat" / "FBX" / "Chocolat.fbx"
        decoy_hair.parent.mkdir(parents=True, exist_ok=True)
        real_body.parent.mkdir(parents=True, exist_ok=True)
        decoy_hair.write_bytes(b"A" * 500)
        real_body.write_bytes(b"B" * 200)
        picked_fbx = universal_gtav_rigging_layer.select_primary_avatar_fbx(
            [decoy_hair, real_body],
            avatar_name="Chocolat",
        )
        booth_fbx_mat_ok = (
            str(parsed_mat.get("main_tex") or "") == str(base_tex)
            and picked_fbx is not None
            and picked_fbx.resolve() == real_body.resolve()
        )
        suite_passed &= print_status_result(
            "Empty _MainTex fallback to _BaseMap & decoy Hair FBX exclusion",
            booth_fbx_mat_ok,
            f"tex={parsed_mat.get('main_tex')}, fbx={picked_fbx}",
        )

    vtoon_asi_dir = Path(PROJECT_ROOT_DIR) / "scripts" / "vtoon_asi"
    detour_hpp_txt = (vtoon_asi_dir / "vtoon_detour.hpp").read_text(encoding="utf-8")
    vtoon_cpp_txt = (vtoon_asi_dir / "gtav_vtoon.cpp").read_text(encoding="utf-8")
    probe_hpp_txt = (vtoon_asi_dir / "vtoon_probe.hpp").read_text(encoding="utf-8")
    hook_hpp_txt = (vtoon_asi_dir / "vtoon_d3d11_hook.hpp").read_text(encoding="utf-8")
    zwrite_hpp_txt = (vtoon_asi_dir / "vtoon_zwrite_pass.hpp").read_text(encoding="utf-8")
    hud_hpp_txt = (vtoon_asi_dir / "vtoon_debug_hud.hpp").read_text(encoding="utf-8")
    hair_helper_txt = (Path(PROJECT_ROOT_DIR) / "scripts" / "common_tools" / "blender_hair_helper.py").read_text(encoding="utf-8")
    shaders_hpp_txt = "".join((vtoon_asi_dir / name).read_text(encoding="utf-8") for name in ("vtoon_shaders_hlsl.hpp", "vtoon_overlay_hlsl.hpp"))
    build_asi_txt = (vtoon_asi_dir / "build_vtoon_asi.py").read_text(encoding="utf-8")
    atlas_src_txt = (Path(PROJECT_ROOT_DIR) / "scripts" / "common_tools" / "universal_atlas_builder.py").read_text(encoding="utf-8")

    anti_flicker_ok = (
        all(
            tok in detour_hpp_txt
            for tok in (
                "MeasureSafeNonRipPrologue",
                "InstallSafePrologueDetour",
                "RemoveSafePrologueDetour",
                "D3D11DetourRecord",
            )
        )
        and all(
            tok in vtoon_cpp_txt
            for tok in (
                "HookFlush",
                "HookExecuteCommandList",
                "SyncContextHooksAfterCall",
                "NeedsFastContextResync",
                "InstallOrUpdateContext",
                "AcquireContextState",
                "DetourPostFlushDrawIndexed",
                "DetourPostFlushDraw",
                "DetourPostFlushDrawIndexedInstanced",
                "DetourPostFlushDrawInstanced",
                "DetourPostFlushDrawIndexedInstancedIndirect",
                "DetourPostFlushDrawInstancedIndirect",
                "TryInstallPostFlushDetoursFromVTable",
                "ScopedDrawDispatchGuard",
                "gInVToonDrawDispatch",
            )
        )
        and all(
            tok in hook_hpp_txt
            for tok in (
                "GetOrCreateUnmaskedRt4Blend",
                "ExecuteDirectionalWithOverlay",
                "drawGap > 128u",
                "D3D11_DEVICE_CONTEXT_IMMEDIATE &&",
                "EndFrameResetWithContext",
                "miscGlobalsShift_{1}",
                "varDesc.StartOffset >= 192u",
            )
        )
        and all(
            tok in probe_hpp_txt
            for tok in ("RecordPostFlushCatch", "pfCatch=", "VToonDiagTelemetry")
        )
    )
    suite_passed &= print_status_result(
        "Anti-flicker post-flush non-RIP detour & telemetry regression",
        anti_flicker_ok,
        f"detour={len(detour_hpp_txt)} cpp={len(vtoon_cpp_txt)} probe={len(probe_hpp_txt)}",
    )

    import unity_hair_bake_layer
    from PIL import Image as pil_image_lib

    with tempfile.TemporaryDirectory(prefix="vrc2gtav_trans_reg_") as trans_tmp_raw:
        trans_tmp = Path(trans_tmp_raw)
        grey_main = trans_tmp / "grey_main.png"
        mask_2nd = trans_tmp / "mask_2nd.png"
        alpha_mask_img = trans_tmp / "alpha_mask.png"
        pil_image_lib.new("RGBA", (8, 8), (125, 125, 125, 128)).save(grey_main)
        pil_image_lib.new("RGBA", (8, 8), (255, 255, 255, 255)).save(mask_2nd)
        pil_image_lib.new("RGBA", (8, 8), (180, 180, 180, 255)).save(alpha_mask_img)
        (trans_tmp / "alpha_mask.png.meta").write_text("fileFormatVersion: 2\nguid: 99999999999999999999999999999999\nsRGBTexture: 0\n", encoding="utf-8")
        stored_ok = _check_mask_formats_without_srgb(trans_tmp, grey_main)
        mat_null_2nd = {
            "alpha_mode": "transparent",
            "shader_guid": "6a77405f7dfdc1447af58854c7f43f39",
            "tex_envs": {
                "_MainTex": {"path": str(grey_main), "scale": (1.0, 1.0), "offset": (0.0, 0.0)},
                "_Main2ndBlendMask": {"path": str(mask_2nd), "scale": (1.0, 1.0), "offset": (0.0, 0.0)},
            },
            "floats": {"_UseMain2ndTex": 1.0, "_Main2ndTexBlendMode": 0.0},
            "colors": {"_Color": [1.0, 1.0, 1.0, 1.0], "_Color2nd": [0.089, 0.089, 0.089, 1.0]},
        }
        baked_null_2nd, _, _ = unity_hair_bake_layer.composite_unity_material_textures(
            mat_null_2nd, tile_size=(8, 8), preserve_alpha=True
        )
        mode1_tile = universal_atlas_builder._load_tinted_tile(
            grey_main, 8, (1.0, 1.0, 1.0, 1.0), alpha_mask_tex=str(alpha_mask_img), preserve_alpha=True, alpha_mask_mode=1
        )
        mode2_tile = universal_atlas_builder._load_tinted_tile(
            grey_main, 8, (1.0, 1.0, 1.0, 1.0), alpha_mask_tex=str(alpha_mask_img), preserve_alpha=True, alpha_mask_mode=2
        )
        mode3_tile = universal_atlas_builder._load_tinted_tile(
            grey_main, 8, (1.0, 1.0, 1.0, 1.0), alpha_mask_tex=str(alpha_mask_img), preserve_alpha=True, alpha_mask_mode=3
        )
        mode4_tile = universal_atlas_builder._load_tinted_tile(
            grey_main, 8, (1.0, 1.0, 1.0, 1.0), alpha_mask_tex=str(alpha_mask_img), preserve_alpha=True, alpha_mask_mode=4
        )
        key_rq3000 = universal_atlas_builder.compute_translucent_render_queue_sort_key(True, 3000, 17, 100)
        key_rq4000 = universal_atlas_builder.compute_translucent_render_queue_sort_key(True, 4000, 0, 50)
        key_opaque = universal_atlas_builder.compute_translucent_render_queue_sort_key(False, 4000, 1, 200)
        vinyl_weight = universal_atlas_builder.compute_cloth_matcap_lut_weight(
            {
                "floats": {"_UseMatCap": 1.0, "_MatCapBlendMode": 1.0, "_MatCapBlend": 1.0, "_UseMatCap2nd": 1.0, "_MatCap2ndBlendMode": 1.0, "_MatCap2ndBlend": 1.0},
                "colors": {"_MatCapColor": [1.0, 1.0, 1.0, 1.0], "_MatCap2ndColor": [1.0, 1.0, 1.0, 0.433]},
            }
        )
        tights_weight = universal_atlas_builder.compute_cloth_matcap_lut_weight(
            {
                "floats": {"_UseMatCap": 1.0, "_MatCapBlendMode": 1.0, "_MatCapBlend": 1.0},
                "colors": {"_MatCapColor": [1.0, 1.0, 1.0, 0.018]},
            }
        )
        sleeve_matte_weight = universal_atlas_builder.compute_cloth_matcap_lut_weight(
            {
                "floats": {"_UseMatCap": 1.0, "_MatCapBlendMode": 1.0, "_MatCapBlend": 1.0, "_UseMatCap2nd": 1.0, "_MatCap2ndBlendMode": 0.0, "_MatCap2ndBlend": 1.0},
                "colors": {"_MatCapColor": [1.0, 1.0, 1.0, 0.051], "_MatCap2ndColor": [1.0, 1.0, 1.0, 1.0]},
            }
        )
        sparse_metal_mask = trans_tmp / "sparse_metal.png"
        pil_image_lib.new("L", (10, 10), 0).save(sparse_metal_mask)
        metal_img = pil_image_lib.open(sparse_metal_mask)
        metal_img.putpixel((0, 0), 255)
        metal_img.putpixel((1, 0), 255)
        metal_img.save(sparse_metal_mask)
        mean_red = universal_atlas_builder._sample_mask_mean_red(sparse_metal_mask)

        import vtoon_profile_helper
        import numpy as numpy_mod

        sphere_size = 64
        coord_vec = numpy_mod.linspace(-1.0, 1.0, sphere_size, dtype=numpy_mod.float32)
        grid_row, grid_col = numpy_mod.meshgrid(coord_vec, coord_vec, indexing="ij")
        sphere_rad = numpy_mod.sqrt(grid_row * grid_row + grid_col * grid_col)
        sphere_arr = numpy_mod.full((sphere_size, sphere_size, 4), 255, dtype=numpy_mod.uint8)
        sphere_arr[:, :, :3] = 55
        inside_sphere = sphere_rad <= 0.90
        highlight_lobe = numpy_mod.exp(-(grid_row * grid_row + grid_col * grid_col) * 18.0)
        sphere_luma = numpy_mod.clip(6.0 + highlight_lobe * 129.0, 0.0, 255.0)
        sphere_arr[inside_sphere, 0] = sphere_luma[inside_sphere].astype(numpy_mod.uint8)
        sphere_arr[inside_sphere, 1] = sphere_luma[inside_sphere].astype(numpy_mod.uint8)
        sphere_arr[inside_sphere, 2] = sphere_luma[inside_sphere].astype(numpy_mod.uint8)
        flattened_sphere = vtoon_profile_helper._flatten_matcap_on_black(pil_image_lib.fromarray(sphere_arr, "RGBA"), size_px=64)
        flat_arr = numpy_mod.array(flattened_sphere)
        center_peak = int(flat_arr[sphere_size // 2, sphere_size // 2, 0])
        corner_max = int(max(flat_arr[0, 0, 0], flat_arr[0, -1, 0], flat_arr[-1, 0, 0], flat_arr[-1, -1, 0]))

        mask_left = trans_tmp / "mask_left.png"
        mask_right = trans_tmp / "mask_right.png"
        left_arr = numpy_mod.zeros((16, 16), dtype=numpy_mod.uint8)
        left_arr[:, :8] = 255
        right_arr = numpy_mod.zeros((16, 16), dtype=numpy_mod.uint8)
        right_arr[:, 8:] = 255
        pil_image_lib.fromarray(left_arr, "L").save(mask_left)
        pil_image_lib.fromarray(right_arr, "L").save(mask_right)
        dual_lut = vtoon_profile_helper.create_character_lut_image(
            [
                vtoon_profile_helper.blender_uv_rect_to_lut_rect(
                    0.0,
                    0.0,
                    1.0,
                    1.0,
                    slot_id=vtoon_profile_helper.SLOT_CLOTH,
                    shadow_mask=0.95,
                    rim_mask=1.0,
                    rim_mask_tex=mask_left,
                    rim_mask_second=0.28,
                    rim_mask_second_tex=mask_right,
                )
            ],
            lut_size=32,
        )
        lut_arr = numpy_mod.array(dual_lut)
        lut_left_val = int(lut_arr[16, 4, 2])
        lut_right_val = int(lut_arr[16, 24, 2])
        # MatCap 2nd blend mask: LUT doubles in width, right half G = mask red per atlas cell (255 without mask, 0 when off)
        mc2_regions = [{"u0": 0.0, "u1": 0.5, "v0": 0.0, "v1": 1.0, "mask_g": str(mask_left), "mask_r": str(mask_right)},
                       {"u0": 0.5, "u1": 1.0, "v0": 0.0, "v1": 0.5, "mask_g": ""}, {"u0": 0.5, "u1": 1.0, "v0": 0.5, "v1": 1.0}]
        mc2_wide = numpy_mod.array(vtoon_profile_helper.vtoon_feature_mask_lut.attach_feature_mask_half(dual_lut, mc2_regions))
        mc2_mask_ok = bool(vtoon_profile_helper.vtoon_feature_mask_lut.attach_feature_mask_half(dual_lut, mc2_regions[2:]) is dual_lut
                           and mc2_wide.shape[:2] == (32, 64) and (mc2_wide[:, :32] == lut_arr).all() and mc2_wide[8, 34, 1] >= 250
                           and mc2_wide[8, 45, 1] <= 5 and mc2_wide[8, 34, 0] <= 5 and mc2_wide[8, 45, 0] >= 250
                           and mc2_wide[8, 56, 1] == 255 and mc2_wide[24, 56, 1] == 0 and mc2_wide[24, 56, 0] == 255)

        trans_reg_ok = (
            stored_ok
            and baked_null_2nd.getpixel((4, 4))[0] < 40
            and abs(mode1_tile.getpixel((4, 4))[3] - 180) <= 2
            and abs(mode2_tile.getpixel((4, 4))[3] - 90) <= 2
            and mode3_tile.getpixel((4, 4))[3] == 255
            and mode4_tile.getpixel((4, 4))[3] == 0
            and key_opaque < key_rq3000 < key_rq4000
            and vinyl_weight >= 0.95
            and tights_weight <= 0.05
            and sleeve_matte_weight <= 0.06
            and mean_red <= 0.05
            and center_peak >= 120
            and corner_max <= 2
            and lut_left_val >= 250
            and 65 <= lut_right_val <= 78
            and mc2_mask_ok
            and "D3D11_DEPTH_WRITE_MASK_ZERO" in hook_hpp_txt
            and "GetOrCreateCachedBlendState" in hook_hpp_txt
            and "GetOrCreateNoA2cBlendState" in hook_hpp_txt
            and "AlphaToCoverageEnable = FALSE" in hook_hpp_txt
            and "a2c=" in probe_hpp_txt
            and "OMSetDepthStencilState" in vtoon_cpp_txt
            and "engine.DrawForwardAlphaPasses(d3dCtx, capState.depthState, invokeOrig);" in vtoon_cpp_txt
            and "zwritePass_.Execute(d3dCtx, gameDepthState, runtimeConfig_.hairZWrite, runtimeConfig_.hairUnityAlpha, drawOrig);" in hook_hpp_txt
            and "if (isHairSlot && zwritePass.y > 0.5) {\n        compAlpha = finalAlpha;" in shaders_hpp_txt
            and "OMSetDepthStencilState(gameDepthState, stencilRef);" in zwrite_hpp_txt
            and "kPassCbSlot = 12u" in zwrite_hpp_txt
            and "?scriptRegister@@YAXPEAUHINSTANCE__@@P6AXXZ@Z" in hud_hpp_txt
            and "if (hudVisible) DrawPanel(hudInfo);" in hud_hpp_txt
            and "kToggleKey = VK_F11" in hud_hpp_txt
            and "kSetTextColour = 0xBE6B23FFA53FB442ull" in hud_hpp_txt
            and "0xBE6B23FFBBD146F7" not in hud_hpp_txt
            and "if (autoTest.Tick(natives_, hudInfo) && !autoTest.ShowHud())" in hud_hpp_txt
            and "VToonFrameCapture::Instance().OnPresent(swapChain);" in vtoon_cpp_txt
            and "onOutline = onOutline || (tapDepth < farLimit);" in shaders_hpp_txt and "float4 outlineColor;" in shaders_hpp_txt
            and "globPtr->outlineParams[0] = runtimeConfig_.outline" in hook_hpp_txt
            and "VToonCameraLens::OutlineLensFactor()" in hook_hpp_txt and "outlineCover = saturate(widthPx);" in shaders_hpp_txt
            and "PSSetShaderResources(21, 1, &charProf->shadowSrv);" in hook_hpp_txt and "Texture2D vtoonShadowTex" in shaders_hpp_txt
            and "GTAVVToon_autotest.ini" in (vtoon_asi_dir / "vtoon_autotest.hpp").read_text(encoding="utf-8")
            and "VToonDebugHud::Instance().Register(gOwnModule, shvMod, &ReadDebugHudInfo)" in vtoon_cpp_txt
            and "cbuffer VToonZWritePassCB : register(b12)" in shaders_hpp_txt
            and "if (zwritePass.x > 0.5 && ((zwritePass.x < 1.5) != isHairSlot))" in shaders_hpp_txt
            and "OMSetBlendState(capState.blendState" in vtoon_cpp_txt
            and "compAlpha" in shaders_hpp_txt
            and "0.3183" not in shaders_hpp_txt
            and "(!isHairSlot && specMask > 0.01)" in shaders_hpp_txt
            and "float sunGate = extWeight * saturate(natRaw * 3.0);" in shaders_hpp_txt
            and "evalNormZ = isHairSlot ? lerp(worldNormal.z, max(worldNormal.z, 0.20), 0.80) : worldNormal.z;" in shaders_hpp_txt
            and "evalNormZ = isHairSlot ? lerp(surfNormal.z, max(surfNormal.z, 0.20), 0.80) : surfNormal.z;" in shaders_hpp_txt
            and "float ambientZ = saturate(surfNormal.z * 0.5 + 0.5);" in shaders_hpp_txt
            and "ambientZ = saturate((isHairSlot ? evalNormZ" not in shaders_hpp_txt
            and "(globalScalars2.z > 0.5 && natTmp < 0.25)" in shaders_hpp_txt
            and "isHairSlot ? lerp(0.95, 1.0, ssaoVal)" in shaders_hpp_txt
            and "dot(-posRelCam, viewInverseMtx[2].xyz)" in shaders_hpp_txt
            and "2.077 * sunGate" in shaders_hpp_txt
            and "localLightPot" in shaders_hpp_txt
            and "saturate(dot(surfNormal, lightDir))" in shaders_hpp_txt
            and "localLightNorm" not in shaders_hpp_txt
            and "localNz" not in shaders_hpp_txt
            and "fgPerceptRef" in shaders_hpp_txt
            and "perceptComp" in shaders_hpp_txt
            and "normGain" in shaders_hpp_txt
            and "quadA" in shaders_hpp_txt
            and "lerp(1.12, lerp(1.28, 1.52, midAlphaWeight), max(hdrShoulder, 0.35))" in shaders_hpp_txt
            and "hairOpacityBand" not in shaders_hpp_txt
            and "hairContrastLift" not in shaders_hpp_txt
            and "hairHighExp" not in shaders_hpp_txt
            and "overwrite_profiles: bool = False" in build_asi_txt
            and "(overwrite_profiles or not dest_ini.is_file())" in build_asi_txt
            and "overwrite_profiles or not target_prof.is_file()" in build_asi_txt
            and "lerp(1.10, lerp(1.22, 1.52, midAlphaWeight), max(hdrShoulder, 0.35))" in shaders_hpp_txt
            and "outputData.targetSpec   = float4(0.0, 0.0, 0.0, 1.0);" in shaders_hpp_txt
            and "drawCharInfo.x + gbufSpecInt * 0.25" in shaders_hpp_txt
            and "float maskCharId = floor(maskSample.x + 0.01);" in shaders_hpp_txt
            and "float specMaskVal = saturate((maskSample.x - maskCharId) * 4.0);" in shaders_hpp_txt
            and "cbuffer ped_common_locals2 : register(b10)" in shaders_hpp_txt
            and "Texture2D pedSpecTex              : register(t5);" in shaders_hpp_txt
            and "SamplerState pedSpecSamp          : register(s5);" in shaders_hpp_txt
            and "float intWeight = (globalScalars2.z > 0.5) ? smoothstep(0.32, 0.16, natRaw) : 0.0;" in shaders_hpp_txt
            and "float fwdSsaoMod = isHairSlot ? 0.975 : 0.89;" in shaders_hpp_txt
            and "slopeBiasVal" in shaders_hpp_txt
            and "else if (abs(slopeBiasVal) > 1e-7)" in shaders_hpp_txt
            and 'elif role in ("hair", "hair_alpha"):' in hair_helper_txt
            and "liftedZ" not in shaders_hpp_txt
            and "glass_tokens" in atlas_src_txt
        )
        suite_passed &= print_status_result(
            "Transparency depth-write, RenderQueue sort, AlphaMaskMode & _Main2ndTex regression",
            trans_reg_ok,
            f"stored_mask={stored_ok} baked_r={baked_null_2nd.getpixel((4, 4))[0]} a_modes=({mode1_tile.getpixel((4, 4))[3]},{mode2_tile.getpixel((4, 4))[3]},{mode3_tile.getpixel((4, 4))[3]},{mode4_tile.getpixel((4, 4))[3]}) weights=({vinyl_weight:.2f},{tights_weight:.3f},{sleeve_matte_weight:.3f},{mean_red:.2f}) sphere=({center_peak},{corner_max}) lut=({lut_left_val},{lut_right_val})",
        )
    return suite_passed


def test_embedded_scene_materials_and_atlas_collection() -> bool:
    """Verify scene-embedded (!u!21) materials and lilToon-folder materials resolve into atlas collection."""
    import tempfile
    from PIL import Image as pil_image
    import modular_avatar_helper
    import universal_atlas_builder

    skin_mat_guid = "e1a00000000000000000000000000001"
    cloth_mat_guid = "e1a00000000000000000000000000002"
    avatar_fbx_guid = "e1a00000000000000000000000000003"
    skin_tex_guid = "e1a00000000000000000000000000004"
    face_tex_guid = "e1a00000000000000000000000000005"

    with tempfile.TemporaryDirectory(prefix="vrc2gtav_embedded_mat_") as tmp_dir:
        project_dir = Path(tmp_dir)
        assets_dir = project_dir / "Assets"
        liltoon_dir = assets_dir / "Avatar" / "Materials" / "lilToon"
        textures_dir = assets_dir / "Avatar" / "Textures"
        outfit_dir = assets_dir / "Outfit"
        liltoon_dir.mkdir(parents=True, exist_ok=True)
        textures_dir.mkdir(parents=True, exist_ok=True)
        outfit_dir.mkdir(parents=True, exist_ok=True)

        skin_tex = textures_dir / "Skin_Main.png"
        face_tex = textures_dir / "Face_Main.png"
        pil_image.new("RGBA", (4, 4), (240, 200, 190, 255)).save(skin_tex)
        pil_image.new("RGBA", (4, 4), (250, 210, 200, 255)).save(face_tex)
        (textures_dir / "Skin_Main.png.meta").write_text(f"fileFormatVersion: 2\nguid: {skin_tex_guid}\n", encoding="utf-8")
        (textures_dir / "Face_Main.png.meta").write_text(f"fileFormatVersion: 2\nguid: {face_tex_guid}\n", encoding="utf-8")

        avatar_fbx = assets_dir / "Avatar" / "TestAvatar.fbx"
        avatar_fbx.write_bytes(b"Kaydara FBX Binary  \x00\x1a\x00")
        (assets_dir / "Avatar" / "TestAvatar.fbx.meta").write_text(f"fileFormatVersion: 2\nguid: {avatar_fbx_guid}\n", encoding="utf-8")

        skin_mat = liltoon_dir / "Skin_External.mat"
        skin_mat.write_text(
            "%YAML 1.1\n--- !u!21 &2100000\nMaterial:\n  m_Name: Skin_External\n"
            "  m_SavedProperties:\n    m_TexEnvs:\n    - _MainTex:\n"
            f"        m_Texture: {{fileID: 2800000, guid: {skin_tex_guid}, type: 3}}\n"
            "    m_Colors:\n    - _Color: {r: 1, g: 1, b: 1, a: 1}\n",
            encoding="utf-8",
        )
        (liltoon_dir / "Skin_External.mat.meta").write_text(f"fileFormatVersion: 2\nguid: {skin_mat_guid}\n", encoding="utf-8")

        cloth_mat = outfit_dir / "Cloth.mat"
        cloth_mat.write_text(
            "%YAML 1.1\n--- !u!21 &2100000\nMaterial:\n  m_Name: Cloth\n"
            "  m_SavedProperties:\n    m_Colors:\n    - _Color: {r: 0.3, g: 0.4, b: 0.8, a: 1}\n",
            encoding="utf-8",
        )
        (outfit_dir / "Cloth.mat.meta").write_text(f"fileFormatVersion: 2\nguid: {cloth_mat_guid}\n", encoding="utf-8")

        scene_path = assets_dir / "TestAvatar.unity"
        scene_path.write_text(
            "%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n"
            "--- !u!1 &100\nGameObject:\n  m_Name: TestAvatar\n  m_IsActive: 1\n"
            "--- !u!4 &200\nTransform:\n  m_GameObject: {fileID: 100}\n"
            "  m_Children:\n  - {fileID: 201}\n  - {fileID: 202}\n  - {fileID: 203}\n  m_Father: {fileID: 0}\n"
            "--- !u!1 &101\nGameObject:\n  m_Name: ClothMesh\n  m_IsActive: 1\n"
            "--- !u!4 &201\nTransform:\n  m_GameObject: {fileID: 101}\n  m_Father: {fileID: 200}\n"
            "--- !u!137 &301\nSkinnedMeshRenderer:\n  m_GameObject: {fileID: 101}\n  m_Enabled: 1\n"
            f"  m_Mesh: {{fileID: 4300000, guid: {avatar_fbx_guid}, type: 3}}\n"
            f"  m_Materials:\n  - {{fileID: 2100000, guid: {cloth_mat_guid}, type: 2}}\n"
            "--- !u!1 &102\nGameObject:\n  m_Name: Body\n  m_IsActive: 1\n"
            "--- !u!4 &202\nTransform:\n  m_GameObject: {fileID: 102}\n  m_Father: {fileID: 200}\n"
            "--- !u!137 &302\nSkinnedMeshRenderer:\n  m_GameObject: {fileID: 102}\n  m_Enabled: 1\n"
            f"  m_Mesh: {{fileID: 4300000, guid: {avatar_fbx_guid}, type: 3}}\n"
            "  m_Materials:\n  - {fileID: 9001}\n"
            "--- !u!1 &103\nGameObject:\n  m_Name: Body all\n  m_IsActive: 1\n"
            "--- !u!4 &203\nTransform:\n  m_GameObject: {fileID: 103}\n  m_Father: {fileID: 200}\n"
            "--- !u!137 &303\nSkinnedMeshRenderer:\n  m_GameObject: {fileID: 103}\n  m_Enabled: 1\n"
            f"  m_Mesh: {{fileID: 4300000, guid: {avatar_fbx_guid}, type: 3}}\n"
            f"  m_Materials:\n  - {{fileID: 2100000, guid: {skin_mat_guid}, type: 2}}\n"
            "--- !u!21 &9001\nMaterial:\n  m_Name: SceneEmbeddedFace\n"
            "  m_SavedProperties:\n    m_TexEnvs:\n    - _MainTex:\n"
            f"        m_Texture: {{fileID: 2800000, guid: {face_tex_guid}, type: 3}}\n"
            "    m_Colors:\n    - _Color: {r: 1, g: 1, b: 1, a: 1}\n",
            encoding="utf-8",
        )

        plan_res = modular_avatar_helper.build_modular_avatar_bake_plan(
            scene_path,
            avatar_name="TestAvatar",
            assets_root=assets_dir,
            resolve_materials=True,
        )
        mesh_mats = plan_res.get("mesh_materials") or {}
        body_mats = mesh_mats.get("Body") or []
        body_all_mats = mesh_mats.get("Body all") or []
        body_entry = body_mats[0] if body_mats and isinstance(body_mats[0], dict) else {}
        body_mat_path = Path(str(body_entry.get("mat_path") or ""))
        body_mat_ok = (
            body_mat_path.is_file()
            and body_entry.get("name") == "SceneEmbeddedFace"
            and "m_Name: SceneEmbeddedFace" in body_mat_path.read_text(encoding="utf-8", errors="replace")
        )
        body_all_ok = any(
            isinstance(mat_item, dict) and mat_item.get("name") == "Skin_External"
            for mat_item in body_all_mats
        )
        collected_mats = universal_atlas_builder.collect_avatar_materials(
            scene_path,
            project_dir,
            avatar_fbx,
            ma_plan=plan_res,
            avatar_name="TestAvatar",
        )
        expected_names = {"Cloth", "SceneEmbeddedFace", "Skin_External"}
        collected_all_present = expected_names.issubset(set(collected_mats.keys()))
        passed = bool(plan_res.get("loaded")) and body_mat_ok and body_all_ok and collected_all_present
        return print_status_result(
            "Embedded scene materials (!u!21) & atlas collection",
            passed,
            f"body={body_entry.get('name')} collected={sorted(collected_mats.keys())}",
        )


def test_unresolved_mesh_materials_warning() -> bool:
    """Verify atlas builder warns on active meshes missing materials and stays silent when resolved."""
    import contextlib
    import io as io_stream
    import universal_atlas_builder

    missing_plan = {
        "loaded": True,
        "active_meshes": ["Body", "ClothMesh", "AssetHair"],
        "mesh_materials": {"ClothMesh": [{"name": "Cloth"}]},
        "fbx_instances": [],
        "asset_meshes": [{"name": "AssetHair", "asset": "Assets/AssetHair.asset", "bones": ["Head"]}],
    }
    missing_buf = io_stream.StringIO()
    with contextlib.redirect_stdout(missing_buf):
        universal_atlas_builder._warn_unresolved_active_mesh_materials(missing_plan)
    missing_out = missing_buf.getvalue()

    complete_plan = {
        "loaded": True,
        "active_meshes": ["Body", "ClothMesh", "AssetHair"],
        "mesh_materials": {"Body": [{"name": "SceneEmbeddedFace"}]},
        "fbx_instances": [{"mesh_materials": {"ClothMesh": [{"name": "Cloth"}]}}],
        "asset_meshes": [{"name": "AssetHair", "asset": "Assets/AssetHair.asset", "bones": ["Head"]}],
    }
    complete_buf = io_stream.StringIO()
    with contextlib.redirect_stdout(complete_buf):
        universal_atlas_builder._warn_unresolved_active_mesh_materials(complete_plan)
    complete_out = complete_buf.getvalue()

    many_plan = {
        "loaded": True,
        "active_meshes": [f"UnresolvedMesh_{idx:02d}" for idx in range(10)],
        "mesh_materials": {},
        "fbx_instances": [],
        "asset_meshes": [],
    }
    many_buf = io_stream.StringIO()
    with contextlib.redirect_stdout(many_buf):
        universal_atlas_builder._warn_unresolved_active_mesh_materials(many_plan)
    many_out = many_buf.getvalue()

    passed = (
        "Body" in missing_out
        and "ClothMesh" not in missing_out
        and "AssetHair" not in missing_out
        and complete_out == ""
        and "UnresolvedMesh_00" in many_out
        and "UnresolvedMesh_08" not in many_out
        and "+2" in many_out
    )
    return print_status_result(
        "Unresolved active mesh material warning",
        passed,
        f"missing_len={len(missing_out)} complete_len={len(complete_out)}",
    )


def _run_layers(layers: list, mode: str) -> list:
    """Run the suite layers one after the other under the pinned progress bar. The bar moves only when a check really
    finishes (the total comes from the last run, kept in the temp folder): a stuck check leaves it where it is."""
    import tempfile
    import terminal_progress

    steps_file = Path(tempfile.gettempdir()) / f"vrc2gtav_suite_steps_{mode}.txt"  # source-only and full runs have different sizes
    try:
        expected_steps = int(steps_file.read_text().strip())
    except (OSError, ValueError):
        expected_steps = 0
    terminal_progress.expect_steps(expected_steps if expected_steps >= 1 else 404)
    results = []
    terminal_progress.feed(f"[PROGRESS pct={terminal_progress.overall_percent(0.0):.2f}]")  # the runs before this one are already counted
    for position, (layer_title, layer_test) in enumerate(layers):
        print(f"{position + 1}/{len(layers)} {layer_title}")
        results.append((layer_title, layer_test()))
    print(f"[PROGRESS pct={terminal_progress.overall_percent(1.0):.1f}] {len(layers)}/{len(layers)}")
    try:
        steps_file.write_text(str(terminal_progress.steps_done()))
    except OSError:
        pass
    return results


def run_source_only_validation_suite() -> bool:
    """Run source-only checks (syntax, templates, i18n, quality, mirrors, First-Run/MA)."""
    separator_banner = "=" * 70
    print(f"\n{separator_banner}")
    print(f"      {i18n.translate('tests.source_banner')}")
    print(f"{separator_banner}")

    test_layers = [
        (i18n.translate("tests.suite_syntax"), test_python_syntax_compilation),
        (i18n.translate("tests.suite_bone_budgets"), run_ped_bone_budget_checks),
        (i18n.translate("tests.suite_templates"), test_source_templates_and_dummies),
        (i18n.translate("tests.suite_unity"), test_unity_scene_and_fallbacks),
        (i18n.translate("tests.suite_interchangeability"), test_avatar_interchangeability),
        (i18n.translate("tests.suite_custom_hair"), test_custom_unity_hair_support),
        (i18n.translate("tests.suite_first_run_ma"), test_first_run_modular_avatar_and_error_handling),
        ("MA ShapeChanger & Manual Shrink Suite", test_ma_shape_changer_and_manual_shrink),
        ("Embedded Scene Materials & Atlas Collection Suite", test_embedded_scene_materials_and_atlas_collection),
        ("Unresolved Mesh Materials Warning Suite", test_unresolved_mesh_materials_warning),
        (i18n.translate("tests.suite_npc"), test_universal_npc_pipeline),
        ("Restore-Vanilla & Multi-Slot Suite", test_restore_and_multislot_regressions),
        ("Booth Cross-Avatar & CFG Header Suite", test_cross_avatar_and_cfg_naming_regressions),
        ("Enhanced Edition Unit Tests", test_enhanced_unit_tests),
        (i18n.translate("tests.suite_i18n"), test_i18n_catalog_integrity),
        (i18n.translate("tests.suite_quality"), test_code_quality_and_mirror_sync),
    ]
    test_results_summary = _run_layers(test_layers, "source")
    total_passed = sum(1 for _title, success_status in test_results_summary if success_status)
    total_tests = len(test_results_summary)
    print(i18n.translate("tests.source_result", passed=total_passed, total=total_tests))
    print(f"{separator_banner}\n")
    return total_passed == total_tests


def run_full_validation_suite() -> bool:
    """Run the full validation suite against the local workspace and mods folder."""
    separator_banner = "=" * 70
    print(f"\n{separator_banner}")
    print(f"      {i18n.translate('tests.full_banner')}")
    print(f"{separator_banner}")

    test_layers = [
        (i18n.translate("tests.suite_syntax"), test_python_syntax_compilation),
        (i18n.translate("tests.suite_bone_budgets"), run_ped_bone_budget_checks),
        (i18n.translate("tests.suite_paths"), test_path_resolution),
        (i18n.translate("tests.suite_dummies"), test_dummy_mesh_integrity),
        (i18n.translate("tests.suite_unity"), test_unity_scene_and_fallbacks),
        (i18n.translate("tests.suite_interchangeability"), test_avatar_interchangeability),
        (i18n.translate("tests.suite_custom_hair"), test_custom_unity_hair_support),
        (i18n.translate("tests.suite_first_run_ma"), test_first_run_modular_avatar_and_error_handling),
        ("MA ShapeChanger & Manual Shrink Suite", test_ma_shape_changer_and_manual_shrink),
        ("Embedded Scene Materials & Atlas Collection Suite", test_embedded_scene_materials_and_atlas_collection),
        ("Unresolved Mesh Materials Warning Suite", test_unresolved_mesh_materials_warning),
        (i18n.translate("tests.suite_npc"), test_universal_npc_pipeline),
        ("Restore-Vanilla & Multi-Slot Suite", test_restore_and_multislot_regressions),
        ("Booth Cross-Avatar & CFG Header Suite", test_cross_avatar_and_cfg_naming_regressions),
        ("Enhanced Edition Unit Tests", test_enhanced_unit_tests),
        (i18n.translate("tests.suite_models"), test_compiled_drawables_and_textures),
        (i18n.translate("tests.suite_rpf"), test_deployed_rpf_encryption_headers),
        (i18n.translate("tests.suite_i18n"), test_i18n_catalog_integrity),
        (i18n.translate("tests.suite_quality"), test_code_quality_and_mirror_sync),
    ]
    test_results_summary = _run_layers(test_layers, "full")

    print(f"\n{separator_banner}")
    print(i18n.translate("tests.summary_header"))
    print(f"{separator_banner}")

    total_passed = sum(1 for _title, success_status in test_results_summary if success_status)
    total_tests = len(test_results_summary)

    for test_title, success_status in test_results_summary:
        result_label = i18n.translate(
            "tests.suite_passed" if success_status else "tests.suite_failed"
        )
        print(f"  {result_label:12} : {test_title}")

    print(i18n.translate("tests.full_result", passed=total_passed, total=total_tests))
    print(f"{separator_banner}\n")
    return total_passed == total_tests


def main() -> int:
    """CLI entry point for running the automated validation suite."""
    # the checks build throwaway Unity projects: they must not read or fill the user's real read cache
    os.environ.setdefault("U2R_CACHE_DIR", "0")
    resolve_startup_language()
    arg_parser = argparse.ArgumentParser(description=i18n.translate("tests.cli_desc"))
    arg_parser.add_argument(
        "--source-only",
        action="store_true",
        help=i18n.translate("tests.arg_source_only"),
    )
    arg_parser.add_argument(
        "--lang",
        choices=list(i18n.SUPPORTED_LANGUAGES) + ["auto"],
        default=None,
        help=i18n.translate("common.language_option_help"),
    )
    parsed_args = arg_parser.parse_args()
    if parsed_args.lang and parsed_args.lang != "auto":
        i18n.set_active_language(parsed_args.lang)
    remember_suite_language()

    import terminal_progress

    # VRC2GTAV_RUN_INDEX / VRC2GTAV_RUN_COUNT: this process is one of several runs (the two-run suite: Windows and WSL): one bar for all of them
    try:
        run_count = max(1, int(os.environ.get("VRC2GTAV_RUN_COUNT", "1")))
        run_index = int(os.environ.get("VRC2GTAV_RUN_INDEX", "0"))
    except ValueError:
        run_count, run_index = 1, 0
    terminal_progress.set_overall(run_index, run_count)
    bar_label = lambda: i18n.translate("progress.bar_label") + (f" {run_index + 1}/{run_count}" if run_count > 1 else "")

    with terminal_progress.progress_bar(bar_label, stream_children=False):
        if parsed_args.source_only:
            test_suite_success = run_source_only_validation_suite()
        else:
            test_suite_success = run_full_validation_suite()
    return 0 if test_suite_success else 1


if __name__ == "__main__":
    sys.exit(main())
