"""
outline_hull_layer.py
=====================
Optional lilToon-style inverted-hull outline, per avatar slot option `outline_hull` (0 = off, the
default; 1 = the material's own lilToon width; 2 = twice as thick, and so on).

The screen-space outline of GTAVVToon.asi already draws the lilToon line for every slot; the hull is
real geometry on top of it, so it costs polygons out of the same RPF7 ped budget (the budget pass
then trims other meshes harder) and is meant for avatars with polygons to spare.

Atlas side (plain Python, `universal_atlas_builder.py`): every material that uses a lilToon outline
shader gets a flat swatch of its `_OutlineColor`, registered as material `vtoon_outline_hull_<n>`
(one per colour), and `atlas_manifest.json` gains `outline_hull` = {material: {hull_mat, width_metres}}.

Blender side (`universal_gtav_builder.py`, before the poly budget): the faces of those materials are
copied, pushed out along the smoothed vertex normal by `_OutlineWidth * 0.01` (lilToon's object-space
offset, in metres) times the option, wound the other way so only the back of the shell is drawn
(the cull-front pass of lilToon), and moved onto the swatch material with every UV on its centre.
Like lilToon, the push is scaled per vertex by the red channel of `_OutlineWidthMask` (it keeps the
line off the eyes and the inner face), and by vertex colour red when `_OutlineVertexR2Width` is 1;
shell faces whose corners are all masked out are dropped.
"""

from typing import Any, Callable, Dict, List, Sequence, Tuple

OUTLINE_HULL_PREFIX = "vtoon_outline_hull_"
LILTOON_WIDTH_TO_METRES = 0.01


def collect_outline_hull_tiles(
    materials_map: Dict[str, Dict[str, Any]], hull_scale: float
) -> Tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """Return (atlas tile entries, {material: {hull_mat, width_metres}}) for lilToon outline materials."""
    if float(hull_scale or 0.0) <= 0.0:
        return [], {}
    import vtoon_profile_helper

    tiles_by_colour: Dict[Tuple[int, int, int], Dict[str, Any]] = {}
    hull_specs: Dict[str, Dict[str, Any]] = {}
    for mat_name in sorted(materials_map):
        mat_info = materials_map[mat_name] or {}
        mat_path = str(mat_info.get("mat_path", "") or "")
        if mat_info.get("is_body_alpha_overlay") or not mat_path:
            continue
        parsed_mat = vtoon_profile_helper.parse_liltoon_mat_file(mat_path)
        width_val = float(vtoon_profile_helper.outline_fields_from_mat(parsed_mat)["outline_width"])
        if width_val <= 0.0:
            continue
        raw_col = parsed_mat.get("colors", {}).get("_OutlineColor") or (0.6, 0.56, 0.73, 1.0)
        colour_key = tuple(max(0, min(255, int(round(float(chan) * 255.0)))) for chan in raw_col[:3])
        if colour_key not in tiles_by_colour:
            tiles_by_colour[colour_key] = {
                "main_tex": "__SOLID_COLOR__",
                "color_rgba": [chan / 255.0 for chan in colour_key] + [1.0],
                "alpha_mode": "opaque",
                "render_queue": 2000,
                "is_double_sided": False,
                "mat_path": "",
                "materials": [f"{OUTLINE_HULL_PREFIX}{len(tiles_by_colour)}"],
            }
        hull_specs[mat_name] = {
            "hull_mat": tiles_by_colour[colour_key]["materials"][0],
            "width_metres": width_val * LILTOON_WIDTH_TO_METRES * float(hull_scale),
            "width_mask": resolve_width_mask_path(parsed_mat, mat_path),
            "vertex_r_width": parsed_mat.get("floats", {}).get("_OutlineVertexR2Width", 0.0) == 1.0,
        }
    return list(tiles_by_colour.values()), hull_specs


def resolve_width_mask_path(parsed_mat: Dict[str, Any], mat_path: str) -> str:
    """Absolute path of the material's `_OutlineWidthMask` texture, or "" when it has none."""
    mask_guid = str(parsed_mat.get("tex_guids", {}).get("_OutlineWidthMask", "") or "")
    if not mask_guid:
        return ""
    from pathlib import Path

    import unity_hair_bake_layer

    mask_path = unity_hair_bake_layer.resolve_unity_guid(mask_guid, Path(mat_path))
    return str(mask_path) if mask_path and Path(mask_path).is_file() else ""


def load_width_mask(bpy_module: Any, mask_path: str) -> Callable[[Any], float]:
    """Return uv -> mask red (nearest texel, wrapped), or a constant 1.0 when the mask cannot be read."""
    import numpy

    try:
        mask_img = bpy_module.data.images.load(mask_path, check_existing=True)
        width_px, height_px = int(mask_img.size[0]), int(mask_img.size[1])
        rgba_vals = numpy.empty(width_px * height_px * 4, dtype=numpy.float32)
        mask_img.pixels.foreach_get(rgba_vals)
    except (RuntimeError, OSError, ValueError):
        return lambda uv_val: 1.0
    if width_px <= 0 or height_px <= 0:
        return lambda uv_val: 1.0
    red_vals = rgba_vals[0::4].tolist()
    return lambda uv_val: red_vals[(int(uv_val[1] % 1.0 * height_px) % height_px) * width_px + int(uv_val[0] % 1.0 * width_px) % width_px]


