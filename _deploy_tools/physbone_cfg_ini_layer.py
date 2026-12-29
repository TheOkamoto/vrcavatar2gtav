"""
physbone_cfg_ini_layer.py
=========================
Layer 2 of 5 for VRChat VRCPhysBone support (`physbone_helper` architecture).

Handles `.cfg` preset I/O, piecewise-linear Unity curve parsing/evaluation,
scalar/quaternion/YAML vector parsing, multi-model scoped `GTAVPhysBones.ini`
merging & exporting, and the offline `PhysBoneChainSimulator`.
"""

import re
from configparser import ConfigParser
import collections as collections_module
import math
import os as operating_system
from pathlib import Path
import u2r_chain_variants
import re as regex_module
import struct
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple, Union
import zlib

try:
    from physbone_presets_layer import (
        SKEL_HEAD_TAG,
        PARENT_BONE_TAGS,
        _chain_parent_map,
        PLAYER_ZERO_MICHAEL_BONE_MAP,
        VANILLA_RESERVED_BONE_TAGS,
        VRCHAT_PHYSBONE_SCRIPT_GUID,
    )
except ImportError:
    from common_tools.physbone_presets_layer import (
        SKEL_HEAD_TAG,
        PARENT_BONE_TAGS,
        _chain_parent_map,
        PLAYER_ZERO_MICHAEL_BONE_MAP,
        VANILLA_RESERVED_BONE_TAGS,
        VRCHAT_PHYSBONE_SCRIPT_GUID,
    )

def _read_literal(path: Path, encoding: str = "utf-8", errors: str = "strict") -> ConfigParser:
    """Read a preset or runtime INI file, which carry Unity bone names verbatim.

    `=` splits key and value (Mixamo names are `mixamorig:Hips`) and `%` is an ordinary character. A hand-written
    `key: value` line (no `=` in it) keeps working.
    """
    with path.open("r", encoding=encoding, errors=errors) as handle:
        lines = handle.read().split("\n")
    for index, line in enumerate(lines):
        if line[:1] not in ("", " ", "\t", "[", "#", ";") and "=" not in line:
            lines[index] = line.replace(":", "=", 1)
    parser = ConfigParser(interpolation=None, delimiters=("=",))
    parser.optionxform = str
    parser.read_string("\n".join(lines), source=str(path))
    return parser


def join_bone_names(names: Sequence[str]) -> str:
    """Comma-separated list of bone names; a comma inside a name ("F,Twin.L") is written as \\,."""
    return ", ".join(str(name).replace(",", "\\,") for name in names)


def split_bone_names(raw_text: str) -> List[str]:
    parts = re.split(r"(?<!\\),", raw_text)
    return [item.replace("\\,", ",").strip() for item in parts if item.strip()]


def parse_vec3_string(raw_text: str, default_val: Tuple[float, float, float] = (0.0, 0.0, 0.0)) -> Tuple[float, float, float]:
    """Parse a comma-separated 3D vector string into a float tuple."""
    parts = [item.strip() for item in raw_text.split(",") if item.strip()]
    if len(parts) != 3:
        return default_val
    return (float(parts[0]), float(parts[1]), float(parts[2]))


def parse_curve_string(raw_text: str) -> List[Tuple[float, float]]:
    """Parse 't:v, t:v' curve points into sorted (time, value) tuples."""
    points: List[Tuple[float, float]] = []
    for token in raw_text.split(","):
        cleaned = token.strip()
        if ":" not in cleaned:
            continue
        left_part, right_part = cleaned.split(":", 1)
        points.append((float(left_part.strip()), float(right_part.strip())))
    points.sort(key=lambda pair_item: pair_item[0])
    return points


def format_curve_string(points: Sequence[Tuple[float, float]]) -> str:
    """Serialize curve points into 't:v, t:v' config notation."""
    return ", ".join(f"{point_time:.7g}:{point_val:.7g}" for point_time, point_val in points)


def evaluate_curve(points: Sequence[Tuple[float, float]], curve_param: float, default_val: float = 1.0) -> float:
    """Evaluate a piecewise-linear normalized Unity curve at param_t in [0, 1]."""
    if not points:
        return default_val
    clamped_time = max(0.0, min(1.0, float(curve_param)))
    if len(points) == 1 or clamped_time <= points[0][0]:
        return float(points[0][1])
    if clamped_time >= points[-1][0]:
        return float(points[-1][1])
    for idx in range(len(points) - 1):
        left_time, left_val = points[idx]
        right_time, right_val = points[idx + 1]
        if left_time <= clamped_time <= right_time:
            span = right_time - left_time
            if span <= 1e-8:
                return float(right_val)
            frac = (clamped_time - left_time) / span
            return float(left_val + (right_val - left_val) * frac)
    return float(points[-1][1])


def _normalize_gtav_chain_name(raw_name: str, fallback_prefix: str = "PB_Chain", index_num: int = 0) -> str:
    """Sanitize a chain section name into a valid GTA V PB_* identifier."""
    cleaned = regex_module.sub(r"[^A-Za-z0-9_]+", "_", str(raw_name).strip()).strip("_")
    if not cleaned:
        cleaned = f"{fallback_prefix}_{index_num}"
    if not cleaned.upper().startswith("PB_"):
        cleaned = f"PB_{cleaned}"
    return cleaned[:48]


def load_physbone_config(cfg_path: Union[str, Path]) -> Dict[str, Any]:
    """Load character PhysBone configuration from an INI-style .cfg file."""
    resolved_path = Path(cfg_path)
    if not resolved_path.is_file():
        raise FileNotFoundError(f"PhysBone config not found: {resolved_path}")

    parser = _read_literal(resolved_path, "utf-8-sig")

    metadata = dict(parser["metadata"]) if parser.has_section("metadata") else {}
    bone_mapping = dict(parser["bone_mapping"]) if parser.has_section("bone_mapping") else {}
    bone_mapping_lower = {
        str(src_name).strip().lower(): str(dst_name).strip()
        for src_name, dst_name in bone_mapping.items()
        if str(src_name).strip() and str(dst_name).strip()
    }

    chains: Dict[str, Dict[str, object]] = {}
    for section_name in parser.sections():
        if not section_name.startswith("chain."):
            continue
        chain_key = section_name[len("chain.") :]
        sec = parser[section_name]
        chain_bones = split_bone_names(sec.get("chain_bones", ""))
        source_bones = split_bone_names(sec.get("source_bones", ""))
        variants = u2r_chain_variants.read_cfg_value(sec.get("variants", ""))
        parent_bone_name = sec.get("parent_bone", "SKEL_Head").strip() or "SKEL_Head"
        default_parent_tag = PARENT_BONE_TAGS.get(parent_bone_name, SKEL_HEAD_TAG)
        gtav_chain_name = sec.get("gtav_chain_name", "").strip()
        if not gtav_chain_name and chain_bones:
            first_gtav = chain_bones[0]
            if first_gtav.endswith("_0"):
                gtav_chain_name = first_gtav[:-2]
            else:
                gtav_chain_name = _normalize_gtav_chain_name(chain_key)
        chains[chain_key] = {
            "source_key": chain_key,
            "gtav_chain_name": gtav_chain_name or _normalize_gtav_chain_name(chain_key),
            "root_bone": sec.get("root_bone", chain_bones[0] if chain_bones else ""),
            "chain_bones": chain_bones,
            "source_bones": source_bones,
            **({"variants": variants[0], "toggle_objects": variants[1]} if variants[0] else {}),
            "parent_bone": parent_bone_name,
            "parent_bone_tag": sec.getint("parent_bone_tag", default_parent_tag),
            "version": sec.getint("version", 1),
            "integration_type": sec.getint("integration_type", 0),
            "multi_child_type": sec.getint("multi_child_type", 0),
            "endpoint_position": parse_vec3_string(sec.get("endpoint_position", "0, 0, 0")),
            "pull": sec.getfloat("pull", 0.2),
            "spring": sec.getfloat("spring", 0.35),
            "stiffness": sec.getfloat("stiffness", 0.2),
            "gravity": sec.getfloat("gravity", 0.0),
            "gravity_falloff": sec.getfloat("gravity_falloff", 0.0),
            "immobile_type": sec.getint("immobile_type", 0),
            "immobile": sec.getfloat("immobile", 0.3),
            "allow_collision": sec.getint("allow_collision", 1),
            "radius": sec.getfloat("radius", 0.025),
            "radius_curve": parse_curve_string(sec.get("radius_curve", "")),
            "limit_type": sec.getint("limit_type", 1),
            "max_angle_x": sec.getfloat("max_angle_x", 50.0),
            "max_angle_x_curve": parse_curve_string(sec.get("max_angle_x_curve", "0.0:1.0, 1.0:0.6")),
            "max_angle_z": sec.getfloat("max_angle_z", 45.0),
            "limit_rotation": parse_vec3_string(sec.get("limit_rotation", "0.0, 0.0, 0.0")),
            "allow_grabbing": sec.getint("allow_grabbing", 1),
            "allow_posing": sec.getint("allow_posing", 1),
            "grab_movement": sec.getfloat("grab_movement", 0.5),
            "max_stretch": sec.getfloat("max_stretch", 0.0),
            "max_squish": sec.getfloat("max_squish", 0.0),
            "stretch_motion": sec.getfloat("stretch_motion", 0.0),
            "is_animated": sec.getint("is_animated", 1),
        }

    return {
        "metadata": metadata,
        "bone_mapping": bone_mapping,
        "bone_mapping_ci": bone_mapping_lower,
        # the writer doubles `%` in these values (presets older than the literal parser needed it)
        "riders": {name: value.replace("%%", "%") for name, value in parser["riders"].items()} if parser.has_section("riders") else {},
        "hanging": dict(parser["hanging"]) if parser.has_section("hanging") else {},
        "chains": chains,
    }


