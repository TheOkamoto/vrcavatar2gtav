"""Source-only checks for scene / prefab-instance overrides that decide which meshes are built, called from the PhysBones/Unity suite."""

import tempfile
from pathlib import Path


def run_scene_override_checks(print_status_result) -> bool:
    """Objects deleted from a prefab instance (m_RemovedGameObjects) are left out like inactive ones, never a whole FBX."""
    import modular_avatar_yaml_layer as ma_yaml

    prefab_guid = "a56935c0276d5344fb1ca73a0be2ca46"
    with tempfile.TemporaryDirectory(prefix="vrc2gtav_removed_go_") as scene_dir:
        scene_path = Path(scene_dir) / "Removed.unity"
        scene_path.write_text(
            "%YAML 1.1\n"
            "%TAG !u! tag:unity3d.com,2011:\n"
            "--- !u!1001 &500\n"
            "PrefabInstance:\n"
            "  m_ObjectHideFlags: 0\n"
            "  serializedVersion: 2\n"
            "  m_Modification:\n"
            "    serializedVersion: 3\n"
            "    m_TransformParent: {fileID: 0}\n"
            "    m_Modifications:\n"
            f"    - target: {{fileID: 100, guid: {prefab_guid}, type: 3}}\n"
            "      propertyPath: m_Name\n"
            "      value: Hair_ears\n"
            "      objectReference: {fileID: 0}\n"
            "    m_RemovedComponents: []\n"
            "    m_RemovedGameObjects:\n"
            f"    - {{fileID: 7270527422185052599, guid: {prefab_guid}, type: 3}}\n"
            f"    - {{fileID: -2083930915437197177, guid: {prefab_guid},\n"
            "        type: 3}\n"
            "    m_AddedGameObjects: []\n"
            "    m_AddedComponents: []\n"
            f"  m_SourcePrefab: {{fileID: 100100000, guid: {prefab_guid}, type: 3}}\n",
            encoding="utf-8",
        )
        inst_info = ma_yaml.parse_unity_yaml_with_ma(scene_path)["prefab_instances"].get("500", {})
    active_map = ma_yaml.extract_renderer_mod_overrides(inst_info.get("mods", ()), expected_guid=prefab_guid)["active"]
    suite_passed = _embedded_fbx_material_checks(print_status_result)
    mmd_keys = [ma_yaml.normalize_bone_match_key(name) for name in ("Left arm", "Right elbow", "Left wrist", "Leg_R", "Left shoulder", "Arm")]
    import hand_skeleton_helper

    # Toe "fingers" of MMD-style outfits (Toe_Thumb_Proximal_L) skinned to hand bones stretched the boots up to the hands in game
    toe_hits = [hand_skeleton_helper.resolve_finger_or_arm_bone(name) for name in ("Toe_Thumb_Proximal_L", "Toe_Little_Distal_R", "Thumb_Proximal_L")]
    suite_passed &= print_status_result(
        "MMD-style bone names map like MA's HeuristicBoneMapper (Left arm -> upper arm, toe fingers stay on the foot)",
        mmd_keys == ["upperarm_l", "lowerarm_r", "hand_l", "upperleg_r", "shoulder_l", "arm"] and toe_hits == [None, None, "SKEL_L_Finger00"],
        f"keys={mmd_keys} toes={toe_hits}",
    )
    suite_passed &= _shared_mesh_name_shape_checks(print_status_result)
    suite_passed &= _stripped_fbx_bone_checks(print_status_result, scene_path_text=(
        "%YAML 1.1\n--- !u!4 &2011426478541105510 stripped\nTransform:\n"
        "  m_CorrespondingSourceObject: {fileID: 747969231759637169, guid: 1a29c66f31bab3e439e2090d1804646f,\n    type: 3}\n"
        "  m_PrefabInstance: {fileID: 1264200551025185751}\n"
    ))
    return suite_passed & print_status_result(
        "Prefab instance m_RemovedGameObjects hide the deleted parts (mixed hair assets keep only the parts left in the scene)",
        active_map == {"7270527422185052599": False, "-2083930915437197177": False} and inst_info.get("active") is True
        # own property, so removed bones never trip the FBX "most objects inactive -> whole model off" rule
        and sorted(mod["property"] for mod in inst_info.get("mods", ()) if mod["property"] != "m_Name") == ["m_RemovedGameObject"] * 2,
        f"active={active_map} inst_active={inst_info.get('active')}",
    )


