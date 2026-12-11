"""Unity Cloth: the bake placed on the ped, the `CLTH` section, and the plugin's solver run on its own."""

from __future__ import annotations

import struct
import subprocess
import tempfile
from pathlib import Path

import numpy

import u2r_cloth_export as cloth_export
import u2r_cloth_motion as cloth_motion
import u2r_loop_motion
import u2r_morph_export
import vrc2gtav_i18n as i18n

PELVIS_TAG, LEG_TAG = 11816, 58271
ROWS, COLUMNS, STEP = 11, 6, 0.05


def _ped_bones():
    return {"SKEL_Pelvis": (numpy.eye(4), PELVIS_TAG), "SKEL_L_Thigh": (numpy.eye(4), LEG_TAG)}


def _sheet_item(horizontal: bool = False, max_distance: float = -1.0, collider: bool = False):
    """A strip pinned along its first row, as the Unity side writes it (identity hips frame)."""
    points, limits = [], []
    for row in range(ROWS):
        for column in range(COLUMNS):
            along = row * STEP
            point = (column * STEP, along if horizontal else 0.0, 1.0 if horizontal else 1.0 - along)
            points.append(dict(zip("xyz", point)))
            limits.append(0.0 if row == 0 else max_distance)
    triangles = []
    for row in range(ROWS - 1):
        for column in range(COLUMNS - 1):
            corner = row * COLUMNS + column
            triangles += [corner, corner + 1, corner + COLUMNS, corner + 1, corner + COLUMNS + 1, corner + COLUMNS]
    joints = {"anchor": "hips", "joint_names": ["a", "b"], "joint_points": [dict(zip("xyz", (1, 0, 0))), dict(zip("xyz", (0, 0, 1)))]}
    item = dict(joints, path="Outfit/Strip", points=points, normals=[dict(zip("xyz", (0, 1, 0)))] * len(points),
                max_distance=limits, sphere_distance=[-1.0] * len(points), triangles=triangles, stretching_stiffness=0.98,
                bending_stiffness=0.9, damping=0.1, friction=0.5, solver_frequency=240.0, world_velocity_scale=0.7,
                world_acceleration_scale=0.7, use_gravity=True, use_tethers=True, use_virtual_particles=True)
    if collider:
        item["spheres"] = [dict(joints, human_bone="LeftUpperLeg", position=dict(zip("xyz", (offset, 0.0, 0.75))), radius=0.08)
                           for offset in (-0.1, 0.35)]
        item["sphere_pairs"] = [0, 1]
    return item


def _joint(name):
    return {"hips": (0.0, 0.0, 0.0), "a": (1.0, 0.0, 0.0), "b": (0.0, 0.0, 1.0)}.get(name)


def _build_morph(item, folder: Path):
    sheet = cloth_export.place_sheets([item], _joint, _ped_bones(), 1.0, 0.0)[0]
    positions = numpy.array(sheet["points"], dtype=numpy.float32)
    body = numpy.array([[9.0, 9.0, 9.0]], dtype=numpy.float32)  # a vertex that is not cloth
    everything = numpy.concatenate([body, positions])
    blob = cloth_export.encode_sheet(sheet, numpy.arange(1, len(everything)), positions,
                                     [[(PELVIS_TAG, 1.0)]] * len(positions), _ped_bones())
    path = folder / "u2r_morph.bin"
    path.write_bytes(u2r_morph_export.encode_morph_file(everything, []) + u2r_loop_motion.LOOP_MAGIC + struct.pack("<I", 0)
                     + cloth_export.encode_section([blob]))
    return path, sheet, positions


def _identity_at(across: float = 0.0, depth: float = 0.0, lift: float = 0.0):
    return ((1.0, 0.0, 0.0, across), (0.0, 1.0, 0.0, depth), (0.0, 0.0, 1.0, lift))


