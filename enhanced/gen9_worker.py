"""Worker of the Enhanced avatar replacement pipeline. Runs under Blender's Python (szio and pymateria live there).

    python.exe -I gen9_worker.py <job.json>

The job maps Enhanced slots to gen8 build outputs and empty components. Conversion needs these fixes:

* .yft: szio drops the skeleton type, the shared matrix set, the class id and the bone default scale. They are restored.
* .ydd: Sollumz writes an embedded skeleton in its own bone order, and the vertex bone indices follow that order. Rockstar
  ships two layouts, chosen by the fragment's bone count (ped shaders hold gBoneMtx[255] and m_SharedMatrixSet counts are uint8):
    - up to 255 bones (story NPCs): no embedded skeleton, indices in the fragment's order, matrix_count / palette cover the
      whole skeleton. Indices are rewritten by name before dropping the embedded skeleton.
    - more than 255 bones (protagonists and cutscene peds): every component keeps its own embedded skeleton (at most 255
      skinning bones), the engine maps it to the fragment by bone. Sollumz already writes that, so the files are kept and checked.
* The drawable inside each component .ydd is keyed by joaat(file name), which is how the game finds it.
"""
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

sys.path.insert(0, os.environ["VRC2GTAV_GEN9_SITE"])
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "common_tools"))
import hand_skeleton_helper
from ped_damage_helper import decode_rsc7_page_layout as decode_rsc7_pages, encode_rsc7_page_flags as encode_rsc7_pages

import numpy  # noqa: E402
import pymateria.gta5.gen8 as gen8  # noqa: E402
import pymateria.gta5.gen9 as gen9  # noqa: E402
from szio.gta5 import AssetFormat, AssetTarget, AssetVersion, save_asset, try_load_asset  # noqa: E402
from szio.gta5.shader import ShaderManager  # noqa: E402

HEAD_DRAWABLE_NAME = "head_000_r"  # the drawable of a flat componentped that carries the skeleton of its fragment in the files of the game
DIRECT_LIMIT = 255  # ped shaders hold gBoneMtx[255] (indices 0..254) and m_SharedMatrixSet counts are uint8
RSC7_MAGIC = b"RSC7"
GEN9_FRAGMENT_VERSION = 171
FRAG_SHARED_MATRIX_PTR_OFFSET = 0xA8
FRAG_BONE_COUNT_OFFSET = 0x130
MATRIX_SET_COUNT_OFFSET = 0x10
MATRIX_SET_CAPACITY_OFFSET = 0x11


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


def grow_shared_matrix_set(matrix_set, bone_count: int) -> bool:
    """Expand a fragment's shared matrix set up to DIRECT_LIMIT (255) slots before export."""
    if matrix_set is None:
        return False
    present = list(matrix_set.matrices)
    if len(present) > DIRECT_LIMIT:
        raise SystemExit(
            f"fragment shared_matrix_set has {len(present)} matrices, exceeding the {DIRECT_LIMIT}-matrix uint8 limit"
        )
    wanted = min(int(bone_count), DIRECT_LIMIT)
    if present and len(present) < wanted:
        matrix_set.matrices = present + [present[-1]] * (wanted - len(present))
        return True
    return False


def ensure_yft_shared_matrix_set(yft_path: Path, expected_bones: int = None) -> dict:
    """Use the same physical checks as the common exporter, including for standalone conversions."""
    try:
        return hand_skeleton_helper.ensure_yft_shared_matrix_set_capacity(
            yft_path, expected_bones=expected_bones, gen9_worker=True,
        )
    except (ValueError, zlib.error, struct.error) as error:
        raise SystemExit(f"{Path(yft_path).name}: {error}") from error


