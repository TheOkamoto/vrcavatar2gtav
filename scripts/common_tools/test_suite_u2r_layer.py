#!/usr/bin/env python3
"""Regression checks for what silently stopped reaching the game: wrapped strings, binary layouts, menu items."""

from __future__ import annotations

import struct
import sys
import tempfile
from pathlib import Path

import vrc2gtav_i18n as i18n

COMMON_TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(COMMON_TOOLS_DIR / "animator"))

_WRAPPED_CLIP = """%YAML 1.1
--- !u!74 &7400000
AnimationClip:
  m_Name: Hair Switch_Changed
  m_FloatCurves:
  - curve:
      m_Curve:
      - time: 0
        value: 1
    attribute: m_IsActive
    path: Armature/Hips/Spine/Chest/Neck/Head/Hair_root/Braid
      Short Cut_Avatar
    classID: 1
  - curve:
      m_Curve:
      - time: 0
        value: 100
    attribute: blendShape.eye close very
      long name
    path: Body
    classID: 137
"""

_WRAPPED_PREFAB = """%YAML 1.1
--- !u!1 &100
GameObject:
  m_Component:
  - component: {fileID: 400}
  m_Name: Braid Short Cut with a long
    name of many words
  m_TagString: Untagged
  m_IsActive: 1
--- !u!4 &400
Transform:
  m_GameObject: {fileID: 100}
  m_Children: []
  m_Father: {fileID: 0}
"""


def _wrapped_string_checks(print_status_result) -> bool:
    import fx_default_layer
    import modular_avatar_yaml_layer
    import u2r_unity_yaml

    with tempfile.TemporaryDirectory() as tmp_text:
        clip_file = Path(tmp_text) / "swap.anim"
        clip_file.write_text(_WRAPPED_CLIP, encoding="utf-8")
        prefab_file = Path(tmp_text) / "hair.prefab"
        prefab_file.write_text(_WRAPPED_PREFAB, encoding="utf-8")
        curves = fx_default_layer.load_unity_docs(clip_file)["7400000"][1]["m_FloatCurves"]
        prefab_name = modular_avatar_yaml_layer.parse_unity_yaml_with_ma(prefab_file)["gameobjects"]["100"]["name"]
    backslash = chr(92)
    quoted = u2r_unity_yaml.unfold_yaml('  m_Name: "ab' + backslash + 'u30DC' + backslash + "\n    " + backslash + ' cd"\n  other: 1\n')
    untouched = "  - target: {fileID: 1, guid: 2,\n      type: 3}\n  list:\n  - one\n  - two\n  key:\n    nested: 1\n"
    return print_status_result(
        i18n.translate("tests.u2r_wrapped_strings"),
        curves[0]["path"].endswith("/Hair_root/Braid Short Cut_Avatar")
        and curves[1]["attribute"] == "blendShape.eye close very long name"
        and prefab_name == "Braid Short Cut with a long name of many words"
        and quoted == '  m_Name: "ab' + backslash + 'u30DC cd"\n  other: 1\n'
        and u2r_unity_yaml.unfold_yaml(untouched) == untouched,
        f"path={curves[0]['path']!r} attribute={curves[1]['attribute']!r} prefab={prefab_name!r} quoted={quoted!r}",
    )


def _binary_layout_checks(print_status_result) -> bool:
    import animator_pack_layer
    import u2r_morph_export

    asi_dir = COMMON_TOOLS_DIR.parent / "vtoon_asi" / "u2r"
    with tempfile.TemporaryDirectory() as tmp_text:
        pack_file = Path(tmp_text) / "clips.bin"
        animator_pack_layer.write_clip_binary_pack({"clip": {"blendshapes": [{"path": "Body", "shape": "wink", "keys": [[0.0, 100.0]]}]}}, pack_file)
        _magic, _version, _count, first_offset, second_offset = struct.unpack_from("<4sIIQQ", pack_file.read_bytes(), 0)
    # the table of contents comes first in the header: the ASI must read the two offsets in that order
    reader_ok = True
    reader_file = asi_dir / "u2r_animator_json.hpp"
    if reader_file.is_file():
        source = reader_file.read_text(encoding="utf-8")
        reader_ok = 0 <= source.find("reinterpret_cast<char*>(&tocOff)") < source.find("reinterpret_cast<char*>(&strTableOff)")
    blob = u2r_morph_export.encode_morph_file([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]], [("body.wink", 25.0, [1], [[0.5, 0.0, -0.5]])])
    version, vertex_count, shape_count = struct.unpack_from("<III", blob, 4)
    name_at = 16 + vertex_count * 12
    name_len = struct.unpack_from("<H", blob, name_at)[0]
    weight, moved = struct.unpack_from("<fI", blob, name_at + 2 + name_len)
    morph_ok = (
        blob[:4] == b"U2RM" and (version, vertex_count, shape_count) == (1, 2, 1)
        and blob[name_at + 2:name_at + 2 + name_len] == b"body.wink" and (weight, moved) == (25.0, 1)
        and len(blob) == name_at + 2 + name_len + 8 + 4 + 12
    )
    return print_status_result(
        i18n.translate("tests.u2r_binary_layouts"),
        first_offset < second_offset and reader_ok and morph_ok,
        f"offsets={first_offset},{second_offset} reader_order={reader_ok} morph={morph_ok}",
    )


_MESH_GUID = "0123456789abcdef0123456789abcdef"


def _renderer_object(number: int, name: str, active: int, father: int) -> str:
    return (
        f"--- !u!1 &{number}00\nGameObject:\n  m_Component:\n  - component: {{fileID: {number}01}}\n  m_Name: {name}\n"
        f"  m_TagString: Untagged\n  m_IsActive: {active}\n"
        f"--- !u!4 &{number}01\nTransform:\n  m_GameObject: {{fileID: {number}00}}\n  m_Children: []\n"
        f"  m_Father: {{fileID: {father}}}\n"
        f"--- !u!137 &{number}02\nSkinnedMeshRenderer:\n  m_GameObject: {{fileID: {number}00}}\n  m_Enabled: 1\n"
        f"  m_Materials: []\n  m_Mesh: {{fileID: 4300000, guid: {_MESH_GUID}, type: 3}}\n"
    )


class _FakeObject(dict):
    type = "MESH"

    def __init__(self, name: str) -> None:
        super().__init__()
        self.name = name
        self.data = None


def _object_toggle_checks(print_status_result) -> bool:
    import json

    import modular_avatar_helper
    import u2r_morph_export

    avatar = (
        "%YAML 1.1\n--- !u!1 &100\nGameObject:\n  m_Component:\n  - component: {fileID: 101}\n  m_Name: Avatar\n"
        "  m_IsActive: 1\n--- !u!4 &101\nTransform:\n  m_GameObject: {fileID: 100}\n"
        "  m_Children:\n  - {fileID: 201}\n  - {fileID: 301}\n  - {fileID: 401}\n  m_Father: {fileID: 0}\n"
        + _renderer_object(2, "Backpack", 1, 101) + _renderer_object(3, "Watch", 0, 101) + _renderer_object(4, "Spare", 0, 101)
    )
    bake = {"toggle_items": [
        {"renderer": "Props/Backpack", "orig_name": "Backpack", "mesh": "Backpack", "fbx": "Assets/Items.fbx", "visible": True,
         "toggles": [{"path": "Props", "hidden": False}, {"path": "Props/Backpack", "hidden": False}]},
        {"renderer": "Waist/Watch", "orig_name": "Watch", "mesh": "Watch", "fbx": "Assets/Items.fbx", "visible": False,
         "toggles": [{"path": "Waist/Watch", "hidden": True}]},
    ]}
    with tempfile.TemporaryDirectory() as tmp_text:
        assets = Path(tmp_text) / "Assets"
        assets.mkdir()
        (assets / "Items.fbx").write_bytes(b"")
        (assets / "Items.fbx.meta").write_text(f"fileFormatVersion: 2\nguid: {_MESH_GUID}\n", encoding="utf-8")
        (assets / "Avatar.prefab").write_text(avatar, encoding="utf-8")
        (Path(tmp_text) / "bake.json").write_text(json.dumps(bake), encoding="utf-8")
        items = u2r_morph_export.load_toggle_items(Path(tmp_text) / "bake.json")
        plain = modular_avatar_helper.build_modular_avatar_bake_plan(assets / "Avatar.prefab", assets_root=assets)
        toggled = modular_avatar_helper.build_modular_avatar_bake_plan(assets / "Avatar.prefab", assets_root=assets, toggle_items=items)
    tagged = {name: record["hidden"] for spec in toggled["fbx_instances"] for name, record in (spec.get("mesh_toggles") or {}).items()}
    plan_ok = (
        "Watch" in plain["disabled_meshes"] and "Watch" not in plain["active_meshes"]
        and "Watch" in toggled["active_meshes"] and "Watch" not in toggled["disabled_meshes"]
        and "Spare" in toggled["disabled_meshes"] and "Spare" not in toggled["active_meshes"]
        and tagged == {"Backpack": False, "Watch": True}
    )

    removed = []
    fake_bpy = type("Bpy", (), {})()
    fake_bpy.data = type("Data", (), {})()
    fake_bpy.data.objects = type("Objects", (), {"remove": lambda self, obj, do_unlink=True: removed.append(obj.name)})()
    hidden_spec = {"mesh_names": ["Watch"], "mesh_toggles": {"Watch": items[1]}}
    imported = [_FakeObject("Watch.001"), _FakeObject("Stray")]
    u2r_morph_export.tag_toggle_objects(fake_bpy, imported, hidden_spec)
    primary = [_FakeObject("Watch"), _FakeObject("Body")]
    u2r_morph_export.tag_toggle_objects(fake_bpy, primary, hidden_spec, keep_all=True)
    tags_ok = (
        removed == ["Stray"] and [obj.name for obj in imported] == ["Watch.001"] and len(primary) == 2
        and u2r_morph_export.loads_hidden(imported[0]) and u2r_morph_export.loads_hidden(primary[0])
        and not u2r_morph_export.loads_hidden(primary[1])
    )

    twin = dict(items[0], renderer="Other/Backpack", toggles=[{"path": "Other/Backpack", "hidden": False}])
    namesake_ok = (
        u2r_morph_export.match_bake_item([items[0], twin], "Backpack", ["Other"], "ITEMS") is twin
        and u2r_morph_export.match_bake_item([items[0], twin], "Backpack", ["Props"], "Items") is items[0]
    )
    # a model file placed in the scene as is has no renderer of its own: its hair must still answer the menu switch
    import blendshape_unity_yaml_layer
    hair = dict(items[0], mesh="Hair_Back", orig_name="Hair_Back", fbx="lazy_hair", renderer="Blue/Hair_Back")
    switches = u2r_morph_export.match_model_meshes([hair, items[0]], ["Hair_Back", "Backpack"], "Lazy_Hair", ["Blue"])
    state = {"active_meshes": [], "active_meshes_by_fbx": {}, "mesh_materials": {}, "active_mat_guids_set": set(),
             "explicit_disabled": set(), "fbx_instances": [], "attach_items": []}
    blendshape_unity_yaml_layer.register_model_prefab_instance_in_plan(
        Path("Lazy_Hair.fbx"), "scene_1", {"mesh_names": ["Hair_Back"]}, None, True, lambda *_args, **_kwargs: None, state, mesh_toggles=switches)
    namesake_ok = namesake_ok and switches == {"Hair_Back": hair} and state["fbx_instances"][0].get("mesh_toggles") == switches
    header = COMMON_TOOLS_DIR.parent / "vtoon_asi" / "u2r" / "u2r_morph_runtime.hpp"
    prefix_ok = not header.is_file() or f'"{u2r_morph_export.TOGGLE_PREFIX}"' in header.read_text(encoding="utf-8")
    import blendshape_helper

    class _FakePoint:
        def __init__(self, coords):
            self.co = type("Coord", (), {"values": coords, "__sub__": lambda self_coord, other_coord: type("Delta", (), {"length": abs(self_coord.values[0] - other_coord.values[0])})()})()

    shrink_mesh = type("BodyObj", (), {
        "name": "Body_base",
        "data": type("MeshData", (), {
            "vertices": [0, 1],
            "shape_keys": type("ShapeKeys", (), {
                "key_blocks": [
                    type("Basis", (), {"name": "Basis", "value": 0.0, "data": [_FakePoint((0.0,)), _FakePoint((0.0,))]}),
                    type("Shrink", (), {"name": "Shrink_Chest1", "value": 1.0, "data": [_FakePoint((0.1,)), _FakePoint((0.0,))]}),
                ]
            })(),
        })(),
    })()
    culled_static = blendshape_helper.collect_shape_deleted_vertex_rules(shrink_mesh, None, allow_manual_shrink=True)
    kept_toggled = blendshape_helper.collect_shape_deleted_vertex_rules(shrink_mesh, None, allow_manual_shrink=False)
    shrink_guard_ok = (culled_static["all_verts"] == {0}) and (not kept_toggled["all_verts"])
    return print_status_result(
        i18n.translate("tests.u2r_object_toggles"),
        plan_ok and tags_ok and namesake_ok and prefix_ok and shrink_guard_ok,
        f"plan={plan_ok} tagged={tagged} active={toggled['active_meshes']} disabled={toggled['disabled_meshes']} "
        f"tags={tags_ok} removed={removed} namesake={namesake_ok} prefix={prefix_ok} shrink_guard={shrink_guard_ok}",
    )