def build_chain_specs_from_config(
    loaded_cfg: Dict[str, Any],
) -> Tuple[
    Tuple[Tuple[str, str, Tuple[str, ...], Tuple[str, ...]], ...],
    Dict[str, str],
    Tuple[str, ...],
    Dict[str, str],
]:
    """Derive chain_specs, parent_map, custom_bones, and bone_mapping_ci dynamically from loaded .cfg."""
    chains = loaded_cfg.get("chains") or {}
    specs_list: List[Tuple[str, str, Tuple[str, ...], Tuple[str, ...]]] = []
    root_parents: Dict[str, str] = {}
    for chain_idx, (chain_key, chain_data) in enumerate(chains.items()):
        gtav_bones = tuple(
            str(bone_item).strip()
            for bone_item in (chain_data.get("chain_bones") or [])
            if str(bone_item).strip()
        )
        src_bones = tuple(
            str(bone_item).strip()
            for bone_item in (chain_data.get("source_bones") or [])
            if str(bone_item).strip()
        )
        if len(gtav_bones) < 2 or not src_bones:
            continue
        gtav_chain_name = str(chain_data.get("gtav_chain_name") or "").strip()
        if not gtav_chain_name:
            first_name = gtav_bones[0]
            gtav_chain_name = (
                first_name[:-2]
                if first_name.endswith("_0")
                else _normalize_gtav_chain_name(chain_key, index_num=chain_idx)
            )
        parent_name = str(chain_data.get("parent_bone") or "SKEL_Pelvis").strip() or "SKEL_Pelvis"
        specs_list.append((chain_key, gtav_chain_name, src_bones, gtav_bones))
        root_parents[chain_key] = parent_name

    chain_specs = tuple(specs_list)
    parent_map = _chain_parent_map(chain_specs, root_parents)
    custom_bones = tuple(bone_name for _ck, _gn, _sb, gbs in chain_specs for bone_name in gbs)
    bone_mapping_lower = dict(loaded_cfg.get("bone_mapping_ci") or {})
    if not bone_mapping_lower:
        bone_mapping_lower = {
            str(src_name).strip().lower(): str(dst_name).strip()
            for src_name, dst_name in (loaded_cfg.get("bone_mapping") or {}).items()
            if str(src_name).strip() and str(dst_name).strip()
        }
    return chain_specs, parent_map, custom_bones, bone_mapping_lower


def save_physbone_config(
    cfg_path: Union[str, Path],
    chain_configs: Dict[str, Dict[str, object]],
    metadata: Optional[Dict[str, object]] = None,
    bone_mapping: Optional[Dict[str, str]] = None,
    header_comments: Optional[Sequence[str]] = None,
    riders: Optional[Dict[str, str]] = None,
    hanging: Optional[Dict[str, str]] = None,
) -> Path:
    """Write PhysBone parameters and bone mappings to an INI-style .cfg file."""
    resolved_path = Path(cfg_path)
    resolved_path.parent.mkdir(parents=True, exist_ok=True)
    lines: List[str] = list(
        header_comments
        if header_comments
        else ("# VRC2GTAV PhysBone Preset - Auto-generated/verified character PhysBones",)
    )
    lines.extend(["", "[metadata]"])
    meta_dict = dict(metadata or {})  # no stand-in: another avatar's name and slot must never be written
    for meta_key, meta_val in meta_dict.items():
        lines.append(f"{meta_key} = {meta_val}")

    lines.extend(["", "[bone_mapping]"])
    map_dict = dict(bone_mapping or {})
    for src_name, dst_name in map_dict.items():
        lines.append(f"{src_name} = {dst_name}")
    if riders:
        lines.extend(["", "[riders]"] + [f"{src_name} = {value.replace('%', '%%')}" for src_name, value in riders.items()])
    if hanging:
        lines.extend(["", "[hanging]"] + [f"{src_name} = {value}" for src_name, value in hanging.items()])

    for chain_key, cfg_data in chain_configs.items():
        lines.extend(["", f"[chain.{chain_key}]"])
        if cfg_data.get("gtav_chain_name"):
            lines.append(f"gtav_chain_name = {cfg_data['gtav_chain_name']}")
        lines.append(f"root_bone = {cfg_data.get('root_bone', '')}")
        lines.append(f"chain_bones = {join_bone_names(cfg_data.get('chain_bones', []))}")
        lines.append(f"source_bones = {join_bone_names(cfg_data.get('source_bones', []))}")
        if cfg_data.get("variants"):
            lines.append(f"variants = {u2r_chain_variants.cfg_value(cfg_data)}")
        parent_bone = str(cfg_data.get("parent_bone", "SKEL_Head"))
        parent_tag = int(cfg_data.get("parent_bone_tag", PARENT_BONE_TAGS.get(parent_bone, SKEL_HEAD_TAG)))
        lines.append(f"parent_bone = {parent_bone}")
        lines.append(f"parent_bone_tag = {parent_tag}")
        lines.append(f"component_guid = {VRCHAT_PHYSBONE_SCRIPT_GUID}")
        lines.append(f"version = {int(cfg_data.get('version', 1))}")
        lines.append(f"integration_type = {int(cfg_data.get('integration_type', 0))}")
        lines.append(f"multi_child_type = {int(cfg_data.get('multi_child_type', 0))}")
        end_point = cfg_data.get("endpoint_position", (0.0, 0.0, 0.0))
        lines.append(f"endpoint_position = {end_point[0]}, {end_point[1]}, {end_point[2]}")
        for scalar_key in ("pull", "spring", "stiffness", "gravity", "gravity_falloff"):
            lines.append(f"{scalar_key} = {float(cfg_data.get(scalar_key, 0.0))}")
        lines.append(f"immobile_type = {int(cfg_data.get('immobile_type', 0))}")
        lines.append(f"immobile = {float(cfg_data.get('immobile', 0.0))}")
        lines.append(f"allow_collision = {int(cfg_data.get('allow_collision', 1))}")
        lines.append(f"radius = {float(cfg_data.get('radius', 0.025))}")
        lines.append(f"radius_curve = {format_curve_string(cfg_data.get('radius_curve', []))}")
        lines.append(f"limit_type = {int(cfg_data.get('limit_type', 1))}")
        lines.append(f"max_angle_x = {float(cfg_data.get('max_angle_x', 50.0))}")
        lines.append(f"max_angle_x_curve = {format_curve_string(cfg_data.get('max_angle_x_curve', []))}")
        lines.append(f"max_angle_z = {float(cfg_data.get('max_angle_z', 45.0))}")
        lim_rot = cfg_data.get("limit_rotation", (0.0, 0.0, 0.0))
        lines.append(f"limit_rotation = {lim_rot[0]}, {lim_rot[1]}, {lim_rot[2]}")
        lines.append(f"allow_grabbing = {int(cfg_data.get('allow_grabbing', 1))}")
        lines.append(f"allow_posing = {int(cfg_data.get('allow_posing', 1))}")
        lines.append(f"grab_movement = {float(cfg_data.get('grab_movement', 0.5))}")
        lines.append(f"max_stretch = {float(cfg_data.get('max_stretch', 0.0))}")
        lines.append(f"max_squish = {float(cfg_data.get('max_squish', 0.0))}")
        lines.append(f"stretch_motion = {float(cfg_data.get('stretch_motion', 0.0))}")
        lines.append(f"is_animated = {int(cfg_data.get('is_animated', 1))}")

    resolved_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return resolved_path


def _parse_yaml_scalar_vec3(block_text: str, field_name: str, default_val: Tuple[float, float, float]) -> Tuple[float, float, float]:
    """Extract `{x: ..., y: ..., z: ...}` from a Unity YAML MonoBehaviour block."""
    match = regex_module.search(
        rf"^\s*{regex_module.escape(field_name)}:\s*\{{x:\s*([^,]+),\s*y:\s*([^,]+),\s*z:\s*([^}}]+)\}}",
        block_text,
        regex_module.MULTILINE,
    )
    if not match:
        return default_val
    return (float(match.group(1)), float(match.group(2)), float(match.group(3)))