def _export_checks(print_status_result, folder: Path) -> bool:
    path, sheet, positions = _build_morph(_sheet_item(collider=True), folder)
    mirrored = cloth_export.place_sheets([_sheet_item()], lambda name: {"hips": (0.0, 0.0, 0.5), "a": (-2.0, 0.0, 0.5),
                                                                         "b": (0.0, 0.0, 2.5)}.get(name),
                                         _ped_bones(), 0.5, 0.25)[0]
    # twice the size in Blender and mirrored in x, then halved into the ped and lifted
    placed_ok = numpy.allclose(mirrored["points"][1], (-STEP, 0.0, 1.0 + 0.25 + 0.25), atol=1e-6)
    triangle, weights, height = cloth_export.bind_to_sheet(sheet, positions + numpy.array([0.0, 0.01, 0.0]))
    corners = sheet["points"][sheet["triangles"][triangle]]
    back = (corners * weights[:, :, None]).sum(axis=1)
    bind_ok = numpy.allclose(back, positions, atol=1e-6) and numpy.allclose(numpy.abs(height), 0.01, atol=1e-6)
    outside = numpy.array([[-1.0, -1.0, 2.0], [9.0, 0.0, -9.0]])  # past a corner: the nearest corner, never outside
    _tri, corner_weights, _height = cloth_export.bind_to_sheet(sheet, outside)
    bind_ok = bind_ok and bool((corner_weights >= -1e-9).all()) and numpy.allclose(corner_weights.sum(axis=1), 1.0)
    tags, shares = cloth_export.top_weights([(1, 0.1), (2, 0.4), (3, 0.0), (4, 0.2), (5, 0.2), (6, 0.1)])
    weights_ok = tags[0] == 2 and len(tags) == 4 and abs(sum(shares) - 1.0) < 1e-6 and 3 not in tags
    empty_ok = cloth_export.encode_section([]) == b"" and not cloth_export.load_cloth_items(folder / "missing.json")
    section_ok = path.read_bytes().count(b"CLTH") == 1 and len(sheet["pairs"]) == 1 and len(sheet["spheres"]) == 2
    passed = placed_ok and bind_ok and weights_ok and empty_ok and section_ok
    return print_status_result(i18n.translate("tests.u2r_cloth_export"), passed,
                               f"placed={placed_ok} bind={bind_ok} weights={weights_ok} section={section_ok and empty_ok}")


def _run(binary, folder: Path, item, frames, seconds=1.0 / 60.0):
    path, sheet, _positions = _build_morph(item, folder)
    return cloth_motion.simulate(binary, path, [PELVIS_TAG, LEG_TAG], frames, seconds, folder), sheet


def _still(count: int, ped=None, bone=None, leg=None):
    return [(ped or _identity_at(), [bone or _identity_at(), leg or _identity_at()]) for _index in range(count)]


def _longest_stretch(sheet, points) -> float:
    worst = 0.0
    for triangle in sheet["triangles"]:
        for first, second in ((0, 1), (1, 2), (2, 0)):
            start, stop = triangle[first], triangle[second]
            rest = numpy.linalg.norm(sheet["points"][start] - sheet["points"][stop])
            worst = max(worst, float(numpy.linalg.norm(points[start] - points[stop]) / rest) - 1.0)
    return worst


