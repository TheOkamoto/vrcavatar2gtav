"""Source-only checks for scene / prefab-instance overrides that decide which meshes are built, called from the PhysBones/Unity suite."""

import os
import re
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path
import vrc2gtav_i18n as i18n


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
    suite_passed &= _build_performance_equivalence_checks(print_status_result)
    suite_passed &= _face_corner_normal_checks(print_status_result)
    suite_passed &= _hanging_piece_checks(print_status_result)
    suite_passed &= _neck_yft_checks(print_status_result)
    suite_passed &= _neck_pivot_checks(print_status_result)
    suite_passed &= _neck_choker_checks(print_status_result)
    suite_passed &= _fitted_under_skin_checks(print_status_result)
    suite_passed &= _mesh_asset_checks(print_status_result)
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
    suite_passed &= _mesh_filter_name_checks(print_status_result)
    suite_passed &= _nested_hair_bone_checks(print_status_result)
    suite_passed &= _physbone_resolution_checks(print_status_result)
    suite_passed &= _physbone_instance_checks(print_status_result)
    suite_passed &= _hair_budget_checks(print_status_result)
    suite_passed &= _hair_default_state_checks(print_status_result)
    suite_passed &= _guid_search_resume_checks(print_status_result)
    suite_passed &= _guid_disk_cache_checks(print_status_result)
    suite_passed &= _hashed_renderer_material_checks(print_status_result)
    suite_passed &= _mesh_copy_checks(print_status_result)
    suite_passed &= _scene_parent_checks(print_status_result)
    suite_passed &= _animator_default_checks(print_status_result)
    return suite_passed & print_status_result(
        "Stripped FBX bones are named from Unity's XXH64 fileIDs (accessory on Head no longer lands at the feet)",
        stripped == {"2011426478541105510": ("747969231759637169", "1a29c66f31bab3e439e2090d1804646f")}
        and head_fid == "747969231759637169" and unity_fbx_fileid_layer.xxh64(b"") == 0xEF46DB3751D8E999,
        f"stripped={stripped} head_fid={head_fid}",
    )


def _nested_hair_bone_checks(print_status_result) -> bool:
    """Hair PhysBones on bones of a nested FBX: the "stripped" objects get names, parents and children back."""
    import physbone_unity_fbx_layer as fbx_layer
    import unity_fbx_fileid_layer as fileid

    saved_paths = fileid._fbx_node_paths
    fileid._fbx_node_paths = lambda _path: ["Hair", "Hair/Head", "Hair/Head/Bang", "Hair/Head/Bang/Tip"]
    try:
        with tempfile.TemporaryDirectory(prefix="vrc2gtav_hairfbx_") as asset_dir:
            fbx_path = Path(asset_dir) / "Hair.fbx"
            fbx_path.write_bytes(b"")
            # a single top node ("Hair") is the model root, so Unity leaves it out of every hashed path
            bang_object = fileid.unity_model_file_id("GameObject", "Head/Bang")
            doc = {
                "pis": {"500": {"source_prefab": ("100100000", "a" * 32), "parent_tf": ("0", ""), "mods": []}},
                "gos": {"10": {"stripped": True, "src": (bang_object, "a" * 32), "pi": ("500", "")}},
                "tfs": {}, "pbs": {"1": {"go": ("10", "")}},
            }
            resolved = fbx_layer.resolve_stripped_objects(doc, {"a" * 32: fbx_path})
    finally:
        fileid._fbx_node_paths = saved_paths
    names: list = []
    current = next((tid for tid, node in resolved["tfs"].items() if node["go"][0] == "10"), "")
    while current in resolved["tfs"]:
        names.append(resolved["gos"][resolved["tfs"][current]["go"][0]]["name"])
        current = resolved["tfs"][current]["father"][0]
    tips = [node for node in resolved["tfs"].values() if resolved["gos"][node["go"][0]]["name"] == "Tip"]
    return print_status_result(
        i18n.translate("tests.hair_nested_fbx_bones"),
        names == ["Bang", "Head", "Hair"] and len(tips) == 1 and not doc["tfs"],
        f"chain={names} tips={len(tips)}",
    )


def _physbone_resolution_checks(print_status_result) -> bool:
    import physbone_helper as physbone_mod

    with tempfile.TemporaryDirectory() as folder:
        scene, bad, cfg = (Path(folder) / name for name in ("Empty.unity", "Bad.unity", "slot.cfg"))
        scene.write_text("--- !u!1 &1\nGameObject:\n  m_Name: Empty\n--- !u!4 &2\nTransform:\n  m_GameObject: {fileID: 1}\n", encoding="utf-8")
        bad.write_text("%YAML 1.1\n", encoding="utf-8")
        cfg.write_text("[chain.previous]\n", encoding="utf-8")
        options = dict(override_source="unity", unity_assets_root=folder, save_cfg_path=cfg, precomputed_ma_plan={"loaded": True})
        fell_back = physbone_mod.resolve_character_physbones({}, override_unity_scene=bad, **options)["source_used"] != "unity"
        cfg.write_text("[chain.previous]\n", encoding="utf-8")
        physbone_mod.resolve_character_physbones({}, override_unity_scene=scene, save_empty_cfg=False, **options)
        preserved = cfg.read_text(encoding="utf-8") == "[chain.previous]\n"
        result = physbone_mod.resolve_character_physbones({"physbones_cfg": str(cfg)}, override_unity_scene=scene, **options)
        saved = physbone_mod.load_physbone_config(cfg)
        passed = print_status_result(
            "Empty Unity builds replace stale physics; a failed extraction falls back and an empty preset export keeps the file",
            fell_back and preserved and result["source_used"] == "unity" and result["saved_cfg_path"] == str(cfg)
            and not saved["chains"] and saved["metadata"].get("chain_count") == "0",
            f"fell_back={fell_back} preserved={preserved} chains={len(saved['chains'])}",
        )

    def chain(name, parent):
        return {"chain_bones": [name, name + "_tip"], "source_bones": [name], "parent_bone": parent}

    chains = {"base": chain("PB_Base", "SKEL_Head"), "host": chain("PB_Host", "PB_Base_tip"),
              "mid": chain("PB_Mid", "PB_Host_tip"), "child": chain("PB_Child", "PB_Mid")}
    parents = []
    for weights in ({"pb_child"}, {"pb_child", "pb_base"}):
        child = physbone_mod.prune_orphaned_physbone_chains(chains, weights)["chains"]["child"]
        parents.append((child["parent_bone"], child.get("parent_bone_tag")))
    return passed & print_status_result(
        "Pruned hosts reconnect a weighted child to its nearest surviving parent and tag",
        parents == [("SKEL_Head", physbone_mod.PARENT_BONE_TAGS["SKEL_Head"]), ("PB_Base_tip", physbone_mod.compute_gtav_bone_tag("PB_Base_tip"))],
        str(parents),
    )


def _physbone_instance_checks(print_status_result) -> bool:
    import physbone_helper as physbone_mod

    guid = "acbdf123" * 4

    def node(tid, name, father=0):
        return (f"--- !u!1 &{tid+100}\nGameObject:\n  m_Name: {name}\n--- !u!4 &{tid}\nTransform:\n"
                f"  m_GameObject: {{fileID: {tid+100}}}\n  m_Father: {{fileID: {father}}}\n")

    def mod(target, path, value="", ref="0"):
        return (f"    - target: {{fileID: {target}, guid: {guid}, type: 3}}\n      propertyPath: {path}\n"
                f"      value: {value}\n      objectReference: {{fileID: {ref}}}\n")

    def instance(slot_index, parent, mods):
        return (f"--- !u!1001 &{slot_index}\nPrefabInstance:\n  m_Modification:\n    m_TransformParent: {{fileID: {parent}}}\n"
                f"    m_Modifications:\n{mods}  m_SourcePrefab: {{fileID: 100100000, guid: {guid}, type: 3}}\n")

    with tempfile.TemporaryDirectory() as folder:
        assets = Path(folder)
        (assets / "Avatar.prefab.meta").write_text(f"guid: {guid}\n", encoding="utf-8")
        (assets / "Avatar.prefab").write_text(
            node(1, "Original") + node(2, "Tail", 1) + node(3, "Tip", 2) + node(4, "Bow", 1)
            + node(5, "Left", 4) + node(6, "Right", 4)
            + "--- !u!114 &20\nMonoBehaviour:\n  m_GameObject: {fileID: 101}\n"
            + f"  m_Script: {{fileID: {physbone_mod.VRCHAT_PHYSBONE_CLASS_FILE_ID}, guid: {physbone_mod.VRCHAT_PHYSBONE_SCRIPT_GUID}, type: 3}}\n"
            + "  rootTransform: {fileID: 2}\n  ignoreTransforms:\n  - {fileID: 5}\n  - {fileID: 3}\n", encoding="utf-8")
        scene = assets / "Scene.unity"
        scene.write_text(
            node(10, "Other") + node(4, "Scarf", 10) + node(5, "End", 4) + node(6, "Skip", 4)
            + instance(21, 0, mod(101, "m_Name", "Selected") + mod(20, "pull", "0.7"))
            + instance(22, 10, mod(20, "rootTransform", ref=f"4, guid: {guid}, type: 3")
                       + mod(20, "ignoreTransforms.Array.data[0]", ref="70"))
            + "--- !u!4 &70 stripped\nTransform:\n" + f"  m_CorrespondingSourceObject: {{fileID: 6, guid: {guid}, type: 3}}\n"
            + "  m_PrefabInstance: {fileID: 22}\n"
            + instance(23, 10, mod(20, "rootTransform", ref="4") + mod(20, "ignoreTransforms.Array.size", "1")
                       + mod(20, "ignoreTransforms.Array.data[0]", ref="6"))
            + instance(24, 10, mod(20, "ignoreTransforms.Array.size", "0")), encoding="utf-8")

        def extract(name):
            return physbone_mod.extract_unity_scene_physbones(scene, avatar_name=name, unity_assets_root=assets,
                                                    precomputed_ma_plan={"loaded": True}, prune_orphaned=False)

        other = [chain["spoke_bones"] for chain in extract("Other")["chains"]]
        selected = extract("Selected")
        top = [(chain["spoke_bones"], chain["pull"]) for chain in selected["chains"]]
    passed = print_status_result(
        "Exact top-level prefab selection isolates its chains and applies its overrides",
        selected["root_name"] == "Selected" and top == [(["Tail"], 0.7)], str(top),
    )
    return passed & print_status_result(
        "PhysBone root and ignore overrides distinguish prefab, stripped and scene references across instances",
        other == [["Bow", "Left"], ["Scarf", "End"], ["Tail", "Tip"]], str(other),
    )


def _hair_budget_checks(print_status_result) -> bool:
    """63 custom bones: hair without bones of its own rides a kept strand, never the rigid head."""
    import physbone_helper

    def chain(name: str, parent: str = "SKEL_Head") -> dict:
        return {"root_bone": name, "spoke_bones": [name, name + "_mid", name + "_end"], "parent_bone": parent}

    def rigid(packed: dict, name: str) -> bool:
        return str(packed["bone_mapping"].get(name.lower(), "SKEL_Head")).startswith("SKEL_")

    hair = ["Hair_Front", "Hair_Back", "Hair_Side", "Hair_Ahoge", "Hair_Tail"]
    packed = physbone_helper.pack_physbone_chains_to_gtav_budget(
        [chain(name) for name in hair] + [chain("Earring")], max_custom_bones=4
    )
    suite_passed = print_status_result(
        i18n.translate("tests.hair_budget_overflow"),
        not any(rigid(packed, name) for name in hair) and rigid(packed, "Earring") and len(packed["custom_bones"]) <= 4,
        f"rigid={[name for name in hair if rigid(packed, name)]} bones={len(packed['custom_bones'])}",
    )
    ribbons = [chain("Ribbon_0"), chain("Ribbon_3"), chain("Ribbon_1", "SKEL_Neck_1"), chain("Ribbon_2", "SKEL_Pelvis")]
    for ribbon in ribbons[2:]:
        ribbon["spoke_bones"].pop()
    keys = list(physbone_helper.pack_physbone_chains_to_gtav_budget(ribbons)["chains"])
    suite_passed &= print_status_result(
        "Chain names advance past an occupied numeric fallback", keys == ["ribbon_0", "ribbon_3", "ribbon", "ribbon_4"], str(keys),
    )
    short = {"root_bone": "Hair_Tip", "spoke_bones": ["Hair_Tip"], "parent_bone": "SKEL_Head"}
    lone = physbone_helper.pack_physbone_chains_to_gtav_budget([short, chain("Hair_Tip_Long")], max_custom_bones=2)
    suite_passed &= len(lone["custom_bones"]) <= 2 and not rigid(lone, "Hair_Tip_Long")  # riding a one-bone strand
    crowded = physbone_helper.pack_physbone_chains_to_gtav_budget(
        [chain("Skirt_Front", "SKEL_Pelvis"), chain("Skirt_Back", "SKEL_Pelvis"), chain("flont")], max_custom_bones=4
    )
    return suite_passed & print_status_result(
        i18n.translate("tests.hair_budget_keeps_one"),
        not rigid(crowded, "flont") and len(crowded["custom_bones"]) <= 4,
        f"map={crowded['bone_mapping'].get('flont')}",
    )


def _hair_default_state_checks(print_status_result) -> bool:
    """Scene-off but shown by the menu is visible hair; hidden on load stays last in the budget."""
    import u2r_morph_export
    from physbone_scene_extractor_layer import _strands_under_head

    plan = {"toggle_shown_objects": ["blue"], "toggle_hidden_objects": ["braid"], "object_toggles": {"Hairs/Long": True}}
    woken, shown = u2r_morph_export.woken_names(plan), u2r_morph_export.shown_names(plan)
    suite_passed = print_status_result(
        i18n.translate("tests.hair_shown_by_default"),
        woken == {"braid"} and shown == {"blue", "long"},
        f"woken={sorted(woken)} shown={sorted(shown)}",
    )
    spokes, names = _strands_under_head([["Head", "front", "front.001"], ["Head", "Eye.L"]], ["Head", "front", "front.001"])
    return suite_passed & print_status_result(
        i18n.translate("tests.hair_head_physbone"),
        spokes == [["front", "front.001"]] and names == ["front", "front.001"],
        f"spokes={spokes} names={names}",
    )