def add_outline_hull_faces(
    bpy_module: Any,
    mesh_objects: Sequence[Any],
    hull_specs: Dict[str, Dict[str, Any]],
    material_name_of: Callable[[Any], str],
) -> int:
    """Add the inverted hull shell to every face whose material has a hull spec; return the face count."""
    import bmesh
    from mathutils import Vector

    if not hull_specs:
        return 0
    added_total = 0
    for mesh_obj in mesh_objects:
        mesh_data = getattr(mesh_obj, "data", None)
        if getattr(mesh_obj, "type", None) != "MESH" or mesh_data is None or not mesh_data.polygons:
            continue
        slot_jobs: List[Tuple[int, int, float, Dict[str, Any]]] = []
        for slot_idx, mat_item in enumerate(list(mesh_data.materials)):
            spec = hull_specs.get(material_name_of(mat_item)) if mat_item is not None else None
            if not spec:
                continue
            hull_mat = bpy_module.data.materials.get(spec["hull_mat"]) or bpy_module.data.materials.new(spec["hull_mat"])
            hull_mat["vrc2gtav_mat_name"] = spec["hull_mat"]
            if hull_mat.name not in [mat_ref.name for mat_ref in mesh_data.materials if mat_ref is not None]:
                mesh_data.materials.append(hull_mat)
            hull_slot = [mat_ref.name if mat_ref else "" for mat_ref in mesh_data.materials].index(hull_mat.name)
            slot_jobs.append((slot_idx, hull_slot, float(spec["width_metres"]), spec))
        if not slot_jobs:
            continue
        hull_bmesh = bmesh.new()
        hull_bmesh.from_mesh(mesh_data)
        hull_bmesh.normal_update()
        shape_layers = list(hull_bmesh.verts.layers.shape.values())
        uv_layer = hull_bmesh.loops.layers.uv.active
        colour_layer = hull_bmesh.loops.layers.color.active
        for src_slot, hull_slot, width_metres, spec in slot_jobs:
            src_faces = [face_item for face_item in hull_bmesh.faces if face_item.material_index == src_slot]
            if not src_faces:
                continue
            mask_lookup = load_width_mask(bpy_module, spec["width_mask"]) if spec.get("width_mask") and uv_layer is not None else None
            dup_geom = bmesh.ops.duplicate(hull_bmesh, geom=src_faces).get("geom", ())
            dup_faces = [elem for elem in dup_geom if isinstance(elem, bmesh.types.BMFace)]
            normal_sum: Dict[Any, Vector] = {}
            width_scale: Dict[Any, float] = {}
            for face_item in dup_faces:
                face_item.material_index = hull_slot
                for loop_item in face_item.loops:
                    normal_sum.setdefault(loop_item.vert, Vector((0.0, 0.0, 0.0)))
                    normal_sum[loop_item.vert] += face_item.normal * face_item.calc_area()
                    loop_scale = float(mask_lookup(loop_item[uv_layer].uv)) if mask_lookup is not None else 1.0
                    if spec.get("vertex_r_width") and colour_layer is not None:
                        loop_scale *= float(loop_item[colour_layer][0])
                    width_scale[loop_item.vert] = min(width_scale.get(loop_item.vert, 1.0), loop_scale)
                    if uv_layer is not None:
                        loop_item[uv_layer].uv = (0.5, 0.5)
            masked_out = [face_item for face_item in dup_faces if all(width_scale[vert_item] < 0.02 for vert_item in face_item.verts)]
            if masked_out:
                bmesh.ops.delete(hull_bmesh, geom=masked_out, context="FACES")
                dup_faces = [face_item for face_item in dup_faces if face_item.is_valid]
                normal_sum = {vert_item: accum_vec for vert_item, accum_vec in normal_sum.items() if vert_item.is_valid}
            for vert_item, accum_vec in normal_sum.items():
                push_vec = (accum_vec.normalized() if accum_vec.length_squared > 1e-20 else vert_item.normal) * width_metres * width_scale[vert_item]
                vert_item.co += push_vec
                for shape_layer in shape_layers:
                    vert_item[shape_layer] = vert_item[shape_layer] + push_vec
            bmesh.ops.reverse_faces(hull_bmesh, faces=dup_faces)
            added_total += len(dup_faces)
        hull_bmesh.to_mesh(mesh_data)
        hull_bmesh.free()
        mesh_data.update()
    print(f"[Outline] Inverted hull: {added_total} faces on {len(hull_specs)} lilToon outline materials", flush=True)
    return added_total
