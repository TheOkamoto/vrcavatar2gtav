# Unity Editor UI Guide (`VRCAvatar2GTAV Exporter`)

**Language / Idioma / 言語:** **English** | [Português (BR)](UNITY_UI_GUIDE.pt-BR.md) | [日本語](UNITY_UI_GUIDE.ja.md) | [Technical Guide](DEPLOYMENT_GUIDE.md) | [README](../README.md)

The **`VRCAvatar2GTAV Exporter`** window integrates the entire Booth / VRChat avatar-to-GTA V pipeline directly inside the Unity Editor (`2022.3+`), supporting **any humanoid VRChat avatar** (Shinano, Miltina, Airi, Manuka, Chocolat, etc.) without hardcoded character names.

![Unity Editor Overview](images/unity_editor_overview.png)

---

## 1. Installing & Opening the Plugin

1. Double-click `VRCAvatar2GTAV.unitypackage` in your Unity project (or install non-destructively from CLI):
   ```bash
   python unity_plugin/install_unity_plugin.py --unity-project "/path/to/MyUnityProject"
   ```
   > **Clean upgrades:** Running `install_unity_plugin.py` removes retired files, stale directories, and orphaned `.meta` files inside `Assets/VRCAvatar2GTAV/` while preserving your local `vrc2gtav.cfg` and custom `.json`/`.cfg` configurations.
2. In the Unity menu bar, open **`Tools > VRCAvatar2GTAV > Export Avatar to GTA V`**.
3. Dock the **`VRCAvatar2GTAV Exporter`** panel next to your Inspector/Hierarchy if desired. Use the **`Language`** selector in the top-right corner (`Auto`, `English`, `Português`, `日本語`) at any time.

---

## 2. Shared Mode vs. Per-Protagonist Tabs

<div align="center">
<table>
  <tr>
    <td align="center" width="50%">
      <img src="images/unity_exporter_top.png" alt="Exporter Shared Mode" width="440"><br>
      <sub><b>Shared Mode &amp; Avatar Source</b></sub>
    </td>
    <td align="center" width="50%">
      <img src="images/unity_exporter_tabs.png" alt="Per-Protagonist Tabs Mode" width="440"><br>
      <sub><b>Per-Protagonist Tabs (Batch Multi-Slot)</b></sub>
    </td>
  </tr>
</table>
</div>

### Avatar Source (`Drag & Drop or Browse`)
> **Dynamic Bone is not supported.** VRChat deprecated that asset. If the selected avatar has a `DynamicBone` component, the window shows an error and the build button stays disabled; convert it with `VRChat SDK > Utilities > Convert DynamicBones To PhysBones`. Files picked as `.zip`, `.unitypackage` or `.unity` are checked when the build starts, which stops with the same message.

- **Drag & Drop Zone:** Drag any active or inactive avatar `GameObject` from the Unity Hierarchy, a `.prefab` asset, a `.unity` scene, a `.zip` archive, or a `.unitypackage` directly onto the box.
- **`Unity Object` / `Scene Avatars...`:** Pick any avatar in the currently open scene without searching folders manually.
- **`Browse Archive/Scene...`:** Select an external `.unity` scene, `.prefab`, `.zip`, or `.unitypackage`.
- **Auto-Save Protection:** Keep **`Auto-save scene before Start`** checked (or click **`Save Scene Now`** when alerted) so Blender and the Python extractor always read your latest enabled outfits, Modular Avatar toggles, materials, and transforms on disk.
- **Triangle Count & GTA V Budget:** Once an avatar is selected, a box under `Source Path` shows the triangles of its enabled meshes (refreshed every 2 s, so hiding an outfit in the Hierarchy lowers it), with VRChat's *Very Poor* threshold (`70,000`, no hard cap) and GTA V's ped budget (about `310,000`). Above the budget it turns yellow: the exporter will trim accessories and clothes automatically (losing detail) and stops with an error if it still does not fit. Above twice the budget it turns red. Reducing the avatar in Unity first keeps more detail.

### GTA V Protagonist Destinations
- **`Michael De Santa (`player_zero`)`**, **`Franklin Clinton (`player_one`)`**, **`Trevor Philips (`player_two`)`**: Choose which protagonist slot(s) to replace.
- **Single-Slot Replacement:** Checking only one protagonist (while leaving the 4th option unchecked) exports into that slot **without overwriting or reverting the other two modded protagonists** in GTA V.
- **`Per-Protagonist Tabs (Batch export 2-3 different avatars at once)`:** Enables independent configuration tabs (`[OK]` assigned / `[!]` needs avatar) for Michael, Franklin, and Trevor, plus **`Copy From...`** to clone settings between slots. When started, the UI writes `configs/active_multi_slots.json` and runs [`universal_gtav_builder.py`](../scripts/common_tools/universal_gtav_builder.py) `--slots-json` in one batch with a single RPF7 repack.