def _guid_search_resume_checks(print_status_result) -> bool:
    """A search that stopped early must leave its unread folders for the next one (several slots, one process)."""
    import physbone_unity_fbx_layer as fbx_layer

    with tempfile.TemporaryDirectory(prefix="vrc2gtav_guidscan_") as asset_dir:
        pack = Path(asset_dir) / "pack"
        (pack / "nested").mkdir(parents=True)
        for folder, name, guid in ((pack, "One.prefab", "1" * 32), (pack / "nested", "Two.prefab", "2" * 32)):
            (folder / name).write_text("%YAML 1.1\n", encoding="utf-8")
            (folder / f"{name}.meta").write_text(f"fileFormatVersion: 2\nguid: {guid}\n", encoding="utf-8")
        seed = [pack / "One.prefab"]
        first = fbx_layer._index_unity_asset_guids(asset_dir, {"1" * 32}, seed_files=seed)
        fbx_layer._UNITY_GUID_CACHE.pop(str(Path(asset_dir).resolve()), None)  # only the walk's own state remains
        second = fbx_layer._index_unity_asset_guids(asset_dir, {"2" * 32}, seed_files=seed)
    return print_status_result(
        i18n.translate("tests.guid_search_resumes"),
        list(first) == ["1" * 32] and list(second) == ["2" * 32],
        f"first={len(first)} second={len(second)}",
    )


def _guid_disk_cache_checks(print_status_result) -> bool:
    """The saved GUID index is reused untouched, and dropped as soon as any .meta below Assets changes (no timer)."""
    import json
    import unity_hair_bake_layer as hair_layer

    def meta(folder: Path, name: str, guid: str) -> Path:
        path = folder / f"{name}.meta"
        path.write_text(f"fileFormatVersion: 2\nguid: {guid}\n", encoding="utf-8")
        return path

    with tempfile.TemporaryDirectory(prefix="vrc2gtav_guiddisk_") as asset_text:
        assets = Path(asset_text) / "Assets"
        deep = assets / "Pack" / "Textures" / "Skin"
        deep.mkdir(parents=True)
        for extra in ("A", "B", "C"):
            (assets / extra).mkdir()
        deep_meta = meta(deep, "face.png", "a" * 32)
        meta(assets / "A", "one.fbx", "b" * 32)
        cache_file = hair_layer._guid_cache_file(assets)
        reads: list = []
        real_reader = hair_layer._read_meta_guid_pair
        hair_layer._read_meta_guid_pair = lambda path: (reads.append(path), real_reader(path))[1]

        def index() -> dict:
            hair_layer._GUID_CACHE_BY_ROOT.pop(str(assets.resolve()), None)  # a new process: only the disk copy remains
            reads.clear()
            return hair_layer._index_meta_tree(assets, use_disk_cache=True)

        try:
            cold = index()
            warm = index()
            reused = len(reads) == 0 and warm == cold and len(cold) == 2  # nothing was read again
            # a pack imported deep down (the old check only looked at the folders directly inside Assets)
            meta(deep, "hair.png", "c" * 32)
            after_new = index()
            sees_new = "c" * 32 in after_new and len(reads) >= 3
            index()
            # a .meta overwritten in place keeps its folder's date, but not its own: a GUID swapped by a re-import is seen
            deep_meta.write_text(f"fileFormatVersion: 2\nguid: {'d' * 32}\n", encoding="utf-8")
            os.utime(deep_meta, ns=(deep_meta.stat().st_atime_ns, deep_meta.stat().st_mtime_ns + 5_000_000_000))
            after_edit = index()
            sees_edit = "d" * 32 in after_edit and "a" * 32 not in after_edit
            # removing a .meta is seen; a change inside a skipped folder (lilToon) is not a reason to rebuild
            deep_meta.unlink()
            sees_removal = "d" * 32 not in index()
            (assets / "liltoon").mkdir()
            index()
            meta(assets / "liltoon", "shader.shader", "e" * 32)
            index()
            ignores_skipped = len(reads) == 0
            # the same folder written another way finds the same saved index; a half-written or corrupt file is rebuilt
            other_spelling = assets / ".." / "Assets"
            hair_layer._GUID_CACHE_BY_ROOT.pop(str(assets.resolve()), None)
            reads.clear()
            same_folder = len(hair_layer._index_meta_tree(other_spelling, use_disk_cache=True)) == 2 and len(reads) == 0
            cache_file.write_text('{"root": ', encoding="utf-8")
            index()
            rebuilds_corrupt = len(reads) > 0 and json.loads(cache_file.read_text(encoding="utf-8"))["signature"] != ""
            # a cache saved by an older version (root date, no fingerprint) is not trusted
            payload = json.loads(cache_file.read_text(encoding="utf-8"))
            payload.pop("signature", None)
            payload["root_mtime_ns"] = assets.stat().st_mtime_ns
            cache_file.write_text(json.dumps(payload), encoding="utf-8")
            index()
            drops_old = len(reads) > 0
            # an old copy (more than a day) is dropped even when nothing changed
            payload = json.loads(cache_file.read_text(encoding="utf-8"))
            payload["saved_at"] = payload["saved_at"] - 90000.0
            cache_file.write_text(json.dumps(payload), encoding="utf-8")
            index()
            drops_aged = len(reads) > 0
            # a big pack among many folders (Assets with 290 folders, one pack with 3866 .meta files) is indexed whole and saved
            big_assets = Path(asset_text) / "Big" / "Assets"
            for number in range(100):
                (big_assets / f"f{number:03d}").mkdir(parents=True)
                meta(big_assets / f"f{number:03d}", "x.png", f"{number + 1:032x}")
            for number in range(2100):
                meta(big_assets / "f000", f"t{number}.png", f"{10_000 + number:032x}")
            big_file = hair_layer._guid_cache_file(big_assets)
            try:
                hair_layer._GUID_CACHE_BY_ROOT.pop(str(big_assets.resolve()), None)
                big_map = hair_layer._index_meta_tree(big_assets, use_disk_cache=True)
                big_whole = len(big_map) == 2200 and f"{12_099:032x}" in big_map and big_file.is_file()
            finally:
                hair_layer._GUID_CACHE_BY_ROOT.pop(str(big_assets.resolve()), None)
                hair_layer._GUID_CACHE_COMPLETE_BY_ROOT.pop(str(big_assets.resolve()), None)
                try:
                    big_file.unlink()
                except OSError:
                    pass
        finally:
            hair_layer._read_meta_guid_pair = real_reader
            hair_layer._GUID_CACHE_BY_ROOT.pop(str(assets.resolve()), None)
            hair_layer._GUID_CACHE_COMPLETE_BY_ROOT.pop(str(assets.resolve()), None)
            try:
                cache_file.unlink()
            except OSError:
                pass
    return print_status_result(
        "GUID index on disk: reused while no .meta changed, rebuilt after any change below Assets (fingerprint instead of a 5 minute timer)",
        reused and sees_new and sees_edit and sees_removal and ignores_skipped and same_folder and rebuilds_corrupt and drops_old and drops_aged and big_whole,
        f"reused={reused} new={sees_new} edit={sees_edit} removed={sees_removal} skipped={ignores_skipped} spelling={same_folder} corrupt={rebuilds_corrupt} old_format={drops_old} aged={drops_aged} big_pack={big_whole}",
    )


def _mesh_filter_name_checks(print_status_result) -> bool:
    """A MeshFilter whose object was renamed (Airi's `chounomannaka` showing mesh `球`) is named from the mesh fileID."""
    import unity_fbx_fileid_layer

    saved_func = unity_fbx_fileid_layer._fbx_node_paths
    unity_fbx_fileid_layer._fbx_node_paths = lambda _path: ["Armature", "chou", "球"]
    try:
        name_map = unity_fbx_fileid_layer.fbx_mesh_names_by_file_id(Path("suite_mesh_names_fake.fbx"))
    finally:
        unity_fbx_fileid_layer._fbx_node_paths = saved_func
    # real pair from chouchotuki.fbx (Airi's butterfly): the wings `chou` are skinned, the body `球` only uses the mesh asset
    return print_status_result(
        "Meshes of name-table-less FBX are named from Unity's `Type:Mesh-><name><index>` fileIDs (butterfly body no longer pulls the whole FBX)",
        name_map.get("-854089519793114051") == "chou" and name_map.get("-1974612598188881842") == "球",
        f"names={name_map}",
    )


def _hashed_renderer_material_checks(print_status_result) -> bool:
    """Renderer overrides of a name-table-less FBX reach their mesh by the hashed renderer fileID, not by material names."""
    import blendshape_unity_yaml_layer as yaml_layer

    # Crash on you (Manuka): FBX slots "Material" / "Cube_018" are drawn with Brown.mat / Button.mat; socks have no FBX slot
    fbx_slots = {"Coat Low": ["Material", "Cube_018"], "Socks": [], "Bag": ["Bag"]}
    mat_paths = {f"{idx:032x}": Path(f"Mat/{stem}.mat") for idx, stem in enumerate(("Brown", "Button", "Knit"), 1)}
    guid_of = {path.stem: guid for guid, path in mat_paths.items()}
    pool_mods = [
        {"target_fid": rend_fid, "target_guid": "", "property": f"m_Materials.Array.data[{slot_idx}]", "value": "", "ref_fid": "2100000", "ref_guid": guid_of[stem]}
        for rend_fid, stems in (("-226951426003016930", ["Brown", "Button"]), ("-1826501757033644749", ["Knit"])) for slot_idx, stem in enumerate(stems)
    ]
    # the prefab hides the socks and the bag, the scene (later in the pool) shows the socks again
    pool_mods += [{"target_fid": obj_fid, "target_guid": "", "property": "m_IsActive", "value": flag, "ref_fid": "", "ref_guid": ""}
                  for obj_fid, flag in (("3321899847089777275", "0"), ("777", "0"), ("3321899847089777275", "1"))]
    saved_funcs = (yaml_layer.extract_fbx_model_meshes_and_materials, yaml_layer._read_fbx_meta_external_materials, yaml_layer._hashed_renderer_meshes)
    yaml_layer.extract_fbx_model_meshes_and_materials = lambda _path: {name: list(slots) for name, slots in fbx_slots.items()}
    yaml_layer._read_fbx_meta_external_materials = lambda _path: {}
    yaml_layer._hashed_renderer_meshes = lambda _path, _slots: {"-226951426003016930": "Coat Low", "-1826501757033644749": "Socks", "3321899847089777275": "Socks", "777": "Bag"}
    try:
        payload = yaml_layer.collect_model_prefab_instance_payload(
            Path("Outfit.fbx"), pool_mods, Path("Scene.unity"),
            lambda guids, _anchor: {guid: mat_paths[guid] for guid in guids if guid in mat_paths},
            lambda guids, _anchor, resolved: [{"mat_path": str(resolved[guids[0]])}] if guids[0] in resolved else [],
        )
    finally:
        yaml_layer.extract_fbx_model_meshes_and_materials, yaml_layer._read_fbx_meta_external_materials, yaml_layer._hashed_renderer_meshes = saved_funcs
    got = {mesh: [Path(item["mat_path"]).stem for item in mats] for mesh, mats in payload.get("mesh_materials", {}).items()}
    return print_status_result(
        "Name-table-less FBX meshes are found by hashed renderer / GameObject fileIDs (Crash on you: coat materials, scene hides the coat, last m_IsActive wins)",
        got == {"Coat Low": ["Brown", "Button"], "Socks": ["Knit"]} and payload.get("disabled_meshes") == ["Bag"],
        f"got={got} disabled={payload.get('disabled_meshes')}",
    )


def _mesh_copy_checks(print_status_result) -> bool:
    """A second renderer drawing an FBX mesh under its own name gets its own copy (Lottie's black Inner_Top_Half)."""
    import types
    import modular_avatar_helper

    class FakeColl:
        def __init__(self):
            self.objects = types.SimpleNamespace(link=lambda obj: linked.append(obj.name))

    class FakeObj:
        def __init__(self, name, data):
            self.name, self.type, self.data, self.users_collection = name, "MESH", data, [coll]

        def copy(self):
            return FakeObj(self.name + ".001", self.data)

        def __setitem__(self, key, value):  # the custom properties of a Blender object (the copy is flagged for the builder)
            self.props = getattr(self, "props", {})
            self.props[key] = value

    class FakeData:
        def __init__(self, tag):
            self.tag = tag

        def copy(self):
            return FakeData(self.tag + "+copy")

    linked: list = []
    removed: list = []
    coll = FakeColl()
    fake_bpy = types.SimpleNamespace(data=types.SimpleNamespace(objects=types.SimpleNamespace(remove=lambda obj, do_unlink: removed.append(obj.name))))
    meshes = [FakeObj("Lottie_Inner_Top", FakeData("inner")), FakeObj("Lottie_Knit_Base.001", FakeData("knit"))]
    modular_avatar_helper._add_mesh_copies(fake_bpy, meshes, {"Lottie_Inner_Top_Half": "Lottie_Inner_Top"}, ["Lottie_Inner_Top"])
    shown = sorted((obj.name, obj.data.tag) for obj in meshes)
    # the source is only an import for the copy here, so it goes away; `.001` suffixes still match their source name
    only_copy = [FakeObj("Lottie_Knit_Base.001", FakeData("knit"))]
    modular_avatar_helper._add_mesh_copies(fake_bpy, only_copy, {"Knit_Half": "Lottie_Knit_Base"}, [])
    return print_status_result(
        "Renderers reusing another renderer's FBX mesh get their own mesh copy (Lottie's black inner top over the white one)",
        shown == [("Lottie_Inner_Top", "inner"), ("Lottie_Inner_Top_Half", "inner+copy"), ("Lottie_Knit_Base.001", "knit")]
        and [obj.name for obj in only_copy] == ["Knit_Half"] and removed == ["Lottie_Knit_Base.001"] and linked == ["Lottie_Inner_Top.001", "Lottie_Knit_Base.001.001"],
        f"shown={shown} only_copy={[obj.name for obj in only_copy]} removed={removed} linked={linked}",
    )


