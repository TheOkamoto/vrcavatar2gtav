"""Unity-space default local transforms of the nodes of an imported FBX, and prefab overrides applied on top of them.

A Model PrefabInstance (an .fbx dragged into a prefab or scene) may override the local position / rotation / scale
of its root and of any node inside it: an outfit pack sets where an accessory hangs (root) and how its own bones sit
(e.g. a Casket tilted 26 degrees behind the head). The overrides target Unity fileIDs (unity_fbx_fileid_layer.py), so
the default values come from the FBX Model nodes, converted the way Unity's ModelImporter does: right- to left-handed
(x negated), positions times the file unit scale. Only Y-up files get internal bone corrections; the root override
works for every file. Generic: FBX properties and Unity overrides only, nothing per avatar.
"""

import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

Trs = Tuple[Tuple[float, float, float], Tuple[float, float, float, float], Tuple[float, float, float]]
IDENTITY_TRS: Trs = ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0), (1.0, 1.0, 1.0))
_CACHE: Dict[str, Dict[str, Trs]] = {}


def _euler_xyz_to_quat(angles_deg: Sequence[float]) -> Tuple[float, float, float, float]:
    """FBX eXYZ Euler (X applied first) as a right-handed quaternion (x, y, z, w)."""
    half_x, half_y, half_z = (math.radians(float(angle)) * 0.5 for angle in angles_deg)
    cos_x, sin_x, cos_y, sin_y, cos_z, sin_z = math.cos(half_x), math.sin(half_x), math.cos(half_y), math.sin(half_y), math.cos(half_z), math.sin(half_z)
    # q = qz * qy * qx
    return (
        sin_x * cos_y * cos_z - cos_x * sin_y * sin_z,
        cos_x * sin_y * cos_z + sin_x * cos_y * sin_z,
        cos_x * cos_y * sin_z - sin_x * sin_y * cos_z,
        cos_x * cos_y * cos_z + sin_x * sin_y * sin_z,
    )


def _quat_mul(first: Sequence[float], second: Sequence[float]) -> Tuple[float, float, float, float]:
    import modular_avatar_yaml_layer

    return modular_avatar_yaml_layer._quat_mul_unity(tuple(first), tuple(second))


def _file_unit_scale(fbx_path: Path) -> Tuple[float, Dict[str, float]]:
    import unity_scene_helper

    fbx_props = unity_scene_helper._read_fbx_global_settings_properties(fbx_path)
    global_scale, use_file_scale = 1.0, True
    try:
        meta_text = Path(str(fbx_path) + ".meta").read_text(encoding="utf-8", errors="ignore")
        scale_match = re.search(r"^\s*globalScale:\s*([-+0-9.eE]+)", meta_text, re.MULTILINE)
        file_match = re.search(r"^\s*useFileScale:\s*(\d+)", meta_text, re.MULTILINE)
        global_scale = float(scale_match.group(1)) if scale_match else 1.0
        use_file_scale = int(file_match.group(1)) != 0 if file_match else True
    except (OSError, ValueError):
        pass
    return global_scale * ((float(fbx_props.get("UnitScaleFactor", 1.0)) * 0.01) if use_file_scale else 1.0), fbx_props


