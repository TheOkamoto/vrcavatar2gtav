#!/usr/bin/env python3
"""
u2r_ndmf_dependencies.py
========================
NDMF and Modular Avatar must be installed in the Unity project, as a package (Packages folder) or as loose files
(Assets folder); either place works. Without them the bake and the Modular Avatar plan cannot run.

An avatar that comes inside any compressed file (.zip, .7z, .rar, .unitypackage, ...) is the avatar as it was
shipped, with no Modular Avatar or NDMF step to run, so nothing is required for it.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

REQUIRED_PACKAGES = ("nadena.dev.ndmf", "nadena.dev.modular-avatar")
LOOSE_SOURCE_SUFFIXES = (".unity", ".prefab")
LOCATION_PACKAGES = "packages"
LOCATION_ASSETS = "assets"
_ASSETS_SEARCH_DEPTH = 4
_SKIPPED_ASSET_DIRS = {".git", "node_modules", "__pycache__"}
_MESSAGES = {
    "en": (
        "NDMF and Modular Avatar are required but not installed in the Unity project '{project}'. Missing: {missing}. "
        "Install them in the Packages folder (VRChat Creator Companion) or the Assets folder, then build again."
    ),
    "pt": (
        "NDMF e Modular Avatar são necessários, mas não estão instalados no projeto Unity '{project}'. Faltando: {missing}. "
        "Instale na pasta Packages (VRChat Creator Companion) ou na pasta Assets e gere de novo."
    ),
    "ja": (
        "NDMF と Modular Avatar が必要ですが、Unity プロジェクト '{project}' にインストールされていません。不足: {missing}。"
        "Packages フォルダ (VRChat Creator Companion) または Assets フォルダに入れてから再ビルドしてください。"
    ),
}


class U2RDependencyError(RuntimeError):
    """NDMF or Modular Avatar is missing from the Unity project."""


def is_loose_source(source_path: Any) -> bool:
    """
    True for a scene, a prefab or a project folder, where Modular Avatar and NDMF do their work.
    Every other single file is some kind of compressed or packed avatar and needs neither.
    """
    path = Path(str(source_path))
    if path.is_dir():
        return True
    return path.suffix.lower() in LOOSE_SOURCE_SUFFIXES


def _manifest_names(manifest_path: Path, keys: tuple) -> set:
    try:
        data: Dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return set()
    names: set = set()
    for key in keys:
        section = data.get(key)
        if isinstance(section, dict):
            names.update(str(name) for name in section)
    return names


def _in_packages(project_root: Path, package_name: str) -> bool:
    packages_dir = project_root / "Packages"
    if (packages_dir / package_name).is_dir():
        return True
    if package_name in _manifest_names(packages_dir / "manifest.json", ("dependencies",)):
        return True
    if package_name in _manifest_names(packages_dir / "vpm-manifest.json", ("locked",)):
        return True
    cache_dir = project_root / "Library" / "PackageCache"
    return cache_dir.is_dir() and any(cache_dir.glob(package_name + "@*"))


def _in_assets(project_root: Path, package_name: str) -> bool:
    assets_dir = project_root / "Assets"
    if not assets_dir.is_dir():
        return False
    pending = [(assets_dir, 0)]
    while pending:
        folder, depth = pending.pop()
        manifest = folder / "package.json"
        if manifest.is_file() and _package_json_name(manifest) == package_name:
            return True
        if depth >= _ASSETS_SEARCH_DEPTH:
            continue
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for entry in entries:
            if not entry.is_dir(follow_symlinks=False) or entry.name in _SKIPPED_ASSET_DIRS:
                continue
            if entry.name == package_name:
                return True
            pending.append((Path(entry.path), depth + 1))
    return False


def _package_json_name(manifest: Path) -> str:
    try:
        return str(json.loads(manifest.read_text(encoding="utf-8-sig")).get("name", ""))
    except (OSError, ValueError, AttributeError):
        return ""


def locate_package(project_root: Path, package_name: str) -> str:
    """'packages', 'assets' or '' (not installed); the Packages folder is looked at first."""
    project_root = Path(project_root)
    if _in_packages(project_root, package_name):
        return LOCATION_PACKAGES
    if _in_assets(project_root, package_name):
        return LOCATION_ASSETS
    return ""


def missing_packages(project_root: Path) -> List[str]:
    return [name for name in REQUIRED_PACKAGES if not locate_package(project_root, name)]


def require_dependencies(
    source_path: Any,
    project_root: Optional[Path],
    lang: str = "en",
) -> None:
    """Raise `U2RDependencyError` when a loose scene/prefab/project source lacks NDMF or Modular Avatar."""
    if project_root is None or not is_loose_source(source_path):
        return
    missing = missing_packages(Path(project_root))
    if not missing:
        return
    template = _MESSAGES.get(str(lang or "en").lower()[:2], _MESSAGES["en"])
    raise U2RDependencyError(template.format(project=Path(project_root).name or str(project_root), missing=", ".join(missing)))