def _parse_yaml_curve(block_text: str, curve_field: str) -> List[Tuple[float, float]]:
    """Extract keyframe (time, value) pairs from a Unity AnimationCurve YAML block."""
    lines = block_text.splitlines()
    field_prefix = f"{curve_field}:"
    in_field = False
    in_curve = False
    field_indent = -1
    curve_indent = -1
    pairs: List[Tuple[float, float]] = []
    cur_time: Optional[float] = None

    for raw_line in lines:
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent_len = len(raw_line) - len(raw_line.lstrip(" "))
        if not in_field:
            if stripped == field_prefix or stripped.startswith(field_prefix + " "):
                in_field = True
                field_indent = indent_len
            continue
        if indent_len <= field_indent and not stripped.startswith("-"):
            break
        if not in_curve:
            if stripped.startswith("m_Curve:"):
                if stripped.endswith("[]"):
                    return []
                in_curve = True
                curve_indent = indent_len
            continue
        if indent_len <= curve_indent and not stripped.startswith("-"):
            break
        if stripped.startswith("time:"):
            try:
                cur_time = float(stripped.split(":", 1)[1].strip())
            except ValueError:
                cur_time = None
        elif stripped.startswith("value:") and cur_time is not None:
            try:
                pairs.append((cur_time, float(stripped.split(":", 1)[1].strip())))
            except ValueError:
                pass
            cur_time = None

    return pairs


def _parse_quat_string(raw_val: str) -> Tuple[float, float, float, float]:
    """Parse a comma-separated quaternion string (X, Y, Z, W)."""
    rot_parts = [
        float(val_str.strip())
        for val_str in str(raw_val).split(",")
        if val_str.strip()
    ]
    if len(rot_parts) >= 4:
        return (rot_parts[0], rot_parts[1], rot_parts[2], rot_parts[3])
    return (0.0, 0.0, 0.0, 1.0)


# Enhanced only (VRC2GTAV_BUILD_GEN9 == "1"; the Legacy writes the value it was given). The solver of the PhysBones ASI turns `gravity` into the rest pose a chain is pulled
# to (BendPoseTowardGravity) and `pull` is the force that takes it there. A chain with almost no pull and no spring (the shawl of the Airi: pull 0.061, spring 0, gravity 1,
# immobile 0) has nothing that brings it back to that pose, so the swing of the arm and the run left its last bone thrown to the side, a thin cord stretched to the tassel
# (29/12/2026, `PB_Auto_shawl_L/R` of player_zero). With pull 0.35 the tassels hang as in Unity. Narrow on purpose: only the free chains (immobile < 0.5) with pull < 0.1,
# spring < 0.1 and a strong gravity (>= 0.5 after the falloff); of the 1353 chains of the game today that is these two.
GRAVITY_PULL_FLOOR = 0.35
GRAVITY_PULL_BELOW = 0.1
GRAVITY_SPRING_BELOW = 0.1
GRAVITY_PULL_MIN_AMOUNT = 0.5
GRAVITY_PULL_MAX_IMMOBILE = 0.5


def enhanced_pull_for_gravity(pull: float, spring: float, gravity: float, gravity_falloff: float, immobile: float, version: int = 1) -> float:
    """The `pull` to write for a chain on the Enhanced: raised to GRAVITY_PULL_FLOOR x the strength of its gravity when nothing else takes the chain to its gravity pose.

    `immobile_type` is not an argument on purpose: a chain held by immobile >= 0.5, in the world sense too (the belts of ig_davenorton: immobile 0.94, type 1), does not trail
    behind the avatar as it runs, so it is left as it is. The inputs are taken at the precision the ini keeps (6 decimals) so that writing the ini again and reading it back
    gives the same answer, and a value that is not a finite number leaves the pull alone."""
    values = (pull, spring, gravity, gravity_falloff, immobile)
    if not all(math.isfinite(value) for value in values):
        return pull
    pull, spring, gravity, gravity_falloff, immobile = (round(float(value), 6) for value in values)
    amount = min(1.0, abs(gravity) * (1.0 - min(1.0, max(0.0, gravity_falloff))))
    if version < 1 or immobile >= GRAVITY_PULL_MAX_IMMOBILE or amount < GRAVITY_PULL_MIN_AMOUNT:
        return pull
    if pull >= GRAVITY_PULL_BELOW or spring >= GRAVITY_SPRING_BELOW:
        return pull
    return max(pull, GRAVITY_PULL_FLOOR * amount)


def _load_ini_collision(sec: Any) -> Dict[str, object]:
    """`collision_*` / `collider_*` keys of a [Chain_*] section (empty dict: the chain collides with nothing)."""
    count = sec.getint("collider_count", 0)
    if count <= 0:
        return {}
    colliders: List[Dict[str, object]] = []
    for idx in range(count):
        prefix = f"collider_{idx}_"
        colliders.append(
            {
                "name": sec.get(prefix + "name", ""),
                "bone_tag": sec.getint(prefix + "bone_tag", 0),
                "shape": sec.getint(prefix + "shape", 0),
                "radius": sec.getfloat(prefix + "radius", 0.0),
                "height": sec.getfloat(prefix + "height", 0.0),
                "position": parse_vec3_string(sec.get(prefix + "pos", "0, 0, 0")),
                "axis": parse_vec3_string(sec.get(prefix + "axis", "0, 0, 1"), (0.0, 0.0, 1.0)),
                "inside": bool(sec.getint(prefix + "inside", 0)),
                "bones_as_spheres": bool(sec.getint(prefix + "bones_as_spheres", 0)),
            }
        )
    curve_text = sec.get("collision_radius_curve", "").strip()
    curve = [float(token) for token in curve_text.split(",") if token.strip()] if curve_text else []
    return {"radius": sec.getfloat("collision_radius", 0.0), "radius_curve": curve, "colliders": colliders}


def _write_ini_collision(lines: List[str], collision: Dict[str, object]) -> None:
    """Append the `collision_*` / `collider_*` keys of one chain."""
    colliders = list(collision.get("colliders") or ())
    if not colliders:
        return
    lines.append(f"collision_radius = {float(collision.get('radius', 0.0)):.6f}")
    curve = [float(value) for value in collision.get("radius_curve") or ()]
    if curve:
        lines.append("collision_radius_curve = " + ", ".join(f"{value:.5f}" for value in curve))
    lines.append(f"collider_count = {len(colliders)}")
    for idx, shape in enumerate(colliders):
        pos = shape.get("position", (0.0, 0.0, 0.0))
        axis = shape.get("axis", (0.0, 0.0, 1.0))
        lines.append(f"collider_{idx}_name = {str(shape.get('name', '')).replace(chr(10), ' ').strip()}")
        lines.append(f"collider_{idx}_bone_tag = {int(shape.get('bone_tag', 0))}")
        lines.append(f"collider_{idx}_shape = {int(shape.get('shape', 0))}")
        lines.append(f"collider_{idx}_radius = {float(shape.get('radius', 0.0)):.6f}")
        lines.append(f"collider_{idx}_height = {float(shape.get('height', 0.0)):.6f}")
        lines.append(f"collider_{idx}_pos = {pos[0]:.6f}, {pos[1]:.6f}, {pos[2]:.6f}")
        lines.append(f"collider_{idx}_axis = {axis[0]:.6f}, {axis[1]:.6f}, {axis[2]:.6f}")
        lines.append(f"collider_{idx}_inside = {int(bool(shape.get('inside', False)))}")
        lines.append(f"collider_{idx}_bones_as_spheres = {int(bool(shape.get('bones_as_spheres', False)))}")


def _load_ini_chain_records(ini_path: Path) -> List[Dict[str, object]]:
    """Parse existing [Chain_*] sections from GTAVPhysBones.ini into record dicts."""
    if not ini_path.is_file():
        return []
    parser = _read_literal(ini_path, errors="replace")

    records: List[Dict[str, object]] = []
    chain_secs = [sec_item for sec_item in parser.sections() if sec_item.startswith("Chain_")]
    chain_secs.sort(key=lambda sec_item: int(sec_item.split("_", 1)[1]) if sec_item.split("_", 1)[1].isdigit() else 0)
    for sec_name in chain_secs:
        sec = parser[sec_name]
        bone_count = sec.getint("bone_count", 0)
        bones: List[Dict[str, object]] = []
        for idx in range(bone_count):
            prefix = f"bone_{idx}_"
            loc_pos = parse_vec3_string(sec.get(prefix + "local_pos", "0, 0, 0"))
            loc_rot = _parse_quat_string(sec.get(prefix + "local_rot", "0, 0, 0, 1"))
            lim_axis = parse_vec3_string(sec.get(prefix + "limit_axis", "0, 1, 0"), (0.0, 1.0, 0.0))
            bones.append(
                {
                    "name": sec.get(prefix + "name", ""),
                    "tag": sec.getint(prefix + "tag", 0),
                    "max_angle": sec.getfloat(prefix + "max_angle", 50.0),
                    "joints": sec.getint(prefix + "joints", 1),
                    "local_pos": loc_pos,
                    "local_rot": loc_rot,
                    "limit_axis_local": lim_axis,
                }
            )
        collision = _load_ini_collision(sec)
        records.append(
            {
                "name": sec.get("name", sec_name),
                "model": sec.get("model", "").strip(),
                "parent_bone_tag": sec.getint("parent_bone_tag", SKEL_HEAD_TAG),
                "config": {
                    "version": sec.getint("version", 1),
                    "integration_type": sec.getint("integration_type", 0),
                    "pull": sec.getfloat("pull", 0.2),
                    "spring": sec.getfloat("spring", 0.35),
                    "stiffness": sec.getfloat("stiffness", 0.2),
                    "gravity": sec.getfloat("gravity", 0.0),
                    "gravity_falloff": sec.getfloat("gravity_falloff", 0.0),
                    "immobile": sec.getfloat("immobile", 0.3),
                    "immobile_type": sec.getint("immobile_type", 0),
                    "limit_type": sec.getint("limit_type", 1),
                    "max_angle_x": sec.getfloat("max_angle_x", 50.0),
                    "max_angle_z": sec.getfloat("max_angle_z", 45.0),
                    "is_animated": sec.getint("is_animated", 1),
                },
                "bones": bones,
                **({"collision": collision} if collision else {}),
                # the other hairstyles of these bones: kept as written when another ped's build rewrites the file
                "variant_lines": [f"{key} = {value}" for key, value in sec.items() if key.startswith(("variant_", "toggle_objects"))],
            }
        )
    return records


