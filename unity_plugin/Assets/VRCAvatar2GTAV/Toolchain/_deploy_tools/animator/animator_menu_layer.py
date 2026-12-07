#!/usr/bin/env python3
"""
animator_menu_layer.py
======================
Offline VRChat `VRCExpressionsMenu` + Modular Avatar (`MA Menu Installer`,
`MA Menu Item`, `MA Menu Group`, `MA Menu Install Target`) graph builder and
8-sector GTA Weapon Wheel paginator (`7 + More`).
"""

from __future__ import annotations

from pathlib import Path
import shutil
import sys
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

MODULE_DIR = Path(__file__).resolve().parent
COMMON_TOOLS_DIR = MODULE_DIR.parent
for _path_entry in (MODULE_DIR, COMMON_TOOLS_DIR):
    if str(_path_entry) not in sys.path:
        sys.path.insert(0, str(_path_entry))

import animator_controller_layer as ctrl_layer
import fx_default_layer as base_yaml


MAX_WHEEL_SECTORS = 8
MAX_MENU_DEPTH = 16
MAX_ICON_SIZE = 256
MAIN_ASSET_FILE_ID = "11400000"  # fileID of the main object of a Unity `.asset` (sub-assets use other ids)

# Modular Avatar menu script GUIDs verified from Packages/nadena.dev.modular-avatar/Runtime/
MA_MENU_INSTALLER_GUID = "7ef83cb0c23d4d7c9d41021e544a1978"
MA_MENU_ITEM_GUID = "3b29d45007c5493d926d2cd45a489529"
MA_MENU_GROUP_GUID = "97e46a47dd8a425eb4ce9411defe313d"
MA_MENU_INSTALL_TARGET_GUID = "1fad1419b52a42ae89b0df52eb861e47"

MENU_CONTROL_TYPES: Dict[int, str] = {
    101: "button",
    102: "toggle",
    103: "sub_menu",
    201: "two_axis_puppet",
    202: "four_axis_puppet",
    203: "radial_puppet",
}

MENU_MAX_SUBPARAMS: Dict[int, int] = {
    101: 0,
    102: 0,
    103: 0,
    201: 2,
    202: 4,
    203: 1,
}


def is_enabled_component(comp_fields: Dict[str, Any]) -> bool:
    """Return True when a MonoBehaviour has `m_Enabled != 0`."""
    return str(comp_fields.get("m_Enabled", "1")) != "0"


def is_ma_menu_installer(comp_fields: Dict[str, Any]) -> bool:
    """Return True when `comp_fields` represents a `ModularAvatarMenuInstaller`."""
    script_guid = base_yaml._ref_guid(comp_fields.get("m_Script")).lower()
    return script_guid == MA_MENU_INSTALLER_GUID or (
        "menuToAppend" in comp_fields or "installTargetMenu" in comp_fields
    )


def is_ma_menu_item(comp_fields: Dict[str, Any]) -> bool:
    """Return True when `comp_fields` represents a `ModularAvatarMenuItem`."""
    script_guid = base_yaml._ref_guid(comp_fields.get("m_Script")).lower()
    return script_guid == MA_MENU_ITEM_GUID or (
        "MenuSource" in comp_fields and "Control" in comp_fields
    )


def is_ma_menu_group(comp_fields: Dict[str, Any]) -> bool:
    """Return True when `comp_fields` represents a `ModularAvatarMenuGroup`."""
    script_guid = base_yaml._ref_guid(comp_fields.get("m_Script")).lower()
    return script_guid == MA_MENU_GROUP_GUID


def is_ma_menu_install_target(comp_fields: Dict[str, Any]) -> bool:
    """Return True when `comp_fields` represents a `ModularAvatarMenuInstallTarget`."""
    script_guid = base_yaml._ref_guid(comp_fields.get("m_Script")).lower()
    return script_guid == MA_MENU_INSTALL_TARGET_GUID