def _scene_parent_checks(print_status_result) -> bool:
    """Grafted bones hang where the scene placed them, not where their FBX did (Manuka's hair FBX dragged under Head)."""
    import modular_avatar_helper

    arm_bones = {"Hips": 1, "Chest": 1, "Head": 1, "UN_Ribbon": 1, "Pocket Watch": 1, "Hair": 1}
    scene_parents = {"Hair": "Head", "Ribbon_2": "UN_Ribbon", "UN_BagRoot": "Chest", "Loop_A": "Loop_B", "Loop_B": "Loop_A"}
    renames = {"UN_Ribbon": "UN_Ribbon"}

    def _resolve(scene_parent: str, bone_name: str) -> str:
        return modular_avatar_helper._resolve_scene_parent_bone(scene_parent, scene_parents, lambda src: renames.get(src, src), arm_bones, bone_name)

    got = {
        "root bone of a hair FBX": _resolve("Head", "Hair"),
        "helper objects walked": _resolve("Ribbon_2", "UN_Ribbon_L.002"),
        "scene-only bag root": _resolve("UN_BagRoot", "UN_bag"),
        "Unity import suffix": _resolve("Pocket Watch 1", "Pocket Watch_Gear_1"),
        "no scene parent": _resolve("", "Loose"),
        "scene loop": _resolve("Loop_A", "Loose"),
        "never itself": _resolve("Hair", "Hair"),
    }
    want = {"root bone of a hair FBX": "Head", "helper objects walked": "UN_Ribbon", "scene-only bag root": "Chest", "Unity import suffix": "Pocket Watch",
            "no scene parent": "", "scene loop": "", "never itself": ""}
    return print_status_result(
        "Grafted bones follow the scene hierarchy (hair FBX dragged under Head no longer pins the hair to the pelvis)",
        got == want,
        f"got={got}",
    )


_FX_SCENE = """%YAML 1.1
--- !u!1 &100
GameObject:
  m_Name: 'Ava '
  m_IsActive: 0
--- !u!4 &101
Transform:
  m_GameObject: {fileID: 100}
  m_Children:
  - {fileID: 111}
  - {fileID: 121}
--- !u!1 &110
GameObject:
  m_Name: Body
--- !u!4 &111
Transform:
  m_GameObject: {fileID: 110}
  m_Children: []
--- !u!4 &121 stripped
Transform:
  m_PrefabInstance: {fileID: 120}
--- !u!1001 &120
PrefabInstance:
  m_Modification:
    m_Modifications:
    - target: {fileID: 1}
      propertyPath: m_Name
      value: Legs
--- !u!114 &102
MonoBehaviour:
  m_GameObject: {fileID: 100}
  m_Enabled: 1
  customizeAnimationLayers: 1
  baseAnimationLayers:
  - isEnabled: 0
    type: 5
    animatorController: {fileID: 9100000, guid: cccccccccccccccccccccccccccccccc,
      type: 2}
    isDefault: 0
  expressionParameters: {fileID: 11400000, guid: pppppppppppppppppppppppppppppppp,
    type: 2}
"""

_FX_PARAMS = """--- !u!114 &11400000
MonoBehaviour:
  parameters:
  - name: Breast size
    valueType: 1
    defaultValue: 0.25
  - name: Stocking
    valueType: 2
    defaultValue: 1
"""

_FX_CONTROLLER = """--- !u!91 &9100000
AnimatorController:
  m_AnimatorParameters:
  - m_Name: Stocking
    m_Type: 4
    m_DefaultBool: 0
  m_AnimatorLayers:
  - m_Name: Base
    m_StateMachine: {fileID: 1}
    m_DefaultWeight: 0
  - m_Name: Breast size
    m_StateMachine: {fileID: 2}
    m_DefaultWeight: 1
  - m_Name: Stocking
    m_StateMachine: {fileID: 3}
    m_DefaultWeight: 1
--- !u!1107 &1
AnimatorStateMachine:
  m_ChildStates: []
  m_DefaultState: {fileID: 0}
--- !u!1107 &2
AnimatorStateMachine:
  m_ChildStates:
  - m_State: {fileID: 20}
  m_DefaultState: {fileID: 20}
--- !u!1102 &20
AnimatorState:
  m_Name: Breast size
  m_Motion: {fileID: 7400000, guid: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa, type: 2}
  m_WriteDefaultValues: 0
  m_TimeParameterActive: 1
  m_TimeParameter: Breast size
--- !u!1107 &3
AnimatorStateMachine:
  m_ChildStates:
  - m_State: {fileID: 30}
  - m_State: {fileID: 31}
  m_AnyStateTransitions:
  - {fileID: 32}
  m_DefaultState: {fileID: 30}
--- !u!1102 &30
AnimatorState:
  m_Name: Stocking_OFF
  m_Motion: {fileID: 7400000, guid: bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb, type: 2}
  m_WriteDefaultValues: 1
--- !u!1102 &31
AnimatorState:
  m_Name: Stocking_ON
  m_Motion: {fileID: 7400000, guid: dddddddddddddddddddddddddddddddd, type: 2}
  m_WriteDefaultValues: 1
--- !u!1101 &32
AnimatorStateTransition:
  m_Conditions:
  - m_ConditionMode: 1
    m_ConditionEvent: Stocking
    m_EventTreshold: 0
  m_DstState: {fileID: 31}
  m_Mute: 0
"""


def _layer_clip(curves: str, stop_time: float) -> str:
    return f"""--- !u!74 &7400000
AnimationClip:
  m_FloatCurves:
{curves}  m_AnimationClipSettings:
    m_StopTime: {stop_time}
"""


def _layer_curve(path: str, shape: str, keys: list) -> str:
    key_text = "".join(
        f"      - serializedVersion: 3\n        time: {at_time}\n        value: {value}\n        inSlope: {slope}\n        outSlope: {slope}\n"
        for at_time, value, slope in keys
    )
    return f"""  - curve:
      serializedVersion: 2
      m_Curve:
{key_text}    attribute: blendShape.{shape}
    path: {path}
    classID: 137
"""


def _animator_default_checks(print_status_result) -> bool:
    """The FX starting state overrides scene blendshapes (Manuka's `Breast size` radial defaults to 0 in VRChat)."""
    import fx_default_layer

    clips = {
        "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa": _layer_clip(
            _layer_curve("Body", "Breast_big", [(0, 0, 100), (1, 100, 100)]) + _layer_curve("Old_hair", "Back", [(0, 0, 0)]), 1.0
        ),
        "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb": _layer_clip(_layer_curve("Legs", "Stocking", [(0, 0, 0)]), 0.0),
        "dddddddddddddddddddddddddddddddd": _layer_clip(_layer_curve("Legs", "Stocking", [(0, 100, 0)]), 0.0),
    }
    with tempfile.TemporaryDirectory() as tmp_text:
        tmp_dir = Path(tmp_text)
        files = {"cccccccccccccccccccccccccccccccc": ("fx.controller", _FX_CONTROLLER), "pppppppppppppppppppppppppppppppp": ("params.asset", _FX_PARAMS)}
        files.update({guid: (f"{guid[:4]}.anim", text) for guid, text in clips.items()})
        guid_paths = {}
        for guid, (file_name, text) in files.items():
            (tmp_dir / file_name).write_text(text, encoding="utf-8")
            guid_paths[guid] = tmp_dir / file_name
        (tmp_dir / "Scene.unity").write_text(_FX_SCENE, encoding="utf-8")
        weights = {"Body": {"Breast_big": 1.0, "Smile": 0.4}, "Legs": {"Stocking": 0.0}, "Old_hair": {"Back": 1.0}}
        notes = fx_default_layer.bake_animator_default_blendshapes(tmp_dir / "Scene.unity", "Ava", weights, lambda guid, _anchor: guid_paths.get(guid))
        hermite_mid = fx_default_layer._eval_curve([{"time": 0, "value": 0, "inSlope": 0, "outSlope": 0}, {"time": 1, "value": 100, "inSlope": 0, "outSlope": 0}], 0.5)
    return print_status_result(
        "FX starting state overrides scene blendshapes (radial at its default, Any State toggle on, untouched keys kept, curve path must exist)",
        abs(weights["Body"]["Breast_big"] - 0.25) < 1e-6 and weights["Legs"]["Stocking"] == 1.0 and weights["Body"]["Smile"] == 0.4
        and weights["Old_hair"]["Back"] == 1.0
        and len(notes) == 2 and abs(hermite_mid - 50.0) < 1e-6,
        f"weights={weights} notes={notes} hermite={hermite_mid}",
    )


_CORNER_NORMAL_PROBE = """
import math, sys
import bmesh, bpy
sys.path.insert(0, sys.argv[sys.argv.index("--") + 1])
import blender_hair_helper as helper

def run(restore):
    size = 5
    verts = [(col, row, 0.35 * math.sin(col * 2.1 + row * 1.3)) for row in range(size) for col in range(size)]
    faces = [(row * size + col, row * size + col + 1, (row + 1) * size + col + 1, (row + 1) * size + col)
             for row in range(size - 1) for col in range(size - 1)]
    mesh = bpy.data.meshes.new("probe")
    mesh.from_pydata(verts, [], faces)
    for poly in mesh.polygons:
        poly.use_smooth = True
    wanted = {}
    for idx, (col, row, _high) in enumerate(verts):
        vec = (0.12 * (col - 2), 0.12 * (row - 2), 1.0)
        length = math.sqrt(sum(axis * axis for axis in vec))
        wanted[idx] = tuple(axis / length for axis in vec)
    mesh.use_auto_smooth = True
    mesh.normals_split_custom_set([wanted[loop.vertex_index] for loop in mesh.loops])
    bmesh_data = bmesh.new()
    bmesh_data.from_mesh(mesh)
    layer = bmesh_data.verts.layers.int.new("orig_vert_idx")
    for counter, vert in enumerate(bmesh_data.verts):
        vert[layer] = counter
    corners = helper.remember_corner_normals(mesh, bmesh_data)
    bmesh_data.faces.ensure_lookup_table()
    bmesh.ops.delete(bmesh_data, geom=[bmesh_data.faces[5], bmesh_data.faces[10]], context="FACES")
    bmesh.ops.triangulate(bmesh_data, faces=bmesh_data.faces)
    kept = [vert[layer] for vert in bmesh_data.verts]
    bmesh_data.to_mesh(mesh)
    bmesh_data.free()
    mesh.update()
    if restore:
        helper.restore_corner_normals(mesh, corners, kept)
    mesh.calc_normals_split()
    worst = 0.0
    for loop in mesh.loops:
        target = wanted[kept[loop.vertex_index]]
        dot = sum(loop.normal[axis] * target[axis] for axis in range(3))
        worst = max(worst, math.degrees(math.acos(max(-1.0, min(1.0, dot)))))
    return worst

print("CORNER_NORMALS fixed=%.3f broken=%.3f" % (run(True), run(False)))
"""


def _find_blender_exe() -> str:
    """Blender for the optional in-Blender checks: BLENDER_EXE, the project config, then PATH."""
    candidates = [os.environ.get("BLENDER_EXE", "")]
    try:
        import vrc2gtav_paths

        candidates.append(vrc2gtav_paths.get_blender_exe())
    except (FileNotFoundError, KeyError, ValueError):
        pass
    candidates.append(shutil.which("blender") or "")
    return next((path for path in candidates if path and Path(path).is_file()), "")


_HANGING_PROBE = r"""
import math, sys
sys.path.insert(0, sys.argv[sys.argv.index("--") + 1])
import bpy, mathutils
import u2r_hanging_pieces

data = bpy.data.armatures.new("rig")
rig = bpy.data.objects.new("rig", data)
bpy.context.scene.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
for name, parent, head, tail in (
    ("Upper_arm.L", None, (0.2, 0, 1.4), (0.45, 0, 1.4)), ("Lower_arm.L", "Upper_arm.L", (0.45, 0, 1.4), (0.7, 0, 1.4)),
    ("Hand.L", "Lower_arm.L", (0.7, 0, 1.4), (0.8, 0, 1.4)), ("strap", "Lower_arm.L", (0.5, 0, 1.36), (0.5, 0, 1.26)),
    ("strap.1", "strap", (0.5, 0, 1.26), (0.5, 0, 1.12)), ("rod", "Lower_arm.L", (0.6, 0, 1.38), (0.6, 0.2, 1.38)),
):
    bone = data.edit_bones.new(name)
    bone.head, bone.tail, bone.parent = head, tail, data.edit_bones.get(parent) if parent else None
bpy.ops.object.mode_set(mode="POSE")
down = mathutils.Vector((0, 0, -1))

def lower(degrees):
    arm = rig.pose.bones["Upper_arm.L"]
    own = arm.matrix.to_3x3().normalized()
    turn = mathutils.Matrix.Rotation(math.radians(degrees), 3, (0, 1, 0))
    arm.rotation_mode = "QUATERNION"
    arm.rotation_quaternion = arm.rotation_quaternion @ (own.inverted() @ turn @ own).to_quaternion()
    bpy.context.view_layer.update()

def way(first, last):
    return rig.pose.bones[last].head - rig.pose.bones[first].head

lower(57)
rod_before = way("rod", "rod").copy(), rig.pose.bones["rod"].tail.copy()
humanoid = lambda armature, names: next((armature.pose.bones[n] for n in names if n in armature.pose.bones), None)
turned = u2r_hanging_pieces.hang_loose_pieces(
    bpy, mathutils, rig, {"strap": "SKEL_L_Forearm", "rod": "SKEL_L_Forearm"}, rig.pose.bones.get, humanoid)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="POSE")
in_bind = math.degrees(way("strap", "strap.1").angle(way("Lower_arm.L", "Hand.L")))
lower(33)
at_idle = math.degrees(way("strap", "strap.1").angle(down))
print(f"HANGING turned={','.join(turned)} bind={in_bind:.2f} idle={at_idle:.2f}")
"""


