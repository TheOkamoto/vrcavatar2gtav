"""Alternative hairstyles sharing the physics bones of the one shown on load (a menu "hot swap").

A ped has a fixed number of custom bones, so a hairstyle the menu keeps hidden is weighted to the bones of the visible
one. Alone that makes it swing around the wrong pivots; here each such pair of bones also gets a "variant": the hidden
strand's own rest bones and physics, which GTAVPhysBones.asi puts on the shared bones while that hair is shown.
"""

from __future__ import annotations

import json
import math
import os
import re
from typing import Any, Callable, Dict, List, Sequence, Tuple

PARAM_KEYS = ("pull", "spring", "stiffness", "gravity", "gravity_falloff", "immobile", "immobile_type",
              "integration_type", "max_angle_x", "max_angle_z", "limit_type", "version")


def add_variant(chain: Dict[str, Any], primary: Dict[str, Any], rider: Dict[str, Any], spokes: Sequence[str]) -> None:
    """Notes `rider` (hidden on load) on the chain it borrows. One variant per hidden object: its longest strand."""
    name = str(rider.get("hidden_object") or "")
    if not name or not spokes:
        return
    slots = len(chain["chain_bones"])
    if len(spokes) >= slots:
        source = [spokes[round(slot * (len(spokes) - 1) / (slots - 1))] for slot in range(slots)] if slots > 1 else [spokes[0]]
    else:
        source = list(spokes)
    variants = chain.setdefault("variants", [])
    known = next((item for item in variants if item["object"] == name), None)
    if known is None:
        variants.append({"object": name, "source_bones": source, "length": len(spokes),
                         **{key: rider[key] for key in PARAM_KEYS if key in rider}})
    elif len(spokes) > known["length"]:
        known.update({"source_bones": source, "length": len(spokes), **{key: rider[key] for key in PARAM_KEYS if key in rider}})
    chain["toggle_objects"] = sorted({str(item).strip().lower() for item in
                                      [primary.get("root_bone", ""), *primary.get("ancestor_bones", ())] if str(item).strip()})


def hidden_mesh_objects(ma_plan: Any) -> Dict[str, str]:
    """Mesh name (lower case) -> the menu object that keeps it hidden on load."""
    found: Dict[str, str] = {}
    for spec in (ma_plan or {}).get("fbx_instances") or ():
        for mesh_name, record in (spec.get("mesh_toggles") or {}).items():
            if not record.get("hidden"):
                continue
            path = next((str(item["path"]) for item in record.get("toggles", ()) if item.get("hidden")), "")
            if path:
                found[str(mesh_name).strip().lower()] = _plain(path.rstrip("/").rsplit("/", 1)[-1])
    return found


def hidden_by_meshes(bones: Sequence[str], weights_by_file: Dict[Any, Dict[str, Any]], excluded: Any, hidden: Dict[str, str]) -> str:
    """The object hiding every exported mesh these bones move, else "". A bone name shared with a shown mesh counts as shown."""
    wanted = {str(name).strip().lower() for name in bones}
    users = {mesh for meshes in weights_by_file.values() for mesh, weighted in meshes.items()
             if mesh not in excluded and not wanted.isdisjoint(weighted)}
    return hidden[sorted(users)[0]] if users and all(mesh in hidden for mesh in users) else ""


def shared_words(first: str, second: str) -> int:
    """How many name words two strands have in common (plurals alike, the hidden-group suffix aside)."""
    def _words(name: str) -> set:
        return {word.rstrip("s") for word in re.findall(r"[a-z]+", str(name).lower()) if len(word) >= 3 and word != "alt"}

    return len(_words(first) & _words(second))


def cfg_value(chain: Dict[str, Any]) -> str:
    """The `variants =` line of a [chain.*] section in a physbones cfg."""
    return json.dumps({"variants": chain.get("variants", []), "objects": chain.get("toggle_objects", [])},
                      ensure_ascii=True, separators=(",", ":")).replace("%", "%%")