def _hidden_physbone_checks(print_status_result) -> bool:
    import physbone_helper

    def _chain(name: str, hidden: bool) -> dict:
        bones = [f"{name}_{step}" for step in range(3)]
        return {"root_bone": bones[0], "spoke_bones": bones, "all_descendants": [], "parent_bone": "SKEL_Head",
                "menu_hidden": hidden}

    visible = [_chain(f"hair{index}.back", False) for index in range(4)]
    alone = physbone_helper.pack_physbone_chains_to_gtav_budget(visible, max_custom_bones=8)
    mixed = physbone_helper.pack_physbone_chains_to_gtav_budget(visible + [_chain("braid.back", True)], max_custom_bones=8)
    borrowed = mixed["bone_mapping"].get("braid.back_2", "")
    return print_status_result(
        i18n.translate("tests.u2r_hidden_physbones"),
        mixed["custom_bones"] == alone["custom_bones"] and borrowed in mixed["custom_bones"]
        and all(mixed["bone_mapping"][key] == value for key, value in alone["bone_mapping"].items()),
        f"alone={alone['custom_bones']} mixed={mixed['custom_bones']} borrowed={borrowed!r}",
    )


def _loop_motion_checks(print_status_result) -> bool:
    import math

    from pathlib import Path

    import u2r_loop_motion

    # a quarter turn about Unity's up axis, around the accessory's own centre (0, 2, 0)
    half = math.sin(math.pi / 4.0)
    sample = [0.0, half, 0.0, half, 0.0, 0.0, 0.0]
    scale, offset = 2.0, [0.5, 0.0, -1.0]
    move = u2r_loop_motion.to_game_move(sample, scale, offset)
    # point 0.1 to the avatar's right (-x in the ped): it must turn towards the back (+y) and keep its height
    centre = [offset[0], offset[1], offset[2] + scale * 2.0]
    turned = u2r_loop_motion.rotate(move[:4], [centre[0] - 0.1, centre[1], centre[2]])
    result = [turned[axis] + move[4 + axis] for axis in range(3)]
    blob = u2r_loop_motion.encode_tracks([{"period": 6.0, "samples": move, "ids": [3], "weights": [0.5]}])
    passed = (
        all(abs(result[axis] - expected) < 1e-5 for axis, expected in enumerate((centre[0], centre[1] + 0.1, centre[2])))
        and u2r_loop_motion.to_game_axes((1.0, 2.0, 3.0)) == [-1.0, -3.0, 2.0]
        and blob[:4] == b"LOOP" and struct.unpack_from("<IfI", blob, 4) == (1, 6.0, 1)
        and len(blob) == 4 + 4 + 8 + 28 + 4 + 4 + 4
    )
    asi = Path(__file__).resolve().parent.parent / "vtoon_asi" / "u2r"
    runtime = (asi / "u2r_morph_runtime.hpp").read_text(encoding="utf-8")
    binding = (asi / "u2r_loop_motion.hpp").read_text(encoding="utf-8")
    # a buffer repeats vertex ids along seams: every copy is bound, never one slot per id
    copies = "U2RBindLoops" in runtime and "next[static_cast<size_t>(vertex)]" in binding
    return (
        print_status_result(i18n.translate("tests.u2r_loop_centre"), passed, f"result={result}")
        & print_status_result(i18n.translate("tests.u2r_loop_seams"), copies)
    )


def _boneless_skin_checks(print_status_result) -> bool:
    import tempfile
    from pathlib import Path

    import modular_avatar_yaml_layer

    def renderer(fid: int, owner: int, bones: str, root: int) -> str:
        return "\n".join((
            f"--- !u!137 &{fid}",
            "SkinnedMeshRenderer:",
            f"  m_GameObject: {{fileID: {owner}}}",
            "  m_Enabled: 1",
            "  m_Mesh: {fileID: 1, guid: 0123456789abcdef0123456789abcdef, type: 3}",
            f"  m_Bones:{bones}",
            f"  m_RootBone: {{fileID: {root}}}",
            "",
        ))

    listed_bones = "\n".join(("", "  - {fileID: 99}"))
    text = "\n".join(("%YAML 1.1", renderer(11, 1, " []", 0) + renderer(22, 2, listed_bones, 99)))
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "boneless.prefab"
        path.write_text(text, encoding="utf-8")
        renderers = modular_avatar_yaml_layer.parse_unity_yaml_with_ma(path)["renderers"]
    classes = {key: value["class_id"] for key, value in renderers.items()}
    passed = classes == {"1": "23", "2": "137"}
    return print_status_result(i18n.translate("tests.u2r_boneless_skin"), passed, f"classes={classes}")


def _comma_bone_name_checks(print_status_result) -> bool:
    import physbone_cfg_ini_layer as layer

    names = ["F,Twin.L", "F,Twin.L.001", "Plain Bone", "a, b"]
    text = layer.join_bone_names(names)
    back = layer.split_bone_names(text)
    passed = back == names and layer.split_bone_names("one, two") == ["one", "two"]
    return print_status_result(i18n.translate("tests.u2r_comma_bones"), passed, f"back={back}")


def _loose_vertex_checks(print_status_result) -> bool:
    import u2r_loose_verts

    coords = [(0.1, 0.0, -0.84), (0.1, 0.0, 0.0), (0.1, 0.01, -0.84), (-0.1, 0.0, -0.84)]
    weighted = {0: {"SKEL_L_Foot": 1.0}, 1: {"SKEL_Pelvis": 1.0}, 3: {"SKEL_R_Foot": 1.0}}
    got = u2r_loose_verts.borrow_weights(coords, [2], weighted)
    passed = got == {2: {"SKEL_L_Foot": 1.0}} and u2r_loose_verts.borrow_weights(coords, [2], {}) == {}
    return print_status_result(i18n.translate("tests.u2r_loose_vertex"), passed, f"got={got}")


def _world_immobile_checks(print_status_result) -> bool:
    from pathlib import Path

    scripts = Path(__file__).resolve().parent.parent
    writer = (scripts / "common_tools" / "physbone_cfg_ini_layer.py").read_text(encoding="utf-8")
    reader = (scripts / "physbones_asi" / "gtav_physbones_config.hpp").read_text(encoding="utf-8")
    solver = (scripts / "physbones_asi" / "gtav_physbones_solver.hpp").read_text(encoding="utf-8")
    passed = "immobile_type = " in writer and 'key == "immobile_type"' in reader and "chain.immobileType == 1" in solver
    return print_status_result(i18n.translate("tests.u2r_world_immobile"), passed)


def _collision_angle_checks(print_status_result) -> bool:
    from pathlib import Path

    scripts = Path(__file__).resolve().parent.parent
    solver = (scripts / "physbones_asi" / "gtav_physbones_solver.hpp").read_text(encoding="utf-8")
    start = solver.find("CollideChain(chain, colliders, colliderCount, pushed, node_count)")
    end = solver.find("chain.prevStepOffset = chain.curStepOffset", start)
    block = solver[start:end] if 0 <= start < end else ""
    # the colliders must see the drawn lengths, not the shrunk lengths of head chains
    setup = solver[solver.rfind("VRCPhysBoneCollider", 0, start):start] if start >= 0 else ""
    passed = ("chain.segLengths[idx - 1]" in setup and "chain.limitType > 0" in block and "std::acos(" in block and "limParentRot" in block
              and "stepRotOut[idx] = limParentRot" in block
              and "VecSub(collided[idx + 1], collided[idx])" in block)
    return print_status_result(i18n.translate("tests.u2r_collision_keeps_angle"), passed)