def _shared_mesh_name_shape_checks(print_status_result) -> bool:
    """Two FBX files with a `Body` mesh: blendshape indices resolve with the renderer's own shape list, not the last FBX."""
    import blendshape_unity_yaml_layer as bshape_yaml

    airi_like = [f"airi_{idx}" for idx in range(583)]
    other_body = [f"other_{idx}" for idx in range(529)]
    picked_by_count = bshape_yaml.pick_fbx_shape_list([airi_like, other_body], 529, [79, 291])
    picked_by_reach = bshape_yaml.pick_fbx_shape_list([other_body, airi_like], None, [79, 560])
    picked_first = bshape_yaml.pick_fbx_shape_list([other_body, airi_like], 12, [3])
    with tempfile.TemporaryDirectory(prefix="vrc2gtav_mesh_ref_") as smr_dir:
        scene_path = Path(smr_dir) / "MeshRef.unity"
        scene_path.write_text(
            "%YAML 1.1\n--- !u!137 &10\nSkinnedMeshRenderer:\n  m_GameObject: {fileID: 11}\n  m_Enabled: 1\n"
            "  m_Mesh: {fileID: 4300000, guid: 0123456789abcdef0123456789ABCDEF, type: 3}\n  m_BlendShapeWeights:\n  - 100\n  - 0\n",
            encoding="utf-8",
        )
        smr_info = bshape_yaml._parse_unity_yaml_components(scene_path)["skinned_meshes"].get("10", {})
    shapes_ok = (
        picked_by_count is other_body and picked_by_reach is airi_like and picked_first is other_body
        and smr_info.get("mesh_guid") == "0123456789abcdef0123456789abcdef" and smr_info.get("weights") == [1.0, 0.0]
    )
    return print_status_result(
        "Blendshape names come from the renderer's own FBX (m_Mesh guid, then slot count), not another FBX with the same mesh name",
        shapes_ok,
        f"smr={smr_info}",
    )


def _embedded_fbx_material_checks(print_status_result) -> bool:
    """Embedded-material FBX: each renderer's scene m_Materials list (Unity submesh order) is matched to its FBX mesh."""
    import blendshape_unity_yaml_layer as yaml_layer

    fbx_slots = {"Long Boots": ["jewels", "Low Poly C", "UV Boots"], "Coat": ["Fur_1", "Back_1", "Coat"], "Neck Fur": ["Fur_4"]}
    mat_paths = {f"{idx:032x}": Path(f"Mat/Black/{stem}.mat") for idx, stem in enumerate(("Boots", "Jewel", "Low Poly Chain", "Coat", "Fur", "Back"), 1)}
    guid_of = {path.stem: guid for guid, path in mat_paths.items()}
    scene_lists = {"11": ["Boots", "Jewel", "Low Poly Chain"], "22": ["Coat", "Fur", "Back"], "33": ["Fur"], "44": ["Fur", "Back"]}
    pool_mods = [
        {"target_fid": rend_fid, "target_guid": "", "property": f"m_Materials.Array.data[{slot_idx}]", "value": "", "ref_fid": "2100000", "ref_guid": guid_of[stem]}
        for rend_fid, stems in scene_lists.items() for slot_idx, stem in enumerate(stems)
    ]
    saved_funcs = (yaml_layer.extract_fbx_model_meshes_and_materials, yaml_layer._read_fbx_meta_external_materials)
    yaml_layer.extract_fbx_model_meshes_and_materials = lambda _path: {name: list(slots) for name, slots in fbx_slots.items()}
    yaml_layer._read_fbx_meta_external_materials = lambda _path: {}
    try:
        payload = yaml_layer.collect_model_prefab_instance_payload(
            Path("Outfit.fbx"), pool_mods, Path("Scene.unity"),
            lambda guids, _anchor: {guid: mat_paths[guid] for guid in guids if guid in mat_paths},
            lambda guids, _anchor, resolved: [{"mat_path": str(resolved[guids[0]])}] if guids[0] in resolved else [],
        )
    finally:
        yaml_layer.extract_fbx_model_meshes_and_materials, yaml_layer._read_fbx_meta_external_materials = saved_funcs
    got = {mesh: [Path(item["mat_path"]).stem for item in mats] for mesh, mats in payload.get("mesh_materials", {}).items()}
    return print_status_result(
        "Embedded-material FBX use each renderer's scene materials in Unity submesh order (UV Boots -> Boots.mat first)",
        got == {"Long Boots": ["Boots", "Jewel", "Low Poly Chain"], "Coat": ["Coat", "Fur", "Back"], "Neck Fur": ["Fur"]},
        f"got={got}",
    )


