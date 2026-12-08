#!/usr/bin/env python3
"""
ndmf_bake_layer.py
==================
Consumes the "NDMF bake" the Unity exporter writes (`Vrc2GtavNdmfBake`): the avatar is run through NDMF on a clone, so
the controllers, Expressions Menu and Expression Parameters of every NDMF plugin (Modular Avatar, lilycalInventory,
VRCFury hooks, ...) are already merged into plain assets. Reading those assets replaces re-implementing each plugin.

Bake JSON (all paths relative to the Unity project root, or absolute):
  {"schema": 1, "avatar": "...", "slot_keys": ["fx", ...], "slot_paths": ["Packages/...asset", ...],
   "expressions_menu": "...", "expression_parameters": "...", "stripped_optimizer_components": 0, "error": "",
   "audio_sources": [...], "audio_files": [...],   (audio: see animator_audio_layer.py)
   "pose_file": "..._poses.u2rp"}                  (Action clips as Unity played them: animator_pose_layer.py)
"""

from __future__ import annotations

import functools
import json
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional

import animator_audio_layer

BAKE_OVERRIDE_KEY = "ndmf_bake"
SLOT_KEYS = ("fx", "gesture", "action", "base", "additive")
SPLIT_MIN_BYTES = 8 * 1024 * 1024  # smaller controllers are parsed whole; bigger ones have their clips split off
_DOC_HEADER = re.compile(r"^--- !u!(\d+) &(-?\d+)")


def clips_dir_for(core_path: Path) -> Path:
    """Folder holding the clip documents split off a baked controller (`<name>.clips/<fileID>.anim`)."""
    return core_path.with_suffix(".clips")


def local_clip_file(ctrl_path: Path, file_id: str) -> Optional[Path]:
    """Split-off clip document of `ctrl_path` for the local reference `file_id`, when the controller was split."""
    clips_dir = clips_dir_for(Path(ctrl_path))
    name = f"{file_id}.anim"
    return clips_dir / name if name in _split_clip_names(str(clips_dir)) else None


@functools.lru_cache(maxsize=64)
def _split_clip_names(clips_dir: str) -> frozenset:
    """Names in a split-clips folder, listed once: the extractor asks for every local motion reference."""
    try:
        return frozenset(os.listdir(clips_dir))
    except OSError:
        return frozenset()


def split_clip_documents(asset_path: Path) -> Path:
    """Stream a huge baked controller into a light `.core` asset plus one `.anim` file per AnimationClip document.

    The whole file would not fit in memory as parsed YAML (a baked action layer holds hundreds of MB of dance curves);
    the clip documents are parsed one at a time on demand instead, exactly like ordinary `.anim` assets.
    """
    source = Path(asset_path)
    core_path = source.with_name(source.stem + ".core" + source.suffix)
    clip_dir = clips_dir_for(core_path)
    if core_path.is_file() and clip_dir.is_dir() and core_path.stat().st_mtime >= source.stat().st_mtime:
        return core_path
    clip_dir.mkdir(parents=True, exist_ok=True)
    preamble_lines: List[str] = []
    clip_out = None
    with open(source, "r", encoding="utf-8", newline="") as src, open(core_path, "w", encoding="utf-8", newline="") as core_out:
        out = core_out
        for line in src:
            if line.startswith("--- !u!"):
                if clip_out is not None:
                    clip_out.close()
                    clip_out = None
                header = _DOC_HEADER.match(line)
                if header and header.group(1) == "74":
                    clip_out = open(clip_dir / f"{header.group(2)}.anim", "w", encoding="utf-8", newline="")
                    clip_out.write("".join(preamble_lines))
                    out = clip_out
                else:
                    out = core_out
            elif line.startswith(("%YAML", "%TAG")) and len(preamble_lines) < 2:
                preamble_lines.append(line)
            out.write(line)
    if clip_out is not None:
        clip_out.close()
    _split_clip_names.cache_clear()
    return core_path


def _resolve_asset(raw_path: Any, project_root: Path) -> Optional[Path]:
    text = str(raw_path or "").strip()
    if not text:
        return None
    candidate = Path(text)
    if not candidate.is_absolute():
        candidate = project_root / candidate
    return candidate if candidate.is_file() else None


def load_bake_info(
    bake_path: Optional[Path],
    project_root: Path,
    warnings: Optional[List[str]] = None,
) -> Optional[Dict[str, Any]]:
    """Return `{"overrides": {slot|expressions_menu|expression_parameters: Path}, ...}`, or None when the bake is unusable.

    A missing/failed bake is never fatal: the caller falls back to the offline Modular Avatar emulation.
    """
    notes = warnings if warnings is not None else []
    if bake_path is None or not str(bake_path).strip():
        return None
    bake_file = Path(bake_path)
    if not bake_file.is_file():
        notes.append(f"NDMF bake file not found: {bake_file}")
        return None
    try:
        data = json.loads(bake_file.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        notes.append(f"NDMF bake file unreadable ({exc}): {bake_file}")
        return None
    if not isinstance(data, dict) or str(data.get("error", "") or "").strip():
        notes.append(f"NDMF bake reported an error: {data.get('error', '') if isinstance(data, dict) else 'invalid'}")
        return None

    overrides: Dict[str, Path] = {}
    slot_keys = data.get("slot_keys") or []
    slot_paths = data.get("slot_paths") or []
    for slot_key, slot_path in zip(slot_keys, slot_paths):
        slot_name = str(slot_key or "").strip().lower()
        resolved = _resolve_asset(slot_path, project_root)
        if slot_name in SLOT_KEYS and resolved is not None:
            overrides[slot_name] = split_clip_documents(resolved) if resolved.stat().st_size >= SPLIT_MIN_BYTES else resolved
        elif slot_name in SLOT_KEYS:
            notes.append(f"NDMF bake controller missing on disk for slot '{slot_name}': {slot_path}")
    for json_key, override_key in (
        ("expressions_menu", "expressions_menu"),
        ("expression_parameters", "expression_parameters"),
    ):
        resolved = _resolve_asset(data.get(json_key), project_root)
        if resolved is not None:
            overrides[override_key] = resolved
    if not overrides:
        notes.append("NDMF bake produced no usable controllers, menu or parameters")
        return None
    return {
        "avatar": str(data.get("avatar", "") or ""),
        "audio": animator_audio_layer.resolve_bake_audio(data, project_root, notes),
        "overrides": overrides,
        "poses": str(_resolve_asset(data.get("pose_file"), project_root) or ""),
        "stripped_optimizer_components": int(data.get("stripped_optimizer_components", 0) or 0),
    }