def _load_ini_blink_profiles(ini_path: Path) -> List[Dict[str, object]]:
    """Parse existing [Blink_*] sections from GTAVPhysBones.ini into profile dicts."""
    if not ini_path.is_file():
        return []
    parser = _read_literal(ini_path, errors="replace")

    profiles: List[Dict[str, object]] = []
    blink_secs = [sec_item for sec_item in parser.sections() if sec_item.startswith("Blink_")]
    blink_secs.sort(
        key=lambda sec_item: int(sec_item.split("_", 1)[1])
        if sec_item.split("_", 1)[1].isdigit()
        else 0
    )
    for sec_name in blink_secs:
        sec = parser[sec_name]
        bone_count = sec.getint("bone_count", 0)
        bones: List[Dict[str, object]] = []
        for idx in range(bone_count):
            prefix = f"bone_{idx}_"
            loc_pos = parse_vec3_string(sec.get(prefix + "local_pos", "0, 0, 0"))
            loc_rot = _parse_quat_string(sec.get(prefix + "local_rot", "0, 0, 0, 1"))
            delta_pos = parse_vec3_string(sec.get(prefix + "delta_pos", "0, 0, 0"))
            delta_rot = _parse_quat_string(sec.get(prefix + "delta_rot", "0, 0, 0, 1"))
            bones.append(
                {
                    "name": sec.get(prefix + "name", ""),
                    "tag": sec.getint(prefix + "tag", 0),
                    "parent_tag": sec.getint(prefix + "parent_tag", 0),
                    "local_pos": loc_pos,
                    "local_rot": loc_rot,
                    "delta_pos": delta_pos,
                    "delta_rot": delta_rot,
                }
            )
        profiles.append(
            {
                "model": sec.get("model", "all").strip().lower(),
                "enabled": sec.getint("enabled", 1),
                "min_interval": sec.getfloat("min_interval", 2.6),
                "max_interval": sec.getfloat("max_interval", 6.0),
                "blink_duration": sec.getfloat("blink_duration", 0.25),
                "double_blink_chance": sec.getfloat("double_blink_chance", 0.18),
                "max_blink": sec.getfloat("max_blink", 1.0),
                "bones": bones,
            }
        )
    return profiles


def _load_ini_mouth_profiles(ini_path: Path) -> List[Dict[str, object]]:
    """Parse existing `[Mouth_*]` sections from GTAVPhysBones.ini into profile dicts."""
    if not ini_path.is_file():
        return []
    parser = _read_literal(ini_path, errors="replace")

    mouth_profiles: List[Dict[str, object]] = []
    mouth_secs = [sec_item for sec_item in parser.sections() if sec_item.startswith("Mouth_")]
    mouth_secs.sort(
        key=lambda sec_item: int(sec_item.split("_", 1)[1])
        if sec_item.split("_", 1)[1].isdigit()
        else 0
    )
    for sec_name in mouth_secs:
        sec = parser[sec_name]
        mouth_profiles.append(
            {
                "model": sec.get("model", "all").strip().lower() or "all",
                "disable_idle_open": sec.getint("disable_idle_open", 0),
            }
        )
    return mouth_profiles


def _parse_vec3_string(raw_val: str) -> Tuple[float, float, float]:
    parts = [float(item.strip()) for item in str(raw_val).split(",") if item.strip()]
    if len(parts) == 3:
        return (parts[0], parts[1], parts[2])
    return (0.0, 0.0, 0.0)


def _load_ini_constraint_records(ini_path: Path) -> List[Dict[str, object]]:
    """Parse existing `[Constraint_*]` sections from GTAVPhysBones.ini into constraint dicts."""
    if not ini_path.is_file():
        return []
    parser = _read_literal(ini_path, errors="replace")

    constraints: List[Dict[str, object]] = []
    con_secs = [sec_item for sec_item in parser.sections() if sec_item.startswith("Constraint_")]
    con_secs.sort(
        key=lambda sec_item: int(sec_item.split("_", 1)[1])
        if sec_item.split("_", 1)[1].isdigit()
        else 0
    )
    for sec_name in con_secs:
        sec = parser[sec_name]
        src_count = sec.getint("source_count", 0)
        sources: List[Dict[str, object]] = []
        for src_idx in range(max(0, src_count)):
            if f"src_{src_idx}_tag" not in sec:
                continue
            sources.append(
                {
                    "name": sec.get(f"src_{src_idx}_name", ""),
                    "tag": sec.getint(f"src_{src_idx}_tag", 0),
                    "parent_tag": sec.getint(f"src_{src_idx}_parent_tag", 0),
                    "weight": sec.getfloat(f"src_{src_idx}_weight", 0.0),
                    "rest_obj_pos": _parse_vec3_string(sec.get(f"src_{src_idx}_rest_pos", "0,0,0")),
                    "rest_obj_rot": _parse_quat_string(sec.get(f"src_{src_idx}_rest_rot", "0,0,0,1")),
                    "rest_local_rot": _parse_quat_string(sec.get(f"src_{src_idx}_rest_local_rot", "0,0,0,1")),
                }
            )
        constraints.append(
            {
                "model": sec.get("model", "all").strip().lower() or "all",
                "name": sec.get("name", ""),
                "tag": sec.getint("tag", 0),
                "parent_name": sec.get("parent_name", ""),
                "parent_tag": sec.getint("parent_tag", 0),
                "kind": sec.getint("kind", 0),
                "global_weight": sec.getfloat("global_weight", 1.0),
                "axes_mask": sec.getint("axes_mask", 63),
                "solve_local": sec.getint("solve_local", 0) != 0,
                "rest_local_pos": _parse_vec3_string(sec.get("rest_local_pos", "0,0,0")),
                "rest_local_rot": _parse_quat_string(sec.get("rest_local_rot", "0,0,0,1")),
                "rest_obj_pos": _parse_vec3_string(sec.get("rest_obj_pos", "0,0,0")),
                "rest_obj_rot": _parse_quat_string(sec.get("rest_obj_rot", "0,0,0,1")),
                "aim_dir_obj": _parse_vec3_string(sec.get("aim_dir_obj", "0,0,1")),
                "sources": sources,
            }
        )
    return constraints