def _implicit_instance_id_checks(print_status_result) -> bool:
    """A prefab that nests another prefab without overriding it still owns its objects: (instance XOR source) & 0x7FFF..."""
    import unity_fbx_fileid_layer

    inner_guid = "0123456789abcdef0123456789abcdef"
    with tempfile.TemporaryDirectory(prefix="vrc2gtav_implicit_") as prefab_dir:
        inner_path, outer_path = Path(prefab_dir) / "Inner.prefab", Path(prefab_dir) / "Sub" / "Outer.prefab"
        outer_path.parent.mkdir()
        inner_path.write_text("%YAML 1.1\n--- !u!4 &1234\nTransform:\n  m_Father: {fileID: 0}\n", encoding="utf-8")
        Path(str(inner_path) + ".meta").write_text(f"fileFormatVersion: 2\nguid: {inner_guid}\n", encoding="utf-8")
        outer_path.write_text(
            "%YAML 1.1\n--- !u!1001 &500\nPrefabInstance:\n  m_Modification:\n    m_Modifications: []\n"
            f"  m_SourcePrefab: {{fileID: 100100000, guid: {inner_guid}, type: 3}}\n", encoding="utf-8",
        )
        outer_ids = unity_fbx_fileid_layer.known_object_file_ids(outer_path)
    # Shinano's hat: the scene moves Casket (an object only implicit in Casket.prefab), so the override must find it
    import unity_fbx_node_trs_layer as node_trs

    tilt_quat = {"x": 0.2283, "y": 0.0, "z": 0.0, "w": 0.9736}
    saved_funcs = (node_trs.fbx_unity_local_trs, node_trs.fbx_mesh_node_paths)
    node_trs.fbx_unity_local_trs = lambda _path: {"": node_trs.IDENTITY_TRS, "Casket": node_trs.IDENTITY_TRS, "Armature": node_trs.IDENTITY_TRS, "Armature/Casket": node_trs.IDENTITY_TRS}
    node_trs.fbx_mesh_node_paths = lambda _path: {"Casket"}
    try:
        _root, bone_deltas = node_trs.instance_root_and_bone_deltas(Path("Casket.fbx"), {
            unity_fbx_fileid_layer.unity_model_file_id("Transform", "Casket"): {"m_LocalPosition": {"x": 0.0, "y": 0.0, "z": 0.0}},
            unity_fbx_fileid_layer.unity_model_file_id("Transform", "Armature/Casket"): {"m_LocalRotation": tilt_quat},
        })
    finally:
        node_trs.fbx_unity_local_trs, node_trs.fbx_mesh_node_paths = saved_funcs
    # the mesh object named like the bone must not hide the bone's tilt (hat floated level above the head)
    bone_tilted = abs(bone_deltas.get("Casket", [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0]])[1][1] - 1.0) > 0.05
    suite_passed = print_status_result(
        "A bone re-posed by a prefab keeps its delta when a mesh object of the FBX has the same name (Casket hat tilts onto the head)",
        bone_tilted and set(bone_deltas) == {"Casket"},
        f"deltas={sorted(bone_deltas)}",
    )
    return suite_passed & print_status_result(
        "Objects of un-overridden nested prefab instances are known by their implicit fileIDs (scene moves the hat onto the head)",
        outer_ids == {"500", "1318"},
        f"ids={sorted(outer_ids)}",
    )


def _stripped_fbx_bone_checks(print_status_result, scene_path_text: str) -> bool:
    """Accessory prefabs parented to a stripped bone of a name-table-less FBX: the bone is named from Unity's hashed fileID."""
    import modular_avatar_yaml_layer as ma_yaml
    import unity_fbx_fileid_layer

    with tempfile.TemporaryDirectory(prefix="vrc2gtav_stripped_") as doc_dir:
        doc_path = Path(doc_dir) / "Outfit.prefab"
        doc_path.write_text(scene_path_text, encoding="utf-8")
        stripped = ma_yaml.parse_unity_yaml_with_ma(doc_path).get("stripped_sources", {})
    # real pair from a MochiFitter-era "For Airi" outfit: the Casket accessory hangs from Head
    head_fid = unity_fbx_fileid_layer.unity_model_file_id("Transform", "Armature/Hips/Spine/Chest/Neck/Head")
    # Tweed 2.prefab recolours the Casket renderer nested in Casket.prefab: (4075810806474164030 XOR -681963775231755407) & 0x7FFF...
    outer_guid, fbx_guid = "9876ec1f36c9f024191320429a836132", "feb34553783153a4eace7fa8eb22f6f4"
    nested = unity_fbx_fileid_layer.translate_mods_into_nested_instance(
        [{"target_fid": "5627562032459365455", "target_guid": outer_guid, "property": "m_Materials.Array.data[0]"},
         {"target_fid": "5627562032459365455", "target_guid": fbx_guid, "property": "m_Name"}],
        outer_guid, "4075810806474164030", fbx_guid, {"-681963775231755407", "8541408261623020402"})
    suite_passed = print_status_result(
        "Outer-prefab overrides reach objects of nested prefab instances (variant colour packs recolour nested accessories)",
        [(mod["target_fid"], mod["target_guid"]) for mod in nested] == [("-681963775231755407", fbx_guid)],  # only ids the nested source has
        f"nested={nested}",
    )
    suite_passed &= _implicit_instance_id_checks(print_status_result)
    return suite_passed & print_status_result(
        "Stripped FBX bones are named from Unity's XXH64 fileIDs (accessory on Head no longer lands at the feet)",
        stripped == {"2011426478541105510": ("747969231759637169", "1a29c66f31bab3e439e2090d1804646f")}
        and head_fid == "747969231759637169" and unity_fbx_fileid_layer.xxh64(b"") == 0xEF46DB3751D8E999,
        f"stripped={stripped} head_fid={head_fid}",
    )