def fbx_unity_local_trs(fbx_path: Path) -> Dict[str, Trs]:
    """`{node path: Unity local TRS}` of a binary Y-up FBX ("" = the model root, identity); empty when unsupported."""
    cache_key = str(fbx_path)
    if cache_key in _CACHE:
        return _CACHE[cache_key]
    import blendshape_unity_yaml_layer
    import unity_fbx_fileid_layer

    local_map: Dict[str, Trs] = {}
    raw_nodes = blendshape_unity_yaml_layer._read_binary_fbx_objects_and_connections(Path(fbx_path), with_object_children=True)
    unit_scale, fbx_props = _file_unit_scale(Path(fbx_path))
    if raw_nodes and int(round(fbx_props.get("UpAxis", 1.0))) == 1 and fbx_props.get("UpAxisSign", 1.0) > 0:
        object_nodes = raw_nodes[0]
        node_paths = unity_fbx_fileid_layer.fbx_node_paths_by_model_id(Path(fbx_path))
        for node_name, props, kids in object_nodes:
            if node_name != "Model" or not props or props[0] not in node_paths:
                continue
            prop_vals: Dict[str, List[float]] = {}
            for kid_name, _kid_props, kid_kids in kids:
                if kid_name != "Properties70":
                    continue
                for prop_name, prop_args, _prop_kids in kid_kids:
                    if prop_name == "P" and len(prop_args) >= 5 and isinstance(prop_args[0], str):
                        prop_vals[prop_args[0]] = [float(val) for val in prop_args[4:] if isinstance(val, (int, float)) and not isinstance(val, bool)]
            trans_val = (prop_vals.get("Lcl Translation") or [0.0, 0.0, 0.0])[:3]
            rot_quat = _euler_xyz_to_quat((prop_vals.get("Lcl Rotation") or [0.0, 0.0, 0.0])[:3])
            pre_rot = prop_vals.get("PreRotation")
            if pre_rot and any(abs(val) > 1e-6 for val in pre_rot[:3]):
                rot_quat = _quat_mul(_euler_xyz_to_quat(pre_rot[:3]), rot_quat)
            post_rot = prop_vals.get("PostRotation")
            if post_rot and any(abs(val) > 1e-6 for val in post_rot[:3]):
                post_quat = _euler_xyz_to_quat(post_rot[:3])
                rot_quat = _quat_mul(rot_quat, (-post_quat[0], -post_quat[1], -post_quat[2], post_quat[3]))
            scale_val = (prop_vals.get("Lcl Scaling") or [1.0, 1.0, 1.0])[:3]
            # right-handed FBX -> left-handed Unity: x negated, quaternion (x, -y, -z, w)
            local_map[node_paths[props[0]]] = (
                (-trans_val[0] * unit_scale, trans_val[1] * unit_scale, trans_val[2] * unit_scale),
                (rot_quat[0], -rot_quat[1], -rot_quat[2], rot_quat[3]),
                (scale_val[0], scale_val[1], scale_val[2]),
            )
        local_map[""] = IDENTITY_TRS
    _CACHE[cache_key] = local_map
    return local_map


def apply_trs_override(default_trs: Trs, override: Optional[Dict[str, Dict[str, float]]]) -> Trs:
    """Unity local TRS with the overridden components (`m_LocalPosition.x` ...) replaced."""
    if not override:
        return default_trs
    pos_val, rot_val, scale_val = (list(part) for part in default_trs)
    for prop_key, target_list, axes in (("m_LocalPosition", pos_val, "xyz"), ("m_LocalRotation", rot_val, "xyzw"), ("m_LocalScale", scale_val, "xyz")):
        for axis_idx, axis_tok in enumerate(axes):
            if axis_tok in override.get(prop_key, {}):
                target_list[axis_idx] = float(override[prop_key][axis_tok])
    return (tuple(pos_val), tuple(rot_val), tuple(scale_val))  # type: ignore[return-value]


def _trs_matrix(trs: Trs) -> List[List[float]]:
    import modular_avatar_yaml_layer

    # Unity-space matrix: F4 @ U @ F4^T is the Blender one, so undo F4 on both sides
    blender_rows = modular_avatar_yaml_layer.unity_trs_to_blender_matrix_rows(trs, is_bone=False)
    return _mul4(_mul4(_F4_T, blender_rows), _F4)


_F4 = [[-1.0, 0.0, 0.0, 0.0], [0.0, 0.0, -1.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 0.0, 1.0]]
_F4_T = [[-1.0, 0.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, -1.0, 0.0, 0.0], [0.0, 0.0, 0.0, 1.0]]


def _mul4(left_mat: List[List[float]], right_mat: List[List[float]]) -> List[List[float]]:
    return [[sum(left_mat[row_idx][mid_idx] * right_mat[mid_idx][col_idx] for mid_idx in range(4)) for col_idx in range(4)] for row_idx in range(4)]