def export_icon_asset(
    icon_path: Optional[Path],
    icon_guid: str,
    icons_output_dir: Optional[Path],
    exported_cache: Dict[str, str],
) -> str:
    """Optionally export a menu icon to `icons_output_dir` (<= 256x256 PNG) and return its relative path."""
    if not icons_output_dir or not icon_path or not icon_path.is_file() or not icon_guid:
        return ""
    norm_guid = icon_guid.lower()
    if norm_guid in exported_cache:
        return exported_cache[norm_guid]
    icons_output_dir.mkdir(parents=True, exist_ok=True)
    out_name = f"icon_{norm_guid[:12]}.png"
    out_file = icons_output_dir / out_name
    try:
        from PIL import Image

        with Image.open(icon_path) as img_obj:
            rgba_img = img_obj.convert("RGBA")
            if rgba_img.width > MAX_ICON_SIZE or rgba_img.height > MAX_ICON_SIZE:
                rgba_img.thumbnail((MAX_ICON_SIZE, MAX_ICON_SIZE))
            rgba_img.save(out_file, format="PNG")
        exported_cache[norm_guid] = f"icons/{out_name}"
        return exported_cache[norm_guid]
    except Exception:
        if icon_path.suffix.lower() == ".png":
            shutil.copy2(icon_path, out_file)
            exported_cache[norm_guid] = f"icons/{out_name}"
            return exported_cache[norm_guid]
        exported_cache[norm_guid] = ""
        return ""