def _hair_chain_checks(print_status_result) -> bool:
    import tempfile
    from pathlib import Path
    from types import SimpleNamespace

    import physbone_cfg_ini_layer as layer
    import u2r_chain_joints

    root = SimpleNamespace(name="F,Twin.L", parent=None)
    middle = SimpleNamespace(name="F,Twin.L.001", parent=root)
    tip = SimpleNamespace(name="F,Twin.L.002", parent=middle)
    bones = {item.name.lower(): item for item in (root, middle, tip)}
    steps = u2r_chain_joints.count_joints(bones, "F,Twin.L", "F,Twin.L 2")
    unrelated = u2r_chain_joints.count_joints(bones, "F,Twin.L.002", "F,Twin.L")
    node = {"tag": 1, "local_rot": (0.0, 0.0, 0.0, 1.0), "local_pos": (0.0, 0.4, 0.0)}
    record = {"name": "PB_Strand", "model": "player_two", "parent_bone_tag": 31086,
              "config": {"immobile": 0.9, "immobile_type": 1},
              "bones": [dict(node, name="PB_Strand_0", joints=steps), dict(node, name="PB_Strand_1")]}
    with tempfile.TemporaryDirectory() as folder:
        ini_path = Path(folder) / "GTAVPhysBones.ini"
        layer.export_physbone_asi_ini(ini_path, [record], target_ped_model="all")
        again = layer._load_ini_chain_records(ini_path)[0]
    kept = (again["config"].get("immobile_type"), again["bones"][0].get("joints"))
    passed = steps == 2 and unrelated == 1 and kept == (1, 2)
    result = print_status_result(
        i18n.translate("tests.u2r_install_keeps_others"), passed, f"steps={steps} kept={kept}")

    scripts = Path(__file__).resolve().parent.parent
    head = (scripts / "physbones_asi" / "u2r_head_chain.hpp").read_text(encoding="utf-8")
    solver = (scripts / "physbones_asi" / "gtav_physbones_solver.hpp").read_text(encoding="utf-8")
    builder = (scripts / "common_tools" / "universal_gtav_builder.py").read_text(encoding="utf-8")
    scoped = "chain.parentBoneTag == kSkelHeadTag || chain.parentBoneTag == kU2RNeckTag" in head
    passed = (scoped and "onHead ? U2RCarriedShift(" in solver and "U2RShrinkPose(" in solver
              and "u2r_chain_joints.count_joints(" in builder)
    result &= print_status_result(
        i18n.translate("tests.u2r_hair_trails"), passed)
    compiler = (scripts / "physbones_asi" / "build_physbones_asi.py").read_text(encoding="utf-8")
    return result & print_status_result(
        i18n.translate("tests.u2r_dll_keeps_chains"),
        "if not dest_ini.is_file():" in compiler)


def _morph_position_key_checks(print_status_result) -> bool:
    from pathlib import Path

    header = Path(__file__).resolve().parent.parent / "vtoon_asi" / "u2r" / "u2r_morph_runtime.hpp"
    if not header.is_file():
        return True
    source = header.read_text(encoding="utf-8")
    key_body = source[source.index("inline uint64_t U2RMorphPosKey"):source.index("inline bool U2RFindVertex")]
    # one shared key for every far position made map buffers pass as a hidden part of an avatar and disappear
    passed = "< 10.0f" not in key_body and "<< 21" not in key_body and "if (!key) continue;" in source
    return print_status_result(i18n.translate("tests.u2r_morph_far_buffers"), passed)


def _prop_rig_checks(print_status_result) -> bool:
    import modular_avatar_yaml_layer as yaml_layer

    def _rows(scale_x: float, scale_y: float, scale_z: float) -> list:
        return [[scale_x, 0.0, 0.0, 0.0], [0.0, scale_y, 0.0, 0.0], [0.0, 0.0, scale_z, 0.0], [0.0, 0.0, 0.0, 1.0]]

    broken = yaml_layer.scene_bone_stretch_broken
    model = _rows(1.0, 1.0, 1.0)
    damaged = all(broken(_rows(*scales), model) for scales in ((60.0, 74.0, 0.4), (0.7, 0.3, -104.0), (2.35, 1.6, 0.39)))
    usable = not any(broken(_rows(*scales), model) for scales in (
        (1.0, 1.0, 1.0), (1.4, 1.1, 1.1), (0.0, 0.0, 0.0), (3.0, 3.0, 3.0), (1.0, 0.68, 1.47), (-1.0, 1.0, 1.0)))
    usable = usable and not broken(_rows(0.9, 0.9, 0.9), _rows(0.01, 0.01, 0.01), outfit_scale=90.0)
    # a second FBX in another unit (a hairstyle 100x smaller) is enlarged as a whole: not damage, but one odd bone still is
    typical = yaml_layer.typical_scene_stretch
    unit = _rows(0.01, 0.01, 0.01)
    whole = typical([(_rows(1.0, 1.0, 1.0), unit)] * 9 + [(_rows(0.0, 0.0, 0.0), unit)])
    usable = usable and abs(whole - 100.0) < 1e-6 and not broken(_rows(1.0, 1.0, 1.0), unit, whole)
    damaged = damaged and broken(_rows(0.7, 0.3, -104.0), unit, whole)
    mixed = [(_rows(*scales), model) for scales in ((60.0, 74.0, 0.4), (1.0, 1.0, 1.0), (2.35, 1.6, 0.39))]
    usable = usable and typical(mixed, 1.0) == 1.0
    result = print_status_result(i18n.translate("tests.u2r_prop_scale"), damaged and usable)
    doc_data = {"go_to_tr": {"prop": "10"}, "bone_proxies": [{"go_fid": "prop", "enabled": True, "bone_reference": 18}]}
    transforms = {"12": {"father_tr": "11"}, "11": {"father_tr": "10"}, "10": {"father_tr": "0"}, "20": {"father_tr": "0"}}
    above = yaml_layer.bone_proxy_target_above
    passed = above(doc_data, transforms, "12") == yaml_layer.HUMAN_BODY_BONES[18][0] and above(doc_data, transforms, "20") == ""
    return result & print_status_result(i18n.translate("tests.u2r_prop_proxy"), passed)


def _particle_checks(print_status_result) -> bool:
    import json
    import math
    import tempfile
    from pathlib import Path

    import numpy
    import u2r_particle_export as export

    # a mirrored rotation (Unity is left-handed) must come back from two finger joints, whatever the bone axes are
    turn = math.radians(37.0)
    spun = numpy.array([[math.cos(turn), -math.sin(turn), 0.0], [math.sin(turn), math.cos(turn), 0.0], [0.0, 0.0, 1.0]])
    truth = spun @ numpy.diag([-1.0, 1.0, 1.0])
    joints = {"Palm_X": (0.1, 0.2, 1.0)}
    local = {"Index_X": (0.02, 0.09, 0.01), "Thumb_X": (-0.03, 0.03, 0.02)}
    for name, point in local.items():
        joints[name] = tuple(numpy.array(joints["Palm_X"]) + truth @ (numpy.array(point) * 2.0))
    fit = export.fit_mirrored_rotation(list(local.values()), [numpy.array(joints[name]) - joints["Palm_X"] for name in local])
    passed = fit is not None and numpy.allclose(fit[0], truth, atol=1e-6) and abs(fit[1] - 2.0) < 1e-6
    passed = passed and export.fit_mirrored_rotation([(0.0, 1.0, 0.0), (0.0, 2.0, 0.0)], [(1.0, 0.0, 0.0), (2.0, 0.0, 0.0)]) is None
    result = print_status_result(i18n.translate("tests.u2r_fx_orientation"), bool(passed))

    def _point(values) -> dict:
        return dict(zip("xyz", values))

    item = {
        "path": "Armature/Palm_X/Spark", "anchor": "Palm_X", "human_bone": "RightHand", "chain_active": [False, True],
        "joint_names": list(local), "joint_points": [_point(point) for point in local.values()],
        "position": _point((0.0, 0.5, 0.0)), "forward": _point((0.0, 0.0, 1.0)), "upward": _point((0.0, 1.0, 0.0)),
        "speed": {"x": 1.0, "y": 3.0}, "size": {"x": 0.1, "y": 0.2}, "render_mode": 4, "mesh_extent": 0.5,
    }
    child = dict(item, path="Armature/Palm_X/Spark/Burst", parent_system=item["path"], parent_trigger=2, render_mode=0)
    matrix = numpy.eye(4)
    matrix[:3, :3] = spun
    matrix[:3, 3] = (0.5, 0.0, 1.0)
    placed = export.place_emitters([item, child], joints.get, {"SKEL_R_Hand": (matrix, 57005)}, 1.5, 0.25)
    world = (numpy.array(joints["Palm_X"]) + truth @ (numpy.array((0.0, 0.5, 0.0)) * 2.0)) * 1.5
    world[2] += 0.25
    passed = len(placed) == 2 and placed[0]["bone_tag"] == 57005 and placed[0]["parent"] == -1 and placed[1]["parent"] == 0
    passed = passed and numpy.allclose(matrix[:3, :3] @ placed[0]["position"] + matrix[:3, 3], world, atol=1e-4)
    passed = passed and numpy.allclose(placed[0]["speed"], (3.0, 9.0)) and numpy.allclose(placed[0]["size"], (0.15, 0.3))
    passed = passed and numpy.allclose(placed[1]["size"], (0.3, 0.6)) and placed[0]["speed_limit"] == -1.0
    passed = passed and export.gta_bone_for_human("LeftIndexDistal") == "SKEL_L_Finger12" and export.gta_bone_for_human("Head") == "SKEL_Head"
    result &= print_status_result(i18n.translate("tests.u2r_fx_scale"), bool(passed))
    running = dict(item, path="Armature/Palm_X/Always", chain_active=[True, True])
    orphan = dict(item, path="Armature/Palm_X/Always/Drop", parent_system=running["path"])
    kept = export.place_emitters([running, orphan, dict(orphan, path="Armature/Palm_X/Always/Drop/Mist", parent_system=orphan["path"]),
                                  item], joints.get, {"SKEL_R_Hand": (matrix, 57005)}, 1.0, 0.0)
    passed = [row["path"] for row in kept] == [item["path"]]
    source = (Path(__file__).resolve().parents[2] / "unity_plugin" / "Assets" / "VRCAvatar2GTAV" / "Editor" / "U2RParticleExport.cs")
    passed = passed and (not source.is_file() or "!StartsSwitchedOff(system.transform" in source.read_text(encoding="utf-8"))
    result &= print_status_result(i18n.translate("tests.u2r_fx_running"), bool(passed))

    with tempfile.TemporaryDirectory() as folder:
        bundle = Path(folder)
        source = bundle / "spark.tga"
        source.write_bytes(b"tga")
        (bundle / "u2r_particle_7.png").write_bytes(b"old")
        export.write_particle_bundle(None, [dict(placed[0], texture=str(source)), dict(placed[1], texture=str(source))], bundle,
                                     convert=lambda _bpy, _from, target, _gray, _cut, _mesh: target.write_bytes(b"png") > 0)
        rows = json.loads((bundle / export.PARTICLE_FILE_NAME).read_text(encoding="utf-8"))["emitters"]
        passed = [row["texture"] for row in rows] == ["u2r_particle_0.png", "u2r_particle_1.png"]  # mesh card and billboard
        passed = passed and not (bundle / "u2r_particle_7.png").exists()
        export.write_particle_bundle(None, [], bundle)
        passed = passed and not (bundle / export.PARTICLE_FILE_NAME).exists() and not list(bundle.glob("u2r_particle_*.png"))
    deploy = (Path(__file__).resolve().parent / "repack_and_deploy_everything.py").read_text(encoding="utf-8")
    passed = passed and '"u2r_particles.json"' in deploy and 'glob("u2r_particle_*.png")' in deploy
    result &= print_status_result(i18n.translate("tests.u2r_fx_files"), bool(passed))
    black_and_white = [0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.6, 0.6, 0.6, 1.0]
    cut = export.shape_alpha(black_and_white, True, 0.7).reshape(-1, 4)[:, 3]
    soft = export.shape_alpha(black_and_white, True, -1.0).reshape(-1, 4)[:, 3]
    passed = list(cut) == [0.0, 1.0, 0.0] and numpy.allclose(soft, (0.0, 1.0, 0.6))
    passed = passed and list(export.shape_alpha(black_and_white, False, -1.0)) == [numpy.float32(value) for value in black_and_white]
    result &= print_status_result(i18n.translate("tests.u2r_fx_cutout"), bool(passed))
    card = export.round_alpha([0.0, 0.0, 0.0, 1.0] * 64, 8, 8).reshape(8, 8, 4)[:, :, 3]
    holed = [0.0, 0.0, 0.0, 1.0] * 63 + [0.0, 0.0, 0.0, 0.0]
    passed = card[0, 0] == 0.0 and card[4, 4] == 1.0 and list(export.round_alpha(holed, 8, 8)) == holed
    result &= print_status_result(i18n.translate("tests.u2r_fx_mesh_square"), bool(passed))
    runtime = (Path(__file__).resolve().parents[1] / "vtoon_asi" / "u2r" / "u2r_animator_runtime.hpp")
    passed = not runtime.is_file() or "anyTrans.hasExitTime && normTime < anyTrans.exitTime" in runtime.read_text(encoding="utf-8")
    result &= print_status_result(i18n.translate("tests.u2r_any_state_exit"), bool(passed))
    curves = runtime.with_name("u2r_animator_json.hpp")
    passed = not curves.is_file() or "!std::isfinite(leftKey.outSlope) || !std::isfinite(rightKey.inSlope)" in curves.read_text(encoding="utf-8")
    return result & print_status_result(i18n.translate("tests.u2r_stepped_keys"), bool(passed))


