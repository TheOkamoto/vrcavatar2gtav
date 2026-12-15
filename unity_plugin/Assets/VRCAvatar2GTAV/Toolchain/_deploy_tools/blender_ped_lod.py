"""
blender_ped_lod.py
==================
Low level of detail for exported peds, run inside Blender right before the Sollumz export.

The game's own peds ship a `high` and a `low` drawable model (a low is 2-5% of the high triangles) and the engine
may switch to the low one for peds far from the camera. Avatars only had the `high` model. `attach_low_lod` adds a decimated copy as the `low` model of the same
object: same material slots (one shader group per drawable), same vertex groups (skin weights), same UV and colour
layers, so the VToon draw hook sees the same materials and slots in both models.

The distances are not set here: stock ped drawables keep 9998 for every level and the engine picks the model itself.
Measured in game (15/12/2026, normal camera FOV, VToon draw hook): with a high model only, or with high + a medium model
(54-60k triangles, tried and dropped), the engine drew the HIGH model for a ped from 8 m to ~70 m: visualsettings.dat says
`ped.lod.distance` 25/50/80 m, yet the medium and low models were not picked in that range. From ~75 m the ped is still
on screen but no longer goes through the ped shaders the VToon hook watches (what it draws there was not identified). The low
model matches the stock layout and costs ~0.5 MiB per .ydd; no GPU gain was measured. `VRC2GTAV_NO_LOD=1` skips it.
"""
import os
from typing import Any, Optional

LOW_LOD_MIN_SOURCE_TRIANGLES = 4000   # below this the high model is cheap enough already
LOW_LOD_RATIO = 0.03                  # of the high triangles (stock peds: 2-5%)
LOW_LOD_MIN_TRIANGLES = 1500
LOW_LOD_MAX_TRIANGLES = 12000         # a very heavy avatar still gets a low that is cheap to draw


def triangle_count(mesh: Any) -> int:
    return sum(len(poly.vertices) - 2 for poly in mesh.polygons)


def low_lod_target(source_triangles: int) -> int:
    """Triangles wanted in the low model for a high model of `source_triangles` (0 = no low model)."""
    if source_triangles < LOW_LOD_MIN_SOURCE_TRIANGLES:
        return 0
    return int(max(LOW_LOD_MIN_TRIANGLES, min(LOW_LOD_MAX_TRIANGLES, source_triangles * LOW_LOD_RATIO)))


def attach_low_lod(bpy: Any, model_obj: Any, label: str = "") -> Optional[Any]:
    """Give `model_obj` its `low` Sollumz LOD model (skipped when not worth it); returns the low mesh or None."""
    return _attach_level(bpy, model_obj, label, "low", low_lod_target(triangle_count(model_obj.data)))


def _attach_level(bpy: Any, model_obj: Any, label: str, level: str, target: int) -> Optional[Any]:
    """Set a decimated copy of `model_obj`'s mesh as its `level` ('medium' or 'low') Sollumz LOD; the new mesh, or None if skipped."""
    source_mesh = model_obj.data
    source_triangles = triangle_count(source_mesh)
    name = label or model_obj.name
    if target <= 0:
        print(f"[LOD] {name}: {source_triangles} triangles, no {level} model needed", flush=True)
        return None
    if getattr(source_mesh, "shape_keys", None):
        print(f"[LOD] WARNING {name}: the mesh has shape keys, which the decimate modifier cannot handle; no {level} model", flush=True)
        return None
    # decimate a throw-away copy of the object (keeps vertex groups, materials and attribute layers) without the armature
    scratch_obj = model_obj.copy()
    scratch_obj.data = source_mesh.copy()
    scratch_obj.parent = None
    for modifier in list(scratch_obj.modifiers):
        scratch_obj.modifiers.remove(modifier)
    bpy.context.collection.objects.link(scratch_obj)
    try:
        decimate = scratch_obj.modifiers.new("LowLodDecimate", "DECIMATE")
        decimate.decimate_type = "COLLAPSE"
        decimate.ratio = max(0.001, min(1.0, target / float(source_triangles)))
        decimate.use_collapse_triangulate = True
        depsgraph = bpy.context.evaluated_depsgraph_get()
        lod_mesh = bpy.data.meshes.new_from_object(scratch_obj.evaluated_get(depsgraph), preserve_all_data_layers=True, depsgraph=depsgraph)
    finally:
        scratch_data = scratch_obj.data
        bpy.data.objects.remove(scratch_obj, do_unlink=True)
        bpy.data.meshes.remove(scratch_data)
    lod_mesh.name = f"{source_mesh.name}_{level}"
    lod_triangles = triangle_count(lod_mesh)
    if len(lod_mesh.materials) != len(source_mesh.materials):
        print(f"[LOD] WARNING {name}: the {level} model lost material slots ({len(lod_mesh.materials)} of {len(source_mesh.materials)}); no {level} model", flush=True)
        bpy.data.meshes.remove(lod_mesh)
        return None
    if lod_triangles <= 0:
        print(f"[LOD] WARNING {name}: the {level} model came out empty; no {level} model", flush=True)
        bpy.data.meshes.remove(lod_mesh)
        return None
    try:
        getattr(model_obj.sz_lods, level).mesh = lod_mesh
    except Exception:
        bpy.data.meshes.remove(lod_mesh)  # no orphan mesh when this Sollumz has no `sz_lods`
        raise
    print(f"[LOD] {name}: {level} model {lod_triangles} triangles (high {source_triangles})", flush=True)
    return lod_mesh


def convert_with_low_lod(bpy: Any, convert_obj_to_model: Any, model_obj: Any, label: str = "") -> None:
    """Sollumz `convert_obj_to_model` plus the low model; `VRC2GTAV_NO_LOD=1` leaves the low model out (to compare builds)."""
    convert_obj_to_model(model_obj)
    if str(os.environ.get("VRC2GTAV_NO_LOD", "")).strip().lower() not in ("1", "true", "yes"):
        try:
            attach_low_lod(bpy, model_obj, label)
        except Exception as lod_error:  # the low model is an extra: a failure must never stop the build
            print(f"[LOD] WARNING {label}: no low model ({lod_error})", flush=True)
