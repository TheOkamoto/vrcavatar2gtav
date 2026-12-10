#!/usr/bin/env python3
"""
u2r_blink_source.py
===================
Who blinks the avatar when it stands idle, decided the way VRChat (or the Unity Play Mode) would.

Nothing here knows FaceEmo, a layer name or a parameter name: the animator controllers of the runtime manifest are
settled from their parameter defaults (transitions, state parameter drivers, tracking controls), then the clips of the
states that end up playing are read.

  * `animator`   a playing clip animates the avatar's blink blend shape over time: the animator owns the blink (FaceEmo's
                 own blink, or the one the avatar's creator animated). Its keyframes are the blink; no procedural one.
  * `held`       the animator pins the blink shape or takes the eyelids over (tracking control): the blink is off on
                 purpose (FaceEmo "blink disabled", an expression that keeps the eyes shut...). The user's choice stands.
  * `descriptor` nothing in the animator touches the blink shape: VRChat's own auto blink of the Avatar Descriptor.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

# What the game feeds the avatar while it stands still and has control (VRChat built-in parameters, not per avatar).
IDLE_BUILTINS: Dict[str, float] = {"Grounded": 1.0, "IsLocal": 1.0, "Upright": 1.0, "VRMode": 0.0}

MAX_SETTLE_PASSES = 64
SOURCE_ANIMATOR = "animator"
SOURCE_HELD = "held"
SOURCE_DESCRIPTOR = "descriptor"


def _condition_holds(condition: Dict[str, Any], values: Dict[str, float]) -> bool:
    mode = str(condition.get("mode") or "")
    value = float(values.get(str(condition.get("parameter") or ""), 0.0))
    threshold = float(condition.get("threshold") or 0.0)
    if mode == "if":
        return value > 0.5
    if mode == "if_not":
        return value <= 0.5
    if mode == "greater":
        return value > threshold
    if mode == "less":
        return value < threshold
    if mode == "equals":
        return abs(value - threshold) < 1e-6
    if mode == "not_equal":
        return abs(value - threshold) >= 1e-6
    return False


def _transition_open(transition: Dict[str, Any], values: Dict[str, float]) -> bool:
    if transition.get("mute"):
        return False
    conditions = transition.get("conditions") or []
    if not conditions:
        return bool(transition.get("has_exit_time"))  # time passes while the avatar idles
    return all(_condition_holds(cond, values) for cond in conditions)


def _enter_machine(layer: Dict[str, Any], machine_id: str, states: Dict[str, Dict[str, Any]], values: Dict[str, float], depth: int = 0) -> Optional[Dict[str, Any]]:
    """State a layer (or a sub-state machine) lands in when entered: its first open entry transition, else its default."""
    machine = (layer.get("sub_machines") or {}).get(machine_id)
    if machine is None or depth > 16:
        return None
    for transition in machine.get("entry_transitions") or []:
        if not _transition_open(transition, values):
            continue
        if transition.get("dst_state_id"):
            return states.get(str(transition["dst_state_id"]))
        if transition.get("dst_machine_id"):
            return _enter_machine(layer, str(transition["dst_machine_id"]), states, values, depth + 1)
    return states.get(str(machine.get("default_state_id") or ""))


def _destination(layer: Dict[str, Any], transition: Dict[str, Any], states: Dict[str, Dict[str, Any]], values: Dict[str, float]) -> Optional[Dict[str, Any]]:
    if transition.get("dst_state_id"):
        return states.get(str(transition["dst_state_id"]))
    if transition.get("dst_machine_id"):
        return _enter_machine(layer, str(transition["dst_machine_id"]), states, values)
    if transition.get("is_exit"):  # leaving a sub-state machine: the layer enters its root machine again
        return _enter_machine(layer, str(layer.get("root_machine_id") or ""), states, values)
    return None


def _apply_driver(behaviour: Dict[str, Any], values: Dict[str, float]) -> None:
    for change in behaviour.get("parameters") or []:
        name = str(change.get("name") or "")
        if not name:
            continue
        kind = str(change.get("change_type") or "set")
        if kind == "set":
            values[name] = float(change.get("value") or 0.0)
        elif kind == "add":
            values[name] = float(values.get(name, 0.0)) + float(change.get("value") or 0.0)
        elif kind == "copy":
            values[name] = float(values.get(str(change.get("source") or ""), 0.0))
        # `random` has no idle answer: the parameter keeps its value


def _enter_state(state: Dict[str, Any], values: Dict[str, float], tracking: List[Dict[str, str]]) -> None:
    for behaviour in state.get("behaviours") or []:
        kind = behaviour.get("kind")
        if kind == "parameter_driver":
            _apply_driver(behaviour, values)
        elif kind == "tracking_control":
            tracking.append(dict(behaviour.get("channels") or {}))


def _initial_values(manifest: Dict[str, Any]) -> Dict[str, float]:
    values: Dict[str, float] = {}
    for param in manifest.get("parameters") or []:
        values[str(param.get("name"))] = float(param.get("default_value") or 0.0)
    for name, value in IDLE_BUILTINS.items():
        if name in values:
            values[name] = value
    return values


def settle_idle(manifest: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]], Dict[str, float]]:
    """States every layer rests in once the animator has settled with no input, the tracking controls met on the
    way and the final parameter values."""
    values = _initial_values(manifest)
    tracking: List[Dict[str, str]] = []
    runs: List[Dict[str, Any]] = []
    for playable in (manifest.get("playable_layers") or {}).values():
        if not isinstance(playable, dict) or playable.get("enabled_by_default") is False:
            continue
        for layer in playable.get("layers") or []:
            if float(layer.get("default_weight") or 0.0) <= 0.0:
                continue
            states = {str(state["id"]): state for state in layer.get("states") or []}
            current = _enter_machine(layer, str(layer.get("root_machine_id") or ""), states, values) or states.get(
                str(layer.get("default_state_id") or "")
            )
            if current is not None:
                runs.append({"layer": layer, "states": states, "current": current})
                _enter_state(current, values, tracking)
    for _pass in range(MAX_SETTLE_PASSES):
        moved = False
        for run in runs:
            layer, states = run["layer"], run["states"]
            candidates = list(layer.get("any_state_transitions") or []) + list(run["current"].get("transitions") or [])
            for transition in candidates:
                if not _transition_open(transition, values):
                    continue
                target = _destination(layer, transition, states, values)
                if target is None or target is run["current"]:
                    continue
                run["current"] = target
                _enter_state(target, values, tracking)
                moved = True
                break
        if not moved:
            break
    return [{"layer": run["layer"].get("name", ""), "state": run["current"]} for run in runs], tracking, values


def _motion_clip_ids(motion: Optional[Dict[str, Any]]) -> List[str]:
    if not isinstance(motion, dict):
        return []
    found: List[str] = []
    if motion.get("clip_id"):
        found.append(str(motion["clip_id"]))
    for child in motion.get("children") or []:
        found.extend(_motion_clip_ids(child.get("motion") if isinstance(child, dict) and "motion" in child else child))
    return found


def _normalised_curve(keys: Sequence[Sequence[float]]) -> List[List[float]]:
    peak = max((abs(float(key[1])) for key in keys), default=0.0)
    scale = 100.0 if peak > 1.0 + 1e-6 else 1.0  # blend shape keys are authored 0..100 in Unity
    return [[float(key[0]), max(0.0, min(1.0, float(key[1]) / scale))] for key in keys]


def resolve_blink_source(
    manifest: Dict[str, Any], read_clip: Any, blink_shape: str, eyelids_mesh: str = ""
) -> Dict[str, Any]:
    """`read_clip(clip_id)` returns the runtime curves of a clip (see animator_pack_layer.read_clip_from_binary_pack)."""
    wanted = str(blink_shape or "").strip().lower()  # Unity keeps stray spaces in shape names
    mesh_filter = str(eyelids_mesh or "").lower()
    resting, tracking, _values = settle_idle(manifest)
    seen: Set[str] = set()
    best: Optional[Dict[str, Any]] = None
    held = False
    for entry in resting:
        for clip_id in _motion_clip_ids(entry["state"].get("motion")):
            if clip_id in seen:
                continue
            seen.add(clip_id)
            curves = (read_clip(clip_id) or {}).get("blendshapes") or []
            for curve in curves:
                path_leaf = str(curve.get("path") or "").split("/")[-1].lower()
                if str(curve.get("shape") or "").strip().lower() != wanted or (mesh_filter and path_leaf != mesh_filter):
                    continue
                keys = curve.get("keys") or []
                values_seen = [float(key[1]) for key in keys]
                if values_seen and max(values_seen) - min(values_seen) > 1e-6:
                    clip_meta = (manifest.get("clips") or {}).get(clip_id) or {}
                    best = {
                        "curve": _normalised_curve(keys),
                        "period": float(clip_meta.get("length") or keys[-1][0]),
                        "loop": bool(clip_meta.get("loop_time", True)),
                        "layer": entry["layer"],
                    }
                else:
                    held = True
    if best is not None:
        return {"source": SOURCE_ANIMATOR, "reason": f"layer '{best['layer']}' animates {blink_shape}", **best}
    if held:
        return {"source": SOURCE_HELD, "reason": f"the animator pins {blink_shape}"}
    if any(str(channels.get("eyes")) == "animation" for channels in tracking):
        return {"source": SOURCE_HELD, "reason": "a tracking control takes the eyes over"}
    return {"source": SOURCE_DESCRIPTOR, "reason": "nothing in the animator touches the blink shape"}


def resolve_from_runtime_files(manifest_path: Any, blink_shape: str, eyelids_mesh: str = "") -> Optional[Dict[str, Any]]:
    """Same, from the runtime manifest on disk and its `animator_clips.bin`; None without an animator."""
    path = Path(str(manifest_path or ""))
    if not path.is_file() or not blink_shape:
        return None
    pack_path = path.with_name("animator_clips.bin")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if not pack_path.is_file():
        return None
    if not eyelids_mesh:
        eyelids_mesh = str(((manifest.get("descriptor") or {}).get("eye_look") or {}).get("eyelids_mesh") or "")
    import animator_pack_layer

    return resolve_blink_source(
        manifest, lambda clip_id: animator_pack_layer.read_clip_from_binary_pack(pack_path, clip_id), blink_shape, eyelids_mesh
    )


def procedural_blink_enabled(manifest_path: Any, blink_shape: str, force: bool = False, log: Any = print) -> bool:
    """Should the procedural (descriptor style) blink run in game for this avatar?

    Like VRChat: the animator owns the blink when it animates or pins the blink shape (FaceEmo often switches the blink
    off on purpose), else the Avatar Descriptor's own auto blink applies. `force` (Force blink) keeps the procedural
    blink on whatever the animator does (the exception, cited in the log).
    """
    origin = None
    try:
        origin = resolve_from_runtime_files(manifest_path, blink_shape)
    except Exception as blink_error:  # without an answer the avatar keeps the procedural blink
        log(f"[EyeBlink] Blink source not read: {blink_error}")
    owner = origin["source"] if origin is not None else SOURCE_DESCRIPTOR
    if force:
        # The default is whatever the avatar says (FaceEmo / FX menu, else the descriptor); only the exception is cited
        if owner == SOURCE_DESCRIPTOR:
            log("[EyeBlink] Force blink: no effect, the avatar already uses the descriptor blink")
        else:
            log(f"[EyeBlink] Force blink (exception): procedural blink on although the blink belongs to the avatar animator [{owner}: {origin['reason']}]")
        return True
    if origin is not None:
        log(f"[EyeBlink] Blink source: {origin['source']} ({origin['reason']})")
    return origin is None or origin["source"] == SOURCE_DESCRIPTOR