def _humanoid_finger_checks(print_status_result) -> bool:
    import tempfile
    import hand_skeleton_helper as hands

    meta = ("    human:\n    - boneName: ProximalThumb_L\n      humanName: Left Thumb Proximal\n      limit:\n"
            "        modified: 0\n    - boneName: 'Hand L'\n      humanName: LeftHand\n      limit:\n")
    with tempfile.TemporaryDirectory() as temp_dir:
        fbx_path = Path(temp_dir) / "avatar.fbx"
        Path(f"{fbx_path}.meta").write_text(meta, encoding="utf-8")
        names = hands.load_unity_humanoid_names(fbx_path)
        missing = hands.load_unity_humanoid_names(Path(temp_dir) / "other.fbx")
    pose_bones = {"ProximalThumb_L": "thumb", "Hand L": "hand"}
    candidates = hands.VRC_ARM_HAND_BONE_CANDIDATES
    found = [hands.match_source_bone(pose_bones, candidates[key], {}, str.lower, names)
             for key in ("SKEL_L_Finger00", "SKEL_L_Hand", "SKEL_L_Finger10")]
    passed = found == ["thumb", "hand", None] and missing == {}
    return print_status_result(i18n.translate("tests.u2r_humanoid_fingers"), passed)


def _ownerless_chain_checks(print_status_result) -> bool:
    asi_dir = Path(__file__).resolve().parent.parent / "physbones_asi"
    if not asi_dir.is_dir():
        return True
    config = (asi_dir / "gtav_physbones_config.hpp").read_text(encoding="utf-8")
    plugin = (asi_dir / "gtav_physbones.cpp").read_text(encoding="utf-8")
    passed = ("ownTags.count(bone_node.tag) == 0" in config
              and "slot.chains = SelectChainsForModel(g_cfg.chains, slot.modelHash);" in plugin)
    return print_status_result(i18n.translate("tests.u2r_ownerless_chains"), passed)


def _hanging_chain_checks(print_status_result) -> bool:
    from physbone_branch_layer import nest_hanging_chains

    chains = {key: {"chain_bones": [f"PB_{key}_0", f"PB_{key}_1"], "parent_bone": "SKEL_Pelvis"} for key in ("leaf", "tail", "mix")}
    bone_map = {"leaf": "PB_leaf_0", "tail": "PB_tail_0", "tail.001": "PB_tail_1", "mix": "PB_mix_0", "mix2": "PB_mix_0"}
    records = [
        {"spoke_bones": ["Leaf"], "ancestor_bones": ["Tail.001", "Tail", "Hips"]},
        {"spoke_bones": ["Tail"], "ancestor_bones": ["Hips"]},
        # two strands packed together but hanging from different bones stay on the skeleton
        {"spoke_bones": ["Mix"], "ancestor_bones": ["Tail", "Hips"]},
        {"spoke_bones": ["Mix2"], "ancestor_bones": ["Hips"]},
    ]
    out = nest_hanging_chains(chains, bone_map, records, {"hips"}, len)
    passed = (list(out) == ["tail", "leaf", "mix"]
              and out["leaf"]["parent_bone"] == "PB_tail_1" and out["leaf"]["parent_bone_tag"] == len("PB_tail_1")
              and out["mix"]["parent_bone"] == "SKEL_Pelvis" and out["tail"]["parent_bone"] == "SKEL_Pelvis")
    return print_status_result(i18n.translate("tests.u2r_hanging_chains"), passed)


def _overlay_hidden_checks(print_status_result) -> bool:
    source = Path(__file__).resolve().parent.parent / "vtoon_asi" / "vtoon_overlay_hlsl.hpp"
    if not source.is_file():
        return True
    text = source.read_text(encoding="utf-8")
    passed = "if (hasStencilTex && (stencilVal & 7u) != 1u" in text
    return print_status_result(i18n.translate("tests.vtoon_hidden_behind"), passed)


def _npc_loop_checks(print_status_result) -> bool:
    from u2r_loop_motion import is_loops_only

    bake = {"ndmf_bake": "bake.json"}
    passed = (is_loops_only({"export": False, "layer_overrides": bake})
              and not is_loops_only({"export": True, "layer_overrides": bake})
              and not is_loops_only({"layer_overrides": bake})
              and not is_loops_only({"export": False, "layer_overrides": {**bake, "fx": "a.controller"}}))
    runtime = Path(__file__).resolve().parent.parent / "vtoon_asi" / "u2r" / "u2r_morph_runtime.hpp"
    if runtime.is_file():
        passed = passed and "its looping accessories keep moving" in runtime.read_text(encoding="utf-8")
    passed = passed and _npc_bundle_swap_check()
    return print_status_result(i18n.translate("tests.u2r_npc_loops"), passed)


def _npc_bundle_swap_check() -> bool:
    import tempfile

    import repack_and_deploy_everything as deploy

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "src_empty").mkdir()
        (root / "dst_old").mkdir()
        (root / "dst_old" / "animator_manifest.json").write_text("{}", encoding="utf-8")
        removed = not deploy._sync_npc_animator_bundle(root / "src_empty", root / "dst_old") and not (root / "dst_old").exists()
        (root / "src_loop").mkdir()
        (root / "src_loop" / "u2r_morph.bin").write_bytes(b"loop")
        kept = deploy._sync_npc_animator_bundle(root / "src_loop", root / "dst_new") and (root / "dst_new" / "u2r_morph.bin").is_file()
        missing = not deploy._sync_npc_animator_bundle(root / "no_such_folder", root / "dst_none")
    return removed and kept and missing


def _ndmf_dependency_checks(print_status_result) -> bool:
    import json
    import tempfile

    import u2r_ndmf_dependencies as deps

    def project(root: Path, packages: tuple = (), assets: tuple = (), manifest: tuple = ()) -> Path:
        (root / "Assets" / "Tools").mkdir(parents=True)
        (root / "Packages").mkdir()
        for name in packages:
            (root / "Packages" / name).mkdir()
        for name in assets:
            folder = root / "Assets" / "Tools" / name
            folder.mkdir()
            (folder / "package.json").write_text(json.dumps({"name": name}), encoding="utf-8")
        (root / "Packages" / "manifest.json").write_text(json.dumps({"dependencies": {pkg_name: "1.0.0" for pkg_name in manifest}}), encoding="utf-8")
        return root

    both = deps.REQUIRED_PACKAGES
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        in_packages = project(base / "pk", packages=both)
        in_assets = project(base / "as", assets=both)
        mixed = project(base / "mx", packages=(both[0],), assets=(both[1],))
        listed = project(base / "ls", manifest=both)
        bare = project(base / "bare")
        scene = base / "bare" / "Assets" / "Avatar.unity"
        scene.write_text("%YAML 1.1", encoding="utf-8")
        archives = [base / ("avatar" + suffix) for suffix in (".zip", ".7z", ".rar", ".unitypackage", ".tar.gz")]
        for archive in archives:
            archive.write_bytes(b"x")
        found = (
            not deps.missing_packages(in_packages) and not deps.missing_packages(in_assets)
            and not deps.missing_packages(mixed) and not deps.missing_packages(listed)
            and deps.locate_package(in_packages, both[0]) == deps.LOCATION_PACKAGES
            and deps.locate_package(in_assets, both[0]) == deps.LOCATION_ASSETS
            and deps.missing_packages(bare) == list(both)
        )
        refused = False
        try:
            deps.require_dependencies(scene, bare, "pt")
        except deps.U2RDependencyError as error:
            refused = both[0] in str(error) and "Faltando" in str(error)
        skipped = all(deps.require_dependencies(archive, bare, "en") is None for archive in archives)
        installed_ok = deps.require_dependencies(scene, in_assets, "en") is None
    detail = f"found={found} refused={refused} compressed_skipped={skipped} installed_ok={installed_ok}"
    return print_status_result(i18n.translate("tests.u2r_ndmf_dependencies"), found and refused and skipped and installed_ok, detail)


