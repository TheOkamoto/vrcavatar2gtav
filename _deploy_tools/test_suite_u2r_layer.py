#!/usr/bin/env python3
"""Regression checks for what silently stopped reaching the game: wrapped strings, binary layouts, menu items."""

from __future__ import annotations

import struct
import sys
import tempfile
from pathlib import Path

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
        "Unity strings wrapped over two lines are read whole (clip paths, shape names, prefab names, quoted names)",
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
        "Binary layouts shared with the game (clip pack header order, BlendShape file)",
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
        "Object toggles: hidden props export cleanly without body restrictions; nothing unmentioned comes with them",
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
        "PhysBones of a hidden menu item never take a visible chain's bones; without room it swings with one",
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
        print_status_result("Looping accessories: Unity moves reach game space around the same centre", passed, f"result={result}")
        & print_status_result("Looping accessories: every seam copy of a vertex moves in the game", copies)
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
    return print_status_result("A skinned renderer without bones is placed like a rigid mesh", passed, f"classes={classes}")


def _comma_bone_name_checks(print_status_result) -> bool:
    import physbone_cfg_ini_layer as layer

    names = ["F,Twin.L", "F,Twin.L.001", "Plain Bone", "a, b"]
    text = layer.join_bone_names(names)
    back = layer.split_bone_names(text)
    passed = back == names and layer.split_bone_names("one, two") == ["one", "two"]
    return print_status_result("PhysBone config keeps bone names that contain commas", passed, f"back={back}")


def _loose_vertex_checks(print_status_result) -> bool:
    import u2r_loose_verts

    coords = [(0.1, 0.0, -0.84), (0.1, 0.0, 0.0), (0.1, 0.01, -0.84), (-0.1, 0.0, -0.84)]
    weighted = {0: {"SKEL_L_Foot": 1.0}, 1: {"SKEL_Pelvis": 1.0}, 3: {"SKEL_R_Foot": 1.0}}
    got = u2r_loose_verts.borrow_weights(coords, [2], weighted)
    passed = got == {2: {"SKEL_L_Foot": 1.0}} and u2r_loose_verts.borrow_weights(coords, [2], {}) == {}
    return print_status_result("A vertex without weights follows its nearest neighbour, not the pelvis", passed, f"got={got}")


def _world_immobile_checks(print_status_result) -> bool:
    from pathlib import Path

    scripts = Path(__file__).resolve().parent.parent
    writer = (scripts / "common_tools" / "physbone_cfg_ini_layer.py").read_text(encoding="utf-8")
    reader = (scripts / "physbones_asi" / "gtav_physbones_config.hpp").read_text(encoding="utf-8")
    solver = (scripts / "physbones_asi" / "gtav_physbones_solver.hpp").read_text(encoding="utf-8")
    passed = "immobile_type = " in writer and 'key == "immobile_type"' in reader and "chain.immobileType == 1" in solver
    return print_status_result("World-type Immobile reaches the game and leaves animation swinging the hair", passed)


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
        "Installing one character keeps the others' Immobile type and hair joint counts", passed, f"steps={steps} kept={kept}")

    scripts = Path(__file__).resolve().parent.parent
    head = (scripts / "physbones_asi" / "u2r_head_chain.hpp").read_text(encoding="utf-8")
    solver = (scripts / "physbones_asi" / "gtav_physbones_solver.hpp").read_text(encoding="utf-8")
    builder = (scripts / "common_tools" / "universal_gtav_builder.py").read_text(encoding="utf-8")
    scoped = "chain.parentBoneTag == kSkelHeadTag || chain.parentBoneTag == kU2RNeckTag" in head
    passed = (scoped and "onHead ? U2RCarriedShift(" in solver and "U2RShrinkPose(" in solver
              and "u2r_chain_joints.count_joints(" in builder)
    result &= print_status_result(
        "Hair trails the character's movement like VRChat, only for chains on the head and neck", passed)
    compiler = (scripts / "physbones_asi" / "build_physbones_asi.py").read_text(encoding="utf-8")
    return result & print_status_result(
        "Compiling the physics DLL leaves the installed chains of every character alone",
        "if not dest_ini.is_file():" in compiler)


def run_u2r_checks(print_status_result) -> bool:
    return (
        _wrapped_string_checks(print_status_result)
        & _binary_layout_checks(print_status_result)
        & _object_toggle_checks(print_status_result)
        & _hidden_physbone_checks(print_status_result)
        & _loop_motion_checks(print_status_result)
        & _boneless_skin_checks(print_status_result)
        & _comma_bone_name_checks(print_status_result)
        & _loose_vertex_checks(print_status_result)
        & _world_immobile_checks(print_status_result)
        & _hair_chain_checks(print_status_result)
    )
