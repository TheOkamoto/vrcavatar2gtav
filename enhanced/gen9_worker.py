"""Worker of the Enhanced avatar replacement pipeline. Runs under Blender's Python (szio and pymateria live there).

    python.exe -I gen9_worker.py <job.json>

The job lists the files the Legacy mod changed for one ped. This converts them to GTA V Enhanced (gen9) and fixes what the
converter cannot know, each point learnt by comparing our output with Rockstar's own Enhanced files and testing in game:

* .yft: szio drops the skeleton type, the shared matrix set, the class id and the bone default scale. They are restored.
* .ydd: Sollumz writes an embedded skeleton in its own bone order, and the vertex bone indices follow that order. Rockstar
  ships two layouts, chosen by the fragment's bone count (a vertex bone index is one byte):
    - up to 256 bones (story NPCs): no embedded skeleton, indices in the fragment's order, matrix_count / palette cover the
      whole skeleton. The indices are rewritten by bone name, the embedded skeleton is dropped. If the fragment's bone order
      changed, Rockstar's untouched components of the ped are rebound the same way.
    - more than 256 bones (protagonists): every component keeps its own embedded skeleton, the engine maps it to the
      fragment by bone. Sollumz already writes that, so the files are kept and only checked.
* The drawable inside each component .ydd is keyed by joaat(file name), which is how the game finds it. Legacy tolerates a wrong
  key (the Legacy mod repeats one file on many slots), Enhanced does not: every file gets the key of its own name.
"""
import hashlib
import json
import os
import shutil
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, os.environ["VRC2GTAV_GEN9_SITE"])

import numpy  # noqa: E402
import pymateria.gta5.gen8 as gen8  # noqa: E402
import pymateria.gta5.gen9 as gen9  # noqa: E402
from szio.gta5 import AssetFormat, AssetTarget, AssetVersion, save_asset, try_load_asset  # noqa: E402
from szio.gta5.shader import ShaderManager  # noqa: E402

CONVERTED = {".ydd", ".yft", ".ytd"}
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


def convert(source: Path, out_dir: Path) -> None:
    loaded = try_load_asset(str(source), return_target=True)
    if loaded is None:
        raise SystemExit(f"could not read {source}")
    asset, _target = loaded
    out_dir.mkdir(parents=True, exist_ok=True)
    save_asset(asset, [AssetTarget(AssetFormat.NATIVE, AssetVersion.GEN9)], out_dir, source.stem)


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


def blank_main(job: dict) -> None:
    """Empty the files of a ped that an Online DLC pack overrides (Trevor's own head lives in mpPatchesNG), using the empty
    components the avatar run already made: every .ydd becomes the empty drawable keyed by its own name, every .ytd the empty one."""
    out = Path(job["out"])
    for rel in job["files"]:
        target = out / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if rel.lower().endswith(".ydd"):
            dummy = Path(job["ydd_dummy"])
            copy_with_key(dummy, target, drawable_key(dummy))
        else:
            shutil.copyfile(job["ytd_dummy"], target)
    print(f"{len(job['files'])} DLC files emptied", flush=True)


def main(job_path: str) -> None:
    job = json.loads(Path(job_path).read_text(encoding="utf-8"))
    if job.get("blank"):
        return blank_main(job)
    ped, out = job["ped"], Path(job["out"])
    legacy, enhanced = Path(job["legacy_dir"]), Path(job["enhanced_dir"])
    changed = list(job["changed"])
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)

    # The Legacy mod stores identical files once (a protagonist repeats one body and atlas on every slot). The converter is not
    # deterministic, so converting each copy would give different bytes and blow the archive past its 4 GiB limit: convert every
    # distinct content once and copy the result to its repeats.
    first_with, alias = {}, {}
    for rel in changed:
        source = legacy / rel
        if source.suffix.lower() in CONVERTED:
            key = (source.suffix.lower(), hashlib.sha256(source.read_bytes()).hexdigest())
            if key in first_with:
                alias[rel] = first_with[key]
            else:
                first_with[key] = rel
    print(f"{len(changed)} files, {len(changed) - len(alias)} distinct to convert", flush=True)

    for number, rel in enumerate(changed, 1):
        source = legacy / rel
        target_dir = out / Path(rel).parent
        if rel in alias:
            continue
        if source.suffix.lower() in CONVERTED:
            convert(source, target_dir)
        else:
            target_dir.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target_dir / source.name)
        print(f"[WORKER {number}/{len(changed)}] {rel}", flush=True)

    yft_rel = f"{ped}.yft"
    yft_changed = yft_rel in changed
    if yft_changed:
        restore_fragment(legacy / yft_rel, out / yft_rel)
    new_yft = out / yft_rel if yft_changed else enhanced / yft_rel
    old_names, new_names = bone_names(enhanced / yft_rel), bone_names(new_yft)
    position = {name: loop_number for loop_number, name in enumerate(new_names)}
    total = len(new_names)
    print(f"skeleton: Enhanced original {len(old_names)} bones, replacement {total}", flush=True)

    for path in sorted(out.rglob("*.ydd")):
        moved = rebind(path, position, total, old_names)
        print(f"rebound {path.name}: {moved} indices", flush=True)

    reordered = new_names[: len(old_names)] != old_names
    if yft_changed and reordered and total <= DIRECT_LIMIT:
        done = {Path(rel).name for rel in changed}
        for path in sorted((enhanced / ped).glob("*.ydd")):
            if path.name in done:
                continue
            target = out / ped / path.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
            rebind(target, position, total, old_names)
            print(f"rebound Rockstar component {path.name}", flush=True)

    keys = {}
    for rel in [ref_value for ref_value in changed if ref_value.lower().endswith(".ydd") and ref_value not in alias]:
        keys[rel] = drawable_key(out / rel)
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