def _vtoon_id_range_checks(print_status_result) -> bool:
    import numpy
    from PIL import Image

    import npc_registry_helper
    import vtoon_profile_helper as helper

    def block_compressed(image: Image.Image) -> Image.Image:
        # BC1/BC3 keep 5 bits of red and blue and 6 of green, and expand them back
        arr = numpy.array(image, dtype=numpy.uint8)
        for channel, bits in ((0, 5), (1, 6), (2, 5)):
            shift = 8 - bits
            top = arr[..., channel] >> shift
            arr[..., channel] = (top << shift) | (top >> (bits - shift if bits - shift > 0 else 0))
        return Image.fromarray(arr, mode="RGBA")

    blank = Image.new("RGBA", (64, 64), (90, 100, 110, 255))
    ids = range(1, helper.MAX_VTOON_CHAR_ID + 1)
    plain = all(helper.decode_vtoon_watermark_block(helper.stamp_vtoon_watermark_block(blank, ident)) == ident for ident in ids)
    packed = all(
        helper.decode_vtoon_watermark_block(block_compressed(helper.stamp_vtoon_watermark_block(blank, ident))) == ident for ident in ids
    )
    # a texture stamped before the range grew (id 1..15: blue 16) still reads the same
    legacy = all(
        helper.decode_vtoon_watermark_block(_legacy_stamp(blank, ident)) == ident for ident in range(1, 16)
    )
    rejects = all(_raises(lambda ident=ident: helper.stamp_vtoon_watermark_block(blank, ident)) for ident in (0, helper.MAX_VTOON_CHAR_ID + 1))
    capacity = npc_registry_helper.LAST_NPC_VTOON_ID == helper.MAX_VTOON_CHAR_ID
    detail = f"plain={plain} packed={packed} legacy={legacy} rejects={rejects} capacity={capacity}"
    return print_status_result(i18n.translate("tests.u2r_vtoon_id_range"), plain and packed and legacy and rejects and capacity, detail)


def _scene_picker_checks(print_status_result) -> bool:
    editor = Path(__file__).resolve().parents[2] / "unity_plugin" / "Assets" / "VRCAvatar2GTAV" / "Editor"
    if not editor.is_dir():
        return print_status_result(i18n.translate("tests.u2r_scene_picker"), True, "no Unity plugin folder in this checkout")
    resolver = (editor / "Vrc2GtavAvatarResolver.cs").read_text(encoding="utf-8")
    window = (editor / "Vrc2GtavExporterWindow.cs").read_text(encoding="utf-8")
    loc = (editor / "Vrc2GtavLocalization.cs").read_text(encoding="utf-8")
    keys = ("scene_pick_title", "scene_pick_header", "scene_pick_filter", "scene_pick_empty", "scene_pick_pending", "scene_pick_button")
    keys_ok = all(f'["avatar.{key}"]' in loc for key in keys)
    # a scene file never reaches the builder without an avatar name: invalid until picked, picked in a Unity window
    blocked = "NeedsAvatarChoice" in resolver and "&& !NeedsAvatarChoice" in resolver
    picker = "class U2RSceneAvatarPickerWindow : EditorWindow" in resolver and "AvatarChosen = true" in resolver
    wired = "U2RSceneAvatarPickerWindow.ShowOnce(" in window and "scene_pick_pending" in window
    # the file-stem name is only given to compressed archives and folders now, never to a scene file
    name_empty = resolver.count("AvatarName = Path.GetFileNameWithoutExtension(fullPath),") == 1
    detail = f"keys={keys_ok} blocked={blocked} picker={picker} wired={wired} name_empty={name_empty}"
    return print_status_result(i18n.translate("tests.u2r_scene_picker"), keys_ok and blocked and picker and wired and name_empty, detail)


def _radial_menu_feel_checks(print_status_result) -> bool:
    repo = Path(__file__).resolve().parents[2]
    menu_file = repo / "scripts" / "vtoon_asi" / "u2r" / "u2r_radial_menu.hpp"
    if not menu_file.is_file():
        return print_status_result(i18n.translate("tests.u2r_radial_feel"), True, "no ASI sources in this checkout")
    menu = menu_file.read_text(encoding="utf-8")
    keys = ("wheel_slow_motion_enabled", "wheel_slow_motion_toggle_keys", "mouse_smoothing_ms", "hover_hysteresis_deg")
    # each option is written into the default file, read back, and used: slow motion off means the normal time scale
    in_code = all(menu.count(key) >= 2 for key in keys)
    slow_gate = "slowMotionLive_ ? bindings_.slowMotionScale : 1.0f" in menu and "CurrentTimeScale() const { return IsOpen() && slowMotionLive_" in menu
    smoothing = "std::exp(-dtMs / bindings_.mouseSmoothingMs)" in menu and "hoverHysteresisDeg" in menu
    guides = all(
        all(key in (repo / "docs" / guide).read_text(encoding="utf-8") for key in keys)
        for guide in ("ANIMATOR_CONTROLS_GUIDE.md", "ANIMATOR_CONTROLS_GUIDE.pt-BR.md", "ANIMATOR_CONTROLS_GUIDE.ja.md")
    )
    # the stick axes follow the mouse on keyboard and mouse, so they only set the pointer for a gamepad in use
    stick_gate = "!usingKeyboardMouse" in menu and "0xA571D46727E2B718ull" in menu
    # the slow-motion key is shown with the other button hints, in a bigger font, and redraws when it flips
    overlay_file = menu_file.with_name("u2r_radial_overlay.hpp")
    overlay = overlay_file.read_text(encoding="utf-8")
    hints = "slowMotionHint" in overlay and "CreateFontW(40, 0," in overlay and "snapData.slowMotionHint + " in overlay and "slowMotionHint = VkLabel(" in menu
    # the default gamepad combo is L1 + D-pad down, in the code, the written file, the guides and the manuals
    combo = (
        "padComboButtons = {37}" in menu
        and "padComboTrigger = 19" in menu
        and 'gamepad_combo_buttons\\": [\\"L1\\"]' in menu
        and 'gamepad_combo_trigger\\": \\"DPAD_DOWN\\"' in menu
        and all(
            '"gamepad_combo_trigger": "DPAD_DOWN"' in (repo / "docs" / guide).read_text(encoding="utf-8")
            for guide in ("ANIMATOR_CONTROLS_GUIDE.md", "ANIMATOR_CONTROLS_GUIDE.pt-BR.md", "ANIMATOR_CONTROLS_GUIDE.ja.md")
        )
    )
    manuals = all(
        (repo / "docs" / manual).is_file()
        and all(key in (repo / "docs" / manual).read_text(encoding="utf-8") for key in ("F8", "DPAD_DOWN", "mouse_smoothing_ms"))
        for manual in ("EXPRESSION_MENU_MANUAL.txt", "EXPRESSION_MENU_MANUAL.pt-BR.txt", "EXPRESSION_MENU_MANUAL.ja.txt")
    )
    guides = guides and all(
        f"EXPRESSION_MENU_MANUAL{suffix}.txt" in (repo / "docs" / guide).read_text(encoding="utf-8")
        for suffix, guide in ((".pt-BR", "ANIMATOR_CONTROLS_GUIDE.pt-BR.md"), (".ja", "ANIMATOR_CONTROLS_GUIDE.ja.md"), ("", "ANIMATOR_CONTROLS_GUIDE.md"))
    )
    # the wheel colour follows the character (blue / green / orange) in the screen tint, the geometry and the labels
    palette = (
        "hud_def_desat_Michael" in menu and "hud_def_desat_Trevor" in menu and "PaletteForActivePed().timecycle" in menu
        and "wheel_color_follows_character" in menu
        and "const float* acc = snapData.accent;" in overlay and "tone(0.45f)" in overlay and "RGB(175, 255, 198)" not in overlay
        and all(
            "wheel_color_follows_character" in (repo / "docs" / guide).read_text(encoding="utf-8")
            for guide in ("ANIMATOR_CONTROLS_GUIDE.md", "ANIMATOR_CONTROLS_GUIDE.pt-BR.md", "ANIMATOR_CONTROLS_GUIDE.ja.md")
        )
    )
    # a missing or misspelled gamepad button keeps the default (never control 0); the character wheel and the bound
    # buttons are blocked while the wheel is open; closing undoes only what the wheel changed
    pad_safety = (
        'tok.find_first_not_of("0123456789")' in menu
        and "{1, 2, 16, 17, 19, 24, 25, 37, 68, 69, 140, 141, 257}" in menu
        and "bindings_.padConfirmButton, true" in menu
        and "padComboHeld" in menu
        and "appliedTimeScale_" in menu and "appliedTint_" in menu
        and "natives.Call(kNativeSetTimeScale, 1.0f);\n        natives.Call(kNativeClearTimecycle);" not in menu.replace("\r\n", "\n")
    )
    detail = f"in_code={in_code} slow_gate={slow_gate} smoothing={smoothing} guides={guides} stick_gate={stick_gate} hints={hints} combo={combo} manuals={manuals} palette={palette} pad_safety={pad_safety}"
    return print_status_result(
        i18n.translate("tests.u2r_radial_feel"), in_code and slow_gate and smoothing and guides and stick_gate and hints and combo and manuals and palette and pad_safety, detail
    )