def merge_physbone_asi_ini(
    ini_path: str | Path,
    chain_records: Sequence[Dict[str, object]],
    own_prefixes: Sequence[str] = (),
    target_ped_model: str = "all",
    extra_sync_paths: Sequence[str | Path] = (),
    blink_profiles: Optional[Sequence[Dict[str, object]]] = None,
    own_blink_models: Sequence[str] = (),
    own_chain_models: Sequence[str] = (),
    mouth_profiles: Optional[Sequence[Dict[str, object]]] = None,
    own_mouth_models: Sequence[str] = (),
    constraint_records: Optional[Sequence[Dict[str, object]]] = None,
    own_constraint_models: Sequence[str] = (),
) -> Path:
    """
    Merge new chain_records (and optional blink_profiles) into ini_path, replacing
    chains/blink profiles belonging to the current ped while preserving other
    protagonists' entries, then sync copies across all target paths.
    """
    resolved_ini = Path(ini_path)
    existing = _load_ini_chain_records(resolved_ini)
    if not existing:
        for alt_path in extra_sync_paths:
            alt_records = _load_ini_chain_records(Path(alt_path))
            if alt_records:
                existing = alt_records
                break

    new_names = {str(rec["name"]) for rec in chain_records}
    replaced_chain_models = {
        str(model_tok).strip().lower()
        for model_tok in own_chain_models
        if str(model_tok).strip()
    }
    if replaced_chain_models:
        existing_pairs = {
            (str(rec.get("name", "")), str(rec.get("model", "")).strip().lower())
            for rec in chain_records
        }
    else:
        existing_pairs = set()
    merged: List[Dict[str, object]] = []
    for rec in existing:
        rec_name = str(rec.get("name", ""))
        rec_model = str(rec.get("model", "")).strip().lower()
        # Drop any legacy wildcard chain whose root tag collides with a vanilla GTA V skeleton tag
        rec_bones = rec.get("bones") or ()
        if not rec_model and rec_bones and int(rec_bones[0].get("tag", -1)) in VANILLA_RESERVED_BONE_TAGS:
            continue
        if replaced_chain_models:
            if rec_model in replaced_chain_models or (rec_name, rec_model) in existing_pairs:
                continue
            if (not rec_model) and any(rec_name.startswith(pref) for pref in own_prefixes):
                continue
        else:
            if rec_name in new_names:
                continue
            if any(rec_name.startswith(pref) for pref in own_prefixes):
                continue
        merged.append(rec)
    merged.extend(chain_records)

    existing_blinks = _load_ini_blink_profiles(resolved_ini)
    if not existing_blinks:
        for alt_path in extra_sync_paths:
            alt_blinks = _load_ini_blink_profiles(Path(alt_path))
            if alt_blinks:
                existing_blinks = alt_blinks
                break

    merged_blinks: List[Dict[str, object]] = []
    if blink_profiles is None and not own_blink_models:
        merged_blinks = list(existing_blinks)
    else:
        replaced_models = {str(model_name).strip().lower() for model_name in own_blink_models if str(model_name).strip()}
        if blink_profiles:
            for prof_item in blink_profiles:
                model_key = str(prof_item.get("model", "")).strip().lower()
                if model_key:
                    replaced_models.add(model_key)
        for prof_item in existing_blinks:
            model_key = str(prof_item.get("model", "")).strip().lower()
            if model_key in replaced_models:
                continue
            merged_blinks.append(prof_item)
        if blink_profiles:
            merged_blinks.extend(blink_profiles)

    existing_mouths = _load_ini_mouth_profiles(resolved_ini)
    if not existing_mouths:
        for alt_path in extra_sync_paths:
            alt_mouths = _load_ini_mouth_profiles(Path(alt_path))
            if alt_mouths:
                existing_mouths = alt_mouths
                break

    merged_mouths: List[Dict[str, object]] = []
    if mouth_profiles is None and not own_mouth_models:
        merged_mouths = list(existing_mouths)
    else:
        replaced_mouths = {str(model_name).strip().lower() for model_name in own_mouth_models if str(model_name).strip()}
        if mouth_profiles:
            for prof_item in mouth_profiles:
                model_key = str(prof_item.get("model", "")).strip().lower()
                if model_key:
                    replaced_mouths.add(model_key)
        for prof_item in existing_mouths:
            model_key = str(prof_item.get("model", "")).strip().lower()
            if model_key in replaced_mouths:
                continue
            merged_mouths.append(prof_item)
        if mouth_profiles:
            merged_mouths.extend(mouth_profiles)

    existing_constraints = _load_ini_constraint_records(resolved_ini)
    if not existing_constraints:
        for alt_path in extra_sync_paths:
            alt_constraints = _load_ini_constraint_records(Path(alt_path))
            if alt_constraints:
                existing_constraints = alt_constraints
                break

    merged_constraints: List[Dict[str, object]] = []
    if constraint_records is None and not own_constraint_models:
        merged_constraints = list(existing_constraints)
    else:
        replaced_con_models = {str(mod_tok).strip().lower() for mod_tok in own_constraint_models if str(mod_tok).strip()}
        if constraint_records:
            for con_item in constraint_records:
                model_key = str(con_item.get("model", "")).strip().lower()
                if model_key:
                    replaced_con_models.add(model_key)
        for con_item in existing_constraints:
            model_key = str(con_item.get("model", "")).strip().lower()
            if model_key in replaced_con_models:
                continue
            merged_constraints.append(con_item)
        if constraint_records:
            merged_constraints.extend(constraint_records)

    export_physbone_asi_ini(
        resolved_ini,
        merged,
        target_ped_model=target_ped_model,
        blink_profiles=merged_blinks,
        mouth_profiles=merged_mouths,
        constraint_records=merged_constraints,
    )
    for sync_target in extra_sync_paths:
        sync_path = Path(sync_target)
        if sync_path.resolve() == resolved_ini.resolve():
            continue
        if sync_path.parent.is_dir():
            export_physbone_asi_ini(
                sync_path,
                merged,
                target_ped_model=target_ped_model,
                blink_profiles=merged_blinks,
                mouth_profiles=merged_mouths,
                constraint_records=merged_constraints,
            )
    return resolved_ini


def remove_ped_from_physbone_ini(
    ini_path: str | Path,
    ped_model: str,
    *,
    extra_sync_paths: Sequence[str | Path] = (),
) -> Optional[Path]:
    """Remove all PhysBone chains and Blink profiles scoped to `ped_model` from `GTAVPhysBones.ini`."""
    resolved_ini = Path(ini_path)
    if not resolved_ini.is_file():
        return None
    norm_model = str(ped_model or "").strip().lower()
    if not norm_model:
        return None
    prefix_hints = {
        "player_zero": ("PB_ER_",),
        "player_one": ("PB_SC_",),
        "player_two": ("PB_MT_",),
    }.get(norm_model, ())
    existing = _load_ini_chain_records(resolved_ini)
    kept_chains: List[Dict[str, object]] = []
    for rec in existing:
        rec_model = str(rec.get("model", "")).strip().lower()
        rec_name = str(rec.get("name", ""))
        if rec_model == norm_model:
            continue
        if not rec_model and any(rec_name.startswith(pref) for pref in prefix_hints):
            continue
        kept_chains.append(rec)

    existing_blinks = _load_ini_blink_profiles(resolved_ini)
    kept_blinks = [
        prof
        for prof in existing_blinks
        if str(prof.get("model", "")).strip().lower() != norm_model
    ]
    existing_mouths = _load_ini_mouth_profiles(resolved_ini)
    kept_mouths = [
        prof
        for prof in existing_mouths
        if str(prof.get("model", "")).strip().lower() != norm_model
    ]
    kept_constraints = [
        con
        for con in _load_ini_constraint_records(resolved_ini)
        if str(con.get("model", "")).strip().lower() != norm_model
    ]
    export_physbone_asi_ini(
        resolved_ini,
        kept_chains,
        target_ped_model="all",
        blink_profiles=kept_blinks,
        mouth_profiles=kept_mouths,
        constraint_records=kept_constraints,
    )
    for sync_target in extra_sync_paths:
        sync_path = Path(sync_target)
        if sync_path.parent.is_dir() and sync_path.resolve() != resolved_ini.resolve():
            export_physbone_asi_ini(
                sync_path,
                kept_chains,
                target_ped_model="all",
                blink_profiles=kept_blinks,
                mouth_profiles=kept_mouths,
                constraint_records=kept_constraints,
            )
    return resolved_ini