def fragment_signature(fragment, path):
    if fragment is None or fragment.drawable is None or fragment.drawable.skeleton is None:
        raise SystemExit(f"{path.name}: missing fragment skeleton")
    bones = tuple((bone.name, int(bone.id)) for bone in fragment.drawable.skeleton.get_bones())
    if not 1 <= len(bones) <= hand_skeleton_helper.GEN9_ANIMATOR_BONES:
        raise SystemExit(f"{path.name}: expected 1..512 bones, got {len(bones)}")
    matrices = None if fragment.shared_matrix_set is None else len(fragment.shared_matrix_set.matrices)
    return bones, matrices


def verify_fragment(path, expected):
    actual = fragment_signature(gen9.Fragment.import_rsc(str(path)).result, path)
    if actual != expected:
        raise SystemExit(f"{path.name}: fragment round-trip changed bone names, tags, bone count or matrix count")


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
        grow_shared_matrix_set(fragment.shared_matrix_set, len(fragment.drawable.skeleton.get_bones()))
    expected = fragment_signature(fragment, converted)
    gen9.Fragment.export_rsc(fragment, str(converted))
    verify_fragment(converted, expected)


def bone_names(fragment: Path) -> list:
    return [bone_item.name for bone_item in gen9.Fragment.import_rsc(str(fragment)).result.drawable.skeleton.get_bones()]


def prepare_fragment_skeleton(fragment_path: Path) -> tuple:
    """Read the Gen9 fragment's bones and ensure its m_SharedMatrixSet (if present) fits the RSC7 page bounds."""
    fragment = gen9.Fragment.import_rsc(str(fragment_path)).result
    bones, matrices = fragment_signature(fragment, fragment_path)
    names = [name for name, _tag in bones]
    total = len(names)
    if grow_shared_matrix_set(fragment.shared_matrix_set, total):
        # PyMateria can move unrelated objects during export. Commit only a verified replacement.
        with tempfile.TemporaryDirectory(dir=fragment_path.parent) as folder:
            candidate = Path(folder) / fragment_path.name
            gen9.Fragment.export_rsc(fragment, str(candidate))
            expected = (bones, min(total, DIRECT_LIMIT))
            verify_fragment(candidate, expected)
            matrix_info = checked_matrix_set(candidate, expected)
            candidate.replace(fragment_path)
    else:
        matrix_info = checked_matrix_set(fragment_path, (bones, matrices))
    return names, matrix_info


def checked_matrix_set(fragment_path, expected):
    bones, matrices = expected
    matrix_info = ensure_yft_shared_matrix_set(fragment_path, expected_bones=len(bones))
    if (matrices is None) != (matrix_info["shared_matrix_offset"] == 0) or matrix_info["matrix_count"] != (matrices or 0):
        raise SystemExit(f"{fragment_path.name}: PyMateria shared matrix set disagrees with the fragment header")
    if matrix_info["rewritten"]:
        verify_fragment(fragment_path, expected)
    return matrix_info


def skin_indices(buffer):
    """Structured NumPy arrays raise ValueError for missing fields, mappings raise KeyError."""
    try:
        indices = numpy.asarray(buffer["BLEND_INDICES0"])
    except (KeyError, ValueError):
        return None, None
    try:
        weights = numpy.asarray(buffer["BLEND_WEIGHT0"])
    except (KeyError, ValueError):
        return indices, numpy.ones(indices.shape, dtype=bool)
    if indices.shape != weights.shape:
        raise SystemExit("BLEND_INDICES0 and BLEND_WEIGHT0 have different shapes")
    return indices, weights != 0