def _collider_checks(print_status_result) -> bool:
    import tempfile

    import numpy

    import physbone_cfg_ini_layer as ini
    import u2r_collider_export as colliders

    repo = Path(__file__).resolve().parents[2]
    joints = {"Palm_X": (0.0, 0.0, 1.0), "Index_X": (0.02, 0.09, 1.01), "Thumb_X": (-0.03, 0.03, 1.02)}
    frame = {"anchor": "Palm_X", "human_bone": "RightHand", "joint_names": ["Index_X", "Thumb_X"],
             "joint_points": [{"x": 0.02, "y": 0.09, "z": 0.01}, {"x": -0.03, "y": 0.03, "z": 0.02}]}
    items = [dict(frame, key="Hand#0", path="Hand", shape=1, radius=0.04, height=0.2, position={"x": 0.0, "y": 0.05, "z": 0.0},
                  axis={"x": 0.0, "y": 2.0, "z": 0.0}, inside=False, bones_as_spheres=True),
             dict(frame, key="Broken#0", path="Broken", shape=0, radius=0.1, anchor="Missing_X")]
    placed = colliders.place_colliders(items, joints.get, {"SKEL_R_Hand": (numpy.eye(4), 28422)}, 1.0, 0.0)
    shape = placed.get("Hand#0", {})
    placed_ok = (
        set(placed) == {"Hand#0"} and shape.get("bone_tag") == 28422 and shape.get("shape") == 1
        and abs(shape.get("radius", 0.0) - 0.04 * shape.get("unity_to_gta", 0.0)) < 1e-4
        and abs(sum(value * value for value in shape.get("axis", (0, 0, 0))) - 1.0) < 1e-3
        and shape.get("bones_as_spheres") is True
    )

    def _link(bones, allowed=True, keys=("Hand#0",)):
        return {"root": bones[0], "bones": list(bones), "colliders": list(keys), "allow_collision": allowed,
                "radius": 0.03, "radius_curve": [1.0, 0.5]}
    records = [{"name": "PB_Hair", "config": {}, "bones": []}, {"name": "PB_Tail", "config": {}, "bones": []},
               {"name": "PB_Skirt", "config": {}, "bones": []}]
    specs = [("hair", "PB_Hair", ("Hair_Root", "Hair_1"), ()), ("tail", "PB_Tail", ("Tail_Root", "Tail_1"), ()),
             ("skirt", "PB_Skirt", ("Skirt_Root", "Skirt_1"), ())]
    links = [_link(["Hair_Root", "Hair_1"]), _link(["Tail_Root"], allowed=False), _link(["Other_Root"]),
             _link(["Skirt_Root", "Skirt_1"], keys=("Missing#0",))]
    attached = colliders.attach_to_chains(records, specs, placed, links)
    collision = records[0].get("collision", {})
    attach_ok = (
        attached == 1 and "collision" not in records[1] and "collision" not in records[2]
        and len(collision.get("colliders", ())) == 1 and collision.get("radius", 0.0) > 0.0
        and "unity_to_gta" not in collision["colliders"][0] and len(collision.get("radius_curve", ())) == 2
    )

    scratch = Path(tempfile.mkdtemp(prefix="u2r_collider_")) / "GTAVPhysBones.ini"
    bone = {"name": "PB_A", "tag": 1, "local_pos": (0.0, 0.0, 0.0), "local_rot": (0.0, 0.0, 0.0, 1.0)}
    tip = dict(bone, name="PB_B", tag=2, local_pos=(0.0, 0.0, 0.1))
    record = {"name": "PB_Hair", "model": "m", "parent_bone_tag": 31086, "config": {}, "bones": [bone, tip],
              "collision": collision}
    ini.export_physbone_asi_ini(scratch, [record, {"name": "PB_Plain", "model": "m", "config": {}, "bones": [bone, tip]}], "m")
    text = scratch.read_text(encoding="utf-8")
    loaded = ini._load_ini_chain_records(scratch)
    back = loaded[0].get("collision", {}) if loaded else {}
    first = back.get("colliders", [{}])[0] if back.get("colliders") else {}
    ini_ok = (
        "collider_count = 1" in text and text.count("collider_count") == 1 and len(loaded) == 2 and "collision" not in loaded[1]
        and abs(back.get("radius", 0.0) - collision["radius"]) < 1e-5 and back.get("radius_curve") == [1.0, 0.5]
        and first.get("bone_tag") == 28422 and first.get("shape") == 1 and first.get("bones_as_spheres") is True
        and abs(first.get("radius", 0.0) - collision["colliders"][0]["radius"]) < 1e-5
    )

    def _source(*parts: str) -> str:
        return repo.joinpath(*parts).read_text(encoding="utf-8").replace(chr(13), "")

    asi = repo / "scripts" / "physbones_asi"
    hook = _source("scripts", "physbones_asi", "gtav_physbones_collision.hpp")
    cfg = _source("scripts", "physbones_asi", "gtav_physbones_config.hpp")
    solver = _source("scripts", "physbones_asi", "gtav_physbones_solver.hpp")
    runtime = _source("scripts", "physbones_asi", "gtav_physbones.cpp")
    unity = _source("unity_plugin", "Assets", "VRCAvatar2GTAV", "Editor", "U2RColliderExport.cs")
    bake = _source("unity_plugin", "Assets", "VRCAvatar2GTAV", "Editor", "Vrc2GtavCommandBuilder.cs")
    builder = _source("scripts", "common_tools", "universal_gtav_builder.py")
    code_ok = (
        asi.is_dir() and "PushOutOfCollider" in hook and "CollideChain" in hook and "inside" in hook and "bonesAsSpheres" in hook
        and 'key == "collider_count"' in cfg and 'key == "collisions"' in cfg and "kMaxCollidersPerChain" in cfg
        and "CollideChain(" in solver and "g_cfg.collisionsEnabled" in solver and "PlaceCollider(" in solver
        and "collider_cfg.skelIndex" in runtime
        and 'GetType().Name != "VRCPhysBoneCollider"' in unity and "U2RColliderExport.Collect" in bake
        and "u2r_collider_export.attach_to_chains" in builder
        and repo.joinpath("unity_plugin", "Assets", "VRCAvatar2GTAV", "Toolchain", "scripts", "common_tools", "u2r_collider_export.py").is_file()
        and repo.joinpath("unity_plugin", "Assets", "VRCAvatar2GTAV", "Toolchain", "scripts", "physbones_asi", "gtav_physbones_collision.hpp").is_file()
        and repo.joinpath("unity_plugin", "Assets", "VRCAvatar2GTAV", "Toolchain", "scripts", "physbones_asi", "gtav_physbones_gizmos.hpp").is_file()
    )
    detail = f"placed={placed_ok} attach={attach_ok} ini={ini_ok} code={code_ok}"
    return print_status_result(i18n.translate("tests.u2r_colliders"), placed_ok and attach_ok and ini_ok and code_ok, detail)


def _audit_fix_checks(print_status_result) -> bool:
    import struct
    import tempfile

    import animator_audio_layer as audio
    import u2r_particle_export as export

    repo = Path(__file__).resolve().parents[2]
    scratch = Path(tempfile.mkdtemp(prefix="u2r_audit_"))

    def _wav(path: Path, junk: int = 0, bits: int = 16) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fmt = struct.pack("<HHIIHH", 1, 1, 22050, 44100, 2, bits)
        chunks = (b"JUNK" + struct.pack("<I", junk) + b"\x00" * junk if junk else b"")
        body = b"WAVE" + chunks + b"fmt " + struct.pack("<I", 16) + fmt + b"data" + struct.pack("<I", 4) + b"\x00\x00\x00\x00"
        path.write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)

    first, second, eight = scratch / "a" / "hit.wav", scratch / "b" / "hit.wav", scratch / "c.wav"
    _wav(first)
    _wav(second, junk=200)  # a LIST/JUNK chunk larger than the old 64-byte peek
    _wav(eight, bits=8)
    packed = audio.package_audio({"sources": [{"wav": str(first)}, {"wav": str(second)}], "files": {}}, scratch / "bundle")
    names = [row["file"] for row in packed["sources"]]
    audio_ok = audio.is_pcm16_wav(first) and audio.is_pcm16_wav(second) and not audio.is_pcm16_wav(eight)
    audio_ok = audio_ok and len(set(names)) == 2 and all((scratch / "bundle" / name).is_file() for name in names)

    def _emitter(path: str, parent: str) -> dict:
        return {"path": path, "anchor": "Palm_X", "human_bone": "RightHand", "chain_active": [False, True], "parent_system": parent,
                "position": None}
    joints = {"Palm_X": (0.0, 0.0, 1.0), "Index_X": (0.02, 0.09, 1.01), "Thumb_X": (-0.03, 0.03, 1.02)}
    matrix = __import__("numpy").eye(4)
    rows = [dict(_emitter("a", "a"), joint_names=["Index_X", "Thumb_X"],
                 joint_points=[{"x": 0.02, "y": 0.09, "z": 0.01}, {"x": -0.03, "y": 0.03, "z": 0.02}]),
            dict(_emitter("b", "c"), joint_names=["Index_X", "Thumb_X"],
                 joint_points=[{"x": 0.02, "y": 0.09, "z": 0.01}, {"x": -0.03, "y": 0.03, "z": 0.02}]),
            dict(_emitter("c", "b"), joint_names=["Index_X", "Thumb_X"],
                 joint_points=[{"x": 0.02, "y": 0.09, "z": 0.01}, {"x": -0.03, "y": 0.03, "z": 0.02}])]
    placed = export.place_emitters(rows, joints.get, {"SKEL_R_Hand": (matrix, 1)}, 1.0, 0.0)
    loops_ok = len(placed) == 3 and all(
        row["parent"] == -1 or (0 <= row["parent"] < len(placed) and placed[row["parent"]]["path"] != row["path"]) for row in placed
    ) and placed[0]["parent"] == -1 and any(row["parent"] == -1 for row in placed[1:])

    def _source(*parts: str) -> str:
        return repo.joinpath(*parts).read_text(encoding="utf-8").replace(chr(13), "")

    sim = _source("scripts", "vtoon_asi", "u2r", "u2r_particle_sim.hpp")
    jsn = _source("scripts", "vtoon_asi", "u2r", "u2r_animator_json.hpp")
    pack = _source("scripts", "vtoon_asi", "u2r", "u2r_animator_pose_pack.hpp")
    skeleton = _source("scripts", "vtoon_asi", "u2r", "u2r_animator_skeleton.hpp")
    mixer = _source("scripts", "vtoon_asi", "u2r", "u2r_audio_mixer.hpp")
    sound = _source("scripts", "vtoon_asi", "u2r", "u2r_animator_audio.hpp")
    persist = _source("scripts", "vtoon_asi", "u2r", "u2r_animator_persist.hpp")
    code_ok = (
        "U2RClampCount" in sim and "hops > total" in sim and "def.parent < -1" in sim
        and "uint64_t U64(" in jsn and "raw >= 2147483647.0" in jsn and "0xFFFDu" in jsn
        and "parVal >= slotIdx" in pack
        and "failedTick_" in skeleton and "workerLeaked_" in skeleton and "Detach(this)" in skeleton
        and "static_cast<size_t>(chunkSize)" in mixer and "dstFramesExact" in mixer
        and "ClampVolume" in sound and "std::isfinite" in persist
    )
    detail = f"audio={audio_ok} loops={loops_ok} code={code_ok}"
    return print_status_result(i18n.translate("tests.u2r_audit_fixes"), audio_ok and loops_ok and code_ok, detail)


def _debug_hud_off_check(print_status_result) -> bool:
    import tempfile

    import vtoon_profile_helper as helper

    with tempfile.TemporaryDirectory() as tmp:
        ini = Path(tmp) / "GTAVVToon.ini"
        ini.write_text("[Global]\nenabled = 1\ndebug_hud = 1\n", encoding="utf-8")
        global_cfg, chars = helper._parse_existing_ini(ini)
        written = helper._format_vtoon_ini(global_cfg, chars)
    off_default = helper.DEFAULT_GLOBAL_CONFIG.get("debug_hud") == "0"
    off_written = "debug_hud = 0" in written and "debug_hud = 1" not in written
    kept_other = "enabled = 1" in written
    detail = f"default={off_default} written={off_written} kept_other={kept_other}"
    return print_status_result(i18n.translate("tests.u2r_debug_hud_off"), off_default and off_written and kept_other, detail)


