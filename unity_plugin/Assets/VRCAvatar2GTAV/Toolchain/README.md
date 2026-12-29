<div align="center">

# `vrcavatar2gtav`

**Automated Unity Editor & CLI pipeline for converting VRChat Unity/FBX avatars into GTA V Legacy protagonists, story/cutscene NPCs, and street pedestrians — with real-time `GTAVVToon.asi` cel shading & `GTAVPhysBones.asi` physics**

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Game: GTA V Legacy](https://img.shields.io/badge/Game-GTA%20V%20Legacy-2ea44f.svg)](docs/DEPLOYMENT_GUIDE.md)
[![Unity Plugin: VRCAvatar2GTAV](https://img.shields.io/badge/Unity%20Plugin-Tools%20%E2%86%92%20VRCAvatar2GTAV-5865F2.svg)](docs/DEPLOYMENT_GUIDE.md)
[![Blender: 4.0.2 + Sollumz v2.9.0](https://img.shields.io/badge/Blender-4.0.2%20%2B%20Sollumz%20v2.9.0-orange.svg)](https://docs.sollumz.org/)
[![rage--cli: 0.31.1](https://img.shields.io/badge/rage--cli-0.31.1-blue.svg)](https://github.com/VIRUXE/rage-cli)
[![i18n: EN | JA | PT](https://img.shields.io/badge/i18n-EN%20%7C%20JA%20%7C%20PT-lightgrey.svg)](docs/DEPLOYMENT_GUIDE.md)

**English** · [Português (BR)](README.pt-BR.md) · [日本語](README.ja.md)

📖 **[Full Deployment & Technical Guide (`docs/DEPLOYMENT_GUIDE.md`)](docs/DEPLOYMENT_GUIDE.md)**

</div>

---

> [!IMPORTANT]
> **Copyright & Asset Redistribution Notice**
>
> This repository contains **zero** copyrighted BOOTH avatar/outfit models, Unity assets, or Rockstar Games / GTA V binary files. Every character model, texture, `.fbx`, `.unity`, `.ydd`, `.ytd`, `.yft`, `.ymt`, `.rpf`, generated NPC workspace (`npcs/`), and machine-local config (`vrc2gtav.cfg`, `configs/npc_registry.json`, `configs/active_multi_slots.json`) stays excluded via [`.gitignore`](.gitignore) (and from [`VRCAvatar2GTAV.unitypackage`](VRCAvatar2GTAV.unitypackage)).
>
> You must supply your own legally obtained BOOTH assets and legally owned **GTA V Legacy** installation, then use the **Unity Editor Plugin** (`Tools > VRCAvatar2GTAV > Export Avatar to GTA V`) or the **First-Run** CLI wizard to inspect paths and configure your environment.

---

## Overview

`vrcavatar2gtav` automates converting rigged **VRChat (Unity / FBX)** anime avatars into playable **GTA V Legacy** ped replacements for **Michael De Santa (`player_zero`)**, **Franklin Clinton (`player_one`)**, and **Trevor Philips (`player_two`)**, as well as any **GTA V story/cutscene NPC or street pedestrian** (`ig_*`, `cs_*`, `a_f_*`, `a_m_*`, etc., directly from Scene GameObjects, `.prefab`, `.unity`, `.zip`, or `.unitypackage`).

Beyond Blender **4.0.2**, **Sollumz v2.9.0**, and **`rage-cli` 0.31.1** automation, this repository ships a **self-contained Unity Editor Exporter UI** ([`VRCAvatar2GTAV.unitypackage`](VRCAvatar2GTAV.unitypackage)) with tabbed per-protagonist export profiles, a real-time **D3D11 lilToon shader ASI (`GTAVVToon.asi`)**, **multi-ped VRChat PhysBones (`GTAVPhysBones.asi`)**, single-mip `2048px` `.ytd` locking, selective **Restore Vanilla**, and RPF7 `4.00 GiB` budget management.

### Example Videos

<div align="center">

<table>
  <tr>
    <td align="center">
      <a href="https://youtube.com/shorts/xoaqZa0GhC8?is=Y_0Z3Nd31neOgCFI">
        <img src="https://img.youtube.com/vi/xoaqZa0GhC8/maxresdefault.jpg" width="400" alt="しなのちゃん殴られちゃった (YouTube Shorts)">
      </a>
      <br>
      <sub><b>しなのちゃん殴られちゃった</b></sub>
      <br>
      <a href="https://youtube.com/shorts/xoaqZa0GhC8?is=Y_0Z3Nd31neOgCFI">
        <img src="https://img.shields.io/badge/YouTube_Shorts-Watch_Example_1-FF0000?style=for-the-badge&logo=youtube&logoColor=white" alt="Watch Example 1 on YouTube Shorts">
      </a>
    </td>
    <td align="center">
      <a href="https://youtube.com/shorts/Clo0A7oHYhA">
        <img src="https://img.youtube.com/vi/Clo0A7oHYhA/maxresdefault.jpg" width="400" alt="無敵しなのちゃんだ！！ (YouTube Shorts)">
      </a>
      <br>
      <sub><b>無敵しなのちゃんだ！！</b></sub>
      <br>
      <a href="https://youtube.com/shorts/Clo0A7oHYhA">
        <img src="https://img.shields.io/badge/YouTube_Shorts-Watch_Example_2-FF0000?style=for-the-badge&logo=youtube&logoColor=white" alt="Watch Example 2 on YouTube Shorts">
      </a>
    </td>
  </tr>
</table>

</div>

### Example Screenshots

<div align="center">

<table>
  <tr>
    <td align="center">
      <a href="docs/images/example_manuka_lottie_gtav.jpg">
        <img src="docs/images/example_manuka_lottie_gtav.jpg" width="400" alt="Manuka Lottie Style in GTA V (in-game screenshot)">
      </a>
      <br>
      <sub><b>Manuka (Lottie Style) — In-Game (`GTAVVToon.asi` + `GTAVPhysBones.asi`)</b></sub>
    </td>
    <td align="center">
      <a href="docs/images/example_mafuyu_gtav.jpg">
        <img src="docs/images/example_mafuyu_gtav.jpg" width="400" alt="Mafuyu in GTA V (in-game screenshot)">
      </a>
      <br>
      <sub><b>Mafuyu — In-Game (`GTAVVToon.asi` + `GTAVPhysBones.asi`)</b></sub>
    </td>
  </tr>
</table>

</div>

### Key Features

- **Unity Editor Exporter Plugin (`VRCAvatar2GTAV.unitypackage`)**: Open `Tools > VRCAvatar2GTAV > Export Avatar to GTA V` inside Unity ([`unity_plugin/Assets/VRCAvatar2GTAV/Editor/`](unity_plugin/Assets/VRCAvatar2GTAV/Editor/)). Features **Shared Mode** and the 4th **Per-Protagonist Independent Mode (`PerProtagonistSlots`)** (`configs/active_multi_slots.json` + `--slots-json`) for configuring all slots independently or swapping a single protagonist without altering the other two modded characters, drag-and-drop scene/prefab/`.unitypackage`/`.zip` picking, per-material `_MainTex` overrides, atlas (`512`–`4096`), normal (`Auto`/`Off`/`256`–`1024`), and secondary outfit (`Auto <3.7 GiB` / `512` / `1024` / `2048`) RPF7 estimators, mouth opening (`0.70` default + quick reset button) and eye-blink sliders, `.anim` override (`--face-anim`), live GTA V runtime status pills (`dinput8.dll`, `PhysBones.asi`, `VToon.asi`, `ScriptHookV.dll`, `OpenIV.asi` / RageOpenV), **Auto / Windows Native / WSL** backend switching, proportional multi-slot progress tracking (`0–82%` per slot + `82–100%` repack via `[PROGRESS pct=...]`), resizable console logs, and **Restore Vanilla** buttons.
- **Real-Time D3D11 lilToon Shader ASI (`GTAVVToon.asi`)**: [`scripts/vtoon_asi/`](scripts/vtoon_asi/gtav_vtoon.cpp) and [`scripts/common_tools/vtoon_profile_helper.py`](scripts/common_tools/vtoon_profile_helper.py) extract lilToon `.mat` parameters (including `m_Parent` inheritance), UV-region LUTs, MatCap textures, and `8×4` BC-aligned mip0 watermarks (`char_id` `1..31`: protagonists `1..3`, story characters `4..31`) into `GTAVVToon.ini` + `vtoon_profiles/`. Intercepts `D3D11CreateDevice*`, `ID3D11Device`, Immediate/Deferred `ID3D11DeviceContext`, `ID3D11DeviceContext1`, and overlay-safe `ScriptHookV` frame callbacks to deliver Half-Lambert dual-border cel shading, warm SSS terminator tints, rim light, forward-alpha hair/glass lens rendering (`kVToonForwardAlphaHlsl`), blurry GTA skin-pass bypass, and `F10` hot-reload with SHA-256 ASI sync verification. It also covers lilToon 1st/2nd/3rd shadows with AO and strength masks, Rim Light, Rim Shade, Backlight, MatCap / MatCap 2nd, Reflection, per-pixel feature masks, the tiled Normal Map 2nd and a softened GTA sun shadow — full list and `GTAVVToon.ini` keys in the **[VToon Guide (`docs/VTOON.md`)](docs/VTOON.md)**.
- **lilToon Outline & GTA V Polygon Budget**: The deferred overlay draws the lilToon outline (`_OutlineColor` / `_OutlineWidth` of materials using an `*_o` outline shader) in screen space. With `outline_distance=1` (default) the width is lilToon's own width in metres, converted with the rendered camera FOV / near clip every frame, so it thins with distance and fades out below one pixel (`outline`, `outline_scale`, `outline_px`, `outline_depth` in `[Global]` of `GTAVVToon.ini`). An optional real-geometry inverted hull (checkbox in the Unity exporter's Advanced settings, with a risk warning; `--outline-hull 1` in the CLI or `outline_hull` per slot in `configs/active_multi_slots.json`; `0` = off by default, `1` = lilToon width) honours `_OutlineWidthMask`, so it stays off the eyes, and counts against the poly budget. The exporter warns (triangle box in the Unity window + build log, `en`/`ja`/`pt`) when an avatar is over GTA V's ped budget of about `310,000` triangles (`420,000` without blood decals; one `.ydd` must stay under `16 MiB`), trims it automatically, and stops with a clear error if it still does not fit. VRChat itself has no triangle cap (above `70,000` is *Very Poor*).
- **Single-Mip `2048px` `.ytd`s, Clean Embedded Maps & Secondary Outfit Budgeting**: [`scripts/common_tools/universal_atlas_builder.py`](scripts/common_tools/universal_atlas_builder.py) writes single-texture external `.ytd`s locked at `--mips 1` so multi-character cutscenes never drop texture resolution under GTA V memory pressure, pairs them with valid `A8R8G8B8` neutral embedded bump/spec maps, and lets `--secondary-atlas-size` choose the size (`512`/`1024`/`auto`) the other `uppr_diff_001+` outfit slots get only if the archive would not fit: identical files are stored once, so every outfit normally keeps the full texture.
- **Selective Restore-Vanilla (`--restore-peds` / `--restore-all`)**: [`scripts/common_tools/restore_vanilla_helper.py`](scripts/common_tools/restore_vanilla_helper.py) extracts only the target ped's original files from Rockstar vanilla RPFs into staging while preserving all other modded protagonists/NPCs intact, and prunes only those ped entries from `GTAVPhysBones.ini`, `GTAVVToon.ini`, and `configs/npc_registry.json`.
- **Native Modular Avatar (NDMF) Bake & Submesh Alignment**: [`scripts/common_tools/modular_avatar_helper.py`](scripts/common_tools/modular_avatar_helper.py), [`scripts/common_tools/blendshape_helper.py`](scripts/common_tools/blendshape_helper.py), and [`scripts/common_tools/build_universal_avatar.py`](scripts/common_tools/build_universal_avatar.py) natively bake outfits/dresses carrying `ModularAvatarMergeArmature`, `BoneProxy`, `ScaleAdjuster`, `MeshSettings`, `ObjectToggle`/`Activator`, `ReplaceObject`, `ShapeChanger` (`Delete` > `m_threshold` face culling separate from `Set` weights), `BlendshapeSync` (with `RemapCurve` re-evaluation after base preset application so nested outfit prefabs are never reset), manual `Shrink_* > 0.5` interior-face culling on `Body_base`/`Body`, `m_Materials` overrides, embedded `VRCPhysBone`s, and lilToon textures onto any protagonist/NPC, preserving translucent glass/lens alpha and matching Unity `Mesh` submesh slot order (`map_blender_slots_to_unity_submeshes`).
- **VRChat FX Starting State, Scene-Hierarchy Bone Grafts & Shared Meshes**: [`scripts/common_tools/fx_default_layer.py`](scripts/common_tools/fx_default_layer.py) evaluates the avatar's FX layer (descriptor FX + Modular Avatar `MergeAnimator` FX, Expression/MA Parameters defaults, entry/Any State transitions, motion-time radials, blend trees, Write Defaults, layer weights) and bakes the blendshape weights VRChat shows on load, so a radial such as `Breast size` defaulting to `0` wins over the scene value. Curves only land on objects at the exact animated path (MA relative paths included). Grafted bones from hair/accessory FBXs follow the Unity scene hierarchy (a hair FBX dragged under `Head` stays on the head instead of the pelvis), and renderers reusing another renderer's FBX mesh get their own mesh copy.
- **Separate Face & Body Blendshapes + `.anim` Preservation**: Prompts separately for face (`--import-face-blendshapes`) and body (`--import-body-blendshapes`) weights, supports `--face-anim` overrides, preserves Unity scene/preset facial blendshapes whenever `face_anim` is empty or all-zero, configures `--mouth-open-strength` (`0.70` default `FACIAL_jaw` ceiling), or generates an all-`0.0` `.cfg` including custom dress FBXs.
- **First-Run Wizard, `.zip`/Unity Ingestion & Blender 4.0.2 Auto-Download**: [`scripts/common_tools/avatar_archive_helper.py`](scripts/common_tools/avatar_archive_helper.py) safely extracts `.zip` / `.unitypackage` archives (Zip-Slip guarded), auto-downloads portable Blender `4.0.2` + `Sollumz` (`--download-blender`) and `rage-cli` (`--download-rage`), and shows a **10-per-page paginated avatar picker (`Next` / `Prev`)**.
- **Universal Custom Unity Hair, PhysBones & Protagonist Interchangeability**: Resolves arbitrary `.prefab` / `PrefabVariant` / `.fbx` hairs with Z-band island splitting, `VRCPhysBone` chains (`79` standard protagonist chains + unlimited per-NPC chains, VRChat `Advanced` `integrationType == 1` parent-relative `stiffness`, lower-hair/bow container spoke unwrapping, dual-stage orphan/unweighted chain pruning before and after Blender shape culling, priority packing `<= 128` custom bones keeping **hair/ears (`97–100`), breasts (`94`), and skirts (`90`)** at top priority above tails/coats/frills, optional `--physbones-marshmallow`), and full protagonist swapping (`[7]`, `--avatar`).
- **Universal GTA V NPC & Street Pedestrian Pipeline**: [`scripts/common_tools/npc_registry_helper.py`](scripts/common_tools/npc_registry_helper.py) and [`scripts/common_tools/universal_gtav_builder.py`](scripts/common_tools/universal_gtav_builder.py) port any Scene / `.prefab` / `.unity` / `.zip` / `.unitypackage` avatar directly onto any story/cutscene NPC (`ig_*`, `cs_*`) or street ped (`a_f_*`, `a_m_*`) via `--npc` / `--all-npcs` / `--target-ped`, with native jaw mapping (`FB_Jaw_000` / `FACIAL_C_Jaw` / `FACIAL_jaw`), `.001` vs `" 1"` bone suffix matching (`0` ungrouped vertices), dummy prop cleanup (`*_p` / `p_*.ydd`), and `GTAVPhysBones.asi` tracking up to **32 simultaneous peds (`kMaxTrackedPeds = 32`)**.
- **GTA V Blood & Wound Decals (`ped.sps` + 6-Zone `UVMap 1`)**: [`scripts/common_tools/ped_damage_helper.py`](scripts/common_tools/ped_damage_helper.py) enables gunshot wounds, slashes, and blood overlays (`--blood-decals`, enabled by default; `--no-blood-decals` for `ped_default.sps`) while excluding tails and long back hair.
- **Arm twist bones & FakeShadow materials**: upper-arm and forearm twist bones are weighted to GTA's own arm roll bones, so the skin twists with the wrist instead of folding. lilToon / Poiyomi `FakeShadow` materials only tint the face through the stencil in VRChat, so they are not drawn as solid surfaces.
- **Blinking and scrolling emission**: lilToon `_EmissionBlink` and `_EmissionMap_ScrollRotate` (1st and 2nd emission, with its blend mask) animate in game through `GTAVVToon.asi`, instead of being baked as a still glow.
- **Optional Natural Eye Blinking (`GTAVPhysBones.asi`)**: [`scripts/common_tools/eye_blink_helper.py`](scripts/common_tools/eye_blink_helper.py) drives smooth asymmetrical eyelid blinking (`2.6–6.0s` random intervals, curved-lash downward filter, eyebrow protection) across the four native `FACIAL_*_eyelidUpper*` bones (`0` PhysBone slots used), skipping avatars with custom closed-eye/winking expressions (`eye_blink = auto`, adjustable via `--eye-blink-strength` / `--no-eye-blink`).
  - **Who blinks follows the avatar, like VRChat**: when its animator (FaceEmo or the FX menu) animates the blink or switches it off on purpose, the animator decides and the procedural blink stays off; an avatar whose animator does not touch the blink uses the Avatar Descriptor's blink. `--force-blink` is the exception: it keeps the procedural blink on whatever the animator does.
- **First-person viewpoint (`GTAVView.ini`)**: the Avatar Descriptor's `ViewPosition` is carried to the ped's head bone; in the game's first-person view the camera sits at the avatar's eyes (it follows the head live), with a raised near clip so the hair and face around the eyes are not drawn.
- **Dedicated Error Handling, Trilingual i18n (`en`/`ja`/`pt`) & Automated Verification**: [`scripts/common_tools/error_handler_helper.py`](scripts/common_tools/error_handler_helper.py) writes timestamped `--verbose` logs under `logs/`; [`scripts/common_tools/test_mod_suite.py`](scripts/common_tools/test_mod_suite.py) runs **15** clean-clone source suites (`--source-only`) and **18** end-to-end validation suites. See also the [Unity Editor UI Guide (`docs/UNITY_UI_GUIDE.md`)](docs/UNITY_UI_GUIDE.md).

---

## What's New in 2.0

- **VRChat Expression Menu inside GTA V.** The menu of the avatar (toggles, outfits, emotes, sliders) shows as a radial wheel for Michael, Franklin and Trevor. Open it with **`F7`**, the mouse side button (**`MOUSE4`**) or **`L1` + `D-pad Down`** on a gamepad. The wheel and the screen tint take the colour of the character (Michael blue, Franklin green, Trevor orange) and **`F8`** turns the slow motion off or on. Every key is in `GTAVAnimatorControls.json`; see the **[Expression Menu manual](docs/EXPRESSION_MENU_MANUAL.txt)** and the **[controls guide](docs/ANIMATOR_CONTROLS_GUIDE.md)**.
- **Main story characters.** 24 characters (Lamar, Amanda, Tracey, Jimmy, Lester, Dave Norton, ...) can receive an avatar from the **`Main story characters`** list of the Unity window. Both the gameplay (`ig_*`) and the cutscene (`cs_*`) models are replaced. They keep the looping accessories of the avatar (wings, rings, halos) but have no menu.
- **Up to 31 modded characters at once** in the shader (ids `1..31`).
- **Unity window:** choosing a scene file opens a window to pick the avatar inside it, and the build is blocked with a clear message when NDMF or Modular Avatar is missing from the project.
- **Breaking change:** avatars built with 1.x must be rebuilt with the 2.0 package.

---

## Protagonists & Avatars

By default each protagonist starts with the preset below, and any VRChat avatar preset or custom Unity source can be assigned freely to any protagonist slot (`michael` / `player_zero`, `franklin` / `player_one`, `trevor` / `player_two`):

| Default GTA V Slot | Protagonist | Default VRChat Avatar (`avatar` ID) | Configured Preset / Outfit | Workspace Folder |
| :--- | :--- | :--- | :--- | :--- |
| `player_zero` | **Michael De Santa** | **Shinano** (`player_zero_michael`) | *Eternal Reunion* (Gothic Dress + Pocket Watch + optional custom Unity hair or default fallback) | `player_zero/` |
| `player_one` | **Franklin Clinton** | **Shinano** (`player_one_franklin`) | *Casual / Uniform* (Red Skirt + Recolored Hair, or optional custom Unity hair) | `player_one/` |
| `player_two` | **Trevor Philips** | **Miltina** (`player_two_trevor`) | *Classic Maid* (Black & White Dress, Apron, Twintails + optional custom Unity hair) | `player_two/` |

---

## Prerequisites

- **Avatars must use VRC PhysBones. Dynamic Bone is not supported:** VRChat deprecated that asset, and an avatar that still carries a `DynamicBone` component is refused by the exporter window and by the builder. Convert it first with `VRChat SDK > Utilities > Convert DynamicBones To PhysBones`.
- **NDMF (`nadena.dev.ndmf`) and Modular Avatar (`nadena.dev.modular-avatar`) installed in the Unity project** (VRChat Creator Companion / the `Packages` folder, or loose in `Assets/`): required to build from a scene, a prefab or a project folder. The exporter blocks the build with a message that names the missing package. Avatars that come inside a `.zip` / `.unitypackage` / other compressed file need neither.
- **Grand Theft Auto V** installed locally, in a tested version (see [Supported game versions](#supported-game-versions) below): **Legacy `1.0.3889.0`** or **Enhanced `1.0.1158.16`**
- **BattlEye off for story mode:** GTA V Legacy starts with BattlEye, which keeps `.asi` plugins (and so `mods/`) from loading: the game shows its original characters or does not start. Turn it off in the Rockstar Games Launcher settings for GTA V, or add `-nobattleye` to the Steam / Epic launch options (or as a line in `commandline.txt` in the game folder). GTA Online needs it on again and must never be entered with mods installed. The exporter warns when it cannot confirm this.
- **[Ultimate ASI Loader](https://github.com/ThirteenAG/Ultimate-ASI-Loader)** (`dinput8.dll`) + **[RageOpenV](https://github.com/Chiheb-Bacha/RageOpenV)** (or `OpenIV.asi`) in the GTA V directory to load `mods/`
- **[ScriptHookV](https://www.dev-c.com/gtav/scripthookv/)** (`ScriptHookV.dll`, recommended for overlay-safe frame/hotkey hooks in `GTAVVToon.asi` and ped tracking in `GTAVPhysBones.asi`)
- **[Blender 4.0.2](https://www.blender.org/)** with **[Sollumz v2.9.0](https://github.com/Sollumz/Sollumz)** *(auto-downloaded cleanly via `--download-blender` or the Unity UI setup button)*
- **`rage-cli` `0.31.1`** ([GitHub](https://github.com/VIRUXE/rage-cli)) for RPF7 repacking *(auto-downloaded via `--download-rage` or Unity UI setup)*
- **Python 3.10+** with dependencies from [`requirements.txt`](requirements.txt) (`numpy`, `Pillow`) — python.org or the Microsoft Store (Python 3.x or the Python Install Manager) both work; the Unity plugin finds the Store install on its own and installs `requirements.txt` from its Download & Setup button
- *(Optional, for GUI workflow)* **Unity Editor 2022.3+** (VRChat Creator Companion project with `Assets/`)
- Your legally obtained **BOOTH avatar/outfit files**

### Supported game versions

The version is the one of the game executable (right-click the file, *Properties*, *Details*, *File version*).

| Edition | Executable | Game version | ScriptHookV | Pipeline |
|---|---|---|---|---|
| **GTA V Legacy** | `GTA5.exe` | **1.0.3889.0** | `3889.0` | this README (DirectX 11) |
| **GTA V Enhanced** | `GTA5_Enhanced.exe` | **1.0.1158.16** | `1158.13` | the `enhanced/` folder (DirectX 12) |

These are the only builds the project was built and tested on. The plugins hook the game's executable, so an update of the game can change what they hook: test again before relying on a mod after an update, and expect a mod to stop working, or the game to close, on a build that is not listed here.

---

## Quick Start

### Option A — Unity Editor Plugin (Recommended for Unity / VCC Projects)

1. Double-click [`VRCAvatar2GTAV.unitypackage`](VRCAvatar2GTAV.unitypackage) to import into your Unity project (or run the non-destructive CLI installer):
   ```bash
   python unity_plugin/install_unity_plugin.py --unity-project "/path/to/MyUnityProject"
   ```
2. In Unity, open **`Tools > VRCAvatar2GTAV > Export Avatar to GTA V`**.
3. Pick **Shared** mode or enable **Per-Protagonist Slots** tabs (`Michael`, `Franklin`, `Trevor`), drag/pick your avatar GameObjects, `.prefab`s, or `.zip`/`.unitypackage` files, adjust resolution/mouth opening (`0.70` default) / eye blink, verify tool & GTA V runtime pills (click **Download / Setup** if tools are missing), and click **Export**!

### Option B — CLI & Interactive Terminal Manager

1. **Clone the repository & install Python dependencies (`numpy`, `Pillow`)**
   ```bash
   git clone https://github.com/TheOkamoto/vrcavatar2gtav.git
   cd vrcavatar2gtav
   pip install -r requirements.txt
   ```

2. **Verify your clean clone** *(optional)*
   ```bash
   python scripts/common_tools/test_mod_suite.py --source-only
   ```

3. **Run First-Run Setup** — launch [`RUN_MANAGER.bat`](RUN_MANAGER.bat) (Windows) or:
   ```bash
   python run_mod_manager.py --setup
   ```
   Or audit your environment without changes:
   ```bash
   python scripts/common_tools/setup_first_run.py --check-only
   ```

4. **Build & Deploy All Protagonists**
   ```bash
   python run_mod_manager.py --character all
   ```

### Using the Expression Menu in the game

1. In the Unity window keep **`Export VRChat Animator Layers, Expressions Menu & Parameters`** checked, then export the protagonist.
2. In GTA V press **`F7`** (or **`MOUSE4`**, or **`L1` + `D-pad Down`**). Point the mouse (or the right stick) at a sector, **left click** (or **`R2`**) to confirm, **right click** (or **`Circle`/`B`**) to go back, **`ESC`** to close.
3. **`F8`** turns the slow motion off or on while the wheel is open. **`F10`** reloads `GTAVAnimatorControls.json` after you edit it. The full manual is [`docs/EXPRESSION_MENU_MANUAL.txt`](docs/EXPRESSION_MENU_MANUAL.txt).

---

---

## Configuration & Fallback Behavior

- **External Config (`vrc2gtav.cfg`) & Bundled Toolchain**: Copy [`vrc2gtav.cfg.example`](vrc2gtav.cfg.example) to `vrc2gtav.cfg` (or let `--setup` / the Unity Exporter generate it) to configure GTA V Legacy, Blender, `rage-cli`, and source assets. When installed via `.unitypackage`, `Vrc2GtavConfigDiscovery` prioritizes `Assets/VRCAvatar2GTAV/Toolchain` by default while redirecting generated builds into a clean `<ProjectRoot>/VRCAvatar2GTAV_Work` workspace.
- **Scale Handling (`1.0` + `.unity` Parser)**: Character proportions default to `[1.0, 1.0, 1.0]`, and `.unity` scene transforms automatically apply custom hierarchy scales.
- **Blendshape Presets, MA Shape/Sync & Scene/Archive `.cfg` Naming (`Unity` & `configs/*_blendshapes.cfg`)**: Facial, body-shrink, outfit, accessory, and hair keys resolve via [`scripts/common_tools/blendshape_helper.py`](scripts/common_tools/blendshape_helper.py) from `.unity` / nested `.prefab` / `.anim` or UTF-8 `.cfg` presets (`blendshapes_source = auto | unity | cfg`). When exporting any Booth avatar automatically, generated `.cfg` files are named after the **Unity `.unity` scene** (or the user-supplied `.zip`/`.unitypackage` filename stem in CLI mode) and begin with `# Generated`, `# Project`, `# Scene`, and `# FBX` metadata comments. Empty or all-zero `.anim` overrides preserve scene/preset facial blendshapes. Modular Avatar `ShapeChanger` (`Delete` vs `Set`) and `BlendshapeSync` (`RemapCurve`) run after base weight resets, while manual `Shrink_* > 0.5` keys on `Body_base` / `Body` automatically cull fully shrunk interior triangles before poly budgeting.
- **Automatic VRChat PhysBones Importer & Priority Packer (`Unity` & `configs/*_physbones.cfg`)**: [`scripts/common_tools/physbone_helper.py`](scripts/common_tools/physbone_helper.py) imports active `VRCPhysBone` components (`PrefabInstance` overrides, lower-hair/bow spoke unwrapping, orphaned/loose chain pruning in Unity extraction plus final post-cull active-vertex pruning in Blender), packs within RAGE's `<= 128` custom / `<= 255` total `.ydd` limit (`--physbones-marshmallow` optional), and prioritizes **hair/ears (`97–100`), breasts (`94`), and skirts (`90`)** at top priority above tails/wings (`82`), outerwear (`68`), and minor ribbons/accessories (`PHYSBONE_PRIORITY_TIERS`).
- **Universal Custom Hair & Face Fallbacks**:
  - **Any Booth / VRChat Avatar**: Supports `custom_hair = auto | default | none | <path to .prefab or .fbx>` (`[8]` / `--hair`, `--hair-mat`, `--hair-tex`, `--hair-scale`, `--hair-offset`) via [`scripts/common_tools/unity_hair_helper.py`](scripts/common_tools/unity_hair_helper.py) & [`scripts/common_tools/blender_hair_helper.py`](scripts/common_tools/blender_hair_helper.py), falling back cleanly to native hair and expression animations when no custom override is specified.
- **Language Detection**: Scripts auto-detect system locale (`en`, `ja`, `pt`) and accept `--lang en|ja|pt`.

---

## Compile from Source

Nothing here is needed to use a release. The mod of each avatar is not compiled: it is generated on your PC from your own files (see Quick Start).

**Unity package** (Windows, Linux or WSL, Python 3.10+). The last command writes `VRCAvatar2GTAV.unitypackage` in the repository root:

```bash
git clone https://github.com/TheOkamoto/vrcavatar2gtav.git
cd vrcavatar2gtav
pip install -r requirements.txt
python scripts/common_tools/test_mod_suite.py --source-only
python unity_plugin/build_unitypackage.py --verify
```

**Native plugins** (`GTAVVToon.asi`, `GTAVPhysBones.asi`). Prebuilt copies are in `player_zero/5_rpf_package/`; build them only if you change the C++. Install **Visual Studio 2022 Build Tools** with the *Desktop development with C++* workload, then run the scripts **from WSL**: they reach MSVC through `/mnt/c` and `cmd.exe`.

```bash
python3 scripts/vtoon_asi/build_vtoon_asi.py --no-deploy
python3 scripts/physbones_asi/build_physbones_asi.py --game-dir /tmp/no-game
```

Both write the `.asi` into `player_zero/5_rpf_package/`; run `build_unitypackage.py` afterwards to ship it. Without `--no-deploy` / `--game-dir` they also copy it into your GTA V folder, so close the game first.

---

## CLI Usage & Validation Tests

In a terminal, builds keep a progress bar on the last line, like `apt`. Piped output (the Unity window, log files) is unchanged; set `VRC2GTAV_NO_PROGRESS_BAR=1` to turn the bar off.

| Command | Purpose |
| :--- | :--- |
| `RUN_MANAGER.bat` / `EXECUTAR_GERENCIADOR.bat` | Interactive Windows launcher for First-Run, build, and deploy |
| `python unity_plugin/install_unity_plugin.py --unity-project "/path/Project"` | Non-destructively install `Assets/VRCAvatar2GTAV/` UI + Toolchain into a Unity project (cleaning legacy files/metas) |
| `python unity_plugin/build_unitypackage.py` | Stage `Assets/VRCAvatar2GTAV/Toolchain/` and rebuild `VRCAvatar2GTAV.unitypackage` |
| `python run_mod_manager.py --setup` | Interactive First-Run wizard & `vrc2gtav.cfg` setup |
| `python run_mod_manager.py --setup --avatar-zip "/path/Avatar.zip" --download-blender --verbose` | Extract `.zip`/`.unitypackage`, download Blender `4.0.2` + Sollumz, paginate (`10`/page), configure MA/Face/Body `.cfg` & save log in `logs/` |
| `python scripts/common_tools/build_universal_avatar.py --avatar-zip "/path/Avatar.zip" --interactive --verbose` | Standalone universal Modular Avatar builder for any Booth avatar with 10-per-page picker & timestamped logs |
| `python scripts/common_tools/universal_gtav_builder.py --slots-json "configs/active_multi_slots.json"` | Sequential multi-slot protagonist build (`PerProtagonistSlots`) with single shared RPF7 repack (`--secondary-atlas-size`, `--atlas-size`, `--mouth-open-strength`, `--face-anim`) |
| `python scripts/common_tools/universal_gtav_builder.py --target-character michael --atlas-only` | Build only the single-mip 2K `.ytd` atlas via the universal pipeline (add `--skip-atlas --no-deploy` to compile `.ydd` only) |
| `python scripts/common_tools/universal_gtav_builder.py --restore-peds player_zero` | Selectively restore a protagonist/NPC to Rockstar vanilla (`--restore-all` restores all modded peds) preserving all other modded slots |
| `python run_mod_manager.py --check-env` / `setup_first_run.py --check-only` | Validate GTA V, Blender, `rage-cli`, and configured asset paths |
| `python run_mod_manager.py --character {all,michael,franklin,trevor} --lang {en,ja,pt}` | Full 3D Blender rebuild, YDD/YTD export, `GTAVVToon`/`GTAVPhysBones` sync, and RPF7 deployment |
| `python run_mod_manager.py --character franklin --avatar player_two_trevor` | Assign any configured profile (`player_zero_michael`, `player_one_franklin`, `player_two_trevor`) onto any protagonist (`--save-assignment`) |
| `python run_mod_manager.py --character michael --hair "/path/Hair.prefab" --save-hair` | Port any `.prefab` / `PrefabVariant` / `.fbx` custom hair (`--hair default` / `none` / `--hair-mat` / `--hair-tex` / `--hair-scale` / `--hair-offset`) |
| `python run_mod_manager.py --export-blendshapes` / `--blendshapes-source cfg` | Export `.cfg` blendshapes from `.unity` scenes or build from portable `.cfg` presets |
| `python run_mod_manager.py --export-physbones` / `--physbones-source cfg` | Sync VRCPhysBones presets (`--physbones-marshmallow` / `--no-physbones-marshmallow` (default: automatic, from the Unity scene), `--overwrite-physbones-from-unity`) |
| `python run_mod_manager.py --character all --blood-decals --eye-blink` | Configure blood/wound decals (`--no-blood-decals`), natural eye blink (`--eye-blink-strength`, `--no-eye-blink`), and `--mouth-open-strength` (`0.70` default) |
| `python run_mod_manager.py --npc ig_lamardavis --avatar-zip "/path/Avatar.zip"` | Build & deploy any GTA V NPC (`ig_*`, `cs_*`) or street ped (`a_f_*`, `a_m_*`) directly (`--all-npcs` / `--target-ped ... --deploy-npc`) |
| `python run_mod_manager.py --deploy-only` | Repack and deploy already-built character, registered NPC folders, and ASI plugins to `mods/` |
| `python scripts/common_tools/test_mod_suite.py --source-only` | Run all **15** clean-clone source/config/Unity/VToon/MA-Shape/Cross-Avatar/i18n/AST suites |
| `python scripts/common_tools/test_mod_suite.py` | Run all **18** end-to-end validation suites (requires built & deployed assets) |

## Troubleshooting & FAQ

| Question | Answer |
| :--- | :--- |
| The game shows the original characters, or does not start with mods. | Turn BattlEye off for story mode (see *Prerequisites*) and check that `dinput8.dll` and `RageOpenV.asi` / `OpenIV.asi` are in the game folder. |
| The Expression Menu does not open. | Check that the avatar was exported with *Export VRChat Animator Layers, Expressions Menu & Parameters* checked, that `ScriptHookV.dll` and `GTAVVToon.asi` are in the GTA V folder, that the GTA V window has the focus and that `GTAVAnimatorControls.json` is valid JSON (press `F10` to reload). Story characters have no menu. |
| I changed the controls but the old gamepad combo is still used. | A `GTAVAnimatorControls.json` written by an older version keeps its values (the 1.x opener was `Square`/`B` + `R2`). Delete it and start the game to get the 2.0 defaults (`L1` + `D-pad Down`), or edit the keys by hand. |
| Holding `L1` / `LB` flashes the game's Weapon Wheel. | Choose another combo in `GTAVAnimatorControls.json`, for example `"gamepad_combo_buttons": ["TRIANGLE"]` with `"gamepad_combo_trigger": "R2"`. |
| The build says NDMF / Modular Avatar are not installed. | Install both in the Unity project (VRChat Creator Companion, or loose in `Assets/`) and build again. Avatars that come in a `.zip` / `.unitypackage` need neither. |
| I chose a `.unity` file and the build stays blocked. | Pick the avatar inside the scene in the window that opens. If you closed it, click **`Choose avatar from this scene...`**. |
| The exporter refuses the avatar (`DynamicBone`). | Convert it with `VRChat SDK > Utilities > Convert DynamicBones To PhysBones`. |
| How many characters can I replace at once? | 3 protagonists plus up to 28 story characters (shader ids `1..31`). |
| Where are the logs? | `GTAVVToon.log` in the GTA V folder (in game) and `VRCAvatar2GTAV_Work/logs/` (Unity builds, button **Open Logs Folder**). |
| The VToon debug panel appeared. | It is off by default. `F11` shows or hides it in game. |

---

---

## Repository Layout

```text
vrcavatar2gtav/
├── VRCAvatar2GTAV.unitypackage      # Ready-to-import Unity Editor plugin + bundled Toolchain (.gitignore'd / built via build_unitypackage.py)
├── unity_plugin/
│   ├── Assets/VRCAvatar2GTAV/
│   │   ├── Editor/                  # 15 C# Unity Editor UI scripts (VRCAvatar2GTAV.Editor.asmdef)
│   │   └── Toolchain/               # Staged mirror of clean automation scripts & docs
│   ├── build_unitypackage.py        # Self-contained .unitypackage builder
│   └── install_unity_plugin.py      # Non-destructive Unity project installer
├── configs/                         # Blendshape presets (*_blendshapes.cfg), PhysBones (*_physbones.cfg), & local npc_registry.json / active_multi_slots.json (.gitignore)
├── npcs/                            # Local custom NPC & street ped workspaces / compiled models (gitignored)
├── docs/
│   ├── DEPLOYMENT_GUIDE.md          # Full architecture, Unity UI, VToon, rigging, Sollumz & RPF7 guide (EN)
│   ├── DEPLOYMENT_GUIDE.pt-BR.md    # Full technical guide (PT-BR)
│   ├── DEPLOYMENT_GUIDE.ja.md       # Full technical guide (JA)
│   ├── UNITY_UI_GUIDE.md / .pt-BR.md / .ja.md # Illustrated Unity Exporter UI guides (EN/PT-BR/JA)
│   ├── ANIMATOR_CONTROLS_GUIDE.md / .pt-BR.md / .ja.md # Expression Menu wheel, `GTAVAnimatorControls.json` reference (EN/PT-BR/JA)
│   ├── EXPRESSION_MENU_MANUAL.txt / .pt-BR.txt / .ja.txt # Plain-text manual of the Expression Menu (EN/PT-BR/JA)
│   ├── VTOON.md / .pt-BR.md / .ja.md          # GTAVVToon.asi lilToon features & GTAVVToon.ini reference (EN/PT-BR/JA)
│   └── images/                      # Unity Editor UI screenshots
├── scripts/
│   ├── common_tools/                # Universal builders, First-Run, .unity/hair/blendshape/PhysBones/VToon/Restore/NPC helpers, i18n, test_mod_suite.py
│   ├── physbones_asi/               # Real-time VRChat PhysBones ASI plugin (GTAVPhysBones.asi / .ini)
│   └── vtoon_asi/                   # Real-time D3D11 lilToon shader ASI plugin (GTAVVToon.asi / .ini / vtoon_profiles)
├── _deploy_tools/                   # Universal slot dummies (head_000_r.ydd, p_eyes_dummy.ydd) & runtime helpers
├── player_zero/                     # Output staging folder for Michael (player_zero)
├── player_one/                      # Output staging folder for Franklin (player_one)
├── player_two/                      # Output staging folder for Trevor (player_two)
├── requirements.txt                 # Python 3.10+ dependencies (numpy, Pillow)
├── run_mod_manager.py               # Main CLI & interactive orchestrator
├── setup_first_run.py               # First-Run setup entrypoint
├── RUN_MANAGER.bat                  # Windows interactive menu (EN/JA/PT)
├── EXECUTAR_GERENCIADOR.bat         # Windows interactive menu launcher (PT-BR shortcut)
├── vrc2gtav.cfg.example             # Sample external path configuration
└── LICENSE                          # MIT License
```

For in-depth documentation on the Unity UI, skeleton bone alignment, hand curl calibration, lip-sync morph synthesis (`0.70` default), `GTAVVToon.asi` HLSL cel shading, single-mip `.ytd`s, selective Restore Vanilla, and RPF7 `4.00 GiB` safety, read the **[Unity Editor UI Guide](docs/UNITY_UI_GUIDE.md)**, the **[Deployment & Technical Guide](docs/DEPLOYMENT_GUIDE.md)** and the **[VToon Guide](docs/VTOON.md)**.

---

## Credits — Assets & Tools

> Every avatar and outfit used in testing, with creators and BOOTH links: [docs/CREDITS_AVATARS.md](docs/CREDITS_AVATARS.md).

All third-party 3D models, outfits, hair, eye textures, Unity packages, and conversion tools remain the intellectual property of their respective authors.

### 3D Avatar, Outfit, Hair & Eye Assets (BOOTH)

> **Compatibility Note:** The assets and presets listed below are specifically the **tested reference avatar configurations** used to develop and validate the project. The pipeline itself is **designed to work generically with any humanoid VRChat/Unity avatar** (the *(Required)* labels below apply only if you want to reproduce those exact tested configurations).

| GTA V Protagonist(s) | Category | Asset Name | Creator / Circle | BOOTH Link |
| :--- | :--- | :--- | :--- | :--- |
| Michael, Franklin | Base Avatar & Casual Outfit *(Required)* | **オリジナル3Dモデル「しなの」 (*Shinano*)** | ポンデロニウム研究所 (`ponderogen`) | [Item #6106863](https://ponderogen.booth.pm/items/6106863) · [Shop](https://ponderogen.booth.pm/) |
| Trevor | Base Avatar & Maid Outfit *(Required)* | **オリジナル3Dモデル『ミルティナ』 (*Milltina*)** | DOLOS art (`dolosart`) | [Item #6538026](https://dolosart.booth.pm/items/6538026) · [Shop](https://dolosart.booth.pm/) |
| Michael | Dress, Shoes & Accessories *(Required for Michael)* | **【15アバター対応】エターナル・リユニオン【MA対応】 (*Eternal Reunion* + *Pocket Watch*)** | VAGRANT (`Vagrant Brand`) | [Item #5634313](https://vagrant.booth.pm/items/5634313) · [Shop](https://vagrant.booth.pm/) |
| Michael | Hair, Cat Ears, Clips & Halo *(Optional — falls back to default Shinano hair)* | **ねこタイドボブヘア (*Neko Tied Bob hair*)** | Li-ne (`Li-ne_Shop`) | [Item #7977491](https://li-ne.booth.pm/items/7977491) · [Shop](https://li-ne.booth.pm/) |
| Michael, Franklin | Eye Texture *(Optional)* | **`[eye17アバター対応]MoonButterfly eye & Rurune Make`** | ha-oa | [Item #8483652](https://ha-oa.booth.pm/items/8483652) · [Shop](https://ha-oa.booth.pm/) |
| Trevor | Eye Texture *(Optional)* | **お魚が泳ぐ あわあわ水光 Eye Texture【10Color】【23Avatar】 (`Milltina_AWEyes`)** | NAGIMA (`nagikawamart`) | [Item #6837271](https://nagikawamart.booth.pm/items/6837271) · [Shop](https://nagikawamart.booth.pm/) |

<details>
<summary>Mesh, accessory & FaceEmo preset breakdown per character</summary>

- **Michael De Santa (`player_zero`) — Shinano (*Eternal Reunion*)**
  - **Base Body**: `Body`, `Body_base` (*Shinano*)
  - **Outfit**: `UN1_Shirt`, `UN1_Skirt`, `UN2_Corset`, `UN2_Stocking`, `UN2_Shoes` (*Eternal Reunion*)
  - **Accessories**: `UN1_ChestRibbon`, `UN1_Choker`, `UN3_Bag`, `UN3_Glasses`, `UN3_WaistChain`, `Pocket Watch` (*Eternal Reunion*; `UN2_Beret` disabled)
  - **Hair *(Optional)***: `Bangs`, `Top Back`, `Under Side`, `Back`, `Side Bangs`, `Side`, `In Hair`, `Ears`, `Ribbon`, `_Pin.Back`, `_Pin.R`, `_Pin.L2`, `_Halo` (*Neko Tied Bob hair*; falls back to default Shinano hair if omitted)
  - **Eye Texture & Expression *(Optional / Fallback)***: `MoonButterfly eye` & `ShinanoDefAdultNewv5.anim`

- **Franklin Clinton (`player_one`) — Shinano (*Casual / Uniform*)**
  - **Base Body**: `Body`, `Body_base` (*Shinano*)
  - **Outfit**: `Cloth_sweater`, `Cloth_skirt`, `Cloth_tights`, `Cloth_boots` (*Shinano*)
  - **Hair**: `Hair_back`, `Hair_bang`, `Hair_base`, `Hair_side`, `Other_ear`, `Other_tail` (*Shinano* default hair; supports optional `custom_hair` override while preserving cat ears)
  - **Eye Texture & Expression *(Optional / Fallback)***: `MoonButterfly eye` & `ShinanoDefAdultNewv5.anim`

- **Trevor Philips (`player_two`) — Miltina (*Classic Maid*)**
  - **Base Body**: `Body`, `Milltina_body` (*Milltina*)
  - **Outfit & Accessories**: `Milltina_cloth_dress`, `Milltina_cloth_apron`, `Milltina_cloth_skirt`, `Milltina_cloth_panties`, `Milltina_cloth_collar`, `Milltina_cloth_hat`, `Milltina_cloth_neck_ribbon`, `Milltina_cloth_wrist_cuffs`, `Milltina_cloth_garterbelt`, `Milltina_cloth_hair_ribbon`, `Milltina_cloth_tail_ribbon`, `Milltina_cloth_tail_slit`, `Milltina_cloth_shoes` (*Milltina*)
  - **Hair & Cow Parts**: `Milltina_hair_base`, `Milltina_hair_side`, `Milltina_hair_front`, `Milltina_hair_front_side`, `Milltina_hair_twintail`, `Milltina_cow_ears`, `Milltina_cow_horns`, `Milltina_cow_tail` (*Milltina*; supports optional `custom_hair` / `fbx_hair` override)
  - **Eye Texture & Expression *(Optional / Fallback)***: `Milltina_AWEyes` & `Miltina_close eyes_Base_adult.anim`

</details>

### Unity Packages & GTA V / Blender Tooling

| Tool / Package | Version | Author(s) | Link |
| :--- | :--- | :--- | :--- |
| **lilToon** | `v2.4.1` | `lilxyzw` | [GitHub](https://github.com/lilxyzw/lilToon) · [Website](https://lilxyzw.github.io/lilToon/) |
| **FaceEmo** | `v1.7.0` | `suzuryg` | [GitHub](https://github.com/suzuryg/face-emo) · [Website](https://suzuryg.github.io/face-emo/) |
| **Modular Avatar** | `v1.18.7` | `bd_` (Nadena) | [GitHub](https://github.com/bdunderscore/modular-avatar) · [Website](https://modular-avatar.nadena.dev/) |
| **Blender** | `4.0.2` | Blender Foundation | [Website](https://www.blender.org/) |
| **Sollumz** | `v2.9.0` | `Skylumz`, `Colton`, `alexguirre` | [GitHub](https://github.com/Sollumz/Sollumz) · [Docs](https://docs.sollumz.org/) |
| **rage-cli** | `0.31.1` | `VIRUXE` | [GitHub](https://github.com/VIRUXE/rage-cli) |
| **RageOpenV** | — | `Chiheb-Bacha` | [GitHub](https://github.com/Chiheb-Bacha/RageOpenV) |
| **ScriptHookV** | — | `Alexander Blade` | [Website](https://www.dev-c.com/gtav/scripthookv/) |
| **Ultimate ASI Loader** | — | `ThirteenAG` | [GitHub](https://github.com/ThirteenAG/Ultimate-ASI-Loader) |

---

## License

This project's automation scripts and documentation are released under the **MIT License** — see [`LICENSE`](LICENSE) (`Copyright (c) 2026 TheOkamoto`). Third-party assets and tools listed above remain governed by their own respective licenses and terms of use.