def export_physbone_asi_ini(
    ini_path: str | Path,
    chain_records: Sequence[Dict[str, object]],
    target_ped_model: str = "player_zero",
    blink_profiles: Sequence[Dict[str, object]] = (),
    mouth_profiles: Sequence[Dict[str, object]] = (),
    constraint_records: Sequence[Dict[str, object]] = (),
) -> Path:
    """
    Export runtime chain parameters, optional eye-blink profiles, and baked GTA V
    rest transforms to GTAVPhysBones.ini.

    Each entry in `chain_records` contains:
      - `name`: string identifier (`PB_Ear_L`, `PB_SC_Tail`, `PB_MT_Twin_L`, ...)
      - `parent_bone_tag`: uint16 tag (`31086` for `SKEL_Head`, `11816` for `SKEL_Pelvis`, `24817` for `SKEL_Spine2`)
      - `config`: chain physics config dict (pull, spring, max_angle_x, ...)
      - `bones`: list of dicts per joint with keys:
          `name`, `tag`, `local_pos` (3 floats), `local_rot` (4 floats XYZW),
          `limit_axis_local` (3 floats in parent/rest local space)
    """
    resolved_ini = Path(ini_path)
    resolved_ini.parent.mkdir(parents=True, exist_ok=True)
    lines: List[str] = [
        "; VRC2GTAV Runtime PhysBones Configuration",
        "; Consumed by GTAVPhysBones.asi via ScriptHookV",
        "",
        "[General]",
        "enabled = 1",
        f"target_ped_model = {target_ped_model}",
        "velocity_scale = 1.0",
        "max_delta_time = 0.05",
        "collisions = 1",
        "debug_gizmos = 0",
        f"chain_count = {len(chain_records)}",
        f"blink_count = {len(blink_profiles)}",
    ]
    if mouth_profiles:
        lines.append(f"mouth_count = {len(mouth_profiles)}")
    if constraint_records:
        lines.append(f"constraint_count = {len(constraint_records)}")

    for chain_idx, record in enumerate(chain_records):
        cfg_data = record["config"]
        bone_list = record["bones"]
        lines.extend(["", f"[Chain_{chain_idx}]"])
        lines.append(f"name = {record['name']}")
        chain_model = str(record.get("model", "") or "").strip()
        if not chain_model and target_ped_model and target_ped_model.lower() != "all":
            chain_model = str(target_ped_model).strip()
        if chain_model:
            lines.append(f"model = {chain_model}")
        lines.append(f"parent_bone_tag = {int(record.get('parent_bone_tag', SKEL_HEAD_TAG))}")
        lines.append(f"bone_count = {len(bone_list)}")
        lines.append(f"version = {int(cfg_data.get('version', 1))}")
        lines.append(f"integration_type = {int(cfg_data.get('integration_type', 0))}")
        pull_value = float(cfg_data.get('pull', 0.2))
        if operating_system.environ.get("VRC2GTAV_BUILD_GEN9") == "1":
            pull_value = enhanced_pull_for_gravity(pull_value, float(cfg_data.get('spring', 0.35)), float(cfg_data.get('gravity', 0.0)),
                                                   float(cfg_data.get('gravity_falloff', 0.0)), float(cfg_data.get('immobile', 0.3)), int(cfg_data.get('version', 1)))
        lines.append(f"pull = {pull_value:.6f}")
        lines.append(f"spring = {float(cfg_data.get('spring', 0.35)):.6f}")
        lines.append(f"stiffness = {float(cfg_data.get('stiffness', 0.2)):.6f}")
        lines.append(f"gravity = {float(cfg_data.get('gravity', 0.0)):.6f}")
        lines.append(f"gravity_falloff = {float(cfg_data.get('gravity_falloff', 0.0)):.6f}")
        lines.append(f"immobile = {float(cfg_data.get('immobile', 0.3)):.6f}")
        lines.append(f"immobile_type = {int(cfg_data.get('immobile_type', 0))}")
        lines.append(f"limit_type = {int(cfg_data.get('limit_type', 1))}")
        lines.append(f"max_angle_x = {float(cfg_data.get('max_angle_x', 50.0)):.6f}")
        lines.append(f"max_angle_z = {float(cfg_data.get('max_angle_z', 45.0)):.6f}")
        lines.append(f"is_animated = {int(cfg_data.get('is_animated', 1))}")
        if isinstance(record.get("collision"), dict):
            _write_ini_collision(lines, record["collision"])
        lines.extend(record.get("variant_lines") or ())

        seg_lengths = []
        for bone_idx in range(len(bone_list) - 1):
            next_pos = bone_list[bone_idx + 1]["local_pos"]
            seg_len = math.sqrt(next_pos[0] ** 2 + next_pos[1] ** 2 + next_pos[2] ** 2)
            seg_lengths.append(seg_len)
        total_len = sum(seg_lengths) or 1e-6

        cum_len = 0.0
        max_angle_curve = cfg_data.get("max_angle_x_curve", [])
        base_angle_x = float(cfg_data.get("max_angle_x", 50.0))

        for bone_idx, bone_entry in enumerate(bone_list):
            if "max_angle" in bone_entry and not max_angle_curve:
                node_max_angle = float(bone_entry["max_angle"])
            else:
                chain_time = min(1.0, max(0.0, cum_len / total_len))
                angle_scale = evaluate_curve(max_angle_curve, chain_time, default_val=1.0)
                node_max_angle = base_angle_x * angle_scale
            loc_pos = bone_entry["local_pos"]
            loc_rot = bone_entry["local_rot"]
            lim_axis = bone_entry.get("limit_axis_local", (0.0, 1.0, 0.0))
            lines.append(f"bone_{bone_idx}_name = {bone_entry['name']}")
            lines.append(f"bone_{bone_idx}_tag = {int(bone_entry['tag'])}")
            lines.append(f"bone_{bone_idx}_max_angle = {node_max_angle:.6f}")
            lines.append(f"bone_{bone_idx}_joints = {int(bone_entry.get('joints', 1))}")
            lines.append(f"bone_{bone_idx}_local_pos = {loc_pos[0]:.7f}, {loc_pos[1]:.7f}, {loc_pos[2]:.7f}")
            lines.append(f"bone_{bone_idx}_local_rot = {loc_rot[0]:.7f}, {loc_rot[1]:.7f}, {loc_rot[2]:.7f}, {loc_rot[3]:.7f}")
            lines.append(f"bone_{bone_idx}_limit_axis = {lim_axis[0]:.7f}, {lim_axis[1]:.7f}, {lim_axis[2]:.7f}")
            if bone_idx < len(seg_lengths):
                cum_len += seg_lengths[bone_idx]

    for blink_idx, blink_entry in enumerate(blink_profiles):
        blink_bones = blink_entry.get("bones") or ()
        lines.extend(["", f"[Blink_{blink_idx}]"])
        lines.append(f"model = {blink_entry.get('model', 'all')}")
        lines.append(f"enabled = {int(blink_entry.get('enabled', 1))}")
        lines.append(f"min_interval = {float(blink_entry.get('min_interval', 2.6)):.6f}")
        lines.append(f"max_interval = {float(blink_entry.get('max_interval', 6.0)):.6f}")
        lines.append(f"blink_duration = {float(blink_entry.get('blink_duration', 0.25)):.6f}")
        lines.append(f"double_blink_chance = {float(blink_entry.get('double_blink_chance', 0.18)):.6f}")
        lines.append(f"max_blink = {float(blink_entry.get('max_blink', 1.0)):.6f}")
        lines.append(f"bone_count = {len(blink_bones)}")
        for bone_idx, bone_entry in enumerate(blink_bones):
            loc_pos = bone_entry["local_pos"]
            loc_rot = bone_entry["local_rot"]
            delta_pos = bone_entry.get("delta_pos", (0.0, 0.0, 0.0))
            delta_rot = bone_entry.get("delta_rot", (0.0, 0.0, 0.0, 1.0))
            lines.append(f"bone_{bone_idx}_name = {bone_entry['name']}")
            lines.append(f"bone_{bone_idx}_tag = {int(bone_entry['tag'])}")
            lines.append(f"bone_{bone_idx}_parent_tag = {int(bone_entry.get('parent_tag', 0))}")
            lines.append(f"bone_{bone_idx}_local_pos = {loc_pos[0]:.7f}, {loc_pos[1]:.7f}, {loc_pos[2]:.7f}")
            lines.append(f"bone_{bone_idx}_local_rot = {loc_rot[0]:.7f}, {loc_rot[1]:.7f}, {loc_rot[2]:.7f}, {loc_rot[3]:.7f}")
            lines.append(f"bone_{bone_idx}_delta_pos = {delta_pos[0]:.7f}, {delta_pos[1]:.7f}, {delta_pos[2]:.7f}")
            lines.append(f"bone_{bone_idx}_delta_rot = {delta_rot[0]:.7f}, {delta_rot[1]:.7f}, {delta_rot[2]:.7f}, {delta_rot[3]:.7f}")

    for mouth_idx, mouth_entry in enumerate(mouth_profiles):
        lines.extend(["", f"[Mouth_{mouth_idx}]"])
        lines.append(f"model = {mouth_entry.get('model', 'all')}")
        lines.append(f"disable_idle_open = {int(mouth_entry.get('disable_idle_open', 0))}")

    for con_idx, con_entry in enumerate(constraint_records):
        srcs = con_entry.get("sources") or ()
        lines.extend(["", f"[Constraint_{con_idx}]"])
        lines.append(f"model = {con_entry.get('model', 'all')}")
        lines.append(f"name = {con_entry.get('name', '')}")
        lines.append(f"tag = {int(con_entry.get('tag', 0))}")
        lines.append(f"parent_name = {con_entry.get('parent_name', '')}")
        lines.append(f"parent_tag = {int(con_entry.get('parent_tag', 0))}")
        lines.append(f"kind = {int(con_entry.get('kind', 0))}")
        lines.append(f"global_weight = {float(con_entry.get('global_weight', 1.0)):.6f}")
        lines.append(f"axes_mask = {int(con_entry.get('axes_mask', 63))}")
        lines.append(f"solve_local = {int(bool(con_entry.get('solve_local', False)))}")
        rlp = con_entry.get("rest_local_pos", (0.0, 0.0, 0.0))
        rlr = con_entry.get("rest_local_rot", (0.0, 0.0, 0.0, 1.0))
        rop = con_entry.get("rest_obj_pos", (0.0, 0.0, 0.0))
        ror = con_entry.get("rest_obj_rot", (0.0, 0.0, 0.0, 1.0))
        ado = con_entry.get("aim_dir_obj", (0.0, 0.0, 1.0))
        lines.append(f"rest_local_pos = {rlp[0]:.7f}, {rlp[1]:.7f}, {rlp[2]:.7f}")
        lines.append(f"rest_local_rot = {rlr[0]:.7f}, {rlr[1]:.7f}, {rlr[2]:.7f}, {rlr[3]:.7f}")
        lines.append(f"rest_obj_pos = {rop[0]:.7f}, {rop[1]:.7f}, {rop[2]:.7f}")
        lines.append(f"rest_obj_rot = {ror[0]:.7f}, {ror[1]:.7f}, {ror[2]:.7f}, {ror[3]:.7f}")
        lines.append(f"aim_dir_obj = {ado[0]:.7f}, {ado[1]:.7f}, {ado[2]:.7f}")
        lines.append(f"source_count = {len(srcs)}")
        for src_idx, src in enumerate(srcs):
            src_pos = src.get("rest_obj_pos", (0.0, 0.0, 0.0))
            src_rot = src.get("rest_obj_rot", (0.0, 0.0, 0.0, 1.0))
            src_loc_rot = src.get("rest_local_rot", (0.0, 0.0, 0.0, 1.0))
            lines.append(f"src_{src_idx}_name = {src.get('name', '')}")
            lines.append(f"src_{src_idx}_tag = {int(src.get('tag', 0))}")
            lines.append(f"src_{src_idx}_parent_tag = {int(src.get('parent_tag', 0))}")
            lines.append(f"src_{src_idx}_weight = {float(src.get('weight', 0.0)):.6f}")
            lines.append(f"src_{src_idx}_rest_pos = {src_pos[0]:.7f}, {src_pos[1]:.7f}, {src_pos[2]:.7f}")
            lines.append(f"src_{src_idx}_rest_rot = {src_rot[0]:.7f}, {src_rot[1]:.7f}, {src_rot[2]:.7f}, {src_rot[3]:.7f}")
            lines.append(f"src_{src_idx}_rest_local_rot = {src_loc_rot[0]:.7f}, {src_loc_rot[1]:.7f}, {src_loc_rot[2]:.7f}, {src_loc_rot[3]:.7f}")

    resolved_ini.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return resolved_ini