def _legacy_stamp(image, char_id: int):
    import numpy
    from PIL import Image

    arr = numpy.array(image.convert("RGBA"), dtype=numpy.uint8)
    height, width = arr.shape[:2]
    arr[height - 4 : height, width - 8 : width - 4] = [255, 0, 255, 255]
    arr[height - 4 : height, width - 4 : width] = [min(255, char_id * 16), 255, 16, 255]
    return Image.fromarray(arr, mode="RGBA")


def _raises(call) -> bool:
    try:
        call()
    except ValueError:
        return True
    return False


def _literal_cfg_name_checks(print_status_result) -> bool:
    """A preset keeps Unity bone names verbatim: `:` (Mixamo) and `%` must survive saving and loading."""
    import physbone_helper

    bone_map = {"mixamorig:Hips": "SKEL_Pelvis", "mixamorig:Spine": "SKEL_Spine0", "100%_Bone": "SKEL_Spine1"}
    riders = {"mixamorig:Ear": "Head|mixamorig:Ear", "Bow 50%": "Head|Bow 50%"}
    chain = {"root_bone": "Hair_50%", "chain_bones": ["PB_a", "PB_b"], "source_bones": ["Hair_50%", "mixamorig:Tip"]}
    with tempfile.TemporaryDirectory() as temp_dir:
        cfg_path = Path(temp_dir) / "names.cfg"
        physbone_helper.save_physbone_config(cfg_path, {"hair": chain}, metadata={}, bone_mapping=bone_map, riders=riders)
        loaded = physbone_helper.load_physbone_config(cfg_path)
        old_path = Path(temp_dir) / "old.cfg"
        old_path.write_text("[riders]\nbow = Head|Bow 50%%\n", encoding="utf-8")
        old_riders = physbone_helper.load_physbone_config(old_path)["riders"]
        colon_path = Path(temp_dir) / "colon.cfg"
        colon_path.write_text("[chain.tail]\npull: 0.25\nroot_bone = mixamorig:Tail\n", encoding="utf-8")
        colon_chain = physbone_helper.load_physbone_config(colon_path)["chains"]["tail"]
        twice_path = Path(temp_dir) / "twice.cfg"
        physbone_helper.save_physbone_config(twice_path, {"hair": chain}, riders={"Bow%%": "Head|Bow%%"})
        twice_riders = physbone_helper.load_physbone_config(twice_path)["riders"]
    passed = (
        loaded["bone_mapping"] == bone_map
        and loaded["riders"] == riders
        and loaded["chains"]["hair"]["source_bones"] == chain["source_bones"]
        and not loaded["metadata"]  # an empty metadata stays empty instead of naming another avatar
        and old_riders == {"bow": "Head|Bow 50%"}
        and colon_chain.get("pull") == 0.25 and colon_chain.get("root_bone") == "mixamorig:Tail"
        and twice_riders == {"Bow%%": "Head|Bow%%"}
    )
    title = "PhysBone presets keep bone names with ':' and '%' and never borrow another avatar's metadata"
    return print_status_result(title, passed, f"map={len(loaded['bone_mapping'])}")


def _planner_scene_checks(print_status_result) -> bool:
    """Exact instance name beats a partial one, the instance's m_Enabled wins, and empty material slots keep their place."""
    import modular_avatar_helper

    outfit_guid, skin_guid, lace_guid = "5c0e" * 8, "5c1a" * 8, "5c2b" * 8  # unique: the planner caches GUIDs per process
    header = "%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n"
    mesh = (
        "--- !u!1 &1001\nGameObject:\n  m_Name: Dress\n  m_IsActive: 1\n"
        "--- !u!4 &2001\nTransform:\n  m_GameObject: {fileID: 1001}\n  m_Father: {fileID: 0}\n"
        "--- !u!137 &3001\nSkinnedMeshRenderer:\n  m_GameObject: {fileID: 1001}\n  m_Enabled: 0\n  m_Materials:\n"
        f"  - {{fileID: 2100000, guid: {skin_guid}, type: 2}}\n  - {{fileID: 0}}\n"
        f"  - {{fileID: 2100000, guid: {lace_guid}, type: 2}}\n  m_Mesh: {{fileID: 0}}\n"
    )
    scene = (
        "--- !u!1 &10\nGameObject:\n  m_Name: Mira Backup\n  m_IsActive: 1\n"
        "--- !u!4 &20\nTransform:\n  m_GameObject: {fileID: 10}\n  m_Father: {fileID: 0}\n"
        "--- !u!1001 &5000\nPrefabInstance:\n  m_Modification:\n    m_TransformParent: {fileID: 0}\n    m_Modifications:\n"
        + "".join(
            f"    - target: {{fileID: {target}, guid: {outfit_guid}, type: 3}}\n      propertyPath: {prop}\n"
            f"      value: {value}\n      objectReference: {{fileID: 0}}\n"
            for target, prop, value in ((1001, "m_Name", "Mira"), (3001, "m_Enabled", 1))
        )
        + f"  m_SourcePrefab: {{fileID: 100100000, guid: {outfit_guid}, type: 3}}\n"
    )
    with tempfile.TemporaryDirectory() as temp_dir:
        assets = Path(temp_dir) / "Assets"
        assets.mkdir()
        files = {"Dress.prefab": (outfit_guid, header + mesh), "Room.unity": ("5c3d" * 8, header + scene)}
        for name, guid in (("Skin.mat", skin_guid), ("Lace.mat", lace_guid)):
            files[name] = (guid, header + f"--- !u!21 &2100000\nMaterial:\n  m_Name: {name[:-4]}\n  m_SavedProperties:\n    m_TexEnvs: []\n")
        for name, (guid, text) in files.items():
            (assets / name).write_text(text, encoding="utf-8")
            (assets / f"{name}.meta").write_text(f"fileFormatVersion: 2\nguid: {guid}\n", encoding="utf-8")
        plan = modular_avatar_helper.build_modular_avatar_bake_plan(
            assets / "Room.unity", avatar_name="Mira", assets_root=assets, resolve_materials=True)
    slots = [str(item.get("name", "")) for item in (plan.get("mesh_materials") or {}).get("Dress", [])]
    passed = plan.get("avatar_name") == "Mira" and "Dress" in plan.get("active_meshes", []) and slots == ["Skin", "", "Lace"]
    title = "Avatar planner: exact instance name, instance m_Enabled override and empty material slots kept in place"
    return print_status_result(title, passed, f"avatar={plan.get('avatar_name')} meshes={plan.get('active_meshes')} slots={slots}")


def _chain_reach_checks(print_status_result) -> bool:
    """A chain with its mesh on the root (butterfly) and a cord further down keeps its parent and frees the root mesh."""
    import types

    import physbone_helper

    worlds = {"SKEL_R_Thigh": (-0.08, 0.0, -0.03), "SKEL_Head": (0.0, -0.01, 0.57)}
    root, others = (-0.08, -0.09, 0.73), ((-0.21, -0.03, -0.30), (-0.22, -0.03, -0.34))
    names = ("PB_Auto_Bone_0", "PB_Auto_Bone_1", "PB_Auto_Bone_2")
    parent = physbone_helper.nearest_ped_parent_bone(root, "SKEL_R_Thigh", worlds, others)

    def anchor_for(counts):
        return physbone_helper.rigid_root_anchor(names, root, "SKEL_R_Thigh", worlds, counts)

    butterfly = anchor_for({"pb_auto_bone_0": 734, "pb_auto_bone_1": 207})
    cord = anchor_for({"pb_auto_bone_1": 207, "pb_auto_bone_2": 90})

    class Group:
        def __init__(self, mesh, index):
            self.mesh, self.index = mesh, index

        def add(self, verts, weight, _mode):
            for vert in verts:
                self.mesh.data.vertices[vert].groups.append(types.SimpleNamespace(group=self.index, weight=weight))

        def remove(self, verts):
            for vert in verts:
                elems = self.mesh.data.vertices[vert].groups
                elems[:] = [elem for elem in elems if elem.group != self.index]

    class Groups(dict):
        def new(self, name):
            self[name] = Group(mesh, len(self))
            return self[name]

    mesh = types.SimpleNamespace(data=types.SimpleNamespace(vertices=[
        types.SimpleNamespace(index=0, groups=[types.SimpleNamespace(group=0, weight=1.0)]),
        types.SimpleNamespace(index=1, groups=[types.SimpleNamespace(group=1, weight=1.0)])]))
    mesh.vertex_groups = Groups()
    mesh.vertex_groups.new(names[0]), mesh.vertex_groups.new(names[1])
    record = {"name": "PB_Auto_Bone", "rigid_root_bone": butterfly, "bones": [{"name": names[0]}]}
    moved = physbone_helper.bind_rigid_root_meshes([mesh], [record])
    head_index = mesh.vertex_groups["SKEL_Head"].index if "SKEL_Head" in mesh.vertex_groups else -1
    bound = [[elem.group for elem in vert.groups] for vert in mesh.data.vertices]
    passed = (parent, butterfly, cord, moved, bound) == ("SKEL_R_Thigh", "SKEL_Head", "", 1, [[head_index], [1]])
    title = "PhysBone chain with two things on it: the root mesh goes to its own bone, the cord keeps the thigh"
    return print_status_result(title, passed, f"parent={parent} butterfly={butterfly} cord={cord!r} moved={moved}")


