"""Worker of the Enhanced avatar replacement pipeline. Runs under Blender's Python (szio and pymateria live there).

    python.exe -I gen9_worker.py <job.json>

The job maps Enhanced slots to gen8 build outputs and empty components. Conversion needs these fixes:

* .yft: szio drops the skeleton type, the shared matrix set, the class id and the bone default scale. They are restored.
* .ydd: Sollumz writes an embedded skeleton in its own bone order, and the vertex bone indices follow that order. Rockstar
  ships two layouts, chosen by the fragment's bone count (a vertex bone index is one byte):
    - up to 256 bones (story NPCs): no embedded skeleton, indices in the fragment's order, matrix_count / palette cover the
      whole skeleton. Indices are rewritten by name before dropping the embedded skeleton.
    - more than 256 bones (protagonists): every component keeps its own embedded skeleton, the engine maps it to the
      fragment by bone. Sollumz already writes that, so the files are kept and only checked.
* The drawable inside each component .ydd is keyed by joaat(file name), which is how the game finds it.
"""
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path

sys.path.insert(0, os.environ["VRC2GTAV_GEN9_SITE"])

import numpy  # noqa: E402
import pymateria.gta5.gen8 as gen8  # noqa: E402
import pymateria.gta5.gen9 as gen9  # noqa: E402
from szio.gta5 import AssetFormat, AssetTarget, AssetVersion, save_asset, try_load_asset  # noqa: E402
from szio.gta5.shader import ShaderManager  # noqa: E402

DIRECT_LIMIT = 256  # bones a one-byte vertex index can address


def _lookup_ignoring_case(mappings, name, shader_name):
    # The native gen8 reader returns lower-case sampler names; the gen9 table is keyed by the original spelling.
    for table in (mappings.get(shader_name) or {}, mappings["<common>"]):
        for key, value in table.items():
            if key.lower() == name.lower():
                return value
    return name


ShaderManager._lookup_texture_name_mapping = staticmethod(_lookup_ignoring_case)


def joaat(text: str) -> int:
    hash_value = 0
    for char_code in text.lower().encode():
        hash_value = (hash_value + char_code) & 0xFFFFFFFF
        hash_value = (hash_value + (hash_value << 10)) & 0xFFFFFFFF
        hash_value ^= hash_value >> 6
    hash_value = (hash_value + (hash_value << 3)) & 0xFFFFFFFF
    hash_value ^= hash_value >> 11
    return (hash_value + (hash_value << 15)) & 0xFFFFFFFF


def drawable_key(path: Path) -> int:
    keys = list(gen9.DrawableDictionary.import_rsc(str(path)).result.drawables.keys())
    if len(keys) != 1:
        raise SystemExit(f"{path.name}: expected one drawable, found {len(keys)}")
    return int(str(keys[0]).split("0x")[1].rstrip(")"), 16)


def copy_with_key(source: Path, target: Path, old_key: int) -> None:
    """Copy a .ydd giving its drawable the key joaat(target name). The key is a 32-bit word in the dictionary, patched in
    the decompressed payload (the payload size does not change, so the RSC7 header stays valid)."""
    wanted = joaat(target.stem)
    target.parent.mkdir(parents=True, exist_ok=True)
    if wanted == old_key:
        if source != target:
            shutil.copyfile(source, target)
        return
    raw = source.read_bytes()
    body = bytearray(zlib.decompress(raw[16:], -15))
    needle = struct.pack("<I", old_key)
    found_at = body.find(needle)
    if found_at < 0 or body.find(needle, found_at + 1) >= 0:
        raise SystemExit(f"{source.name}: drawable key {old_key:#x} not found exactly once in the dictionary")
    body[found_at:found_at + 4] = struct.pack("<I", wanted)
    packer = zlib.compressobj(6, zlib.DEFLATED, -15)
    target.write_bytes(raw[:16] + packer.compress(bytes(body)) + packer.flush())


def convert(source: Path, target: Path) -> None:
    loaded = try_load_asset(str(source), return_target=True)
    if loaded is None:
        raise SystemExit(f"could not read {source}")
    asset, _target = loaded
    target.parent.mkdir(parents=True, exist_ok=True)
    save_asset(asset, [AssetTarget(AssetFormat.NATIVE, AssetVersion.GEN9)], target.parent, target.stem)