def sync_ped_runtime_ini(
    exported_dir: str | Path,
    ped_name: str,
    chain_records: Sequence[Dict[str, object]],
    blink_profiles: Sequence[Dict[str, object]],
    mouth_profiles: Sequence[Dict[str, object]],
    eye_blink_mode: str = "auto",
    should_deploy: bool = True,
    constraint_records: Sequence[Dict[str, object]] = (),
) -> Optional[Path]:
    """Export local `GTAVPhysBones.ini` and merge/sync into the live game directory when deployed."""
    if not (chain_records or blink_profiles or mouth_profiles or constraint_records or str(eye_blink_mode or "").lower() == "off"):
        return None
    local_ini = Path(exported_dir) / "GTAVPhysBones.ini"
    export_physbone_asi_ini(
        local_ini,
        chain_records,
        target_ped_model=ped_name,
        blink_profiles=blink_profiles,
        mouth_profiles=mouth_profiles,
        constraint_records=constraint_records,
    )
    if should_deploy:
        import u2r_parallel_build
        import vrc2gtav_paths as project_paths

        with u2r_parallel_build.shared_files_lock():
            repo_root = project_paths.get_project_root()
            gtav_root = project_paths.get_gtav_root_dir()
            if gtav_root.is_dir():
                gtav_ini = gtav_root / "GTAVPhysBones.ini"
                seed_ini = (
                    gtav_ini
                    if gtav_ini.is_file()
                    else repo_root / "player_zero" / "5_rpf_package" / "GTAVPhysBones.ini"
                )
                primary_merge_ini = seed_ini if seed_ini.is_file() else local_ini
                merge_physbone_asi_ini(
                    primary_merge_ini,
                    chain_records,
                    own_prefixes=(),
                    target_ped_model="all",
                    extra_sync_paths=[local_ini, gtav_ini],
                    blink_profiles=blink_profiles,
                    own_blink_models=(ped_name,),
                    own_chain_models=(ped_name,),
                    mouth_profiles=mouth_profiles,
                    own_mouth_models=(ped_name,),
                    constraint_records=constraint_records,
                    own_constraint_models=(ped_name,),
                )
    print(
        f"[PhysBones] Merged {len(chain_records)} chains + {len(blink_profiles)} blink profiles + "
        f"{len(mouth_profiles)} mouth profiles + {len(constraint_records)} constraints for model={ped_name}",
        flush=True,
    )
    return local_ini


def _vec_add(vec_first: Tuple[float, float, float], vec_second: Tuple[float, float, float]) -> Tuple[float, float, float]:
    return (vec_first[0] + vec_second[0], vec_first[1] + vec_second[1], vec_first[2] + vec_second[2])


def _vec_sub(vec_first: Tuple[float, float, float], vec_second: Tuple[float, float, float]) -> Tuple[float, float, float]:
    return (vec_first[0] - vec_second[0], vec_first[1] - vec_second[1], vec_first[2] - vec_second[2])


def _vec_scale(vec_first: Tuple[float, float, float], factor: float) -> Tuple[float, float, float]:
    return (vec_first[0] * factor, vec_first[1] * factor, vec_first[2] * factor)


def _vec_dot(vec_first: Tuple[float, float, float], vec_second: Tuple[float, float, float]) -> float:
    return vec_first[0] * vec_second[0] + vec_first[1] * vec_second[1] + vec_first[2] * vec_second[2]


def _vec_len(vec_first: Tuple[float, float, float]) -> float:
    return math.sqrt(vec_first[0] * vec_first[0] + vec_first[1] * vec_first[1] + vec_first[2] * vec_first[2])


def _vec_norm(vec_first: Tuple[float, float, float]) -> Tuple[float, float, float]:
    length_val = _vec_len(vec_first)
    if length_val <= 1e-8:
        return (0.0, 0.0, 1.0)
    inv_len = 1.0 / length_val
    return (vec_first[0] * inv_len, vec_first[1] * inv_len, vec_first[2] * inv_len)


def _quat_rotate_vec(quat_xyzw: Tuple[float, float, float, float], vec_first: Tuple[float, float, float]) -> Tuple[float, float, float]:
    """Rotate 3D vector by quaternion (x, y, z, w)."""
    quat_x_val, quat_y_val, quat_z_val, quat_scalar_val = quat_xyzw
    rot_x_val = quat_y_val * vec_first[2] - quat_z_val * vec_first[1] + quat_scalar_val * vec_first[0]
    rot_y_val = quat_z_val * vec_first[0] - quat_x_val * vec_first[2] + quat_scalar_val * vec_first[1]
    rot_z_val = quat_x_val * vec_first[1] - quat_y_val * vec_first[0] + quat_scalar_val * vec_first[2]
    cross_x = quat_y_val * rot_z_val - quat_z_val * rot_y_val
    cross_y = quat_z_val * rot_x_val - quat_x_val * rot_z_val
    cross_z = quat_x_val * rot_y_val - quat_y_val * rot_x_val
    return (
        vec_first[0] + 2.0 * cross_x,
        vec_first[1] + 2.0 * cross_y,
        vec_first[2] + 2.0 * cross_z,
    )


def _quat_mul(quat_first: Tuple[float, float, float, float], quat_second: Tuple[float, float, float, float]) -> Tuple[float, float, float, float]:
    """Hamilton product of two XYZW quaternions."""
    first_quat_x, first_quat_y, first_quat_z, first_quat_scalar = quat_first
    second_quat_x, second_quat_y, second_quat_z, second_quat_scalar = quat_second
    return (
        first_quat_scalar * second_quat_x + first_quat_x * second_quat_scalar + first_quat_y * second_quat_z - first_quat_z * second_quat_y,
        first_quat_scalar * second_quat_y - first_quat_x * second_quat_z + first_quat_y * second_quat_scalar + first_quat_z * second_quat_x,
        first_quat_scalar * second_quat_z + first_quat_x * second_quat_y - first_quat_y * second_quat_x + first_quat_z * second_quat_scalar,
        first_quat_scalar * second_quat_scalar - first_quat_x * second_quat_x - first_quat_y * second_quat_y - first_quat_z * second_quat_z,
    )


def _quat_from_two_vectors(dir_from: Tuple[float, float, float], dir_to: Tuple[float, float, float]) -> Tuple[float, float, float, float]:
    """Return shortest-arc XYZW quaternion rotating unit vector dir_from onto dir_to."""
    norm_first = _vec_norm(dir_from)
    norm_second = _vec_norm(dir_to)
    dot_val = max(-1.0, min(1.0, _vec_dot(norm_first, norm_second)))
    if dot_val > 0.999999:
        return (0.0, 0.0, 0.0, 1.0)
    if dot_val < -0.999999:
        ortho_ref = (1.0, 0.0, 0.0) if abs(norm_first[0]) < 0.9 else (0.0, 1.0, 0.0)
        axis_x = norm_first[1] * ortho_ref[2] - norm_first[2] * ortho_ref[1]
        axis_y = norm_first[2] * ortho_ref[0] - norm_first[0] * ortho_ref[2]
        axis_z = norm_first[0] * ortho_ref[1] - norm_first[1] * ortho_ref[0]
        axis_unit = _vec_norm((axis_x, axis_y, axis_z))
        return (axis_unit[0], axis_unit[1], axis_unit[2], 0.0)
    cross_x = norm_first[1] * norm_second[2] - norm_first[2] * norm_second[1]
    cross_y = norm_first[2] * norm_second[0] - norm_first[0] * norm_second[2]
    cross_z = norm_first[0] * norm_second[1] - norm_first[1] * norm_second[0]
    quat_scalar_component = 1.0 + dot_val
    norm_len = math.sqrt(cross_x * cross_x + cross_y * cross_y + cross_z * cross_z + quat_scalar_component * quat_scalar_component)
    inv_len = 1.0 / norm_len
    return (cross_x * inv_len, cross_y * inv_len, cross_z * inv_len, quat_scalar_component * inv_len)


def _bend_pose_toward_gravity(
    pose_pos: List[Tuple[float, float, float]],
    amount: float,
) -> List[Tuple[float, float, float]]:
    """PhysBone 1.1 rest pose: every segment turns `|amount|` of the way to down (up when negative)."""
    ratio = min(1.0, abs(amount))
    if ratio < 0.001:
        return list(pose_pos)
    down = (0.0, 0.0, -1.0 if amount > 0.0 else 1.0)
    bent = [pose_pos[0]]
    carried: List[Tuple[Tuple[float, float, float], float]] = []
    for idx in range(1, len(pose_pos)):
        segment = _vec_sub(pose_pos[idx], pose_pos[idx - 1])
        for axis, angle in carried:
            segment = _rotate_about(segment, axis, angle)
        unit = _vec_norm(segment)
        axis = (
            unit[1] * down[2] - unit[2] * down[1],
            unit[2] * down[0] - unit[0] * down[2],
            unit[0] * down[1] - unit[1] * down[0],
        )
        if _vec_len(axis) > 1e-6:
            angle = math.acos(max(-1.0, min(1.0, _vec_dot(unit, down)))) * ratio
            carried.append((_vec_norm(axis), angle))
            segment = _rotate_about(segment, _vec_norm(axis), angle)
        bent.append(_vec_add(bent[idx - 1], segment))
    return bent


