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


RUNTIME_POSE_ENV = "U2R_RUNTIME_POSE"
SIDECAR_NAME = "u2r_gen9_vertices.bin"


def runtime_pose_enabled():
    """By default (the M2 is on in the plugin) the mesh keeps every vertex and triangle as converted and the plugin (m2_morph) applies the pose, the toggles and the cloth
    at run time, as the Legacy does; the sidecar with the original vertices is written. With U2R_RUNTIME_POSE=0 the startup pose is baked into the HIGH mesh and the
    triangles of the switched off parts are removed (what avatars need when the plugin does not run the M2: `m2_morph = 0` in VToonTrace.ini)."""
    return os.environ.get(RUNTIME_POSE_ENV, "").strip() != "0"


def all_geometries(dictionary):
    return [geom for drawable in dictionary.drawables.values() for lod, group in drawable.lods.items() for model in group.models for geom in model.geometries]


MAX_INDEX_COUNT = 2 ** 31 - 1  # the index count of a geometry is a 32-bit field


def geometry_key(geometry):
    buffer = geometry.vb.buffer
    return (len(geometry.ib.indices), buffer.dtype.itemsize, len(buffer) * buffer.dtype.itemsize)


def other_avatar_keys(runtime, ped=""):
    """The mesh keys of the OTHER avatars: the packages that sit beside this one (`<npcs>/<avatar>/5_rpf_package/...`). Taken from what each one has: its sidecar, its
    mesh_keys.txt, and the rows of its draw filter (for a package converted before the list existed). The plugin finds a mesh by its key in the whole game, whoever the
    avatar is and whether it has a sidecar or not, so a key two avatars share leaves both unposed or, when one of them has no sidecar, writes the vertices of one over the
    mesh of the other (audit 66 final: Opus 1, twice)."""
    import u2r_gen9_sidecar as sidecar
    package = Path(runtime).parent.parent
    taken = set()
    try:
        neighbours = sorted(package.parent.iterdir())
    except OSError:
        return taken
    for other in neighbours:
        if other == package or not other.is_dir():
            continue
        for candidate in (other / "5_rpf_package" / "animator_runtime", other / "animator_runtime"):
            try:
                taken.update(sidecar.read_keys((candidate / SIDECAR_NAME).read_bytes()))
            except (OSError, ValueError):
                pass
        taken.update(sidecar.package_keys(other))
    return taken


def write_mesh_keys(gen9, paths, package):
    """<package>/mesh_keys.txt from the FINAL drawables of the conversion (the index counts and the vertex bytes do not change after the pose step): the other avatars read it."""
    keys = set()
    for path in paths:
        try:
            loaded = gen9.DrawableDictionary.import_rsc(str(path)).result
        except Exception:  # a file that is not a drawable dictionary has no meshes to tell
            continue
        keys.update(geometry_key(geometry) for geometry in all_geometries(loaded))
    Path(package).mkdir(parents=True, exist_ok=True)
    (Path(package) / "mesh_keys.txt").write_text("".join(f"{indices} {stride} {size}\n" for indices, stride, size in sorted(keys)), encoding="utf-8")
    return len(keys)


def separate_twin_meshes(geometries, taken=frozenset(), twins=True):
    """The plugin finds a mesh in the game's vertex pool by (index count, stride, bytes), so two meshes with the same three numbers cannot be told apart and would be
    left out of the sidecar: every toggle and shape on them would never be applied (a hidden staff drawn all the same). The k-th mesh of such a group gets k degenerate
    triangles appended (three indices that repeat vertex 0: no area, never drawn), which changes its index count and nothing else. A key that `taken` holds (another
    avatar has it: `other_avatar_keys`) is not kept by any mesh of this one: every mesh with it is moved too (`twins` False: only those, the twins of this avatar are left). Returns how many meshes were
    changed; only a mesh whose index count would pass the 32-bit count field of the drawable stays a twin (write_runtime_sidecar then leaves it out): an index
    of 16 bits limits the vertex NUMBERS to 65535, not how many indices a mesh has."""
    changed = 0
    for _ in range(64):
        groups = {}
        for geometry in geometries:
            groups.setdefault(geometry_key(geometry), []).append(geometry)
        moved = False
        for key, group in groups.items():
            if key not in taken and not twins:
                continue
            for rank, geometry in enumerate(group if key in taken else group[1:], 1):
                indices = geometry.ib.indices
                if len(indices) + 3 * rank > MAX_INDEX_COUNT:
                    continue
                geometry.ib.indices = numpy.concatenate([indices, numpy.zeros(3 * rank, dtype=indices.dtype)])
                changed += 1
                moved = True
        if not moved:
            break
    return changed