# A toy fragment skeleton behind a stand-in PyMateria: the neck moves up, the head must stay where it was
_NECK_YFT_PROBE = r"""
import sys, types, tempfile
from pathlib import Path
from mathutils import Vector
sys.path.insert(0, sys.argv[sys.argv.index("--") + 1])


class Vec4:
    def __init__(self, x, y, z, w):
        self.x, self.y, self.z, self.w = x, y, z, w


class Bone:
    def __init__(self, name="", z=0.0, children=()):
        self.name, self.id, self.children = name, 0, list(children)
        self.default_translation = Vec4(0.0, 0.0, z, 0.0)
        self.default_rotation = Vec4(0.0, 0.0, 0.0, 1.0)
        self.default_scale = Vec4(1.0, 1.0, 1.0, 1.0)


def fragment():
    head = Bone("SKEL_Head", 0.11, [Bone("FACIAL_jaw", 0.02)])
    root = Bone("root", 0.0, [Bone("SKEL_Spine3", 1.0, [Bone("SKEL_Neck_1", 0.25, [head])])])
    skeleton = types.SimpleNamespace(root_bone=root, get_bones=lambda: [])
    return types.SimpleNamespace(drawable=types.SimpleNamespace(skeleton=skeleton), shared_matrix_set=None)


saved = {}


class Fragment:
    @staticmethod
    def import_rsc(path):
        return types.SimpleNamespace(result=saved.get(path) or fragment())

    @staticmethod
    def export_rsc(asset, path):
        saved[path] = asset
        Path(path).write_bytes(b"yft")


gen8 = types.SimpleNamespace(Fragment=Fragment)
gta5 = types.SimpleNamespace(Bone=Bone, gen8=gen8)
sys.modules["pymateria"] = types.SimpleNamespace(Vector4f=Vec4, Quaternion=Vec4, gta5=gta5)
sys.modules["pymateria.gta5"] = gta5
sys.modules["pymateria.gta5.gen8"] = gen8

import hand_skeleton_helper as helper

helper.grow_shared_matrix_set = lambda *args: None
helper.ensure_yft_shared_matrix_set_capacity = lambda *args: None
with tempfile.TemporaryDirectory() as folder:
    source, output = Path(folder) / "in.yft", Path(folder) / "out.yft"
    source.write_bytes(b"yft")
    helper.patch_yft_skeleton(source, output, {"SKEL_Neck_1": Vector((0.0, 0.0, 1.31))})
    neck = saved[str(output.resolve())].drawable.skeleton.root_bone.children[0].children[0]
    head = neck.children[0]
    print(f"NECKYFT neck={neck.default_translation.z:.3f} head={head.default_translation.z:.3f} "
          f"jaw={head.children[0].default_translation.z:.3f}")
"""