def _rotate_about(
    vec: Tuple[float, float, float],
    axis: Tuple[float, float, float],
    angle: float,
) -> Tuple[float, float, float]:
    half = angle * 0.5
    scale = math.sin(half)
    return _quat_rotate_vec((axis[0] * scale, axis[1] * scale, axis[2] * scale, math.cos(half)), vec)


class PhysBoneChainSimulator:
    """
    Python reference solver implementing VRC.Dynamics.PhysBoneJob Verlet + cone
    angle limits for offline Blender verification and unit testing.
    """

    def __init__(
        self,
        rest_local_positions: Sequence[Tuple[float, float, float]],
        rest_local_rotations: Sequence[Tuple[float, float, float, float]],
        config: Dict[str, object],
        limit_axes_local: Optional[Sequence[Tuple[float, float, float]]] = None,
    ) -> None:
        self.node_count = len(rest_local_positions)
        if self.node_count < 2:
            raise ValueError("PhysBoneChainSimulator requires at least 2 bones in the chain")
        self.rest_local_pos = [tuple(float(val) for val in item) for item in rest_local_positions]
        self.rest_local_rot = [tuple(float(val) for val in item) for item in rest_local_rotations]
        self.config = dict(config)
        self.limit_axes_local = (
            [tuple(float(val) for val in item) for item in limit_axes_local]
            if limit_axes_local is not None
            else [_vec_norm(pos) for pos in self.rest_local_pos[1:]] + [(0.0, 1.0, 0.0)]
        )

        self.seg_lengths = [_vec_len(self.rest_local_pos[idx + 1]) for idx in range(self.node_count - 1)]
        total_len = sum(self.seg_lengths) or 1e-6
        self.node_max_angles_rad: List[float] = []
        cum_len = 0.0
        base_angle = float(self.config.get("max_angle_x", 50.0))
        angle_curve = self.config.get("max_angle_x_curve", [])
        for idx in range(self.node_count - 1):
            frac_time = cum_len / total_len
            deg_val = base_angle * evaluate_curve(angle_curve, frac_time, default_val=1.0)
            self.node_max_angles_rad.append(math.radians(max(0.0, min(179.0, deg_val))))
            cum_len += self.seg_lengths[idx]

        self.initialized = False
        self.world_pos: List[Tuple[float, float, float]] = [(0.0, 0.0, 0.0)] * self.node_count
        self.prev_pos: List[Tuple[float, float, float]] = [(0.0, 0.0, 0.0)] * self.node_count
        self.prev_root_pos: Tuple[float, float, float] = (0.0, 0.0, 0.0)

    def _compute_pose_world(
        self,
        parent_world_pos: Tuple[float, float, float],
        parent_world_rot: Tuple[float, float, float, float],
    ) -> Tuple[List[Tuple[float, float, float]], List[Tuple[float, float, float, float]]]:
        """Compute animated/rest world positions & orientations under parent_bone."""
        pose_pos: List[Tuple[float, float, float]] = []
        pose_rot: List[Tuple[float, float, float, float]] = []
        cur_pos = parent_world_pos
        cur_rot = parent_world_rot
        for idx in range(self.node_count):
            world_offset = _quat_rotate_vec(cur_rot, self.rest_local_pos[idx])
            cur_pos = _vec_add(cur_pos, world_offset)
            cur_rot = _quat_mul(cur_rot, self.rest_local_rot[idx])
            pose_pos.append(cur_pos)
            pose_rot.append(cur_rot)
        return pose_pos, pose_rot

    def reset(
        self,
        parent_world_pos: Tuple[float, float, float],
        parent_world_rot: Tuple[float, float, float, float],
    ) -> None:
        """Snap simulation buffers cleanly to the current rest pose."""
        pose_pos, _ = self._compute_pose_world(parent_world_pos, parent_world_rot)
        self.world_pos = list(pose_pos)
        self.prev_pos = list(pose_pos)
        self.prev_root_pos = pose_pos[0]
        self.initialized = True

    def step(
        self,
        parent_world_pos: Tuple[float, float, float],
        parent_world_rot: Tuple[float, float, float, float],
        delta_time: float,
    ) -> Tuple[List[Tuple[float, float, float]], List[Tuple[float, float, float, float]]]:
        """Advance chain physics by delta_time seconds and return world (positions, rotations)."""
        clamped_delta_time = max(1e-4, min(0.05, float(delta_time)))
        pose_pos, pose_rot = self._compute_pose_world(parent_world_pos, parent_world_rot)

        if not self.initialized:
            self.reset(parent_world_pos, parent_world_rot)
            return list(pose_pos), list(pose_rot)

        pull_val = float(self.config.get("pull", 0.2))
        spring_val = float(self.config.get("spring", 0.35))
        gravity_val = float(self.config.get("gravity", 0.0))
        gravity_falloff_val = max(0.0, min(1.0, float(self.config.get("gravity_falloff", 0.0))))
        eff_gravity_val = gravity_val * (1.0 - gravity_falloff_val)
        if int(self.config.get("version", 1)) >= 1:
            pose_pos = _bend_pose_toward_gravity(pose_pos, eff_gravity_val)
            eff_gravity_val = 0.0  # 1.1: part of the rest pose, not a force
        immobile_val = float(self.config.get("immobile", 0.3))
        limit_type = int(self.config.get("limit_type", 1))

        root_delta = _vec_sub(pose_pos[0], self.prev_root_pos)
        immobile_shift = _vec_scale(root_delta, max(0.0, min(1.0, immobile_val)))
        self.prev_root_pos = pose_pos[0]

        rate_scale = clamped_delta_time * 60.0
        vel_retention = pow(max(0.05, min(0.95, 0.25 + 0.65 * spring_val)), rate_scale)
        pull_factor = 1.0 - pow(max(0.0, min(1.0, 1.0 - pull_val)), rate_scale)

        self.world_pos[0] = pose_pos[0]
        self.prev_pos[0] = pose_pos[0]

        # Stage 1: Verlet prediction + immobile cancellation + pull/gravity
        for idx in range(1, self.node_count):
            shifted_prev = _vec_add(self.prev_pos[idx], immobile_shift)
            shifted_curr = _vec_add(self.world_pos[idx], immobile_shift)
            velocity_vec = _vec_scale(_vec_sub(shifted_curr, shifted_prev), vel_retention)
            gravity_disp = (0.0, 0.0, -9.81 * eff_gravity_val * clamped_delta_time * clamped_delta_time)

            self.prev_pos[idx] = shifted_curr
            predicted_pos = _vec_add(_vec_add(shifted_curr, velocity_vec), gravity_disp)
            pull_delta = _vec_scale(_vec_sub(pose_pos[idx], predicted_pos), pull_factor)
            self.world_pos[idx] = _vec_add(predicted_pos, pull_delta)

        # Stage 2: Angle cone constraints + bone segment length clamping
        parent_rot_out: List[Tuple[float, float, float, float]] = [pose_rot[0]]
        for idx in range(self.node_count - 1):
            node_pos = self.world_pos[idx]
            child_pos = self.world_pos[idx + 1]
            cur_dir = _vec_norm(_vec_sub(child_pos, node_pos))

            # Expected rest bone orientation at node idx given previous chain rotation
            expected_parent_rot = parent_world_rot if idx == 0 else parent_rot_out[idx - 1]
            rest_node_rot = _quat_mul(expected_parent_rot, self.rest_local_rot[idx])
            rest_seg_dir = _vec_norm(_quat_rotate_vec(rest_node_rot, self.rest_local_pos[idx + 1]))

            if limit_type > 0:
                lim_ref = _vec_norm(_quat_rotate_vec(rest_node_rot, self.limit_axes_local[idx]))
                cos_ang = max(-1.0, min(1.0, _vec_dot(cur_dir, lim_ref)))
                cur_ang = math.acos(cos_ang)
                max_ang = self.node_max_angles_rad[idx]
                if cur_ang > max_ang:
                    tangent_vec = _vec_sub(cur_dir, _vec_scale(lim_ref, cos_ang))
                    if _vec_len(tangent_vec) > 1e-6:
                        tangent_unit = _vec_norm(tangent_vec)
                        cur_dir = _vec_norm(
                            _vec_add(
                                _vec_scale(lim_ref, math.cos(max_ang)),
                                _vec_scale(tangent_unit, math.sin(max_ang)),
                            )
                        )

            self.world_pos[idx + 1] = _vec_add(node_pos, _vec_scale(cur_dir, self.seg_lengths[idx]))
            aim_delta_rot = _quat_from_two_vectors(rest_seg_dir, cur_dir)
            node_world_rot = _quat_mul(aim_delta_rot, rest_node_rot)
            if idx == 0:
                parent_rot_out[0] = node_world_rot
            else:
                parent_rot_out.append(node_world_rot)

        # Leaf bone preserves rest local orientation atop its animated/simulated parent
        leaf_world_rot = _quat_mul(parent_rot_out[-1], self.rest_local_rot[-1])
        parent_rot_out.append(leaf_world_rot)
        return list(self.world_pos), parent_rot_out