def write_runtime_sidecar(dictionary, runtime, exe, ped, work):
    """u2r_gen9_vertices.bin: the ORIGINAL vertex bytes of every mesh of every LOD and the id each vertex has in u2r_morph.bin (see u2r_gen9_sidecar.py)."""
    import u2r_gen9_sidecar as sidecar
    geos = all_geometries(dictionary)
    if not geos:
        raise ValueError("Missing avatar geometry")
    raw, ids_path, pose_path = Path(work) / "all.bin", Path(work) / "ids.bin", Path(work) / "pose.bin"
    points = numpy.concatenate([geometry.vb.buffer["POSITION0"][:, :3] for geometry in geos])
    points.astype("<f4").tofile(raw)
    subprocess.run([str(exe), str(runtime), ped, str(raw), str(pose_path), "--ids", str(ids_path)], check=True)
    ids = numpy.fromfile(ids_path, dtype="<i4")
    if len(ids) != len(points):
        raise ValueError("Animator vertex id count mismatch")
    fresh, cursor = [], 0
    for geometry in geos:
        buffer = geometry.vb.buffer
        count = len(buffer)
        fresh.append(sidecar.SidecarMesh(len(geometry.ib.indices), buffer.dtype.itemsize, [int(value) for value in ids[cursor:cursor + count]], buffer.tobytes()))
        cursor += count
    target = Path(runtime) / SIDECAR_NAME
    known = []
    if target.is_file():  # an avatar has several drawable files: each adds its meshes to the one sidecar
        try:
            known = [mesh for mesh in sidecar.unpack(target.read_bytes()) if mesh.key not in {new.key for new in fresh}]
        except ValueError:
            known = []
    everything = known + fresh
    counts = {}
    for mesh in everything:
        counts[mesh.key] = counts.get(mesh.key, 0) + 1
    twins = {key for key, number in counts.items() if number > 1}
    if twins:
        print(f"[Animator] {ped} {len(twins)} mesh keys are shared by several meshes: they cannot be told apart in the game's pool and are left as converted", flush=True)
    kept = [mesh for mesh in everything if mesh.key not in twins]
    target.write_bytes(sidecar.pack(kept))
    print(f"[Animator] {ped} sidecar {SIDECAR_NAME}: {len(kept)} meshes ({sum(1 for mesh in kept for value in mesh.vertex_ids if value >= 0)} vertices of the avatar)", flush=True)


def refresh_runtime_sidecar(gen9, paths, runtime, ped):
    """The sidecar is written when the body is converted, but the worker still rewrites the bone indices of every drawable afterwards (rebind: a skeleton of up to
    256 bones gets its indices moved to the fragment's). The plugin writes the sidecar's bytes into the game's vertex pool, so they must be the FINAL ones: with the
    old bone indices every vertex the pose touches would be drawn weighted to the wrong bones. Returns (meshes refreshed, meshes dropped because no final mesh has their
    key: they are left as converted)."""
    import u2r_gen9_sidecar as sidecar
    target = Path(runtime) / SIDECAR_NAME
    if not target.is_file():
        return 0, 0
    final, repeated = {}, set()
    for path in paths:
        dictionary = gen9.DrawableDictionary.import_rsc(str(path)).result
        for drawable in dictionary.drawables.values():
            for group in drawable.lods.values():
                for model in group.models:
                    for geometry in model.geometries:
                        buffer = geometry.vb.buffer
                        key, data = (len(geometry.ib.indices), buffer.dtype.itemsize, len(buffer) * buffer.dtype.itemsize), buffer.tobytes()
                        if final.get(key, data) != data:
                            repeated.add(key)  # two final meshes with this key and different bytes: neither can be the one the sidecar describes
                        final[key] = data
    kept, refreshed, dropped = [], 0, 0
    for mesh in sidecar.unpack(target.read_bytes()):
        bytes_now = final.get(mesh.key)
        if bytes_now is None or mesh.key in repeated:
            if mesh.key in repeated:
                print(f"[Animator] {ped} a mesh key is shared by final meshes with different bytes: left as converted", flush=True)
            dropped += 1
            continue
        if bytes_now != mesh.original:
            refreshed += 1
            mesh = sidecar.SidecarMesh(mesh.indices, mesh.stride, mesh.vertex_ids, bytes_now)
        kept.append(mesh)
    target.write_bytes(sidecar.pack(kept))
    print(f"[Animator] {ped} sidecar refreshed from the final drawables: {refreshed} meshes changed after the conversion, {dropped} dropped, {len(kept)} kept", flush=True)
    return refreshed, dropped


