#!/usr/bin/env python3
"""
fx_default_layer.py
===================
Static bake of the VRChat FX layer's starting state onto the scene blendshape weights.

In VRChat the FX controller starts playing as soon as the avatar loads: every layer enters its default state (or
the first entry / Any State transition whose conditions hold for the parameters' default values) and its curves
override the weights saved in the scene. A body whose `Breast_big` is 100 in the scene but driven by a
`Breast size` radial whose parameter defaults to 0 is shown with `Breast_big = 0` in game, so the build must too.

Sources, in VRChat's order:
  - the FX controller of the avatar's `VRCAvatarDescriptor` (scene object or its prefab);
  - Modular Avatar `Merge Animator` components with `layerType: 5` (FX) under the avatar root.
Parameter values: controller defaults, then the Expression Parameters `defaultValue`, then MA Parameters with an
explicit default. Blend trees (1D, Direct; 2D picks the nearest child) and motion time (radial puppets) are
evaluated. Only `blendShape.*` curves of SkinnedMeshRenderers are applied; meshes are matched by the last name of
the curve path, as the rest of the blendshape pipeline does.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

DESCRIPTOR_FX_TYPE = 5
MERGE_ANIMATOR_FX_TYPE = "5"
SMR_CLASS_ID = 137
MAX_TRANSITION_HOPS = 12

_DOC_HEADER = re.compile(r"^--- !u!(\d+) &(-?\d+)([^\n]*)$", re.M)
_FLOW_PAIR = re.compile(r"(\w+):\s*([^,{}]*)")

# VRChat built-in parameters as a remote viewer sees an idle avatar
_BUILTIN_PARAMS: Dict[str, float] = {
    "IsLocal": 0.0, "Grounded": 1.0, "Upright": 1.0, "Seated": 0.0, "AFK": 0.0, "InStation": 0.0,
    "IsAnimatorEnabled": 1.0, "TrackingType": 3.0, "VRMode": 0.0, "MuteSelf": 0.0, "Viseme": 0.0, "Voice": 0.0,
    "GestureLeft": 0.0, "GestureRight": 0.0, "GestureLeftWeight": 0.0, "GestureRightWeight": 0.0,
    "VelocityX": 0.0, "VelocityY": 0.0, "VelocityZ": 0.0, "VelocityMagnitude": 0.0, "ScaleFactor": 1.0,
}


# --------------------------------------------------------------------------------------------- minimal Unity YAML

_DOUBLE_QUOTED_ESCAPE_RE = re.compile(
    r'(?:\\x[0-9a-fA-F]{2})+|\\(\\|"|/|n|r|t|b|f|0|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8})'
)
_UNESCAPED_QUOTE_RE = re.compile(r'(?<!\\)(?:\\\\)*"')
_SIMPLE_YAML_ESCAPES: Dict[str, str] = {
    "\\": "\\",
    '"': '"',
    "/": "/",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "b": "\b",
    "f": "\f",
    "0": "\0",
}


def _decode_double_quoted_escapes(inner_text: str) -> str:
    """Decode YAML double-quoted escapes in a single pass so `\\\\` is never re-parsed."""
    if "\\" not in inner_text:
        return inner_text

    def _replace_escape(esc_match: re.Match) -> str:
        full_tok = esc_match.group(0)
        if full_tok.startswith("\\x"):
            raw_bytes = bytes(int(hex_byte, 16) for hex_byte in full_tok.split("\\x")[1:])
            try:
                return raw_bytes.decode("utf-8")
            except UnicodeDecodeError:
                return raw_bytes.decode("latin-1")
        body_tok = esc_match.group(1)
        if body_tok in _SIMPLE_YAML_ESCAPES:
            return _SIMPLE_YAML_ESCAPES[body_tok]
        if body_tok.startswith(("u", "U")):
            code_point = int(body_tok[1:], 16)
            if 0 <= code_point <= 0x10FFFF:
                return chr(code_point)
        return full_tok

    return _DOUBLE_QUOTED_ESCAPE_RE.sub(_replace_escape, inner_text)


def _parse_scalar(raw_text: str) -> Any:
    raw_text = raw_text.strip()
    if raw_text.startswith("{") and raw_text.endswith("}"):
        return {key: _parse_scalar(val) for key, val in _FLOW_PAIR.findall(raw_text[1:-1])}
    if raw_text == "[]":
        return []
    if len(raw_text) >= 2 and raw_text[0] == raw_text[-1] == '"':
        inner_text = raw_text[1:-1]
        try:
            return inner_text.encode("utf-8").decode("unicode_escape").encode("latin-1").decode("utf-8")
        except (UnicodeDecodeError, UnicodeEncodeError):
            return _decode_double_quoted_escapes(inner_text)
    if len(raw_text) >= 2 and raw_text[0] == raw_text[-1] == "'":
        return raw_text[1:-1].replace("''", "'")
    return raw_text


def _join_wrapped_lines(body_text: str) -> List[str]:
    """Unity wraps long flow maps and quoted strings over several lines; glue them back."""
    joined: List[str] = []
    for raw_line in body_text.split("\n"):
        if joined:
            prev_line = joined[-1]
            open_flow = prev_line.count("{") > prev_line.count("}")
            val_part = prev_line.split(":", 1)[-1].strip()
            open_quote = val_part.startswith('"') and len(_UNESCAPED_QUOTE_RE.findall(val_part)) % 2 == 1
            if open_flow or open_quote:
                joined[-1] = prev_line + " " + raw_line.strip()
                continue
        if raw_line.strip():
            joined.append(raw_line.rstrip())
    return joined


def _parse_block(lines: List[str], start_idx: int, indent: int) -> Tuple[Any, int]:
    """Parse the block of `lines` at `indent` (Unity puts list items at their key's indent); returns (value, next index)."""
    result: Any = None
    line_idx = start_idx
    while line_idx < len(lines):
        line_text = lines[line_idx]
        cur_indent = len(line_text) - len(line_text.lstrip(" "))
        stripped = line_text.strip()
        if cur_indent < indent:
            break
        if cur_indent > indent:
            line_idx += 1
            continue
        is_item = stripped == "-" or stripped.startswith("- ")
        if result is None:
            result = [] if is_item else {}
        if isinstance(result, list) != is_item:
            break
        if is_item:
            item_text = stripped[2:].strip() if stripped.startswith("- ") else ""
            if re.match(r"^[^{\s][^:]*:( |$)", item_text):
                # a map item: its first key moves to the item's content column, its other keys are already there
                item_lines = [" " * (indent + 2) + item_text]
                sub_idx = line_idx + 1
                while sub_idx < len(lines) and len(lines[sub_idx]) - len(lines[sub_idx].lstrip(" ")) > indent:
                    item_lines.append(lines[sub_idx])
                    sub_idx += 1
                item_val, _unused = _parse_block(item_lines, 0, indent + 2)
                result.append(item_val)
                line_idx = sub_idx
            else:
                result.append(_parse_scalar(item_text))
                line_idx += 1
            continue
        key_match = re.match(r"^([^:]+):(.*)$", stripped)
        if key_match is None:
            line_idx += 1
            continue
        key_name, rest_text = key_match.group(1).strip(), key_match.group(2).strip()
        line_idx += 1
        if rest_text:
            result[key_name] = _parse_scalar(rest_text)
            continue
        result[key_name] = ""
        if line_idx < len(lines):
            next_text = lines[line_idx]
            next_indent = len(next_text) - len(next_text.lstrip(" "))
            next_item = next_text.strip().startswith("- ") or next_text.strip() == "-"
            if next_indent > indent or (next_indent == indent and next_item):
                result[key_name], line_idx = _parse_block(lines, line_idx, next_indent)
    return result, line_idx


def load_unity_docs(asset_path: Path, keep_doc: Optional[Callable[[str, str], bool]] = None) -> Dict[str, Tuple[str, Dict[str, Any]]]:
    """`{fileID: (classID, fields)}` of a Unity YAML asset (fields of the document's single top-level key).
    `keep_doc(classID, raw body)` skips the documents a caller does not need (scenes hold millions of lines)."""
    try:
        text = Path(asset_path).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return {}
    docs: Dict[str, Tuple[str, Dict[str, Any]]] = {}
    headers = list(_DOC_HEADER.finditer(text))
    for head_idx, head_match in enumerate(headers):
        body_end = headers[head_idx + 1].start() if head_idx + 1 < len(headers) else len(text)
        if keep_doc is not None and not keep_doc(head_match.group(1), text[head_match.end():body_end]):
            continue
        lines = _join_wrapped_lines(text[head_match.end():body_end])
        parsed, _unused = _parse_block(lines, 0, 0)
        if isinstance(parsed, dict) and parsed:
            fields = next(iter(parsed.values()))
            docs[head_match.group(2)] = (head_match.group(1), fields if isinstance(fields, dict) else {})
    return docs


def _ref_id(ref_val: Any) -> str:
    return str(ref_val.get("fileID", "0")) if isinstance(ref_val, dict) else "0"


def _ref_guid(ref_val: Any) -> str:
    return str(ref_val.get("guid", "")) if isinstance(ref_val, dict) else ""


def _as_list(raw_val: Any) -> List[Any]:
    return raw_val if isinstance(raw_val, list) else []


def _as_float(raw_val: Any, default: float = 0.0) -> float:
    try:
        return float(raw_val)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------------------------------- clips

def _eval_curve(keys: List[Dict[str, Any]], at_time: float) -> float:
    """Unity Hermite evaluation of an AnimationCurve (constant slopes = step)."""
    if not keys:
        return 0.0
    points = sorted(((_as_float(key.get("time")), _as_float(key.get("value")), _as_float(key.get("inSlope")), _as_float(key.get("outSlope"))) for key in keys), key=lambda pnt: pnt[0])
    if at_time <= points[0][0]:
        return points[0][1]
    if at_time >= points[-1][0]:
        return points[-1][1]
    for left_point, right_point in zip(points, points[1:]):
        if left_point[0] <= at_time <= right_point[0]:
            span = right_point[0] - left_point[0]
            if span <= 1e-9:
                return right_point[1]
            out_slope, in_slope = left_point[3], right_point[2]
            if abs(out_slope) == float("inf") or abs(in_slope) == float("inf"):
                return left_point[1]
            frac = (at_time - left_point[0]) / span
            frac2, frac3 = frac * frac, frac * frac * frac
            return ((2 * frac3 - 3 * frac2 + 1) * left_point[1] + (frac3 - 2 * frac2 + frac) * span * out_slope
                    + (-2 * frac3 + 3 * frac2) * right_point[1] + (frac3 - frac2) * span * in_slope)
    return points[-1][1]


def _clip_curves(clip_fields: Dict[str, Any]) -> Tuple[List[Tuple[str, str, List[Dict[str, Any]]]], float]:
    """`([(path, blendshape name, keys)], clip length)` of the SkinnedMeshRenderer blendshape curves."""
    curves = []
    for curve_entry in _as_list(clip_fields.get("m_FloatCurves")):
        if not isinstance(curve_entry, dict) or str(curve_entry.get("classID", "")) != str(SMR_CLASS_ID):
            continue
        attr_name = str(curve_entry.get("attribute", ""))
        if not attr_name.startswith("blendShape."):
            continue
        keys = _as_list((curve_entry.get("curve") or {}).get("m_Curve")) if isinstance(curve_entry.get("curve"), dict) else []
        curves.append((str(curve_entry.get("path", "")), attr_name[len("blendShape."):], [key for key in keys if isinstance(key, dict)]))
    settings = clip_fields.get("m_AnimationClipSettings") or {}
    stop_time = _as_float(settings.get("m_StopTime"), 0.0) if isinstance(settings, dict) else 0.0
    return curves, stop_time


# ---------------------------------------------------------------------------------------------------- controller

class _FxEvaluator:
    """Evaluates one controller's starting state; results are `{(mesh, shape): value}` per layer."""

    def __init__(self, ctrl_path: Path, params: Dict[str, float], resolve_guid: Callable[[str, Path], Optional[Path]]):
        self.ctrl_path = ctrl_path
        self.docs = load_unity_docs(ctrl_path)
        self.params = params
        self.resolve_guid = resolve_guid
        self.clip_cache: Dict[str, Tuple[List[Tuple[str, str, List[Dict[str, Any]]]], float]] = {}
        self.path_prefix = ""
        self.path_target: Callable[[str], Optional[str]] = lambda full_path: full_path.rsplit("/", 1)[-1]

    def controller_fields(self) -> Dict[str, Any]:
        return next((fields for cls_id, fields in self.docs.values() if cls_id == "91"), {})

    def _fields(self, file_id: str, cls_id: str = "") -> Dict[str, Any]:
        entry = self.docs.get(str(file_id))
        if entry is None or (cls_id and entry[0] != cls_id):
            return {}
        return entry[1]

    def _condition_holds(self, cond: Dict[str, Any]) -> bool:
        mode = int(_as_float(cond.get("m_ConditionMode"), 0))
        value = self.params.get(str(cond.get("m_ConditionEvent", "")), 0.0)
        threshold = _as_float(cond.get("m_EventTreshold"), 0.0)
        if mode == 1:
            return value != 0.0
        if mode == 2:
            return value == 0.0
        if mode == 3:
            return value > threshold
        if mode == 4:
            return value < threshold
        if mode == 6:
            return abs(value - threshold) < 1e-6
        if mode == 7:
            return abs(value - threshold) >= 1e-6
        return False

    def _transition_target(self, trans_id: str, allow_exit_time: bool) -> Optional[str]:
        trans = self._fields(trans_id)
        if not trans or str(trans.get("m_Mute", "0")) == "1":
            return None
        conds = [cond for cond in _as_list(trans.get("m_Conditions")) if isinstance(cond, dict)]
        if not conds and not (allow_exit_time and str(trans.get("m_HasExitTime", "0")) == "1"):
            return None
        if not all(self._condition_holds(cond) for cond in conds):
            return None
        dst_state = _ref_id(trans.get("m_DstState"))
        if dst_state != "0":
            return dst_state
        dst_machine = _ref_id(trans.get("m_DstStateMachine"))
        return self._enter_machine(dst_machine) if dst_machine != "0" else None

    def _enter_machine(self, machine_id: str, depth: int = 0) -> Optional[str]:
        machine = self._fields(machine_id, "1107")
        if not machine or depth > 8:
            return None
        for entry_ref in _as_list(machine.get("m_EntryTransitions")):
            target = self._transition_target(_ref_id(entry_ref), allow_exit_time=False)
            if target:
                return target
        default_id = _ref_id(machine.get("m_DefaultState"))
        if default_id != "0":
            return default_id
        for child in _as_list(machine.get("m_ChildStateMachines")):
            target = self._enter_machine(_ref_id((child or {}).get("m_StateMachine")), depth + 1) if isinstance(child, dict) else None
            if target:
                return target
        return None

    def _any_state_transitions(self, machine_id: str, depth: int = 0) -> List[str]:
        machine = self._fields(machine_id, "1107")
        if not machine or depth > 8:
            return []
        trans_ids = [_ref_id(ref) for ref in _as_list(machine.get("m_AnyStateTransitions"))]
        for child in _as_list(machine.get("m_ChildStateMachines")):
            if isinstance(child, dict):
                trans_ids += self._any_state_transitions(_ref_id(child.get("m_StateMachine")), depth + 1)
        return trans_ids

    def settle_layer_state(self, machine_id: str) -> Optional[str]:
        """The state a layer rests in after its first frames: entry, then Any State / own transitions that hold."""
        state_id = self._enter_machine(machine_id)
        any_ids = self._any_state_transitions(machine_id)
        visited = []
        for _hop in range(MAX_TRANSITION_HOPS):
            if state_id is None or state_id in visited:
                break
            visited.append(state_id)
            next_id = None
            for trans_id in any_ids:
                target = self._transition_target(trans_id, allow_exit_time=False)
                if target and target != state_id:
                    next_id = target
                    break
            if next_id is None:
                state = self._fields(state_id, "1102")
                for trans_ref in _as_list(state.get("m_Transitions")):
                    trans = self._fields(_ref_id(trans_ref))
                    if trans and str(trans.get("m_IsExit", "0")) == "1":
                        conds = [cond for cond in _as_list(trans.get("m_Conditions")) if isinstance(cond, dict)]
                        if conds and all(self._condition_holds(cond) for cond in conds):
                            next_id = self._enter_machine(machine_id)
                            break
                        continue
                    target = self._transition_target(_ref_id(trans_ref), allow_exit_time=True)
                    if target and target != state_id:
                        next_id = target
                        break
            if next_id is None:
                break
            state_id = next_id
        return state_id

    def _clip(self, guid: str) -> Tuple[List[Tuple[str, str, List[Dict[str, Any]]]], float]:
        if guid not in self.clip_cache:
            clip_path = self.resolve_guid(guid, self.ctrl_path)
            clip_docs = load_unity_docs(clip_path) if clip_path else {}
            clip_fields = next((fields for cls_id, fields in clip_docs.values() if cls_id == "74"), {})
            self.clip_cache[guid] = _clip_curves(clip_fields) if clip_fields else ([], 0.0)
        return self.clip_cache[guid]

    def eval_motion(self, motion_ref: Any, norm_time: float, weight: float, out: Dict[Tuple[str, str], List[float]], depth: int = 0) -> None:
        """Adds `weight * value` and `weight` per (mesh, shape) of the motion into `out`."""
        if weight <= 1e-6 or depth > 8 or not isinstance(motion_ref, dict):
            return
        guid, file_id = _ref_guid(motion_ref), _ref_id(motion_ref)
        if guid and guid != "0" * 32 and file_id == "7400000":
            curves, stop_time = self._clip(guid)
            at_time = max(0.0, min(1.0, norm_time)) * stop_time
            for path_text, shape_name, keys in curves:
                mesh_name = self.path_target("/".join(part for part in (self.path_prefix, path_text) if part))
                if not mesh_name:
                    continue
                slot = out.setdefault((mesh_name, shape_name), [0.0, 0.0])
                slot[0] += weight * _eval_curve(keys, at_time)
                slot[1] += weight
            return
        tree = self._fields(file_id, "206")
        if not tree:
            return
        children = [child for child in _as_list(tree.get("m_Childs")) if isinstance(child, dict)]
        for child, child_weight in zip(children, self._tree_weights(tree, children)):
            self.eval_motion(child.get("m_Motion"), norm_time, weight * child_weight, out, depth + 1)

    def _tree_weights(self, tree: Dict[str, Any], children: List[Dict[str, Any]]) -> List[float]:
        blend_type = int(_as_float(tree.get("m_BlendType"), 0))
        if not children:
            return []
        if blend_type == 4:
            return [self.params.get(str(child.get("m_DirectBlendParameter", "")), 0.0) for child in children]
        param_x = self.params.get(str(tree.get("m_BlendParameter", "")), 0.0)
        if blend_type == 0:
            thresholds = [_as_float(child.get("m_Threshold")) for child in children]
            order = sorted(range(len(children)), key=lambda idx: thresholds[idx])
            weights = [0.0] * len(children)
            if param_x <= thresholds[order[0]]:
                weights[order[0]] = 1.0
            elif param_x >= thresholds[order[-1]]:
                weights[order[-1]] = 1.0
            else:
                for left_idx, right_idx in zip(order, order[1:]):
                    left_thr, right_thr = thresholds[left_idx], thresholds[right_idx]
                    if left_thr <= param_x <= right_thr:
                        frac = 0.0 if right_thr - left_thr <= 1e-9 else (param_x - left_thr) / (right_thr - left_thr)
                        weights[left_idx], weights[right_idx] = 1.0 - frac, frac
                        break
            return weights
        param_y = self.params.get(str(tree.get("m_BlendParameterY", "")), 0.0)

        def _dist(child: Dict[str, Any]) -> float:
            pos = child.get("m_Position") or {}
            return (_as_float(pos.get("x")) - param_x) ** 2 + (_as_float(pos.get("y")) - param_y) ** 2

        nearest = min(range(len(children)), key=lambda idx: _dist(children[idx]))
        return [1.0 if idx == nearest else 0.0 for idx in range(len(children))]

    def layer_values(self) -> List[Tuple[float, bool, Dict[Tuple[str, str], List[float]], set]]:
        """Per layer: (weight, write defaults, {(mesh, shape): [sum, weight]}, keys the layer animates anywhere)."""
        ctrl = self.controller_fields()
        results = []
        for layer_idx, layer in enumerate(_as_list(ctrl.get("m_AnimatorLayers"))):
            if not isinstance(layer, dict):
                continue
            layer_weight = 1.0 if layer_idx == 0 else _as_float(layer.get("m_DefaultWeight"), 0.0)
            machine_id = _ref_id(layer.get("m_StateMachine"))
            if layer_weight <= 1e-6 or machine_id == "0":
                continue
            state_id = self.settle_layer_state(machine_id)
            state = self._fields(state_id or "", "1102")
            if not state:
                continue
            norm_time = 0.0
            if str(state.get("m_TimeParameterActive", "0")) == "1":
                norm_time = self.params.get(str(state.get("m_TimeParameter", "")), 0.0)
            values: Dict[Tuple[str, str], List[float]] = {}
            self.eval_motion(state.get("m_Motion"), norm_time, 1.0, values)
            results.append((layer_weight, str(state.get("m_WriteDefaultValues", "1")) == "1", values, self._layer_keys(machine_id)))
        return results

    def _layer_keys(self, machine_id: str, depth: int = 0) -> set:
        machine = self._fields(machine_id, "1107")
        keys: set = set()
        if not machine or depth > 8:
            return keys
        for child in _as_list(machine.get("m_ChildStates")):
            state = self._fields(_ref_id((child or {}).get("m_State")), "1102") if isinstance(child, dict) else {}
            probe: Dict[Tuple[str, str], List[float]] = {}
            self.eval_motion(state.get("m_Motion"), 0.0, 1.0, probe) if state else None
            keys.update(probe.keys())
        for child in _as_list(machine.get("m_ChildStateMachines")):
            if isinstance(child, dict):
                keys |= self._layer_keys(_ref_id(child.get("m_StateMachine")), depth + 1)
        return keys


# ---------------------------------------------------------------------------------------------------- scene side

class _AvatarPaths:
    """Paths of the avatar's scene objects, so a curve only lands where VRChat's animator would bind it."""

    def __init__(self) -> None:
        self.known_paths: set = set()
        self.closed_parents: Dict[str, set] = {}

    def target(self, full_path: str) -> Optional[str]:
        parent_path, _sep, leaf_name = full_path.rpartition("/")
        if full_path in self.known_paths or parent_path not in self.closed_parents:
            return leaf_name
        return leaf_name if leaf_name in self.closed_parents[parent_path] else None


def _collect_avatar_paths(docs: Dict[str, Tuple[str, Dict[str, Any]]], root_xform: str, names: Dict[str, str], resolve_name: Callable[[str], str]) -> Tuple[_AvatarPaths, Dict[str, str]]:
    """Every scene object under the root (inactive ones too); prefab instance children only count by name."""
    paths, path_of_obj = _AvatarPaths(), {}
    stack = [(root_xform, "")]
    while stack:
        xform_id, own_path = stack.pop()
        if own_path in paths.closed_parents and own_path:
            continue
        kid_names: set = set()
        for kid_ref in _as_list(docs.get(xform_id, ("", {}))[1].get("m_Children")):
            kid_id = _ref_id(kid_ref)
            kid_fields = docs.get(kid_id, ("", {}))[1]
            kid_obj = _ref_id(kid_fields.get("m_GameObject"))
            if kid_obj in names:
                kid_path = f"{own_path}/{names[kid_obj]}" if own_path else names[kid_obj]
                kid_names.add(names[kid_obj])
                paths.known_paths.add(kid_path)
                path_of_obj[kid_obj] = kid_path
                stack.append((kid_id, kid_path))
                continue
            inst_fields = docs.get(_ref_id(kid_fields.get("m_PrefabInstance")), ("", {}))[1]
            mods = (inst_fields.get("m_Modification") or {}) if isinstance(inst_fields.get("m_Modification"), dict) else {}
            kid_names.update(str(mod.get("value", "")) for mod in _as_list(mods.get("m_Modifications")) if isinstance(mod, dict) and mod.get("propertyPath") == "m_Name")
            kid_names.add(resolve_name(_ref_guid(inst_fields.get("m_SourcePrefab"))))
        paths.closed_parents[own_path] = kid_names
    return paths, path_of_obj


def _scene_animator_sources(
    scene_path: Path, avatar_name: str, resolve_name: Callable[[str], str] = lambda _guid: ""
) -> Tuple[List[str], List[str], List[Dict[str, Any]], List[str], _AvatarPaths]:
    """(FX controller guids in layer order, expression parameter asset guids, MA Parameters entries, curve path prefix per controller, avatar paths)."""
    docs = load_unity_docs(scene_path, lambda cls_id, body: cls_id in ("1", "4", "224", "1001") or (
        cls_id == "114" and ("baseAnimationLayers" in body or "layerType:" in body or "nameOrPrefix" in body)))
    names = {fid: str(fields.get("m_Name", "")).strip() for fid, (cls_id, fields) in docs.items() if cls_id == "1"}
    root_obj = next((fid for fid, name in names.items() if name == avatar_name.strip()), "")
    if not root_obj:
        return [], [], [], [], _AvatarPaths()
    obj_of_xform = {fid: _ref_id(fields.get("m_GameObject")) for fid, (cls_id, fields) in docs.items() if cls_id in ("4", "224")}
    xform_of_obj = {obj_id: xform_id for xform_id, obj_id in obj_of_xform.items()}
    children = {xform_id: [_ref_id(ref) for ref in _as_list(fields.get("m_Children"))] for xform_id, (cls_id, fields) in docs.items() if cls_id in ("4", "224")}
    subtree, stack = [], [xform_of_obj.get(root_obj, "")]
    while stack:
        xform_id = stack.pop()
        if not xform_id or xform_id in subtree:
            continue
        obj_id = obj_of_xform.get(xform_id, "")
        if obj_id and obj_id != root_obj and docs.get(obj_id, ("", {}))[1].get("m_IsActive", "1") == "0":
            continue
        subtree.append(xform_id)
        stack.extend(reversed(children.get(xform_id, [])))
    obj_order = {obj_of_xform.get(xform_id, ""): idx for idx, xform_id in enumerate(subtree)}
    avatar_paths, path_of_obj = _collect_avatar_paths(docs, xform_of_obj.get(root_obj, ""), names, resolve_name)
    ctrl_guids: List[str] = []
    prefixes: List[str] = []
    param_guids: List[str] = []
    merges: List[Tuple[int, int, str, str]] = []
    ma_params: List[Dict[str, Any]] = []
    for fid, (cls_id, fields) in docs.items():
        if cls_id != "114" or str(fields.get("m_Enabled", "1")) == "0":
            continue
        obj_id = _ref_id(fields.get("m_GameObject"))
        if obj_id not in obj_order:
            continue
        if obj_id == root_obj and "baseAnimationLayers" in fields:
            for layer in _as_list(fields.get("baseAnimationLayers")):
                if isinstance(layer, dict) and int(_as_float(layer.get("type"), -1)) == DESCRIPTOR_FX_TYPE and str(fields.get("customizeAnimationLayers", "1")) == "1":
                    guid = _ref_guid(layer.get("animatorController"))
                    if guid and str(layer.get("isDefault", "0")) != "1":
                        ctrl_guids.insert(0, guid)
                        prefixes.insert(0, "")
            if _ref_guid(fields.get("expressionParameters")):
                param_guids.append(_ref_guid(fields.get("expressionParameters")))
        elif str(fields.get("layerType", "")) == MERGE_ANIMATOR_FX_TYPE and _ref_guid(fields.get("animator")):
            root_ref = fields.get("relativePathRoot") if isinstance(fields.get("relativePathRoot"), dict) else {}
            prefix = "" if str(fields.get("pathMode", "0")) == "1" else str(root_ref.get("referencePath", "") or path_of_obj.get(obj_id, ""))
            merges.append((int(_as_float(fields.get("layerPriority"), 0)), obj_order[obj_id], _ref_guid(fields.get("animator")), prefix))
        elif isinstance(fields.get("parameters"), list) and any(isinstance(item, dict) and "nameOrPrefix" in item for item in fields["parameters"]):
            ma_params.extend(item for item in fields["parameters"] if isinstance(item, dict))
    ctrl_guids += [guid for _prio, _order, guid, _prefix in sorted(merges)]
    prefixes += [prefix for _prio, _order, _guid, prefix in sorted(merges)]
    return ctrl_guids, param_guids, ma_params, prefixes, avatar_paths


def _default_params(param_assets: List[Path], ma_params: List[Dict[str, Any]]) -> Dict[str, float]:
    params = dict(_BUILTIN_PARAMS)
    for asset_path in param_assets:
        for _fid, (cls_id, fields) in load_unity_docs(asset_path).items():
            for item in _as_list(fields.get("parameters")):
                if isinstance(item, dict) and item.get("name"):
                    params[str(item["name"])] = _as_float(item.get("defaultValue"), 0.0)
    for item in ma_params:
        if str(item.get("hasExplicitDefaultValue", "0")) == "1" and not str(item.get("remapTo", "") or "") and str(item.get("isPrefix", "0")) != "1":
            params[str(item.get("nameOrPrefix", ""))] = _as_float(item.get("defaultValue"), 0.0)
    return params


_GUID_INDEX_CACHE: Dict[str, Dict[str, Path]] = {}
_INDEXED_SUFFIXES = (".anim.meta", ".controller.meta", ".asset.meta", ".overrideController.meta", ".prefab.meta")


def _read_guid_from_meta_file(meta_path_str: str) -> Optional[Tuple[str, Path]]:
    try:
        with open(meta_path_str, "r", encoding="utf-8", errors="ignore") as meta_handle:
            head_text = meta_handle.read(400)
    except OSError:
        return None
    guid_match = re.search(r"^guid:\s*([0-9a-f]{32})", head_text, re.M)
    if not guid_match:
        return None
    meta_path = Path(meta_path_str)
    return guid_match.group(1), meta_path.with_suffix("")


def _collect_filtered_metas_in_dir(scan_root_str: str, lower_suffixes: Tuple[str, ...]) -> List[str]:
    import os

    matched_paths: List[str] = []
    for dir_path, dir_names, file_names in os.walk(scan_root_str):
        dir_names[:] = [folder_name for folder_name in dir_names if folder_name not in (".git", "__pycache__")]
        for file_name in file_names:
            if file_name.lower().endswith(lower_suffixes):
                matched_paths.append(os.path.join(dir_path, file_name))
    return matched_paths


def make_guid_resolver(
    scene_path: Path,
    extra_suffixes: Tuple[str, ...] = (),
    include_packages: bool = False,
) -> Callable[[str, Path], Optional[Path]]:
    """GUID -> path over the animation assets of the scene's `Assets` folder (and optionally sibling `Packages`)."""
    import concurrent.futures

    assets_dir = next((folder for folder in Path(scene_path).resolve().parents if folder.name.lower() == "assets"), Path(scene_path).parent)
    lower_suffixes = tuple(sorted({suf.lower() for suf in (_INDEXED_SUFFIXES + tuple(extra_suffixes))}))
    cache_key = f"{str(assets_dir).lower()}|{int(bool(include_packages))}|{','.join(lower_suffixes)}"
    if cache_key not in _GUID_INDEX_CACHE:
        guid_map: Dict[str, Path] = {}
        scan_roots = [assets_dir]
        if include_packages:
            packages_dir = assets_dir.parent / "Packages"
            if packages_dir.is_dir():
                scan_roots.append(packages_dir)

        hair_bake_cache: Dict[str, Dict[str, Path]] = {}
        hair_bake_complete: Dict[str, bool] = {}
        try:
            import unity_hair_bake_layer as hair_bake_mod

            hair_bake_cache = getattr(hair_bake_mod, "_GUID_CACHE_BY_ROOT", {}) or {}
            hair_bake_complete = getattr(hair_bake_mod, "_GUID_CACHE_COMPLETE_BY_ROOT", {}) or {}
        except Exception:
            hair_bake_cache = {}
            hair_bake_complete = {}

        uncached_roots: List[Path] = []
        for scan_root in scan_roots:
            resolved_root_key = str(scan_root.resolve())
            shared_map = hair_bake_cache.get(resolved_root_key)
            if shared_map and hair_bake_complete.get(resolved_root_key, False):
                asset_suffixes = tuple(suf[:-5] for suf in lower_suffixes if suf.endswith(".meta"))
                for guid_val, asset_path in shared_map.items():
                    if str(asset_path).lower().endswith(asset_suffixes):
                        guid_map[guid_val] = asset_path
            else:
                uncached_roots.append(scan_root)

        meta_paths: List[str] = []
        for scan_root in uncached_roots:
            try:
                top_entries = list(scan_root.iterdir())
            except OSError:
                top_entries = []
            top_subdirs = [
                str(entry)
                for entry in top_entries
                if entry.is_dir() and entry.name not in (".git", "__pycache__")
            ]
            for entry in top_entries:
                if entry.is_file() and entry.name.lower().endswith(lower_suffixes):
                    meta_paths.append(str(entry))
            if len(top_subdirs) > 2:
                walk_workers = min(4, len(top_subdirs))
                with concurrent.futures.ThreadPoolExecutor(max_workers=walk_workers) as walk_pool:
                    for branch_paths in walk_pool.map(
                        lambda sub_dir: _collect_filtered_metas_in_dir(sub_dir, lower_suffixes),
                        top_subdirs,
                    ):
                        meta_paths.extend(branch_paths)
            else:
                for sub_dir in top_subdirs:
                    meta_paths.extend(_collect_filtered_metas_in_dir(sub_dir, lower_suffixes))

        if len(meta_paths) >= 64:
            read_workers = min(4, max(2, len(meta_paths) // 64))
            with concurrent.futures.ThreadPoolExecutor(max_workers=read_workers) as read_pool:
                for pair_item in read_pool.map(_read_guid_from_meta_file, meta_paths, chunksize=64):
                    if pair_item is not None:
                        guid_map[pair_item[0]] = pair_item[1]
        else:
            for meta_path_str in meta_paths:
                pair_item = _read_guid_from_meta_file(meta_path_str)
                if pair_item is not None:
                    guid_map[pair_item[0]] = pair_item[1]

        _GUID_INDEX_CACHE[cache_key] = guid_map
    guid_map = _GUID_INDEX_CACHE[cache_key]
    return lambda guid, _anchor: guid_map.get(str(guid).lower())


def bake_animator_default_blendshapes(
    scene_path: Path,
    avatar_name: str,
    mesh_weights: Dict[str, Dict[str, float]],
    resolve_guid: Optional[Callable[[str, Path], Optional[Path]]] = None,
) -> List[str]:
    """Overrides `mesh_weights` (`{mesh: {shape: 0..1}}`) with the FX starting state. Returns change notes."""
    resolve_guid = resolve_guid or make_guid_resolver(Path(scene_path))
    def _asset_stem(guid: str) -> str:
        asset_path = resolve_guid(guid, Path(scene_path)) if guid else None
        return asset_path.stem if asset_path else ""

    ctrl_guids, param_guids, ma_params, prefixes, avatar_paths = _scene_animator_sources(Path(scene_path), avatar_name, _asset_stem)
    if not ctrl_guids:
        return []
    param_paths = [path for path in (resolve_guid(guid, Path(scene_path)) for guid in param_guids) if path]
    evaluators = []
    for guid, prefix in zip(ctrl_guids, prefixes):
        ctrl_path = resolve_guid(guid, Path(scene_path))
        if ctrl_path:
            evaluator = _FxEvaluator(ctrl_path, {}, resolve_guid)
            evaluator.path_prefix, evaluator.path_target = prefix, avatar_paths.target
            evaluators.append(evaluator)
    params: Dict[str, float] = {}
    for evaluator in evaluators:
        for item in _as_list(evaluator.controller_fields().get("m_AnimatorParameters")):
            if isinstance(item, dict) and item.get("m_Name"):
                kind = int(_as_float(item.get("m_Type"), 1))
                default_val = item.get("m_DefaultFloat") if kind == 1 else (item.get("m_DefaultInt") if kind == 3 else item.get("m_DefaultBool"))
                params.setdefault(str(item["m_Name"]), _as_float(default_val, 0.0))
    params.update(_default_params(param_paths, ma_params))
    lower_meshes = {name.lower(): name for name in mesh_weights}
    scene_vals = {(mesh, shape.lower()): val for mesh, shapes in mesh_weights.items() for shape, val in shapes.items()}
    current: Dict[Tuple[str, str], float] = {}
    for evaluator in evaluators:
        evaluator.params = params
        for layer_weight, write_defaults, values, layer_keys in evaluator.layer_values():
            for key in layer_keys:
                if write_defaults and key not in values:
                    current.pop(key, None)
            for key, (val_sum, weight_sum) in values.items():
                mesh_name = lower_meshes.get(key[0].lower(), key[0])
                base_val = current.get(key, scene_vals.get((mesh_name, key[1].lower()), 0.0) * 100.0)
                layer_val = val_sum + (1.0 - min(1.0, weight_sum)) * base_val
                current[key] = base_val + (layer_val - base_val) * layer_weight
    notes = []
    for (mesh_key, shape_name), value in sorted(current.items()):
        mesh_name = lower_meshes.get(mesh_key.lower(), mesh_key)
        shapes = mesh_weights.setdefault(mesh_name, {})
        shape_key = next((name for name in shapes if name.lower() == shape_name.lower()), shape_name)
        new_val = max(0.0, min(1.0, value / 100.0))
        old_val = shapes.get(shape_key)
        if old_val is None or abs(old_val - new_val) > 1e-4:
            notes.append(f"{mesh_name}.{shape_key} {old_val if old_val is not None else '-'} -> {round(new_val, 4)}")
        shapes[shape_key] = new_val
    return notes
