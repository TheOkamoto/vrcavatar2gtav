#!/usr/bin/env python3
"""
u2r_dynamic_bone_check.py
=========================
Refuses avatars that still use the Dynamic Bone asset. VRChat deprecated it in
favour of PhysBones, and PhysBones are the only bone physics this toolchain
ports, so such an avatar must not be built into the game.
"""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

_MODULE_DIR = Path(__file__).resolve().parent
for _path_entry in (_MODULE_DIR, _MODULE_DIR / "animator"):
    if str(_path_entry) not in sys.path:
        sys.path.insert(0, str(_path_entry))

import animator_manifest_layer as scene_layer
import fx_default_layer as base_yaml

# Serialized fields of the DynamicBone component; they identify it even when the script itself is missing.
_DYNAMIC_BONE_FIELDS = ("m_Damping", "m_Elasticity", "m_Inert")
_LISTED_OBJECTS_MAX = 8
_MESSAGES = {
    "en": (
        "Dynamic Bone is not supported. '{avatar}' still uses it on: {objects}. VRChat deprecated this asset; "
        "replace it with VRC PhysBones (VRChat SDK > Utilities > Convert DynamicBones To PhysBones) and build again."
    ),
    "pt": (
        "Dynamic Bone não é suportado. '{avatar}' ainda usa em: {objects}. O VRChat descontinuou esse asset; "
        "troque por VRC PhysBones (VRChat SDK > Utilities > Convert DynamicBones To PhysBones) e gere de novo."
    ),
    "ja": (
        "Dynamic Bone には対応していません。'{avatar}' の次のオブジェクトで使われています: {objects}。"
        "VRChat では非推奨のため、VRC PhysBones に置き換えてから再ビルドしてください "
        "(VRChat SDK > Utilities > Convert DynamicBones To PhysBones)。"
    ),
}


class U2RDynamicBoneError(RuntimeError):
    """The selected avatar uses the unsupported Dynamic Bone asset."""


def _avatar_tree(builder: Any, source_path: Path, avatar_name: str) -> Optional[Any]:
    root_node = builder.build_avatar_tree(avatar_name) or builder.build_avatar_tree("")
    if root_node is not None or source_path.suffix.lower() != ".prefab":
        return root_node
    # A prefab variant has no transform of its own: its root is the instance of the base prefab.
    docs: Dict[str, Any] = builder._get_docs(source_path)
    struct_info = builder._index_doc_structure(docs, source_path)
    for inst_fid, inst_fields in struct_info["prefab_insts_by_father"].get("0", []):
        return builder._expand_prefab_instance(source_path, struct_info, inst_fid, inst_fields, "", is_avatar_root=True)
    return None


def find_dynamic_bone_objects(source_path: Path, avatar_name: str = "") -> List[str]:
    """Hierarchy paths of the avatar objects that carry a DynamicBone component (EditorOnly objects excluded)."""
    source_path = Path(source_path)
    if source_path.suffix.lower() not in (".unity", ".prefab") or not source_path.is_file():
        return []
    resolver = base_yaml.make_guid_resolver(source_path, include_packages=True)
    builder = scene_layer._SceneTreeBuilder(source_path, resolver, include_inactive_ma=True)
    root_node = _avatar_tree(builder, source_path, avatar_name)
    if root_node is None:
        return []
    return [
        node.path or node.name
        for node in scene_layer._iter_nodes_preorder(root_node)
        if any(all(key in fields for key in _DYNAMIC_BONE_FIELDS) for _comp_fid, fields in node.components)
    ]


def refuse_dynamic_bones(source_path: Path, avatar_name: str = "", lang: str = "en") -> None:
    """Raise `U2RDynamicBoneError` when the selected avatar uses Dynamic Bone."""
    found = find_dynamic_bone_objects(source_path, avatar_name)
    if not found:
        return
    listed = ", ".join(found[:_LISTED_OBJECTS_MAX])
    if len(found) > _LISTED_OBJECTS_MAX:
        listed += f" (+{len(found) - _LISTED_OBJECTS_MAX})"
    template = _MESSAGES.get(str(lang or "en").lower()[:2], _MESSAGES["en"])
    raise U2RDynamicBoneError(template.format(avatar=avatar_name or Path(source_path).stem, objects=listed))