def shrink_oversized(path: Path, shrink: dict) -> None:
    """Resize a texture larger than the limit to a square of that side with a full mip chain (needs Pillow, so it runs in the
    system Python through shrink_image.py, and the rage CLI to encode BC3)."""
    result = gen9.TextureDictionary.import_rsc(str(path)).result
    texture = list(result.textures.values())[0]
    side = int(shrink["max_side"])
    # A native 4K builder atlas may have only its base mip. Generate its
    # BC3 chain as well, leaving smaller textures and existing chains intact.
    needs_chain = side == texture.width == texture.height == 4096 and len(list(texture.mips)) == 1
    if max(texture.width, texture.height) <= side and not needs_chain:
        return
    scratch = path.with_suffix(".shrink")
    scratch.mkdir(exist_ok=True)
    source_dds, small_png, small_dds = scratch / "source.dds", scratch / "small.png", scratch / "small.dds"
    texture.export_dds(str(source_dds))
    subprocess.run([shrink["python"], shrink["helper"], str(source_dds), str(small_png), str(side)], check=True)
    env = dict(os.environ, RAGE_NO_UPDATE_CHECK="1")
    subprocess.run([shrink["rage"], "textures", "encode", "-f", "bc3", "--exe", shrink["exe"], "-o", str(small_dds), str(small_png)],
                   env=env, check=True, stdout=subprocess.DEVNULL)
    texture.import_dds(str(small_dds))
    gen9.TextureDictionary.export_rsc(result, str(path))
    shutil.rmtree(scratch, ignore_errors=True)
    action = "generated mips for" if needs_chain else "shrunk"
    print(f"{action} {path.name} ({side}px)", flush=True)


def restore_fragment(source: Path, converted: Path) -> None:
    original = gen8.Fragment.import_rsc(str(source)).result
    fragment = gen9.Fragment.import_rsc(str(converted)).result
    fragment.client_class_id = original.client_class_id
    kind = original.drawable.skeleton_type
    fragment.drawable.skeleton_type = type(fragment.drawable.skeleton_type)(kind.value)
    for bone, source_bone in zip(fragment.drawable.skeleton.get_bones(), original.drawable.skeleton.get_bones()):
        bone.default_scale = source_bone.default_scale
    if original.shared_matrix_set is not None:
        fragment.shared_matrix_set = original.shared_matrix_set
    gen9.Fragment.export_rsc(fragment, str(converted))


def bone_names(fragment: Path) -> list:
    return [bone_item.name for bone_item in gen9.Fragment.import_rsc(str(fragment)).result.drawable.skeleton.get_bones()]


def rebind(path: Path, new_position: dict, total: int, old_names: list) -> int:
    """Rewrite the bone indices of one .ydd for the fragment skeleton described by new_position. Returns indices moved."""
    dictionary = gen9.DrawableDictionary.import_rsc(str(path)).result
    moved = 0
    direct = total <= DIRECT_LIMIT
    for drawable in dictionary.drawables.values():
        names = [bone_item.name for bone_item in drawable.skeleton.get_bones()] if drawable.skeleton is not None else old_names
        lost = [item_count for item_count in names if item_count not in new_position]
        if lost:
            raise SystemExit(f"{path.name}: bones missing from the fragment skeleton: {lost[:5]}")
        if not direct:
            if drawable.skeleton is None:
                raise SystemExit(f"{path.name}: a {total}-bone fragment needs the component's embedded skeleton")
            continue
        table = numpy.array([new_position[item_count] for item_count in names] + [0] * (256 - len(names)), dtype=numpy.uint8)
        for lod in drawable.lods.values():
            for model in lod.models:
                if not model.matrix_count:
                    continue  # not skinned
                model.matrix_count = total
                for geometry in model.geometries:
                    buffer = geometry.vb.buffer
                    try:
                        indices, weights = numpy.array(buffer["BLEND_INDICES0"]), numpy.array(buffer["BLEND_WEIGHT0"])
                    except KeyError:
                        indices = None
                    if indices is not None:
                        rebound = table[indices]
                        rebound[weights == 0] = 0
                        moved += int((rebound != indices).sum())
                        buffer["BLEND_INDICES0"][...] = rebound.astype(buffer["BLEND_INDICES0"].dtype)
                    geometry.matrix_palette = list(range(total))
        drawable.skeleton = None
    if direct:
        gen9.DrawableDictionary.export_rsc(dictionary, str(path))
    return moved