def read_cfg_value(text: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    if not str(text).strip():
        return [], []
    data = json.loads(str(text).replace("%%", "%"))  # cfg_value doubles it
    return list(data.get("variants", [])), list(data.get("objects", []))


def _plain(name: str) -> str:
    return str(name).split("$", 1)[0].strip().lower()


def _number(value: Any) -> float | None:
    """A finite float, or None (a null, a text, NaN or infinity)."""
    if isinstance(value, bool):
        value = int(value)
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _variant_value(item: Dict[str, Any], record: Dict[str, Any], key: str, report: bool = False) -> Any:
    """The value a variant writes for `key`. The Legacy: as it always was (the variant's own, else the chain's). The Enhanced (audit round 3b: Codex R2, R5): only a finite number
    counts, a null or a value that is not a number falls back to the chain's own, so the same value is used to decide the pull floor and to write the ini."""
    if os.environ.get("VRC2GTAV_BUILD_GEN9") != "1":
        return item.get(key, record["config"].get(key))
    own = item.get(key)
    number = _number(own)
    if own is not None and number is None and report:
        print(f"[WARN] variant '{item.get('object', '?')}': '{key}' is not a finite number ({own!r}); the value of the chain is used", flush=True)
    return number if number is not None else _number(record["config"].get(key))


def _enhanced_pull(item: Dict[str, Any], record: Dict[str, Any], value: Any) -> Any:
    """The pull of a variant on the Enhanced (CS-18): the same rule as the chain that is shown, with the parameters the variant itself will have (the plugin replaces the pull of the
    chain by the one of the variant when it is chosen). The Legacy (no VRC2GTAV_BUILD_GEN9) keeps the value it was given."""
    if os.environ.get("VRC2GTAV_BUILD_GEN9") != "1":
        return value
    try:
        from physbone_cfg_ini_layer import enhanced_pull_for_gravity
    except ImportError:
        from common_tools.physbone_cfg_ini_layer import enhanced_pull_for_gravity

    def param(key: str, default: float) -> float:
        # what the variant writes, else what the plugin's ChainVariant starts with when the ini says nothing (spring 0.35, immobile 0.3, version 0: gtav_physbones_config.hpp)
        number = _variant_value(item, record, key)
        return default if number is None else float(number)

    try:
        return enhanced_pull_for_gravity(float(value), param("spring", 0.35), param("gravity", 0.0), param("gravity_falloff", 0.0), param("immobile", 0.3), int(param("version", 0.0)))
    except (TypeError, ValueError, OverflowError):
        return value  # the rule itself refuses what it cannot read: the pull is written as it was given


def ini_lines(chain: Dict[str, Any], record: Dict[str, Any], build_bones: Callable[[Dict[str, Any]], List[Dict[str, Any]]]) -> List[str]:
    """Extra keys of the [Chain_*] section: what hides the shown hair, and each variant's rest bones and physics."""
    placed = [(item, build_bones(item)) for item in chain.get("variants", ())]
    placed = [(item, bones) for item, bones in placed if len(bones) >= 2]
    if not placed:
        return []
    lines = [f"toggle_objects = {'|'.join(sorted({_plain(name) for name in chain.get('toggle_objects', ())}))}",
             f"variant_count = {len(placed)}"]
    for number, (item, bones) in enumerate(placed):
        prefix = f"variant_{number}_"
        lines.append(f"{prefix}object = {_plain(item['object'])}")
        for key in PARAM_KEYS:
            value = _variant_value(item, record, key, report=True)
            if key == "pull" and value is not None:
                value = _enhanced_pull(item, record, value)
            if value is not None:
                lines.append(f"{prefix}{key} = {int(value) if key in ('immobile_type', 'integration_type', 'limit_type', 'version') else round(float(value), 6)}")
        lines.append(f"{prefix}bone_count = {len(bones)}")
        for index, bone in enumerate(bones):
            pos, rot = bone["local_pos"], bone["local_rot"]
            axis = bone.get("limit_axis_local", (0.0, 1.0, 0.0))
            lines.append(f"{prefix}bone_{index}_local_pos = {pos[0]:.7f}, {pos[1]:.7f}, {pos[2]:.7f}")
            lines.append(f"{prefix}bone_{index}_local_rot = {rot[0]:.7f}, {rot[1]:.7f}, {rot[2]:.7f}, {rot[3]:.7f}")
            lines.append(f"{prefix}bone_{index}_limit_axis = {axis[0]:.7f}, {axis[1]:.7f}, {axis[2]:.7f}")
    return lines


def attach_variant_lines(records: Sequence[Dict[str, Any]], specs: Sequence[Tuple], chain_cfgs: Dict[str, Dict[str, Any]],
                         build_chains: Callable[..., Any]) -> int:
    """Builds every variant's rest bones the same way as the shown chain's and stores the INI lines on its record."""
    placed = 0
    for chain_key, gtav_name, _source, gtav_bones in specs:
        chain = chain_cfgs.get(chain_key) or {}
        if not chain.get("variants"):
            continue
        for record in (item for item in records if item["name"] == gtav_name):
            def _bones(variant: Dict[str, Any]) -> List[Dict[str, Any]]:
                source = tuple(variant["source_bones"])
                targets = tuple(gtav_bones[:max(2, len(source))])
                built = build_chains([(chain_key, gtav_name, source, targets)], {chain_key: chain})[1]
                return built[0]["bones"] if built else []

            record["variant_lines"] = ini_lines(chain, record, _bones)
            placed += bool(record["variant_lines"])
    return placed