def _inverse_affine(mat: List[List[float]]) -> List[List[float]]:
    (m00, m01, m02), (m10, m11, m12), (m20, m21, m22) = (row[:3] for row in mat[:3])
    det_val = m00 * (m11 * m22 - m12 * m21) - m01 * (m10 * m22 - m12 * m20) + m02 * (m10 * m21 - m11 * m20)
    if abs(det_val) < 1e-12:
        return [[1.0 if row_idx == col_idx else 0.0 for col_idx in range(4)] for row_idx in range(4)]
    inv_det = 1.0 / det_val
    inv3 = [
        [(m11 * m22 - m12 * m21) * inv_det, (m02 * m21 - m01 * m22) * inv_det, (m01 * m12 - m02 * m11) * inv_det],
        [(m12 * m20 - m10 * m22) * inv_det, (m00 * m22 - m02 * m20) * inv_det, (m02 * m10 - m00 * m12) * inv_det],
        [(m10 * m21 - m11 * m20) * inv_det, (m01 * m20 - m00 * m21) * inv_det, (m00 * m11 - m01 * m10) * inv_det],
    ]
    trans_col = [mat[row_idx][3] for row_idx in range(3)]
    return [inv3[row_idx] + [-sum(inv3[row_idx][col_idx] * trans_col[col_idx] for col_idx in range(3))] for row_idx in range(3)] + [[0.0, 0.0, 0.0, 1.0]]


def fbx_mesh_node_paths(fbx_path: Path) -> set:
    """Node paths of the FBX Models of type "Mesh" (renderer objects, never bones)."""
    cache_key = f"mesh|{fbx_path}"
    if cache_key not in _CACHE:
        import blendshape_unity_yaml_layer
        import unity_fbx_fileid_layer

        raw_nodes = blendshape_unity_yaml_layer._read_binary_fbx_objects_and_connections(Path(fbx_path))
        node_paths = unity_fbx_fileid_layer.fbx_node_paths_by_model_id(Path(fbx_path)) if raw_nodes else {}
        _CACHE[cache_key] = {
            node_paths[props[0]]: IDENTITY_TRS for node_name, props, _kids in (raw_nodes[0] if raw_nodes else ())
            if node_name == "Model" and len(props) >= 3 and props[0] in node_paths and str(props[2]).split("\x00")[0] == "Mesh"
        }
    return set(_CACHE[cache_key])


def instance_root_and_bone_deltas(fbx_path: Path, transform_overrides: Dict[str, Dict[str, Any]]) -> Tuple[Trs, Dict[str, List[List[float]]]]:
    """Root local TRS of a Model PrefabInstance and, per node under an overridden node, the Blender-space correction
    `F4 @ (L_over @ L_default^-1) @ F4^T` (node transforms relative to the model root) its skinned vertices need."""
    import unity_fbx_fileid_layer

    root_override = transform_overrides.get(unity_fbx_fileid_layer.unity_model_file_id("Transform", ""))
    root_trs = apply_trs_override(IDENTITY_TRS, root_override)
    local_map = fbx_unity_local_trs(Path(fbx_path))
    over_paths = {
        node_path for node_path in local_map
        if node_path and unity_fbx_fileid_layer.unity_model_file_id("Transform", node_path) in transform_overrides
    }
    if not over_paths:
        return root_trs, {}
    deltas: Dict[str, List[List[float]]] = {}
    # deltas are looked up by bone name: a mesh object named like a bone (Casket mesh vs Armature/Casket) must not take its slot
    mesh_paths = fbx_mesh_node_paths(Path(fbx_path))
    for node_path in sorted(local_map, key=lambda path_val: path_val.count("/")):
        if not node_path or node_path in mesh_paths or not any(node_path == over_path or node_path.startswith(over_path + "/") for over_path in over_paths):
            continue
        segs = node_path.split("/")
        chain_default = chain_over = [[1.0 if row_idx == col_idx else 0.0 for col_idx in range(4)] for row_idx in range(4)]
        for seg_count in range(1, len(segs) + 1):
            sub_path = "/".join(segs[:seg_count])
            default_trs = local_map.get(sub_path, IDENTITY_TRS)
            over_trs = apply_trs_override(default_trs, transform_overrides.get(unity_fbx_fileid_layer.unity_model_file_id("Transform", sub_path)))
            chain_default = _mul4(chain_default, _trs_matrix(default_trs))
            chain_over = _mul4(chain_over, _trs_matrix(over_trs))
        unity_delta = _mul4(chain_over, _inverse_affine(chain_default))
        deltas.setdefault(segs[-1], _mul4(_mul4(_F4, unity_delta), _F4_T))
    return root_trs, deltas