### Main Story Characters (NPCs)
- Open the foldout **`Main story characters`** under the protagonists and tick the characters you want (Lamar, Amanda, Tracey, Jimmy, Lester, Dave Norton, ... 24 in the list). Each ticked character gets its own tab to choose an avatar; both the gameplay (`ig_*`) and the cutscene (`cs_*`) models are replaced.
- Story characters have **no Expression Menu**: only the looping accessories of the avatar (wings, rings, halos...) are exported, and outfit pieces hidden in the scene never reach the game. The animator section shows a note about it.

### Picking an Avatar Inside a Scene File
When you choose a `.unity` scene file (drag it in or use the browse button), the window **`Choose the avatar in the scene`** opens with the avatars found in it (filter box and scroll list). Click one to use it. The exporter stays blocked, with a note, until an avatar is chosen; if you close the window, click **`Choose avatar from this scene...`** to open it again.

### Required Unity Packages: NDMF and Modular Avatar
Building from a scene, a prefab or a project folder needs **NDMF** (`nadena.dev.ndmf`) and **Modular Avatar** (`nadena.dev.modular-avatar`) in the Unity project, either as packages (VRChat Creator Companion / `Packages` folder) or loose in `Assets/`. When one is missing the build is blocked with a message that names it. Avatars that come inside a `.zip`, `.unitypackage` or other compressed file are exported as shipped and need neither.

---

## 3. Textures, RPF7 Budget & Export Options

![Export Options, Tools & Restore Vanilla](images/unity_exporter_options.png)

### Avatar Textures & Resolution (RPF Budget)
- **`Texture Atlas Resolution`:** `512`, `1024`, `2048 px (Standard 2K)` (default single-mip `.ytd` lock via `--mips 1`), `4096`, or `8192` (sharpest and heaviest: more memory, and halved to `4096` if the file does not fit; with quick `-` / `+` step buttons).
- **`Normal Map Resolution`:** `Auto`, `Off (64 px)`, `256`, `512`, or `1024`.
- **`Other Outfits (only if too big)`:** `Auto (1024 px)`, `512`, `1024`, or `2048 (only near 4 GiB)`. Every outfit keeps the full texture; this size is used only if `x64v.rpf` would not fit. A live estimator box updates as you change settings.
- **`Avatar Material Textures (Swap / Choose)`:** Inspect material `_MainTex` / `_BaseMap` assignments on the selected avatar, swap individual material textures, apply a **`Global Texture Override`**, or click **`Refresh`** / **`Reset All`**.

### Export Options & Advanced Settings
- **`Deploy built RPFs to GTA V mods/ folder`:** Automatically repacks and copies `.rpf` archives and runtime `.asi`/`.ini` profiles to your GTA V folder.
- **`No backup` (Advanced Options):** off by default. Before the deploy overwrites `x64v.rpf`, `x64e.rpf` or a DLC `dlc.rpf` it copies the old file into `backups/`; this box skips that copy (saves several GB and time, but the previous file cannot be restored). It adds `--no-backup` to the command. The protection against bringing the vanilla protagonists back stays on either way (see section 6.1 of the Deployment Guide).
- **`Slots built at once`:** how many avatar slots a multi-slot build makes at the same time. `Automatic (recommended)` builds up to 3 at once, chosen from your CPU cores and free RAM, and goes back to one at a time when overlapping is not safe. You can pick 1, 2, 3, 4, 6 or 8. **Risk:** each slot can peak at about 5 GB of RAM (a large avatar measured 4.9 to 5.4 GB), so 4 at once may need about 20 GB. When the RAM runs out Windows uses the page file (the build gets much slower) and a slot can fail; the window warns from 3 up and the build prints a warning when the free RAM is below the need. It applies to the Windows backend only (the WSL backend builds one slot at a time). Advanced: the same choice can be given by the environment variable `VRC2GTAV_BUILD_JOBS`.
- **`Import Face Blendshapes from Unity` / `Import Body / Outfit Blendshapes from Unity`:** Preserves facial expressions, eye calibration, and body/outfit `Shrink_*` / Modular Avatar `ShapeChanger` weights directly from your scene or `.prefab`.
- **`Natural Eye Blinking (GTA V Eyelids)` & `Blink Strength (0 = Auto)`:** Maps upper/lower eyelid blink blendshapes automatically (including split left/right blink keys) to `GTAVPhysBones.asi`.
- **`Force blink (keep it on even if the avatar animator disables it)`:** an exception, off by default. Normally the blink follows the avatar like VRChat (the animator - FaceEmo or the FX menu - decides when it animates or disables the blink, otherwise the Avatar Descriptor blink is used). Turn it on when the animator switches the blink off and you want the avatar to blink anyway. Available only while Natural Eye Blinking is on.
- **`Mouth Opening (0 = Shut)`:** Controls `FACIAL_jaw` lip-sync amplitude from `0.00` to `1.00`. Defaults to **`0.70`** (with a one-click **`0.70`** reset button) for natural anime dialogue proportions.
- **`Enable GTA V Blood / Wound Decals`:** Adds `ped.sps` damage UV zone mapping (`UVMap 1`), or uncheck for `ped_default.sps`.
- **`lilToon inverted hull outline (extra geometry, experimental)`:** Off by default. Copies the faces of lilToon outline materials as a real inverted hull (`--outline-hull 1` / slot `outline_hull`). When checked, a warning lists the risks: often `100,000`+ extra triangles, so the exporter trims more detail from other meshes to stay under GTA V's polygon limit and heavy avatars can fail to build; materials without `_OutlineWidthMask` can get a dark shell over the face or eyes. `GTAVVToon.asi` already draws the lilToon outline on screen at no polygon cost, so use it only on light avatars.
- **`Run NDMF on the avatar first`:** Default on. Runs the avatar through NDMF on a clone (like the VRChat upload) so the wheel menu, toggles and sounds made by Modular Avatar, lilycalInventory and any other NDMF plugin are exported; falls back to the offline Modular Avatar emulation when NDMF is missing. See the [Animator controls guide](ANIMATOR_CONTROLS_GUIDE.md).
- **`Advanced Options & Command Line` / `Execution Backend`:** Override facial expressions with an `AnimationClip` (`--face-anim`), select `auto | unity | cfg` blendshape/PhysBone sources, choose Marshmallow PhysBones as Automatic (detected in the avatar scene), Forced on or Forced off, force re-extraction, switch **`Auto` / `Windows Native` / `WSL`**, and preview the generated CLI command.