def validate_drawable_skinning(path_name: str, drawable, direct: bool, total: int, keep_skeleton: bool = False) -> None:
    """Refuse any drawable that would exceed the 255-matrix ped skinning ceiling (gBoneMtx[255]) or index out of bounds.
    `keep_skeleton`: a flat componentped keeps, in the drawable the game ships it in, the skeleton of its fragment."""
    if direct:
        if total > DIRECT_LIMIT:
            raise SystemExit(f"{path_name}: direct skinning requires <= {DIRECT_LIMIT} fragment bones, got {total}")
        if drawable.skeleton is not None:
            if not keep_skeleton:
                raise SystemExit(f"{path_name}: unexpected embedded skeleton in direct {total}-bone layout")
            if len(list(drawable.skeleton.get_bones())) != total:
                raise SystemExit(f"{path_name}: the kept embedded skeleton must hold the {total} bones of the fragment")
        limit = total
    else:
        if drawable.skeleton is None:
            raise SystemExit(f"{path_name}: a {total}-bone fragment needs the component's embedded skeleton")
        limit = len(list(drawable.skeleton.get_bones()))
        if limit == 0:
            raise SystemExit(f"{path_name}: embedded skeleton has no bones")
        if limit > DIRECT_LIMIT:
            raise SystemExit(
                f"{path_name}: embedded skeleton has {limit} bones, exceeding the {DIRECT_LIMIT}-matrix skinning limit (gBoneMtx[{DIRECT_LIMIT}])"
            )
    for lod in drawable.lods.values():
        for model in lod.models:
            matrix_count = int(getattr(model, "matrix_count", 0) or 0)
            if matrix_count > DIRECT_LIMIT:
                raise SystemExit(
                    f"{path_name}: model matrix_count {matrix_count} exceeds the {DIRECT_LIMIT}-matrix skinning limit (gBoneMtx[{DIRECT_LIMIT}])"
                )
            if matrix_count > limit:
                raise SystemExit(
                    f"{path_name}: model matrix_count {matrix_count} exceeds the {limit}-bone skinning skeleton"
                )
            for geometry_item in model.geometries:
                palette = getattr(geometry_item, "matrix_palette", None)
                palette_list = list(palette) if palette is not None else []
                if len(palette_list) > DIRECT_LIMIT:
                    raise SystemExit(
                        f"{path_name}: geometry matrix_palette has {len(palette_list)} entries, "
                        f"exceeding the {DIRECT_LIMIT}-matrix skinning limit (gBoneMtx[{DIRECT_LIMIT}])"
                    )
                if palette_list:
                    min_bone = min(int(entry) for entry in palette_list)
                    max_bone = max(int(entry) for entry in palette_list)
                    if min_bone < 0 or max_bone >= limit:
                        bad_entry = max_bone if max_bone >= limit else min_bone
                        raise SystemExit(
                            f"{path_name}: geometry matrix_palette references bone {bad_entry} outside the {limit}-bone skeleton"
                        )
                if len(palette_list) > matrix_count:
                    raise SystemExit(f"{path_name}: palette length {len(palette_list)} exceeds matrix_count {matrix_count}")
                indices, active = skin_indices(geometry_item.vb.buffer)
                if indices is not None and active.any():
                    top = int(indices[active].max())
                    index_limit = len(palette_list) or matrix_count
                    if top >= index_limit or top >= DIRECT_LIMIT:
                        raise SystemExit(
                            f"{path_name}: bone index {top} outside the {index_limit}-matrix skinning table "
                            f"(skeleton={limit}, limit={DIRECT_LIMIT})"
                        )


def drawable_key_value(key) -> int:
    """The hash of a drawable key of the dictionary: an int, `HashString(0x...)`, or the NAME of the drawable (joaat of it). -1 when it cannot be told: a flat ped then refuses to go
    on (the skeleton of its head would be dropped without a word)."""
    if isinstance(key, bool):
        return -1
    if isinstance(key, int):
        return key
    numeric = getattr(key, "hash", None)  # the number of the API, when the key object has one
    if isinstance(numeric, int) and not isinstance(numeric, bool):
        return numeric
    # the whole text, not any piece of it (audit round 3: Codex N9 and agy 6): the one wrapper the library prints, `HashString(...)`, then a hash `0x...` or the name of the drawable,
    # with a matching pair of quotes or none
    text = str(key).strip()
    wrapped = re.fullmatch(r"HashString\((.*)\)", text)
    inner = (wrapped.group(1) if wrapped else text).strip()
    quoted = re.fullmatch(r"'([^']*)'|\"([^\"]*)\"", inner)
    if quoted:
        inner = (quoted.group(1) if quoted.group(1) is not None else quoted.group(2)).strip()
    hexadecimal = re.fullmatch(r"0[xX]([0-9A-Fa-f]+)", inner)
    if hexadecimal:
        return int(hexadecimal.group(1), 16)
    return joaat(inner) if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", inner) else -1