def _build_jobs_ui_checks(print_status_result) -> bool:
    """The Unity "slots built at once" option reaches the Python side through the one environment variable."""
    import u2r_parallel_build as parallel_build_source
    editor_dir = COMMON_TOOLS_DIR.parent.parent / "unity_plugin" / "Assets" / "VRCAvatar2GTAV" / "Editor"
    title = "Unity option: slots built at once (automatic or 1-8) with a RAM risk warning, in en/pt/ja, passed on as VRC2GTAV_BUILD_JOBS"
    if not editor_dir.is_dir():
        return print_status_result(title, True, "no Unity plugin in this layout")
    runner_csharp = (editor_dir / "Vrc2GtavProcessRunner.cs").read_text(encoding="utf-8")
    local_csharp = (editor_dir / "Vrc2GtavLocalization.cs").read_text(encoding="utf-8")
    # The multi-slot panel draws the option right above its command preview (the single-avatar panel has its own preview)
    global_panel = runner_csharp[runner_csharp.index("void DrawGlobalBatchOptions("):runner_csharp.index("void DrawBuildJobsOption(")]
    jobs_ui_ok = (
        parallel_build_source.JOBS_ENV_VAR == "VRC2GTAV_BUILD_JOBS"
        and 'EnvName = "VRC2GTAV_BUILD_JOBS"' in runner_csharp
        and "EnvironmentVariables[Vrc2GtavBuildJobs.EnvName]" in runner_csharp
        and global_panel.index("DrawBuildJobsOption(langMode") < global_panel.index("DrawBackendAndCliPreview(langMode")
        and "chosen >= 3" in runner_csharp and "chosen >= 5" in runner_csharp
        and "Choices = { 0, 1, 2, 3, 4, 6, 8 }" in runner_csharp
        and 'PrefKey = "VRC2GTAV_BuildJobs"' in runner_csharp
        and "if (buildJobs > 0) startInfo.EnvironmentVariables[Vrc2GtavBuildJobs.EnvName]" in runner_csharp
        and "else startInfo.EnvironmentVariables.Remove(Vrc2GtavBuildJobs.EnvName)" in runner_csharp  # Automatic is automatic
        and "wslAdditions" in runner_csharp and "Vrc2GtavBuildJobs.EnvName : string.Empty" in runner_csharp
        and runner_csharp.index('T("opt.build_jobs_wsl")') < runner_csharp.index("if (chosen == 0) return;")  # WSL note in Automatic too
    )
    for jobs_key in ("opt.build_jobs", "opt.build_jobs_auto", "opt.build_jobs_n", "opt.build_jobs_info", "opt.build_jobs_warn",
                     "opt.build_jobs_warn_high", "opt.build_jobs_wsl"):
        key_pos = local_csharp.find('["' + jobs_key + '"] = new[]')
        block = local_csharp[key_pos:local_csharp.find("\n            },", key_pos)] if key_pos >= 0 else ""
        jobs_ui_ok = jobs_ui_ok and block.count('",') + block.count('"\n') >= 2 and block.count('"') >= 6
    for placeholder_key in ("opt.build_jobs_n", "opt.build_jobs_warn"):
        key_pos = local_csharp.find('["' + placeholder_key + '"] = new[]')
        block = local_csharp[key_pos:local_csharp.find("\n            },", key_pos)]
        jobs_ui_ok = jobs_ui_ok and block.count("{0}") == 3 and block.count("{1}") == 3
    return print_status_result(title, jobs_ui_ok, "opt.build_jobs")


def _slot_build_checks(print_status_result) -> bool:
    """Exercise the real CLI, preparation and build order with fake archives and Blender."""
    import contextlib
    import io
    import json
    from unittest.mock import patch
    from PIL import Image
    import restore_vanilla_helper as batch
    import universal_gtav_builder as builder
    import universal_gtav_cli as cli
    import vtoon_profile_helper as profiles

    with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
        root = Path(folder)
        source = root / "avatar.zip"
        source.touch()
        models = root / "npcs" / "player_zero" / "4_exported_models"
        models.mkdir(parents=True)
        (models / "player_zero.yft").touch()
        character = {"ped_name": "player_zero", "target_yft": root / "old.yft"}
        slots = [{"target_ped": "player_zero"}, {"target_ped": "player_one", "force_reextract": True}]
        slots_file = root / "slots.json"
        slots_file.write_text(json.dumps(slots), encoding="utf-8")
        package = root / "player_zero"
        runtime = package / "animator_runtime"
        runtime.mkdir(parents=True)
        previous = runtime / "animator_manifest.json"
        previous.write_text("{}", encoding="utf-8")
        location = {"ped_format": "streamed", "primary_component": "uppr", "export_drawables": []}
        atlas_file = root / "atlas.png"
        texture = root / "atlas.ytd"
        texture.touch()
        cache = root / "atlas_manifest.json"
        atlas = dict(atlas_png=str(atlas_file), ytd_file=str(texture), normal_png="", spec_png="", manifest_path=str(cache))
        cache.write_text(json.dumps(atlas), encoding="utf-8")
        registry = {"npcs": {}}
        events = []
        staged = []

        def extract(ped, location, force_reextract):
            if force_reextract:
                events.append(("force", ped))
                staged.clear()
            return dict(blender_dir=root / ped / "blender", package_dir=root / ped, textures_dir=root)

        def apply_slot(ped, entry):
            events.append(("apply", ped))
            staged.append(ped)
            return {"ped_name": ped}

        @contextlib.contextmanager
        def locked():
            events.append("lock")
            try:
                yield
            finally:
                events.append("unlock")

        def read_registry(project):
            events.append("read")
            return registry

        def blender(*args, **kwargs):
            events.append("blender")

        build = builder.build_and_deploy_npc_from_source
        options = dict(source_spec=str(source), target_ped="player_zero", deploy=False)
        with (
            patch.multiple("vrc2gtav_paths", get_project_root=lambda: root, get_character_paths=lambda name: character,
                           get_blender_exe=lambda: "blender", build_blender_command=lambda *args: ([], {})),
            patch("error_handler_helper.resolve_workspace_root", return_value=root),
            patch("terminal_progress.run_child", side_effect=blender) as child,
            patch("avatar_archive_helper.ingest_avatar_source", return_value=dict(unity_project_root=root, assets_root=root)),
            patch("universal_gtav_rigging_layer._select_main_fbx", return_value=root / "Assets" / "body.fbx"),
            patch("blendshape_helper.resolve_character_blendshapes", return_value={"mesh_weights": {}}),
            patch("physbone_helper.resolve_character_physbones"),
            patch.multiple("npc_registry_helper", discover_npc_location=lambda ped: location,
                           ensure_npc_staging_extracted=extract, load_npc_registry=read_registry,
                           save_npc_registry=lambda *args: None, apply_npc_slot_replacement=apply_slot),
            patch("u2r_parallel_build.shared_files_lock", locked),
            patch("universal_atlas_builder.build_universal_avatar_atlas", return_value=atlas) as compile_atlas,
            patch("universal_atlas_builder.build_atlas_ytd"),
            patch.object(batch, "repack_and_deploy_built_peds") as repack,
            patch("repack_and_deploy_everything.preflight_deploy", lambda *_args, **_kwargs: None),
            patch("repack_and_deploy_everything.preflight_protagonist_guard", lambda: None),
            patch("repack_and_deploy_everything.backup_destinations_before_build", lambda *_args, **_kwargs: None),
            patch("vrc2gtav_i18n.set_active_language"),
        ):
            for flags in (["--target-character", "michael"], ["--slots-json", str(slots_file)]):
                with patch.object(sys, "argv", ["build", "--source", str(source), "--atlas-only", *flags]):
                    cli.main(builder)
            atlas_only = (compile_atlas.call_count == 3 and all(not call.kwargs["sync_to_game"] for call in compile_atlas.call_args_list)
                          and not child.called and not staged and not repack.called and not character["target_yft"].exists())

            preserved = previous.is_file()
            child.side_effect = RuntimeError("Blender failed")
            loops = {"export": False, "layer_overrides": {"ndmf_bake": "loops.json"}}
            for animator in ({"export": False}, loops):
                try:
                    build(**options, animator_options=animator)
                    preserved = False
                except RuntimeError as error:
                    preserved &= str(error) == "Blender failed" and previous.is_file()
            def write_loop(*args, **kwargs):
                saved = json.loads((package / "blender" / "player_zero_build_manifest.json").read_text(encoding="utf-8"))
                (Path(saved["animator_runtime"]["bundle_dir"]) / "u2r_morph.bin").write_bytes(b"loop")

            child.side_effect = write_loop
            result = build(**options, animator_options=loops)
            preserved &= (Path(result["animator_runtime"]["bundle_dir"]) == runtime
                          and (runtime / "u2r_morph.bin").is_file() and not previous.exists())
            child.side_effect = blender
            build(**options)
            cleared = preserved and runtime.is_dir() and not any(runtime.iterdir())
            skipped_read = events[-1] == "blender"

            compile_atlas.reset_mock()
            blank = Image.new("RGBA", (32, 32))
            profiles.stamp_vtoon_watermark_block(blank, 17).save(atlas_file)
            build(**options, skip_atlas=True, atlas_only=True, vtoon_char_id=17)
            reused = not compile_atlas.called
            build(**options, skip_atlas=True, atlas_only=True, vtoon_char_id=4)
            watermark = reused and compile_atlas.call_count == 1 and compile_atlas.call_args.kwargs["vtoon_char_id"] == 4

            events.clear()
            batch.run_multi_slot_builds(slots, shared_defaults={"source": str(source)})
            forced = (staged == ["player_zero", "player_one"] and events.index(("force", "player_one")) < events.index(("apply", "player_zero"))
                      and repack.call_count == 1 and repack.call_args.args[0] == staged)
            build(source_spec=str(source), target_ped="player_zero", repack_archives=False)
            guarded = skipped_read and events[-5:] == ["blender", "lock", "read", ("apply", "player_zero"), "unlock"]

    passed = print_status_result("Atlas-only CLI and JSON slots skip models and deployment", atlas_only)
    passed &= print_status_result("Forced extraction precedes shared archive replacements", forced)
    passed &= print_status_result("Only a completed build without a bundle clears the old Animator", cleared)
    passed &= print_status_result("Atlas reuse requires the resolved VToon watermark", watermark)
    passed &= print_status_result("Post-Blender registry lookup runs under the deployment lock", guarded)
    return passed


def run_u2r_checks(print_status_result) -> bool:
    import test_suite_u2r_cloth_layer
    import test_suite_u2r_constraints_layer
    import test_suite_u2r_hotswap_layer

    return (
        _wrapped_string_checks(print_status_result)
        & test_suite_u2r_cloth_layer.run_cloth_checks(print_status_result)
        & test_suite_u2r_hotswap_layer.run_hotswap_checks(print_status_result)
        & test_suite_u2r_constraints_layer.run_constraint_checks(print_status_result)
        & _binary_layout_checks(print_status_result)
        & _object_toggle_checks(print_status_result)
        & _hidden_physbone_checks(print_status_result)
        & _loop_motion_checks(print_status_result)
        & _boneless_skin_checks(print_status_result)
        & _comma_bone_name_checks(print_status_result)
        & _loose_vertex_checks(print_status_result)
        & _build_jobs_ui_checks(print_status_result)
        & _literal_cfg_name_checks(print_status_result)
        & _planner_scene_checks(print_status_result)
        & _chain_reach_checks(print_status_result)
        & _world_immobile_checks(print_status_result)
        & _collision_angle_checks(print_status_result)
        & _hair_chain_checks(print_status_result)
        & _morph_position_key_checks(print_status_result)
        & _prop_rig_checks(print_status_result)
        & _particle_checks(print_status_result)
        & _humanoid_finger_checks(print_status_result)
        & _ownerless_chain_checks(print_status_result)
        & _hanging_chain_checks(print_status_result)
        & _overlay_hidden_checks(print_status_result)
        & _npc_loop_checks(print_status_result)
        & _slot_build_checks(print_status_result)
        & _ndmf_dependency_checks(print_status_result)
        & _vtoon_id_range_checks(print_status_result)
        & _scene_picker_checks(print_status_result)
        & _radial_menu_feel_checks(print_status_result)
        & _audit_fix_checks(print_status_result)
        & _collider_checks(print_status_result)
        & _debug_hud_off_check(print_status_result)
    )