---

## 4. Folders, Required Tools, Vanilla Restore & Logs

### Folders & Required Tools
- **`GTA V Legacy Folder`:** Path to your `GTA5.exe` installation. Shows live **`[Ready]`** status.
- **`Scripts / Toolchain Folder`:** Automatically prefers the embedded `Assets/VRCAvatar2GTAV/Toolchain` copy and redirects build artifacts to **`<ProjectRoot>/VRCAvatar2GTAV_Work/`** so your `Assets/` folder stays clean.
- **`GTA V Runtime Plugins`:** Live `[OK]` / missing pills for **`dinput8.dll`**, **`PhysBones.asi`**, **`VToon.asi`**, **`ScriptHookV.dll`**, and **`RageOpenV.asi`** (or `OpenIV.asi`). When the game ships BattlEye, a `-nobattleye` pill and a warning show whether it could be confirmed off (only `commandline.txt` can be read; a launcher setting cannot).
- **`Detected Tool Paths (Manual Override)` + Quick Actions:** View or override `Python`, `Blender 4.0.2`, and `rage-cli`, click **`Auto-Detect All`**, run **`Check Environment`** (`setup_first_run.py --check-only`), or click **`Download Required Tools & Setup`** to fetch missing tools automatically.

### Restore Protagonists / NPCs to Rockstar Vanilla
- **`Restore Michael`**, **`Restore Franklin`**, **`Restore Trevor`**, **`Restore All`**: Selectively restores original Rockstar files from vanilla RPFs for just the chosen character(s) and cleans only their sections in `GTAVPhysBones.ini`, `GTAVVToon.ini`, and `configs/npc_registry.json`, leaving other modded peds intact.

### Running, Progress Bar & Execution Logs
- **`Start` / `Cancel`:** Starts the build or cleanly terminates child processes.
- **Proportional Progress Bar:** Tracks `[PROGRESS pct=...]` markers across `1–3` protagonist slots (`0–82%` per slot + `82–100%` RPF packaging).
- **Execution Logs:** Toggle **`Auto-scroll`**, copy output with **`Copy Logs`**, **`Clear`**, open `VRCAvatar2GTAV_Work/logs/` via **`Open Logs Folder`**, or drag the horizontal splitter bar to resize the log area.

---

## 5. Generated `.cfg` Naming & Headers

Whenever blendshape or PhysBone presets are exported during a build:
- In Unity scene / prefab mode, `.cfg` filenames use the **Unity `.unity` scene name** (for example, `Shinano_blendshapes.cfg` and `Shinano_physbones.cfg`).
- In CLI archive mode (`--avatar-zip`), `.cfg` filenames use the **archive stem** (without `.zip` / `.unitypackage`).
- Every generated `.cfg` starts with `#` header comments recording generation timestamp (`# Generated:`), project path (`# Project:`), Unity scene (`# Scene:`, when applicable), archive (`# Archive:`, when applicable), and primary FBX filename (`# FBX:`).