# the drawables that kept the skeleton of the fragment in this run: a flat ped needs exactly one (head_000_r)
KEPT_SKELETONS: list = []


def skeleton_pairs(skeleton) -> list:
    """The bones of a skeleton as (name, id) in its order: what must come back unchanged from the file that was written."""
    return [(bone.name, getattr(bone, "id", None)) for bone in skeleton.get_bones()]


def require_one_flat_skeleton(ped: str, flat_ped: bool, total: int, count: int, where: str) -> None:
    """The game closes when a flat ped is loaded without the skeleton of its fragment in head_000_r (28/12/2026): a key that is not found, or two heads, must stop the build,
    not pass in silence (audits of 29/12/2026: Codex and agy)."""
    if flat_ped and total <= DIRECT_LIMIT and count != 1:
        raise SystemExit(f"{ped}: a flat ped keeps the skeleton of its fragment in exactly one drawable ({HEAD_DRAWABLE_NAME}), {where} {count}")


def rebind(path: Path, new_position: dict, total: int, old_names: list, *, component: bool = False, fragment_skeleton=None) -> int:
    """Rewrite the bone indices of one .ydd for the fragment skeleton described by new_position. Returns indices moved.

    The game ships every flat componentped (ig_maude, ig_tanisha, ig_chef) with the skeleton of its fragment inside ONE drawable of the .ydd, head_000_r,
    and the others without one (the export of the avatar gives every drawable a copy). Dropping them all, as the streamed peds are converted, was
    one of the tests of the crash that closes the game when such a ped is loaded (28/12/2026): a component ped passes `fragment_skeleton` and its
    head_000_r keeps one: the skeleton of the converted fragment, in the order the rewritten bone indices use."""
    if component and total > DIRECT_LIMIT:
        raise SystemExit(f"{path.name}: componentped requires direct skinning with at most {DIRECT_LIMIT} bones, got {total}")
    dictionary = gen9.DrawableDictionary.import_rsc(str(path)).result
    moved = 0
    direct = total <= DIRECT_LIMIT
    head_key = joaat(HEAD_DRAWABLE_NAME)
    for key, drawable in dictionary.drawables.items():
        key_value = drawable_key_value(key)
        names = [bone_item.name for bone_item in drawable.skeleton.get_bones()] if drawable.skeleton is not None else old_names
        lost = [bone_name for bone_name in names if bone_name not in new_position]
        if lost:
            raise SystemExit(f"{path.name}: bones missing from the fragment skeleton: {lost[:5]}")
        if not direct:
            validate_drawable_skinning(path.name, drawable, direct=False, total=total)
            continue
        for lod in drawable.lods.values():
            for model in lod.models:
                if not model.matrix_count:
                    continue  # not skinned
                source_count = int(model.matrix_count)
                model.matrix_count = total
                for geometry in model.geometries:
                    buffer = geometry.vb.buffer
                    palette = getattr(geometry, "matrix_palette", None)
                    source = list(palette) if palette is not None else []
                    if len(source) > source_count or any(not 0 <= int(entry) < len(names) for entry in source):
                        raise SystemExit(f"{path.name}: invalid source matrix_palette for {len(names)} bones and {source_count} matrices")
                    slots = source or range(min(source_count, len(names)))
                    indices, active = skin_indices(buffer)
                    if indices is not None and indices.size:
                        if active.any() and int(indices[active].max()) >= len(slots):
                            raise SystemExit(f"{path.name}: vertex bone index {indices[active].max()} outside the {len(slots)}-slot source palette")
                        if not slots:
                            raise SystemExit(f"{path.name}: empty source skeleton")
                        table = numpy.array([new_position[names[int(entry)]] for entry in slots], dtype=numpy.uint8)
                        rebound = table[numpy.where(active, indices, 0)]
                        rebound[~active] = 0
                        moved += int((rebound != indices).sum())
                        buffer["BLEND_INDICES0"][...] = rebound.astype(buffer["BLEND_INDICES0"].dtype)
                    geometry.matrix_palette = list(range(total))
        keep = bool(component and fragment_skeleton is not None and key_value == head_key)
        drawable.skeleton = fragment_skeleton if keep else None
        if keep:
            KEPT_SKELETONS.append(path.name)
        validate_drawable_skinning(path.name, drawable, direct=True, total=total, keep_skeleton=keep)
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
    samples = {name.lower(): entry for name, entry in job["dummies"].items()}
    for rel in job["files"]:
        target = out / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        rel_parts = Path(rel).parts
        flat_hit = len(rel_parts) == 1
        ped = target.stem if flat_hit else rel_parts[0]
        entry = samples[ped.lower()]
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
        native_fragment = stream.read(8) == struct.pack("<4sI", RSC7_MAGIC, GEN9_FRAGMENT_VERSION)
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
    old_names = bone_names(enhanced / yft_rel)
    new_names, matrix_info = prepare_fragment_skeleton(out / yft_rel)
    position = {name: loop_number for loop_number, name in enumerate(new_names)}
    total = len(new_names)
    print(
        f"skeleton: Enhanced original {len(old_names)} bones, replacement {total} "
        f"(shared_matrix_set={matrix_info['matrix_count']})",
        flush=True,
    )

    fragment_skeleton = gen9.Fragment.import_rsc(str(out / yft_rel)).result.drawable.skeleton if flat_ped else None
    expected_pairs = skeleton_pairs(fragment_skeleton) if flat_ped else None
    KEPT_SKELETONS.clear()
    for path in sorted(out.rglob("*.ydd")):
        moved = rebind(path, position, total, old_names, component=flat_ped, fragment_skeleton=fragment_skeleton)
        print(f"rebound {path.name}: {moved} indices", flush=True)
    require_one_flat_skeleton(ped, flat_ped, total, len(KEPT_SKELETONS), "this build kept it in")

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

    reopened_skeletons = reopened_heads = 0
    head_hash = joaat(HEAD_DRAWABLE_NAME)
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
        for key, drawable in check.drawables.items():
            validate_drawable_skinning(path.name, drawable, direct=total <= DIRECT_LIMIT, total=total, keep_skeleton=flat_ped)
            if flat_ped and drawable.skeleton is not None:
                reopened_skeletons += 1
                reopened_heads += drawable_key_value(key) == head_hash
                # the skeleton read back is the one of the fragment, bone by bone and in its order (the count alone passed a skeleton of other bones: Codex #7)
                if [bone.name for bone in drawable.skeleton.get_bones()] != list(new_names) or skeleton_pairs(drawable.skeleton) != expected_pairs:
                    raise SystemExit(f"{ped}: {path.name}: the skeleton read back from the written file does not hold the bones of the fragment, with their ids, in its order")
    require_one_flat_skeleton(ped, flat_ped, total, reopened_skeletons, "the files written, read back, hold it in")  # the proof that the head still carries it
    if flat_ped and total <= DIRECT_LIMIT and reopened_heads != 1:
        raise SystemExit(f"{ped}: the skeleton read back from the written files is not in the {HEAD_DRAWABLE_NAME} drawable")
    print(f"worker done: {sum(1 for path_item in out.rglob('*') if path_item.is_file())} files", flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