def separate_and_reload(gen9, dictionary, path, ped, taken, work, twins=True):
    """Tells the meshes of `dictionary` apart (see separate_twin_meshes); when any changed, the drawable is written again and read back (the buffers of the dictionary that was
    exported are stale) and the dictionary of what the file really holds is returned. Else the same dictionary."""
    padded = separate_twin_meshes(all_geometries(dictionary), taken, twins)
    if not padded:
        return dictionary
    tmp = Path(work) / path.name
    gen9.DrawableDictionary.export_rsc(dictionary, str(tmp))
    loaded = gen9.DrawableDictionary.import_rsc(str(tmp)).result
    keys = [geometry_key(geometry) for geometry in all_geometries(loaded)]
    if twins and len(set(keys)) != len(keys):
        raise ValueError("Animator output still has meshes that share a key")
    if taken.intersection(keys):
        print(f"[Animator] {ped} WARNING: meshes still share a key with another avatar (too many indices to tell them apart): the plugin cannot tell them apart", flush=True)
    os.replace(tmp, path)
    print(f"[Animator] {ped} {padded} meshes were told apart from identical twins (or from the meshes of another avatar) by a degenerate triangle", flush=True)
    return loaded


def apply_startup_pose(gen9, path, source, ped):
    """Poses the body of `ped`. Returns whether the sidecar of vertices was written (only with the run-time pose): the one of an earlier conversion (another
    mode, other meshes) is deleted first, so a baked mesh never carries a sidecar whose "original" bytes are already posed and the plugin never poses twice."""
    runtime = source.parent / "animator_runtime"
    (runtime / SIDECAR_NAME).unlink(missing_ok=True)
    taken = other_avatar_keys(runtime, ped)
    exe = Path(__file__).resolve().parents[2] / "staging/enhanced_vtoon/vtoon_animator.exe"
    posed = (runtime / "u2r_morph.bin").is_file() and (runtime / "animator_manifest.json").is_file()
    if posed and not exe.is_file():
        print("[Animator] missing vtoon_animator.exe (enhanced/vtoon/build_animator.bat)", flush=True)
        posed = False
    if not posed:  # no pose to apply, but the plugin finds a mesh by its key whoever it belongs to: no mesh of this avatar may carry a key another avatar has
        if taken:
            with tempfile.TemporaryDirectory(dir=path.parent) as work:
                separate_and_reload(gen9, gen9.DrawableDictionary.import_rsc(str(path)).result, path, ped, taken, work, twins=False)
        return False
    metadata = json.loads((runtime / "animator_manifest.json").read_text(encoding="utf-8-sig"))
    baked = metadata.get("modular_avatar_summary", {}).get("ndmf_baked", False)
    print(f"[Animator] {ped} NDMF={baked} playable={metadata.get('summary', {}).get('playable_layer_count', 0)} layers", flush=True)
    dictionary = gen9.DrawableDictionary.import_rsc(str(path)).result
    if runtime_pose_enabled():
        with tempfile.TemporaryDirectory(dir=path.parent) as work:
            dictionary = separate_and_reload(gen9, dictionary, path, ped, taken, work)  # the drawable changes (and only then is it written again): the sidecar and the game must see the same index counts
            write_runtime_sidecar(dictionary, runtime, exe, ped, work)
        print(f"[Animator] {ped} runtime pose: the mesh keeps every vertex and triangle (the plugin poses it)", flush=True)
        return True
    with tempfile.TemporaryDirectory(dir=path.parent) as work:
        if taken:  # the baked pose keeps the index counts, so the keys of this avatar are the ones to tell apart from the other avatars' now
            dictionary = separate_and_reload(gen9, dictionary, path, ped, taken, work, twins=False)
        geos = [geom for drawable in dictionary.drawables.values() for lod, group in drawable.lods.items()
                if lod.name == "HIGH" for model in group.models for geom in model.geometries]
        if not geos:
            raise ValueError("Missing HIGH avatar geometry")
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
    return False