def body_relative_path(job: dict) -> str:
    ped = job["ped"]
    if job.get("body_rel"):
        return str(job["body_rel"])
    body = job.get("body_name") or "uppr_000_u.ydd"
    if job.get("flat") or body.lower() == f"{ped}.ydd".lower():
        return body
    return f"{ped}/{body}"


def blank_main(job: dict) -> None:
    """Use each ped's converted blanks for higher-priority DLC slots, keeping torso drawables and atlases."""
    import re
    upper_body = re.compile(r"^uppr_\d+_[a-z]+(_\d+)?\.ydd$", re.IGNORECASE)
    upper_atlas = re.compile(r"^uppr_diff_\d+_[a-z]_[a-z]+\.ytd$", re.IGNORECASE)
    out = Path(job["out"])
    kept = emptied = 0
    for rel in job["files"]:
        target = out / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        rel_parts = Path(rel).parts
        flat_hit = len(rel_parts) == 1
        ped = target.stem if flat_hit else rel_parts[0]
        entry = job["dummies"][ped]
        suffix = target.suffix.lower()
        name = target.name
        if flat_hit or entry.get("flat"):
            if suffix == ".ydd" and entry.get("body"):
                shutil.copyfile(Path(entry["body"]), target)
                kept += 1
            elif suffix == ".ytd" and entry.get("atlas"):
                shutil.copyfile(Path(entry["atlas"]), target)
                kept += 1
            elif suffix == ".yft" and entry.get("fragment"):
                shutil.copyfile(Path(entry["fragment"]), target)
                kept += 1
            else:
                raise SystemExit(f"{rel}: missing converted flat replacement for {ped}")
        elif upper_body.match(name) and entry.get("body"):
            src = Path(entry["body"])
            copy_with_key(src, target, drawable_key(src))
            kept += 1
        elif upper_atlas.match(name) and entry.get("atlas"):
            shutil.copyfile(Path(entry["atlas"]), target)
            kept += 1
        else:
            dummy = Path(entry[suffix])
            if suffix == ".ydd":
                copy_with_key(dummy, target, drawable_key(dummy))
            else:
                shutil.copyfile(dummy, target)
            emptied += 1
    print(f"{kept} DLC torso/atlas files kept, {emptied} emptied", flush=True)