def _solver_checks(print_status_result, folder: Path) -> bool:
    binary = cloth_motion.build_harness(folder / "build")
    label = i18n.translate("tests.u2r_cloth_solver")
    if binary is None:
        return print_status_result(label, True, "no C++ compiler: skipped")
    # only the runs that move are rewritten each frame; a buffer with no cloth has none (an empty range crashed the game),
    # near neighbours join one run and far ones stay apart (one range over both re-sent the whole model)
    runs = {flags: subprocess.run([str(binary), "stretch", flags], check=True, capture_output=True,
                                  text=True).stdout.split() for flags in ("0000", "01-10", "--", "1", "1000001")}
    stretch_ok = runs == {"0000": ["0"], "01-10": ["1-4", "1"], "--": ["0"], "1": ["0-1", "1"], "1000001": ["0-1", "6-7", "2"]}
    pins = numpy.arange(COLUMNS)
    free_end = numpy.arange((ROWS - 1) * COLUMNS, ROWS * COLUMNS)

    # a flat strip held at one edge falls and hangs: pins stay, nothing tears, the free end ends up below
    frames, sheet = _run(binary, folder, _sheet_item(horizontal=True), _still(180))
    last = frames[-1]["now"][0]
    hang_ok = (numpy.allclose(last[pins], sheet["points"][pins], atol=1e-5) and float(last[free_end, 2].mean()) < 0.65
               and _longest_stretch(sheet, last) < 0.12)
    # ... and the same at half the frame rate
    half, _sheet = _run(binary, folder, _sheet_item(horizontal=True), _still(90), 1.0 / 30.0)
    rate_ok = float(numpy.abs(half[-1]["now"][0] - last).max()) < 0.06
    # a vertex bound at a particle goes where the particle goes
    offsets = frames[-1]["offsets"]
    follow_ok = (numpy.allclose(offsets[0], 0.0) and
                 float(numpy.abs(sheet["points"] + offsets[1:] - last).max()) < 2e-3)

    # max distance holds the cloth near the pose
    frames, sheet = _run(binary, folder, _sheet_item(horizontal=True, max_distance=0.04), _still(120))
    away = numpy.linalg.norm(frames[-1]["now"][0] - frames[-1]["skinned"][0], axis=1)
    limit_ok = float(away.max()) <= 0.0401 and float(away[free_end].min()) > 0.03

    # a capsule swung into a hanging strip pushes it out of the way
    swing = [(_identity_at(), [_identity_at(), _identity_at(0.0, -0.3 + min(index, 60) * 0.005, 0.0)]) for index in range(120)]
    frames, sheet = _run(binary, folder, _sheet_item(collider=True), swing)
    points = frames[-1]["now"][0]
    inside = [point for point in points[COLUMNS:]
              if -0.1 <= point[0] <= 0.35 and numpy.hypot(point[1], point[2] - 0.75) < 0.08 - 0.012]
    collide_ok = not inside and float(points[:, 1].mean()) > 0.02

    # the ped walks off: the cloth trails while it speeds up, hangs straight again at a steady pace (no wind drag),
    # settles after stopping; a teleport carries it along at once
    pace = 0.05  # metres per frame: 3 m/s
    walk = _still(30)
    walk += [(_identity_at(0.0, index * pace, 0.0), [_identity_at(), _identity_at()]) for index in range(1, 301)]
    walk += _still(240, ped=_identity_at(0.0, 300 * pace, 0.0)) + _still(1, ped=_identity_at(80.0, 300 * pace, 0.0))
    frames, sheet = _run(binary, folder, dict(_sheet_item(), damping=0.8), walk)
    ends = [float(frame["now"][0][free_end, 1].mean()) for frame in frames]
    inertia_ok = min(ends[30:90]) < ends[29] - 0.03 and abs(ends[329] - ends[29]) < 0.02 and abs(ends[-2] - ends[29]) < 0.02
    teleport_ok = numpy.allclose(frames[-1]["now"][0], frames[-1]["skinned"][0], atol=1e-6)

    # the pose moves the pins: the cloth comes with them and stays finite
    lifted, _sheet = _run(binary, folder, _sheet_item(), _still(60, bone=_identity_at(0.0, 0.0, 0.5)))
    pose_ok = numpy.allclose(lifted[-1]["now"][0][pins, 2], 1.5, atol=1e-5) and bool(numpy.isfinite(lifted[-1]["offsets"]).all())

    # the plugin's solver thread gives what solving in place gives; a garment switched off costs and moves nothing
    path, _sheet, _positions = _build_morph(_sheet_item(collider=True), folder)
    cloth_motion.write_motion(folder / "lane_motion.bin", [PELVIS_TAG, LEG_TAG], walk[:90], 1.0 / 60.0)
    lane = subprocess.run([str(binary), "lane", str(path), str(folder / "lane_motion.bin")], capture_output=True, text=True)
    lane_ok = lane.stdout.strip() == "same=1 off=1 fresh=1 hidden=1"

    passed = (hang_ok and rate_ok and follow_ok and limit_ok and collide_ok and inertia_ok and teleport_ok and pose_ok
              and stretch_ok and lane_ok)
    return print_status_result(label, passed, f"stretch={stretch_ok} hang={hang_ok} rate={rate_ok} follow={follow_ok} limit={limit_ok} "
                                             f"collide={collide_ok} inertia={inertia_ok} teleport={teleport_ok} pose={pose_ok} "
                                             f"thread={lane_ok} {lane.stdout.strip()}")


def _wiring_checks(print_status_result) -> bool:
    repo = Path(__file__).resolve().parents[2]

    def _source(*parts: str) -> str:
        found = repo.joinpath(*parts)
        return found.read_text(encoding="utf-8") if found.is_file() else ""

    builder = _source("scripts", "common_tools", "universal_gtav_builder.py")
    morph = _source("scripts", "vtoon_asi", "u2r", "u2r_morph_runtime.hpp")
    driver = _source("scripts", "vtoon_asi", "u2r", "u2r_animator_driver.hpp")
    editor = _source("unity_plugin", "Assets", "VRCAvatar2GTAV", "Editor", "Vrc2GtavCommandBuilder.cs")
    passed = ("morph_capture.cloth.place(" in builder and "morph_capture.cloth.tag(processed_objs)" in builder
              and "u2r_cloth::ParseSection(" in morph and "U2RClothPlayer" in morph and "PublishClothPose(natives)" in driver
              and (not editor or ("U2RClothExport.Collect(clone)" in editor and "U2RClothExport.HasCloth(" in editor)))
    return print_status_result(i18n.translate("tests.u2r_cloth_wiring"), passed)


