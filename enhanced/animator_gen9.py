"""Apply one evaluated VRChat startup pose to the Gen9 drawable before packaging."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

import numpy


def pose_mesh(vertices, indices, pose):
    """Keep counts and buffers stable for the VToon geometry filter."""
    if pose.shape != (len(vertices), 4) or not numpy.isfinite(pose).all():
        raise ValueError("Invalid Animator vertex data")
    if not numpy.isin(pose[:, 3], [0, 1]).all():
        raise ValueError("Invalid Animator visibility")
    if indices.size % 3 or (indices.size and (indices.min() < 0 or indices.max() >= len(vertices))):
        raise ValueError("Invalid triangle list")
    triangles = indices.reshape(-1, 3).copy()
    removed = pose[triangles, 3].any(axis=1)
    triangles[removed] = 0
    indices[...] = triangles.reshape(indices.shape)
    vertices[...] += pose[:, :3]
    return int(removed.sum())


def apply_startup_pose(gen9, path, source, ped):
    runtime = source.parent / "animator_runtime"
    if not (runtime / "u2r_morph.bin").is_file():
        return
    if not (runtime / "animator_manifest.json").is_file():
        return
    exe = Path(__file__).resolve().parents[2] / "staging/enhanced_vtoon/vtoon_animator.exe"
    if not exe.is_file():
        print("[Animator] missing vtoon_animator.exe (enhanced/vtoon/build_animator.bat)", flush=True)
        return
    metadata = json.loads((runtime / "animator_manifest.json").read_text(encoding="utf-8-sig"))
    baked = metadata.get("modular_avatar_summary", {}).get("ndmf_baked", False)
    print(f"[Animator] {ped} NDMF={baked} playable={metadata.get('summary', {}).get('playable_layer_count', 0)} layers", flush=True)
    dictionary = gen9.DrawableDictionary.import_rsc(str(path)).result
    geos = [geom for drawable in dictionary.drawables.values() for lod, group in drawable.lods.items()
            if lod.name == "HIGH" for model in group.models for geom in model.geometries]
    if not geos:
        raise ValueError("Missing HIGH avatar geometry")
    with tempfile.TemporaryDirectory(dir=path.parent) as work:
        raw, output = Path(work)/"in.bin", Path(work)/"out.bin"
        points = numpy.concatenate([geometry.vb.buffer["POSITION0"][:, :3] for geometry in geos])
        points.astype("<f4").tofile(raw)
        command = [str(exe), str(runtime), ped, str(raw), str(output)]
        settings = runtime / "startup_parameters.txt"
        if settings.exists():
            command.append(str(settings))
        subprocess.run(command, check=True)
        pose = numpy.fromfile(output, dtype="<f4").reshape(-1, 4)
        if len(pose) != len(points):
            raise ValueError("Animator vertex count mismatch")
        cursor = removed = 0
        for geo in geos:
            vertices = geo.vb.buffer["POSITION0"][:, :3]
            removed += pose_mesh(vertices, geo.ib.indices, pose[cursor:cursor+len(vertices)])
            cursor += len(vertices)
        tmp = Path(work)/path.name
        expected = [(geometry.ib.indices.copy(),geometry.vb.buffer["POSITION0"].copy()) for geometry in geos]
        gen9.DrawableDictionary.export_rsc(dictionary, str(tmp))
        # Check the actual serialized data. A stale vertex/index view must not
        # silently publish an avatar with multiple variants still visible.
        loaded = gen9.DrawableDictionary.import_rsc(str(tmp)).result
        check = [geometry for drawable in loaded.drawables.values() for lod, group in drawable.lods.items()
                 if lod.name == "HIGH" for model in group.models for geometry in model.geometries]
        if len(check) != len(geos):
            raise ValueError("Animator output geometry mismatch")
        for (indices, positions), reloaded in zip(expected, check):
            if not numpy.array_equal(indices, reloaded.ib.indices) or not numpy.array_equal(
                    positions, reloaded.vb.buffer["POSITION0"]):
                raise ValueError("Animator output does not match the evaluated pose")
        os.replace(tmp,path)
        print(f"[Animator] {ped} hidden triangles={removed} HIGH meshes={len(geos)}", flush=True)