def main(job_path: str) -> None:
    job = json.loads(Path(job_path).read_text(encoding="utf-8"))
    if job.get("blank"):
        return blank_main(job)
    ped, out = job["ped"], Path(job["out"])
    body_rel = body_relative_path(job)
    flat_ped = bool(job.get("flat")) or ("/" not in body_rel and "\\" not in body_rel)
    enhanced = Path(job["enhanced_dir"])
    sources = {rel: Path(source) for rel, source in job["sources"].items()}
    # A rebuild into the same work folder finds the previous conversion here; conversion is nondeterministic, so
    # stale files must not mix with the new ones.
    # No ignore_errors: a file locked by an antivirus or Explorer must fail here with its own name, not later as FileExistsError.
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    # Conversion is nondeterministic. Reuse one result per content so RPF deduplication still works.
    first_with, alias, fingerprints = {}, {}, {}
    for rel, source in sources.items():
        if source not in fingerprints:
            fingerprints[source] = (source.suffix.lower(), hashlib.sha256(source.read_bytes()).digest())
        key = fingerprints[source]
        if key in first_with:
            alias[rel] = first_with[key]
        else:
            first_with[key] = rel
    print(f"{len(sources)} files, {len(first_with)} distinct to convert", flush=True)
    runtime_folders = set()  # the animator_runtime folders whose sidecar of vertices is written during the conversion
    yft_rel = f"{ped}.yft"
    with sources[yft_rel].open("rb") as stream:
        native_fragment = stream.read(8) == struct.pack("<4sI", b"RSC7", 171)
    for number, rel in enumerate(first_with.values(), 1):
        if native_fragment and rel == yft_rel:
            shutil.copyfile(sources[rel], out / rel)
        else:
            convert(sources[rel], out / rel)
        if rel.lower() == body_rel.lower():
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            from animator_gen9 import apply_startup_pose
            if apply_startup_pose(gen9, out / rel, sources[rel], ped):  # only a sidecar written NOW is refreshed: an older one was deleted
                runtime_folders.add(sources[rel].parent / "animator_runtime")
        if job.get("shrink") and rel.lower().endswith(".ytd"):
            shrink_oversized(out / rel, job["shrink"])
        print(f"[WORKER {number}/{len(first_with)}] {rel}", flush=True)

    if not native_fragment:
        restore_fragment(sources[yft_rel], out / yft_rel)
    old_names, new_names = bone_names(enhanced / yft_rel), bone_names(out / yft_rel)
    position = {name: loop_number for loop_number, name in enumerate(new_names)}
    total = len(new_names)
    print(f"skeleton: Enhanced original {len(old_names)} bones, replacement {total}", flush=True)

    for path in sorted(out.rglob("*.ydd")):
        moved = rebind(path, position, total, old_names)
        print(f"rebound {path.name}: {moved} indices", flush=True)

    from animator_gen9 import write_mesh_keys  # the keys of every mesh of this avatar, for the avatars converted after it (the plugin finds a mesh by its key alone)
    write_mesh_keys(gen9, sorted(out.rglob("*.ydd")), sources[yft_rel].parent)
    if runtime_folders:
        from animator_gen9 import refresh_runtime_sidecar  # the bone indices moved just above: the sidecar must hold the bytes the game has
        for runtime_folder in sorted(runtime_folders):
            refresh_runtime_sidecar(gen9, sorted(out.rglob("*.ydd")), runtime_folder, ped)

    if flat_ped:
        for rel, original in alias.items():
            shutil.copyfile(out / original, out / rel)
    else:
        keys = {rel: drawable_key(out / rel) for rel in first_with.values() if rel.lower().endswith(".ydd")}
        for rel, original in alias.items():
            if original in keys:
                copy_with_key(out / original, out / rel, keys[original])
            else:
                shutil.copyfile(out / original, out / rel)
        for rel, old_key in keys.items():
            if joaat(Path(rel).stem) != old_key:
                copy_with_key(out / rel, out / rel, old_key)

    for path in sorted(out.rglob("*.ydd")):
        check = gen9.DrawableDictionary.import_rsc(str(path)).result
        if job.get("draw_filter") and path == out / body_rel:
            # Recompute from final Gen9 buffers. Animator and Blender can change
            # vertex counts even when index counts and materials stay identical.
            from vtoon.vtoon_geometry import geometry, write_filter
            output = Path(job["draw_filter"])
            output.unlink(missing_ok=True)
            try:
                write_filter(geometry(check), output, "vtoon-forward")
            except ValueError as error:
                print(f"[VToon] {ped}: {error}", flush=True)
        if flat_ped:
            assert check.drawables, f"{path.name}: empty drawable dictionary"
        else:
            assert drawable_key(path) == joaat(path.stem), f"{path.name}: wrong drawable key"
        for drawable in check.drawables.values():
            direct = total <= DIRECT_LIMIT
            assert (drawable.skeleton is None) == direct, f"{path.name}: unexpected embedded skeleton state"
            limit = total if direct else len(list(drawable.skeleton.get_bones()))
            top = 0
            for lod in drawable.lods.values():
                for match_item in lod.models:
                    for geometry_item in match_item.geometries:
                        try:
                            top = max(top, int(numpy.array(geometry_item.vb.buffer["BLEND_INDICES0"]).max()))
                        except KeyError:
                            pass  # not skinned
            assert top < limit, f"{path.name}: bone index {top} outside the {limit}-bone skeleton"
    print(f"worker done: {sum(1 for path_item in out.rglob('*') if path_item.is_file())} files", flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
