#!/usr/bin/env python3
"""
universal_atlas_builder.py
==========================
Generic VRChat Unity material/texture -> GTA V 2K atlas + .ytd compiler.

Resolves `.mat` properties (`_MainTex`, `_Color`, `_BumpMap`, `_BumpScale`,
`_EmissionMap`, `_EmissionColor`, `_Cutoff`, `_AlphaMask`), deduplicates shared
diffuse textures into an N x N 2048x2048 texture atlas (`2x2` for <=4 textures,
`3x3` for <=9, `4x4` for <=16), writes `atlas_manifest.json`, and builds an
RPF7-safe `<ped_name>_atlas.ytd` via `rage textures build`.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path

import u2r_name_tokens
import re
import subprocess
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import numpy as numpy_lib
import u2r_unity_yaml
import unity_scene_helper
try:
    from PIL import Image
except ImportError:
    Image = None  # type: ignore[assignment]

_MODULE_DIR = Path(__file__).resolve().parent
if str(_MODULE_DIR) not in sys.path:
    sys.path.insert(0, str(_MODULE_DIR))

try:
    import atlas_tile_layout
    import modular_avatar_helper
    import npc_registry_helper
    import ped_damage_helper
    import terminal_progress
    import unity_hair_bake_layer as hair_bake_layer
    import unity_hair_helper
    import vrc2gtav_i18n as project_i18n
    import vrc2gtav_paths as project_paths
    import vtoon_emission_anim
except ImportError:
    from common_tools import atlas_tile_layout
    from common_tools import modular_avatar_helper
    from common_tools import npc_registry_helper
    from common_tools import ped_damage_helper
    from common_tools import terminal_progress
    from common_tools import unity_hair_bake_layer as hair_bake_layer
    from common_tools import unity_hair_helper
    from common_tools import vrc2gtav_i18n as project_i18n
    from common_tools import vrc2gtav_paths as project_paths
    from common_tools import vtoon_emission_anim


_GUID_PATTERN = re.compile(r"^guid:\s*([0-9a-fA-F]{32})\b", re.MULTILINE)
_ATLAS_GUID_CACHE: Dict[str, Dict[str, Path]] = {}


def _import_vtoon_profile_helper():
    """Import vtoon_profile_helper lazily from direct or package scope."""
    try:
        import vtoon_profile_helper
        return vtoon_profile_helper
    except ImportError:
        from common_tools import vtoon_profile_helper
        return vtoon_profile_helper


def _names_token(name: str, tokens: Sequence[str]) -> bool:
    """A word of the name is one of `tokens` or ends in it (earring, hairpins): `pin` is not part of `Pink`."""
    words = re.findall(r"[a-z]+|[^\W\d_a-zA-Z]+", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(name or "")).lower())
    return any(word.endswith(token) or word.endswith(token + "s") for word in words for token in tokens)


def _face_mesh_materials(ma_plan: Optional[Dict[str, Any]]) -> set:
    """Materials of the face mesh: VRChat's `Body`, when the body's skin is another mesh (`Body_base`, `Body all`)."""
    meshes = {str(name).strip().lower(): mats for name, mats in ((ma_plan or {}).get("mesh_materials") or {}).items()}
    if "body" not in meshes:
        return set()
    skin_elsewhere = any(name != "body" and (name.startswith("body") or any(
        _names_token(str(mat.get("name", "")), ("body", "skin", "hada")) for mat in mats if isinstance(mat, dict)))
        for name, mats in meshes.items())
    return {str(mat.get("name", "")).lower() for mat in meshes["body"] if isinstance(mat, dict)} if skin_elsewhere else set()


def _drop_unfound_matcap2nd(mat_name: str, parsed_mat: Dict[str, Any], resolve) -> None:
    """A MatCap 2nd whose texture cannot be found would be added as a flat colour (a black swimsuit turned cream)."""
    floats = parsed_mat.get("floats", {})
    guid = parsed_mat.get("tex_guids", {}).get("_MatCap2ndTex")
    if floats.get("_UseMatCap2nd", 0.0) >= 0.5 and guid and resolve(guid) is None:
        floats["_UseMatCap2nd"] = 0.0
        print(f"[VToon] WARNING: '{mat_name}': MatCap 2nd texture {guid} not found in the project; effect left off.", flush=True)


def _report_material_roles(records: Sequence[Dict[str, Any]]) -> None:
    """One line per shading type, so a face or garment shaded as metal shows in the build log."""
    labels = ("cloth", "skin", "face", "eyes", "hair", "hair alpha", "nails", "metal", "transparent")
    grouped: Dict[int, List[str]] = {}
    for record in records:
        if ":" not in record["reg_name"] and "/" not in record["reg_name"]:
            grouped.setdefault(int(record["slot_type"]), []).append(record["reg_name"])
    for slot_type in sorted(grouped):
        label = labels[slot_type] if 0 <= slot_type < len(labels) else str(slot_type)
        print(f"[VToon] shaded as {label}: {', '.join(sorted(grouped[slot_type]))}", flush=True)


def _warn_unresolved_active_mesh_materials(ma_plan: Optional[Dict[str, Any]]) -> None:
    """Warn (never raise) when active MA meshes lack resolved materials and fall back to tile 0."""
    try:
        if not isinstance(ma_plan, dict) or not ma_plan.get("loaded"):
            return
        active_meshes = ma_plan.get("active_meshes")
        if not isinstance(active_meshes, (list, tuple, set)):
            return
        resolved_meshes: set[str] = set()
        top_mesh_mats = ma_plan.get("mesh_materials")
        if isinstance(top_mesh_mats, dict):
            for mesh_key, mat_entries in top_mesh_mats.items():
                if mat_entries:
                    resolved_meshes.add(str(mesh_key).strip())
        for inst_entry in ma_plan.get("fbx_instances") or ():
            if not isinstance(inst_entry, dict):
                continue
            inst_mesh_mats = inst_entry.get("mesh_materials")
            if isinstance(inst_mesh_mats, dict):
                for mesh_key, mat_entries in inst_mesh_mats.items():
                    if mat_entries:
                        resolved_meshes.add(str(mesh_key).strip())
        asset_mesh_names: set[str] = set()
        for asset_entry in ma_plan.get("asset_meshes") or ():
            if isinstance(asset_entry, dict):
                asset_name = str(asset_entry.get("name") or "").strip()
            else:
                asset_name = str(asset_entry or "").strip()
            if asset_name:
                asset_mesh_names.add(asset_name)
        unresolved_meshes: List[str] = []
        seen_unresolved: set[str] = set()
        for raw_mesh_name in active_meshes:
            mesh_name = str(raw_mesh_name or "").strip()
            if not mesh_name or mesh_name in seen_unresolved:
                continue
            if mesh_name in asset_mesh_names or mesh_name in resolved_meshes:
                continue
            seen_unresolved.add(mesh_name)
            unresolved_meshes.append(mesh_name)
        if not unresolved_meshes:
            return
        max_listed = 8
        listed_part = ", ".join(unresolved_meshes[:max_listed])
        if len(unresolved_meshes) > max_listed:
            listed_part += project_i18n.translate(
                "atlas.unresolved_mesh_materials_more",
                count=len(unresolved_meshes) - max_listed,
            )
        print(
            project_i18n.translate(
                "atlas.unresolved_mesh_materials",
                meshes=listed_part,
            ),
            flush=True,
        )
    except Exception:
        pass


def _guess_atlas_vtoon_slot(mat_names: Sequence[str], mat_path: str = "") -> int:
    """Infer VToon material slot enum from material names and path context across Booth avatars."""
    vtoon_mod = _import_vtoon_profile_helper()
    joined = " ".join(str(name or "").lower() for name in mat_names)
    if u2r_name_tokens.has_token(joined, ("face", "head", "mouth", "tongue", "tooth", "kao")):
        return vtoon_mod.SLOT_FACE
    if u2r_name_tokens.has_token(joined, ("eye", "iris", "pupil", "highlight", "lash", "brow", "cornea", "hitomi", "matsuge", "mayu")):
        return vtoon_mod.SLOT_EYES
    if u2r_name_tokens.has_token(joined, ("body", "skin", "hada")):
        return vtoon_mod.SLOT_SKIN
    hair_tokens = ("hair", "bang", "kami", "ahoge", "twin", "pony", "bob", "wig")
    if u2r_name_tokens.has_token(joined, hair_tokens):
        return vtoon_mod.SLOT_HAIR
    if mat_path:
        path_parts = Path(str(mat_path)).parts
        path_hint = " ".join(path_parts[-4:-1] if len(path_parts) >= 2 else path_parts).lower()
        if u2r_name_tokens.has_token(path_hint, hair_tokens) and not any(
            skip_tok in path_hint or skip_tok in joined for skip_tok in ("accessories", "pin", "halo", "ribbon")
        ):
            return vtoon_mod.SLOT_HAIR
    return vtoon_mod.SLOT_CLOTH


def _collect_mat_paths_by_role(tile_entries: Sequence[Dict[str, Any]]) -> Dict[str, List[str]]:
    """Group unique material file paths by VToon MatCap role (hair, skin, cloth, accent)."""
    vtoon_mod = _import_vtoon_profile_helper()
    grouped: Dict[str, List[str]] = {"hair": [], "skin": [], "cloth": [], "accent": []}
    seen: Dict[str, set] = {key: set() for key in grouped}
    skin_body_mats: List[str] = []
    skin_face_mats: List[str] = []
    accent_tokens = (
        "metal", "acc", "ring", "chain", "buckle", "glass", "lens", "bell",
        "pin", "clip", "pierce", "button", "zip", "jewel", "earring", "nail", "halo", "pearl",
    )
    for entry_data in tile_entries:
        mat_path_str = str(entry_data.get("mat_path") or "").strip()
        if not mat_path_str or not Path(mat_path_str).is_file():
            continue
        mat_names = [str(name or "") for name in (entry_data.get("materials") or [])]
        slot_guess = _guess_atlas_vtoon_slot(mat_names, mat_path=mat_path_str)
        if slot_guess == vtoon_mod.SLOT_SKIN:
            if mat_path_str not in seen["skin"]:
                seen["skin"].add(mat_path_str)
                skin_body_mats.append(mat_path_str)
            continue
        if slot_guess == vtoon_mod.SLOT_FACE:
            if mat_path_str not in seen["skin"]:
                seen["skin"].add(mat_path_str)
                skin_face_mats.append(mat_path_str)
            continue
        if slot_guess == vtoon_mod.SLOT_HAIR:
            role_key = "hair"
        else:
            parsed_mat = vtoon_mod.parse_liltoon_mat_file(Path(mat_path_str))
            is_metallic = vtoon_mod.effective_metallic(parsed_mat.get("floats", {})) >= 0.45
            role_key = "accent" if (is_metallic or any(_names_token(name, accent_tokens) for name in mat_names)) else "cloth"
        if mat_path_str not in seen[role_key]:
            seen[role_key].add(mat_path_str)
            grouped[role_key].append(mat_path_str)
    grouped["skin"] = skin_body_mats + skin_face_mats
    return grouped


def _compute_tile_spec_payload(
    entry_data: Dict[str, Any],
    cell_width: int,
    cell_height: int,
) -> Dict[str, Any]:
    """Compute tile specular image + gloss stats purely without mutating shared canvases."""
    vtoon_mod = _import_vtoon_profile_helper()
    mat_names = [str(name or "") for name in (entry_data.get("materials") or [])]
    mat_path_str = str(entry_data.get("mat_path") or "").strip()
    slot_guess = _guess_atlas_vtoon_slot(mat_names, mat_path=mat_path_str)
    parsed_mat = (
        vtoon_mod.parse_liltoon_mat_file(Path(mat_path_str))
        if (mat_path_str and Path(mat_path_str).is_file())
        else {}
    )
    metrics = vtoon_mod.compute_material_gloss_metrics(parsed_mat, slot_guess)
    max_bump = 0.0
    bump_tex = entry_data.get("bump_tex")
    if bump_tex and Path(str(bump_tex)).is_file():
        max_bump = max(0.15, min(1.25, float(entry_data.get("bump_scale", 0.5))))
    glossy_names: set[str] = set()
    if metrics.get("has_gloss") or float(metrics.get("use_matcap", 0.0)) > 0.5:
        for raw_name in mat_names:
            cleaned = str(raw_name or "").strip().lower()
            if cleaned:
                glossy_names.add(cleaned)
        if mat_path_str:
            glossy_names.add(mat_path_str.lower())
            glossy_names.add(Path(mat_path_str).stem.lower())
    if not metrics.get("has_gloss") or float(metrics.get("specular_intensity", 0.0)) <= 0.01:
        return {
            "spec_tile": None,
            "has_spec_map": False,
            "max_spec": 0.0,
            "max_smooth": 0.0,
            "max_bump": max_bump,
            "glossy_mats": glossy_names,
        }

    resampling_enum = getattr(Image, "Resampling", Image)
    lanczos_filter = getattr(resampling_enum, "LANCZOS", Image.LANCZOS)
    base_red = max(0.0, min(255.0, float(metrics.get("spec_tile_luma", 0.0))))
    base_green = max(0.0, min(255.0, float(metrics.get("smooth_tile_luma", 0.0))))
    base_blue = 255.0 if slot_guess in (vtoon_mod.SLOT_SKIN, vtoon_mod.SLOT_FACE) else 0.0

    tile_arr = numpy_lib.empty((cell_height, cell_width, 4), dtype=numpy_lib.float32)
    tile_arr[:, :, 0] = base_red
    tile_arr[:, :, 1] = base_green
    tile_arr[:, :, 2] = base_blue
    tile_arr[:, :, 3] = 255.0

    spec_tex_path = entry_data.get("spec_gloss_tex") or entry_data.get("metallic_gloss_tex")
    if spec_tex_path and Path(str(spec_tex_path)).is_file():
        with Image.open(spec_tex_path) as raw_spec_img:
            spec_rgb = numpy_lib.array(
                raw_spec_img.convert("RGBA").resize((cell_width, cell_height), lanczos_filter),
                dtype=numpy_lib.float32,
            )
        spec_luma = (0.299 * spec_rgb[:, :, 0] + 0.587 * spec_rgb[:, :, 1] + 0.114 * spec_rgb[:, :, 2]) / 255.0
        tile_arr[:, :, 0] *= spec_luma

    smooth_tex_path = entry_data.get("smoothness_tex")
    if smooth_tex_path and Path(str(smooth_tex_path)).is_file():
        with Image.open(smooth_tex_path) as raw_smooth_img:
            smooth_rgb = numpy_lib.array(
                raw_smooth_img.convert("RGBA").resize((cell_width, cell_height), lanczos_filter),
                dtype=numpy_lib.float32,
            )
        smooth_luma = (0.299 * smooth_rgb[:, :, 0] + 0.587 * smooth_rgb[:, :, 1] + 0.114 * smooth_rgb[:, :, 2]) / 255.0
        tile_arr[:, :, 1] *= smooth_luma

    spec_tile = Image.fromarray(
        numpy_lib.clip(tile_arr, 0.0, 255.0).astype(numpy_lib.uint8), "RGBA"
    )
    return {
        "spec_tile": spec_tile,
        "has_spec_map": True,
        "max_spec": float(metrics.get("specular_intensity", 0.0)),
        "max_smooth": float(metrics.get("smoothness", 0.0)),
        "max_bump": max_bump,
        "glossy_mats": glossy_names,
    }


def _apply_tile_spec_payload(
    spec_payload: Dict[str, Any],
    spec_canvas: Image.Image,
    paste_x: int,
    paste_y: int,
    gloss_stats: Dict[str, Any],
) -> None:
    gloss_stats["max_bump"] = max(gloss_stats["max_bump"], float(spec_payload.get("max_bump", 0.0)))
    gloss_stats["glossy_mats"].update(spec_payload.get("glossy_mats") or ())
    if spec_payload.get("has_spec_map"):
        gloss_stats["has_spec_map"] = True
        gloss_stats["max_spec"] = max(gloss_stats["max_spec"], float(spec_payload.get("max_spec", 0.0)))
        gloss_stats["max_smooth"] = max(gloss_stats["max_smooth"], float(spec_payload.get("max_smooth", 0.0)))
    spec_tile = spec_payload.get("spec_tile")
    if spec_tile is not None:
        spec_canvas.paste(spec_tile, (paste_x, paste_y))


def _paint_tile_spec_map(
    entry_data: Dict[str, Any],
    cell_width: int,
    cell_height: int,
    spec_canvas: Image.Image,
    paste_x: int,
    paste_y: int,
    gloss_stats: Dict[str, Any],
) -> None:
    """Paint tile specular (R), smoothness (G), and skin flag (B) from Unity .mat properties."""
    spec_payload = _compute_tile_spec_payload(entry_data, cell_width, cell_height)
    _apply_tile_spec_payload(spec_payload, spec_canvas, paste_x, paste_y, gloss_stats)


def _encode_aux_dds(
    png_path: Path,
    dds_path: Path,
    is_flat: bool,
    flat_rgba: Tuple[int, int, int, int],
) -> Path:
    """Encode non-flat aux map as DXT1/BC1 .dds via rage CLI with solid DDS fallback."""
    try:
        import blender_hair_helper
    except ImportError:
        from common_tools import blender_hair_helper
    dds_path.unlink(missing_ok=True)
    if not is_flat:
        try:
            encode_cmd = npc_registry_helper.build_safe_rage_cmd(
                "textures", "encode", "-f", "bc1", "--mips", "1", "-o", str(dds_path), str(png_path),
            )
            terminal_progress.run_child(encode_cmd, stdin=subprocess.DEVNULL, check=True)
        except (FileNotFoundError, subprocess.CalledProcessError, OSError):
            pass
    if not (dds_path.is_file() and dds_path.stat().st_size > 128):
        blender_hair_helper.ensure_solid_rgba_dds(dds_path, rgba_color=flat_rgba, size=32)
    return dds_path


def _index_project_guids(assets_root: Path) -> Dict[str, Path]:
    """Build or reuse a cached `{guid: file_path}` lookup from `.meta` files under `assets_root`."""
    if not assets_root.is_dir():
        return {}
    try:
        root_key = str(assets_root.resolve())
    except OSError:
        root_key = str(assets_root)
    if root_key in _ATLAS_GUID_CACHE:
        return _ATLAS_GUID_CACHE[root_key]
    if hasattr(hair_bake_layer, "_index_meta_tree"):
        try:
            cached_map = hair_bake_layer._index_meta_tree(assets_root, use_disk_cache=True)
            if cached_map:
                _ATLAS_GUID_CACHE[root_key] = cached_map
                return cached_map
        except Exception:
            pass
    guid_map: Dict[str, Path] = {}
    for dir_path, dir_names, file_names in os.walk(assets_root):
        dir_names[:] = [
            sub_dir for sub_dir in dir_names
            if sub_dir.lower() not in {"library", "temp", "obj", "logs", ".git", "__pycache__", "psd_clip", "psd"}
        ]
        for file_name in file_names:
            if not file_name.endswith(".meta"):
                continue
            meta_file = Path(dir_path) / file_name
            try:
                head_txt = meta_file.read_text(encoding="utf-8", errors="ignore")[:1024]
            except OSError:
                continue
            guid_match = _GUID_PATTERN.search(head_txt)
            if guid_match:
                asset_candidate = meta_file.with_suffix("")
                if asset_candidate.exists():
                    guid_map[guid_match.group(1).lower()] = asset_candidate
    _ATLAS_GUID_CACHE[root_key] = guid_map
    return guid_map


def parse_unity_material_file(
    mat_path: Path,
    guid_map: Dict[str, Path],
    _visited_paths: Optional[set[str]] = None,
) -> Dict[str, Any]:
    """Extract core diffuse, normal, emission, tint, and alpha settings from a Unity `.mat`."""
    mat_text = u2r_unity_yaml.read_unity_text(mat_path, "replace")
    name_match = re.search(r"^\s*m_Name:\s*(.+)$", mat_text, re.MULTILINE)
    mat_name = unity_scene_helper.decode_unity_name(name_match.group(1)) if name_match else mat_path.stem

    visited_set: set[str] = set(_visited_paths or ())
    mat_key = str(mat_path.resolve()).lower()
    visited_set.add(mat_key)
    parent_info: Dict[str, Any] = {}
    parent_match = re.search(r"^\s*m_Parent:\s*\{[^}]*guid:\s*([0-9a-fA-F]{32})", mat_text, re.MULTILINE)
    if parent_match:
        parent_path = guid_map.get(parent_match.group(1).lower())
        if parent_path and parent_path.is_file():
            parent_key = str(parent_path.resolve()).lower()
            if parent_key not in visited_set and len(visited_set) <= 5:
                parent_info = parse_unity_material_file(parent_path, guid_map, visited_set)

    def _has_prop(prop_key: str) -> bool:
        return bool(re.search(rf"^\s*-\s*{re.escape(prop_key)}:", mat_text, re.MULTILINE))

    def _tex_prop(prop_key: str) -> Optional[str]:
        block_match = re.search(
            rf"-\s*{re.escape(prop_key)}:\s*\n\s*m_Texture:\s*\{{fileID:\s*\d+(?:,\s*guid:\s*([0-9a-fA-F]+))?",
            mat_text,
        )
        if block_match and block_match.group(1):
            resolved = guid_map.get(block_match.group(1).lower())
            if resolved and resolved.is_file():
                return str(resolved)
        return None

    def _tex_scale_prop(prop_key: str) -> Optional[Tuple[float, float]]:
        block_match = re.search(
            rf"-\s*{re.escape(prop_key)}:\s*\n\s*m_Texture:[^\n]*\n\s*m_Scale:\s*\{{x:\s*([-0-9.eE+]+),\s*y:\s*([-0-9.eE+]+)\}}",
            mat_text,
        )
        if block_match:
            try:
                return (float(block_match.group(1)), float(block_match.group(2)))
            except ValueError:
                pass
        return None

    def _color_prop(prop_key: str, default_rgba: Tuple[float, float, float, float]) -> Tuple[float, float, float, float]:
        color_match = re.search(
            rf"-\s*{re.escape(prop_key)}:\s*\{{r:\s*([^,]+),\s*g:\s*([^,]+),\s*b:\s*([^,]+),\s*a:\s*([^}}]+)\}}",
            mat_text,
        )
        if color_match:
            try:
                return (
                    float(color_match.group(1)),
                    float(color_match.group(2)),
                    float(color_match.group(3)),
                    float(color_match.group(4)),
                )
            except ValueError:
                pass
        return default_rgba

    def _float_prop(prop_key: str, default_val: float) -> float:
        float_match = re.search(rf"^\s*-\s*{re.escape(prop_key)}:\s*([-0-9.eE+]+)", mat_text, re.MULTILINE)
        if float_match:
            try:
                return float(float_match.group(1))
            except ValueError:
                pass
        return default_val

    main2nd_flag = _float_prop("_UseMain2ndTex", float(parent_info.get("use_main2nd", 0.0)))
    direct_main = _tex_prop("_MainTex")
    main_tex = (
        direct_main
        or parent_info.get("main_tex")
        or _tex_prop("_BaseMap")
        or _tex_prop("_BaseColorMap")
        or (_tex_prop("_Main2ndTex") if main2nd_flag >= 0.5 else None)
    )
    bump_tex = _tex_prop("_BumpMap") or parent_info.get("bump_tex")
    bump_scale_uv = _tex_scale_prop("_BumpMap") or tuple(parent_info.get("bump_tiling") or (1.0, 1.0))
    smoothness_tex = _tex_prop("_SmoothnessTex") or parent_info.get("smoothness_tex")
    spec_gloss_tex = _tex_prop("_SpecGlossMap") or parent_info.get("spec_gloss_tex")
    metallic_gloss_tex = _tex_prop("_MetallicGlossMap") or parent_info.get("metallic_gloss_tex")
    emission_tex = _tex_prop("_EmissionMap") or parent_info.get("emission_tex")
    alpha_mask_tex = _tex_prop("_AlphaMask") or parent_info.get("alpha_mask_tex")
    parent_color = tuple(parent_info.get("color_rgba") or (1.0, 1.0, 1.0, 1.0))
    parent_emis = tuple(parent_info.get("emission_rgba") or (0.0, 0.0, 0.0, 1.0))
    parent_hsvg = tuple(parent_info.get("hsvg_rgba") or (0.0, 1.0, 1.0, 1.0))
    color_rgba = _color_prop("_Color", parent_color)  # type: ignore[arg-type]
    emission_rgba = _color_prop("_EmissionColor", parent_emis)  # type: ignore[arg-type]
    if vtoon_emission_anim.first_emission_moves(
        lambda name: _float_prop(name, 0.0), lambda name: _color_prop(name, (0.0, 0.0, 0.0, 0.0))
    ):
        emission_tex = None  # blinking / scrolling emission is drawn by the VToon pass, not baked
    hsvg_rgba = _color_prop("_MainTexHSVG", parent_hsvg)  # type: ignore[arg-type]
    use_bump_map = _float_prop(
        "_UseBumpMap",
        float(parent_info.get("use_bump_map", 1.0 if bump_tex else 0.0)),
    )
    if use_bump_map < 0.5:
        bump_tex = None
    bump_scale = max(
        0.15,
        min(1.25, _float_prop("_BumpScale", float(parent_info.get("bump_scale", 0.5)))),
    )
    cutoff_val = _float_prop("_Cutoff", float(parent_info.get("cutoff", 0.5)))
    cull_mode = _float_prop("_Cull", float(parent_info.get("cull_mode", 2.0)))
    transparent_mode = _float_prop(
        "_TransparentMode",
        float(parent_info.get("transparent_mode", -1.0)),
    )
    alpha_mask_mode = int(
        round(_float_prop("_AlphaMaskMode", float(parent_info.get("alpha_mask_mode", 0.0))))
    )
    alpha_mask_scale = _float_prop(
        "_AlphaMaskScale",
        float(parent_info.get("alpha_mask_scale", 1.0)),
    )
    alpha_mask_val = _float_prop(
        "_AlphaMaskValue",
        float(parent_info.get("alpha_mask_val", 0.0)),
    )
    shader_match = re.search(r"m_Shader:\s*\{[^}]*guid:\s*([0-9a-fA-F]{32})", mat_text)
    shader_guid = shader_match.group(1).lower() if shader_match else str(parent_info.get("shader_guid", ""))
    keyword_match = re.search(r"m_ShaderKeywords:\s*(.*)$", mat_text, re.MULTILINE)
    shader_keywords = keyword_match.group(1) if keyword_match else ""
    render_queue_match = re.search(r"m_CustomRenderQueue:\s*(-?\d+)", mat_text)
    render_queue = int(render_queue_match.group(1)) if render_queue_match else int(parent_info.get("render_queue", 2000))
    if render_queue < 0 and parent_info:
        render_queue = int(parent_info.get("render_queue", 2000))

    # Treat pure alpha-overlay materials (e.g. Karin_Alpha on Body) as strippable
    # only when named as explicit alpha overlays and not hair transparency masks.
    low_name = mat_name.lower()
    is_body_alpha_overlay = ("alpha" in low_name and "hair" not in low_name)
    shader_is_refract = shader_guid in hair_bake_layer.LILTOON_REFRACTION_SHADER_GUIDS
    shader_is_trans = shader_guid in hair_bake_layer.LILTOON_TRANSPARENT_SHADER_GUIDS
    shader_is_cutout = shader_guid in hair_bake_layer.LILTOON_CUTOUT_SHADER_GUIDS
    if (transparent_mode == 0.0 and not shader_is_trans and not shader_is_cutout) or alpha_mask_mode == 0:
        # In lilToon, _AlphaMask is ignored when shader & _TransparentMode are Opaque, or _AlphaMaskMode is None (0)
        alpha_mask_tex = None

    unbound_alpha_eff = max(0.0, min(1.0, 1.0 * alpha_mask_scale + alpha_mask_val))
    has_unbound_alpha_fade = (
        shader_is_trans
        and (alpha_mask_mode in (1, 2, 3, 4))
        and (not alpha_mask_tex)
        and (unbound_alpha_eff < 0.96)
    )
    has_trans_color_alpha = shader_is_trans and (float(color_rgba[3]) < 0.96)

    if is_body_alpha_overlay:
        alpha_mode = "opaque"
    elif shader_is_refract or shader_is_trans or has_unbound_alpha_fade or has_trans_color_alpha:
        alpha_mode = "transparent"
    elif shader_is_cutout:
        alpha_mode = "cutout"
    elif transparent_mode >= 0.0:
        if transparent_mode >= 2.0 or "_ALPHABLEND_ON" in shader_keywords:
            alpha_mode = "transparent"
        elif transparent_mode >= 1.0 or "_ALPHATEST_ON" in shader_keywords:
            alpha_mode = "cutout"
        else:
            alpha_mode = "opaque"
    elif (
        render_queue >= 2900
        or "_ALPHABLEND_ON" in shader_keywords
        or ("hair" in low_name and ("trans" in low_name or "alpha" in low_name or "bang" in low_name or "front" in low_name))
    ):
        alpha_mode = "transparent"
    elif "hair" in low_name or alpha_mask_tex or render_queue >= 2400 or "_ALPHATEST_ON" in shader_keywords:
        alpha_mode = "cutout"
    else:
        alpha_mode = "opaque"
    if render_queue < 0:
        render_queue = 3000 if alpha_mode == "transparent" else (2450 if alpha_mode == "cutout" else 2000)

    # lilToon "TwoPass" shaders draw the front faces twice (pre pass FORWARD_BACK, then FORWARD): the sheer bake of the Enhanced edition needs the pre pass settings
    pre_pass: Optional[Dict[str, Any]] = None
    if os.environ.get("VRC2GTAV_BUILD_GEN9") == "1":
        parent_pre = parent_info.get("pre_pass") or {}
        pre_pass = {
            "cull": _float_prop("_PreCull", float(parent_pre.get("cull", 2.0))),
            "cutoff": _float_prop("_PreCutoff", float(parent_pre.get("cutoff", 0.5))),
            "out_type": _float_prop("_PreOutType", float(parent_pre.get("out_type", 0.0))),
            "src_blend": _float_prop("_PreSrcBlend", float(parent_pre.get("src_blend", 1.0))),
            "dst_blend": _float_prop("_PreDstBlend", float(parent_pre.get("dst_blend", 10.0))),
            "colour": list(_color_prop("_PreColor", tuple(parent_pre.get("colour") or (1.0, 1.0, 1.0, 1.0)))),
        }
    material_info = {
        "name": mat_name,
        "raw_name": mat_name,
        "mat_path": str(mat_path),
        "main_tex": main_tex,
        "bump_tex": bump_tex,
        "smoothness_tex": smoothness_tex,
        "spec_gloss_tex": spec_gloss_tex,
        "metallic_gloss_tex": metallic_gloss_tex,
        "use_bump_map": use_bump_map,
        "emission_tex": emission_tex,
        "alpha_mask_tex": alpha_mask_tex,
        "alpha_mask_mode": alpha_mask_mode,
        "alpha_mask_scale": alpha_mask_scale,
        "alpha_mask_val": alpha_mask_val,
        "color_rgba": list(color_rgba),
        "emission_rgba": list(emission_rgba),
        "hsvg_rgba": list(hsvg_rgba),
        "use_main2nd": main2nd_flag,
        "bump_scale": bump_scale,
        "bump_tiling": [float(bump_scale_uv[0]), float(bump_scale_uv[1])],
        "cutoff": cutoff_val,
        "cull_mode": cull_mode,
        "transparent_mode": transparent_mode,
        "is_double_sided": cull_mode < 0.5,
        "alpha_mode": alpha_mode,
        "shader_guid": shader_guid,
        "render_queue": render_queue,
        "is_body_alpha_overlay": is_body_alpha_overlay,
    }
    if pre_pass is not None:
        material_info["pre_pass"] = pre_pass
    return material_info


def _collect_scoped_scene_mat_guids(
    scene_or_prefab: Path,
    guid_map: Dict[str, Path],
    avatar_name: Optional[str] = None,
) -> List[Path]:
    """Resolve material paths referenced strictly by the chosen avatar subtree & child prefabs."""
    doc_data = modular_avatar_helper.parse_unity_yaml_with_ma(scene_or_prefab)
    gameobjects = doc_data.get("gameobjects", {})
    transforms = doc_data.get("transforms", {})
    game_object_to_transform = doc_data.get("go_to_tr", {})
    children_by_transform: Dict[str, List[str]] = {}
    for transform_id, transform_info in transforms.items():
        children_by_transform.setdefault(str(transform_info.get("father_tr", "0")), []).append(transform_id)

    stop_transform: Optional[str] = None
    subtree_trs: Optional[set[str]] = None
    if avatar_name and scene_or_prefab.suffix.lower() == ".unity":
        wanted_low = str(avatar_name).strip().lower()
        for transform_id, transform_info in transforms.items():
            game_object_file_id = str(transform_info.get("go_fid", ""))
            game_object_name = str(gameobjects.get(game_object_file_id, {}).get("name", "") or "").strip().lower()
            if game_object_name == wanted_low:
                stop_transform = transform_id
                break
        if stop_transform is not None:
            subtree_trs = set()
            stack_trs = [stop_transform]
            while stack_trs:
                cur_transform = stack_trs.pop()
                if cur_transform in subtree_trs:
                    continue
                subtree_trs.add(cur_transform)
                stack_trs.extend(children_by_transform.get(cur_transform, []))

    found_mats: List[Path] = []
    seen_mat_keys: set[str] = set()

    def _push_mat(cand_path: Optional[Path]) -> None:
        if cand_path and cand_path.is_file() and cand_path.suffix.lower() == ".mat":
            key_str = str(cand_path.resolve()).lower()
            if key_str not in seen_mat_keys:
                seen_mat_keys.add(key_str)
                found_mats.append(cand_path)

    for game_object_file_id, rend_info in doc_data.get("renderers", {}).items():
        if subtree_trs is not None and game_object_to_transform.get(game_object_file_id) not in subtree_trs:
            continue
        is_act = modular_avatar_helper._is_game_object_active_in_doc(
            doc_data, game_object_file_id, stop_transform=stop_transform
        ) and bool(rend_info.get("enabled", True))
        if not is_act:
            continue
        for mat_guid in rend_info.get("mat_guids", []):
            _push_mat(guid_map.get(str(mat_guid).lower()))

    prefab_queue: List[Path] = []
    for prefab_instance_info in doc_data.get("prefab_instances", {}).values():
        if not prefab_instance_info.get("active", True):
            continue
        if subtree_trs is not None and str(prefab_instance_info.get("parent_tr", "0")) not in subtree_trs:
            continue
        src_pref = guid_map.get(str(prefab_instance_info.get("source_guid", "")).lower())
        if src_pref and src_pref.suffix.lower() == ".prefab" and src_pref.is_file():
            prefab_queue.append(src_pref)

    visited_prefabs: set[str] = set()
    while prefab_queue:
        cur_pref = prefab_queue.pop(0)
        pref_key = str(cur_pref.resolve()).lower()
        if pref_key in visited_prefabs:
            continue
        visited_prefabs.add(pref_key)
        pref_doc = modular_avatar_helper.parse_unity_yaml_with_ma(cur_pref)
        for game_object_file_id, rend_info in pref_doc.get("renderers", {}).items():
            is_act = modular_avatar_helper._is_game_object_active_in_doc(pref_doc, game_object_file_id) and bool(
                rend_info.get("enabled", True)
            )
            if not is_act:
                continue
            for mat_guid in rend_info.get("mat_guids", []):
                _push_mat(guid_map.get(str(mat_guid).lower()))
        for prefab_instance_info in pref_doc.get("prefab_instances", {}).values():
            if not prefab_instance_info.get("active", True):
                continue
            src_pref = guid_map.get(str(prefab_instance_info.get("source_guid", "")).lower())
            if src_pref and src_pref.suffix.lower() == ".prefab" and src_pref.is_file():
                prefab_queue.append(src_pref)

    return found_mats


def collect_avatar_materials(
    scene_or_prefab: Optional[Path],
    project_dir: Path,
    source_fbx: Path,
    extra_fbxs: Sequence[Path] = (),
    ma_plan: Optional[Dict[str, Any]] = None,
    avatar_name: Optional[str] = None,
) -> Dict[str, Dict[str, Any]]:
    """
    Collect and parse `.mat` descriptors referenced strictly by the selected avatar
    (via `ma_plan` or scoped Unity subtree) or colocated near its FBX files.
    """
    guid_root = project_dir / "Assets" if (project_dir / "Assets").is_dir() else project_dir
    guid_map = _index_project_guids(guid_root)

    discovered_mat_paths: List[Path] = []
    seen_paths: set[str] = set()

    def _add_mat(candidate_path: Optional[Path]) -> None:
        if candidate_path and candidate_path.is_file() and candidate_path.suffix.lower() == ".mat":
            key_str = str(candidate_path.resolve()).lower()
            if key_str not in seen_paths:
                seen_paths.add(key_str)
                discovered_mat_paths.append(candidate_path)

    if isinstance(ma_plan, dict) and ma_plan.get("loaded"):
        for mat_list in (ma_plan.get("mesh_materials") or {}).values():
            if not isinstance(mat_list, list):
                continue
            for mat_entry in mat_list:
                if isinstance(mat_entry, dict) and mat_entry.get("mat_path"):
                    _add_mat(Path(str(mat_entry["mat_path"])))
        for inst_entry in ma_plan.get("fbx_instances") or ():
            if not isinstance(inst_entry, dict):
                continue
            for mat_list in (inst_entry.get("mesh_materials") or {}).values():
                if not isinstance(mat_list, list):
                    continue
                for mat_entry in mat_list:
                    if isinstance(mat_entry, dict) and mat_entry.get("mat_path"):
                        _add_mat(Path(str(mat_entry["mat_path"])))
        for mat_guid in ma_plan.get("active_mat_guids") or ():
            _add_mat(guid_map.get(str(mat_guid).lower()))

    resolved_avatar_label = avatar_name or (
        str(ma_plan.get("avatar_name", "") or "").strip() if isinstance(ma_plan, dict) else ""
    )
    if not discovered_mat_paths and scene_or_prefab and scene_or_prefab.is_file():
        for scoped_mat in _collect_scoped_scene_mat_guids(
            scene_or_prefab, guid_map, avatar_name=resolved_avatar_label or None
        ):
            _add_mat(scoped_mat)

    if not discovered_mat_paths:
        for anchor_fbx in [source_fbx, *list(extra_fbxs)]:
            if not anchor_fbx.exists():
                continue
            for search_dir in (anchor_fbx.parent, anchor_fbx.parent.parent):
                if not search_dir.is_dir():
                    continue
                for mat_file in search_dir.rglob("*.mat"):
                    _add_mat(mat_file)

    materials_by_name: Dict[str, Dict[str, Any]] = {}
    for mat_file in discovered_mat_paths:
        parsed_mat = parse_unity_material_file(mat_file, guid_map)
        base_key = parsed_mat["name"]
        if base_key not in materials_by_name:
            materials_by_name[base_key] = parsed_mat
        else:
            disambig = f"{base_key} ({mat_file.parent.name})"
            if disambig in materials_by_name:
                disambig = f"{base_key}_{len(materials_by_name)}"
            parsed_mat["name"] = disambig
            materials_by_name[disambig] = parsed_mat
    return materials_by_name


_MICRO_NORMAL_TILING = 8.0  # a normal map tiled this many times or more is micro-detail (skin pores at 100x)
_MICRO_NORMAL_MIN_REPEAT_PX = 8  # ...and stays only while one repeat is still this wide in the normal atlas the game receives


def _bump_cell_image(bump_path: Union[str, Path], bump_tiling: Sequence[float], cell_width: int, cell_height: int,
                     normal_ratio: float = 0.25) -> Optional["Image.Image"]:
    """The normal map as it fills one atlas cell (RGBA), or None when the cell stays flat. A map tiled less than 8 times is stretched
    once over the cell. A map tiled 8 times or more is micro-detail: stretched once it would enlarge the grain into deep wrinkles (skin
    pores at 100x), and left out it would take the ONLY relief of a material away (a weave tiled 12 times). So it is repeated the way
    Unity tiles it, and only while one repeat is still at least 8 px wide in the normal atlas the game receives: that atlas is the
    diffuse one scaled by `normal_ratio` (512 px out of 2048 by default, so 32 px in the cell), and a finer repeat is under what it can
    show and stays flat, as the pores do at the default sizes (a larger normal atlas can show them, and then they are repeated, as in Unity).
    The sign of the tiling is ignored, as it always was: a mirrored map repeats unmirrored."""
    tile_x, tile_y = (abs(float(value)) for value in tuple(bump_tiling)[:2])
    if not (math.isfinite(tile_x) and math.isfinite(tile_y)):
        return None  # a tiling no one writes (1e999 in the .mat) must not stop the build: the cell stays flat
    micro = max(tile_x, tile_y) >= _MICRO_NORMAL_TILING
    repeat_x = max(1, int(round(tile_x))) if micro else 1
    repeat_y = max(1, int(round(tile_y))) if micro else 1
    repeat_width, repeat_height = cell_width // repeat_x, cell_height // repeat_y
    if micro and min(repeat_width, repeat_height) * float(normal_ratio) < _MICRO_NORMAL_MIN_REPEAT_PX:
        return None
    with Image.open(bump_path) as raw_bump_img:
        repeat_img = raw_bump_img.convert("RGBA").resize((max(1, repeat_width), max(1, repeat_height)), Image.Resampling.LANCZOS)
    if repeat_x == 1 and repeat_y == 1:
        return repeat_img
    tiled = Image.fromarray(numpy_lib.tile(numpy_lib.array(repeat_img), (repeat_y, repeat_x, 1)), "RGBA")
    if tiled.size != (cell_width, cell_height):  # the division left a few pixels over: spread them (less than 1 px per repeat)
        tiled = tiled.resize((cell_width, cell_height), Image.Resampling.BILINEAR)
    return tiled


def _load_tinted_tile(
    tex_path: Path,
    tile_size: int,
    color_rgba: Sequence[float],
    emission_tex: Optional[str] = None,
    emission_rgba: Sequence[float] = (0.0, 0.0, 0.0, 1.0),
    alpha_mask_tex: Optional[str] = None,
    alpha_mask_scale: float = 1.0,
    alpha_mask_val: float = 0.0,
    preserve_alpha: bool = False,
    alpha_mask_mode: int = 1,
) -> Image.Image:
    """Load a texture tile resized to `tile_size`, applying `_Color` and optional `_AlphaMask`."""
    tile_img = (
        Image.open(tex_path)
        .convert("RGBA")
        .resize((tile_size, tile_size), Image.Resampling.LANCZOS)
    )
    arr_float = numpy_lib.array(tile_img, dtype=numpy_lib.float32)
    for chan_idx in range(3):
        arr_float[:, :, chan_idx] *= float(color_rgba[chan_idx])
    if preserve_alpha:
        color_alpha = max(0.0, min(1.0, float(color_rgba[3]) if len(color_rgba) >= 4 else 1.0))
        arr_float[:, :, 3] *= color_alpha
        mask_mode_int = int(alpha_mask_mode)
        if mask_mode_int in (1, 2, 3, 4):
            alpha_mask_red = None
            if alpha_mask_tex and Path(alpha_mask_tex).is_file():
                alpha_mask_img = (
                    Image.open(alpha_mask_tex)
                    .convert("RGBA")
                    .resize((tile_size, tile_size), Image.Resampling.LANCZOS)
                )
                alpha_mask_red = numpy_lib.array(alpha_mask_img, dtype=numpy_lib.float32)[:, :, 0] / 255.0
                if hair_bake_layer.resolve_texture_srgb_flag(alpha_mask_tex):
                    alpha_mask_red = numpy_lib.where(
                        alpha_mask_red <= 0.04045,
                        alpha_mask_red / 12.92,
                        numpy_lib.power((alpha_mask_red + 0.055) / 1.055, 2.4),
                    )
            elif abs(float(alpha_mask_scale) - 1.0) > 1e-4 or abs(float(alpha_mask_val)) > 1e-4:
                alpha_mask_red = numpy_lib.ones((tile_size, tile_size), dtype=numpy_lib.float32)
            if alpha_mask_red is not None:
                eff_mask = numpy_lib.clip(alpha_mask_red * float(alpha_mask_scale) + float(alpha_mask_val), 0.0, 1.0)
                if mask_mode_int == 1:
                    arr_float[:, :, 3] = eff_mask * 255.0
                elif mask_mode_int == 2:
                    arr_float[:, :, 3] *= eff_mask
                elif mask_mode_int == 3:
                    arr_float[:, :, 3] = numpy_lib.clip(arr_float[:, :, 3] + eff_mask * 255.0, 0.0, 255.0)
                elif mask_mode_int == 4:
                    arr_float[:, :, 3] = numpy_lib.clip(arr_float[:, :, 3] - eff_mask * 255.0, 0.0, 255.0)
    else:
        arr_float[:, :, 3] = 255.0

    if emission_tex and Path(emission_tex).is_file():
        emission_magnitude = max(float(emission_rgba[0]), float(emission_rgba[1]), float(emission_rgba[2]))
        if emission_magnitude > 0.02:
            emission_img = (
                Image.open(emission_tex)
                .convert("RGBA")
                .resize((tile_size, tile_size), Image.Resampling.LANCZOS)
            )
            emission_arr = numpy_lib.array(emission_img, dtype=numpy_lib.float32)
            for chan_idx in range(3):
                arr_float[:, :, chan_idx] += (
                    emission_arr[:, :, chan_idx] * float(emission_rgba[chan_idx]) * 0.65
                )

    clamped = numpy_lib.clip(arr_float, 0.0, 255.0).astype(numpy_lib.uint8)
    return Image.fromarray(clamped, "RGBA")


def _sample_mask_mean_red(mask_path: Optional[Path]) -> float:
    """Return average normalized red channel [0.0..1.0] for a mask image, or 1.0 when absent."""
    if not mask_path or Image is None or not Path(mask_path).is_file():
        return 1.0
    try:
        with Image.open(mask_path) as mask_img:
            red_arr = numpy_lib.array(mask_img.convert("L"), dtype=numpy_lib.float32) / 255.0
        return float(numpy_lib.clip(red_arr.mean(), 0.0, 1.0))
    except Exception:
        return 1.0


def _read_float_prop(props_map: Dict[str, Any], prop_key: str, default_val: float) -> float:
    """Read a numeric shader float property without treating explicit 0.0 as falsy."""
    raw_val = props_map.get(prop_key)
    return float(default_val) if raw_val is None else float(raw_val)


def compute_cloth_matcap_lut_weights(parsed_mat: Dict[str, Any]) -> Tuple[float, float]:
    """Compute primary and 2nd-layer additive MatCap LUT weights in [0.0..1.0] for cloth materials."""
    floats = parsed_mat.get("floats", {}) or {}
    colors = parsed_mat.get("colors", {}) or {}
    primary_weight = 0.0
    second_weight = 0.0
    primary_on = _read_float_prop(floats, "_UseMatCap", 0.0) >= 0.5
    primary_mode = int(round(_read_float_prop(floats, "_MatCapBlendMode", 1.0)))
    if primary_on and primary_mode in (1, 2):
        primary_blend = _read_float_prop(floats, "_MatCapBlend", 1.0)
        primary_col = colors.get("_MatCapColor") or (1.0, 1.0, 1.0, 0.35)
        primary_alpha = float(primary_col[3]) if len(primary_col) >= 4 else 1.0
        primary_weight = max(0.0, min(1.0, primary_blend * primary_alpha))
    second_on = _read_float_prop(floats, "_UseMatCap2nd", 0.0) >= 0.5
    second_mode = int(round(_read_float_prop(floats, "_MatCap2ndBlendMode", 1.0)))
    if second_on and second_mode in (1, 2):
        second_blend = _read_float_prop(floats, "_MatCap2ndBlend", 1.0)
        second_col = colors.get("_MatCap2ndColor") or (1.0, 1.0, 1.0, 0.35)
        second_alpha = float(second_col[3]) if len(second_col) >= 4 else 1.0
        second_weight = max(0.0, min(1.0, 0.65 * second_blend * second_alpha))
    if (primary_weight + second_weight) < 0.005 and _read_float_prop(floats, "_UseRim", 0.0) >= 0.5:
        primary_weight = 0.10
    return (primary_weight, second_weight)


def compute_cloth_matcap_lut_weight(parsed_mat: Dict[str, Any]) -> float:
    """Compute combined per-material cloth MatCap LUT weight in [0.0..1.0] from Unity lilToon properties."""
    primary_weight, second_weight = compute_cloth_matcap_lut_weights(parsed_mat)
    return max(0.0, min(1.0, primary_weight + second_weight))


def compute_translucent_render_queue_sort_key(
    is_translucent: bool,
    render_queue: int,
    orig_slot: int,
    poly_idx: int,
) -> Tuple[int, int, int, int]:
    """Return deterministic face sort key ordering opaque faces before ascending RenderQueue translucent faces."""
    return (1 if is_translucent else 0, int(render_queue) if is_translucent else 0, int(orig_slot), int(poly_idx))


def sort_translucent_faces_by_render_queue(
    joined_mesh_obj: Any,
    translucent_poly_set: set[int],
    poly_orig_slots: Sequence[int],
    poly_roles: List[str],
    slot_regions: Dict[int, Dict[str, Any]],
) -> List[str]:
    """Reorder translucent ped_alpha polygons in ascending Unity RenderQueue order while keeping poly_roles synced."""
    if not translucent_poly_set:
        return poly_roles
    trans_queue_keys = {
        (int((slot_regions.get(poly_orig_slots[idx]) or {}).get("render_queue", 3000)), int(poly_orig_slots[idx]))
        for idx in translucent_poly_set
    }
    if len(trans_queue_keys) < 2:
        return poly_roles
    import bmesh

    mesh_data = joined_mesh_obj.data
    bmesh_obj = bmesh.new()
    bmesh_obj.from_mesh(mesh_data)
    bmesh_obj.faces.ensure_lookup_table()
    orig_idx_layer = bmesh_obj.faces.layers.int.new("vtoon_orig_idx")
    sort_keys: List[Tuple[int, int, int, int]] = []
    for face_idx, face_item in enumerate(bmesh_obj.faces):
        face_item[orig_idx_layer] = face_idx
        is_trans = face_idx in translucent_poly_set
        orig_slot = poly_orig_slots[face_idx]
        reg_queue = int((slot_regions.get(orig_slot) or {}).get("render_queue", 3000))
        sort_keys.append(compute_translucent_render_queue_sort_key(is_trans, reg_queue, orig_slot, face_idx))
    ordered_indices = sorted(range(len(sort_keys)), key=lambda sort_idx: sort_keys[sort_idx])
    rank_for_orig = [0] * len(sort_keys)
    for rank_pos, orig_pos in enumerate(ordered_indices):
        rank_for_orig[orig_pos] = rank_pos
    bmesh_obj.faces.sort(key=lambda face_item: rank_for_orig[face_item[orig_idx_layer]])
    bmesh_obj.faces.ensure_lookup_table()
    reordered_roles = [poly_roles[face_item[orig_idx_layer]] for face_item in bmesh_obj.faces]
    bmesh_obj.faces.layers.int.remove(orig_idx_layer)
    bmesh_obj.to_mesh(mesh_data)
    bmesh_obj.free()
    mesh_data.update()
    sorted_queues = sorted({item[0] for item in trans_queue_keys})
    print(f"[VToon] Sorted {len(translucent_poly_set)} translucent ped_alpha polygons by ascending Unity RenderQueue ({sorted_queues}).", flush=True)
    return reordered_roles


def build_universal_avatar_atlas(
    *,
    ped_name: str,
    project_dir: Path,
    scene_or_prefab: Optional[Path],
    source_fbx: Path,
    extra_fbxs: Sequence[Path] = (),
    output_dir: Path,
    atlas_size: int = 2048,
    normal_size: int = 0,
    texture_overrides: Optional[Dict[str, str]] = None,
    vtoon_char_id: int = 4,
    sync_to_game: bool = True,
    ma_plan: Optional[Dict[str, Any]] = None,
    avatar_name: Optional[str] = None,
    outline_hull: float = 0.0,
    texture_stem: str = "",
) -> Dict[str, Any]:
    """
    Build a combined diffuse atlas (512..8192px), normal map, black spec map,
    `<ped_name>_atlas.ytd`, and `atlas_manifest.json` mapping each material name
    to its UV quadrant `(u_offset, v_offset, u_scale, v_scale)`.
    """
    atlas_size = atlas_tile_layout.clamp_atlas_size(atlas_size)
    normal_size = int(normal_size or 0)
    output_dir.mkdir(parents=True, exist_ok=True)
    textures_dir = output_dir / "textures"
    textures_dir.mkdir(parents=True, exist_ok=True)

    if ma_plan is not None or avatar_name:
        materials_map = collect_avatar_materials(
            scene_or_prefab,
            project_dir,
            source_fbx,
            extra_fbxs=extra_fbxs,
            ma_plan=ma_plan,
            avatar_name=avatar_name,
        )
    else:
        materials_map = collect_avatar_materials(
            scene_or_prefab, project_dir, source_fbx, extra_fbxs=extra_fbxs
        )

    overrides_low: Dict[str, str] = {}
    for raw_mat_key, raw_tex_val in (texture_overrides or {}).items():
        tex_raw_str = str(raw_tex_val or "").strip()
        if not tex_raw_str:
            continue
        try:
            host_tex = str(project_paths.to_host_path(tex_raw_str, project_root_dir=project_dir))
        except Exception:
            host_tex = tex_raw_str
        if Path(host_tex).is_file():
            norm_mat_key = re.sub(r"\s*\(instance\)$", "", str(raw_mat_key).strip(), flags=re.I).lower()
            if norm_mat_key:
                overrides_low[norm_mat_key] = host_tex

    if overrides_low:
        wildcard_tex = overrides_low.get("*") or overrides_low.get("__all__") or ""
        for mat_name, mat_info in materials_map.items():
            mat_key = re.sub(r"\s*\(instance\)$", "", str(mat_name).strip(), flags=re.I).lower()
            chosen_tex = overrides_low.get(mat_key) or wildcard_tex
            if chosen_tex:
                mat_info["main_tex"] = chosen_tex
                mat_info["mat_path"] = ""
                mat_info["color_rgba"] = [1.0, 1.0, 1.0, 1.0]

    # Deduplicate materials sharing identical diffuse texture + tint + HSVG/2nd-layer signature
    tile_entries: List[Dict[str, Any]] = []
    tile_key_to_idx: Dict[Tuple[Any, ...], int] = {}
    material_to_tile_idx: Dict[str, int] = {}

    for mat_name in sorted(materials_map.keys()):
        mat_info = materials_map[mat_name]
        if mat_info.get("is_body_alpha_overlay"):
            continue
        main_tex = mat_info.get("main_tex")
        tint_rgb = tuple(round(float(val), 3) for val in mat_info["color_rgba"][:3])
        hsvg_sig = tuple(round(float(val), 3) for val in (mat_info.get("hsvg_rgba") or (0.0, 1.0, 1.0, 1.0))[:4])
        use_2nd = int(round(float(mat_info.get("use_main2nd", 0.0))))
        alpha_sig = (
            int(mat_info.get("alpha_mask_mode", 0)),
            str(mat_info.get("alpha_mask_tex") or "").lower(),
            round(float(mat_info.get("alpha_mask_val", 0.0)), 3),
            int(mat_info.get("render_queue", 2000)),
        )
        raw_mat_path = str(mat_info.get("mat_path", "") or "").lower()
        if main_tex and Path(main_tex).is_file():
            dedup_key = (str(Path(main_tex).resolve()).lower(), tint_rgb, hsvg_sig, use_2nd, alpha_sig)
            if os.environ.get("VRC2GTAV_BUILD_GEN9") == "1" and raw_mat_path and Path(mat_info.get("mat_path", "")).is_file():
                # Enhanced (CS-15): the Main 2nd / 3rd layers decide the colour too, so materials with other layers get their own tile
                import vtoon_main_layers
                layers_anchor = project_dir / "Assets" if (project_dir / "Assets").is_dir() else project_dir
                dedup_key += (vtoon_main_layers.layers_signature(
                    hair_bake_layer.parse_unity_material(Path(mat_info["mat_path"]), unity_assets_root=layers_anchor)),)
            if os.environ.get("VRC2GTAV_BUILD_GEN9") == "1":
                import blender_sheer_garment_layer

                two_pass_cutoff = blender_sheer_garment_layer.two_pass_cutoff(mat_info)
                if two_pass_cutoff is not None:  # a fabric the shader draws twice must not share a tile with one it draws once
                    dedup_key += ("two_pass", two_pass_cutoff)
            resolved_main_tex = main_tex
        else:
            dedup_key = ("__solid_color__", tint_rgb, alpha_sig, raw_mat_path)
            resolved_main_tex = "__SOLID_COLOR__"
        if dedup_key not in tile_key_to_idx:
            tile_idx = len(tile_entries)
            tile_key_to_idx[dedup_key] = tile_idx
            tile_entries.append(
                {
                    "main_tex": resolved_main_tex,
                    "color_rgba": mat_info["color_rgba"],
                    "bump_tex": mat_info.get("bump_tex"),
                    "bump_scale": mat_info.get("bump_scale", 0.5),
                    "bump_tiling": mat_info.get("bump_tiling", [1.0, 1.0]),
                    "smoothness_tex": mat_info.get("smoothness_tex"),
                    "spec_gloss_tex": mat_info.get("spec_gloss_tex"),
                    "metallic_gloss_tex": mat_info.get("metallic_gloss_tex"),
                    "emission_tex": mat_info.get("emission_tex"),
                    "emission_rgba": mat_info.get("emission_rgba", [0.0, 0.0, 0.0, 1.0]),
                    "alpha_mask_tex": mat_info.get("alpha_mask_tex"),
                    "alpha_mask_mode": int(mat_info.get("alpha_mask_mode", 0)),
                    "alpha_mask_scale": mat_info.get("alpha_mask_scale", 1.0),
                    "alpha_mask_val": mat_info.get("alpha_mask_val", 0.0),
                    "alpha_mode": mat_info.get("alpha_mode", "opaque"),
                    "render_queue": int(mat_info.get("render_queue", 2000)),
                    "is_double_sided": mat_info.get("is_double_sided", False),
                    "cull_mode": mat_info.get("cull_mode", 2.0),
                    "cutoff": mat_info.get("cutoff", 0.5),
                    "mat_path": mat_info.get("mat_path", ""),
                    "shader_guid": mat_info.get("shader_guid", ""),
                    "pre_pass": mat_info.get("pre_pass"),
                    "materials": [mat_name],
                }
            )
        else:
            tile_idx = tile_key_to_idx[dedup_key]
            tile_entries[tile_idx]["materials"].append(mat_name)
        material_to_tile_idx[mat_name] = tile_idx

    # Fallback scan for Texture/*.png when no .mat was discovered
    if not tile_entries:
        png_candidates = sorted(
            png_path for png_path in project_dir.rglob("*.png")
            if "mask" not in str(png_path).lower()
            and "normal" not in str(png_path).lower()
            and "matcap" not in str(png_path).lower()
        )[:4]
        for idx, png_path in enumerate(png_candidates):
            tile_entries.append(
                {
                    "main_tex": str(png_path),
                    "color_rgba": [1.0, 1.0, 1.0, 1.0],
                    "bump_tex": None,
                    "bump_scale": 0.5,
                    "emission_tex": None,
                    "emission_rgba": [0.0, 0.0, 0.0, 1.0],
                    "materials": [png_path.stem],
                }
            )
            material_to_tile_idx[png_path.stem] = idx

    if not tile_entries:
        raise FileNotFoundError(f"No diffuse textures found for avatar in {project_dir}")
    import outline_hull_layer

    # Optional inverted-hull outline: one flat swatch per lilToon _OutlineColor (outline_hull_layer.py)
    hull_tiles, outline_hull_specs = outline_hull_layer.collect_outline_hull_tiles(materials_map, outline_hull)
    tile_entries.extend(hull_tiles)

    assets_anchor = project_dir / "Assets" if (project_dir / "Assets").is_dir() else project_dir

    def render_tile_image(entry_data: Dict[str, Any], cell_width: int, cell_height: int) -> "Image.Image":
        entry_mat_path = entry_data.get("mat_path", "")
        is_opaque_tile = str(entry_data.get("alpha_mode", "opaque")) == "opaque"
        tile_img = None
        if entry_mat_path and Path(entry_mat_path).is_file():
            baked_res = hair_bake_layer.bake_liltoon_mat_to_image(
                entry_mat_path,
                tile_size=(cell_width, cell_height),
                preserve_alpha=(not is_opaque_tile),
                unity_assets_root=assets_anchor,
                diffuse_only=True,
            )
            if baked_res is not None:
                tile_img = baked_res[0]
        if tile_img is None and entry_data["main_tex"] == "__SOLID_COLOR__":
            tint_vals = entry_data.get("color_rgba") or (1.0, 1.0, 1.0, 1.0)
            solid_rgb = tuple(
                max(0, min(255, int(round(float(tint_vals[chan_idx]) * 255.0))))
                for chan_idx in range(3)
            )
            tile_img = Image.new("RGBA", (cell_width, cell_height), (*solid_rgb, 255))
        if tile_img is None:
            tile_img = _load_tinted_tile(
                Path(entry_data["main_tex"]),
                max(cell_width, cell_height),
                entry_data["color_rgba"],
                emission_tex=entry_data.get("emission_tex"),
                emission_rgba=entry_data.get("emission_rgba", (0.0, 0.0, 0.0, 1.0)),
                alpha_mask_tex=entry_data.get("alpha_mask_tex"),
                alpha_mask_scale=float(entry_data.get("alpha_mask_scale", 1.0)),
                alpha_mask_val=float(entry_data.get("alpha_mask_val", 0.0)),
                preserve_alpha=(not is_opaque_tile),
                alpha_mask_mode=int(entry_data.get("alpha_mask_mode", 0)),
            )
        if tile_img.size != (cell_width, cell_height):
            tile_img = tile_img.resize((cell_width, cell_height), Image.Resampling.LANCZOS)
        return tile_img

    # Pre-warm GUID index once before fanning out tile threads so workers hit the in-memory cache.
    if hasattr(hair_bake_layer, "_index_meta_tree") and assets_anchor.is_dir():
        try:
            hair_bake_layer._index_meta_tree(assets_anchor, use_disk_cache=True)
        except Exception:
            pass

    # Flat-colour materials share one cell as small swatches; the rest get >= 1024 px cells. A bump map does
    # not keep a flat material out: the atlas normal map is at most 512 px for every tile together anyway
    import concurrent.futures

    probe_px = atlas_tile_layout.SWATCH_PROBE_PX
    tile_worker_count = min(8, max(1, os.cpu_count() or 4), max(1, len(tile_entries)))

    def _probe_tile_swatch(entry_data: Dict[str, Any]) -> bool:
        entry_mat_path = entry_data.get("mat_path", "")
        if entry_data.get("main_tex") == "__SOLID_COLOR__" and not (entry_mat_path and Path(entry_mat_path).is_file()):
            return True
        return atlas_tile_layout.is_flat_colour_tile(render_tile_image(entry_data, probe_px, probe_px))

    if tile_worker_count > 1 and len(tile_entries) > 1:
        with concurrent.futures.ThreadPoolExecutor(max_workers=tile_worker_count) as probe_pool:
            swatch_flags = list(probe_pool.map(_probe_tile_swatch, tile_entries))
    else:
        swatch_flags = [_probe_tile_swatch(entry_data) for entry_data in tile_entries]
    atlas_plan = atlas_tile_layout.plan_atlas_layout(swatch_flags, atlas_size)
    if atlas_plan["atlas_size"] != atlas_size:
        print(
            f"[Atlas] {ped_name}: atlas raised from {atlas_size} to {atlas_plan['atlas_size']} px so each "
            f"textured material gets {atlas_plan['cell_px']} px",
            flush=True,
        )
    atlas_size = int(atlas_plan["atlas_size"])
    grid_dim = int(atlas_plan["grid_dim"])
    # the normal atlas the game receives is this fraction of the diffuse one (decided below once the tiles are known; it only matters when a
    # tile has a normal map, and then it is this size)
    planned_normal_size = min(atlas_size, normal_size) if normal_size > 0 else min(atlas_size, 512)
    normal_ratio = planned_normal_size / float(atlas_size)
    print(
        f"[Atlas] {ped_name}: {len(tile_entries)} tiles -> {grid_dim}x{grid_dim} grid of {atlas_plan['cell_px']} px, "
        f"{atlas_plan['swatch_count']} flat colours packed as swatches",
        flush=True,
    )
    atlas_canvas = Image.new("RGBA", (atlas_size, atlas_size), (210, 195, 195, 255))
    normal_canvas = Image.new("RGBA", (atlas_size, atlas_size), (128, 128, 255, 255))
    spec_canvas = Image.new("RGBA", (atlas_size, atlas_size), (0, 0, 0, 255))
    has_bump_map = False
    gloss_stats: Dict[str, Any] = {
        "has_spec_map": False,
        "max_spec": 0.0,
        "max_smooth": 0.0,
        "max_bump": 0.0,
        "glossy_mats": set(),
    }

    uv_regions_by_mat: Dict[str, Dict[str, Any]] = {}
    uv_regions_by_mat_path: Dict[str, Dict[str, Any]] = {}
    uv_regions_by_tex_stem: Dict[str, Dict[str, Any]] = {}

    def _build_single_tile_bundle(tile_pair: Tuple[int, Dict[str, Any]]) -> Dict[str, Any]:
        tile_idx, entry_data = tile_pair
        tile_plan = atlas_plan["tiles"][tile_idx]
        paste_x = int(tile_plan["paint_x0"])
        paste_y = int(tile_plan["paint_y0"])
        cell_width = max(1, int(tile_plan["paint_x1"]) - paste_x)
        cell_height = max(1, int(tile_plan["paint_y1"]) - paste_y)
        is_opaque_tile = str(entry_data.get("alpha_mode", "opaque")) == "opaque"
        tile_img = render_tile_image(entry_data, cell_width, cell_height)
        tile_alpha_min = int(numpy_lib.array(tile_img)[..., 3].min())
        effective_alpha_mode = (
            "opaque"
            if (is_opaque_tile or tile_alpha_min >= 254)
            else str(entry_data.get("alpha_mode", "opaque"))
        )
        if effective_alpha_mode == "opaque":
            tile_img = tile_img.convert("RGB").convert("RGBA")

        normal_tile = None
        bump_tex = entry_data.get("bump_tex")
        bump_tiling = entry_data.get("bump_tiling") or (1.0, 1.0)
        # High-frequency micro-detail normal maps (e.g. skin pores tiled 100x100 in Unity) cannot be baked at 1x1 into an atlas
        # cell without enlarging micro-grain into deep wrinkles: one tiled 8x or more is repeated as Unity does, or left flat when
        # one repeat would be under 8 px in the normal atlas the game receives (32 px in the cell at the default 1/4).
        bump_img = None
        if bump_tex and Path(bump_tex).is_file() and effective_alpha_mode != "transparent":
            bump_img = _bump_cell_image(bump_tex, bump_tiling, cell_width, cell_height, normal_ratio)
            tiling_pair = tuple(abs(float(value)) for value in tuple(bump_tiling)[:2])
            # above 32x (pores) a flat cell is the design and says nothing; neither does a normal atlas that was asked flat (--normal-size 64 or less)
            if (bump_img is None and all(math.isfinite(value) for value in tiling_pair) and _MICRO_NORMAL_TILING <= max(tiling_pair) <= 32.0
                    and not 0 < normal_size <= 64):
                advice = "--normal-size raises it" if normal_ratio < 1.0 else "the cell itself is too small: raise --atlas-size"
                print(f"[Atlas] {ped_name}: the normal map of {Path(entry_data.get('mat_path') or 'a material').stem} (tiled "
                      f"{bump_tiling[0]:g}x{bump_tiling[1]:g}) stays flat: one repeat would be under {_MICRO_NORMAL_MIN_REPEAT_PX} px in the "
                      f"{planned_normal_size} px normal atlas ({advice})", flush=True)
        if bump_img is not None:
            bump_arr = numpy_lib.array(bump_img, dtype=numpy_lib.float32)
            bscale = max(0.15, min(1.0, float(entry_data.get("bump_scale", 0.5))))
            bump_arr[:, :, 0] = 128.0 + (bump_arr[:, :, 0] - 128.0) * bscale
            bump_arr[:, :, 1] = 128.0 + (bump_arr[:, :, 1] - 128.0) * bscale
            bump_arr[:, :, 2] = 255.0 - (255.0 - bump_arr[:, :, 2]) * bscale
            bump_arr[:, :, 3] = 255.0
            normal_tile = Image.fromarray(
                numpy_lib.clip(bump_arr, 0.0, 255.0).astype(numpy_lib.uint8), "RGBA"
            )
        spec_payload = _compute_tile_spec_payload(entry_data, cell_width, cell_height)
        return {
            "tile_idx": tile_idx,
            "entry_data": entry_data,
            "tile_plan": tile_plan,
            "paste_x": paste_x,
            "paste_y": paste_y,
            "tile_img": tile_img,
            "effective_alpha_mode": effective_alpha_mode,
            "normal_tile": normal_tile,
            "spec_payload": spec_payload,
        }

    indexed_entries = list(enumerate(tile_entries))
    if tile_worker_count > 1 and len(indexed_entries) > 1:
        with concurrent.futures.ThreadPoolExecutor(max_workers=tile_worker_count) as render_pool:
            rendered_bundles = list(render_pool.map(_build_single_tile_bundle, indexed_entries))
    else:
        rendered_bundles = [_build_single_tile_bundle(tile_pair) for tile_pair in indexed_entries]

    for tile_bundle in rendered_bundles:
        tile_idx = int(tile_bundle["tile_idx"])
        entry_data = tile_bundle["entry_data"]
        tile_plan = tile_bundle["tile_plan"]
        paste_x = int(tile_bundle["paste_x"])
        paste_y = int(tile_bundle["paste_y"])
        effective_alpha_mode = str(tile_bundle["effective_alpha_mode"])
        atlas_canvas.paste(tile_bundle["tile_img"], (paste_x, paste_y))
        if tile_bundle["normal_tile"] is not None:
            normal_canvas.paste(tile_bundle["normal_tile"], (paste_x, paste_y))
            has_bump_map = True
        _apply_tile_spec_payload(tile_bundle["spec_payload"], spec_canvas, paste_x, paste_y, gloss_stats)

        # PIL top row corresponds to top V=[1 - uv_y1/atlas_size, ...] in Blender/RAGE UV space
        u_offset = float(tile_plan["uv_x0"]) / float(atlas_size)
        u_scale = float(tile_plan["uv_x1"] - tile_plan["uv_x0"]) / float(atlas_size)
        v_offset = 1.0 - (float(tile_plan["uv_y1"]) / float(atlas_size))
        v_scale = float(tile_plan["uv_y1"] - tile_plan["uv_y0"]) / float(atlas_size)
        region_spec = {
            "tile_index": tile_idx,
            "cell_index": int(tile_plan["cell_index"]),
            "is_swatch": bool(tile_plan["is_swatch"]),
            "grid_dim": grid_dim,
            "u_offset": u_offset,
            "v_offset": v_offset,
            "u_scale": u_scale,
            "v_scale": v_scale,
            "diffuse_src": "" if entry_data["main_tex"] == "__SOLID_COLOR__" else entry_data["main_tex"],
            "alpha_mode": effective_alpha_mode,
            "render_queue": int(entry_data.get("render_queue", 3000 if effective_alpha_mode == "transparent" else 2000)),
            "is_double_sided": bool(entry_data.get("is_double_sided", False)),
            "cull_mode": float(entry_data.get("cull_mode", 2.0)),
            "cutoff": float(entry_data.get("cutoff", 0.5)),
            "mat_path": entry_data.get("mat_path", ""),
        }
        if entry_data.get("pre_pass") is not None:  # only the Enhanced builder reads the pre pass of the material (VRC2GTAV_BUILD_GEN9)
            region_spec["shader_guid"] = str(entry_data.get("shader_guid", ""))
            region_spec["pre_pass"] = entry_data["pre_pass"]
        if entry_data["main_tex"] != "__SOLID_COLOR__":
            tex_stem_low = Path(entry_data["main_tex"]).stem.lower()
            uv_regions_by_tex_stem[tex_stem_low] = region_spec
        for mat_name in entry_data["materials"]:
            uv_regions_by_mat[mat_name] = region_spec
            mat_rec = materials_map.get(mat_name) or {}
            rec_path = str(mat_rec.get("mat_path", "") or "").strip()
            if rec_path:
                uv_regions_by_mat_path[rec_path.replace("\\", "/").lower()] = region_spec
                try:
                    uv_regions_by_mat_path[str(Path(rec_path).resolve()).replace("\\", "/").lower()] = region_spec
                except OSError:
                    pass

    safe_prefix = re.sub(r"[^a-zA-Z0-9_]+", "_", ped_name.strip().lower()).strip("_") or "npc_avatar"
    # Texture (and so shader parameter) name; component peds need the vanilla variation name the game looks up.
    atlas_png_path = textures_dir / f"{texture_stem or safe_prefix + '_atlas_2k'}.png"
    normal_png_path = textures_dir / f"{safe_prefix}_flat_normal.png"
    spec_png_path = textures_dir / f"{safe_prefix}_black_spec.png"
    ytd_path = output_dir / f"{safe_prefix}_atlas.ytd"

    import vtoon_profile_helper
    import vtoon_slot_variants

    if vtoon_char_id >= 1:
        atlas_canvas = vtoon_profile_helper.stamp_vtoon_watermark_block(atlas_canvas, vtoon_char_id)
        # Generate VToon LUT, MatCap, and INI entry for universal avatars cleanly
        lut_regions = []
        slot_materials = {}
        matcap_candidates = []
        matcap2nd_textures = {}
        assets_anchor = project_dir / "Assets" if (project_dir / "Assets").is_dir() else project_dir
        metal_tokens = (
            "metal", "silver", "gold", "halo", "pin", "acc", "chain",
            "ring", "buckle", "zip", "button", "glass", "lens", "pearl",
            "jewel", "gem", "crystal",
        )
        face_materials = _face_mesh_materials(ma_plan)
        region_records = []
        matcap_main_textures = {}
        role_quadrant_slots = (
            vtoon_profile_helper.SLOT_HAIR, vtoon_profile_helper.SLOT_HAIR_ALPHA,
            vtoon_profile_helper.SLOT_SKIN, vtoon_profile_helper.SLOT_FACE,
        )
        for reg_name, reg_data in uv_regions_by_mat.items():
            low_mat = reg_name.lower()
            low_path = str(reg_data.get("mat_path", "") or "").replace("\\", "/").lower()
            reg_mat_path = reg_data.get("mat_path")
            parsed_mat = vtoon_profile_helper.parse_liltoon_mat_file(
                reg_mat_path,
                assets_root=assets_anchor,
            )
            parsed_mat_metallic = vtoon_profile_helper.effective_metallic(parsed_mat.get("floats", {}))
            metal_mask_guid = parsed_mat.get("tex_guids", {}).get("_MetallicGlossMap")
            resolved_metal_mask = None
            if metal_mask_guid and reg_mat_path:
                resolved_metal_mask = hair_bake_layer.resolve_unity_guid(
                    metal_mask_guid, Path(reg_mat_path), unity_assets_root=assets_anchor
                )
            eff_metallic = parsed_mat_metallic * _sample_mask_mean_red(resolved_metal_mask)
            blend_mask_guid = parsed_mat.get("tex_guids", {}).get("_MatCapBlendMask")
            resolved_blend_mask = None
            if blend_mask_guid and reg_mat_path:
                resolved_blend_mask = hair_bake_layer.resolve_unity_guid(
                    blend_mask_guid, Path(reg_mat_path), unity_assets_root=assets_anchor
                )
            second_mask_guid = parsed_mat.get("tex_guids", {}).get("_MatCap2ndBlendMask")
            resolved_second_mask = None
            if second_mask_guid and reg_mat_path:
                resolved_second_mask = hair_bake_layer.resolve_unity_guid(
                    second_mask_guid, Path(reg_mat_path), unity_assets_root=assets_anchor
                )
            rim_mask_second = 0.0
            active_second_mask = None
            is_hair_token = unity_hair_helper.is_hair_material(low_mat, low_path)
            if reg_name.startswith(outline_hull_layer.OUTLINE_HULL_PREFIX):
                slot_id = vtoon_profile_helper.SLOT_CLOTH
                rim_mask, preset_shadow_mask = 0.0, 0.95
            elif is_hair_token and str(reg_data.get("alpha_mode")) == "transparent":
                slot_id = vtoon_profile_helper.SLOT_HAIR_ALPHA
                rim_mask, preset_shadow_mask = 0.85, 0.90
            elif is_hair_token:
                slot_id = vtoon_profile_helper.SLOT_HAIR
                rim_mask, preset_shadow_mask = 0.85, 0.95
            elif "face" in low_mat or "head" in low_mat:
                slot_id = vtoon_profile_helper.SLOT_FACE
                is_glossy_skin = low_mat in gloss_stats["glossy_mats"] or re.sub(r"(?:\s*\(instance\)|\.\d{3})+$", "", low_mat) in gloss_stats["glossy_mats"]
                rim_mask, preset_shadow_mask = (0.85 if is_glossy_skin else 0.20), 0.88
            elif "body" in low_mat or "skin" in low_mat:
                slot_id = vtoon_profile_helper.SLOT_SKIN
                is_glossy_skin = low_mat in gloss_stats["glossy_mats"] or re.sub(r"(?:\s*\(instance\)|\.\d{3})+$", "", low_mat) in gloss_stats["glossy_mats"]
                rim_mask, preset_shadow_mask = (1.0 if is_glossy_skin else 0.25), 0.90
            elif "nail" in low_mat:
                slot_id = vtoon_profile_helper.SLOT_NAILS
                rim_mask, preset_shadow_mask = 0.85, 0.90
            elif _names_token(reg_name, metal_tokens) or eff_metallic >= 0.35:
                slot_id = vtoon_profile_helper.SLOT_METAL
                rim_mask, preset_shadow_mask = 0.85, 0.92
            elif low_mat in face_materials and not vtoon_profile_helper.material_has_own_matcap(parsed_mat):
                # (a shiny piece built into the face mesh keeps its own MatCap instead)
                slot_id = vtoon_profile_helper.SLOT_FACE
                rim_mask, preset_shadow_mask = 0.20, 0.88
            elif str(reg_data.get("alpha_mode")) == "transparent":
                glass_tokens = (
                    "glass", "lens", "crystal", "gem", "jewel", "water",
                    "ice", "window", "visor", "goggle", "monocle", "mirror",
                    "bubble", "clear",
                )
                has_diffuse_tex = bool(str(reg_data.get("diffuse_src", "") or "").strip())
                is_refract = parsed_mat.get("shader_guid", "") in hair_bake_layer.LILTOON_REFRACTION_SHADER_GUIDS
                if is_refract or (not has_diffuse_tex) or _names_token(reg_name, glass_tokens):
                    slot_id = vtoon_profile_helper.SLOT_TRANSPARENT
                    rim_mask, preset_shadow_mask = 0.65, 0.15
                else:
                    slot_id = vtoon_profile_helper.SLOT_CLOTH
                    rim_mask, rim_mask_second = compute_cloth_matcap_lut_weights(parsed_mat)
                    active_second_mask = resolved_second_mask
                    preset_shadow_mask = 0.95
            else:
                slot_id = vtoon_profile_helper.SLOT_CLOTH
                rim_mask, rim_mask_second = compute_cloth_matcap_lut_weights(parsed_mat)
                active_second_mask = resolved_second_mask
                preset_shadow_mask = 0.95
            if slot_id == vtoon_profile_helper.SLOT_METAL and vtoon_profile_helper.material_has_own_matcap(parsed_mat):
                # Metal with its own lilToon MatCap: its own weights instead of the preset metal shine
                rim_mask, rim_mask_second = compute_cloth_matcap_lut_weights(parsed_mat)
                active_second_mask = resolved_second_mask
            own_matcap_tex = None
            if reg_mat_path and slot_id not in role_quadrant_slots and (slot_id != vtoon_profile_helper.SLOT_METAL or vtoon_profile_helper.material_has_own_matcap(parsed_mat)):
                # Its own main MatCap in the texture grid instead of the shared role quadrant (vtoon_matcap2nd.py)
                own_matcap_tex = vtoon_profile_helper.vtoon_matcap2nd.matcap_main_texture_from_mat(
                    parsed_mat, lambda tex_guid: hair_bake_layer.resolve_unity_guid(tex_guid, Path(reg_mat_path), unity_assets_root=assets_anchor))
            if reg_mat_path:
                _drop_unfound_matcap2nd(reg_name, parsed_mat, lambda tex_guid: hair_bake_layer.resolve_unity_guid(
                    tex_guid, Path(reg_mat_path), unity_assets_root=assets_anchor))
            slot_fields = vtoon_profile_helper.build_vtoon_slot_from_mat(parsed_mat, slot_type=slot_id, albedo_color_already_baked=True)
            # lilToon Glitter cells are tiled over the material UV: rescale to this region of the atlas (vtoon_glitter.py)
            vtoon_profile_helper.vtoon_glitter.glitter_tiling_to_atlas(slot_fields, reg_data["u_scale"], reg_data["v_scale"])
            glitter_mask_info = (
                vtoon_profile_helper.vtoon_glitter.glitter_mask_fields_from_mat(
                    parsed_mat,
                    lambda tex_guid: hair_bake_layer.resolve_unity_guid(
                        tex_guid, Path(reg_mat_path), unity_assets_root=assets_anchor
                    ),
                )
                if reg_mat_path
                else {}
            )
            if reg_mat_path and not glitter_mask_info:
                vtoon_profile_helper.vtoon_glitter.glitter_color_tex_scale(slot_fields, parsed_mat, lambda tex_guid: hair_bake_layer.resolve_unity_guid(
                    tex_guid, Path(reg_mat_path), unity_assets_root=assets_anchor))
            region_records.append({
                "reg_name": reg_name, "reg_data": reg_data, "reg_mat_path": reg_mat_path, "parsed_mat": parsed_mat, "matcap_tex": own_matcap_tex,
                "slot_type": slot_id, "rim_mask": rim_mask, "rim_mask_second": rim_mask_second, "shadow_mask": preset_shadow_mask,
                "blend_mask": resolved_blend_mask, "second_mask": active_second_mask, "glitter_mask_info": glitter_mask_info,
                "area": float(reg_data["u_scale"]) * float(reg_data["v_scale"]),
                "fields": slot_fields,
            })
        # Materials of one surface type with different lilToon settings get their own LUT slot (vtoon_slot_variants.py)
        variant_slots = vtoon_slot_variants.assign_variant_slots(region_records)
        _report_material_roles(region_records)
        # Populate slot_materials largest-area-first (quantizing 1px grid rounding jitter) and break ties
        # in favor of shadowed materials so unshadowed charms cannot override primary garments.
        ordered_slot_pairs = sorted(
            zip(region_records, variant_slots),
            key=lambda pair: (
                -round(float(pair[0].get("area", 0.0)), 3),
                0 if float(pair[0]["fields"].get("shadow_strength", 0.0)) > 0.01 else 1,
                0 if float(pair[0]["fields"].get("glitter_color", (0, 0, 0, 0))[3]) <= 0.5 else 1,
                -float(pair[0].get("area", 0.0)),
            ),
        )
        for rec_item, slot_id in ordered_slot_pairs:
            reg_name, reg_mat_path, parsed_mat = rec_item["reg_name"], rec_item["reg_mat_path"], rec_item["parsed_mat"]
            if slot_id in slot_materials and slot_materials[slot_id].get("outline_width", 0.0) <= 0.0:
                # A slot draws the outline when any of its materials uses a lilToon outline shader
                slot_materials[slot_id].update(vtoon_profile_helper.outline_fields_from_mat(parsed_mat))
            if slot_id not in slot_materials:
                if reg_mat_path:
                    matcap_candidates.append(reg_mat_path)
                    matcap2nd_textures[slot_id] = vtoon_profile_helper.vtoon_matcap2nd.matcap2nd_texture_from_mat(
                        parsed_mat, lambda tex_guid: hair_bake_layer.resolve_unity_guid(tex_guid, Path(reg_mat_path), unity_assets_root=assets_anchor))
                    matcap_main_textures[slot_id] = rec_item["matcap_tex"]
                slot_materials[slot_id] = rec_item["fields"]

        for rec_item, slot_id in zip(region_records, variant_slots):
            reg_name, reg_data, reg_mat_path, parsed_mat = rec_item["reg_name"], rec_item["reg_data"], rec_item["reg_mat_path"], rec_item["parsed_mat"]
            rim_mask, rim_mask_second = rec_item["rim_mask"], rec_item["rim_mask_second"]
            lut_regions.append(
                vtoon_profile_helper.blender_uv_rect_to_lut_rect(
                    reg_data["u_offset"],
                    reg_data["v_offset"],
                    reg_data["u_scale"],
                    reg_data["v_scale"],
                    slot_id=slot_id,
                    shadow_mask=rec_item["shadow_mask"],
                    rim_mask=rim_mask,
                    rim_mask_tex=rec_item["blend_mask"],
                    rim_mask_second=rim_mask_second,
                    rim_mask_second_tex=rec_item["second_mask"],
                )
            )
            if reg_mat_path and not reg_name.startswith(outline_hull_layer.OUTLINE_HULL_PREFIX):
                # lilToon AO map + shadow strength mask of this material, painted into the atlas-space shadow map
                lut_regions[-1].update(vtoon_profile_helper.shadow_map_fields_from_mat(
                    parsed_mat,
                    lambda tex_guid: hair_bake_layer.resolve_unity_guid(tex_guid, Path(reg_mat_path), unity_assets_root=assets_anchor),
                ))
                # Per-pixel lilToon feature masks for the LUT mask half (vtoon_feature_mask_lut.py)
                resolve_mat_tex = lambda tex_guid: hair_bake_layer.resolve_unity_guid(tex_guid, Path(reg_mat_path), unity_assets_root=assets_anchor)
                lut_regions[-1].update(vtoon_profile_helper.vtoon_matcap2nd.matcap2nd_mask_fields_from_mat(parsed_mat, resolve_mat_tex))
                lut_regions[-1].update(vtoon_profile_helper.vtoon_reflection.reflection_mask_fields_from_mat(parsed_mat, resolve_mat_tex))
                if rec_item.get("glitter_mask_info"):
                    lut_regions[-1].update(rec_item["glitter_mask_info"])
                # Tiled lilToon Normal Map 2nd, sampled by the G-buffer shader (vtoon_bump2nd.py)
                lut_regions[-1].update(vtoon_profile_helper.vtoon_bump2nd.bump2nd_fields_from_mat(parsed_mat, resolve_mat_tex))
                # Blinking / scrolling emission, drawn by the VToon pass (vtoon_emission_anim.py)
                lut_regions[-1].update(vtoon_emission_anim.emission_fields_from_mat(parsed_mat, resolve_mat_tex))
                # lilToon Fur: fins grown by the G-buffer geometry shader (vtoon_fur.py)
                lut_regions[-1].update(vtoon_profile_helper.vtoon_fur.fur_fields_from_mat(parsed_mat, resolve_mat_tex, reg_mat_path))
        import u2r_parallel_build

        pkg_dir = output_dir.parent / "5_rpf_package" if (output_dir.parent / "5_rpf_package").is_dir() else output_dir
        gtav_dir = (
            project_paths.get_gtav_root_dir()
            if (sync_to_game and project_paths.has_project_config_file())
            else None
        )
        sync_targets = [gtav_dir] if (sync_to_game and gtav_dir is not None and gtav_dir.is_dir()) else []
        with u2r_parallel_build.shared_files_lock():
            vtoon_profile_helper.generate_character_vtoon_assets(
                char_id=vtoon_char_id,
                char_name=ped_name,
                slug=safe_prefix,
                package_dir=pkg_dir,
                lut_regions=lut_regions,
                slot_materials=slot_materials,
                mat_paths_for_matcap=matcap_candidates,
                assets_root=project_dir / "Assets" if (project_dir / "Assets").is_dir() else project_dir,
                sync_dirs=sync_targets,
                mat_paths_by_role=_collect_mat_paths_by_role(tile_entries),
                matcap2nd_textures=matcap2nd_textures,
                matcap_main_textures=matcap_main_textures,
            )

    _warn_unresolved_active_mesh_materials(ma_plan)

    resampling_enum = getattr(Image, "Resampling", Image)
    lanczos_filter = getattr(resampling_enum, "LANCZOS", Image.LANCZOS)
    flat_tex_size = max(256, min(512, atlas_size))
    use_flat_spec = not gloss_stats["has_spec_map"]
    if normal_size > 0:
        target_normal_size = min(atlas_size, normal_size)
        use_flat_normal = (not has_bump_map) or (target_normal_size <= 64)
        if target_normal_size <= 64:
            use_flat_spec = True
    else:
        use_flat_normal = not has_bump_map
        target_normal_size = min(atlas_size, 512) if (has_bump_map or gloss_stats["has_spec_map"]) else flat_tex_size
    if use_flat_normal:
        normal_canvas = Image.new("RGBA", (target_normal_size, target_normal_size), (128, 128, 255, 255))
    elif normal_canvas.width != target_normal_size:
        normal_canvas = normal_canvas.resize((target_normal_size, target_normal_size), lanczos_filter)
    if use_flat_spec:
        spec_img = Image.new("RGBA", (target_normal_size, target_normal_size), (0, 0, 0, 255))
    elif spec_canvas.width != target_normal_size:
        spec_img = spec_canvas.resize((target_normal_size, target_normal_size), lanczos_filter)
    else:
        spec_img = spec_canvas

    has_alpha_tile = any(
        str(entry_item.get("alpha_mode", "opaque")) != "opaque"
        for entry_item in tile_entries
    )
    atlas_alpha_min = int(numpy_lib.array(atlas_canvas)[:, :, 3].min())
    diffuse_to_save = (
        atlas_canvas.convert("RGB")
        if (not has_alpha_tile or atlas_alpha_min >= 254)
        else atlas_canvas
    )
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as save_pool:
        save_futures = [
            save_pool.submit(diffuse_to_save.save, atlas_png_path, format="PNG"),
            save_pool.submit(normal_canvas.save, normal_png_path, format="PNG"),
            save_pool.submit(spec_img.save, spec_png_path, format="PNG"),
        ]
        for save_fut in save_futures:
            save_fut.result()

    # Build single-texture external .ytd and auxiliary BC1 .dds maps concurrently (independent outputs).
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as encode_pool:
        bump_fut = encode_pool.submit(
            _encode_aux_dds,
            normal_png_path,
            normal_png_path.with_suffix(".dds"),
            use_flat_normal,
            (128, 128, 255, 255),
        )
        spec_fut = encode_pool.submit(
            _encode_aux_dds,
            spec_png_path,
            spec_png_path.with_suffix(".dds"),
            use_flat_spec,
            (0, 0, 0, 255),
        )
        ytd_fut = encode_pool.submit(build_atlas_ytd, ytd_path, atlas_png_path)
        bump_dds_path = bump_fut.result()
        spec_dds_path = spec_fut.result()
        ytd_fut.result()

    shader_bumpiness = 0.0 if use_flat_normal else 1.0
    shader_specular_intensity = 0.0 if use_flat_spec else round(max(0.15, min(0.85, gloss_stats["max_spec"])), 4)
    shader_specular_falloff = 1.0 if use_flat_spec else round(32.0 + 384.0 * max(0.0, min(1.0, gloss_stats["max_smooth"])), 1)

    manifest_data = {
        "ped_name": ped_name,
        "grid_dim": grid_dim,
        "atlas_size": atlas_size,
        "atlas_png": str(atlas_png_path),
        "normal_png": str(normal_png_path),
        "spec_png": str(spec_png_path),
        "bump_dds": str(bump_dds_path),
        "spec_dds": str(spec_dds_path),
        "shader_bumpiness": shader_bumpiness,
        "shader_specular_intensity": shader_specular_intensity,
        "shader_specular_falloff": shader_specular_falloff,
        "ytd_file": str(ytd_path),
        "materials": uv_regions_by_mat,
        "materials_by_path": uv_regions_by_mat_path,
        "textures_by_stem": uv_regions_by_tex_stem,
        "all_parsed_materials": materials_map,
        "outline_hull": outline_hull_specs,
    }
    manifest_path = output_dir / "atlas_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest_data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    manifest_data["manifest_path"] = str(manifest_path)
    return manifest_data


def build_atlas_ytd(ytd_path: Path, atlas_png_path: Path) -> None:
    """(Re)build the single-texture streamed .ytd of the diffuse atlas, inside the RPF7 size budget."""
    build_cmd = npc_registry_helper.build_safe_rage_cmd(
        "textures", "build", "--mips", "1", "-o", str(ytd_path), str(atlas_png_path),
    )
    terminal_progress.run_child(build_cmd, stdin=subprocess.DEVNULL, check=True)
    try:
        rage_cli_path = project_paths.get_rage_cli()
    except FileNotFoundError:
        rage_cli_path = ""
    if rage_cli_path:
        ped_damage_helper.enforce_ytd_rpf7_size_budget(
            rage_cli_path,
            ytd_path,
            [atlas_png_path],
        )
    ped_damage_helper.validate_rpf7_resource_file(ytd_path)


def _cli_main() -> int:
    """Delegate CLI atlas builds to universal_gtav_builder in --atlas-only mode."""
    import universal_gtav_builder

    argv_tokens = list(sys.argv[1:])
    if "--atlas-only" not in argv_tokens:
        argv_tokens.append("--atlas-only")
    saved_argv = list(sys.argv)
    try:
        sys.argv = [sys.argv[0], *argv_tokens]
        return int(universal_gtav_builder._cli_main())
    finally:
        sys.argv = saved_argv


if __name__ == "__main__":
    raise SystemExit(_cli_main())