class MenuGraphBuilder:
    """Builds the merged VRCExpressionsMenu + Modular Avatar menu graph paginated to 8 sectors."""

    def __init__(
        self,
        root_node: Any,
        ordered_nodes: Sequence[Any],
        node_by_doc_obj: Dict[Tuple[str, str], Any],
        root_menu_guid: str,
        resolve_guid: Callable[[str, Path], Optional[Path]],
        project_root: Path,
        icons_output_dir: Optional[Path] = None,
        warnings: Optional[List[str]] = None,
        root_menu_path_override: Optional[Path] = None,
    ) -> None:
        self.root_node = root_node
        self.ordered_nodes = ordered_nodes
        self.node_by_doc_obj = node_by_doc_obj
        self.root_menu_guid = root_menu_guid.lower() if root_menu_guid else ""
        self.root_menu_path_override = Path(root_menu_path_override) if root_menu_path_override else None
        self.resolve_guid = resolve_guid
        self.project_root = project_root
        self.icons_output_dir = icons_output_dir
        self.warnings = warnings if warnings is not None else []
        self.exported_icons: Dict[str, str] = {}
        self.menu_docs_cache: Dict[str, Dict[str, Dict[str, Any]]] = {}
        self.menu_nodes: Dict[str, Dict[str, Any]] = {}
        self.implicit_menu_params: Dict[str, Dict[str, Any]] = {}
        self.auto_value_alloc: Dict[str, int] = {}
        self.node_seq = 0
        self.installer_count = 0
        self.menu_item_count = 0
        self.menu_group_count = 0
        self.installers_by_target: Dict[Tuple[str, str], List[Tuple[Any, Dict[str, Any]]]] = {}
        self._index_ma_menu_components()

    def _index_ma_menu_components(self) -> None:
        targeted_installer_fids: Set[str] = set()
        for node in self.ordered_nodes:
            for _comp_fid, comp_fields in node.components:
                if is_enabled_component(comp_fields) and is_ma_menu_install_target(comp_fields):
                    inst_ref_fid = base_yaml._ref_id(comp_fields.get("installer"))
                    if inst_ref_fid != "0":
                        targeted_installer_fids.add(inst_ref_fid)

        for node in self.ordered_nodes:
            for comp_fid, comp_fields in node.components:
                if not is_enabled_component(comp_fields):
                    continue
                if is_ma_menu_item(comp_fields):
                    self.menu_item_count += 1
                elif is_ma_menu_group(comp_fields):
                    self.menu_group_count += 1
                elif is_ma_menu_installer(comp_fields):
                    self.installer_count += 1
                    if comp_fid in targeted_installer_fids:
                        continue
                    target_guid = base_yaml._ref_guid(comp_fields.get("installTargetMenu")).lower()
                    target_key = ("asset", target_guid) if target_guid and target_guid != "0" * 32 else ("root", "")
                    self.installers_by_target.setdefault(target_key, []).append((node, comp_fields))

    def _load_menu_docs(self, menu_path: Path) -> Dict[str, Dict[str, Any]]:
        """`{fileID: fields}` of every VRCExpressionsMenu document in a (possibly multi-object) asset."""
        cache_key = str(menu_path).lower()
        cached = self.menu_docs_cache.get(cache_key)
        if cached is None:
            docs = base_yaml.load_unity_docs(menu_path, lambda cls_id, _body: cls_id == "114")
            cached = {file_id: doc_fields for file_id, (_cid, doc_fields) in docs.items() if "controls" in doc_fields}
            self.menu_docs_cache[cache_key] = cached
        return cached

    def _pick_menu_fields(self, menu_path: Path, file_id: str = "") -> Dict[str, Any]:
        """Fields of the sub-asset `file_id`, or of the MAIN asset (`11400000`) - never of whichever menu
        document happens to come first (generated assets such as FaceEmo store their sub-menus as local sub-assets)."""
        docs = self._load_menu_docs(menu_path)
        if file_id:
            return docs.get(file_id, {})
        return docs.get(MAIN_ASSET_FILE_ID) or next(iter(docs.values()), {})

    def _load_menu_asset(self, menu_guid: str, anchor_path: Path, file_id: str = "") -> Tuple[Optional[Path], Dict[str, Any]]:
        norm_guid = menu_guid.lower()
        if not norm_guid or norm_guid == "0" * 32:
            return None, {}
        menu_path = self.resolve_guid(norm_guid, anchor_path)
        if not menu_path or not menu_path.is_file():
            self.warnings.append(f"Missing VRCExpressionsMenu asset guid={norm_guid}")
            return None, {}
        return menu_path, self._pick_menu_fields(menu_path, file_id)

    def _resolve_icon_info(self, icon_ref: Any, anchor_path: Path) -> Tuple[str, str, str]:
        icon_guid = base_yaml._ref_guid(icon_ref).lower()
        if not icon_guid or icon_guid == "0" * 32:
            return "", "", ""
        icon_path = self.resolve_guid(icon_guid, anchor_path)
        portable = ctrl_layer.make_portable_asset_path(icon_path, self.project_root)
        exported = export_icon_asset(icon_path, icon_guid, self.icons_output_dir, self.exported_icons)
        return icon_guid, portable, exported

    def _infer_menu_param_type(self, raw_value: float) -> str:
        if raw_value < 0.0 or abs(raw_value - round(raw_value)) > 0.01:
            return "float"
        if raw_value > 1.0:
            return "int"
        return "bool"

    def _normalize_control(
        self,
        raw_ctrl: Dict[str, Any],
        *,
        anchor_path: Path,
        param_remap: Dict[str, str],
        override_name: str = "",
        visited_stack: Tuple[str, ...],
        depth: int,
        ma_item_node: Optional[Any] = None,
        ma_item_fields: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        raw_type_id = int(base_yaml._as_float(raw_ctrl.get("type"), 102))
        ctrl_type = MENU_CONTROL_TYPES.get(raw_type_id, f"unknown_{raw_type_id}")
        ctrl_name = override_name or str(raw_ctrl.get("name", "") or "")
        param_block = raw_ctrl.get("parameter") if isinstance(raw_ctrl.get("parameter"), dict) else {}
        raw_param_name = str(param_block.get("name", "") or "")
        mapped_param = param_remap.get(raw_param_name, raw_param_name) if raw_param_name else ""
        ctrl_value = base_yaml._as_float(raw_ctrl.get("value"), 1.0)

        if ma_item_fields is not None and mapped_param:
            auto_val = str(ma_item_fields.get("automaticValue", "0")) == "1"
            is_default_item = str(ma_item_fields.get("isDefault", "0")) == "1"
            if auto_val and raw_type_id in (101, 102):
                if is_default_item:
                    ctrl_value = 0.0
                else:
                    next_val = self.auto_value_alloc.get(mapped_param, 0) + 1
                    self.auto_value_alloc[mapped_param] = next_val
                    ctrl_value = float(next_val)
            existing_imp = self.implicit_menu_params.get(mapped_param)
            inferred_type = self._infer_menu_param_type(ctrl_value)
            if existing_imp is None:
                self.implicit_menu_params[mapped_param] = {
                    "name": mapped_param,
                    "type": inferred_type,
                    "default_value": ctrl_value if is_default_item else 0.0,
                    "saved": str(ma_item_fields.get("isSaved", "1")) == "1",
                    "synced": str(ma_item_fields.get("isSynced", "1")) == "1",
                }
            else:
                if inferred_type == "float" or (existing_imp["type"] == "bool" and inferred_type == "int"):
                    existing_imp["type"] = inferred_type
                if is_default_item:
                    existing_imp["default_value"] = ctrl_value

        max_subs = MENU_MAX_SUBPARAMS.get(raw_type_id, 0)
        sub_params: List[str] = []
        for sub_entry in base_yaml._as_list(raw_ctrl.get("subParameters"))[:max_subs]:
            sub_name = str(sub_entry.get("name", "") or "") if isinstance(sub_entry, dict) else ""
            sub_params.append(param_remap.get(sub_name, sub_name) if sub_name else "")

        labels_out: List[Dict[str, Any]] = []
        if raw_type_id in (201, 202):
            for label_entry in base_yaml._as_list(raw_ctrl.get("labels"))[:4]:
                if not isinstance(label_entry, dict):
                    continue
                lbl_guid, lbl_asset, lbl_exp = self._resolve_icon_info(label_entry.get("icon"), anchor_path)
                labels_out.append(
                    {
                        "name": str(label_entry.get("name", "") or ""),
                        "icon_guid": lbl_guid,
                        "icon_asset": lbl_asset,
                        "icon_exported": lbl_exp,
                    }
                )

        icon_guid, icon_asset, icon_exp = self._resolve_icon_info(raw_ctrl.get("icon"), anchor_path)

        # Critical SDK rule: NEVER follow orphan `subMenu` references when `type != 103` (SubMenu).
        sub_menu_id: Optional[str] = None
        if raw_type_id == 103 and depth < MAX_MENU_DEPTH:
            if ma_item_fields is not None and str(ma_item_fields.get("MenuSource", "0")) == "1":
                source_container = ma_item_node
                other_ref_fid = base_yaml._ref_id(ma_item_fields.get("menuSource_otherObjectChildren"))
                if ma_item_node is not None and other_ref_fid != "0":
                    other_node = self.node_by_doc_obj.get(
                        (str(ma_item_node.source_doc_path).lower(), other_ref_fid)
                    )
                    if other_node is not None:
                        source_container = other_node
                if source_container is not None:
                    sub_menu_id = self._build_children_submenu_node(
                        source_container,
                        title=ctrl_name,
                        visited_stack=visited_stack,
                        depth=depth + 1,
                    )
            else:
                sub_ref = raw_ctrl.get("subMenu")
                sub_guid = base_yaml._ref_guid(sub_ref).lower()
                sub_file_id = base_yaml._ref_id(sub_ref)
                if sub_guid and sub_guid != "0" * 32:
                    sub_menu_id = self._build_asset_menu_node(
                        sub_guid,
                        anchor_path=anchor_path,
                        param_remap=param_remap,
                        title_fallback=ctrl_name,
                        visited_stack=visited_stack,
                        depth=depth + 1,
                        file_id="" if sub_file_id == MAIN_ASSET_FILE_ID else sub_file_id,
                    )
                elif sub_file_id != "0" and anchor_path.suffix.lower() == ".asset":
                    # Local sub-asset of the SAME file (FaceEmo and other generated menus)
                    sub_menu_id = self._build_asset_menu_node(
                        "",
                        anchor_path=anchor_path,
                        param_remap=param_remap,
                        title_fallback=ctrl_name,
                        visited_stack=visited_stack,
                        depth=depth + 1,
                        file_id=sub_file_id,
                        local_path=anchor_path,
                    )

        return {
            "name": ctrl_name,
            "type": ctrl_type,
            "type_id": raw_type_id,
            "parameter": mapped_param,
            "value": ctrl_value,
            "sub_parameters": sub_params,
            "labels": labels_out,
            "sub_menu_id": sub_menu_id,
            "icon_guid": icon_guid,
            "icon_asset": icon_asset,
            "icon_exported": icon_exp,
            "is_pagination_more": False,
        }

    def _expand_menu_source_on_node(
        self,
        node: Any,
        target_controls: List[Dict[str, Any]],
        visited_stack: Tuple[str, ...],
        depth: int,
    ) -> bool:
        """Expand `MA Menu Item` or `MA Menu Group` components on `node` into `target_controls`."""
        expanded_any = False
        for _comp_fid, comp_fields in node.components:
            if not is_enabled_component(comp_fields):
                continue
            if is_ma_menu_item(comp_fields):
                expanded_any = True
                raw_ctrl = comp_fields.get("Control") if isinstance(comp_fields.get("Control"), dict) else {}
                item_label = str(comp_fields.get("label", "") or "").strip() or node.name
                ctrl_obj = self._normalize_control(
                    raw_ctrl,
                    anchor_path=node.source_doc_path,
                    param_remap=node.param_remap,
                    override_name=item_label,
                    visited_stack=visited_stack,
                    depth=depth,
                    ma_item_node=node,
                    ma_item_fields=comp_fields,
                )
                target_controls.append(ctrl_obj)
            elif is_ma_menu_group(comp_fields):
                expanded_any = True
                group_container = node
                target_ref_fid = base_yaml._ref_id(comp_fields.get("targetObject"))
                if target_ref_fid != "0":
                    other_node = self.node_by_doc_obj.get(
                        (str(node.source_doc_path).lower(), target_ref_fid)
                    )
                    if other_node is not None:
                        group_container = other_node
                group_token = f"group:{group_container.node_key}"
                if group_token in visited_stack:
                    continue
                for child_node in group_container.children:
                    self._expand_menu_source_on_node(
                        child_node, target_controls, visited_stack + (group_token,), depth
                    )
        return expanded_any

    def _expand_installer(
        self,
        installer_node: Any,
        installer_fields: Dict[str, Any],
        target_controls: List[Dict[str, Any]],
        visited_stack: Tuple[str, ...],
        depth: int,
    ) -> None:
        inst_token = f"inst:{installer_node.node_key}"
        if inst_token in visited_stack or depth >= MAX_MENU_DEPTH:
            return
        next_stack = visited_stack + (inst_token,)
        if self._expand_menu_source_on_node(installer_node, target_controls, next_stack, depth):
            return
        append_guid = base_yaml._ref_guid(installer_fields.get("menuToAppend")).lower()
        if append_guid and append_guid != "0" * 32:
            self._append_asset_controls(
                append_guid,
                anchor_path=installer_node.source_doc_path,
                param_remap=installer_node.param_remap,
                target_controls=target_controls,
                visited_stack=next_stack,
                depth=depth,
            )

    def _append_asset_controls(
        self,
        menu_guid: str,
        *,
        anchor_path: Path,
        param_remap: Dict[str, str],
        target_controls: List[Dict[str, Any]],
        visited_stack: Tuple[str, ...],
        depth: int,
        file_id: str = "",
        local_path: Optional[Path] = None,
    ) -> Tuple[Optional[Path], str]:
        """Append the controls of a menu asset (`file_id` empty = its main object; `local_path` = a sub-asset of that file)."""
        asset_token = f"asset:{menu_guid.lower() or str(local_path).lower()}:{file_id}"
        if asset_token in visited_stack:
            self.warnings.append(f"Cyclic VRCExpressionsMenu reference broken at guid={menu_guid}")
            return None, ""
        if local_path is not None:
            menu_path, menu_fields = local_path, self._pick_menu_fields(local_path, file_id)
        else:
            menu_path, menu_fields = self._load_menu_asset(menu_guid, anchor_path, file_id)
        if not menu_fields:
            return menu_path, ""
        next_stack = visited_stack + (asset_token,)
        for raw_ctrl in base_yaml._as_list(menu_fields.get("controls")):
            if not isinstance(raw_ctrl, dict):
                continue
            target_controls.append(
                self._normalize_control(
                    raw_ctrl,
                    anchor_path=menu_path or anchor_path,
                    param_remap=param_remap,
                    visited_stack=next_stack,
                    depth=depth,
                )
            )
        if not file_id:
            for inst_node, inst_fields in self.installers_by_target.get(("asset", menu_guid.lower()), []):
                self._expand_installer(inst_node, inst_fields, target_controls, next_stack, depth)
        return menu_path, str(menu_fields.get("m_Name", "") or (menu_path.stem if menu_path else ""))

    def _allocate_menu_id(self, prefix: str) -> str:
        self.node_seq += 1
        return f"{prefix}_{self.node_seq}"

    def _build_asset_menu_node(
        self,
        menu_guid: str,
        *,
        anchor_path: Path,
        param_remap: Dict[str, str],
        title_fallback: str,
        visited_stack: Tuple[str, ...],
        depth: int,
        file_id: str = "",
        local_path: Optional[Path] = None,
    ) -> Optional[str]:
        asset_token = f"asset:{menu_guid.lower() or str(local_path).lower()}:{file_id}"
        if asset_token in visited_stack:
            self.warnings.append(f"Cyclic VRCExpressionsMenu submenu skipped guid={menu_guid}")
            return None
        controls: List[Dict[str, Any]] = []
        menu_path, asset_title = self._append_asset_controls(
            menu_guid,
            anchor_path=anchor_path,
            param_remap=param_remap,
            target_controls=controls,
            visited_stack=visited_stack,
            depth=depth,
            file_id=file_id,
            local_path=local_path,
        )
        menu_id = self._allocate_menu_id("menu")
        self.menu_nodes[menu_id] = {
            "id": menu_id,
            "title": title_fallback or asset_title or menu_id,
            "source_guid": menu_guid.lower(),
            "source_asset": ctrl_layer.make_portable_asset_path(menu_path, self.project_root),
            "controls": controls,
        }
        return menu_id

    def _build_children_submenu_node(
        self,
        container_node: Any,
        *,
        title: str,
        visited_stack: Tuple[str, ...],
        depth: int,
    ) -> str:
        node_token = f"children:{container_node.node_key}"
        controls: List[Dict[str, Any]] = []
        if node_token not in visited_stack:
            next_stack = visited_stack + (node_token,)
            for child_node in container_node.children:
                self._expand_menu_source_on_node(child_node, controls, next_stack, depth)
        menu_id = self._allocate_menu_id("submenu")
        self.menu_nodes[menu_id] = {
            "id": menu_id,
            "title": title or container_node.name,
            "source_guid": "",
            "source_asset": "",
            "controls": controls,
        }
        return menu_id

    def _prune_dead_submenus(self) -> None:
        """Drop sub-menu entries that lead nowhere (unresolved reference or empty page): the wheel only shows live sectors."""
        changed = True
        while changed:
            changed = False
            for node_obj in self.menu_nodes.values():
                kept: List[Dict[str, Any]] = []
                for ctrl in node_obj["controls"]:
                    sub_id = ctrl.get("sub_menu_id")
                    if ctrl.get("type_id") == 103 and (
                        not sub_id or sub_id not in self.menu_nodes or not self.menu_nodes[sub_id]["controls"]
                    ):
                        changed = True
                        continue
                    kept.append(ctrl)
                node_obj["controls"] = kept

    def _paginate_all_nodes(self) -> None:
        """Split any menu page with > 8 controls into chained 8-sector pages (`7 + More`), matching MA."""
        pending_ids = list(self.menu_nodes.keys())
        while pending_ids:
            menu_id = pending_ids.pop(0)
            node_obj = self.menu_nodes[menu_id]
            controls = node_obj["controls"]
            if len(controls) <= MAX_WHEEL_SECTORS:
                continue
            keep_count = MAX_WHEEL_SECTORS - 1
            overflow_controls = controls[keep_count:]
            next_page_id = self._allocate_menu_id(f"{menu_id}_more")
            self.menu_nodes[next_page_id] = {
                "id": next_page_id,
                "title": f"{node_obj['title']} (More)",
                "source_guid": node_obj["source_guid"],
                "source_asset": node_obj["source_asset"],
                "controls": overflow_controls,
            }
            node_obj["controls"] = controls[:keep_count] + [
                {
                    "name": "More",
                    "type": "sub_menu",
                    "type_id": 103,
                    "parameter": "",
                    "value": 1.0,
                    "sub_parameters": [],
                    "labels": [],
                    "sub_menu_id": next_page_id,
                    "icon_guid": "",
                    "icon_asset": "",
                    "icon_exported": "",
                    "is_pagination_more": True,
                }
            ]
            pending_ids.append(next_page_id)

    def build(self) -> Dict[str, Any]:
        """Compile the full paginated menu graph dict ready for manifest serialization."""
        root_controls: List[Dict[str, Any]] = []
        root_asset_path: Optional[Path] = None
        root_title = self.root_node.name or "Expressions"
        if self.root_menu_path_override and self.root_menu_path_override.is_file():
            root_asset_path = self.root_menu_path_override
            override_fields = self._pick_menu_fields(root_asset_path)
            if override_fields:
                for raw_ctrl in base_yaml._as_list(override_fields.get("controls")):
                    if isinstance(raw_ctrl, dict):
                        root_controls.append(
                            self._normalize_control(
                                raw_ctrl,
                                anchor_path=root_asset_path,
                                param_remap={},
                                visited_stack=(f"override:{str(root_asset_path).lower()}",),
                                depth=0,
                            )
                        )
        elif self.root_menu_guid and self.root_menu_guid != "0" * 32:
            # The root page is titled with the avatar's name, never with the internal asset name (`ExMenu_<avatar>`)
            root_asset_path, _asset_title = self._append_asset_controls(
                self.root_menu_guid,
                anchor_path=self.root_node.source_doc_path,
                param_remap={},
                target_controls=root_controls,
                visited_stack=(),
                depth=0,
            )
        for inst_node, inst_fields in self.installers_by_target.get(("root", ""), []):
            self._expand_installer(inst_node, inst_fields, root_controls, (), 0)

        root_id = "menu_root"
        self.menu_nodes[root_id] = {
            "id": root_id,
            "title": root_title,
            "source_guid": self.root_menu_guid,
            "source_asset": ctrl_layer.make_portable_asset_path(root_asset_path, self.project_root),
            "controls": root_controls,
        }
        self._prune_dead_submenus()
        self._paginate_all_nodes()
        return {
            "root_menu_id": root_id,
            "max_sectors": MAX_WHEEL_SECTORS,
            "nodes": self.menu_nodes,
        }