def _pose_shape_checks(print_status_result, folder: Path) -> bool:
    """The starting state and poses Unity baked reach the imported mesh whatever its axes (mirrored x, z up)."""
    import json
    import u2r_pose_shapes as poses
    rest = numpy.array([[0.1, 0.5, 0.0], [0.2, 0.7, 0.1], [0.15, 0.9, -0.1]])
    start, opened = numpy.array([[0.0, 0.1, 0.0]] * 3), numpy.array([[0.0, 0.0, 0.2]] * 3)
    blob = b"U2PS" + struct.pack("<ii", 1, 6) + b"Tessen" + struct.pack("<i", 3)
    blob += rest.astype("<f4").tobytes() + start.astype("<f4").tobytes() + struct.pack("<ii", 1, 10) + b"u2r_pose_0"
    blob += opened.astype("<f4").tobytes()
    (folder / "a_pose_shapes.bin").write_bytes(blob)
    (folder / "bake.json").write_text(json.dumps({"pose_shape_file": str(folder / "a_pose_shapes.bin")}), encoding="utf-8")
    piece = poses.load_pose_file(poses.pose_file_of(folder / "bake.json"))[0]
    read_ok = piece["name"] == "Tessen" and piece["poses"][0][0] == "u2r_pose_0" and numpy.allclose(piece["rest"], rest)
    imported = poses.to_blender(rest, -1.0)[[2, 0, 1]] + 0.001  # other vertex order, importer rounding
    match_ok = (poses.match_vertices(imported, poses.to_blender(rest, -1.0)).tolist() == [2, 0, 1]
                and poses.match_vertices(imported + 0.05, poses.to_blender(rest, -1.0)).tolist() == [-1, -1, -1]
                and numpy.allclose(poses.to_blender(opened, -1.0)[0], [0.0, -0.2, 0.0]))
    # an avatar root scaled in the scene: the imported copy is smaller and moved, and still finds its vertices
    found, mirror, scale, shift = poses.place_cloud(poses.to_blender(rest, -1.0)[[2, 0, 1]] * 0.9 + 0.2, rest)
    match_ok = (match_ok and found.tolist() == [2, 0, 1] and mirror == -1.0 and abs(scale - 0.9) < 1e-6
                and numpy.allclose(shift, 0.2))
    # the bones the starting state moved follow the mesh: the same motion, seen in the imported (scaled, moved) scene
    quarter = [0.0, -1.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.1, 0.0, 0.0, 1.0, 0.0]
    tail = struct.pack("<ii", 1, 5) + b"Rib.1" + struct.pack("<15f", 0.1, 0.5, 0.0, *quarter)
    (folder / "b_pose_shapes.bin").write_bytes(blob + tail)
    bone = poses.load_pose_bones(folder / "b_pose_shapes.bin")[0]
    turn, offset = poses.bone_motion(bone["delta"], mirror, scale, shift)
    before = poses.to_blender(bone["rest"][None, :], mirror)[0] * scale + shift
    unity_after = bone["delta"][:, :3] @ bone["rest"] + bone["delta"][:, 3]
    match_ok = (match_ok and bone["name"] == "Rib.1" and poses.load_pose_bones(folder / "a_pose_shapes.bin") == []
                and numpy.allclose(turn @ before + offset, poses.to_blender(unity_after[None, :], mirror)[0] * scale + shift)
                and poses._same_bone("Rib.1.001", "Rib.1") and not poses._same_bone("Rib.10", "Rib.1"))
    absent_ok = poses.pose_file_of(folder / "missing.json") is None and poses.pose_file_of("") is None
    editor = Path(__file__).resolve().parents[2] / "unity_plugin" / "Assets" / "VRCAvatar2GTAV" / "Editor" / "U2RClothExport.cs"
    source = editor.read_text(encoding="utf-8-sig") if editor.is_file() else ""
    wired_ok = not source or ("class U2RPoseShapeExport" in source and '"U2PS"' in source and '"u2r_pose_"' in source
                              and "Moved(clone, restPlaces)" in source and "Hang(clone, pieces)" in source)
    builder = (Path(__file__).parent / "universal_gtav_builder.py").read_text(encoding="utf-8")
    # an avatar without a Unity bake (given as a ZIP) has no path: asking for one would stop its build
    wired_ok = (wired_ok and poses.pose_file_of(None) is None
                and 'to_host_path(anim_info.get(' not in builder and 'to_host_path(bake_file or' not in builder)
    return print_status_result(i18n.translate("tests.u2r_pose_shapes"), read_ok and match_ok and absent_ok and wired_ok,
                               f"read={read_ok} match={match_ok} absent={absent_ok} wired={wired_ok}")


def run_cloth_checks(print_status_result) -> bool:
    with tempfile.TemporaryDirectory(prefix="u2r_cloth_") as tmp:
        folder = Path(tmp)
        return (_export_checks(print_status_result, folder) & _solver_checks(print_status_result, folder)
                & _wiring_checks(print_status_result) & _pose_shape_checks(print_status_result, folder))