def _neck_yft_checks(print_status_result) -> bool:
    """A bone that stays put under a moved parent gets a new relative translation in the .yft."""
    blender_exe = _find_blender_exe()
    passed, detail = True, "blender=skipped (not found)"
    if blender_exe:
        with tempfile.TemporaryDirectory(prefix="u2r_neck_") as probe_dir:
            script = Path(probe_dir) / "neck_probe.py"
            script.write_text(_NECK_YFT_PROBE, encoding="utf-8")
            result = subprocess.run(
                [blender_exe, "-b", "--factory-startup", "--python", str(script), "--", str(Path(__file__).resolve().parent)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, check=False,
            )
        found = re.search(r"NECKYFT neck=([0-9.]+) head=([0-9.]+) jaw=([0-9.]+)", result.stdout)
        passed = bool(found) and found.groups() == ("0.310", "0.050", "0.020")
        detail = found.group(0) if found else (result.stdout + result.stderr)[-600:]
    return print_status_result("Moving the neck pivot keeps the head where it was in the .yft skeleton", passed, detail)


_CHOKER_PROBE = r"""
import sys, math, bpy
sys.path.insert(0, sys.argv[sys.argv.index("--") + 1])
import fitted_garment_helper as fg


def tube(radius, rows, turns=32):
    verts = [(radius * math.cos(math.tau * i / turns), radius * math.sin(math.tau * i / turns), z) for z in rows for i in range(turns)]
    faces = [(r * turns + i, r * turns + (i + 1) % turns, (r + 1) * turns + (i + 1) % turns, (r + 1) * turns + i)
             for r in range(len(rows) - 1) for i in range(turns)]
    return verts, faces


neck_v, neck_f = tube(0.05, [1.40, 1.45, 1.50])
ring_v, ring_f = tube(0.055, [1.44, 1.46])  # a choker modelled inside the Body mesh itself
mesh = bpy.data.meshes.new("Body")
mesh.from_pydata(neck_v + ring_v, [], neck_f + [tuple(i + len(neck_v) for i in f) for f in ring_f])
body = bpy.data.objects.new("Body", mesh)
bpy.context.collection.objects.link(body)
body.vertex_groups.new(name="SKEL_Neck_1").add(list(range(len(neck_v))), 1.0, "REPLACE")
body.vertex_groups.new(name="PB_Choker_0").add(list(range(len(neck_v), len(mesh.vertices))), 1.0, "REPLACE")
share, wrap = fg.neck_hug([body], lambda obj: True, ["PB_Choker_0"])
print(f"CHOKER share={share:.2f} wrap={wrap:.0f}")
"""


def _neck_choker_checks(print_status_result) -> bool:
    """A choker merged into the body mesh is measured like a separate one."""
    blender_exe = _find_blender_exe()
    passed, detail = True, "blender=skipped (not found)"
    if blender_exe:
        with tempfile.TemporaryDirectory(prefix="u2r_choker_") as probe_dir:
            script = Path(probe_dir) / "choker_probe.py"
            script.write_text(_CHOKER_PROBE, encoding="utf-8")
            result = subprocess.run(
                [blender_exe, "-b", "--factory-startup", "--python", str(script), "--", str(Path(__file__).resolve().parent)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, check=False,
            )
        found = re.search(r"CHOKER share=([0-9.]+) wrap=([0-9]+)", result.stdout)
        passed = bool(found) and float(found.group(1)) >= 0.9 and float(found.group(2)) >= 300
        detail = found.group(0) if found else (result.stdout + result.stderr)[-600:]
    return print_status_result("A choker that is part of the body mesh is recognised as hugging the neck", passed, detail)


_FITTED_SUNK_PROBE = r"""
import sys, math, bpy
sys.path.insert(0, sys.argv[sys.argv.index("--") + 1])
import fitted_garment_helper as helper
import outline_hull_layer
from mathutils import Vector

TURNS, ROWS = 24, [0.1 * row for row in range(11)]


def tube(radius, rows=ROWS):
    verts = [(radius * math.cos(math.tau * turn / TURNS), radius * math.sin(math.tau * turn / TURNS), height) for height in rows for turn in range(TURNS)]
    faces = [(row * TURNS + turn, row * TURNS + (turn + 1) % TURNS, (row + 1) * TURNS + (turn + 1) % TURNS, (row + 1) * TURNS + turn)
             for row in range(len(rows) - 1) for turn in range(TURNS)]
    return verts, faces


def make(name, verts, faces, mat_name=None, mat_path=None):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    item = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(item)
    if mat_name is not None:
        material = bpy.data.materials.new(mat_name)
        material["vrc2gtav_mat_name"] = mat_name
        material["vrc2gtav_mat_path"] = mat_path or ""
        mesh.materials.append(material)
    return item


def clear_scene():
    for stale in list(bpy.data.objects):
        bpy.data.objects.remove(stale)


def sink(verts, rows, turns, radius_from, radius_to):
    for row in rows:
        for turn in turns:
            index = row * TURNS + turn
            verts[index] = tuple(coord * radius_to / radius_from if axis < 2 else coord for axis, coord in enumerate(verts[index]))


def radius_of(item, index):
    return math.hypot(item.data.vertices[index].co.x, item.data.vertices[index].co.y)


def run(label, with_hull=False, tights_buried=False, turn_object=False, shallow=False, two_sheets=False):
    clear_scene()
    skin_verts, skin_faces = tube(0.05)
    if with_hull:  # an inverted outline hull welded into the skin mesh, 0.8 mm over the skin, in its own material
        hull_verts, hull_faces = tube(0.0508)
        offset = len(skin_verts)
        skin_verts, skin_faces = skin_verts + hull_verts, skin_faces + [tuple(reversed([vert + offset for vert in face])) for face in hull_faces]
    body = make("Body", skin_verts, skin_faces)
    if with_hull:
        body.data.materials.append(bpy.data.materials.new("skin"))
        body.data.materials.append(bpy.data.materials.new("vtoon_outline_hull_0"))
        for poly in body.data.polygons:
            poly.material_index = 1 if min(poly.vertices) >= offset else 0
        print("SKINPOLYS kept=%d all=%d" % (len(helper._skin_triangles_without_hull([body])[0][1]), len(body.data.polygons)))
    tights_verts, tights_faces = tube(0.053)
    if tights_buried:  # half of the vertices 5 mm under the skin: too much of the cloth is under it
        sink(tights_verts, range(len(ROWS)), range(0, TURNS, 2), 0.053, 0.045)
    elif two_sheets:  # a third of the OUTER sheet sunk (88 of 264), and an inner sheet facing the skin that doubles the vertices of the piece
        sink(tights_verts, (2, 3, 4, 5), range(22), 0.053, 0.048)
        inner_verts, inner_faces = tube(0.0515)
        tights_faces = tights_faces + [tuple(reversed([vert + len(tights_verts) for vert in face])) for face in inner_faces]
        tights_verts = tights_verts + inner_verts
    elif shallow:  # 0,2 mm under the skin: not worth moving a garment for
        sink(tights_verts, (4, 5, 6), (0, 1, 2, 3), 0.053, 0.0498)
    else:
        sink(tights_verts, (4, 5, 6), (0, 1, 2, 3), 0.053, 0.048)  # a patch 2 mm under the skin
    if turn_object:  # the object is turned a quarter: its local normals are not the world ones the skin has
        tights_verts = [(vert[1], -vert[0], vert[2]) for vert in tights_verts]
    tights = make("Tights", tights_verts, tights_faces, "Tights", "assets/outfit/tights.mat")
    if turn_object:
        tights.rotation_euler = (0.0, 0.0, math.pi / 2)
        bpy.context.view_layer.update()
    if shallow:
        print("SHALLOW states=%d" % len(helper.bring_sunk_garments_out([body], [tights])))
    hair_verts, hair_faces = tube(0.052)  # as large as tights and just as close to the skin, but rooted in it
    sink(hair_verts, (3, 4, 5), range(0, TURNS, 4), 0.052, 0.045)
    hair = make("proc_Mesh", hair_verts, hair_faces, "Blue", "assets/hair/blue.mat")  # the name says nothing: the Unity path of the material does
    empty = make("Empty", [], [])
    objs = [body, tights, hair, empty]
    tight = helper.find_skin_tight_garments(bpy, objs, lambda obj: obj.name == "Body")
    before = {item.name: [item.data.vertices[vert].co.copy() for vert in range(len(item.data.vertices))] for item in (tights, hair)}
    world_radius = lambda item, index: math.hypot(*(item.matrix_world @ item.data.vertices[index].co)[:2])
    helper.separate_fitted_layers(bpy, objs, lambda obj: obj.name == "Body", lambda obj: {"Body": 2000, "Tights": 2450, "proc_Mesh": 2460, "Empty": 2470}[obj.name],
                                  tight_names=tight | {"Empty"}, is_hair=helper.garment_is_hair)
    moved = {name: sum(1 for vert, start in enumerate(before[name]) if (bpy.data.objects[name].data.vertices[vert].co - start).length > 1e-9) for name in before}
    peak = max((tights.data.vertices[vert].co - start).length for vert, start in enumerate(before["Tights"]))
    print("CASE %s selected=%s tights_moved=%d hair_moved=%d tights_min_radius_mm=%.2f patch_radius_mm=%.2f peak_move_mm=%.2f" % (
        label, ",".join(sorted(tight)), moved["Tights"], moved["proc_Mesh"], min(world_radius(tights, vert) for vert in range(len(tights.data.vertices))) * 1000,
        world_radius(tights, 5 * TURNS + 1) * 1000, peak * 1000))


run("plain")
run("hull", with_hull=True)
run("buried", tights_buried=True)
helper.SKIN_SUNK_SPILL_M = -0.0019  # the budget of a vertex (its depth, the clearance and the spill) now leaves 0.1 mm over the skin: nobody may go further
run("limited")
helper.SKIN_SUNK_SPILL_M = 0.002
run("turned", turn_object=True)
run("shallow", shallow=True)
run("sheets", two_sheets=True)

# the predicate of the builder, as it runs there: the name and path of the Unity material, a mixed piece, and a plain garment
clear_scene()
hair_obj = make("proc_Mesh", *tube(0.052), "Blue", "assets/hair/blue.mat")
body_obj = make("proc_Tights", *tube(0.052), "Tights", "assets/outfit/tights.mat")
mixed = make("proc_Mixed", *tube(0.052), "Tights", "assets/outfit/tights.mat")
mixed.data.materials.append(bpy.data.materials.new("Blue.001"))
mixed.data.materials[1]["vrc2gtav_mat_name"] = "Blue"
mixed.data.materials[1]["vrc2gtav_mat_path"] = "assets/hair/blue.mat"
hair_shared = make("proc_Hairline", *tube(0.052), "Main", "assets/outfit/main.mat")
hair_shared.data.materials[0]["vrc2gtav_src_obj_name"] = "Body"  # the material was first used by the body: it carries that name
tights_shared = make("proc_Tights", *tube(0.052), "Tights", "assets/outfit/tights.mat")
tights_shared.data.materials[0]["vrc2gtav_src_obj_name"] = "Hair"  # ...or first by a hair piece
print("HAIRPRED hair=%d body=%d mixed=%d shared_hair=%d shared_body=%d" % (helper.garment_is_hair(hair_obj), helper.garment_is_hair(body_obj), helper.garment_is_hair(mixed),
                                                                           helper.garment_is_hair(hair_shared), helper.garment_is_hair(tights_shared)))

# the outline hull of the garment itself, made by the real add_outline_hull_faces: a hull cannot be followed with certainty, so the garment keeps the old behaviour
clear_scene()
hull_skin = make("Body", *tube(0.05))
hull_verts, hull_faces = tube(0.053)
sink(hull_verts, (4, 5, 6), (0, 1, 2, 3), 0.053, 0.048)
hull_tights = make("Tights", hull_verts, hull_faces, "TightsMat", "assets/outfit/tights.mat")
added = outline_hull_layer.add_outline_hull_faces(bpy, [hull_tights], {"TightsMat": {"hull_mat": "vtoon_outline_hull_0", "width_metres": 0.0008}},
                                                  lambda mat: str(mat.get("vrc2gtav_mat_name", "") or ""))
before_hull = [vert.co.copy() for vert in hull_tights.data.vertices]
hull_states = helper.bring_sunk_garments_out([hull_skin], [hull_tights])
untouched = sum(1 for vert, start in zip(hull_tights.data.vertices, before_hull) if (vert.co - start).length > 1e-9)
print("HULLCLOTH added=%d states=%d moved=%d" % (added, len(hull_states), untouched))

# a collar of two sheets joined at the edge: the sheet that faces the skin is buried by design and does not follow its neighbours out
clear_scene()
collar_skin = make("Body", *tube(0.05))
outer_verts, outer_faces = tube(0.053)
sink(outer_verts, (8, 9), (0, 1, 2), 0.053, 0.048)
inner_verts, inner_faces = tube(0.0515)
count = len(outer_verts)
joined_verts = outer_verts + inner_verts[: (len(ROWS) - 1) * TURNS]  # the top row of the inner sheet is the top row of the outer one
joined_faces = outer_faces + [tuple(reversed([vert + count if vert < (len(ROWS) - 1) * TURNS else vert for vert in face])) for face in inner_faces]
collar = make("Collar", joined_verts, joined_faces)
inner_before = {index: collar.data.vertices[index].co.copy() for index in range(count, len(joined_verts))}
states = helper.bring_sunk_garments_out([collar_skin], [collar])
report = helper.finish_sunk_garments(states)
inner_moved = sum(1 for index, start in inner_before.items() if (collar.data.vertices[index].co - start).length > 1e-9)
print("COLLAR inner_moved=%d sunk=%d" % (inner_moved, report["Collar"]["sunk"] if "Collar" in report else -1))

# the seam: vertices on one spot leave together, by the shorter move, and a twin that is not moving holds the others
coords = [Vector((0, 0, 0)), Vector((0, 0, 0)), Vector((1, 0, 0)), Vector((1, 0, 0))]
moves = {0: Vector((0, 0, 0.004)), 1: Vector((0, 0, 0.002)), 2: Vector((0, 0, 0.003))}
helper._share_seam_moves(helper._seam_groups(coords), moves)
print("SEAM twins=%.3f,%.3f held=%d" % (moves[0].z, moves[1].z, len(moves) == 2))
# a move that would turn a face inside out is cut back
square = [Vector((0, 0, 0)), Vector((1, 0, 0)), Vector((1, 1, 0)), Vector((0, 1, 0))]
flip = {2: Vector((-2, -2, 0))}
helper._limit_flipped_faces(square, [[0, 1, 2, 3]], {0: [0], 1: [0], 2: [0], 3: [0]}, flip)
print("FLIP kept=%.3f" % flip[2].length)


def seam_tube(flip_twin_faces):
    # a tube of cloth whose seam is a second copy of the first column; the faces that end on the copy may be wound the other way
    clear_scene()
    skin = make("Body", *tube(0.05))
    verts, faces = tube(0.053)
    seam_count = len(ROWS) * TURNS
    verts = verts + [verts[row * TURNS] for row in range(len(ROWS))]
    twin = {row * TURNS: seam_count + row for row in range(len(ROWS))}
    faces = [tuple(twin.get(vert, vert) if (index % TURNS == TURNS - 1 and corner in (1, 2)) else vert for corner, vert in enumerate(face))
             for index, face in enumerate(faces)]
    sink(verts, (4, 5, 6), (0, 1, 2), 0.053, 0.048)
    for row in (4, 5, 6):
        verts[seam_count + row] = verts[row * TURNS]
    cloth = make("Tights", verts, faces)
    if flip_twin_faces:
        for poly in cloth.data.polygons:
            if any(vert >= seam_count for vert in poly.vertices):
                poly.flip()
        cloth.data.update()
    return skin, cloth, seam_count


skin, cloth, seam_count = seam_tube(True)
helper.finish_sunk_garments(helper.bring_sunk_garments_out([skin], [cloth]))
gap = max((cloth.data.vertices[row * TURNS].co - cloth.data.vertices[seam_count + row].co).length for row in (4, 5, 6))
print("SEAMRUN gap_mm=%.3f" % (gap * 1000))

# faces the pass itself turned over, or collapsed, are taken back (the seam twin with them), and only the part the pass moved: a displacement that came from
# somewhere else (here 0,7 mm along z, as the layer separation would add) stays
for label, mode in (("turned", "over"), ("collapsed", "onto"), ("far", "beyond")):
    skin, cloth, seam_count = seam_tube(False)
    states = helper.bring_sunk_garments_out([skin], [cloth])
    spot = 5 * TURNS
    start = states["Tights"]["origin"][spot].copy()
    # as if the pass had carried one side of a seam over its neighbour (30 mm), or exactly onto it
    carried = {"over": Vector((0.0, 0.03, 0.0)), "beyond": Vector((0.0, 0.12, 0.0))}.get(mode, cloth.data.vertices[spot + 1].co - cloth.data.vertices[spot].co)
    known = Vector((0.0, 0.0, 0.0007))  # NOT in the pass's total
    helper._move_vertices(cloth, {spot: carried + known, seam_count + 5: known})  # both sides of the seam get the 0,7 mm
    states["Tights"]["total"][spot] = states["Tights"]["total"].get(spot, Vector((0.0, 0.0, 0.0))) + carried
    report = helper.finish_sunk_garments(states)
    gap = max((cloth.data.vertices[row * TURNS].co - cloth.data.vertices[seam_count + row].co).length for row in (4, 5, 6))
    still_in = sum(1 for vert in cloth.data.vertices if helper._depth_under_skin(states["Tights"]["skin_tree"], vert.co, 0.012)[1] is not None)
    print("GIVEBACK %s gap_mm=%.3f from_start_mm=%.3f mine=%d under=%d known_kept_mm=%.3f below=%d" % (
        label, gap * 1000, (cloth.data.vertices[spot].co - start).length * 1000, report["Tights"]["turned"], still_in,
        (cloth.data.vertices[spot].co - start).z * 1000, report["Tights"]["below_layer"]))

# what the layer separation does stays: a suit over sunk tights ends over them, not under
clear_scene()
layer_skin = make("Body", *tube(0.05))
under_verts, under_faces = tube(0.053)
sink(under_verts, (4, 5, 6), (0, 1, 2, 3), 0.053, 0.048)
under_cloth = make("Tights", under_verts, under_faces, "Tights", "assets/outfit/tights.mat")
over_verts, over_faces = tube(0.0535)  # half a millimetre over the tights: the layer separation lifts it to 1,2 mm
sink(over_verts, (2,), (0,), 0.0535, 0.0492)  # and two vertices of it sank under the skin, so the pass works on it too
sink(over_verts, (7,), (12,), 0.0535, 0.0492)
over_cloth = make("Suit", over_verts, over_faces, "Suit", "assets/outfit/suit.mat")
queue = {"Body": 2000, "Tights": 3000, "Suit": 4000}
helper.separate_fitted_layers(bpy, [layer_skin, under_cloth, over_cloth], lambda obj: obj.name == "Body", lambda obj: queue[obj.name],
                              tight_names={"Tights", "Suit"}, is_hair=helper.garment_is_hair)
margin = min(radius_of(over_cloth, vert) - radius_of(under_cloth, vert) for vert in range(len(ROWS) * TURNS))
print("LAYERS margin_mm=%.3f" % (margin * 1000))

# a vertex that only one side of a seam wants to move: the seam holds it from the start, so no move is cut (the share before the cuts)
skin, cloth, seam_count = seam_tube(False)
real_depth = helper._outer_depth_under_skin
real_limit = helper._limit_flipped_faces
cut_total = [0]
helper._limit_flipped_faces = lambda *arguments: (lambda cut: (cut_total.__setitem__(0, cut_total[0] + cut), cut)[1])(real_limit(*arguments))
helper._outer_depth_under_skin = lambda tree, garment, index, point: (0.012, Vector((0.0, 1.0, 0.0))) if index == 5 * TURNS and abs(point.y) < 1e-9 else (0.0, None)
helper.finish_sunk_garments(helper.bring_sunk_garments_out([skin], [cloth]))
helper._outer_depth_under_skin = real_depth
helper._limit_flipped_faces = real_limit
gap = max((cloth.data.vertices[row * TURNS].co - cloth.data.vertices[seam_count + row].co).length for row in (4, 5, 6))
print("ONESIDE cuts=%d gap_mm=%.3f" % (cut_total[0], gap * 1000))

# both sides of a seam want the same sideways move, and the faces of only one of them would turn over: that side is cut, and the seam is shared again after the cuts
skin, cloth, seam_count = seam_tube(False)
twin_spot = seam_count + 5
helper._outer_depth_under_skin = lambda tree, garment, index, point: (0.012, Vector((0.0, 1.0, 0.0))) if index in (5 * TURNS, twin_spot) and abs(point.y) < 1e-9 else (0.0, None)
report = helper.finish_sunk_garments(helper.bring_sunk_garments_out([skin], [cloth]))
helper._outer_depth_under_skin = real_depth
gap = (cloth.data.vertices[5 * TURNS].co - cloth.data.vertices[twin_spot].co).length
print("TWOSIDE cuts=%d gap_mm=%.3f moved=%d" % (report["Tights"]["flips_cut"], gap * 1000, report["Tights"]["moved"] > 0))

# a plan that needs more than one round of giving back (two neighbours carried toward each other), and the rest of the garment keeps its correction
clear_scene()
plan_skin = make("Body", *tube(0.05))
plan_verts, plan_faces = tube(0.053)
sink(plan_verts, (8, 9), (6, 7, 8, 9), 0.053, 0.048)  # an independent patch, really sunk
plan_cloth = make("Tights", plan_verts, plan_faces)
real_depth = helper._outer_depth_under_skin
tangent_one = Vector((math.sin(math.tau / TURNS), -math.cos(math.tau / TURNS), 0.0))
helper._outer_depth_under_skin = lambda tree, garment, index, point: ((0.012, Vector((0.0, 1.0, 0.0))) if index == 5 * TURNS else (0.012, tangent_one) if index == 5 * TURNS + 1
                                                                       else real_depth(tree, garment, index, point))
plan_states = helper.bring_sunk_garments_out([plan_skin], [plan_cloth])
plan_moved = (plan_cloth.data.vertices[5 * TURNS].co - Vector((0.053, 0.0, 0.5))).length * 1000 if plan_states else -1.0
print("PLANBACK planned=%d neighbour_mm=%.2f patch_mm=%.2f" % (len(plan_states), plan_moved, radius_of(plan_cloth, 8 * TURNS + 7) * 1000))
rounds_kept = helper.SKIN_SUNK_GIVE_BACK_ROUNDS
helper.SKIN_SUNK_GIVE_BACK_ROUNDS = 0  # no room to give back: the garment must stay EXACTLY as it was
clear_scene()
plan_skin = make("Body", *tube(0.05))
plan_verts, plan_faces = tube(0.053)
sink(plan_verts, (8, 9), (6, 7, 8, 9), 0.053, 0.048)
plan_cloth = make("Tights", plan_verts, plan_faces)
plan_before = [vert.co.copy() for vert in plan_cloth.data.vertices]
plan_states = helper.bring_sunk_garments_out([plan_skin], [plan_cloth])
helper.SKIN_SUNK_GIVE_BACK_ROUNDS = rounds_kept
print("PLANSKIP planned=%d changed=%d" % (len(plan_states), sum(1 for vert, start in zip(plan_cloth.data.vertices, plan_before) if (vert.co - start).length > 1e-9)))
helper._outer_depth_under_skin = real_depth

# the 25% guard counts EVERY buried outer vertex, not only the deep ones: 88 of 264, one of them 1,5 mm deep
clear_scene()
share_skin = make("Body", *tube(0.05))
share_verts, share_faces = tube(0.053)
sink(share_verts, (2, 3, 4, 5), range(22), 0.053, 0.0498)  # 88 vertices 0,2 mm under the skin
sink(share_verts, (3,), (4,), 0.053, 0.0485)  # one of them 1,5 mm
share_cloth = make("Tights", share_verts, share_faces)
print("SHARE88 states=%d" % len(helper.bring_sunk_garments_out([share_skin], [share_cloth])))

# a chain of inversions that needs several rounds of giving back (the guard is off, so the moves are raw), and an independent correction elsewhere in the garment
clear_scene()
chain_skin = make("Body", *tube(0.05))
chain_verts, chain_faces = tube(0.053)
sink(chain_verts, (8, 9), (6, 7, 8, 9), 0.053, 0.048)
chain_cloth = make("Tights", chain_verts, chain_faces)
real_depth = helper._outer_depth_under_skin
real_limit = helper._limit_flipped_faces
chain_ids = tuple(5 * TURNS + step for step in range(2, 6))
def tangent_of(index):
    angle = math.tau * (index % TURNS) / TURNS
    return Vector((-math.sin(angle), math.cos(angle), 0.0))
helper._outer_depth_under_skin = lambda tree, garment, index, point: (0.03, tangent_of(index)) if index in chain_ids else real_depth(tree, garment, index, point)
helper._limit_flipped_faces = lambda *arguments: 0
chain_states = helper.bring_sunk_garments_out([chain_skin], [chain_cloth])
helper._outer_depth_under_skin = real_depth
helper._limit_flipped_faces = real_limit
print("PLANCHAIN planned=%d patch_mm=%.2f" % (len(chain_states), radius_of(chain_cloth, 8 * TURNS + 7) * 1000))

# the residual is counted by the INITIAL outer set: four vertices put 2 mm under the skin afterwards, one of them with a normal that no longer agrees
skin, cloth, seam_count = seam_tube(False)
residual_states = helper.bring_sunk_garments_out([skin], [cloth])
inward = {}
for vert in (1 * TURNS + 3, 2 * TURNS + 9, 9 * TURNS + 14, 10 * TURNS + 20):
    spot_now = cloth.data.vertices[vert].co
    inward[vert] = Vector((-spot_now.x, -spot_now.y, 0.0)).normalized() * 0.0035
helper._move_vertices(cloth, inward)
real_normal = helper._world_normal
helper._world_normal = lambda garment, index: -real_normal(garment, index) if index == 1 * TURNS + 3 else real_normal(garment, index)
residual_report = helper.finish_sunk_garments(residual_states)
helper._world_normal = real_normal
print("RESIDUAL still=%d lost=%d" % (residual_report["Tights"]["still_under"], residual_report["Tights"]["lost_agreement"]))

# the population of the 25% guard includes what is deeper than the reach: 12 vertices 13 mm deep and one 1,5 mm deep, of 48 (27%)
clear_scene()
small_skin = make("Body", *tube(0.05, [0.0, 0.1]))
small_verts, small_faces = tube(0.053, [0.0, 0.1])
sink(small_verts, (0,), range(12), 0.053, 0.037)
sink(small_verts, (1,), (4,), 0.053, 0.0485)
small_cloth = make("Tights", small_verts, small_faces)
area_kept = helper.SECOND_SKIN_MIN_AREA_M2
helper.SECOND_SKIN_MIN_AREA_M2 = 0.0
print("SHARE13 states=%d" % len(helper.bring_sunk_garments_out([small_skin], [small_cloth])))
helper.SECOND_SKIN_MIN_AREA_M2 = area_kept

# what is deeper than the reach is counted from its own initial set: one vertex 15 mm deep stays, and the report says so
clear_scene()
deep_skin = make("Body", *tube(0.05))
deep_verts, deep_faces = tube(0.053)
sink(deep_verts, (4, 5, 6), (0, 1, 2, 3), 0.053, 0.048)
sink(deep_verts, (2,), (10,), 0.053, 0.035)
deep_cloth = make("Tights", deep_verts, deep_faces)
deep_report = helper.finish_sunk_garments(helper.bring_sunk_garments_out([deep_skin], [deep_cloth]))
print("BEYOND counted=%d of=%d" % (deep_report["Tights"]["beyond"], 1))

# the post-condition: a corrected garment whose result is not valid (here a face turned over by something other than the pass) goes back WHOLE to its initial coordinates
clear_scene()
undo_skin = make("Body", *tube(0.05))
undo_verts, undo_faces = tube(0.053)
sink(undo_verts, (4, 5, 6), (0, 1, 2, 3), 0.053, 0.048)
sink(undo_verts, (8, 9), (10, 11, 12, 13), 0.053, 0.048)  # an independent correction of 4 mm elsewhere
undo_cloth = make("Tights", undo_verts, undo_faces)
undo_initial = {"Tights": helper._snapshot(undo_cloth)}
undo_states = helper.bring_sunk_garments_out([undo_skin], [undo_cloth])
helper._move_vertices(undo_cloth, {5 * TURNS + 1: Vector((0.0, 0.03, 0.0))})  # what the layer separation might do to the corrected patch: carry a vertex over its neighbour
undo_report = helper.finish_sunk_garments(undo_states, None, undo_initial, ["Tights"])
print("UNDONE differing=%d marked=%d" % (sum(1 for vert, start in zip(undo_cloth.data.vertices, undo_initial["Tights"]["local"]) if (vert.co - start).length > 1e-9), "Tights (undone)" in undo_report))

# the same damage FAR from the corrected patch is what the layer separation alone always did to the rest of the garment: left alone, and the correction stays
clear_scene()
far_skin = make("Body", *tube(0.05))
far_verts, far_faces = tube(0.053)
sink(far_verts, (4, 5, 6), (0, 1, 2, 3), 0.053, 0.048)
far_cloth = make("Tights", far_verts, far_faces)
far_initial = {"Tights": helper._snapshot(far_cloth)}
far_states = helper.bring_sunk_garments_out([far_skin], [far_cloth])
helper._move_vertices(far_cloth, {2 * TURNS + 20: Vector((0.0, 0.03, 0.0))})
far_report = helper.finish_sunk_garments(far_states, None, far_initial, ["Tights"])
print("FARDAMAGE undone=%d patch_mm=%.2f" % ("Tights (undone)" in far_report, (far_cloth.data.vertices[5 * TURNS + 1].co - far_initial["Tights"]["local"][5 * TURNS + 1]).length * 1000.0))


def over_scene(order, vertex_move=None, seam_open=False, suit_sunk=False):
    # tights with a sunk patch, a clean suit over them (optionally with a seam), and a step after the layer loop that damages the suit
    clear_scene()
    skin = make("Body", *tube(0.05))
    under_verts, under_faces = tube(0.053)
    sink(under_verts, (4, 5, 6), (0, 1, 2, 3), 0.053, 0.048)
    under = make("Tights", under_verts, under_faces)
    over_verts, over_faces = tube(0.0545)
    count = len(ROWS) * TURNS
    if suit_sunk:  # the suit has two vertices under the skin too: both garments are corrected, one drawn over the other
        sink(over_verts, (2,), (0,), 0.0545, 0.0492)
        sink(over_verts, (7,), (12,), 0.0545, 0.0492)
    if seam_open:
        over_verts = over_verts + [over_verts[row * TURNS] for row in range(len(ROWS))]
        twin = {row * TURNS: count + row for row in range(len(ROWS))}
        over_faces = [tuple(twin.get(vert, vert) if (index % TURNS == TURNS - 1 and corner in (1, 2)) else vert for corner, vert in enumerate(face))
                      for index, face in enumerate(over_faces)]
    over = make("Suit", over_verts, over_faces)
    start = [vert.co.copy() for vert in over.data.vertices]
    objects = {"Body": skin, "Tights": under, "Suit": over}
    real_loop = helper._separate_from_under_layers
    def damaging_loop(*arguments):
        result = real_loop(*arguments)
        if arguments[2].name == "Suit" and arguments[8] == 0:  # only once, after its first pass
            if vertex_move is not None:
                helper._move_vertices(arguments[2], {vertex_move[0]: vertex_move[1]})
            if seam_open:
                helper._move_vertices(arguments[2], {count + 5: Vector((over.data.vertices[count + 5].co.x, over.data.vertices[count + 5].co.y, 0.0)).normalized() * 0.001})
        return result
    helper._separate_from_under_layers = damaging_loop
    reports = []
    real_finish = helper.finish_sunk_garments
    helper.finish_sunk_garments = lambda *arguments: (reports.append(real_finish(*arguments)), reports[-1])[1]
    helper.separate_fitted_layers(bpy, [objects[name] for name in order], lambda obj: obj.name == "Body",
                                  lambda obj: {"Body": 2000, "Tights": 3000, "Suit": 4000}[obj.name], tight_names={"Tights", "Suit"}, is_hair=helper.garment_is_hair)
    helper._separate_from_under_layers = real_loop
    helper.finish_sunk_garments = real_finish
    suit_back = sum(1 for vert, first in zip(over.data.vertices, start) if (vert.co - first).length > 1e-9)
    return suit_back, radius_of(under, 5 * TURNS + 1) * 1000, reports


suit_inverted, tights_kept, _reports = over_scene(["Body", "Tights", "Suit"], vertex_move=(5 * TURNS + 7, tangent_of(5 * TURNS + 7) * 0.03))
print("OVERFACES suit_changed=%d tights_mm=%.2f" % (suit_inverted, tights_kept))
suit_open, tights_kept, _reports = over_scene(["Body", "Tights", "Suit"], seam_open=True)
print("OVERSEAM suit_changed=%d tights_mm=%.2f" % (suit_open, tights_kept))
first_order = over_scene(["Body", "Tights", "Suit"], suit_sunk=True)[2]
second_order = over_scene(["Body", "Suit", "Tights"], suit_sunk=True)[2]
pick = lambda reports: sorted((name, tuple(sorted(values.items()))) for report in reports for name, values in report.items())
print("ORDER same=%d" % (pick(first_order) == pick(second_order)))

# a move that would carry a vertex over its neighbour: the faces would turn over, so the move is cut back
clear_scene()
fold_skin = make("Body", *tube(0.05))
fold = make("Tights", *tube(0.053))
real_depth = helper._outer_depth_under_skin
helper._outer_depth_under_skin = lambda tree, garment, index, point: (0.012, Vector((0.0, 1.0, 0.0))) if index == 5 * TURNS and abs(point.y) < 1e-9 else (0.0, None)  # once, sideways, 14 mm
report = helper.finish_sunk_garments(helper.bring_sunk_garments_out([fold_skin], [fold]))
helper._outer_depth_under_skin = real_depth
print("FOLDRUN cut=%d turned=%d collapsed=%d" % (report["Tights"]["flips_cut"] if "Tights" in report else -1, report["Tights"]["turned"] if "Tights" in report else -1, report["Tights"]["other_invalid"] if "Tights" in report else -1))
"""


def _fitted_under_skin_checks(print_status_result) -> bool:
    """Tights that sank into the skin come back out by a bounded move; hair, a skin or cloth with an outline hull, seams and buried cloth do not trip it."""
    blender_exe = _find_blender_exe()
    if not blender_exe:
        return print_status_result("A skin-tight garment that sank into the skin is brought back out (NOT RUN: Blender was not found)", True, "blender=skipped (not found)")
    with tempfile.TemporaryDirectory(prefix="u2r_sunk_") as probe_dir:
        script = Path(probe_dir) / "sunk_probe.py"
        script.write_text(_FITTED_SUNK_PROBE, encoding="utf-8")
        result = subprocess.run(
            [blender_exe, "-b", "--factory-startup", "--python", str(script), "--", str(Path(__file__).resolve().parent)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, check=False,
        )
    output = result.stdout
    cases = {found.group(1): found for found in re.finditer(
        r"CASE (\w+) selected=(\S*) tights_moved=(\d+) hair_moved=(\d+) tights_min_radius_mm=([0-9.]+) patch_radius_mm=([0-9.]+) peak_move_mm=([0-9.]+)", output)}
    lines = {key: re.search(pattern, output) for key, pattern in {
        "seam": r"SEAM twins=([0-9.]+),([0-9.]+) held=(\d)", "flip": r"FLIP kept=([0-9.]+)", "seamrun": r"SEAMRUN gap_mm=([0-9.]+)",
        "fold": r"FOLDRUN cut=(-?\d+) turned=(-?\d+) collapsed=(-?\d+)", "hairpred": r"HAIRPRED hair=(\d) body=(\d) mixed=(\d) shared_hair=(\d) shared_body=(\d)",
        "hullcloth": r"HULLCLOTH added=(\d+) states=(\d+) moved=(\d+)", "collar": r"COLLAR inner_moved=(\d+) sunk=(-?\d+)",
        "giveback_turned": r"GIVEBACK turned gap_mm=([0-9.]+) from_start_mm=([0-9.]+) mine=(\d+) under=(\d+) known_kept_mm=(-?[0-9.]+) below=(-?\d+)", "giveback_far": r"GIVEBACK far gap_mm=([0-9.]+) from_start_mm=([0-9.]+) mine=(\d+) under=(\d+) known_kept_mm=(-?[0-9.]+) below=(-?\d+)", "planback": r"PLANBACK planned=(\d+) neighbour_mm=(-?[0-9.]+) patch_mm=([0-9.]+)", "planskip": r"PLANSKIP planned=(\d+) changed=(\d+)", "share88": r"SHARE88 states=(\d+)", "undone": r"UNDONE differing=(\d+) marked=(\d)", "fardamage": r"FARDAMAGE undone=(\d) patch_mm=([0-9.]+)", "overfaces": r"OVERFACES suit_changed=(\d+) tights_mm=([0-9.]+)", "overseam": r"OVERSEAM suit_changed=(\d+) tights_mm=([0-9.]+)", "order": r"ORDER same=(\d)", "planchain": r"PLANCHAIN planned=(\d+) patch_mm=([0-9.]+)", "residual": r"RESIDUAL still=(\d+) lost=(\d+)", "share13": r"SHARE13 states=(\d+)", "beyond": r"BEYOND counted=(\d+) of=(\d+)", "giveback_collapsed": r"GIVEBACK collapsed gap_mm=([0-9.]+) from_start_mm=([0-9.]+) mine=(\d+) under=(\d+) known_kept_mm=(-?[0-9.]+) below=(-?\d+)",
        "twoside": r"TWOSIDE cuts=(-?\d+) gap_mm=([0-9.]+) moved=(\d)", "layers": r"LAYERS margin_mm=(-?[0-9.]+)", "oneside": r"ONESIDE cuts=(-?\d+) gap_mm=([0-9.]+)", "skinpolys": r"SKINPOLYS kept=(\d+) all=(\d+)", "shallow": r"SHALLOW states=(\d+)",
    }.items()}
    passed = len(cases) == 7 and all(lines.values())
    if passed:
        for label in ("plain", "hull", "turned"):  # the patch (2 mm under) comes out to 2 mm over the skin; nobody goes further than depth + clearance + spill
            found = cases[label]
            passed = passed and int(found.group(3)) > 0 and float(found.group(6)) >= 51.8 and float(found.group(7)) <= 6.1
        passed = passed and cases["plain"].group(3) == cases["hull"].group(3) == cases["turned"].group(3)  # the hull does not make the cloth look sunk; a turned object is the same
        passed = passed and all(int(cases[label].group(4)) == 0 for label in cases if label not in ("sheets", "shallow"))  # hair (found by the Unity path of its material) is never moved by the pass (the layer loop may lift it over a thicker piece)
        passed = passed and int(cases["buried"].group(3)) == 0  # too much of the cloth under the skin: left as it is
        passed = passed and lines["shallow"].group(1) == "0"  # sunk by 0,2 mm only: the pass does not start (the old layer loop still has its say)
        passed = passed and int(cases["sheets"].group(3)) == 0  # 88 of 264 outer vertices (a third) under the skin, even with an inner sheet: left as it is
        passed = passed and float(cases["limited"].group(6)) < 51.5  # the budget is a hard limit
        hairpred = lines["hairpred"]
        passed = passed and hairpred.groups() == ("1", "0", "1", "1", "0")  # one hair material is enough; a plain garment is not hair
        skinpolys = lines["skinpolys"]
        passed = passed and int(skinpolys.group(1)) * 2 == int(skinpolys.group(2))  # the skin without its hull
        hullcloth = lines["hullcloth"]
        passed = passed and int(hullcloth.group(1)) > 0 and hullcloth.group(2) == "0" and hullcloth.group(3) == "0"  # a garment with an outline hull is not touched
        passed = passed and lines["collar"].group(1) == "0" and int(lines["collar"].group(2)) > 0  # the sheet facing the skin does not follow the neighbours out
        seam = lines["seam"]
        passed = passed and abs(float(seam.group(1)) - 0.002) < 1e-6 and abs(float(seam.group(2)) - 0.002) < 1e-6 and seam.group(3) == "1"
        passed = passed and float(lines["seamrun"].group(1)) < 0.001
        for key in ("giveback_turned", "giveback_collapsed", "giveback_far"):  # what the pass carried goes back (with the seam twin), clean, and not all the way
            giveback = lines[key]
            passed = passed and float(giveback.group(1)) < 0.001 and 1.5 < float(giveback.group(2)) < 5.0 and giveback.group(3) == "0" and giveback.group(4) == "0"
            passed = passed and abs(float(giveback.group(5)) - 0.7) < 0.05  # the 0,7 mm that did not come from the pass is still there: only the pass's part is taken back
            passed = passed and giveback.group(6) == "-1"  # no layer below to compare with: "not evaluated", not 0
        passed = passed and float(lines["layers"].group(1)) >= 0.9  # the suit that the layer separation lifted over the tights stays over them
        passed = passed and lines["oneside"].group(1) == "0" and float(lines["oneside"].group(2)) < 0.001
        passed = passed and lines["twoside"].group(3) == "1" and float(lines["twoside"].group(2)) < 0.001  # the cut side holds the other: the seam is shared again after the cuts
        passed = passed and lines["fardamage"].group(1) == "0" and float(lines["fardamage"].group(2)) >= 1.0  # damage far from the corrected patch is the layer separation's own: the correction stays
        passed = passed and lines["undone"].groups() == ("0", "1")  # a corrected layer that ends invalid is back to its initial coordinates, all of them
        passed = passed and lines["overfaces"].group(1) == "0" and float(lines["overfaces"].group(2)) >= 51.8  # a clean layer over it with a turned face: undone, the tights stay corrected
        passed = passed and lines["overseam"].group(1) == "0" and float(lines["overseam"].group(2)) >= 51.8  # and one whose seam opened more than 0,3 mm
        passed = passed and lines["order"].group(1) == "1"  # the reports do not depend on the order of the objects
        planback = lines["planback"]  # two neighbours carried at each other: the plan is made clean, the other region of the garment keeps its correction
        passed = passed and planback.group(1) == "1" and float(planback.group(3)) >= 51.8 and 0.5 < float(planback.group(2)) < 12.0
        passed = passed and lines["planskip"].group(1) == "0" and lines["planskip"].group(2) == "0"  # no room to give back: the garment stays exactly as it was
        passed = passed and lines["share88"].group(1) == "0"  # 88 of 264 buried outer vertices (33%), only one of them deep: still too much of it under the skin
        passed = passed and lines["planchain"].group(1) == "1" and float(lines["planchain"].group(2)) >= 51.8  # a chain of inversions needs several rounds: undone, and the independent correction stays
        passed = passed and lines["residual"].groups() == ("4", "1")  # four vertices still under the skin, one of them with a normal that lost the agreement
        passed = passed and lines["share13"].group(1) == "0"  # 13 of 48 buried (12 of them deeper than the reach): too much of it under the skin
        passed = passed and lines["beyond"].group(1) == "1"  # the vertex deeper than the reach is counted from its own set
        fold = lines["fold"]
        passed = passed and int(fold.group(1)) > 0 and fold.group(2) == "0" and fold.group(3) == "0"
        passed = passed and float(lines["flip"].group(1)) < 1.0
    detail = " | ".join(found.group(0) for found in list(cases.values()) + [value for value in lines.values() if value])
    return print_status_result("A skin-tight garment that sank into the skin is brought back out by a bounded move; hair and buried cloth stay", passed,
                               detail or (output + result.stderr)[-600:])


def _neck_pivot_checks(print_status_result) -> bool:
    """The neck move is taken only between chest and head; mesh heuristics keep measuring from the template."""
    import collections
    import types

    import hand_skeleton_helper as neck_helper
    import ped_damage_helper as neck_damage_helper

    neck_point = collections.namedtuple("NeckPoint", "x y z")
    identity = type("Identity", (), {"__matmul__": lambda self, point: point})()
    neck_bones = type("NeckBones", (dict,), {"__iter__": lambda self: iter(self.values())})(
        (name, types.SimpleNamespace(name=name, head_local=neck_point(0.0, 0.0, height)))
        for name, height in (("SKEL_Spine3", 1.25), ("SKEL_Neck_1", 1.45), ("SKEL_Head", 1.58)))

    def neck_case(height, side=0.0):
        armature = type("NeckArmature", (dict,), {})()
        armature.data = types.SimpleNamespace(bones=neck_bones)
        armature.matrix_world = identity
        targets = {} if height is None else {"SKEL_Neck_1": neck_point(side, 0.0, height)}
        return armature, neck_helper.vet_neck_target(armature, targets), "SKEL_Neck_1" in targets

    moved_armature, moved, kept = neck_case(1.53)
    neck_pivot_ok = (
        moved and kept
        and neck_helper.template_neck_world(moved_armature) == (0.0, 0.0, 1.45)
        and neck_damage_helper.extract_armature_bone_positions(moved_armature)["SKEL_Neck_1"] == (0.0, 0.0, 1.45)
        and all(neck_case(bad)[1:] == (False, False) for bad in (1.575, 1.27, None))
        and neck_helper.template_neck_world(neck_case(None)[0]) is None
        and neck_case(1.53, side=0.05)[1:] == (False, False)
    )
    return print_status_result(
        "Neck pivot follows the avatar only between chest and head; mesh heuristics keep the template neck",
        neck_pivot_ok,
        f"moved={moved} kept={kept}",
    )


def _hanging_piece_checks(print_status_result) -> bool:
    """A loose arm strap left without bones points down once the arm hangs; a piece that never hung stays put."""
    import u2r_hanging_pieces

    noted: dict = {}
    u2r_hanging_pieces.note_hanging(noted, [{"spoke_bones": ["strap"], "gravity": 1.0}], "SKEL_L_Forearm")
    u2r_hanging_pieces.note_hanging(noted, [{"spoke_bones": ["stiff"], "gravity": 0.1}], "SKEL_L_Forearm")
    u2r_hanging_pieces.note_hanging(noted, [{"spoke_bones": ["resting"], "gravity": 1.0, "gravity_falloff": 1.0}], "SKEL_R_Hand")
    u2r_hanging_pieces.note_hanging(noted, [{"spoke_bones": ["sock"], "gravity": 1.0}], "SKEL_L_Calf")
    noted_ok = noted == {"strap": "SKEL_L_Forearm"}
    blender_exe = _find_blender_exe()
    blender_ok, detail = True, "blender=skipped (not found)"
    if blender_exe:
        with tempfile.TemporaryDirectory(prefix="u2r_hanging_") as probe_dir:
            script = Path(probe_dir) / "hanging_probe.py"
            script.write_text(_HANGING_PROBE, encoding="utf-8")
            result = subprocess.run(
                [blender_exe, "-b", "--factory-startup", "--python", str(script), "--", str(Path(__file__).resolve().parent)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, check=False,
            )
        found = re.search(r"HANGING turned=(\S*) bind=([0-9.]+) idle=([0-9.]+)", result.stdout)
        blender_ok = bool(found) and found.group(1) == "strap" and float(found.group(2)) < 1.0 and float(found.group(3)) < 1.0
        detail = f"turned={found.group(1)}, along_arm={found.group(2)} deg, at_idle={found.group(3)} deg" if found else result.stdout[-400:]
    return print_status_result(
        "Loose arm straps without bones hang with the lowered arm", noted_ok and blender_ok, f"noted={noted_ok} {detail}",
    )


def _mesh_asset_text() -> str:
    """A one triangle skinned Mesh asset, z up and mirrored against the armature that will receive it, in centimetres."""
    points = ((0.0, 0.0, 0.0), (-10.0, 0.0, 0.0), (0.0, 0.0, 20.0))
    streams = b"".join(struct.pack("<3f", *point) for point in points).ljust(48, b"\0")
    streams += b"".join(struct.pack("<4f4I", 1.0, 0.0, 0.0, 0.0, bone, 0, 0, 0) for bone in range(3))
    channels = [(0, 0, 0, 3)] + [(0, 0, 0, 0)] * 11 + [(1, 0, 0, 4), (1, 16, 10, 4)]
    text = "%YAML 1.1\n--- !u!43 &4300000\nMesh:\n  m_Name: probe\n  m_SubMeshes:\n  - serializedVersion: 2\n"
    text += "    firstByte: 0\n    indexCount: 3\n    topology: 0\n    baseVertex: 0\n  m_Shapes:\n    vertices:\n"
    text += "    - vertex: {x: 0, y: 0, z: 5}\n      normal: {x: 0, y: 0, z: 0}\n      index: 2\n    shapes:\n"
    text += "    - firstVertex: 0\n      vertexCount: 1\n    channels:\n    - name: big\n      nameHash: 1\n"
    text += "      frameIndex: 0\n      frameCount: 1\n  m_BindPose:\n"
    for point in points:  # bind pose: mesh space to bone space, the bone sitting on that vertex
        rows = [[1.0, 0.0, 0.0, -point[0]], [0.0, 1.0, 0.0, -point[1]], [0.0, 0.0, 1.0, -point[2]], [0.0, 0.0, 0.0, 1.0]]
        values = [f"e{row}{column}: {rows[row][column]}" for row in range(4) for column in range(4)]
        text += "  - " + "\n    ".join(values) + "\n"
    text += "  m_BoneNameHashes: 00\n  m_MeshCompression: 0\n  m_IndexFormat: 0\n  m_IndexBuffer: 000001000200\n"
    text += "  m_VertexData:\n    m_VertexCount: 3\n    m_Channels:\n"
    for stream, offset, kind, dim in channels:
        text += f"    - stream: {stream}\n      offset: {offset}\n      format: {kind}\n      dimension: {dim}\n"
    return text + f"    m_DataSize: {len(streams)}\n    _typelessdata: {streams.hex()}\n"


_MESH_ASSET_PROBE = r"""
import sys
sys.path.insert(0, sys.argv[sys.argv.index("--") + 1])
import bpy, mathutils
import u2r_mesh_asset

data = bpy.data.armatures.new("rig")
rig = bpy.data.objects.new("rig", data)
bpy.context.scene.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
for name, head in (("a", (0, 0, 1.0)), ("b", (0.1, 0, 1.0)), ("c", (0, 0, 1.2))):
    bone = data.edit_bones.new(name)
    bone.head, bone.tail = head, (head[0], head[1], head[2] + 0.05)
bpy.ops.object.mode_set(mode="OBJECT")
item = u2r_mesh_asset.import_asset_meshes(
    bpy, mathutils, rig, [{"name": "Ahoge", "asset": sys.argv[sys.argv.index("--") + 2], "bones": ["a", "b", "c"]}],
    {"Ahoge": [{"name": "Hair_mat"}]})[0]
points = [item.matrix_world @ vertex.co for vertex in item.data.vertices]
face = item.data.polygons[0]
front = (points[face.vertices[1]] - points[face.vertices[0]]).cross(points[face.vertices[2]] - points[face.vertices[0]])
print("ASSET", item.name, " ".join(f"{value:.3f}" for point in points for value in point), "winding=%.0f" % (1 if front.y > 0 else -1),
      "groups=" + ",".join(group.name for group in item.vertex_groups))
key = item.data.shape_keys.key_blocks["big"]
print("EXTRA", item.data.materials[0].name, "%.3f" % (key.data[2].co.z - item.data.vertices[2].co.z))
"""


def _mesh_asset_checks(print_status_result) -> bool:
    """A skinned renderer drawing a Unity Mesh asset is imported on the bones of the same names."""
    import u2r_mesh_asset

    mesh = u2r_mesh_asset.read_mesh(_mesh_asset_text())
    read_ok = bool(mesh) and mesh["faces"] == [(0, 1, 2)] and mesh["positions"][2] == (0.0, 0.0, 20.0)
    read_ok = read_ok and mesh["indices"][1] == (1, 0, 0, 0) and mesh["weights"][1][0] == 1.0 and len(mesh["binds"]) == 3
    scene = "--- !u!137 &7\nSkinnedMeshRenderer:\n  m_Bones:\n  - {fileID: 11}\n  - {fileID: 12}\n  m_BlendShapeWeights: []\n"
    read_ok = read_ok and u2r_mesh_asset.renderer_bone_names(scene, "7", {"11": {"name": "a"}}) == ["a", ""]
    swapped = [{"name": "Hair"}, {"name": "Ahoge"}]
    u2r_mesh_asset.mark_replacements(swapped, {"base.fbx": ["Hair", "Body"]})
    read_ok = read_ok and [entry["replaces"] for entry in swapped] == [False, True]
    blender_exe = _find_blender_exe()
    blender_ok, detail = True, "blender=skipped (not found)"
    if blender_exe:
        with tempfile.TemporaryDirectory(prefix="u2r_mesh_asset_") as probe_dir:
            script, asset = Path(probe_dir) / "mesh_asset_probe.py", Path(probe_dir) / "probe.asset"
            script.write_text(_MESH_ASSET_PROBE, encoding="utf-8")
            asset.write_text(_mesh_asset_text(), encoding="utf-8")
            result = subprocess.run(
                [blender_exe, "-b", "--factory-startup", "--python", str(script), "--", str(Path(__file__).resolve().parent), str(asset)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, check=False,
            )
        found = re.search(r"ASSET Ahoge ([-0-9. ]+) winding=(-?1) groups=(\S+)", result.stdout)
        placed = [round(float(value), 2) for value in found.group(1).split()] if found else []
        # the three corners land on the bones; the face (seen from -y in Unity) faces the other way after the mirroring
        blender_ok = placed == [0.0, 0.0, 1.0, 0.1, 0.0, 1.0, 0.0, 0.0, 1.2] and found.group(3) == "a,b,c" and found.group(2) == "1"
        blender_ok = blender_ok and "EXTRA Hair_mat 0.050" in result.stdout  # material slot and blendshape
        detail = f"corners={placed}, winding={found.group(2)}" if found else result.stdout[-400:]
    return print_status_result(
        "Skinned Unity Mesh assets (a split off ahoge, a choker) are imported", read_ok and blender_ok, f"read={read_ok} {detail}",
    )


def _face_corner_normal_checks(print_status_result) -> bool:
    """Face artist normals survive the face deletion and triangulation of the builder (they used to turn into noise)."""
    source = (Path(__file__).resolve().parent / "universal_gtav_builder.py").read_text(encoding="utf-8")
    order = [source.find(token) for token in (
        "blender_hair_helper.remember_corner_normals(", "bmesh.ops.triangulate(bmesh_data",
        "bmesh_data.to_mesh(new_mesh)", "blender_hair_helper.restore_corner_normals(", "eval_world_mat = eval_obj.matrix_world",
    )]
    order_ok = min(order) >= 0 and order == sorted(order)
    blender_exe = _find_blender_exe()
    blender_ok, detail = True, "blender=skipped (not found)"
    if blender_exe:
        with tempfile.TemporaryDirectory(prefix="u2r_normals_") as probe_dir:
            script = Path(probe_dir) / "corner_normals_probe.py"
            script.write_text(_CORNER_NORMAL_PROBE, encoding="utf-8")
            result = subprocess.run(
                [blender_exe, "-b", "--factory-startup", "--python", str(script), "--", str(Path(__file__).resolve().parent)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, check=False,
            )
        found = re.search(r"CORNER_NORMALS fixed=([0-9.]+) broken=([0-9.]+)", result.stdout)
        blender_ok = bool(found) and float(found.group(1)) < 0.5 and float(found.group(2)) > 5.0
        detail = f"fixed={found.group(1)} deg, without_restore={found.group(2)} deg" if found else result.stdout[-400:]
    return print_status_result(
        "Face artist normals survive face deletion + triangulation (no mottled face)", order_ok and blender_ok,
        f"order={order_ok} {detail}",
    )


def _build_performance_equivalence_checks(print_status_result) -> bool:
    """Verify build-speed optimizations preserve bit-equivalent alpha grids, packed UVs, .mat caching, diffuse_only bake, and batched weights."""
    import numpy as numpy_mod
    from PIL import Image

    import blender_hair_helper
    import eye_blink_helper
    import fx_default_layer
    import unity_hair_bake_layer
    import vtoon_profile_helper

    # 1. foreach_get alpha grid matches legacy slice copy
    class _FakePixelSeq:
        def __init__(self, raw_vals):
            self._arr = numpy_mod.asarray(raw_vals, dtype=numpy_mod.float32)

        def __getitem__(self, item_slice):
            return self._arr[item_slice].tolist()

        def foreach_get(self, dest_buf):
            dest_buf[:] = self._arr

    class _FakeAtlasImg:
        def __init__(self, width_px, height_px, raw_vals):
            self.size = (width_px, height_px)
            self.pixels = _FakePixelSeq(raw_vals)

    rgba_vals = numpy_mod.linspace(0.0, 1.0, 4 * 4 * 4, dtype=numpy_mod.float32)
    fake_img = _FakeAtlasImg(4, 4, rgba_vals)
    fast_alpha, grid_width, grid_height = blender_hair_helper.extract_atlas_alpha_grid(fake_img)
    expected_alpha = rgba_vals.reshape((4, 4, 4))[..., 3]
    alpha_ok = (
        grid_width == 4
        and grid_height == 4
        and bool(numpy_mod.array_equal(fast_alpha, expected_alpha))
    )

    # 2. Vectorized UV packing matches loop semantics (including wrap & clamp)
    class _FakeUvPoint:
        def __init__(self, coord_x, coord_y):
            self.x = float(coord_x)
            self.y = float(coord_y)

    class _FakeLoopUv:
        def __init__(self, coord_x, coord_y):
            self.uv = _FakeUvPoint(coord_x, coord_y)

    class _FakeUvData(list):
        def foreach_get(self, attr_name, dest_buf):
            assert attr_name == "uv"
            flat_vals = []
            for item_uv in self:
                flat_vals.extend((item_uv.uv.x, item_uv.uv.y))
            dest_buf[:] = numpy_mod.asarray(flat_vals, dtype=numpy_mod.float32)

        def foreach_set(self, attr_name, src_buf):
            assert attr_name == "uv"
            for idx_loop, item_uv in enumerate(self):
                item_uv.uv.x = float(src_buf[idx_loop * 2])
                item_uv.uv.y = float(src_buf[idx_loop * 2 + 1])

    class _FakePoly:
        def __init__(self, slot_idx, loop_indices):
            self.material_index = slot_idx
            self.loop_indices = loop_indices
            self.loop_total = len(loop_indices)

    class _FakePolyList(list):
        def foreach_get(self, attr_name, dest_buf):
            dest_buf[:] = [getattr(poly_item, attr_name) for poly_item in self]

    class _FakeMesh:
        def __init__(self, polys_seq):
            self.polygons = _FakePolyList(polys_seq)

    class _FakeUvLayer:
        def __init__(self, uv_items):
            self.data = _FakeUvData(uv_items)

    raw_uv_pairs = [(-0.25, 1.5), (0.0, 1.0), (0.5, 0.25), (1.2, -0.1), (0.8, 0.9), (0.1, 0.2)]
    slot_regions = {
        0: {"u_offset": 0.0, "v_offset": 0.5, "u_scale": 0.5, "v_scale": 0.5},
        1: {"u_offset": 0.5, "v_offset": 0.0, "u_scale": 0.25, "v_scale": 0.25},
    }
    default_region = slot_regions[0]
    fast_uv_layer = _FakeUvLayer([_FakeLoopUv(pair_u, pair_v) for pair_u, pair_v in raw_uv_pairs])
    fake_mesh = _FakeMesh([_FakePoly(0, [0, 1, 2]), _FakePoly(1, [3, 4, 5])])
    blender_hair_helper._pack_mesh_atlas_uvs_fast(fake_mesh, fast_uv_layer, slot_regions, default_region)
    uv_ok = True
    for loop_idx, (orig_u, orig_v) in enumerate(raw_uv_pairs):
        reg_spec = slot_regions[0 if loop_idx < 3 else 1]
        loc_u = max(0.001, min(0.999, orig_u % 1.0 if (orig_u < 0.0 or orig_u > 1.0) else orig_u))
        loc_v = max(0.001, min(0.999, orig_v % 1.0 if (orig_v < 0.0 or orig_v > 1.0) else orig_v))
        exp_u = loc_u * reg_spec["u_scale"] + reg_spec["u_offset"]
        exp_v = loc_v * reg_spec["v_scale"] + reg_spec["v_offset"]
        got_u = fast_uv_layer.data[loop_idx].uv.x
        got_v = fast_uv_layer.data[loop_idx].uv.y
        if abs(got_u - exp_u) > 1e-5 or abs(got_v - exp_v) > 1e-5:
            uv_ok = False

    # 3. .mat cache isolation + invalidation + diffuse_only bit-equivalence + parallel GUID resolver
    mat_cache_ok = False
    diffuse_only_ok = False
    guid_ok = False
    with tempfile.TemporaryDirectory(prefix="vrc2gtav_perf_equiv_") as tmp_str:
        tmp_root = Path(tmp_str)
        assets_dir = tmp_root / "Assets"
        assets_dir.mkdir(parents=True, exist_ok=True)
        tex_path = assets_dir / "albedo.png"
        Image.new("RGBA", (16, 16), (120, 180, 240, 255)).save(tex_path, format="PNG")
        tex_guid = "11223344556677889900aabbccddeeff"
        (assets_dir / "albedo.png.meta").write_text(f"fileFormatVersion: 2\nguid: {tex_guid}\n", encoding="utf-8")
        anim_guid = "ffeeddccbbaa00998877665544332211"
        (assets_dir / "smile.anim").write_text("%YAML 1.1\n", encoding="utf-8")
        (assets_dir / "smile.anim.meta").write_text(f"fileFormatVersion: 2\nguid: {anim_guid}\n", encoding="utf-8")
        scene_path = assets_dir / "Main.unity"
        scene_path.write_text("%YAML 1.1\n", encoding="utf-8")
        mat_path = assets_dir / "TestMat.mat"
        mat_body = (
            "%YAML 1.1\n--- !u!21 &2100000\nMaterial:\n  m_Name: TestMat\n"
            "  m_SavedProperties:\n    m_TexEnvs:\n"
            f"    - _MainTex:\n        m_Texture: {{fileID: 2800000, guid: {tex_guid}, type: 3}}\n"
            "        m_Scale: {x: 1, y: 1}\n        m_Offset: {x: 0, y: 0}\n"
            "    m_Floats:\n    - _Metallic: 0.25\n    - _Smoothness: 0.75\n"
            "    m_Colors:\n    - _Color: {r: 1, g: 0.9, b: 0.8, a: 1}\n"
        )
        mat_path.write_text(mat_body, encoding="utf-8")

        parsed_first = vtoon_profile_helper.parse_liltoon_mat_file(mat_path, assets_root=assets_dir)
        parsed_first["floats"]["_Metallic"] = 999.0
        parsed_second = vtoon_profile_helper.parse_liltoon_mat_file(mat_path, assets_root=assets_dir)
        mat_cache_ok = (
            abs(parsed_second["floats"].get("_Metallic", 0.0) - 0.25) < 1e-6
            and abs(parsed_second["floats"].get("_Smoothness", 0.0) - 0.75) < 1e-6
        )

        full_bake = unity_hair_bake_layer.bake_liltoon_mat_to_image(
            mat_path, tile_size=(16, 16), preserve_alpha=False, unity_assets_root=assets_dir, diffuse_only=False
        )
        diff_only_bake = unity_hair_bake_layer.bake_liltoon_mat_to_image(
            mat_path, tile_size=(16, 16), preserve_alpha=False, unity_assets_root=assets_dir, diffuse_only=True
        )
        if full_bake is not None and diff_only_bake is not None:
            diffuse_only_ok = (
                diff_only_bake[1] is None
                and diff_only_bake[2] is None
                and bool(numpy_mod.array_equal(numpy_mod.array(full_bake[0]), numpy_mod.array(diff_only_bake[0])))
            )

        guid_resolver = fx_default_layer.make_guid_resolver(scene_path)
        resolved_anim = guid_resolver(anim_guid, scene_path)
        guid_ok = resolved_anim is not None and resolved_anim.name == "smile.anim"

    # 4. Batched eyelid vertex group weight assignment produces exact expected weights
    class _FakeGrpElem:
        def __init__(self, grp_idx, weight_val):
            self.group = grp_idx
            self.weight = weight_val

    class _FakeVert:
        def __init__(self, groups_list):
            self.groups = groups_list

    class _FakeVGroup:
        def __init__(self, grp_name, grp_idx):
            self.name = grp_name
            self.index = grp_idx
            self.assigned = {}
            self.call_count = 0

        def add(self, vert_indices, weight_val, mode_str):
            self.call_count += 1
            for vert_idx in vert_indices:
                self.assigned[vert_idx] = (float(weight_val), mode_str)

    class _FakeVGroups(list):
        def get(self, grp_name):
            for grp_obj in self:
                if grp_obj.name == grp_name:
                    return grp_obj
            return None

        def new(self, name):
            grp_obj = _FakeVGroup(name, len(self))
            self.append(grp_obj)
            return grp_obj

    class _FakeBlinkObj:
        def __init__(self):
            self.vertex_groups = _FakeVGroups([_FakeVGroup("SKEL_Head", 0)])
            self.data = type(
                "_FakeMeshData",
                (),
                {"vertices": [_FakeVert([_FakeGrpElem(0, 1.0)]), _FakeVert([_FakeGrpElem(0, 1.0)])]},
            )()

    blink_obj = _FakeBlinkObj()
    painted_total = eye_blink_helper.apply_eyelid_blink_weights_to_mesh(
        blink_obj,
        {0: {"PB_Blink_L": 0.5}, 1: {"PB_Blink_L": 0.5}},
    )
    head_grp = blink_obj.vertex_groups.get("SKEL_Head")
    lid_grp = blink_obj.vertex_groups.get("PB_Blink_L")
    blink_batch_ok = (
        painted_total == 2
        and head_grp.call_count == 1
        and lid_grp.call_count == 1
        and abs(head_grp.assigned[0][0] - 0.5) < 1e-5
        and abs(lid_grp.assigned[1][0] - 0.5) < 1e-5
    )

    return print_status_result(
        "Build-performance optimizations preserve bit-equivalent alpha grids, packed UVs, .mat caches, diffuse-only bakes, and batched weights",
        alpha_ok and uv_ok and mat_cache_ok and diffuse_only_ok and guid_ok and blink_batch_ok,
        f"alpha={alpha_ok} uv={uv_ok} mat_cache={mat_cache_ok} diffuse_only={diffuse_only_ok} guid={guid_ok} blink_batch={blink_batch_ok}",
    )
